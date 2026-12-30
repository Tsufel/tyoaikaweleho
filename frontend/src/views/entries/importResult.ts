import { get } from 'svelte/store';
import { api } from '../../lib/api';
import type { ImportUndo } from '../../lib/api/types';
import { t } from '../../lib/i18n';
import { alert, choose, reportError, type DialogIcon } from '../../lib/stores/confirm';
import { refreshMonth, setViewMonth, viewMonth } from '../../lib/stores/entries';
import { toast } from '../../lib/stores/toasts';
import { monthLabel } from '../../lib/time';

/** "Import complete" of both imports (Excel and photo). When shifts were
 *  added it also offers to undo them and, when none are in the month on
 *  screen, to go to the latest month that got some. */
export async function showImportResult(r: ImportUndo, summary: string, icon: DialogIcon): Promise<void> {
  if (!r.undo) {
    await alert(t('Import complete'), summary, icon);
    return;
  }
  const shown = get(viewMonth);
  const months = (r.months ?? []).map((m) => m.split('-').map(Number));
  const goTo = months.some(([y, m]) => y === shown.year && m === shown.month) ? undefined : months.at(-1);
  const choice = await choose({
    title: t('Import complete'),
    message: summary,
    icon,
    options: [
      { id: 'ok', label: t('OK'), variant: 'primary' },
      ...(goTo ? [{ id: 'go', label: t('Go to {month}', { month: monthLabel(goTo[0], goTo[1]) }), variant: 'neutral' as const }] : []),
      { id: 'undo', label: t('Undo import'), variant: 'neutral' },
    ],
    default: 'ok',
    cancel: 'ok',
  });
  if (choice === 'go' && goTo) await setViewMonth(goTo[0], goTo[1]);
  if (choice === 'undo') await undoImport(r.undo);
}

async function undoImport(token: string): Promise<void> {
  const r = await api.undo_import(token);
  // also after 'stale': the month on screen may be behind
  await refreshMonth();
  if (r.ok) toast(r.message ?? '', { tone: 'success' });
  else await reportError(r, t('Could not undo'));
}
