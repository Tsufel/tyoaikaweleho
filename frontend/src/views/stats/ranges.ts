import type { Granularity } from '../../lib/api/types';
import { finnish, t, upperFirst } from '../../lib/i18n';
import { MONTHS, dayMonth, fromIsoDate, monthLabel, monthLabelIn, toIsoDate } from '../../lib/time';

export type Preset = 'week' | 'month' | 'quarter' | 'year' | 'all' | 'custom';

export interface DateRange {
  start: string;
  end: string;
}

export const PRESETS: { value: Preset; label: string }[] = [
  { value: 'week', label: t('This week') },
  { value: 'month', label: t('This month') },
  { value: 'quarter', label: t('Last 3 months') },
  { value: 'year', label: t('This year') },
  { value: 'all', label: t('All time') },
  { value: 'custom', label: t('Custom') },
];

export const GRANULARITIES: { value: Granularity; label: string }[] = [
  { value: 'day', label: t('Day') },
  { value: 'week', label: t('Week') },
  { value: 'month', label: t('Month') },
];

/** get_stats rejects longer ranges (contract §5). */
export const MAX_RANGE_DAYS = 3700;
/** Above these spans a granularity would draw too many bars to read. */
const MAX_BUCKETS_DAYS: Record<Granularity, number> = { day: 93, week: 742, month: Infinity };

const DAY_MS = 86_400_000;

function ymd(y: number, m: number, d: number): string {
  return toIsoDate(new Date(y, m, d));
}

/** Calendar days in [start, end], inclusive (DST-safe). */
export function spanDays(r: DateRange): number {
  const a = fromIsoDate(r.start);
  const b = fromIsoDate(r.end);
  if (!a || !b) return 0;
  const ua = Date.UTC(a.getFullYear(), a.getMonth(), a.getDate());
  const ub = Date.UTC(b.getFullYear(), b.getMonth(), b.getDate());
  return Math.round((ub - ua) / DAY_MS) + 1;
}

export function addDays(iso: string, n: number): string {
  const d = fromIsoDate(iso)!;
  return toIsoDate(new Date(d.getFullYear(), d.getMonth(), d.getDate() + n));
}

/**
 * Range for a preset, `offset` periods away from the one containing `today`
 * (−1 = previous). Periods are whole: the current week/month/year includes
 * days still ahead, which stay zero.
 */
export function presetRange(preset: Exclude<Preset, 'all' | 'custom'>, today: Date, offset = 0): DateRange {
  const y = today.getFullYear();
  const m = today.getMonth();
  const d = today.getDate();
  switch (preset) {
    case 'week': {
      const monday = d - ((today.getDay() + 6) % 7) + offset * 7;
      return { start: ymd(y, m, monday), end: ymd(y, m, monday + 6) };
    }
    case 'month':
      return { start: ymd(y, m + offset, 1), end: ymd(y, m + offset + 1, 0) };
    case 'quarter':
      return { start: ymd(y, m - 2 + offset * 3, 1), end: ymd(y, m + 1 + offset * 3, 0) };
    case 'year':
      return { start: ymd(y + offset, 0, 1), end: ymd(y + offset, 11, 31) };
  }
}

/**
 * The offset that shows on `today` the period `offset` was on `then`: a month
 * the user went to stays put when a new one begins. 0 is the current period,
 * whichever that is. "Last 3 months" ends in any month, so for that one count
 * the range from `then` instead.
 */
export function keepOffset(preset: Preset, offset: number, then: Date, today: Date): number {
  if (offset === 0) return 0;
  const years = today.getFullYear() - then.getFullYear();
  switch (preset) {
    case 'week': {
      const monday = (d: Date) => +fromIsoDate(presetRange('week', d).start)!;
      return offset - Math.round((monday(today) - monday(then)) / (7 * DAY_MS));
    }
    case 'month':
      return offset - (years * 12 + today.getMonth() - then.getMonth());
    case 'year':
      return offset - years;
    default:
      return offset;
  }
}

/**
 * Every stored shift: from the first one to today (or a later-dated shift),
 * clamped to what get_stats accepts. Just today when there are none.
 */
export function allTimeRange(span: { first: string | null; last: string | null }, today: Date): DateRange {
  const now = toIsoDate(today);
  const end = span.last && span.last > now ? span.last : now;
  const start = span.first && span.first < end ? span.first : end;
  const earliest = addDays(end, 1 - MAX_RANGE_DAYS);
  return { start: start < earliest ? earliest : start, end };
}

/** Custom ranges step by their own length. */
export function shiftRange(r: DateRange, direction: -1 | 1): DateRange {
  const n = spanDays(r) * direction;
  return { start: addDays(r.start, n), end: addDays(r.end, n) };
}

export function granularityAllowed(g: Granularity, r: DateRange): boolean {
  return spanDays(r) <= MAX_BUCKETS_DAYS[g];
}

export function defaultGranularity(preset: Preset, r: DateRange): Granularity {
  if (preset === 'week' || preset === 'month') return 'day';
  if (preset === 'quarter') return 'week';
  if (preset === 'year') return 'month';
  const n = spanDays(r);
  return n <= 45 ? 'day' : n <= 200 ? 'week' : 'month';
}

/** Keep the chosen granularity when it still fits, else fall back. */
export function fitGranularity(g: Granularity, preset: Preset, r: DateRange): Granularity {
  if (granularityAllowed(g, r)) return g;
  const d = defaultGranularity(preset, r);
  return granularityAllowed(d, r) ? d : 'month';
}

/** Error text for a custom range, or null when it can be fetched. */
export function validateRange(r: DateRange): string | null {
  const a = fromIsoDate(r.start);
  const b = fromIsoDate(r.end);
  if (!a || !b) return t('Pick a start and an end date.');
  if (b < a) return t('Pick an end date on or after the start date.');
  if (spanDays(r) > MAX_RANGE_DAYS) return t('Pick a range of ten years or less.');
  return null;
}

/** "26 Oct – 1 Nov 2026", "1 Oct – 31 Dec 2026", "29 Dec 2025 – 4 Jan 2026", "29 Oct 2026";
 *  "26.10.–1.11.2026" */
export function formatRange(r: DateRange): string {
  const a = fromIsoDate(r.start);
  const b = fromIsoDate(r.end);
  if (!a || !b) return '';
  if (r.start === r.end) return dayMonth(a, true);
  return `${dayMonth(a, a.getFullYear() !== b.getFullYear())}${finnish ? '–' : ' – '}${dayMonth(b, true)}`;
}

/** Heading for the period: "This week", "Last month", "October 2026", … */
export function periodTitle(preset: Preset, offset: number, r: DateRange): string {
  const a = fromIsoDate(r.start);
  if (preset === 'all') return t('All time');
  if (preset === 'custom' || !a) return t('Custom range');
  if (offset === 0) return PRESETS.find((p) => p.value === preset)!.label;
  if (offset === -1) {
    if (preset === 'week') return t('Last week');
    if (preset === 'month') return t('Last month');
    if (preset === 'year') return t('Last year');
  }
  if (preset === 'month') return upperFirst(monthLabel(a.getFullYear(), a.getMonth() + 1));
  if (preset === 'year') return String(a.getFullYear());
  return preset === 'week' ? t('Week') : t('3 months');
}

export interface PreviousPeriod {
  range: DateRange;
  /** Legend and tooltip: "Last week", "October", "2025". */
  name: string;
  /** In a sentence: "ahead of last week", "ahead of October". In Finnish the "when" form
   *  that follows "kuin": "viime viikolla", "lokakuussa". */
  phrase: string;
}

/** The period just before `r`, to compare against; null for All time. */
export function previousPeriod(preset: Preset, offset: number, r: DateRange): PreviousPeriod | null {
  if (preset === 'all') return null;
  if (preset === 'custom') return { range: shiftRange(r, -1), name: t('Period before'), phrase: t('the period before') };
  const end = fromIsoDate(r.end);
  if (!end) return null;
  // anchored on the end date: "Last 3 months" ends in the month it is named after
  const range = presetRange(preset, end, -1);
  const a = fromIsoDate(range.start)!;
  switch (preset) {
    case 'week':
      return offset === 0
        ? { range, name: t('Last week'), phrase: t('last week') }
        : { range, name: t('Week before'), phrase: t('the week before') };
    case 'month': {
      const year = a.getFullYear();
      const month = a.getMonth() + 1;
      const name = year === end.getFullYear() ? MONTHS[month - 1] : monthLabel(year, month);
      if (!finnish) return { range, name, phrase: name };
      const inMonth = monthLabelIn(year, month);
      return { range, name: upperFirst(name), phrase: year === end.getFullYear() ? inMonth.split(' ')[0] : inMonth };
    }
    case 'quarter':
      return { range, name: t('3 months before'), phrase: t('the 3 months before') };
    case 'year':
      return { range, name: String(a.getFullYear()), phrase: t('{year}##when', { year: a.getFullYear() }) };
  }
}

/** "30 Nov" */
export function shortDate(iso: string): string {
  const d = fromIsoDate(iso);
  return d ? dayMonth(d) : iso;
}
