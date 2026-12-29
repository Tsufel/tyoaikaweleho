import type { Action } from 'svelte/action';
import { noBreak } from '../time';
import { layoutRect, uiScale } from '../zoom';

/** Move the node to <body> (escapes backdrop-filter containing blocks). */
export const portal: Action<HTMLElement, HTMLElement | undefined> = (node, target) => {
  (target ?? document.body).appendChild(node);
  return {
    destroy() {
      node.remove();
    },
  };
};

/** Call `fn` on a pointerdown outside the node (and outside `ignore` elements). */
export const clickOutside: Action<
  HTMLElement,
  { fn: (e: PointerEvent) => void; ignore?: (HTMLElement | null | undefined)[] }
> = (node, params) => {
  let p = params;
  const onDown = (e: PointerEvent) => {
    const t = e.target as Node;
    if (node.contains(t)) return;
    if (p.ignore?.some((el) => el?.contains(t))) return;
    p.fn(e);
  };
  document.addEventListener('pointerdown', onDown, true);
  return {
    update(n) {
      p = n;
    },
    destroy() {
      document.removeEventListener('pointerdown', onDown, true);
    },
  };
};

export interface TooltipParams {
  text: string;
  /** Shortcut shown after the text, e.g. 'Ctrl+N'. */
  kbd?: string;
  placement?: 'top' | 'bottom';
}

let tipEl: HTMLDivElement | null = null;
let tipOwner: HTMLElement | null = null;
let showTimer: ReturnType<typeof setTimeout> | undefined;

function tipNode(): HTMLDivElement {
  if (tipEl) return tipEl;
  tipEl = document.createElement('div');
  tipEl.className = 'ui-tooltip';
  tipEl.setAttribute('role', 'tooltip');
  tipEl.id = 'ui-tooltip';
  document.body.appendChild(tipEl);
  return tipEl;
}

// The tip is placed once, so it hides when the page under it moves.
const hideAny = () => hideTip();
function watchMoves(on: boolean) {
  const f = on ? window.addEventListener : window.removeEventListener;
  f.call(window, 'scroll', hideAny, true);
  f.call(window, 'resize', hideAny);
  f.call(window, 'blur', hideAny);
}

function hideTip(owner?: HTMLElement) {
  clearTimeout(showTimer);
  if (owner && owner !== tipOwner) return;
  if (tipOwner) watchMoves(false);
  tipOwner?.removeAttribute('aria-describedby');
  tipOwner = null;
  if (tipEl) tipEl.dataset.show = 'false';
}

/** `use:tooltip={'Text'}` or `use:tooltip={{text, kbd, placement}}`. */
export const tooltip: Action<HTMLElement, string | TooltipParams | null | undefined> = (node, params) => {
  let p: TooltipParams | null = typeof params === 'string' ? { text: params } : params ?? null;

  const show = (delay: number) => {
    clearTimeout(showTimer);
    if (!p?.text) return;
    showTimer = setTimeout(() => {
      if (!p?.text || !node.isConnected) return;
      const el = tipNode();
      el.textContent = noBreak(p.text);
      if (p.kbd) {
        const k = document.createElement('kbd');
        k.textContent = p.kbd;
        el.appendChild(k);
      }
      el.dataset.show = 'true';
      if (tipOwner && tipOwner !== node) tipOwner.removeAttribute('aria-describedby');
      if (!tipOwner) watchMoves(true);
      tipOwner = node;
      node.setAttribute('aria-describedby', el.id);
      // layout px: the UI zoom scales what we place (lib/zoom.ts)
      const r = layoutRect(node.getBoundingClientRect());
      const t = layoutRect(el.getBoundingClientRect());
      const below = p.placement === 'bottom' || (p.placement !== 'top' && r.top < t.height + 12);
      const left = Math.min(Math.max(8, r.left + r.width / 2 - t.width / 2), window.innerWidth / uiScale() - t.width - 8);
      el.style.left = `${left}px`;
      el.style.top = `${below ? r.bottom + 8 : r.top - t.height - 8}px`;
    }, delay);
  };
  const enter = () => show(450);
  const focus = () => {
    if (node.matches(':focus-visible')) show(150);
  };
  const leave = () => hideTip(node);

  node.addEventListener('pointerenter', enter);
  node.addEventListener('pointerleave', leave);
  node.addEventListener('pointerdown', leave);
  node.addEventListener('focus', focus);
  node.addEventListener('blur', leave);
  node.addEventListener('keydown', leave);
  return {
    update(n) {
      p = typeof n === 'string' ? { text: n } : n ?? null;
      if (tipOwner === node && tipEl && p?.text) tipEl.firstChild!.textContent = noBreak(p.text);
    },
    destroy() {
      hideTip(node);
      node.removeEventListener('pointerenter', enter);
      node.removeEventListener('pointerleave', leave);
      node.removeEventListener('pointerdown', leave);
      node.removeEventListener('focus', focus);
      node.removeEventListener('blur', leave);
      node.removeEventListener('keydown', leave);
    },
  };
};

/** Focusable descendants in tab order. */
export function focusables(root: HTMLElement): HTMLElement[] {
  const sel =
    'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"]), [contenteditable="true"]';
  return [...root.querySelectorAll<HTMLElement>(sel)].filter(
    (el) => !el.hasAttribute('inert') && el.getClientRects().length > 0,
  );
}

/** Give focus back to `previous` once a closing modal is gone. Deferred a
 *  task so the shell's `inert` (cleared by a scheduled effect) is off first;
 *  WebView2 ignores focus() on inert elements. Skipped when something else
 *  already took focus on purpose. */
export function restoreFocusLater(
  previous: HTMLElement | null,
  closing: HTMLElement | null | undefined,
  defer: (fn: () => void) => void = (fn) => setTimeout(fn, 0),
): void {
  if (!previous) return;
  defer(() => {
    if (!previous.isConnected) return;
    const a = document.activeElement;
    const free = !a || a === document.body || !a.isConnected || !!closing?.contains(a);
    if (free) previous.focus({ preventScroll: true });
  });
}
