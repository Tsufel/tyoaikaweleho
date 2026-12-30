"""Unpaid breaks (2.2): the automatic rule, breaks on timer shifts, on typed
and edited entries, in totals, and in exports and imports."""
import csv
import types
from datetime import date, datetime

import pytest
from openpyxl import Workbook, load_workbook

import achievements
import excel_export
import import_excel
import records
import stats
import storage
from timer import WorkTimer
from utils import apply_break_rule, gross_minutes, net_minutes
from webapp.controller import ShiftController

T0 = datetime(2026, 9, 23, 9, 7, 25)
RULE = {"enabled": True, "min_shift_minutes": 360, "deduct_minutes": 30}
OFF = {**RULE, "enabled": False}


class Clock:
    def __init__(self, now: datetime):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture()
def env(tmp_storage, tmp_timer):
    clock = Clock(T0)
    return ShiftController(timer=WorkTimer(), clock=clock), clock


def _rule(**over):
    storage.save_settings({"break_rule": {**RULE, **over}})


def _entry(t_in="09:00", t_out="17:00", day="2026-09-23", id_=None, **kw):
    return storage.WorkEntry(id=id_ or storage.new_entry_id(), date=day, job_shift="Sales",
                             time_in=t_in, time_out=t_out, **kw)


def _add(*a, **kw):
    e = _entry(*a, **kw)
    storage.save_entry(e)
    return e


def _stored(id_):
    [e] = [e for e in storage.load_all_entries() if e.id == id_]
    return e


def _brk(e):
    e = e if isinstance(e, dict) else vars(e)
    return e["break_minutes"], e["break_auto"]


def _stop(ctrl, clock, hour, minute=7, start=T0):
    clock.now = start
    assert ctrl.timer_start("now", job_shift="Sales")["status"] == "ok"
    clock.now = start.replace(hour=hour, minute=minute)
    r = ctrl.timer_stop("button")
    assert r["status"] == "saved"
    return r


def _draft(id_=None, t_in="09:00", t_out="17:00", **over):
    d = {"date": "2026-09-23", "job_shift": "Sales", "time_in": t_in, "time_out": t_out, **over}
    if id_:
        d["id"] = id_
    return d


# ── the rule ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("t_out, brk", [("15:00", 30), ("14:59", 0), ("17:00", 30)])
def test_rule_threshold(t_out, brk):
    e = _entry(t_out=t_out)
    assert apply_break_rule(e, RULE) is bool(brk)
    # a short shift is stamped too, so lengthening it later adds the break
    assert _brk(e) == (brk, True)


def test_rule_on_an_open_shift_clears_it():
    e = _entry(t_out="", break_minutes=30, break_auto=True)
    assert apply_break_rule(e, RULE) is False and _brk(e) == (0, False)


def test_rule_off_keeps_a_break_that_fits():
    e = _entry(break_minutes=30, break_auto=True)
    assert apply_break_rule(e, OFF) is True and _brk(e) == (30, True)
    e = _entry("09:00", "09:30", break_minutes=30, break_auto=True)
    assert apply_break_rule(e, OFF) is False and _brk(e) == (0, True)


def test_net_minutes():
    e = _entry("22:00", "06:00", break_minutes=45)
    assert gross_minutes(e) == 480 and net_minutes(e) == 435
    assert net_minutes(_entry("09:00", "09:20", break_minutes=30)) == 0
    assert net_minutes(_entry(t_out="", break_minutes=30)) == 0
    # the add-on's rows and old test doubles have no break at all
    assert net_minutes(types.SimpleNamespace(time_in="09:00", time_out="10:00")) == 60


# ── storage ──────────────────────────────────────────────────────────────────

def test_break_is_stored_only_when_set(tmp_storage):
    _add(id_="a")
    _add(id_="b", break_minutes=30)
    _add(id_="c", break_auto=True)
    rows = {r["id"]: r for r in storage._load_raw()["entries"]}
    assert set(rows["a"]) == set(storage.ENTRY_FIELDS)
    assert rows["b"]["break_minutes"] == 30 and "break_auto" not in rows["b"]
    assert rows["c"]["break_auto"] is True and "break_minutes" not in rows["c"]
    assert [_brk(_stored(i)) for i in "abc"] == [(0, False), (30, False), (0, True)]


@pytest.mark.parametrize("bad", [True, 30.0, "30", -5, 1440, None, {"start": "12:00"}])
def test_a_break_of_another_shape_stays_untouched(tmp_storage, bad):
    data = storage._load_raw()
    data["entries"].append({**_entry(id_="x").to_dict(), "break_minutes": bad, "break_auto": 1})
    storage._save_raw(data)
    e = _stored("x")
    assert _brk(e) == (0, False)
    storage.save_entry(e)
    [row] = storage._load_raw()["entries"]
    assert row["break_minutes"] == bad and type(row["break_minutes"]) is type(bad)
    assert row["break_auto"] == 1


def test_a_new_break_replaces_one_of_another_shape(tmp_storage):
    e = storage.WorkEntry.from_dict({**_entry().to_dict(), "break_minutes": "30"})
    e.break_minutes = 20
    assert e.to_dict()["break_minutes"] == 20


def test_break_rule_round_trip(tmp_storage):
    assert storage.get_break_rule() == storage.BREAK_RULE_DEFAULT
    assert storage.get_break_rule()["enabled"] is False
    _rule(min_shift_minutes=300, deduct_minutes=45)
    assert storage.get_break_rule() == {"enabled": True, "min_shift_minutes": 300,
                                        "deduct_minutes": 45}


@pytest.mark.parametrize("rule", [
    None, 30, {}, {"enabled": True}, {**RULE, "x": 1}, {**RULE, "enabled": 1},
    {**RULE, "deduct_minutes": True}, {**RULE, "deduct_minutes": 30.0},
    {**RULE, "deduct_minutes": 0}, {**RULE, "deduct_minutes": 241},
    {**RULE, "min_shift_minutes": 360.0}, {**RULE, "min_shift_minutes": 30},
    {**RULE, "min_shift_minutes": 1440},
])
def test_a_bad_break_rule_writes_nothing(env, rule):
    ctrl, _ = env
    _rule()
    before = storage._load_raw()
    with pytest.raises(ValueError):
        storage.save_settings({"default_job_shift": "Support", "break_rule": rule})
    r = ctrl.save_settings({"default_start_time": "8", "pay_rate": "33",
                            "default_job_shift": "Support", "export_format": "Simple",
                            "appearance": "Dark", "break_rule": rule})
    assert r["status"] == "invalid" and r["field"] == "break_rule"
    assert storage._load_raw() == before
    # hand-edited into the file, it reads as off
    storage._save_raw({**before, "break_rule": rule})
    readable = rule == {**RULE, "x": 1}      # a later version's key is no damage
    assert storage.get_break_rule() == (RULE if readable else storage.BREAK_RULE_DEFAULT)


def test_settings_carry_the_rule(env):
    ctrl, _ = env
    assert ctrl.get_settings()["settings"]["break_rule"] == storage.BREAK_RULE_DEFAULT
    draft = {"default_start_time": "8", "pay_rate": "20", "default_job_shift": "Sales",
             "export_format": "Simple", "appearance": "Dark"}
    assert ctrl.save_settings({**draft, "break_rule": RULE})["settings"]["break_rule"] == RULE
    # left out: unchanged
    assert ctrl.save_settings(draft)["settings"]["break_rule"] == RULE


# ── timer shifts ─────────────────────────────────────────────────────────────

def test_stop_with_the_rule_off(env):
    ctrl, clock = env
    r = _stop(ctrl, clock, 17)
    assert _brk(r["entry"]) == (0, False) and r["entry"]["minutes"] == 480


def test_stop_takes_the_break(env):
    ctrl, clock = env
    _rule()
    r = _stop(ctrl, clock, 17)
    assert _brk(r["entry"]) == (30, True)
    assert r["entry"]["minutes"] == 450 and r["entry"]["gross_minutes"] == 480
    assert _brk(_stored(r["entry"]["id"])) == (30, True)


@pytest.mark.parametrize("hour, minute, brk", [(15, 6, 0), (15, 7, 30)])
def test_stop_at_the_threshold(env, hour, minute, brk):
    ctrl, clock = env
    _rule()
    assert _brk(_stop(ctrl, clock, hour, minute)["entry"]) == (brk, True)


def test_break_goes_by_the_rounded_times(env):
    ctrl, clock = env
    _rule()
    storage.save_settings({"rounding": {"enabled": True, "mode": "up", "step": 30}})
    # 5 h 40 min on the clock rounds to 6 h, which is long enough
    r = _stop(ctrl, clock, 14, 47)
    assert (r["entry"]["time_in"], r["entry"]["time_out"]) == ("09:00", "15:00")
    assert _brk(r["entry"]) == (30, True)
    # the exact shift isn't, so Keep exact takes the break off again
    assert not r["rounded"]["before"].get("break_minutes")
    k = ctrl.revert_entry(r["rounded"]["before"], r["rounded"]["token"])
    assert k["status"] == "saved" and k["entry"]["minutes"] == 340
    assert _brk(_stored(k["entry"]["id"])) == (0, True)


def test_keep_exact_can_add_the_break(env):
    ctrl, clock = env
    _rule()
    storage.save_settings({"rounding": {"enabled": True, "mode": "down", "step": 60}})
    _rule(min_shift_minutes=365)
    r = _stop(ctrl, clock, 15, 40)          # 6 h 33 min -> 6 h
    assert _brk(r["entry"]) == (0, True)
    k = ctrl.revert_entry(r["rounded"]["before"], r["rounded"]["token"])
    assert _brk(k["entry"]) == (30, True) and k["entry"]["minutes"] == 363


def test_stop_at_and_recovery_take_the_break(env):
    ctrl, clock = env
    _rule()
    clock.now = T0
    ctrl.timer_start("now", job_shift="Sales")
    clock.now = T0.replace(hour=18)
    assert _brk(ctrl.timer_stop_at("17:07")["entry"]) == (30, True)
    WorkTimer().start("Support", start_time=datetime(2026, 9, 24, 7, 0))
    clock.now = datetime(2026, 9, 24, 14, 0)
    r = ctrl.recovery_resolve("save", end="13:30")
    assert r["status"] == "saved" and _brk(r["entry"]) == (30, True)


@pytest.mark.parametrize("exc", [OSError("locked"), KeyError("enabled")])
def test_a_failing_rule_never_loses_the_shift(env, monkeypatch, exc):
    ctrl, clock = env
    _rule()

    def broken():
        raise exc
    monkeypatch.setattr(storage, "get_break_rule", broken)
    r = _stop(ctrl, clock, 17)
    assert _brk(r["entry"]) == (0, False) and r["entry"]["minutes"] == 480
    assert "automatic break failed" in open(storage.ERROR_LOG, encoding="utf-8").read()


# ── typed and edited entries ─────────────────────────────────────────────────

def test_new_entry_goes_by_the_rule(env):
    ctrl, _ = env
    assert _brk(ctrl.save_entry(_draft())["entry"]) == (0, False)
    _rule()
    assert _brk(ctrl.save_entry(_draft(date="2026-09-24"))["entry"]) == (30, True)
    assert _brk(ctrl.save_entry(_draft(date="2026-09-25", break_auto=True,
                                       break_minutes=99))["entry"]) == (30, True)
    # a typed break wins, 0 included
    r = ctrl.save_entry(_draft(date="2026-09-26", break_minutes=0))
    assert _brk(r["entry"]) == (0, False)
    r = ctrl.save_entry(_draft(date="2026-09-27", break_minutes=45, break_auto=False))
    assert _brk(r["entry"]) == (45, False) and r["entry"]["minutes"] == 435


@pytest.mark.parametrize("brk, over", [
    (True, {}), (30.0, {}), ("30", {}), (-1, {}), (480, {}), (481, {}), (30, {"t_out": ""}),
])
def test_a_bad_typed_break(env, brk, over):
    ctrl, _ = env
    r = ctrl.save_entry(_draft(break_minutes=brk, **over))
    assert r["status"] == "invalid" and r["field"] == "break_minutes"
    assert storage.load_all_entries() == []


def test_no_break_needs_no_end(env):
    ctrl, _ = env
    r = ctrl.save_entry(_draft(t_out="", break_minutes=0))
    assert r["status"] == "saved" and r["entry"]["minutes"] is None
    assert r["entry"]["gross_minutes"] is None


def test_edit_without_a_break_keeps_it(env):
    ctrl, _ = env
    _add(id_="m", break_minutes=20)
    _rule()
    r = ctrl.save_entry(_draft("m", t_out="18:00"))
    assert _brk(r["entry"]) == (20, False)
    r = ctrl.save_entry(_draft("m", t_out="18:00", break_minutes=None))
    assert _brk(r["entry"]) == (20, False)


def test_a_note_never_changes_the_break(env):
    ctrl, _ = env
    _add(id_="old")                                   # from before the rule
    _add(id_="auto", day="2026-09-24", break_minutes=30, break_auto=True)
    _rule(deduct_minutes=60)
    assert _brk(ctrl.save_entry(_draft("old", note="x"))["entry"]) == (0, False)
    r = ctrl.save_entry(_draft("auto", date="2026-09-24", note="x"))
    assert _brk(r["entry"]) == (30, True)
    # the times changed: worked out again
    r = ctrl.save_entry(_draft("auto", date="2026-09-24", t_out="18:00"))
    assert _brk(r["entry"]) == (60, True)


def test_back_to_the_automatic_break(env):
    ctrl, _ = env
    _add(id_="m", break_minutes=20)
    _rule()
    assert _brk(ctrl.save_entry(_draft("m", break_auto=True))["entry"]) == (30, True)
    # the rule changed since: the button brings an automatic break up to date
    _rule(deduct_minutes=45)
    r = ctrl.save_entry(_draft("m", break_auto=True))["entry"]
    assert _brk(r) == (45, True) and r["minutes"] == 435


def test_a_lower_limit_reaches_a_short_shift_when_asked(env):
    ctrl, _ = env
    _add(id_="s", t_out="13:00", break_auto=True)      # too short for a break then
    _rule(min_shift_minutes=240)
    assert _brk(ctrl.save_entry(_draft("s", t_out="13:00"))["entry"]) == (0, True)
    assert _brk(ctrl.save_entry(_draft("s", t_out="13:00", break_auto=True))["entry"]) == (30, True)


def test_an_old_entry_without_a_break_stays_without(env):
    # times edited, but it was saved before the rule was turned on
    ctrl, _ = env
    _add(id_="old")
    _rule()
    assert _brk(ctrl.save_entry(_draft("old", t_out="18:00"))["entry"]) == (0, False)
    assert _brk(ctrl.update_entry_field("old", "time_out", "19:00")["entry"]) == (0, False)


def test_closing_an_open_entry_takes_the_break(env):
    ctrl, _ = env
    _rule()
    _add(id_="a", t_out="")
    _add(id_="b", t_out="", day="2026-09-24")
    assert _brk(ctrl.save_entry(_draft("a"))["entry"]) == (30, True)
    assert _brk(ctrl.update_entry_field("b", "time_out", "17:00")["entry"]) == (30, True)


def test_inline_edit_follows_the_rule(env):
    ctrl, _ = env
    _rule()
    _add(id_="a", break_minutes=30, break_auto=True)
    r = ctrl.update_entry_field("a", "time_out", "13:00")
    assert _brk(r["entry"]) == (0, True) and r["entry"]["minutes"] == 240
    r = ctrl.update_entry_field("a", "time_out", "17:00")
    assert _brk(r["entry"]) == (30, True)
    # the undo puts the break back with the times
    u = ctrl.revert_entry(r["before"], r["token"])
    assert u["status"] == "saved" and _brk(u["entry"]) == (0, True)
    # the rule off since: an automatic break stays as it was
    _add(id_="a", break_minutes=30, break_auto=True)
    _rule(enabled=False)
    assert _brk(ctrl.update_entry_field("a", "time_out", "18:00")["entry"]) == (30, True)


def test_a_typed_break_that_no_longer_fits(env):
    ctrl, _ = env
    _add(id_="m", break_minutes=60)
    before = _stored("m")
    for r in (ctrl.update_entry_field("m", "time_out", "10:00"),
              ctrl.save_entry(_draft("m", t_out="10:00"))):
        assert r["status"] == "invalid" and r["field"] == "break_minutes"
        assert "60 min" in r["message"]
    assert _stored("m") == before
    assert ctrl.update_entry_field("m", "time_out", "10:01")["entry"]["minutes"] == 1


def test_clearing_the_end_clears_the_break(env):
    ctrl, _ = env
    _add(id_="m", break_minutes=60)
    r = ctrl.save_entry(_draft("m", t_out=""))
    assert r["status"] == "saved" and _brk(r["entry"]) == (0, False)


def test_a_changed_break_makes_an_undo_stale(env):
    ctrl, _ = env
    _add(id_="m")
    r = ctrl.save_entry(_draft("m", note="x"))
    assert ctrl.save_entry(_draft("m", note="x", break_minutes=15))["status"] == "saved"
    u = ctrl.revert_entry(r["before"], r["token"])
    assert u["error"]["code"] == "stale"


def test_undo_of_a_delete_brings_the_break_back(env):
    ctrl, _ = env
    _add(id_="m", break_minutes=30, break_auto=True)
    ask = ctrl.delete_entry("m")
    gone = ctrl.delete_entry("m", [{"kind": "delete_entry", "choice": "delete",
                                    "token": ask["confirm"]["token"]}])
    assert _brk(ctrl.restore_entry(gone["deleted"])["entry"]) == (30, True)
    assert _brk(_stored("m")) == (30, True)


def test_long_shift_confirm_goes_by_the_clock(env):
    ctrl, _ = env
    _rule()
    r = ctrl.save_entry(_draft(t_in="06:00", t_out="20:10"))   # 14 h 10 min, 13 h 40 min net
    assert r["status"] == "needs_confirm" and r["confirm"]["kind"] == "long_entry"


# ── totals ───────────────────────────────────────────────────────────────────

def test_list_month_is_net(env):
    ctrl, _ = env
    storage.set_pay_rate(20.0)
    _add(break_minutes=30)
    d = ctrl.list_month(2026, 9)["data"]
    assert d["total_minutes"] == 450 and d["earnings"] == 150.0
    assert d["weeks"][0]["minutes"] == 450 and d["weeks"][0]["earnings"] == 150.0


def test_stats_are_net():
    # 9 h with an hour's break is shorter than 8.5 h without one
    a, b = _entry("08:00", "17:00", break_minutes=60), _entry("08:00", "16:30", "2026-09-24")
    d = stats.summarize([a, b], date(2026, 9, 1), date(2026, 9, 30), "month", 20.0)
    assert d["totals"]["minutes"] == 990 and d["totals"]["earnings"] == 330.0
    assert d["longest"]["minutes"] == 510 and d["longest"]["entry"]["date"] == "2026-09-24"


def test_a_shift_that_is_all_break_still_counts():
    # an older version can leave a shift shorter than its break
    e = _entry("09:00", "09:20", break_minutes=30)
    d = stats.summarize([e], date(2026, 9, 1), date(2026, 9, 30), "month", 20.0)
    assert d["totals"] == {"minutes": 0, "earnings": 0.0, "shifts": 1, "worked_days": 0}
    assert d["avg_per_worked_day"] == {"minutes": 0, "earnings": 0.0}


def test_records_net_hours_and_clock_finish():
    a = _entry("12:00", "22:00", break_minutes=120)
    b = _entry("12:00", "21:00", "2026-09-24")
    r = records.records([a, b], today=date(2026, 9, 30))
    assert r["longest_shift"]["minutes"] == 540
    assert r["latest_finish"]["entry"]["date"] == "2026-09-23"
    assert r["latest_finish"]["time"] == "22:00"


def test_achievements_net_hours_and_clock_badges():
    # 12 h on the clock with an hour off
    entries = [_entry("08:00", "20:00", f"2026-09-{d:02d}", break_minutes=60)
               for d in range(1, 11)]
    got = {a["id"]: a for a in achievements.evaluate(entries, 8.0, 100.0, date(2026, 9, 30))}
    plain = {a["id"]: a for a in achievements.evaluate(
        [_entry("08:00", "20:00", e.date) for e in entries], 8.0, 100.0, date(2026, 9, 30))}
    assert got["marathon_12h"]["met_on"] == plain["marathon_12h"]["met_on"] == "2026-09-01"
    assert got["earned_10k"]["met_on"] == "2026-09-10"      # 1 100 a day
    assert plain["earned_10k"]["met_on"] == "2026-09-09"    # 1 200 a day
    assert achievements.pet_stats(entries, date(2026, 9, 30))["lifetime_minutes"] == 6600


# ── exports ──────────────────────────────────────────────────────────────────

def _export(tmp_path, entries, fmt="Simple", **kw):
    out = str(tmp_path / f"{fmt}.xlsx")
    excel_export.export_month(entries, 2026, 9, out, fmt=fmt, **kw)
    return out, load_workbook(out).active


def _mins(v):
    return round(v.total_seconds() / 60) if hasattr(v, "total_seconds") else \
        v.hour * 60 + v.minute if hasattr(v, "hour") else round(v * 1440)


def test_simple_export_without_breaks_or_notes_is_unchanged(tmp_path):
    _, ws = _export(tmp_path, [_entry()])
    assert ws["F1"].value is None and ws["I1"].value is None
    assert ws.auto_filter.ref == "A1:E2"


def test_simple_export_with_a_break_and_note(tmp_path):
    _, ws = _export(tmp_path, [_entry(break_minutes=30, note="=1+1"), _entry(day="2026-09-24")],
                    include_pay=True, pay_rate=20.0)
    assert ws["F1"].value == "Break" and _mins(ws["F2"].value) == 30 and ws["F3"].value is None
    assert ws.auto_filter.ref == "A1:F3"
    assert ws["I1"].value == "Note"
    assert ws["I2"].value == "=1+1" and ws["I2"].data_type == "s"
    earned = [ws[f"H{c.row}"].value for c in ws["G"] if c.value == "Earned"]
    assert earned == [310.0]


def test_full_export_has_a_break_column_only_with_breaks(tmp_path):
    _, ws = _export(tmp_path, [_entry()], "Full")
    assert ws["G11"].value is None
    _, ws = _export(tmp_path, [_entry(break_minutes=30)], "Full", pay_rate=20.0)
    assert ws["G11"].value == "BREAK"
    assert [_mins(c.value) for c in ws["G"][11:] if c.value is not None][0] == 30
    [row] = [c.row for c in ws["D"] if c.value == "SUB-TOTAL"]
    assert ws[f"E{row}"].value == 150.0


def test_csv_break_and_note_columns(tmp_path):
    out = str(tmp_path / "x.csv")
    excel_export.export_csv([_entry(break_minutes=30, note="=cmd|' /C calc'!A0"),
                             _entry(day="2026-09-24", note="a;b")], out)
    rows = open(out, encoding="utf-8-sig").read().splitlines()
    assert rows[0] == "Date;Shift;Start;End;Hours;Break (min);Note;Minutes"
    assert rows[1] == "23.9.2026;Sales;09:00;17:00;7,50;30;'=cmd|' /C calc'!A0;450"
    assert rows[2] == '24.9.2026;Sales;09:00;17:00;8,00;;"a;b";480'
    excel_export.export_csv([_entry()], out)
    assert open(out, encoding="utf-8-sig").read().splitlines()[0] == "Date;Shift;Start;End;Hours;Minutes"


def test_an_open_shift_exports_no_break(tmp_path):
    _, ws = _export(tmp_path, [_entry(t_out="", break_minutes=30)])
    assert ws["F1"].value is None


# ── imports ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("fmt", ["Simple", "Full"])
def test_breaks_survive_export_and_import(tmp_storage, fmt):
    shifts = [_entry(break_minutes=45), _entry(day="2026-09-24"),
              _entry("22:00", "06:00", "2026-09-25", break_minutes=5),
              _entry("08:00", "14:00", "2026-09-26", break_minutes=90)]
    out, _ = _export(tmp_storage, shifts, fmt)
    _rule()      # the sheet's own breaks win, blank ones too
    assert import_excel.import_from_file(out) == (4, 0)
    assert [_brk(e) for e in storage.load_all_entries()] == [
        (45, False), (0, False), (5, False), (90, False)]


def test_a_sheet_without_breaks_goes_by_the_rule(tmp_storage):
    wb = Workbook()
    ws = wb.active
    ws.append(["Pvm", "Alku", "Loppu", "Tunnit"])
    ws.append([date(2026, 9, 23), "09:00", "17:00", 8])
    ws.append([date(2026, 9, 24), "09:00", "12:00", 3])
    out = str(tmp_storage / "own.xlsx")
    wb.save(out)
    _rule()
    assert import_excel.import_from_file(out) == (2, 0)
    assert [_brk(e) for e in storage.load_all_entries()] == [(30, True), (0, True)]


@pytest.mark.parametrize("fmt", ["Simple", "Full"])
def test_our_own_sheet_without_breaks_had_none(tmp_storage, fmt):
    out, _ = _export(tmp_storage, [_entry(), _entry("09:00", "12:00", "2026-09-24")], fmt)
    _rule()
    assert import_excel.import_from_file(out) == (2, 0)
    assert [_brk(e) for e in storage.load_all_entries()] == [(0, False), (0, False)]


@pytest.mark.parametrize("cell, minutes", [
    (30, 30), ("0:30", 30), ("30", 30), ("30 min", 30), (300, 300),
    # decimal hours
    (0.25, 15), (0.5, 30), (0.75, 45), (1, 60), (1.5, 90), ("1,0", 60), (5, 5), ("1 min", 1), ("0,5", 30), ("0.25", 15), ("0,5 h", 30), ("1h", 60),
    # a time cell that lost its format
    (0.5 / 24, 30), (0.75 / 24, 45), (1 / 24, 60),
    # as people write it
    ("1h 30min", 90), ("1 h 30 min", 90), ("1H30", 90), ("1 t 30 min", 90), ("0:30:00", 30),
    ("1:30", 90), ("30min", 30), (" 45 m ", 45),
    (None, 0), ("", 0), ("-", 0), ("lounas", 0), (0, 0), (-30, 0), (30.5, 0), ("0,5 min", 0), (True, 0),
    (999, 0),      # longer than the shift: left out
])
def test_typed_break_cells(tmp_storage, cell, minutes):
    wb = Workbook()
    ws = wb.active
    ws.append(["Pvm", "Alku", "Loppu", "Tauko"])
    ws.append([date(2026, 9, 1), "09:00", "17:00", cell])
    out = str(tmp_storage / "own.xlsx")
    wb.save(out)
    report = {}
    assert import_excel.import_from_file(out, report)[0] == 1
    assert [e.break_minutes for e in storage.load_all_entries()] == [minutes]
    # a cell that says something but gave no break is reported by its row
    assert report["bad_breaks"] == (
        [] if minutes or cell in (None, "", "-") or cell is not True and cell == 0 else ["2"])


def test_import_names_the_rows_whose_break_it_could_not_use(env, tmp_storage):
    ctrl, _ = env
    wb = Workbook()
    ws = wb.active
    ws.append(["Pvm", "Alku", "Loppu", "Tauko"])
    for day, brk in enumerate(["lounas", "30 min", "9 h"], 1):
        ws.append([date(2026, 9, day), "09:00", "17:00", brk])
    wb.save(tmp_storage / "own.xlsx")
    r = ctrl.import_excel([str(tmp_storage / "own.xlsx")])
    note = ("own.xlsx: could not use the break on rows 2, 4. "
            "Those shifts were imported with no break.")
    assert r["imported"] == 3 and r["notes"] == [note] and r["errors"] == []
    assert note in r["message"]
    # the same rows again are duplicates: nothing imported, nothing to report
    assert ctrl.import_excel([str(tmp_storage / "own.xlsx")])["notes"] == []
    # with several sheets the row says which
    ws2 = wb.create_sheet("Loka")
    ws2.append(["Pvm", "Alku", "Loppu", "Tauko"])
    ws2.append([date(2026, 10, 1), "09:00", "17:00", "?"])
    wb.save(tmp_storage / "two.xlsx")
    r = ctrl.import_excel([str(tmp_storage / "two.xlsx")])
    assert r["notes"] == ["two.xlsx: could not use the break on row 2 on Loka. "
                          "That shift was imported with no break."]


def test_the_csv_export_opened_in_excel_keeps_its_breaks(tmp_storage):
    path = str(tmp_storage / "h.csv")
    excel_export.export_csv([_entry(break_minutes=45), _entry(day="2026-09-24"),
                             _entry(day="2026-09-25", break_minutes=1)], path)
    wb = Workbook()
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.reader(f, delimiter=";"):
            wb.active.append([int(c) if c.isdigit() else c or None for c in row])
    out = str(tmp_storage / "h.xlsx")
    wb.save(out)
    _rule()
    assert import_excel.import_from_file(out) == (3, 0)
    assert [_brk(e) for e in storage.load_all_entries()] == [(45, False), (0, False), (1, False)]


# ── image import ─────────────────────────────────────────────────────────────

class _Addon:
    """The OCR add-on saves its rows itself, without any break."""

    @staticmethod
    def save_confirmed_entries(rows):
        for r in rows:
            storage.save_entry(_entry(r["time_in"], r["time_out"], r["date"]))
        return len(rows), 0


def test_image_import_takes_the_break(env, monkeypatch):
    ctrl, _ = env
    _add(id_="old", day="2026-09-01")
    _rule()
    rows = [{"date": "2026-09-23", "time_in": "09:00", "time_out": "17:00"},
            {"date": "2026-09-24", "time_in": "09:00", "time_out": "12:00"}]
    assert ctrl.ocr_save(rows, module=_Addon)["ok"]
    assert [_brk(e) for e in storage.load_all_entries()] == [(0, False), (30, True), (0, True)]

    # its undo knows the shifts as they are with their breaks
    rows = [{"date": "2026-10-01", "time_in": "09:00", "time_out": "17:00"},
            {"date": "2026-09-30", "time_in": "09:00", "time_out": "17:00"}]
    r = ctrl.ocr_save(rows, module=_Addon)
    assert r["months"] == ["2026-09", "2026-10"]
    u = ctrl.undo_import(r["undo"])
    assert (u["removed"], u["kept"]) == (2, 0)
    assert [_brk(e) for e in storage.load_all_entries()] == [(0, False), (30, True), (0, True)]

    # the breaks go in with one save, so .bak is the file from just before
    saves, save_raw = [], storage._save_raw
    monkeypatch.setattr(storage, "_save_raw", lambda data: (saves.append(1), save_raw(data)))
    ctrl.ocr_save([{"date": "2026-09-25", "time_in": "09:00", "time_out": "17:00"},
                   {"date": "2026-09-26", "time_in": "09:00", "time_out": "17:00"}],
                  module=_Addon)
    assert len(saves) == 2 + 1      # the add-on's own, then ours

    def broken():
        raise OSError("locked")
    monkeypatch.setattr(storage, "get_break_rule", broken)
    r = ctrl.ocr_save([{"date": "2026-09-27", "time_in": "09:00", "time_out": "17:00"}],
                      module=_Addon)
    assert r["ok"] and len(storage.load_all_entries()) == 6
    assert "after an image import" in open(storage.ERROR_LOG, encoding="utf-8").read()
