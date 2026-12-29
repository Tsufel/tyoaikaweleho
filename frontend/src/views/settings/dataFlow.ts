// Settings → Your data: the data folder, backups, Back up now and restore,
// and the error log.
// Python decides what is a backup and checks the copy before anything is
// replaced; this module only shows the list and drives the confirm flow.
import { get, writable } from 'svelte/store';
import { api, runFlow } from '../../lib/api';
import type { BackupInfo, BackupKind, ErrorLogInfo } from '../../lib/api/types';
import { t, tn } from '../../lib/i18n';
import { switchLanguage } from '../../lib/i18n/switchLanguage';
import { navigate } from '../../lib/stores/app';
import { alert, internalErrors, reportError } from '../../lib/stores/confirm';
import { applySettings, settings } from '../../lib/stores/settings';
import { setTimer } from '../../lib/stores/timer';
import { toast } from '../../lib/stores/toasts';
import { fromIsoDate, strftime } from '../../lib/time';

export const backups = writable<BackupInfo[]>([]);
/** null until the first listing comes back (or when it failed). */
export const backupsDir = writable<string | null>(null);
export const backupsError = writable<string | null>(null);
/** What the card is doing; its buttons are disabled meanwhile. */
export const dataBusy = writable<null | 'list' | 'backup' | 'restore' | 'open' | 'log'>(null);

export const KIND_LABELS: Record<BackupKind, string> = {
  bak: t('Last save'),
  daily: t('Daily'),
  manual: t('Manual'),
  'pre-import': t('Before import'),
  'pre-restore': t('Before restore'),
  'pre-update': t('Before update'),
};

/** 'Tue 23 Sep 2026, 10:00' from a local-naive ISO datetime. */
export function formatSavedAt(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : strftime(d, '%a %d %b %Y, %H:%M');
}

/** One line under the card title: how many copies there are and how fresh
 *  the newest automatic or manual one is. */
export function backupStatus(list: BackupInfo[]): string {
  if (!list.length) return t('No backups yet. One is made automatically the first time you save each day.');
  const snaps = list.filter((b) => b.kind === 'daily' || b.kind === 'manual');
  const count = tn(list.length, '1 backup', '{n} backups');
  if (!snaps.length) return t('{count}. No daily snapshot yet.', { count });
  return t('{count} · last snapshot {date}', { count, date: formatSavedAt(snaps[0].saved_at) });
}

/** '42 shifts · up to Tue 23 Sep 2026' or why it can't be restored. */
export function backupDetail(b: BackupInfo): string {
  if (!b.ok || b.entries === null) return t("Can't be read, so it can't be restored.");
  const shifts = tn(b.entries, '1 shift', '{n} shifts');
  const last = b.last_entry_date ? fromIsoDate(b.last_entry_date) : null;
  return last ? t('{shifts} · up to {date}', { shifts, date: strftime(last, '%a %d %b %Y') }) : shifts;
}

export async function loadBackups(): Promise<void> {
  dataBusy.update((b) => b ?? 'list');
  try {
    const r = await api.list_backups();
    if (r.ok) {
      backups.set(r.backups);
      backupsDir.set(r.backups_dir);
      backupsError.set(null);
    } else {
      backupsError.set(r.message ?? (r.status === 'error' ? r.error.message : t('Could not list the backups.')));
    }
  } finally {
    dataBusy.update((b) => (b === 'list' ? null : b));
  }
}

export async function openDataFolder(): Promise<void> {
  const r = await api.open_data_folder();
  if (!r.ok) await reportError(r, t('Could not open the data folder'));
}

// ── error log: save a copy to send to whoever helps with the app ──

/** null until the first look (or when it failed). */
export const errorLog = writable<ErrorLogInfo | null>(null);

function sizeLabel(bytes: number): string {
  if (bytes < 1024) return t('{n} bytes', { n: bytes });
  return t('{n} KB', { n: Math.max(1, Math.round(bytes / 1024)) });
}

/** '2 errors logged · last Sun 08 Nov 2026, 14:32 · 3 KB' */
export function errorLogStatus(info: ErrorLogInfo | null): string {
  if (!info) return '';
  if (!info.exists || info.entries === 0) return t('No errors logged.');
  const parts = [tn(info.entries, '1 error logged', '{n} errors logged')];
  if (info.last_at) parts.push(t('last {date}', { date: formatSavedAt(info.last_at) }));
  parts.push(sizeLabel(info.size));
  return parts.join(' · ');
}

export async function loadErrorLog(): Promise<void> {
  try {
    const r = await api.get_error_log_info();
    errorLog.set(r.ok ? { exists: r.exists, size: r.size, entries: r.entries, last_at: r.last_at } : null);
  } catch {
    errorLog.set(null);
  }
}

/** Load the log info now and again after every internal error, so the line
 *  stays right while Settings is open. Returns the unsubscribe. */
export function watchErrorLog(): () => void {
  return internalErrors.subscribe(() => void loadErrorLog());
}

async function revealErrorLogCopy(): Promise<void> {
  const r = await api.reveal_error_log(true);
  if (!r.ok) await reportError(r, t('Could not open the folder'));
}

export async function revealErrorLog(): Promise<void> {
  const r = await api.reveal_error_log(false);
  if (!r.ok) await reportError(r, t('Could not open the folder'));
}

/** Save dialog, then a toast with the path and Show in folder (the copy, so
 *  it can be dragged into an e-mail). Returns the saved path. */
export async function saveErrorLog(): Promise<string | null> {
  dataBusy.set('log');
  try {
    const r = await api.save_error_log();
    if (r.status === 'cancelled') return null;
    if (!r.ok) {
      await reportError(r, t('Could not save the error log'));
      return null;
    }
    errorLog.set({ exists: r.exists, size: r.size, entries: r.entries, last_at: r.last_at });
    toast(t('Error log saved to:\n{path}', { path: r.path }), {
      tone: 'success',
      ms: 10000,
      action: revealErrorLogCopy,
      label: t('Show in folder'),
      undo: false,
    });
    return r.path;
  } finally {
    dataBusy.set(null);
  }
}

export async function backupNow(): Promise<string | null> {
  dataBusy.set('backup');
  try {
    const r = await api.backup_now();
    if (!r.ok) {
      await reportError(r, t('Could not back up'));
      return null;
    }
    backups.set(r.backups);
    if (!r.backup) {
      await alert(t('Nothing to back up'), r.message ?? t('No shifts have been saved yet.'), 'info');
      return null;
    }
    toast(r.message ?? t('Backed up.'), { tone: 'success', ms: 4000 });
    return r.backup;
  } finally {
    dataBusy.set(null);
  }
}

/** Ask, then swap the backup in (Python copies the current data aside
 *  first). On success the stores take the restored settings and the app
 *  goes back to the main view, since the settings form on screen is stale.
 *  The month view reloads itself on the data:changed event. */
export async function restoreBackup(name: string): Promise<boolean> {
  dataBusy.set('restore');
  try {
    const r = await runFlow((c) => api.restore_backup(name, c));
    if (r.status === 'cancelled' || r.status === 'needs_confirm') return false;
    if (!r.ok) {
      await reportError(r, t('Could not restore the backup'));
      if (r.status === 'invalid' || (r.status === 'error' && r.error.code === 'stale')) void loadBackups();
      return false;
    }
    applySettings(r.settings, r.shifts);
    setTimer(r.timer);
    backups.set(r.backups);
    await navigate('main');
    const said = r.message ?? t('Backup restored.');
    // the backup may hold the other language: the new page says it then
    if (switchLanguage(get(settings).ui_prefs.language, { say: said })) return true;
    toast(said, { tone: 'success', ms: 8000 });
    return true;
  } finally {
    dataBusy.set(null);
  }
}
