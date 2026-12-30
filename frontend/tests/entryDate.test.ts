// @vitest-environment jsdom
// The date in the shift form, in both languages.
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import type { EntryDraft, EntryRow } from '../src/lib/api/types';

const fakeApi = vi.hoisted(() => ({ save_entry: vi.fn() }));
vi.mock('../src/lib/api/bridge', () => ({ api: fakeApi, ready: Promise.resolve(), isMock: () => true }));

const ENTRY: EntryRow = {
  id: 'e1', date: '2026-12-08', job_shift: 'Bar', time_in: '09:00', time_out: '17:00', note: '',
  minutes: 480, gross_minutes: 480, break_minutes: 0, break_auto: false, rate: 20, supplement: 0,
  overnight: false, display_date: '', time_out_display: '17:00', week_key: '2026-W50',
};

let close: () => Promise<void>;

/** The form in a page of its own language: that is fixed when the page loads. */
async function open(lang: 'en' | 'fi', o: { entry?: EntryRow; template?: EntryDraft; date?: string } = {}) {
  window.history.replaceState(null, '', lang === 'fi' ? '/?lang=fi' : '/');
  vi.resetModules();
  const { flushSync, mount, unmount } = await import('svelte');
  const { viewMonth } = await import('../src/lib/stores/entries');
  const { dialogs } = await import('../src/lib/stores/confirm');
  const { get } = await import('svelte/store');
  const { default: EntryModal } = await import('../src/views/entries/EntryModal.svelte');
  viewMonth.set({ year: 2026, month: 12 });
  const host = document.body.appendChild(document.createElement('div'));
  const onclose = vi.fn();
  const props = { entry: o.entry ?? null, defaultDate: o.date ?? '2026-12-30', template: o.template ?? null, onclose };
  const app = mount(EntryModal, { target: host, props });
  flushSync();
  close = async () => {
    await unmount(app);
    host.remove();
  };
  const input = document.getElementById('em-date') as HTMLInputElement;
  const settle = async () => {
    await new Promise((r) => setTimeout(r, 0));
    flushSync();
  };
  return {
    input,
    onclose,
    settle,
    questions: () => get(dialogs).length,
    line: () => document.getElementById('em-date-hint')?.textContent?.trim(),
    spoken: () => document.querySelector('#entry-form .sr-only[role=status]')!.textContent,
    press: async (el: Element) => {
      (el as HTMLElement).click();
      flushSync();
      await settle();
    },
    button: (name: string) => [...document.querySelectorAll('button')].find((b) => b.textContent?.trim() === name)!,
    type: (v: string) => {
      input.value = v;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      flushSync();
    },
    blur: () => {
      input.dispatchEvent(new Event('change', { bubbles: true }));
      flushSync();
    },
    save: async () => {
      document.getElementById('entry-form')!.dispatchEvent(new Event('submit', { cancelable: true }));
      await settle();
      return fakeApi.save_entry.mock.calls.at(-1)?.[0] as EntryDraft | undefined;
    },
  };
}

beforeEach(() => {
  const mq = { matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} };
  window.matchMedia ??= (() => mq) as unknown as typeof window.matchMedia;
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
  // jsdom has no Web Animations; the modal's transitions call it
  Element.prototype.animate ??= function () {
    return { cancel() {}, finish() {}, pause() {}, play() {}, currentTime: 0, onfinish: null, finished: Promise.resolve() } as unknown as Animation;
  };
  vi.useFakeTimers({ toFake: ['Date'], now: new Date(2026, 11, 30, 12) });
  fakeApi.save_entry.mockReset();
  fakeApi.save_entry.mockResolvedValue({ ok: true, status: 'saved', entry: ENTRY });
});
afterEach(async () => {
  await close();
  vi.useRealTimers();
});

// The first load compiles the form, which takes seconds on a busy machine
beforeAll(async () => {
  await import('../src/views/entries/EntryModal.svelte');
}, 60_000);

describe.each([
  { lang: 'en' as const, shown: '2026-12-30', picked: '2026-12-15', old: '2026-12-08', day: 'Wednesday 30 December 2026', cancel: 'Cancel' },
  { lang: 'fi' as const, shown: '30.12.2026', picked: '15.12.2026', old: '8.12.2026', day: 'keskiviikko 30.12.2026', cancel: 'Peruuta' },
])('the date field in $lang', ({ lang, shown, picked, old, day, cancel }) => {
  it('starts in the way the language writes dates and saves ISO', async () => {
    const f = await open(lang);
    expect(f.input.value).toBe(shown);
    expect(f.line()).toBe(day);
    expect(f.input.getAttribute('aria-describedby')).toContain('em-date-hint');
    expect((await f.save())?.date).toBe('2026-12-30');
  });

  it('gets the same from the calendar', async () => {
    const f = await open(lang);
    await f.press(document.querySelector('.cal')!);
    const cell = [...document.querySelectorAll('[role=gridcell], [role=gridcell] button, .day')].find((c) => c.textContent?.trim() === '15')!;
    await f.press(cell);
    expect(f.input.value).toBe(picked);
    expect(f.spoken()).toBe(f.line());
    expect((await f.save())?.date).toBe('2026-12-15');
  });

  it('asks nothing when an edit is closed untouched', async () => {
    const f = await open(lang, { entry: ENTRY });
    expect(f.input.value).toBe(old);
    await f.press(f.button(cancel));
    expect(f.questions()).toBe(0);
    expect(f.onclose).toHaveBeenCalledWith(null);
  });

  it('writes nothing when an edit is saved untouched', async () => {
    const f = await open(lang, { entry: ENTRY });
    expect(await f.save()).toBeUndefined();
    expect(f.onclose).toHaveBeenCalledWith({ entry: ENTRY, undo: null });
  });

  it('follows in a duplicate', async () => {
    const f = await open(lang, { template: { date: '2026-12-08', job_shift: 'Bar', time_in: '09:00', time_out: '17:00' } });
    expect(f.input.value).toBe(old);
  });
});

describe('a typed date', () => {
  it('stays as typed, and is said only once it is done', async () => {
    const f = await open('fi');
    f.type('8.12.');
    expect(f.input.value).toBe('8.12.');
    expect(f.line()).toBe('tiistai 8.12.2026');
    expect(f.spoken()).toBe('');
    f.blur();
    expect(f.input.value).toBe('8.12.');
    expect(f.spoken()).toBe('tiistai 8.12.2026');
  });

  it('is last December on New Year’s Day, and says so', async () => {
    vi.setSystemTime(new Date(2027, 0, 1, 9));
    const f = await open('fi', { date: '2027-01-01' });
    f.type('31.12.');
    expect(f.line()).toBe('torstai 31.12.2026');
    expect((await f.save())?.date).toBe('2026-12-31');
  });

  it('gives its line to the error when it cannot be read', async () => {
    fakeApi.save_entry.mockResolvedValue({ ok: false, status: 'invalid', field: 'date', message: 'Bad date' });
    const f = await open('en');
    f.type('31.2.');
    expect(f.line()).toBe('');
    expect((await f.save())?.date).toBe('31.2.');
    expect(f.line()).toBeUndefined();
    expect(document.getElementById('em-date-note')?.textContent).toBe('Bad date');
  });
});
