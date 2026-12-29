import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createMockApi } from '../src/lib/api/mock';
import { evaluateAchievements } from '../src/lib/api/mockAchievements';
import type { Api, EntryRow, MonthData, Supplement, TimerState, WorkEntry } from '../src/lib/api/types';
import { earningsOf } from '../src/lib/pay';
import { DEFAULT_SETTINGS, settings } from '../src/lib/stores/settings';
import { IDLE_TIMER, liveEarnings, liveSupplement, setTimer } from '../src/lib/stores/timer';
import { filterMonth, supplementTitle } from '../src/views/entries/entriesLogic';
import { draftFromForm, fieldOf, formFromSettings, isDirty } from '../src/views/settings/settingsLogic';
import { recoveryEndNote, savedToastText } from '../src/views/timer/timerLogic';

// Where the supplements show up. The sums themselves: supplements.test.ts.
const EVENING: Supplement = {
  name: 'Evening', days: [0, 1, 2, 3, 4], from: '18:00', to: '22:00', unit: 'eur', amount: 1.5, since: '2026-01-01', until: null,
};
const MIN = 60_000;

describe('the running shift', () => {
  const at = (h: number, m = 0) => new Date(2026, 8, 23, h, m).getTime(); // a Wednesday
  const shift: TimerState = { ...IDLE_TIMER, running: true, start_iso: '2026-09-23T16:00:00', start_epoch_ms: at(16), pay_rate: 20 };

  beforeEach(() => {
    vi.useFakeTimers();
    settings.set({ ...DEFAULT_SETTINGS, supplements: [EVENING] });
  });
  afterEach(() => {
    setTimer(IDLE_TIMER);
    settings.set(DEFAULT_SETTINGS);
    vi.useRealTimers();
  });

  it('earns the supplement only once its hours begin', () => {
    vi.setSystemTime(at(17));
    setTimer(shift);
    const off = liveEarnings.subscribe(() => {});
    expect(get(liveEarnings)).toBe(20);
    vi.setSystemTime(at(20));
    setTimer({ ...shift });
    expect(get(liveSupplement)).toBeCloseTo(3);
    expect(get(liveEarnings)).toBeCloseTo(83);
    off();
  });

  it('stands still on a pause', () => {
    vi.setSystemTime(at(21));
    setTimer({ ...shift, pauses: [[at(20), null]] });
    const off = liveEarnings.subscribe(() => {});
    expect(get(liveEarnings)).toBeCloseTo(83);
    vi.advanceTimersByTime(10 * MIN);
    expect(get(liveEarnings)).toBeCloseTo(83);
    off();
  });

  it('follows a rule changed in Settings, and earns nothing extra when idle', () => {
    vi.setSystemTime(at(20));
    setTimer(shift);
    const off = liveEarnings.subscribe(() => {});
    settings.update((s) => ({ ...s, supplements: [{ ...EVENING, unit: 'percent', amount: 50 }] }));
    expect(get(liveEarnings)).toBeCloseTo(100);
    setTimer(IDLE_TIMER);
    expect(get(liveSupplement)).toBe(0);
    off();
  });
});

describe('texts', () => {
  const row = (p: Partial<EntryRow> = {}): EntryRow => ({
    id: 'a', date: '2026-09-23', job_shift: 'Bar', time_in: '16:00', time_out: '22:00', minutes: 360, gross_minutes: 360,
    break_minutes: 0, break_auto: false, rate: 20, supplement: 6, overnight: false, display_date: '', time_out_display: '22:00',
    week_key: '2026-W39', note: '', ...p,
  });

  it('counts it in the saved and recovered shift', () => {
    expect(savedToastText(360, 20, false, 0, 6)).toContain('€126.00 earned');
    const seen: unknown[] = [];
    const note = recoveryEndNote('16:00', '22:00', 20, undefined, undefined, (...a) => (seen.push(a), 6));
    expect(note?.text).toContain('€126.00');
    expect(seen).toEqual([['22:00', 0]]);
  });

  it('explains the mark in Entries', () => {
    expect(supplementTitle(row(), 15)).toBe('€126.00 earned: €120.00 at €20.00/h and €6.00 of supplements');
    expect(supplementTitle(row({ rate: null }), 15)).toContain('€90.00 at €15.00/h');
    expect(supplementTitle(row({ supplement: 0 }), 15)).toBe('');
    expect(supplementTitle(row({ minutes: null }), 15)).toBe('');
  });

  it('keeps it in a filtered month', () => {
    const month: MonthData = {
      year: 2026, month: 9, label: '', pay_rate: 15,
      entries: [row(), row({ id: 'b', job_shift: 'Hall', supplement: 0 })],
      weeks: [{ key: '2026-W39', iso_year: 2026, week: 39, entry_ids: ['a', 'b'], minutes: 720, earnings: 246 }],
      total_minutes: 720, earnings: 246,
    };
    const seen = filterMonth(month, { job: 'Bar', text: '' });
    expect(seen.entries).toHaveLength(1);
    expect(seen.earnings).toBe(126);
    expect(seen.weeks[0].earnings).toBe(126);
  });

  it('comes to the same cent when the filter keeps every shift', async () => {
    window.history.replaceState(null, '', '/?mock&empty');
    const api = createMockApi();
    const s = await api.get_settings();
    if (!s.ok) throw new Error('no settings');
    const live = {
      ...s.settings,
      pay_rates: [{ from: '2000-01-01', rate: 20 }],
      supplements: [{ ...EVENING, days: [0, 1, 2, 3, 4, 5, 6], amount: 1.33 }],
    };
    expect(await api.save_settings(draftFromForm(formFromSettings(live), live))).toMatchObject({ status: 'saved' });
    for (let day = 1; day <= 20; day++) {
      const date = `2026-09-${String(day).padStart(2, '0')}`;
      await api.save_entry({ date, job_shift: 'Bar', time_in: '12:00', time_out: '19:15' });
    }
    const r = await api.list_month(2026, 9);
    if (!r.ok) throw new Error('no month');
    expect(r.data.entries.map((e) => e.supplement)).toEqual(Array(20).fill(1.66));
    expect(r.data.earnings).toBe(2933.25);
    const seen = filterMonth(r.data, { job: 'Bar', text: '' });
    expect(seen.entries).toHaveLength(20);
    expect([seen.earnings, ...seen.weeks.map((w) => w.earnings)]).toEqual([r.data.earnings, ...r.data.weeks.map((w) => w.earnings)]);
  });

  it('adds the extra to each shift once', () => {
    expect(earningsOf([{ minutes: 60, rate: 10, extra: 1.5 }, { minutes: 60, rate: 10 }])).toBe(21.5);
  });
});

describe('the settings form', () => {
  it('sends the whole list, as copies, and notices a change', () => {
    const live = { ...DEFAULT_SETTINGS, supplements: [EVENING] };
    const before = formFromSettings(live);
    const form = { ...before };
    expect(form.supplements[0].days).not.toBe(EVENING.days);
    expect(isDirty(before, form)).toBe(false);
    expect(draftFromForm(form, live).supplements).toEqual([EVENING]);
    form.supplements = [];
    expect(isDirty(before, form)).toBe(true);
    expect(draftFromForm(form, live).supplements).toEqual([]);
    expect(fieldOf('supplements')).toBe('supplements');
  });
});

describe('the mock backend', () => {
  let api: Api;
  const settle = async <T>(p: Promise<T>): Promise<T> => {
    await vi.runAllTimersAsync();
    return p;
  };
  /** Save in Settings with these rules (undefined: a draft without them). */
  const saveRules = async (supplements?: Supplement[]) => {
    const s = await settle(api.get_settings());
    if (!s.ok) throw new Error(s.status);
    return settle(api.save_settings({ ...draftFromForm(formFromSettings(s.settings), s.settings), supplements }));
  };
  beforeEach(() => {
    vi.useFakeTimers();
    window.history.replaceState(null, '', '/?mock');
    api = createMockApi();
  });
  afterEach(() => vi.useRealTimers());

  it('counts them in the entry, its month and the statistics', async () => {
    const saved = await settle(api.save_entry({ date: '2020-03-04', time_in: '16:00', time_out: '22:00', job_shift: 'Sales' } as never));
    if (!saved.ok) throw new Error(saved.status);
    const read = async () => {
      const m = await settle(api.list_month(2020, 3));
      const s = await settle(api.get_stats('2020-03-01', '2020-03-31', 'day'));
      if (!m.ok || !s.ok) throw new Error('no data');
      return { row: m.data.entries[0].supplement, month: m.data.earnings, week: m.data.weeks[0].earnings, stats: s.data.totals.earnings };
    };
    const plain = await read();
    expect(plain.row).toBe(0);
    const r = await saveRules([{ ...EVENING, name: ' Evening ', since: '2020-01-01' }]);
    if (!r.ok) throw new Error(r.status);
    expect(r.settings.supplements[0].name).toBe('Evening');
    const paid = await read();
    expect(paid.row).toBe(6);
    expect(paid.month - plain.month).toBeCloseTo(6);
    expect(paid.week - plain.week).toBeCloseTo(6);
    expect(paid.stats - plain.stats).toBeCloseTo(6);
  });

  it('refuses a bad rule, and leaves them alone when a draft has none', async () => {
    const bad = await saveRules([{ ...EVENING, amount: 0 }]);
    expect(bad).toMatchObject({ ok: false, status: 'invalid', field: 'supplements' });
    await saveRules([EVENING]);
    const r = await saveRules();
    expect(r.ok && r.settings.supplements).toEqual([EVENING]);
  });

  it('counts them toward the earnings medals', () => {
    const e = { id: '1', date: '2026-09-23', job_shift: 'Bar', time_in: '18:00', time_out: '22:00' } as WorkEntry;
    const cur = (rules: Supplement[]) =>
      evaluateAchievements([e], 8, 10, new Date(2026, 9, 1), [], rules).filter((a) => /earn|eur/.test(a.id)).map((a) => a.progress.cur);
    expect(cur([]).length).toBeGreaterThan(0);
    expect(Math.max(...cur([{ ...EVENING, amount: 10 }]))).toBeGreaterThan(Math.max(...cur([])));
  });
});
