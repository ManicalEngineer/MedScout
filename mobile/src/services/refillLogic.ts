// Pure refill-countdown math, kept free of native imports.

export interface StoredCountdown {
  medication_name: string;
  last_fill_date?: string; // YYYY-MM-DD
  days_supply: number;
  lead_time_days: number;
  push_notifications_enabled: boolean;
  reminder_fill?: string; // fill date the reminder below was set for
  reminder_at?: number;
}

export interface RefillCountdown extends StoredCountdown {
  days_remaining?: number;
  run_out_date?: string;
  hunt_start_date?: string;
}

export const REMINDER_HOUR = 9;
const DAY_MS = 86400000;

function dayNumber(date: string): number | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date);
  if (!match) return null;
  const ms = Date.UTC(+match[1], +match[2] - 1, +match[3]);
  return new Date(ms).toISOString().slice(0, 10) === date ? ms / DAY_MS : null;
}

export const isValidDate = (date: string) => dayNumber(date) !== null;

const dateString = (day: number) => new Date(day * DAY_MS).toISOString().slice(0, 10);

export function localDate(at: number): string {
  const d = new Date(at);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function withDerived(c: StoredCountdown, now: number): RefillCountdown {
  const filled = c.last_fill_date ? dayNumber(c.last_fill_date) : null;
  if (filled === null) return c;
  const runOut = filled + c.days_supply;
  return {
    ...c,
    days_remaining: runOut - dayNumber(localDate(now))!,
    run_out_date: dateString(runOut),
    hunt_start_date: dateString(runOut - c.lead_time_days),
  };
}

/** When to remind, or null for no reminder. One reminder per fill: 9am on the
 * day the hunt window opens, or the next 9am if that has already passed. */
export function reminderTime(c: StoredCountdown, now: number): number | null {
  const start = withDerived(c, now).hunt_start_date;
  if (!c.push_notifications_enabled || !start) return null;
  const [y, m, d] = start.split('-').map(Number);
  const due = new Date(y, m - 1, d, REMINDER_HOUR).getTime();
  const sameFill = c.reminder_fill === c.last_fill_date && c.reminder_at !== undefined;
  if (sameFill && c.reminder_at! <= now) return null; // already reminded
  if (due > now) return due;
  if (sameFill) return c.reminder_at!;
  const next = new Date(now);
  next.setHours(REMINDER_HOUR, 0, 0, 0);
  if (next.getTime() <= now) next.setDate(next.getDate() + 1);
  return next.getTime();
}
