// @vitest-environment jsdom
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
const { moved, withCurrent } = await import('../src/lib/jobShifts');
const { dialogs } = await import('../src/lib/stores/confirm');
const { applySettings, settings, shifts } = await import('../src/lib/stores/settings');
const { clearToasts, runUndo, toasts } = await import('../src/lib/stores/toasts');
const { refreshTimer, timer } = await import('../src/lib/stores/timer');
const { jobDraft } = await import('../src/views/timer/timerActions');
const { handleCloseRequest } = await import('../src/views/modals/closeFlow');
const { overlay, promptUpdate } = await import('../src/views/settings/updateFlow');
const { default: SettingsView } = await import('../src/views/settings/SettingsView.svelte');
const { default: EntryModal } = await import('../src/views/entries/EntryModal.svelte');

const START = ['Sales', 'Support', 'Warehouse', 'Sales/Support', 'Training', 'Onboarding'];

async function begin() {
  window.history.replaceState(null, '', '/?mock&empty');
  vi.spyOn(console, 'info').mockImplementation(() => {});
  bridge.api = createMockApi();
  await bridge.api.save_entry({ date: '2026-09-01', job_shift: 'Sales', time_in: '08:00', time_out: '16:00' });
  await bridge.api.save_entry({ date: '2026-09-02', job_shift: 'Support', time_in: '08:00', time_out: '16:00' });
  const r = await bridge.api.get_settings();
  if (!r.ok) throw new Error('no settings');
  applySettings(r.settings, r.shifts);
  await refreshTimer();
}

const list = () => screen.getByRole('list', { name: 'Your shifts' });
const names = () => [...list().querySelectorAll('.name')].map((n) => n.textContent);
const button = (name: string) => screen.getByRole('button', { name });
const saved = async () => {
  const r = await bridge.api.get_job_shifts();
  return r.ok ? r.shifts : [];
};
const unsaved = () => !!document.querySelector('.unsaved');

async function open() {
  render(SettingsView);
  await waitFor(() => expect(names()).toEqual(START));
}

/** Makes this name the saved default. */
async function makeDefault(name: string) {
  await bridge.api.save_settings({ ...get(settings), pay_rate: '20', default_job_shift: name });
  settings.update((s) => ({ ...s, default_job_shift: name }));
  await refreshTimer();
}

const defaultNow = async () => {
  const r = await bridge.api.get_settings();
  return r.ok ? r.settings.default_job_shift : null;
};
const jobField = () => document.getElementById('set-job') as HTMLInputElement;

/** Lets the call through only once the returned function is called. */
function hold(name: 'set_job_shift_hidden' | 'rename_job_shift') {
  const real = bridge.api[name].bind(bridge.api) as (...a: unknown[]) => Promise<unknown>;
  let go = () => {};
  const gate = new Promise<void>((r) => (go = r));
  vi.spyOn(bridge.api, name).mockImplementation((async (...a: unknown[]) => {
    await gate;
    return real(...a);
  }) as never);
  return go;
}

/** Answers the open question with the option of this id. */
async function answer(id: string) {
  const d = await waitFor(() => {
    const open = get(dialogs)[0];
    if (open?.type !== 'choice') throw new Error('no question');
    return open;
  });
  d.resolve(id);
  return d.request;
}

beforeEach(begin);
afterEach(() => {
  cleanup();
  clearToasts();
  vi.restoreAllMocks();
});

describe('Settings → Job shifts', () => {
  it('marks the default and moves a name with its buttons, saving at once', async () => {
    await open();
    const def = get(settings).default_job_shift;
    expect(within(list()).getByText('Default').closest('li')!.textContent).toContain(def);
    expect(button('Move Sales up')).toHaveProperty('disabled', true);
    await fireEvent.click(button('Move Support up'));
    expect(names().slice(0, 2)).toEqual(['Support', 'Sales']);
    // at the top there is only down left to go on with
    await waitFor(() => expect(document.activeElement).toBe(button('Move Support down')));
    expect(screen.getByText('Support, 1 of 6')).toBeTruthy();
    await waitFor(async () => expect((await saved()).slice(0, 2)).toEqual(['Support', 'Sales']));
    await waitFor(() => expect(get(shifts).slice(0, 2)).toEqual(['Support', 'Sales']));
    expect(unsaved()).toBe(false);
  });

  it('a quick run of moves ends in the order on screen', async () => {
    await open();
    for (let i = 0; i < 3; i++) await fireEvent.click(button('Move Sales down'));
    const want = ['Support', 'Warehouse', 'Sales/Support', 'Sales', 'Training', 'Onboarding'];
    expect(names()).toEqual(want);
    await waitFor(async () => expect(await saved()).toEqual(want));
    expect(names()).toEqual(want);
  });

  it('drags by the handle, and Escape puts the row back', async () => {
    vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(40);
    vi.spyOn(HTMLElement.prototype, 'offsetTop', 'get').mockImplementation(function (this: HTMLElement) {
      return [...(this.parentElement?.children ?? [])].indexOf(this) * 40;
    });
    await open();
    const pointer = (el: Element | Window, type: string, y: number) =>
      fireEvent(el, Object.assign(new MouseEvent(type, { bubbles: true, cancelable: true, clientY: y, button: 0 }), { pointerId: 1 }));
    const grip = () => list().querySelector('.grip')!;
    await pointer(grip(), 'pointerdown', 10);
    await pointer(window, 'pointermove', 90);
    expect(names().slice(0, 3)).toEqual(['Support', 'Warehouse', 'Sales']);
    const esc = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
    await fireEvent(document.body, esc);
    expect(esc.defaultPrevented).toBe(true);
    expect(names()).toEqual(START);
    await pointer(grip(), 'pointerdown', 10);
    await pointer(window, 'pointermove', 500);
    await pointer(window, 'pointerup', 500);
    const want = [...START.slice(1), 'Sales'];
    expect(names()).toEqual(want);
    await waitFor(async () => expect(await saved()).toEqual(want));
  });

  it('renames in place, past entries too, and the default follows', async () => {
    await bridge.api.save_settings({ ...get(settings), pay_rate: '20', default_job_shift: 'Sales' });
    settings.update((s) => ({ ...s, default_job_shift: 'Sales' }));
    await refreshTimer();
    await open();
    await fireEvent.click(button('Rename Sales'));
    const input = screen.getByRole('textbox', { name: 'New name for Sales' });
    await fireEvent.input(input, { target: { value: ' ' } });
    await fireEvent.keyDown(input, { key: 'Enter' });
    expect((await screen.findByRole('alert')).textContent).toContain('Enter a shift name.');
    await fireEvent.input(input, { target: { value: 'Selling' } });
    await fireEvent.keyDown(input, { key: 'Enter' });
    expect((await answer('everywhere')).message).toContain('1 past entry');
    await waitFor(() => expect(names()[0]).toBe('Selling'));
    await waitFor(() => expect(document.activeElement).toBe(button('Rename Selling')));
    expect(document.getElementById('set-job')).toHaveProperty('value', 'Selling');
    expect(get(settings).default_job_shift).toBe('Selling');
    expect(get(jobDraft)).toBe('Selling');
    expect(unsaved()).toBe(false);
  });

  it('keeps the name being typed when the question is cancelled, and Escape drops it', async () => {
    await open();
    await fireEvent.click(button('Rename Support'));
    const input = screen.getByRole('textbox', { name: 'New name for Support' });
    await fireEvent.input(input, { target: { value: 'Help' } });
    await fireEvent.keyDown(input, { key: 'Enter' });
    await answer('cancel');
    await waitFor(() => expect(document.activeElement).toBe(input));
    expect(input).toHaveProperty('value', 'Help');
    const esc = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
    await fireEvent(input, esc);
    expect(esc.defaultPrevented).toBe(true); // Settings stays open
    expect(names()).toEqual(START);
  });

  it('hides a used name with Undo, and lists it under Show hidden', async () => {
    await open();
    expect(screen.queryByText(/Show hidden/)).toBeNull();
    await fireEvent.click(button('Hide Support'));
    await waitFor(() => expect(names()).not.toContain('Support'));
    await waitFor(() => expect(get(toasts).map((t) => t.message)).toEqual(["Hid 'Support'."]));
    await waitFor(() => expect(document.activeElement).toBe(button('Remove Warehouse')));
    await fireEvent.click(button('Show hidden (1)'));
    expect(within(screen.getByRole('list', { name: 'Hidden shifts' })).getByText('1 entry')).toBeTruthy();
    runUndo();
    await waitFor(() => expect(names()).toEqual(START));
    expect(screen.queryByRole('list', { name: 'Hidden shifts' })).toBeNull();
  });

  it('shows a hidden name again from the list', async () => {
    await bridge.api.set_job_shift_hidden('Support', true);
    render(SettingsView);
    await fireEvent.click(await screen.findByRole('button', { name: 'Show hidden (1)' }));
    await fireEvent.click(button('Show Support in the list'));
    await waitFor(() => expect(names().at(-1)).toBe('Support'));
    expect(get(shifts)).toContain('Support');
  });

  it('removes a name no entry uses, and Undo puts it back in its place', async () => {
    await open();
    await fireEvent.click(button('Remove Warehouse'));
    await waitFor(() => expect(get(toasts).map((t) => t.message)).toEqual(["Removed 'Warehouse'."]));
    expect(screen.queryByText(/Show hidden/)).toBeNull();
    runUndo();
    await waitFor(() => expect(names()).toEqual(START));
  });

  it('hides, not removes, the name of the running shift', async () => {
    await bridge.api.timer_start('now', null, 'Warehouse');
    await refreshTimer();
    await open();
    await fireEvent.click(button('Hide Warehouse'));
    await waitFor(() => expect(get(toasts).map((t) => t.message)).toEqual(["Hid 'Warehouse'."]));
    expect(get(timer).job_shift).toBe('Warehouse');
    expect(button('Show hidden (1)')).toBeTruthy();
  });

  it('hiding the default says what it is now and keeps other edits', async () => {
    await open();
    const def = get(settings).default_job_shift;
    const rate = document.getElementById('set-rate') as HTMLInputElement;
    await fireEvent.input(rate, { target: { value: '33' } });
    await fireEvent.click(screen.getByRole('button', { name: new RegExp(`^(Hide|Remove) ${def}$`) }));
    const next = START.filter((n) => n !== def)[0];
    await waitFor(() => expect(get(toasts)[0]?.message).toContain(`The default is now '${next}'.`));
    expect(document.getElementById('set-job')).toHaveProperty('value', next);
    expect(rate.value).toBe('33');
    expect(unsaved()).toBe(true);
  });

  // first in the list and not: only the second needs the order put back too
  it.each(['Sales', 'Support'])('Undo makes a hidden %s the default again', async (def) => {
    await makeDefault(def);
    await open();
    await fireEvent.click(button(`Hide ${def}`));
    const next = START.filter((n) => n !== def)[0];
    await waitFor(() => expect(get(toasts)[0]?.message).toContain(`The default is now '${next}'.`));
    expect(await defaultNow()).toBe(next);
    runUndo();
    await waitFor(() => expect(names()).toEqual(START));
    await waitFor(async () => expect(await defaultNow()).toBe(def));
    await waitFor(() => expect(jobField().value).toBe(def));
    expect(get(settings).default_job_shift).toBe(def);
    expect(get(jobDraft)).toBe(def);
    expect(unsaved()).toBe(false);
  });

  it('Undo reaches a Settings page opened after the hide', async () => {
    await makeDefault('Support');
    await open();
    await fireEvent.click(button('Hide Support'));
    await waitFor(() => expect(get(toasts)[0]?.message).toContain("The default is now 'Sales'."));
    cleanup();
    render(SettingsView);
    await waitFor(() => expect(names()).not.toContain('Support'));
    expect(jobField().value).toBe('Sales');
    runUndo();
    await waitFor(() => expect(names()).toEqual(START));
    await waitFor(() => expect(jobField().value).toBe('Support'));
    expect(unsaved()).toBe(false);
    const sent = vi.spyOn(bridge.api, 'save_settings');
    await fireEvent.click(button('Save'));
    await waitFor(() => expect(sent).toHaveBeenCalled());
    expect(sent.mock.calls[0][0].default_job_shift).toBe('Support');
    await waitFor(() => expect(get(toasts).map((t) => t.message)).toContain('Settings saved.'));
  });

  it('Undo keeps a default chosen since', async () => {
    await makeDefault('Sales');
    await open();
    await fireEvent.click(button('Hide Sales'));
    await waitFor(() => expect(get(toasts)[0]?.message).toContain("The default is now 'Support'."));
    await makeDefault('Training');
    runUndo();
    await waitFor(() => expect(names()).toEqual(START));
    await new Promise((r) => setTimeout(r, 50));
    expect(await defaultNow()).toBe('Training');
    expect(get(settings).default_job_shift).toBe('Training');
  });

  it('a move while a name is being hidden waits for it', async () => {
    await open();
    const go = hold('set_job_shift_hidden');
    await fireEvent.click(button('Hide Support'));
    await fireEvent.click(button('Move Training up'));
    go();
    const want = ['Sales', 'Warehouse', 'Training', 'Sales/Support', 'Onboarding'];
    await waitFor(() => expect(names()).toEqual(want));
    await waitFor(async () => expect(await saved()).toEqual(want));
    expect(get(dialogs)).toEqual([]);
  });
});

describe('a name left in a field', () => {
  const rename = async (from: string, to: string) => {
    await fireEvent.click(button(`Rename ${from}`));
    const input = screen.getByRole('textbox', { name: `New name for ${from}` });
    await fireEvent.input(input, { target: { value: to } });
    return input;
  };
  const add = () => screen.getByLabelText<HTMLInputElement>('Add a shift');

  it('is renamed by Save, before the settings go', async () => {
    await makeDefault('Sales');
    await open();
    expect(unsaved()).toBe(false);
    await rename('Sales', 'Selling');
    expect(unsaved()).toBe(true);
    const sent = vi.spyOn(bridge.api, 'save_settings');
    await fireEvent.click(button('Save'));
    expect(sent).not.toHaveBeenCalled();
    await answer('everywhere');
    await waitFor(() => expect(sent).toHaveBeenCalledTimes(1));
    expect(sent.mock.calls[0][0].default_job_shift).toBe('Selling');
    expect((await saved())[0]).toBe('Selling');
    expect(await defaultNow()).toBe('Selling');
  });

  it('holds Save up when the rename is cancelled or refused', async () => {
    await open();
    const input = await rename('Support', 'Help');
    const sent = vi.spyOn(bridge.api, 'save_settings');
    await fireEvent.click(button('Save'));
    await answer('cancel');
    await new Promise((r) => setTimeout(r, 50));
    expect(sent).not.toHaveBeenCalled();
    expect(input).toHaveProperty('value', 'Help');
    await fireEvent.input(input, { target: { value: ' ' } });
    await fireEvent.click(button('Save'));
    expect((await screen.findByRole('alert')).textContent).toContain('Enter a shift name.');
    expect(sent).not.toHaveBeenCalled();
    expect(await saved()).toEqual(START);
  });

  it('is added by Save too, without changing the default', async () => {
    await makeDefault('Sales');
    await open();
    await fireEvent.input(add(), { target: { value: 'Delivery' } });
    expect(unsaved()).toBe(true);
    await fireEvent.click(button('Save'));
    await waitFor(async () => expect(await saved()).toContain('Delivery'));
    await waitFor(() => expect(get(toasts).map((t) => t.message)).toEqual(['Settings saved.']));
    expect(await defaultNow()).toBe('Sales');
  });
});

describe('closing Weleho with Settings open', () => {
  let close: ReturnType<typeof vi.spyOn>;
  let show: ReturnType<typeof vi.spyOn>;
  const edit = () => fireEvent.input(document.getElementById('set-rate')!, { target: { value: '33' } });
  const rate = async () => {
    const r = await bridge.api.get_settings();
    return r.ok ? r.settings.pay_rate : null;
  };
  beforeEach(async () => {
    await open();
    close = vi.spyOn(bridge.api, 'close_app');
    show = vi.spyOn(bridge.api, 'open_window');
  });

  it('asks nothing when all is saved', async () => {
    await handleCloseRequest();
    expect(close).toHaveBeenCalled();
    expect(show).not.toHaveBeenCalled();
    expect(get(dialogs)).toEqual([]);
  });

  it('Save saves first, with the window up for the question', async () => {
    await edit();
    const closing = handleCloseRequest();
    const q = await answer('save');
    expect(q.options.map((o) => o.id)).toEqual(['save', 'discard', 'cancel']);
    expect(show).toHaveBeenCalledTimes(1);
    await closing;
    expect(await rate()).toBe(33);
    expect(close).toHaveBeenCalled();
  });

  it('Discard closes without saving, Cancel stays', async () => {
    const before = await rate();
    await edit();
    let closing = handleCloseRequest();
    await answer('cancel');
    await closing;
    expect(close).not.toHaveBeenCalled();
    expect(unsaved()).toBe(true);
    closing = handleCloseRequest();
    await answer('discard');
    await closing;
    expect(close).toHaveBeenCalled();
    expect(await rate()).toBe(before);
  });

  it('a save that fails keeps it open', async () => {
    await fireEvent.input(document.getElementById('set-rate')!, { target: { value: 'x' } });
    const closing = handleCloseRequest();
    await answer('save');
    await closing;
    expect(close).not.toHaveBeenCalled();
    expect(unsaved()).toBe(true);
  });
});

describe('installing an update with Settings open', () => {
  const rate = async () => {
    const r = await bridge.api.get_settings();
    return r.ok ? r.settings.pay_rate : null;
  };
  /** Presses Install in the update prompt. */
  const accept = async () => {
    const done = promptUpdate('9.9.9', '2.1.9', { wait: false });
    const d = await waitFor(() => {
      const open = get(dialogs)[0];
      if (open?.type !== 'sheet') throw new Error('no prompt');
      return open;
    });
    d.resolve(true);
    return done;
  };

  it('asks about unsaved changes first', async () => {
    const install = vi.spyOn(bridge.api, 'install_update').mockResolvedValue({ ok: true, status: 'ok' });
    await open();
    await fireEvent.input(document.getElementById('set-rate')!, { target: { value: '33' } });
    let done = accept();
    await answer('cancel');
    await done;
    expect(install).not.toHaveBeenCalled();
    expect(get(overlay)).toBeNull();
    expect(unsaved()).toBe(true);
    let stored: number | null = null;
    install.mockImplementation(async () => {
      stored = await rate();
      return { ok: true, status: 'ok' };
    });
    done = accept();
    await answer('save');
    await done;
    expect(install).toHaveBeenCalledOnce();
    expect(stored).toBe(33);
    overlay.set(null);
  });
});

describe('a hidden name in the pickers', () => {
  it('is offered only where it is the value already', () => {
    expect(withCurrent(['Sales'], 'Old')).toEqual(['Sales', 'Old']);
    expect(withCurrent(['Sales'], 'sales ')).toEqual(['Sales']);
    expect(withCurrent(['Sales'], '')).toEqual(['Sales']);
    expect(withCurrent(['Sales'], undefined)).toEqual(['Sales']);
  });

  it("stays in an old entry's list", async () => {
    await bridge.api.set_job_shift_hidden('Support', true);
    shifts.set(await saved());
    const r = await bridge.api.list_month(2026, 9);
    const entry = r.ok ? r.data.entries.find((e) => e.job_shift === 'Support')! : null;
    render(EntryModal, { entry, defaultDate: '2026-09-02', onclose: () => {} });
    const box = document.getElementById('em-job') as HTMLInputElement;
    expect(box.value).toBe('Support');
    await fireEvent.keyDown(box, { key: 'ArrowDown' });
    const options = screen.getAllByRole('option', { hidden: true }).map((o) => o.textContent?.trim());
    expect(options).toContain('Support');
    expect(options).toContain('Sales');
  });
});

it('moved keeps the target inside the list', () => {
  expect(moved(['a', 'b', 'c'], 0, 2)).toEqual(['b', 'c', 'a']);
  expect(moved(['a', 'b', 'c'], 2, -5)).toEqual(['c', 'a', 'b']);
  expect(moved(['a', 'b', 'c'], 0, 9)).toEqual(['b', 'c', 'a']);
});
