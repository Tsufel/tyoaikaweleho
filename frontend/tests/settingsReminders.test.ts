// @vitest-environment jsdom
import { flushSync, mount, tick, unmount } from 'svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const fakeApi = vi.hoisted(() => ({ save_settings: vi.fn(), save_ui_prefs: vi.fn(), set_autostart: vi.fn(), get_settings: vi.fn() }));
vi.mock('../src/lib/api/bridge', () => ({
  api: new Proxy(fakeApi, { get: (t, k) => t[k as keyof typeof t] ?? (async () => ({ ok: false, status: 'error', error: { code: 'internal', message: '' } })) }),
  ready: Promise.resolve(),
  isMock: () => true,
}));

import type { Settings } from '../src/lib/api/types';
import { DEFAULT_SETTINGS, settings } from '../src/lib/stores/settings';
import { clearToasts, toasts } from '../src/lib/stores/toasts';
import { formFromSettings, reminderFault, remindersOf, snapshot, toggleDay } from '../src/views/settings/settingsLogic';
import SettingsView from '../src/views/settings/SettingsView.svelte';

const S: Settings = { ...DEFAULT_SETTINGS, pay_rate: 18, pay_rate_text: '18', autostart: { available: true, on: false } };

describe('the reminders in the form', () => {
  const form = formFromSettings(S);

  it('go in and come out unchanged', () => {
    expect(remindersOf(form)).toEqual(S.reminders);
    expect(snapshot({ ...form, remind_days: [0] })).not.toBe(snapshot(form));
    expect(snapshot({ ...form, remind_hours: '8' })).not.toBe(snapshot(form));
  });

  it('a field of a reminder that is off never holds Save up', () => {
    expect(remindersOf({ ...form, remind_long: false, remind_hours: 'x', remind_time: '' })).toMatchObject({ long: false, long_hours: 10, start_time: '09:00' });
    expect(remindersOf({ ...form, remind_hours: 'x' }).long_hours).toBeNaN();
    expect(remindersOf({ ...form, remind_start: true, remind_time: 'soon' }).start_time).toBe('soon');
    expect(remindersOf({ ...form, remind_start: true, remind_time: '7.30' }).start_time).toBe('07:30');
  });

  it('days toggle and stay in order', () => {
    expect(toggleDay([0, 4], 2)).toEqual([0, 2, 4]);
    expect(toggleDay([0, 2, 4], 2)).toEqual([0, 4]);
  });

  it('knows which field an error is about', () => {
    expect(reminderFault({ ...form, remind_hours: '30' })).toBe('hours');
    expect(reminderFault({ ...form, remind_start: true, remind_time: 'x' })).toBe('time');
    expect(reminderFault({ ...form, remind_start: true, remind_days: [] })).toBe('days');
  });
});

describe('the Reminders and Windows cards', () => {
  let app: ReturnType<typeof mount> | undefined;
  let host: HTMLElement;
  const sw = (label: string) => document.querySelector<HTMLButtonElement>(`[role="switch"][aria-label="${label}"]`)!;
  const day = (name: string) => document.querySelector<HTMLButtonElement>(`.day[aria-label="${name}"]`)!;
  const unsaved = () => !!document.querySelector('.unsaved');
  const click = async (b: HTMLElement) => {
    b.click();
    await tick();
    flushSync();
  };
  const press = (label: string) => click([...document.querySelectorAll('button')].find((b) => b.textContent?.trim().startsWith(label))!);
  const open = (s: Partial<Settings> = {}) => {
    settings.set({ ...S, ...s });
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
    Object.values(fakeApi).forEach((f) => f.mockReset());
    fakeApi.get_settings.mockResolvedValue({ ok: false, status: 'error', error: { code: 'internal', message: '' } });
    clearToasts();
  });
  afterEach(async () => {
    if (app) await unmount(app);
    app = undefined;
    host.remove();
    settings.set(DEFAULT_SETTINGS);
  });

  it('day chips are toggle buttons and go out with Save', async () => {
    open();
    expect(day('Monday')).toBeNull();
    await click(sw('Remind me to start'));
    expect(day('Monday').getAttribute('aria-pressed')).toBe('true');
    expect(day('Saturday').getAttribute('aria-pressed')).toBe('false');
    await click(day('Saturday'));
    await click(day('Monday'));
    expect(unsaved()).toBe(true);
    fakeApi.save_settings.mockResolvedValue({ ok: false, status: 'invalid', field: 'default_start_time', message: 'no' });
    await press('Save');
    expect(fakeApi.save_settings.mock.calls[0][0].reminders).toEqual({
      long: true, long_hours: 10, start: true, start_time: '09:00', start_days: [1, 2, 3, 4, 5],
    });
  });

  it('a refused reminder shows under its own field, which gets the focus', async () => {
    open({ reminders: { ...S.reminders, start: true, start_days: [0] } });
    await click(day('Monday'));
    fakeApi.save_settings.mockResolvedValue({ ok: false, status: 'invalid', field: 'reminders', message: 'Choose at least one day for the reminder.' });
    await press('Save');
    await vi.waitFor(() => expect(document.getElementById('set-remind-error')?.textContent).toContain('Choose at least one day'));
    expect(document.activeElement).toBe(day('Monday'));
    await click(day('Tuesday'));
    expect(document.getElementById('set-remind-error')).toBeNull();
  });

  it('the error stays when Ctrl+S was pressed in the time field', async () => {
    open({ reminders: { ...S.reminders, start: true, long_hours: NaN } });
    document.getElementById('set-remind-time')!.focus();
    fakeApi.save_settings.mockResolvedValue({ ok: false, status: 'invalid', field: 'reminders', message: 'Remind after a whole number of hours, 1 to 23.' });
    [...document.querySelectorAll('button')].find((b) => b.textContent?.trim().startsWith('Save'))!.click();
    await vi.waitFor(() => expect(document.activeElement?.id).toBe('set-remind-hours'));
    flushSync();
    expect(document.getElementById('set-remind-error')?.textContent).toContain('1 to 23');
  });

  it('Start with Windows follows a change made in Task Manager', async () => {
    open({ autostart: { available: true, on: true } });
    const reply = (on: boolean) => ({ ok: true, status: 'ok', settings: { ...S, pay_rate: 99, autostart: { available: true, on } }, shifts: [] });
    fakeApi.get_settings.mockResolvedValue(reply(false));
    window.dispatchEvent(new Event('focus'));
    await vi.waitFor(() => expect(sw('Start with Windows').getAttribute('aria-checked')).toBe('false'));
    expect(get(settings).pay_rate).toBe(18);
    // a read that was under way must not undo a click
    let answer!: (r: unknown) => void;
    fakeApi.get_settings.mockReturnValue(new Promise((r) => (answer = r)));
    window.dispatchEvent(new Event('focus'));
    fakeApi.set_autostart.mockResolvedValue(reply(true));
    await click(sw('Start with Windows'));
    answer(reply(false));
    await tick();
    await tick();
    expect(sw('Start with Windows').getAttribute('aria-checked')).toBe('true');
  });

  it('closing to the clock needs the icon there', async () => {
    open({ ui_prefs: { ...S.ui_prefs, tray_icon: false, close_to_tray: true } });
    const close = sw('Keep running when I close the window');
    expect(close.disabled).toBe(true);
    expect(close.getAttribute('aria-checked')).toBe('false');
    fakeApi.save_ui_prefs.mockImplementation(async () => ({ ok: true, status: 'saved', settings: get(settings) }));
    await click(sw('Show an icon by the clock'));
    expect(fakeApi.save_ui_prefs).toHaveBeenCalledWith({ tray_icon: true });
    expect(close.disabled).toBe(false);
    expect(close.getAttribute('aria-checked')).toBe('true');
    expect(unsaved()).toBe(false);
  });

  it('Start with Windows goes back, with the reason, when it could not be changed', async () => {
    open();
    fakeApi.set_autostart.mockResolvedValue({ ok: false, status: 'error', error: { code: 'save_failed', message: 'Windows said no.' } });
    await click(sw('Start with Windows'));
    expect(fakeApi.set_autostart).toHaveBeenCalledWith(true);
    await vi.waitFor(() => expect(sw('Start with Windows').getAttribute('aria-checked')).toBe('false'));
    expect(get(toasts).at(-1)?.message).toBe('Windows said no.');
  });

  it('is hidden where it cannot be used', () => {
    open({ autostart: { available: false, on: false } });
    expect(sw('Start with Windows')).toBeNull();
    expect(sw('Show an icon by the clock')).toBeTruthy();
  });
});
