import { get, readable, writable } from 'svelte/store';
import { emitFx } from '../../fx/fire/fxBus';
import { api, runFlow } from '../../lib/api';
import type { ConfirmList, EntryRow, HHMM, StartMode, StopResult, StopSource, TimerResult } from '../../lib/api/types';
import { t } from '../../lib/i18n';
import { alert, reportError } from '../../lib/stores/confirm';
import { showEntry } from '../../lib/stores/entries';
import { lulz } from '../../lib/stores/motion';
import { clockChangeNote, endedNote, savedShiftToast } from '../../lib/stores/keepExact';
import { focusTopModal } from '../../lib/stores/modals';
import { offerRecovery } from '../../lib/stores/recovery';
import { isPaused, refreshTimer, setTimer, timer } from '../../lib/stores/timer';
import { pausedMs } from '../../lib/pauses';
import { toast } from '../../lib/stores/toasts';
import { hhmm } from '../../lib/time';
import { savedToastText } from './timerLogic';

// Module-level so F5 keeps working while TimerView is unmounted (stats route).

/** Job picked in the idle combobox; follows the default job while idle. */
export const jobDraft = writable('');
/** A start/stop call is in flight. */
export const busy = writable(false);
/** Bumped after every saved shift (fire burst / ring flourish). */
export const burst = writable(0);
/** start_iso of the shift whose "Still working?" banner was dismissed. */
export const stillWorkingDismissed = writable<string | null>(null);
/** The entry the last saved shift wrote, set just before burst is bumped. */
export const savedEntry = writable<EntryRow | null>(null);
/** Wall-clock ms, ticking on each second boundary (idle start dial). */
export const wallClock = readable(Date.now(), (set) => {
  let next: ReturnType<typeof setTimeout>;
  const tick = () => {
    set(Date.now());
    next = setTimeout(tick, 1000 - (Date.now() % 1000) + 5);
  };
  tick();
  return () => clearTimeout(next);
});

let lastDefault: string | null = null;
timer.subscribe((state) => {
  if (state.default_job_shift === lastDefault) return;
  lastDefault = state.default_job_shift;
  if (!state.running) jobDraft.set(state.default_job_shift);
});

async function guarded<T>(fn: () => Promise<T>): Promise<T | undefined> {
  if (get(busy)) return undefined;
  busy.set(true);
  try {
    return await fn();
  } finally {
    busy.set(false);
  }
}

/** §6.2 — START NOW / ⏰ default / picked time. */
export function startShift(
  mode: StartMode,
  time?: HHMM | null,
  job?: string | null,
  preset?: ConfirmList,
): Promise<TimerResult | undefined> {
  return guarded(async () => {
    const jobShift = (job ?? get(jobDraft)).trim() || null;
    const r = await runFlow((c) => api.timer_start(mode, mode === 'at' ? time ?? null : null, jobShift, c), preset);
    if (r.timer) setTimer(r.timer);
    if (r.status === 'ok' && r.timer.running) emitFx({ kind: 'ignite' });
    if (r.status === 'invalid') {
      await alert(r.field === 'job_shift' ? t('Invalid shift name') : t('Invalid start time'), r.message, 'error');
    } else if (r.status === 'error') {
      if (r.error.code === 'recovery_pending') await offerRecovery();
      else if (r.error.code === 'already_running') {
        if (!r.timer) await refreshTimer();
      } else {
        if (!r.timer) await refreshTimer();
        await reportError(r, t('Could not start the shift'));
      }
    }
    return r;
  });
}

/** §6.1 — STOP button ('button') or F5 ('shortcut'). A failed save leaves the
 *  shift running (Python restarts it); the timer payload says so. */
export function stopShift(source: Exclude<StopSource, 'close'>): Promise<StopResult | undefined> {
  return guarded(async () => afterStop(await runFlow((c) => api.timer_stop(source, c))));
}

/** STOP's right-click menu: save the running shift as ending at a past HH:MM (§6.3a). */
export function stopShiftAt(end: HHMM): Promise<StopResult | undefined> {
  return guarded(async () => {
    const r = await runFlow((c) => api.timer_stop_at(end, c));
    if (r.status === 'invalid') {
      if (r.timer) setTimer(r.timer);
      await alert(t('Invalid end time'), r.message, 'error');
      return r;
    }
    return afterStop(r);
  });
}

/** Shared tail of STOP and STOP at: fx, toast, show the saved entry. */
async function afterStop(r: StopResult): Promise<StopResult> {
  const was = get(timer);
  if (r.timer) setTimer(r.timer);
  else await refreshTimer();
  if (r.status === 'saved') {
    savedEntry.set(r.entry ?? null);
    burst.update((n) => n + 1);
    // what the ring showed: the shift's own pauses off, an automatic break not
    const gross = r.entry?.gross_minutes ?? null;
    const from = was.start_epoch_ms;
    const paused = gross == null || from == null ? 0 : pausedMs(was.pauses, from, from + gross * 60_000) / 60_000;
    emitFx({ kind: 'blast', minutes: gross == null ? null : gross - paused });
    if (r.entry) {
      const { minutes: mins, break_minutes: brk } = r.entry;
      const rate = r.entry.rate ?? r.timer?.pay_rate ?? 0;
      const paused = r.ended_at_pause;
      const clock = clockChangeNote(r.clock_change);
      if (r.overlap_warning) {
        savedShiftToast(endedNote(savedToastText(mins, 0, false, brk), paused), r.rounded, r.entry, 'warning', 12000, [clock, r.overlap_warning].filter(Boolean).join(' '));
      } else {
        savedShiftToast(endedNote(savedToastText(mins, rate, get(lulz), brk, r.entry.supplement), paused), r.rounded, r.entry, 'success', clock ? 10000 : paused ? 6000 : 4000, clock);
      }
      await showEntry(r.entry);
    }
  } else if (r.status === 'discarded') {
    emitFx({ kind: 'fizzle' });
    toast(r.message ?? t('Shift discarded'), { tone: 'warning', ms: 5000 });
  } else if (r.status === 'error') {
    if (r.error.code === 'stale' || r.error.code === 'not_running') {
      await refreshTimer();
      toast(r.error.message || t('The shift changed in the meantime.'), { tone: 'warning', ms: 5000 });
    } else {
      await reportError(r, t('Could not save shift'));
    }
  }
  return r;
}

/** Pause the clock (lunch), or start it again. */
export function pauseShift(): Promise<TimerResult | undefined> {
  return setPaused(true);
}
export function resumeShift(): Promise<TimerResult | undefined> {
  return setPaused(false);
}

function setPaused(on: boolean): Promise<TimerResult | undefined> {
  return guarded(async () => {
    const r = await (on ? api.timer_pause() : api.timer_resume());
    if (r.timer) setTimer(r.timer);
    if (r.status === 'error') {
      if (!r.timer) await refreshTimer();
      if (r.error.code === 'not_running') toast(r.error.message, { tone: 'warning', ms: 5000 });
      else await reportError(r, on ? t('Could not pause the timer') : t('Could not resume the timer'));
    }
    return r;
  });
}

/** The timer pane is on screen (not on Stats, nor folded away in a narrow window). */
function timerShown(): boolean {
  const pane = document.getElementById('pane-timer');
  return !!pane && !pane.classList.contains('hidden');
}

/** F6: nothing to do while no shift is running. It works on every page, so
 *  it says what it did where the timer isn't there to show it. */
export async function togglePause(): Promise<void> {
  if (!get(timer).running) return;
  const on = !get(isPaused);
  const r = await setPaused(on);
  if (r?.status === 'ok' && !timerShown()) toast(on ? t('Timer paused') : t('Timer running again'), { tone: 'info', ms: 4000 });
}

/** The tray's Stop needs an answer (timer:stop-requested): the same as the
 *  STOP button. An open dialog comes first; with a stop already under way
 *  that dialog is its question. */
export async function requestStop(): Promise<void> {
  const open = focusTopModal();
  if (get(busy)) return;
  if (open) {
    toast(t('Finish this first, then stop the shift.'), { tone: 'info', ms: 5000 });
    return;
  }
  if (!get(timer).running) await refreshTimer();
  if (get(timer).running) await stopShift('button');
}

/** Fix the running shift's start (HH:MM) and/or job (§6.3a). A refused start
 *  is for the caller to show, next to its field. */
export function adjustShift(time: HHMM | null, job: string | null): Promise<TimerResult | undefined> {
  return guarded(async () => {
    const startIso = get(timer).start_iso;
    if (!startIso) return undefined;
    const r = await runFlow((c) => api.timer_adjust(startIso, time, job, c));
    if (r.timer) setTimer(r.timer);
    if (r.status === 'invalid') {
      if (r.field !== 'time') await alert(t('Invalid shift name'), r.message, 'error');
    } else if (r.status === 'error') {
      if (r.error.code === 'stale' || r.error.code === 'not_running') {
        await refreshTimer();
        toast(r.error.message || t('The shift changed in the meantime.'), { tone: 'warning', ms: 5000 });
      } else {
        await reportError(r, t('Could not change the shift'));
      }
    }
    return r;
  });
}

/** Start dial: `at` is an exact past start (epoch ms) or null for now. Only
 *  HH:MM goes to Python, which asks "now or yesterday?" when that HH:MM is
 *  just ahead of the clock, and "that far back?" when it's hours ago — the
 *  dial already knows it meant the past one. */
export function startDialShift(at: number | null): Promise<TimerResult | undefined> {
  if (at == null) return startShift('now');
  return startShift('at', hhmm(new Date(at)), null, [
    { kind: 'start_ahead', choice: 'earlier' },
    { kind: 'start_backdate', choice: 'earlier' },
  ]);
}

/** F5: stop (with confirm) when running, else start now with the picked job. */
export function toggleTimer(): Promise<unknown> {
  return get(timer).running ? stopShift('shortcut') : startShift('now');
}
