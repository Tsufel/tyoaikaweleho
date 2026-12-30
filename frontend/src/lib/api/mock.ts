// In-memory Api for `npm run dev` in a plain browser (never used inside WebView2).
// Query flags: ?mock forces it; &failsave makes every save fail (save_failed);
// &recovery=<hours> leaves an unfinished shift; &running=<hours> starts with a
// running shift; &changelog shows the changelog; &update emits update:available;
// &empty starts with no shifts; &dlc installs the OCR DLC (&dlc=source: as when run from source); &lulz turns Lulz on;
// &sound turns Lulz sound on; &glass turns Liquid glass on; &glassdebug (DEV only)
// replaces every liquid-glass lens map with a hard left/right split.
// &achnew skips the achievements first-run summary so each unlock animates.
// &pet=familiar|wizard turns the Timer card pet on; &nopethint hides the
// one-time pet offer shown while it is off.
// &round turns Settings → Round shift times on (nearest 30 min).
// &breaks turns Settings → Automatic break on (30 min from 6 h).
// &timeoff adds some time off, past and future; &dayoff=holiday|sick|flex|other
// makes today a day off; &balance turns Settings → Time balance on.
// &raise makes the pay rate go up on the first of this month.
// &supplements adds an evening and a Sunday rule to Settings → Supplements.
// &paused starts with a paused shift (&running's, or a 3.5 h one); together with
// &recovery it's the unfinished shift that was paused.
// &certfail makes update checks and installs fail as on a PC missing GitHub's root.
// window.__welehoMock exposes the same switches at runtime.

import { finnish } from '../i18n';
import { emitEvent } from './events';
import type {
  Absence,
  AbsenceRow,
  Api,
  Appearance,
  BackupInfo,
  BackupKind,
  ConfirmAnswer,
  ConfirmKind,
  ConfirmList,
  ConfirmOption,
  ConfirmRequest,
  DlcStatus,
  EntryRow,
  EventMap,
  EventName,
  Granularity,
  JobShift,
  MonthData,
  OcrRow,
  Pause,
  PayRateRow,
  Recovery,
  RoundedSave,
  Settings,
  SettingsDraft,
  StatsBucket,
  Supplement,
  TimerState,
  PetSkinId,
  UiPrefs,
  WorkEntry,
} from './types';
import {
  LONG_SHIFT_MINUTES,
  MIN_SHIFT_SECONDS,
  describeEntry,
  entryMinutes,
  formatDuration,
  fromIsoDate,
  hhmm,
  isOvernight,
  isoWeek,
  monthLabel,
  MONTHS_SHORT,
  parseDateInput,
  parseShiftDate,
  PAY_RATE_MAX,
  parsePayRate,
  parseTimeInput,
  resolveStartTime,
  startTimeNeedsConfirm,
  strftime,
  toIsoDate,
  toIsoDateTime,
  weekKey,
} from '../time';
import { holidaysInMonth } from '../holidays';
import { balanceDefault, balanceProblem, summarizeBalance } from '../balance';
import { ABSENCE_DAYS_MAX, ABSENCE_KINDS, addDays, datesError, dayOff, daysOff, overlapping, takenText, workdaysOf } from '../absences';
import { JOB_SHIFT_MAX, sameShift } from '../jobShifts';
import { missingDays } from '../missing';
import { ACHIEVEMENT_IDS, evaluateAchievements, petStats, withSeen } from './mockAchievements';
import { computeRecords } from './mockRecords';
import { ZOOM_LEVELS } from '../zoom';
import { roundShift, ROUND_MODES, ROUND_STEPS } from '../rounding';
import { breakByRule, breakRuleError, roundPause, timerBreak, type ShiftBreak } from '../breaks';
import { REMINDERS_DEFAULT, remindersError } from '../reminders';
import { openPause, pausedMs } from '../pauses';
import { earningsOf, money, PAY_RATES_MAX, PAY_RATES_START, rateOn, withRateFrom } from '../pay';
import { BAD_NAME, cleanName, cleanSupplement, supplementOf, supplementsError } from '../supplements';

/** storage.PET_SKINS */
const PET_SKIN_IDS: readonly PetSkinId[] = ['classic', 'cosmic', 'neon', 'gilded', 'legend'];

const VERSION = '2.0.1';
const CERT_FAIL =
  "GitHub's security certificate could not be verified, so the connection was stopped.\n\n" +
  'Antivirus HTTPS scanning, a network proxy or a wrong date and time on this PC can cause this.';
const DLC_BUILT_IN =
  "The Image OCR DLC is part of the source folder here, so it can't be installed or removed from the app.";
const DEFAULT_SHIFTS = ['Sales', 'Support', 'Warehouse', 'Sales/Support', 'Training', 'Onboarding'];
const HOUR = 3_600_000;

interface Session {
  start: Date;
  job: string;
  pauses: Pause[];
}

/** While paused, "now" on the clock is when the pause began (never before the start). */
function clockEnd(s: Session, now = new Date()): Date {
  const since = openPause({ running: true, pauses: s.pauses });
  return since !== null && since < now.getTime() ? new Date(Math.max(since, s.start.getTime())) : now;
}

/** The paused time up to `end`, to the nearest minute. */
function pausedMinutes(s: Session, end: Date): number {
  return Math.round(pausedMs(s.pauses, s.start.getTime(), end.getTime()) / 60000);
}

/** The moment a shift `minutes` long on the clock ends. */
function endAfter({ start: d }: Session, minutes: number): Date {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate(), d.getHours(), d.getMinutes() + minutes);
}

export interface MockControls {
  failSave: boolean;
  /** Leave an unfinished shift started `hoursAgo` (shown on next bootstrap). */
  setRecovery(hoursAgo: number | null): void;
  /** Start a running shift `hoursAgo` (e.g. 25 → over_24h flow). */
  setRunning(hoursAgo: number | null): void;
  emit<N extends EventName>(name: N, payload: EventMap[N]): void;
  entries(): WorkEntry[];
}

declare global {
  interface Window {
    __welehoMock?: MockControls;
  }
}

// ── helpers ──────────────────────────────────────────────────────

const pad2 = (n: number) => String(n).padStart(2, '0');
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const latency = () => wait(40 + Math.random() * 120);

function rng(seed: number) {
  return () => {
    seed |= 0;
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function answerFor<K extends ConfirmKind>(list: ConfirmList | undefined, kind: K): ConfirmAnswer<K> | undefined {
  const all = (list ?? []).filter((a) => a.kind === kind);
  return all[all.length - 1] as ConfirmAnswer<K> | undefined;
}

/** An answer carrying a token other than *token* (results.answer → Stale). */
function staleAnswer(list: ConfirmList | undefined, token: string): boolean {
  return (list ?? []).some((a) => a.token !== undefined && a.token !== token);
}

/** Whole clock minutes from start to end (controller._wall_minutes). */
function wallMinutes(start: Date, end: Date): number {
  const floor = (d: Date) => Math.floor(d.getTime() / 60000);
  return Math.max(0, floor(end) - floor(start));
}

function needs<K extends ConfirmKind>(req: ConfirmRequest<K>): any {
  return { ok: false, status: 'needs_confirm', confirm: req };
}
const okR = (status: 'ok' | 'saved' | 'discarded' | 'cancelled', payload: object = {}, message?: string): any => ({
  ok: true,
  status,
  ...(message ? { message } : {}),
  ...payload,
});
const err = (code: string, message: string, payload: object = {}): any => ({
  ok: false,
  status: 'error',
  message,
  error: { code, message },
  ...payload,
});
const invalid = (field: string, message: string, payload: object = {}): any => ({
  ok: false,
  status: 'invalid',
  field,
  message,
  ...payload,
});

/** [start, end) in epoch minutes for a closed entry, else null. */
function spanOf(e: WorkEntry): [number, number] | null {
  if (!e.date || !e.time_in || !e.time_out) return null;
  const d = fromIsoDate(e.date);
  if (!d) return null;
  const [h, m] = e.time_in.split(':').map(Number);
  // UTC day base: every day is 1440 min, as in Python's naive datetimes (no DST)
  const start = Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / 60000 + h * 60 + m;
  return [start, start + entryMinutes(e.time_in, e.time_out)];
}

/** Entries in `others` (not `e` itself) overlapping `e` by a minute or more. */
function overlapsOf(e: WorkEntry, others: WorkEntry[]): WorkEntry[] {
  const a = spanOf(e);
  if (!a || a[0] === a[1]) return [];
  return others.filter((o) => {
    if (o === e || (e.id ? o.id === e.id : JSON.stringify(o) === JSON.stringify(e))) return false;
    const b = spanOf(o);
    return !!b && b[0] !== b[1] && b[0] < a[1] && a[0] < b[1];
  });
}

/** utils.net_minutes: the clock time without the break. */
const netMinutes = (e: WorkEntry) => Math.max(0, entryMinutes(e.time_in, e.time_out) - (e.break_minutes ?? 0));

/** results.entry_row, without the rate and the supplement */
function toRow(e: WorkEntry): EntryRow {
  const d = fromIsoDate(e.date) ?? new Date();
  const has = !!e.time_out;
  const overnight = has && isOvernight(e.time_in, e.time_out);
  return {
    ...e,
    note: e.note ?? '',
    minutes: has ? netMinutes(e) : null,
    gross_minutes: has ? entryMinutes(e.time_in, e.time_out) : null,
    break_minutes: e.break_minutes ?? 0,
    break_auto: !!e.break_auto,
    rate: null,
    supplement: 0,
    overnight,
    display_date: strftime(d, '%a %d %b %Y'),
    time_out_display: overnight ? `${e.time_out} +1` : e.time_out,
    week_key: weekKey(d),
  };
}

/** controller._fingerprint: the undo / delete token of an entry. */
const fingerprint = (e: WorkEntry) =>
  [e.id, e.date, e.job_shift, e.time_in, e.time_out, e.note ?? '', e.break_minutes ?? 0, !!e.break_auto].join('|');

/** WorkEntry.to_dict: the break is stored only when there is one. */
function withBreak(e: WorkEntry, b: ShiftBreak): WorkEntry {
  const { break_minutes: _m, break_auto: _a, paused_minutes: _p, ...rest } = e;
  return {
    ...rest,
    ...(b.break_minutes ? { break_minutes: b.break_minutes } : {}),
    ...(b.break_auto ? { break_auto: true } : {}),
    ...(b.paused_minutes ? { paused_minutes: b.paused_minutes } : {}),
  };
}
const breakOf = (e: WorkEntry): ShiftBreak => ({
  break_minutes: e.break_minutes ?? 0,
  break_auto: !!e.break_auto,
  paused_minutes: e.paused_minutes,
});

/** storage._pay_rates_error */
function validRates(rows: unknown): rows is PayRateRow[] {
  return (
    Array.isArray(rows) &&
    rows.length >= 1 &&
    rows.length <= PAY_RATES_MAX &&
    rows.every(
      (r, i) =>
        !!r &&
        typeof r === 'object' &&
        Object.keys(r).sort().join() === 'from,rate' &&
        typeof r.from === 'string' &&
        !!fromIsoDate(r.from) &&
        Number.isFinite(r.rate) &&
        r.rate > 0 &&
        r.rate <= PAY_RATE_MAX &&
        (i === 0 || rows[i - 1].from < r.from),
    )
  );
}

/** storage.clean_note on a note already made one line (cleanName); null = fine. */
function noteProblem(note: string): string | null {
  if (BAD_NAME.test(note)) return "Notes can't contain control characters.";
  return [...note].length > 200 ? 'Notes can be at most 200 characters.' : null;
}

/** storage.clean_job_shift, and a name is needed; null = fine. */
function jobShiftProblem(name: string): string | null {
  if (BAD_NAME.test(name)) return "Shift names can't contain line breaks, tabs or other control characters.";
  const length = [...cleanName(name)].length;
  if (length > JOB_SHIFT_MAX) return `Shift names can be at most ${JOB_SHIFT_MAX} characters.`;
  return length ? null : 'Enter a shift name.';
}

/** storage.is_absence, and a note that can be saved */
function isAbsence(a: any): a is Absence {
  return (
    !!a &&
    typeof a === 'object' &&
    typeof a.id === 'string' &&
    !!a.id &&
    ABSENCE_KINDS.some((k) => k.kind === a.kind) &&
    [a.from, a.to].every((d) => typeof d === 'string' && d.length === 10 && !!fromIsoDate(d)) &&
    a.from <= a.to &&
    a.to <= toIsoDate(addDays(fromIsoDate(a.from)!, ABSENCE_DAYS_MAX - 1)) &&
    (a.note == null || (typeof a.note === 'string' && !noteProblem(cleanName(a.note))))
  );
}

const sortEntries = (a: WorkEntry, b: WorkEntry) =>
  a.date === b.date ? a.time_in.localeCompare(b.time_in) : a.date.localeCompare(b.date);

/** ?supplements */
const MOCK_SUPPLEMENTS: Supplement[] = [
  { name: 'Evening', days: [0, 1, 2, 3, 4], from: '18:00', to: '22:00', unit: 'eur', amount: 1.5, since: '2026-01-01', until: null },
  { name: 'Sunday', days: [6, 7], from: '00:00', to: '00:00', unit: 'percent', amount: 100, since: '2026-01-01', until: null },
];

function seedEntries(today: Date): WorkEntry[] {
  const rand = rng(20260929);
  const out: WorkEntry[] = [];
  const first = new Date(today.getFullYear(), today.getMonth() - 2, 1);
  let n = 0;
  for (let d = new Date(first); d < today; d.setDate(d.getDate() + 1)) {
    const wd = (d.getDay() + 6) % 7;
    const workday = wd < 5 ? rand() < 0.8 : rand() < 0.12;
    if (!workday) continue;
    const startSlot = 14 + Math.floor(rand() * 6); // 07:00–09:30
    const startMin = startSlot * 30 + (rand() < 0.3 ? 15 : 0);
    let len = 300 + Math.floor(rand() * 9) * 30; // 5h–9h
    if (rand() < 0.04) len = 15 * 60; // the odd very long shift
    const evening = rand() < 0.06;
    const s = evening ? 18 * 60 + Math.floor(rand() * 4) * 30 : startMin;
    const e = (s + len) % (24 * 60);
    const time_in = `${pad2(Math.floor(s / 60))}:${pad2(s % 60)}`;
    const time_out = `${pad2(Math.floor(e / 60))}:${pad2(e % 60)}`;
    out.push({
      id: `m${++n}`,
      date: toIsoDate(d),
      job_shift: DEFAULT_SHIFTS[Math.floor(rand() * rand() * DEFAULT_SHIFTS.length)],
      time_in,
      time_out,
    });
  }
  // one shift with no end (excluded from totals)
  if (out.length > 3) out[out.length - 3] = { ...out[out.length - 3], time_out: '' };
  return out;
}

/** ?timeoff: a sick day last month, a winter week and next summer's holiday;
 *  ?dayoff: today. */
function seedAbsences(today: Date, q: URLSearchParams): Absence[] {
  const y = today.getFullYear();
  const day = (n: number) => toIsoDate(new Date(y, today.getMonth(), today.getDate() + n));
  const out: Absence[] = [];
  if (q.has('timeoff')) {
    out.push(
      { id: 'off1', from: day(-34), to: day(-33), kind: 'sick', note: '' },
      { id: 'off2', from: day(20), to: day(24), kind: 'holiday', note: 'Lapland' },
      { id: 'off3', from: `${y + 1}-07-05`, to: `${y + 1}-07-30`, kind: 'holiday', note: '' },
    );
  }
  if (q.has('dayoff')) {
    const kind = ABSENCE_KINDS.find((k) => k.kind === q.get('dayoff'))?.kind ?? 'holiday';
    out.push({ id: 'off0', from: day(0), to: day(0), kind, note: '' });
  }
  return out;
}

// ── factory ──────────────────────────────────────────────────────

export function createMockApi(): Api {
  const q = new URLSearchParams(typeof location !== 'undefined' ? location.search : '');
  const today = new Date();
  let entries: WorkEntry[] = q.has('empty') ? [] : seedEntries(today);
  let lastExport: string | null = null;
  let errorLogCopy: string | null = null;
  // ?empty: a fresh install with no error.log yet
  const mockErrorLog = () =>
    q.has('empty')
      ? { exists: false, size: 0, entries: 0, last_at: null }
      : { exists: true, size: 3412, entries: 2, last_at: `${toIsoDate(new Date(today.getTime() - 86400000))}T14:32:05` };
  let nextId = entries.length + 1;
  /** shifts.txt and data.json's hidden_shifts */
  let shifts = [...DEFAULT_SHIFTS];
  let hiddenShifts: string[] = [];
  /** No default stored (never set, or hidden since): the first visible shift is it. */
  let defaultUnset = q.has('empty');
  let absences: Absence[] = seedAbsences(today, q);
  let settings: Settings = {
    appearance: 'System',
    default_start_time: '09:30',
    pay_rate: 20,
    pay_rate_text: '20',
    default_job_shift: 'Sales',
    export_format: 'Simple',
    export_include_pay: false,
    export_include_names: false,
    employee_name: '',
    manager_name: '',
    rounding: { enabled: q.has('round'), mode: 'nearest', step: 30 },
    // ?raise: a raise from the first of this month
    pay_rates: [
      { from: PAY_RATES_START, rate: q.has('raise') ? 18.5 : 20 },
      ...(q.has('raise') ? [{ from: toIsoDate(new Date(today.getFullYear(), today.getMonth(), 1)), rate: 20 }] : []),
    ],
    break_rule: { enabled: q.has('breaks'), min_shift_minutes: 360, deduct_minutes: 30 },
    reminders: { ...REMINDERS_DEFAULT },
    autostart: { available: true, on: false },
    balance: q.has('balance')
      ? { ...balanceDefault(today), enabled: true, from: toIsoDate(new Date(today.getFullYear(), today.getMonth() - 2, 1)), opening_minutes: 195 }
      : balanceDefault(today),
    supplements: q.has('supplements') ? MOCK_SUPPLEMENTS : [],
    ui_prefs: {
      lulz: q.has('lulz'),
      reduce_effects: false,
      lulz_sound: q.has('sound'),
      liquid_glass: q.has('glass'),
      target_hours: 8,
      pet: q.get('pet') === 'wizard' ? 'wizard' : q.get('pet') === 'familiar' ? 'familiar' : 'off',
      pet_name: '',
      pet_hint_seen: q.has('nopethint'),
      // &skin=neon: start in that look (still drawn classic below its level)
      pet_skin: (PET_SKIN_IDS as readonly string[]).includes(q.get('skin') ?? '') ? (q.get('skin') as PetSkinId) : 'classic',
      // &zoom=120: start at that UI zoom
      zoom: ZOOM_LEVELS.includes(Number(q.get('zoom'))) ? Number(q.get('zoom')) : 100,
      tray_icon: true,
      close_to_tray: false,
      tray_told: false,
      // &lang=fi: the page's own language, as webapp/app.py opens it
      language: q.get('lang') === 'fi' ? 'fi' : 'en',
    },
  };
  let dlc: DlcStatus = q.has('dlc')
    ? { state: 'ok', version: '1.0.2', update_version: null, message: null, ocr_available: true, built_in: q.get('dlc') === 'source' }
    : { state: 'missing', version: null, update_version: null, message: null, ocr_available: false, built_in: false };
  let session: Session | null = null;
  // null = first run (one summary toast); &achnew starts with nothing acknowledged
  // but past first run, so every met achievement gets its own unlock.
  let achievementsSeen: Record<string, string> | null = q.has('achnew') ? {} : null;
  let recoverySession: Session | null = null;
  let closeGuard = false;
  let changelogShown = !q.has('changelog');

  const hoursParam = (k: string) => {
    const v = q.get(k);
    if (v === null) return null;
    const h = Number(v || '3');
    return Number.isFinite(h) ? h : 3;
  };
  // ?paused: a pause that began up to 25 minutes ago
  const startedAgo = (hours: number, job: string, paused = false): Session => ({
    start: new Date(Date.now() - hours * HOUR),
    job,
    pauses: paused ? [[Date.now() - Math.min(25 * 60_000, (hours * HOUR) / 2), null]] : [],
  });
  const r0 = hoursParam('recovery');
  if (r0 !== null) recoverySession = startedAgo(r0, 'Support', q.has('paused'));
  const run0 = hoursParam('running') ?? (q.has('paused') && r0 === null ? 3.5 : null);
  if (run0 !== null) session = startedAgo(run0, 'Sales', q.has('paused') && r0 === null);

  const controls: MockControls = {
    failSave: q.has('failsave'),
    setRecovery(h) {
      recoverySession = h === null ? null : startedAgo(h, 'Support');
    },
    setRunning(h) {
      session = h === null ? null : startedAgo(h, settings.default_job_shift || 'Sales');
      emitEvent('timer:changed', timerState());
    },
    emit: (name, payload) => emitEvent(name, payload),
    entries: () => entries.map((e) => ({ ...e })),
  };
  if (typeof window !== 'undefined') window.__welehoMock = controls;

  if (q.has('update')) {
    setTimeout(() => emitEvent('update:available', { version: '2.1.0', current: VERSION }), 2500);
  }

  const todaysRate = () => rateOn(settings.pay_rates, toIsoDate(new Date()));
  /** PayRates.extra, not rounded */
  const extraOf = (e: WorkEntry) => supplementOf(settings.supplements, settings.pay_rates, e);
  /** toRow with the rate of the entry's date and its supplements, as the controller sends it. */
  const ratedRow = (e: WorkEntry): EntryRow => ({
    ...toRow(e),
    rate: rateOn(settings.pay_rates, e.date),
    supplement: money(extraOf(e)),
  });

  function timerState(): TimerState {
    return {
      running: !!session,
      start_iso: session ? toIsoDateTime(session.start) : null,
      start_epoch_ms: session ? session.start.getTime() : null,
      job_shift: session ? session.job : settings.default_job_shift,
      default_job_shift: settings.default_job_shift,
      default_start_time: settings.default_start_time,
      // a running shift earns the rate of the day it started
      pay_rate: session ? rateOn(settings.pay_rates, toIsoDate(session.start)) : todaysRate(),
      recovery_pending: !!recoverySession,
      pauses: (session?.pauses ?? []).map(([from, to]) => [from, to]),
      day_off: dayOff(absences, toIsoDate(new Date())),
    };
  }

  function recovery(endOverride?: string): Recovery | null {
    if (!recoverySession) return null;
    const { start, job, pauses } = recoverySession;
    const now = new Date();
    const end = clockEnd(recoverySession, now);
    const elapsed = Math.max(0, Math.floor((end.getTime() - start.getTime()) / 60000));
    // paused: it ended when the pause began, if one entry can hold that
    const atPause = end < now && elapsed < 24 * 60;
    const over = !atPause && elapsed >= 8 * 60;
    return {
      start_iso: toIsoDateTime(start),
      start_epoch_ms: start.getTime(),
      job_shift: job,
      elapsed_minutes: elapsed,
      over_limit: over,
      suggested_end: endOverride ?? hhmm(over ? new Date(start.getTime() + 8 * HOUR) : end),
      pauses: pauses.map(([from, to]) => [from, to]),
    };
  }

  /** controller._remember_import: the latest import, for undo_import. */
  let lastImport: { token: string; rows: Map<string, string> } | null = null;
  function rememberImport(added: WorkEntry[]) {
    if (!added.length) return { undo: null, months: [] };
    lastImport = { token: `import-${++nextId}`, rows: new Map(added.map((e) => [e.id, fingerprint(e)])) };
    return { undo: lastImport.token, months: [...new Set(added.map((e) => e.date.slice(0, 7)))].sort() };
  }

  /** storage.save_entry: fails when failSave is on. */
  function persist(e: WorkEntry): EntryRow | null {
    if (controls.failSave) return null;
    const i = entries.findIndex((x) => x.id === e.id);
    if (i >= 0) entries[i] = e;
    else entries.push(e);
    entries.sort(sortEntries);
    return ratedRow(e);
  }
  const saveFailMsg = (what = 'data.json') =>
    `[Errno 13] Permission denied: '${what}' (mock: save failures are switched on)`;

  /** storage.get_job_shift_list: the list, then names in use that aren't hidden. */
  function shiftList(): string[] {
    const out = [...shifts];
    for (const { job_shift } of entries) {
      const js = job_shift.trim();
      if (js && ![...out, ...hiddenShifts].some((s) => sameShift(s, js))) out.push(js);
    }
    return out;
  }
  const usesOf = (name: string) => entries.filter((e) => sameShift(e.job_shift, name)).length;
  /** get_job_shifts, also what every change to the list returns. */
  function shiftRows(): { all: JobShift[]; shifts: string[] } {
    const visible = shiftList();
    const hidden = hiddenShifts.filter((h) => !visible.some((v) => sameShift(v, h)));
    const row = (name: string, hidden: boolean): JobShift => ({ name, hidden, uses: usesOf(name) });
    return { all: [...visible.map((n) => row(n, false)), ...hidden.map((n) => row(n, true))], shifts: visible };
  }
  const unhide = (name: string) => (hiddenShifts = hiddenShifts.filter((h) => !sameShift(h, name)));
  function shiftsChanged(r: any = okR('saved', shiftRows())): any {
    if (defaultUnset) settings = { ...settings, default_job_shift: shiftList()[0] };
    emitEvent('data:changed', { reason: 'shifts' });
    emitEvent('timer:changed', timerState());
    return r;
  }
  /** Told like a change: a failed write can come after data.json was saved. */
  const shiftsNotSaved = (text: string) => shiftsChanged(err('save_failed', text));

  const absenceRow = (a: Absence): AbsenceRow => ({ ...a, workdays: workdaysOf(a, settings.balance.days) });
  const absenceRows = () => [...absences].sort((a, b) => a.from.localeCompare(b.from)).map(absenceRow);
  const metNow = () =>
    evaluateAchievements(entries, settings.ui_prefs.target_hours, settings.pay_rates, new Date(), daysOff(absences).keys(), settings.supplements);
  function absencesChanged() {
    emitEvent('data:changed', { reason: 'absence' });
    emitEvent('timer:changed', timerState());
  }
  /** Saves *a* over the row with its id; invalid when the days are taken. */
  function putAbsence(a: Absence, done = 'saved'): any {
    const others = absences.filter((o) => o.id !== a.id);
    const other = overlapping(others, a);
    if (other) return invalid('from', takenText(other));
    if (controls.failSave) return err('save_failed', `The time off could not be ${done}: ${saveFailMsg()}`);
    absences = [...others, a];
    absencesChanged();
    return okR('saved', { absence: absenceRow(a), absences: absenceRows() });
  }

  function month(year: number, m: number): MonthData {
    const prefix = `${year}-${pad2(m)}-`;
    const rows = entries
      .filter((e) => e.date.startsWith(prefix))
      .sort(sortEntries)
      .map((e) => {
        const hits = overlapsOf(e, entries).map(({ id, date, job_shift, time_in, time_out }) => ({ id, date, job_shift, time_in, time_out }));
        return { ...ratedRow(e), supplement_exact: extraOf(e), overlap: hits.length > 0, overlap_with: hits };
      });
    const weeks = new Map<string, { iso_year: number; week: number; ids: string[]; minutes: number }>();
    for (const r of rows) {
      const [iy, w] = isoWeek(fromIsoDate(r.date)!);
      const g = weeks.get(r.week_key) ?? { iso_year: iy, week: w, ids: [], minutes: 0 };
      g.ids.push(r.id);
      g.minutes += r.minutes ?? 0;
      weeks.set(r.week_key, g);
    }
    const total = rows.reduce((s, r) => s + (r.minutes ?? 0), 0);
    const open = session ?? recoverySession;
    const pay = (of: EntryRow[]) => earningsOf(of.map((r) => ({ minutes: r.minutes ?? 0, rate: r.rate ?? 0, extra: extraOf(r) })));
    return {
      year,
      month: m,
      label: monthLabel(year, m),
      pay_rate: todaysRate(),
      entries: rows,
      weeks: [...weeks.entries()]
        .sort((a, b) => a[1].iso_year - b[1].iso_year || a[1].week - b[1].week)
        .map(([key, g]) => ({ key, iso_year: g.iso_year, week: g.week, entry_ids: g.ids, minutes: g.minutes, earnings: pay(rows.filter((r) => r.week_key === key)) })),
      total_minutes: total,
      earnings: pay(rows),
      holidays: holidaysInMonth(year, m),
      absences: absenceRows().filter((a) => a.from <= `${prefix}31` && a.to >= `${prefix}01`),
      missing_days: missingDays(entries, absences, settings.balance.days, year, m, new Date(), open ? [toIsoDate(open.start)] : []),
    };
  }

  const elapsedMin = (s: Session) => Math.floor((clockEnd(s).getTime() - s.start.getTime()) / 60000);
  const agoText = (s: Session) => formatDuration(elapsedMin(s));

  function discardConfirm(token?: string): ConfirmRequest<'discard_shift'> {
    return {
      kind: 'discard_shift',
      title: 'Discard shift?',
      message: 'Discard this shift? It will not be saved.',
      options: [
        { id: 'discard', label: 'Discard', variant: 'danger' },
        { id: 'cancel', label: 'Cancel', variant: 'neutral' },
      ],
      default: 'cancel',
      cancel: 'cancel',
      icon: 'warning',
      token,
    };
  }

  /** §6.1 — a stop's confirms carry `start_iso@press_iso`, so the shift
   *  ends at the minute STOP was pressed, not when the question was answered. */
  function pressToken(confirm: ConfirmList | undefined, s: Session): { token: string; pressed: Date } {
    const base = toIsoDateTime(s.start);
    const now = new Date();
    for (const a of [...(confirm ?? [])].reverse()) {
      if (typeof a.token !== 'string' || !a.token.startsWith(`${base}@`)) continue;
      const pressed = new Date(a.token.slice(base.length + 1));
      if (!Number.isNaN(pressed.getTime()) && pressed >= s.start && pressed <= now) return { token: a.token, pressed };
    }
    if ((confirm ?? []).some((a) => a.token === base)) return { token: base, pressed: now };
    return { token: `${base}@${toIsoDateTime(now)}`, pressed: now };
  }

  /** §6.1 — shared by timer_stop and close_app(stop_close). */
  function stopFlow(source: 'button' | 'shortcut' | 'close', confirm: ConfirmList | undefined): any {
    if (!session) return okR('ok', { timer: timerState() });
    const s = session;
    const startIso = toIsoDateTime(s.start);
    const { token, pressed } = pressToken(confirm, s);
    const stale = (confirm ?? []).some((a) => a.token !== undefined && a.token !== token);
    if (stale) return err('stale', 'The shift changed in the meantime.', { timer: timerState() });
    // paused: the shift ended when the pause began
    let end = clockEnd(s, pressed);
    let atPause = end < pressed;
    const elapsedSec = (end.getTime() - s.start.getTime()) / 1000;
    const minutes = wallMinutes(s.start, end);
    const long = minutes > LONG_SHIFT_MINUTES;

    if (elapsedSec <= -MIN_SHIFT_SECONDS) {
      return err(
        'clock_behind',
        `The computer's clock shows ${hhmm(end)}, which is before the shift started (${hhmm(s.start)}), so nothing was saved and the timer is still on. Set the clock right or change the start time, then stop again.`,
        { timer: timerState() },
      );
    }

    let skipLong = source === 'close';
    if (source === 'shortcut') {
      const a = answerFor(confirm, 'stop_shift');
      if (!a) {
        return needs<'stop_shift'>({
          kind: 'stop_shift',
          title: 'Stop shift?',
          message: `Stop the shift started at ${hhmm(s.start)} (${agoText(s)} ago) and save it?`,
          options: [
            { id: 'stop', label: 'Yes', variant: 'primary' },
            { id: 'keep', label: 'No', variant: 'neutral' },
          ],
          default: 'stop',
          cancel: 'keep',
          icon: long ? 'warning' : 'question',
          token,
          details: { start_iso: startIso, elapsed_minutes: minutes },
        });
      }
      if (a.choice === 'keep') return okR('cancelled', { timer: timerState() });
      skipLong = true;
    }

    if (elapsedSec < MIN_SHIFT_SECONDS) {
      session = null;
      return okR('discarded', { timer: timerState() }, 'Shift under a minute — not saved');
    }

    if (minutes >= 24 * 60) {
      const cappedAt = new Date(s.start.getTime() + 8 * HOUR);
      const capped = hhmm(cappedAt);
      const a = answerFor(confirm, 'over_24h');
      if (!a) {
        return needs<'over_24h'>({
          kind: 'over_24h',
          title: 'Shift over 24 hours',
          message:
            `This shift has been running for ${agoText(s)} (since ${strftime(s.start, '%a %d %b %H:%M')}), ` +
            `longer than one entry can hold.\n\nSave it ending at the 8-hour mark (${capped}) and fix the end ` +
            'time in the table, or discard it?',
          options: [
            { id: 'save', label: `Save until ${capped}`, variant: 'primary' },
            { id: 'discard', label: 'Discard', variant: 'danger' },
            { id: 'keep', label: 'Keep running', variant: 'neutral' },
          ],
          default: 'keep',
          cancel: 'keep',
          icon: 'warning',
          token,
          details: { start_iso: startIso, elapsed_minutes: minutes, capped_end: capped },
        });
      }
      if (a.choice === 'keep') return okR('cancelled', { timer: timerState() });
      if (a.choice === 'discard') {
        const d = answerFor(confirm, 'discard_shift');
        if (!d) return needs(discardConfirm(token));
        if (d.choice !== 'discard') return okR('cancelled', { timer: timerState() });
        session = null;
        return okR('discarded', { timer: timerState() }, 'Shift discarded');
      }
      end = cappedAt;
      atPause = false;
    } else if (!skipLong && source === 'button' && long) {
      const a = answerFor(confirm, 'long_shift');
      if (!a) {
        return needs<'long_shift'>({
          kind: 'long_shift',
          title: 'Long shift',
          message:
            `This shift has been running for ${agoText(s)} (since ${strftime(s.start, '%a %d %b %H:%M')}).` +
            '\n\nStop and save it?\n\nNo keeps the timer running.',
          options: [
            { id: 'stop', label: 'Yes', variant: 'primary' },
            { id: 'keep', label: 'No', variant: 'neutral' },
          ],
          default: 'stop',
          cancel: 'keep',
          icon: 'warning',
          token,
          details: { start_iso: startIso, elapsed_minutes: minutes },
        });
      }
      if (a.choice === 'keep') return okR('cancelled', { timer: timerState() });
    }

    // stop → save; on failure the same shift keeps running (§4.3)
    session = null;
    const { entry, said } = timerEntry(s, end);
    const row = persist(entry);
    if (!row) {
      session = s;
      return err(
        'save_failed',
        `The shift could not be saved and is still running.\n\n${saveFailMsg()}\n\n` +
          'Close any program that may be locking data.json and press STOP again.',
        { timer: timerState() },
      );
    }
    return okR('saved', {
      timer: timerState(),
      entry: row,
      ...said,
      ...(atPause && { ended_at_pause: true }),
      ...overlapWarning(entry),
    });
  }

  /** controller._timer_entry: the shift with its pauses as the break and
   *  Settings → Round shift times applied, and what the result says about it:
   *  what Keep exact needs when that changed it, and a change of the clocks. */
  function timerEntry(s: Session, end: Date): { entry: WorkEntry; said: { rounded?: RoundedSave; clock_change?: number } } {
    const moved = s.start.getTimezoneOffset() - end.getTimezoneOffset();
    const said = moved ? { clock_change: moved } : {};
    const times = { time_in: hhmm(s.start), time_out: hhmm(end) };
    const paused = pausedMinutes(s, end);
    const base = { id: `m${++nextId}`, date: toIsoDate(s.start), job_shift: s.job };
    // the automatic break goes by the times it's saved with
    const saved = (t: typeof times, pause: (gross: number) => number): WorkEntry => {
      const gross = entryMinutes(t.time_in, t.time_out);
      return withBreak({ ...base, ...t }, timerBreak(gross, pause(gross), settings.break_rule));
    };
    const exact = saved(times, () => paused);
    const r = settings.rounding;
    if (!r.enabled) return { entry: exact, said };
    const out = roundShift(times.time_in, times.time_out, r.mode, r.step);
    const next = saved(out ? { time_in: out[0], time_out: out[1] } : times, (gross) => roundPause(gross, paused, r.step));
    if (fingerprint(next) === fingerprint(exact)) return { entry: exact, said };
    return { entry: next, said: { ...said, rounded: { before: exact, token: fingerprint(next) } } };
  }

  /** utils.apply_break_rule */
  const ruled = (e: WorkEntry): WorkEntry =>
    withBreak(e, breakByRule(entryMinutes(e.time_in, e.time_out), settings.break_rule, breakOf(e)));

  /** controller._settle_break: the entry with its break after an edit of
   *  `stored` (undefined: it's new), or why its typed break can't stay. */
  function settleBreak(e: WorkEntry, stored: WorkEntry | undefined): { entry: WorkEntry; problem?: string } {
    if (stored && e.time_in === stored.time_in && e.time_out === stored.time_out) return { entry: e };
    const gross = entryMinutes(e.time_in, e.time_out);
    if (!stored || e.break_auto || entryMinutes(stored.time_in, stored.time_out) <= 0) return { entry: ruled(e) };
    const b = e.break_minutes ?? 0;
    if (gross <= 0) return { entry: withBreak(e, { ...breakOf(e), break_minutes: 0, break_auto: false }) };
    if (b >= gross) {
      return { entry: e, problem: `The ${b} min break doesn't fit in a ${formatDuration(gross)} shift. Shorten the break first.` };
    }
    return { entry: e };
  }

  /** controller._typed_break */
  function typedBreakProblem(b: unknown, gross: number): string | null {
    if (typeof b !== 'number' || !Number.isInteger(b) || b < 0) return 'Break must be whole minutes (e.g. 30).';
    if (b && gross <= 0) return 'Add an end time to save a break.';
    if (b && b >= gross) return 'The break must be shorter than the shift.';
    return null;
  }

  /** New overlaps only: ones the stored version already had aren't asked again. */
  function newOverlaps(next: WorkEntry, before: WorkEntry | undefined): WorkEntry[] {
    const hits = overlapsOf(next, entries);
    if (!before || !hits.length) return hits;
    const known = new Set(overlapsOf(before, entries).map((o) => o.id));
    return hits.every((o) => known.has(o.id)) ? [] : hits;
  }

  function overlapLines(hits: WorkEntry[]): string {
    const lines = hits.slice(0, 3).map((o) => `• ${o.job_shift || '—'} on ${strftime(fromIsoDate(o.date)!, '%a %d %b')}, ${o.time_in}–${o.time_out}`);
    if (hits.length > 3) lines.push(`• and ${hits.length - 3} more`);
    return lines.join('\n');
  }

  function overlapText(hits: WorkEntry[]): string {
    return `This shift overlaps ${hits.length === 1 ? 'another entry' : `${hits.length} other entries`}:`;
  }

  function overlapConfirm(hits: WorkEntry[]): ConfirmRequest<'overlap'> {
    return {
      kind: 'overlap',
      title: 'Overlapping shift',
      message: `${overlapText(hits)}\n\n${overlapLines(hits)}\n\nBoth would count on the timesheet. Save it anyway?`,
      options: [
        { id: 'save', label: 'Save anyway', variant: 'neutral' },
        { id: 'cancel', label: 'Go back', variant: 'primary' },
      ],
      default: 'cancel',
      cancel: 'cancel',
      icon: 'warning',
      details: { overlaps: hits.length },
    };
  }

  function overlapWarning(e: WorkEntry): { overlap_warning?: string } {
    const hits = overlapsOf(e, entries);
    return hits.length ? { overlap_warning: `${overlapText(hits)}\n${overlapLines(hits)}` } : {};
  }

  function longEntryConfirm(tIn: string, tOut: string): ConfirmRequest<'long_entry'> {
    const minutes = entryMinutes(tIn, tOut);
    const next = isOvernight(tIn, tOut) ? ' (ending the next day)' : '';
    return {
      kind: 'long_entry',
      title: 'Unusually long shift',
      message: `${tIn}–${tOut} is ${formatDuration(minutes)}${next}. Save it anyway?`,
      options: [
        { id: 'save', label: 'Save anyway', variant: 'primary' },
        { id: 'cancel', label: 'Cancel', variant: 'neutral' },
      ],
      default: 'save',
      cancel: 'cancel',
      icon: 'warning',
      details: { time_in: tIn, time_out: tOut, overnight: isOvernight(tIn, tOut), elapsed_minutes: minutes },
    };
  }

  function statsBuckets(start: Date, end: Date, g: Granularity): StatsBucket[] {
    const out = new Map<string, StatsBucket>();
    for (let d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
      let key: string, label: string, bStart: Date;
      if (g === 'day') {
        key = toIsoDate(d);
        label = strftime(d, '%a %d').replace(/ 0(\d)$/, ' $1') + (finnish ? '.' : '');
        bStart = d;
      } else if (g === 'week') {
        key = weekKey(d);
        label = `${finnish ? 'vk ' : 'W'}${isoWeek(d)[1]}`;
        bStart = new Date(d.getFullYear(), d.getMonth(), d.getDate() - ((d.getDay() + 6) % 7));
      } else {
        key = `${d.getFullYear()}-${pad2(d.getMonth() + 1)}`;
        label = `${MONTHS_SHORT[d.getMonth()]} ${d.getFullYear()}`;
        bStart = new Date(d.getFullYear(), d.getMonth(), 1);
      }
      if (!out.has(key)) out.set(key, { key, label, start: toIsoDate(bStart), minutes: 0, earnings: 0, shifts: 0 });
    }
    return [...out.values()];
  }

  // ── your data: in-memory backups (Settings → Your data) ──
  interface MockBackup {
    info: BackupInfo;
    entries: WorkEntry[];
    settings: Settings;
    shifts: string[];
    hiddenShifts: string[];
    defaultUnset: boolean;
    absences: Absence[];
  }
  const stamp = (d: Date) =>
    `${d.getFullYear()}${pad2(d.getMonth() + 1)}${pad2(d.getDate())}-${pad2(d.getHours())}${pad2(d.getMinutes())}${pad2(d.getSeconds())}`;
  function snapshot(kind: BackupKind, name: string, at: Date, upto?: string): MockBackup {
    const es = entries.filter((e) => !upto || e.date <= upto).map((e) => ({ ...e }));
    const last = es.reduce<string | null>((m, e) => (m === null || e.date > m ? e.date : m), null);
    return {
      info: { name, kind, saved_at: toIsoDateTime(at), size: 180 + es.length * 120, ok: true, entries: es.length, last_entry_date: last },
      entries: es,
      settings: structuredClone(settings),
      shifts: [...shifts],
      hiddenShifts: [...hiddenShifts],
      defaultUnset,
      absences: absences.map((a) => ({ ...a })),
    };
  }
  let backups: MockBackup[] = [];
  if (entries.length) {
    for (const daysAgo of [1, 2, 3, 10, 40]) {
      const at = new Date(today.getFullYear(), today.getMonth(), today.getDate() - daysAgo, 17, 5, 0);
      backups.push(snapshot('daily', `data-${toIsoDate(at)}.json`, at, toIsoDate(at)));
    }
    backups.unshift(snapshot('bak', 'data.json.bak', new Date(Date.now() - 3 * 60_000)));
  }
  const backupList = () => backups.map((b) => ({ ...b.info }));

  const api: Api = {
    // ── app / lifecycle ──
    async bootstrap() {
      await latency();
      const changelog = changelogShown
        ? null
        : [
            { version: '2.0.0', items: ['A brand new look: glass, colour and motion.', 'Stats view with charts.', 'Light, dark and System themes.'] },
            { version: '1.3.0', items: ['Dark mode, shortcuts and undo.', 'No more lost data on save errors.'] },
          ];
      changelogShown = true;
      return okR('ok', {
        data: {
          version: VERSION,
          frozen: false,
          dev: true,
          today: toIsoDate(new Date()),
          now_epoch_ms: Date.now(),
          settings: structuredClone(settings),
          shifts: shiftList(),
          timer: timerState(),
          dlc: { ...dlc },
          changelog,
          recovery: recovery(),
          data_recovery: null,
          month: { year: new Date().getFullYear(), month: new Date().getMonth() + 1 },
          error_log: 'C:\\Users\\you\\AppData\\Roaming\\Tyoaikaweleho\\error.log (mock)',
          data_dir: 'C:\\Users\\you\\AppData\\Roaming\\Tyoaikaweleho (mock)',
          shifts_file: 'shifts.txt (mock)',
        },
      });
    },
    async frontend_ready() {
      return okR('ok');
    },
    async set_close_guard(enabled) {
      closeGuard = enabled;
      return okR('ok');
    },
    async close_ack() {
      return okR('ok');
    },
    async open_window() {
      return okR('ok');
    },
    async close_app(confirm) {
      await latency();
      if (!session) {
        console.info('[mock] window would close now (close guard %s)', closeGuard ? 'on' : 'off');
        return okR('ok', { timer: timerState() });
      }
      const { token } = pressToken(confirm, session);
      if ((confirm ?? []).some((c) => c.token !== undefined && c.token !== token)) {
        return err('stale', 'The shift changed in the meantime.', { timer: timerState() });
      }
      const a = answerFor(confirm, 'close_running');
      if (!a) {
        return needs<'close_running'>({
          kind: 'close_running',
          title: 'A shift is running',
          message:
            `A shift is running (started ${hhmm(session.start)}, ${agoText(session)} ago).\n\n` +
            'Stop and save it before closing? If you close anyway, it will be offered for recovery next time.',
          options: [
            { id: 'stop_close', label: 'Stop, save & close', variant: 'primary' },
            { id: 'close', label: 'Close anyway', variant: 'neutral' },
            { id: 'cancel', label: 'Stay open', variant: 'neutral' },
          ],
          default: 'stop_close',
          cancel: 'cancel',
          icon: 'warning',
          token,
          details: { start_iso: toIsoDateTime(session.start), elapsed_minutes: elapsedMin(session) },
        });
      }
      if (a.choice === 'cancel') return okR('cancelled', { timer: timerState() });
      if (a.choice === 'close') {
        // session kept → recovery on next launch (§4.4)
        recoverySession = session;
        session = null;
        console.info('[mock] closed anyway; the shift will be offered for recovery on reload');
        return okR('ok', { timer: timerState() });
      }
      const r = stopFlow('close', confirm);
      if (r.status === 'saved' || r.status === 'discarded') console.info('[mock] window would close now');
      return r;
    },
    async set_theme(_appearance: Appearance, _dark: boolean) {
      return okR('ok');
    },
    async log_client_error(message, stack) {
      console.warn('[mock] client error logged:', message, stack ?? '');
      return okR('ok');
    },
    async open_shifts_file() {
      console.info('[mock] would open shifts.txt');
      return okR('ok');
    },

    // ── timer ──
    async get_timer() {
      return okR('ok', { timer: timerState() });
    },
    async timer_start(mode, time, job_shift, confirm) {
      await latency();
      if (session) return err('already_running', 'A shift is already running.', { timer: timerState() });
      if (recoverySession) {
        return err('recovery_pending', 'Resolve the unfinished shift first.', { timer: timerState() });
      }
      const job = (job_shift ?? '').trim() || settings.default_job_shift || '—';
      if (mode === 'now') {
        session = { start: new Date(), job, pauses: [] };
        return okR('ok', { timer: timerState() });
      }
      const t = parseTimeInput(time ?? '');
      if (!t) return invalid('time', 'Start time must be a valid time (e.g. 09:30).', { timer: timerState() });
      const [h, m] = t.split(':').map(Number);
      const now = new Date();
      if (startTimeNeedsConfirm(h, m, now)) {
        const a = answerFor(confirm, 'start_ahead');
        if (!a) {
          const resolved = resolveStartTime(h, m, now);
          const which = toIsoDate(resolved) === toIsoDate(now) ? 'today' : 'yesterday';
          return needs<'start_ahead'>({
            kind: 'start_ahead',
            title: "Start time hasn't come yet",
            message:
              `It's ${hhmm(now)} now, so the next ${t} is still ahead.\n\n` +
              `Start the shift now, or from ${t} ${which} (${strftime(resolved, '%a %d %b')})?`,
            options: [
              { id: 'now', label: `Start now (${hhmm(now)})`, variant: 'primary' },
              { id: 'earlier', label: `From ${which} ${t}`, variant: 'neutral' },
              { id: 'cancel', label: 'Cancel', variant: 'neutral' },
            ],
            default: 'now',
            cancel: 'cancel',
            icon: 'question',
          });
        }
        if (a.choice === 'cancel') return okR('cancelled', { timer: timerState() });
        if (a.choice === 'now') {
          session = { start: new Date(), job, pauses: [] };
          return okR('ok', { timer: timerState() });
        }
      } else {
        const resolved = resolveStartTime(h, m, now);
        const behind = Math.floor((now.getTime() - resolved.getTime()) / 60000);
        if (behind >= 6 * 60) {
          const a = answerFor(confirm, 'start_backdate');
          if (!a) {
            const which = toIsoDate(resolved) === toIsoDate(now) ? 'today' : 'yesterday';
            return needs<'start_backdate'>({
              kind: 'start_backdate',
              title: 'Start that far back?',
              message:
                `It's ${hhmm(now)} now. Starting from ${t} ${which} puts ${formatDuration(behind)} on the timer straight away.\n\n` +
                `Start the shift now, or from ${t} ${which} (${strftime(resolved, '%a %d %b')})?`,
              options: [
                { id: 'now', label: `Start now (${hhmm(now)})`, variant: 'primary' },
                { id: 'earlier', label: `From ${which} ${t}`, variant: 'neutral' },
                { id: 'cancel', label: 'Cancel', variant: 'neutral' },
              ],
              default: 'now',
              cancel: 'cancel',
              icon: 'warning',
              details: { start_iso: toIsoDateTime(resolved), elapsed_minutes: behind },
            });
          }
          if (a.choice === 'cancel') return okR('cancelled', { timer: timerState() });
          if (a.choice === 'now') {
            session = { start: new Date(), job, pauses: [] };
            return okR('ok', { timer: timerState() });
          }
        }
      }
      session = { start: resolveStartTime(h, m, new Date()), job, pauses: [] };
      return okR('ok', { timer: timerState() });
    },
    async timer_stop(source, confirm) {
      await latency();
      return stopFlow(source, confirm);
    },
    async timer_pause() {
      await latency();
      if (!session) return err('not_running', 'No shift is running.', { timer: timerState() });
      if (openPause(timerState()) === null) {
        const now = new Date();
        if ((now.getTime() - session.start.getTime()) / 1000 <= -MIN_SHIFT_SECONDS) {
          return err(
            'clock_behind',
            `The computer's clock shows ${hhmm(now)}, which is before the shift started (${hhmm(session.start)}), so the shift was not paused and the timer is still on. Set the clock right or change the start time, then pause again.`,
            { timer: timerState() },
          );
        }
        if (controls.failSave) return err('save_failed', `The timer could not be paused.\n\n${saveFailMsg('session.json')}`, { timer: timerState() });
        session = { ...session, pauses: [...session.pauses, [Date.now(), null]] };
      }
      return okR('ok', { timer: timerState() });
    },
    async timer_resume() {
      await latency();
      if (!session) return err('not_running', 'No shift is running.', { timer: timerState() });
      const since = openPause(timerState());
      if (since !== null) {
        if (controls.failSave) return err('save_failed', `The timer could not be resumed.\n\n${saveFailMsg('session.json')}`, { timer: timerState() });
        session = { ...session, pauses: [...session.pauses.slice(0, -1), [since, Date.now()]] };
      }
      return okR('ok', { timer: timerState() });
    },
    async timer_discard(confirm) {
      await latency();
      if (!session) return err('not_running', 'No shift is running.', { timer: timerState() });
      const token = toIsoDateTime(session.start);
      const a = answerFor(confirm, 'discard_shift');
      if (!a) return needs(discardConfirm(token));
      if (a.token !== undefined && a.token !== token) return err('stale', 'The shift changed in the meantime.', { timer: timerState() });
      if (a.choice !== 'discard') return okR('cancelled', { timer: timerState() });
      session = null;
      return okR('discarded', { timer: timerState() }, 'Shift discarded');
    },
    // get_recovery: re-offer recovery without re-running bootstrap
    async get_recovery() {
      await latency();
      return okR('ok', { timer: timerState(), recovery: recovery(), data_recovery: null });
    },
    // running shift: stop at a past time, fix the start or job
    async timer_stop_at(end, confirm) {
      await latency();
      if (!session) return err('not_running', 'No shift is running.', { timer: timerState() });
      const s = session;
      const t = parseTimeInput(end ?? '');
      if (!t) return invalid('end', 'End time must be a valid time (e.g. 17:00).', { timer: timerState() });
      const tIn = hhmm(s.start);
      const minutes = entryMinutes(tIn, t);
      if (minutes === 0) return invalid('end', `End time must be after the start (${tIn}).`, { timer: timerState() });
      const now = new Date();
      if (wallMinutes(s.start, now) < minutes) {
        return invalid('end', `${t} hasn't come yet (it's ${hhmm(now)} now).`, { timer: timerState() });
      }
      if (minutes > LONG_SHIFT_MINUTES) {
        const token = toIsoDateTime(s.start);
        if (staleAnswer(confirm, token)) return err('stale', 'The shift changed in the meantime.', { timer: timerState() });
        const a = answerFor(confirm, 'long_entry');
        if (!a) return needs({ ...longEntryConfirm(tIn, t), token });
        if (a.choice !== 'save') return okR('cancelled', { timer: timerState() });
      }
      session = null;
      const { entry, said } = timerEntry(s, endAfter(s, minutes));
      const row = persist(entry);
      if (!row) {
        session = s;
        return err('save_failed', `The shift could not be saved and is still running.

${saveFailMsg()}`, { timer: timerState() });
      }
      return okR('saved', { timer: timerState(), entry: row, ...said, ...overlapWarning(entry) });
    },
    async timer_adjust(start_iso, time, job_shift, confirm) {
      await latency();
      if (!session) return err('not_running', 'No shift is running.', { timer: timerState() });
      const old = session;
      if (start_iso !== toIsoDateTime(old.start)) return err('stale', 'The shift changed in the meantime.', { timer: timerState() });
      const job = job_shift == null ? old.job : job_shift.trim() || '—';
      let start = old.start;
      if (time != null) {
        const t = parseTimeInput(time);
        if (!t) return invalid('time', 'Start time must be a valid time (e.g. 09:30).', { timer: timerState() });
        const [h, m] = t.split(':').map(Number);
        const now = new Date();
        if (startTimeNeedsConfirm(h, m, now)) {
          return invalid('time', `${t} hasn't come yet (it's ${hhmm(now)} now).`, { timer: timerState() });
        }
        const resolved = resolveStartTime(h, m, now);
        if (Math.floor(resolved.getTime() / 60000) !== Math.floor(old.start.getTime() / 60000)) start = resolved;
        const since = openPause(timerState());
        if (since !== null && start !== old.start && start.getTime() >= Math.floor(since / 60_000) * 60_000) {
          return invalid('time', `The shift was paused at ${hhmm(new Date(since))}, so it has to start before that.`, { timer: timerState() });
        }
        if (start < old.start && wallMinutes(start, now) >= 6 * 60) {
          if (staleAnswer(confirm, start_iso)) return err('stale', 'The shift changed in the meantime.', { timer: timerState() });
          const a = answerFor(confirm, 'start_backdate');
          if (!a) {
            const which = toIsoDate(start) === toIsoDate(now) ? 'today' : 'yesterday';
            const worked = Math.max(0, wallMinutes(start, now) - pausedMinutes({ ...old, start }, now));
            return needs<'start_backdate'>({
              kind: 'start_backdate',
              title: 'Move the start that far back?',
              message: `It's ${hhmm(now)} now. Starting from ${t} ${which} puts ${formatDuration(worked)} on the timer.`,
              options: [
                { id: 'earlier', label: `From ${which} ${t}`, variant: 'primary' },
                { id: 'cancel', label: `Keep ${hhmm(old.start)}`, variant: 'neutral' },
              ],
              default: 'cancel',
              cancel: 'cancel',
              icon: 'warning',
              token: start_iso,
              details: { start_iso: toIsoDateTime(start), elapsed_minutes: worked },
            });
          }
          if (a.choice !== 'earlier') return okR('cancelled', { timer: timerState() });
        }
      }
      session = { start, job, pauses: old.pauses };
      return okR('ok', { timer: timerState() });
    },
    async recovery_resolve(action, end, confirm) {
      await latency();
      const rec = recovery();
      if (!rec || !recoverySession) return okR('ok', { timer: timerState(), recovery: null });
      const rs = recoverySession;
      if (action === 'resume') {
        session = rs;
        recoverySession = null;
        return okR('ok', { timer: timerState(), recovery: null });
      }
      if (action === 'discard') {
        const a = answerFor(confirm, 'discard_shift');
        if (!a) return needs(discardConfirm(rec.start_iso));
        if (a.choice !== 'discard') return okR('cancelled', { timer: timerState(), recovery: rec });
        recoverySession = null;
        return okR('discarded', { timer: timerState(), recovery: null }, 'Shift discarded');
      }
      const t = parseTimeInput(end ?? '');
      if (!t) return invalid('end', 'End time must be a valid time (e.g. 17:00).', { timer: timerState(), recovery: rec });
      const tIn = hhmm(rs.start);
      if (entryMinutes(tIn, t) === 0) {
        return invalid('end', `End time must be after the start (${tIn}).`, { timer: timerState(), recovery: rec });
      }
      if (entryMinutes(tIn, t) > LONG_SHIFT_MINUTES) {
        if (staleAnswer(confirm, rec.start_iso)) return err('stale', 'The shift changed in the meantime.', { timer: timerState(), recovery: rec });
        const a = answerFor(confirm, 'long_entry');
        if (!a) return needs({ ...longEntryConfirm(tIn, t), token: rec.start_iso });
        if (a.choice !== 'save') return okR('cancelled', { timer: timerState(), recovery: rec });
      }
      const { entry, said } = timerEntry(rs, endAfter(rs, entryMinutes(tIn, t)));
      const row = persist(entry);
      if (!row) {
        // recovery stays pending (§4.5)
        return err('save_failed', `The shift could not be saved.\n\n${saveFailMsg()}`, {
          timer: timerState(),
          recovery: recovery(t),
        });
      }
      recoverySession = null;
      return okR('saved', { timer: timerState(), entry: row, recovery: null, ...said, ...overlapWarning(row) });
    },

    // ── entries ──
    async list_month(year, m) {
      await latency();
      return okR('ok', { data: month(year, m) });
    },
    async get_entry(id) {
      const e = entries.find((x) => x.id === id);
      return e ? okR('ok', { entry: ratedRow(e) }) : err('not_found', 'That shift no longer exists.');
    },
    async save_entry(draft, confirm) {
      await latency();
      const date = parseShiftDate(draft.date);
      if (!date) return invalid('date', 'Enter the date as YYYY-MM-DD or D.M.YYYY (e.g. 2026-09-23 or 23.9.2026).');
      const tIn = parseTimeInput(draft.time_in);
      if (!tIn) return invalid('time_in', 'Time In must be a valid time (e.g. 09:30).');
      const outRaw = draft.time_out.trim();
      const tOut = outRaw ? parseTimeInput(outRaw) : '';
      if (tOut === null) return invalid('time_out', 'Time Out must be a valid time (e.g. 17:00).');
      if (draft.id && !entries.some((e) => e.id === draft.id)) return err('not_found', 'That shift no longer exists.');
      const stored = entries.find((x) => x.id === draft.id);
      const note = cleanName(draft.note ?? stored?.note ?? '');
      const noteError = noteProblem(note);
      if (noteError) return invalid('note', noteError);
      const byRule = draft.break_auto === true;
      const typed = !byRule && draft.break_minutes !== undefined && draft.break_minutes !== null;
      const typedProblem = typed ? typedBreakProblem(draft.break_minutes, entryMinutes(tIn, tOut)) : null;
      if (typedProblem) return invalid('break_minutes', typedProblem);
      if (tOut && entryMinutes(tIn, tOut) > LONG_SHIFT_MINUTES) {
        const a = answerFor(confirm, 'long_entry');
        if (!a) return needs(longEntryConfirm(tIn, tOut));
        if (a.choice !== 'save') return okR('cancelled');
      }
      let e: WorkEntry = {
        id: draft.id ?? `m${++nextId}`,
        date,
        job_shift: draft.job_shift.trim(),
        time_in: tIn,
        time_out: tOut,
        ...(note ? { note } : {}),
      };
      // a break chosen by hand forgets the pause
      if (stored) e = withBreak(e, typed || byRule ? { ...breakOf(stored), paused_minutes: 0 } : breakOf(stored));
      if (typed) e = withBreak(e, { break_minutes: draft.break_minutes!, break_auto: false });
      else if (byRule) e = ruled(e);
      else {
        const settled = settleBreak(e, stored);
        if (settled.problem) return invalid('break_minutes', settled.problem);
        e = settled.entry;
      }
      const ov = answerFor(confirm, 'overlap');
      if (!ov) {
        const hits = newOverlaps(e, stored);
        if (hits.length) return needs(overlapConfirm(hits));
      } else if (ov.choice !== 'save') return okR('cancelled');
      const row = persist(e);
      if (!row) return err('save_failed', `The shift could not be saved.\n\n${saveFailMsg()}`);
      return okR('saved', { entry: row, token: fingerprint(e), before: stored ? { ...stored } : null });
    },
    async update_entry_field(id, field, value, confirm) {
      await latency();
      const e = entries.find((x) => x.id === id);
      if (!e) return err('not_found', 'That shift no longer exists.');
      const raw = value.replace(/\s*\+1\s*$/, '').trim();
      const parsed = parseTimeInput(raw);
      if (parsed === null) {
        if (raw === e[field]) return okR('ok', { unchanged: true });
        return invalid(field, field === 'time_in' ? 'Time In must be a valid time (e.g. 09:30).' : 'Time Out must be a valid time (e.g. 17:00).');
      }
      if (parsed === e[field]) return okR('ok', { unchanged: true });
      const settled = settleBreak({ ...e, [field]: parsed }, e);
      if (settled.problem) return invalid('break_minutes', settled.problem);
      const next = settled.entry;
      if (next.time_out && entryMinutes(next.time_in, next.time_out) > LONG_SHIFT_MINUTES) {
        const a = answerFor(confirm, 'long_entry');
        if (!a) return needs(longEntryConfirm(next.time_in, next.time_out));
        if (a.choice !== 'save') return okR('cancelled');
      }
      const ov = answerFor(confirm, 'overlap');
      if (!ov) {
        const hits = newOverlaps(next, e);
        if (hits.length) return needs(overlapConfirm(hits));
      } else if (ov.choice !== 'save') return okR('cancelled');
      const row = persist(next);
      if (!row) return err('save_failed', `The change could not be saved.\n\n${saveFailMsg()}`);
      return okR('saved', { entry: row, token: fingerprint(next), before: { ...e } });
    },
    async delete_entry(id, confirm) {
      await latency();
      const e = entries.find((x) => x.id === id);
      if (!e) return err('not_found', 'That shift no longer exists.');
      const description = describeEntry(e);
      const a = answerFor(confirm, 'delete_entry');
      if (!a) {
        return needs<'delete_entry'>({
          kind: 'delete_entry',
          title: 'Delete shift?',
          message: `Delete the shift ${description}?`,
          options: [
            { id: 'delete', label: 'Delete', variant: 'danger' },
            { id: 'cancel', label: 'Cancel', variant: 'neutral' },
          ],
          default: 'cancel',
          cancel: 'cancel',
          icon: 'warning',
          token: fingerprint(e),
          details: { time_in: e.time_in, time_out: e.time_out, description },
        });
      }
      if (a.token !== undefined && a.token !== fingerprint(e)) {
        return err('stale', 'Things changed in the meantime — please try again.');
      }
      if (a.choice !== 'delete') return okR('cancelled');
      if (controls.failSave) return err('save_failed', `The shift could not be deleted.\n\n${saveFailMsg()}`);
      entries = entries.filter((x) => x.id !== id);
      return okR('ok', { deleted: { ...e }, description });
    },
    async restore_entry(entry) {
      await latency();
      const row = persist({ ...entry });
      if (!row) return err('save_failed', `Could not restore the shift ${describeEntry(entry)}.`);
      return okR('saved', { entry: row });
    },
    async revert_entry(entry, token) {
      await latency();
      const current = entries.find((x) => x.id === entry?.id);
      if (!current) return err('not_found', 'That shift no longer exists.');
      if (fingerprint(current) !== token) {
        return err('stale', 'That shift was changed again since, so the earlier change was not undone.');
      }
      const description = describeEntry(entry);
      const row = persist({ ...entry });
      if (!row) return err('save_failed', `The change could not be undone.\n\n${saveFailMsg()}`);
      return okR('saved', { entry: row, description }, `Undid the change to the shift ${description}.`);
    },

    // ── shifts & settings ──
    async get_settings() {
      return okR('ok', { settings: structuredClone(settings), shifts: shiftList() });
    },
    async save_settings(draft: SettingsDraft) {
      await latency();
      const start = parseTimeInput(draft.default_start_time);
      if (!start) return invalid('default_start_time', 'Default start time must be a valid time (e.g. 09:30).');
      // the whole rate history, or one new rate from today
      let rates = settings.pay_rates;
      if (draft.pay_rates !== undefined) {
        if (!validRates(draft.pay_rates)) {
          return invalid('pay_rates', 'Give each pay rate a date of its own and a positive number (e.g. 20 or 20,50).');
        }
        rates = draft.pay_rates.map((r) => ({ ...r }));
      } else {
        const rate = parsePayRate(draft.pay_rate);
        if (rate === null) return invalid('pay_rate', 'Pay rate must be a positive number (e.g. 20 or 20,50).');
        if (rate !== todaysRate()) rates = withRateFrom(rates, toIsoDate(new Date()), rate);
      }
      const rate = rateOn(rates, toIsoDate(new Date()));
      const th = draft.ui_prefs.target_hours;
      if (!(th >= 1 && th <= 24)) return invalid('target_hours', 'Daily target must be between 1 and 24 hours.');
      // like storage._sheet_name_error; left out = unchanged
      const names = { employee_name: settings.employee_name, manager_name: settings.manager_name };
      for (const key of ['employee_name', 'manager_name'] as const) {
        const raw = draft[key];
        if (raw === undefined) continue;
        if (typeof raw === 'string' && BAD_NAME.test(raw)) {
          return invalid(key, "Names can't contain control characters.");
        }
        const name = typeof raw === 'string' ? raw.trim().replace(/\s+/g, ' ') : null;
        if (name === null || [...name].length > 60) return invalid(key, 'Keep names to at most 60 characters.');
        names[key] = name;
      }
      // like storage._rounding_error; left out = unchanged
      const rd = draft.rounding;
      if (
        rd !== undefined &&
        !(
          rd &&
          typeof rd === 'object' &&
          Object.keys(rd).sort().join() === 'enabled,mode,step' &&
          typeof rd.enabled === 'boolean' &&
          ROUND_MODES.includes(rd.mode) &&
          ROUND_STEPS.includes(rd.step)
        )
      ) {
        return invalid('rounding', 'Rounding must be up, down or to the nearest 15, 30 or 60 minutes.');
      }
      if (draft.break_rule !== undefined) {
        const problem = breakRuleError(draft.break_rule);
        if (problem) return invalid('break_rule', problem);
      }
      if (draft.reminders !== undefined) {
        const problem = remindersError(draft.reminders);
        if (problem) return invalid('reminders', problem);
      }
      if (draft.balance !== undefined) {
        const problem = balanceProblem(draft.balance);
        if (problem) return invalid('balance', problem.message);
      }
      if (draft.supplements !== undefined) {
        const problem = supplementsError(draft.supplements);
        if (problem) return invalid('supplements', problem);
      }
      if (controls.failSave) return err('save_failed', `Settings could not be written: ${saveFailMsg()}`);
      const job = draft.default_job_shift.trim();
      if (job && !shifts.some((s) => sameShift(s, job))) shifts = [...shifts, job];
      if (job) unhide(job);
      defaultUnset = false;
      settings = {
        appearance: draft.appearance,
        default_start_time: start,
        pay_rate: rate,
        pay_rate_text: String(rate),
        default_job_shift: job,
        export_format: draft.export_format,
        export_include_pay: draft.export_include_pay,
        // left out = unchanged, like Python
        export_include_names: draft.export_include_names ?? settings.export_include_names,
        ...names,
        rounding: rd ? { ...rd } : settings.rounding,
        pay_rates: rates,
        break_rule: draft.break_rule ? { ...draft.break_rule } : settings.break_rule,
        reminders: draft.reminders ? structuredClone(draft.reminders) : settings.reminders,
        autostart: settings.autostart,
        balance: draft.balance ? structuredClone(draft.balance) : settings.balance,
        supplements: draft.supplements ? draft.supplements.map(cleanSupplement) : settings.supplements,
        ui_prefs: { ...settings.ui_prefs, ...draft.ui_prefs },
      };
      return okR('saved', { settings: structuredClone(settings), shifts: shiftList() });
    },
    async save_ui_prefs(prefs: Partial<UiPrefs>) {
      if (controls.failSave) return err('save_failed', `Settings could not be written: ${saveFailMsg()}`);
      if (prefs.pet !== undefined && !['off', 'familiar', 'wizard'].includes(prefs.pet)) {
        return invalid('ui_prefs', 'pet must be off, familiar or wizard');
      }
      if (prefs.pet_name !== undefined) {
        const name = typeof prefs.pet_name === 'string' ? prefs.pet_name.trim().replace(/\s+/g, ' ') : null;
        // like storage._pet_name_error: control characters first, then length in code points
        if (name !== null && BAD_NAME.test(prefs.pet_name as string)) {
          return invalid('pet_name', "Pet names can't contain control characters.");
        }
        if (name === null || [...name].length > 24) return invalid('pet_name', 'Give your pet a name of at most 24 characters.');
        prefs = { ...prefs, pet_name: name };
      }
      if (prefs.pet_skin !== undefined && !(PET_SKIN_IDS as readonly unknown[]).includes(prefs.pet_skin)) {
        return invalid('ui_prefs', `pet_skin must be one of ${PET_SKIN_IDS.join(', ')}`);
      }
      if (prefs.zoom !== undefined && !ZOOM_LEVELS.includes(prefs.zoom)) {
        return invalid('ui_prefs', 'zoom must be 80 to 150 in steps of 10');
      }
      if (prefs.language !== undefined && !['en', 'fi'].includes(prefs.language)) {
        return invalid('ui_prefs', 'language must be en or fi');
      }
      settings = { ...settings, ui_prefs: { ...settings.ui_prefs, ...prefs } };
      return okR('saved', { settings: structuredClone(settings) });
    },
    async set_autostart(on) {
      await latency();
      if (controls.failSave) return err('save_failed', 'Windows did not accept the change (mock: save failures are switched on).');
      settings = { ...settings, autostart: { ...settings.autostart, on } };
      return okR('saved', { settings: structuredClone(settings) });
    },
    async add_job_shift(name) {
      const problem = jobShiftProblem(name);
      if (problem) return invalid('name', problem);
      const n = cleanName(name);
      if (shifts.some((s) => sameShift(s, n))) {
        return okR('ok', { added: false, shifts: shiftList() }, `'${n}' is already in the shift list.`);
      }
      if (controls.failSave) return err('save_failed', `The shift list could not be written: ${saveFailMsg('shifts.txt')}`);
      shifts = [...shifts, n];
      unhide(n);
      emitEvent('data:changed', { reason: 'shifts' });
      return okR('ok', { added: true, shifts: shiftList() });
    },
    async get_job_shifts() {
      return okR('ok', shiftRows());
    },
    async rename_job_shift(name, new_name, confirm) {
      const problem = jobShiftProblem(new_name);
      if (problem) return invalid('new_name', problem);
      const next = cleanName(new_name);
      const old = shiftRows().all.find((s) => sameShift(s.name, name));
      if (!old) return err('not_found', `'${name}' isn't in the shift list any more.`);
      if (next === old.name) return okR('ok', shiftRows());
      // a change of case is still the same shift
      const recased = sameShift(next, old.name);
      const target = recased ? undefined : shiftRows().all.find((s) => sameShift(s.name, next));
      const to = target?.name ?? next;
      const uses = entries.filter((e) => sameShift(e.job_shift, old.name) && e.job_shift !== to).length;
      let everywhere = false;
      if (uses) {
        const token = JSON.stringify([old.name, to, uses, !!target]);
        const a = answerFor(confirm, 'rename_shift');
        if (a && a.token !== token) return err('stale', 'Things changed in the meantime — please try again.');
        if (!a) {
          const past = `${uses} past ${uses === 1 ? 'entry' : 'entries'}`;
          const where = target?.hidden ? 'a hidden shift' : 'in the list';
          return needs<'rename_shift'>({
            kind: 'rename_shift',
            title: `Rename '${old.name}' to '${to}'?`,
            message:
              (target ? `'${to}' is already ${where}, so the two become one. ` : '') +
              (old.hidden ? `This renames it in ${past}.` : `Also rename it in ${past}?`),
            options: [
              { id: 'everywhere', label: old.hidden ? 'Rename' : 'Rename everywhere', variant: 'primary' },
              ...(old.hidden ? [] : [{ id: 'list' as const, label: 'Only in the list', variant: 'neutral' as const }]),
              { id: 'cancel', label: 'Cancel', variant: 'neutral' },
            ],
            default: 'everywhere',
            cancel: 'cancel',
            icon: 'question',
            token,
          });
        }
        if (a.choice === 'cancel') return okR('cancelled');
        everywhere = a.choice === 'everywhere';
      }
      await latency();
      if (controls.failSave) return shiftsNotSaved(`The shift could not be renamed: ${saveFailMsg()}`);
      const listed = shiftList();
      const kept = target && !target.hidden;
      shifts = kept ? listed.filter((s) => !sameShift(s, old.name)) : listed.map((s) => (sameShift(s, old.name) ? to : s));
      unhide(old.name);
      unhide(to);
      if (old.hidden && !target) hiddenShifts = [...hiddenShifts, to];
      if (everywhere) entries = entries.map((e) => (sameShift(e.job_shift, old.name) ? { ...e, job_shift: to } : e));
      else if (old.uses && !recased) hiddenShifts = [...hiddenShifts, old.name];
      if (sameShift(settings.default_job_shift, old.name)) settings = { ...settings, default_job_shift: to };
      if (session && sameShift(session.job, old.name)) session.job = to;
      return shiftsChanged();
    },
    async set_job_shift_hidden(name, hidden) {
      await latency();
      const row = shiftRows().all.find((s) => sameShift(s.name, name));
      if (!row) return err('not_found', `'${name}' isn't in the shift list any more.`);
      if (row.hidden === hidden) return okR('ok', shiftRows());
      const listed = shiftList();
      if (hidden && listed.length === 1) return invalid('name', 'Keep at least one shift in the list.');
      if (controls.failSave) return shiftsNotSaved(`The shift list could not be written: ${saveFailMsg('shifts.txt')}`);
      if (hidden) {
        shifts = listed.filter((s) => !sameShift(s, name));
        // one that nothing uses is simply gone
        if (row.uses || (session && sameShift(session.job, name))) hiddenShifts = [...hiddenShifts, row.name];
        if (sameShift(settings.default_job_shift, name)) defaultUnset = true;
      } else {
        unhide(name);
        shifts = [...listed, row.name];
      }
      return shiftsChanged();
    },
    async set_default_job_shift(name) {
      await latency();
      const row = shiftRows().all.find((s) => !s.hidden && sameShift(s.name, name));
      if (!row) return err('not_found', `'${name}' isn't in the shift list any more.`);
      if (controls.failSave) return shiftsNotSaved(`Settings could not be written: ${saveFailMsg()}`);
      defaultUnset = false;
      settings = { ...settings, default_job_shift: row.name };
      return shiftsChanged();
    },
    async reorder_job_shifts(names) {
      await latency();
      const listed = shiftList();
      const order = names.map((n) => listed.find((s) => sameShift(s, n)));
      if (order.length !== listed.length || !listed.every((s) => order.includes(s))) {
        return invalid('names', 'The shift list has changed. Please try again.');
      }
      if (controls.failSave) return shiftsNotSaved(`The shift list could not be written: ${saveFailMsg('shifts.txt')}`);
      shifts = order as string[];
      return shiftsChanged();
    },

    // ── time off and time balance ──
    async list_absences() {
      return okR('ok', { absences: absenceRows() });
    },
    async save_absence(draft) {
      await latency();
      if (draft.id && !absences.some((a) => a.id === draft.id)) return err('not_found', 'That time off no longer exists.');
      const from = parseDateInput(draft.from);
      const to = draft.to.trim() ? parseDateInput(draft.to, from ? fromIsoDate(from)! : undefined) : from;
      const problem = datesError({ from, to });
      if (problem || !from || !to) return invalid(problem?.field ?? 'from', problem?.message ?? '');
      if (!ABSENCE_KINDS.some((k) => k.kind === draft.kind)) return invalid('kind', 'Choose what kind of time off it is.');
      const note = cleanName(draft.note);
      const noteError = noteProblem(note);
      if (noteError) return invalid('note', noteError);
      return putAbsence({ id: draft.id ?? `mock-off-${nextId++}`, from, to, kind: draft.kind, note });
    },
    async delete_absence(id) {
      await latency();
      const deleted = absences.find((a) => a.id === id);
      if (!deleted) return err('not_found', 'That time off no longer exists.');
      if (controls.failSave) return err('save_failed', `The time off could not be deleted: ${saveFailMsg()}`);
      absences = absences.filter((a) => a.id !== id);
      absencesChanged();
      return okR('ok', { deleted: { ...deleted }, absences: absenceRows() });
    },
    async restore_absence(row) {
      await latency();
      if (!isAbsence(row)) return invalid('absence', 'That is not a saved time off.');
      const { id, from, to, kind } = row;
      const there = absences.find((a) => a.id === id);
      if (there) return invalid('from', takenText(there));
      return putAbsence({ id, from, to, kind, note: cleanName(row.note ?? '') }, 'restored');
    },
    async get_balance() {
      return okR('ok', { data: summarizeBalance(entries, absences, settings.balance, new Date()) });
    },

    // ── your data: folder, backups, restore ──
    async open_data_folder() {
      console.info('[mock] would open the data folder');
      return okR('ok');
    },
    async get_error_log_info() {
      await latency();
      return okR('ok', { ...mockErrorLog(), path: 'C:\\Users\\you\\AppData\\Roaming\\Tyoaikaweleho (mock)\\error.log' });
    },
    async save_error_log() {
      await wait(300);
      errorLogCopy = `C:\\Users\\you\\Documents\\Weleho error log ${toIsoDate(new Date())}.txt`;
      return okR('saved', { ...mockErrorLog(), path: errorLogCopy });
    },
    async reveal_error_log(copy?: boolean) {
      if (copy && !errorLogCopy) return err('not_found', 'No copy of the error log has been saved yet.');
      console.info('[mock] would show in folder:', copy ? errorLogCopy : 'error.log');
      return okR('ok');
    },
    async list_backups() {
      return okR('ok', {
        backups: backupList(),
        data_dir: 'C:\\Users\\you\\AppData\\Roaming\\Tyoaikaweleho (mock)',
        backups_dir: 'C:\\Users\\you\\AppData\\Roaming\\Tyoaikaweleho (mock)\\backups',
      });
    },
    async backup_now() {
      await latency();
      if (!entries.length) {
        return okR('ok', { backup: null, backups: backupList() }, 'Nothing to back up yet: no shifts have been saved.');
      }
      if (controls.failSave) return err('save_failed', `The backup could not be written:\n\n${saveFailMsg()}`);
      const name = `manual-${stamp(new Date())}.json`;
      backups = [snapshot('manual', name, new Date()), ...backups.filter((b) => b.info.name !== name)];
      return okR('saved', { backup: name, backups: backupList() }, `Backed up to backups\\${name}.`);
    },
    async restore_backup(name, confirm) {
      const b = backups.find((x) => x.info.name === name);
      if (!b) return invalid('name', 'That backup no longer exists.');
      const token = `${b.info.name}|${b.info.size}|${b.info.saved_at}`;
      const a = answerFor(confirm, 'restore_backup');
      if (a && a.token !== token) return err('stale', 'Things changed while the question was open. Try again.');
      if (!a) {
        const when = strftime(new Date(b.info.saved_at), '%a %d %b %Y, %H:%M');
        return needs<'restore_backup'>({
          kind: 'restore_backup',
          title: 'Restore backup',
          message:
            `Replace your shifts and settings with the copy from ${when} (${b.entries.length} shifts)? ` +
            `You have ${entries.length} shifts now.\n\nYour current data is copied to the backups folder first, so you can go back.`,
          options: [
            { id: 'restore', label: 'Restore', variant: 'danger' },
            { id: 'cancel', label: 'Cancel', variant: 'neutral' },
          ],
          default: 'cancel',
          cancel: 'cancel',
          icon: 'warning',
          token,
          details: { name: b.info.name, entries: b.entries.length, current_entries: entries.length, saved_at: b.info.saved_at },
        });
      }
      if (a.choice !== 'restore') return okR('cancelled');
      await latency();
      if (controls.failSave) return err('save_failed', `The backup could not be restored, nothing was changed:\n\n${saveFailMsg()}`);
      const safety = `pre-restore-${stamp(new Date())}.json`;
      const before = snapshot('pre-restore', safety, new Date());
      entries = b.entries.map((e) => ({ ...e }));
      settings = structuredClone(b.settings);
      shifts = [...b.shifts];
      hiddenShifts = [...b.hiddenShifts];
      defaultUnset = b.defaultUnset;
      absences = b.absences.map((a) => ({ ...a }));
      backups = [before, ...backups];
      emitEvent('data:changed', { reason: 'restore_backup' });
      emitEvent('timer:changed', timerState());
      return okR(
        'saved',
        {
          restored: b.info.name,
          safety_copy: safety,
          settings: structuredClone(settings),
          shifts: shiftList(),
          timer: timerState(),
          backups: backupList(),
        },
        `Restored the backup from ${b.info.saved_at.slice(0, 10)}. Your previous data is in backups\\${safety}.`,
      );
    },

    // ── stats ──
    async get_stats(startIso, endIso, granularity) {
      await latency();
      const start = fromIsoDate(startIso);
      const end = fromIsoDate(endIso);
      if (!start || !end || end < start || (end.getTime() - start.getTime()) / 86_400_000 > 3700) {
        return invalid('range', 'Pick an end date on or after the start date.');
      }
      const buckets = statsBuckets(start, end, granularity);
      const byKey = new Map(buckets.map((b) => [b.key, b]));
      type Part = { minutes: number; rate: number; extra: number };
      const all: Part[] = [];
      const bucketParts = new Map<string, Part[]>();
      const shiftParts = new Map<string, Part[]>();
      const put = (m: Map<string, Part[]>, k: string, p: Part) => m.set(k, [...(m.get(k) ?? []), p]);
      const byShift = new Map<string, { minutes: number; shifts: number }>();
      const days = new Set<string>();
      let open = 0;
      let longest: { entry: EntryRow; minutes: number } | null = null;
      let totalMin = 0;
      let totalShifts = 0;
      for (const e of entries) {
        if (e.date < startIso || e.date > endIso) continue;
        if (!e.time_out) {
          open++;
          continue;
        }
        const d = fromIsoDate(e.date)!;
        if (entryMinutes(e.time_in, e.time_out) <= 0) continue; // zero-length: not a shift (stats.summarize)
        const min = netMinutes(e);
        const part = { minutes: min, rate: rateOn(settings.pay_rates, e.date), extra: extraOf(e) };
        all.push(part);
        put(shiftParts, e.job_shift, part);
        const key =
          granularity === 'day' ? e.date : granularity === 'week' ? weekKey(d) : e.date.slice(0, 7);
        const b = byKey.get(key);
        if (b) {
          b.minutes += min;
          b.shifts += 1;
          put(bucketParts, key, part);
        }
        const s = byShift.get(e.job_shift) ?? { minutes: 0, shifts: 0 };
        s.minutes += min;
        s.shifts += 1;
        byShift.set(e.job_shift, s);
        days.add(e.date);
        totalMin += min;
        totalShifts += 1;
        if (!longest || min > longest.minutes) longest = { entry: ratedRow(e), minutes: min };
      }
      for (const b of buckets) b.earnings = earningsOf(bucketParts.get(b.key) ?? []);
      const earned = earningsOf(all);
      const worked = days.size;
      return okR('ok', {
        data: {
          start: startIso,
          end: endIso,
          granularity,
          pay_rate: todaysRate(),
          mixed_rates: new Set(all.map((p) => p.rate)).size > 1,
          buckets,
          totals: { minutes: totalMin, earnings: earned, shifts: totalShifts, worked_days: worked },
          by_shift: [...byShift.entries()]
            .map(([job_shift, s]) => ({ job_shift, minutes: s.minutes, earnings: earningsOf(shiftParts.get(job_shift) ?? []), shifts: s.shifts }))
            .sort((a, b) => b.minutes - a.minutes),
          avg_per_worked_day: worked
            ? { minutes: Math.round(totalMin / worked), earnings: money(earned / worked) }
            : { minutes: 0, earnings: 0 },
          longest,
          open_entries: open,
        },
      });
    },

    async get_stats_span() {
      await latency();
      const dates = entries.map((e) => e.date).sort();
      return okR('ok', { first: dates[0] ?? null, last: dates[dates.length - 1] ?? null });
    },

    // ── achievements ──
    async get_achievements() {
      await latency();
      const items = metNow();
      const known = achievementsSeen ?? {};
      return okR('ok', {
        items: withSeen(items, known),
        newly: items.filter((i) => i.met_on && !(i.id in known)).map((i) => i.id),
        first_run: achievementsSeen === null,
      });
    },
    async ack_achievements(ids) {
      await latency();
      if (!Array.isArray(ids) || ids.some((id) => typeof id !== 'string' || !ACHIEVEMENT_IDS.has(id))) {
        return invalid('ids', 'Unknown achievement.');
      }
      if (controls.failSave) return err('save_failed', `Achievements could not be saved: ${saveFailMsg()}`);
      const items = metNow();
      const seen = { ...(achievementsSeen ?? {}) };
      for (const i of items) {
        if (i.met_on && ids.includes(i.id) && !(i.id in seen)) seen[i.id] = i.met_on;
      }
      achievementsSeen = seen;
      return okR('ok');
    },
    async get_pet_stats() {
      await latency();
      const stats = petStats(entries, new Date(), daysOff(absences).keys());
      // &petxp=900: that many extra lifetime hours, to see the high levels
      const extra = Math.max(0, Number(q.get('petxp')) || 0) * 60;
      return okR('ok', { ...stats, lifetime_minutes: stats.lifetime_minutes + extra });
    },
    // personal records (Hall of fame)
    async get_records() {
      await latency();
      return okR('ok', computeRecords(entries, settings.ui_prefs.target_hours, new Date(), toRow, daysOff(absences).keys()));
    },

    // ── import / export / OCR ──
    async export_month(year, m) {
      await wait(400);
      lastExport = `C:\\Users\\you\\Documents\\Hours ${monthLabel(year, m)}.xlsx`;
      return okR('saved', { path: lastExport }, `Timesheet saved to:\n${lastExport}`);
    },
    async reveal_export() {
      if (!lastExport) return err('not_found', 'Nothing has been exported yet.');
      console.info('[mock] would show in folder:', lastExport);
      return okR('ok');
    },
    async import_excel() {
      await wait(500);
      const base = new Date();
      base.setDate(base.getDate() - 1);
      const added: WorkEntry[] = [
        { id: `m${++nextId}`, date: toIsoDate(base), job_shift: 'Warehouse', time_in: '12:00', time_out: '16:30' },
      ];
      if (controls.failSave) return err('save_failed', `Import could not be saved.\n\n${saveFailMsg()}`);
      entries.push(...added);
      entries.sort(sortEntries);
      return okR('ok', { imported: added.length, skipped: 1, files: 1, errors: [], notes: [], ...rememberImport(added) });
    },
    async undo_import(token) {
      await latency();
      const gone = () => err('stale', 'That import can no longer be undone.');
      const last = lastImport;
      if (!last || token !== last.token) return gone();
      if (controls.failSave) return err('save_failed', `The import could not be undone:\n\n${saveFailMsg()}`);
      const there = entries.filter((e) => last.rows.has(e.id));
      const same = new Set(there.filter((e) => fingerprint(e) === last.rows.get(e.id)).map((e) => e.id));
      entries = entries.filter((e) => !same.has(e.id));
      lastImport = null;
      const removed = same.size;
      if (!removed) return gone();
      const kept = there.length - removed;
      let msg = removed === 1 ? 'Removed 1 imported shift.' : `Removed ${removed} imported shifts.`;
      if (kept) msg += kept === 1 ? ' 1 was edited since and stays.' : ` ${kept} were edited since and stay.`;
      emitEvent('data:changed', { reason: 'restore' });
      return okR('saved', { removed, kept }, msg);
    },
    // export a date range (CSV or Simple workbook)
    async export_range(start, end, kind) {
      await wait(400);
      if (kind !== 'xlsx' && kind !== 'csv') return invalid('kind', 'Export as xlsx or csv.');
      const a = fromIsoDate(start);
      const b = fromIsoDate(end);
      if (!a || !b || b < a) return invalid('range', 'Pick a valid date range.');
      const dm = (d: Date) => `${d.getDate()}.${d.getMonth() + 1}.`;
      const label =
        a.getFullYear() === b.getFullYear()
          ? `${dm(a)}–${dm(b)}${b.getFullYear()}`
          : `${dm(a)}${a.getFullYear()}–${dm(b)}${b.getFullYear()}`;
      lastExport = `C:\\Users\\you\\Documents\\Hours ${label}.${kind}`;
      return okR('saved', { path: lastExport }, `Hours saved to:\n${lastExport}`);
    },
    async ocr_pick_and_extract() {
      await wait(700);
      if (!dlc.ocr_available) return err('dlc_unavailable', 'Install the DLC to import from images.');
      const d = new Date();
      d.setDate(d.getDate() - 2);
      return okR('ok', {
        candidates: [
          { date: toIsoDate(d), job_shift: 'Sales', time_in: '09:00', time_out: '17:00', raw_line: `${toIsoDate(d)} Sales 09:00-17:00`, confidence: 'ok' },
          { date: toIsoDate(d), job_shift: 'Support', time_in: '17:30', time_out: '2l:00', raw_line: 'Support 17:30-2l:00', confidence: 'uncertain' },
        ],
        errors: [],
      });
    },
    async ocr_save(rows: OcrRow[]) {
      await latency();
      if (controls.failSave) return err('save_failed', `Rows could not be saved.\n\n${saveFailMsg()}`);
      const added: WorkEntry[] = [];
      let invalidSkipped = 0;
      for (const r of rows) {
        const date = parseShiftDate(r.date);
        const tIn = parseTimeInput(r.time_in);
        if (!date || !tIn) {
          invalidSkipped++;
          continue;
        }
        added.push({ id: `m${++nextId}`, date, job_shift: r.job_shift, time_in: tIn, time_out: parseTimeInput(r.time_out) ?? '' });
      }
      entries.push(...added);
      entries.sort(sortEntries);
      return okR('saved', { imported: added.length, skipped: 0, invalid_skipped: invalidSkipped, ...rememberImport(added) });
    },

    // ── updates & DLC ──
    async check_updates() {
      await wait(600);
      if (q.has('certfail')) return err('network', `Could not check for updates:\n${CERT_FAIL}`);
      const latest = q.has('update') ? '2.1.0' : VERSION;
      const available = latest !== VERSION;
      if (available) emitEvent('update:available', { version: latest, current: VERSION });
      return okR('ok', {
        app: { current: VERSION, latest, available },
        dlc: dlc.version ? { current: dlc.version, latest: dlc.version, available: false } : null,
      });
    },
    async open_download_page() {
      console.info('[mock] would open the releases page');
      return okR('ok');
    },
    async install_update() {
      await wait(300);
      if (q.has('certfail')) return err('update_failed', `The update could not be installed:\n\n${CERT_FAIL}`);
      return err('not_frozen', 'Updates can only be installed from the installed app, not when running from source.');
    },
    async get_dlc_status() {
      return okR('ok', { dlc: { ...dlc } });
    },
    async dlc_install() {
      if (dlc.built_in) return { ...err('dlc_failed', DLC_BUILT_IN), dlc: { ...dlc } };
      await wait(1500);
      dlc = { state: 'ok', version: '1.0.2', update_version: null, message: null, ocr_available: true, built_in: false };
      emitEvent('dlc:status', { ...dlc });
      return okR('ok', { verified: true, dlc: { ...dlc } });
    },
    async dlc_remove(confirm) {
      if (dlc.built_in) return { ...err('dlc_failed', DLC_BUILT_IN), dlc: { ...dlc } };
      const a = answerFor(confirm, 'remove_dlc');
      if (!a) {
        const opts: ConfirmOption[] = [
          { id: 'remove', label: 'Remove', variant: 'danger' },
          { id: 'cancel', label: 'Cancel', variant: 'neutral' },
        ];
        return needs<'remove_dlc'>({
          kind: 'remove_dlc',
          title: 'Remove DLC?',
          message: 'Remove the DLC? Import from image will no longer be available.',
          options: opts,
          default: 'cancel',
          cancel: 'cancel',
          icon: 'warning',
        });
      }
      if (a.choice !== 'remove') return okR('cancelled', { dlc: { ...dlc } });
      await wait(400);
      dlc = { state: 'missing', version: null, update_version: null, message: null, ocr_available: false, built_in: false };
      emitEvent('dlc:status', { ...dlc });
      return okR('ok', { dlc: { ...dlc } });
    },
  };

  return api;
}
