// @vitest-environment jsdom
import { cleanup, fireEvent, render, waitFor } from '@testing-library/svelte';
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
const { dialogs } = await import('../src/lib/stores/confirm');
const { month, refreshMonth, setViewMonth, viewMonth } = await import('../src/lib/stores/entries');
const { clearToasts, toasts } = await import('../src/lib/stores/toasts');
const { showImportResult } = await import('../src/views/entries/importResult');
const { default: EntriesView } = await import('../src/views/entries/EntriesView.svelte');

/** The dialog on screen; `pick` answers it. */
async function dialog() {
  await waitFor(() => expect(get(dialogs)).toHaveLength(1), { timeout: 3000 });
  const d = get(dialogs)[0];
  if (d.type !== 'choice') throw new Error('not a question');
  return { req: d.request, labels: d.request.options.map((o) => o.label), pick: d.resolve };
}

beforeEach(async () => {
  window.history.replaceState(null, '', '/?mock&empty');
  vi.spyOn(console, 'info').mockImplementation(() => {});
  bridge.api = createMockApi();
  await setViewMonth(2026, 12);
  await refreshMonth();
});

afterEach(() => {
  cleanup();
  clearToasts();
  month.set(null);
  vi.restoreAllMocks();
});

const row = { date: '2026-11-03', job_shift: 'Sales', time_in: '08:00', time_out: '16:00' };

describe('the message after an import', () => {
  it('only has OK when nothing was added', async () => {
    const shown = showImportResult({ undo: null, months: [] }, 'Imported 0 entries.', 'success');
    const d = await dialog();
    expect(d.labels).toEqual(['OK']);
    d.pick('ok');
    await shown;
  });

  it('offers undo, and no month when the one on screen got shifts', async () => {
    const shown = showImportResult({ undo: 'x', months: ['2026-12', '2027-01'] }, 'Imported.', 'warning');
    const d = await dialog();
    expect(d.labels).toEqual(['OK', 'Undo import']);
    expect(d.req).toMatchObject({ title: 'Import complete', message: 'Imported.', icon: 'warning', default: 'ok', cancel: 'ok' });
    d.pick('ok');
    await shown;
    expect(get(toasts)).toHaveLength(0);
  });

  it('goes to the latest month that got shifts', async () => {
    const shown = showImportResult({ undo: 'x', months: ['2026-02', '2026-11'] }, 'Imported.', 'success');
    const d = await dialog();
    expect(d.labels).toEqual(['OK', 'Go to November 2026', 'Undo import']);
    d.pick('go');
    await shown;
    expect(get(viewMonth)).toEqual({ year: 2026, month: 11 });
  });

  it('undoes the import and says what it removed', async () => {
    await setViewMonth(2026, 11);
    const r = await bridge.api.ocr_save([row]);
    if (!r.ok) throw new Error('not saved');
    await refreshMonth();
    expect(get(month)?.entries).toHaveLength(1);
    const shown = showImportResult(r, 'Imported.', 'success');
    (await dialog()).pick('undo');
    await shown;
    expect(get(month)?.entries).toHaveLength(0);
    expect(get(toasts).map((x) => x.message)).toEqual(['Removed 1 imported shift.']);
  });

  it('shows why an undo failed', async () => {
    const shown = showImportResult({ undo: 'old', months: ['2026-12'] }, 'Imported.', 'success');
    (await dialog()).pick('undo');
    await waitFor(() => expect(get(dialogs)[0]?.type === 'choice' && get(dialogs)[0]).toMatchObject({ request: { title: 'Could not undo' } }));
    const d = await dialog();
    expect(d.req.message).toBe('That import can no longer be undone.');
    d.pick('ok');
    await shown;
  });
});

describe('importing in the Shifts view', () => {
  const button = (name: string, all = [...document.querySelectorAll('button')]) =>
    all.filter((b) => b.textContent?.trim() === name);

  it('has Import in an empty month, opening the import menu', async () => {
    render(EntriesView);
    const inEmpty = button('Import', [...document.querySelectorAll<HTMLButtonElement>('.empty-actions button')])[0];
    await fireEvent.click(inEmpty);
    expect(document.querySelector('[role="menu"]')).toBeTruthy();
    // only the button that opened the menu says it's open
    expect(button('Import').map((b) => b.getAttribute('aria-expanded'))).toEqual(['false', 'true']);
  });

  it('warns when some rows could not be read', async () => {
    vi.spyOn(bridge.api, 'import_excel').mockResolvedValue({
      ok: true, status: 'ok', imported: 2, skipped: 0, files: 1, errors: [], undo: 'x', months: ['2026-12'],
      notes: ['a.xlsx: could not read the start time on row 7. That row was left out.'],
    });
    render(EntriesView);
    await fireEvent.click(button('Import')[0]);
    await fireEvent.click([...document.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')].find((b) => b.textContent?.includes('From Excel'))!);
    const d = await dialog();
    expect(d.req.icon).toBe('warning');
    expect(d.req.message).toContain('row 7');
    d.pick('ok');
  });
});
