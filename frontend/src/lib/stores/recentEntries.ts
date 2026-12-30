import { get, readable, type Readable } from 'svelte/store';
import { api } from '../api/bridge';
import { onEvent } from '../api/events';
import type { EntryRow } from '../api/types';
import { addMonths, fromIsoDate } from '../time';
import { todayIso } from './app';
import { month } from './entries';

/** This calendar month's shifts and the month before's, whatever month Shifts
 *  shows: enough for the current week and the jobs worked lately. null until
 *  the first answer; a failed read keeps the last list. */
export const recentEntries: Readable<EntryRow[] | null> = readable<EntryRow[] | null>(null, (set) => {
  let seq = 0;

  /** `reuse`: take a month from the one loaded for Shifts, if it's there. */
  async function load(reuse: boolean): Promise<void> {
    const mySeq = ++seq;
    const now = fromIsoDate(get(todayIso))!;
    const loaded = reuse ? get(month) : null;
    const rows = async (delta: number): Promise<EntryRow[]> => {
      const { year, month: m } = addMonths(now.getFullYear(), now.getMonth() + 1, delta);
      if (loaded && loaded.year === year && loaded.month === m) return loaded.entries;
      const r = await api.list_month(year, m);
      if (!r.ok || !r.data) throw new Error(r.message);
      return r.data.entries;
    };
    try {
      const both = await Promise.all([rows(-1), rows(0)]);
      if (mySeq === seq) set(both.flat());
    } catch {
      // Shifts tells about a failed read; here the last numbers stay
    }
  }

  // each of these answers at once when subscribed to; one load covers them
  let started = false;
  const again = () => {
    if (started) void load(true);
  };
  const stops = [
    todayIso.subscribe(again),
    month.subscribe(again),
    // the loaded month is the old one until refreshMonth has read it again
    onEvent('data:changed', () => void load(false)),
  ];
  started = true;
  void load(true);
  return () => {
    seq++;
    stops.forEach((stop) => stop());
  };
});
