import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import type { PayRateRow, Supplement } from '../src/lib/api/types';
import { holidayName } from '../src/lib/holidays';
import {
  amountText,
  cleanSupplement,
  daysText,
  hoursText,
  parseAmount,
  spanText,
  SUPPLEMENT_STARTERS,
  supplementFor,
  supplementOf,
  supplementProblem,
  supplementSince,
  supplementsError,
} from '../src/lib/supplements';
import { fromIsoDate } from '../src/lib/time';

interface Case {
  name: string;
  rules: Supplement[];
  rates: PayRateRow[];
  entry: { date: string; time_in: string; time_out: string; break_minutes: number };
  holidays: string[];
  expected: number;
}
// tests/test_supplements.py checks the same cases against utils.PayRates.extra
const { cases }: { cases: Case[] } = JSON.parse(readFileSync('../tests/fixtures/supplements.json', 'utf8'));

const rule = (over: Partial<Supplement> = {}): Supplement => ({
  name: 'Evening',
  days: [0, 1, 2, 3, 4],
  from: '18:00',
  to: '22:00',
  unit: 'eur',
  amount: 1.5,
  since: '2026-01-01',
  until: null,
  ...over,
});

describe('supplementOf (TS twin of PayRates.extra)', () => {
  it('has the fixture', () => expect(cases.length).toBeGreaterThanOrEqual(40));

  it.each(cases.map((c) => [c.name, c] as const))('%s', (_name, c) => {
    for (const h of c.holidays) expect(holidayName(fromIsoDate(h)!), h).not.toBeNull();
    expect(Math.abs(supplementOf(c.rules, c.rates, { ...c.entry }) - c.expected)).toBeLessThan(1e-9);
  });

  it('gives an open or unreadable entry nothing', () => {
    const rates = [{ from: '2000-01-01', rate: 20 }];
    const e = { date: '2027-01-04', time_in: '18:00', time_out: '20:00' };
    expect(supplementOf([rule()], rates, e)).toBe(3);
    for (const bad of [{ time_out: '' }, { time_in: 'x' }, { date: 'x' }, { time_out: '18:00' }])
      expect(supplementOf([rule()], rates, { ...e, ...bad })).toBe(0);
  });
});

describe('the running shift', () => {
  const at = (h: number, m = 0, day = 4) => new Date(2027, 0, day, h, m).getTime(); // 4.1.2027 is a Monday

  it('counts only the time inside the window so far', () => {
    expect(supplementSince([rule()], 20, at(17), at(17, 59), 59 * 60)).toBe(0);
    expect(supplementSince([rule()], 20, at(17), at(19), 2 * 3600)).toBeCloseTo(1.5, 9);
  });

  it('shares a pause out evenly, like a saved break', () => {
    // 4 h on the clock, 2 of them in the window, 3 h worked
    expect(supplementSince([rule()], 20, at(16), at(20), 3 * 3600)).toBeCloseTo(2.25, 9);
  });

  it('keeps counting for a timer left on into the third day', () => {
    expect(supplementSince([rule()], 20, at(12), at(20, 0, 6), 56 * 3600)).toBeCloseTo((4 + 4 + 2) * 1.5, 9);
  });

  it('is 0 at the very start', () => {
    expect(supplementFor([rule()], 20, { day: new Date(2027, 0, 4), start: 1100, gross: 0, net: 0 })).toBe(0);
  });
});

describe('checks', () => {
  it('accepts a good rule', () => {
    expect(supplementProblem(rule())).toBeNull();
    expect(supplementsError([rule(), rule({ unit: 'percent', amount: 500, until: '2026-01-01' })])).toBeNull();
    expect(supplementsError([])).toBeNull();
  });

  it.each([
    ['name', { name: '  ' }, 'Give each supplement a name'],
    ['name', { name: 'a'.repeat(41) }, 'Give each supplement a name'],
    ['name', { name: 'a\u0000' }, 'Give each supplement a name'],
    ['days', { days: [] }, 'Evening: Choose at least one day.'],
    ['days', { days: [8] }, 'Evening: Choose at least one day.'],
    ['from', { from: '' }, 'Evening: The start must be a time like 18:00.'],
    ['to', { to: '9' }, 'Evening: The end must be a time like 22:00.'],
    ['amount', { amount: 0 }, 'Evening: The amount must be more than 0'],
    ['amount', { amount: NaN }, 'Evening: The amount must be more than 0'],
    ['amount', { amount: 1000.5 }, 'Evening: The amount must be more than 0'],
    ['amount', { amount: 501, unit: 'percent' }, 'Evening: The amount must be more than 0'],
    ['since', { since: '' }, 'Evening: Give the first day it applies'],
    ['until', { until: '2025-12-31' }, 'Evening: The last day must be a date'],
  ] as [string, Partial<Supplement>, string][])('%s %j', (field, over, message) => {
    expect(supplementProblem(rule(over))?.field).toBe(field);
    expect(supplementsError([rule(over)])).toContain(message);
  });

  it('refuses a list it cannot read', () => {
    const { until: _until, ...short } = rule();
    for (const bad of [null, {}, [null], [short], [{ ...rule(), extra: 1 }], [{ ...rule(), unit: 'x' }]])
      expect(supplementsError(bad)).toBe('The supplements could not be read.');
    expect(supplementsError(Array(21).fill(rule()))).toBe('There can be at most 20 supplements.');
  });

  it('stores names and days tidied', () => {
    expect(cleanSupplement(rule({ name: '  Late   shift ', days: [7, 6, 6] }))).toMatchObject({
      name: 'Late shift',
      days: [6, 7],
    });
  });

  it('reads amounts as people type them', () => {
    expect(['1,50', '€1.50', '100 %', '50%'].map(parseAmount)).toEqual([1.5, 1.5, 100, 50]);
    expect(['', '0', '-1', 'x'].map(parseAmount)).toEqual([null, null, null, null]);
  });
});

describe('in words', () => {
  it('days', () => {
    expect(daysText([0, 1, 2, 3, 4])).toBe('Mon–Fri');
    expect(daysText([5, 6])).toBe('Sat, Sun');
    expect(daysText([6, 7])).toBe('Sun, public holidays');
    expect(daysText([7])).toBe('Public holidays');
    expect(daysText([0, 2, 3, 4, 6])).toBe('Mon, Wed–Fri, Sun');
    expect(daysText([0, 1, 2, 3, 4, 5, 6, 7])).toBe('Every day');
  });

  it('hours, amount and dates', () => {
    expect(hoursText(rule())).toBe('18:00–22:00');
    expect(hoursText({ from: '00:00', to: '00:00' })).toBe('all day');
    expect(amountText(rule())).toBe('+€1.50/h');
    expect(amountText(rule({ amount: 1.255 }))).toBe('+€1.255/h');
    expect(amountText(rule({ unit: 'percent', amount: 100 }))).toBe('+100%');
    expect(spanText(rule({ since: '2027-01-01' }))).toBe('from 1.1.2027');
    expect(spanText(rule({ since: '2027-01-01', until: '2027-06-30' }))).toBe('1.1.–30.6.2027');
  });

  it('starters never come with an amount', () => {
    expect(SUPPLEMENT_STARTERS.map((s) => s.label)).toEqual(['Evening', 'Saturday', 'Sunday', 'Custom']);
    for (const s of SUPPLEMENT_STARTERS) expect(s).not.toHaveProperty('amount');
  });
});
