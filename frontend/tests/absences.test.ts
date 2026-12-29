import { describe, expect, it } from 'vitest';
import type { Absence } from '../src/lib/api/types';
import {
  absenceText,
  datesError,
  dayOff,
  daysOff,
  groupAbsences,
  overlapping,
  rangeText,
  readDates,
  takenText,
  workdaysOf,
  yearText,
  yearWorkdays,
} from '../src/lib/absences';

const MON_FRI = [0, 1, 2, 3, 4];
const off = (from: string, to = from, kind: Absence['kind'] = 'holiday'): Absence => ({ id: from, from, to, kind, note: '' });

describe('rangeText', () => {
  it('says each part of the dates once', () => {
    expect(rangeText(off('2027-07-05', '2027-07-16'))).toBe('5.–16.7.2027');
    expect(rangeText(off('2027-06-28', '2027-07-04'))).toBe('28.6.–4.7.2027');
    expect(rangeText(off('2026-12-28', '2027-01-03'))).toBe('28.12.2026–3.1.2027');
    expect(rangeText(off('2027-07-05'))).toBe('5.7.2027');
  });

  it('leaves the year out where it is known, except over New Year', () => {
    expect(rangeText(off('2027-07-05', '2027-07-16'), false)).toBe('5.–16.7.');
    expect(rangeText(off('2027-07-05'), false)).toBe('5.7.');
    expect(rangeText(off('2026-12-28', '2027-01-03'), false)).toBe('28.12.2026–3.1.2027');
    expect(absenceText(off('2027-07-05', '2027-07-05', 'sick'), false)).toBe('Sick leave 5.7.');
  });
});

describe('days', () => {
  // the cases of tests/test_balance.py
  it.each([
    ['2027-07-05', '2027-07-16', MON_FRI, 10],
    ['2026-12-21', '2026-12-27', MON_FRI, 3], // Christmas Eve to Boxing Day
    ['2026-12-28', '2027-01-06', MON_FRI, 6], // New Year's Day and Epiphany
    ['2027-06-21', '2027-06-27', MON_FRI, 4], // Midsummer Eve is a Friday
    ['2027-06-21', '2027-06-27', [4, 5, 6], 1],
    ['2027-07-10', '2027-07-11', MON_FRI, 0],
  ])('%s to %s takes its workdays', (from, to, days, n) => {
    expect(workdaysOf({ from, to }, days)).toBe(n);
  });

  it('covers both ends', () => {
    const rows = [off('2026-12-30', '2027-01-02'), off('2027-02-01', '2027-02-01', 'flex')];
    expect([...daysOff(rows).keys()]).toEqual(['2026-12-30', '2026-12-31', '2027-01-01', '2027-01-02', '2027-02-01']);
    expect(['2026-12-29', '2026-12-30', '2027-01-02', '2027-01-03', '2027-02-01'].map((d) => dayOff(rows, d))).toEqual([
      null,
      'holiday',
      'holiday',
      null,
      'flex',
    ]);
  });
});

describe('readDates', () => {
  const DEC = new Date(2026, 11, 29);

  it('takes dates as typed, an empty last day being one day', () => {
    expect(readDates('5.7.2027', '16.7.2027', DEC)).toEqual({ from: '2027-07-05', to: '2027-07-16' });
    expect(readDates('2027-07-05', ' ', DEC)).toEqual({ from: '2027-07-05', to: '2027-07-05' });
    expect(readDates('soon', '', DEC)).toEqual({ from: null, to: null });
  });

  it('puts a date without a year ahead, unless it was just now', () => {
    expect(readDates('5.7.', '16.7.', DEC)).toEqual({ from: '2027-07-05', to: '2027-07-16' });
    expect(readDates('5.1', '', DEC).from).toBe('2027-01-05');
    expect(readDates('14.12.', '', DEC).from).toBe('2026-12-14'); // a sick day two weeks ago
    expect(readDates('5.7.', '', new Date(2026, 2, 1)).from).toBe('2026-07-05');
    expect(readDates('29.2.', '', new Date(2027, 10, 1)).from).toBe('2028-02-29');
  });

  it('puts a date without a year in last year when that was just now', () => {
    const JAN = new Date(2027, 0, 4);
    expect(readDates('30.12.', '', JAN)).toEqual({ from: '2026-12-30', to: '2026-12-30' });
    expect(readDates('28.12.', '3.1.', JAN)).toEqual({ from: '2026-12-28', to: '2027-01-03' });
    expect(readDates('20.12.', '22.12.', JAN)).toEqual({ from: '2026-12-20', to: '2026-12-22' });
    expect(readDates('2.1.', '', JAN).from).toBe('2027-01-02');
    expect(readDates('8.1.', '', JAN).from).toBe('2027-01-08');
    // 60 days back, and 61
    expect(readDates('5.11.', '', JAN).from).toBe('2026-11-05');
    expect(readDates('4.11.', '', JAN).from).toBe('2027-11-04');
    // a typed year always counts
    expect(readDates('30.12.2027', '', JAN).from).toBe('2027-12-30');
  });

  it('runs over New Year, but not backwards', () => {
    expect(readDates('21.12.', '6.1.', DEC)).toEqual({ from: '2026-12-21', to: '2027-01-06' });
    const wrong = readDates('16.7.2027', '5.7.', DEC);
    expect(wrong.to).toBe('2027-07-05');
    expect(datesError(wrong, DEC)?.field).toBe('to');
  });
});

describe('datesError', () => {
  const NOW = new Date(2026, 11, 29);
  const error = (from: string | null, to: string | null = from) => datesError({ from, to }, NOW);

  it('lets a plain range through, back 10 years and ahead 3', () => {
    expect(error('2027-07-05', '2027-07-16')).toBeNull();
    expect(error('2016-12-29')).toBeNull();
    expect(error('2029-12-29')).toBeNull();
  });

  it('says which day is wrong', () => {
    expect(error(null)?.field).toBe('from');
    expect(error('2016-12-28')?.message).toContain('10 years back');
    expect(error('2029-12-30')).toMatchObject({ field: 'from', message: expect.stringContaining('3 years ahead') });
    expect(error('2029-12-20', '2029-12-30')?.field).toBe('to');
    expect(error('2027-07-05', '2027-07-04')?.field).toBe('to');
  });

  it('allows 366 days and no more', () => {
    expect(error('2027-01-01', '2028-01-01')).toBeNull();
    expect(error('2027-01-01', '2028-01-02')?.message).toContain('366 days');
  });

  it('names the time off in the way, but never the row itself', () => {
    const rows = [off('2027-07-05', '2027-07-16')];
    const hit = overlapping(rows, { from: '2027-07-16', to: '2027-07-20' });
    expect(takenText(hit!)).toBe('Holiday 5.–16.7.2027 is already on those days.');
    expect(overlapping(rows, { from: '2027-07-17', to: '2027-07-20' })).toBeNull();
    expect(overlapping(rows, { from: '2027-07-10', to: '2027-07-20' }, '2027-07-05')).toBeNull();
  });
});

describe('the list', () => {
  const rows = [
    off('2027-07-05', '2027-07-16'),
    off('2025-08-04', '2025-08-08'),
    off('2026-12-28', '2027-01-03'),
    off('2026-02-02', '2026-02-03', 'sick'),
    off('2026-03-02', '2026-03-02', 'flex'),
  ];

  it('has upcoming first, then the past by year, newest first', () => {
    const g = groupAbsences(rows, '2026-12-29');
    expect(g.upcoming.map((a) => a.from)).toEqual(['2026-12-28', '2027-07-05']);
    expect(g.past.map((p) => [p.year, p.rows.map((a) => a.from)])).toEqual([
      [2026, ['2026-03-02', '2026-02-02']],
      [2025, ['2025-08-04']],
    ]);
  });

  it("adds up a year's workdays by kind, a range over New Year split", () => {
    expect(yearText(2026, yearWorkdays(rows, 2026, MON_FRI))).toBe('2026: Holiday 4 workdays, Sick leave 2, Flex day 1');
    expect(yearWorkdays(rows, 2027, MON_FRI)).toEqual([{ kind: 'holiday', workdays: 10 }]);
    expect(yearText(2024, yearWorkdays(rows, 2024, MON_FRI))).toBe('');
  });
});
