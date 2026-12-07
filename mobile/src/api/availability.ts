import { api } from './client';
import type { EarnedBadge } from './gamification';

export function submitReport(body: {
  pharmacy_name: string;
  pharmacy_address?: string;
  latitude: number;
  longitude: number;
  medication_name: string;
  strength: string;
  status: 'in_stock' | 'out_of_stock';
  entry_method: 'nudge';
}) {
  return api.post<{ id: number; new_badges?: EarnedBadge[] }>('/availability/report', body);
}

export interface ShortageStatus {
  medication_name: string;
  status: 'available' | 'limited' | 'unavailable';
  detail?: string;
  source: string;
  updated_at: string;
}

/** National shortage status for a medication brand (openFDA-sourced, not
 * pharmacy-specific). Returns null if nothing's been ingested for it yet. */
export function getShortageStatus(medicationName: string) {
  return api.get<ShortageStatus | null>(
    `/availability/shortage-status?medication_name=${encodeURIComponent(medicationName)}`
  );
}

export type FlagReason = 'wrong_or_outdated' | 'spam' | 'abusive';

/** Flag a community report. It's hidden for the caller right away, and for everyone at 3 flags from different users. */
export function flagReport(reportId: number, reason: FlagReason) {
  return api.post<{ flagged: boolean; hidden: boolean }>(`/availability/reports/${reportId}/flag`, { reason });
}
