import { api } from '../api/bridge';
import type { RoundedSave, WorkEntry } from '../api/types';
import { minutesText } from '../breaks';
import { reportError } from './confirm';
import { refreshMonth, showEntry } from './entries';
import { toast, type ToastTone } from './toasts';

/** The rounding changed only the break: the shift's times were whole already. */
function breakOnly(rounded: RoundedSave, saved: WorkEntry | null | undefined): boolean {
  return !!saved && saved.time_in === rounded.before.time_in && saved.time_out === rounded.before.time_out;
}

const exactBreak = (rounded: RoundedSave) => minutesText(rounded.before.break_minutes ?? 0);

/** "Rounded from 09:07–16:41", "Break rounded from 33 min" when only the
 *  break changed, or "" when the save wasn't rounded. */
export function roundedNote(rounded: RoundedSave | undefined, saved?: WorkEntry | null): string {
  if (!rounded) return '';
  if (breakOnly(rounded, saved)) return `Break rounded from ${exactBreak(rounded)}`;
  return `Rounded from ${rounded.before.time_in}–${rounded.before.time_out}`;
}

/** A shift stopped while it was paused ends when the pause began; say so. */
export function endedNote(head: string, endedAtPause: boolean | undefined): string {
  return endedAtPause ? `${head.replace(/\.$/, '')}. Ended when you paused` : head;
}

/** The saved-shift toast: `head`, then `after` (an overlap warning) as its
 *  own sentence. When Settings → Round shift times changed the shift it says
 *  from what, before `after`, and its Keep exact (or Ctrl+Z) puts that back.
 *  `saved` is the entry as it was saved. */
export function savedShiftToast(
  head: string,
  rounded: RoundedSave | undefined,
  saved: WorkEntry | null | undefined,
  tone: ToastTone,
  ms: number,
  after = '',
): void {
  const parts = [head.replace(/\.$/, ''), roundedNote(rounded, saved), after].filter(Boolean);
  const message = parts.length > 1 ? parts.join('. ') : head;
  if (!rounded) {
    toast(message, { tone, ms });
    return;
  }
  toast(message, {
    tone,
    ms: Math.max(ms, 10000),
    label: 'Keep exact',
    action: () => keepExact(rounded, saved),
  });
}

/** Undo the rounding of a just-saved timer shift, only while the shift is
 *  still exactly as that save left it. */
export async function keepExact(rounded: RoundedSave, saved?: WorkEntry | null): Promise<void> {
  const r = await api.revert_entry(rounded.before, rounded.token);
  const onlyBreak = breakOnly(rounded, saved);
  const exact = onlyBreak
    ? `${exactBreak(rounded)} break`
    : `times ${rounded.before.time_in}–${rounded.before.time_out}`;
  if (r.ok && r.status === 'saved') {
    await showEntry(r.entry ?? rounded.before);
    toast(`Kept the exact ${exact}.`, { tone: 'success', ms: 4000 });
    return;
  }
  if (r.status === 'error' && r.error.code === 'stale') {
    const left = onlyBreak ? 'break was left as it is' : 'times were left as they are';
    toast(`That shift was changed again since, so its ${left}.`, { tone: 'warning', ms: 6000 });
    return;
  }
  if (r.status === 'error' && r.error.code === 'not_found') {
    await refreshMonth({ commit: false });
    toast('That shift no longer exists.', { tone: 'warning', ms: 6000 });
    return;
  }
  await reportError(r, `Could not keep the exact ${onlyBreak ? 'break' : 'times'}`);
}
