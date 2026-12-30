import { cleanup, render } from '@testing-library/svelte';
import { tick } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { pushModal } from '../src/lib/stores/modals';
import Toasts from '../src/lib/ui/Toasts.svelte';
import { placeOverModal, toastLift } from '../src/lib/ui/toastLift';
import { applyZoom } from '../src/lib/zoom';

const lift = () => document.documentElement.style.getPropertyValue('--toast-lift');

describe('the room left for the Shifts footer', () => {
  let resized: () => void;
  const stopped = vi.fn();
  const bar = (height: number) => {
    const el = document.createElement('footer');
    let h = height;
    el.getBoundingClientRect = () => ({ left: 0, top: 0, right: 0, bottom: h, width: 0, height: h }) as DOMRect;
    return { el, grow: (to: number) => (h = to) };
  };
  const use = (el: HTMLElement) => toastLift(el) as { destroy(): void };

  beforeEach(() => {
    stopped.mockClear();
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(cb: () => void) {
          resized = cb;
        }
        observe() {}
        disconnect = stopped;
      },
    );
  });
  afterEach(() => {
    applyZoom(100);
    vi.unstubAllGlobals();
  });

  it('is its height and a gap, follows it, and goes with it', () => {
    const { el, grow } = bar(60);
    const action = use(el);
    expect(lift()).toBe('68px');
    grow(104);
    resized();
    expect(lift()).toBe('112px');
    action.destroy();
    expect(lift()).toBe('');
    expect(stopped).toHaveBeenCalledOnce();
  });

  it('is in layout px under the zoom', () => {
    applyZoom(150);
    const action = use(bar(90).el);
    expect(lift()).toBe('68px');
    action.destroy();
  });

  it('stays when the next footer came before this one left', () => {
    const first = use(bar(60).el);
    const second = use(bar(80).el);
    first.destroy();
    expect(lift()).toBe('88px');
    second.destroy();
    expect(lift()).toBe('');
  });
});

describe('where the stack is', () => {
  afterEach(cleanup);
  const classes = () => [...document.querySelector('.toasts')!.classList].filter((c) => c === 'at-top' || c === 'over-modal');

  it('is at the bottom unless only the Timer shows', async () => {
    const { rerender } = render(Toasts);
    expect(classes()).toEqual([]);
    await rerender({ atTop: true });
    expect(classes()).toEqual(['at-top']);
  });

  it('is over a modal whatever is behind it', async () => {
    const modal = pushModal(() => {});
    render(Toasts, { atTop: true });
    expect(classes()).toEqual(['over-modal']);
    modal.release();
    await tick();
    expect(classes()).toEqual(['at-top']);
  });
});

describe('the distance over an open modal', () => {
  afterEach(() => (document.body.innerHTML = ''));
  const sized = (cls: string, height: number, ...children: HTMLElement[]) => {
    const el = document.createElement('div');
    el.className = cls;
    Object.defineProperty(el, 'offsetHeight', { value: height });
    el.append(...children);
    return el;
  };
  const modal = (panel: number, foot: number) =>
    document.body.append(sized('modal-root', 0, sized('center', 760, sized('panel', panel, sized('body', 9), sized('foot', foot)))));
  const bottom = (stack: number) => {
    const set = vi.fn();
    placeOverModal(sized('stack', stack), set)();
    return set.mock.calls.at(-1)![0];
  };

  it('is under a panel with room below it', () => {
    modal(400, 60);
    expect(bottom(50)).toBe(20);
  });

  it('is above the footer of a tall one, the last opened', () => {
    modal(400, 60);
    modal(712, 60);
    expect(bottom(50)).toBe(24 + 60 + 8);
  });

  it('is unknown without a panel', () => {
    expect(bottom(50)).toBeNull();
  });
});
