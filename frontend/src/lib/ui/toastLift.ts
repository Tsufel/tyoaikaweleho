import type { Action } from 'svelte/action';
import { layoutRect } from '../zoom';

/** Between the bar and the lowest toast, on top of the toasts' own margin. */
const GAP = 8;
/** The toasts' distance from the window's edge (Toasts.svelte). */
const MARGIN = 20;

let owner: HTMLElement | null = null;

/** Keeps the toasts above a bar at the bottom of the window: --toast-lift on
 *  <html> is the bar's height while it is on the page (Toasts.svelte). */
export const toastLift: Action<HTMLElement> = (bar) => {
  const root = document.documentElement;
  const measure = () => root.style.setProperty('--toast-lift', `${Math.ceil(layoutRect(bar.getBoundingClientRect()).height) + GAP}px`);
  owner = bar;
  measure();
  const ro = new ResizeObserver(measure);
  ro.observe(bar);
  return {
    destroy() {
      ro.disconnect();
      // the next page's bar may be there before this one has left
      if (owner !== bar) return;
      owner = null;
      root.style.removeProperty('--toast-lift');
    },
  };
};

/** Keeps the toasts off the buttons of the open modal: calls `set` with the
 *  distance from the bottom of the window, in layout px, and again when the
 *  modal or the stack changes size. Under the panel where they fit, else just
 *  above its footer. null without a Modal.svelte panel. */
export function placeOverModal(stack: HTMLElement, set: (bottom: number | null) => void): () => void {
  let root: Element | undefined;
  const ro = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(place);
  function place() {
    // the last one is on top; one that closes stays for its animation
    const top = [...document.querySelectorAll('.modal-root')].at(-1);
    const center = top?.querySelector<HTMLElement>('.center');
    const panel = center?.querySelector<HTMLElement>('.panel');
    if (top !== root) {
      root = top;
      ro?.disconnect();
      for (const el of [stack, center, panel]) if (el) ro?.observe(el);
    }
    if (!center || !panel) return set(null);
    const under = (center.offsetHeight - panel.offsetHeight) / 2;
    const foot = panel.querySelector<HTMLElement>(':scope > .foot')?.offsetHeight ?? 0;
    set(under >= stack.offsetHeight + MARGIN + GAP ? MARGIN : under + foot + GAP);
  }
  place();
  return () => ro?.disconnect();
}
