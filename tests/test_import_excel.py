"""Tests for import_excel — both formats, dedup, edge cases."""
import os

import pytest
from datetime import datetime, time as dt_time, timedelta
from openpyxl import Workbook

import storage
from import_excel import import_from_file, _normalise_date, _normalise_time


# ── _normalise_time ───────────────────────────────────────────────────────────

def test_normalise_time_object():
    assert _normalise_time(dt_time(9, 30)) == "09:30"


def test_normalise_datetime_object():
    assert _normalise_time(datetime(2026, 5, 10, 17, 0)) == "17:00"


def test_normalise_float():
    # 9.30 means 09:30 in Finnish spreadsheet convention
    assert _normalise_time(9.30) == "09:30"


def test_normalise_float_string():
    assert _normalise_time("16.45") == "16:45"


def test_normalise_none():
    assert _normalise_time(None) is None


def test_normalise_invalid_string():
    assert _normalise_time("abc") is None


# ── import helpers ────────────────────────────────────────────────────────────

def _make_simple_xlsx(path, rows):
    """Create a Simple-format xlsx: date | time_in | time_out."""
    wb = Workbook(); ws = wb.active
    for date, t_in, t_out in rows:
        ws.append([date, t_in, t_out])
    wb.save(path)


def _make_eas_xlsx(path, rows):
    """Create an EAS-format xlsx: date | job_shift | time_in | time_out."""
    wb = Workbook(); ws = wb.active
    for date, shift, t_in, t_out in rows:
        ws.append([date, shift, t_in, t_out])
    wb.save(path)


# ── Simple format ─────────────────────────────────────────────────────────────

def test_import_simple_one_row(tmp_path, tmp_storage):
    p = str(tmp_path / "t.xlsx")
    _make_simple_xlsx(p, [(datetime(2026, 5, 10), dt_time(9, 0), dt_time(17, 0))])
    imported, skipped = import_from_file(p)
    assert imported == 1
    assert skipped == 0


def test_import_simple_multiple_rows(tmp_path, tmp_storage):
    p = str(tmp_path / "t.xlsx")
    _make_simple_xlsx(p, [
        (datetime(2026, 5, 10), dt_time(9, 0), dt_time(17, 0)),
        (datetime(2026, 5, 11), dt_time(8, 0), dt_time(16, 0)),
    ])
    imported, skipped = import_from_file(p)
    assert imported == 2
    assert skipped == 0


def test_import_simple_entry_saved(tmp_path, tmp_storage):
    p = str(tmp_path / "t.xlsx")
    _make_simple_xlsx(p, [(datetime(2026, 5, 10), dt_time(9, 0), dt_time(17, 0))])
    import_from_file(p)
    entries = storage.load_month(2026, 5)
    assert len(entries) == 1
    assert entries[0].time_in  == "09:00"
    assert entries[0].time_out == "17:00"


# ── EAS format ────────────────────────────────────────────────────────────────

def test_import_eas_preserves_shift(tmp_path, tmp_storage):
    p = str(tmp_path / "t.xlsx")
    _make_eas_xlsx(p, [
        (datetime(2026, 5, 10), "Sales", dt_time(9, 0), dt_time(17, 0)),
    ])
    import_from_file(p)
    entries = storage.load_month(2026, 5)
    assert entries[0].job_shift == "Sales"


def test_import_cleans_shift_names(tmp_path, tmp_storage):
    # Alt+Enter line breaks, tabs and over-long cells would give entries
    # whose job the app refuses when starting a shift or saving an edit
    p = str(tmp_path / "t.xlsx")
    _make_eas_xlsx(p, [
        (datetime(2026, 5, 10), "Night\nshift", dt_time(9, 0), dt_time(17, 0)),
        (datetime(2026, 5, 11), " Front\tdesk ", dt_time(9, 0), dt_time(17, 0)),
        (datetime(2026, 5, 12), "x" * (storage.JOB_SHIFT_MAX + 20), dt_time(9, 0),
         dt_time(17, 0)),
    ])
    assert import_from_file(p) == (3, 0)
    names = [e.job_shift for e in storage.load_month(2026, 5)]
    assert names[:2] == ["Night shift", "Front desk"]
    assert len(names[2]) == storage.JOB_SHIFT_MAX
    for name in names:
        assert storage.clean_job_shift(name) == name


def test_import_eas_multiple_shifts(tmp_path, tmp_storage):
    p = str(tmp_path / "t.xlsx")
    _make_eas_xlsx(p, [
        (datetime(2026, 5, 10), "Sales",   dt_time(9,  0), dt_time(17, 0)),
        (datetime(2026, 5, 11), "Support", dt_time(10, 0), dt_time(18, 0)),
    ])
    imported, _ = import_from_file(p)
    assert imported == 2
    entries = storage.load_month(2026, 5)
    shifts = {e.job_shift for e in entries}
    assert shifts == {"Sales", "Support"}


# ── Duplicate detection ───────────────────────────────────────────────────────

def test_duplicate_on_second_import(tmp_path, tmp_storage):
    p = str(tmp_path / "t.xlsx")
    _make_simple_xlsx(p, [(datetime(2026, 5, 10), dt_time(9, 0), dt_time(17, 0))])
    import_from_file(p)
    imported, skipped = import_from_file(p)
    assert imported == 0
    assert skipped == 1


def test_no_duplicate_different_time(tmp_path, tmp_storage):
    p1 = str(tmp_path / "a.xlsx")
    p2 = str(tmp_path / "b.xlsx")
    _make_simple_xlsx(p1, [(datetime(2026, 5, 10), dt_time(9, 0), dt_time(17, 0))])
    _make_simple_xlsx(p2, [(datetime(2026, 5, 10), dt_time(10, 0), dt_time(18, 0))])
    import_from_file(p1)
    imported, skipped = import_from_file(p2)
    assert imported == 1
    assert skipped == 0


# ── Edge cases ────────────────────────────────────────────────────────────────

def test_missing_time_in_skipped(tmp_path, tmp_storage):
    """Rows with no time_in must be skipped without crashing."""
    wb = Workbook(); ws = wb.active
    ws.append([datetime(2026, 5, 10), None, None])   # no times
    p = str(tmp_path / "t.xlsx")
    wb.save(p)
    imported, _ = import_from_file(p)
    assert imported == 0


def test_non_date_rows_ignored(tmp_path, tmp_storage):
    """Header rows and text rows must not crash the importer."""
    wb = Workbook(); ws = wb.active
    ws.append(["Date", "Time In", "Time Out"])          # header row
    ws.append([datetime(2026, 5, 10), dt_time(9, 0), dt_time(17, 0)])
    p = str(tmp_path / "t.xlsx")
    wb.save(p)
    imported, _ = import_from_file(p)
    assert imported == 1


# ── default shift (2.1.4: no hard-coded GPSR) ────────────────────────────────

def test_import_simple_uses_default_shift(tmp_path, tmp_storage):
    storage.set_default_job_shift("Training")
    p = str(tmp_path / "t.xlsx")
    _make_simple_xlsx(p, [(datetime(2026, 5, 10), dt_time(9, 0), dt_time(17, 0))])
    import_from_file(p)
    assert storage.load_month(2026, 5)[0].job_shift == "Training"


def test_import_eas_empty_shift_uses_default(tmp_path, tmp_storage):
    p = str(tmp_path / "t.xlsx")
    _make_eas_xlsx(p, [
        (datetime(2026, 5, 10), None,   dt_time(9, 0),  dt_time(17, 0)),
        (datetime(2026, 5, 11), "None", dt_time(10, 0), dt_time(18, 0)),
    ])
    import_from_file(p)
    assert {e.job_shift for e in storage.load_month(2026, 5)} == {"Sales"}


# ── one save, with a pre-import copy ──────────────────────────────────────────

def _rows(n):
    return [(datetime(2026, 5, d), dt_time(9, 0), dt_time(17, 0)) for d in range(1, n + 1)]


def _backup_dir():
    return os.path.join(os.path.dirname(storage.DATA_FILE), "backups")


def _pre_import_copies():
    if not os.path.isdir(_backup_dir()):
        return []
    return sorted(f for f in os.listdir(_backup_dir()) if f.startswith("pre-import-"))


def test_import_writes_once(tmp_path, tmp_storage, monkeypatch):
    storage.set_default_job_shift("Sales")
    saves = []
    real = storage._save_raw
    monkeypatch.setattr(storage, "_save_raw", lambda d: (saves.append(1), real(d)))
    p = str(tmp_path / "t.xlsx")
    _make_simple_xlsx(p, _rows(5))
    assert import_from_file(p) == (5, 0)
    assert len(saves) == 1
    assert len(storage.load_month(2026, 5)) == 5


def test_import_keeps_a_pre_import_copy(tmp_path, tmp_storage):
    storage.set_default_job_shift("Sales")
    with open(storage.DATA_FILE, "rb") as f:
        before = f.read()
    p = str(tmp_path / "t.xlsx")
    _make_simple_xlsx(p, _rows(2))
    import_from_file(p)
    copies = _pre_import_copies()
    assert len(copies) == 1
    with open(os.path.join(_backup_dir(), copies[0]), "rb") as f:
        assert f.read() == before
    # never mistaken for a daily snapshot by recovery
    assert all("pre-import-" not in c for c in storage._backup_candidates())


def test_import_of_only_duplicates_takes_no_copy(tmp_path, tmp_storage):
    p = str(tmp_path / "t.xlsx")
    _make_simple_xlsx(p, _rows(1))
    import_from_file(p)
    n = len(_pre_import_copies())
    assert import_from_file(p) == (0, 1)
    assert len(_pre_import_copies()) == n


def test_pre_import_copies_are_pruned(tmp_storage):
    storage.set_default_job_shift("Sales")
    os.makedirs(_backup_dir(), exist_ok=True)
    for i in range(7):
        open(os.path.join(_backup_dir(), f"pre-import-2026010{i}-000000.json"), "w").close()
    open(os.path.join(_backup_dir(), "data-2026-01-01.json"), "w").close()
    storage.pre_import_snapshot()
    copies = _pre_import_copies()
    assert len(copies) == storage._PRE_IMPORT_KEEP
    assert "pre-import-20260100-000000.json" not in copies
    assert os.path.exists(os.path.join(_backup_dir(), "data-2026-01-01.json"))


def test_failed_pre_import_copy_writes_nothing(tmp_path, tmp_storage, monkeypatch):
    storage.set_default_job_shift("Sales")
    with open(storage.DATA_FILE, "rb") as f:
        before = f.read()

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(storage.shutil, "copy2", boom)
    p = str(tmp_path / "t.xlsx")
    _make_simple_xlsx(p, _rows(3))
    with pytest.raises(OSError):
        import_from_file(p)
    with open(storage.DATA_FILE, "rb") as f:
        assert f.read() == before
    assert storage.load_month(2026, 5) == []


# ── loose times and dates (text times, decimals, fractions) ─────────────────

@pytest.mark.parametrize("raw, want", [
    ("8:30", "08:30"), ("16:45", "16:45"), (" 9.30 ", "09:30"), ("9,30", "09:30"),
    ("930", "09:30"), ("1345", "13:45"), (930, "09:30"), (17, "17:00"),
    (0.6875, "16:30"), (0.5, "12:00"), (timedelta(hours=7, minutes=15), "07:15"),
])
def test_normalise_loose_times(raw, want):
    assert _normalise_time(raw) == want


@pytest.mark.parametrize("raw", [8.75, 25.5, -3, "25:00", "9:75", "", True,
                                 timedelta(hours=30)])
def test_normalise_rejects_invalid_times(raw):
    """Never clamp into a wrong time (8.75 used to become 08:59, 25.5 25:50)."""
    assert _normalise_time(raw) is None


def test_import_text_times_and_dates(tmp_path, tmp_storage):
    p = str(tmp_path / "t.xlsx")
    _make_eas_xlsx(p, [
        ("2.3.2026", "Sales", "8:30", "16:45"),
        ("2026-03-03", "Support", "9.15", "17.00"),
        ("Wed 04 Mar 2026", "Sales", 0.375, 0.6875),
    ])
    imported, _ = import_from_file(p)
    assert imported == 3
    got = sorted((e.date, e.job_shift, e.time_in, e.time_out)
                 for e in storage.load_month(2026, 3))
    assert got == [("2026-03-02", "Sales", "08:30", "16:45"),
                   ("2026-03-03", "Support", "09:15", "17:00"),
                   ("2026-03-04", "Sales", "09:00", "16:30")]


def test_import_simple_text_times(tmp_path, tmp_storage):
    p = str(tmp_path / "t.xlsx")
    _make_simple_xlsx(p, [(datetime(2026, 5, 10), "8:30", "16:00")])
    import_from_file(p)
    e = storage.load_month(2026, 5)[0]
    assert (e.job_shift, e.time_in, e.time_out) == ("Sales", "08:30", "16:00")


def test_import_never_stores_invalid_times(tmp_path, tmp_storage):
    p = str(tmp_path / "t.xlsx")
    _make_eas_xlsx(p, [(datetime(2026, 5, 10), "Sales", 25.5, -3),
                       (datetime(2026, 5, 11), "Sales", 9, 26)])
    report = {}
    imported, _ = import_from_file(p, report)
    assert imported == 1
    e = storage.load_month(2026, 5)[0]
    assert (e.date, e.time_in, e.time_out) == ("2026-05-11", "09:00", "")
    assert report == {"dated_rows": 2, "unreadable": 1, "bad_starts": ["1"],
                      "bad_ends": ["2"], "bad_breaks": [], "ids": [e.id]}


def test_two_digit_year(tmp_path, tmp_storage):
    p = str(tmp_path / "t.xlsx")
    _make_eas_xlsx(p, [("2.6.26", "Sales", "8:30", "16:45")])
    assert import_from_file(p, {}) == (1, 0)
    assert storage.load_month(2026, 6)[0].date == "2026-06-02"
    for raw in ("2.6", "2.6.6", "2.6.026", "n. 2.6.26", "2.6.26 ma"):
        assert _normalise_date(raw) is None


def test_yearless_text_dates_are_not_guessed(tmp_path, tmp_storage):
    p = str(tmp_path / "t.xlsx")
    _make_eas_xlsx(p, [("2.3", "Sales", "8:30", "16:45")])
    report = {}
    assert import_from_file(p, report) == (0, 0)
    assert report == {"dated_rows": 0, "unreadable": 0, "bad_starts": [], "bad_ends": [],
                      "bad_breaks": [], "ids": []}


# ── round trip: the app's own exports import back unchanged ─────────────────

_ROUND_TRIP = [
    ("2026-05-04", "Support", "09:00", "17:00"),
    ("2026-05-04", "Sales", "18:00", "20:30"),
    ("2026-05-12", "Training", "22:00", "06:00"),
    ("2026-05-31", "Support", "08:15", ""),
]


@pytest.mark.parametrize("fmt", ["Simple", "Full"])
def test_reimport_own_export(tmp_path, tmp_storage, fmt):
    from excel_export import export_month
    entries = [storage.WorkEntry(id=str(i), date=d, job_shift=js, time_in=a, time_out=b)
               for i, (d, js, a, b) in enumerate(_ROUND_TRIP)]
    p = str(tmp_path / f"{fmt}.xlsx")
    export_month(entries, 2026, 5, p, fmt=fmt, include_pay=True)
    imported, skipped = import_from_file(p)
    assert (imported, skipped) == (len(_ROUND_TRIP), 0)
    got = sorted((e.date, e.job_shift, e.time_in, e.time_out)
                 for e in storage.load_month(2026, 5))
    assert got == sorted(_ROUND_TRIP)
    # and a second import finds them all as duplicates
    assert import_from_file(p) == (0, len(_ROUND_TRIP))


# ── which column is the start: shifts called "8", sheets with no headings ─────

def _sheet(tmp_path, *rows):
    wb = Workbook()
    for row in rows:
        wb.active.append(row)
    p = str(tmp_path / "t.xlsx")
    wb.save(p)
    return p


def _stored():
    return [(e.date, e.job_shift, e.time_in, e.time_out) for e in storage.load_month(2026, 5)]


@pytest.mark.parametrize("fmt", ["Simple", "Full"])
@pytest.mark.parametrize("name", ["8", "12", "0800"])
def test_a_shift_called_a_number_survives_export_and_import(tmp_path, tmp_storage, fmt, name):
    from excel_export import export_month
    rows = [("2026-05-01", name, "09:00", "17:00"), ("2026-05-02", name, "22:00", "06:00"),
            ("2026-05-12", "Sales", "08:15", "16:00")]
    p = str(tmp_path / f"{fmt}.xlsx")
    export_month([storage.WorkEntry(id=str(i), date=d, job_shift=j, time_in=a, time_out=b)
                  for i, (d, j, a, b) in enumerate(rows)], 2026, 5, p, fmt=fmt)
    assert import_from_file(p) == (3, 0)
    assert _stored() == rows


@pytest.mark.parametrize("start, end", [(dt_time(8, 0), dt_time(16, 30)), ("8:00", "16:30"),
                                        ("8", "16.30"), (8, 16.30)])
def test_times_with_no_headings_stay_times(tmp_path, tmp_storage, start, end):
    p = _sheet(tmp_path, *[(datetime(2026, 5, d), start, end) for d in (4, 5)])
    assert import_from_file(p) == (2, 0)
    assert _stored() == [(f"2026-05-0{d}", "Sales", "08:00", "16:30") for d in (4, 5)]


@pytest.mark.parametrize("start", [dt_time(8, 0), 8, "8"])
def test_a_total_beside_the_times_is_no_end(tmp_path, tmp_storage, start):
    p = _sheet(tmp_path, (datetime(2026, 5, 4), start, dt_time(16, 30), dt_time(8, 30)),
               (datetime(2026, 5, 5), start, dt_time(2, 0), dt_time(18, 0)))
    assert import_from_file(p) == (2, 0)
    assert [r[2:] for r in _stored()] == [("08:00", "16:30"), ("08:00", "02:00")]


@pytest.mark.parametrize("name", [8, "8", "0800"])
def test_a_number_before_two_times_is_the_shift(tmp_path, tmp_storage, name):
    p = _sheet(tmp_path, (datetime(2026, 5, 4), name, dt_time(9, 0), dt_time(17, 0)))
    assert import_from_file(p) == (1, 0)
    assert _stored() == [("2026-05-04", str(name), "09:00", "17:00")]


def test_an_export_from_before_the_shift_column(tmp_path, tmp_storage):
    p = _sheet(tmp_path, ("PVM", "Start", "End", "Total (h)"),
               (datetime(2026, 5, 4), dt_time(9, 0), dt_time(17, 0), dt_time(8, 0)),
               (datetime(2026, 5, 5), dt_time(9, 0), "In progress"))
    assert import_from_file(p) == (2, 0)
    assert _stored() == [("2026-05-04", "Sales", "09:00", "17:00"),
                         ("2026-05-05", "Sales", "09:00", "")]


@pytest.mark.parametrize("heading, shift, start", [
    (" Työ /  Vuoro ", "8", "09:00"), ("VUORO", "8", "09:00"), ("Aloitus", "Sales", "08:00")])
def test_the_heading_of_column_b_decides(tmp_path, tmp_storage, heading, shift, start):
    # the last column repeats the text, and column B still counts
    p = _sheet(tmp_path, ("My hours",), ("Pvm", heading, "x", "y", heading),
               (datetime(2026, 5, 4), "8", dt_time(9, 0), dt_time(17, 0)))
    assert import_from_file(p) == (1, 0)
    assert _stored()[0][1:3] == (shift, start)


def test_one_unreadable_start_does_not_flip_the_layout(tmp_path, tmp_storage):
    p = _sheet(tmp_path, (datetime(2026, 5, 4), "sick", dt_time(17, 0)),
               (datetime(2026, 5, 5), dt_time(9, 0), dt_time(17, 0)),
               (datetime(2026, 5, 6), dt_time(9, 0), dt_time(16, 0)))
    report = {}
    assert import_from_file(p, report) == (2, 0)
    assert report["bad_starts"] == ["1"]
    assert [r[2:] for r in _stored()] == [("09:00", "17:00"), ("09:00", "16:00")]


def test_blank_shift_cells_tell_the_layout(tmp_path, tmp_storage):
    rows = [(datetime(2026, 5, d), None, dt_time(8, 0), dt_time(16, 0)) for d in range(1, 11)]
    p = _sheet(tmp_path, ("Date", "Project", "From", "To"), *rows,
               (datetime(2026, 5, 11), "2", "8:00", "16:00"))
    assert import_from_file(p) == (11, 0)
    assert {r[2:] for r in _stored()} == {("08:00", "16:00")}


@pytest.mark.parametrize("text", [True, False])
def test_numbers_do_not_outvote_a_named_shift(tmp_path, tmp_storage, text):
    eight, nine, end = ("8:00", "9:00", "16:00") if text else (dt_time(8, 0), dt_time(9, 0), None)
    p = _sheet(tmp_path, ("Date", "Site", "From", "To"),
               (datetime(2026, 5, 1), "Sales", eight, "16:00"),
               (datetime(2026, 5, 2), "8", eight, end), (datetime(2026, 5, 3), "12", nine, end))
    assert import_from_file(p) == (3, 0)
    assert [r[1:3] for r in _stored()] == [("Sales", "08:00"), ("8", "08:00"), ("12", "09:00")]


@pytest.mark.parametrize("heads", [("Start time", "End time"), ("From", "To")])
@pytest.mark.parametrize("last, minutes", [(("Break", dt_time(0, 30)), 30), (("Hours", dt_time(8, 0)), None)])
def test_a_whole_hour_start_beside_a_break_or_the_hours(tmp_path, tmp_storage, heads, last, minutes):
    p = _sheet(tmp_path, ("Date", *heads, last[0]),
               (datetime(2026, 5, 4), 8, dt_time(16, 30), last[1]),
               (datetime(2026, 5, 5), dt_time(7, 30), dt_time(16, 0), last[1]))
    assert import_from_file(p) == (2, 0)
    assert [r[1:] for r in _stored()] == [("Sales", "08:00", "16:30"), ("Sales", "07:30", "16:00")]
    if minutes:
        assert {e.break_minutes for e in storage.load_all_entries()} == {minutes}


@pytest.mark.parametrize("last", [dt_time(0, 30), None, dt_time(8, 0)])
def test_a_shift_heading_over_both_times(tmp_path, tmp_storage, last):
    p = _sheet(tmp_path, ("Päivä", "Työvuoro", None, "Tauko"),
               (datetime(2026, 5, 4), dt_time(8, 0), dt_time(16, 0), last))
    assert import_from_file(p) == (1, 0)
    assert _stored() == [("2026-05-04", "Sales", "08:00", "16:00")]


@pytest.mark.parametrize("title", ["1.12.26", "1.12.2026"])
def test_a_date_in_the_title_keeps_the_break_and_the_note(tmp_path, tmp_storage, title):
    p = _sheet(tmp_path, (title,), ("Date", "Shift", "In", "Out", "Break", "Note"),
               (datetime(2026, 5, 4), "8", dt_time(8, 0), dt_time(16, 0), dt_time(0, 30), "hi"))
    assert import_from_file(p) == (1, 0)
    e = storage.load_all_entries()[0]
    assert (e.job_shift, e.time_in, e.break_minutes, e.note) == ("8", "08:00", 30, "hi")


@pytest.mark.parametrize("total", [14.0, 8, dt_time(14, 0)])
def test_a_line_of_totals_is_no_shift_left_out(tmp_path, tmp_storage, total):
    report = {}
    p = _sheet(tmp_path, ("Date", "Shift", "In", "Out"),
               (datetime(2026, 5, 4), "Sales", dt_time(8, 0), dt_time(16, 0)),
               (None, None, "Total", total), (None, None, "13;00", dt_time(17, 0)))
    assert import_from_file(p, report) == (1, 0)
    assert report["bad_starts"] == ["4"]


# ── rows it could not read ───────────────────────────────────────────────────

def test_the_report_names_rows_with_bad_times(tmp_path, tmp_storage):
    day = datetime(2026, 5, 4)
    p = _sheet(tmp_path, ("Date", "Shift", "Start", "End"),
               (day, "Sales", dt_time(9, 0), dt_time(12, 0)),
               (None, "Sales", "noon", dt_time(17, 0)),           # row 3: the day above
               (datetime(2026, 5, 5), "Sales", dt_time(9, 0), "late"),
               (datetime(2026, 5, 6), "Sales", dt_time(9, 0), "IN PROGRESS"),
               (datetime(2026, 5, 7), "Sales", dt_time(9, 0), "–"),
               (datetime(2026, 5, 8), "Sales", "?", None),
               (datetime(2026, 5, 9), "Sales", "-", "-"),
               (None, None, "Total", "40 h"))
    report = {}
    assert import_from_file(p, report) == (4, 0)
    assert (report["bad_starts"], report["bad_ends"]) == (["3", "7"], ["4"])
    assert sorted(report["ids"]) == sorted(e.id for e in storage.load_all_entries())
    # again: the same rows are duplicates now, and their ends are old news
    assert import_from_file(p, report) == (0, 4)
    assert (report["bad_ends"], report["ids"]) == ([], [])


@pytest.mark.parametrize("fmt", ["Simple", "Full"])
def test_our_own_open_shift_is_not_a_bad_end(tmp_path, tmp_storage, fmt):
    from excel_export import export_month
    p = str(tmp_path / "t.xlsx")
    export_month([storage.WorkEntry(id="1", date="2026-05-04", job_shift="Sales",
                                    time_in="09:00", time_out="")], 2026, 5, p, fmt=fmt,
                 include_pay=True, pay_rate=20.0)
    report = {}
    assert import_from_file(p, report) == (1, 0)
    assert report["bad_starts"] == report["bad_ends"] == []


@pytest.mark.parametrize("fmt", ["Simple", "Full"])
def test_notes_survive_export_and_import(tmp_path, tmp_storage, fmt):
    from excel_export import export_month
    entries = [storage.WorkEntry(id=str(i), date=f"2026-05-0{i}", job_shift="Sales",
                                 time_in="09:00", time_out="17:00", note=note)
               for i, note in enumerate(["=1+1", "", "Iltavuoro, ei lounasta"], 1)]
    p = str(tmp_path / f"{fmt}.xlsx")
    export_month(entries, 2026, 5, p, fmt=fmt, include_pay=True)
    assert import_from_file(p) == (3, 0)
    assert [e.note for e in storage.load_month(2026, 5)] == ["=1+1", "", "Iltavuoro, ei lounasta"]


def test_a_foreign_note_is_cleaned_not_refused(tmp_path, tmp_storage):
    wb = Workbook()
    ws = wb.active
    ws.append(["Date", "Start", "End", " Notes "])
    for day, note in enumerate(["two\nlines\there", "a\u202eb\x85c", 42, "x" * 300, None], 1):
        ws.append([datetime(2026, 5, day), "09:00", "17:00", note])
    p = str(tmp_path / "t.xlsx")
    wb.save(p)
    assert import_from_file(p) == (5, 0)
    notes = [e.note for e in storage.load_month(2026, 5)]
    assert notes == ["two lines here", "ab c", "42", "x" * storage.NOTE_MAX, ""]
    assert [storage.clean_note(n) for n in notes] == notes
