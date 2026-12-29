import { get } from 'svelte/store';
import type { CommandName } from './api/types';
import { t } from './i18n';
import { hasCommand } from './shortcuts';
import { SHORTCUT_LABELS } from './shortcutList';
import { route } from './stores/app';
import { month } from './stores/entries';
import { timer } from './stores/timer';
import { undoAvailable } from './stores/toasts';

// ── The command palette (Ctrl+K) ────────────────────────────────
// Commands from the shortcut registry that make sense without a selected
// shift. A command is offered only on its routes, while something has
// registered a handler for it, and while its `when` holds.

type Route = 'main' | 'stats' | 'settings';

export interface PaletteItem {
  cmd: CommandName;
  label: string;
  /** Extra words the filter matches (not shown). The Finnish ones keep the
   *  English, so either language finds a command. */
  keywords?: string;
  /** Routes it is offered on (default: all). */
  routes?: Route[];
  when?: () => boolean;
}

const MAIN: Route[] = ['main'];
const MAIN_STATS: Route[] = ['main', 'stats'];

export const PALETTE_ITEMS: PaletteItem[] = [
  { cmd: 'timer.toggle', label: t('Start or stop the timer'), keywords: t('clock shift##search'), routes: MAIN_STATS },
  { cmd: 'timer.pause', label: t('Pause or resume the timer'), keywords: t('break lunch##search'), routes: MAIN_STATS, when: () => get(timer).running },
  { cmd: 'entry.add', label: t('Add a shift'), keywords: t('new entry hours##search'), routes: MAIN },
  { cmd: 'absence.add', label: t('Add time off'), keywords: t('holiday vacation sick leave flex day absence##search'), routes: MAIN },
  // the filter box only shows when the month has shifts
  { cmd: 'entry.filter', label: t('Filter the month'), keywords: t('search find##search'), routes: MAIN, when: () => (get(month)?.entries.length ?? 0) > 0 },
  { cmd: 'undo', label: t('Undo'), keywords: t('revert##search'), routes: MAIN_STATS, when: () => get(undoAvailable) },
  { cmd: 'export', label: t('Export to Excel'), keywords: t('xlsx spreadsheet save##search'), routes: MAIN },
  { cmd: 'import.menu', label: t('Import shifts'), keywords: t('excel image open##search'), routes: MAIN },
  { cmd: 'month.prev', label: t('Previous month'), keywords: t('back##search'), routes: MAIN },
  { cmd: 'month.next', label: t('Next month'), keywords: t('forward##search'), routes: MAIN },
  { cmd: 'month.current', label: t('Go to the current month'), keywords: t('today this##search'), routes: MAIN },
  { cmd: 'view.timer', label: t('Show the Timer'), keywords: t('view##search'), routes: MAIN_STATS },
  { cmd: 'view.shifts', label: t('Show Shifts'), keywords: t('view list##search'), routes: MAIN_STATS },
  { cmd: 'view.stats', label: t('Show Stats'), keywords: t('view charts statistics##search'), routes: MAIN_STATS },
  { cmd: 'stats.back', label: t('Leave Stats'), keywords: t('close back##search'), routes: ['stats'] },
  { cmd: 'settings.open', label: t('Open Settings'), keywords: t('preferences options##search'), routes: MAIN_STATS },
  { cmd: 'settings.save', label: t('Save Settings'), routes: ['settings'] },
  { cmd: 'settings.back', label: t('Leave Settings'), keywords: t('close back##search'), routes: ['settings'] },
  { cmd: 'zoom.in', label: t('Zoom in'), keywords: t('bigger larger text size##search') },
  { cmd: 'zoom.out', label: t('Zoom out'), keywords: t('smaller text size##search') },
  { cmd: 'zoom.reset', label: t('Reset zoom to 100 %'), keywords: t('actual size##search') },
  { cmd: 'help.shortcuts', label: t('Show keyboard shortcuts'), keywords: t('keys help cheat sheet##search') },
];

/** The items that can run right now, in list order. */
export function availableItems(items: PaletteItem[] = PALETTE_ITEMS, r: Route = get(route)): PaletteItem[] {
  return items.filter((it) => (it.routes ?? ['main', 'stats', 'settings']).includes(r) && hasCommand(it.cmd) && (it.when?.() ?? true));
}

/** The shortcut shown beside an item. */
export function itemKeys(it: PaletteItem): string | undefined {
  return SHORTCUT_LABELS[it.cmd];
}

const isWordStart = (s: string, i: number) => i === 0 || /[\s\-/]/.test(s[i - 1]);

/** How well `query` matches `text`, or null for no match. Higher is better:
 *  a whole-word or prefix hit beats a substring, which beats the letters in
 *  order ("ex xl" finds "Export to Excel"). Case-insensitive. */
export function fuzzyScore(query: string, text: string): number | null {
  const q = query.trim().toLowerCase().replace(/\s+/g, ' ');
  if (!q) return 0;
  const s = text.toLowerCase();
  const at = s.indexOf(q);
  if (at >= 0) return 1000 - at + (isWordStart(s, at) ? 500 : 0);
  // every word of the query, in order, as a run of letters in order
  let score = 0;
  let from = 0;
  for (const word of q.split(' ')) {
    let prev = -2;
    for (const ch of word) {
      const j = s.indexOf(ch, from);
      if (j < 0) return null;
      score += (j === prev + 1 ? 6 : 0) + (isWordStart(s, j) ? 4 : 0) - Math.min(j - from, 10) * 0.1;
      prev = j;
      from = j + 1;
    }
  }
  return score;
}

/** The items matching `query`, best first (ties keep list order). */
export function filterItems(items: PaletteItem[], query: string): PaletteItem[] {
  if (!query.trim()) return items;
  const scored: { it: PaletteItem; s: number; i: number }[] = [];
  items.forEach((it, i) => {
    const label = fuzzyScore(query, it.label);
    const words = it.keywords ? fuzzyScore(query, `${it.label} ${it.keywords}`) : null;
    // a hit in the label counts more than one that needs the keywords
    const s = label !== null ? label + 100 : words;
    if (s !== null) scored.push({ it, s, i });
  });
  return scored.sort((a, b) => b.s - a.s || a.i - b.i).map((x) => x.it);
}
