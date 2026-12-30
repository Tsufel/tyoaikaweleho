// @vitest-environment jsdom
import { readFileSync } from 'node:fs';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { missingDays } from '../src/lib/missing';
import type { MonthData } from '../src/lib/api/types';
import type { ChoiceRequest } from '../src/lib/stores/confirm';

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
const { month, refreshMonth, setViewMonth, viewMonth } = await import('../src/lib/stores/entries');
const { dialogs } = await import('../src/lib/stores/confirm');
const { clearToasts } = await import('../src/lib/stores/toasts');
const { default: EntriesView } = await import('../src/views/entries/EntriesView.svelte');
const { askAboutMissing, HIDDEN_KEY, hiddenMonths, hideMonth, missingDayText, openDays, readHidden } = await import(
  '../src/views/entries/missingDays'
);

/** What storage.py's side of the fixture expands to. */
interface Case {
  name: string;
  worked: (string | [string, string, number[]])[];
  except?: string[];
  absences?: [string, string][];
  rule?: number[];
  busy?: string[];
  year: number;
  month: number;
  today: string;
  missing: string[];
}
const local = (iso: string) => new Date(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8));
const isoOf = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

function worked(c: Case) {
  const out: { date: string }[] = [];
  for (const w of c.worked) {
    const [first, last, days] = typeof w === 'string' ? [w, w, [0, 1, 2, 3, 4, 5, 6]] : w;
    for (const d = local(first); isoOf(d) <= last; d.setDate(d.getDate() + 1))
      if (days.includes((d.getDay() + 6) % 7) && !c.except?.includes(isoOf(d))) out.push({ date: isoOf(d) });
  }
  return out;
}

describe('the dev mock finds the same days as missing.py', () => {
  const { cases } = JSON.parse(readFileSync('../tests/fixtures/missing_days.json', 'utf8')) as { cases: Case[] };
  it.each(cases.map((c) => [c.name, c] as const))('%s', (_, c) => {
    const absences = (c.absences ?? []).map(([from, to], i) => ({ id: String(i), from, to, kind: 'holiday' as const, note: '' }));
    expect(missingDays(worked(c), absences, c.rule ?? [0, 1, 2, 3, 4], c.year, c.month, local(c.today), c.busy)).toEqual(c.missing);
  });
});

const closeDialogs = () => get(dialogs).forEach((d) => d.resolve('cancel'));
const question = (all = get(dialogs)) => (all[0] as { request?: ChoiceRequest } | undefined)?.request;

const data = (year: number, m: number, missing_days?: string[]) => ({ year, month: m, missing_days }) as MonthData;

describe('hidden months', () => {
  beforeEach(() => {
    localStorage.clear();
    hiddenMonths.set([]);
  });
  afterEach(() => vi.restoreAllMocks());

  it('keeps the 24 latest', () => {
    for (let i = 0; i < 30; i++) hideMonth({ year: 2024 + Math.floor(i / 12), month: (i % 12) + 1 });
    const kept = readHidden();
    expect(kept).toHaveLength(24);
    expect([kept[0], kept[23]]).toEqual(['2024-07', '2026-06']);
    hideMonth({ year: 2024, month: 7 });
    expect(readHidden()).toHaveLength(24);
    expect(readHidden()[23]).toBe('2024-07');
  });

  it('hides only its own month', () => {
    hideMonth({ year: 2026, month: 12 });
    expect(openDays(data(2026, 12, ['2026-12-08']), get(hiddenMonths))).toEqual([]);
    expect(openDays(data(2026, 11, ['2026-11-10']), get(hiddenMonths))).toEqual(['2026-11-10']);
    expect(openDays(data(2026, 11), [])).toEqual([]);
    expect(openDays(null, [])).toEqual([]);
  });

  it.each(['{', '7', 'null', '{"a":1}'])('reads %s as nothing hidden', (stored) => {
    localStorage.setItem(HIDDEN_KEY, stored);
    expect(readHidden()).toEqual([]);
  });

  it('works without localStorage', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    expect(readHidden()).toEqual([]);
    hideMonth({ year: 2026, month: 12 });
    expect(get(hiddenMonths)).toEqual(['2026-12']);
  });
});

describe('the export question', () => {
  afterEach(closeDialogs);

  it('names up to eight dates', async () => {
    hiddenMonths.set([]);
    const days = [1, 2, 3, 4, 7, 8, 9, 10, 11].map((n) => `2026-12-${String(n).padStart(2, '0')}`);
    void askAboutMissing(data(2026, 12, days));
    expect(question()).toMatchObject({ title: 'Days without a shift', default: 'yes' });
    expect(question()!.message).toBe(
      'Nothing is saved for Tue 1 Dec, Wed 2 Dec, Thu 3 Dec, Fri 4 Dec, Mon 7 Dec, Tue 8 Dec, Wed 9 Dec, Thu 10 Dec, … Export anyway?',
    );
  });

  it('speaks of one day', () => {
    hiddenMonths.set([]);
    void askAboutMissing(data(2026, 12, ['2026-12-29']));
    expect(question()!.title).toBe('Day without a shift');
    expect(question()!.message).toBe('Nothing is saved for Tue 29 Dec. Export anyway?');
  });

  it('is not asked without missing days, in a hidden month or when the month could not be read', async () => {
    hiddenMonths.set(['2026-12']);
    expect(await askAboutMissing(data(2026, 12, ['2026-12-08']))).toBe(true);
    expect(await askAboutMissing(data(2026, 11, []))).toBe(true);
    expect(await askAboutMissing(null)).toBe(true);
    expect(get(dialogs)).toEqual([]);
  });
});

it('writes a day as the language does', async () => {
  expect(missingDayText('2026-12-08')).toBe('Tue 8 Dec');
  window.history.replaceState(null, '', '/?lang=fi');
  vi.resetModules();
  const fi = await import('../src/views/entries/missingDays');
  const { dialogs: fiDialogs } = await import('../src/lib/stores/confirm');
  expect(fi.missingDayText('2026-12-08')).toBe('ti 8.12.');
  void fi.askAboutMissing(data(2026, 11, ['2026-11-10', '2026-11-11']));
  expect(question(get(fiDialogs))!.message).toBe(
    'Näille päiville ei ole merkintää: ti 10.11., ke 11.11. Viedäänkö silti?',
  );
  window.history.replaceState(null, '', '/');
  vi.resetModules();
});

describe('in Shifts', () => {
  const save = (date: string) => bridge.api.save_entry({ date, job_shift: 'Sales', time_in: '08:00', time_out: '16:00' });
  let exported: ReturnType<typeof vi.spyOn>;

  async function open(now: Date, days: string[], view: [number, number]) {
    vi.useFakeTimers({ toFake: ['Date'], now });
    window.history.replaceState(null, '', '/?mock&empty');
    localStorage.clear();
    hiddenMonths.set([]);
    bridge.api = createMockApi();
    for (const d of days) await save(d);
    exported = vi.spyOn(bridge.api, 'export_month');
    await setViewMonth(...view);
    await refreshMonth();
    render(EntriesView);
  }
  const line = () => screen.queryByRole('group', { name: 'No shift saved for' });
  const texts = () => within(line()!).getAllByRole('button').map((b) => b.textContent!.trim());
  const answer = async (id: string) => {
    await waitFor(() => expect(get(dialogs)).toHaveLength(1), { timeout: 3000 });
    get(dialogs)[0].resolve(id as never);
  };

  beforeEach(() => {
    vi.spyOn(console, 'info').mockImplementation(() => {});
  });
  afterEach(() => {
    cleanup();
    clearToasts();
    closeDialogs();
    month.set(null);
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  // Mondays and Tuesdays, two of each; seven days are missing after them
  const START = ['2026-11-30', '2026-12-01', '2026-12-07', '2026-12-08'];
  const YEAR_END = new Date(2026, 11, 30, 12);

  it('lists the days, five at first, and adds a shift on the one clicked', async () => {
    await open(YEAR_END, [...START, '2026-11-24', '2026-11-17', '2026-11-26', '2026-11-19'], [2026, 12]);
    // Thursdays 3, 10 and 17 too; the 24th is a holiday
    expect(texts()).toEqual(['Thu 3 Dec', 'Thu 10 Dec', 'Mon 14 Dec', 'Tue 15 Dec', 'Thu 17 Dec', '+4 more', 'Hide for this month']);
    await fireEvent.click(screen.getByRole('button', { name: '+4 more' }));
    await waitFor(() => expect(texts()).toHaveLength(10));
    expect(document.activeElement?.textContent?.trim()).toBe('Mon 21 Dec');

    await fireEvent.click(screen.getByRole('button', { name: 'Add a shift on Tue 15 Dec' }));
    await waitFor(() => expect(get(dialogs)).toHaveLength(1));
    const sheet = get(dialogs)[0] as unknown as { props: { entry: null; defaultDate: string } };
    expect(sheet.props).toMatchObject({ entry: null, defaultDate: '2026-12-15' });
    get(dialogs)[0].resolve(null as never);

    await save('2026-12-15');
    await refreshMonth();
    await waitFor(() => expect(texts()).not.toContain('Tue 15 Dec'));
  });

  it('is hidden for the month, and the export does not ask then', async () => {
    await open(YEAR_END, START, [2026, 12]);
    await fireEvent.click(screen.getByRole('button', { name: 'Hide for this month' }));
    await waitFor(() => expect(line()).toBeNull());
    expect(JSON.parse(localStorage.getItem(HIDDEN_KEY)!)).toEqual(['2026-12']);
    runCommand('export');
    await waitFor(() => expect(exported).toHaveBeenCalledWith(2026, 12));
    expect(get(dialogs)).toEqual([]);
  });

  it('asks once before the export', async () => {
    await open(YEAR_END, START, [2026, 12]);
    runCommand('export');
    await answer('no');
    await new Promise((r) => setTimeout(r, 50));
    expect(exported).not.toHaveBeenCalled();
    runCommand('export');
    await answer('yes');
    await waitFor(() => expect(exported).toHaveBeenCalledWith(2026, 12));
  });

  it('asks about the previous month and goes there on Cancel', async () => {
    await open(new Date(2027, 0, 3, 12), START, [2027, 1]);
    expect(line()).toBeNull();
    runCommand('export');
    await answer('prev');
    await waitFor(() => expect(question()?.title).toBe('Days without a shift'));
    await answer('no');
    await waitFor(() => expect(get(viewMonth)).toEqual({ year: 2026, month: 12 }));
    await waitFor(() => expect(line()).not.toBeNull());
    expect(exported).not.toHaveBeenCalled();
  });
});
