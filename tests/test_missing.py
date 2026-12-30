"""missing.py: workdays with no shift, and list_month's missing_days."""
import json
import os
from datetime import date, datetime, timedelta

import pytest

import storage
import timer as timer_module
from missing import missing_days
from timer import WorkTimer
from webapp.controller import ShiftController

# The page's dev mock runs the same cases (frontend/tests/missingDays.test.ts)
with open(os.path.join(os.path.dirname(__file__), "fixtures", "missing_days.json"),
          encoding="utf-8") as f:
    CASES = json.load(f)["cases"]


def _entry(iso, t_out="16:00"):
    return storage.WorkEntry(id=storage.new_entry_id(), date=iso, job_shift="Sales",
                             time_in="08:00", time_out=t_out)


def _worked(case):
    out = set()
    for w in case["worked"]:
        first, last, days = w if isinstance(w, list) else (w, w, range(7))
        d = date.fromisoformat(first)
        while d <= date.fromisoformat(last):
            if d.weekday() in days:
                out.add(d.isoformat())
            d += timedelta(days=1)
    return sorted(out - set(case.get("except", [])))


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_missing_days(case):
    absences = [{"from": a, "to": b, "kind": "holiday"} for a, b in case.get("absences", [])]
    assert missing_days([_entry(d) for d in _worked(case)], absences,
                        case.get("rule", [0, 1, 2, 3, 4]), case["year"], case["month"],
                        date.fromisoformat(case["today"]), case.get("busy", ())) == case["missing"]


@pytest.fixture()
def ctrl(tmp_storage, tmp_timer):
    # Tuesdays 1 and 8 December are worked, the 15th and 22nd aren't
    for iso in ("2026-12-01", "2026-12-08"):
        storage.save_entry(_entry(iso))
    clock = {"now": datetime(2026, 12, 23, 9, 0)}
    c = ShiftController(timer=WorkTimer(), clock=lambda: clock["now"])
    c.test_clock = clock
    return c


def _listed(ctrl):
    return ctrl.list_month(2026, 12)["data"]["missing_days"]


def test_list_month_carries_them_while_the_balance_is_off(ctrl):
    assert not storage.get_balance_rule()["enabled"]
    assert _listed(ctrl) == ["2026-12-15", "2026-12-22"]
    assert ctrl.list_month(2026, 11)["data"]["missing_days"] == []


def test_an_open_shift_and_a_time_off_fill_the_day(ctrl):
    storage.save_entry(_entry("2026-12-15", ""))
    assert _listed(ctrl) == ["2026-12-22"]
    r = ctrl.save_absence({"from": "2026-12-22", "to": "2026-12-22", "kind": "sick"})
    assert r["ok"], r
    assert _listed(ctrl) == []


def test_the_running_shifts_day_is_not_missing(ctrl):
    ctrl.test_clock["now"] = datetime(2026, 12, 22, 22, 0)
    assert ctrl.timer_start("now", job_shift="Sales")["ok"]
    ctrl.test_clock["now"] = datetime(2026, 12, 23, 2, 0)
    assert _listed(ctrl) == ["2026-12-15"]


def test_the_day_of_a_shift_waiting_for_recovery_is_not_missing(ctrl):
    ctrl.test_clock["now"] = datetime(2026, 12, 22, 22, 0)
    assert ctrl.timer_start("now", job_shift="Sales")["ok"]
    ctrl.test_clock["now"] = datetime(2026, 12, 23, 9, 0)
    again = ShiftController(timer=WorkTimer(), clock=lambda: ctrl.test_clock["now"])
    assert _listed(again) == ["2026-12-15"]
    os.remove(timer_module._SESSION_FILE)
    assert _listed(again) == ["2026-12-15", "2026-12-22"]
