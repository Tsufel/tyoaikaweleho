import type { Pause, TimerState } from './api/types';

// The shift's pauses, without the store: the dev mock reads them too, and
// importing the timer store would start a second bridge.

/** Paused time between `startMs` and `atMs`; a pause that's still on runs to
 *  `atMs` (timer.paused_seconds). Clipped here, so a start moved into or past
 *  a pause needs no change to the list. */
export function pausedMs(pauses: readonly Pause[] | undefined, startMs: number, atMs: number): number {
  let sum = 0;
  for (const [from, to] of pauses ?? []) {
    sum += Math.max(0, Math.min(to ?? atMs, atMs) - Math.max(from, startMs));
  }
  return sum;
}

/** When the pause that's on now began, epoch ms; null while the clock runs. */
export function openPause(t: Pick<TimerState, 'running' | 'pauses'>): number | null {
  const last = t.running ? t.pauses?.at(-1) : undefined;
  return last && last[1] === null ? last[0] : null;
}
