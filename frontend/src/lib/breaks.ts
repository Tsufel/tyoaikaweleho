import type { BreakRule } from './api/types';
import { t } from './i18n';
import { formatDuration } from './time';

// Settings → Automatic break. The rule runs in Python (utils.apply_break_rule)
// as a shift is saved; this copy previews it and serves the dev mock.

export const BREAK_RULE_DEFAULT: BreakRule = { enabled: false, min_shift_minutes: 360, deduct_minutes: 30 };
/** storage.BREAK_MAX, storage.BREAK_SHIFT_MAX */
export const BREAK_MAX = 240;
export const BREAK_SHIFT_MAX = 24 * 60 - 1;

/** The automatic break of a shift this long on the clock; 0 for none. */
export function autoBreak(gross: number, rule: BreakRule): number {
  return rule.enabled && gross >= rule.min_shift_minutes && rule.deduct_minutes < gross ? rule.deduct_minutes : 0;
}

/** A shift's break, as WorkEntry stores it. */
export interface ShiftBreak {
  break_minutes: number;
  break_auto: boolean;
  paused_minutes?: number;
}

/** utils.apply_break_rule: the break a closed shift is saved with, at least
 *  as long as it was paused. */
export function breakByRule(
  gross: number,
  rule: BreakRule,
  now: ShiftBreak = { break_minutes: 0, break_auto: false },
): ShiftBreak {
  if (gross <= 0) return { ...now, break_minutes: 0, break_auto: false };
  const paused = Math.min(now.paused_minutes ?? 0, gross - 1);
  if (rule.enabled) return { ...now, break_minutes: Math.max(paused, autoBreak(gross, rule)), break_auto: true };
  return { ...now, break_minutes: Math.max(paused, now.break_minutes >= gross ? 0 : now.break_minutes) };
}

/** The break of a shift from the timer: its paused time, or the automatic
 *  break when that's longer (it then keeps the paused time for later edits).
 *  Always at least a minute shorter than the shift. */
export function timerBreak(gross: number, pausedMinutes: number, rule: BreakRule): ShiftBreak {
  const byRule = breakByRule(gross, rule);
  const paused = Math.min(pausedMinutes, gross - 1);
  if (paused > byRule.break_minutes) return { break_minutes: paused, break_auto: false };
  return paused > 0 ? { ...byRule, paused_minutes: paused } : byRule;
}

/** The paused time as saved with a rounded shift: the nearest 15 minutes, so
 *  whole steps on the clock stay whole when paid. Unchanged when the shift's
 *  length isn't a whole step, or nothing of the shift would be left. */
export function roundPause(gross: number, pausedMinutes: number, step: number): number {
  const near = Math.round(pausedMinutes / 15) * 15;
  return gross % step === 0 && near < gross ? near : pausedMinutes;
}

/** The break a shift is saved with when the user doesn't type one
 *  (ShiftController._settle_break). `stored` is null for a new shift; a
 *  shift whose times didn't change keeps its break. */
export function untypedBreak(
  stored: (ShiftBreak & { gross_minutes: number | null }) | null,
  timesChanged: boolean,
  gross: number,
  rule: BreakRule,
): number {
  if (!stored) return autoBreak(gross, rule);
  if (!timesChanged) return stored.break_minutes;
  if (stored.break_auto || !stored.gross_minutes) return breakByRule(gross, rule, stored).break_minutes;
  return gross > 0 ? stored.break_minutes : 0;
}

/** A typed break: '' is none, whole minutes, NaN for anything else. */
export function parseBreak(raw: string): number {
  const s = raw.trim();
  return /^\d{0,4}$/.test(s) ? Number(s) : NaN;
}

/** Why the rule can't be saved (worded like the controller), or null. */
export function breakRuleError(r: BreakRule): string | null {
  const whole = (n: unknown): n is number => typeof n === 'number' && Number.isInteger(n);
  const ok =
    typeof r.enabled === 'boolean' &&
    whole(r.deduct_minutes) &&
    r.deduct_minutes >= 1 &&
    r.deduct_minutes <= BREAK_MAX &&
    whole(r.min_shift_minutes) &&
    r.min_shift_minutes > r.deduct_minutes &&
    r.min_shift_minutes <= BREAK_SHIFT_MAX;
  return ok ? null : t("The break must be 1 to {max} minutes and shorter than the shift it's for.", { max: BREAK_MAX });
}

/** Settings' worked example: "8h 00m on the clock is paid as 7h 30m." */
export function breakExample(r: BreakRule): string {
  if (breakRuleError(r)) return '';
  const gross = Math.min(BREAK_SHIFT_MAX, r.min_shift_minutes + 120);
  return t('{clock} on the clock is paid as {paid}.', {
    clock: formatDuration(gross),
    paid: formatDuration(gross - r.deduct_minutes),
  });
}

/** "30 min", "1 h 15 min" */
export function minutesText(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return [h ? `${h} h` : '', m || !h ? `${m} min` : ''].filter(Boolean).join(' ');
}
