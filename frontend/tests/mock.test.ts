import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createMockApi } from '../src/lib/api/mock';
import { onEvent } from '../src/lib/api/events';
import type { Api, ApiMethod } from '../src/lib/api/types';

// The browser mock (?mock) stands in for Python during UI work, so it must
// keep the same envelopes. Mirrors tests/test_api_contract.py's call list.
const CALLS: Partial<Record<ApiMethod, unknown[]>> = {
  bootstrap: [],
  frontend_ready: [],
  set_close_guard: [true],
  close_ack: [],
  open_window: [],
  set_theme: ['Dark', true],
  log_client_error: ['boom', 'at x'],
  open_shifts_file: [],
  get_timer: [],
  timer_start: ['now', null, null, undefined],
  timer_stop: ['button', undefined],
  timer_discard: [undefined],
  recovery_resolve: ['discard', null, undefined],
  list_month: [2026, 9],
  get_entry: ['missing'],
  save_entry: [{ date: '2026-09-01', time_in: '08:00', time_out: '16:00', job_shift: 'Sales' }, undefined],
  update_entry_field: ['missing', 'time_in', '09:00', undefined],
  delete_entry: ['missing', undefined],
  restore_entry: [{ id: 'r1', date: '2026-09-02', job_shift: 'Sales', time_in: '08:00', time_out: '12:00' }],
  revert_entry: [{ id: 'missing', date: '2026-09-02', job_shift: 'Sales', time_in: '08:00', time_out: '12:00' }, 'x'],
  get_settings: [],
  save_settings: [{}],
  save_ui_prefs: [{ lulz: true }],
  add_job_shift: ['Night'],
  get_job_shifts: [],
  rename_job_shift: ['Sales', 'Selling', undefined],
  set_job_shift_hidden: ['Support', true],
  set_default_job_shift: ['Sales'],
  reorder_job_shifts: [['Sales']],
  list_absences: [],
  save_absence: [{ from: '2027-07-05', to: '2027-07-16', kind: 'holiday', note: '' }],
  delete_absence: ['missing'],
  restore_absence: [{ id: 'a1', from: '2027-08-02', to: '2027-08-02', kind: 'sick', note: '' }],
  get_balance: [],
  get_stats: ['2026-09-01', '2026-09-30', 'day'],
  get_stats_span: [],
  get_achievements: [],
  ack_achievements: [['first_shift']],
  get_pet_stats: [],
  export_month: [2026, 9],
  reveal_export: [],
  import_excel: [],
  undo_import: ['x'],
  ocr_pick_and_extract: [],
  ocr_save: [[]],
  check_updates: [],
  open_download_page: [],
  install_update: [],
  get_dlc_status: [],
  dlc_install: [],
  dlc_remove: [undefined],
  close_app: [undefined],
};

type Loose = Record<string, (...args: unknown[]) => Promise<any>>;

function setFlags(query: string) {
  window.history.replaceState(null, '', `/${query}`);
}

/** Run a mock call to completion: the mock sleeps to feel like a real backend. */
async function settle<T>(p: Promise<T>): Promise<T> {
  await vi.runAllTimersAsync();
  return p;
}

function checkEnvelope(name: string, r: any) {
  expect(r, name).toBeTypeOf('object');
  expect(typeof r.ok, `${name}: ok`).toBe('boolean');
  expect(typeof r.status, `${name}: status`).toBe('string');
  // Python's results go through JSON, so the mock's must survive it unchanged
  expect(JSON.parse(JSON.stringify(r)), `${name}: JSON round trip`).toEqual(r);
  if (r.status === 'error') {
    expect(r.ok, name).toBe(false);
    expect(typeof r.error?.code, `${name}: error.code`).toBe('string');
    expect(typeof r.error?.message, `${name}: error.message`).toBe('string');
  } else if (r.status === 'needs_confirm') {
    expect(r.ok, name).toBe(false);
    expect(typeof r.confirm?.kind, `${name}: confirm.kind`).toBe('string');
    expect(Array.isArray(r.confirm?.options), `${name}: confirm.options`).toBe(true);
  } else if (r.status === 'invalid') {
    expect(typeof r.field, `${name}: field`).toBe('string');
  } else {
    expect(r.ok, name).toBe(true);
  }
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(console, 'info').mockImplementation(() => {});
  vi.spyOn(console, 'warn').mockImplementation(() => {});
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  setFlags('');
});

describe('mock API', () => {
  it('every method returns a JSON-safe result envelope', async () => {
    setFlags('?mock');
    const api = createMockApi() as unknown as Loose;
    const methods = Object.keys(api).filter((k) => typeof api[k] === 'function');
    expect(methods.length).toBeGreaterThan(30);
    for (const name of methods) {
      // A method added without args here is still called, with none.
      const args = CALLS[name as ApiMethod] ?? [];
      checkEnvelope(name, await settle(api[name](...args)));
    }
    for (const name of Object.keys(CALLS)) expect(methods, `mock lacks ${name}`).toContain(name);
  });

  it('&empty starts with no shifts', async () => {
    setFlags('?mock&empty');
    const api: Api = createMockApi();
    const now = new Date();
    const r = await settle(api.list_month(now.getFullYear(), now.getMonth() + 1));
    expect(r.ok).toBe(true);
    if (r.ok) expect(r.data.entries.length).toBe(0);
  });

  it('without &empty there is seeded history', async () => {
    setFlags('?mock');
    const api: Api = createMockApi();
    const r = await settle(api.get_stats_span());
    expect(r.ok && r.first).toBeTruthy();
  });

  it('&failsave makes saving a shift fail with save_failed', async () => {
    setFlags('?mock&empty&failsave'); // empty: no overlap question first
    const api: Api = createMockApi();
    const r = await settle(
      api.save_entry({ date: '2026-09-01', time_in: '08:00', time_out: '16:00', job_shift: 'Sales' }),
    );
    expect(r.status).toBe('error');
    if (r.status === 'error') expect(r.error.code).toBe('save_failed');
  });

  it('brings an automatic break up to date only when asked', async () => {
    setFlags('?mock&empty&breaks');
    const api: Api = createMockApi();
    const draft = { date: '2026-09-01', time_in: '08:00', time_out: '16:00', job_shift: 'Sales' };
    const add = await settle(api.save_entry(draft));
    if (add.status !== 'saved') throw new Error('not saved');
    expect(add.entry.break_minutes).toBe(30);
    const b = await settle(api.bootstrap());
    if (!b.ok) throw new Error('no bootstrap');
    const rule = { enabled: true, min_shift_minutes: 360, deduct_minutes: 45 };
    expect((await settle(api.save_settings({ ...b.data.settings, pay_rate: '20', break_rule: rule }))).ok).toBe(true);
    const noted = await settle(api.save_entry({ ...draft, id: add.entry.id, note: 'x' }));
    expect(noted.status === 'saved' && noted.entry.break_minutes).toBe(30);
    const ruled = await settle(api.save_entry({ ...draft, id: add.entry.id, break_auto: true }));
    expect(ruled.status === 'saved' && ruled.entry.break_minutes).toBe(45);
  });

  it('saves a trimmed note and undoes an edit only while unchanged', async () => {
    setFlags('?mock&empty');
    const api: Api = createMockApi();
    const draft = { date: '2026-09-01', time_in: '08:00', time_out: '16:00', job_shift: 'Sales' };
    const long = await settle(api.save_entry({ ...draft, note: 'x'.repeat(201) }));
    expect(long.status === 'invalid' && long.field).toBe('note');
    const add = await settle(api.save_entry({ ...draft, note: '  Covered  ' }));
    if (add.status !== 'saved') throw new Error('not saved');
    expect(add.entry.note).toBe('Covered');
    expect(add.before).toBeNull();
    const id = add.entry.id;
    const edit = await settle(api.update_entry_field(id, 'time_in', '09:00'));
    if (edit.status !== 'saved' || !edit.before || !edit.token) throw new Error('no undo');
    const again = await settle(api.save_entry({ ...draft, id, time_in: '09:00', note: 'Later' }));
    expect(again.status).toBe('saved');
    const stale = await settle(api.revert_entry(edit.before, edit.token));
    expect(stale.status === 'error' && stale.error.code).toBe('stale');
    if (again.status !== 'saved') return;
    const undo = await settle(api.revert_entry(again.before!, again.token));
    expect(undo.status === 'saved' && undo.entry.note).toBe('Covered');
    const gone = await settle(api.delete_entry(id, [{ kind: 'delete_entry', choice: 'delete', token: add.token }]));
    expect(gone.status === 'error' && gone.error.code).toBe('stale');
  });

  it('undoes the latest import, except shifts edited since', async () => {
    setFlags('?mock&empty');
    const api: Api = createMockApi();
    const row = { date: '2026-12-01', job_shift: 'Sales', time_in: '08:00', time_out: '16:00' };
    const first = await settle(api.ocr_save([row]));
    const r = await settle(api.ocr_save([{ ...row, date: '2027-01-02' }, { ...row, date: '2026-12-31' }]));
    if (!r.ok || !first.ok || !r.undo || !first.undo) throw new Error('no undo');
    expect(r.months).toEqual(['2026-12', '2027-01']);
    const jan = await settle(api.list_month(2027, 1));
    if (!jan.ok) throw new Error('no month');
    await settle(api.update_entry_field(jan.data.entries[0].id, 'time_in', '09:00'));
    const older = await settle(api.undo_import(first.undo));
    expect(older.status === 'error' && older.error.code).toBe('stale');
    const undo = await settle(api.undo_import(r.undo));
    expect(undo).toMatchObject({ status: 'saved', removed: 1, kept: 1 });
    expect(undo.message).toBe('Removed 1 imported shift. 1 was edited since and stays.');
    const dec = await settle(api.list_month(2026, 12));
    expect(dec.ok && dec.data.entries.map((e) => e.date)).toEqual(['2026-12-01']);
    const again = await settle(api.undo_import(r.undo));
    expect(again.status === 'error' && again.error.code).toBe('stale');
  });

  it('&update reports a newer version and announces it', async () => {
    setFlags('?mock&update');
    const seen: unknown[] = [];
    const off = onEvent('update:available', (p) => seen.push(p));
    try {
      const api: Api = createMockApi();
      const r = await settle(api.check_updates());
      expect(r.ok && r.app.available).toBe(true);
      expect(seen.length).toBeGreaterThan(0);
    } finally {
      off();
    }
  });

  describe('job shifts', () => {
    const names = (r: any) => r.all.map((s: { name: string; hidden: boolean }) => (s.hidden ? `(${s.name})` : s.name));
    /** Six names, two of the entries on Sales and one on Support. */
    async function seeded() {
      setFlags('?mock&empty');
      const api: Api = createMockApi();
      for (const [date, job_shift] of [['2026-09-01', 'Sales'], ['2026-09-02', 'Sales'], ['2026-09-03', 'Support']]) {
        expect((await settle(api.save_entry({ date, job_shift, time_in: '08:00', time_out: '16:00' }))).ok).toBe(true);
      }
      return api;
    }

    it('counts the uses and keeps a hidden name out of the list', async () => {
      const api = await seeded();
      const before = await settle(api.get_job_shifts());
      expect(before.ok && before.all[0]).toEqual({ name: 'Sales', hidden: false, uses: 2 });
      const hid = await settle(api.set_job_shift_hidden('Support', true));
      expect(names(hid)).toEqual(['Sales', 'Warehouse', 'Sales/Support', 'Training', 'Onboarding', '(Support)']);
      const s = await settle(api.get_settings());
      expect(s.ok && s.shifts).not.toContain('Support');
      // never used: gone, not hidden
      expect(names(await settle(api.set_job_shift_hidden('Training', true)))).not.toContain('(Training)');
      expect(names(await settle(api.set_job_shift_hidden('Support', false))).at(-1)).toBe('Support');
    });

    it('hiding the default moves it on, and the last name stays', async () => {
      const api = await seeded();
      const r = await settle(api.get_settings());
      if (!r.ok) throw new Error('no settings');
      const def = r.settings.default_job_shift;
      const left = r.shifts.filter((s) => s !== def);
      await settle(api.set_job_shift_hidden(def, true));
      const after = await settle(api.get_settings());
      expect(after.ok && after.settings.default_job_shift).toBe(left[0]);
      for (const n of left.slice(1)) await settle(api.set_job_shift_hidden(n, true));
      expect((await settle(api.set_job_shift_hidden(left[0], true))).status).toBe('invalid');
    });

    it('puts a hidden default back, but only a visible name', async () => {
      const api = await seeded();
      await settle(api.set_job_shift_hidden('Support', true));
      expect(await settle(api.set_default_job_shift('Support'))).toMatchObject({ error: { code: 'not_found' } });
      await settle(api.set_job_shift_hidden('Support', false));
      expect((await settle(api.set_default_job_shift('support'))).status).toBe('saved');
      const s = await settle(api.get_settings());
      expect(s.ok && s.settings.default_job_shift).toBe('Support');
    });

    it('asks before renaming in past entries', async () => {
      const api = await seeded();
      const ask = await settle(api.rename_job_shift('Sales', 'Selling'));
      if (ask.status !== 'needs_confirm') throw new Error('no question');
      expect(ask.confirm.message).toContain('2 past entries');
      const { token } = ask.confirm;
      const all = await settle(api.rename_job_shift('Sales', 'Selling', [{ kind: 'rename_shift', choice: 'everywhere', token }]));
      expect(all.ok && all.all[0]).toEqual({ name: 'Selling', hidden: false, uses: 2 });
      expect(names(all)).not.toContain('(Sales)');
    });

    it('a rename in the list only hides the old name', async () => {
      const api = await seeded();
      const ask = await settle(api.rename_job_shift('Sales', 'Selling'));
      const token = ask.status === 'needs_confirm' ? ask.confirm.token : undefined;
      const r = await settle(api.rename_job_shift('Sales', 'Selling', [{ kind: 'rename_shift', choice: 'list', token }]));
      expect(names(r)).toEqual(['Selling', 'Support', 'Warehouse', 'Sales/Support', 'Training', 'Onboarding', '(Sales)']);
    });

    it('renaming to a name in the list merges the two and says so', async () => {
      const api = await seeded();
      const ask = await settle(api.rename_job_shift('Support', 'sales'));
      if (ask.status !== 'needs_confirm') throw new Error('no question');
      expect(ask.confirm.message).toContain("'Sales' is already in the list, so the two become one.");
      const { token } = ask.confirm;
      const r = await settle(api.rename_job_shift('Support', 'sales', [{ kind: 'rename_shift', choice: 'everywhere', token }]));
      expect(r.ok && r.all.find((s) => s.name === 'Sales')?.uses).toBe(3);
      expect(names(r)).not.toContain('Support');
    });

    it('a new spelling asks too, and never leaves a second name behind', async () => {
      const api = await seeded();
      const ask = await settle(api.rename_job_shift('Sales', 'SALES'));
      const token = ask.status === 'needs_confirm' ? ask.confirm.token : undefined;
      const r = await settle(api.rename_job_shift('Sales', 'SALES', [{ kind: 'rename_shift', choice: 'list', token }]));
      expect(names(r)).toEqual(['SALES', 'Support', 'Warehouse', 'Sales/Support', 'Training', 'Onboarding']);
      expect(r.ok && r.all[0].uses).toBe(2);
    });

    it('answers to an old question are stale', async () => {
      const api = await seeded();
      const r = await settle(api.rename_job_shift('Sales', 'Selling', [{ kind: 'rename_shift', choice: 'everywhere', token: 'old' }]));
      expect(r.status === 'error' && r.error.code).toBe('stale');
    });

    it('a failed write tells the page to read again, but a failed add does not', async () => {
      const api = await seeded();
      const before = names(await settle(api.get_job_shifts()));
      const seen: string[] = [];
      const offs = (['data:changed', 'timer:changed'] as const).map((n) => onEvent(n, () => seen.push(n)));
      window.__welehoMock!.failSave = true;
      expect(await settle(api.add_job_shift('Night'))).toMatchObject({ status: 'error', error: { code: 'save_failed' } });
      expect(seen).toEqual([]);
      for (const change of [
        () => api.rename_job_shift('Training', 'Course'),
        () => api.set_job_shift_hidden('Sales', true),
        () => api.set_default_job_shift('Training'),
        () => api.reorder_job_shifts([...before].reverse()),
      ]) {
        expect(await settle(change())).toMatchObject({ status: 'error', error: { code: 'save_failed' } });
        expect(seen.splice(0)).toEqual(['data:changed', 'timer:changed']);
      }
      offs.forEach((off) => off());
      expect(names(await settle(api.get_job_shifts()))).toEqual(before);
    });

    it('takes a new order only of the names in the list', async () => {
      const api = await seeded();
      const r = await settle(api.get_job_shifts());
      if (!r.ok) throw new Error('no list');
      const order = [...r.shifts].reverse();
      const ok = await settle(api.reorder_job_shifts(order));
      expect(ok.ok && ok.shifts).toEqual(order);
      expect((await settle(api.reorder_job_shifts(order.slice(1)))).status).toBe('invalid');
    });
  });

  it('keeps time off sorted, one row a day, and counts its workdays', async () => {
    setFlags('?mock&empty');
    const api: Api = createMockApi();
    const add = (from: string, to: string) => settle(api.save_absence({ from, to, kind: 'holiday', note: '' }));
    expect((await add('2027-07-05', '2027-07-16')).ok).toBe(true);
    const day = await add('2027-05-06', ''); // Ascension Day
    if (day.status !== 'saved') throw new Error('not saved');
    expect(day.absence).toMatchObject({ to: '2027-05-06', workdays: 0 });
    expect(day.absences.map((a) => [a.from, a.workdays])).toEqual([['2027-05-06', 0], ['2027-07-05', 10]]);
    expect(await add('2027-07-16', '2027-07-20')).toMatchObject({ status: 'invalid', field: 'from' });
    const gone = await settle(api.delete_absence(day.absence.id));
    if (!gone.ok) throw new Error('not deleted');
    expect(gone.absences).toHaveLength(1);
    expect((await settle(api.restore_absence(gone.deleted))).ok).toBe(true);
    const july = await settle(api.list_month(2027, 7));
    expect(july.ok && july.data.absences?.map((a) => a.from)).toEqual(['2027-07-05']);
  });

  it('names what is wrong with time off', async () => {
    vi.setSystemTime(new Date(2026, 11, 29, 12));
    setFlags('?mock&empty');
    const api: Api = createMockApi();
    const add = (from: string, to = '', more: object = {}) =>
      settle(api.save_absence({ from, to, kind: 'holiday', note: '', ...more }));
    const first = await add('2027-07-05', '2027-07-16');
    if (first.status !== 'saved') throw new Error('not saved');
    expect(await add('2027-07-16', '2027-07-20')).toMatchObject({ message: 'Holiday 5.–16.7.2027 is already on those days.' });
    expect(await add('soon')).toMatchObject({ status: 'invalid', field: 'from' });
    expect(await add('2030-01-01')).toMatchObject({ status: 'invalid', field: 'from' });
    expect(await add('2027-08-05', '2027-08-04')).toMatchObject({ status: 'invalid', field: 'to' });
    expect(await add('2027-08-05', '', { kind: 'party' })).toMatchObject({ status: 'invalid', field: 'kind' });

    // an edit may keep, move or lengthen its own days
    const longer = await add('2027-07-05', '2027-07-20', { id: first.absence.id, kind: 'flex', note: 'Lapland' });
    expect(longer).toMatchObject({ status: 'saved', absence: { id: first.absence.id, kind: 'flex', workdays: 12, note: 'Lapland' } });
    expect(longer.ok && longer.absences).toHaveLength(1);
  });

  it("knows today's time off, running or not", async () => {
    setFlags('?mock&dayoff=sick');
    const api: Api = createMockApi();
    const state = async () => {
      const r = await settle(api.get_timer());
      return r.ok ? r.timer.day_off : 'failed';
    };
    expect(await state()).toBe('sick');
    const rows = await settle(api.list_absences());
    if (!rows.ok) throw new Error('no list');
    await settle(api.delete_absence(rows.absences[0].id));
    expect(await state()).toBeNull();
  });

  it('works the balance out of the rule, the shifts and time off', async () => {
    vi.setSystemTime(new Date(2026, 8, 23, 12)); // a Wednesday
    setFlags('?mock&empty');
    const api: Api = createMockApi();
    const got = await settle(api.get_settings());
    if (!got.ok) throw new Error('no settings');
    expect(got.settings.balance).toMatchObject({ enabled: false, day_minutes: 450 });
    const save = (part: object) =>
      settle(api.save_settings({ ...got.settings, pay_rate: '', balance: { ...got.settings.balance, enabled: true, from: '2026-09-21', ...part } }));
    for (const bad of [{ from: '' }, { day_minutes: 0 }, { days: [] }, { opening_minutes: 60_001 }]) {
      expect(await save(bad)).toMatchObject({ status: 'invalid', field: 'balance' });
    }
    expect((await save({ opening_minutes: 60 })).ok).toBe(true);
    const minutes = async () => {
      const r = await settle(api.get_balance());
      return r.ok ? r.data.balance_minutes : NaN;
    };
    expect(await minutes()).toBe(60 - 900);
    await settle(api.save_absence({ from: '2026-09-21', to: '2026-09-21', kind: 'holiday', note: '' }));
    expect(await minutes()).toBe(60 - 450);
    await settle(api.save_absence({ from: '2026-09-22', to: '2026-09-22', kind: 'flex', note: '' }));
    expect(await minutes()).toBe(60 - 450);
  });

  it('&certfail turns update checks into a plain network error', async () => {
    setFlags('?mock&certfail');
    const api: Api = createMockApi();
    const r = await settle(api.check_updates());
    expect(r.status).toBe('error');
    if (r.status === 'error') expect(r.error.code).toBe('network');
  });

  it('save_ui_prefs takes a zoom level and rejects anything else', async () => {
    const api: Api = createMockApi();
    const ok = await settle(api.save_ui_prefs({ zoom: 120 }));
    expect(ok.ok && ok.settings.ui_prefs.zoom).toBe(120);
    for (const bad of [75, 115, 160]) {
      const r = await settle(api.save_ui_prefs({ zoom: bad }));
      expect(r.status).toBe('invalid');
    }
    const s = await settle(api.get_settings());
    expect(s.ok && s.settings.ui_prefs.zoom).toBe(120);
  });

  it('&zoom=130 seeds the UI zoom; a bad one is 100', async () => {
    setFlags('?mock&zoom=130');
    let r = await settle(createMockApi().get_settings());
    expect(r.ok && r.settings.ui_prefs.zoom).toBe(130);
    setFlags('?mock&zoom=125');
    r = await settle(createMockApi().get_settings());
    expect(r.ok && r.settings.ui_prefs.zoom).toBe(100);
  });

  it('&lulz&glass&skin=neon seed the UI prefs', async () => {
    setFlags('?mock&lulz&glass&skin=neon&pet=wizard');
    const api: Api = createMockApi();
    const r = await settle(api.get_settings());
    expect(r.ok).toBe(true);
    if (r.ok) {
      expect(r.settings.ui_prefs).toMatchObject({ lulz: true, liquid_glass: true, pet: 'wizard', pet_skin: 'neon' });
    }
  });
});
