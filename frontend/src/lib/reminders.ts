import type { Reminders } from './api/types';

// Settings → Reminders. Python shows them (webapp/reminders.py); this is only
// what the form and the dev mock need to know.

export const REMINDERS_DEFAULT: Reminders = {
  long: true,
  long_hours: 10,
  start: false,
  start_time: '09:00',
  start_days: [0, 1, 2, 3, 4],
};

/** Monday = 0. */
export const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

/** Why the reminders can't be saved, or null. */
export function remindersError(r: Reminders): string | null {
  if (!Number.isInteger(r.long_hours) || r.long_hours < 1 || r.long_hours > 23) {
    return 'Remind after a whole number of hours, 1 to 23.';
  }
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(r.start_time)) return 'The reminder time must be a time like 09:00.';
  const days = r.start_days;
  if (days.some((d, i) => !Number.isInteger(d) || d < 0 || d > 6 || (i > 0 && d <= days[i - 1]))) {
    return 'The reminder days must be days of the week.';
  }
  return r.start && !days.length ? 'Choose at least one day for the reminder.' : null;
}
