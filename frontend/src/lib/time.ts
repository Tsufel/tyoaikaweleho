// Pure time/date helpers. Mirrors utils.py (and ui/time_picker_popup.nearest_slot)
// so the frontend validates and previews exactly like Python; Python stays
// authoritative on save.
//
// What is shown follows the app's language (i18n.py does the same for
// Python's texts); what is typed or sent is read and written the same in both.

import { finnish, t } from './i18n';

export const LONG_SHIFT_MINUTES = 14 * 60;
export const MIN_SHIFT_SECONDS = 60;
const CONFIRM_AHEAD_MS = 6 * 3600 * 1000;
const DAY_MS = 24 * 3600 * 1000;

// Monday first. The Finnish ones are in lower case: upperFirst() (i18n) for a
// name that stands alone or begins a line.
/** 'Monday', 'maanantai' */
export const WEEKDAYS = finnish
  ? ['maanantai', 'tiistai', 'keskiviikko', 'torstai', 'perjantai', 'lauantai', 'sunnuntai']
  : ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
/** 'Mon', 'ma' */
export const WEEKDAYS_SHORT = WEEKDAYS.map((d) => d.slice(0, finnish ? 2 : 3));
/** 'Mo', 'ma' */
export const WEEKDAYS_MIN = WEEKDAYS.map((d) => d.slice(0, 2));
/** 'January', 'tammikuu' */
export const MONTHS = finnish
  ? [
      'tammikuu', 'helmikuu', 'maaliskuu', 'huhtikuu', 'toukokuu', 'kesäkuu',
      'heinäkuu', 'elokuu', 'syyskuu', 'lokakuu', 'marraskuu', 'joulukuu',
    ]
  : [
      'January', 'February', 'March', 'April', 'May', 'June',
      'July', 'August', 'September', 'October', 'November', 'December',
    ];
/** 'Jan', 'tammi' */
export const MONTHS_SHORT = MONTHS.map((m) => (finnish ? m.slice(0, -3) : m.slice(0, 3)));

/** Between a number and its unit in Finnish: they stay on one line. */
const NBSP = '\u00a0';

const pad2 = (n: number) => String(n).padStart(2, '0');

/** Python int(): optional sign, digits with single underscores, outer whitespace. */
function pyInt(s: string): number | null {
  if (!/^\s*[+-]?\d+(_\d+)*\s*$/.test(s)) return null;
  return parseInt(s.replace(/_/g, '').trim(), 10);
}

const isDigits = (s: string) => /^\d+$/.test(s);

/** Loose time → "HH:MM", or null. '9:30', '9.30', '930', '1345', '9'. */
export function parseTimeInput(raw: string | null | undefined): string | null {
  if (raw == null) return null;
  let t = raw.trim().replace(/\./g, ':');
  if (isDigits(t)) {
    if (t.length <= 2) t = t + ':00';
    else if (t.length === 3) t = t[0] + ':' + t.slice(1);
    else if (t.length === 4) t = t.slice(0, 2) + ':' + t.slice(2);
    else return null;
  }
  const parts = t.split(':');
  if (parts.length !== 2) return null;
  const h = pyInt(parts[0]);
  const m = pyInt(parts[1]);
  if (h === null || m === null) return null;
  if (h >= 0 && h <= 23 && m >= 0 && m <= 59) return `${pad2(h)}:${pad2(m)}`;
  return null;
}

export const isValidTime = (t: string) => parseTimeInput(t) !== null;

function validYmd(y: number, m: number, d: number): boolean {
  if (m < 1 || m > 12 || d < 1) return false;
  return d <= new Date(Date.UTC(y, m, 0)).getUTCDate();
}

function isoFromYmd(y: number, m: number, d: number): string {
  return `${String(y).padStart(4, '0')}-${pad2(m)}-${pad2(d)}`;
}

/** Date of ISO year/week/weekday (1 = Monday). */
function fromIsoWeek(y: number, w: number, wd: number): [number, number, number] | null {
  if (w < 1 || w > 53 || wd < 1 || wd > 7) return null;
  const jan4 = new Date(Date.UTC(y, 0, 4));
  const monday = new Date(jan4.getTime() - ((jan4.getUTCDay() + 6) % 7) * DAY_MS);
  const d = new Date(monday.getTime() + ((w - 1) * 7 + wd - 1) * DAY_MS);
  if (w === 53 && isoWeekOf(d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate())[0] !== y) {
    return null;
  }
  return [d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate()];
}

/** Python date.fromisoformat (3.11+) subset: YYYY-MM-DD, YYYYMMDD, YYYY-Www[-D], YYYYWww[D]. */
function fromIsoFormat(s: string): [number, number, number] | null {
  let m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s) ?? /^(\d{4})(\d{2})(\d{2})$/.exec(s);
  if (m) {
    const y = +m[1], mo = +m[2], d = +m[3];
    return y >= 1 && validYmd(y, mo, d) ? [y, mo, d] : null;
  }
  m = /^(\d{4})-W(\d{2})(?:-(\d))?$/.exec(s) ?? /^(\d{4})W(\d{2})(\d)?$/.exec(s);
  if (m) return fromIsoWeek(+m[1], +m[2], m[3] ? +m[3] : 1);
  return null;
}

const DOTTED_DATE = /^(\d{1,2})\.(\d{1,2})(?:\.(\d{4}|\d{2})?)?$/;

/** Loose date → ISO "YYYY-MM-DD", or null. '2026-6-2', '20260602', '2.6.2026', '2.6.26', '2.6.', '2.6'. */
export function parseDateInput(raw: string | null | undefined, today: Date = new Date()): string | null {
  if (raw == null) return null;
  const s = raw.trim();
  let ymd: [number, number, number] | null = null;
  let m = DOTTED_DATE.exec(s);
  if (m) {
    const y = !m[3] ? today.getFullYear() : m[3].length === 2 ? 2000 + +m[3] : +m[3];
    ymd = [y, +m[2], +m[1]];
  } else if ((m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(s))) {
    ymd = [+m[1], +m[2], +m[3]];
  } else {
    ymd = fromIsoFormat(s);
  }
  if (!ymd || ymd[0] < 1 || !validYmd(...ymd)) return null;
  if (ymd[0] < 1900 || ymd[0] > 9999) return null;
  return isoFromYmd(...ymd);
}

/** utils.SHIFT_DAYS_AHEAD: a shift this far ahead is last year's */
const SHIFT_DAYS_AHEAD = 60;

/** utils.parse_shift_date: parseDateInput for the day of a shift. "31.12."
 *  typed on 1 January is yesterday, not eleven months ahead. */
export function parseShiftDate(raw: string | null | undefined, today: Date = new Date()): string | null {
  const iso = parseDateInput(raw, today);
  const m = DOTTED_DATE.exec(raw?.trim() ?? '');
  if (!iso || !m || m[3]) return iso;
  const latest = new Date(today.getFullYear(), today.getMonth(), today.getDate() + SHIFT_DAYS_AHEAD);
  const [y, mo, d] = iso.split('-').map(Number);
  return iso > toIsoDate(latest) && validYmd(y - 1, mo, d) ? isoFromYmd(y - 1, mo, d) : iso;
}

/** utils.PAY_RATE_MAX */
export const PAY_RATE_MAX = 10_000;

/** '20', '20,50', '20.50 €' → number in (0, 10000], else null. */
export function parsePayRate(raw: string): number | null {
  const s = raw.trim().replace(/€/g, '').trim().replace(/,/g, '.');
  if (!/^[+-]?(\d+(_\d+)*)?(\.(\d+(_\d+)*)?)?([eE][+-]?\d+)?$/.test(s) || !/\d/.test(s)) {
    return null;
  }
  const rate = Number(s.replace(/_/g, ''));
  if (!Number.isFinite(rate) || !(rate > 0 && rate <= PAY_RATE_MAX)) return null;
  return rate;
}

function toMin(t: string): number | null {
  const m = /^\s*(\d+):(\d+)\s*$/.exec(t);
  return m ? +m[1] * 60 + +m[2] : null;
}

/** Minutes between two HH:MM; wraps past midnight. Bad input → 0. */
export function entryMinutes(timeIn: string, timeOut: string): number {
  const a = toMin(timeIn), b = toMin(timeOut);
  if (a === null || b === null) return 0;
  let diff = b - a;
  if (diff < 0) diff += 24 * 60;
  return diff;
}

export function isOvernight(timeIn: string, timeOut: string): boolean {
  const a = toMin(timeIn), b = toMin(timeOut);
  return a !== null && b !== null && b < a;
}

export const isLongShift = (minutes: number) => minutes > LONG_SHIFT_MINUTES;

/** Start for a picked HH:MM: a time later than now means yesterday. */
export function resolveStartTime(hour: number, minute: number, now: Date): Date {
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate(), hour, minute, 0, 0);
  if (start.getTime() > now.getTime()) start.setDate(start.getDate() - 1);
  return start;
}

/** True when the next HH:MM is 0–6 h ahead of now (ask: now or yesterday?). */
export function startTimeNeedsConfirm(hour: number, minute: number, now: Date): boolean {
  const target = new Date(now.getFullYear(), now.getMonth(), now.getDate(), hour, minute, 0, 0);
  const ahead = (((target.getTime() - now.getTime()) % DAY_MS) + DAY_MS) % DAY_MS;
  return ahead > 0 && ahead < CONFIRM_AHEAD_MS;
}

export function addHours(t: string, hours: number): string {
  const [h, m] = t.split(':').map(Number);
  return `${pad2((((h + hours) % 24) + 24) % 24)}:${pad2(m)}`;
}

/** 480 → '8h 00m', '8 h 00 min'. */
export function formatDuration(minutes: number): string {
  const m = Math.max(0, Math.floor(minutes));
  const h = Math.floor(m / 60);
  return finnish ? `${h}${NBSP}h ${pad2(m % 60)}${NBSP}min` : `${h}h ${pad2(m % 60)}m`;
}

/** 75 → '1h 15m', '1 h 15 min'; 25 → '25m', '25 min'. */
export function formatSpan(minutes: number): string {
  const m = Math.max(0, Math.floor(minutes));
  if (m >= 60) return formatDuration(m);
  return finnish ? `${m}${NBSP}min` : `${m}m`;
}

/** Running text as shown: '8h 00m', '1 h 15 min' and '30 min' stay on one line.
 *  Only on the way to the screen: the formatters above keep plain spaces, for
 *  copied text and comparisons. */
export const noBreak = (text: string) =>
  text.replace(/(?<=\d) (?=(?:h|min)(?![\p{L}\d]))|(?<=\d[ \u00a0]?h) (?=\d+[ \u00a0]?m(?:in)?(?![\p{L}\d]))/gu, NBSP);

/** 7.5 → '7.5h', '7,5 h'. */
export const formatHours = (hours: number) => `${formatNumber(hours)}${finnish ? NBSP : ''}h`;

/** 480 → '8:00' (table totals). */
export function formatHM(minutes: number): string {
  const m = Math.max(0, Math.floor(minutes));
  return `${Math.floor(m / 60)}:${pad2(m % 60)}`;
}

/** Seconds → 'HH:MM:SS' (hours not capped). */
export function formatClock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return `${pad2(Math.floor(s / 3600))}:${pad2(Math.floor(s / 60) % 60)}:${pad2(s % 60)}`;
}

/** 1234.5 → '1234.5', '1 234,5'. `decimals` fixes how many are shown. */
export function formatNumber(x: number, decimals?: number): string {
  const s = decimals === undefined ? String(x) : x.toFixed(decimals);
  if (!finnish) return s;
  const [int, dec] = s.replace('-', '−').split('.');
  const grouped = int.replace(/\B(?=(\d{3})+$)/g, NBSP);
  return dec === undefined ? grouped : `${grouped},${dec}`;
}

/** 20 → '€20.00', '20,00 €'. */
export function formatMoney(x: number): string {
  const s = formatNumber(Number.isFinite(x) ? x : 0, 2);
  return finnish ? `${s}${NBSP}€` : `€${s}`;
}

/** 20 → '€20.00/h', '20,00 €/h'. */
export const formatRate = (x: number) => `${formatMoney(x)}/h`;

/** 42 → '42%', '42 %'. */
export const formatPercent = (x: number) => `${formatNumber(x)}${finnish ? NBSP : ''}%`;

// ── Time picker slots ───────────────────────────────────────────

export const SLOTS: string[] = Array.from({ length: 48 }, (_, i) => `${pad2(Math.floor(i / 2))}:${i % 2 ? '30' : '00'}`);

/** Index of the half-hour nearest to t (ties round up; 23:50 → 0), or null. */
export function nearestSlot(t: string | null | undefined): number | null {
  const p = t ? parseTimeInput(t) : null;
  if (p === null) return null;
  const [h, m] = p.split(':').map(Number);
  return Math.floor((h * 60 + m + 15) / 30) % SLOTS.length;
}

// ── Dates ────────────────────────────────────────────────────────

export function toIsoDate(d: Date): string {
  return isoFromYmd(d.getFullYear(), d.getMonth() + 1, d.getDate());
}

/** 'YYYY-MM-DD' → local Date at midnight (null if malformed). */
export function fromIsoDate(iso: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!m || !validYmd(+m[1], +m[2], +m[3])) return null;
  return new Date(+m[1], +m[2] - 1, +m[3]);
}

/** Local-naive 'YYYY-MM-DDTHH:MM:SS' → Date. */
export function fromIsoDateTime(iso: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?/.exec(iso);
  if (!m) return null;
  return new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], m[6] ? +m[6] : 0);
}

export function toIsoDateTime(d: Date): string {
  return `${toIsoDate(d)}T${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
}

export const hhmm = (d: Date) => `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;

function isoWeekOf(y: number, m: number, d: number): [number, number] {
  const date = new Date(Date.UTC(y, m - 1, d));
  const wd = (date.getUTCDay() + 6) % 7;
  date.setUTCDate(date.getUTCDate() - wd + 3);
  const isoYear = date.getUTCFullYear();
  const firstThu = new Date(Date.UTC(isoYear, 0, 4));
  const week = 1 + Math.round(((date.getTime() - firstThu.getTime()) / DAY_MS - 3 + ((firstThu.getUTCDay() + 6) % 7)) / 7);
  return [isoYear, week];
}

/** (ISO year, ISO week) — utils.week_key. */
export function isoWeek(d: Date): [number, number] {
  return isoWeekOf(d.getFullYear(), d.getMonth() + 1, d.getDate());
}

/** '2026-W39' */
export function weekKey(d: Date): string {
  const [y, w] = isoWeek(d);
  return `${y}-W${pad2(w)}`;
}

/** Finnish writes a date in numbers: '5 Jan 2026' is '5.1.2026'. */
const finnishDates = (d: Date, fmt: string) =>
  fmt
    .replace(/%d %[bB] %Y/g, `${d.getDate()}.${d.getMonth() + 1}.%Y`)
    .replace(/%d %[bB]/g, `${d.getDate()}.${d.getMonth() + 1}.`);

/** Python strftime subset: %a %A %d %b %B %Y %m %H %M %S %%.
 *  '%a %d %b %Y' → 'Mon 05 Jan 2026', 'ma 5.1.2026'. */
export function strftime(d: Date, fmt: string): string {
  const wd = (d.getDay() + 6) % 7;
  return (finnish ? finnishDates(d, fmt) : fmt).replace(/%([aAdbBYmHMS%])/g, (_, c: string) => {
    switch (c) {
      case 'a': return WEEKDAYS_SHORT[wd];
      case 'A': return WEEKDAYS[wd];
      case 'd': return pad2(d.getDate());
      case 'b': return MONTHS_SHORT[d.getMonth()];
      case 'B': return MONTHS[d.getMonth()];
      case 'Y': return String(d.getFullYear());
      case 'm': return pad2(d.getMonth() + 1);
      case 'H': return pad2(d.getHours());
      case 'M': return pad2(d.getMinutes());
      case 'S': return pad2(d.getSeconds());
      default: return '%';
    }
  });
}

/** 'January 2026', 'tammikuu 2026' */
export const monthLabel = (year: number, month: number) => `${MONTHS[month - 1]} ${year}`;

/** The same after "in": 'January 2026', 'tammikuussa 2026' */
export const monthLabelIn = (year: number, month: number) => `${MONTHS[month - 1]}${finnish ? 'ssa' : ''} ${year}`;

/** After "on": 'Monday', 'maanantaina' */
export const weekdayOn = (d: Date) => `${WEEKDAYS[(d.getDay() + 6) % 7]}${finnish ? 'na' : ''}`;

/** '5 Jan' or '5 Jan 2026', '5.1.' or '5.1.2026' */
export function dayMonth(d: Date, year = false): string {
  if (finnish) return `${d.getDate()}.${d.getMonth() + 1}.${year ? d.getFullYear() : ''}`;
  return `${d.getDate()} ${MONTHS_SHORT[d.getMonth()]}${year ? ` ${d.getFullYear()}` : ''}`;
}

/** 'Mon 5 Jan' or 'Mon 5 Jan 2026', 'ma 5.1.' or 'ma 5.1.2026' */
export const weekdayDate = (d: Date, year = false) => `${WEEKDAYS_SHORT[(d.getDay() + 6) % 7]} ${dayMonth(d, year)}`;

/** An ISO date as a form shows it: '2026-01-05', '5.1.2026'. */
export function dateFieldText(iso: string): string {
  const d = finnish ? fromIsoDate(iso) : null;
  return d ? dayMonth(d, true) : iso;
}

/** Shift a {year, month} by delta months. */
export function addMonths(year: number, month: number, delta: number): { year: number; month: number } {
  const index = year * 12 + (month - 1) + delta;
  return { year: Math.floor(index / 12), month: (((index % 12) + 12) % 12) + 1 };
}

/** 'on Tue 23 Sep, 09:00–17:00', 'ti 23.9., 09:00–17:00' (main_window._describe). */
export function describeEntry(e: { date: string; time_in: string; time_out: string }): string {
  const d = fromIsoDate(e.date);
  const day = d ? strftime(d, '%a %d %b') : e.date;
  return `${finnish ? '' : 'on '}${day}, ${e.time_in}–${e.time_out}`;
}

/** Default date for a new entry: today when viewing the current month, else the 1st. */
export function defaultEntryDate(view: { year: number; month: number }, today: Date = new Date()): string {
  if (today.getFullYear() === view.year && today.getMonth() + 1 === view.month) return toIsoDate(today);
  return isoFromYmd(view.year, view.month, 1);
}

/** Live duration line of the add/edit modal (EditEntryDialog._update_duration). */
export function durationNote(
  timeIn: string,
  timeOut: string,
  breakMinutes = 0,
): { text: string; tone: 'muted' | 'warning' } {
  const tIn = parseTimeInput(timeIn);
  const outRaw = timeOut.trim();
  const tOut = outRaw ? parseTimeInput(outRaw) : '';
  if (tIn === null || tOut === null) return { text: t('Duration: —'), tone: 'muted' };
  if (tOut === '') return { text: t('No time out yet — the shift counts as 0h'), tone: 'muted' };
  const minutes = entryMinutes(tIn, tOut);
  let text = t('Duration: {time}', { time: formatDuration(minutes) });
  if (isOvernight(tIn, tOut)) text += `  (${t('+1 day')})`;
  if (breakMinutes > 0 && breakMinutes < minutes) {
    text += ` · ${t('{time} paid', { time: formatDuration(minutes - breakMinutes) })}`;
  }
  if (isLongShift(minutes)) return { text: `${text}  — ${t('unusually long')}`, tone: 'warning' };
  return { text, tone: 'muted' };
}

/** Strip the ' +1' overnight marker the table shows after time_out. */
export const stripNextDay = (s: string) => s.replace(/\s*\+1\s*$/, '');
