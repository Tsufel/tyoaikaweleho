// @vitest-environment node
// The Finnish in lib/i18n/fi: every text the code shows is there, nothing
// unused is, and the {placeholders} are the same.
import { describe, expect, it } from 'vitest';
import { common } from '../src/lib/i18n/fi/common';
import { entries } from '../src/lib/i18n/fi/entries';
import { settings } from '../src/lib/i18n/fi/settings';
import { timer } from '../src/lib/i18n/fi/timer';
import { catalogueKeys, collect, placeholders, untranslated } from './i18nCollect';

type Area = 'common' | 'timer' | 'entries' | 'settings';

/** Areas that aren't translated yet: only what is there is checked. Empty when
 *  all are done. I18N_CHECK=timer runs the whole check for that area anyway. */
const PENDING: Area[] = [];

const env = (globalThis as { process?: { env: Record<string, string | undefined> } }).process?.env.I18N_CHECK ?? '';
const forced = env.split(/[ ,]+/);
const checked = (a: Area) => !PENDING.includes(a) || forced.includes(a);

const CATALOGUES: Record<Area, Record<string, string>> = { common, timer, entries, settings };

/** Whose file it is; the first that fits. */
const AREAS: [Area, RegExp][] = [
  ['common', /^lib\/(i18n\/|time\.ts)/],
  ['entries', /^(views\/(entries|ocr|stats|recap)\/|charts\/|fx\/|lib\/(absences|balance|holidays)\.ts)/],
  ['settings', /^(views\/(settings|achievements)\/|lib\/(pay|supplements|jobShifts|medalImage)\.ts|lib\/(theme|api)\/)/],
  ['timer', /./],
];
const areaOf = (file: string): Area => AREAS.find(([, re]) => re.test(file))![0];

const raw = import.meta.glob<string>('../src/**/*.{ts,svelte}', { query: '?raw', import: 'default', eager: true });
/** Path under src/ → source. The browser mock stands in for Python. */
const sources = Object.entries(raw)
  .map(([path, source]) => [path.replace('../src/', ''), source] as const)
  .filter(([file]) => !file.startsWith('lib/api/mock') && !file.startsWith('lib/i18n/fi/'));
const found = sources.map(([file, source]) => ({ file, area: areaOf(file), ...collect(source, file) }));

describe('the Finnish catalogue', () => {
  it('reads the whole app', () => {
    expect(sources.length).toBeGreaterThan(150);
    expect(found.find((f) => f.file === 'lib/time.ts')!.keys.size).toBeGreaterThan(3);
  });

  it('every t() and tn() has its text in it, and the values the text needs', () => {
    expect(found.flatMap((f) => f.problems)).toEqual([]);
  });

  it('every text has its Finnish', () => {
    const all = { ...common, ...timer, ...entries, ...settings };
    const missing = found
      .filter((f) => checked(f.area))
      .flatMap((f) => [...f.keys].filter(([key]) => !Object.hasOwn(all, key)).map(([key, at]) => `${at}: '${key}'`));
    expect(missing).toEqual([]);
  });

  it('has no unused texts', () => {
    const used = new Set(found.flatMap((f) => [...f.keys.keys()]));
    // the shared words wait for all the areas
    const done = (Object.keys(CATALOGUES) as Area[]).filter((a) => (a === 'common' ? !PENDING.length : checked(a)));
    const unused = done.flatMap((a) =>
      Object.keys(CATALOGUES[a]).filter((key) => !used.has(key)).map((key) => `fi/${a}.ts: '${key}'`),
    );
    expect(unused).toEqual([]);
  });

  it('shows no English around t()', () => {
    const bare = sources.filter(([file]) => checked(areaOf(file))).flatMap(([file, source]) => untranslated(source, file));
    expect(bare).toEqual([]);
  }, 30_000); // reads every source file

  it.each(Object.entries(CATALOGUES))('%s: the same placeholders, no blanks', (_area, texts) => {
    for (const [en, fi] of Object.entries(texts)) {
      expect(fi.trim(), en).not.toBe('');
      expect(fi, 'the ## part is for the key only').not.toContain('##');
      // one form can name its number in words: 'one shift', '1 vuoro'
      expect(placeholders(fi), en).toEqual(placeholders(en));
    }
  });

  it('gives a text one Finnish, wherever it is', () => {
    const seen = new Map<string, string>();
    for (const [area, texts] of Object.entries(CATALOGUES)) {
      const written = catalogueKeys(raw[`../src/lib/i18n/fi/${area}.ts`]);
      expect(written.filter((k, i) => written.indexOf(k) !== i), `twice in fi/${area}.ts`).toEqual([]);
      for (const [en, fi] of Object.entries(texts)) {
        expect(fi, `'${en}' in fi/${area}.ts`).toBe(seen.get(en) ?? fi);
        seen.set(en, fi);
      }
    }
  });
});

describe('the reader', () => {
  const svelte = (body: string, script = '') => `<script lang="ts">import { t, tn } from '../i18n';${script}</script>\n${body}`;
  const keys = (source: string, file = 'a.svelte') => [...collect(source, file).keys.keys()];

  it('finds texts in the script, the markup and attributes', () => {
    const src = svelte(
      `<b title={t('In a title')}>{t("It's")}</b>{#if on}<Button label={on ? t('A') : t('B')} />{/if}{tn(n, 'one', '{n} many')}`,
      `const X = [{ label: t('Constant') }];`,
    );
    expect(keys(src).sort()).toEqual(['A', 'B', 'Constant', 'In a title', "It's", 'one', '{n} many'].sort());
    expect(collect(src, 'a.svelte').problems).toEqual([]);
  });

  it('reads .ts files, choices and other names', () => {
    expect(keys(`import { t as say } from './i18n';\nexport const f = (x: boolean): string => say(x ? 'Yes' : \`No\`);`, 'a.ts')).toEqual(['Yes', 'No']);
    // some other t()
    expect(keys(`const t = (s: string) => s; t('Not a text');`, 'a.ts')).toEqual([]);
  });

  it('says where a text is built or lacks a value', () => {
    const src = `import { t, tn } from './i18n';\nt(\`Hi \${name}\`);\nt('Hi {name}');\nt('Hi {name}', { name });\ntn(n, 'one', '{n} of {all}', { all: 3 });\nt('Hi {who}', vars);`;
    expect(collect(src, 'a.ts').problems).toEqual([
      'a.ts:2: t() needs the text itself, not `Hi ${name}`',
      "a.ts:3: no value for {name} in 'Hi {name}'",
    ]);
    expect(collect(svelte(`<Rich text={t('Up {amount}')}>{#snippet amount()}<b>1</b>{/snippet}</Rich>`), 'a.svelte').problems).toEqual([]);
  });

  it('sees English outside t()', () => {
    const src = svelte(
      `<p class="big one">Hello <b>{n} h</b></p>\n<Button label="Close it" size="small" />\n<i aria-label="Delete {name}">{on ? 'Saving…' : t('Save')}</i>\n<p>{a === 'left' ? 1 : 2} {x ?? 'Nothing here'} Weleho {t('Fine')}</p><style>p { color: red }</style>`,
      `toast(\`Added \${name}.\`); const o = [{ value: 'up', label: 'Going up' }];`,
    );
    const texts = untranslated(src, 'a.svelte').map((s) => s.match(/'(.*)' is/)![1]);
    expect(texts.sort()).toEqual(['Added', 'Going up', 'Hello', 'Close it', 'Delete', 'Saving…', 'Nothing here'].sort());
  });
});
