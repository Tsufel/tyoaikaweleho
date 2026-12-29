import re
import unicodedata
from datetime import datetime, date, time as dt_time, timedelta
from openpyxl import load_workbook

import storage
from i18n import _
from utils import (apply_break_rule, entry_minutes, gross_minutes, parse_date_input,
                   parse_time_input)

# The Full (EAS) export writes column A as text in this format
_EXPORT_DATE_FORMAT = "%a %d %b %Y"
_HAS_YEAR = re.compile(r"\d{4}")
# "30", "30 min", "0,5" or "0,5 h" in a Break cell
_BREAK_TEXT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(min|m|h|t)?\.?")
# "1h 30min", "1 h 30 min", "1h30" (t is the Finnish h)
_BREAK_HOURS_MINUTES = re.compile(r"(\d+)\s*[ht]\.?\s*(\d+)\s*(?:min|m)?\.?")
# "0:30:00"
_BREAK_CLOCK = re.compile(r"(\d+):([0-5]\d):([0-5]\d)")


def _one_line(raw, limit: int) -> str:
    """A shift or note cell as text storage.clean_job_shift and clean_note
    accept: line breaks and tabs (Alt+Enter in Excel) become spaces, other
    control characters are dropped and it's cut to *limit*."""
    if raw is None:
        return ""
    s = " ".join(str(raw).split())
    s = "".join(c for c in s if unicodedata.category(c) not in storage._BAD_NAME_CATEGORIES
                and c not in storage._BIDI_CONTROLS)
    return " ".join(s.split())[:limit].rstrip()


def _hhmm(minutes: int) -> str | None:
    if not 0 <= minutes < 24 * 60:
        return None
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _number_time(f: float) -> str | None:
    """16.45 → '16:45' (hours.minutes, the Finnish way of typing a time).
    None when the minutes part isn't 0-59 or the hour isn't 0-23."""
    if f < 0:
        return None
    hours = int(f)
    minutes = round((f - hours) * 100)
    if minutes >= 60 or hours > 23:
        return None
    return _hhmm(hours * 60 + minutes)


def _normalise_time(val) -> str | None:
    """Convert any time representation to HH:MM string, or None when the
    value isn't a valid time of day (never clamped into a wrong one)."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (dt_time, datetime)):
        return f"{val.hour:02d}:{val.minute:02d}"
    if isinstance(val, timedelta):
        return _hhmm(round(val.total_seconds() / 60))
    if isinstance(val, (int, float)):
        if 0 < val < 1:
            # a time cell without a time format: a fraction of a day
            return _hhmm(round(val * 24 * 60) % (24 * 60))
        t = _number_time(float(val))
        if t is None and float(val).is_integer():
            t = parse_time_input(str(int(val)))  # 930 → '09:30'
        return t
    s = str(val).strip()
    if not s:
        return None
    if ":" not in s:
        try:
            t = _number_time(float(s.replace(",", ".")))
        except ValueError:
            t = None
        if t is not None:
            return t
    # '8:30', '930', '1345'
    return parse_time_input(s)


def _normalise_date(val) -> str | None:
    """Column A as ISO 'YYYY-MM-DD': a date cell, the Full export's own text
    ('Mon 02 Mar 2026') or a typed date with a year ('2.3.2026')."""
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d")
    if isinstance(val, date):
        return val.isoformat()
    if not isinstance(val, str):
        return None
    s = val.strip()
    try:
        return datetime.strptime(s, _EXPORT_DATE_FORMAT).date().isoformat()
    except ValueError:
        pass
    if not _HAS_YEAR.search(s):
        return None  # '2.3' alone could be anything; don't guess a year
    return parse_date_input(s)


def _detect_format(ws) -> str:
    """Return 'simple' (date|time_in|time_out) or 'eas' (date|shift|time_in|time_out)."""
    for row in ws.iter_rows(min_row=1, values_only=True):
        if row and _normalise_date(row[0]) is not None and len(row) > 1:
            return "simple" if _normalise_time(row[1]) is not None else "eas"
    return "eas"


# heading → the unit of its plain numbers, None when only the number itself
# can tell. The CSV export writes "Break (min)".
_BREAK_HEADINGS = {"break": None, "tauko": None, "break (min)": "min"}
_NOTE_HEADINGS = ("note", "notes", "muistiinpano", "muistiinpanot", "huom", "huom.")
# the hours columns of our own Simple and Full exports
_OWN_HEADINGS = ("total (h)", "(hours)")


def _headings(ws, first: int) -> dict[str, int]:
    """The texts above the first dated row, in lower case, in the columns
    from *first* on, each with the index of its (first) column. Both exports
    write a Break and a Note column only when a shift has one."""
    found: dict[str, int] = {}
    for row in ws.iter_rows(min_row=1, values_only=True):
        if row and _normalise_date(row[0]) is not None:
            return found
        for i, cell in enumerate(row[first:], first):
            if isinstance(cell, str):
                found.setdefault(cell.strip().lower(), i)
    return {}   # no dated rows, so nothing to import


def _break_minutes(val, unit: str | None = None) -> int | None:
    """A Break cell in minutes: a length of time (0:30, 1h 30min), a number
    of *unit*, or a bare number. That is hours below 5 (0,5 or 1) and whole
    minutes from there on. 0 when it's blank, None when it's none of those."""
    if val is None:
        return 0
    if isinstance(val, str):
        s = " ".join(val.split()).lower()
        if s in ("", "-", "–"):
            return 0
        if m := _BREAK_HOURS_MINUTES.fullmatch(s):
            return int(m[1]) * 60 + int(m[2])
        if m := _BREAK_CLOCK.fullmatch(s):
            return int(m[1]) * 60 + int(m[2]) + round(int(m[3]) / 60)
        if m := _BREAK_TEXT.fullmatch(s):
            val, unit = float(m[1].replace(",", ".")), (m[2] or unit or "")[:1] or None
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        if val <= 0:
            return 0 if val == 0 else None
        if unit is None and val < 0.1:
            # 2 h 24 min of a day, 6 min of an hour: a time cell that lost
            # its format, so a fraction of a day
            return round(val * 24 * 60)
        if unit in ("h", "t") or (unit is None and val < 5):
            return round(val * 60)
        return int(val) if float(val).is_integer() else None
    t = _normalise_time(val)
    return entry_minutes("00:00", t) if t else None


def import_from_file(path: str, report: dict | None = None) -> tuple[int, int]:
    """Parse a timesheet Excel file and insert entries into storage.

    Handles two formats automatically:
    - EAS format:    date | job_shift | time_in | time_out
    - Simple format: date | time_in   | time_out | (anything)

    A break comes from the sheet's Break column when it has one. Without
    one, a sheet this app exported had no breaks; any other goes by
    Settings → Automatic break. A Note column gives the notes.

    Returns (imported_count, skipped_count).
    Skips duplicates (same date + time_in already in storage).
    New rows are written in one save, after a pre-import copy of data.json
    (a failed copy aborts the import with nothing written).

    *report*, when given, is filled with 'dated_rows' (rows with a date in
    column A) and 'unreadable' (of those, rows with something in the start
    time column that isn't a valid time), so the caller can say why a file
    gave nothing, and 'bad_breaks' (the imported rows whose Break cell can't
    be read or isn't shorter than the shift, imported with no break: "7", or
    "7 on Sheet2" in a workbook with several sheets).
    """
    wb = load_workbook(path, data_only=True)

    existing = storage.load_all_entries()
    existing_keys = {(e.date, e.time_in) for e in existing}
    # rows with no shift column (Simple) or an empty one (EAS)
    default_js = storage.get_default_job_shift()
    rule = storage.get_break_rule()

    new_entries: list[storage.WorkEntry] = []
    skipped = 0
    dated_rows = 0
    unreadable = 0
    bad_breaks: list[str] = []

    for ws in wb.worksheets:
        fmt = _detect_format(ws)
        headings = _headings(ws, 3 if fmt == "simple" else 4)
        break_head = next((h for h in headings if h in _BREAK_HEADINGS), None)
        note_col = next((i for h, i in headings.items() if h in _NOTE_HEADINGS), None)
        own = any(h in headings for h in _OWN_HEADINGS)
        last_date_str: str | None = None

        for number, row in enumerate(ws.iter_rows(min_row=1, values_only=True), 1):
            date_val = row[0] if row else None
            parsed_date = _normalise_date(date_val)

            if parsed_date is not None:
                last_date_str = parsed_date
                date_str = last_date_str
                dated_rows += 1
            elif date_val is None and last_date_str is not None:
                date_str = last_date_str
            else:
                last_date_str = None
                continue

            if fmt == "simple":
                job_shift = default_js
                raw_in = row[1] if len(row) > 1 else None
                time_out = _normalise_time(row[2]) if len(row) > 2 else None
            else:  # eas
                raw_shift = row[1] if len(row) > 1 else None
                job_shift = _one_line(raw_shift, storage.JOB_SHIFT_MAX)
                if not job_shift or job_shift.lower() == "none":
                    job_shift = default_js
                raw_in = row[2] if len(row) > 2 else None
                time_out = _normalise_time(row[3]) if len(row) > 3 else None
            time_in = _normalise_time(raw_in)

            if not time_in:
                if parsed_date is not None and raw_in is not None and str(raw_in).strip():
                    unreadable += 1
                continue

            key = (date_str, time_in)
            if key in existing_keys:
                skipped += 1
                continue

            entry = storage.WorkEntry(
                id=storage.new_entry_id(),
                date=date_str,
                job_shift=job_shift,
                time_in=time_in,
                time_out=time_out or "",
                note=(_one_line(row[note_col], storage.NOTE_MAX)
                      if note_col is not None and len(row) > note_col else ""),
            )
            if break_head is not None:
                col, unit = headings[break_head], _BREAK_HEADINGS[break_head]
                brk = _break_minutes(row[col], unit) if len(row) > col else 0
                if brk is not None and brk < gross_minutes(entry):
                    entry.break_minutes = brk
                elif brk != 0:
                    bad_breaks.append(_("{row} on {sheet}", row=number, sheet=ws.title) if len(wb.worksheets) > 1
                                      else str(number))
            elif not own:
                apply_break_rule(entry, rule)
            new_entries.append(entry)
            existing_keys.add(key)

    if report is not None:
        report["dated_rows"] = dated_rows
        report["unreadable"] = unreadable
        report["bad_breaks"] = bad_breaks
    if new_entries:
        storage.pre_import_snapshot()
        storage.add_entries(new_entries)
    return len(new_entries), skipped
