import { describe, expect, it } from 'vitest';
import type { PetStats } from '../src/lib/api/types';
import {
  FRIDAY_LINES,
  TIRED_AT,
  TIRED_LINES,
  TICKLE_LINE,
  TICKLE_MS,
  TICKLE_PETS,
  anniversaryLine,
  currentStreak,
  energy,
  happyLines,
  fridayShift,
  level,
  levelHours,
  petName,
  petPose,
  pickLine,
  rankOf,
  seasonLines,
  tickle,
  tiredLines,
  usualWeekdays,
} from '../src/views/pet/petLogic';

// Friday 2026-10-30
const FRI = new Date(2026, 9, 30, 12, 0);
const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const day = (offset: number) => iso(new Date(2026, 9, 30 + offset));
const stats = (days: Record<string, number>, lifetime?: number, off: string[] = []): PetStats => ({
  lifetime_minutes: lifetime ?? Object.values(days).reduce((a, b) => a + b, 0),
  days,
  off,
});
/** Mon–Fri 8 h for the last `weeks` weeks before today (today excluded). */
function workweeks(weeks: number, mins = 480, weekdays = [0, 1, 2, 3, 4]) {
  const out: Record<string, number> = {};
  for (let k = 1; k <= weeks * 7; k++) {
    const d = new Date(2026, 9, 30 - k);
    if (weekdays.includes((d.getDay() + 6) % 7)) out[iso(d)] = mins;
  }
  return out;
}

describe('petName', () => {
  it('falls back to the default per kind', () => {
    expect(petName('familiar', '')).toBe('Tähti');
    expect(petName('wizard', '  ')).toBe('Weleho');
    expect(petName('wizard', ' Merlin ')).toBe('Merlin');
    expect(petName('off', null)).toBe('Tähti');
  });
});

describe('usualWeekdays', () => {
  it('is Mon–Fri until there is history', () => {
    expect(usualWeekdays({})).toEqual([0, 1, 2, 3, 4]);
    expect(usualWeekdays({ [day(-1)]: 60 })).toEqual([0, 1, 2, 3, 4]);
  });

  it('counts weekdays worked at least twice', () => {
    // Tue/Thu/Sat worker
    expect(usualWeekdays(workweeks(8, 300, [1, 3, 5]))).toEqual([1, 3, 5]);
    // a single Sunday shift isn't a habit
    expect(usualWeekdays({ ...workweeks(2, 300, [1]), [day(-5)]: 120 })).toEqual([1]);
  });

  it('ignores empty days', () => {
    expect(usualWeekdays({ [day(-7)]: 0, [day(-14)]: 0 })).toEqual([0, 1, 2, 3, 4]);
  });
});

describe('energy', () => {
  it('is hours in the last 7 days over target × usual workdays', () => {
    const e = energy(stats(workweeks(8)), FRI, 8);
    // Sat 24th … Thu 29th: Mon–Thu = 4 × 8 h; goal 5 × 8 h
    expect(e.hours).toBe(32);
    expect(e.goal).toBe(40);
    expect(e.pct).toBe(80);
  });

  it('charges live with the running shift and caps at 100', () => {
    const s = stats(workweeks(8));
    expect(energy(s, FRI, 8, 240).pct).toBe(90);
    expect(energy(s, FRI, 8, 6000).pct).toBe(100);
  });

  it('a part-timer is measured against their own days', () => {
    const e = energy(stats(workweeks(8, 300, [1, 3])), FRI, 5);
    expect(e.goal).toBe(10);
    expect(e.pct).toBe(100);
  });

  it('days off outside the usual ones do not drain it', () => {
    // a weekend away changes nothing: the window still holds a full Mon–Thu
    const weekdaysOnly = energy(stats(workweeks(8)), FRI, 8).pct;
    const withWeekend = energy(stats({ ...workweeks(8), [day(-6)]: 0 }), FRI, 8).pct;
    expect(withWeekend).toBe(weekdaysOnly);
  });

  it('counts today and nothing older than 7 days', () => {
    expect(energy(stats({ [day(0)]: 480, [day(-7)]: 480 }), FRI, 8).hours).toBe(8);
  });

  it('a bad target falls back to 8 h', () => {
    expect(energy(stats({}), FRI, Number.NaN).goal).toBe(40);
    expect(energy(stats({}), FRI, 0).goal).toBe(40);
  });
});

describe('time off', () => {
  /** workweeks(8) without the last `n` workdays before FRI and FRI itself. */
  const without = (...offsets: number[]) =>
    Object.fromEntries(Object.entries(workweeks(8)).filter(([d]) => !offsets.map(day).includes(d)));

  it('leaves days off out of the goal', () => {
    // Mon and Tue off, Wed and Thu worked, Fri (today) still to come
    const days = without(-4, -3);
    expect(energy(stats(days), FRI, 8)).toMatchObject({ hours: 16, goal: 40 });
    expect(energy(stats(days, undefined, [day(-4), day(-3)]), FRI, 8)).toMatchObject({ hours: 16, goal: 24 });
  });

  it('counts a day off that was worked like any other', () => {
    expect(energy(stats(workweeks(8), undefined, [day(-1)]), FRI, 8).goal).toBe(40);
    // and today, once the timer runs
    expect(energy(stats(workweeks(8), undefined, [day(0)]), FRI, 8).goal).toBe(32);
    expect(energy(stats(workweeks(8), undefined, [day(0)]), FRI, 8, 30).goal).toBe(40);
  });

  it('a whole week off leaves it full', () => {
    const week = [-6, -5, -4, -3, -2, -1, 0];
    expect(energy(stats(without(...week), undefined, week.map(day)), FRI, 8)).toMatchObject({ pct: 100, goal: 0 });
  });

  it('treats a public holiday the same', () => {
    // Independence Day 2027 is a Monday
    expect(energy(stats({}), new Date(2027, 11, 10, 12), 8).goal).toBe(32);
  });

  it("doesn't send the pet to sleep", () => {
    const gone = [-4, -3, -2, -1];
    const pose = (off: string[]) =>
      petPose({ running: false, progress: 0, now: FRI, stats: stats(without(...gone), undefined, off) });
    expect(pose([])).toBe('sleep');
    expect(pose(gone.map(day))).toBe('idle');
  });

  it('neither counts nor breaks the streak', () => {
    const at = (...d: string[]) => Object.fromEntries(d.map((x) => [x, 480]));
    const today = new Date(2026, 9, 9);
    const days = at('2026-10-05', '2026-10-08', '2026-10-09');
    expect(currentStreak(days, 8, today)).toBe(2);
    expect(currentStreak(days, 8, today, ['2026-10-06', '2026-10-07'])).toBe(3);
    // worked, but short of the target: that breaks it, day off or not
    expect(currentStreak({ ...days, '2026-10-07': 60 }, 8, today, ['2026-10-06', '2026-10-07'])).toBe(2);
  });
});

describe('level', () => {
  it('level n needs 10·(n−1)^1.5 lifetime hours', () => {
    expect(levelHours(1)).toBe(0);
    expect(levelHours(2)).toBe(10);
    expect(level(0).level).toBe(1);
    expect(level(599).level).toBe(1);
    expect(level(600).level).toBe(2);
    // exact thresholds land on the new level despite float error
    for (const n of [3, 5, 10, 20, 37]) {
      expect(level(levelHours(n) * 60).level).toBe(n);
      expect(level(levelHours(n) * 60 - 1).level).toBe(n - 1);
    }
  });

  it('reports progress to the next level and adds the running shift', () => {
    const l = level(300, 0);
    expect(l.progress).toBeCloseTo(0.5);
    expect(l.next).toBe(10);
    expect(level(300, 300).level).toBe(2);
    expect(level(-50).hours).toBe(0);
  });

  it('ranks', () => {
    expect([1, 4, 5, 9, 10, 19, 20, 99].map(rankOf)).toEqual([
      'Apprentice',
      'Apprentice',
      'Adept',
      'Adept',
      'Wizard',
      'Wizard',
      'Archmage',
      'Archmage',
    ]);
    expect(level(levelHours(10) * 60).rank).toBe('Wizard');
  });
});

describe('petPose', () => {
  const busy = stats(workweeks(8));
  const at = (h: number, d = FRI) => new Date(d.getFullYear(), d.getMonth(), d.getDate(), h, 30);

  it('flies fresh into a shift and tires towards its end, day or night', () => {
    const p = (progress: number, h = 10) => petPose({ running: true, progress, now: at(h), stats: busy });
    expect([p(0), p(0.5), p(TIRED_AT - 0.01), p(0.3, 23)]).toEqual(['fly', 'fly', 'fly', 'fly']);
    expect([p(TIRED_AT), p(0.9), p(1.4), p(0.8, 23)]).toEqual(['drowsy', 'drowsy', 'drowsy', 'drowsy']);
  });

  it('is idle by day and asleep 22–06 when not working', () => {
    const p = (h: number) => petPose({ running: false, progress: 0, now: at(h), stats: busy });
    expect([p(5), p(6), p(12), p(21), p(22)]).toEqual(['sleep', 'idle', 'idle', 'idle', 'sleep']);
  });

  it('naps after three usual workdays without a shift, and wakes on the next one', () => {
    // last shift the Monday before last: Tue … Thu off (3 usual workdays)
    const old = workweeks(8);
    for (const k of [1, 2, 3]) delete old[day(-k)];
    const s = stats(old);
    expect(petPose({ running: false, progress: 0, now: FRI, stats: s })).toBe('sleep');
    // only two usual workdays off: still awake
    expect(petPose({ running: false, progress: 0, now: FRI, stats: stats({ ...old, [day(-3)]: 480 }) })).toBe(
      'idle',
    );
    // a shift today wakes it
    expect(petPose({ running: false, progress: 0, now: FRI, stats: stats({ ...old, [day(0)]: 60 }) })).toBe(
      'idle',
    );
  });

  it('a weekend is not three days off', () => {
    const mon = new Date(2026, 10, 2, 12, 0);
    const s = stats({ ...workweeks(8), [day(0)]: 480 });
    expect(petPose({ running: false, progress: 0, now: mon, stats: s })).toBe('idle');
  });

  it('a brand-new pet with no hours is awake, and so is one without stats yet', () => {
    expect(petPose({ running: false, progress: 0, now: FRI, stats: stats({}) })).toBe('idle');
    expect(petPose({ running: false, progress: 0, now: FRI, stats: null })).toBe('idle');
  });
});

describe('lines', () => {
  const THU = new Date(2026, 9, 29, 15, 0);
  const SAT = new Date(2026, 9, 31, 2, 0);

  it('the tired pet wishes for Friday on any day but Friday', () => {
    expect(tiredLines(THU)).toEqual(TIRED_LINES);
    expect(tiredLines(FRI)).toEqual(['Oispa kaljaa', 'Koht himaan']);
  });

  it('the fly-by is for shifts saved on a Friday, or started on one', () => {
    expect(fridayShift(null, FRI)).toBe(true);
    expect(fridayShift({ date: day(-1) }, FRI)).toBe(true);
    expect(fridayShift({ date: day(-1) }, THU)).toBe(false);
    expect(fridayShift(null, THU)).toBe(false);
    // Friday night into Saturday
    expect(fridayShift({ date: day(0) }, SAT)).toBe(true);
    expect(fridayShift({ date: day(1) }, SAT)).toBe(false);
    expect(fridayShift({ date: 'nonsense' }, SAT)).toBe(false);
  });

  it('never picks the same line twice in a row', () => {
    for (const r of [0, 0.34, 0.5, 0.67, 0.99]) {
      for (const last of FRIDAY_LINES) {
        const l = pickLine(FRIDAY_LINES, last, () => r);
        expect(FRIDAY_LINES).toContain(l);
        expect(l).not.toBe(last);
      }
    }
    expect(pickLine(['Koht himaan'], 'Koht himaan', () => 0.9)).toBe('Koht himaan');
    expect(pickLine(TIRED_LINES, null, () => 0)).toBe('Oispa kaljaa');
    expect(pickLine(TIRED_LINES, null, () => 0.999999)).toBe('Koht himaan');
  });
});

// Mirrors the streak_5 cases in tests/test_achievements.py.
describe('currentStreak', () => {
  // 8 h on each date
  const at = (...isos: string[]) => Object.fromEntries(isos.map((d) => [d, 480]));
  const day = (iso: string, h = 12) => {
    const [y, m, d] = iso.split('-').map(Number);
    return new Date(y, m - 1, d, h);
  };

  it('counts Mon-Fri at target up to today', () => {
    const days = at('2026-10-05', '2026-10-06', '2026-10-07', '2026-10-08', '2026-10-09');
    expect(currentStreak(days, 8, day('2026-10-09'))).toBe(5);
  });

  it("doesn't let today without a shift break it", () => {
    const days = at('2026-10-05', '2026-10-06', '2026-10-07');
    expect(currentStreak(days, 8, day('2026-10-08'))).toBe(3);
    // nor today below the target yet
    expect(currentStreak({ ...days, '2026-10-08': 120 }, 8, day('2026-10-08'))).toBe(3);
  });

  it('skips weekends: they neither count nor break it', () => {
    // Thu, Fri, (weekend off), Mon
    expect(currentStreak(at('2026-10-08', '2026-10-09', '2026-10-12'), 8, day('2026-10-12'))).toBe(3);
    // weekend work at target does not count
    expect(currentStreak(at('2026-10-09', '2026-10-10', '2026-10-11', '2026-10-12'), 8, day('2026-10-12'))).toBe(2);
    // and on a Sunday the run up to Friday stands
    expect(currentStreak(at('2026-10-08', '2026-10-09'), 8, day('2026-10-11'))).toBe(2);
  });

  it('is broken by a missed weekday or one below target', () => {
    expect(currentStreak(at('2026-10-05', '2026-10-07'), 8, day('2026-10-07'))).toBe(1);
    expect(currentStreak({ ...at('2026-10-05', '2026-10-07'), '2026-10-06': 470 }, 8, day('2026-10-07'))).toBe(1);
    // yesterday missed: nothing running
    expect(currentStreak(at('2026-10-05'), 8, day('2026-10-07'))).toBe(0);
  });

  it('uses the target hours', () => {
    expect(currentStreak(at('2026-10-05', '2026-10-06'), 9, day('2026-10-06'))).toBe(0);
    expect(currentStreak(at('2026-10-05', '2026-10-06'), 0, day('2026-10-06'))).toBe(2); // falls back to 8 h
  });
});

describe('pet chatter', () => {
  it('greets by time of day', () => {
    expect(happyLines(new Date(2026, 9, 30, 7))).toContain('Huomenta!');
    expect(happyLines(new Date(2026, 9, 30, 10))).toContain('Kahvitauko?');
    expect(happyLines(new Date(2026, 9, 30, 16))).not.toContain('Kahvitauko?');
    expect(happyLines(new Date(2026, 9, 30, 18))).toContain('Iltavuoro?');
    for (const h of [7, 12, 16, 20]) expect(happyLines(new Date(2026, 9, 30, h)).length).toBeGreaterThan(1);
  });

  it('adds the season on its days, before the ordinary lines', () => {
    // [month, day, year (2026 unless given), line]
    const days: [number, number, string | null, number?][] = [
      [1, 1, 'Hyvää uutta vuotta!'],
      [1, 6, 'Hyvää uutta vuotta!'],
      [1, 7, null],
      [2, 13, null],
      [2, 14, 'Hyvää ystävänpäivää!'],
      [2, 15, null],
      [4, 29, null],
      [4, 30, 'Hauskaa vappua!'],
      [5, 1, 'Hauskaa vappua!'],
      [5, 2, null],
      [6, 18, null],
      [6, 19, 'Hyvää juhannusta!'],
      [6, 20, 'Hyvää juhannusta!'],
      [6, 21, null],
      [6, 26, null], // the Friday after
      [6, 18, null, 2027], // the Friday before
      [6, 19, null, 2027],
      [6, 24, null, 2027],
      [6, 25, 'Hyvää juhannusta!', 2027],
      [6, 26, 'Hyvää juhannusta!', 2027],
      [6, 27, null, 2027],
      [10, 30, null],
      [10, 31, 'Pöö!'],
      [11, 1, null],
      [12, 5, null],
      [12, 6, 'Hyvää itsenäisyyspäivää!'],
      [12, 7, null],
      [12, 23, null],
      [12, 24, 'Hyvää joulua!'],
      [12, 26, 'Hyvää joulua!'],
      [12, 27, 'Hyvää uutta vuotta!'],
      [12, 31, 'Hyvää uutta vuotta!'],
    ];
    for (const [m, d, line, y = 2026] of days) {
      const at = new Date(y, m - 1, d, 12);
      expect(seasonLines(at), `${d}.${m}.${y}`).toEqual(line ? [line] : []);
      expect(happyLines(at), `${d}.${m}.${y}`).toEqual([...(line ? [line] : []), 'Kahvitauko?', 'Moro!']);
    }
  });

  it('knows the work anniversary', () => {
    expect(anniversaryLine('2025-10-30', FRI)).toBe('Vuosi täynnä! Hienosti tehty.');
    expect(anniversaryLine('2024-10-30', FRI)).toBe('2 vuotta täynnä! Hienosti tehty.');
    expect(anniversaryLine('2025-10-29', FRI)).toBeNull();
    expect(anniversaryLine('2025-10-31', FRI)).toBeNull();
    expect(anniversaryLine('2026-10-30', FRI)).toBeNull(); // the first day itself
    expect(anniversaryLine(null, FRI)).toBeNull();
    expect(anniversaryLine(undefined, FRI)).toBeNull();
  });

  it('keeps an anniversary from 29 February on the 28th in other years', () => {
    expect(anniversaryLine('2024-02-29', new Date(2025, 1, 28, 9))).toBe('Vuosi täynnä! Hienosti tehty.');
    expect(anniversaryLine('2024-02-29', new Date(2025, 2, 1, 9))).toBeNull();
    expect(anniversaryLine('2024-02-29', new Date(2028, 1, 28, 9))).toBeNull();
    expect(anniversaryLine('2024-02-29', new Date(2028, 1, 29, 9))).toBe('4 vuotta täynnä! Hienosti tehty.');
  });

  it('tickles after enough pets inside the window, then starts over', () => {
    let times: number[] = [];
    let tickled = false;
    for (let i = 0; i < TICKLE_PETS; i++) ({ times, tickled } = tickle(times, 1000 + i * 100));
    expect(tickled).toBe(true);
    expect(times).toEqual([]);
    expect(TICKLE_LINE).toBe('Älä kutita!');

    // too slow: the old pets fall out of the window
    times = [];
    for (let i = 0; i < TICKLE_PETS * 2; i++) {
      ({ times, tickled } = tickle(times, i * (TICKLE_MS / (TICKLE_PETS - 2))));
      expect(tickled).toBe(false);
    }
  });
});
