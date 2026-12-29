// @vitest-environment node
import { describe, expect, it } from 'vitest';
import type { PayRateRow, Settings } from '../src/lib/api/types';
import { DEFAULT_SETTINGS } from '../src/lib/stores/settings';
import {
  breakRuleOf,
  draftFromForm,
  formFromSettings,
  hoursText,
  parseHours,
  payDateError,
  payHistory,
  snapshot,
  withPayRows,
} from '../src/views/settings/settingsLogic';

const START = '2000-01-01';
const TODAY = '2026-12-29';
const rows: PayRateRow[] = [
  { from: START, rate: 15 },
  { from: '2026-06-01', rate: 18 },
  { from: '2027-02-01', rate: 20 },
];
const live = (p: Partial<Settings> = {}): Settings => ({ ...DEFAULT_SETTINGS, pay_rate: 18, pay_rate_text: '18', pay_rates: rows, ...p });

describe('a changed pay rate', () => {
  it('starts today by default and keeps the raises ahead', () => {
    const f = { ...formFromSettings(live(), TODAY), pay_rate: '19' };
    expect(f.pay_from).toBe('today');
    expect(payHistory(f, TODAY)).toEqual([rows[0], rows[1], { from: TODAY, rate: 19 }, rows[2]]);
  });

  it('from an earlier date replaces the rates between it and today', () => {
    const f = { ...formFromSettings(live(), TODAY), pay_rate: '19', pay_from: 'date' as const, pay_from_date: '1.3.2026' };
    expect(payHistory(f, TODAY)).toEqual([rows[0], { from: '2026-03-01', rate: 19 }, rows[2]]);
  });

  it('from a date ahead leaves today alone', () => {
    const f = { ...formFromSettings(live(), TODAY), pay_rate: '25', pay_from: 'date' as const, pay_from_date: '2027-05-01' };
    expect(payHistory(f, TODAY)).toEqual([...rows, { from: '2027-05-01', rate: 25 }]);
  });

  it('for all shifts leaves one rate; the preset 20 suggests that', () => {
    const f = { ...formFromSettings(DEFAULT_SETTINGS), pay_rate: '13,50' };
    expect(f.pay_from).toBe('all');
    expect(payHistory(f, TODAY)).toEqual([{ from: START, rate: 13.5 }]);
  });

  it("can't be read without its date", () => {
    const f = { ...formFromSettings(live(), TODAY), pay_rate: '19', pay_from: 'date' as const, pay_from_date: 'soon' };
    expect(payHistory(f, TODAY)).toBeNull();
    expect(payDateError(f)).toContain('date');
    expect(payDateError({ ...f, pay_rate: '18' })).toBeNull();
  });

  it('is unsaved work until typed back', () => {
    const f = formFromSettings(live(), TODAY);
    const clean = snapshot(f);
    expect(snapshot({ ...f, pay_rate: '19' })).not.toBe(clean);
    expect(snapshot({ ...f, pay_rate: '18,0' })).toBe(clean);
  });

  it('is sent with the whole history; an unreadable rate goes alone', () => {
    const f = formFromSettings(live(), TODAY);
    expect(draftFromForm(f, live()).pay_rates).toEqual(rows);
    const bad = draftFromForm({ ...f, pay_rate: 'x' }, live());
    expect(bad).not.toHaveProperty('pay_rates');
    expect(bad.pay_rate).toBe('x');
  });
});

describe('editing the history', () => {
  it("moves the pay rate field when today's row goes", () => {
    const f = withPayRows(formFromSettings(live(), TODAY), [rows[0], rows[2]], TODAY);
    expect([f.pay_rate, f.pay_now]).toEqual(['15', 15]);
    expect(payHistory(f, TODAY)).toEqual([rows[0], rows[2]]);
    expect(snapshot(f)).not.toBe(snapshot(formFromSettings(live(), TODAY)));
  });

  it("doesn't touch the settings it came from", () => {
    const s = live();
    const f = formFromSettings(s, TODAY);
    f.pay_rows[0].rate = 1;
    expect(s.pay_rates[0].rate).toBe(15);
  });
});

describe('the automatic break fields', () => {
  it('reads hours the ways people write them', () => {
    expect([parseHours('6'), parseHours('6,5'), parseHours('6.5'), parseHours('6:30')]).toEqual([360, 390, 390, 390]);
    for (const bad of ['', 'x', '6:75', '-6', '100']) expect(parseHours(bad), bad).toBeNull();
    for (const m of [360, 390, 61, 1439]) expect(parseHours(hoursText(m))).toBe(m);
  });

  it('round-trips the rule, and only a rule that is on has to be right', () => {
    const f = formFromSettings(live({ break_rule: { enabled: true, min_shift_minutes: 390, deduct_minutes: 45 } }));
    expect(breakRuleOf(f)).toEqual({ enabled: true, min_shift_minutes: 390, deduct_minutes: 45 });
    expect(breakRuleOf({ ...f, break_deduct: 'x' }).deduct_minutes).toBeNaN();
    expect(breakRuleOf({ ...f, break_deduct: 'x', break_enabled: false })).toEqual(DEFAULT_SETTINGS.break_rule);
  });
});
