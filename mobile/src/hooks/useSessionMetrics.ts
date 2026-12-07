import { useEffect, useRef } from 'react';
import { AppState } from 'react-native';
import * as Location from 'expo-location';
import { track } from '../services/metrics';

// Back within this long counts as the same session (e.g. a pharmacy call).
const SESSION_GAP_MS = 30 * 60 * 1000;

async function reportPermissions() {
  try {
    const location = await Location.getForegroundPermissionsAsync();
    track('permission', `location:${location.status}`);
  } catch { /* ignore */ }
  try {
    // Lazy require, same reason as services/pushNotifications.ts.
    const { status } = await require('expo-notifications').getPermissionsAsync();
    track('permission', `notifications:${status}`);
  } catch { /* ignore */ }
}

/** app_open once per session, with the current permission states. Reads
 * permissions only; never prompts. */
export function useSessionMetrics(signedIn: boolean) {
  const leftAtRef = useRef<number | null>(null);

  useEffect(() => {
    if (!signedIn) return;
    const open = () => {
      track('app_open');
      reportPermissions();
    };
    track('signed_in');
    open();
    const sub = AppState.addEventListener('change', next => {
      if (next === 'background') {
        leftAtRef.current = Date.now();
      } else if (next === 'active' && leftAtRef.current) {
        if (Date.now() - leftAtRef.current > SESSION_GAP_MS) open();
        leftAtRef.current = null;
      }
    });
    return () => sub.remove();
  }, [signedIn]);
}
