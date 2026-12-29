// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.hoisted(() => {
  // jsdom has neither
  const mq = { matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} };
  window.matchMedia ??= (() => mq) as unknown as typeof window.matchMedia;
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
  Element.prototype.animate ??= function () {
    return { cancel() {}, finish() {}, onfinish: null, currentTime: 0, effect: null } as unknown as Animation;
  };
  Element.prototype.getAnimations ??= () => [];
});
// the whole Settings page takes jsdom a while when every test file runs at once
vi.setConfig({ testTimeout: 20_000 });
const bridge = vi.hoisted(() => ({ api: {} as import('../src/lib/api/types').Api }));
vi.mock('../src/lib/api/bridge', () => ({
  api: new Proxy({}, { get: (_, k) => (bridge.api as unknown as Record<PropertyKey, unknown>)[k] }),
  ready: Promise.resolve(),
  isMock: () => true,
}));

const { createMockApi } = await import('../src/lib/api/mock');
const { emitEvent } = await import('../src/lib/api/events');
const { toIsoDate } = await import('../src/lib/time');
const { applySettings, settings, DEFAULT_SETTINGS } = await import('../src/lib/stores/settings');
const { clearToasts } = await import('../src/lib/stores/toasts');
const { balanceFault, balanceOf, draftFromForm, formFromSettings, isDirty } = await import('../src/views/settings/settingsLogic');
const { default: SettingsView } = await import('../src/views/settings/SettingsView.svelte');
const { default: BalanceCard } = await import('../src/views/stats/BalanceCard.svelte');

const RULE = { enabled: true, from: '2026-11-01', day_minutes: 450, days: [0, 1, 2, 3, 4], opening_minutes: 0 };

async function begin(balance = false) {
  window.history.replaceState(null, '', '/?mock&empty');
  vi.spyOn(console, 'info').mockImplementation(() => {});
  bridge.api = createMockApi();
  const r = await bridge.api.get_settings();
  if (!r.ok) throw new Error('no settings');
  applySettings({ ...r.settings, balance: balance ? RULE : r.settings.balance }, r.shifts);
}

beforeEach(() => {
  // a Friday morning, before any work
  vi.useFakeTimers({ toFake: ['Date'], now: new Date(2026, 11, 11, 8) });
});
afterEach(() => {
  cleanup();
  clearToasts();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('Settings → Time balance, the form', () => {
  const form = () => formFromSettings({ ...DEFAULT_SETTINGS, balance: { ...RULE, opening_minutes: -210 } });

  it('reads back what it was given', () => {
    const f = form();
    expect([f.balance_hours, f.balance_from, f.balance_opening]).toEqual(['7:30', '1.11.2026', '-3:30']);
    expect(balanceOf(f)).toEqual({ ...RULE, opening_minutes: -210 });
    expect(draftFromForm(f, DEFAULT_SETTINGS).balance).toEqual(balanceOf(f));
    expect(isDirty(f, form())).toBe(false);
    expect(isDirty(form(), { ...f, balance_opening: '2' })).toBe(true);
    expect(isDirty(form(), { ...f, balance_days: [0, 1, 2] })).toBe(true);
  });

  it('points at the part that is wrong', () => {
    expect(balanceFault({ ...form(), balance_hours: '25' })).toBe('day_minutes');
    expect(balanceFault({ ...form(), balance_days: [] })).toBe('days');
    expect(balanceFault({ ...form(), balance_from: 'soon' })).toBe('from');
    expect(balanceFault({ ...form(), balance_opening: 'x' })).toBe('opening_minutes');
  });

  it("switched off, fields that aren't on screen don't hold up Save", () => {
    const rule = balanceOf({ ...form(), balance_enabled: false, balance_hours: 'x' });
    expect(rule).toMatchObject({ enabled: false, day_minutes: 450 });
  });
});

describe('Settings → Time balance, on screen', () => {
  const field = (name: string) => screen.getByLabelText<HTMLInputElement>(name);
  const save = () => fireEvent.click(screen.getByRole('button', { name: 'Save' }));

  it('opens with the switch, marks what is wrong, and saves', async () => {
    await begin();
    render(SettingsView);
    expect(screen.queryByLabelText('Hours per day')).toBeNull();
    await fireEvent.click(screen.getByRole('switch', { name: 'Time balance' }));
    expect(field('Hours per day').value).toBe('7:30');
    expect(document.body.textContent).toContain('37 h 30 min a week.');

    await fireEvent.input(field('with a balance of'), { target: { value: 'lots' } });
    await save();
    await waitFor(() => expect(document.getElementById('set-balance-error')?.textContent).toContain('at most 1000 hours'));
    expect(document.activeElement).toBe(field('with a balance of'));
    expect(field('with a balance of').getAttribute('aria-invalid')).toBe('true');

    await fireEvent.input(field('with a balance of'), { target: { value: '-3:30' } });
    await fireEvent.input(field('Counting from'), { target: { value: '1.1.2027' } });
    const days = within(screen.getByRole('group', { name: 'Workdays' }));
    await fireEvent.click(days.getByRole('button', { name: 'Friday' }));
    await save();
    await waitFor(async () => {
      const r = await bridge.api.get_settings();
      expect(r.ok && r.settings.balance).toEqual({
        enabled: true,
        from: '2027-01-01',
        day_minutes: 450,
        days: [0, 1, 2, 3],
        opening_minutes: -210,
      });
    });
  });

  it('asks which year a past day without one is, and about 7.30', async () => {
    await begin(true);
    const sent = vi.spyOn(bridge.api, 'save_settings');
    render(SettingsView);
    const error = () => document.getElementById('set-balance-error')?.textContent;
    const read = () => document.getElementById('set-balance-read')?.textContent?.replace(/\s/g, ' ');
    await fireEvent.input(field('Counting from'), { target: { value: '1.1.' } });
    expect(read()).toBe('Counts from 1.1.2026 with 0 min.');
    await save();
    await waitFor(() => expect(error()).toContain('Which year? Type 1.1.2026 or 1.1.2027.'));
    expect(document.activeElement).toBe(field('Counting from'));
    expect(field('Counting from').getAttribute('aria-invalid')).toBe('true');

    await fireEvent.input(field('Counting from'), { target: { value: '1.1.2026' } });
    await fireEvent.input(field('with a balance of'), { target: { value: '7.30' } });
    expect(read()).toBe('Type the hours like 7:30 or 7,5.');
    await save();
    await waitFor(() => expect(error()).toContain('Type the hours like 7:30 or 7,5.'));
    expect(document.activeElement).toBe(field('with a balance of'));
    expect(sent).not.toHaveBeenCalled();

    await fireEvent.input(field('with a balance of'), { target: { value: '7,5' } });
    expect(read()).toBe('Counts from 1.1.2026 with +7 h 30 min.');
    await save();
    // applied too, or it would reach into the next test
    await waitFor(() => expect(get(settings).balance).toMatchObject({ from: '2026-01-01', opening_minutes: 450 }));
    expect(sent).toHaveBeenCalledTimes(1);
  });
});

describe('the Stats card', () => {
  const card = () => screen.findByRole('region', { name: 'Time balance' });
  const text = (el: Element) => el.textContent!.replace(/\s+/g, ' ').trim();
  const answer = (over: object = {}) =>
    vi.spyOn(bridge.api, 'get_balance').mockImplementation(async () => ({
      ok: true,
      status: 'ok',
      data: {
        enabled: true,
        from: '2026-08-01',
        as_of: '2026-12-10',
        opening_minutes: 0,
        balance_minutes: 195,
        week: { worked: 1800, target: 1350 },
        month: { worked: 3000, target: 3045 },
        months: [8, 9, 10, 11, 12].map((m) => ({
          key: `2026-${String(m).padStart(2, '0')}`,
          label: `Month ${m}`,
          worked: 600,
          target: 570,
          balance: 30 * (m - 7),
        })),
        ...over,
      },
    }) as never);

  it('is left out while the balance is off', async () => {
    await begin();
    const asked = answer();
    render(BalanceCard);
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText('Time balance')).toBeNull();
    expect(asked).not.toHaveBeenCalled();
  });

  it('has the balance, the week, the month and the latest months first', async () => {
    await begin(true);
    answer();
    render(BalanceCard);
    const el = await card();
    expect(text(el)).toContain('1.8.2026 to yesterday');
    expect(text(el)).toContain('+3 h 15 min');
    expect(text(el)).toContain('This week +7 h 30 min 30 h of 22 h 30 min');
    expect(text(el)).toContain('This month −45 min');
    const rows = () => within(el).getAllByRole('rowheader').map((h) => h.textContent);
    expect(rows()).toEqual(['Month 12', 'Month 11', 'Month 10']);
    await fireEvent.click(within(el).getByRole('button', { name: 'Show all 5 months' }));
    expect(rows()).toHaveLength(5);
  });

  it('says when it starts, if that is still ahead', async () => {
    await begin(true);
    answer({ from: '2027-01-01', months: [], balance_minutes: -60, week: { worked: 0, target: 0 }, month: { worked: 0, target: 0 } });
    render(BalanceCard);
    const el = await card();
    expect(text(el)).toContain('Counting starts 1.1.2027');
    expect(text(el)).toContain('−1 h');
    expect(text(el)).not.toContain('This week');
  });

  it('reads the balance again on a new day', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'], now: new Date(2026, 11, 11, 23, 50) });
    await begin(true);
    const asked = answer({ as_of: '2026-12-11' });
    render(BalanceCard);
    const el = await card();
    expect(text(el)).toContain('to today');
    vi.advanceTimersByTime(5 * 60_000);
    await tick();
    expect(asked).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(10 * 60_000);
    await tick();
    expect(asked).toHaveBeenCalledTimes(2);
    await waitFor(() => expect(text(el)).toContain('to yesterday'));
  });

  it('follows a change to the shifts', async () => {
    await begin(true);
    const r = await bridge.api.get_settings();
    if (!r.ok) throw new Error('no settings');
    const f = formFromSettings({ ...r.settings, balance: { ...RULE, from: toIsoDate(new Date()) } });
    await bridge.api.save_settings(draftFromForm(f, get(settings)));
    render(BalanceCard);
    const el = await card();
    expect(text(el)).toContain('0 min');
    await bridge.api.save_entry({ date: '2026-12-11', job_shift: 'Sales', time_in: '00:00', time_out: '08:30' });
    emitEvent('data:changed', { reason: 'import' });
    await waitFor(() => expect(text(el)).toContain('+1 h'));
    expect(text(el)).toContain('to today');
  });
});
