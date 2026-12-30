import { get, writable } from 'svelte/store';
import type { IsoDate, MonthData } from '../../lib/api/types';
import { t, tn } from '../../lib/i18n';
import { askYesNo } from '../../lib/stores/confirm';
import { fromIsoDate, weekdayDate } from '../../lib/time';

// Workdays without a shift (MonthData.missing_days): the line above the table
// and the question before an export.

/** localStorage key: JSON list of the months the line is hidden for ("2026-12"). */
export const HIDDEN_KEY = 'weleho.missingHidden';
const HIDDEN_MAX = 24;
/** Buttons on the line before "+n more". */
export const SHOWN_DAYS = 5;
/** Dates in the export question before "…". */
const ASKED_DAYS = 8;

type Month = { year: number; month: number };
const key = (m: Month) => `${m.year}-${String(m.month).padStart(2, '0')}`;

export function readHidden(): string[] {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(HIDDEN_KEY) ?? '[]');
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : [];
  } catch {
    return [];
  }
}

export const hiddenMonths = writable<string[]>(readHidden());

export function hideMonth(m: Month) {
  const next = [...get(hiddenMonths).filter((k) => k !== key(m)), key(m)].slice(-HIDDEN_MAX);
  hiddenMonths.set(next);
  try {
    localStorage.setItem(HIDDEN_KEY, JSON.stringify(next));
  } catch {
    // no storage: hidden until the app closes
  }
}

/** The days to point out in `m`: none in a hidden month. */
export function openDays(m: Pick<MonthData, 'year' | 'month' | 'missing_days'> | null, hidden: string[]): IsoDate[] {
  return m && !hidden.includes(key(m)) ? (m.missing_days ?? []) : [];
}

/** 'Tue 8 Dec', 'ti 8.12.' */
export function missingDayText(iso: IsoDate): string {
  const d = fromIsoDate(iso);
  return d ? weekdayDate(d) : iso;
}

/** True when the month may be exported: nothing to point out, or the user
 *  exports it anyway. */
export async function askAboutMissing(m: MonthData | null): Promise<boolean> {
  const days = openDays(m, get(hiddenMonths));
  if (!days.length) return true;
  const list = days.slice(0, ASKED_DAYS).map(missingDayText).join(', ') + (days.length > ASKED_DAYS ? ', …' : '');
  // a Finnish date and "…" end the sentence by themselves
  const message = tn(days.length, 'Nothing is saved for {days}. Export anyway?##day', 'Nothing is saved for {days}. Export anyway?', { days: list }).replace(/([.…])\.(?=\s)/, '$1');
  return askYesNo(tn(days.length, 'Day without a shift', 'Days without a shift'), message, { yes: t('Export anyway'), no: t('Cancel') });
}
