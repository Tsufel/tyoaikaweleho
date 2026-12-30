// @vitest-environment node
import { describe, expect, it } from 'vitest';
import type { EntryRow } from '../src/lib/api/types';
import { recentJobs, weekMinutesSaved, weekText } from '../src/views/timer/timerLogic';

function row(date: string, job: string, time_in = '09:00', minutes: number | null = 480, week_key = ''): EntryRow {
  return {
    id: `${date}-${job}-${time_in}`,
    date,
    job_shift: job,
    time_in,
    time_out: '17:00',
    minutes,
    gross_minutes: minutes,
    break_minutes: 0,
    break_auto: false,
    rate: null,
    supplement: 0,
    overnight: false,
    display_date: date,
    time_out_display: '17:00',
    week_key,
    note: '',
  };
}

describe('recentJobs', () => {
  it('lists up to four distinct jobs, newest first', () => {
    const entries = [
      row('2026-11-02', 'Sales'),
      row('2026-11-05', 'Stock', '08:00'),
      row('2026-11-05', 'Till', '13:00'),
      row('2026-11-04', 'Sales'),
      row('2026-11-03', 'Office'),
      row('2026-11-01', 'Night'),
    ];
    expect(recentJobs(entries)).toEqual(['Till', 'Stock', 'Sales', 'Office']);
  });

  it('skips blank and placeholder jobs, and copes with no data', () => {
    expect(recentJobs([row('2026-11-05', ' '), row('2026-11-04', '—'), row('2026-11-03', 'Sales')])).toEqual(['Sales']);
    expect(recentJobs(null)).toEqual([]);
  });
});

describe('weekMinutesSaved', () => {
  // Fri 6 Nov 2026 is in ISO week 45 (Mon 2 Nov – Sun 8 Nov)
  const today = new Date(2026, 10, 6, 12, 0);

  it('sums the current ISO week', () => {
    const rows = [
      row('2026-11-02', 'A', '09:00', 480, '2026-W45'),
      row('2026-11-05', 'A', '09:00', 300, '2026-W45'),
      row('2026-11-01', 'A', '09:00', 600, '2026-W44'),
      row('2026-11-06', 'A', '09:00', null, '2026-W45'),
    ];
    expect(weekMinutesSaved(rows, today)).toBe(780);
  });

  it('sums a week that began last month, over the new year too', () => {
    // Fri 1 Jan 2027 is in week 53 of 2026 (Mon 28 Dec – Sun 3 Jan)
    const rows = [
      row('2026-12-27', 'A', '09:00', 600, '2026-W52'),
      row('2026-12-28', 'A', '09:00', 480, '2026-W53'),
      row('2026-12-31', 'A', '09:00', 240, '2026-W53'),
      row('2027-01-01', 'A', '09:00', 60, '2026-W53'),
    ];
    expect(weekMinutesSaved(rows, new Date(2027, 0, 1, 12))).toBe(780);
    expect(weekMinutesSaved(rows, new Date(2027, 0, 4))).toBe(0);
  });

  it('is null until there are rows', () => {
    expect(weekMinutesSaved(null, today)).toBeNull();
    expect(weekMinutesSaved([], today)).toBe(0);
  });
});

describe('weekText', () => {
  it('compares with the daily target times five', () => {
    expect(weekText(31 * 60 + 20, 8)).toBe('This week 31h 20m of 40h');
    expect(weekText(90.7, 7.5)).toBe('This week 1h 30m of 37.5h');
  });
});
