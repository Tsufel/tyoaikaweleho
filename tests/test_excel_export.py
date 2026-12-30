"""Tests for excel_export — _time_fraction, Simple and Full formats."""
from datetime import timedelta

import pytest
from openpyxl import load_workbook

from storage import WorkEntry
from excel_export import _time_fraction, export_month


# ── _time_fraction ────────────────────────────────────────────────────────────

def test_time_fraction_midnight():
    assert _time_fraction("00:00") == pytest.approx(0.0)


def test_time_fraction_noon():
    assert _time_fraction("12:00") == pytest.approx(0.5)


def test_time_fraction_nine_thirty():
    assert _time_fraction("09:30") == pytest.approx(9.5 / 24)


def test_time_fraction_end_of_day():
    assert _time_fraction("23:59") == pytest.approx((23 * 60 + 59) / (24 * 60))


# ── helpers ───────────────────────────────────────────────────────────────────

def _sample_entries():
    return [
        WorkEntry(id="1", date="2026-05-10", job_shift="Sales",
                  time_in="09:00", time_out="17:00"),
        WorkEntry(id="2", date="2026-05-11", job_shift="Support",
                  time_in="10:00", time_out="18:00"),
    ]


# ── Simple format ─────────────────────────────────────────────────────────────

def test_simple_headers(tmp_path):
    out = tmp_path / "out.xlsx"
    export_month(_sample_entries(), 2026, 5, str(out), fmt="Simple")
    ws = load_workbook(str(out)).active
    assert ws["A1"].value == "PVM"
    assert ws["B1"].value == "Shift"
    assert ws["C1"].value == "Start"
    assert ws["D1"].value == "End"
    assert ws["E1"].value == "Total (h)"
    assert ws["G1"].value == "Week (h)"


def test_simple_writes_the_shift(tmp_path):
    out = tmp_path / "out.xlsx"
    export_month(_sample_entries(), 2026, 5, str(out), fmt="Simple")
    ws = load_workbook(str(out)).active
    assert [ws["B2"].value, ws["B3"].value] == ["Sales", "Support"]


@pytest.mark.parametrize("fmt, cell", [("Simple", "B2"), ("Full", "B13")])
def test_shift_is_text_not_a_formula(tmp_path, fmt, cell):
    # a shift named "=Boss" must stay text: as a formula Excel shows #NAME?
    # and a re-import reads the cell as empty
    out = tmp_path / "out.xlsx"
    entries = [WorkEntry(id="1", date="2026-05-10", job_shift="=Boss",
                         time_in="09:00", time_out="17:00")]
    export_month(entries, 2026, 5, str(out), fmt=fmt)
    ws = load_workbook(str(out)).active
    assert ws[cell].value == "=Boss" and ws[cell].data_type == "s"


def test_simple_frozen_header_filter_and_properties(tmp_path):
    out = tmp_path / "out.xlsx"
    export_month(_sample_entries(), 2026, 3, str(out), fmt="Simple")
    wb = load_workbook(str(out))
    ws = wb.active
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref == "A1:E3"
    assert wb.properties.creator == "Työaikaweleho"
    assert wb.properties.title == "Hours March 2026"


def test_simple_week_subtotals(tmp_path):
    # Fri 1 May and Sun 3 May are ISO week 18, Mon 4 May is week 19
    entries = [
        WorkEntry(id="1", date="2026-05-01", job_shift="Sales", time_in="09:00", time_out="17:00"),
        WorkEntry(id="2", date="2026-05-03", job_shift="Sales", time_in="10:00", time_out="12:30"),
        WorkEntry(id="3", date="2026-05-04", job_shift="Sales", time_in="22:00", time_out="02:00"),
        WorkEntry(id="4", date="2026-05-05", job_shift="Sales", time_in="09:00", time_out=""),
    ]
    out = tmp_path / "out.xlsx"
    export_month(entries, 2026, 5, str(out), fmt="Simple")
    ws = load_workbook(str(out), data_only=True).active
    assert [ws[f"G{r}"].value for r in range(2, 6)] == [
        None, timedelta(hours=10, minutes=30), None, timedelta(hours=4)]
    # the month total is still where it was
    assert ws["G7"].value == "Total"
    assert ws["G8"].value == timedelta(hours=14, minutes=30)


def test_simple_data_rows(tmp_path):
    out = tmp_path / "out.xlsx"
    export_month(_sample_entries(), 2026, 5, str(out), fmt="Simple")
    ws = load_workbook(str(out)).active
    # Row 2 should have a date value (openpyxl returns Python date objects)
    assert ws["A2"].value is not None


def test_simple_hours_and_total_are_values(tmp_path):
    """Hours and total must be stored as numbers, not formulas: openpyxl
    writes no cached result, so non-recalculating viewers show blanks."""
    out = tmp_path / "out.xlsx"
    export_month(_sample_entries(), 2026, 5, str(out), fmt="Simple")
    ws = load_workbook(str(out), data_only=True).active
    assert ws["E2"].value == timedelta(hours=8)
    assert ws["E3"].value == timedelta(hours=8)
    # 2 data rows → label at G5, total at G6
    assert ws["G5"].value == "Total"
    assert ws["G6"].value == timedelta(hours=16)


def test_simple_overnight_shift_hours(tmp_path):
    entries = [WorkEntry(id="1", date="2026-05-10", job_shift="Night",
                         time_in="22:00", time_out="06:00")]
    out = tmp_path / "out.xlsx"
    export_month(entries, 2026, 5, str(out), fmt="Simple")
    ws = load_workbook(str(out), data_only=True).active
    assert ws["E2"].value == timedelta(hours=8)


def test_simple_in_progress_excluded_from_total(tmp_path):
    entries = _sample_entries() + [
        WorkEntry(id="3", date="2026-05-12", job_shift="Sales",
                  time_in="09:00", time_out=""),
    ]
    out = tmp_path / "out.xlsx"
    export_month(entries, 2026, 5, str(out), fmt="Simple")
    ws = load_workbook(str(out), data_only=True).active
    # 3 data rows → total at G7
    assert ws["G7"].value == timedelta(hours=16)


def test_simple_earned_value(tmp_path):
    out = tmp_path / "out.xlsx"
    export_month(_sample_entries(), 2026, 5, str(out),
                 fmt="Simple", include_pay=True, pay_rate=22.5)
    ws = load_workbook(str(out), data_only=True).active
    # total at G6 → Rate at G8/H8, Earned at G9/H9
    assert ws["G9"].value == "Earned"
    assert ws["H9"].value == pytest.approx(16 * 22.5)


def test_simple_include_pay_adds_rows(tmp_path):
    out = tmp_path / "out.xlsx"
    export_month(_sample_entries(), 2026, 5, str(out),
                 fmt="Simple", include_pay=True, pay_rate=22.5)
    ws = load_workbook(str(out)).active
    # Find "Rate" and "Earned" labels somewhere in column G
    col_g = [ws.cell(row=r, column=7).value for r in range(1, ws.max_row + 1)]
    assert "Rate"   in col_g
    assert "Earned" in col_g


def test_simple_no_pay_no_rate_row(tmp_path):
    out = tmp_path / "out.xlsx"
    export_month(_sample_entries(), 2026, 5, str(out),
                 fmt="Simple", include_pay=False)
    ws = load_workbook(str(out)).active
    col_g = [ws.cell(row=r, column=7).value for r in range(1, ws.max_row + 1)]
    assert "Rate" not in col_g


def test_simple_empty_entries(tmp_path):
    """Empty entry list must not raise and must still produce a valid file."""
    out = tmp_path / "out.xlsx"
    export_month([], 2026, 5, str(out), fmt="Simple")
    wb = load_workbook(str(out))
    assert wb.active is not None


def test_simple_full_calc_on_load(tmp_path):
    """Formulas must be forced to recalculate on open, or Excel can show
    stale/blank cached values (e.g. the Total (h) column) until manually
    recalculated."""
    out = tmp_path / "out.xlsx"
    export_month(_sample_entries(), 2026, 5, str(out), fmt="Simple")
    wb = load_workbook(str(out))
    assert wb.calculation.fullCalcOnLoad is True


def test_simple_in_progress_shift_marked(tmp_path):
    entries = _sample_entries() + [
        WorkEntry(id="3", date="2026-05-12", job_shift="Sales",
                  time_in="09:00", time_out=""),
    ]
    out = tmp_path / "out.xlsx"
    export_month(entries, 2026, 5, str(out), fmt="Simple")
    ws = load_workbook(str(out)).active
    # Sorted by (date, time_in) — the in-progress shift is the 3rd/last row.
    assert ws["D4"].value == "In progress"
    assert ws["E4"].value is None


# ── Full format ───────────────────────────────────────────────────────────────

def test_full_sheet_name(tmp_path):
    out = tmp_path / "out.xlsx"
    export_month(_sample_entries(), 2026, 5, str(out), fmt="Full")
    wb = load_workbook(str(out))
    assert wb.active.title == "MONTHLY TIMESHEET"


def test_full_column_headers(tmp_path):
    out = tmp_path / "out.xlsx"
    export_month(_sample_entries(), 2026, 5, str(out), fmt="Full")
    ws = load_workbook(str(out)).active
    # Headers are in row 11
    assert ws["A11"].value == "DATE"
    assert ws["C11"].value == "TIME IN"
    assert ws["D11"].value == "TIME OUT"
    assert ws["E11"].value == "(HOURS)"
    assert ws["F11"].value == "NOTES"


def test_full_writes_notes_as_text(tmp_path):
    entries = [
        WorkEntry(id="1", date="2026-05-10", job_shift="Sales",
                  time_in="09:00", time_out="17:00", note="Covered for Aino"),
        WorkEntry(id="2", date="2026-05-11", job_shift="Sales",
                  time_in="09:00", time_out="17:00", note="=SUM(1,2)"),
        WorkEntry(id="3", date="2026-05-12", job_shift="Sales",
                  time_in="09:00", time_out="17:00"),
    ]
    out = tmp_path / "out.xlsx"
    export_month(entries, 2026, 5, str(out), fmt="Full")
    ws = load_workbook(str(out)).active
    # 05-10 is its own ISO week (row 13); 05-11/05-12 follow at rows 16-17
    assert ws["F13"].value == "Covered for Aino"
    assert ws["F16"].value == "=SUM(1,2)" and ws["F16"].data_type == "s"
    assert ws["F17"].value is None
    # the rest of the row layout is unchanged
    assert ws["E13"].value is not None and ws["E16"].value is not None


def test_full_totals_are_values(tmp_path):
    out = tmp_path / "out.xlsx"
    export_month(_sample_entries(), 2026, 5, str(out), fmt="Full", pay_rate=20.0)
    ws = load_workbook(str(out), data_only=True).active
    # Rows 13 and 16 (week spacer); current_row ends at 19 → summary_start 20
    assert ws["E13"].value == timedelta(hours=8)
    assert ws["E16"].value == timedelta(hours=8)
    assert ws["I21"].value == timedelta(hours=16)
    assert ws["E25"].value == pytest.approx(16 * 20.0)
    assert ws["M27"].value == pytest.approx(16 * 20.0)


def _cells(ws) -> dict:
    return {c.coordinate: c.value for row in ws.iter_rows() for c in row if c.value is not None}


def test_full_names_fill_b3_b5_only(tmp_path):
    blank, named = tmp_path / "blank.xlsx", tmp_path / "named.xlsx"
    export_month(_sample_entries(), 2026, 5, str(blank), fmt="Full")
    export_month(_sample_entries(), 2026, 5, str(named), fmt="Full",
                 employee_name="Aino Virtanen", manager_name="=Boss")
    before, after = _cells(load_workbook(str(blank)).active), _cells(load_workbook(str(named)).active)
    assert "B3" not in before and "B5" not in before
    before.pop("H3"), after.pop("H3")  # today's date: could tick over between the two
    assert after.pop("B3") == "Aino Virtanen"
    assert after.pop("B5") == "=Boss"  # text, not a formula
    assert after == before
    ws = load_workbook(str(named)).active
    assert ws["B5"].data_type == "s"


def test_simple_ignores_names(tmp_path):
    out = tmp_path / "out.xlsx"
    export_month(_sample_entries(), 2026, 5, str(out), employee_name="Aino", manager_name="Boss")
    values = set(_cells(load_workbook(str(out)).active).values())
    assert "Aino" not in values and "Boss" not in values


def test_full_empty_entries(tmp_path):
    out = tmp_path / "out.xlsx"
    export_month([], 2026, 5, str(out), fmt="Full")
    assert load_workbook(str(out)).active is not None


def test_full_full_calc_on_load(tmp_path):
    out = tmp_path / "out.xlsx"
    export_month(_sample_entries(), 2026, 5, str(out), fmt="Full")
    wb = load_workbook(str(out))
    assert wb.calculation.fullCalcOnLoad is True


def test_full_in_progress_shift_marked(tmp_path):
    entries = _sample_entries() + [
        WorkEntry(id="3", date="2026-05-12", job_shift="Sales",
                  time_in="09:00", time_out=""),
    ]
    out = tmp_path / "out.xlsx"
    export_month(entries, 2026, 5, str(out), fmt="Full")
    ws = load_workbook(str(out)).active
    # Data rows start at 13, grouped/spaced by ISO week; 2026-05-10 is its own
    # week (row 13), then a 2-row spacer, then 05-11/05-12 in the next week
    # (rows 16-17) — the in-progress shift (05-12) is the last of those.
    assert ws["D17"].value == "In progress"
    assert ws["E17"].value is None


def _range_entries():
    return [
        WorkEntry(id="1", date="2026-02-28", job_shift="Sales", time_in="09:00", time_out="17:00"),
        WorkEntry(id="2", date="2026-03-02", job_shift="Support", time_in="09:00", time_out="16:30"),
        WorkEntry(id="3", date="2026-03-31", job_shift="Sales", time_in="22:00", time_out="02:15"),
        WorkEntry(id="4", date="2026-03-31", job_shift="Sales", time_in="08:00", time_out=""),
        WorkEntry(id="5", date="2026-04-01", job_shift="Sales", time_in="09:00", time_out="17:00"),
    ]


def test_range_label():
    from datetime import date
    from excel_export import range_label
    assert range_label(date(2026, 1, 1), date(2026, 12, 31)) == "1.1.–31.12.2026"
    assert range_label(date(2025, 12, 1), date(2026, 1, 31)) == "1.12.2025–31.1.2026"


def test_csv_range_bytes(tmp_path):
    from datetime import date
    from excel_export import export_range
    out = tmp_path / "out.csv"
    export_range(_range_entries(), date(2026, 3, 1), date(2026, 3, 31), str(out),
                 kind="csv", include_pay=True, pay_rate=20.0)
    raw = out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert raw.decode("utf-8-sig").split("\r\n") == [
        "Date;Shift;Start;End;Hours;Earnings;Minutes",
        "2.3.2026;Support;09:00;16:30;7,50;150,00;450",
        "31.3.2026;Sales;08:00;;;;",
        "31.3.2026;Sales;22:00;02:15;4,25;85,00;255",
        "",
    ]


def test_csv_without_pay_has_no_earnings(tmp_path):
    from excel_export import export_csv
    out = tmp_path / "out.csv"
    export_csv(_range_entries()[:1], str(out))
    assert out.read_text(encoding="utf-8-sig").splitlines() == [
        "Date;Shift;Start;End;Hours;Minutes", "28.2.2026;Sales;09:00;17:00;8,00;480"]


def test_xlsx_range_is_a_simple_sheet_of_the_range(tmp_path):
    from datetime import date
    from excel_export import export_range
    out = tmp_path / "out.xlsx"
    export_range(_range_entries(), date(2026, 2, 28), date(2026, 3, 2), str(out), kind="xlsx")
    wb = load_workbook(str(out))
    ws = wb.active
    assert wb.properties.title == "Hours 28.2.–2.3.2026"
    assert [ws[f"B{r}"].value for r in (2, 3, 4)] == ["Sales", "Support", None]


def _full_dates(ws) -> list[str]:
    return [ws[f"A{r}"].value for r in range(13, ws.max_row + 1)
            if isinstance(ws[f"A{r}"].value, str) and ws[f"A{r}"].value[:3].isalpha()]


@pytest.mark.parametrize("year, month, days", [
    # 29-31 Dec 2025 are ISO week 1 of 2026
    (2025, 12, ["2025-12-01", "2025-12-15", "2025-12-30"]),
    # 1-3 Jan 2027 are ISO week 53 of 2026
    (2027, 1, ["2027-01-01", "2027-01-04", "2027-01-20"]),
])
def test_full_weeks_in_date_order_at_year_end(tmp_path, year, month, days):
    from datetime import date
    entries = [WorkEntry(id=str(i), date=d, job_shift="Sales", time_in="09:00", time_out="17:00")
               for i, d in enumerate(reversed(days))]
    out = tmp_path / "out.xlsx"
    export_month(entries, year, month, str(out), fmt="Full")
    ws = load_workbook(str(out)).active
    assert _full_dates(ws) == [date.fromisoformat(d).strftime("%a %d %b %Y") for d in days]


# ── a time or date nobody can read (a hand-edited data.json) ─────────────────

NOTE_ONE = ("Could not read the times on 11.5.2026. That shift is in the file as text "
            "and counts as 0 hours.")


def _odd_entries(t_in="9x", t_out="17:00"):
    good, odd = _sample_entries()
    odd.time_in, odd.time_out = t_in, t_out
    odd.break_minutes = 30
    return [good, odd]


def test_simple_keeps_an_unreadable_time_as_text(tmp_path):
    out = tmp_path / "out.xlsx"
    note = export_month(_odd_entries(), 2026, 5, str(out), fmt="Simple", include_pay=True,
                        pay_rate=10.0)
    assert note == NOTE_ONE
    ws = load_workbook(str(out)).active
    assert (ws["C3"].value, ws["C3"].data_type) == ("9x", "s")
    assert ws["D3"].value.hour == 17 and _minutes(ws["E3"].value) == 0
    assert _minutes(ws["G2"].value) == 8 * 60          # the week before it
    assert _minutes(ws["G6"].value) == 8 * 60 and ws["H9"].value == pytest.approx(80)


def test_full_keeps_an_unreadable_time_as_text(tmp_path):
    out = tmp_path / "out.xlsx"
    note = export_month(_odd_entries("09:00", "=5pm"), 2026, 5, str(out), fmt="Full", pay_rate=10.0)
    assert note == NOTE_ONE
    ws = load_workbook(str(out)).active
    row = next(r for r in range(13, 30) if ws[f"B{r}"].value == "Support")
    assert (ws[f"D{row}"].value, ws[f"D{row}"].data_type) == ("=5pm", "s")
    assert _minutes(ws[f"E{row}"].value) == 0
    subtotal = next(r for r in range(13, 40) if ws[f"D{r}"].value == "SUB-TOTAL")
    assert ws[f"E{subtotal}"].value == pytest.approx(80)


@pytest.mark.parametrize("kind", ["xlsx", "csv"])
def test_a_range_keeps_an_unreadable_time_as_text(tmp_path, kind):
    from datetime import date
    from excel_export import export_range
    out = tmp_path / f"out.{kind}"
    note = export_range(_odd_entries("=9x"), date(2026, 5, 1), date(2026, 5, 31), str(out),
                        kind=kind, include_pay=True, pay_rate=10.0)
    assert note == NOTE_ONE
    if kind == "csv":
        rows = out.read_text(encoding="utf-8-sig").splitlines()
        assert rows[2] == "11.5.2026;Support;'=9x;17:00;0,00;0,00;0"
    else:
        assert load_workbook(str(out)).active["C3"].value == "=9x"


@pytest.mark.parametrize("fmt", ["Simple", "Full"])
def test_an_unreadable_date_is_written_as_text(tmp_path, fmt):
    entries = [*_sample_entries(),
               WorkEntry(id="3", date="2026-05-99", job_shift="Sales", time_in="09:00",
                         time_out="10:00"),
               WorkEntry(id="4", date="2026-05-99", job_shift="Sales", time_in=9, time_out="\x01")]
    out = tmp_path / "out.xlsx"
    note = export_month(entries, 2026, 5, str(out), fmt=fmt)
    assert note.splitlines() == [
        "Could not read the times on 2026-05-99. That shift is in the file as text "
        "and counts as 0 hours.",
        "Could not read the date 2026-05-99. It is in the file as text."]
    column = [c.value for c in load_workbook(str(out)).active["A"]]
    assert column.count("2026-05-99") == 2


def test_the_note_names_every_date_once():
    from excel_export import _unread_note
    entries = [WorkEntry(id=str(i), date=d, job_shift="Sales", time_in=t, time_out="")
               for i, (d, t) in enumerate([("2026-05-12", "9x"), ("2026-05-11", "x"),
                                           ("2026-05-12", "y"), ("2026-05-13", "09:00")])]
    # a shift is named once, for its worst fault: 11.5. and 12.5. have no end either
    assert _unread_note(entries) == (
        "Could not read the times on 11.5.2026, 12.5.2026. Those shifts are in the file "
        "as text and count as 0 hours.\n"
        "The shift on 13.5.2026 has no end time, so it counts as 0 hours.")
    assert _unread_note(_sample_entries()) == _unread_note([]) == ""


# ── shifts with no end ───────────────────────────────────────────────────────

@pytest.mark.parametrize("fmt", ["Simple", "Full"])
def test_a_month_export_names_the_open_shift(tmp_path, fmt):
    entries = [*_sample_entries(),
               WorkEntry(id="3", date="2026-05-12", job_shift="Sales", time_in="09:00",
                         time_out="")]
    out = tmp_path / "out.xlsx"
    assert export_month(entries, 2026, 5, str(out), fmt=fmt) == (
        "The shift on 12.5.2026 has no end time, so it counts as 0 hours.")
    assert out.exists()
    assert export_month(entries[:2], 2026, 5, str(out), fmt=fmt) == ""


def test_a_csv_export_names_the_open_shifts(tmp_path):
    from datetime import date
    from excel_export import export_range
    out = tmp_path / "out.csv"
    entries = [WorkEntry(id=str(i), date=d, job_shift="Sales", time_in=t, time_out="")
               for i, (d, t) in enumerate([("2026-05-12", "09:00"), ("2026-05-12", "18:00"),
                                           ("2026-05-03", "09:00")])]
    note = export_range(entries, date(2026, 5, 1), date(2026, 5, 31), str(out), kind="csv")
    assert note == ("The shifts on 3.5.2026, 12.5.2026 have no end time, "
                    "so they count as 0 hours.")
    assert len(out.read_text(encoding="utf-8-sig").splitlines()) == 4


def test_the_open_shift_note_names_ten_dates():
    from excel_export import _unread_note
    entries = [WorkEntry(id=str(d), date=f"2026-05-{d:02d}", job_shift="", time_in="09:00",
                         time_out="") for d in range(1, 13)]
    assert "9.5.2026, 10.5.2026, … have" in _unread_note(entries)
    assert "10.5.2026 have" in _unread_note(entries[:10])


def _minutes(v) -> int:
    """An [H]:MM cell as openpyxl reads it back: 0 is a time, others a timedelta."""
    if isinstance(v, timedelta):
        return round(v.total_seconds() / 60)
    return v.hour * 60 + v.minute if hasattr(v, "hour") else round(v * 24 * 60)


def test_csv_shift_name_is_never_a_formula(tmp_path):
    from excel_export import export_csv
    out = tmp_path / "out.csv"
    export_csv([WorkEntry(id=str(i), date=f"2026-05-0{i}", job_shift=job,
                          time_in="09:00", time_out="17:00")
                for i, job in enumerate(["=Boss", "+Extra", "Sales"], 1)], str(out))
    rows = out.read_text(encoding="utf-8-sig").splitlines()[1:]
    assert [r.split(";")[1] for r in rows] == ["'=Boss", "'+Extra", "Sales"]


def test_csv_earnings_round_a_half_cent_up(tmp_path):
    from excel_export import export_csv
    out = tmp_path / "out.csv"
    # 7.25 h at 20.50 = 148.625
    export_csv([WorkEntry(id="1", date="2026-05-10", job_shift="Sales",
                          time_in="08:00", time_out="15:15")], str(out), True, 20.5)
    assert out.read_text(encoding="utf-8-sig").splitlines()[1].endswith(";7,25;148,63;435")


RULES = [{"name": "Evening", "days": [0, 1, 2, 3, 4], "from": "18:00", "to": "22:00",
          "unit": "eur", "amount": 1.5, "since": "2026-01-01", "until": None}]
RATES = [{"from": "2000-01-01", "rate": 20.0}, {"from": "2026-05-12", "rate": 22.0}]


def _csv_columns(path) -> dict[str, list[str]]:
    import csv
    with open(path, encoding="utf-8-sig", newline="") as f:
        head, *rows = csv.reader(f, delimiter=";")
    return {name: [r[i] for r in rows] for i, name in enumerate(head)}


def test_csv_hours_have_the_decimals_they_need(tmp_path):
    from excel_export import export_csv
    out = tmp_path / "out.csv"
    ends = ["08:20", "08:20", "08:20", "15:30", ""]
    export_csv([WorkEntry(id=str(i), date=f"2026-05-0{i}", job_shift="Sales",
                          time_in="08:00", time_out=end) for i, end in enumerate(ends, 1)],
               str(out), True, 20.0)
    cols = _csv_columns(out)
    assert cols["Hours"] == ["0,3333", "0,3333", "0,3333", "7,50", ""]
    assert cols["Minutes"] == ["20", "20", "20", "450", ""]
    # one hour at 20.00 in three rows: a cent moves, none is lost
    assert cols["Earnings"] == ["6,67", "6,66", "6,67", "150,00", ""]


def test_csv_columns_add_up_to_the_apps_totals(tmp_path):
    from excel_export import _earned, export_csv
    from utils import PayRates, net_minutes, round_money
    rates = PayRates([{"from": "2000-01-01", "rate": 13.37}, {"from": "2026-05-15", "rate": 14.05}], RULES)
    entries = [WorkEntry(id=str(d), date=f"2026-05-{d:02d}", job_shift="Sales",
                         time_in=f"14:{d:02d}", time_out=f"2{d % 4}:{59 - d}",
                         break_minutes=d % 7) for d in range(1, 30)]
    out = tmp_path / "out.csv"
    export_csv(entries, str(out), True, rates)
    cols = _csv_columns(out)
    cents = sum(round(float(v.replace(",", ".")) * 100) for v in cols["Earnings"])
    assert cents == round(round_money(_earned(entries, rates)) * 100)
    assert sum(map(int, cols["Minutes"])) == sum(net_minutes(e) for e in entries)


# ── supplements and printing ─────────────────────────────────────────────────

def _evenings():
    # 11.5. and 12.5.2026 are Monday and Tuesday
    return [WorkEntry(id=str(i), date=f"2026-05-{d}", job_shift="Sales", time_in="14:00",
                      time_out="20:00", note="late") for i, d in enumerate((11, 12))]


def _labelled(ws, label, column):
    rows = [c.row for row in ws for c in row if c.value == label]
    return [(r, ws[f"{column}{r}"].value) for r in rows]


def test_simple_names_the_supplements(tmp_path, tmp_storage):
    from import_excel import import_from_file
    from storage import load_month
    from utils import PayRates
    out = str(tmp_path / "out.xlsx")
    export_month(_evenings(), 2026, 5, out, include_pay=True, pay_rate=PayRates(RATES, RULES))
    ws = load_workbook(out).active
    [(row, value)] = _labelled(ws, "Supplements", "H")
    assert value == 6.0 and ws[f"G{row}"].font.bold      # 2 + 2 hours at 1.50
    assert ws[f"H{row}"].number_format == ws[f"H{row + 1}"].number_format
    assert ws[f"G{row - 1}"].value == "From 12.5.2026"
    assert _labelled(ws, "Earned", "H") == [(row + 1, 258.0)]
    assert [ws.cell(row, col).value for col in (1, 2, 3)] == [None] * 3
    # and the next import sees the shifts only
    report = {}
    assert import_from_file(out, report) == (2, 0)
    assert report["bad_starts"] == report["bad_ends"] == []
    assert [(e.job_shift, e.time_in, e.time_out) for e in load_month(2026, 5)] == [
        ("Sales", "14:00", "20:00")] * 2
    # without pay, or with no rule that applies, there is no such row
    export_month(_evenings(), 2026, 5, out, pay_rate=PayRates(RATES, RULES))
    assert _labelled(load_workbook(out).active, "Supplements", "H") == []
    export_month(_evenings(), 2026, 5, out, include_pay=True, pay_rate=PayRates(RATES))
    ws = load_workbook(out).active
    assert _labelled(ws, "Supplements", "H") == []
    assert _labelled(ws, "Earned", "H") == [(row, 252.0)]


def test_full_names_the_supplements(tmp_path, tmp_storage):
    from import_excel import import_from_file
    from utils import PayRates
    plain, out = str(tmp_path / "plain.xlsx"), str(tmp_path / "out.xlsx")
    export_month(_evenings(), 2026, 5, plain, fmt="Full", pay_rate=PayRates(RATES))
    export_month(_evenings(), 2026, 5, out, fmt="Full", pay_rate=PayRates(RATES, RULES))
    before, ws = load_workbook(plain).active, load_workbook(out).active
    assert _labelled(before, "SUPPLEMENTS", "E") == []
    [(row, value)] = _labelled(ws, "SUPPLEMENTS", "E")
    assert value == 6.0
    assert ws[f"E{row}"].number_format == ws[f"E{row + 1}"].number_format
    # SUB-TOTAL keeps its cell
    assert _labelled(before, "SUB-TOTAL", "E") == [(row + 1, 252.0)]
    assert _labelled(ws, "SUB-TOTAL", "E") == [(row + 1, 258.0)]
    assert import_from_file(out) == (2, 0)


@pytest.mark.parametrize("fmt, note, orientation, rows", [
    ("Simple", "", "portrait", "$1:$1"),
    ("Simple", "late", "landscape", "$1:$1"),
    ("Full", "", "landscape", "$11:$11"),
])
def test_sheets_print_on_a4(tmp_path, fmt, note, orientation, rows):
    entries = _sample_entries()
    entries[0].note = note
    out = tmp_path / "out.xlsx"
    export_month(entries, 2026, 5, str(out), fmt=fmt)
    ws = load_workbook(str(out)).active
    page = ws.page_setup
    assert ws.sheet_properties.pageSetUpPr.fitToPage is True
    assert (int(page.paperSize), page.fitToWidth, page.fitToHeight) == (9, 1, 0)
    assert page.orientation == orientation and ws.print_title_rows == rows
    margins = ws.page_margins
    assert {margins.left, margins.right, margins.top, margins.bottom} == {0.5}
    assert ws.print_options.horizontalCentered is True
    assert ws.oddFooter.center.text == "&P / &N"
