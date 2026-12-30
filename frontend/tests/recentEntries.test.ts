// @vitest-environment jsdom
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { EntryRow, MonthData } from '../src/lib/api/types';

const listMonth = vi.fn();
vi.mock('../src/lib/api/bridge', () => ({
  api: { list_month: (...a: unknown[]) => listMonth(...a) },
  ready: Promise.resolve(),
  isMock: () => true,
}));

const { emitEvent } = await import('../src/lib/api/events');
const { refreshToday } = await import('../src/lib/stores/app');
const { month, refreshMonth, viewMonth } = await import('../src/lib/stores/entries');
const { recentEntries } = await import('../src/lib/stores/recentEntries');
const { fromIsoDate, weekKey } = await import('../src/lib/time');
const { recentJobs, weekMinutesSaved } = await import('../src/views/timer/timerLogic');

/** What the backend holds: date → [job, minutes]. */
let saved: Record<string, [string, number]>;

function monthData(year: number, m: number): MonthData {
  const key = `${year}-${String(m).padStart(2, '0')}`;
  const entries = Object.entries(saved)
    .filter(([date]) => date.startsWith(key))
    .map(([date, [job, minutes]]) => ({
      id: date, date, job_shift: job, time_in: '09:00', minutes, week_key: weekKey(fromIsoDate(date)!),
    }) as EntryRow);
  return { year, month: m, label: key, pay_rate: 0, entries, weeks: [], total_minutes: 0, earnings: 0, holidays: {} };
}
const ok = (year: number, m: number) => ({ ok: true, status: 'ok', data: monthData(year, m) });
const flush = () => vi.advanceTimersByTimeAsync(0);
const week = () => weekMinutesSaved(get(recentEntries), new Date());

let stop: () => void;
function start(now: Date) {
  vi.setSystemTime(now);
  refreshToday();
  stop = recentEntries.subscribe(() => {});
  return flush();
}

beforeEach(() => {
  vi.useFakeTimers();
  saved = {
    '2026-12-21': ['Office', 480],
    '2026-12-28': ['Sales', 480],
    '2026-12-31': ['Stock', 300],
    '2027-01-01': ['Sales', 120],
  };
  month.set(null);
  listMonth.mockReset().mockImplementation(async (year: number, m: number) => ok(year, m));
});
afterEach(() => {
  stop();
  vi.useRealTimers();
});

describe('recentEntries', () => {
  it('sums week 53 over the new year', async () => {
    await start(new Date(2027, 0, 1, 18));
    expect(listMonth.mock.calls).toEqual([[2026, 12], [2027, 1]]);
    expect(week()).toBe(480 + 300 + 120);
  });

  it("brings last month's jobs on the 1st", async () => {
    delete saved['2027-01-01'];
    await start(new Date(2027, 0, 1, 7));
    expect(recentJobs(get(recentEntries))).toEqual(['Stock', 'Sales', 'Office']);
  });

  it('takes the loaded month and reads only the other one', async () => {
    month.set(monthData(2027, 1));
    await start(new Date(2027, 0, 1, 18));
    expect(listMonth.mock.calls).toEqual([[2026, 12]]);
    expect(week()).toBe(900);
  });

  it('stays on this week while Shifts shows August', async () => {
    await start(new Date(2027, 0, 1, 18));
    viewMonth.set({ year: 2026, month: 8 });
    await refreshMonth();
    await flush();
    expect(get(month)?.month).toBe(8);
    expect(week()).toBe(900);
  });

  it('follows a saved shift', async () => {
    await start(new Date(2027, 0, 1, 18));
    saved['2027-01-02'] = ['Till', 60];
    viewMonth.set({ year: 2027, month: 1 });
    await refreshMonth(); // as after every save, delete and undo
    await flush();
    expect(week()).toBe(960);
    // an import or a restored backup: not from the month still on screen
    saved['2027-01-02'] = ['Till', 30];
    listMonth.mockClear();
    emitEvent('data:changed', { reason: 'restore_backup' });
    await flush();
    expect(week()).toBe(930);
  });

  it('keeps the old numbers when a read fails', async () => {
    await start(new Date(2027, 0, 1, 18));
    for (const fail of [
      async () => ({ ok: false, status: 'error', error: { code: 'internal', message: 'x' } }),
      async () => Promise.reject(new Error('gone')),
    ]) {
      listMonth.mockImplementation(fail);
      month.set(monthData(2026, 8));
      await flush();
      expect(week()).toBe(900);
    }
  });

  it('is null until the first answer', async () => {
    listMonth.mockImplementation(async () => ({ ok: false, status: 'error', error: { code: 'internal', message: 'x' } }));
    vi.resetModules();
    const fresh = await import('../src/lib/stores/recentEntries');
    stop = fresh.recentEntries.subscribe(() => {});
    await flush();
    expect(get(fresh.recentEntries)).toBeNull();
  });

  it('moves on at midnight and drops an answer from before it', async () => {
    const late: (() => void)[] = [];
    listMonth.mockImplementation(
      (year: number, m: number) => new Promise((resolve) => late.push(() => resolve(ok(year, m)))),
    );
    await start(new Date(2026, 10, 30, 23, 59, 50));
    expect(listMonth.mock.calls).toEqual([[2026, 10], [2026, 11]]);
    listMonth.mockImplementation(async (year: number, m: number) => ok(year, m));
    await vi.advanceTimersByTimeAsync(30_000);
    expect(listMonth.mock.calls.slice(2)).toEqual([[2026, 11], [2026, 12]]);
    const now = get(recentEntries);
    expect(now?.map((e) => e.date)).toContain('2026-12-21');
    late.forEach((answer) => answer());
    await flush();
    expect(get(recentEntries)).toBe(now);
  });
});
