// @vitest-environment node
import { describe, expect, it, vi } from 'vitest';
import type { PayRateRow, Settings } from '../src/lib/api/types';
import { DEFAULT_SETTINGS } from '../src/lib/stores/settings';
import {
  balanceRead,
  breakRuleOf,
  draftFromForm,
  formFromSettings,
  hoursText,
  parseHours,
  payDateError,
  payHistory,
  snapshot,
  typedError,
  withPayRows,
  yearError,
  yearNote,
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

describe('a date typed without its year', () => {
  const day = new Date(2026, 11, 29);

  it('has its year asked for once it has passed', () => {
    expect(yearError('1.1.', day)).toBe('Which year? Type 1.1.2026 or 1.1.2027.');
    expect(yearError(' 28.12 ', day)).toBe('Which year? Type 28.12.2026 or 28.12.2027.');
    for (const raw of ['29.12.', '31.12.', '1.1.2026', '2026-01-01', '', 'soon']) expect(yearError(raw, day), raw).toBe('');
  });

  it('is asked about for a new pay rate too', () => {
    vi.useFakeTimers({ toFake: ['Date'], now: day });
    try {
      const f = { ...formFromSettings(live(), TODAY), pay_rate: '19', pay_from: 'date' as const, pay_from_date: '1.1.' };
      expect(typedError(f)).toEqual({ field: 'pay_rates', message: 'Which year? Type 1.1.2026 or 1.1.2027.' });
      expect(payHistory(f, TODAY)).toBeNull(); // so the list can't take it in either
      for (const over of [{ pay_from_date: '1.1.2026' }, { pay_from_date: '31.12.' }, { pay_from: 'today' as const }, { pay_rate: '18' }]) {
        expect(typedError({ ...f, ...over }), JSON.stringify(over)).toBeNull();
        expect(payHistory({ ...f, ...over }, TODAY), JSON.stringify(over)).not.toBeNull();
      }
    } finally {
      vi.useRealTimers();
    }
  });

  it('shows which year it gets', () => {
    expect(yearNote('1.1.')).toContain(String(new Date().getFullYear()));
    for (const raw of ['1.1.2026', '', '45.1.']) expect(yearNote(raw), raw).toBe('');
  });
});

describe('the time balance fields', () => {
  const on = { ...formFromSettings(live()), balance_enabled: true, balance_hours: '7:30', balance_from: '1.1.2027', balance_opening: '-3,5' };

  it('says how the start and the opening balance are read', () => {
    expect(balanceRead(on).replace(/\s/g, ' ')).toBe('Counts from 1.1.2027 with −3 h 30 min.');
    expect(balanceRead({ ...on, balance_opening: '7.30' })).toBe('');
  });

  it('asks about hours like 7.30, only while the balance is on', () => {
    expect(typedError(on)).toBeNull();
    for (const over of [{ balance_hours: '7.30' }, { balance_opening: '-3.30' }]) {
      expect(typedError({ ...on, ...over })).toEqual({ field: 'balance', message: 'Type the hours like 7:30 or 7,5.' });
      expect(typedError({ ...on, ...over, balance_enabled: false })).toBeNull();
    }
  });
});

describe('the automatic break fields', () => {
  it('reads hours the ways people write them', () => {
    expect([parseHours('6'), parseHours('6,5'), parseHours('6.5'), parseHours('6:30')]).toEqual([360, 390, 390, 390]);
    for (const bad of ['', 'x', '6:75', '-6', '100']) expect(parseHours(bad), bad).toBeNull();
    for (const m of [360, 390, 61, 1439]) expect(parseHours(hoursText(m))).toBe(m);
  });

  it('asks about 7.30 instead of taking it for 7.3 hours', () => {
    for (const raw of ['7.30', '7,30', ' 7.25 ']) expect(parseHours(raw), raw).toBeNull();
    const f = { ...formFromSettings(live()), break_enabled: true, break_shift: '6.30' };
    expect(typedError(f)).toEqual({ field: 'break_rule', message: 'Type the hours like 7:30 or 7,5.' });
    expect(typedError({ ...f, break_shift: '6:30' })).toBeNull();
    expect(typedError({ ...f, break_enabled: false })).toBeNull();
  });

  it('round-trips the rule, and only a rule that is on has to be right', () => {
    const f = formFromSettings(live({ break_rule: { enabled: true, min_shift_minutes: 390, deduct_minutes: 45 } }));
    expect(breakRuleOf(f)).toEqual({ enabled: true, min_shift_minutes: 390, deduct_minutes: 45 });
    expect(breakRuleOf({ ...f, break_deduct: 'x' }).deduct_minutes).toBeNaN();
    expect(breakRuleOf({ ...f, break_deduct: 'x', break_enabled: false })).toEqual(DEFAULT_SETTINGS.break_rule);
  });
});
