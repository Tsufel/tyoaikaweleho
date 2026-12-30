import { rangeText } from '../../lib/absences';
import type {
  Appearance,
  BalanceRule,
  BreakRule,
  DlcStatus,
  ExportFormat,
  PayRateRow,
  Reminders,
  RoundMode,
  RoundStep,
  Settings,
  SettingsDraft,
  Supplement,
  VersionCheck,
} from '../../lib/api/types';
import { balanceDefault, balanceProblem, hoursUnclear, parseSigned, signedClock, signedText, type BalanceField } from '../../lib/balance';
import { BREAK_RULE_DEFAULT, breakRuleError } from '../../lib/breaks';
import { t } from '../../lib/i18n';
import { PAY_RATES_START, rateOn, withoutRepeats, withRateFrom } from '../../lib/pay';
import { REMINDERS_DEFAULT, remindersError } from '../../lib/reminders';
import { SHORTCUT_GROUPS, type ShortcutRow } from '../../lib/shortcutList';
import { formatMoney, fromIsoDate, parseDateInput, parsePayRate, parseTimeInput, toIsoDate } from '../../lib/time';

/** Which shifts a changed pay rate counts for. */
export type PayFrom = 'today' | 'date' | 'all';

/** Editable Settings form state (raw text where the user types). */
export interface SettingsForm {
  appearance: Appearance;
  default_start_time: string;
  pay_rate: string;
  default_job_shift: string;
  export_format: ExportFormat;
  export_include_pay: boolean;
  export_include_names: boolean;
  employee_name: string;
  manager_name: string;
  target_hours: number;
  round_enabled: boolean;
  round_mode: RoundMode;
  /** Segmented wants strings: '15' | '30' | '60'. */
  round_step: `${RoundStep}`;
  /** The rate in effect when the form opened; pay_rate differing from it is a new rate. */
  pay_now: number;
  pay_from: PayFrom;
  pay_from_date: string;
  /** The rate history without the change typed in pay_rate (see payHistory). */
  pay_rows: PayRateRow[];
  supplements: Supplement[];
  break_enabled: boolean;
  /** Hours: '6', '6,5' or '6:30'. */
  break_shift: string;
  /** Minutes. */
  break_deduct: string;
  remind_long: boolean;
  /** Whole hours. */
  remind_hours: string;
  remind_start: boolean;
  remind_time: string;
  /** Monday = 0. */
  remind_days: number[];
  balance_enabled: boolean;
  /** Hours a day, like break_shift. */
  balance_hours: string;
  /** The work week, Monday = 0. */
  balance_days: number[];
  /** '1.1.2027' */
  balance_from: string;
  /** Signed hours: '-3:30', '7,5' */
  balance_opening: string;
}

export type FormField =
  | 'default_start_time'
  | 'pay_rate'
  | 'pay_rates'
  | 'supplements'
  | 'default_job_shift'
  | 'target_hours'
  | 'employee_name'
  | 'manager_name'
  | 'rounding'
  | 'break_rule'
  | 'reminders'
  | 'balance';

export const TARGET_MIN = 1;
export const TARGET_MAX = 24;
export const TARGET_STEP = 0.5;

// ── Pay rate history ─────────────────────────────────────────────

/** The rate every install starts with. */
const UNSET_PAY_RATE = 20;

/** Someone still on the preset rate is telling us their rate, not a raise. */
const defaultPayFrom = (rows: readonly PayRateRow[]): PayFrom =>
  rows.length === 1 && rows[0].rate === UNSET_PAY_RATE ? 'all' : 'today';

/** Copies: the form, the settings and the draft never share a rule. */
const copyRules = (rules: readonly Supplement[]): Supplement[] => rules.map((r) => ({ ...r, days: [...r.days] }));

/** The pay part of the form for a rate history. */
function payFields(rows: readonly PayRateRow[], text: string, rate: number) {
  return {
    pay_rate: text,
    pay_now: parsePayRate(text) ?? rate,
    pay_from: defaultPayFrom(rows),
    pay_from_date: '',
    pay_rows: rows.map((r) => ({ ...r })),
  };
}

/** The pay rate field holds a rate other than the one in effect. */
export function payChanged(f: SettingsForm): boolean {
  const rate = parsePayRate(f.pay_rate);
  return rate !== null && rate !== f.pay_now;
}

/** The rate history Save would store, or null while the rate or its date
 *  can't be read or the date's year is unclear. A new rate replaces the ones
 *  between its date and today; raises dated ahead stay. */
export function payHistory(f: SettingsForm, today: string = toIsoDate(new Date())): PayRateRow[] | null {
  const rate = parsePayRate(f.pay_rate);
  if (rate === null) return null;
  if (!payChanged(f)) return f.pay_rows;
  if (f.pay_from === 'all') return [{ from: PAY_RATES_START, rate }];
  const from = f.pay_from === 'today' ? today : parseDateInput(f.pay_from_date);
  if (!from || (f.pay_from === 'date' && yearError(f.pay_from_date, fromIsoDate(today) ?? undefined))) return null;
  return withoutRepeats(withRateFrom(f.pay_rows.filter((r) => r.from < from || r.from > today), from, rate));
}

/** The form with `rows` as its history (a row was added or removed). */
export function withPayRows(f: SettingsForm, rows: readonly PayRateRow[], today: string = toIsoDate(new Date())): SettingsForm {
  const rate = rateOn(rows, today);
  return { ...f, ...payFields(rows, String(rate), rate) };
}

/** Why the new rate's date can't be saved, or null. */
export function payDateError(f: SettingsForm): string | null {
  if (!payChanged(f) || f.pay_from !== 'date') return null;
  if (parseDateInput(f.pay_from_date)) return yearError(f.pay_from_date) || null;
  return t('Enter the date the new rate starts (e.g. 1.2.2027).');
}

// ── Dates without a year ─────────────────────────────────────────

const noYear = (raw: string) => /^\s*\d{1,2}\.\d{1,2}\.?\s*$/.test(raw);

/** The line under a date field typed without its year: which one it gets. */
export function yearNote(raw: string): string {
  const iso = noYear(raw) ? parseDateInput(raw) : null;
  return iso ? t('Read as {day}.', { day: rangeText({ from: iso, to: iso }) }) : '';
}

/** Asks for the year of a date typed without one that has passed this year:
 *  "1.1." in December may well be next year's. '' when it's clear. */
export function yearError(raw: string, today: Date = new Date()): string {
  const iso = noYear(raw) ? parseDateInput(raw, today) : null;
  if (!iso || iso >= toIsoDate(today)) return '';
  const [, month, day] = iso.split('-').map(Number);
  const year = today.getFullYear();
  return t('Which year? Type {day}{past} or {day}{next}.', { day: `${day}.${month}.`, past: year, next: year + 1 });
}

// ── What the server couldn't explain ─────────────────────────────

/** Asks for hours like "7.30" another way; '' when they're clear. */
export const hoursError = (raw: string): string => (hoursUnclear(raw) ? t('Type the hours like 7:30 or 7,5.') : '');

/** A field Save has to ask about before it sends the form, or null. */
export function typedError(f: SettingsForm): { field: FormField; message: string } | null {
  const pay = payDateError(f);
  if (pay) return { field: 'pay_rates', message: pay };
  const shift = f.break_enabled && hoursError(f.break_shift);
  if (shift) return { field: 'break_rule', message: shift };
  const balance = f.balance_enabled && balanceError(f);
  return balance ? { field: 'balance', message: balance } : null;
}

function balanceError(f: SettingsForm): string {
  switch (balanceProblem(balanceOf(f))?.field) {
    case undefined:
      return yearError(f.balance_from);
    case 'day_minutes':
      return hoursError(f.balance_hours);
    case 'opening_minutes':
      return hoursError(f.balance_opening);
    default:
      return '';
  }
}

// ── Automatic break ──────────────────────────────────────────────

/** '6', '6,5' or '6:30' hours → minutes, else null. */
export function parseHours(raw: string): number | null {
  if (hoursUnclear(raw)) return null;
  const s = raw.trim().replace(',', '.');
  const clock = /^(\d{1,2}):([0-5]\d)$/.exec(s);
  if (clock) return +clock[1] * 60 + +clock[2];
  return /^\d{1,2}(\.\d+)?$/.test(s) ? Math.round(Number(s) * 60) : null;
}

/** Minutes as parseHours reads them: 360 → '6', 390 → '6:30'. */
export function hoursText(minutes: number): string {
  const m = minutes % 60;
  return `${Math.floor(minutes / 60)}${m ? `:${String(m).padStart(2, '0')}` : ''}`;
}

/** The form's rule. What can't be read comes out as NaN, which no check lets
 *  through; with the rule off it's the default instead, so Save isn't held
 *  up by fields that aren't on screen. */
export function breakRuleOf(f: SettingsForm): BreakRule {
  const shift = parseHours(f.break_shift);
  const deduct = /^\d{1,3}$/.test(f.break_deduct.trim()) ? Number(f.break_deduct) : null;
  const rule = { enabled: !!f.break_enabled, min_shift_minutes: shift ?? NaN, deduct_minutes: deduct ?? NaN };
  return !rule.enabled && breakRuleError(rule) ? { ...BREAK_RULE_DEFAULT } : rule;
}

// ── Reminders ────────────────────────────────────────────────────

/** The form's reminders. As with the break, what can't be read isn't let
 *  through, unless its reminder is off and the field isn't on screen. */
export function remindersOf(f: SettingsForm): Reminders {
  const hours = /^\d{1,2}$/.test(f.remind_hours.trim()) ? Number(f.remind_hours) : NaN;
  const hoursOk = hours >= 1 && hours <= 23;
  return {
    long: !!f.remind_long,
    long_hours: f.remind_long || hoursOk ? hours : REMINDERS_DEFAULT.long_hours,
    start: !!f.remind_start,
    start_time: parseTimeInput(f.remind_time) ?? (f.remind_start ? f.remind_time.trim() : REMINDERS_DEFAULT.start_time),
    start_days: [...f.remind_days].sort((a, b) => a - b),
  };
}

/** The reminder field a refused save is about. */
export function reminderFault(f: SettingsForm): 'hours' | 'time' | 'days' {
  const r = remindersOf(f);
  if (remindersError({ ...REMINDERS_DEFAULT, long_hours: r.long_hours })) return 'hours';
  return r.start && !r.start_days.length && parseTimeInput(f.remind_time) ? 'days' : 'time';
}

// ── Time balance ─────────────────────────────────────────────────

/** The form's balance rule. As with the break: what can't be read isn't let
 *  through, unless it's off and the fields aren't on screen. */
export function balanceOf(f: SettingsForm): BalanceRule {
  const rule: BalanceRule = {
    enabled: !!f.balance_enabled,
    from: parseDateInput(f.balance_from) ?? '',
    day_minutes: parseHours(f.balance_hours) ?? NaN,
    days: [...f.balance_days].sort((a, b) => a - b),
    opening_minutes: parseSigned(f.balance_opening) ?? NaN,
  };
  return !rule.enabled && balanceProblem(rule) ? balanceDefault() : rule;
}

/** The start and the opening balance as they're read, or '' when they can't be. */
export function balanceRead(f: SettingsForm): string {
  const from = parseDateInput(f.balance_from);
  const opening = parseSigned(f.balance_opening);
  if (!from || opening === null) return '';
  return t('Counts from {day} with {time}.', { day: rangeText({ from, to: from }), time: signedText(opening) });
}

/** The balance field a refused save is about. */
export const balanceFault = (f: SettingsForm): BalanceField => balanceProblem(balanceOf(f))?.field ?? 'from';

export function toggleDay(days: readonly number[], day: number): number[] {
  return days.includes(day) ? days.filter((d) => d !== day) : [...days, day].sort((a, b) => a - b);
}

export function formFromSettings(s: Settings, today: string = toIsoDate(new Date())): SettingsForm {
  const rule = s.break_rule ?? BREAK_RULE_DEFAULT;
  const remind = s.reminders ?? REMINDERS_DEFAULT;
  const balance = s.balance ?? balanceDefault();
  const rows = s.pay_rates?.length ? s.pay_rates : [{ from: PAY_RATES_START, rate: s.pay_rate }];
  // not s.pay_rate alone: a planned raise may have started since it was loaded
  const rate = rateOn(rows, today);
  return {
    appearance: s.appearance,
    default_start_time: s.default_start_time,
    ...payFields(rows, (rate === s.pay_rate && s.pay_rate_text) || String(rate), rate),
    supplements: copyRules(s.supplements ?? []),
    default_job_shift: s.default_job_shift,
    export_format: s.export_format,
    export_include_pay: s.export_include_pay,
    export_include_names: !!s.export_include_names,
    employee_name: s.employee_name ?? '',
    manager_name: s.manager_name ?? '',
    target_hours: s.ui_prefs.target_hours,
    round_enabled: !!s.rounding?.enabled,
    round_mode: s.rounding?.mode ?? 'nearest',
    round_step: `${s.rounding?.step ?? 30}`,
    break_enabled: !!rule.enabled,
    break_shift: hoursText(rule.min_shift_minutes),
    break_deduct: String(rule.deduct_minutes),
    remind_long: remind.long,
    remind_hours: String(remind.long_hours),
    remind_start: remind.start,
    remind_time: remind.start_time,
    remind_days: [...remind.start_days],
    balance_enabled: !!balance.enabled,
    balance_hours: hoursText(balance.day_minutes),
    balance_days: [...balance.days],
    balance_from: rangeText({ from: balance.from, to: balance.from }),
    balance_opening: signedClock(balance.opening_minutes),
  };
}

/** What the v1.3 view compared to decide whether Back should ask. */
export function snapshot(f: SettingsForm): string {
  return JSON.stringify([
    f.default_start_time.trim(),
    payHistory(f) ?? [f.pay_rate.trim(), f.pay_from, f.pay_from_date.trim()],
    f.supplements,
    f.default_job_shift.trim(),
    f.export_format,
    !!f.export_include_pay,
    f.appearance,
    f.target_hours,
    f.employee_name.trim(),
    f.manager_name.trim(),
    !!f.export_include_names,
    !!f.round_enabled,
    f.round_mode,
    f.round_step,
    !!f.break_enabled,
    f.break_shift.trim(),
    f.break_deduct.trim(),
    !!f.remind_long,
    f.remind_hours.trim(),
    !!f.remind_start,
    f.remind_time.trim(),
    f.remind_days,
    !!f.balance_enabled,
    f.balance_hours.trim(),
    f.balance_days,
    f.balance_from.trim(),
    f.balance_opening.trim(),
  ]);
}

export const isDirty = (initial: SettingsForm, current: SettingsForm) => snapshot(initial) !== snapshot(current);

/** Lulz / Reduce effects are saved instantly, so they come from the live settings. */
export function draftFromForm(f: SettingsForm, live: Settings): SettingsDraft {
  // always sent when readable: pay_rate alone would mean "from today"
  const pay_rates = payHistory(f);
  return {
    appearance: f.appearance,
    default_start_time: f.default_start_time.trim(),
    pay_rate: f.pay_rate.trim(),
    ...(pay_rates && { pay_rates: pay_rates.map((r) => ({ from: r.from, rate: r.rate })) }),
    supplements: copyRules(f.supplements),
    default_job_shift: f.default_job_shift.trim(),
    export_format: f.export_format,
    export_include_pay: !!f.export_include_pay,
    export_include_names: !!f.export_include_names,
    employee_name: f.employee_name.trim(),
    manager_name: f.manager_name.trim(),
    rounding: { enabled: !!f.round_enabled, mode: f.round_mode, step: Number(f.round_step) as RoundStep },
    break_rule: breakRuleOf(f),
    reminders: remindersOf(f),
    balance: balanceOf(f),
    ui_prefs: { ...live.ui_prefs, target_hours: f.target_hours },
  };
}

export function clampTarget(h: number): number {
  if (!Number.isFinite(h)) return 8;
  const stepped = Math.round(h / TARGET_STEP) * TARGET_STEP;
  return Math.min(TARGET_MAX, Math.max(TARGET_MIN, stepped));
}

export function formatTarget(h: number): string {
  const whole = Math.floor(h);
  const min = Math.round((h - whole) * 60);
  return min ? `${whole} h ${min} min` : `${whole} h`;
}

/** Server field name → form field (unknown fields map to null). */
export function fieldOf(name: string | undefined): FormField | null {
  switch (name) {
    case 'default_start_time':
    case 'pay_rate':
    case 'pay_rates':
    case 'supplements':
    case 'default_job_shift':
    case 'target_hours':
    case 'employee_name':
    case 'manager_name':
    case 'rounding':
    case 'break_rule':
    case 'reminders':
    case 'balance':
      return name;
    default:
      return null;
  }
}

/** Preview of the hourly rate for the hint line, or null when unparsable. */
export function payPreview(rate: number | null, targetHours: number): string | null {
  if (rate === null) return null;
  return t('{money} for a {hours} day', { money: formatMoney(rate * targetHours), hours: formatTarget(targetHours) });
}

/** Rates above this get a "check the decimal point" nudge. */
export const HIGH_PAY_RATE = 200;

/** Non-blocking warning for a suspiciously high hourly rate, else null. */
export function payRateWarning(rate: number | null): string | null {
  if (rate === null || !(rate > HIGH_PAY_RATE)) return null;
  return t("That's a high hourly rate. Check the decimal point.");
}

// ── Updates ──────────────────────────────────────────────────────

export type CheckState =
  | { kind: 'idle' }
  | { kind: 'checking' }
  | { kind: 'uptodate'; version: string; dlcNote: string | null; at: number }
  | { kind: 'available'; version: string; current: string }
  | { kind: 'error'; message: string };

export function dlcNewerNote(dlc: VersionCheck | null | undefined): string | null {
  if (!dlc?.available || !dlc.latest) return null;
  return t('A newer Image OCR DLC (v{version}) is available — see the DLC Store below.', { version: dlc.latest });
}

export function checkOutcome(
  app: VersionCheck,
  dlc: VersionCheck | null | undefined,
  installed: string,
  now = Date.now(),
): CheckState {
  if (app.available && app.latest) return { kind: 'available', version: app.latest, current: app.current ?? installed };
  return { kind: 'uptodate', version: app.current ?? installed, dlcNote: dlcNewerNote(dlc), at: now };
}

/** v1.3 manual-check text. */
export function upToDateMessage(version: string, dlcNote: string | null): string {
  return t("You're up to date (v{version}).", { version }) + (dlcNote ? `\n\n${dlcNote}` : '');
}

export function updatePromptMessage(version: string, current: string): string {
  return [
    t('Version {version} is available (you have {current}).', { version, current }),
    t('Download and install now?'),
    t('(The app will close and relaunch automatically.)'),
  ].join('\n\n');
}

// ── DLC ──────────────────────────────────────────────────────────

export type DlcAction = 'install' | 'update' | 'remove';

export interface DlcView {
  tone: 'idle' | 'ok' | 'update' | 'warning';
  badge: string;
  headline: string;
  detail: string | null;
  primary: { action: 'install' | 'update'; label: string } | null;
  canRemove: boolean;
}

/** The four DLC Store states: missing, installed, installed + update, incompatible.
 *  Run from source (built_in) the card only tells what's there. */
export function dlcView(d: DlcStatus): DlcView {
  if (d.built_in) {
    const { tone, badge, headline } = dlcView({ ...d, built_in: false, update_version: null });
    const detail = [d.message, t('Comes with the source folder.')].filter(Boolean).join(' ');
    return { tone, badge, headline, detail, primary: null, canRemove: false };
  }
  if (d.state === 'missing') {
    return {
      tone: 'idle',
      badge: t('Not installed'),
      headline: t('Image OCR'),
      detail: null,
      primary: { action: 'install', label: t('Install Image OCR') },
      canRemove: false,
    };
  }
  if (d.state === 'incompatible') {
    return {
      tone: 'warning',
      badge: d.version ? t('v{version} · needs update', { version: d.version }) : t('Needs update'),
      headline: t('Image OCR — not compatible with this app version'),
      detail: d.message ?? t('Update the DLC to use Import from image again.'),
      primary: {
        action: 'update',
        label: d.update_version ? t('Update to v{version}', { version: d.update_version }) : t('Update Image OCR'),
      },
      canRemove: true,
    };
  }
  if (d.update_version) {
    return {
      tone: 'update',
      badge: `v${d.version ?? '?'} → v${d.update_version}`,
      headline: t('Image OCR — installed, update available'),
      detail: d.message,
      primary: { action: 'update', label: t('Update to v{version}', { version: d.update_version }) },
      canRemove: true,
    };
  }
  return {
    tone: 'ok',
    badge: d.version ? `v${d.version}` : t('Installed'),
    headline: d.version ? t('Image OCR — installed (v{version})', { version: d.version }) : t('Image OCR — installed'),
    detail: d.message,
    primary: null,
    canRemove: true,
  };
}

export function dlcInstalledMessage(d: DlcStatus): string {
  let parts: (string | null)[];
  if (d.state === 'incompatible') {
    parts = [t("The Image OCR DLC was downloaded, but it can't be used with this app version."), d.message];
  } else {
    parts = [
      t('Image OCR DLC installed! ✅'),
      t(d.ocr_available ? 'Import ▸ From image (OCR) is ready to use.' : 'Restart the app to activate Import ▸ From image.'),
      t('Uses Windows built-in OCR — no extra software needed.\nFor best results with Finnish timesheets, ensure Finnish\nis added in Windows Settings → Language.'),
    ];
  }
  return parts.filter(Boolean).join('\n\n');
}

// ── Shortcuts table (v1.3 _SHORTCUTS) ────────────────────────────
// Kept in lib/shortcutList.ts so the cheat sheet and this page can't drift.

export const SHORTCUTS: ShortcutRow[] = SHORTCUT_GROUPS.flatMap((g) => g.rows);
