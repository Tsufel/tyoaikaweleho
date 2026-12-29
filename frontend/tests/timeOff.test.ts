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
const bridge = vi.hoisted(() => ({ api: {} as import('../src/lib/api/types').Api }));
vi.mock('../src/lib/api/bridge', () => ({
  api: new Proxy({}, { get: (_, k) => (bridge.api as unknown as Record<PropertyKey, unknown>)[k] }),
  ready: Promise.resolve(),
  isMock: () => true,
}));

const { createMockApi } = await import('../src/lib/api/mock');
const { availableItems } = await import('../src/lib/commandPalette');
const { runCommand } = await import('../src/lib/shortcuts');
const { dialogs } = await import('../src/lib/stores/confirm');
const { month, refreshMonth, setViewMonth } = await import('../src/lib/stores/entries');
const { clearToasts, runUndo, toasts } = await import('../src/lib/stores/toasts');
const { default: ConfirmHost } = await import('../src/lib/ui/ConfirmHost.svelte');
const { default: Toasts } = await import('../src/lib/ui/Toasts.svelte');
const { default: EntriesView } = await import('../src/views/entries/EntriesView.svelte');
const { absences } = await import('../src/views/entries/timeOffFlow');

const button = (name: string | RegExp) => screen.getByRole('button', { name });
const sheet = () => screen.findByRole('dialog', { name: 'Time off' });
const field = (name: string) => screen.getByLabelText<HTMLInputElement>(name);
const type = (name: string, value: string) => fireEvent.input(field(name), { target: { value } });
const save = (id = 'time-off') => fireEvent.submit(document.getElementById(id)!);
const banner = () =>
  [...document.querySelectorAll('.time-off button')].map((b) => b.textContent!.replace(/\s+/g, ' ').trim());
const said = () => get(toasts).map((t) => t.message);
const stored = async () => {
  const r = await bridge.api.list_absences();
  return r.ok ? r.absences.map((a) => `${a.kind} ${a.from} ${a.to}`) : [];
};
const add = (from: string, to: string, kind: 'holiday' | 'sick' = 'holiday', note = '') =>
  bridge.api.save_absence({ from, to, kind, note });

beforeEach(async () => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date(2026, 11, 29, 12) });
  window.history.replaceState(null, '', '/?mock&empty');
  vi.spyOn(console, 'info').mockImplementation(() => {});
  bridge.api = createMockApi();
  absences.set(null);
  await setViewMonth(2027, 7);
  await refreshMonth();
  render(ConfirmHost);
  render(EntriesView);
});

afterEach(() => {
  for (const d of get(dialogs)) {
    if (d.type === 'sheet') d.resolve(null);
    else d.resolve('no');
  }
  cleanup();
  clearToasts();
  month.set(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('adding time off', () => {
  it('takes a holiday next summer from two short dates', async () => {
    await fireEvent.click(button('Time off'));
    const dialog = await sheet();
    await waitFor(() => expect(document.activeElement).toBe(field('First day')));
    expect(field('First day').value).toBe('1.7.2027'); // the month on screen
    expect(await within(dialog).findByText('No time off planned.')).toBeTruthy();

    await type('First day', '5.7.');
    expect(dialog.textContent).toContain('5.7.2027 · 1 workday');
    await type('Last day (optional)', '16.7.');
    expect(dialog.textContent).toContain('5.–16.7.2027 · 10 workdays');
    await save();

    const upcoming = await within(dialog).findByRole('list', { name: 'Upcoming time off' });
    expect(within(upcoming).getAllByRole('listitem')).toHaveLength(1);
    expect(dialog.textContent).toContain('2027: Holiday 10 workdays');
    expect(said()).toEqual(['Added Holiday 5.–16.7.2027.']);
    // ready for the next one
    await waitFor(() => expect(field('First day').value).toBe(''));
    // and in the month behind, which has no shifts
    await waitFor(() => expect(banner()).toEqual(['Holiday 5.–16.7. · 10 workdays']));
    expect(await stored()).toEqual(['holiday 2027-07-05 2027-07-16']);
  });

  it('is offered in an empty month and in the command palette', async () => {
    expect(availableItems(undefined, 'main').map((i) => i.cmd)).toContain('absence.add');
    await fireEvent.click(button('Add time off'));
    await sheet();
    get(dialogs)[0].resolve(null as never);
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(runCommand('absence.add')).toBe(true);
    await sheet();
  });

  it('takes the kind and the note', async () => {
    await fireEvent.click(button('Time off'));
    const dialog = await sheet();
    await fireEvent.click(within(dialog).getByRole('radio', { name: 'Sick leave' }));
    await type('Note (optional)', 'Flu');
    await save();
    await waitFor(() => expect(banner()).toEqual(['Sick leave 1.7. · 1 workday Flu']));
  });

  it('says under the field what is wrong and writes nothing', async () => {
    await add('2027-07-05', '2027-07-16');
    await fireEvent.click(button('Time off'));
    const dialog = await sheet();
    await within(dialog).findByRole('list', { name: 'Upcoming time off' });
    await type('First day', 'soon');
    await save();
    expect((await within(dialog).findByRole('alert')).textContent).toContain('Enter the first day');
    expect(document.activeElement).toBe(field('First day'));

    await type('First day', '10.7.');
    expect(dialog.textContent).toContain('Holiday 5.–16.7.2027 is already on those days.');
    await save();
    expect(within(dialog).getByRole('alert').textContent).toContain('already on those days');

    await type('First day', '20.7.');
    await type('Last day (optional)', '19.7.');
    await save();
    await waitFor(() => expect(document.activeElement).toBe(field('Last day (optional)')));
    expect(await stored()).toEqual(['holiday 2027-07-05 2027-07-16']);
  });

  it('asks before typed dates are thrown away', async () => {
    await fireEvent.click(button('Time off'));
    const dialog = await sheet();
    await type('Last day (optional)', '9.7.');
    await fireEvent.click(within(dialog).getByText('Close'));
    await screen.findByText('Discard this time off?');
    await fireEvent.click(button('Keep editing'));
    expect(get(dialogs)).toHaveLength(1);
  });
});

describe('the list', () => {
  beforeEach(async () => {
    await add('2027-07-05', '2027-07-16', 'holiday', 'Lapland');
    await add('2026-12-28', '2026-12-30');
    await add('2026-02-02', '2026-02-03', 'sick');
    await add('2025-08-04', '2025-08-08');
    await fireEvent.click(button('Time off'));
    await waitFor(() => expect(document.querySelectorAll('.rows li')).toHaveLength(2));
  });

  const rows = (name: string) =>
    within(screen.getByRole('list', { name })).getAllByRole('listitem').map((li) => li.textContent!.replace(/\s+/g, ' ').trim());

  it('has upcoming first and the past by year behind a button', async () => {
    const dialog = await sheet();
    expect(rows('Upcoming time off')).toEqual([
      '28.–30.12.2026 Now Holiday · 3 workdays',
      '5.–16.7.2027 Holiday · 10 workdays · Lapland',
    ]);
    expect(dialog.textContent).toContain('2026: Holiday 3 workdays, Sick leave 2');
    await fireEvent.click(button('Show past (2)'));
    expect(rows('Time off in 2026')).toEqual(['2.–3.2.2026 Sick leave · 2 workdays']);
    expect(rows('Time off in 2025')).toHaveLength(1);
    expect(dialog.textContent).toContain('2025: Holiday 5 workdays');
  });

  it('deletes without a question, keeps the focus in the list, and undoes', async () => {
    await fireEvent.click(button('Delete Holiday 28.–30.12.2026'));
    await waitFor(() => expect(said()).toContain('Deleted Holiday 28.–30.12.2026.'));
    await waitFor(() => expect(document.activeElement?.getAttribute('aria-label')).toBe('Delete Holiday 5.–16.7.2027'));
    expect(await stored()).toHaveLength(3);
    // Ctrl+Z works in the sheet too
    await fireEvent.keyDown(document.activeElement!, { key: 'z', ctrlKey: true });
    await waitFor(() => expect(said()).toContain('Restored Holiday 28.–30.12.2026.'));
    expect(await stored()).toHaveLength(4);
  });

  it('has the Undo of a delete within reach while the sheet is open', async () => {
    render(Toasts);
    await fireEvent.click(button('Delete Holiday 28.–30.12.2026'));
    const undo = await screen.findByRole('button', { name: 'Undo' });
    // beside the sheet on <body>, where its z-index counts, not inside #app
    expect(undo.closest('.toasts')!.parentElement).toBe(document.body);
    // and higher up than without a sheet, whose Close would be under it
    expect(undo.closest('.toasts')!.classList).toContain('over-modal');
    // and the sheet does not take the focus back from it
    undo.focus();
    expect(document.activeElement).toBe(undo);
    await fireEvent.click(undo);
    await waitFor(async () => expect(await stored()).toHaveLength(4));
    get(dialogs)[0].resolve(null as never);
    await waitFor(() => expect(document.querySelector('.over-modal')).toBeNull());
  });

  it('keeps the focus on a row an edit moves to the past, or on what shows it', async () => {
    const edit = async (name: string, from: string, to: string) => {
      const el = button(name);
      el.focus();
      await fireEvent.click(el);
      const dialog = await screen.findByRole('dialog', { name: 'Edit time off' });
      await fireEvent.input(within(dialog).getByLabelText('First day'), { target: { value: from } });
      await fireEvent.input(within(dialog).getByLabelText('Last day (optional)'), { target: { value: to } });
      await save('time-off-edit');
      await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Edit time off' })).toBeNull());
    };
    // folded: the button that shows it
    await edit('Edit Holiday 5.–16.7.2027', '2.11.2026', '3.11.2026');
    await waitFor(() => expect(document.activeElement).toBe(button('Show past (3)')));
    await fireEvent.click(button('Show past (3)'));
    // and back again, to the row itself
    await edit('Edit Holiday 2.–3.11.2026', '5.7.2027', '16.7.2027');
    await waitFor(() => expect(document.activeElement).toBe(button('Edit Holiday 5.–16.7.2027')));
  });

  it('edits a row in its own sheet, on top', async () => {
    await fireEvent.click(button('Edit Holiday 5.–16.7.2027'));
    const edit = await screen.findByRole('dialog', { name: 'Edit time off' });
    const last = within(edit).getByLabelText<HTMLInputElement>('Last day (optional)');
    expect(last.value).toBe('16.7.2027');
    await fireEvent.input(last, { target: { value: '23.7.' } });
    await save('time-off-edit');
    await waitFor(() => expect(rows('Upcoming time off')[1]).toBe('5.–23.7.2027 Holiday · 15 workdays · Lapland'));
    expect(get(dialogs)).toHaveLength(1);
  });
});

describe('the only time off', () => {
  const ctrlZ = () => fireEvent.keyDown(document.activeElement!, { key: 'z', ctrlKey: true });

  beforeEach(async () => {
    await add('2027-07-05', '2027-07-16');
    await fireEvent.click(button('Time off'));
    await fireEvent.click(await screen.findByRole('button', { name: 'Delete Holiday 5.–16.7.2027' }));
    await waitFor(async () => expect(await stored()).toEqual([]));
  });

  it('can be deleted and put back with the keys alone', async () => {
    await waitFor(() => expect(document.activeElement).toBe(screen.getByText('No time off planned.')));
    await ctrlZ();
    await waitFor(async () => expect(await stored()).toHaveLength(1));
  });

  it('comes back with Ctrl+Z from an untouched field, but typed text has its own', async () => {
    field('First day').focus();
    await type('First day', '6.7.');
    await ctrlZ();
    expect(said()).toEqual(['Deleted Holiday 5.–16.7.2027.']);
    await type('First day', '1.7.2027'); // as it was
    await ctrlZ();
    await waitFor(async () => expect(await stored()).toHaveLength(1));
  });
});

describe('the month list', () => {
  it('opens a row for editing; deleted there, Undo brings it back', async () => {
    await add('2027-06-28', '2027-07-04');
    await waitFor(() => expect(banner()).toEqual(['Holiday 28.6.–4.7. · 5 workdays']));
    await fireEvent.click(button(/^Holiday 28\.6/));
    const edit = await screen.findByRole('dialog', { name: 'Edit time off' });
    await fireEvent.click(within(edit).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(banner()).toEqual([]));
    expect(get(dialogs)).toHaveLength(0);
    await waitFor(() => expect(document.activeElement).toBe(button('Time off')));
    runUndo();
    await waitFor(() => expect(banner()).toHaveLength(1));
  });

  it('shows it above the shifts too, but not among filtered ones', async () => {
    await add('2027-07-05', '2027-07-16');
    await bridge.api.save_entry({ date: '2027-07-01', job_shift: 'Sales', time_in: '08:00', time_out: '16:00' });
    await refreshMonth();
    await waitFor(() => expect(banner()).toHaveLength(1));
    await screen.findByRole('grid');
    await fireEvent.input(screen.getByRole('searchbox'), { target: { value: 'sales' } });
    expect(banner()).toEqual([]);
  });

  it('writes nothing for an unchanged edit', async () => {
    await add('2027-07-05', '2027-07-16');
    const write = vi.spyOn(bridge.api, 'save_absence');
    await waitFor(() => expect(banner()).toHaveLength(1));
    await fireEvent.click(button(/^Holiday 5/));
    await screen.findByRole('dialog', { name: 'Edit time off' });
    await save('time-off-edit');
    await waitFor(() => expect(get(dialogs)).toHaveLength(0));
    expect(write).not.toHaveBeenCalled();
  });
});
