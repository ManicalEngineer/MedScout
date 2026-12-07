import { Platform } from 'react-native';
import Constants from 'expo-constants';
import * as Crypto from 'expo-crypto';
import * as SecureStore from 'expo-secure-store';
import { api } from '../api/client';
import { getActiveProfile } from '../storage/medicationProfiles';

// First-party analytics. Everything here is fire-and-forget: it must never
// block or break the screen that calls it.

export type EventName =
  | 'app_open' | 'signed_in' | 'search' | 'result_viewed' | 'call_started'
  | 'report_started' | 'report_completed' | 'permission' | 'permission_prompted'
  | 'nudge_scheduled' | 'nudge_cancelled' | 'nudge_tapped' | 'nudge_dismissed'
  | 'nudge_wrong_place' | 'nudge_report_time';

const INSTALL_KEY = 'metrics_install_id';
const SEARCH_THROTTLE_MS = 30 * 60 * 1000;

let installId: Promise<string> | null = null;
let lastSearchAt = 0;

// A random ID for this install, unrelated to the account.
function getInstallId(): Promise<string> {
  installId ??= (async () => {
    const saved = await SecureStore.getItemAsync(INSTALL_KEY);
    if (saved) return saved;
    const id = Crypto.randomUUID();
    await SecureStore.setItemAsync(INSTALL_KEY, id);
    return id;
  })();
  return installId;
}

export function track(name: EventName, value = ''): void {
  getInstallId()
    .then(install_id => api.post<void>('/analytics/events', {
      install_id,
      name,
      value,
      platform: Platform.OS,
      app_version: Constants.expoConfig?.version ?? '',
    }))
    .catch(() => {});
}

/** One pharmacy search with a known location. Counted at most once per half
 * hour, since screens reload every time they get focus. */
export function trackSearch(lat: number, lng: number, zipCode?: string): void {
  if (Date.now() - lastSearchAt < SEARCH_THROTTLE_MS) return;
  lastSearchAt = Date.now();
  track('search');
  getActiveProfile()
    .catch(() => null)
    .then(profile => api.post<void>('/analytics/search', {
      latitude: lat,
      longitude: lng,
      medication_name: profile?.medication_name ?? '',
      strength: profile?.strength ?? '',
      zip_code: zipCode && /^\d{5}$/.test(zipCode) ? zipCode : undefined,
    }))
    .catch(() => {});
}
