import { derived, get, writable } from 'svelte/store';
import { t } from '../i18n';

export type ToastTone = 'info' | 'success' | 'warning' | 'error';

export interface Toast {
  id: number;
  message: string;
  tone: ToastTone;
  /** Action button (Undo / Retry); Ctrl+Z runs the newest one. */
  action?: () => void | Promise<void>;
  label?: string;
  /** Ctrl+Z may run the action (false for plain links such as "View"). */
  undo: boolean;
  ms: number;
  /** How many identical toasts this one stands for (shown as ×N above 1). */
  count: number;
}

export interface ToastOptions {
  action?: () => void | Promise<void>;
  label?: string;
  /** Visible time; default 8000 (the v1.3 undo window). 0 = until dismissed. */
  ms?: number;
  tone?: ToastTone;
  /** Default true: the action is an undo/retry Ctrl+Z can run. */
  undo?: boolean;
}

const MAX_TOASTS = 4;
let nextId = 1;
const list = writable<Toast[]>([]);

export const toasts = { subscribe: list.subscribe };

/** Drop toasts until `max` remain. Sticky toasts (ms 0, e.g. the data
 *  recovery notice) go last, and the newest toast always stays. */
export function trimToasts(all: Toast[], max = MAX_TOASTS): Toast[] {
  const out = [...all];
  while (out.length > max) {
    const older = out.slice(0, -1);
    let i = older.findIndex((x) => x.ms > 0);
    if (i < 0) i = 0;
    out.splice(i, 1);
  }
  return out;
}

export function toast(message: string, opts: ToastOptions = {}): number {
  const tone = opts.tone ?? 'info';
  // An identical plain toast is already showing: count it instead of stacking.
  if (!opts.action) {
    const same = get(list).find((x) => !x.action && x.message === message && x.tone === tone);
    if (same) {
      const ms = same.ms === 0 ? 0 : opts.ms ?? 8000;
      list.update((all) => all.map((x) => (x.id === same.id ? { ...x, ms, count: x.count + 1 } : x)));
      return same.id;
    }
  }
  const item: Toast = {
    id: nextId++,
    message,
    tone,
    action: opts.action,
    label: opts.action ? opts.label ?? t('Undo') : undefined,
    undo: opts.undo ?? true,
    ms: opts.ms ?? 8000,
    count: 1,
  };
  list.update((all) => trimToasts([...all, item]));
  return item.id;
}

export function dismiss(id: number): void {
  list.update((all) => all.filter((x) => x.id !== id));
}

export function clearToasts(): void {
  list.set([]);
}

/** True while a toast with an action (Undo/Retry) is on screen. */
export const undoAvailable = derived(list, (all) => all.some((x) => x.action && x.undo));

/** Ctrl+Z: run the newest toast action. Returns false when none is visible. */
export function runUndo(): boolean {
  const all = get(list);
  for (let i = all.length - 1; i >= 0; i--) {
    const item = all[i];
    if (item.action && item.undo) {
      dismiss(item.id);
      void item.action();
      return true;
    }
  }
  return false;
}

/** Run a toast's action from its button. */
export function runToastAction(id: number): void {
  const item = get(list).find((x) => x.id === id);
  if (!item?.action) return;
  dismiss(id);
  void item.action();
}
