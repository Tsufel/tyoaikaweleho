// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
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
const bridge = vi.hoisted(() => ({ api: {} as import('../src/lib/api/types').Api }));
vi.mock('../src/lib/api/bridge', () => ({
  api: new Proxy({}, { get: (_, k) => (bridge.api as unknown as Record<PropertyKey, unknown>)[k] }),
  ready: Promise.resolve(),
  isMock: () => true,
}));

const { createMockApi } = await import('../src/lib/api/mock');
const { default: StatsView } = await import('../src/views/stats/StatsView.svelte');

const header = () => `${document.querySelector('.title h2')!.textContent}: ${document.querySelector('.title .range')!.textContent}`;
const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
const choose = (name: string) => fireEvent.click(screen.getByRole('radio', { name }));

/** The window comes back from the tray on another day. */
const comeBack = async (to: Date) => {
  vi.setSystemTime(to);
  await fireEvent.focus(window);
};

describe('Stats left open past a new day', () => {
  const asked = vi.fn();

  beforeEach(async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(2026, 11, 30, 16) });
    window.history.replaceState(null, '', '/?mock&empty');
    vi.spyOn(console, 'info').mockImplementation(() => {});
    bridge.api = createMockApi();
    const real = bridge.api.get_stats;
    bridge.api.get_stats = (...a) => (asked(a[0], a[1]), real(...a));
    render(StatsView);
    await choose('This month');
    await waitFor(() => expect(header()).toBe('This month: 1 Dec – 31 Dec 2026'));
    asked.mockClear();
  });
  afterEach(() => {
    cleanup();
    asked.mockReset();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('goes on to the new month', async () => {
    await comeBack(new Date(2027, 0, 4, 8));
    expect(header()).toBe('This month: 1 Jan – 31 Jan 2027');
    await waitFor(() => expect(asked).toHaveBeenCalledWith('2027-01-01', '2027-01-31'));
    await press('Previous period');
    expect(header()).toBe('Last month: 1 Dec – 31 Dec 2026');
  });

  it('reads the same month again on a new day in it', async () => {
    await comeBack(new Date(2026, 11, 31, 8));
    expect(header()).toBe('This month: 1 Dec – 31 Dec 2026');
    await waitFor(() => expect(asked).toHaveBeenCalledWith('2026-12-01', '2026-12-31'));
  });

  it('stays on a month the user went to', async () => {
    await press('Previous period');
    expect(header()).toBe('Last month: 1 Nov – 30 Nov 2026');
    await comeBack(new Date(2027, 0, 4, 8));
    expect(header()).toBe('November 2026: 1 Nov – 30 Nov 2026');
    await press('Next period');
    expect(header()).toBe('Last month: 1 Dec – 31 Dec 2026');
    await press('Next period');
    expect(header()).toBe('This month: 1 Jan – 31 Jan 2027');
  });

  it('stays on three months the user went to', async () => {
    await choose('Last 3 months');
    await press('Previous period');
    expect(header()).toBe('3 months: 1 Jul – 30 Sep 2026');
    await comeBack(new Date(2027, 0, 4, 8));
    expect(header()).toBe('3 months: 1 Jul – 30 Sep 2026');
    await press('Now');
    expect(header()).toBe('Last 3 months: 1 Nov 2026 – 31 Jan 2027');
  });
});
