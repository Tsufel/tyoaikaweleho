"""Tests for achievements.py — the pure achievements engine."""
from datetime import date, timedelta
from pathlib import Path

import achievements
from achievements import CATALOGUE, evaluate, newly, norm_target
from i18n_fi import TEXTS
from storage import WorkEntry

TODAY = date(2026, 10, 30)  # a Friday
MON = date(2026, 10, 5)


def _e(d, t_in, t_out, js="Sales"):
    return WorkEntry(id=f"{d}{t_in}", date=str(d), job_shift=js, time_in=t_in, time_out=t_out)


def _by_id(entries, **kw):
    kw.setdefault("today", TODAY)
    return {i["id"]: i for i in evaluate(entries, **kw)}


def _days(start, n, t_in="08:00", t_out="16:00"):
    return [_e(start + timedelta(days=k), t_in, t_out) for k in range(n)]


def test_catalogue_ids_unique_and_have_medals():
    import os
    ids = [a["id"] for a in CATALOGUE]
    assert len(ids) == len(set(ids)) == 28
    medals = os.path.join(os.path.dirname(__file__), "..", "frontend", "src", "assets", "medals")
    icons = [a.get("icon", a["id"]) for a in CATALOGUE]
    for name in icons + [f"hidden_{t}" for t in achievements.TIERS]:
        assert os.path.exists(os.path.join(medals, f"{name}.webp")), name
    assert {a["tier"] for a in CATALOGUE} == set(achievements.TIERS)


def test_streak_texts_say_what_a_streak_skips():
    # time off doesn't break one either (records.free_days); the page's mock and
    # the Finnish say the same
    texts = [a["desc"] for a in CATALOGUE if a["id"] in ("streak_5", "streak_10")]
    mock = (Path(__file__).parents[1] / "frontend/src/lib/api/mockAchievements.ts").read_text("utf-8")
    assert len(texts) == 2
    for text in texts:
        assert "(weekends, public holidays and time off don't count)" in text
        assert text in mock
        assert "poissaoloja" in TEXTS[text]


def test_empty_entries_nothing_met():
    items = evaluate([], today=TODAY)
    assert len(items) == len(CATALOGUE)
    assert all(i["met_on"] is None for i in items)
    assert all(i["progress"]["cur"] == 0 for i in items)
    assert newly(items, {}) == []


def test_item_shape():
    item = _by_id([_e(MON, "08:00", "16:00")])["hours_10"]
    assert item == {
        "id": "hours_10", "title": "10 hours", "desc": "Log 10 hours in total.",
        "icon": "hours_10", "tier": "bronze", "hidden": False,
        "progress": {"cur": 8.0, "goal": 10, "unit": "h"}, "met_on": None,
    }


def test_first_shift_met_on_earliest_date():
    a = _by_id([_e("2026-10-07", "08:00", "12:00"), _e("2026-10-06", "09:00", "10:00")])
    assert a["first_shift"]["met_on"] == "2026-10-06"
    assert a["first_shift"]["progress"] == {"cur": 1, "goal": 1, "unit": "shifts"}


def test_open_bad_date_future_and_zero_length_entries_ignored():
    entries = [
        _e(MON, "08:00", ""),               # running
        _e(MON, "", ""),                    # no times
        _e("not-a-date", "08:00", "16:00"),
        _e("2026-11-02", "08:00", "16:00"),  # after today
        _e(MON, "08:00", "08:00"),          # zero length
        _e(MON, "8x:00", "16:00"),          # garbage time
    ]
    a = _by_id(entries)
    assert all(i["met_on"] is None for i in a.values())


def test_entry_dated_today_counts():
    assert _by_id([_e(TODAY, "08:00", "16:00")])["first_shift"]["met_on"] == TODAY.isoformat()


def test_hours_thresholds_and_met_on_crossing_day():
    # 8 h + 2 h crosses 10 h on the second day.
    a = _by_id([_e(MON, "08:00", "16:00"), _e(MON + timedelta(1), "08:00", "10:00")])
    assert a["hours_10"]["met_on"] == "2026-10-06"
    assert a["hours_10"]["progress"]["cur"] == 10
    assert a["hours_100"]["progress"] == {"cur": 10.0, "goal": 100, "unit": "h"}


def test_hours_progress_floors_not_rounds():
    a = _by_id([_e(MON, "08:00", "17:59")])  # 9 h 59 min
    assert a["hours_10"]["met_on"] is None
    assert a["hours_10"]["progress"]["cur"] == 9.9


def test_progress_capped_at_goal_when_met():
    a = _by_id(_days(MON, 20))  # 160 h
    assert a["hours_10"]["progress"]["cur"] == 10
    assert a["hours_100"]["progress"]["cur"] == 100
    assert a["hours_500"]["progress"]["cur"] == 160.0


def test_target_days_counts_day_totals_split_across_shifts():
    # Two 4 h shifts on the same day hit an 8 h target.
    entries = []
    for k in range(10):
        d = MON + timedelta(k)
        entries += [_e(d, "08:00", "12:00"), _e(d, "13:00", "17:00")]
    a = _by_id(entries)
    assert a["target_10"]["met_on"] == (MON + timedelta(9)).isoformat()
    assert a["target_50"]["progress"]["cur"] == 10


def test_target_uses_target_hours():
    a = _by_id(_days(MON, 10, "08:00", "14:00"), target_hours=6)
    assert a["target_10"]["met_on"] is not None
    a = _by_id(_days(MON, 10, "08:00", "14:00"), target_hours=8)
    assert a["target_10"]["met_on"] is None


def test_norm_target_matches_timer():
    assert norm_target(7.5) == 7.5
    assert norm_target(0) == 8.0
    assert norm_target(-3) == 8.0
    assert norm_target(float("nan")) == 8.0
    assert norm_target(float("inf")) == 8.0
    assert norm_target(10 ** 400) == 8.0
    assert norm_target(None) == 8.0
    assert norm_target(True) == 8.0
    assert norm_target(0.5) == 1.0


# --- streak_5: workdays in a row at target ----------------------------------

def test_streak_mon_to_fri():
    a = _by_id(_days(MON, 5))
    assert a["streak_5"]["met_on"] == "2026-10-09"


def test_streak_weekend_does_not_break_run():
    # Wed, Thu, Fri, (weekend off), Mon, Tue
    entries = _days(date(2026, 10, 7), 3) + _days(date(2026, 10, 12), 2)
    a = _by_id(entries)
    assert a["streak_5"]["met_on"] == "2026-10-13"


def test_streak_weekend_work_neither_counts_nor_breaks():
    # Thu, Fri, Sat, Sun at target + Mon, Tue -> 4 workdays, not 5.
    entries = _days(date(2026, 10, 8), 6)
    a = _by_id(entries)
    assert a["streak_5"]["met_on"] is None
    assert a["streak_5"]["progress"]["cur"] == 4
    # Weekend below target doesn't break it either.
    entries = (_days(date(2026, 10, 7), 3) + [_e("2026-10-10", "10:00", "11:00")]
               + _days(date(2026, 10, 12), 2))
    assert _by_id(entries)["streak_5"]["met_on"] == "2026-10-13"


def test_streak_broken_by_missed_weekday():
    # Mon, Tue, (Wed off), Thu, Fri, Mon
    entries = _days(MON, 2) + _days(date(2026, 10, 8), 2) + _days(date(2026, 10, 12), 1)
    a = _by_id(entries)
    assert a["streak_5"]["met_on"] is None
    assert a["streak_5"]["progress"]["cur"] == 3


def test_streak_broken_by_weekday_below_target():
    entries = _days(MON, 2) + [_e("2026-10-07", "08:00", "12:00")] + _days(date(2026, 10, 8), 2)
    a = _by_id(entries)
    assert a["streak_5"]["met_on"] is None
    assert a["streak_5"]["progress"]["cur"] == 2


def test_streak_public_holidays_do_not_break_run():
    # Mon 30 Mar - Thu 2 Apr 2026, (Pitkäperjantai, weekend, 2. pääsiäispäivä), Tue 7 Apr
    entries = _days(date(2026, 3, 30), 4) + _days(date(2026, 4, 7), 1)
    a = _by_id(entries)
    assert a["streak_5"]["met_on"] == "2026-04-07"


def test_streak_work_on_a_public_holiday_neither_counts_nor_breaks():
    # Pitkäperjantai at target doesn't count: still met on Tue 7 Apr, not Fri 3 Apr
    entries = _days(date(2026, 3, 30), 5) + _days(date(2026, 4, 7), 1)
    assert _by_id(entries)["streak_5"]["met_on"] == "2026-04-07"
    # nor does a short shift on it break the run
    entries = (_days(date(2026, 3, 30), 4) + [_e("2026-04-03", "10:00", "11:00")]
               + _days(date(2026, 4, 7), 1))
    assert _by_id(entries)["streak_5"]["met_on"] == "2026-04-07"


def test_streak_uses_best_run_for_progress():
    entries = _days(MON, 4) + _days(date(2026, 10, 13), 2)  # Mon-Thu, (Fri, Mon off), Tue-Wed
    assert _by_id(entries)["streak_5"]["progress"]["cur"] == 4


def test_streak_time_off_does_not_break_run():
    # Mon-Wed, Thu 8 and Fri 9 Oct off, Mon-Tue
    entries = _days(MON, 3) + _days(MON + timedelta(days=7), 2)
    off = {MON + timedelta(days=3), MON + timedelta(days=4)}
    assert _by_id(entries)["streak_5"]["met_on"] is None
    assert _by_id(entries, off=off)["streak_5"]["met_on"] == "2026-10-13"
    # one of the two isn't enough
    assert _by_id(entries, off={MON + timedelta(days=3)})["streak_5"]["met_on"] is None


def test_streak_a_day_off_that_was_worked_counts_like_any_other():
    off = {MON + timedelta(days=2)}
    assert _by_id(_days(MON, 5), off=off)["streak_5"]["met_on"] == "2026-10-09"
    short = _days(MON, 2) + [_e(MON + timedelta(days=2), "08:00", "10:00")] \
        + _days(MON + timedelta(days=3), 2)
    assert _by_id(short, off=off)["streak_5"]["progress"]["cur"] == 2
    # but a shift of no paid time is no hours
    empty = _e(MON + timedelta(days=2), "08:00", "08:30")
    empty.break_minutes = 30
    entries = _days(MON, 2) + [empty] + _days(MON + timedelta(days=3), 2)
    assert _by_id(entries, off=off)["streak_5"]["progress"]["cur"] == 4


def test_pet_stats_has_the_days_off_of_the_window():
    first = TODAY - timedelta(days=achievements.PET_WINDOW_DAYS - 1)
    off = [TODAY + timedelta(days=1), TODAY, first, first - timedelta(days=1)]
    assert achievements.pet_stats([], TODAY, off)["off"] == [first.isoformat(), TODAY.isoformat()]
    assert achievements.pet_stats([], TODAY)["off"] == []


def test_pet_stats_has_the_first_closed_shift():
    def first(*entries):
        return achievements.pet_stats(list(entries), TODAY)["first_shift"]

    future = _e(TODAY + timedelta(days=1), "08:00", "16:00")
    opened = _e("2019-01-01", "08:00", "")
    assert first() is None
    assert first(opened) is None
    assert first(future) is None
    # outside the window and in any order
    assert first(future, _e(MON, "08:00", "16:00"), opened,
                 _e("2020-02-03", "08:00", "16:00")) == "2020-02-03"


# --- weeks_4 ----------------------------------------------------------------

def test_weeks_in_a_row():
    entries = [_e(MON + timedelta(weeks=k, days=k % 3), "08:00", "09:00") for k in range(4)]
    a = _by_id(entries)
    assert a["weeks_4"]["met_on"] == (MON + timedelta(weeks=3, days=0)).isoformat()


def test_weeks_gap_resets():
    start = date(2026, 9, 7)
    entries = [_e(start + timedelta(weeks=k), "08:00", "09:00") for k in (0, 1, 2, 4, 5)]
    a = _by_id(entries)
    assert a["weeks_4"]["met_on"] is None
    assert a["weeks_4"]["progress"]["cur"] == 3


def test_weeks_in_a_row_pass_over_a_week_off():
    entries = [_e(MON + timedelta(weeks=w), "08:00", "16:00") for w in (0, 1, 4, 5)]
    away = {MON + timedelta(weeks=2, days=d) for d in range(12)}   # two weeks, Mon to Fri
    assert _by_id(entries, today=date(2026, 12, 1))["weeks_4"]["progress"]["cur"] == 2
    assert _by_id(entries, today=date(2026, 12, 1), off=away)["weeks_4"]["met_on"] == "2026-11-09"
    # a workday left in one of them breaks it
    away.remove(MON + timedelta(weeks=3))
    assert _by_id(entries, today=date(2026, 12, 1), off=away)["weeks_4"]["met_on"] is None


def test_weeks_are_iso_weeks_starting_monday():
    # Sun 18th and Mon 19th are in different ISO weeks: 41, 42, 43, 44.
    entries = [_e(d, "08:00", "09:00") for d in
               ("2026-10-05", "2026-10-18", "2026-10-19", "2026-10-26")]
    assert _by_id(entries)["weeks_4"]["met_on"] == "2026-10-26"


def test_weeks_across_iso_year_with_week_53():
    # 2026 has an ISO week 53: weeks 51, 52, 53, then 2027 week 1.
    entries = [_e(d, "08:00", "09:00") for d in
               ("2026-12-16", "2026-12-21", "2026-12-31", "2027-01-08")]
    a = _by_id(entries, today=date(2027, 6, 1))
    assert a["weeks_4"]["met_on"] == "2027-01-08"


# --- shift types ------------------------------------------------------------

def test_overnight_counts_on_start_date_and_toward_hours():
    a = _by_id([_e("2026-10-09", "22:00", "06:00")])
    assert a["first_overnight"]["met_on"] == "2026-10-09"
    assert a["hours_10"]["progress"]["cur"] == 8.0
    assert a["night_owl"]["met_on"] == "2026-10-09"


def test_shift_ending_at_midnight_is_not_overnight():
    assert _by_id([_e(MON, "16:00", "00:00")])["first_overnight"]["met_on"] is None
    assert _by_id([_e(MON, "16:00", "00:01")])["first_overnight"]["met_on"] == MON.isoformat()


def test_early_bird_boundary():
    assert _by_id([_e(MON, "05:59", "08:00")])["early_bird"]["met_on"] == MON.isoformat()
    assert _by_id([_e(MON, "06:00", "08:00")])["early_bird"]["met_on"] is None


def test_night_owl_boundary():
    assert _by_id([_e(MON, "14:00", "22:00")])["night_owl"]["met_on"] is None
    assert _by_id([_e(MON, "14:00", "22:01")])["night_owl"]["met_on"] == MON.isoformat()
    assert _by_id([_e(MON, "23:30", "01:00")])["night_owl"]["met_on"] == MON.isoformat()


def test_marathon_boundary_and_progress():
    a = _by_id([_e(MON, "06:00", "17:59")])
    assert a["marathon_12h"]["met_on"] is None
    assert a["marathon_12h"]["progress"] == {"cur": 11.9, "goal": 12, "unit": "h"}
    assert _by_id([_e(MON, "06:00", "18:00")])["marathon_12h"]["met_on"] == MON.isoformat()
    # Overnight 20:00 -> 08:00 is 12 h too.
    assert _by_id([_e(MON, "20:00", "08:00")])["marathon_12h"]["met_on"] == MON.isoformat()


def test_marathon_is_one_shift_not_a_day_total():
    a = _by_id([_e(MON, "06:00", "12:00"), _e(MON, "12:30", "18:30")])
    assert a["marathon_12h"]["met_on"] is None
    for aid in ("marathon_12h", "lulz_inferno", "lulz_blue_overtime"):
        assert a[aid]["progress"]["cur"] == 6.0, aid


# --- earnings ---------------------------------------------------------------

def test_earnings_use_pay_rate():
    entries = _days(MON, 10)  # 80 h
    a = _by_id(entries, rates=12.5)  # 1000 € exactly on day 10
    assert a["earned_1k"]["met_on"] == (MON + timedelta(9)).isoformat()
    assert a["earned_10k"]["progress"] == {"cur": 1000, "goal": 10000, "unit": "€"}


def test_earnings_round_to_cents_like_stats():
    # 4971 min at 12.07 = 999.9995 -> Stats shows 1000.00, so the badge unlocks.
    entries = _days(MON, 10, "00:00", "08:00") + [_e(MON + timedelta(10), "00:00", "02:51")]
    a = _by_id(entries, rates=12.07)
    assert a["earned_1k"]["met_on"] == (MON + timedelta(10)).isoformat()
    assert a["earned_10k"]["progress"]["cur"] == 1000


def test_earnings_without_valid_pay_rate():
    entries = _days(MON, 10)
    for rate in (0, -5, float("nan"), None, True):
        a = _by_id(entries, rates=rate)
        assert a["earned_1k"]["met_on"] is None
        assert a["earned_1k"]["progress"]["cur"] == 0


# --- Lulz -------------------------------------------------------------------

def test_inferno_at_125_percent_of_target():
    # 8 h target -> 10 h.
    assert _by_id([_e(MON, "08:00", "17:59")])["lulz_inferno"]["met_on"] is None
    assert _by_id([_e(MON, "08:00", "18:00")])["lulz_inferno"]["met_on"] == MON.isoformat()
    # 6 h target -> 7.5 h.
    a = _by_id([_e(MON, "08:00", "15:30")], target_hours=6)
    assert a["lulz_inferno"]["met_on"] == MON.isoformat()
    assert a["lulz_inferno"]["progress"]["goal"] == 7.5


def test_blue_overtime_once_past_target():
    # Same rule as the blue clock-out blast: minutes > target * 60.
    assert _by_id([_e(MON, "08:00", "16:00")])["lulz_blue_overtime"]["met_on"] is None
    a = _by_id([_e(MON, "08:00", "16:01")])
    assert a["lulz_blue_overtime"]["met_on"] == MON.isoformat()
    assert a["lulz_blue_overtime"]["progress"] == {"cur": 8, "goal": 8, "unit": "h"}
    # Past target but short of inferno.
    a = _by_id([_e(MON, "08:00", "09:10")], target_hours=1)
    assert a["lulz_blue_overtime"]["met_on"] == MON.isoformat()
    assert a["lulz_inferno"]["met_on"] is None


def test_met_progress_snaps_to_fractional_goal():
    a = _by_id([_e(MON, "08:00", "15:30")], target_hours=7.25)
    assert a["lulz_blue_overtime"]["progress"] == {"cur": 7.25, "goal": 7.25, "unit": "h"}


def test_fractional_target():
    assert _by_id(_days(MON, 10, "08:00", "15:30"), target_hours=7.5)["target_10"]["met_on"] \
        == (MON + timedelta(9)).isoformat()
    a = _by_id([_e(MON, "08:00", "15:29")], target_hours=7.5)
    assert a["target_10"]["progress"]["cur"] == 0
    # Inferno at 7.5 * 1.25 = 9.375 h = 562.5 min.
    assert _by_id([_e(MON, "08:00", "17:22")], target_hours=7.5)["lulz_inferno"]["met_on"] is None
    assert _by_id([_e(MON, "08:00", "17:23")], target_hours=7.5)["lulz_inferno"]["met_on"] \
        == MON.isoformat()


def test_lulz_is_per_shift_not_per_day():
    a = _by_id([_e(MON, "08:00", "13:00"), _e(MON, "14:00", "19:00")])
    assert a["lulz_inferno"]["met_on"] is None
    assert a["lulz_blue_overtime"]["met_on"] is None


def test_invalid_target_falls_back_to_8h():
    a = _by_id([_e(MON, "08:00", "18:00")], target_hours=0)
    assert a["lulz_inferno"]["met_on"] == MON.isoformat()


# --- replay order and newly -------------------------------------------------

def test_input_order_does_not_matter():
    entries = _days(MON, 12) + [_e("2026-10-02", "05:00", "18:00")]
    a = evaluate(entries, rates=15, today=TODAY)
    b = evaluate(list(reversed(entries)), rates=15, today=TODAY)
    assert a == b


def test_newly_excludes_seen_and_unmet():
    items = evaluate(_days(MON, 2), today=TODAY)
    assert newly(items, {}) == ["first_shift", "hours_10"]
    assert newly(items, {"first_shift": "2026-10-05"}) == ["hours_10"]


def test_hidden_flags():
    hidden = {a["id"] for a in CATALOGUE if a.get("hidden")}
    assert hidden == {"first_overnight", "early_bird", "night_owl", "marathon_12h",
                      "lulz_inferno", "lulz_blue_overtime", "friday_13", "leet",
                      "double_header", "joulu", "no_days_off", "one_year"}
    # Every tier has at least one hidden achievement (for its hidden_<tier> medal).
    assert {a["tier"] for a in CATALOGUE if a.get("hidden")} == set(achievements.TIERS)
    assert {i["id"] for i in evaluate([], today=TODAY) if i["hidden"]} == hidden


# ── more milestones (#88) ────────────────────────────────────────────────────

def test_reused_medal_icons():
    a = _by_id([])
    assert a["hours_250"]["icon"] == "hours_100"
    assert a["streak_10"]["icon"] == "streak_5"
    assert a["first_shift"]["icon"] == "first_shift"


def test_hours_250_and_2500_thresholds():
    # 32 days x 8 h = 256 h; the 250 h mark is crossed on the 32nd day
    entries = [_e(date(2025, 1, 1) + timedelta(days=k), "08:00", "16:00") for k in range(32)]
    a = _by_id(entries)
    assert a["hours_250"]["met_on"] == "2025-02-01"
    assert a["hours_2500"]["met_on"] is None
    assert a["hours_2500"]["progress"] == {"cur": 256.0, "goal": 2500, "unit": "h"}


def test_centurion_on_the_100th_shift():
    entries = [_e(date(2026, 1, 1) + timedelta(days=k), "08:00", "09:00") for k in range(99)]
    a = _by_id(entries)
    assert a["shifts_100"]["met_on"] is None and a["shifts_100"]["progress"]["cur"] == 99
    # a second shift on the last day is the 100th
    a = _by_id(entries + [_e("2026-04-09", "10:00", "11:00")])
    assert a["shifts_100"]["met_on"] == "2026-04-09"


def test_streak_10_spans_weekends():
    # Mon 5 Oct to Fri 16 Oct: 10 workdays
    entries = _days(MON, 12)
    a = _by_id(entries)
    assert a["streak_10"]["met_on"] == "2026-10-16"
    a = _by_id(_days(MON, 11))  # up to Thu 15 Oct: 9 workdays
    assert a["streak_10"]["met_on"] is None and a["streak_10"]["progress"]["cur"] == 9


def test_weeks_12_in_a_row():
    mondays = [MON - timedelta(weeks=k) for k in range(12)]
    a = _by_id([_e(d, "08:00", "09:00") for d in mondays])
    assert a["weeks_12"]["met_on"] == MON.isoformat()
    a = _by_id([_e(d, "08:00", "09:00") for d in mondays[:-1]])
    assert a["weeks_12"]["met_on"] is None and a["weeks_12"]["progress"]["cur"] == 11


# ── calendar Easter eggs (#89) ───────────────────────────────────────────────

def test_friday_13():
    assert _by_id([_e("2026-11-13", "08:00", "09:00")], today=date(2026, 11, 30))["friday_13"]["met_on"] \
        == "2026-11-13"
    # Thursday the 13th and Friday the 14th don't count
    a = _by_id([_e("2026-08-13", "08:00", "09:00"), _e("2026-08-14", "08:00", "09:00")])
    assert a["friday_13"]["met_on"] is None


def test_overnight_from_thursday_12th_is_not_friday_13():
    # counts on its start date, so running into Friday the 13th doesn't count
    assert _by_id([_e("2026-11-12", "22:00", "06:00")], today=date(2026, 11, 30))["friday_13"]["met_on"] is None


def test_joulu_christmas_eve_to_boxing_day():
    late = date(2027, 1, 31)
    for d, met in (("2026-12-23", False), ("2026-12-24", True), ("2026-12-25", True),
                   ("2026-12-26", True), ("2026-12-27", False)):
        a = _by_id([_e(d, "10:00", "14:00")], today=late)
        assert (a["joulu"]["met_on"] == d) is met, d


def test_leet_needs_exactly_13_37():
    assert _by_id([_e(MON, "13:37", "18:00")])["leet"]["met_on"] == MON.isoformat()
    assert _by_id([_e(MON, "13:36", "18:00"), _e(MON + timedelta(days=1), "13:38", "18:00")])["leet"]["met_on"] \
        is None


def test_double_header():
    a = _by_id([_e(MON, "08:00", "12:00"), _e(MON + timedelta(days=1), "08:00", "12:00")])
    assert a["double_header"]["met_on"] is None
    a = _by_id([_e(MON, "08:00", "12:00"), _e(MON, "17:00", "21:00")])
    assert a["double_header"]["met_on"] == MON.isoformat()


def test_no_days_off_needs_one_whole_iso_week():
    # Mon 5 to Sun 11 Oct
    assert _by_id(_days(MON, 7))["no_days_off"]["met_on"] == "2026-10-11"
    # seven days in a row but Wed to Tue: two weeks, never all seven in one
    a = _by_id(_days(MON + timedelta(days=2), 7))
    assert a["no_days_off"]["met_on"] is None
    assert a["no_days_off"]["progress"]["cur"] == 5


def test_one_year_after_the_first_shift():
    first = date(2025, 10, 5)
    a = _by_id([_e(first, "08:00", "09:00"), _e(first + timedelta(days=364), "08:00", "09:00")])
    assert a["one_year"]["met_on"] is None and a["one_year"]["progress"]["cur"] == 364
    a = _by_id([_e(first, "08:00", "09:00"), _e(first + timedelta(days=365), "08:00", "09:00")])
    assert a["one_year"]["met_on"] == (first + timedelta(days=365)).isoformat()
