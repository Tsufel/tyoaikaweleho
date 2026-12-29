import type { PayRateRow } from './api/types';

// Pay by date and unpaid breaks. Python (utils.PayRates, utils.Pay,
// utils.apply_break_rule) does the real sums; these copies serve Settings'
// form, the Edit shift dialog's preview and the dev mock. What evenings and
// weekends add is lib/supplements.ts.

/** The date of the first row when the user hasn't said when the rate began. */
export const PAY_RATES_START = '2000-01-01';
/** storage.PAY_RATES_MAX */
export const PAY_RATES_MAX = 100;

/** The rate on an ISO date; dates before the first row use the first row's. */
export function rateOn(rows: readonly PayRateRow[], iso: string): number {
  let rate = rows[0]?.rate ?? 0;
  for (const r of rows) if (r.from <= iso) rate = r.rate;
  return rate;
}

/** `rows` with `rate` from `from` until the next row after it. */
export function withRateFrom(rows: readonly PayRateRow[], from: string, rate: number): PayRateRow[] {
  return [...rows.filter((r) => r.from !== from), { from, rate }].sort((a, b) => (a.from < b.from ? -1 : 1));
}

/** `rows` without repeats: a row with the same rate as the one before changes nothing. */
export function withoutRepeats(rows: readonly PayRateRow[]): PayRateRow[] {
  return rows.filter((r, i) => i === 0 || r.rate !== rows[i - 1].rate);
}

/** utils.round_money: euros to the cent, a half cent up. Six decimals first
 *  and no multiplying, as 1.005 * 100 is 100.49999. */
export const money = (x: number) => Math.round(Number(`${x.toFixed(6)}e2`)) / 100;

/** Earnings of shifts at their own rates. Minutes are kept per rate and
 *  multiplied once, so one rate comes to exactly minutes / 60 × rate. `extra`
 *  is the shift's supplements. */
export function earningsOf(shifts: Iterable<{ minutes: number; rate: number; extra?: number }>): number {
  const byRate = new Map<number, number>();
  let total = 0;
  for (const { minutes, rate, extra = 0 } of shifts) {
    byRate.set(rate, (byRate.get(rate) ?? 0) + minutes);
    total += extra;
  }
  for (const [rate, minutes] of [...byRate].sort((a, b) => a[0] - b[0])) total += (minutes / 60) * rate;
  return money(total);
}
