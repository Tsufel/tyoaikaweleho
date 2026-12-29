import { derived, get, readable, writable, type Readable } from 'svelte/store';
import { api } from '../api/bridge';
import { onEvent } from '../api/events';
import type { TimerState } from '../api/types';
import { openPause, pausedMs } from '../pauses';
import { supplementSince } from '../supplements';
import { pageVisible } from './app';
import { settings } from './settings';

export { openPause, pausedMs };

export const IDLE_TIMER: TimerState = {
  running: false,
  start_iso: null,
  start_epoch_ms: null,
  job_shift: '',
  default_job_shift: '',
  default_start_time: '09:30',
  pay_rate: 20,
  recovery_pending: false,
  pauses: [],
  day_off: null,
};

const state = writable<TimerState>(IDLE_TIMER);

/** Python's timer state. The JS clock only ticks from start_epoch_ms;
 *  Python is authoritative on stop. */
export const timer: Readable<TimerState> = { subscribe: state.subscribe };

export function setTimer(t: TimerState | undefined | null): void {
  if (t) state.set(t);
}

export async function refreshTimer(): Promise<void> {
  const r = await api.get_timer();
  if (r.ok) setTimer(r.timer);
}

export const pausedSince: Readable<number | null> = derived(state, openPause);
export const isPaused: Readable<boolean> = derived(pausedSince, (since) => since !== null);

/** Worked time so far in ms: the time on the clock without the pauses. */
function workedMs(t: TimerState): number {
  if (!t.running || t.start_epoch_ms == null) return 0;
  const now = Date.now();
  return Math.max(0, now - t.start_epoch_ms - pausedMs(t.pauses, t.start_epoch_ms, now));
}

/** Whole seconds worked since the start, pauses left out; ticks 1 Hz on the
 *  second boundary while running and visible (stopped when hidden, recomputed
 *  on return). It stands still while the shift is paused. */
export const elapsedSeconds: Readable<number> = readable(0, (set) => {
  let handle: ReturnType<typeof setTimeout> | null = null;
  let t = get(state);
  let visible = true;
  const stop = () => {
    if (handle !== null) clearTimeout(handle);
    handle = null;
  };
  const tick = () => {
    stop();
    const worked = workedMs(t);
    set(Math.floor(worked / 1000));
    if (!t.running || !visible || t.start_epoch_ms == null || openPause(t) !== null) return;
    handle = setTimeout(tick, 1000 - (worked % 1000) + 5);
  };
  const u1 = state.subscribe((v) => {
    t = v;
    tick();
  });
  const u2 = pageVisible.subscribe((v) => {
    visible = v;
    tick();
  });
  return () => {
    stop();
    u1();
    u2();
  };
});

const supplements = derived(settings, ($s) => $s.supplements);

/** What the supplements add to the running shift so far (€). The pauses are
 *  shared out evenly over it, like the break of a saved shift. */
export const liveSupplement: Readable<number> = derived([state, elapsedSeconds, supplements], ([$t, $s, $rules]) =>
  $t.running && $t.start_epoch_ms != null
    ? supplementSince($rules, $t.pay_rate, $t.start_epoch_ms, openPause($t) ?? Date.now(), $s)
    : 0,
);

/** Live earnings of the running shift (€), for the worked time. */
export const liveEarnings: Readable<number> = derived([state, elapsedSeconds, liveSupplement], ([$t, $s, $extra]) =>
  $t.running ? ($s / 3600) * $t.pay_rate + $extra : 0,
);

onEvent('timer:changed', (t) => setTimer(t));
