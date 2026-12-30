import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('../src/lib/api/bridge', () => ({ api: {}, ready: Promise.resolve(), isMock: () => true }));

const { availableItems, filterItems, fuzzyScore, itemKeys, PALETTE_ITEMS } = await import('../src/lib/commandPalette');
const { registerCommand } = await import('../src/lib/shortcuts');
const { SHORTCUT_GROUPS } = await import('../src/lib/shortcutList');
const { toast, clearToasts } = await import('../src/lib/stores/toasts');

let offs: (() => void)[] = [];
afterEach(() => {
  offs.forEach((f) => f());
  offs = [];
  clearToasts();
});
const bindAll = () => {
  for (const it of PALETTE_ITEMS) offs.push(registerCommand(it.cmd, () => {}));
};

describe('fuzzyScore', () => {
  it('matches case-insensitively; an empty query matches everything', () => {
    expect(fuzzyScore('', 'Add a shift')).toBe(0);
    expect(fuzzyScore('SHIFT', 'Add a shift')).not.toBeNull();
  });

  it('finds the letters in order, and nothing out of order', () => {
    expect(fuzzyScore('ex xl', 'Export to Excel')).not.toBeNull();
    expect(fuzzyScore('expt', 'Export to Excel')).not.toBeNull();
    expect(fuzzyScore('lecxe', 'Export to Excel')).toBeNull();
    expect(fuzzyScore('zz', 'Zoom in')).toBeNull();
  });

  it('starts a word and stays in it', () => {
    expect(fuzzyScore('opst', 'Open Settings')).toBeNull();
    expect(fuzzyScore('xprt', 'Export to Excel')).toBeNull();
    // only after a first word that starts one, and never a single letter
    expect(fuzzyScore('xl ex', 'Export to Excel')).toBeNull();
    expect(fuzzyScore('ex c', 'Export to Excel')).toBeNull();
    expect(fuzzyScore('excel expo', 'Export to Excel')).toBeNull();
    expect(fuzzyScore('next  MO', 'Next month')).toBe(fuzzyScore('next mo', 'Next month'));
  });

  it('a word start beats a match inside a word, which beats scattered letters', () => {
    const start = fuzzyScore('set', 'Open Settings')!;
    const inside = fuzzyScore('ett', 'Open Settings')!;
    const scattered = fuzzyScore('stgs', 'Open Settings')!;
    expect(start).toBeGreaterThan(inside);
    expect(inside).toBeGreaterThan(scattered);
  });
});

describe('filterItems', () => {
  it('keeps list order without a query', () => {
    expect(filterItems(PALETTE_ITEMS, '  ')).toEqual(PALETTE_ITEMS);
  });

  it('puts the best match first and drops non-matches', () => {
    const r = filterItems(PALETTE_ITEMS, 'zoom').map((i) => i.cmd);
    expect(r.slice(0, 3).sort()).toEqual(['zoom.in', 'zoom.out', 'zoom.reset']);
    expect(filterItems(PALETTE_ITEMS, 'export')[0].cmd).toBe('export');
    expect(filterItems(PALETTE_ITEMS, 'qqqq')).toEqual([]);
  });

  it('matches hidden keywords, below label matches', () => {
    expect(filterItems(PALETTE_ITEMS, 'spreadsheet').map((i) => i.cmd)).toEqual(['export']);
    const r = filterItems(PALETTE_ITEMS, 'back').map((i) => i.cmd);
    expect(r).toContain('stats.back');
    // Import has Excel among its keywords only
    expect(filterItems(PALETTE_ITEMS, 'excel').map((i) => i.cmd)).toEqual(['export', 'import.menu']);
  });

  it('takes keywords from their first letter on, one by one', () => {
    const found = (q: string) => filterItems(PALETTE_ITEMS, q).map((i) => i.cmd);
    expect(found('sick le')).toEqual(['absence.add']);
    expect(found('readsheet')).toEqual([]);
    expect(found('sprdsht')).toEqual([]);
    // some words in the label, the others in the keywords
    expect(found('import image')).toEqual(['import.menu']);
    expect(found('zoom larger')).toEqual(['zoom.in']);
    expect(found('import spreadsheet')).toEqual([]);
  });
});

describe('availableItems', () => {
  it('lists only commands with a handler', () => {
    expect(availableItems(PALETTE_ITEMS, 'main')).toEqual([]);
    offs.push(registerCommand('entry.add', () => {}));
    expect(availableItems(PALETTE_ITEMS, 'main').map((i) => i.cmd)).toEqual(['entry.add']);
  });

  it('keeps to each command’s routes', () => {
    bindAll();
    const settings = availableItems(PALETTE_ITEMS, 'settings').map((i) => i.cmd);
    expect(settings).toContain('settings.save');
    expect(settings).toContain('zoom.in');
    expect(settings).not.toContain('entry.add');
    expect(settings).not.toContain('settings.open');
    const stats = availableItems(PALETTE_ITEMS, 'stats').map((i) => i.cmd);
    expect(stats).toContain('stats.back');
    expect(stats).not.toContain('settings.save');
  });

  it('offers Undo only while there is something to undo', () => {
    bindAll();
    expect(availableItems(PALETTE_ITEMS, 'main').map((i) => i.cmd)).not.toContain('undo');
    toast('Shift deleted', { action: () => {}, label: 'Undo' });
    expect(availableItems(PALETTE_ITEMS, 'main').map((i) => i.cmd)).toContain('undo');
  });

  it('offers Filter only when the month has shifts to filter', async () => {
    const { month } = await import('../src/lib/stores/entries');
    bindAll();
    const has = () => availableItems(PALETTE_ITEMS, 'main').map((i) => i.cmd).includes('entry.filter');
    month.set(null);
    expect(has()).toBe(false);
    month.set({ year: 2026, month: 11, label: '', pay_rate: 0, entries: [], weeks: [], total_minutes: 0, earnings: 0 });
    expect(has()).toBe(false);
    month.set({
      year: 2026, month: 11, label: '', pay_rate: 0, weeks: [], total_minutes: 480, earnings: 0,
      entries: [{ id: 'a', date: '2026-11-02', job_shift: 'Sales', time_in: '09:00', time_out: '17:00', minutes: 480, gross_minutes: 480, break_minutes: 0, break_auto: false, rate: null, supplement: 0, overnight: false, display_date: '', time_out_display: '17:00', week_key: '2026-W45', note: '' }],
    });
    expect(has()).toBe(true);
    month.set(null);
  });
});

describe('the palette list', () => {
  it('names each command once', () => {
    const cmds = PALETTE_ITEMS.map((i) => i.cmd);
    expect(new Set(cmds).size).toBe(cmds.length);
  });

  it('shows the shortcut from the shortcut table', () => {
    const listed = new Set(SHORTCUT_GROUPS.flatMap((g) => g.rows).map((r) => r.cmd));
    // time off is planned rarely enough to do without keys of its own
    for (const it of PALETTE_ITEMS) if (it.cmd !== 'absence.add') expect(listed, it.cmd).toContain(it.cmd);
    expect(itemKeys(PALETTE_ITEMS.find((i) => i.cmd === 'zoom.in')!)).toBe('Ctrl+=');
  });
});

// last: it loads the modules again, once per language
describe('what people type', () => {
  const first: Record<'en' | 'fi', [string, string][]> = {
    en: [
      ['ex xl', 'export'], ['exp', 'export'], ['lunch', 'timer.pause'], ['break', 'timer.pause'], ['pau', 'timer.pause'],
      ['month', 'month.next'], ['next mo', 'month.next'], ['settings', 'settings.open'], ['language', 'settings.open'], ['holiday', 'absence.add'], ['s', 'timer.toggle'],
    ],
    // the English words find them too
    fi: [
      ['vie', 'export'], ['tauko', 'timer.pause'], ['lounas', 'timer.pause'], ['asetukset', 'settings.open'], ['kieli', 'settings.open'], ['seur kuu', 'month.next'],
      ['pys', 'timer.toggle'], ['lunch', 'timer.pause'], ['spreadsheet', 'export'], ['v', 'export'],
    ],
  };

  it.each(['en', 'fi'] as const)('finds its command first (%s)', async (lang) => {
    window.history.replaceState(null, '', `/?lang=${lang}`);
    vi.resetModules();
    const m = await import('../src/lib/commandPalette');
    const found = (q: string) => m.filterItems(m.PALETTE_ITEMS, q).map((i) => i.cmd);
    expect(m.PALETTE_ITEMS[0].label).toBe(lang === 'fi' ? 'Käynnistä tai pysäytä ajastin' : 'Start or stop the timer');
    for (const [q, cmd] of first[lang]) expect(found(q)[0], q).toBe(cmd);
    for (const q of ['qwzx', 'xx yy']) expect(found(q), q).toEqual([]);
    window.history.replaceState(null, '', '/');
    vi.resetModules();
  });
});
