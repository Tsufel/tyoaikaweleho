"""Pay-rate history (2.2): utils.PayRates and Pay, pay_rates in data.json, and
every total that pays each shift at its own date's rate."""
import json
from datetime import date, datetime

import pytest
from openpyxl import load_workbook

import achievements
import excel_export
import stats
import storage
from timer import WorkTimer
from utils import PAY_RATES_START, Pay, PayRates, as_rates, is_rate, round_money
from webapp.controller import ShiftController

TODAY = date.today().isoformat()
RAISE = [{"from": "2000-01-01", "rate": 20.0}, {"from": "2026-05-15", "rate": 22.0}]


class Clock:
    def __init__(self, now: datetime):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture()
def env(tmp_storage, tmp_timer):
    clock = Clock(datetime(2026, 9, 23, 10, 0))
    return ShiftController(timer=WorkTimer(), clock=clock), clock


def _entry(day, t_in="09:00", t_out="17:00", job="Sales", **kw):
    return storage.WorkEntry(id=storage.new_entry_id(), date=day, job_shift=job,
                             time_in=t_in, time_out=t_out, **kw)


def _add(day, *a, **kw):
    e = _entry(day, *a, **kw)
    storage.save_entry(e)
    return e


def _raw(**values):
    data = storage._load_raw()
    data.update(values)
    storage._save_raw(data)


def _draft(**over):
    d = {"default_start_time": "8", "pay_rate": "20", "default_job_shift": "Sales",
         "export_format": "Simple", "export_include_pay": True, "appearance": "Dark"}
    d.update(over)
    return d


# ── utils ────────────────────────────────────────────────────────────────────

def test_rate_on_a_date():
    r = PayRates(RAISE)
    assert r.on("2026-05-14") == 20.0 and r.on("2026-05-15") == 22.0
    assert r.on(date(2030, 1, 1)) == 22.0
    assert r.on("1999-12-31") == 20.0      # before the first row: the first rate
    assert r.current(date(2026, 5, 14)) == 20.0
    assert r.mixed(["2026-05-01", "2026-05-15"]) and not r.mixed(["2026-05-01"])
    assert not r.mixed([])


def test_changed_from_leaves_later_rows_and_the_original():
    r = PayRates(RAISE)
    new = r.changed_from("2026-03-01", 21)
    assert new.rows == [RAISE[0], {"from": "2026-03-01", "rate": 21.0}, RAISE[1]]
    assert r.rows == RAISE
    assert r.changed_from("2026-05-15", 23).rows == [RAISE[0], {"from": "2026-05-15", "rate": 23.0}]


def test_as_rates():
    r = PayRates(RAISE)
    assert as_rates(r) is r
    assert as_rates(15).rows == [{"from": PAY_RATES_START, "rate": 15.0}]


@pytest.mark.parametrize("v, ok", [
    (20, True), (0.01, True), (0, False), (-1, False), (True, False), ("20", False),
    (None, False), (float("nan"), False), (float("inf"), False),
    (10_000, True), (10_001, False), (10 ** 400, False), (1e308, False),   # hand-edited
])
def test_is_rate(v, ok):
    assert is_rate(v) is ok


def test_pay_is_exact_with_one_rate():
    pay = Pay()
    for _ in range(31):
        pay.add(447, 12.07)
    assert pay.total == 31 * 447 / 60 * 12.07
    pay.add(60, 20.0)
    assert pay.total == pytest.approx(31 * 447 / 60 * 12.07 + 20)
    assert Pay().total == 0


# ── storage ──────────────────────────────────────────────────────────────────

def test_no_history_is_one_rate(tmp_storage):
    assert storage.get_pay_rates().rows == [{"from": PAY_RATES_START, "rate": 20.0}]
    storage.set_pay_rate(17.5)
    assert storage.get_pay_rates().rows == [{"from": PAY_RATES_START, "rate": 17.5}]
    assert "pay_rates" not in storage._load_raw()


def test_pay_rate_alone_starts_a_history_today(tmp_storage):
    storage.set_pay_rate(20.0)
    storage.save_settings({"pay_rate": 22})
    assert storage.get_pay_rates().rows == [{"from": PAY_RATES_START, "rate": 20.0},
                                            {"from": TODAY, "rate": 22.0}]
    raw = storage._load_raw()
    assert raw["pay_rate"] == 22.0 and raw["pay_rates"]["mirror"] == 22.0
    # a second change the same day replaces it
    storage.save_settings({"pay_rate": 23.5})
    assert storage.get_pay_rates().rows[1:] == [{"from": TODAY, "rate": 23.5}]


def test_the_same_pay_rate_starts_no_history(tmp_storage):
    storage.set_pay_rate(20.0)
    storage.save_settings({"pay_rate": 20})
    assert "pay_rates" not in storage._load_raw() and storage.get_pay_rate() == 20.0


def test_pay_rates_win_over_pay_rate(tmp_storage):
    storage.save_settings({"pay_rate": 99, "pay_rates": RAISE})
    assert storage.get_pay_rates().rows == RAISE
    assert storage._load_raw()["pay_rate"] == PayRates(RAISE).current()


def test_whole_numbers_are_stored_as_floats(tmp_storage):
    storage.save_settings({"pay_rates": [{"from": "2000-01-01", "rate": 20}]})
    assert repr(storage._load_raw()["pay_rates"]["rows"][0]["rate"]) == "20.0"


@pytest.mark.parametrize("rows", [
    None, [], {}, "20", [20],
    [{"from": "2026-01-01"}],
    [{"from": "2026-01-01", "rate": 20, "note": "x"}],
    [{"from": "2026-1-1", "rate": 20}], [{"from": "1.1.2026", "rate": 20}],
    [{"from": "2026-02-30", "rate": 20}], [{"from": None, "rate": 20}],
    [{"from": "2026-01-01", "rate": 0}], [{"from": "2026-01-01", "rate": True}],
    [{"from": "2026-01-01", "rate": "20"}],
    [{"from": "2026-02-01", "rate": 20}, {"from": "2026-01-01", "rate": 21}],
    [{"from": "2026-01-01", "rate": 20}, {"from": "2026-01-01", "rate": 21}],
    [{"from": f"{1900 + i}-01-01", "rate": 20} for i in range(101)],
])
def test_bad_pay_rates_write_nothing(tmp_storage, rows):
    storage.save_settings({"pay_rate": 21, "default_job_shift": "Sales"})
    before = storage._load_raw()
    with pytest.raises(ValueError):
        storage.save_settings({"default_job_shift": "Support", "pay_rates": rows})
    assert storage._load_raw() == before


@pytest.mark.parametrize("saved", [None, 5, [], {}, {"rows": None}, {"rows": []},
                                   {"rows": ["x", {"from": "nope", "rate": 5}]}])
def test_an_unreadable_history_falls_back_to_pay_rate(tmp_storage, saved):
    _raw(pay_rate=18.0, pay_rates=saved)
    assert storage.get_pay_rates().rows == [{"from": PAY_RATES_START, "rate": 18.0}]


def test_a_damaged_row_is_skipped_and_the_rest_sorted(tmp_storage):
    _raw(pay_rate=22.0, pay_rates={"mirror": 22.0, "rows": [
        RAISE[1], {"from": "2026-06-01", "rate": True}, RAISE[0], 7]})
    assert storage.get_pay_rates().rows == RAISE


def test_a_damaged_pay_rate_beside_a_history_is_ignored(tmp_storage):
    _raw(pay_rate="oops", pay_rates={"mirror": 22.0, "rows": RAISE})
    assert storage.get_pay_rates().rows == RAISE
    storage.settle_pay_rates()
    assert storage._load_raw()["pay_rate"] == storage.get_pay_rate()


def test_a_rate_changed_by_an_older_version_counts_from_today(tmp_storage):
    storage.save_settings({"pay_rates": RAISE})
    _raw(pay_rate=25.0)       # 2.1 writes only this
    want = RAISE + [{"from": TODAY, "rate": 25.0}]
    assert storage.get_pay_rates().rows == want
    storage.settle_pay_rates()
    raw = storage._load_raw()
    assert raw["pay_rates"]["rows"] == want and raw["pay_rates"]["mirror"] == 25.0
    # settled: nothing left to write
    stamp = open(storage.DATA_FILE, encoding="utf-8").read()
    storage.settle_pay_rates()
    assert open(storage.DATA_FILE, encoding="utf-8").read() == stamp


def test_a_raise_dated_ahead_is_not_a_change(tmp_storage):
    rows = [RAISE[0], {"from": "2999-01-01", "rate": 30.0}]
    storage.save_settings({"pay_rates": rows})
    assert storage.get_pay_rate() == 20.0 and storage._load_raw()["pay_rate"] == 20.0
    assert storage.get_pay_rates().rows == rows


def test_a_raise_that_came_due_becomes_pay_rate(tmp_storage):
    # saved while 20 was still in effect
    _raw(pay_rate=20.0, pay_rates={"mirror": 20.0, "rows": [
        RAISE[0], {"from": TODAY, "rate": 30.0}]})
    assert storage.get_pay_rate() == 30.0
    storage.settle_pay_rates()
    raw = storage._load_raw()
    assert raw["pay_rate"] == 30.0 and raw["pay_rates"]["mirror"] == 30.0
    assert len(raw["pay_rates"]["rows"]) == 2


def test_settle_writes_nothing_without_a_history(tmp_storage):
    storage.settle_pay_rates()
    assert not (tmp_storage / "data.json").exists()


def test_unknown_history_keys_survive(tmp_storage):
    _raw(pay_rate=20.0, pay_rates={"mirror": 20.0, "rows": RAISE[:1], "currency": "EUR"})
    storage.save_settings({"pay_rates": RAISE})
    assert storage._load_raw()["pay_rates"]["currency"] == "EUR"


# ── settings through the controller ──────────────────────────────────────────

def test_settings_carry_the_history(env):
    ctrl, _ = env
    assert ctrl.get_settings()["settings"]["pay_rates"] == [{"from": PAY_RATES_START, "rate": 20.0}]
    # a whole history needs no pay_rate beside it
    draft = _draft(pay_rates=RAISE)
    del draft["pay_rate"]
    s = ctrl.save_settings(draft)["settings"]
    assert s["pay_rates"] == RAISE and s["pay_rate"] == PayRates(RAISE).current()
    s = ctrl.save_settings(_draft(pay_rate="31,5"))["settings"]
    assert s["pay_rate"] == 31.5 and s["pay_rate_text"] == "31.5"
    assert s["pay_rates"][-1] == {"from": TODAY, "rate": 31.5}


def test_a_bad_history_is_invalid_and_saves_nothing(env):
    ctrl, _ = env
    for bad in (None, [], [{"from": "2026-01-01", "rate": 0}], RAISE[::-1]):
        r = ctrl.save_settings(_draft(pay_rates=bad, default_job_shift="Support"))
        assert r["status"] == "invalid" and r["field"] == "pay_rates"
    assert ctrl.get_settings()["settings"]["default_job_shift"] != "Support"


def test_bootstrap_settles_and_survives_a_locked_file(env, monkeypatch):
    ctrl, _ = env
    storage.save_settings({"pay_rates": RAISE})
    _raw(pay_rate=25.0)
    assert ctrl.bootstrap("2.2.0")["ok"]
    assert storage._load_raw()["pay_rates"]["mirror"] == 25.0

    def locked():
        raise OSError("locked")
    monkeypatch.setattr(storage, "settle_pay_rates", locked)
    assert ctrl.bootstrap("2.2.0")["ok"]
    assert "could not settle pay rates" in open(storage.ERROR_LOG, encoding="utf-8").read()


def test_a_running_shift_earns_its_start_dates_rate(env):
    ctrl, clock = env
    storage.save_settings({"pay_rates": [RAISE[0], {"from": "2026-09-24", "rate": 30.0}]})
    clock.now = datetime(2026, 9, 23, 22, 0)
    ctrl.timer_start("now", job_shift="Sales")
    clock.now = datetime(2026, 9, 24, 6, 0)
    assert ctrl.timer_state()["pay_rate"] == 20.0
    r = ctrl.timer_stop("button")
    assert r["entry"]["rate"] == 20.0
    # idle: today's
    assert r["timer"]["pay_rate"] == storage.get_pay_rate()


def test_a_shift_is_saved_while_the_rates_cannot_be_read(env, monkeypatch):
    ctrl, clock = env
    ctrl.timer_start("now", job_shift="Sales")
    clock.now = datetime(2026, 9, 23, 18, 0)

    def locked():
        raise OSError("locked")
    monkeypatch.setattr(storage, "get_pay_rates", locked)
    r = ctrl.timer_stop("button")
    assert r["status"] == "saved" and r["entry"]["rate"] is None
    assert r["timer"]["pay_rate"] == 0.0


# ── totals ───────────────────────────────────────────────────────────────────

def test_list_month_across_a_change(env):
    ctrl, _ = env
    storage.save_settings({"pay_rates": RAISE})
    _add("2026-05-14")                       # 8 h at 20 = 160, Thu
    _add("2026-05-15", "09:00", "16:30")     # 7.5 h at 22 = 165, Fri of the same week
    _add("2026-05-20", "09:00", "10:00")     # 22
    _add("2026-05-21", t_out="")
    d = ctrl.list_month(2026, 5)["data"]
    assert [e["rate"] for e in d["entries"]] == [20.0, 22.0, 22.0, 22.0]
    assert [w["earnings"] for w in d["weeks"]] == [325.0, 22.0]
    assert d["earnings"] == 347.0 and d["total_minutes"] == 990


def test_one_rate_totals_are_what_they_were(env):
    # minutes add up first and are rounded once, not shift by shift
    ctrl, _ = env
    storage.set_pay_rate(12.07)
    for day in range(1, 29):
        _add(f"2026-02-{day:02d}", "09:07", "16:41")
    d = ctrl.list_month(2026, 2)["data"]
    assert d["earnings"] == round(28 * 454 / 60 * 12.07 + 1e-9, 2)


def test_a_half_cent_goes_up(env):
    ctrl, _ = env
    storage.set_pay_rate(20.5)
    _add("2026-05-14", "08:00", "15:15")     # 7.25 h at 20.50 = 148.625
    d = ctrl.list_month(2026, 5)["data"]
    assert d["earnings"] == d["weeks"][0]["earnings"] == 148.63


@pytest.mark.parametrize("exact, euros", [
    (1.005, 1.01), (2.675, 2.68), (148.625, 148.63), (148.624, 148.62), (0, 0.0), (1234567.895, 1234567.9),
])
def test_round_money(exact, euros):
    assert round_money(exact) == euros


def test_stats_across_a_change(tmp_storage):
    entries = [_entry("2026-05-14"), _entry("2026-05-15", "09:00", "16:30", "Support"),
               _entry("2026-05-16", t_out="")]
    d = stats.summarize(entries, date(2026, 5, 1), date(2026, 5, 31), "week",
                        PayRates(RAISE), today=date(2026, 5, 1))
    assert d["mixed_rates"] is True and d["pay_rate"] == 20.0
    assert d["totals"]["earnings"] == 325.0
    assert sum(b["earnings"] for b in d["buckets"]) == 325.0
    assert {s["job_shift"]: s["earnings"] for s in d["by_shift"]} == {"Sales": 160.0,
                                                                     "Support": 165.0}
    assert d["avg_per_worked_day"]["earnings"] == 162.5
    assert d["longest"]["entry"]["rate"] == 20.0


def test_stats_mixed_rates_goes_by_the_shifts_counted(tmp_storage):
    rates = PayRates(RAISE)
    span = (date(2026, 5, 1), date(2026, 5, 31), "day", rates)
    # an open shift after the raise earns nothing yet
    one = [_entry("2026-05-14"), _entry("2026-05-15", t_out="")]
    assert stats.summarize(one, *span)["mixed_rates"] is False
    assert stats.summarize([], *span)["mixed_rates"] is False
    late = stats.summarize([_entry("2026-05-20")], *span)
    assert late["mixed_rates"] is False and late["totals"]["earnings"] == 176.0


def test_get_stats_uses_the_history(env):
    ctrl, _ = env
    storage.save_settings({"pay_rates": RAISE})
    _add("2026-05-14")
    _add("2026-05-15")
    d = ctrl.get_stats("2026-05-01", "2026-05-31", "month")["data"]
    assert d["totals"]["earnings"] == 336.0 and d["mixed_rates"] is True


def test_earned_achievements_use_each_dates_rate():
    entries = [_entry("2026-05-14"), _entry("2026-05-15")]
    rates = PayRates([{"from": "2000-01-01", "rate": 25.0}, {"from": "2026-05-15", "rate": 100.0}])
    [a] = [x for x in achievements.evaluate(entries, 8.0, rates, date(2026, 6, 1))
           if x["id"] == "earned_1k"]
    assert a["met_on"] == "2026-05-15"      # 200 + 800
    [b] = [x for x in achievements.evaluate(entries, 8.0, 25.0, date(2026, 6, 1))
           if x["id"] == "earned_1k"]
    assert b["met_on"] is None


# ── exports ──────────────────────────────────────────────────────────────────

def _cells(ws, col):
    return [c.value for c in ws[col] if c.value is not None]


def test_simple_export_lists_each_rate(tmp_path):
    entries = [_entry("2026-05-14"), _entry("2026-05-15")]
    out = str(tmp_path / "x.xlsx")
    excel_export.export_month(entries, 2026, 5, out, include_pay=True, pay_rate=PayRates(RAISE))
    ws = load_workbook(out).active
    g = {c.value: ws[f"H{c.row}"].value for c in ws["G"] if isinstance(c.value, str)}
    assert g["Rate"] == 20.0 and g["From 15.5.2026"] == 22.0 and g["Earned"] == 336.0


def test_simple_export_with_one_rate_in_use(tmp_path):
    out = str(tmp_path / "x.xlsx")
    excel_export.export_month([_entry("2026-05-20")], 2026, 5, out, include_pay=True,
                              pay_rate=PayRates(RAISE))
    ws = load_workbook(out).active
    g = {c.value: ws[f"H{c.row}"].value for c in ws["G"] if isinstance(c.value, str)}
    assert g["Rate"] == 22.0 and g["Earned"] == 176.0
    assert not any(k.startswith("From ") for k in g)


def test_full_export_names_the_new_rate(tmp_path):
    out = str(tmp_path / "x.xlsx")
    excel_export.export_month([_entry("2026-05-14"), _entry("2026-05-15")], 2026, 5, out,
                              fmt="Full", pay_rate=PayRates(RAISE))
    ws = load_workbook(out).active
    assert ws["H8"].value == 20.0 and ws["I8"].value == "from 15.5.2026: 22.00"
    [row] = [c.row for c in ws["D"] if c.value == "SUB-TOTAL"]
    assert ws[f"E{row}"].value == 336.0
    # no shifts: the month's rate, and nothing beside it
    excel_export.export_month([], 2026, 4, out, fmt="Full", pay_rate=PayRates(RAISE))
    ws = load_workbook(out).active
    assert ws["H8"].value == 20.0 and ws["I8"].value is None


def test_csv_pays_each_row_its_own_rate(tmp_path):
    out = str(tmp_path / "x.csv")
    excel_export.export_csv([_entry("2026-05-14"), _entry("2026-05-15")], out,
                            include_pay=True, pay_rate=PayRates(RAISE))
    rows = open(out, encoding="utf-8-sig").read().splitlines()
    assert rows[0] == "Date;Shift;Start;End;Hours;Earnings;Minutes"
    assert rows[1].endswith(";160,00;480") and rows[2].endswith(";176,00;480")


def test_month_and_range_exports_use_the_history(env, tmp_path):
    ctrl, _ = env
    storage.save_settings({"pay_rates": RAISE, "export_include_pay": True})
    _add("2026-05-14")
    _add("2026-05-15")
    out = tmp_path / "m.xlsx"
    assert ctrl.export_month(2026, 5, str(out))["status"] == "saved"
    assert 336.0 in _cells(load_workbook(str(out)).active, "H")
    csv = tmp_path / "r.csv"
    r = ctrl.export_range("2026-05-01", "2026-05-31", "csv", str(csv))
    assert r["status"] == "saved" and "176,00" in csv.read_text(encoding="utf-8-sig")


def test_the_history_is_plain_json(tmp_storage):
    storage.save_settings({"pay_rates": RAISE})
    saved = json.load(open(storage.DATA_FILE, encoding="utf-8"))["pay_rates"]
    assert saved == {"rows": RAISE, "mirror": PayRates(RAISE).current()}


@pytest.mark.parametrize("rate", [10 ** 400, 1e308])
def test_a_gigantic_hand_edited_rate_reads_as_none_set(tmp_storage, rate):
    data = storage._load_raw()
    data["pay_rate"] = rate
    data["pay_rates"] = [{"from": "2026-01-01", "rate": rate}]
    data["ui_prefs"] = {"target_hours": 10 ** 400, "zoom": 10 ** 400}
    storage._save_raw(data)
    assert storage.get_pay_rate() == 20.0
    prefs = storage.get_ui_prefs()
    assert (prefs["target_hours"], prefs["zoom"]) == (8.0, 100)
