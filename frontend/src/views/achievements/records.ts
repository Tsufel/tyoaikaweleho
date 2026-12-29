// The Hall of fame tiles (RecordsPanel) from get_records (docs/V2_UI_API.md §10.3).

import type { RecordsData } from '../../lib/api/types';
import { t, tn, upperFirst } from '../../lib/i18n';
import { formatDuration, monthLabel } from '../../lib/time';
import { shortDate } from './tiers';

export interface RecordTile {
  label: string;
  value: string;
  sub: string;
}

const weekText = (key: string, start: string) =>
  t('Week {n}, from {date}', { n: Number(key.split('-W')[1] ?? key), date: shortDate(start) });

/** One tile per record that exists, in a fixed order; none before the first shift. */
export function recordTiles(r: RecordsData): RecordTile[] {
  const out: RecordTile[] = [];
  const add = (label: string, value: string, sub = '') => out.push({ label, value, sub });
  if (r.longest_shift) {
    const e = r.longest_shift.entry;
    add(t('Longest shift'), formatDuration(r.longest_shift.minutes), [shortDate(e.date), e.job_shift].filter(Boolean).join(' · '));
  }
  if (r.best_day) add(t('Best day'), formatDuration(r.best_day.minutes), shortDate(r.best_day.date));
  if (r.best_week) {
    add(t('Best week'), formatDuration(r.best_week.minutes), weekText(r.best_week.key, r.best_week.start));
  }
  if (r.best_month) {
    const [y, m] = r.best_month.key.split('-').map(Number);
    add(t('Best month'), formatDuration(r.best_month.minutes), y && m ? upperFirst(monthLabel(y, m)) : r.best_month.key);
  }
  if (r.most_shifts_week && r.most_shifts_week.shifts > 1) {
    add(t('Busiest week'), tn(r.most_shifts_week.shifts, '1 shift', '{n} shifts'), weekText(r.most_shifts_week.key, r.most_shifts_week.start));
  }
  if (r.earliest_start) add(t('Earliest start'), r.earliest_start.time, shortDate(r.earliest_start.entry.date));
  if (r.latest_finish) {
    const f = r.latest_finish;
    add(t('Latest finish'), f.next_day ? `${f.time} +1` : f.time, f.next_day ? t('{date}, next morning', { date: shortDate(f.entry.date) }) : shortDate(f.entry.date));
  }
  if (r.streak.best > 0) {
    add(t('Best streak'), tn(r.streak.best, '1 workday', '{n} workdays'),
      r.streak.current > 0 ? t('{n} in a row now', { n: r.streak.current }) : t('At target, in a row'));
  }
  if (r.first_shift_date && r.days_since_first !== null) {
    add(t('With Weleho since'), shortDate(r.first_shift_date),
      `${tn(r.days_since_first, '1 day', '{n} days')}, ${tn(r.total_shifts, '1 shift', '{n} shifts')}`);
  }
  return out;
}
