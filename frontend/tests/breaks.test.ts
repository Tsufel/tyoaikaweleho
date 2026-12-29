// @vitest-environment jsdom
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const fakeApi = vi.hoisted(() => ({ save_entry: vi.fn() }));
vi.mock('../src/lib/api/bridge', () => ({ api: fakeApi, ready: Promise.resolve(), isMock: () => true }));

import type { EntryDraft, EntryRow } from '../src/lib/api/types';
import { autoBreak, breakByRule, breakRuleError, minutesText, parseBreak, timerBreak, untypedBreak } from '../src/lib/breaks';
import { DEFAULT_SETTINGS, settings } from '../src/lib/stores/settings';
import { durationNote } from '../src/lib/time';
import EntryModal from '../src/views/entries/EntryModal.svelte';
import { breakTitle, duplicateDraft, entryAsText, filterMonth } from '../src/views/entries/entriesLogic';
import { recoveryEndNote, savedToastText } from '../src/views/timer/timerLogic';

const RULE = { enabled: true, min_shift_minutes: 360, deduct_minutes: 30 };

const entry = (p: Partial<EntryRow> = {}): EntryRow => ({
  id: 'e1', date: '2026-09-22', job_shift: 'Bar', time_in: '09:00', time_out: '17:00', note: '',
  minutes: 450, gross_minutes: 480, break_minutes: 30, break_auto: true, rate: 20, supplement: 0,
  overnight: false, display_date: '', time_out_display: '17:00', week_key: '2026-W39', ...p,
});

describe('the rule', () => {
  it('takes the break from the limit on', () => {
    expect(autoBreak(359, RULE)).toBe(0);
    expect(autoBreak(360, RULE)).toBe(30);
    expect(autoBreak(480, { ...RULE, enabled: false })).toBe(0);
  });

  it('keeps an existing break while it is off, if it still fits', () => {
    const off = { ...RULE, enabled: false };
    expect(breakByRule(480, off, { break_minutes: 45, break_auto: false }).break_minutes).toBe(45);
    expect(breakByRule(45, off, { break_minutes: 45, break_auto: false }).break_minutes).toBe(0);
  });

  it('refuses a break as long as its shift, and anything not whole', () => {
    expect(breakRuleError(RULE)).toBeNull();
    for (const bad of [{ deduct_minutes: 0 }, { deduct_minutes: 241 }, { min_shift_minutes: 30 }, { min_shift_minutes: NaN }, { deduct_minutes: 7.5 }]) {
      expect(breakRuleError({ ...RULE, ...bad }), JSON.stringify(bad)).not.toBeNull();
    }
  });
});

describe('a pause under the automatic break', () => {
  const off = { ...RULE, enabled: false };
  // 08:00–14:05 with 20 min paused: saved with the automatic 30 min
  const saved = { break_minutes: 30, break_auto: true, paused_minutes: 20 };

  it('is kept by a shorter shift, however short', () => {
    expect(timerBreak(365, 20, RULE)).toEqual(saved);
    expect(breakByRule(350, RULE, saved)).toEqual({ ...saved, break_minutes: 20 });
    expect(breakByRule(15, RULE, saved).break_minutes).toBe(14);
    expect(breakByRule(365, RULE, { ...saved, break_minutes: 20 })).toEqual(saved);
    expect(breakByRule(25, off, saved).break_minutes).toBe(20);
    expect(breakByRule(0, RULE, saved)).toEqual({ break_minutes: 0, break_auto: false, paused_minutes: 20 });
  });

  it('shows in the dialog before the save', () => {
    const e = entry({ ...saved, gross_minutes: 365 });
    expect(untypedBreak(e, true, 350, RULE)).toBe(20);
    expect(untypedBreak({ ...e, gross_minutes: null, break_minutes: 0, break_auto: false }, true, 300, RULE)).toBe(20);
  });
});

describe('untypedBreak', () => {
  it('follows what a save does', () => {
    expect(untypedBreak(null, false, 480, RULE)).toBe(30);
    // made before the rule: unchanged times keep "no break", and so do new ones
    const old = entry({ break_minutes: 0, break_auto: false });
    expect(untypedBreak(old, false, 480, RULE)).toBe(0);
    expect(untypedBreak(old, true, 540, RULE)).toBe(0);
    // automatic: worked out again
    expect(untypedBreak(entry(), true, 300, RULE)).toBe(0);
    // an open shift gets its break as it's closed
    expect(untypedBreak(entry({ gross_minutes: null, break_minutes: 0, break_auto: false }), true, 480, RULE)).toBe(30);
    // typed: stays, also when it no longer fits (the save says so)
    expect(untypedBreak(entry({ break_auto: false }), true, 20, RULE)).toBe(30);
  });

  it('parses a typed break', () => {
    expect([parseBreak(' 45 '), parseBreak(''), parseBreak('0')]).toEqual([45, 0, 0]);
    for (const bad of ['7,5', '-5', 'x', '1e2']) expect(parseBreak(bad), bad).toBeNaN();
  });
});

describe('where breaks show', () => {
  it('in the texts', () => {
    expect([minutesText(30), minutesText(60), minutesText(75)]).toEqual(['30 min', '1 h', '1 h 15 min']);
    expect(breakTitle(entry())).toBe('8h 00m on the clock, 30 min break');
    expect(breakTitle(entry({ break_minutes: 0 }))).toBe('');
    expect(entryAsText(entry())).toContain('7h 30m (30 min break)');
    expect(durationNote('09:00', '17:00', 30).text).toBe('Duration: 8h 00m · 7h 30m paid');
    expect(savedToastText(450, 20, false, 30)).toBe('Shift saved — 7h 30m after a 30 min break · €150.00 earned');
    expect(recoveryEndNote('09:00', '17:00', 20, RULE)?.text).toBe('7h 30m after a 30 min break · €150.00');
  });

  it('a duplicate takes a typed break along, not an automatic one', () => {
    expect(duplicateDraft(entry(), [])).not.toHaveProperty('break_minutes');
    expect(duplicateDraft(entry({ break_auto: false }), []).break_minutes).toBe(30);
  });

  it('a filtered month earns each shift at its own rate', () => {
    const entries = [entry({ id: 'a', minutes: 60, rate: 10 }), entry({ id: 'b', minutes: 60, rate: 20 }), entry({ id: 'c', job_shift: 'Hall' })];
    const m = {
      year: 2026, month: 9, label: '', pay_rate: 99, entries, total_minutes: 0, earnings: 0,
      weeks: [{ key: '2026-W39', entry_ids: ['a', 'b', 'c'], minutes: 0, earnings: 0 } as never],
    };
    const f = filterMonth(m, { job: 'Bar', text: '' });
    expect([f.earnings, f.weeks[0].earnings, f.total_minutes]).toEqual([30, 30, 120]);
  });
});

describe('the shift form', () => {
  let host: HTMLElement;
  let app: Record<string, unknown> | undefined;
  const tick = () => new Promise((r) => setTimeout(r, 0));
  const input = (id: string) => document.getElementById(id) as HTMLInputElement;
  const type = (id: string, v: string) => {
    input(id).value = v;
    input(id).dispatchEvent(new Event('input', { bubbles: true }));
    flushSync();
  };
  const save = async () => {
    document.getElementById('entry-form')!.dispatchEvent(new Event('submit', { cancelable: true }));
    await tick();
    flushSync();
  };
  const open = (e: EntryRow | null, template: EntryDraft | null = null, onclose = vi.fn()) => {
    app = mount(EntryModal, { target: host, props: { entry: e, defaultDate: '2026-09-22', template, onclose } });
    flushSync();
    return onclose;
  };

  beforeEach(() => {
    // jsdom has no Web Animations; the modal's transitions call it
    Element.prototype.animate ??= function () {
      return { cancel() {}, finish() {}, pause() {}, play() {}, currentTime: 0, onfinish: null, finished: Promise.resolve() } as unknown as Animation;
    };
    host = document.body.appendChild(document.createElement('div'));
    settings.set({ ...DEFAULT_SETTINGS, break_rule: RULE });
    fakeApi.save_entry.mockReset();
    fakeApi.save_entry.mockResolvedValue({ ok: true, status: 'saved', entry: entry() });
  });
  afterEach(async () => {
    if (app) await unmount(app);
    app = undefined;
    host.remove();
    settings.set(DEFAULT_SETTINGS);
  });

  it('shows the automatic break of a new shift and leaves it to the save', async () => {
    open(null, { date: '2026-09-22', job_shift: 'Bar', time_in: '09:00', time_out: '17:00' });
    expect(input('em-break').value).toBe('30');
    expect(document.getElementById('em-duration')!.textContent).toContain('7h 30m paid');
    await save();
    const draft = fakeApi.save_entry.mock.calls[0][0];
    expect(draft).not.toHaveProperty('break_minutes');
    expect(draft).not.toHaveProperty('break_auto');
  });

  it('sends a typed break as a number', async () => {
    open(entry());
    type('em-break', '45');
    await save();
    expect(fakeApi.save_entry.mock.calls[0][0].break_minutes).toBe(45);
  });

  it('writes nothing when the typed break is the one already there', async () => {
    const onclose = open(entry());
    type('em-break', '3');
    type('em-break', '30');
    await save();
    expect(fakeApi.save_entry).not.toHaveBeenCalled();
    expect(onclose).toHaveBeenCalledWith({ entry: entry(), undo: null });
  });

  it("doesn't resend an untouched break with a note", async () => {
    open(entry({ break_auto: false }));
    type('em-note', 'hi');
    await save();
    expect(fakeApi.save_entry.mock.calls[0][0]).not.toHaveProperty('break_minutes');
  });

  it('offers the automatic break on a shift from before the rule', async () => {
    open(entry({ break_minutes: 0, break_auto: false, minutes: 480 }));
    expect(input('em-break').value).toBe('0');
    const btn = [...document.querySelectorAll('button')].find((b) => b.textContent?.includes('Use the automatic break'))!;
    btn.click();
    flushSync();
    expect(input('em-break').value).toBe('30');
    await save();
    expect(fakeApi.save_entry.mock.calls[0][0].break_auto).toBe(true);
  });

  it('keeps a bad break on screen with its reason, unsaved', async () => {
    open(entry());
    type('em-break', '7,5');
    await save();
    expect(fakeApi.save_entry).not.toHaveBeenCalled();
    expect(document.getElementById('em-break-note')?.textContent).toContain('whole minutes');
  });

  it("shows the server's word on a break that doesn't fit", async () => {
    fakeApi.save_entry.mockResolvedValue({ ok: false, status: 'invalid', field: 'break_minutes', message: 'The break must be shorter than the shift.' });
    open(entry());
    type('em-break', '500');
    await save();
    expect(document.getElementById('em-break-note')?.textContent).toContain('shorter than the shift');
  });
});
