"""balance.py: days off, workdays and the running balance, rule by rule."""
from datetime import date, timedelta

import pytest

from balance import day_off, day_target, days_off, summarize, workdays
from storage import WorkEntry

MON_FRI = [0, 1, 2, 3, 4]
# September 2026 has no public holidays; the 1st is a Tuesday
TODAY = date(2026, 9, 23)   # a Wednesday
RULE = {"enabled": True, "from": "2026-09-21", "day_minutes": 450, "days": MON_FRI,
        "opening_minutes": 0}


def _off(first, last=None, kind="holiday"):
    return {"id": first, "from": first, "to": last or first, "kind": kind, "note": ""}


def _e(d, t_in="08:00", t_out="15:30", **kw):
    return WorkEntry(id=f"{d}{t_in}", date=str(d), job_shift="Sales", time_in=t_in,
                     time_out=t_out, **kw)


def _sum(entries=(), absences=(), today=TODAY, **rule):
    return summarize(entries, absences, {**RULE, **rule}, today)


# --- days off and workdays --------------------------------------------------

def test_days_off_covers_both_ends():
    off = days_off([_off("2026-12-30", "2027-01-02"), _off("2027-02-01", kind="flex")])
    assert sorted(off) == [date(2026, 12, 30), date(2026, 12, 31), date(2027, 1, 1),
                           date(2027, 1, 2), date(2027, 2, 1)]
    assert off[date(2027, 1, 1)] == "holiday" and off[date(2027, 2, 1)] == "flex"


def test_day_off():
    rows = [_off("2026-09-21", "2026-09-23", "sick")]
    assert day_off(rows, date(2026, 9, 20)) is None
    assert day_off(rows, date(2026, 9, 21)) == day_off(rows, date(2026, 9, 23)) == "sick"
    assert day_off(rows, date(2026, 9, 24)) is None


@pytest.mark.parametrize("first,last,days,expected", [
    ((2027, 7, 5), (2027, 7, 16), MON_FRI, 10),
    ((2026, 12, 21), (2026, 12, 27), MON_FRI, 3),     # Christmas Eve to Boxing Day
    ((2026, 12, 28), (2027, 1, 6), MON_FRI, 6),       # New Year's Day and Epiphany
    ((2027, 6, 21), (2027, 6, 27), MON_FRI, 4),       # Midsummer Eve is a Friday
    ((2027, 6, 21), (2027, 6, 27), [4, 5, 6], 1),     # its Saturday is one too
    ((2027, 7, 10), (2027, 7, 11), MON_FRI, 0),       # a weekend
])
def test_workdays(first, last, days, expected):
    assert workdays(date(*first), date(*last), days) == expected


@pytest.mark.parametrize("day,kind,expected", [
    (date(2026, 9, 21), None, 450),
    (date(2026, 9, 20), None, 0),              # a Sunday
    (date(2026, 9, 21), "holiday", 0),
    (date(2026, 9, 21), "sick", 0),
    (date(2026, 9, 21), "other", 0),
    (date(2026, 9, 21), "flex", 450),
    (date(2026, 12, 24), None, 0),             # a public holiday
    (date(2026, 12, 24), "flex", 0),
])
def test_day_target(day, kind, expected):
    assert day_target(day, kind, RULE) == expected


# --- the balance ------------------------------------------------------------

def test_yesterday_is_the_last_day_until_today_reaches_its_target():
    entries = [_e("2026-09-21"), _e("2026-09-22", "08:00", "16:30")]
    b = _sum(entries)
    assert (b["balance_minutes"], b["as_of"]) == (60, "2026-09-22")
    b = _sum([*entries, _e("2026-09-23", "08:00", "15:29")])   # a minute short
    assert (b["balance_minutes"], b["as_of"]) == (60, "2026-09-22")
    b = _sum([*entries, _e("2026-09-23", "08:00", "16:00")])
    assert (b["balance_minutes"], b["as_of"]) == (90, "2026-09-23")
    assert b["week"] == b["month"] == {"worked": 450 + 510 + 480, "target": 1350}


def test_a_missed_workday_is_minus_and_the_weekend_is_not():
    b = _sum(today=date(2026, 9, 28))   # the next Monday: a whole week missed
    assert (b["balance_minutes"], b["as_of"]) == (-5 * 450, "2026-09-27")
    assert b["week"] == {"worked": 0, "target": 0}   # the new week has nothing yet


def test_today_counts_at_once_when_nothing_is_expected():
    saturday = date(2026, 9, 26)
    entries = [_e(f"2026-09-{d}") for d in range(21, 26)]
    b = _sum(entries, today=saturday)
    assert (b["balance_minutes"], b["as_of"]) == (0, "2026-09-26")
    b = _sum([*entries, _e(saturday, "10:00", "12:00")], today=saturday)
    assert b["balance_minutes"] == 120


def test_time_off_takes_the_target_away_and_flex_keeps_it():
    for kind in ("holiday", "sick", "other"):
        b = _sum([_e("2026-09-21")], [_off("2026-09-22", kind=kind)])
        assert b["balance_minutes"] == 0
        assert b["week"] == {"worked": 450, "target": 450}
    b = _sum([_e("2026-09-21")], [_off("2026-09-22", kind="flex")])
    assert b["balance_minutes"] == -450


def test_hours_on_a_day_off_are_all_plus():
    assert _sum([_e("2026-09-21"), _e("2026-09-22", "08:00", "10:00")],
                [_off("2026-09-22")])["balance_minutes"] == 120


def test_today_off_counts_today_but_flex_waits_for_tomorrow():
    entries = [_e("2026-09-21"), _e("2026-09-22")]
    b = _sum(entries, [_off("2026-09-23")])
    assert (b["balance_minutes"], b["as_of"]) == (0, "2026-09-23")
    b = _sum(entries, [_off("2026-09-23", kind="flex")])
    assert (b["balance_minutes"], b["as_of"]) == (0, "2026-09-22")


def test_public_holidays_have_no_target():
    b = summarize([], [], {**RULE, "from": "2026-12-21"}, date(2026, 12, 28))
    assert b["balance_minutes"] == -3 * 450


def test_opening_balance_is_carried_over():
    assert _sum([_e("2026-09-21"), _e("2026-09-22")],
                opening_minutes=-210)["balance_minutes"] == -210
    b = _sum([_e("2026-09-01")], opening_minutes=600)   # from before counting began
    assert (b["opening_minutes"], b["balance_minutes"]) == (600, 600 - 900)


def test_only_paid_time_of_closed_shifts_counts_on_its_start_date():
    b = _sum([_e("2026-09-20", "22:00", "06:00"),                       # before `from`
              _e("2026-09-21", "22:00", "06:00", break_minutes=30),     # all on Monday
              _e("2026-09-22", "08:00", ""),                            # no end yet
              _e("garbage"), _e("2026-09-25")])                         # after today
    assert b["week"] == {"worked": 450, "target": 900}
    assert b["balance_minutes"] == -450


def test_from_today_or_later():
    b = _sum(**{"from": "2026-09-23"}, opening_minutes=60)
    assert (b["balance_minutes"], b["as_of"]) == (60, "2026-09-22")
    assert b["months"] == [{"key": "2026-09", "label": "September 2026",
                            "worked": 0, "target": 0, "balance": 60}]
    b = _sum([_e("2026-09-22")], **{"from": "2026-10-01"}, opening_minutes=60)
    assert (b["balance_minutes"], b["months"]) == (60, [])
    assert b["week"] == b["month"] == {"worked": 0, "target": 0}


def test_months_run_on_and_keep_the_last_twelve():
    # an hour's work on the 15th of every month, all of them time off
    entries, d = [], date(2025, 6, 15)
    while d <= TODAY:
        entries.append(_e(d, "08:00", "09:00"))
        d = (d.replace(day=1) + timedelta(days=31)).replace(day=15)
    b = _sum(entries, [_off("2025-06-01", "2026-05-31"), _off("2026-06-01", "2026-12-31")],
             **{"from": "2025-06-01"})
    assert len(b["months"]) == 12
    assert b["months"][0] == {"key": "2025-10", "label": "October 2025",
                              "worked": 60, "target": 0, "balance": 300}
    assert b["months"][-1] == {"key": "2026-09", "label": "September 2026",
                               "worked": 60, "target": 0, "balance": 16 * 60}
    assert b["balance_minutes"] == 16 * 60


def test_the_first_of_a_month_starts_an_empty_row():
    b = _sum([_e(f"2026-09-{d}") for d in range(21, 31) if date(2026, 9, d).weekday() < 5],
             today=date(2026, 10, 1))
    assert b["as_of"] == "2026-09-30"
    assert b["month"] == {"worked": 0, "target": 0}
    assert [(m["key"], m["balance"]) for m in b["months"]] == [("2026-09", 0), ("2026-10", 0)]


def test_the_rule_is_handed_back():
    b = _sum(enabled=False)
    assert b["enabled"] is False and b["from"] == "2026-09-21"
