import {
  entryMinutes,
  formatDuration,
  formatHours,
  formatMoney,
  formatPercent,
  formatSpan,
  fromIsoDateTime,
  hhmm,
  isLongShift,
  isOvernight,
  parseTimeInput,
  strftime,
  toIsoDate,
  weekKey,
} from '../../lib/time';
import type { AbsenceKind, BreakRule, MonthData, WorkEntry } from '../../lib/api/types';
import { BREAK_RULE_DEFAULT, minutesText, timerBreak } from '../../lib/breaks';
import { holidayName } from '../../lib/holidays';
import { finnish, lowerFirst, t, tn } from '../../lib/i18n';

export const IDLE_TEXT = t('Press START (F5) to begin tracking');

/** Asks no one on sick leave to work. */
const DAY_OFF_LINE: Record<AbsenceKind, string> = {
  holiday: t('Holiday today. Working anyway?'),
  sick: t('Sick leave today. Get well soon.'),
  flex: t('Flex day today. Working anyway?'),
  other: t('Day off today. Working anyway?'),
};

/** The idle line under the ring: a greeting for the day and time, F5 hint
 *  kept. A public holiday goes before today's time off, which goes before
 *  the rest. */
export function idleGreeting(now: Date = new Date(), dayOff: AbsenceKind | null = null): string {
  const holiday = holidayName(now);
  if (holiday) {
    const name = finnish ? lowerFirst(holiday) : holiday; // the names are Finnish in both languages
    return `${t('{holiday} today. Working anyway?', { holiday: name })} ${IDLE_TEXT}`;
  }
  if (dayOff) return `${DAY_OFF_LINE[dayOff]} ${IDLE_TEXT}`;
  const day = now.getDay();
  if (day === 0 || day === 6) return `${t('Weekend shift?')} ${IDLE_TEXT}`;
  const h = now.getHours();
  if (h < 5) return `${t('Up late?')} ${IDLE_TEXT}`;
  // New Year's Eve is a working day in Finland, so it isn't a holiday here
  if (now.getMonth() === 11 && now.getDate() === 31) return `${t('Last shift of the year?')} ${IDLE_TEXT}`;
  if (day === 5 && h >= 12 && h < 18) return `${t('Friday afternoon. Almost there.')} ${IDLE_TEXT}`;
  if (h < 12) return `${t('Good morning.')} ${IDLE_TEXT}`;
  if (h < 18) return `${t('Good afternoon.')} ${IDLE_TEXT}`;
  return `${t('Good evening.')} ${IDLE_TEXT}`;
}

/** SVG ring geometry (viewBox units), shared with the fire layer. */
export const RING = { size: 240, r: 100, stroke: 14 } as const;
/** Radius of the inner disc holding the clock (viewBox units); the fire never draws inside it. */
export const RING_INNER = RING.r - RING.stroke / 2 - 9;

/** Fraction of the daily target done; > 1 in overtime. */
export function ringProgress(elapsedSeconds: number, targetHours: number): number {
  const target = Math.max(1, targetHours || 8) * 3600;
  return Math.max(0, elapsedSeconds) / target;
}

/** Up to *n* most recently worked jobs, newest first (by date, then start). */
export function recentJobs(entries: readonly WorkEntry[] | null | undefined, n = 4): string[] {
  const sorted = [...(entries ?? [])].sort((a, b) =>
    a.date === b.date ? b.time_in.localeCompare(a.time_in) : b.date.localeCompare(a.date),
  );
  const out: string[] = [];
  for (const e of sorted) {
    const job = (e.job_shift || '').trim();
    if (!job || job === '—' || out.includes(job)) continue;
    out.push(job);
    if (out.length >= n) break;
  }
  return out;
}

/** Minutes saved so far this ISO week, from the month already loaded. null
 *  when that month isn't the current one or the week began last month (its
 *  rows aren't loaded then, so the sum would come out short). */
export function weekMinutesSaved(month: MonthData | null | undefined, today: Date): number | null {
  if (!month || month.year !== today.getFullYear() || month.month !== today.getMonth() + 1) return null;
  const monday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - ((today.getDay() + 6) % 7));
  if (monday.getMonth() !== today.getMonth()) return null;
  const key = weekKey(today);
  return month.entries.reduce((sum, e) => sum + (e.week_key === key ? (e.minutes ?? 0) : 0), 0);
}

/** "This week 31h 20m of 40h" (the daily target × 5 days). */
export function weekText(minutes: number, targetHours: number): string {
  const week = Math.max(1, targetHours || 8) * 5;
  const done = formatDuration(Math.max(0, Math.floor(minutes)));
  return t('This week {done} of {target}', { done, target: formatHours(week) });
}

/** localStorage key: "1" when the start / job / week lines under the ring are
 *  shown; they're folded behind a ⋯ button otherwise. */
export const DETAILS_KEY = 'weleho.timerDetails';

/** Browser storage can be missing or throw (private mode, blocked site data). */
export function readDetailsOpen(): boolean {
  try {
    return localStorage.getItem(DETAILS_KEY) === '1';
  } catch {
    return false;
  }
}

export function writeDetailsOpen(open: boolean): void {
  try {
    if (open) localStorage.setItem(DETAILS_KEY, '1');
    else localStorage.removeItem(DETAILS_KEY);
  } catch {
    // blocked storage: the choice lasts until the app reloads
  }
}

/** Hours past the daily target before the "Still working?" banner shows. */
export const STILL_WORKING_AFTER_H = 2;

/** True once a running shift is STILL_WORKING_AFTER_H past the daily target. */
export function stillWorkingDue(elapsedSeconds: number, targetHours: number): boolean {
  const hours = Math.max(1, targetHours || 8);
  return elapsedSeconds >= (hours + STILL_WORKING_AFTER_H) * 3600;
}

/** Banner text: "10h 05m on the clock, 2h 05m past your 8h target." */
export function stillWorkingText(elapsedSeconds: number, targetHours: number): string {
  const hours = Math.max(1, targetHours || 8);
  const mins = Math.floor(Math.max(0, elapsedSeconds) / 60);
  return t('{clock} on the clock, {over} past your {target} target.', {
    clock: formatDuration(mins),
    over: formatDuration(Math.max(0, mins - hours * 60)),
    target: formatHours(hours),
  });
}

/** Line under the running clock: "62% of 8h · done 16:30" while short of the
 *  daily target, then "8h reached" and "0h 45m over 8h" past it. No finish
 *  time while paused: it would only slide. */
export function targetText(elapsedSeconds: number, targetHours: number, now: number = Date.now(), paused = false): string {
  const hours = Math.max(1, targetHours || 8);
  const left = hours * 3600 - Math.max(0, elapsedSeconds);
  const target = formatHours(hours);
  if (left > 0) {
    const pct = formatPercent(Math.floor(ringProgress(elapsedSeconds, hours) * 100));
    if (paused) return t('{pct} of {target}', { pct, target });
    return t('{pct} of {target} · done {time}', { pct, target, time: hhmm(new Date(now + left * 1000)) });
  }
  const over = Math.floor(-left / 60);
  return over < 1 ? t('{target} reached', { target }) : t('{over} over {target}', { over: formatDuration(over), target });
}

// violet → cyan → teal (target reached) → lime → amber (double target)
const HUE_STOPS: [number, number][] = [
  [0, 265],
  [0.5, 195],
  [1, 165],
  [1.5, 95],
  [2, 32],
];

/** Halo / ring hue for a progress fraction. */
export function haloHue(progress: number): number {
  const p = Math.max(0, progress);
  if (p >= HUE_STOPS[HUE_STOPS.length - 1][0]) return HUE_STOPS[HUE_STOPS.length - 1][1];
  for (let i = 1; i < HUE_STOPS.length; i++) {
    const [p1, h1] = HUE_STOPS[i];
    if (p <= p1) {
      const [p0, h0] = HUE_STOPS[i - 1];
      return Math.round(h0 + ((p - p0) / (p1 - p0)) * (h1 - h0));
    }
  }
  return HUE_STOPS[0][1];
}

/** Overtime cap of fireIntensity; same as MAX_INTENSITY in fx/fire/fireSim (not imported: keeps the fx chunk lazy). */
const FIRE_MAX = 1.6;

/** Lulz fire strength: 0.45 at the start, 1 at the target (sqrt curve, ≈0.64 after 1 h of 8),
 *  then +0.6 per target length of overtime up to 1.6. */
export function fireIntensity(elapsedSeconds: number, targetHours: number): number {
  const p = ringProgress(elapsedSeconds, targetHours);
  if (!(p > 0)) return 0.45;
  if (p <= 1) return 0.45 + 0.55 * Math.sqrt(p);
  return Math.min(FIRE_MAX, 1 + (p - 1) * 0.6);
}

export type FireBadge = { emoji: string; text: string } | null;

/** "🔥 on fire" streak badge for Lulz mode. */
export function fireBadge(running: boolean, elapsedSeconds: number, targetHours: number): FireBadge {
  if (!running) return null;
  const p = ringProgress(elapsedSeconds, targetHours);
  if (elapsedSeconds < 15 * 60) return { emoji: '🔥', text: t('warming up') };
  if (p < 1) return { emoji: '🔥', text: t('on fire') };
  if (p < 1.25) return { emoji: '🔥🔥', text: t('unstoppable') };
  return { emoji: '☄️', text: t('inferno') };
}

/** "Started 09:12 (yesterday)" — v1.3 TimerPanel._running_text, without the job. */
export function startedText(startIso: string | null, now: Date = new Date()): string {
  const start = startIso ? fromIsoDateTime(startIso) : null;
  if (!start) return t('Started —');
  const time = hhmm(start);
  const a = Date.UTC(start.getFullYear(), start.getMonth(), start.getDate());
  const b = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  const days = Math.round((b - a) / 86_400_000);
  if (days === 1) return t('Started {time} (yesterday)', { time });
  if (days) return t('Started {time} ({day})', { time, day: strftime(start, '%a %d %b') });
  return t('Started {time}', { time });
}

/** Full v1.3 status line: "Started 09:12 (yesterday)  ·  Support  ·  running…". */
export function runningText(startIso: string | null, job: string, now: Date = new Date()): string {
  return `${startedText(startIso, now)}  ·  ${job || '—'}  ·  ${t('running…')}`;
}

/** "Paused since 11:30", with the weekday when that wasn't today. */
export function pausedText(sinceMs: number, now: Date = new Date()): string {
  const d = new Date(sinceMs);
  const time = toIsoDate(d) === toIsoDate(now) ? hhmm(d) : `${strftime(d, '%a')} ${hhmm(d)}`;
  return t('Paused since {time}', { time });
}

/** Elapsed seconds → 'HH:MM:SS' split into glyphs for the rolling clock. */
export function clockGlyphs(seconds: number): string[] {
  const s = Math.max(0, Math.floor(seconds));
  const h = Math.floor(s / 3600);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(h)}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}`.split('');
}

/** Spoken form for screen readers: "2 hours 5 minutes". */
export function spokenDuration(seconds: number): string {
  const m = Math.floor(Math.max(0, seconds) / 60);
  const h = Math.floor(m / 60);
  const mm = m % 60;
  const parts: string[] = [];
  if (h) parts.push(tn(h, '{n} hour', '{n} hours'));
  parts.push(tn(mm, '{n} minute', '{n} minutes'));
  return parts.join(' ');
}

/** Hour tick angles (degrees from 12 o'clock) for a target of n hours. */
export function hourTicks(targetHours: number): number[] {
  const n = Math.min(24, Math.max(1, Math.round(targetHours || 8)));
  return Array.from({ length: n }, (_, i) => (360 * i) / n);
}

/** Point on the ring for a progress fraction (0 = top, clockwise), viewBox units. */
export function ringPoint(progress: number, r: number = RING.r, size: number = RING.size): { x: number; y: number } {
  const a = (progress % 1) * Math.PI * 2 - Math.PI / 2;
  return { x: size / 2 + r * Math.cos(a), y: size / 2 + r * Math.sin(a) };
}

/** Recovery dialog date line: 'Tue 2026-09-23'. */
export function recoveryDate(startIso: string): string {
  const d = fromIsoDateTime(startIso);
  if (!d) return startIso;
  return finnish ? strftime(d, '%a %d %b %Y') : `${strftime(d, '%a')} ${toIsoDate(d)}`;
}

/** '3h 07m' like the v1.3 recovery dialog (hours uncapped). */
export function elapsedHM(fromMs: number, nowMs: number = Date.now()): string {
  return formatDuration((nowMs - fromMs) / 60_000);
}

/** Toast after a saved shift: 'Shift saved — 8h 00m · €160.00 earned' (pay
 *  only with a pay rate set). With `fun` (Lulz on) the pay gets a fun
 *  equivalent: '… earned. That's about 2 concert tickets'. `minutes` are
 *  the paid ones, without the break; `supplement` is in euros. */
export function savedToastText(
  minutes: number | null | undefined,
  payRate: number,
  fun = false,
  breakMinutes = 0,
  supplement = 0,
): string {
  if (minutes == null) return t('Shift saved');
  const eur = (minutes / 60) * payRate + supplement;
  const time = formatDuration(minutes);
  const saved =
    breakMinutes > 0
      ? t('Shift saved — {time} after a {break} break', { time, break: minutesText(breakMinutes) })
      : t('Shift saved — {time}', { time });
  const pay = payRate > 0 ? ` · ${t('{pay} earned', { pay: formatMoney(eur) })}` : '';
  const extra = fun && payRate > 0 ? earningsEquivalent(eur) : null;
  return `${saved}${pay}${extra ? `. ${extra}` : ''}`;
}

/** "5 hours ago" / "2 days ago" for how long an unfinished shift has sat. */
export function sinceText(minutes: number): string {
  const h = Math.floor(Math.max(0, minutes) / 60);
  if (h < 1) return t('less than an hour ago');
  if (h < 48) return tn(h, '1 hour ago', '{n} hours ago');
  return t('{n} days ago', { n: Math.floor(h / 24) });
}

/** Hint beside the recovery end time: length and pay, '(+1 day)' past
 *  midnight, a warning for nothing or an unusually long shift. `pausedOf` is
 *  the paused time of the shift when it's saved as that many minutes long,
 *  `supplementOf` the euros the supplements add to it. */
export function recoveryEndNote(
  timeIn: string,
  end: string,
  payRate: number,
  rule: BreakRule = BREAK_RULE_DEFAULT,
  pausedOf: (minutes: number) => number = () => 0,
  supplementOf: (end: string, breakMinutes: number) => number = () => 0,
): { text: string; tone: 'muted' | 'warning' } | null {
  const timeOut = parseTimeInput(end);
  if (!timeOut) return null;
  const minutes = entryMinutes(timeIn, timeOut);
  if (minutes === 0) return { text: t('Must be after the start ({time})', { time: timeIn }), tone: 'warning' };
  const brk = timerBreak(minutes, pausedOf(minutes), rule).break_minutes;
  const paid = minutes - brk;
  const eur = (paid / 60) * (payRate || 0) + supplementOf(timeOut, brk);
  const time = formatDuration(paid);
  const length = brk ? t('{time} after a {break} break', { time, break: minutesText(brk) }) : time;
  let text = `${length} · ${formatMoney(eur)}`;
  if (isOvernight(timeIn, timeOut)) text += ` (${t('+1 day')})`;
  if (isLongShift(minutes)) return { text: `${text} — ${t('unusually long')}`, tone: 'warning' };
  return { text, tone: 'muted' };
}

// ── Start dial: drag the idle ring to back-date the start ─────────────────────

/** Furthest the dial can back-date a start (a later HH:MM would mean tomorrow). */
export const DIAL_MAX_MIN = 23 * 60 + 55;
export const DIAL_STEP_MIN = 5;
/** A picked start falls back to the live clock after this long untouched. */
export const DIAL_RESET_MS = 30_000;
const MIN_MS = 60_000;

/** Pointer position → ring fraction 0…1 (0 = 12 o'clock, clockwise). */
export function pointerFraction(x: number, y: number, cx: number, cy: number): number {
  const a = Math.atan2(x - cx, cy - y) / (Math.PI * 2);
  return a < 0 ? a + 1 : a;
}

/** A press this many laps past either end of the dial counts as that end, so
 *  grabbing the knob at "now" a hair clockwise of 12 doesn't wind a lap back. */
const STOP_GRAB_LAPS = 0.1;

/** Turn a raw 0…1 angle into laps continuing from `prev`, so dragging past
 *  12 o'clock keeps counting instead of jumping back to zero. At either end
 *  the dial is a stop: it stays put until the pointer comes back near it.
 *  `fresh` (a new press) jumps to the nearest in-range lap instead. */
export function unwrapLaps(prev: number, raw: number, maxLaps: number, fresh = false): number {
  if (fresh) {
    let best = NaN;
    for (let v = raw - 1; v <= maxLaps + STOP_GRAB_LAPS; v += 1) {
      if (v < -STOP_GRAB_LAPS) continue;
      const c = Math.min(maxLaps, Math.max(0, v));
      if (Number.isNaN(best) || Math.abs(c - prev) < Math.abs(best - prev)) best = c;
    }
    return Number.isNaN(best) ? Math.min(raw, maxLaps) : best;
  }
  const v = Math.round(prev - raw) + raw;
  if ((prev <= 0 || prev >= maxLaps) && Math.abs(v - prev) > 0.25) return prev;
  return Math.min(maxLaps, Math.max(0, v));
}

/** Where Python puts an HH:MM start (utils.resolve_start_time): today, or
 *  yesterday when that is later than now. */
function resolveWall(ms: number, nowMs: number): number {
  const p = new Date(ms);
  const d = new Date(nowMs);
  d.setHours(p.getHours(), p.getMinutes(), 0, 0);
  if (d.getTime() > nowMs) d.setDate(d.getDate() - 1);
  return d.getTime();
}

/** Clamp a picked start onto the 5-minute grid, within the dial's range.
 *  null means "now" (the live clock). */
export function snapStart(ms: number, nowMs: number): number | null {
  const step = DIAL_STEP_MIN * MIN_MS;
  const snapped = Math.round(ms / step) * step;
  if (snapped >= nowMs - MIN_MS / 2) return null;
  const earliest = Math.ceil((nowMs - DIAL_MAX_MIN * MIN_MS) / step) * step;
  // only offer starts the HH:MM sent to Python lands on exactly (around DST
  // changes the clock and real elapsed time disagree by an hour)
  let v = Math.max(earliest, snapped);
  while (resolveWall(v, nowMs) !== v) {
    v += step;
    if (v >= nowMs - MIN_MS / 2) return null;
  }
  return v;
}

/** Step the picked start by `deltaMin` (negative = earlier). */
export function nudgeStart(picked: number | null, deltaMin: number, nowMs: number): number | null {
  if (picked == null) {
    if (deltaMin >= 0) return null;
    // first step back from "now" lands on the previous 5-minute mark
    const step = DIAL_STEP_MIN * MIN_MS;
    const prev = Math.floor((nowMs - MIN_MS / 2 - 1) / step) * step;
    return snapStart(prev + (deltaMin + DIAL_STEP_MIN) * MIN_MS, nowMs);
  }
  return snapStart(picked + deltaMin * MIN_MS, nowMs);
}

/** Start time for a dial position given as ring laps of the daily target. */
export function startFromLaps(laps: number, targetHours: number, nowMs: number): number | null {
  const target = Math.max(1, targetHours || 8) * 60;
  return snapStart(nowMs - laps * target * MIN_MS, nowMs);
}

/** 'yesterday' when the picked start is on an earlier calendar day than now. */
export function dialDay(pickedMs: number, nowMs: number): '' | 'yesterday' {
  return toIsoDate(new Date(pickedMs)) === toIsoDate(new Date(nowMs)) ? '' : 'yesterday';
}

/** "1h 15m ago" / "25m ago" for a picked start. */
export function agoText(pickedMs: number, nowMs: number): string {
  return t('{time} ago', { time: formatSpan((nowMs - pickedMs) / MIN_MS) });
}

/** #124: what the money earned so far would buy, biggest thing that fits once:
 *  'That's about 3 coffees'. null below one coffee (or a NaN/negative amount). */
const EQUIVALENTS = [
  { price: 250, text: (n: number) => tn(n, "That's about 1 weekend at a mökki", "That's about {n} weekends at a mökki") },
  { price: 60, text: (n: number) => tn(n, "That's about 1 concert ticket", "That's about {n} concert tickets") },
  { price: 13, text: (n: number) => tn(n, "That's about 1 lunch buffet", "That's about {n} lunch buffets") },
  { price: 3.5, text: (n: number) => tn(n, "That's about 1 coffee", "That's about {n} coffees") },
];

export function earningsEquivalent(eur: number): string | null {
  if (!Number.isFinite(eur)) return null;
  const item = EQUIVALENTS.find((e) => eur >= e.price);
  return item ? item.text(Math.floor(eur / item.price)) : null;
}
