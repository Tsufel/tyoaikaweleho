// Changing the language. index.ts reads it once from the page's address, so a
// change opens the same page again with the other address. The timer runs in
// Python and doesn't notice. Save what's on screen before calling this.

import type { Language } from '../api/types';
import { language } from './index';

/** What the new page does first. */
export interface AfterSwitch {
  /** Open Settings again. */
  settings?: boolean;
  /** Show this as a toast. */
  say?: string;
}

/** sessionStorage: an AfterSwitch for the page that opens next. */
const AFTER_KEY = 'weleho-after-language';

/** Swappable in tests (jsdom can't navigate). */
export const page = { open: (url: string) => window.location.replace(url) };

/** The same address in another language, with its other parameters kept. */
export function languageUrl(href: string, to: Language): string {
  const url = new URL(href);
  if (to === 'fi') url.searchParams.set('lang', 'fi');
  else url.searchParams.delete('lang');
  return url.href;
}

/** Open the page again in that language. False when it already is in it. */
export function switchLanguage(to: Language, after: AfterSwitch = {}): boolean {
  if (to === language) return false;
  try {
    sessionStorage.setItem(AFTER_KEY, JSON.stringify(after));
  } catch {
    // no storage: the new page starts like any other
  }
  page.open(languageUrl(window.location.href, to));
  return true;
}

/** What the page before this one asked for, once; null on a normal start. */
export function takeAfterSwitch(): AfterSwitch | null {
  try {
    const raw = sessionStorage.getItem(AFTER_KEY);
    sessionStorage.removeItem(AFTER_KEY);
    const after: unknown = raw === null ? null : JSON.parse(raw);
    return after && typeof after === 'object' ? (after as AfterSwitch) : null;
  } catch {
    return null;
  }
}
