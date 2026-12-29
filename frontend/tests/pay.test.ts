// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { earningsOf, money, rateOn, withRateFrom, withoutRepeats } from '../src/lib/pay';
import { earningsChange } from '../src/charts/chartUtils';

const rows = [
  { from: '2000-01-01', rate: 15 },
  { from: '2026-06-01', rate: 18 },
];

describe('rateOn', () => {
  it('uses the row in effect, and the first one before every row', () => {
    expect(rateOn(rows, '2026-05-31')).toBe(15);
    expect(rateOn(rows, '2026-06-01')).toBe(18);
    expect(rateOn([{ from: '2026-01-01', rate: 9 }], '2020-01-01')).toBe(9);
  });
});

describe('withRateFrom', () => {
  it('adds in date order, replaces the same date and leaves the input alone', () => {
    expect(withRateFrom(rows, '2026-03-01', 16).map((r) => r.rate)).toEqual([15, 16, 18]);
    expect(withRateFrom(rows, '2026-06-01', 19)).toEqual([rows[0], { from: '2026-06-01', rate: 19 }]);
    expect(rows).toHaveLength(2);
  });

  it('drops a row that changes nothing', () => {
    expect(withoutRepeats(withRateFrom(rows, '2026-03-01', 15))).toEqual(rows);
  });
});

describe('earningsOf', () => {
  it('multiplies the minutes of each rate once', () => {
    expect(earningsOf([{ minutes: 20, rate: 10 }, { minutes: 20, rate: 10 }, { minutes: 20, rate: 10 }])).toBe(10);
    expect(earningsOf([{ minutes: 480, rate: 15 }, { minutes: 480, rate: 18 }])).toBe(264);
    expect(earningsOf([])).toBe(0);
  });
});

describe('money', () => {
  it('takes a half cent up, as Python and Excel do', () => {
    // 7.25 h at 20.50 = 148.625
    expect(earningsOf([{ minutes: 435, rate: 20.5 }])).toBe(148.63);
    // tests/test_pay_rates.py has the same
    expect([1.005, 2.675, 148.625, 148.624, 0, 1234567.895].map(money)).toEqual([1.01, 2.68, 148.63, 148.62, 0, 1234567.9]);
  });
});

describe('earningsChange', () => {
  const t = (minutes: number, earnings: number) => ({ minutes, earnings, shifts: 1, worked_days: 5 });
  it('comes from the minutes with one rate, from the earnings with several', () => {
    expect(earningsChange(t(480, 0), t(240, 0), 15)).toBe(60);
    expect(earningsChange(t(480, 144), t(480, 120), null)).toBe(24);
  });
  it("doesn't call leftover rounding a change", () => {
    expect(earningsChange(t(480, 120.02), t(480, 120), null)).toBe(0);
    expect(earningsChange(t(481, 120.02), t(480, 120), null)).toBeCloseTo(0.02);
  });
});
