import { get } from 'svelte/store';
import { refreshToday } from './stores/app';
import { month, refreshMonth, setViewMonth, viewMonth } from './stores/entries';
import { isModalOpen } from './stores/modals';

/** At most one refresh per this many ms of focus / visibility changes. */
export const FOCUS_REFRESH_MS = 5000;
/** How often an open window looks for a new month. */
export const NEW_MONTH_CHECK_MS = 30_000;

/** True while the user types somewhere (an inline time edit, a filter box):
 *  a reload then could redraw the row under the caret. */
export function isTyping(el: Element | null | undefined): boolean {
  if (!el) return false;
  const tag = el.tagName;
  if (tag === 'TEXTAREA' || tag === 'SELECT') return true;
  if (tag === 'INPUT') {
    const type = ((el as HTMLInputElement).type || 'text').toLowerCase();
    return !['button', 'checkbox', 'radio', 'range', 'submit', 'reset', 'color', 'file'].includes(type);
  }
  return (el as HTMLElement).isContentEditable === true;
}

export interface FocusRefreshOpts {
  refresh: () => unknown;
  /** True when a refresh now would disturb the user (a modal, typing). */
  busy: () => boolean;
  now?: () => number;
  intervalMs?: number;
}

/** A trigger that runs `refresh` unless busy or run less than `intervalMs`
 *  ago. A skipped (busy) call doesn't count toward the interval. Returns
 *  whether it ran. */
export function createFocusRefresher(opts: FocusRefreshOpts): () => boolean {
  const now = opts.now ?? Date.now;
  const interval = opts.intervalMs ?? FOCUS_REFRESH_MS;
  let last = -Infinity;
  return () => {
    const t = now();
    if (t - last < interval || opts.busy()) return false;
    last = t;
    void opts.refresh();
    return true;
  };
}

const monthNow = () => {
  const [year, m] = refreshToday().split('-').map(Number);
  return { year, month: m };
};
type Month = ReturnType<typeof monthNow>;
const sameMonth = (a: Month, b: Month) => a.year === b.year && a.month === b.month;

/** Moves the shown month on when a new one begins, if it was the current one
 *  (the user may have gone to another). `busy` puts it off to a later call.
 *  Returns whether it moved, which also loads the month. */
export function createMonthFollower(busy: () => boolean): () => boolean {
  let current = monthNow();
  return () => {
    const now = monthNow();
    if (sameMonth(now, current) || busy()) return false;
    const was = current;
    current = now;
    if (!sameMonth(get(viewMonth), was)) return false;
    void setViewMonth(now.year, now.month).then((moved) => {
      // an inline edit that can't be saved yet
      if (!moved) current = was;
    });
    return true;
  };
}

/** Re-read the shown month when the window comes back (focus, or the page
 *  turning visible), so edits another process made to data.json show up, and
 *  go on to the new month when one has begun, also while the window is open.
 *  Nothing happens before the first month loaded, while a modal is open or
 *  while the user types. Returns the remover. */
export function startFocusRefresh(win: Window = window, doc: Document = document): () => void {
  const busy = () => get(month) === null || isModalOpen() || isTyping(doc.activeElement);
  const follow = createMonthFollower(busy);
  const trigger = createFocusRefresher({ refresh: () => follow() || refreshMonth(), busy });
  const timer = setInterval(follow, NEW_MONTH_CHECK_MS);
  const onFocus = () => void trigger();
  const onVisible = () => {
    if (doc.visibilityState === 'visible') trigger();
  };
  win.addEventListener('focus', onFocus);
  doc.addEventListener('visibilitychange', onVisible);
  return () => {
    clearInterval(timer);
    win.removeEventListener('focus', onFocus);
    doc.removeEventListener('visibilitychange', onVisible);
  };
}
