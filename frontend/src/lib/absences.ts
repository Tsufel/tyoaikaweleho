import type { Absence, AbsenceKind } from './api/types';
import { holidayName } from './holidays';
import { t, tn } from './i18n';
import { fromIsoDate, parseDateInput, toIsoDate } from './time';

// Time off (docs/V2_TIME_BALANCE_PLAN.md): words, ranges and workdays for the
// Time off sheet, the month list and the dev mock. balance.py and the
// controller are authoritative; this copy previews what they will say.

export const ABSENCE_KINDS: { kind: AbsenceKind; label: string }[] = [
  { kind: 'holiday', label: t('Holiday') },
  { kind: 'sick', label: t('Sick leave') },
  { kind: 'flex', label: t('Flex day') },
  { kind: 'other', label: t('Other day off') },
];

export const kindLabel = (kind: AbsenceKind) => ABSENCE_KINDS.find((k) => k.kind === kind)?.label ?? t('Time off');

/** storage.ABSENCE_DAYS_MAX, controller.ABSENCE_YEARS_BACK and _AHEAD */
export const ABSENCE_DAYS_MAX = 366;
export const ABSENCE_YEARS_BACK = 10;
export const ABSENCE_YEARS_AHEAD = 3;

export const addDays = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const weekday = (d: Date) => (d.getDay() + 6) % 7; // Mon 0 … Sun 6

/** Every date from..to, both included, at most ABSENCE_DAYS_MAX of them. */
export function datesOf(a: Pick<Absence, 'from' | 'to'>): Date[] {
  const out: Date[] = [];
  const end = fromIsoDate(a.to);
  for (let d = fromIsoDate(a.from); d && end && d <= end && out.length < ABSENCE_DAYS_MAX; d = addDays(d, 1)) out.push(d);
  return out;
}

/** Days on the work week *days* (Monday = 0) that aren't public holidays. */
export const workdaysOf = (a: Pick<Absence, 'from' | 'to'>, days: readonly number[]) =>
  datesOf(a).filter((d) => days.includes(weekday(d)) && holidayName(d) === null).length;

/** Every day of *absences* → its kind. */
export function daysOff(absences: readonly Absence[]): Map<string, AbsenceKind> {
  const out = new Map<string, AbsenceKind>();
  for (const a of absences) for (const d of datesOf(a)) out.set(toIsoDate(d), a.kind);
  return out;
}

/** The kind of time off on a day, or null. */
export const dayOff = (absences: readonly Absence[], iso: string): AbsenceKind | null =>
  absences.find((a) => a.from <= iso && iso <= a.to)?.kind ?? null;

/** "5.–16.7.2027", "28.6.–4.7.2027", "28.12.2026–3.1.2027", "5.7.2027": each
 *  part once. Without the year where the screen already says it. */
export function rangeText(a: Pick<Absence, 'from' | 'to'>, withYear = true): string {
  const f = fromIsoDate(a.from);
  const l = fromIsoDate(a.to);
  if (!f || !l) return `${a.from}–${a.to}`;
  const sameYear = f.getFullYear() === l.getFullYear();
  const year = (d: Date) => (withYear || !sameYear ? d.getFullYear() : '');
  const last = `${l.getDate()}.${l.getMonth() + 1}.${year(l)}`;
  if (a.from === a.to) return last;
  if (!sameYear) return `${f.getDate()}.${f.getMonth() + 1}.${year(f)}–${last}`;
  return f.getMonth() === l.getMonth() ? `${f.getDate()}.–${last}` : `${f.getDate()}.${f.getMonth() + 1}.–${last}`;
}

export const workdaysText = (n: number) => tn(n, '1 workday', '{n} workdays');

/** "Holiday 5.–16.7.2027" */
export const absenceText = (a: Pick<Absence, 'from' | 'to' | 'kind'>, withYear = true) =>
  `${kindLabel(a.kind)} ${rangeText(a, withYear)}`;

// ── The form ─────────────────────────────────────────────────────

/** A date typed without its year is the next one, unless it was at most this
 *  many days ago: "5.7." in December is next summer, last week's sick day is
 *  last week's, "30.12." in January too. */
const LOOK_BACK_DAYS = 60;

export interface AbsenceDates {
  from: string | null;
  /** The first day when left empty. */
  to: string | null;
}

/** The dates as typed. A last day without a year follows the first one. */
export function readDates(from: string, to: string, today: Date = new Date()): AbsenceDates {
  const noYear = (s: string) => /^\s*\d{1,2}\.\d{1,2}\.?\s*$/.test(s);
  const onYear = (raw: string, year: number) => parseDateInput(raw, new Date(year, 0, 1));
  let first = parseDateInput(from, today);
  if (noYear(from)) {
    const y = today.getFullYear();
    const recent = toIsoDate(addDays(today, -LOOK_BACK_DAYS));
    const lastYear = onYear(from, y - 1);
    if (lastYear && lastYear >= recent) first = lastYear;
    // 29.2. exists only on a leap year
    else if (!first || first < recent) first = onYear(from, y + 1) ?? first;
  }
  if (!to.trim()) return { from: first, to: first };
  const start = first ? fromIsoDate(first) : null;
  if (!noYear(to) || !start) return { from: first, to: parseDateInput(to, today) };
  const y = start.getFullYear();
  const same = onYear(to, y);
  return { from: first, to: same && same >= first! ? same : overNewYear(start, onYear(to, y + 1)) ?? same };
}

/** 20.12. to 6.1. runs into the next year; 16.7. to 5.7. is a mistake. */
function overNewYear(start: Date, next: string | null): string | null {
  return next && start.getMonth() >= 10 && next.slice(5, 7) <= '02' ? next : null;
}

const yearsFrom = (d: Date, n: number) => {
  const moved = new Date(d.getFullYear() + n, d.getMonth(), d.getDate());
  return toIsoDate(moved.getMonth() === d.getMonth() ? moved : new Date(d.getFullYear() + n, 1, 28));
};

/** What's wrong with the dates (worded like the controller), or null. */
export function datesError(d: AbsenceDates, today: Date = new Date()): { field: 'from' | 'to'; message: string } | null {
  const { from, to } = d;
  if (!from) return { field: 'from', message: t('Enter the first day (e.g. 5.7.2027).') };
  if (from < yearsFrom(today, -ABSENCE_YEARS_BACK))
    return { field: 'from', message: t('Time off can start at most {n} years back. Check the year.', { n: ABSENCE_YEARS_BACK }) };
  const latest = yearsFrom(today, ABSENCE_YEARS_AHEAD);
  const ahead = t('Time off can be planned at most {n} years ahead. Check the year.', { n: ABSENCE_YEARS_AHEAD });
  if (from > latest) return { field: 'from', message: ahead };
  if (!to || to < from) return { field: 'to', message: t('Enter a last day on or after the first (e.g. 16.7.2027).') };
  if (to > latest) return { field: 'to', message: ahead };
  if (toIsoDate(addDays(fromIsoDate(from)!, ABSENCE_DAYS_MAX - 1)) < to)
    return { field: 'to', message: t('Time off can be at most {n} days at a time.', { n: ABSENCE_DAYS_MAX }) };
  return null;
}

/** The time off already on some of these days, other than the one edited. */
export const overlapping = <T extends Absence>(rows: readonly T[], d: AbsenceDates, besides?: string): T | null =>
  rows.find((a) => a.id !== besides && !!d.from && !!d.to && a.from <= d.to && d.from <= a.to) ?? null;

export const takenText = (a: Absence) => t('{absence} is already on those days.', { absence: absenceText(a) });

// ── The sheet ────────────────────────────────────────────────────

export interface AbsenceGroups<T extends Absence> {
  /** Today's and later, soonest first. */
  upcoming: T[];
  /** By the year they ended in, newest first. */
  past: { year: number; rows: T[] }[];
}

export function groupAbsences<T extends Absence>(rows: readonly T[], today: string): AbsenceGroups<T> {
  const byDate = [...rows].sort((a, b) => (a.from < b.from ? -1 : a.from > b.from ? 1 : 0));
  const past: AbsenceGroups<T>['past'] = [];
  for (const a of byDate.filter((r) => r.to < today).reverse()) {
    const year = Number(a.to.slice(0, 4));
    const g = past.find((p) => p.year === year);
    if (g) g.rows.push(a);
    else past.push({ year, rows: [a] });
  }
  return { upcoming: byDate.filter((r) => r.to >= today), past };
}

/** Workdays of each kind that fall in *year*, kinds without any left out. */
export function yearWorkdays(
  rows: readonly Absence[],
  year: number,
  days: readonly number[],
): { kind: AbsenceKind; workdays: number }[] {
  const first = `${year}-01-01`;
  const last = `${year}-12-31`;
  const inYear = rows
    .filter((a) => a.from <= last && a.to >= first)
    .map((a) => ({ kind: a.kind, n: workdaysOf({ from: a.from < first ? first : a.from, to: a.to > last ? last : a.to }, days) }));
  return ABSENCE_KINDS.map(({ kind }) => ({
    kind,
    workdays: inYear.reduce((sum, a) => sum + (a.kind === kind ? a.n : 0), 0),
  })).filter((r) => r.workdays > 0);
}

/** "2027: Holiday 24 workdays, Flex day 2", '' with none. */
export function yearText(year: number, sums: { kind: AbsenceKind; workdays: number }[]): string {
  if (!sums.length) return '';
  return `${year}: ${sums
    .map((s, i) => `${kindLabel(s.kind)} ${i ? s.workdays : workdaysText(s.workdays)}`)
    .join(', ')}`;
}
