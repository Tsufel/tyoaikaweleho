// Settings → Job shifts: rename, hide and reorder the list. Every change is
// saved at once; Python answers with the whole list, which is what is shown.
import { get, writable } from 'svelte/store';
import { api, runFlow } from '../../lib/api';
import type { JobShift } from '../../lib/api/types';
import { t } from '../../lib/i18n';
import { sameShift } from '../../lib/jobShifts';
import { reportError } from '../../lib/stores/confirm';
import { settings, shifts } from '../../lib/stores/settings';
import { refreshTimer, timer } from '../../lib/stores/timer';
import { toast } from '../../lib/stores/toasts';
import { jobDraft } from '../timer/timerActions';

/** Visible names in order, then the hidden ones; null until first read. */
export const shiftRows = writable<JobShift[] | null>(null);
export const shiftsError = writable<string | null>(null);

/** Told after a rename (its new name), a hide (null) or its Undo. */
export type ShiftChanged = (name: string, now: string | null) => void;

const listeners = new Set<ShiftChanged>();

/** For the Settings page that is open: an Undo may come after the one that
 *  hid the name has closed. Returns the unsubscribe. */
export function onShiftChanged(fn: ShiftChanged): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

const changed: ShiftChanged = (name, now) => listeners.forEach((fn) => fn(name, now));

const visibleNames = () => (get(shiftRows) ?? []).filter((s) => !s.hidden).map((s) => s.name);

/** Bumped by every change, so a read that began before it is dropped. */
let seq = 0;

function take(r: { all: JobShift[]; shifts: string[] }) {
  seq++;
  shiftRows.set(r.all);
  shifts.set(r.shifts);
  shiftsError.set(null);
}

/** Changes run one after another, in the order they were made. */
let last: Promise<unknown> = Promise.resolve();
function inTurn<T>(fn: () => Promise<T>): Promise<T> {
  const p = last.then(fn);
  last = p.catch(() => {});
  return p;
}

/** Running or waiting changes to which names there are. */
let naming = 0;
function renaming<T>(fn: () => Promise<T>): Promise<T> {
  naming++;
  return inTurn(fn).finally(() => naming--);
}

/** Resolves once a rename, hide or Undo that is running has its answer, so
 *  the list on screen has the names a new order needs. */
export async function namesSettled(): Promise<void> {
  while (naming) await last;
}

export async function loadShifts(): Promise<void> {
  const at = seq;
  const r = await api.get_job_shifts();
  if (at !== seq) return;
  if (r.ok) take(r);
  else shiftsError.set(r.status === 'error' ? r.error.message : (r.message ?? ''));
}

/** The default and the running shift follow the list; read them again. */
async function follow(name: string, now: string | null): Promise<void> {
  const r = await api.get_settings();
  if (r.ok) settings.set({ ...get(settings), default_job_shift: r.settings.default_job_shift });
  const picked = get(jobDraft);
  await refreshTimer();
  // the job picked for the next shift, when it wasn't the default
  if (!get(timer).running && get(jobDraft) === picked && sameShift(picked, name)) {
    jobDraft.set(now ?? get(settings).default_job_shift);
  }
}

export type RenameResult = { done: true; name: string } | { done: false; error?: string };

/** Asks about past entries when there are any. `error` goes under the field. */
export function renameShift(name: string, to: string): Promise<RenameResult> {
  return renaming(async () => {
    const next = to.trim().replace(/\s+/g, ' ');
    const r = await runFlow((c) => api.rename_job_shift(name, next, c));
    if (r.status === 'cancelled') return { done: false };
    if (r.status === 'invalid') return { done: false, error: r.message };
    if (!r.ok) {
      await reportError(r, t('Could not rename the shift'));
      await loadShifts();
      return { done: false };
    }
    take(r);
    const now = r.all.find((s) => sameShift(s.name, next))?.name ?? next;
    await follow(name, now);
    changed(name, now);
    return { done: true, name: now };
  });
}

/** Hides a name; one that nothing uses is dropped from the list instead. */
export function hideShift({ name }: JobShift): Promise<boolean> {
  return renaming(async () => {
    const order = visibleNames();
    const wasDefault = sameShift(get(settings).default_job_shift, name);
    const r = await api.set_job_shift_hidden(name, true);
    if (!r.ok) {
      await reportError(r, t('Could not hide the shift'));
      await loadShifts();
      return false;
    }
    take(r);
    await follow(name, null);
    changed(name, null);
    const now = get(settings).default_job_shift;
    const kept = r.all.some((s) => s.hidden && sameShift(s.name, name));
    const said = [t(kept ? "Hid '{name}'." : "Removed '{name}'.", { name })];
    if (wasDefault && now && !sameShift(now, name)) said.push(t("The default is now '{name}'.", { name: now }));
    toast(said.join(' '), { action: () => bringBack(name, order, wasDefault ? now : null) });
    return true;
  });
}

/** Undo of a hide: the name is back, in its old place when nothing else moved.
 *  *instead* is what became the default when this one was: it's the default
 *  again unless another was chosen since. */
function bringBack(name: string, order: string[], instead: string | null): Promise<void> {
  return renaming(async () => {
    const hidden = get(shiftRows)?.some((s) => s.hidden && sameShift(s.name, name));
    const back = hidden ? await api.set_job_shift_hidden(name, false) : await api.add_job_shift(name);
    if (!back.ok) {
      await reportError(back, t('Could not undo'));
      return;
    }
    if (instead !== null && sameShift(get(settings).default_job_shift, instead)) {
      const def = await api.set_default_job_shift(name);
      if (!def.ok) await reportError(def, t('Could not undo'));
    }
    const same = back.shifts.length === order.length && order.every((n) => back.shifts.includes(n));
    const r = same ? await api.reorder_job_shifts(order) : await api.get_job_shifts();
    if (r.ok) take(r);
    else await loadShifts();
    await follow(name, name);
    changed(name, name);
  });
}

export function unhideShift(name: string): Promise<boolean> {
  return renaming(async () => {
    const r = await api.set_job_shift_hidden(name, false);
    if (r.ok) take(r);
    else {
      await reportError(r, t('Could not show the shift'));
      await loadShifts();
    }
    return r.ok;
  });
}

let wanted: string[] = [];

/** Shown at once. Only the newest order of a quick run of moves is saved. */
export function reorderShifts(names: string[]): Promise<void> {
  const all = get(shiftRows) ?? [];
  seq++;
  shiftRows.set([...names.flatMap((n) => all.find((s) => !s.hidden && s.name === n) ?? []), ...all.filter((s) => s.hidden)]);
  wanted = names;
  return inTurn(async () => {
    if (wanted !== names) return;
    // dropped while a hide or its Undo ran: the order needs the names as they are now
    const now = visibleNames();
    const order = [...names.filter((n) => now.includes(n)), ...now.filter((n) => !names.includes(n))];
    const r = await api.reorder_job_shifts(order);
    if (wanted !== names) return;
    if (r.ok) {
      take(r);
      return;
    }
    await reportError(r, t('Could not save the order'));
    await loadShifts();
  });
}
