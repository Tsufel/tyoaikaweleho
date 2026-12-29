import { api } from '../api/bridge';
import type { RoundedSave, WorkEntry } from '../api/types';
import { minutesText } from '../breaks';
import { t } from '../i18n';
import { reportError } from './confirm';
import { refreshMonth, showEntry } from './entries';
import { toast, type ToastTone } from './toasts';

/** The rounding changed only the break: the shift's times were whole already. */
function breakOnly(rounded: RoundedSave, saved: WorkEntry | null | undefined): boolean {
  return !!saved && saved.time_in === rounded.before.time_in && saved.time_out === rounded.before.time_out;
}

const exactBreak = (rounded: RoundedSave) => minutesText(rounded.before.break_minutes ?? 0);
const exactTimes = (rounded: RoundedSave) => `${rounded.before.time_in}–${rounded.before.time_out}`;

/** "Rounded from 09:07–16:41", "Break rounded from 33 min" when only the
 *  break changed, or "" when the save wasn't rounded. */
export function roundedNote(rounded: RoundedSave | undefined, saved?: WorkEntry | null): string {
  if (!rounded) return '';
  if (breakOnly(rounded, saved)) return t('Break rounded from {break}', { break: exactBreak(rounded) });
  return t('Rounded from {times}', { times: exactTimes(rounded) });
}

/** A shift stopped while it was paused ends when the pause began; say so. */
export function endedNote(head: string, endedAtPause: boolean | undefined): string {
  return endedAtPause ? t('{head}. Ended when you paused', { head: head.replace(/\.$/, '') }) : head;
}

/** A shift is saved by the clock, so one over the night the clocks change
 *  isn't as long as the timer showed; say why. */
export function clockChangeNote(minutes: number | undefined): string {
  if (!minutes) return '';
  const time = minutesText(Math.abs(minutes));
  return minutes < 0
    ? t('The clocks went back during this shift, so by clock time it is {time} shorter than it took.', { time })
    : t('The clocks went forward during this shift, so by clock time it is {time} longer than it took.', { time });
}

/** The saved-shift toast: `head`, then `after` (a clock change, an overlap
 *  warning) as its own sentence. When Settings → Round shift times changed the shift it says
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
    label: t('Keep exact'),
    action: () => keepExact(rounded, saved),
  });
}

/** Undo the rounding of a just-saved timer shift, only while the shift is
 *  still exactly as that save left it. */
export async function keepExact(rounded: RoundedSave, saved?: WorkEntry | null): Promise<void> {
  const r = await api.revert_entry(rounded.before, rounded.token);
  const onlyBreak = breakOnly(rounded, saved);
  if (r.ok && r.status === 'saved') {
    await showEntry(r.entry ?? rounded.before);
    const kept = onlyBreak
      ? t('Kept the exact {break} break.', { break: exactBreak(rounded) })
      : t('Kept the exact times {times}.', { times: exactTimes(rounded) });
    toast(kept, { tone: 'success', ms: 4000 });
    return;
  }
  if (r.status === 'error' && r.error.code === 'stale') {
    const left = onlyBreak
      ? t('That shift was changed again since, so its break was left as it is.')
      : t('That shift was changed again since, so its times were left as they are.');
    toast(left, { tone: 'warning', ms: 6000 });
    return;
  }
  if (r.status === 'error' && r.error.code === 'not_found') {
    await refreshMonth({ commit: false });
    toast(t('That shift no longer exists.'), { tone: 'warning', ms: 6000 });
    return;
  }
  await reportError(r, onlyBreak ? t('Could not keep the exact break') : t('Could not keep the exact times'));
}
