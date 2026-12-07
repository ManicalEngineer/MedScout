import { useEffect } from 'react';
import { Alert, AppState } from 'react-native';
import * as Notifications from 'expo-notifications';
import { navigationRef } from '../navigation/navigationRef';
import * as nudge from '../services/nudge';
import { track } from '../services/metrics';

/** Keeps the geofences current and handles taps on the reminder. `ready` means
 * signed in and past onboarding, so the report screen exists. */
export function useNudge(signedIn: boolean, ready: boolean) {
  useEffect(() => {
    // Turning off happens in AuthContext on a real sign-out: "not signed in"
    // here can also just mean a background launch with no network.
    if (!signedIn) return;
    nudge.setActive(true).catch(() => {});
    nudge.configureNudgeCategory().catch(() => {});
    nudge.flushQueuedEvents().catch(() => {});
    const sub = AppState.addEventListener('change', next => {
      if (next !== 'active') return;
      nudge.syncGeofences();
      nudge.flushQueuedEvents().catch(() => {});
    });
    return () => sub.remove();
  }, [signedIn]);

  // Also covers a tap that launched the app from closed.
  const response = Notifications.useLastNotificationResponse();
  useEffect(() => {
    const data = response?.notification.request.content.data;
    if (!ready || !response || data?.type !== 'nudge') return;
    const pharmacy = data.pharmacy as { place_id: string; name: string; address: string; latitude: number; longitude: number };
    Notifications.clearLastNotificationResponseAsync().catch(() => {});

    if (response.actionIdentifier === nudge.WRONG_PLACE_ACTION) {
      track('nudge_wrong_place');
      nudge.markWrongPlace(pharmacy.place_id).catch(() => {});
      Alert.alert('Got it', 'Thanks. That helps us get the reminders right.');
    } else if (response.actionIdentifier === 'expo.modules.notifications.actions.DISMISS'
      || response.actionIdentifier.includes('Dismiss')) {
      track('nudge_dismissed');
    } else {
      track('nudge_tapped');
      const open = () => {
        if (navigationRef.isReady()) navigationRef.navigate('NudgeReport', { pharmacy, firedAt: data.fireAt as number });
        else setTimeout(open, 200);
      };
      open();
    }
  }, [ready, response]);
}
