import { cleanup, render } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Recovery, TimerState } from '../src/lib/api/types';

vi.hoisted(() => {
  // jsdom has neither
  const mq = { matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} };
  window.matchMedia ??= (() => mq) as unknown as typeof window.matchMedia;
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
  Element.prototype.animate ??= function () {
    return { cancel() {}, finish() {}, onfinish: null, currentTime: 0, effect: null } as unknown as Animation;
  };
});
vi.mock('../src/lib/api/bridge', () => ({ api: {}, ready: Promise.resolve(), isMock: () => true }));

const { setTimer, IDLE_TIMER } = await import('../src/lib/stores/timer');
const { default: CloseModal } = await import('../src/views/modals/CloseModal.svelte');
const { default: RecoverShiftModal } = await import('../src/views/modals/RecoverShiftModal.svelte');

const at = (h: number, m: number) => new Date(2026, 9, 29, h, m).getTime();

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(at(12, 0));
});
afterEach(() => {
  cleanup();
  setTimer(IDLE_TIMER);
  vi.useRealTimers();
});

describe('the recovery sheet of a paused shift', () => {
  const recovery: Recovery = {
    start_iso: '2026-10-29T08:00:00',
    start_epoch_ms: at(8, 0),
    job_shift: 'Support',
    elapsed_minutes: 210,
    over_limit: false,
    suggested_end: '11:30',
    pauses: [[at(10, 0), at(10, 20)], [at(11, 30), null]],
  };

  it('says when it was paused and what break the chosen end leaves', () => {
    render(RecoverShiftModal, { recovery, onresolved: () => {} });
    const text = document.body.textContent!;
    expect(text).toContain('Paused since 11:30');
    expect(text).toContain('3h 10m after a 20 min break');
  });

  it('says nothing about pauses when there were none', () => {
    render(RecoverShiftModal, { recovery: { ...recovery, pauses: [] }, onresolved: () => {} });
    expect(document.body.textContent).not.toMatch(/Paused|break/);
  });
});

describe('closing the window', () => {
  const running: TimerState = { ...IDLE_TIMER, running: true, start_iso: '2026-10-29T08:00:00', start_epoch_ms: at(8, 0) };
  const request = { kind: 'close_running', title: 'Close', message: 'A shift is running.', options: ['stop_close', 'close', 'cancel'].map((id) => ({ id, label: id })), cancel: 'cancel' } as never;

  it('says a paused shift is saved as ending at its pause', () => {
    setTimer({ ...running, pauses: [[at(11, 30), null]] });
    render(CloseModal, { request, onchoose: () => {} });
    expect(document.body.textContent).toContain('ending when you paused');
    cleanup();
    setTimer(running);
    render(CloseModal, { request, onchoose: () => {} });
    expect(document.body.textContent).toContain('ending now');
  });
});
