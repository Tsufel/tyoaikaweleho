// @vitest-environment jsdom
import { cleanup, render } from '@testing-library/svelte';
import { createRawSnippet } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Rich from '../src/lib/i18n/Rich.svelte';

/** The modules as a page with this address loads them. */
async function load<T>(search: string, module: () => Promise<T>): Promise<T> {
  window.history.replaceState(null, '', `/index.html${search}`);
  vi.resetModules();
  return module();
}
/** No-break spaces, seen. */
const shown = (s: string) => s.replace(/\u00a0/g, '_');

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  vi.doUnmock('../src/lib/i18n/fi/timer');
  vi.restoreAllMocks();
});

describe('t() and tn()', () => {
  beforeEach(() => {
    vi.doMock('../src/lib/i18n/fi/timer', () => ({
      timer: { 'Hi {name}': 'Moi {name}', 'one box': 'yksi laatikko', '{n} boxes': '{n} laatikkoa', 'Open##adjective': 'Auki', Open: 'Avaa' },
    }));
  });
  const i18n = () => import('../src/lib/i18n');

  it('is the English without ?lang=fi', async () => {
    for (const search of ['', '?mock', '?lang=en', '?lang=sv']) {
      const { t, tn, finnish, language } = await load(search, i18n);
      expect([finnish, language, document.documentElement.lang]).toEqual([false, 'en', 'en']);
      expect(t('Hi {name}', { name: 'Aino' })).toBe('Hi Aino');
      expect([tn(1, 'one box', '{n} boxes'), tn(0, 'one box', '{n} boxes')]).toEqual(['one box', '0 boxes']);
      expect(t('Open##adjective')).toBe('Open');
    }
  });

  it('is the Finnish with it, and English for what has none', async () => {
    const { t, tn, language } = await load('?mock&lang=fi', i18n);
    expect([language, document.documentElement.lang]).toEqual(['fi', 'fi']);
    expect(t('Hi {name}', { name: '{n}' })).toBe('Moi {n}');
    expect([1, 2].map((n) => tn(n, 'one box', '{n} boxes'))).toEqual(['yksi laatikko', '2 laatikkoa']);
    expect(tn(1500, 'one box', '{n} boxes', { n: '1 500' })).toBe('1 500 laatikkoa');
    expect([t('Open'), t('Open##adjective')]).toEqual(['Avaa', 'Auki']);
    expect(t('Not translated {x}')).toBe('Not translated {x}');
    // a word every object has isn't a translation
    expect(t('constructor')).toBe('constructor');
  });
});

describe('dates, durations and numbers', () => {
  const day = new Date(2026, 0, 5, 9, 5); // a Monday
  const all = (m: typeof import('../src/lib/time')) => ({
    durations: [m.formatDuration(480), m.formatSpan(75), m.formatSpan(25), m.formatHours(7.5)].map(shown),
    numbers: [m.formatNumber(1234567.5), m.formatNumber(-3, 1), m.formatPercent(42), m.formatMoney(1234.5), m.formatRate(20)].map(shown),
    dates: [
      m.strftime(day, '%a %d %b %Y, %H:%M'), m.strftime(day, '%A %d %B'), m.dayMonth(day), m.dayMonth(day, true),
      m.monthLabel(2026, 1), m.monthLabelIn(2026, 1), m.weekdayOn(day), m.MONTHS_SHORT[4], m.WEEKDAYS_SHORT[6],
    ],
    note: shown(m.durationNote('22:00', '06:00').text),
  });
  const time = () => import('../src/lib/time');

  it('in English', async () => {
    expect(all(await load('', time))).toEqual({
      durations: ['8h 00m', '1h 15m', '25m', '7.5h'],
      numbers: ['1234567.5', '-3.0', '42%', '€1234.50', '€20.00/h'],
      dates: ['Mon 05 Jan 2026, 09:05', 'Monday 05 January', '5 Jan', '5 Jan 2026', 'January 2026', 'January 2026', 'Monday', 'May', 'Sun'],
      note: 'Duration: 8h 00m  (+1 day)',
    });
  });

  it('in Finnish', async () => {
    expect(all(await load('?lang=fi', time))).toEqual({
      durations: ['8_h 00_min', '1_h 15_min', '25_min', '7,5_h'],
      numbers: ['1_234_567,5', '−3,0', '42_%', '1_234,50_€', '20,00_€/h'],
      dates: ['ma 5.1.2026, 09:05', 'maanantai 5.1.', '5.1.', '5.1.2026', 'tammikuu 2026', 'tammikuussa 2026', 'maanantaina', 'touko', 'su'],
      note: 'Kesto: 8_h 00_min  (+1 päivä)',
    });
  });

  it('keeps a duration in running text on one line in both', async () => {
    const texts = async (search: string) => {
      const m = await load(search, time);
      const { minutesText } = await import('../src/lib/breaks');
      return [`+${m.formatDuration(1755)} / ${minutesText(75)}.`, `(${minutesText(30)}, ${minutesText(120)})`, '2 hours, 3 minutes, 8 h 5 shifts'].map((s) =>
        shown(m.noBreak(s)),
      );
    };
    expect(await texts('')).toEqual(['+29h_15m / 1_h_15_min.', '(30_min, 2_h)', '2 hours, 3 minutes, 8_h 5 shifts']);
    expect(await texts('?lang=fi')).toEqual(['+29_h_15_min / 1_h_15_min.', '(30_min, 2_h)', '2 hours, 3 minutes, 8_h 5 shifts']);
  });

  it('reads what is typed the same in both', async () => {
    const m = await load('?lang=fi', time);
    expect([m.parseTimeInput('930'), m.parsePayRate('20,50'), m.parseDateInput('5.1.2026')]).toEqual(['09:30', 20.5, '2026-01-05']);
  });

  it('writes the name of a public holiday in lower case inside a Finnish sentence', async () => {
    const m = await load('?lang=fi', () => import('../src/views/timer/timerLogic'));
    const day = new Date(2026, 11, 6, 10);
    expect(m.idleGreeting(day)).toBe('Tänään on itsenäisyyspäivä. Töihin silti? Paina ALOITA (F5), kun aloitat työt');
  });
});

describe('<Rich>', () => {
  it('puts markup and values into a whole sentence', () => {
    const amount = createRawSnippet(() => ({ render: () => '<b>5 €</b>' }));
    const { container } = render(Rich, { text: 'Since {day}: {amount}, {what}.', amount, day: '<i>1.5.</i>' });
    expect(container.innerHTML.replace(/<!--.*?-->/g, '')).toContain('Since &lt;i&gt;1.5.&lt;/i&gt;: <b>5 €</b>, {what}.');
  });
});

describe('switchLanguage', () => {
  const module = () => import('../src/lib/i18n/switchLanguage');

  it('keeps the rest of the address', async () => {
    const { languageUrl } = await load('', module);
    expect(languageUrl('http://127.0.0.1:5000/index.html', 'fi')).toBe('http://127.0.0.1:5000/index.html?lang=fi');
    expect(languageUrl('http://127.0.0.1:5000/index.html?lang=fi', 'en')).toBe('http://127.0.0.1:5000/index.html');
    expect(new URL(languageUrl('http://localhost/?mock&empty#x', 'fi')).searchParams.has('mock')).toBe(true);
  });

  it('opens the page again and tells it where it was, once', async () => {
    const m = await load('?mock', module);
    const open = vi.spyOn(m.page, 'open').mockImplementation(() => {});
    expect(m.switchLanguage('en')).toBe(false);
    expect(open).not.toHaveBeenCalled();
    expect(m.takeAfterSwitch()).toBeNull();
    expect(m.switchLanguage('fi', { settings: true })).toBe(true);
    expect(open.mock.calls[0][0]).toMatch(/\/index\.html\?mock=?&lang=fi$/);
    expect(m.takeAfterSwitch()).toEqual({ settings: true });
    expect(m.takeAfterSwitch()).toBeNull();
    sessionStorage.setItem('weleho-after-language', 'not json');
    expect(m.takeAfterSwitch()).toBeNull();
  });
});
