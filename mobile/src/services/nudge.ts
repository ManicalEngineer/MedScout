// The pharmacy report reminder. The device watches nearby pharmacies; entering
// one schedules a notification after the dwell time and leaving cancels it.
import { Platform } from 'react-native';
import * as FileSystem from 'expo-file-system/legacy';
import * as Location from 'expo-location';
import * as Notifications from 'expo-notifications';
import * as TaskManager from 'expo-task-manager';
import { api } from '../api/client';
import { readCountdowns } from '../storage/refillCountdowns';
import { listProfiles } from '../storage/medicationProfiles';
import { navigationRef } from '../navigation/navigationRef';
import { EventName, track } from './metrics';
import {
  DEFAULT_CONFIG, MAX_PHARMACY_REGIONS, Nudge, NudgeConfig, NudgePharmacy,
  distanceMeters, parseFillDate, refreshRadius, shouldSchedule,
} from './nudgeLogic';

const TASK = 'medscout-pharmacy-geofence';
export const CATEGORY = 'pharmacy-nudge';
export const WRONG_PLACE_ACTION = 'wrong-place';
const REFRESH_REGION = 'refresh';
const STALE_MS = 24 * 60 * 60 * 1000;
const HISTORY_MS = 30 * 24 * 60 * 60 * 1000;

interface State {
  enabled: boolean;       // the user's setting: on unless they turn it off
  active: boolean;        // false while signed out
  offered: boolean;       // the explainer has been shown
  config: NudgeConfig;
  pharmacies: NudgePharmacy[];
  center?: { latitude: number; longitude: number };
  fetchedAt: number;
  history: Nudge[];
  wrongCounts: Record<string, number>;
  // Last fill dates of the tracked medications, copied here while the app is
  // open so the background task can check them.
  fillDates: (number | null)[];
  // Events raised in the background wait here: the phone may be locked and the
  // sign-in token unreadable, so they are sent next time the app is open.
  queue: EventName[];
}

const EMPTY: State = {
  enabled: true, active: false, offered: false, config: DEFAULT_CONFIG,
  pharmacies: [], fetchedAt: 0, history: [], wrongCounts: {}, fillDates: [], queue: [],
};

// A file rather than SecureStore: readable in the background after first
// unlock, and the pharmacy list is too big for the keychain.
const FILE = `${FileSystem.documentDirectory}nudge.json`;

async function load(): Promise<State> {
  try {
    return { ...EMPTY, ...JSON.parse(await FileSystem.readAsStringAsync(FILE)) };
  } catch {
    return { ...EMPTY };
  }
}

// Registering regions fires a burst of events, so changes run one at a time.
let chain: Promise<unknown> = Promise.resolve();

/** Waits for pending writes, so a half-written file is never read. */
export function readState(): Promise<State> {
  return chain.then(load);
}

export function update<T>(change: (state: State) => T | Promise<T>): Promise<T> {
  const next = chain.then(async () => {
    const state = await load();
    const result = await change(state);
    await FileSystem.writeAsStringAsync(FILE, JSON.stringify(state));
    return result;
  });
  chain = next.catch(() => {});
  return next;
}

async function entered(placeId: string) {
  await update(async state => {
    const pharmacy = state.pharmacies.find(p => p.place_id === placeId);
    const now = Date.now();
    if (!pharmacy || !state.active || !state.enabled) return;
    if (!shouldSchedule(placeId, now, state.config, state.history, state.wrongCounts, state.fillDates)) return;
    const notificationId = await Notifications.scheduleNotificationAsync({
      content: {
        title: `At ${pharmacy.name}?`,
        body: 'Let others know if they have it. It takes one tap.',
        categoryIdentifier: CATEGORY,
        data: { type: 'nudge', pharmacy, fireAt: now + state.config.dwell_seconds * 1000 },
      },
      trigger: {
        type: Notifications.SchedulableTriggerInputTypes.TIME_INTERVAL,
        seconds: state.config.dwell_seconds,
        channelId: 'default',
      },
    });
    state.history.push({ notificationId, placeId, fireAt: now + state.config.dwell_seconds * 1000 });
    state.queue.push('nudge_scheduled');
  });
}

async function exited(placeId: string) {
  await update(async state => {
    const pending = state.history.find(n => n.placeId === placeId && n.fireAt > Date.now());
    if (!pending) return;
    await Notifications.cancelScheduledNotificationAsync(pending.notificationId);
    state.history = state.history.filter(n => n !== pending);
    state.queue.push('nudge_cancelled');
  });
}

async function register(state: State) {
  const { center, config } = state;
  if (!center) return;
  const watched = state.pharmacies.slice(0, MAX_PHARMACY_REGIONS);
  await Location.startGeofencingAsync(TASK, [
    ...watched.map(p => ({
      identifier: p.place_id, latitude: p.latitude, longitude: p.longitude,
      radius: config.radius_meters, notifyOnEnter: true, notifyOnExit: true,
    })),
    {
      identifier: REFRESH_REGION, ...center,
      radius: refreshRadius(center.latitude, center.longitude, watched),
      notifyOnEnter: false, notifyOnExit: true,
    },
  ]);
}

export async function stopWatching() {
  if (await Location.hasStartedGeofencingAsync(TASK)) await Location.stopGeofencingAsync(TASK);
  await update(async state => {
    for (const n of state.history.filter(h => h.fireAt > Date.now())) {
      await Notifications.cancelScheduledNotificationAsync(n.notificationId);
    }
    state.history = state.history.filter(h => h.fireAt <= Date.now());
  });
}

export async function hasPermissions(): Promise<boolean> {
  const [location, notifications] = await Promise.all([
    Location.getBackgroundPermissionsAsync(),
    Notifications.getPermissionsAsync(),
  ]);
  return location.status === 'granted' && notifications.status === 'granted';
}

export async function refreshRefillDates(): Promise<void> {
  try {
    const profiles = await listProfiles();
    // Empty in a background launch (no account loaded yet): keep what we have.
    if (!profiles.length) return;
    const countdowns = await readCountdowns();
    await update(state => {
      state.fillDates = profiles.map(p => {
        const c = countdowns.find(x => x.medication_name === p.medication_name);
        return parseFillDate(c?.last_fill_date);
      });
    });
  } catch { /* keep the last copy */ }
}

/** Bring the watched regions up to date. Safe to call often; never prompts. */
export async function syncGeofences(): Promise<void> {
  try {
    await refreshRefillDates();
    const state = await readState();
    if (!state.active || !state.enabled || !(await hasPermissions())) {
      await stopWatching();
      return;
    }
    const { coords } = (await Location.getLastKnownPositionAsync({ maxAge: 5 * 60 * 1000 }))
      ?? (await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced }));
    const here = { latitude: coords.latitude, longitude: coords.longitude };
    const stale = !state.center
      || Date.now() - state.fetchedAt > STALE_MS
      || distanceMeters(state.center.latitude, state.center.longitude, here.latitude, here.longitude) > 1000;

    if (stale) {
      const data = await api.post<{ config: NudgeConfig; pharmacies: NudgePharmacy[] }>(
        '/pharmacies/geofences', here);
      await update(s => {
        s.config = data.config;
        s.pharmacies = data.pharmacies.slice(0, MAX_PHARMACY_REGIONS);
        s.center = here;
        s.fetchedAt = Date.now();
        s.history = s.history.filter(n => Date.now() - n.fireAt < HISTORY_MS);
      });
    } else if (await Location.hasStartedGeofencingAsync(TASK)) {
      return; // re-registering would only replay events
    }
    const fresh = await readState();
    if (!fresh.config.enabled) await stopWatching();
    else await register(fresh);
  } catch (e) {
    if (__DEV__) console.warn('[nudge] sync failed', e);
  }
}

export async function flushQueuedEvents() {
  const queued = await update(state => state.queue.splice(0));
  queued.forEach(name => track(name));
}

export async function setActive(active: boolean) {
  await update(s => {
    s.active = active;
    if (!active) s.fillDates = [];
  });
  await syncGeofences();
}

export async function setEnabled(enabled: boolean) {
  await update(s => { s.enabled = enabled; });
  await syncGeofences();
}

/** "Wasn't there": counts against that pharmacy. */
export async function markWrongPlace(placeId: string) {
  await update(s => { s.wrongCounts[placeId] = (s.wrongCounts[placeId] ?? 0) + 1; });
}

/** Ask for notifications, then location while using, then always. */
export async function requestNudgePermissions(): Promise<void> {
  if (Platform.OS === 'android') {
    await Notifications.setNotificationChannelAsync('default', {
      name: 'default', importance: Notifications.AndroidImportance.DEFAULT,
    });
  }
  track('permission_prompted', 'notifications');
  const notifications = await Notifications.requestPermissionsAsync();
  track('permission', `notifications:${notifications.status}`);

  track('permission_prompted', 'location_while_using');
  const foreground = await Location.requestForegroundPermissionsAsync();
  track('permission', `location:${foreground.status}`);
  if (foreground.status !== 'granted') return;

  track('permission_prompted', 'location_always');
  const background = await Location.requestBackgroundPermissionsAsync();
  track('permission', `location_always:${background.status}`);
}

export async function configureNudgeCategory() {
  await Notifications.setNotificationCategoryAsync(CATEGORY, [
    { identifier: 'report', buttonTitle: 'Report', options: { opensAppToForeground: true } },
    { identifier: WRONG_PLACE_ACTION, buttonTitle: "Wasn't there", options: { opensAppToForeground: true } },
  ], { customDismissAction: true });
}

// Must be defined at module load: the OS can launch the app just to run it.
TaskManager.defineTask<{ eventType: Location.GeofencingEventType; region: Location.LocationRegion }>(
  TASK,
  async ({ data, error }) => {
    if (error || !data?.region.identifier) return;
    const { identifier } = data.region;
    const isExit = data.eventType === Location.GeofencingEventType.Exit;
    if (identifier === REFRESH_REGION) {
      if (isExit) await syncGeofences();
    } else if (isExit) {
      await exited(identifier);
    } else {
      await entered(identifier);
    }
  },
);

/** Show the explainer once, after the user has had some value from the app. */
export async function offerNudgeIfNew(): Promise<void> {
  try {
    const first = await update(state => {
      const show = state.enabled && !state.offered && state.config.enabled;
      if (show) state.offered = true;
      return show;
    });
    if (!first) return;
    if (await hasPermissions()) await syncGeofences();
    else if (navigationRef.isReady()) navigationRef.navigate('NudgeOptIn');
  } catch { /* never get in the way of the screen that asked */ }
}
