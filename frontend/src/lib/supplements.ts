import type { PayRateRow, Supplement, WorkEntry } from './api/types';
import { rangeText } from './absences';
import { holidayName } from './holidays';
import { rateOn } from './pay';
import { entryMinutes, fromIsoDate, parsePayRate, parseTimeInput, toIsoDate, WEEKDAYS_SHORT } from './time';

// Settings → Supplements: extra pay by time of day, weekday and public
// holiday. Python (utils.PayRates.extra) does the real sums; this twin serves
// the Timer's live earnings, Settings and the dev mock. Both are checked
// against tests/fixtures/supplements.json.

/** storage.SUPPLEMENTS_MAX */
export const SUPPLEMENTS_MAX = 20;
/** storage.SUPPLEMENT_NAME_MAX */
export const SUPPLEMENT_NAME_MAX = 40;
/** storage.SUPPLEMENT_AMOUNT_MAX */
export const SUPPLEMENT_AMOUNT_MAX = { eur: 1000, percent: 500 } as const;
/** The day of a rule that stands for the public holidays. */
export const PUBLIC_HOLIDAYS = 7;

const DAY = 24 * 60;
const clock = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));

/** A stretch of work: clock minutes from `day`'s midnight, and how much of it is paid. */
export interface Worked {
  day: Date;
  start: number;
  gross: number;
  net: number;
}

/** The euros `rules` add to `w` when its own rate is `rate`. Rules add up, and
 *  each goes by the date its window starts on, so a night shift gets the next
 *  day's rules after midnight. When an unpaid break was isn't known, so it's
 *  shared out evenly. */
export function supplementFor(rules: readonly Supplement[], rate: number, w: Worked): number {
  if (!rules.length || !(w.gross > 0)) return 0;
  const end = w.start + w.gross;
  const lastDay = Math.floor(end / DAY); // past 1 only for a timer left running
  const days = new Map<number, { iso: string; weekday: number; holiday: boolean }>();
  const dayAt = (ahead: number) => {
    let d = days.get(ahead);
    if (!d) {
      const at = new Date(w.day.getFullYear(), w.day.getMonth(), w.day.getDate() + ahead);
      d = { iso: toIsoDate(at), weekday: (at.getDay() + 6) % 7, holiday: holidayName(at) !== null };
      days.set(ahead, d);
    }
    return d;
  };
  let total = 0;
  for (const rule of rules) {
    const lo = clock(rule.from);
    // the same time at both ends is 24 hours
    const hi = lo + ((clock(rule.to) - lo + DAY) % DAY || DAY);
    let minutes = 0;
    // from -1: the day before's window can run into this one
    for (let ahead = -1; ahead <= lastDay; ahead++) {
      const shared = Math.min(hi + ahead * DAY, end) - Math.max(lo + ahead * DAY, w.start);
      if (shared <= 0) continue;
      const { iso, weekday, holiday } = dayAt(ahead);
      if (iso < rule.since || (rule.until !== null && iso > rule.until)) continue;
      if (rule.days.includes(weekday) || (holiday && rule.days.includes(PUBLIC_HOLIDAYS))) minutes += shared;
    }
    if (!minutes) continue;
    const perHour = rule.unit === 'eur' ? rule.amount : (rate * rule.amount) / 100;
    total += ((minutes * w.net) / w.gross / 60) * perHour;
  }
  return total;
}

/** PayRates.extra: what the supplements add to an entry, not rounded; 0 for an
 *  open or unreadable one. */
export function supplementOf(
  rules: readonly Supplement[],
  rates: readonly PayRateRow[],
  e: Pick<WorkEntry, 'date' | 'time_in' | 'time_out' | 'break_minutes'>,
): number {
  if (!rules.length) return 0;
  const day = fromIsoDate(e.date);
  const timeIn = parseTimeInput(e.time_in);
  const timeOut = parseTimeInput(e.time_out);
  if (!day || !timeIn || !timeOut) return 0;
  const gross = entryMinutes(timeIn, timeOut);
  const net = Math.max(0, gross - (e.break_minutes ?? 0));
  return supplementFor(rules, rateOn(rates, e.date), { day, start: clock(timeIn), gross, net });
}

/** The same for time that began at `startMs`, `net` seconds of it worked by `endMs`. */
export function supplementSince(
  rules: readonly Supplement[],
  rate: number,
  startMs: number,
  endMs: number,
  netSeconds: number,
): number {
  if (!rules.length) return 0;
  const from = new Date(startMs);
  return supplementFor(rules, rate, {
    day: from,
    start: from.getHours() * 60 + from.getMinutes() + from.getSeconds() / 60,
    gross: (endMs - startMs) / 60_000,
    net: netSeconds / 60,
  });
}

// ── The rules' own checks (storage._supplement_error, worded like the controller) ──

export type SupplementField = Exclude<keyof Supplement, 'unit'>;

/** Characters no name or note may hold (storage._BAD_NAME_CATEGORIES and bidi controls). */
export const BAD_NAME = /[\p{Cc}\p{Cs}\p{Co}\p{Zl}\p{Zp}\u202A-\u202E\u2066-\u2069]/u;

export const cleanName = (name: string) => name.trim().replace(/\s+/g, ' ');

/** The first part of the rule that can't be saved, or null. */
export function supplementProblem(r: Supplement): { field: SupplementField; message: string } | null {
  const length = [...cleanName(r.name)].length;
  if (length < 1 || length > SUPPLEMENT_NAME_MAX || BAD_NAME.test(r.name))
    return {
      field: 'name',
      message: `Give each supplement a name of at most ${SUPPLEMENT_NAME_MAX} characters, with no control characters.`,
    };
  if (!r.days.length || !r.days.every((d) => Number.isInteger(d) && d >= 0 && d <= PUBLIC_HOLIDAYS))
    return { field: 'days', message: 'Choose at least one day.' };
  if (parseTimeInput(r.from) !== r.from) return { field: 'from', message: 'The start must be a time like 18:00.' };
  if (parseTimeInput(r.to) !== r.to) return { field: 'to', message: 'The end must be a time like 22:00.' };
  if (!(r.amount > 0 && r.amount <= SUPPLEMENT_AMOUNT_MAX[r.unit]))
    return {
      field: 'amount',
      message: `The amount must be more than 0, and at most ${SUPPLEMENT_AMOUNT_MAX.eur} € an hour or ${SUPPLEMENT_AMOUNT_MAX.percent} %.`,
    };
  const isDate = (v: unknown) => typeof v === 'string' && v.length === 10 && fromIsoDate(v) !== null;
  if (!isDate(r.since)) return { field: 'since', message: 'Give the first day it applies (e.g. 1.1.2027).' };
  if (r.until !== null && !(isDate(r.until) && r.until >= r.since))
    return { field: 'until', message: 'The last day must be a date, and not before the first.' };
  return null;
}

const KEYS = 'amount,days,from,name,since,to,unit,until';

/** Why the whole list can't be saved, or null (controller._supplements_problem). */
export function supplementsError(rules: unknown): string | null {
  const unreadable = 'The supplements could not be read.';
  if (!Array.isArray(rules)) return unreadable;
  if (rules.length > SUPPLEMENTS_MAX) return `There can be at most ${SUPPLEMENTS_MAX} supplements.`;
  for (const r of rules as Supplement[]) {
    if (!r || typeof r !== 'object' || Object.keys(r).sort().join() !== KEYS) return unreadable;
    if (typeof r.name !== 'string' || !Array.isArray(r.days) || !(r.unit in SUPPLEMENT_AMOUNT_MAX)) return unreadable;
    const problem = supplementProblem(r);
    if (problem) return problem.field === 'name' ? problem.message : `${cleanName(r.name)}: ${problem.message}`;
  }
  return null;
}

/** The rule as it's stored (storage._clean_supplement). */
export const cleanSupplement = (r: Supplement): Supplement => ({
  ...r,
  name: cleanName(r.name),
  days: [...new Set(r.days)].sort((a, b) => a - b),
});

/** '1,50', '€1.50' or '100 %' → a number, or null. Its limit depends on the
 *  unit, so supplementProblem checks that. */
export const parseAmount = (raw: string) => parsePayRate(raw.replace(/%/g, ''));

// ── In words ──

/** "Mon–Fri", "Sat, Sun", "Sun, public holidays", "Every day" */
export function daysText(days: readonly number[]): string {
  const week = [...new Set(days)].filter((d) => d < PUBLIC_HOLIDAYS).sort((a, b) => a - b);
  if (week.length === 7) return 'Every day'; // holidays are on some weekday too
  const parts: string[] = [];
  for (let i = 0; i < week.length; ) {
    let j = i;
    while (week[j + 1] === week[j] + 1) j++;
    if (j - i >= 2) parts.push(`${WEEKDAYS_SHORT[week[i]]}–${WEEKDAYS_SHORT[week[j]]}`);
    else for (let k = i; k <= j; k++) parts.push(WEEKDAYS_SHORT[week[k]]);
    i = j + 1;
  }
  if (days.includes(PUBLIC_HOLIDAYS)) parts.push(parts.length ? 'public holidays' : 'Public holidays');
  return parts.join(', ');
}

/** "18:00–22:00", "all day" for the whole day from midnight */
export const hoursText = (r: Pick<Supplement, 'from' | 'to'>) =>
  r.from === '00:00' && r.to === '00:00' ? 'all day' : `${r.from}–${r.to}`;

/** "+€1.50/h", "+50%" */
export function amountText(r: Pick<Supplement, 'unit' | 'amount'>): string {
  const cents = Number(r.amount.toFixed(2)) === r.amount;
  return r.unit === 'percent' ? `+${r.amount}%` : `+€${cents ? r.amount.toFixed(2) : r.amount}/h`;
}

/** "from 1.1.2027", "1.1.–30.6.2027" */
export const spanText = (r: Pick<Supplement, 'since' | 'until'>) =>
  r.until === null ? `from ${rangeText({ from: r.since, to: r.since })}` : rangeText({ from: r.since, to: r.until });

// ── Starters ──

export interface SupplementStarter {
  id: 'evening' | 'saturday' | 'sunday' | 'custom';
  label: string;
  name: string;
  days: number[];
  from: string;
  to: string;
}

/** Days and times to begin with. Never an amount: that is in the user's own
 *  collective agreement, and so are the exact hours. */
export const SUPPLEMENT_STARTERS: readonly SupplementStarter[] = [
  { id: 'evening', label: 'Evening', name: 'Evening', days: [0, 1, 2, 3, 4], from: '18:00', to: '22:00' },
  { id: 'saturday', label: 'Saturday', name: 'Saturday', days: [5], from: '00:00', to: '00:00' },
  { id: 'sunday', label: 'Sunday', name: 'Sunday', days: [6, PUBLIC_HOLIDAYS], from: '00:00', to: '00:00' },
  { id: 'custom', label: 'Custom', name: '', days: [], from: '', to: '' },
];
