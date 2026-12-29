import { get, writable } from 'svelte/store';
import { api } from '../api/bridge';
import type { DataRecovery, Recovery, RecoveryResult } from '../api/types';
import { minutesText } from '../breaks';
import { t } from '../i18n';
import { reportError } from './confirm';
import { showEntry, refreshMonth, setViewMonth } from './entries';
import { clockChangeNote, savedShiftToast } from './keepExact';
import { setTimer } from './timer';
import { toast } from './toasts';

/** Unsaved shift from a crash / "Close anyway" (§4.5, §6.3). App.svelte shows
 *  RecoverShiftModal while this is non-null (after intro + changelog); it is
 *  cleared only when the result says recovery is gone (saved/resumed/discarded). */
export const pendingRecovery = writable<Recovery | null>(null);

/** Re-offer recovery, e.g. after timer_start returned error/recovery_pending.
 *  Without an argument the pending session is re-read through get_recovery(),
 *  which (unlike bootstrap) writes nothing. */
export async function offerRecovery(rec?: Recovery | null): Promise<void> {
  if (rec) return pendingRecovery.set(rec);
  const r = await api.get_recovery();
  if (r.ok) {
    pendingRecovery.set(r.recovery);
    setTimer(r.timer);
    notifyDataRecovery(r.data_recovery);
  }
}

/** The sticky note shown after a backup stood in for data.json. */
export function dataRecoveryText(dr: DataRecovery): string {
  const file = dr.source.split(/[\\/]/).pop() ?? '';
  return dr.reason === 'missing'
    ? t('Your hours file was missing and has been restored from a backup ({file}). Check your latest shifts.', { file })
    : t('Your hours file was damaged and has been restored from a backup ({file}). Check your latest shifts.', { file });
}

/** Tell the user a damaged or missing data.json was replaced by a backup (sticky toast). */
export function notifyDataRecovery(dr: DataRecovery | null | undefined): void {
  if (!dr) return;
  toast(dataRecoveryText(dr), { tone: 'warning', ms: 0 });
}

/** Apply a recovery_resolve result: keeps the modal up on failure. */
export async function applyRecoveryResult(r: RecoveryResult): Promise<void> {
  if (r.timer) setTimer(r.timer);
  if (r.recovery !== undefined) pendingRecovery.set(r.recovery);
  else if (r.ok) pendingRecovery.set(null);

  if (!r.ok) {
    if (r.status === 'error') await reportError(r, t('Could not save the shift'));
    return;
  }
  if (get(pendingRecovery)) return;
  const brk = r.entry?.break_minutes ?? 0;
  const head = brk ? t('Shift saved with a {break} break', { break: minutesText(brk) }) : t('Shift saved');
  const clock = clockChangeNote(r.clock_change);
  if (r.status === 'saved' && r.overlap_warning) {
    savedShiftToast(head, r.rounded, r.entry, 'warning', 12000, [clock, r.overlap_warning].filter(Boolean).join(' '));
  } else if (r.status === 'saved' && (r.rounded || brk || clock)) {
    savedShiftToast(head, r.rounded, r.entry, 'success', clock ? 10000 : 4000, clock);
  }
  if (r.status === 'saved' && r.entry) await showEntry(r.entry);
  else if (r.timer?.running && r.timer.start_iso) {
    const [y, m] = r.timer.start_iso.split('-').map(Number);
    if (!(await setViewMonth(y, m))) await refreshMonth();
  } else await refreshMonth();
}
