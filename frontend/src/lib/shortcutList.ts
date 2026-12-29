import type { CommandName } from './api/types';
import { t } from './i18n';

// ── The shortcut list ───────────────────────────────────────────
// One table for the cheat sheet (? / F1), the Settings page and tooltips.

export interface ShortcutRow {
  /** Key combos, e.g. ['Enter', 'F2']; a row without `cmd` holds a mouse hint instead. */
  keys: string[];
  what: string;
  /** The command these keys run (a row without one is a mouse hint). */
  cmd?: CommandName;
}

export interface ShortcutGroup {
  title: string;
  rows: ShortcutRow[];
}

export const SHORTCUT_GROUPS: ShortcutGroup[] = [
  {
    title: t('Timer'),
    rows: [
      { keys: ['F5'], what: t('Start / stop the timer'), cmd: 'timer.toggle' },
      { keys: ['F6'], what: t('Pause / resume the timer'), cmd: 'timer.pause' },
    ],
  },
  {
    title: t('Shifts'),
    rows: [
      { keys: ['Ctrl+N'], what: t('Add a shift'), cmd: 'entry.add' },
      { keys: ['Enter', 'F2'], what: t('Edit the selected shift'), cmd: 'entry.edit' },
      { keys: ['Delete'], what: t('Delete the selected shift'), cmd: 'entry.delete' },
      { keys: ['Ctrl+D'], what: t('Duplicate the selected shift to the next free day'), cmd: 'entry.duplicate' },
      { keys: ['Ctrl+C'], what: t('Copy the selected shift as text'), cmd: 'entry.copy' },
      { keys: ['Ctrl+F'], what: t('Filter the month'), cmd: 'entry.filter' },
      { keys: ['Ctrl+Z'], what: t('Undo (while the note is shown)'), cmd: 'undo' },
      { keys: [t('Click a time')], what: t('Edit Time In / Time Out in place') },
      { keys: ['Ctrl+E'], what: t('Export to Excel'), cmd: 'export' },
      { keys: ['Ctrl+I'], what: t('Import menu'), cmd: 'import.menu' },
    ],
  },
  {
    title: t('Navigation'),
    rows: [
      { keys: ['PgUp', 'Ctrl+←'], what: t('Previous month'), cmd: 'month.prev' },
      { keys: ['PgDn', 'Ctrl+→'], what: t('Next month'), cmd: 'month.next' },
      { keys: ['Ctrl+Home'], what: t('Go to the current month'), cmd: 'month.current' },
      { keys: ['Ctrl+1'], what: t('Timer'), cmd: 'view.timer' },
      { keys: ['Ctrl+2'], what: t('Shifts'), cmd: 'view.shifts' },
      { keys: ['Ctrl+3'], what: t('Stats'), cmd: 'view.stats' },
      { keys: ['Esc'], what: t('Leave Stats'), cmd: 'stats.back' },
      { keys: ['Ctrl+K'], what: t('Find a command'), cmd: 'palette.open' },
      { keys: ['?', 'F1'], what: t('This list of shortcuts'), cmd: 'help.shortcuts' },
    ],
  },
  {
    title: t('View##noun'),
    rows: [
      { keys: ['Ctrl+=', 'Ctrl++'], what: t('Zoom in'), cmd: 'zoom.in' },
      { keys: ['Ctrl+-'], what: t('Zoom out'), cmd: 'zoom.out' },
      { keys: ['Ctrl+0'], what: t('Reset zoom to 100 %'), cmd: 'zoom.reset' },
    ],
  },
  {
    title: t('Settings'),
    rows: [
      { keys: ['Ctrl+,'], what: t('Open Settings'), cmd: 'settings.open' },
      { keys: ['Ctrl+S'], what: t('Save Settings'), cmd: 'settings.save' },
      { keys: ['Esc'], what: t('Leave Settings'), cmd: 'settings.back' },
    ],
  },
];

/** Labels for tooltips / Kbd: each command's first key. */
export const SHORTCUT_LABELS: Partial<Record<CommandName, string>> = Object.fromEntries(
  SHORTCUT_GROUPS.flatMap((g) => g.rows).flatMap((r) => (r.cmd ? [[r.cmd, r.keys[0]]] : [])),
);
