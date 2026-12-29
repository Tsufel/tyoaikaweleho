"""Time off by the day and the running balance (saldo) of worked hours
against a target.

Pure: plain rows in, plain values out; storage.py owns the file and
webapp/controller.py the clock.

*absences* are storage.get_absences() rows, *rule* is
storage.get_balance_rule(). A public holiday is never a workday, whatever
the rule says.
"""
from datetime import date, timedelta

import holidays
import i18n
from achievements import countable_shifts
from utils import net_minutes

MONTHS_SHOWN = 12
_ONE_DAY = timedelta(days=1)


def _days(first: date, last: date):
    d = first
    while d <= last:
        yield d
        if d == date.max:  # a hand-edited year 9999
            return
        d += _ONE_DAY


def days_off(absences) -> dict[date, str]:
    """Every day of *absences* -> its kind."""
    out = {}
    for a in absences:
        for d in _days(date.fromisoformat(a["from"]), date.fromisoformat(a["to"])):
            out[d] = a["kind"]
    return out


def day_off(absences, day: date) -> str | None:
    """The kind of time off on *day*, or None."""
    iso = day.isoformat()
    for a in absences:
        if a["from"] <= iso <= a["to"]:
            return a["kind"]
    return None


def workdays(first: date, last: date, days) -> int:
    """How many days of first..last are on the work week *days* (Monday = 0)
    and not public holidays."""
    return sum(1 for d in _days(first, last)
               if d.weekday() in days and not holidays.is_holiday(d))


def day_target(day: date, kind: str | None, rule: dict) -> int:
    """Minutes expected on *day*, given its time off (or None). A flex day
    keeps its target: that is what uses up the balance."""
    if day.weekday() not in rule["days"] or kind in ("holiday", "sick", "other"):
        return 0
    return 0 if holidays.is_holiday(day) else rule["day_minutes"]


def summarize(entries, absences, rule: dict, today: date) -> dict:
    """The get_balance() payload.

    Counts rule["from"]..yesterday, and today once today's hours reach
    today's target, so a morning never shows a day's worth of minus. Week and
    month are the current ones, over the same days."""
    worked: dict[date, int] = {}  # closed shifts only, by start date
    for d, _start, _gross, e in countable_shifts(entries, today):
        worked[d] = worked.get(d, 0) + net_minutes(e)
    off = days_off(absences)
    first = date.fromisoformat(rule["from"])

    today_target = day_target(today, off.get(today), rule)
    as_of = today if worked.get(today, 0) >= today_target else today - _ONE_DAY

    monday = today - timedelta(days=today.weekday())
    week = {"worked": 0, "target": 0}
    months: dict[tuple[int, int], dict] = {}
    balance = rule["opening_minutes"]
    for d in _days(first, as_of):
        w, t = worked.get(d, 0), day_target(d, off.get(d), rule)
        balance += w - t
        row = months.setdefault((d.year, d.month), {"worked": 0, "target": 0})
        row["worked"] += w
        row["target"] += t
        row["balance"] = balance
        if d >= monday:
            week["worked"] += w
            week["target"] += t

    this = (today.year, today.month)
    if first <= today:  # the 1st, before today counts: a month with nothing yet
        months.setdefault(this, {"worked": 0, "target": 0, "balance": balance})
    month = months.get(this, {"worked": 0, "target": 0})
    return {
        "enabled": rule["enabled"],
        "from": rule["from"],
        "as_of": as_of.isoformat(),
        "opening_minutes": rule["opening_minutes"],
        "balance_minutes": balance,
        "week": week,
        "month": {"worked": month["worked"], "target": month["target"]},
        "months": [{"key": f"{y:04d}-{m:02d}", "label": i18n.strftime(date(y, m, 1), "%B %Y"),
                    "worked": r["worked"], "target": r["target"], "balance": r["balance"]}
                   for (y, m), r in list(months.items())[-MONTHS_SHOWN:]],
    }
