"""Pay supplements (docs/V2_PAY_SUPPLEMENTS_PLAN.md): utils.PayRates.extra
against the fixture the frontend's twin reads too, the rules in data.json, and
every total of earnings with and without them."""
import json
import os
from datetime import date, datetime, timedelta

import pytest
from openpyxl import load_workbook

import achievements
import excel_export
import holidays
import stats
import storage
from timer import WorkTimer
from utils import Pay, PayRates
from webapp.controller import ShiftController
from webapp.results import entry_row

with open(os.path.join(os.path.dirname(__file__), "fixtures", "supplements.json"),
          encoding="utf-8") as _f:
    CASES = json.load(_f)["cases"]

R20 = [{"from": "2000-01-01", "rate": 20.0}]


def _rule(**over):
    return {"name": "Evening", "days": [0, 1, 2, 3, 4], "from": "18:00", "to": "22:00",
            "unit": "eur", "amount": 1.5, "since": "2026-01-01", "until": None, **over}


SUNDAY = _rule(name="Sunday", days=[6, 7], unit="percent", amount=100.0,
               **{"from": "00:00", "to": "00:00"})
RULES = [_rule(), SUNDAY]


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
    return {"default_start_time": "8", "pay_rate": "20", "default_job_shift": "Sales",
            "export_format": "Simple", "export_include_pay": True, "appearance": "Dark",
            **over}


@pytest.fixture()
def ctrl(tmp_storage, tmp_timer):
    return ShiftController(timer=WorkTimer(), clock=lambda: datetime(2027, 1, 20, 10, 0))


# ── the shared cases ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_shared_case(case):
    e = case["entry"]
    entry = _entry(e["date"], e["time_in"], e["time_out"], break_minutes=e["break_minutes"])
    assert all(storage._supplement_error(r) is None for r in case["rules"])
    extra = PayRates(case["rates"], case["rules"]).extra(entry)
    assert extra == pytest.approx(case["expected"], abs=1e-9)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_shared_case_names_the_public_holidays(case):
    d = date.fromisoformat(case["entry"]["date"])
    near = [d + timedelta(days=n) for n in (-1, 0, 1)]
    assert case["holidays"] == [x.isoformat() for x in near if holidays.is_holiday(x)]


# ── utils ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("day, t_in, t_out", [
    ("garbage", "09:00", "17:00"), ("2027-01-10", "x", "17:00"), ("2027-01-10", "09:00", "99:00"),
    ("9999-12-31", "20:00", "04:00"), (None, None, None),
])
def test_an_unreadable_entry_gets_nothing(day, t_in, t_out):
    every = _rule(days=list(range(8)), since="0001-01-01", **{"from": "00:00", "to": "00:00"})
    assert PayRates(R20, [every]).extra(_entry(day, t_in, t_out)) == 0


def test_the_first_day_there_is_has_no_day_before():
    night = _rule(days=list(range(8)), since="0001-01-01", **{"from": "22:00", "to": "06:00"})
    assert PayRates(R20, [night]).extra(_entry("0001-01-01", "00:00", "04:00")) == 0


def test_changed_from_keeps_the_supplements():
    r = PayRates(R20, RULES).changed_from("2027-01-10", 30)
    assert r.supplements == RULES
    assert r.extra(_entry("2027-01-10")) == 240


def test_pay_adds_the_extra_on_top():
    pay = Pay()
    pay.add(60, 20.0)
    assert pay.total == 20 and repr(Pay().total) == "0"
    pay.add(60, 20.0, 1.5)
    pay.add(60, 30.0, 2.25)
    assert pay.total == 73.75


# ── storage ──────────────────────────────────────────────────────────────────

def test_there_are_none_to_begin_with(tmp_storage):
    assert storage.get_supplements() == []
    storage.save_settings({"supplements": []})
    assert "supplements" not in storage._load_raw()


def test_saved_and_read_back(tmp_storage):
    storage.save_settings({"supplements": [_rule(name="  Late   shift ", days=[4, 0, 4], amount=2)]})
    saved = _rule(name="Late shift", days=[0, 4], amount=2.0)
    assert storage.get_supplements() == [saved]
    assert storage._load_raw()["supplements"] == [saved]
    assert storage.get_pay_rates().supplements == [saved]
    storage.save_settings({"export_format": "Full"})
    assert storage.get_supplements() == [saved]
    storage.save_settings({"supplements": []})
    assert storage.get_supplements() == [] == storage._load_raw()["supplements"]


BAD = [
    {"name": ""}, {"name": "   "}, {"name": "x" * 41}, {"name": 5}, {"name": "a\nb"},
    {"name": "a\u202eb"},
    {"days": []}, {"days": [8]}, {"days": [-1]}, {"days": [True]}, {"days": "0"}, {"days": [1.0]},
    {"from": "18"}, {"from": "24:00"}, {"from": None}, {"to": "9:00"},
    {"unit": "usd"}, {"unit": None}, {"unit": []},
    {"amount": 0}, {"amount": -1}, {"amount": 1000.01}, {"amount": "2"}, {"amount": True},
    {"amount": float("nan")}, {"amount": 10 ** 400}, {"unit": "percent", "amount": 501},
    {"since": None}, {"since": "1.1.2027"}, {"since": "2027-02-30"},
    {"until": ""}, {"until": "2025-12-31"}, {"until": 5},
    {"note": "x"},
]


@pytest.mark.parametrize("over", BAD, ids=[f"{i}-{next(iter(b))}" for i, b in enumerate(BAD)])
def test_a_bad_rule_writes_nothing(tmp_storage, over):
    storage.save_settings({"supplements": RULES})
    before = storage._load_raw()
    with pytest.raises(ValueError):
        storage.save_settings({"supplements": [_rule(), _rule(**over)], "export_format": "Full"})
    assert storage._load_raw() == before


@pytest.mark.parametrize("value", [None, {}, "x", [None], [[]], [{}], [_rule()] * 21])
def test_a_bad_list_writes_nothing(tmp_storage, value):
    with pytest.raises(ValueError):
        storage.save_settings({"supplements": value})
    assert "supplements" not in storage._load_raw()


@pytest.mark.parametrize("over", [
    {"amount": 1000}, {"unit": "percent", "amount": 500}, {"name": "x" * 40},
    {"until": "2026-01-01"}, {"days": list(range(8))}, {"from": "00:00", "to": "00:00"},
])
def test_the_limits_themselves_are_fine(tmp_storage, over):
    storage.save_settings({"supplements": [_rule(**over)] * 20})
    assert len(storage.get_supplements()) == 20


@pytest.mark.parametrize("value", [None, 5, "x", {}, {"rows": []}])
def test_an_unreadable_value_is_no_rules(tmp_storage, value):
    _raw(supplements=value)
    assert storage.get_supplements() == []
    storage.save_settings({"supplements": []})
    assert storage._load_raw()["supplements"] == value


def test_a_damaged_rule_is_skipped_but_stays_in_the_file(tmp_storage):
    bad, newer = _rule(amount="lots"), {**SUNDAY, "colour": "red"}
    rows = [bad, _rule(), "junk", newer]
    _raw(supplements=rows)
    assert storage.get_supplements() == RULES
    # untouched: the file keeps every row where it was
    storage.save_settings({"supplements": storage.get_supplements(), "export_format": "Full"})
    assert storage._load_raw()["supplements"] == rows
    # one changed: the other keeps its unknown key, the unusable rows stay
    storage.save_settings({"supplements": [_rule(amount=2.0), SUNDAY]})
    assert storage._load_raw()["supplements"] == [_rule(amount=2.0), newer, bad, "junk"]
    storage.save_settings({"supplements": []})
    assert storage._load_raw()["supplements"] == [bad, "junk"]


def test_a_rule_without_until_reads_as_open_ended(tmp_storage):
    rule = _rule()
    del rule["until"]
    _raw(supplements=[rule])
    assert storage.get_supplements() == [_rule()]


def test_more_rules_than_allowed_by_hand(tmp_storage):
    _raw(supplements=[_rule(amount=n) for n in range(1, 24)])
    read = storage.get_supplements()
    assert [r["amount"] for r in read] == list(range(1, 21))
    storage.save_settings({"supplements": read})      # still saves
    assert len(storage._load_raw()["supplements"]) == 23


# ── settings ─────────────────────────────────────────────────────────────────

def test_settings_carry_the_supplements(ctrl):
    assert ctrl.get_settings()["settings"]["supplements"] == []
    r = ctrl.save_settings(_draft(supplements=RULES))
    assert r["status"] == "saved" and r["settings"]["supplements"] == RULES
    # left out: unchanged
    assert ctrl.save_settings(_draft())["settings"]["supplements"] == RULES
    assert ctrl.save_settings(_draft(supplements=[]))["settings"]["supplements"] == []


@pytest.mark.parametrize("rules, message", [
    ("x", "The supplements could not be read."),
    ([None], "The supplements could not be read."),
    ([_rule(unit="usd")], "The supplements could not be read."),
    ([_rule()] * 21, "There can be at most 20 supplements."),
    ([_rule(name=" ")], "Give each supplement a name of at most 40 characters, "
                        "with no control characters."),
    ([_rule(), _rule(name="Late  one", days=[])], "Late one: Choose at least one day."),
    ([_rule(**{"from": "6"})], "Evening: The start must be a time like 18:00."),
    ([_rule(to="x")], "Evening: The end must be a time like 22:00."),
    ([_rule(amount=0)], "Evening: The amount must be more than 0, and at most "
                        "1000 € an hour or 500 %."),
    ([_rule(since="")], "Evening: Give the first day it applies (e.g. 1.1.2027)."),
    ([_rule(until="2025-01-01")], "Evening: The last day must be a date, and not before "
                                  "the first."),
])
def test_bad_supplements_are_invalid_and_save_nothing(ctrl, rules, message):
    r = ctrl.save_settings(_draft(supplements=rules, export_format="Full"))
    assert (r["status"], r["field"], r["message"]) == ("invalid", "supplements", message)
    assert storage.get_export_format() == "Simple" and storage.get_supplements() == []


# ── totals ───────────────────────────────────────────────────────────────────

def _week():
    """Mon 4.1.2027 with 2 h of evening (120 + 3), Sun 10.1. (160 + 160)."""
    return [_entry("2027-01-04", "14:00", "20:00", "Support"), _entry("2027-01-10")]


def test_entry_row_has_the_supplement():
    rates = PayRates(R20, RULES)
    evening, sunday = _week()
    assert entry_row(evening, rates)["supplement"] == 3.0
    assert entry_row(sunday, rates)["supplement"] == 160.0
    assert entry_row(_entry("2027-01-04"), rates)["supplement"] == 0
    assert entry_row(_entry("2027-01-10", t_out=""), rates)["supplement"] == 0
    assert entry_row(sunday, PayRates(R20))["supplement"] == 0
    assert entry_row(sunday)["supplement"] == 0        # the settings can't be read
    # 7 minutes of evening are 0.175 €: shown to the cent, a half up
    assert entry_row(_entry("2027-01-04", "17:53", "18:07"), rates)["supplement"] == 0.18


def test_list_month_with_and_without(ctrl):
    for e in _week() + [_entry("2027-01-12", "14:00", "20:00"), _entry("2027-01-13", t_out="")]:
        storage.save_entry(e)
    plain = ctrl.list_month(2027, 1)["data"]
    assert plain["earnings"] == 400.0 and [w["earnings"] for w in plain["weeks"]] == [280.0, 120.0]
    assert [e["supplement"] for e in plain["entries"]] == [0, 0, 0, 0]
    storage.save_settings({"supplements": RULES})
    d = ctrl.list_month(2027, 1)["data"]
    assert d["earnings"] == 566.0 and [w["earnings"] for w in d["weeks"]] == [443.0, 123.0]
    assert [e["supplement"] for e in d["entries"]] == [3.0, 160.0, 3.0, 0]
    # nothing but the money moved
    storage.save_settings({"supplements": []})
    assert ctrl.list_month(2027, 1)["data"] == plain


def test_list_month_rounds_once(ctrl):
    storage.save_settings({"supplements": RULES})
    for day in ("04", "05", "07", "08"):
        _add(f"2027-01-{day}", "17:53", "18:07")       # 0.175 € of supplement each
    d = ctrl.list_month(2027, 1)["data"]
    assert d["earnings"] == d["weeks"][0]["earnings"] == round(4 * 14 / 60 * 20 + 0.7, 2)


def test_list_month_rows_add_up_to_its_totals(ctrl):
    """The filtered list in the page adds the rows up itself."""
    storage.save_settings({"supplements": [_rule(days=[0, 1, 2, 3, 4, 5, 6], amount=1.33)]})
    for day in range(1, 21):
        _add(f"2027-01-{day:02d}", "12:00", "19:15")   # 1.6625 € of supplement each
    d = ctrl.list_month(2027, 1)["data"]
    assert {e["supplement"] for e in d["entries"]} == {1.66}
    exact = {e["id"]: e["supplement_exact"] for e in d["entries"]}
    assert d["earnings"] == round(20 * 7.25 * 20 + sum(exact.values()), 2) == 2933.25
    for w in d["weeks"]:
        assert w["earnings"] == round(w["minutes"] / 60 * 20 + sum(exact[i] for i in w["entry_ids"]), 2)


def test_a_saved_shift_and_get_entry_carry_it(ctrl):
    storage.save_settings({"supplements": RULES})
    r = ctrl.save_entry({"date": "2027-01-10", "job_shift": "Sales", "time_in": "09:00",
                         "time_out": "17:00"})
    assert r["status"] == "saved" and r["entry"]["supplement"] == 160.0
    assert ctrl.get_entry(r["entry"]["id"])["entry"]["supplement"] == 160.0


def test_stats_with_and_without(ctrl):
    for e in _week():
        storage.save_entry(e)
    args = ("2027-01-01", "2027-01-31", "day")
    assert ctrl.get_stats(*args)["data"]["totals"]["earnings"] == 280.0
    storage.save_settings({"supplements": RULES})
    d = ctrl.get_stats(*args)["data"]
    assert d["totals"]["earnings"] == 443.0
    assert {b["key"]: b["earnings"] for b in d["buckets"] if b["shifts"]} \
        == {"2027-01-04": 123.0, "2027-01-10": 320.0}
    assert {s["job_shift"]: s["earnings"] for s in d["by_shift"]} == {"Support": 123.0,
                                                                     "Sales": 320.0}
    assert d["avg_per_worked_day"]["earnings"] == 221.5
    assert d["longest"]["entry"]["supplement"] == 160.0
    assert d["mixed_rates"] is False        # still one rate


def test_an_overnight_shift_counts_on_its_start_date():
    d = stats.summarize([_entry("2027-01-09", "20:00", "02:00")], date(2027, 1, 9),
                        date(2027, 1, 10), "day", PayRates(R20, RULES))
    assert [b["earnings"] for b in d["buckets"]] == [160.0, 0.0]     # 120 + 2 h of Sunday


def test_earned_achievements_count_them():
    entries = [_entry("2027-01-10")]
    rows = [{"from": "2000-01-01", "rate": 70.0}]            # 560 €, doubled on a Sunday

    def met(rates):
        return next(a["met_on"] for a in achievements.evaluate(entries, 8.0, rates,
                                                               date(2027, 1, 20))
                    if a["id"] == "earned_1k")
    assert met(PayRates(rows)) is None
    assert met(PayRates(rows, RULES)) == "2027-01-10"


# ── exports ──────────────────────────────────────────────────────────────────

def _beside(ws, label, value_col):
    [cell] = [c for row in ws for c in row if c.value == label]
    return ws[f"{value_col}{cell.row}"].value


def test_exports_include_them(ctrl, tmp_path):
    for e in _week():
        storage.save_entry(e)
    storage.save_settings({"supplements": RULES, "export_include_pay": True})
    out = str(tmp_path / "simple.xlsx")
    assert ctrl.export_month(2027, 1, out)["status"] == "saved"
    ws = load_workbook(out).active
    assert _beside(ws, "Rate", "H") == 20.0 and _beside(ws, "Earned", "H") == 443.0
    storage.save_settings({"export_format": "Full"})
    out = str(tmp_path / "full.xlsx")
    assert ctrl.export_month(2027, 1, out)["status"] == "saved"
    assert _beside(load_workbook(out).active, "SUB-TOTAL", "E") == 443.0
    out = tmp_path / "range.csv"
    assert ctrl.export_range("2027-01-01", "2027-01-31", "csv", str(out))["status"] == "saved"
    rows = out.read_text(encoding="utf-8-sig").splitlines()
    assert rows[0] == "Date;Shift;Start;End;Hours;Earnings;Minutes"    # none of their own
    assert rows[1].endswith(";6,00;123,00;360") and rows[2].endswith(";8,00;320,00;480")


def _sheet_bytes(path):
    import zipfile
    with zipfile.ZipFile(path) as z:      # core.xml has the time it was written
        return {n: z.read(n) for n in z.namelist() if n != "docProps/core.xml"}


@pytest.mark.parametrize("fmt", ["Simple", "Full"])
@pytest.mark.parametrize("entries", [[], _week()], ids=["empty", "week"])
def test_rules_that_never_apply_change_no_byte(tmp_path, fmt, entries):
    later = [_rule(since="2030-01-01")]
    plain, ruled = str(tmp_path / "a.xlsx"), str(tmp_path / "b.xlsx")
    for path, rates in ((plain, PayRates(R20)), (ruled, PayRates(R20, later))):
        excel_export.export_month(entries, 2027, 1, path, fmt=fmt, include_pay=True,
                                  pay_rate=rates)
    assert _sheet_bytes(plain) == _sheet_bytes(ruled)
    if fmt == "Simple" and not entries:
        # the empty total is still written as 0, not 0.0
        assert repr(_beside(load_workbook(plain).active, "Earned", "H")) == "0"
