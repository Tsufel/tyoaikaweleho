// The app's language. The English text is the key: t('Add entry') shows the
// English, or the Finnish from fi/*.ts. A text with no Finnish shows in English.
//
// webapp/app.py puts the language in the page's address (?lang=fi), so it is
// known before any other module runs and t() is right in module-level constants
// too. It never changes while the page lives: see switchLanguage.ts.

import type { Language } from '../api/types';
import { common } from './fi/common';
import { entries } from './fi/entries';
import { settings } from './fi/settings';
import { timer } from './fi/timer';

export type Vars = Record<string, string | number>;

/** The language an address asks for. */
export function languageOf(search: string): Language {
  return new URLSearchParams(search).get('lang') === 'fi' ? 'fi' : 'en';
}

export const language: Language = typeof location === 'undefined' ? 'en' : languageOf(location.search);

/** Finnish is on. For what isn't a text: number formats, word order. */
export const finnish = language === 'fi';

if (typeof document !== 'undefined') document.documentElement.lang = language;

/** By area, so several people can fill them in; one lookup for the app. */
const catalogue: Record<string, string> = { ...common, ...timer, ...entries, ...settings };

/** 'Open##adjective' is the English 'Open' with its own Finnish. */
const CONTEXT = /##.*$/s;

function lookup(key: string): string {
  if (finnish && Object.hasOwn(catalogue, key)) return catalogue[key];
  return key.replace(CONTEXT, '');
}

function fill(text: string, vars?: Vars): string {
  if (!vars) return text;
  return text.replace(/\{(\w+)\}/g, (whole, name: string) => (Object.hasOwn(vars, name) ? String(vars[name]) : whole));
}

/** The text in the app's language: t('Save'), t('Added {name}.', { name }). */
export const t = (key: string, vars?: Vars): string => fill(lookup(key), vars);

/** The same by number: tn(n, 'one shift', '{n} shifts'). {n} is filled in;
 *  pass n among the vars for a formatted one. */
export const tn = (n: number, one: string, other: string, vars?: Vars): string =>
  fill(lookup(n === 1 ? one : other), { n, ...vars });

/** Finnish writes weekdays and months in lower case: for one that begins a line. */
export const upperFirst = (s: string): string => s.charAt(0).toUpperCase() + s.slice(1);
/** For a name inside a Finnish sentence. */
export const lowerFirst = (s: string): string => s.charAt(0).toLowerCase() + s.slice(1);
