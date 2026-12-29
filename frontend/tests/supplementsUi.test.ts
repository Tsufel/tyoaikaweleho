// @vitest-environment jsdom
import { flushSync, mount, tick, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const save = vi.hoisted(() => vi.fn());
vi.mock('../src/lib/api/bridge', () => ({
  api: new Proxy({}, { get: (_, k) => (k === 'save_settings' ? save : async () => ({ ok: false, status: 'error', error: { code: 'internal', message: '' } })) }),
  ready: Promise.resolve(),
  isMock: () => true,
}));

import type { Supplement } from '../src/lib/api/types';
import { DEFAULT_SETTINGS, settings } from '../src/lib/stores/settings';
import { SUPPLEMENTS_MAX } from '../src/lib/supplements';
import { toIsoDate } from '../src/lib/time';
import SettingsView from '../src/views/settings/SettingsView.svelte';

const EVENING: Supplement = {
  name: 'Evening', days: [0, 1, 2, 3, 4], from: '18:00', to: '22:00', unit: 'eur', amount: 1.5, since: '2026-01-01', until: null,
};

describe('Settings → Supplements', () => {
  let app: ReturnType<typeof mount> | undefined;
  let host: HTMLElement;
  const input = (id: string) => document.getElementById(`set-supp-${id}`) as HTMLInputElement;
  const settle = async () => {
    await tick();
    await tick();
    flushSync();
  };
  const type = (id: string, text: string) => {
    input(id).value = text;
    input(id).dispatchEvent(new Event('input', { bubbles: true }));
    flushSync();
  };
  const find = (label: string) =>
    [...document.querySelectorAll('button')].find((b) => b.getAttribute('aria-label') === label || b.textContent?.trim() === label);
  const press = async (label: string) => {
    const b = find(label);
    if (!b) throw new Error(`no button ${label}`);
    b.click();
    await settle();
  };
  const start = async (starter: string) => {
    await press('Add a supplement');
    const item = [...document.querySelectorAll<HTMLElement>('[role=menuitem]')].find((b) => b.textContent?.trim() === starter);
    item!.click();
    await settle();
  };
  const pressed = () => [...host.querySelectorAll('.supplements .day[aria-pressed=true]')].map((b) => b.getAttribute('aria-label'));
  const unsaved = () => !!document.querySelector('.unsaved');
  const sent = () => save.mock.calls[0][0].supplements as Supplement[];
  const open = (supplements: Supplement[] = []) => {
    settings.set({ ...DEFAULT_SETTINGS, supplements });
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

  it('fills in the days and hours of a starter, never an amount', async () => {
    open();
    await start('Sunday');
    expect(input('name').value).toBe('Sunday');
    expect(pressed()).toEqual(['Sunday', 'Public holidays']);
    expect([input('from').value, input('to').value]).toEqual(['00:00', '00:00']);
    expect(input('amount').value).toBe('');
    expect(document.activeElement).toBe(input('amount'));
    expect(host.textContent).toContain('your own collective agreement');
    expect(host.textContent).toMatch(/Christmas Eve and\s+Midsummer Eve/);
  });

  it('adds a rule from today, and Save sends it whole', async () => {
    open();
    await start('Evening');
    expect(unsaved()).toBe(false);
    type('amount', '1,50');
    expect(unsaved()).toBe(true);
    await press('Add');
    expect(input('name')).toBeNull();
    expect(host.querySelector('.supplements .rows')!.textContent).toMatch(/Evening.*Mon–Fri, 18:00–22:00.*\+€1\.50\/h/s);
    await press('Save');
    expect(sent()).toEqual([{ ...EVENING, since: toIsoDate(new Date()) }]);
  });

  it('asks which year a past first day without one is', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(2026, 11, 29, 12) });
    try {
      open();
      await start('Evening');
      type('amount', '1,50');
      type('since', '1.1.');
      expect(host.querySelector('#set-supp-since-read')!.textContent).toBe('Read as 1.1.2026.');
      await press('Save');
      expect(save).not.toHaveBeenCalled();
      expect(host.querySelector('#set-supp-error')!.textContent).toContain('Which year? Type 1.1.2026 or 1.1.2027.');
      expect(document.activeElement).toBe(input('since'));
      type('since', '1.1.2027');
      await press('Save');
      expect(sent()).toEqual([{ ...EVENING, since: '2027-01-01' }]);
    } finally {
      vi.useRealTimers();
    }
  });

  it('says what is missing, and holds Save up rather than dropping the rule', async () => {
    open();
    await start('Custom');
    expect(document.activeElement).toBe(input('name'));
    await press('Save');
    expect(save).not.toHaveBeenCalled();
    type('name', 'Night');
    await press('Add');
    expect(host.querySelector('#set-supp-error')!.textContent).toContain('Choose at least one day.');
    await press('Public holidays');
    expect(host.querySelector('#set-supp-error')).toBeNull();
    type('from', '22');
    type('to', '6:00');
    await press('Add');
    expect(host.querySelector('#set-supp-error')!.textContent).toContain('The amount must be more than 0');
    expect(input('amount').getAttribute('aria-describedby')).toBe('set-supp-error');
    type('amount', '20');
    await press('Save');
    expect(sent()).toEqual([
      { name: 'Night', days: [7], from: '22:00', to: '06:00', unit: 'eur', amount: 20, since: toIsoDate(new Date()), until: null },
    ]);
  });

  it('Cancel leaves the rules as they were', async () => {
    open([EVENING]);
    await press('Change Evening');
    type('amount', '9');
    expect(unsaved()).toBe(true);
    await press('Cancel');
    expect(unsaved()).toBe(false);
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Change Evening');
    await press('Save');
    expect(sent()).toEqual([EVENING]);
  });

  it('changes a rule in place, with a last day', async () => {
    open([EVENING, { ...EVENING, name: 'Other' }]);
    await press('Change Evening');
    expect(input('amount').value).toBe('1.5');
    expect(input('since').value).toBe('1.1.2026');
    type('until', '1.1.2020');
    await press('Done');
    expect(host.querySelector('#set-supp-error')!.textContent).toContain('last day');
    type('until', '30.6.2026');
    input('until').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
    await settle();
    expect(host.querySelector('.supplements .rows')!.textContent).toContain('Ended');
    await press('Save');
    expect(sent()).toEqual([{ ...EVENING, until: '2026-06-30' }, { ...EVENING, name: 'Other' }]);
  });

  it('removes one, and shows what the backend refuses', async () => {
    open([EVENING, { ...EVENING, name: 'Other' }]);
    await press('Remove Evening');
    expect(unsaved()).toBe(true);
    save.mockResolvedValue({ ok: false, status: 'invalid', field: 'supplements', message: 'Not like that.' });
    await press('Save');
    expect(sent().map((r) => r.name)).toEqual(['Other']);
    expect(host.querySelector('.supplements [role=alert]')!.textContent).toContain('Not like that.');
  });

  it('stops at the limit', () => {
    open(Array.from({ length: SUPPLEMENTS_MAX }, () => EVENING));
    expect(find('Add a supplement')).toBeUndefined();
  });
});
