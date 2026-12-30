"""Workdays with no shift on them, so a forgotten day is seen before the
timesheet is sent.

Pure: plain rows in, plain values out, like balance.py.
"""
import calendar
from datetime import date, timedelta

import balance
import holidays

# A weekday is usual when it was worked at least this many times in the weeks
# before: a new user, a part-timer's free day and the time before the first
# shift are never listed
USUAL_WEEKS = 8
USUAL_TIMES = 2


def missing_days(entries, absences, rule_days, year: int, month: int, today: date,
                 busy=()) -> list[str]:
    """The month's past workdays (ISO) that have no shift, open or closed.

    *absences* are storage.get_absences() rows, *rule_days* the balance rule's
    weekdays (Monday = 0). *busy* dates have a shift that isn't saved yet: the
    running one's."""
    worked = {e.date for e in entries}
    out = []
    for n in range(1, calendar.monthrange(year, month)[1] + 1):
        day = date(year, month, n)
        if day >= today:
            break
        iso = day.isoformat()
        if (day.weekday() not in rule_days or iso in worked or iso in busy
                or holidays.is_holiday(day) or balance.day_off(absences, day)):
            continue
        times = sum((day - timedelta(weeks=w)).isoformat() in worked
                    for w in range(1, USUAL_WEEKS + 1))
        if times >= USUAL_TIMES:
            out.append(iso)
    return out
