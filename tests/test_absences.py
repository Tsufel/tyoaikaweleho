"""Time off: storage.py, the controller and api methods, and where it counts
(month, timer state, start reminder, streaks, pet). The balance rules are in
test_balance.py."""
import json
import os
from datetime import datetime

import pytest

import storage
from timer import WorkTimer
from webapp.api import Api
from webapp.controller import ShiftController

NOW = datetime(2026, 9, 23, 10, 0)   # a Wednesday


@pytest.fixture()
def ctrl(tmp_storage, tmp_timer):
    return ShiftController(timer=WorkTimer(), clock=lambda: NOW)


def _raw():
    with open(storage.DATA_FILE, encoding="utf-8") as f:
        return json.load(f)


def _write(data):
    with open(storage.DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f)


def _draft(first, last="", kind="holiday", note="", **kw):
    return {"from": first, "to": last, "kind": kind, "note": note, **kw}


def _row(first, last=None, kind="holiday", **kw):
    return {"id": first, "from": first, "to": last or first, "kind": kind, "note": "", **kw}


def _refuse(*_a, **_kw):
    raise OSError("locked")


# --- storage ----------------------------------------------------------------

def test_round_trip_keeps_order(tmp_storage):
    assert storage.get_absences() == []
    late, early = _row("2027-07-05", "2027-07-16", note="Lapland"), _row("2026-12-31", kind="flex")
    storage.save_absence(late)
    storage.save_absence(early)
    assert storage.get_absences() == [early, late] == _raw()["absences"]
    storage.save_absence({**late, "from": "2026-12-01", "to": "2026-12-02"})
    assert [a["id"] for a in storage.get_absences()] == [late["id"], early["id"]]
    assert storage.delete_absence(early["id"]) == early
    assert storage.delete_absence(early["id"]) is None
    assert [a["id"] for a in storage.get_absences()] == [late["id"]]


BAD_ROWS = [
    None, "x", 5, {}, {"id": "gone", "deleted": True},
    {**_row("2026-09-01"), "deleted": True},
    _row("2026-09-02", "2026-09-01"),
    _row("2026-01-01", "2027-01-02"),            # 367 days
    _row("2026-9-1"), _row("2026-02-30"),
    _row("2026-09-03", kind="moon"), _row("2026-09-03", kind=["holiday"]),
    {**_row("2026-09-04"), "id": ""}, {**_row("2026-09-04"), "id": 4},
    {**_row("2026-09-04"), "to": None},
]


def test_damaged_rows_are_skipped_and_kept(tmp_storage):
    good = _row("2026-09-10")
    _write({"absences": [*BAD_ROWS, good]})
    assert storage.get_absences() == [good]
    storage.save_absence(_row("2026-10-01"))
    assert storage.delete_absence(good["id"]) == good
    kept = _raw()["absences"]
    assert len(kept) == len(BAD_ROWS) + 1 and all(b in kept for b in BAD_ROWS)
    assert storage.get_absences() == [_row("2026-10-01")]


def test_a_year_is_the_longest_and_a_bad_note_reads_as_none(tmp_storage):
    _write({"absences": [{**_row("2026-01-01", "2027-01-01"), "note": 7}]})   # 366 days
    assert storage.get_absences() == [_row("2026-01-01", "2027-01-01")]


@pytest.mark.parametrize("value", [None, {}, "x", 3])
def test_a_list_that_is_none_reads_as_empty(tmp_storage, value):
    _write({"absences": value})
    assert storage.get_absences() == []
    storage.save_absence(_row("2026-10-01"))
    assert storage.get_absences() == [_row("2026-10-01")]


def _twins():
    # a hand-edited file: three rows with one id, and a row already called a#2
    first, second = _row("2026-07-06", id="a"), _row("2026-08-03", id="a", later=1)
    third, other = _row("2026-10-01", id="a"), _row("2026-11-02", id="a#2")
    _write({"entries": [], "absences": [first, 7, second, third, other]})
    return first, second, third, other


def test_rows_that_share_an_id_each_get_their_own(tmp_storage):
    _twins()
    ids = [a["id"] for a in storage.get_absences()]
    assert ids == ["a", "a#3", "a#4", "a#2"]
    assert [a["id"] for a in storage.get_absences()] == ids      # the same at every read
    # one is not hidden behind the other
    assert storage.absence_overlapping("2026-08-03", "2026-08-03", besides="a")["id"] == "a#3"


def test_editing_one_of_two_with_the_same_id_keeps_the_other(tmp_storage):
    _twins()
    storage.save_absence({**_row("2026-07-07"), "id": "a"})
    assert [(a["id"], a["from"]) for a in storage.get_absences()] == [
        ("a", "2026-07-07"), ("a#3", "2026-08-03"), ("a#4", "2026-10-01"), ("a#2", "2026-11-02")]
    storage.save_absence({**_row("2026-08-04"), "id": "a#3"})
    rows = [a for a in _raw()["absences"] if a != 7]
    assert [a["from"] for a in rows] == ["2026-07-07", "2026-08-04", "2026-10-01", "2026-11-02"]
    assert rows[1]["later"] == 1 and 7 in _raw()["absences"]


def test_deleting_one_of_two_with_the_same_id_keeps_the_other(tmp_storage):
    first, second, *_ = _twins()
    gone = storage.delete_absence("a#3")
    assert gone == {**second, "id": "a#3"}
    assert [a["id"] for a in storage.get_absences()] == ["a", "a#4", "a#2"]
    storage.save_absence(gone)
    assert [a["id"] for a in storage.get_absences()] == ["a", "a#3", "a#4", "a#2"]
    assert storage.delete_absence("a") == first
    assert [a["id"] for a in storage.get_absences()] == ["a#3", "a#4", "a#2"]


def test_overlapping_is_inclusive_and_can_leave_one_out(tmp_storage):
    row = _row("2026-10-05", "2026-10-07")
    storage.save_absence(row)
    for first, last in (("2026-10-07", "2026-10-09"), ("2026-10-01", "2026-10-05"),
                        ("2026-10-06", "2026-10-06"), ("2026-10-01", "2026-10-31")):
        assert storage.absence_overlapping(first, last) == row
    assert storage.absence_overlapping("2026-10-08", "2026-10-09") is None
    assert storage.absence_overlapping("2026-10-05", "2026-10-07", besides=row["id"]) is None


# --- the balance rule in storage and Settings -------------------------------

BALANCE = {"enabled": True, "from": "2026-08-01", "day_minutes": 480, "days": [0, 2, 6],
           "opening_minutes": -210}


def _save_settings(ctrl, **kw):
    return ctrl.save_settings({"default_start_time": "09:30", "pay_rate": "20", **kw})


def test_balance_rule_round_trip(ctrl):
    default = {"enabled": False, "from": "2026-09-01", "day_minutes": 450,
               "days": [0, 1, 2, 3, 4], "opening_minutes": 0}
    assert ctrl.get_settings()["settings"]["balance"] == default
    assert _save_settings(ctrl, balance=BALANCE)["settings"]["balance"] == BALANCE
    assert _raw()["balance"] == BALANCE
    # left out = unchanged
    assert _save_settings(ctrl)["settings"]["balance"] == BALANCE


def test_the_balance_default_cannot_be_changed_by_a_caller(tmp_storage):
    storage.get_balance_rule()["days"].append(6)
    assert storage.get_balance_rule()["days"] == [0, 1, 2, 3, 4]


@pytest.mark.parametrize("change,says", [
    ({"from": "1.1.2027"}, "date"), ({"from": None}, "date"),
    ({"from": "0001-01-01"}, "1.1.2000"), ({"from": "1999-12-31"}, "1.1.2000"),
    ({"day_minutes": 0}, "Hours"), ({"day_minutes": 1441}, "Hours"),
    ({"day_minutes": 7.5}, "Hours"), ({"day_minutes": True}, "Hours"),
    ({"days": []}, "workday"), ({"days": [1, 0]}, "workday"), ({"days": [0, 0]}, "workday"),
    ({"days": [7]}, "workday"), ({"days": [True]}, "workday"), ({"days": None}, "workday"),
    ({"opening_minutes": 60001}, "1000"), ({"opening_minutes": -60001}, "1000"),
    ({"opening_minutes": "0"}, "1000"),
    ({"enabled": 1}, "read"), ({"extra": 1}, "read"),
])
def test_bad_balance_writes_nothing_and_reads_as_the_default(ctrl, change, says):
    bad = {**BALANCE, **change}
    r = _save_settings(ctrl, balance=bad)
    assert (r["status"], r["field"]) == ("invalid", "balance") and says in r["message"]
    with pytest.raises(ValueError):
        storage.save_settings({"balance": bad})
    assert not (ctrl.get_settings()["settings"]["balance"]["enabled"])
    if "extra" not in change:   # a newer version's key doesn't cost the rest
        _write({"balance": bad})
        assert storage.get_balance_rule(NOW.date())["from"] == "2026-09-01"


def test_the_balance_can_start_in_2000(ctrl):
    assert _save_settings(ctrl, balance={**BALANCE, "from": "2000-01-01"})["status"] == "saved"
    assert storage.get_balance_rule()["from"] == "2000-01-01"


# --- save, delete, undo -----------------------------------------------------

def test_save_adds_and_edits(ctrl):
    r = ctrl.save_absence(_draft("5.7.2027", "16.7.2027", note="  Lapland \n trip "))
    assert r["status"] == "saved"
    row = r["absence"]
    assert row == {"id": row["id"], "from": "2027-07-05", "to": "2027-07-16",
                   "kind": "holiday", "note": "Lapland trip", "workdays": 10}
    assert r["absences"] == [row] == ctrl.list_absences()["absences"]
    assert "workdays" not in _raw()["absences"][0]

    one = ctrl.save_absence(_draft("2.10.", kind="flex"))["absence"]   # this year, one day
    assert (one["from"], one["to"], one["workdays"]) == ("2026-10-02", "2026-10-02", 1)

    # its own days are free; a day is added at each end
    r = ctrl.save_absence(_draft("4.7.2027", "17.7.2027", "sick", id=row["id"]))
    assert r["absence"] == {**row, "from": "2027-07-04", "to": "2027-07-17", "kind": "sick",
                            "note": ""}
    assert [a["id"] for a in r["absences"]] == [one["id"], row["id"]]


def test_a_last_day_without_a_year_is_in_the_first_ones(ctrl):
    a = ctrl.save_absence(_draft("5.7.2027", "16.7."))["absence"]
    assert (a["from"], a["to"]) == ("2027-07-05", "2027-07-16")


@pytest.mark.parametrize("draft,field,says", [
    (_draft(""), "from", "first day"), (_draft("soon"), "from", "first day"),
    (_draft(None), "from", "first day"), (None, "from", "first day"),
    (_draft("22.9.2016"), "from", "10 years"), (_draft("24.9.2029"), "from", "3 years"),
    (_draft("5.7.2027", "4.7.2027"), "to", "last day"),
    (_draft("5.7.2027", "x"), "to", "last day"),
    (_draft("20.9.2029", "24.9.2029"), "to", "3 years"),
    (_draft("1.1.2027", "2.1.2028"), "to", "366 days"),
    (_draft("5.7.2027", kind="moon"), "kind", "kind"),
    (_draft("5.7.2027", kind=[]), "kind", "kind"),
    (_draft("5.7.2027", note="x" * 201), "note", "200"),
])
def test_save_refuses(ctrl, draft, field, says):
    r = ctrl.save_absence(draft)
    assert (r["status"], r["field"]) == ("invalid", field)
    assert says in r["message"]
    assert ctrl.list_absences()["absences"] == []


def test_the_limits_themselves_are_fine(ctrl):
    for first, last in (("23.9.2016", ""), ("23.9.2029", ""), ("1.1.2027", "1.1.2028")):
        assert ctrl.save_absence(_draft(first, last))["status"] == "saved"


def test_two_cannot_share_a_day(ctrl):
    ctrl.save_absence(_draft("5.7.2027", "16.7.2027"))
    r = ctrl.save_absence(_draft("16.7.2027", "20.7.2027", "sick"))
    assert (r["status"], r["field"]) == ("invalid", "from")
    assert r["message"] == "Holiday 5.–16.7.2027 is already on those days."
    other = ctrl.save_absence(_draft("17.7.2027"))["absence"]
    r = ctrl.save_absence(_draft("16.7.2027", "17.7.2027", id=other["id"]))
    assert r["status"] == "invalid"
    assert len(ctrl.list_absences()["absences"]) == 2


@pytest.mark.parametrize("first,last,text", [
    ("17.7.2027", "", "Sick leave 17.7.2027"),
    ("28.6.2027", "9.7.2027", "Sick leave 28.6.–9.7.2027"),
    ("28.12.2026", "6.1.2027", "Sick leave 28.12.2026–6.1.2027"),
])
def test_the_one_in_the_way_is_named(ctrl, first, last, text):
    ctrl.save_absence(_draft(first, last, "sick"))
    assert ctrl.save_absence(_draft(first))["message"] == f"{text} is already on those days."


def test_one_that_is_gone(ctrl):
    assert ctrl.save_absence(_draft("5.7.2027", id="x"))["error"]["code"] == "not_found"
    assert ctrl.delete_absence("x")["error"]["code"] == "not_found"
    assert ctrl.delete_absence(None)["error"]["code"] == "not_found"


def test_unknown_keys_survive_an_edit_and_a_delete_with_undo(ctrl):
    row = {**_row("2026-10-05"), "half": "am"}
    _write({"absences": [row]})
    assert "half" not in ctrl.list_absences()["absences"][0]
    ctrl.save_absence(_draft("6.10.2026", id=row["id"]))
    row = {**row, "from": "2026-10-06", "to": "2026-10-06"}
    assert _raw()["absences"] == [row]
    r = ctrl.delete_absence(row["id"])
    assert (r["status"], r["deleted"], r["absences"]) == ("ok", row, [])
    r = ctrl.restore_absence(r["deleted"])
    assert (r["status"], r["absence"]["id"]) == ("saved", row["id"])
    assert _raw()["absences"] == [row]


def test_undo_when_the_days_are_taken(ctrl):
    a = ctrl.save_absence(_draft("5.7.2027", "16.7.2027"))["absence"]
    deleted = ctrl.delete_absence(a["id"])["deleted"]
    ctrl.save_absence(_draft("10.7.2027", kind="flex"))
    r = ctrl.restore_absence(deleted)
    assert (r["status"], r["field"]) == ("invalid", "from")
    assert r["message"].startswith("Flex day 10.7.2027")
    assert len(ctrl.list_absences()["absences"]) == 1


def test_undo_twice_puts_it_back_once(ctrl):
    a = ctrl.save_absence(_draft("5.7.2027"))["absence"]
    ctrl.delete_absence(a["id"])
    assert ctrl.restore_absence(a)["status"] == "saved"   # an AbsenceRow will do
    assert ctrl.restore_absence(a)["status"] == "invalid"
    assert _raw()["absences"] == [_row("2027-07-05", id=a["id"])]


@pytest.mark.parametrize("bad", [None, {}, {"id": "x"}, _row("2026-9-1"),
                                 {**_row("2026-09-01"), "note": 5},
                                 {**_row("2026-09-01"), "extra": {1, 2}}])
def test_undo_takes_only_time_off(ctrl, bad):
    r = ctrl.restore_absence(bad)
    assert (r["status"], r["field"]) == ("invalid", "absence")
    assert ctrl.list_absences()["absences"] == []


def test_a_locked_file(ctrl, monkeypatch):
    a = ctrl.save_absence(_draft("5.7.2027"))["absence"]
    monkeypatch.setattr(storage, "_save_raw", _refuse)
    for r in (ctrl.save_absence(_draft("1.7.2027")), ctrl.delete_absence(a["id"]),
              ctrl.restore_absence(_row("2027-08-01"))):
        assert r["error"]["code"] == "save_failed" and "locked" in r["error"]["message"]
    assert ctrl.list_absences()["absences"] == [a]


def test_workdays_go_by_the_work_week_in_settings(ctrl):
    ctrl.save_absence(_draft("5.7.2027", "18.7.2027"))   # two weeks, Monday to Sunday
    _save_settings(ctrl, balance={**BALANCE, "enabled": False})
    assert ctrl.list_absences()["absences"][0]["workdays"] == 6


# --- the api: events --------------------------------------------------------

class _Bus:
    def __init__(self):
        self.events = []

    def emit(self, name, payload):
        self.events.append((name, payload))


def test_changes_are_told_and_nothing_else(ctrl):
    bus = _Bus()
    api = Api(ctrl, bus, None, version="2.0.0", frozen=False, dev=True)

    def told():
        events, bus.events = bus.events, []
        return [(n, p.get("reason", p.get("day_off"))) for n, p in events]

    a = api.save_absence(_draft("23.9.2026"))["absence"]
    assert told() == [("data:changed", "absence"), ("timer:changed", "holiday")]
    deleted = api.delete_absence(a["id"])["deleted"]
    assert told() == [("data:changed", "absence"), ("timer:changed", None)]
    api.restore_absence(deleted)
    assert told() == [("data:changed", "absence"), ("timer:changed", "holiday")]
    api.save_absence(_draft("23.9.2026"))
    api.delete_absence("x")
    api.list_absences()
    api.get_balance()
    assert told() == []


# --- where it counts --------------------------------------------------------

def test_month_has_the_ones_that_touch_it(ctrl):
    for first, last in (("28.9.2026", "2.10.2026"), ("31.10.2026", ""), ("1.11.2026", ""),
                        ("1.12.2026", "31.1.2027")):
        ctrl.save_absence(_draft(first, last))

    def month(y, m):
        return [a["from"] for a in ctrl.list_month(y, m)["data"]["absences"]]

    assert month(2026, 8) == []
    assert month(2026, 9) == ["2026-09-28"]
    assert month(2026, 10) == ["2026-09-28", "2026-10-31"]
    assert month(2026, 11) == ["2026-11-01"]
    assert month(2026, 12) == month(2027, 1) == ["2026-12-01"]
    assert ctrl.list_month(2026, 9)["data"]["absences"][0]["workdays"] == 5   # all of it


def test_timer_state_has_todays_time_off(ctrl, monkeypatch):
    assert ctrl.timer_state()["day_off"] is None
    ctrl.save_absence(_draft("24.9.2026"))
    assert ctrl.timer_state()["day_off"] is None
    ctrl.save_absence(_draft("21.9.2026", "23.9.2026", "sick"))
    assert ctrl.timer_state()["day_off"] == "sick"
    monkeypatch.setattr(storage, "get_absences", _refuse)
    assert ctrl.timer_state()["day_off"] is None   # the timer still shows


def test_is_day_off(ctrl):
    ctrl.save_absence(_draft("21.9.2026", "22.9.2026", "flex"))
    assert ctrl.is_day_off(datetime(2026, 9, 22).date())
    assert not ctrl.is_day_off(datetime(2026, 9, 23).date())


def test_streaks_and_pet_know_the_days_off(ctrl):
    # Mon-Wed, Thu-Fri off, Mon-Tue: five workdays in a row
    for d in ("2026-09-14", "2026-09-15", "2026-09-16", "2026-09-21", "2026-09-22"):
        storage.save_entry(storage.WorkEntry(d, d, "Sales", "08:00", "16:00"))

    def streaks():
        items = {i["id"]: i for i in ctrl.get_achievements()["items"]}
        return items["streak_5"]["progress"]["cur"], ctrl.get_records()["streak"]

    assert streaks() == (3, {"current": 2, "best": 3})
    assert ctrl.get_pet_stats()["off"] == []
    ctrl.save_absence(_draft("17.9.2026", "18.9.2026"))
    assert streaks() == (5, {"current": 5, "best": 5})
    assert ctrl.get_pet_stats()["off"] == ["2026-09-17", "2026-09-18"]


def test_balance_over_the_api(ctrl):
    for d in ("2026-09-21", "2026-09-22"):
        storage.save_entry(storage.WorkEntry(d, d, "Sales", "08:00", "16:00"))
    ctrl.save_absence(_draft("1.9.2026", "18.9.2026"))
    r = ctrl.get_balance()
    assert r["status"] == "ok"
    assert r["data"] == {
        "enabled": False, "from": "2026-09-01", "as_of": "2026-09-22", "opening_minutes": 0,
        "balance_minutes": 60, "week": {"worked": 960, "target": 900},
        "month": {"worked": 960, "target": 900},
        "months": [{"key": "2026-09", "label": "September 2026", "worked": 960, "target": 900,
                    "balance": 60}]}


def test_a_restored_backup_brings_time_off_back(ctrl):
    storage.save_entry(storage.WorkEntry("e", "2026-09-21", "Sales", "08:00", "16:00"))
    a = ctrl.save_absence(_draft("5.7.2027"))["absence"]
    name = os.path.basename(storage.manual_backup())
    ctrl.delete_absence(a["id"])
    storage.restore_backup(name)
    assert ctrl.list_absences()["absences"] == [a]
