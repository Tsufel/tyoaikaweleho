// @vitest-environment jsdom
// Settings → Appearance → Language, and a backup that holds the other one.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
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
const { page, takeAfterSwitch } = await import('../src/lib/i18n/switchLanguage');
const { dialogs } = await import('../src/lib/stores/confirm');
const { route } = await import('../src/lib/stores/app');
const { applySettings } = await import('../src/lib/stores/settings');
const { clearToasts, toasts } = await import('../src/lib/stores/toasts');
const { restoreBackup } = await import('../src/views/settings/dataFlow');
const { default: SettingsView } = await import('../src/views/settings/SettingsView.svelte');

let open: ReturnType<typeof vi.fn<(url: string) => void>>;
const saved = async () => {
  const r = await bridge.api.get_settings();
  if (!r.ok) throw new Error('no settings');
  return r.settings;
};
const timerNow = async () => {
  const r = await bridge.api.get_timer();
  if (!r.ok) throw new Error('no timer');
  return { running: r.timer.running, start: r.timer.start_iso, pauses: r.timer.pauses };
};
const radio = (name: string) => within(screen.getByRole('radiogroup', { name: 'Language' })).getByRole('radio', { name });
const picked = () => within(screen.getByRole('radiogroup', { name: 'Language' })).getAllByRole('radio').find((r) => r.getAttribute('aria-checked') === 'true')!.textContent!.trim();
/** Answer the question that comes up. */
async function answer(id: string) {
  await waitFor(() => expect(get(dialogs)).toHaveLength(1));
  const d = get(dialogs)[0];
  if (d.type !== 'choice') throw new Error('not a question');
  expect(d.request.message).toContain('before changing the language');
  d.resolve(id);
}

beforeEach(async () => {
  window.history.replaceState(null, '', '/?mock&empty');
  vi.spyOn(console, 'info').mockImplementation(() => {});
  open = vi.fn();
  page.open = open;
  bridge.api = createMockApi();
  applySettings({ ...(await saved()), export_include_names: true });
  route.set('settings');
});
afterEach(() => {
  cleanup();
  clearToasts();
  sessionStorage.clear();
  vi.restoreAllMocks();
});

describe('Settings → Language', () => {
  const name = () => document.getElementById('set-employee') as HTMLInputElement;

  it.each(['running', 'paused'])('saves it and opens the page again in Settings, %s timer untouched', async (state) => {
    await bridge.api.timer_start('now');
    if (state === 'paused') await bridge.api.timer_pause();
    const running = await timerNow();
    expect(running.running).toBe(true);
    expect(running.pauses).toHaveLength(state === 'paused' ? 1 : 0);
    const whole = vi.spyOn(bridge.api, 'save_settings');
    render(SettingsView);
    expect(picked()).toBe('English');
    await fireEvent.click(radio('Suomi'));
    await waitFor(() => expect(open).toHaveBeenCalledOnce());
    expect(open.mock.calls[0][0]).toMatch(/lang=fi$/);
    expect((await saved()).ui_prefs.language).toBe('fi');
    expect(takeAfterSwitch()).toEqual({ settings: true });
    expect(await timerNow()).toEqual(running);
    expect(whole).not.toHaveBeenCalled();
  });

  it('asks about unsaved settings: Cancel changes nothing', async () => {
    render(SettingsView);
    await fireEvent.input(name(), { target: { value: 'Aino' } });
    await fireEvent.click(radio('Suomi'));
    await answer('cancel');
    await waitFor(() => expect(picked()).toBe('English'));
    expect(name().value).toBe('Aino');
    expect((await saved()).ui_prefs.language).toBe('en');
    expect(open).not.toHaveBeenCalled();
  });

  it.each([['yes', 'Aino'], ['no', '']])('asks about unsaved settings: %s', async (choice, kept) => {
    render(SettingsView);
    await fireEvent.input(name(), { target: { value: 'Aino' } });
    await fireEvent.click(radio('Suomi'));
    await answer(choice);
    await waitFor(() => expect(open).toHaveBeenCalledOnce());
    const s = await saved();
    expect([s.ui_prefs.language, s.employee_name]).toEqual(['fi', kept]);
  });

  it('stays when the settings, or the language, could not be saved', async () => {
    const bad = { ok: false, status: 'invalid', field: 'employee_name', message: 'Too long.' } as const;
    vi.spyOn(bridge.api, 'save_settings').mockResolvedValue(bad as never);
    render(SettingsView);
    await fireEvent.input(name(), { target: { value: 'Aino' } });
    await fireEvent.click(radio('Suomi'));
    await answer('yes');
    await screen.findByText('Too long.');
    await waitFor(() => expect(picked()).toBe('English'));
    vi.spyOn(bridge.api, 'save_ui_prefs').mockResolvedValue({ ok: false, status: 'error', error: { code: 'save_failed', message: 'Disk full.' } } as never);
    await fireEvent.click(radio('Suomi'));
    await answer('no');
    await waitFor(() => expect(get(toasts).map((x) => x.message)).toEqual(['Disk full.']));
    await waitFor(() => expect(picked()).toBe('English'));
    expect(name().value).toBe('Aino');
    expect(open).not.toHaveBeenCalled();
  });
});

describe('restoring a backup', () => {
  const restore = async (language: 'en' | 'fi') => {
    const s = await saved();
    vi.spyOn(bridge.api, 'restore_backup').mockResolvedValue({
      ok: true, status: 'ok', message: 'Restored.', settings: { ...s, ui_prefs: { ...s.ui_prefs, language } },
      shifts: [], timer: get((await import('../src/lib/stores/timer')).timer), backups: [],
    } as never);
    expect(await restoreBackup('x.json')).toBe(true);
  };

  it('in the other language opens the page again, which then says so', async () => {
    await restore('fi');
    expect(open).toHaveBeenCalledOnce();
    expect(takeAfterSwitch()).toEqual({ say: 'Restored.' });
  });

  it('in the same language says so here', async () => {
    await restore('en');
    expect(open).not.toHaveBeenCalled();
    expect(get(toasts).map((x) => x.message)).toEqual(['Restored.']);
  });
});
