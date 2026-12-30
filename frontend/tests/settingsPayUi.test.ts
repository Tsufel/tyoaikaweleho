// @vitest-environment jsdom
import { flushSync, mount, tick, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const save = vi.hoisted(() => vi.fn());
vi.mock('../src/lib/api/bridge', () => ({
  api: new Proxy({}, { get: (_, k) => (k === 'save_settings' ? save : async () => ({ ok: false, status: 'error', error: { code: 'internal', message: '' } })) }),
  ready: Promise.resolve(),
  isMock: () => true,
}));

import type { PayRateRow } from '../src/lib/api/types';
import { DEFAULT_SETTINGS, settings } from '../src/lib/stores/settings';
import { toIsoDate } from '../src/lib/time';
import SettingsView from '../src/views/settings/SettingsView.svelte';

const START = '2000-01-01';
const ahead = `${new Date().getFullYear() + 1}-02-01`;

describe('Include pay in the export card', () => {
  it('says that the Full timesheet always shows pay, for both formats', async () => {
    // neither exists in jsdom
    globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
    Element.prototype.animate ??= function () {
      return { cancel() {}, finish() {}, pause() {}, play() {}, currentTime: 0, onfinish: null, finished: Promise.resolve() } as unknown as Animation;
    };
    const host = document.body.appendChild(document.createElement('div'));
    for (const export_format of ['Simple', 'Full'] as const) {
      settings.set({ ...DEFAULT_SETTINGS, export_format });
      const app = mount(SettingsView, { target: host });
      flushSync();
      const card = host.querySelector('[aria-labelledby="s-out"]')!;
      expect(card.textContent!.split('The Full timesheet always shows pay.')).toHaveLength(2);
      expect(card.textContent).toContain('to Simple timesheets and CSV files.');
      // stands out when it matters
      expect(!!card.querySelector('.pay-warning')).toBe(export_format === 'Full');
      expect(card.querySelector<HTMLButtonElement>('[aria-label="Include pay in export"]')!.matches(':disabled')).toBe(false);
      await unmount(app);
    }
    host.remove();
    settings.set(DEFAULT_SETTINGS);
  });
});

describe('a rate change left in the add row', () => {
  let app: ReturnType<typeof mount> | undefined;
  let host: HTMLElement;
  const input = (id: string) => document.getElementById(id) as HTMLInputElement;
  const type = (id: string, text: string) => {
    input(id).value = text;
    input(id).dispatchEvent(new Event('input', { bubbles: true }));
    flushSync();
  };
  const press = async (label: string) => {
    [...document.querySelectorAll('button')].find((b) => b.textContent?.trim().startsWith(label))!.click();
    await tick();
    flushSync();
  };
  const unsaved = () => !!document.querySelector('.unsaved');
  const open = (pay_rates: PayRateRow[]) => {
    settings.set({ ...DEFAULT_SETTINGS, pay_rate: 18, pay_rate_text: '18', pay_rates });
    app = mount(SettingsView, { target: host });
    flushSync();
  };

  beforeEach(() => {
    // neither exists in jsdom
    globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
    Element.prototype.animate ??= function () {
      return { cancel() {}, finish() {}, pause() {}, play() {}, currentTime: 0, onfinish: null, finished: Promise.resolve() } as unknown as Animation;
    };
    host = document.body.appendChild(document.createElement('div'));
    save.mockReset();
    save.mockResolvedValue({ ok: false, status: 'invalid', field: 'default_start_time', message: 'no' });
  });
  afterEach(async () => {
    if (app) await unmount(app);
    app = undefined;
    host.remove();
    settings.set(DEFAULT_SETTINGS);
  });

  it('is unsaved work, and Save adds it', async () => {
    open([{ from: START, rate: 18 }]);
    await press('Add a rate change');
    expect(unsaved()).toBe(false);
    type('set-rate-add-date', ahead);
    type('set-rate-add', '20,5');
    expect(unsaved()).toBe(true);
    await press('Save');
    expect(save.mock.calls[0][0].pay_rates).toEqual([{ from: START, rate: 18 }, { from: ahead, rate: 20.5 }]);
  });

  it('holds Save up while it is half typed, and Cancel clears it', async () => {
    open([{ from: START, rate: 18 }]);
    await press('Add a rate change');
    type('set-rate-add-date', ahead);
    await press('Save');
    expect(save).not.toHaveBeenCalled();
    expect(host.textContent).toContain('Enter the hourly rate');
    expect(document.activeElement?.id).toBe('set-rate-add');
    await press('Cancel');
    expect(unsaved()).toBe(false);
    await press('Add a rate change');
    expect(input('set-rate-add-date').value).toBe('');
    await press('Save');
    expect(save.mock.calls[0][0].pay_rates).toEqual([{ from: START, rate: 18 }]);
  });

  it('asks which year a past date without one is', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(2026, 11, 29, 12) });
    try {
      open([{ from: START, rate: 18 }]);
      await press('Add a rate change');
      type('set-rate-add-date', '1.1.');
      type('set-rate-add', '20');
      expect(host.querySelector('#set-rate-add-note')!.textContent).toBe('Read as 1.1.2026.');
      await press('Save');
      expect(save).not.toHaveBeenCalled();
      expect(host.querySelector('#set-rate-add-note')!.textContent).toContain('Which year? Type 1.1.2026 or 1.1.2027.');
      expect(document.activeElement?.id).toBe('set-rate-add-date');
      type('set-rate-add-date', '1.1.2027');
      await press('Save');
      expect(save.mock.calls[0][0].pay_rates).toEqual([{ from: START, rate: 18 }, { from: '2027-01-01', rate: 20 }]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("asks the year of the new rate's own date too", async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(2026, 11, 29, 12) });
    try {
      open([{ from: START, rate: 18 }]);
      type('set-rate', '25');
      await press('From a date');
      type('set-rate-from', '1.1.');
      await press('Save');
      expect(save).not.toHaveBeenCalled();
      expect(host.querySelector('#set-rate-from-note')!.textContent).toContain('Which year? Type 1.1.2026 or 1.1.2027.');
      expect(document.activeElement?.id).toBe('set-rate-from');
      type('set-rate-from', '1.1.2027');
      await press('Save');
      expect(save.mock.calls[0][0].pay_rates).toEqual([{ from: START, rate: 18 }, { from: '2027-01-01', rate: 25 }]);
    } finally {
      vi.useRealTimers();
    }
  });

  it('lets an unreadable pay rate be reported first', async () => {
    open([{ from: START, rate: 18 }]);
    await press('Add a rate change');
    type('set-rate-add-date', ahead);
    type('set-rate', 'x');
    await press('Save');
    expect(save.mock.calls[0][0].pay_rate).toBe('x');
  });

  it('shows a raise that started after the settings were loaded', () => {
    open([{ from: START, rate: 18 }, { from: toIsoDate(new Date()), rate: 20 }]);
    expect(input('set-rate').value).toBe('20');
  });
});
