import { describe, expect, it } from 'vitest';
import type { Absence, AbsenceKind, BalanceRule, WorkEntry } from '../src/lib/api/types';
import { balanceProblem, dayTarget, parseSigned, signedClock, signedText, summarizeBalance } from '../src/lib/balance';

// The rules one by one, with the numbers of tests/test_balance.py.
// September 2026 has no public holidays; the 23rd is a Wednesday.
const TODAY = '2026-09-23';
const RULE: BalanceRule = { enabled: true, from: '2026-09-21', day_minutes: 450, days: [0, 1, 2, 3, 4], opening_minutes: 0 };
const date = (iso: string) => new Date(`${iso}T12:00`);
const shift = (d: string, time_in = '08:00', time_out = '15:30', more: Partial<WorkEntry> = {}): WorkEntry => ({
  id: d + time_in,
  date: d,
  job_shift: 'Sales',
  time_in,
  time_out,
  ...more,
});
const off = (from: string, kind: AbsenceKind = 'holiday', to = from): Absence => ({ id: from, from, to, kind, note: '' });
const sum = (entries: WorkEntry[] = [], absences: Absence[] = [], rule: Partial<BalanceRule> = {}, today = TODAY) =>
  summarizeBalance(entries, absences, { ...RULE, ...rule }, date(today));

describe('summarizeBalance', () => {
  it('counts today only once its target is reached', () => {
    const two = [shift('2026-09-21'), shift('2026-09-22', '08:00', '16:30')];
    expect(sum(two)).toMatchObject({ balance_minutes: 60, as_of: '2026-09-22' });
    expect(sum([...two, shift(TODAY, '08:00', '15:29')])).toMatchObject({ balance_minutes: 60, as_of: '2026-09-22' });
    const done = sum([...two, shift(TODAY, '08:00', '16:00')]);
    expect(done).toMatchObject({ balance_minutes: 90, as_of: TODAY, week: { worked: 1440, target: 1350 } });
    expect(done.month).toEqual(done.week);
  });

  it('takes a missed workday off, not the weekend', () => {
    expect(sum([], [], {}, '2026-09-28')).toMatchObject({ balance_minutes: -5 * 450, week: { worked: 0, target: 0 } });
  });

  it.each(['holiday', 'sick', 'other'] as const)('expects nothing on a %s day', (kind) => {
    expect(sum([shift('2026-09-21')], [off('2026-09-22', kind)])).toMatchObject({
      balance_minutes: 0,
      week: { worked: 450, target: 450 },
    });
  });

  it('uses the balance for a flex day', () => {
    expect(sum([shift('2026-09-21')], [off('2026-09-22', 'flex')]).balance_minutes).toBe(-450);
    const two = [shift('2026-09-21'), shift('2026-09-22')];
    expect(sum(two, [off(TODAY, 'flex')]).as_of).toBe('2026-09-22'); // waits for tomorrow
    expect(sum(two, [off(TODAY)]).as_of).toBe(TODAY);
  });

  it('adds hours worked on a day off', () => {
    const b = sum([shift('2026-09-21'), shift('2026-09-22', '08:00', '10:00')], [off('2026-09-22')]);
    expect(b.balance_minutes).toBe(120);
  });

  it('expects nothing on public holidays', () => {
    expect(sum([], [], { from: '2026-12-21' }, '2026-12-28').balance_minutes).toBe(-3 * 450);
    expect(dayTarget(date('2026-12-24'), 'flex', RULE)).toBe(0);
  });

  it('starts from the opening balance', () => {
    expect(sum([shift('2026-09-21'), shift('2026-09-22')], [], { opening_minutes: -210 }).balance_minutes).toBe(-210);
  });

  it('counts paid time of closed shifts, on the day they start', () => {
    const b = sum([
      shift('2026-09-20', '22:00', '06:00'),
      shift('2026-09-21', '22:00', '06:00', { break_minutes: 30 }),
      shift('2026-09-22', '08:00', ''),
      shift('2026-09-25'),
    ]);
    expect(b).toMatchObject({ balance_minutes: -450, week: { worked: 450, target: 900 } });
  });

  it('counting from today or later has only the opening balance', () => {
    expect(sum([], [], { from: TODAY, opening_minutes: 60 }).months).toEqual([
      { key: '2026-09', label: 'September 2026', worked: 0, target: 0, balance: 60 },
    ]);
    expect(sum([shift('2026-09-22')], [], { from: '2026-10-01', opening_minutes: 60 })).toMatchObject({
      balance_minutes: 60,
      months: [],
    });
  });

  it('keeps the last twelve months', () => {
    const b = sum([], [off('2025-06-01', 'holiday', '2026-05-31'), off('2026-06-01', 'holiday', '2026-12-31')], { from: '2025-06-01' });
    expect(b.months.map((m) => m.key)).toHaveLength(12);
    expect([b.months[0].key, b.months[11].key]).toEqual(['2025-10', '2026-09']);
  });
});

describe('signed durations', () => {
  it('reads what the starting balance field takes', () => {
    const read = { '-3:30': -210, '−3:30': -210, '+7,5': 450, '12': 720, '': 0, '-0:45': -45, '100:00': 6000 };
    for (const [raw, minutes] of Object.entries(read)) expect(parseSigned(raw), raw).toBe(minutes);
    for (const raw of ['3:75', 'a lot', '--3', '3h', '7.30', '-3,30']) expect(parseSigned(raw), raw).toBeNull();
  });

  it('writes it back the same', () => {
    for (const m of [0, 45, -45, -210, 6000]) expect(parseSigned(signedClock(m))).toBe(m);
    expect(signedClock(-210)).toBe('-3:30');
  });

  it('shows a balance with its sign', () => {
    expect([195, -45, 0, -450].map(signedText)).toEqual(['+3 h 15 min', '−45 min', '0 min', '−7 h 30 min']);
  });
});

describe('balanceProblem', () => {
  it.each([
    [{ from: '' }, 'from'],
    [{ from: '1999-12-31' }, 'from'],
    [{ from: '0001-01-01' }, 'from'],
    [{ day_minutes: 0 }, 'day_minutes'],
    [{ day_minutes: 1441 }, 'day_minutes'],
    [{ day_minutes: NaN }, 'day_minutes'],
    [{ days: [] }, 'days'],
    [{ days: [1, 0] }, 'days'],
    [{ opening_minutes: -60_001 }, 'opening_minutes'],
    [{ opening_minutes: NaN }, 'opening_minutes'],
  ])('%o is wrong in %s', (part, field) => {
    expect(balanceProblem({ ...RULE, ...part })?.field).toBe(field);
  });

  it('says what is wrong with a year long ago', () => {
    expect(balanceProblem({ ...RULE, from: '0202-01-01' })?.message).toContain('1.1.2000');
    expect(balanceProblem({ ...RULE, from: '2000-01-01' })).toBeNull();
  });

  it('is fine otherwise', () => {
    expect(balanceProblem(RULE)).toBeNull();
    expect(balanceProblem({ ...RULE, day_minutes: 1440, days: [5, 6], opening_minutes: 60_000 })).toBeNull();
  });
});
