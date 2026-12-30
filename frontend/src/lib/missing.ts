import { daysOff } from './absences';
import type { Absence, IsoDate, WorkEntry } from './api/types';
import { holidayName } from './holidays';
import { toIsoDate } from './time';

// missing.py for the dev mock (tests/fixtures/missing_days.json is the spec).

/** missing.USUAL_WEEKS, missing.USUAL_TIMES */
const USUAL_WEEKS = 8;
const USUAL_TIMES = 2;

/** The month's past workdays with no shift, open or closed. `busy` dates have
 *  a shift that isn't saved yet: the running one's. */
export function missingDays(
  entries: Pick<WorkEntry, 'date'>[],
  absences: Absence[],
  ruleDays: number[],
  year: number,
  month: number,
  today: Date,
  busy: IsoDate[] = [],
): IsoDate[] {
  const worked = new Set(entries.map((e) => e.date));
  const off = daysOff(absences);
  const now = toIsoDate(today);
  const out: IsoDate[] = [];
  for (let n = 1; n <= new Date(year, month, 0).getDate(); n++) {
    const day = new Date(year, month - 1, n);
    const iso = toIsoDate(day);
    if (iso >= now) break;
    if (!ruleDays.includes((day.getDay() + 6) % 7) || worked.has(iso) || busy.includes(iso) || holidayName(day) || off.has(iso)) continue;
    let times = 0;
    for (let w = 1; w <= USUAL_WEEKS; w++) if (worked.has(toIsoDate(new Date(year, month - 1, n - 7 * w)))) times++;
    if (times >= USUAL_TIMES) out.push(iso);
  }
  return out;
}
