// Refill countdowns and their reminder, a notification scheduled on the phone.
import * as Notifications from 'expo-notifications';
import { editCountdown, newCountdown, readCountdowns, removeCountdown } from '../storage/refillCountdowns';
import { isValidDate, RefillCountdown, reminderTime, withDerived } from './refillLogic';
import { refreshRefillDates } from './nudge';

export type { RefillCountdown };

const ID_PREFIX = 'refill-';

export async function listRefillCountdowns(): Promise<RefillCountdown[]> {
  return (await readCountdowns()).map(c => withDerived(c, Date.now()));
}

export async function getRefillCountdown(medicationName: string): Promise<RefillCountdown> {
  const all = await listRefillCountdowns();
  return all.find(c => c.medication_name === medicationName) ?? newCountdown(medicationName);
}

async function schedule(medicationName: string): Promise<void> {
  const identifier = ID_PREFIX + medicationName;
  await Notifications.cancelScheduledNotificationAsync(identifier);
  if ((await Notifications.getPermissionsAsync()).status !== 'granted') return;
  let at: number | null = null;
  await editCountdown(medicationName, c => {
    at = reminderTime(c, Date.now());
    if (at !== null) {
      c.reminder_fill = c.last_fill_date;
      c.reminder_at = at;
    }
  });
  if (at === null) return;
  await Notifications.scheduleNotificationAsync({
    identifier,
    content: {
      title: 'Time to start hunting',
      body: `Your ${medicationName} refill window is open. Find a pharmacy with stock.`,
      data: { type: 'refill_reminder' },
    },
    trigger: { type: Notifications.SchedulableTriggerInputTypes.DATE, date: at },
  });
}

export async function updateRefillCountdown(
  medicationName: string, body: { last_fill_date?: string; days_supply?: number },
): Promise<void> {
  if (body.last_fill_date !== undefined && !isValidDate(body.last_fill_date)) {
    throw new Error('Enter the date as YYYY-MM-DD.');
  }
  if (body.days_supply !== undefined && !(body.days_supply > 0 && body.days_supply <= 365)) {
    throw new Error('Days supply must be between 1 and 365.');
  }
  await editCountdown(medicationName, c => {
    if (body.last_fill_date !== undefined) c.last_fill_date = body.last_fill_date;
    if (body.days_supply !== undefined) c.days_supply = body.days_supply;
  });
  // Entering a fill date is the moment to ask, if we never have.
  if (body.last_fill_date && (await Notifications.getPermissionsAsync()).status === 'undetermined') {
    await Notifications.requestPermissionsAsync();
  }
  await schedule(medicationName).catch(() => {});
  await refreshRefillDates(); // the pharmacy reminder reads these
}

export async function deleteRefillCountdown(medicationName: string): Promise<void> {
  await Notifications.cancelScheduledNotificationAsync(ID_PREFIX + medicationName);
  await removeCountdown(medicationName);
  await refreshRefillDates();
}

export async function syncRefillReminders(): Promise<void> {
  for (const c of await readCountdowns()) await schedule(c.medication_name);
}

/** On sign-out, so the next person on this phone isn't reminded. */
export async function cancelRefillReminders(): Promise<void> {
  for (const n of await Notifications.getAllScheduledNotificationsAsync()) {
    if (n.identifier.startsWith(ID_PREFIX)) {
      await Notifications.cancelScheduledNotificationAsync(n.identifier);
    }
  }
}
