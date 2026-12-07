// Refill countdowns live on-device only, per account, like medication profiles.
import * as SecureStore from 'expo-secure-store';
import { deleteServerRefillCountdowns, listServerRefillCountdowns } from '../api/users';
import { StoredCountdown } from '../services/refillLogic';
import { getActiveUserId } from './medicationProfiles';

interface Saved {
  migrated: boolean; // server copy imported and deleted
  items: StoredCountdown[];
}

let chain: Promise<unknown> = Promise.resolve();

/** Runs one read-modify-write at a time, importing the server copy first. */
function withSaved<T>(fn: (items: StoredCountdown[]) => T): Promise<T | undefined> {
  const run = chain.then(async () => {
    const userId = getActiveUserId();
    if (userId === null) return undefined;
    const key = `refill_countdowns_${userId}`;
    const raw = await SecureStore.getItemAsync(key);
    const saved: Saved = raw ? JSON.parse(raw) : { migrated: false, items: [] };
    if (!saved.migrated) await importFromServer(key, saved);
    const result = fn(saved.items);
    await SecureStore.setItemAsync(key, JSON.stringify(saved));
    return result;
  });
  chain = run.catch(() => {});
  return run;
}

/** Versions before this one stored countdowns on the server. Copy them down,
 * then delete them there. Retries on a later call if either step fails. */
async function importFromServer(key: string, saved: Saved): Promise<void> {
  try {
    for (const c of await listServerRefillCountdowns()) {
      if (saved.items.some(i => i.medication_name === c.medication_name)) continue;
      saved.items.push({
        medication_name: c.medication_name,
        last_fill_date: c.last_fill_date ?? undefined,
        days_supply: c.days_supply,
        lead_time_days: c.lead_time_days,
        push_notifications_enabled: c.push_notifications_enabled,
      });
    }
    // Save before deleting, so the only copy is never in memory alone.
    await SecureStore.setItemAsync(key, JSON.stringify(saved));
    await deleteServerRefillCountdowns();
    saved.migrated = true;
  } catch { /* offline: use what's here */ }
}

export function newCountdown(medicationName: string): StoredCountdown {
  return { medication_name: medicationName, days_supply: 30, lead_time_days: 7, push_notifications_enabled: true };
}

export async function readCountdowns(): Promise<StoredCountdown[]> {
  return (await withSaved(items => items.map(i => ({ ...i })))) ?? [];
}

/** Change one medication's countdown, creating it if needed. */
export async function editCountdown(
  medicationName: string, change: (c: StoredCountdown) => void,
): Promise<void> {
  await withSaved(items => {
    let item = items.find(i => i.medication_name === medicationName);
    if (!item) items.push(item = newCountdown(medicationName));
    change(item);
  });
}

export async function removeCountdown(medicationName: string): Promise<void> {
  await withSaved(items => {
    const at = items.findIndex(i => i.medication_name === medicationName);
    if (at >= 0) items.splice(at, 1);
  });
}
