// Pure rules for the pharmacy report reminder: no React Native imports, so they
// can be exercised on their own.

export interface NudgeConfig {
  enabled: boolean;
  dwell_seconds: number;
  radius_meters: number;
  cooldown_days: number;
  refill_quiet_days: number;
  quiet_start: number;
  quiet_end: number;
}

export interface NudgePharmacy {
  place_id: string;
  name: string;
  address: string;
  latitude: number;
  longitude: number;
}

/** A reminder that is scheduled (fireAt in the future) or has fired. */
export interface Nudge {
  notificationId: string;
  placeId: string;
  fireAt: number;
}

export const DEFAULT_CONFIG: NudgeConfig = {
  enabled: true, dwell_seconds: 180, radius_meters: 125,
  cooldown_days: 7, refill_quiet_days: 23, quiet_start: 21, quiet_end: 8,
};

export const MAX_PHARMACY_REGIONS = 19; // iOS allows 20; one is the refresh circle
export const MUTE_AFTER_WRONG = 2;      // "Wasn't there" this often mutes a pharmacy
const DAY_MS = 24 * 60 * 60 * 1000;

export function inQuietHours(at: number, config: NudgeConfig): boolean {
  const hour = new Date(at).getHours();
  const { quiet_start: start, quiet_end: end } = config;
  if (start === end) return false;
  return start < end ? hour >= start && hour < end : hour >= start || hour < end;
}

/** A 'YYYY-MM-DD' fill date as local midnight, or null if none was entered. */
export function parseFillDate(date: string | undefined): number | null {
  if (!date) return null;
  const [y, m, d] = date.split('-').map(Number);
  const at = new Date(y, m - 1, d).getTime();
  return Number.isNaN(at) ? null : at;
}

/** False only when every tracked medication is known to have been filled recently. */
export function dueForRefill(fillDates: (number | null)[], at: number, config: NudgeConfig): boolean {
  if (!fillDates.length) return true;
  // Rounded, so a daylight-saving change doesn't cost a day.
  const day = new Date(at).setHours(0, 0, 0, 0);
  return fillDates.some(f => f === null || Math.round((day - f) / DAY_MS) >= config.refill_quiet_days);
}

/** Whether entering this pharmacy now should schedule a reminder. */
export function shouldSchedule(
  placeId: string, now: number, config: NudgeConfig,
  history: Nudge[], wrongCounts: Record<string, number>, fillDates: (number | null)[] = [],
): boolean {
  if (!config.enabled || (wrongCounts[placeId] ?? 0) >= MUTE_AFTER_WRONG) return false;
  const fireAt = now + config.dwell_seconds * 1000;
  if (inQuietHours(fireAt, config)) return false;
  if (!dueForRefill(fillDates, fireAt, config)) return false;
  // One at a time, so neighbouring pharmacies don't each send one.
  if (history.some(n => n.fireAt > now)) return false;
  return !history.some(n => n.placeId === placeId && fireAt - n.fireAt < config.cooldown_days * DAY_MS);
}

export function distanceMeters(aLat: number, aLng: number, bLat: number, bLng: number): number {
  const rad = Math.PI / 180;
  const h = Math.sin((bLat - aLat) * rad / 2) ** 2
    + Math.cos(aLat * rad) * Math.cos(bLat * rad) * Math.sin((bLng - aLng) * rad / 2) ** 2;
  return 2 * 6371000 * Math.asin(Math.sqrt(h));
}

/** Radius of the circle whose exit means "fetch a new list": about as far as
 * the farthest watched pharmacy, within sensible bounds. */
export function refreshRadius(lat: number, lng: number, pharmacies: NudgePharmacy[]): number {
  const farthest = Math.max(0, ...pharmacies.map(p => distanceMeters(lat, lng, p.latitude, p.longitude)));
  return Math.min(Math.max(farthest * 0.75, 1000), 5000);
}

export function reportTimeBucket(ms: number): string {
  if (ms < 5 * 60 * 1000) return 'under_five_min';
  if (ms < 30 * 60 * 1000) return 'under_thirty_min';
  if (ms < 2 * 60 * 60 * 1000) return 'under_two_hours';
  return 'over_two_hours';
}
