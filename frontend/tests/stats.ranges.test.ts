import { describe, expect, it } from 'vitest';
import {
  MAX_RANGE_DAYS,
  addDays,
  allTimeRange,
  defaultGranularity,
  fitGranularity,
  formatRange,
  granularityAllowed,
  keepOffset,
  periodTitle,
  presetRange,
  previousPeriod,
  shiftRange,
  shortDate,
  spanDays,
  validateRange,
} from '../src/views/stats/ranges';

const today = new Date(2026, 9, 29); // Thu 29 Oct 2026

describe('presetRange', () => {
  it('week runs Monday to Sunday', () => {
    expect(presetRange('week', today)).toEqual({ start: '2026-10-26', end: '2026-11-01' });
    expect(presetRange('week', today, -1)).toEqual({ start: '2026-10-19', end: '2026-10-25' });
  });
  it('week containing a Sunday starts the Monday before', () => {
    expect(presetRange('week', new Date(2026, 10, 1))).toEqual({ start: '2026-10-26', end: '2026-11-01' });
  });
  it('week across a year boundary', () => {
    expect(presetRange('week', new Date(2026, 0, 1))).toEqual({ start: '2025-12-29', end: '2026-01-04' });
  });
  it('month is whole, offsets wrap years', () => {
    expect(presetRange('month', today)).toEqual({ start: '2026-10-01', end: '2026-10-31' });
    expect(presetRange('month', today, -10)).toEqual({ start: '2025-12-01', end: '2025-12-31' });
    expect(presetRange('month', new Date(2028, 1, 10))).toEqual({ start: '2028-02-01', end: '2028-02-29' });
  });
  it('last 3 months includes the current month', () => {
    expect(presetRange('quarter', today)).toEqual({ start: '2026-08-01', end: '2026-10-31' });
    expect(presetRange('quarter', today, -1)).toEqual({ start: '2026-05-01', end: '2026-07-31' });
    expect(presetRange('quarter', new Date(2026, 0, 15))).toEqual({ start: '2025-11-01', end: '2026-01-31' });
  });
  it('year', () => {
    expect(presetRange('year', today, -1)).toEqual({ start: '2025-01-01', end: '2025-12-31' });
  });
});

describe('keepOffset', () => {
  const then = new Date(2026, 11, 30); // Wed
  const later = new Date(2027, 0, 4); // the Monday after
  it('leaves the current period current', () => {
    for (const p of ['week', 'month', 'quarter', 'year'] as const) expect(keepOffset(p, 0, then, later)).toBe(0);
  });
  it('counts a browsed period from the new day, so the same one shows', () => {
    for (const p of ['week', 'month', 'year'] as const) {
      const off = keepOffset(p, -2, then, later);
      expect(off).toBe(-3);
      expect(presetRange(p, later, off)).toEqual(presetRange(p, then, -2));
    }
    expect(keepOffset('month', -2, then, new Date(2026, 11, 31))).toBe(-2);
    expect(keepOffset('week', -1, new Date(2026, 9, 21), new Date(2026, 9, 26))).toBe(-2); // clocks change between
  });
  it('makes a coming period the current one when it begins', () => {
    expect(keepOffset('month', 1, then, later)).toBe(0);
  });
});

describe('spans and shifting', () => {
  it('spanDays is inclusive and DST-safe', () => {
    expect(spanDays({ start: '2026-10-26', end: '2026-11-01' })).toBe(7);
    expect(spanDays({ start: '2026-03-28', end: '2026-03-30' })).toBe(3);
    expect(spanDays({ start: '2026-01-01', end: '2026-12-31' })).toBe(365);
  });
  it('addDays crosses months', () => {
    expect(addDays('2026-10-31', 1)).toBe('2026-11-01');
    expect(addDays('2026-03-01', -1)).toBe('2026-02-28');
  });
  it('custom ranges step by their own length', () => {
    expect(shiftRange({ start: '2026-10-01', end: '2026-10-10' }, 1)).toEqual({ start: '2026-10-11', end: '2026-10-20' });
    expect(shiftRange({ start: '2026-10-01', end: '2026-10-10' }, -1)).toEqual({ start: '2026-09-21', end: '2026-09-30' });
  });
});

describe('granularity', () => {
  const year = presetRange('year', today);
  it('defaults per preset', () => {
    expect(defaultGranularity('week', presetRange('week', today))).toBe('day');
    expect(defaultGranularity('month', presetRange('month', today))).toBe('day');
    expect(defaultGranularity('quarter', presetRange('quarter', today))).toBe('week');
    expect(defaultGranularity('year', year)).toBe('month');
  });
  it('custom default follows the span', () => {
    expect(defaultGranularity('custom', { start: '2026-10-01', end: '2026-10-20' })).toBe('day');
    expect(defaultGranularity('custom', { start: '2026-01-01', end: '2026-05-01' })).toBe('week');
    expect(defaultGranularity('custom', { start: '2024-01-01', end: '2026-05-01' })).toBe('month');
  });
  it('day bars are not allowed for a whole year', () => {
    expect(granularityAllowed('day', year)).toBe(false);
    expect(granularityAllowed('week', year)).toBe(true);
    expect(granularityAllowed('month', { start: '2016-01-01', end: '2026-01-01' })).toBe(true);
  });
  it('fitGranularity keeps a valid choice and falls back otherwise', () => {
    expect(fitGranularity('week', 'month', presetRange('month', today))).toBe('week');
    expect(fitGranularity('day', 'year', year)).toBe('month');
    expect(fitGranularity('week', 'custom', { start: '2016-01-01', end: '2026-01-01' })).toBe('month');
  });
});

describe('allTimeRange', () => {
  it('runs from the first stored shift to today', () => {
    expect(allTimeRange({ first: '2025-02-03', last: '2026-10-05' }, today)).toEqual({ start: '2025-02-03', end: '2026-10-29' });
  });
  it('reaches a shift dated after today', () => {
    expect(allTimeRange({ first: '2025-02-03', last: '2026-12-24' }, today)).toEqual({ start: '2025-02-03', end: '2026-12-24' });
  });
  it('is just today with no shifts', () => {
    expect(allTimeRange({ first: null, last: null }, today)).toEqual({ start: '2026-10-29', end: '2026-10-29' });
  });
  it('is clamped to what get_stats accepts', () => {
    const r = allTimeRange({ first: '2001-01-01', last: '2026-10-05' }, today);
    expect(r.end).toBe('2026-10-29');
    expect(spanDays(r)).toBe(MAX_RANGE_DAYS);
    expect(validateRange(r)).toBeNull();
  });
  it('picks a granularity that fits its length', () => {
    expect(defaultGranularity('all', { start: '2026-10-01', end: '2026-10-29' })).toBe('day');
    expect(defaultGranularity('all', allTimeRange({ first: '2025-02-03', last: null }, today))).toBe('month');
  });
});

describe('validateRange', () => {
  it('accepts a normal range', () => expect(validateRange({ start: '2026-10-01', end: '2026-10-01' })).toBeNull());
  it('rejects reversed ranges', () => expect(validateRange({ start: '2026-10-02', end: '2026-10-01' })).toMatch(/on or after/));
  it('rejects malformed dates', () => expect(validateRange({ start: '2026-13-01', end: '2026-10-01' })).toMatch(/Pick a start/));
  it('rejects ranges past the backend limit', () => {
    const end = addDays('2016-01-01', MAX_RANGE_DAYS);
    expect(validateRange({ start: '2016-01-01', end })).toMatch(/ten years/);
    expect(validateRange({ start: '2016-01-01', end: addDays('2016-01-01', MAX_RANGE_DAYS - 1) })).toBeNull();
  });
});

describe('labels', () => {
  it('formatRange', () => {
    expect(formatRange({ start: '2026-10-26', end: '2026-11-01' })).toBe('26 Oct – 1 Nov 2026');
    expect(formatRange({ start: '2025-12-29', end: '2026-01-04' })).toBe('29 Dec 2025 – 4 Jan 2026');
    expect(formatRange({ start: '2026-10-29', end: '2026-10-29' })).toBe('29 Oct 2026');
  });
  it('periodTitle', () => {
    const m = (o: number) => presetRange('month', today, o);
    expect(periodTitle('month', 0, m(0))).toBe('This month');
    expect(periodTitle('month', -1, m(-1))).toBe('Last month');
    expect(periodTitle('month', -2, m(-2))).toBe('August 2026');
    expect(periodTitle('year', -3, presetRange('year', today, -3))).toBe('2023');
    expect(periodTitle('week', -1, presetRange('week', today, -1))).toBe('Last week');
    expect(periodTitle('custom', 0, m(0))).toBe('Custom range');
    expect(periodTitle('all', 0, m(0))).toBe('All time');
  });
});

describe('previousPeriod', () => {
  it('steps back one period, named for the sentence and the legend', () => {
    const month = presetRange('month', today);
    expect(previousPeriod('month', 0, month)).toEqual({
      range: { start: '2026-09-01', end: '2026-09-30' },
      name: 'September',
      phrase: 'September',
    });
    const jan = presetRange('month', new Date(2026, 0, 15));
    expect(previousPeriod('month', 0, jan)?.name).toBe('December 2025');
    expect(previousPeriod('week', 0, presetRange('week', today))).toMatchObject({
      range: { start: '2026-10-19', end: '2026-10-25' },
      phrase: 'last week',
    });
    expect(previousPeriod('week', -2, presetRange('week', today, -2))?.phrase).toBe('the week before');
    expect(previousPeriod('year', 0, presetRange('year', today))).toMatchObject({
      range: { start: '2025-01-01', end: '2025-12-31' },
      name: '2025',
    });
  });

  it('takes the 3 months before Last 3 months', () => {
    expect(previousPeriod('quarter', 0, presetRange('quarter', today))?.range).toEqual({
      start: '2026-05-01',
      end: '2026-07-31',
    });
  });

  it('shifts a custom range by its own length; none for All time', () => {
    const r = { start: '2026-10-10', end: '2026-10-19' };
    expect(previousPeriod('custom', 0, r)?.range).toEqual({ start: '2026-09-30', end: '2026-10-09' });
    expect(previousPeriod('all', 0, r)).toBeNull();
  });

  it('formats short dates', () => {
    expect(shortDate('2026-11-30')).toBe('30 Nov');
  });
});
