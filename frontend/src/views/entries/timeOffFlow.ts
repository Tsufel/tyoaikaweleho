// Time off: the list and its changes. Every change is saved at once; Python
// answers with the whole list and emits data:changed for the month on screen.
import { writable } from 'svelte/store';
import { api } from '../../lib/api';
import type { Absence, AbsenceDraft, AbsenceRow } from '../../lib/api/types';
import { absenceText } from '../../lib/absences';
import { t } from '../../lib/i18n';
import { reportError } from '../../lib/stores/confirm';
import { toast } from '../../lib/stores/toasts';

/** Sorted by the first day; null until first read. */
export const absences = writable<AbsenceRow[] | null>(null);
export const absencesError = writable<string | null>(null);

/** Bumped by every change, so a read that began before it is dropped. */
let seq = 0;

function take(r: { absences: AbsenceRow[] }) {
  seq++;
  absences.set(r.absences);
  absencesError.set(null);
}

export async function loadAbsences(): Promise<void> {
  const at = seq;
  const r = await api.list_absences();
  if (at !== seq) return;
  if (r.ok) take(r);
  else absencesError.set(r.status === 'error' ? r.error.message : (r.message ?? ''));
}

export type AbsenceField = 'from' | 'to' | 'kind' | 'note';
const FIELDS: readonly string[] = ['from', 'to', 'kind', 'note'] satisfies AbsenceField[];

export type SaveOutcome =
  | { saved: AbsenceRow }
  /** Goes under the field, or without one in the form's error box. */
  | { saved: null; field?: AbsenceField; message?: string };

/** Add (no `id`) or edit. */
export async function saveAbsence(draft: AbsenceDraft): Promise<SaveOutcome> {
  const r = await api.save_absence(draft);
  if (r.ok) {
    take(r);
    toast(t(draft.id ? 'Saved {absence}.' : 'Added {absence}.', { absence: absenceText(r.absence) }), { tone: 'success', ms: 4000 });
    return { saved: r.absence };
  }
  if (r.status === 'invalid' && FIELDS.includes(r.field)) return { saved: null, field: r.field as AbsenceField, message: r.message };
  if (r.status === 'error' && r.error.code !== 'internal') {
    // deleted meanwhile, say by an import or a restored backup
    if (r.error.code === 'not_found') await loadAbsences();
    return { saved: null, message: r.error.message };
  }
  await reportError(r, t('Could not save'));
  return { saved: null };
}

/** No question first: the toast's Undo puts it back. */
export async function deleteAbsence(row: Absence): Promise<boolean> {
  const r = await api.delete_absence(row.id);
  if (r.ok) {
    take(r);
    const { deleted } = r;
    toast(t('Deleted {absence}.', { absence: absenceText(deleted) }), { action: () => restoreAbsence(deleted), tone: 'info' });
    return true;
  }
  await reportError(r, t('Could not delete'));
  await loadAbsences();
  return false;
}

async function restoreAbsence(row: Absence): Promise<void> {
  const r = await api.restore_absence(row);
  if (r.ok) {
    take(r);
    toast(t('Restored {absence}.', { absence: absenceText(row) }), { tone: 'success', ms: 4000 });
    return;
  }
  await reportError(r, t('Could not restore'));
  if (r.status === 'error' && r.error.code === 'internal') return;
  toast(t('Could not restore {absence}.', { absence: absenceText(row) }), {
    action: () => restoreAbsence(row),
    label: t('Retry'),
    tone: 'error',
  });
}
