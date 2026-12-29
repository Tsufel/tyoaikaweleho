import type { StatsData } from '../../lib/api/types';
import { t, tn } from '../../lib/i18n';
import { formatDuration, formatMoney, fromIsoDate, isoWeek, weekdayOn, weekKey } from '../../lib/time';
import { formatRange, presetRange, type DateRange } from '../stats/ranges';

/** localStorage key: the ISO week key of the last week recapped ("2026-W44"). */
export const RECAP_KEY = 'weleho.recapWeek';

export interface RecapWeek {
  key: string;
  week: number;
  range: DateRange;
}

/** The whole ISO week before the one holding `today`. */
export function lastWeek(today: Date): RecapWeek {
  const range = presetRange('week', today, -1);
  const monday = fromIsoDate(range.start)!;
  return { key: weekKey(monday), week: isoWeek(monday)[1], range };
}

/** Browser storage can be missing or throw (private mode, blocked site data). */
export function readShownWeek(): string | null {
  try {
    return localStorage.getItem(RECAP_KEY);
  } catch {
    return null;
  }
}

export function writeShownWeek(key: string): void {
  try {
    localStorage.setItem(RECAP_KEY, key);
  } catch {
    // Not remembered: the recap may show once more, which is harmless.
  }
}

export interface RecapStat {
  label: string;
  value: string;
}

export interface Recap {
  title: string;
  range: string;
  stats: RecapStat[];
  /** One plain line under the figures, or '' for none. */
  note: string;
}

/** The card's text for one week of get_stats, or null when nothing was worked. */
export function buildRecap(week: RecapWeek, data: Pick<StatsData, 'totals' | 'longest'>, payRate: number): Recap | null {
  const { totals } = data;
  if (!(totals.shifts > 0) || !(totals.minutes > 0)) return null;
  const stats: RecapStat[] = [
    { label: t('Worked'), value: formatDuration(totals.minutes) },
    { label: t('Shifts'), value: String(totals.shifts) },
    { label: t('Days'), value: String(totals.worked_days) },
  ];
  if (payRate > 0) stats.push({ label: t('Earned'), value: formatMoney(totals.earnings) });
  const longest = data.longest;
  const note =
    longest && totals.shifts > 1
      ? t('Longest shift {time}, on {day}.', { time: formatDuration(longest.minutes), day: dayName(longest.entry.date) })
      : tn(totals.shifts, '1 shift done. Nice one.', '{n} shifts done. Nice one.');
  return { title: t('Week {n} in review', { n: week.week }), range: formatRange(week.range), stats, note };
}

function dayName(iso: string): string {
  const d = fromIsoDate(iso);
  return d ? weekdayOn(d) : iso;
}
