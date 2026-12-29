// @vitest-environment jsdom
import { cleanup, render, waitFor } from '@testing-library/svelte';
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
const bridge = vi.hoisted(() => ({ api: {} as import('../src/lib/api/types').Api }));
vi.mock('../src/lib/api/bridge', () => ({
  api: new Proxy({}, { get: (_, k) => (bridge.api as unknown as Record<PropertyKey, unknown>)[k] }),
  ready: Promise.resolve(),
  isMock: () => true,
}));

const { createMockApi } = await import('../src/lib/api/mock');
const { runCommand } = await import('../src/lib/shortcuts');
const { month, refreshMonth, setViewMonth } = await import('../src/lib/stores/entries');
const { clearToasts, toasts } = await import('../src/lib/stores/toasts');
const { default: EntriesView } = await import('../src/views/entries/EntriesView.svelte');

beforeEach(async () => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date(2026, 11, 29, 12) });
  window.history.replaceState(null, '', '/?mock&empty');
  vi.spyOn(console, 'info').mockImplementation(() => {});
  bridge.api = createMockApi();
  await bridge.api.save_entry({ date: '2026-12-01', job_shift: 'Sales', time_in: '08:00', time_out: '16:00' });
  await setViewMonth(2026, 12);
  await refreshMonth();
  render(EntriesView);
});

afterEach(() => {
  cleanup();
  clearToasts();
  month.set(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('the toast after an export', () => {
  const exported = async () => {
    expect(runCommand('export')).toBe(true);
    await waitFor(() => expect(get(toasts)).toHaveLength(1), { timeout: 3000 });
    return get(toasts)[0];
  };

  it('says where the file is and offers Show in folder', async () => {
    const t = await exported();
    expect(t.message).toBe('Timesheet saved to:\nC:\\Users\\you\\Documents\\Hours December 2026.xlsx');
    expect(t).toMatchObject({ tone: 'success', label: 'Show in folder', ms: 10000 });
  });

  it('names the dates that could not be read, and stays longer', async () => {
    const message =
      'Timesheet saved to:\nC:\\Hours.xlsx\n\nCould not read the times on 11.12.2026. That shift is in the file as text and counts as 0 hours.';
    vi.spyOn(bridge.api, 'export_month').mockResolvedValue({ ok: true, status: 'saved', message, path: 'C:\\Hours.xlsx' });
    const t = await exported();
    expect(t.message).toBe(message);
    expect(t).toMatchObject({ label: 'Show in folder', ms: 20000 });
  });
});
