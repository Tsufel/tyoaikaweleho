import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
vi.mock('../src/lib/api/bridge', () => ({ api: {}, ready: Promise.resolve(), isMock: () => true }));

import { createMockApi } from '../src/lib/api/mock';
import type { Api, Pause, TimerState, WorkEntry } from '../src/lib/api/types';
import { roundPause, timerBreak } from '../src/lib/breaks';
import { remindersError, REMINDERS_DEFAULT } from '../src/lib/reminders';
import { endedNote, roundedNote } from '../src/lib/stores/keepExact';
import { elapsedSeconds, IDLE_TIMER, isPaused, liveEarnings, pausedMs, pausedSince, setTimer } from '../src/lib/stores/timer';
import { pausedText, recoveryEndNote } from '../src/views/timer/timerLogic';

const at = (h: number, m: number, s = 0) => new Date(2026, 8, 23, h, m, s).getTime();
const MIN = 60_000;

describe('pausedMs', () => {
  const lunch: Pause = [at(11, 0), at(11, 30)];

  it('adds up the pauses, an open one to the end', () => {
    expect(pausedMs(undefined, at(8, 0), at(16, 0))).toBe(0);
    expect(pausedMs([lunch, [at(14, 0), null]], at(8, 0), at(14, 10))).toBe(40 * MIN);
  });

  it('counts only what lies between the start and the end', () => {
    expect(pausedMs([lunch], at(11, 20), at(16, 0))).toBe(10 * MIN);
    expect(pausedMs([lunch], at(12, 0), at(16, 0))).toBe(0);
    expect(pausedMs([lunch], at(8, 0), at(11, 5))).toBe(5 * MIN);
    expect(pausedMs([[at(11, 0), null]], at(8, 0), at(10, 0))).toBe(0);
  });
});

describe('the clock with pauses', () => {
  const shift: TimerState = { ...IDLE_TIMER, running: true, start_iso: '2026-09-23T08:00:00', start_epoch_ms: at(8, 0), pay_rate: 20 };
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(at(12, 0));
  });
  afterEach(() => {
    setTimer(IDLE_TIMER);
    vi.useRealTimers();
  });

  it('shows worked time and earnings, and stands still while paused', () => {
    const seen: number[] = [];
    const off = elapsedSeconds.subscribe((s) => seen.push(s));
    setTimer({ ...shift, pauses: [[at(11, 0), null]] });
    expect(get(isPaused)).toBe(true);
    expect(get(pausedSince)).toBe(at(11, 0));
    expect(seen.at(-1)).toBe(3 * 3600);
    expect(get(liveEarnings)).toBe(60);
    const ticks = seen.length;
    vi.advanceTimersByTime(5 * MIN);
    expect(seen.length).toBe(ticks);
    expect(vi.getTimerCount()).toBe(0);

    setTimer({ ...shift, pauses: [[at(11, 0), at(12, 5)]] });
    expect(get(isPaused)).toBe(false);
    vi.advanceTimersByTime(10_100);
    expect(seen.at(-1)).toBe(3 * 3600 + 10);
    off();
  });
});

describe('the break of a paused shift', () => {
  const rule = { enabled: true, min_shift_minutes: 360, deduct_minutes: 30 };

  it('is the longer of the pause and the automatic break', () => {
    expect(timerBreak(480, 45, rule)).toEqual({ break_minutes: 45, break_auto: false });
    expect(timerBreak(480, 10, rule)).toEqual({ break_minutes: 30, break_auto: true, paused_minutes: 10 });
    expect(timerBreak(480, 0, rule)).toEqual({ break_minutes: 30, break_auto: true });
    expect(timerBreak(480, 10, { ...rule, enabled: false })).toEqual({ break_minutes: 10, break_auto: false });
    expect(timerBreak(20, 20, { ...rule, enabled: false }).break_minutes).toBe(19);
  });

  it('rounds to 15 minutes only with a rounded shift', () => {
    expect(roundPause(480, 33, 30)).toBe(30);
    expect(roundPause(480, 38, 30)).toBe(45);
    expect(roundPause(454, 33, 30)).toBe(33);
    expect(roundPause(15, 13, 15)).toBe(13);
  });
});

describe('pause wording', () => {
  const before = { time_in: '08:00', time_out: '16:00', break_minutes: 33 } as WorkEntry;

  it('says what the rounding changed', () => {
    const rounded = { before, token: 't' } as never;
    expect(roundedNote(rounded, { ...before, break_minutes: 30 })).toBe('Break rounded from 33 min');
    expect(roundedNote(rounded, { ...before, time_in: '08:15' })).toBe('Rounded from 08:00–16:00');
    expect(roundedNote(undefined, before)).toBe('');
  });

  it('says when a shift ended at its pause', () => {
    expect(endedNote('Saved.', true)).toBe('Saved. Ended when you paused');
    expect(endedNote('Saved.', undefined)).toBe('Saved.');
  });

  it('names the day of an older pause', () => {
    expect(pausedText(at(11, 30), new Date(at(12, 0)))).toBe('Paused since 11:30');
    expect(pausedText(at(11, 30), new Date(at(12, 0) + 86_400_000))).toBe('Paused since Wed 11:30');
  });

  it('recovery takes the pause or the automatic break, whichever is longer', () => {
    const rule = { enabled: true, min_shift_minutes: 360, deduct_minutes: 30 };
    expect(recoveryEndNote('09:00', '17:00', 20, rule, () => 60)?.text).toBe('7h 00m after a 1 h break · €140.00');
    expect(recoveryEndNote('09:00', '17:00', 20, rule, () => 5)?.text).toBe('7h 30m after a 30 min break · €150.00');
  });
});

describe('mock pauses', () => {
  let api: Api;
  const go = (h: number, m: number) => vi.setSystemTime(new Date(at(h, m)));
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] });
    go(10, 0);
    api = createMockApi();
  });
  afterEach(() => vi.useRealTimers());

  const stop = async () => {
    let r = await api.timer_stop('button');
    if (r.status === 'needs_confirm') {
      r = await api.timer_stop('button', [{ kind: r.confirm.kind, choice: r.confirm.default!, token: r.confirm.token }]);
    }
    return r;
  };
  /** 08:00 start, paused 11:00–11:33. */
  const lunchShift = async () => {
    window.__welehoMock!.setRunning(2);
    go(11, 0);
    await api.timer_pause();
    go(11, 33);
    return api.timer_resume();
  };

  it('needs a running shift', async () => {
    for (const r of [await api.timer_pause(), await api.timer_resume()]) {
      expect(r.status === 'error' && r.error.code).toBe('not_running');
    }
  });

  it('pausing twice keeps the first moment, and a failed save changes nothing', async () => {
    window.__welehoMock!.setRunning(2);
    await api.timer_pause();
    go(10, 5);
    const again = await api.timer_pause();
    expect(again.timer!.pauses).toEqual([[at(10, 0), null]]);
    window.__welehoMock!.failSave = true;
    const r = await api.timer_resume();
    expect(r.status === 'error' && r.error.code).toBe('save_failed');
    expect(r.timer!.pauses).toEqual([[at(10, 0), null]]);
  });

  it('saves the paused time as the break', async () => {
    expect((await lunchShift()).timer!.pauses).toEqual([[at(11, 0), at(11, 33)]]);
    go(16, 0);
    const r = await stop();
    expect(r).toMatchObject({ status: 'saved', entry: { time_in: '08:00', time_out: '16:00', break_minutes: 33, break_auto: false } });
    expect('ended_at_pause' in r && r.ended_at_pause).toBeFalsy();
  });

  it('a shortened shift keeps its pause until a break is chosen by hand', async () => {
    const s = await api.get_settings();
    if (!s.ok) throw new Error('settings');
    const { reminders: _r, autostart: _a, pay_rate_text: _t, ...draft } = s.settings;
    const rule = { enabled: true, min_shift_minutes: 360, deduct_minutes: 45 };
    expect((await api.save_settings({ ...draft, break_rule: rule } as never)).ok).toBe(true);
    await lunchShift();
    go(14, 5);
    const r = await stop();
    if (r.status !== 'saved' || !r.entry) throw new Error('not saved');
    expect(r.entry).toMatchObject({ break_minutes: 45, break_auto: true, paused_minutes: 33 });
    const { id, date, job_shift, time_in } = r.entry;
    const edit = { id, date, job_shift, time_in, time_out: '13:50' };
    expect(await api.update_entry_field(id, 'time_out', '13:50')).toMatchObject({ entry: { break_minutes: 33, minutes: 317 } });
    expect(await api.save_entry({ ...edit, time_out: '14:10' })).toMatchObject({ entry: { break_minutes: 45, paused_minutes: 33 } });
    const byHand = await api.save_entry({ ...edit, break_auto: true });
    expect(byHand).toMatchObject({ entry: { break_minutes: 0 } });
    expect(byHand.status === 'saved' && byHand.entry).not.toHaveProperty('paused_minutes');
  });

  it('stopping while paused ends the shift when the pause began', async () => {
    await lunchShift();
    go(16, 2);
    await api.timer_pause();
    go(21, 0);
    expect(await stop()).toMatchObject({ status: 'saved', ended_at_pause: true, entry: { time_out: '16:02', break_minutes: 33 } });
  });

  it('rounds the break with the shift, and keeps the exact one for Keep exact', async () => {
    const s = await api.get_settings();
    if (!s.ok) throw new Error('settings');
    await lunchShift();
    const { reminders: _r, autostart: _a, pay_rate_text: _t, ...draft } = s.settings;
    const saved = await api.save_settings({ ...draft, rounding: { enabled: true, mode: 'nearest', step: 30 } } as never);
    expect(saved.ok).toBe(true);
    go(16, 0);
    expect(await stop()).toMatchObject({
      entry: { time_in: '08:00', time_out: '16:00', break_minutes: 30 },
      rounded: { before: { time_in: '08:00', time_out: '16:00', break_minutes: 33 } },
    });
  });

  it("the start can't move past an open pause", async () => {
    window.__welehoMock!.setRunning(2);
    await api.timer_pause();
    go(10, 30);
    const t = (await api.get_timer()) as { timer: TimerState };
    const r = await api.timer_adjust(t.timer.start_iso!, '10:15', null);
    expect(r).toMatchObject({ status: 'invalid', field: 'time' });
    expect(r.status === 'invalid' && r.message).toContain('10:00');
  });
});

describe('mock reminders and Windows settings', () => {
  let api: Api;
  beforeEach(() => (api = createMockApi()));

  it('checks the reminders and leaves them alone when left out', async () => {
    expect(remindersError(REMINDERS_DEFAULT)).toBeNull();
    for (const bad of [{ long_hours: 0 }, { long_hours: 24 }, { long_hours: 1.5 }, { start_time: '9' }, { start_days: [1, 1] }, { start: true, start_days: [] }]) {
      expect(remindersError({ ...REMINDERS_DEFAULT, ...bad }), JSON.stringify(bad)).toBeTruthy();
    }
    const s = await api.get_settings();
    if (!s.ok) throw new Error('settings');
    const { reminders: _r, autostart: _a, pay_rate_text: _t, ...draft } = s.settings;
    const bad = await api.save_settings({ ...draft, reminders: { ...REMINDERS_DEFAULT, start: true, start_days: [] } } as never);
    expect(bad).toMatchObject({ status: 'invalid', field: 'reminders' });
    const good = await api.save_settings({ ...draft, reminders: { ...REMINDERS_DEFAULT, long_hours: 8 } } as never);
    expect(good).toMatchObject({ settings: { reminders: { long_hours: 8 } } });
    expect(await api.save_settings(draft as never)).toMatchObject({ settings: { reminders: { long_hours: 8 } } });
  });

  it('starts with Windows off, and turns it on', async () => {
    expect(await api.get_settings()).toMatchObject({ settings: { autostart: { available: true, on: false } } });
    expect(await api.set_autostart(true)).toMatchObject({ status: 'saved', settings: { autostart: { available: true, on: true } } });
  });
});
