import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { DlcStatus, Settings, UiPrefs } from '../src/lib/api/types';
import { applyGlassMode, glassBlock, glassLive, glassMode, refractBroken, startGlass } from '../src/lib/stores/glass';
import { lulz, lulzSound } from '../src/lib/stores/motion';
import { DEFAULT_SETTINGS, DEFAULT_UI_PREFS, applySettings, saveUiPrefs, settings } from '../src/lib/stores/settings';
import { clearToasts, toasts } from '../src/lib/stores/toasts';
import {
  checkOutcome,
  clampTarget,
  dlcInstalledMessage,
  dlcNewerNote,
  dlcView,
  draftFromForm,
  fieldOf,
  formatTarget,
  formFromSettings,
  isDirty,
  payPreview,
  payRateWarning,
  SHORTCUTS,
  upToDateMessage,
} from '../src/views/settings/settingsLogic';

const fakeApi = vi.hoisted(() => ({ save_ui_prefs: vi.fn() }));
vi.mock('../src/lib/api/bridge', () => ({ api: fakeApi, ready: Promise.resolve(), isMock: () => true }));

const S: Settings = {
  appearance: 'System',
  default_start_time: '09:30',
  pay_rate: 20.5,
  pay_rate_text: '20.5',
  default_job_shift: 'Morning',
  export_format: 'Simple',
  export_include_pay: false,
  export_include_names: false,
  employee_name: 'Aino Virtanen',
  manager_name: '',
  rounding: { enabled: false, mode: 'nearest', step: 30 },
  pay_rates: [{ from: '2000-01-01', rate: 20.5 }],
  break_rule: { enabled: false, min_shift_minutes: 360, deduct_minutes: 30 },
  reminders: { long: true, long_hours: 10, start: false, start_time: '09:00', start_days: [0, 1, 2, 3, 4] },
  autostart: { available: true, on: false },
  balance: { enabled: false, from: '2026-12-01', day_minutes: 450, days: [0, 1, 2, 3, 4], opening_minutes: 0 },
  supplements: [],
  ui_prefs: { lulz: true, reduce_effects: false, lulz_sound: false, liquid_glass: false, target_hours: 8, pet: 'off', pet_name: '', pet_hint_seen: false, pet_skin: 'classic', zoom: 100, tray_icon: true, close_to_tray: false, language: 'en' },
};

const dlc = (p: Partial<DlcStatus>): DlcStatus => ({
  state: 'missing',
  version: null,
  update_version: null,
  message: null,
  ocr_available: false,
  ...p,
});

describe('settings form', () => {
  it('builds the form from settings using pay_rate_text', () => {
    const f = formFromSettings(S);
    expect(f.pay_rate).toBe('20.5');
    expect(f.target_hours).toBe(8);
  });

  it('dirty tracking ignores surrounding whitespace', () => {
    const a = formFromSettings(S);
    expect(isDirty(a, { ...a, pay_rate: ' 20.5 ' })).toBe(false);
    expect(isDirty(a, { ...a, pay_rate: '21' })).toBe(true);
    expect(isDirty(a, { ...a, appearance: 'Dark' })).toBe(true);
    expect(isDirty(a, { ...a, target_hours: 7.5 })).toBe(true);
    expect(isDirty(a, { ...a, export_include_pay: true })).toBe(true);
    expect(isDirty(a, { ...a, export_include_names: true })).toBe(true);
  });

  it('draft keeps instantly-saved prefs from live settings', () => {
    const f = { ...formFromSettings(S), pay_rate: ' 20,50 ', target_hours: 6 };
    const live = { ...S, ui_prefs: { ...S.ui_prefs, lulz: false, reduce_effects: true, lulz_sound: true } };
    const d = draftFromForm(f, live);
    expect(d.pay_rate).toBe('20,50');
    expect(d.ui_prefs).toEqual({
      lulz: false,
      reduce_effects: true,
      lulz_sound: true,
      liquid_glass: false,
      target_hours: 6,
      pet: 'off',
      pet_name: '',
      pet_hint_seen: false,
      pet_skin: 'classic',
      zoom: 100,
      tray_icon: true,
      close_to_tray: false,
      language: 'en',
    });
  });

  it('carries the timesheet names, trimmed, and maps their errors', () => {
    const f = formFromSettings(S);
    expect(f.employee_name).toBe('Aino Virtanen');
    expect(f.manager_name).toBe('');
    expect(isDirty(f, { ...f, manager_name: '  ' })).toBe(false);
    expect(isDirty(f, { ...f, manager_name: 'Pekka' })).toBe(true);
    const d = draftFromForm({ ...f, manager_name: ' Pekka ' }, S);
    expect(d.employee_name).toBe('Aino Virtanen');
    expect(d.manager_name).toBe('Pekka');
    expect(fieldOf('employee_name')).toBe('employee_name');
    expect(fieldOf('manager_name')).toBe('manager_name');
  });

  it('carries Round shift times, always sent whole', () => {
    const f = formFromSettings(S);
    expect([f.round_enabled, f.round_mode, f.round_step]).toEqual([false, 'nearest', '30']);
    expect(isDirty(f, { ...f, round_enabled: true })).toBe(true);
    expect(isDirty(f, { ...f, round_mode: 'up' })).toBe(true);
    expect(isDirty(f, { ...f, round_step: '15' })).toBe(true);
    expect(draftFromForm(f, S).rounding).toEqual({ enabled: false, mode: 'nearest', step: 30 });
    const on = formFromSettings({ ...S, rounding: { enabled: true, mode: 'down', step: 60 } });
    expect([on.round_enabled, on.round_mode, on.round_step]).toEqual([true, 'down', '60']);
    expect(draftFromForm({ ...on, round_step: '15' }, S).rounding).toEqual({ enabled: true, mode: 'down', step: 15 });
    expect(fieldOf('rounding')).toBe('rounding');
  });

  it('reads settings from an older backend without rounding as off', () => {
    const { rounding: _, ...old } = S;
    const f = formFromSettings(old as Settings);
    expect([f.round_enabled, f.round_mode, f.round_step]).toEqual([false, 'nearest', '30']);
  });

  it('clamps and formats the daily target', () => {
    expect(clampTarget(0)).toBe(1);
    expect(clampTarget(30)).toBe(24);
    expect(clampTarget(7.3)).toBe(7.5);
    expect(clampTarget(Number.NaN)).toBe(8);
    expect(formatTarget(8)).toBe('8 h');
    expect(formatTarget(7.5)).toBe('7 h 30 min');
  });

  it('maps server field names', () => {
    expect(fieldOf('pay_rate')).toBe('pay_rate');
    expect(fieldOf('target_hours')).toBe('target_hours');
    expect(fieldOf('appearance')).toBeNull();
    expect(fieldOf(undefined)).toBeNull();
  });

  it('previews pay in euros', () => {
    expect(payPreview(20, 8)).toBe('€160.00 for a 8 h day');
    expect(payPreview(null, 8)).toBeNull();
  });

  it('warns about a pay rate above 200 €/h, without blocking', () => {
    const msg = "That's a high hourly rate. Check the decimal point.";
    expect(payRateWarning(2050)).toBe(msg);
    expect(payRateWarning(200.01)).toBe(msg);
    expect(payRateWarning(200)).toBeNull();
    expect(payRateWarning(20.5)).toBeNull();
    expect(payRateWarning(null)).toBeNull();
    expect(payRateWarning(Number.NaN)).toBeNull();
  });
});

describe('lulz sound', () => {
  const withPrefs = (p: Partial<UiPrefs>) => applySettings({ ...S, ui_prefs: { ...S.ui_prefs, ...p } });
  afterEach(() => {
    vi.unstubAllGlobals();
    applySettings(DEFAULT_SETTINGS);
  });

  it('defaults off, also when a stored prefs object predates the key', () => {
    expect(DEFAULT_UI_PREFS.lulz_sound).toBe(false);
    applySettings({ ...S, ui_prefs: { lulz: true } as UiPrefs });
    expect(get(settings).ui_prefs.lulz_sound).toBe(false);
    expect(get(lulz)).toBe(true);
    expect(get(lulzSound)).toBe(false);
  });

  it('is on only when both lulz and lulz_sound are on', () => {
    withPrefs({ lulz: false, lulz_sound: true });
    expect(get(lulzSound)).toBe(false);
    withPrefs({ lulz: true, lulz_sound: false });
    expect(get(lulzSound)).toBe(false);
    withPrefs({ lulz: true, lulz_sound: true });
    expect(get(lulzSound)).toBe(true);
  });

  it('is off when reduce effects blocks lulz', () => {
    withPrefs({ lulz: true, lulz_sound: true, reduce_effects: true });
    expect(get(lulz)).toBe(false);
    expect(get(lulzSound)).toBe(false);
  });

  it('is off under system reduced motion', () => {
    withPrefs({ lulz: true, lulz_sound: true });
    expect(get(lulzSound)).toBe(true);
    const mq = { matches: true, addEventListener: () => {}, removeEventListener: () => {} };
    vi.stubGlobal('matchMedia', () => mq);
    expect(get(lulz)).toBe(false);
    expect(get(lulzSound)).toBe(false);
  });
});

describe('liquid glass', () => {
  const withPrefs = (p: Partial<UiPrefs>) => applySettings({ ...S, ui_prefs: { ...S.ui_prefs, ...p } });
  /** matchMedia that matches only queries naming one of the listed media features. */
  const stubMedia = (...on: string[]) =>
    vi.stubGlobal('matchMedia', (q: string) => ({
      matches: on.some((f) => q.includes(f)),
      addEventListener: () => {},
      removeEventListener: () => {},
    }));
  const stubRefract = (ok: boolean) =>
    vi.stubGlobal('CSS', { supports: (p: string, v: string) => ok && p === 'backdrop-filter' && v.startsWith('url(') });

  beforeEach(() => {
    stubMedia();
    stubRefract(true);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    refractBroken.set(false);
    fakeApi.save_ui_prefs.mockReset();
    clearToasts();
    applySettings(DEFAULT_SETTINGS);
  });

  it('defaults off, also when a stored prefs object predates the key', () => {
    expect(DEFAULT_UI_PREFS.liquid_glass).toBe(false);
    expect(get(glassMode)).toBe('off');
    applySettings({ ...S, ui_prefs: { lulz: true } as UiPrefs });
    expect(get(settings).ui_prefs.liquid_glass).toBe(false);
    expect(get(glassMode)).toBe('off');
    expect(get(glassLive)).toBe(false);
  });

  it('refracts when supported, css tier when not', () => {
    withPrefs({ liquid_glass: true });
    expect(get(glassMode)).toBe('refract');
    expect(get(glassLive)).toBe(true);
    stubRefract(false);
    expect(get(glassMode)).toBe('css');
    vi.stubGlobal('CSS', undefined);
    expect(get(glassMode)).toBe('css');
  });

  it('reduce effects drops to the css tier', () => {
    withPrefs({ liquid_glass: true, reduce_effects: true });
    expect(get(glassMode)).toBe('css');
    expect(get(glassLive)).toBe(false);
  });

  it('a broken refraction drops to the css tier', () => {
    withPrefs({ liquid_glass: true });
    refractBroken.set(true);
    expect(get(glassMode)).toBe('css');
    expect(get(glassLive)).toBe(true);
  });

  it('is off under reduced transparency', () => {
    stubMedia('prefers-reduced-transparency');
    withPrefs({ liquid_glass: true });
    expect(get(glassBlock)).toBe('transparency');
    expect(get(glassMode)).toBe('off');
    expect(get(glassLive)).toBe(false);
  });

  it('is off under forced colours or high contrast', () => {
    stubMedia('forced-colors');
    withPrefs({ liquid_glass: true });
    expect(get(glassBlock)).toBe('contrast');
    expect(get(glassMode)).toBe('off');
    stubMedia('prefers-contrast');
    expect(get(glassBlock)).toBe('contrast');
    stubMedia('prefers-reduced-transparency', 'forced-colors');
    expect(get(glassBlock)).toBe('transparency');
  });

  it('keeps refraction but is not live under system reduced motion', () => {
    stubMedia('prefers-reduced-motion');
    withPrefs({ liquid_glass: true });
    expect(get(glassBlock)).toBeNull();
    expect(get(glassMode)).toBe('refract');
    expect(get(glassLive)).toBe(false);
  });

  it('sets the root attributes only while on, deleting them when off', () => {
    const root = document.createElement('div');
    applyGlassMode(root, 'refract');
    expect(root.dataset.glass).toBe('liquid');
    expect(root.dataset.refract).toBe('on');
    applyGlassMode(root, 'css');
    expect(root.dataset.glass).toBe('liquid');
    expect(root.hasAttribute('data-refract')).toBe(false);
    applyGlassMode(root, 'off');
    expect(root.hasAttribute('data-glass')).toBe(false);
    expect(root.hasAttribute('data-refract')).toBe(false);
  });

  it('startGlass follows the setting and cleans up', () => {
    const root = document.createElement('div');
    const stop = startGlass(root);
    expect(root.hasAttribute('data-glass')).toBe(false);
    withPrefs({ liquid_glass: true });
    expect(root.dataset.glass).toBe('liquid');
    expect(root.dataset.refract).toBe('on');
    withPrefs({ liquid_glass: true, reduce_effects: true });
    expect(root.dataset.glass).toBe('liquid');
    expect(root.hasAttribute('data-refract')).toBe(false);
    withPrefs({ liquid_glass: false });
    expect(root.hasAttribute('data-glass')).toBe(false);
    withPrefs({ liquid_glass: true });
    stop();
    expect(root.hasAttribute('data-glass')).toBe(false);
    expect(root.hasAttribute('data-refract')).toBe(false);
  });

  it('saveUiPrefs is optimistic and keeps the saved value', async () => {
    withPrefs({ liquid_glass: false });
    let resolve: (v: unknown) => void = () => {};
    fakeApi.save_ui_prefs.mockReturnValue(new Promise((r) => (resolve = r)));
    const p = saveUiPrefs({ liquid_glass: true });
    expect(get(settings).ui_prefs.liquid_glass).toBe(true);
    expect(get(glassMode)).toBe('refract');
    resolve({ ok: true, status: 'saved', settings: { ...S, ui_prefs: { ...S.ui_prefs, liquid_glass: true } } });
    expect(await p).toBe(true);
    expect(fakeApi.save_ui_prefs).toHaveBeenCalledWith({ liquid_glass: true });
    expect(get(settings).ui_prefs.liquid_glass).toBe(true);
  });

  it('saveUiPrefs reverts and toasts on an API error', async () => {
    withPrefs({ liquid_glass: false });
    fakeApi.save_ui_prefs.mockResolvedValue({
      ok: false,
      status: 'error',
      error: { code: 'save_failed', message: 'Disk full' },
    });
    expect(await saveUiPrefs({ liquid_glass: true })).toBe(false);
    expect(get(settings).ui_prefs.liquid_glass).toBe(false);
    expect(get(glassMode)).toBe('off');
    expect(get(toasts).some((t) => t.tone === 'error')).toBe(true);
  });

  it('saveUiPrefs: an older reply never rolls back a newer change (held zoom key)', async () => {
    withPrefs({ zoom: 100 });
    const replies: ((v: unknown) => void)[] = [];
    fakeApi.save_ui_prefs.mockImplementation(() => new Promise((r) => replies.push(r)));
    const saved = (zoom: number) => ({ ok: true, status: 'saved', settings: { ...S, ui_prefs: { ...S.ui_prefs, zoom } } });
    const p1 = saveUiPrefs({ zoom: 110 });
    const p2 = saveUiPrefs({ zoom: 120 });
    expect(get(settings).ui_prefs.zoom).toBe(120);
    replies[0](saved(110));
    expect(await p1).toBe(true);
    // the first reply must not snap the zoom back to 110 (a third press would then step from it)
    expect(get(settings).ui_prefs.zoom).toBe(120);
    replies[1](saved(120));
    expect(await p2).toBe(true);
    expect(get(settings).ui_prefs.zoom).toBe(120);
  });

  it('saveUiPrefs: a failed older save keeps the newer change', async () => {
    withPrefs({ zoom: 100 });
    const replies: ((v: unknown) => void)[] = [];
    fakeApi.save_ui_prefs.mockImplementation(() => new Promise((r) => replies.push(r)));
    const p1 = saveUiPrefs({ zoom: 110 });
    const p2 = saveUiPrefs({ zoom: 120 });
    replies[0]({ ok: false, status: 'error', error: { code: 'save_failed', message: 'Disk full' } });
    expect(await p1).toBe(false);
    expect(get(settings).ui_prefs.zoom).toBe(120);
    replies[1]({ ok: true, status: 'saved', settings: { ...S, ui_prefs: { ...S.ui_prefs, zoom: 120 } } });
    expect(await p2).toBe(true);
  });

  it('saveUiPrefs: when every overlapping save fails, nothing unsaved stays on screen', async () => {
    withPrefs({ zoom: 100 });
    const replies: ((v: unknown) => void)[] = [];
    fakeApi.save_ui_prefs.mockImplementation(() => new Promise((r) => replies.push(r)));
    const fail = { ok: false, status: 'error', error: { code: 'save_failed', message: 'Disk full' } };
    const p1 = saveUiPrefs({ zoom: 110 });
    const p2 = saveUiPrefs({ zoom: 120 });
    replies[0](fail);
    expect(await p1).toBe(false);
    replies[1](fail);
    expect(await p2).toBe(false);
    expect(get(settings).ui_prefs.zoom).toBe(100);
  });

  it('saveUiPrefs: out-of-order replies settle on the newest saved state', async () => {
    withPrefs({ zoom: 100 });
    const replies: ((v: unknown) => void)[] = [];
    fakeApi.save_ui_prefs.mockImplementation(() => new Promise((r) => replies.push(r)));
    const saved = (zoom: number) => ({ ok: true, status: 'saved', settings: { ...S, ui_prefs: { ...S.ui_prefs, zoom } } });
    const p1 = saveUiPrefs({ zoom: 110 });
    const p2 = saveUiPrefs({ zoom: 120 });
    replies[1]({ ok: false, status: 'error', error: { code: 'save_failed', message: 'Disk full' } });
    expect(await p2).toBe(false);
    replies[0](saved(110));
    expect(await p1).toBe(true);
    expect(get(settings).ui_prefs.zoom).toBe(110);

    const p3 = saveUiPrefs({ zoom: 130 });
    const p4 = saveUiPrefs({ zoom: 140 });
    replies[3](saved(140));
    replies[2](saved(130));
    await Promise.all([p3, p4]);
    expect(get(settings).ui_prefs.zoom).toBe(140);
  });
});

describe('update check', () => {
  it('reports an available update', () => {
    const s = checkOutcome({ current: '2.0.0', latest: '2.1.0', available: true }, null, '2.0.0');
    expect(s).toEqual({ kind: 'available', version: '2.1.0', current: '2.0.0' });
  });

  it('is up to date, with a DLC note when a newer DLC exists', () => {
    const d = { current: '1.0', latest: '1.1', available: true };
    const s = checkOutcome({ current: '2.0.0', latest: '2.0.0', available: false }, d, '2.0.0', 42);
    expect(s).toEqual({ kind: 'uptodate', version: '2.0.0', dlcNote: dlcNewerNote(d), at: 42 });
    expect(dlcNewerNote(d)).toContain('v1.1');
    expect(upToDateMessage('2.0.0', null)).toBe("You're up to date (v2.0.0).");
    expect(dlcNewerNote(null)).toBeNull();
  });

  it('falls back to the installed version', () => {
    const s = checkOutcome({ current: null, latest: null, available: false }, null, '1.9.0', 1);
    expect(s.kind === 'uptodate' && s.version).toBe('1.9.0');
  });
});

describe('DLC store states', () => {
  it('missing: install', () => {
    const v = dlcView(dlc({}));
    expect(v.primary?.action).toBe('install');
    expect(v.canRemove).toBe(false);
    expect(v.tone).toBe('idle');
  });

  it('installed: remove only', () => {
    const v = dlcView(dlc({ state: 'ok', version: '1.2', ocr_available: true }));
    expect(v.primary).toBeNull();
    expect(v.canRemove).toBe(true);
    expect(v.badge).toBe('v1.2');
  });

  it('installed with update: update', () => {
    const v = dlcView(dlc({ state: 'ok', version: '1.2', update_version: '1.3' }));
    expect(v.tone).toBe('update');
    expect(v.primary).toEqual({ action: 'update', label: 'Update to v1.3' });
  });

  it('incompatible: update with warning', () => {
    const v = dlcView(dlc({ state: 'incompatible', version: '0.9', message: 'Too old.' }));
    expect(v.tone).toBe('warning');
    expect(v.primary?.action).toBe('update');
    expect(v.detail).toBe('Too old.');
    expect(v.canRemove).toBe(true);
  });

  it('run from source: tells what is there, offers nothing', () => {
    for (const p of [
      { state: 'missing' },
      { state: 'ok', version: '1.2', update_version: '1.3' },
      { state: 'incompatible', version: '0.9' },
    ] as Partial<DlcStatus>[]) {
      const v = dlcView(dlc({ ...p, built_in: true }));
      expect(v.primary).toBeNull();
      expect(v.canRemove).toBe(false);
      expect(v.tone).not.toBe('update');
      expect(v.detail).toBe('Comes with the source folder.');
    }
    const broken = dlcView(dlc({ state: 'incompatible', message: 'It broke.', built_in: true }));
    expect(broken.detail).toBe('It broke. Comes with the source folder.');
  });

  it('install message says whether it can be used', () => {
    expect(dlcInstalledMessage(dlc({ state: 'ok', ocr_available: true }))).toContain('ready to use');
    expect(dlcInstalledMessage(dlc({ state: 'incompatible' }))).toContain("can't be used");
  });
});

it('shortcuts table lists the settings keys', () => {
  expect(SHORTCUTS.some((s) => s.keys.includes('Ctrl+S'))).toBe(true);
  expect(SHORTCUTS.some((s) => s.keys.includes('F5'))).toBe(true);
});
