import type { Absence, AbsenceKind, BalanceData, BalanceMonth, BalanceRule, WorkEntry } from './api/types';
import { daysOff } from './absences';
import { minutesText } from './breaks';
import { holidayName } from './holidays';
import { t } from './i18n';
import { entryMinutes, fromIsoDate, monthLabel, toIsoDate } from './time';

// Settings → Time balance and the Stats card. balance.py does the counting;
// summarizeBalance is its port for the dev mock (tests/test_balance.py is the
// spec).

/** storage.BALANCE_OPENING_MAX */
export const BALANCE_OPENING_MAX = 60_000;
/** storage.BALANCE_FROM_MIN */
export const BALANCE_FROM_MIN = '2000-01-01';
const MONTHS_SHOWN = 12;

/** Settings → Time balance as it is until set up: off, counting from the
 *  first of this month (storage's default). */
export function balanceDefault(today = new Date()): BalanceRule {
  return {
    enabled: false,
    from: toIsoDate(new Date(today.getFullYear(), today.getMonth(), 1)),
    day_minutes: 450,
    days: [0, 1, 2, 3, 4],
    opening_minutes: 0,
  };
}

export type BalanceField = 'from' | 'day_minutes' | 'days' | 'opening_minutes';

/** The first part of the rule that can't be saved, worded like the
 *  controller, or null. */
export function balanceProblem(r: BalanceRule): { field: BalanceField; message: string } | null {
  const whole = (n: unknown): n is number => typeof n === 'number' && Number.isInteger(n);
  if (!fromIsoDate(r.from)) return { field: 'from', message: t('The balance needs a date to count from (e.g. 1.1.2027).') };
  if (r.from < BALANCE_FROM_MIN) return { field: 'from', message: t('The balance can count from 1.1.2000 at the earliest.') };
  if (!whole(r.day_minutes) || r.day_minutes < 1 || r.day_minutes > 24 * 60)
    return { field: 'day_minutes', message: t('Hours per day must be more than 0 and at most 24.') };
  const inOrder = r.days.every((d, i) => whole(d) && d >= 0 && d <= 6 && (i === 0 || d > r.days[i - 1]));
  if (!r.days.length || !inOrder) return { field: 'days', message: t('Choose at least one workday.') };
  if (!whole(r.opening_minutes) || Math.abs(r.opening_minutes) > BALANCE_OPENING_MAX)
    return { field: 'opening_minutes', message: t('The starting balance can be at most 1000 hours either way.') };
  return null;
}

/** "+3 h 15 min", "−45 min", "0 min" */
export const signedText = (minutes: number) =>
  `${minutes > 0 ? '+' : minutes < 0 ? '−' : ''}${minutesText(Math.abs(minutes))}`;

/** "7.30" may be half past seven or 7.3 hours, so hours typed like that are
 *  refused rather than guessed. */
export const hoursUnclear = (raw: string): boolean => /\d[.,]\d\d$/.test(raw.trim());

/** A signed "-3:30", "+7,5" or "12" in minutes: '' is 0, null unreadable. */
export function parseSigned(raw: string): number | null {
  if (hoursUnclear(raw)) return null;
  const s = raw.trim().replace(',', '.').replace(/^[−–]/, '-');
  if (!s) return 0;
  const m = /^([+-]?)\s*(?:(\d{1,4}):([0-5]\d)|(\d{1,4}(?:\.\d+)?))$/.exec(s);
  if (!m) return null;
  const minutes = m[2] !== undefined ? +m[2] * 60 + +m[3] : Math.round(Number(m[4]) * 60);
  return m[1] === '-' && minutes ? -minutes : minutes;
}

/** Minutes as parseSigned reads them: -210 → '-3:30', 0 → '0:00'. */
export function signedClock(minutes: number): string {
  const m = Math.abs(minutes);
  return `${minutes < 0 ? '-' : ''}${Math.floor(m / 60)}:${String(m % 60).padStart(2, '0')}`;
}

/** Minutes expected on a day, given its time off (or null). A flex day keeps
 *  its target: that is what uses up the balance. */
export function dayTarget(day: Date, kind: AbsenceKind | null, rule: BalanceRule): number {
  if (!rule.days.includes((day.getDay() + 6) % 7) || (kind !== null && kind !== 'flex')) return 0;
  return holidayName(day) === null ? rule.day_minutes : 0;
}

/** balance.summarize */
export function summarizeBalance(
  entries: readonly WorkEntry[],
  absences: readonly Absence[],
  rule: BalanceRule,
  today: Date,
): BalanceData {
  const day0 = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const addDays = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
  const todayIso = toIsoDate(day0);
  const worked = new Map<string, number>(); // closed shifts only, by start date
  for (const e of entries) {
    if (!e.time_in || !e.time_out || e.date > todayIso) continue;
    const gross = entryMinutes(e.time_in, e.time_out);
    if (gross > 0) worked.set(e.date, (worked.get(e.date) ?? 0) + Math.max(0, gross - (e.break_minutes ?? 0)));
  }
  const off = daysOff(absences);
  const target = (d: Date) => dayTarget(d, off.get(toIsoDate(d)) ?? null, rule);
  const asOf = (worked.get(todayIso) ?? 0) >= target(day0) ? day0 : addDays(day0, -1);

  const monday = addDays(day0, -((day0.getDay() + 6) % 7));
  const week = { worked: 0, target: 0 };
  const months = new Map<string, BalanceMonth>();
  let balance = rule.opening_minutes;
  const row = (d: Date): BalanceMonth => {
    const key = toIsoDate(d).slice(0, 7);
    const found = months.get(key);
    if (found) return found;
    const made = { key, label: monthLabel(d.getFullYear(), d.getMonth() + 1), worked: 0, target: 0, balance };
    months.set(key, made);
    return made;
  };
  for (let d = fromIsoDate(rule.from); d && d <= asOf; d = addDays(d, 1)) {
    const w = worked.get(toIsoDate(d)) ?? 0;
    const due = target(d);
    balance += w - due;
    const m = row(d);
    m.worked += w;
    m.target += due;
    m.balance = balance;
    if (d >= monday) {
      week.worked += w;
      week.target += due;
    }
  }
  if (rule.from <= todayIso) row(day0); // the 1st, before today counts
  const month = months.get(todayIso.slice(0, 7));
  return {
    enabled: rule.enabled,
    from: rule.from,
    as_of: toIsoDate(asOf),
    opening_minutes: rule.opening_minutes,
    balance_minutes: balance,
    week,
    month: { worked: month?.worked ?? 0, target: month?.target ?? 0 },
    months: [...months.values()].slice(-MONTHS_SHOWN),
  };
}
