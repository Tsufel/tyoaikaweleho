import { minutesText } from '../../lib/breaks';
import { t, tn, upperFirst } from '../../lib/i18n';
import { earningsOf } from '../../lib/pay';
import type { EntryDraft, EntryRow, MonthData, OverlapRef, SaveUndo, WeekGroup } from '../../lib/api/types';
import {
  addMonths,
  describeEntry,
  formatDuration,
  formatHM,
  formatMoney,
  formatRate,
  fromIsoDate,
  monthLabel,
  monthLabelIn,
  parseDateInput,
  parseShiftDate,
  parseTimeInput,
  strftime,
  toIsoDate,
  weekdayDate,
} from '../../lib/time';

export type TableRow =
  | { kind: 'entry'; key: string; entry: EntryRow; index: number }
  | { kind: 'week'; key: string; week: WeekGroup; index: number };

/** Entries in display order with a "Week N total" row after each ISO week. */
export function buildRows(m: MonthData | null): TableRow[] {
  if (!m) return [];
  const weeks = new Map(m.weeks.map((w) => [w.key, w]));
  const rows: TableRow[] = [];
  m.entries.forEach((entry, i) => {
    rows.push({ kind: 'entry', key: entry.id, entry, index: i });
    const next = m.entries[i + 1];
    if (!next || next.week_key !== entry.week_key) {
      const w = weeks.get(entry.week_key);
      if (w) rows.push({ kind: 'week', key: `week-${w.key}`, week: w, index: i });
    }
  });
  return rows;
}

/** True when the ISO week reaches into the month before or after `view`,
 * so its total only counts this month's days. */
export function weekCrossesMonth(w: WeekGroup, view: { year: number; month: number }): boolean {
  const monIso = parseDateInput(`${w.iso_year}-W${String(w.week).padStart(2, '0')}`);
  const mon = monIso ? fromIsoDate(monIso) : null;
  if (!mon) return false;
  const sun = new Date(mon.getFullYear(), mon.getMonth(), mon.getDate() + 6);
  const inView = (d: Date) => d.getFullYear() === view.year && d.getMonth() + 1 === view.month;
  return !inView(mon) || !inView(sun);
}

/** "Week 39 total 15:30 (€232.50)"; with `view`, a week that spills into
 * the month before or after says "(this month)". */
export const weekTotalText = (w: WeekGroup, view?: { year: number; month: number }) =>
  t(
    view && weekCrossesMonth(w, view)
      ? 'Week {n} total (this month) {time} ({money})'
      : 'Week {n} total {time} ({money})',
    { n: w.week, time: formatHM(w.minutes), money: formatMoney(w.earnings) },
  );

export const monthTotalText = (m: MonthData | null) =>
  t('Total: {time} ({money})', { time: formatHM(m?.total_minutes ?? 0), money: formatMoney(m?.earnings ?? 0) });

/** Empty-month line: START only records today, so other months point at Add entry.
 * `month` is as after "in" (monthLabelIn). */
export const emptyText = (month: string, isCurrentMonth = true) =>
  t(
    isCurrentMonth
      ? 'No shifts in {month}. Press START or + Add entry.'
      : 'No shifts in {month}. Add one by hand with + Add entry.',
    { month },
  );
/** Second line under the empty-month wizard. */
export const EMPTY_HINT = t('The weleho is standing by — your hours land here once you clock out.');

export const isSameMonth = (view: { year: number; month: number }, today: Date) =>
  view.year === today.getFullYear() && view.month === today.getMonth() + 1;

export type EditField = 'time_in' | 'time_out';

/** Editor text without a pasted " +1" (first word only, like the v1.3 editor). */
export function editorValue(text: string): string {
  return text.trim().split(/\s+/)[0] ?? '';
}

/** Parsed editor value; null = not a time (an empty cell too, like v1.3). */
export function parseEditor(_field: EditField, text: string): string | null {
  return parseTimeInput(editorValue(text));
}

export type CloseDecision =
  /** Strict commit of an invalid value: keep open, red, select all. */
  | { action: 'mark-invalid' }
  /** Close without saving; `note` = status toast. */
  | { action: 'close'; note?: string }
  | { action: 'save'; value: string };

/** v1.3 `_close_editor`: what to do with the editor text. */
export function decideClose(field: EditField, text: string, original: string, commit: boolean, strict: boolean): CloseDecision {
  if (!commit) return { action: 'close' };
  const parsed = parseEditor(field, text);
  if (parsed === null) {
    if (editorValue(text) === original) return { action: 'close' };
    if (strict) return { action: 'mark-invalid' };
    return { action: 'close', note: t('Invalid time, not saved') };
  }
  if (parsed === original) return { action: 'close' };
  return { action: 'save', value: parsed };
}

/** "Import complete" text of v1.3 `_import_excel`. */
export function importSummary(r: {
  imported: number;
  skipped: number;
  files: number;
  errors: string[];
  notes?: string[];
}): string {
  const files = tn(r.files, '1 file##from', '{n} files##from');
  let msg = tn(r.imported, 'Imported 1 entry from {files}.', 'Imported {n} entries from {files}.', { files });
  if (r.skipped) msg += '\n' + tn(r.skipped, '1 duplicate skipped.', '{n} duplicates skipped.');
  if (r.notes?.length) msg += '\n\n' + r.notes.join('\n');
  if (r.errors.length) msg += `\n\n${t('Errors:')}\n` + r.errors.join('\n');
  return msg;
}

export const MIN_YEAR = 1900;
export const MAX_YEAR = 9999;

/** MonthPickerDialog stepping: ↑/↓ ±1 month, PgUp/PgDn ±1 year. null = key not handled. */
export function pickerStep(key: string): number | null {
  switch (key) {
    case 'ArrowUp':
      return -1;
    case 'ArrowDown':
      return 1;
    case 'PageUp':
      return -12;
    case 'PageDown':
      return 12;
    default:
      return null;
  }
}

/** Step within 1900–9999; out of range keeps the current month. */
export function stepMonth(year: number, month: number, delta: number): { year: number; month: number } {
  const n = addMonths(year, month, delta);
  return n.year < MIN_YEAR || n.year > MAX_YEAR ? { year, month } : n;
}

/** Year field text → year, or null outside 1900–9999. */
export function parseYear(text: string): number | null {
  const s = text.trim();
  if (!/^\d{1,4}$/.test(s)) return null;
  const y = Number(s);
  return y >= MIN_YEAR && y <= MAX_YEAR ? y : null;
}

/** Selection after ↑/↓ in the table. */
export function moveSelection(ids: string[], current: string | null, delta: number): string | null {
  if (!ids.length) return null;
  const i = current ? ids.indexOf(current) : -1;
  if (i < 0) return delta > 0 ? ids[0] : ids[ids.length - 1];
  return ids[Math.max(0, Math.min(ids.length - 1, i + delta))];
}

/** Through the 5th the timesheet due is usually last month's. */
export const EARLY_EXPORT_DAYS = 5;

/** Last month, when Export is pressed on the current month early in it
 * (the 1st–5th) — the month to offer first. Null otherwise. */
export function earlyExportMonth(
  view: { year: number; month: number },
  today: Date,
): { year: number; month: number } | null {
  if (today.getDate() > EARLY_EXPORT_DAYS) return null;
  if (view.year !== today.getFullYear() || view.month !== today.getMonth() + 1) return null;
  return addMonths(view.year, view.month, -1);
}

export interface RangeExport {
  id: string;
  label: string;
  start: string;
  end: string;
  kind: 'xlsx' | 'csv';
}

/** The "More exports" presets for the viewed month: the month as CSV and
 * the whole year as CSV or a Simple workbook. */
export function rangeExports(view: { year: number; month: number }): RangeExport[] {
  const { year, month } = view;
  const mm = String(month).padStart(2, '0');
  const last = new Date(year, month, 0).getDate();
  return [
    { id: 'month-csv', label: t('{month} as CSV…', { month: upperFirst(monthLabel(year, month)) }), start: `${year}-${mm}-01`, end: `${year}-${mm}-${last}`, kind: 'csv' },
    { id: 'year-csv', label: t('All of {year} as CSV…', { year }), start: `${year}-01-01`, end: `${year}-12-31`, kind: 'csv' },
    { id: 'year-xlsx', label: t('All of {year} as one sheet…', { year }), start: `${year}-01-01`, end: `${year}-12-31`, kind: 'xlsx' },
  ];
}

// ── New / duplicate entry drafts ─────────────────────────────────

const pad2 = (n: number) => String(n).padStart(2, '0');

/** "HH:MM" plus whole minutes, wrapping past midnight. */
export function addMinutesToTime(t: string, minutes: number): string {
  const [h, m] = t.split(':').map(Number);
  const total = (((h * 60 + m + Math.round(minutes)) % 1440) + 1440) % 1440;
  return `${pad2(Math.floor(total / 60))}:${pad2(total % 60)}`;
}

/** Defaults of a new entry: Time Out = start + the Daily target (Settings),
 * so 7.5 h days get 09:00–16:30. An unusable target falls back to 8 h. */
export function newEntryDraft(o: { date: string; startTime: string; targetHours: number; job: string }): EntryDraft {
  const start = parseTimeInput(o.startTime);
  const target = o.targetHours;
  const hours = Number.isFinite(target) && target >= 1 && target < 24 ? target : 8;
  return {
    date: o.date,
    job_shift: o.job,
    time_in: o.startTime,
    time_out: start ? addMinutesToTime(start, hours * 60) : '',
  };
}

/** The first day after `iso` that has no entry in `taken` (ISO dates). */
export function nextFreeDate(iso: string, taken: Iterable<string>): string {
  const d = fromIsoDate(iso);
  if (!d) return iso;
  const used = new Set(taken);
  const day = (i: number) => toIsoDate(new Date(d.getFullYear(), d.getMonth(), d.getDate() + i));
  for (let i = 1; i <= 366; i++) if (!used.has(day(i))) return day(i);
  return day(1);
}

/** A copy of `e` without an id, on the next day that has no shift. A break
 *  the user typed comes along; an automatic one is worked out again. */
export function duplicateDraft(
  e: Pick<EntryRow, 'date' | 'job_shift' | 'time_in' | 'time_out'> & Partial<Pick<EntryRow, 'break_minutes' | 'break_auto'>>,
  takenDates: Iterable<string>,
): EntryDraft {
  return {
    date: nextFreeDate(e.date, takenDates),
    job_shift: e.job_shift,
    time_in: e.time_in,
    time_out: e.time_out,
    ...(e.break_minutes && !e.break_auto ? { break_minutes: e.break_minutes } : {}),
  };
}

/** True when the modal's fields differ from `init`, after normalising
 * ("9" = "09:00", "23.9.2026" = "2026-09-23", outer spaces ignored). */
export function draftChanged(init: EntryDraft, now: EntryDraft, today: Date = new Date()): boolean {
  const date = (s: string) => parseShiftDate(s, today) ?? s.trim();
  const time = (s: string) => parseTimeInput(s) ?? s.trim();
  return (
    date(now.date) !== date(init.date) ||
    now.job_shift.trim() !== init.job_shift.trim() ||
    time(now.time_in) !== time(init.time_in) ||
    time(now.time_out) !== time(init.time_out) ||
    (now.note ?? '').trim() !== (init.note ?? '').trim()
  );
}

/** Soft note under the modal's date: catches a typoed year, a future date,
 * or a date that saves outside the month on screen. Null = nothing to say. */
export function dateHint(iso: string | null, today: Date, view: { year: number; month: number }): string | null {
  const d = iso ? fromIsoDate(iso) : null;
  if (!d) return null;
  const midnight = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const days = Math.round((d.getTime() - midnight.getTime()) / 86_400_000);
  const years = Math.max(1, Math.abs(d.getFullYear() - midnight.getFullYear()));
  if (days > 366) {
    return tn(
      years,
      "That's 1 year from now. Time traveller? Check the year.",
      "That's {n} years from now. Time traveller? Check the year.",
    );
  }
  if (days < -366) return tn(years, "That's 1 year ago. Check the year.", "That's {n} years ago. Check the year.");
  const other = d.getFullYear() !== view.year || d.getMonth() + 1 !== view.month;
  const month = monthLabelIn(d.getFullYear(), d.getMonth() + 1);
  if (days > 0) return other ? t('Saves to {month}, which is in the future.', { month }) : t("That's in the future.");
  return other ? t('Saves to {month}.', { month }) : null;
}

/** The line under the modal's date: the day in full, or its weekday and what
 * dateHint says. 'Wednesday 30 December 2026', 'Wed 30 Dec: Saves to …'. A date
 * whose year was left out and isn't this year's gets the year in both. */
export function dateLine(typed: string, today: Date, view: { year: number; month: number }): { text: string; note: boolean } | null {
  const iso = parseShiftDate(typed, today);
  const d = iso ? fromIsoDate(iso) : null;
  if (!d) return null;
  const hint = dateHint(iso, today, view);
  if (!hint) return { text: strftime(d, '%A %d %B %Y'), note: false };
  return { text: `${weekdayDate(d, d.getFullYear() !== today.getFullYear())}: ${hint}`, note: true };
}

// ── Month summary, filter, copy as text ──────────────────────────

export interface MonthSummary {
  shifts: number;
  /** Distinct dates with a shift. */
  days: number;
  /** Average of the finished shifts; null when none is finished. */
  avgMinutes: number | null;
}

export function monthSummary(entries: EntryRow[]): MonthSummary {
  const closed = entries.filter((e) => e.minutes !== null);
  const sum = closed.reduce((a, e) => a + (e.minutes ?? 0), 0);
  return {
    shifts: entries.length,
    days: new Set(entries.map((e) => e.date)).size,
    avgMinutes: closed.length ? Math.round(sum / closed.length) : null,
  };
}

/** "12 shifts · 9 days · avg 7:12" ('' for none). */
export function summaryText(s: MonthSummary): string {
  if (!s.shifts) return '';
  const parts = [tn(s.shifts, '1 shift', '{n} shifts'), tn(s.days, '1 day', '{n} days')];
  if (s.avgMinutes !== null) parts.push(t('avg {time}', { time: formatHM(s.avgMinutes) }));
  return parts.join(' · ');
}

export interface EntryFilter {
  /** Exact job_shift, or null for every job. */
  job: string | null;
  /** Case-insensitive text in the date, job, times or note. */
  text: string;
}

export const NO_FILTER: EntryFilter = { job: null, text: '' };
export const isFiltering = (f: EntryFilter) => f.job !== null || f.text.trim() !== '';

/** Distinct job names in the month, most used first (ties A–Z). */
export function jobsInMonth(m: MonthData | null): string[] {
  const n = new Map<string, number>();
  for (const e of m?.entries ?? []) if (e.job_shift) n.set(e.job_shift, (n.get(e.job_shift) ?? 0) + 1);
  return [...n].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([j]) => j);
}

/** The month with only the matching rows; weeks and totals are recomputed
 * from them (each shift at its own pay rate, like list_month). */
export function filterMonth(m: MonthData, f: EntryFilter): MonthData {
  if (!isFiltering(f)) return m;
  const pay = (rows: EntryRow[]) =>
    earningsOf(
      rows.map((e) => ({ minutes: e.minutes ?? 0, rate: e.rate ?? m.pay_rate, extra: e.supplement_exact ?? e.supplement })),
    );
  const q = f.text.trim().toLowerCase();
  const entries = m.entries.filter((e) => {
    if (f.job !== null && e.job_shift !== f.job) return false;
    if (!q) return true;
    return [e.date, e.display_date, e.job_shift, e.time_in, e.time_out, e.note].some((s) => (s ?? '').toLowerCase().includes(q));
  });
  const byId = new Map(entries.map((e) => [e.id, e]));
  const weeks = m.weeks
    .map((w) => {
      const ids = w.entry_ids.filter((id) => byId.has(id));
      const minutes = ids.reduce((a, id) => a + (byId.get(id)?.minutes ?? 0), 0);
      return { ...w, entry_ids: ids, minutes, earnings: pay(ids.map((id) => byId.get(id)!)) };
    })
    .filter((w) => w.entry_ids.length);
  const total = entries.reduce((a, e) => a + (e.minutes ?? 0), 0);
  return { ...m, entries, weeks, total_minutes: total, earnings: pay(entries) };
}

/** The Hours cell's tooltip: "8h 00m on the clock, 30 min break" ('' without a break). */
export function breakTitle(e: Pick<EntryRow, 'gross_minutes' | 'break_minutes'>): string {
  if (!e.break_minutes || e.gross_minutes === null) return '';
  return t('{time} on the clock, {break} break', {
    time: formatDuration(e.gross_minutes),
    break: minutesText(e.break_minutes),
  });
}

/** The supplement mark's tooltip: "€123.00 earned: €120.00 at €20.00/h and
 *  €3.00 of supplements" ('' without any). */
export function supplementTitle(e: Pick<EntryRow, 'minutes' | 'rate' | 'supplement'>, payRate: number): string {
  if (!e.supplement || e.minutes === null) return '';
  const rate = e.rate ?? payRate;
  const base = (e.minutes / 60) * rate;
  return t('{total} earned: {base} at {rate} and {extra} of supplements', {
    total: formatMoney(base + e.supplement),
    base: formatMoney(base),
    rate: formatRate(rate),
    extra: formatMoney(e.supplement),
  });
}

/** What the filter is showing: the job, or the quoted search text. */
export function filterName(f: EntryFilter): string {
  if (f.job !== null) return f.job || t('no job');
  return `“${f.text.trim()}”`;
}

/** Footer label: "Total:" or, filtered, "Total (Sales):". */
export const filterTotalLabel = (f: EntryFilter) => (isFiltering(f) ? t('Total ({name}):', { name: filterName(f) }) : t('Total:'));

/** "Tue 23 Sep": the table's date without the year the month header already shows. */
export function shortDate(iso: string): string {
  const d = fromIsoDate(iso);
  return d ? strftime(d, '%a %d %b') : iso;
}

/** Saturday or Sunday. */
/** The public holiday's name on *iso* (list_month's `holidays`), or null. */
export function holidayOn(m: MonthData | null, iso: string): string | null {
  return m?.holidays?.[iso] ?? null;
}

/** The date cell's tooltip: the long date, plus the holiday when there is one. */
export function dateTitle(displayDate: string, holiday: string | null): string {
  return holiday ? t('{date} · {holiday} (public holiday)', { date: displayDate, holiday }) : displayDate;
}

export function isWeekend(iso: string): boolean {
  const d = fromIsoDate(iso);
  return !!d && (d.getDay() === 0 || d.getDay() === 6);
}

/** "Tue 23 Sep  Kitchen  09:00–17:00  8h 00m" (one shift as plain text),
 * then "  — note" when the shift has a note. */
export function entryAsText(e: EntryRow): string {
  const out = e.time_out ? e.time_out_display || e.time_out : '…';
  let dur = e.minutes === null ? '—' : formatDuration(e.minutes);
  if (e.minutes !== null && e.break_minutes) {
    dur = t('{time} ({break} break)', { time: dur, break: minutesText(e.break_minutes) });
  }
  const line = [shortDate(e.date), e.job_shift || '—', `${e.time_in}–${out}`, dur].join('  ');
  return e.note ? `${line}  — ${e.note}` : line;
}

/** What EntryModal hands back: the saved row and what undoes the save
 * (null when nothing was written, e.g. an unchanged edit). */
export interface SavedEntry {
  entry: EntryRow;
  undo: SaveUndo | null;
}

/** Toast text after a save: "Added the shift on Tue 23 Sep, 09:00–17:00." */
export function savedMessage(e: { date: string; time_in: string; time_out: string }, added: boolean): string {
  return t(added ? 'Added the shift {shift}.' : 'Changed the shift {shift}.', { shift: describeEntry(e) });
}

/** The month as plain text for a chat or an email: shifts, week totals and the total. */
export function monthAsText(m: MonthData, f: EntryFilter = NO_FILTER): string {
  const label = upperFirst(m.label);
  const lines = [isFiltering(f) ? `${label} (${filterName(f)})` : label];
  const weeks = new Map(m.weeks.map((w) => [w.key, w]));
  m.entries.forEach((e, i) => {
    lines.push(entryAsText(e));
    const next = m.entries[i + 1];
    const w = weeks.get(e.week_key);
    if (w && (!next || next.week_key !== e.week_key)) {
      const total = { n: w.week, time: formatDuration(w.minutes), money: formatMoney(w.earnings) };
      lines.push(`  ${t('Week {n}: {time} ({money})', total)}`);
    }
  });
  const s = summaryText(monthSummary(m.entries));
  const total = t('Total: {time} ({money})', { time: formatDuration(m.total_minutes), money: formatMoney(m.earnings) });
  lines.push(s ? `${total} · ${s}` : total);
  return lines.join('\n');
}

/** The ⚠ tooltip: "Overlaps Sales 09:00–17:00 on Tue 22 Sep. Both count on the timesheet." */
export function overlapText(others: OverlapRef[] | undefined): string {
  if (!others?.length) return t('Overlaps another entry. Both count on the timesheet.');
  const one = (o: OverlapRef) =>
    t('{job} {times} on {date}', {
      job: o.job_shift || '—',
      times: `${o.time_in}–${o.time_out || '…'}`,
      date: shortDate(o.date),
    });
  const names = others.slice(0, 3).map(one);
  if (others.length > 3) names.push(tn(others.length - 3, '1 more', '{n} more'));
  return t('Overlaps {shifts}. Both count on the timesheet.', { shifts: names.join(', ') });
}
