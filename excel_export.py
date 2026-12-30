from datetime import datetime, date
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.worksheet.page import PageMargins
from openpyxl.worksheet.properties import PageSetupProperties

from i18n import _n
from storage import WorkEntry
from utils import (Pay, PayRates, as_rates, gross_minutes, is_overnight, net_minutes,
                   round_money, week_key)


# ── shared helpers ─────────────────────────────────────────────────────────────

def _thin_border():
    s = Side(style="thin")
    return Border(left=s, right=s, top=s, bottom=s)


def _time_fraction(hhmm: str) -> float | None:
    """Convert HH:MM string to Excel time fraction. None when it isn't a
    time (a hand-edited data.json): the hours count such a shift as 0 too."""
    try:
        h, m = map(int, hhmm.split(":"))
        return (h * 60 + m) / (24 * 60)
    except (AttributeError, ValueError, OverflowError):
        return None


def _day(iso: str) -> date | None:
    try:
        return date.fromisoformat(iso)
    except ValueError:
        return None


def _in_order(entries: list[WorkEntry]) -> list[tuple[WorkEntry, date | None, tuple]]:
    """(entry, day, ISO week) by date and start time. A date that can't be
    read (None) goes with the week of the row before it."""
    out = []
    week = None
    for e in sorted(entries, key=lambda e: (e.date, str(e.time_in))):
        d = _day(e.date)
        week = week_key(d) if d else week
        out.append((e, d, week or (0, 0)))
    return out


def _plain(v) -> str:
    """Text Excel accepts in a cell (no control characters)."""
    return ILLEGAL_CHARACTERS_RE.sub("", str(v))


def _put_time(cell, hhmm, overnight: bool = False):
    """A time of day, or the stored text itself when it can't be read."""
    frac = _time_fraction(hhmm)
    if frac is None:
        cell.value = _plain(hhmm)
        cell.data_type = "s"
        return
    cell.value = frac + 1.0 if overnight else frac
    cell.number_format = "HH:MM"


# an open-shift note names at most this many dates
_NOTE_DATES = 10


def _unread_note(entries: list[WorkEntry]) -> str:
    """What the user should look at before sending the file, by date: what
    had to be written as plain text, and shifts with no end. "" when there
    is nothing."""
    times: list[str] = []
    dates: list[str] = []
    still_open: list[str] = []
    shifts = open_shifts = 0
    for e, d, _week in _in_order(entries):
        day = _day_text(e.date) if d else e.date
        if d is None and day not in dates:
            dates.append(day)
        if any(t and _time_fraction(t) is None for t in (e.time_in, e.time_out)):
            shifts += 1
            if day not in times:
                times.append(day)
        elif e.time_in and not e.time_out:
            open_shifts += 1
            if day not in still_open:
                still_open.append(day)
    notes = []
    if times:
        notes.append(_n(shifts,
                        "Could not read the times on {dates}. That shift is in the file "
                        "as text and counts as 0 hours.",
                        "Could not read the times on {dates}. Those shifts are in the file "
                        "as text and count as 0 hours.", dates=", ".join(times)))
    if dates:
        notes.append(_n(len(dates),
                        "Could not read the date {dates}. It is in the file as text.",
                        "Could not read the dates {dates}. They are in the file as text.",
                        dates=", ".join(dates)))
    if still_open:
        more = ["…"] if len(still_open) > _NOTE_DATES else []
        notes.append(_n(open_shifts,
                        "The shift on {dates} has no end time, so it counts as 0 hours.",
                        "The shifts on {dates} have no end time, so they count as 0 hours.",
                        dates=", ".join(still_open[:_NOTE_DATES] + more)))
    return "\n".join(notes)


def _shift_fraction(entry: WorkEntry) -> float | None:
    """Paid shift length as an Excel day fraction, or None if not finished.

    Written as a plain value rather than a formula: openpyxl can't store a
    cached result, so viewers that don't recalculate (mail/Drive/phone
    previews) would otherwise show the totals blank or 0.
    """
    if not entry.time_in or not entry.time_out:
        return None
    return net_minutes(entry) / (24 * 60)


def _break_minutes(entry: WorkEntry) -> int:
    """The break taken off a finished shift, so end - start - break is
    always the hours beside it."""
    if not entry.time_in or not entry.time_out:
        return 0
    return gross_minutes(entry) - net_minutes(entry)


def _day_text(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day}.{d.month}.{d.year}"


def _rate_changes(entries: list[WorkEntry], rates: PayRates,
                  no_entries_day: str) -> list[tuple[str, float]]:
    """The rates *entries* are paid at, in date order, as (since, rate).
    One pair unless the rate changed between two of the shifts."""
    out: list[tuple[str, float]] = []
    for day in sorted({e.date for e in entries}) or [no_entries_day]:
        rate = rates.on(day)
        if not out or out[-1][1] != rate:
            since = max((r["from"] for r in rates.rows if r["from"] <= day),
                        default=rates.rows[0]["from"])
            out.append((since, rate))
    return out


def _earned(entries: list[WorkEntry], rates: PayRates, extra: bool = True) -> float:
    """The pay of the finished shifts; without the supplements when not *extra*."""
    pay = Pay()
    for e in entries:
        if e.time_in and e.time_out:
            pay.add(net_minutes(e), rates.on(e.date), rates.extra(e) if extra else 0.0)
    return pay.total


def _supplements(entries: list[WorkEntry], rates: PayRates) -> float:
    """The supplements' share of _earned, in whole cents: what hours times
    rate leaves short of the total."""
    return round(round_money(_earned(entries, rates))
                 - round_money(_earned(entries, rates, extra=False)), 2)


def _set_up_page(ws, heading_row: int, landscape: bool):
    """A4, all columns on one page wide, with the headings on every page."""
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = "landscape" if landscape else "portrait"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0   # as many as it takes
    # header and footer are distances from the edge, inside the margins
    ws.page_margins = PageMargins(left=0.5, right=0.5, top=0.5, bottom=0.5,
                                  header=0.25, footer=0.25)
    ws.print_options.horizontalCentered = True
    ws.print_title_rows = f"{heading_row}:{heading_row}"
    ws.oddFooter.center.text = "&P / &N"


# ── public entry point ─────────────────────────────────────────────────────────

def export_month(entries: list[WorkEntry], year: int, month: int, save_path: str,
                 fmt: str = "Simple", include_pay: bool = False,
                 pay_rate: float | PayRates = 20.0,
                 employee_name: str = "", manager_name: str = "") -> str:
    """Export *entries* to an Excel file at *save_path*. Returns a note naming
    the dates whose stored date or time couldn't be read, or whose shift has
    no end ("" when there are none).

    fmt:         "Simple" → clean minimal table (default)
                 "Full" → original elaborate EAS layout
    include_pay: when True and fmt=="Simple", append Rate + Earned rows
    pay_rate:    hourly rate used for the earnings calculation, or the
                 PayRates to pay each shift at its own date's rate and
                 with its supplements
    employee_name, manager_name: written after EMPLOYEE: / MANAGER: on the
                 Full sheet; blank leaves the line to fill in by hand
    """
    rates = as_rates(pay_rate)
    if fmt == "Full":
        _export_full(entries, year, month, save_path, rates, employee_name, manager_name)
    else:
        _export_simple(entries, year, month, save_path, include_pay, rates)
    return _unread_note(entries)


# ── any date range (Simple workbook or CSV) ────────────────────────────────────

def range_label(start: date, end: date) -> str:
    """'1.1.–31.12.2026', or '1.12.2025–31.1.2026' across a year."""
    if start.year == end.year:
        return f"{start.day}.{start.month}.–{end.day}.{end.month}.{end.year}"
    return (f"{start.day}.{start.month}.{start.year}–"
            f"{end.day}.{end.month}.{end.year}")


def export_range(entries: list[WorkEntry], start: date, end: date, save_path: str,
                 kind: str = "xlsx", include_pay: bool = False,
                 pay_rate: float | PayRates = 20.0) -> str:
    """Export the entries dated *start*..*end* (inclusive) as a Simple
    workbook (kind 'xlsx') or a CSV (kind 'csv'). Returns export_month's note."""
    lo, hi = start.isoformat(), end.isoformat()
    picked = [e for e in entries if lo <= e.date <= hi]
    if kind == "csv":
        export_csv(picked, save_path, include_pay, pay_rate)
    else:
        _export_simple(picked, start.year, start.month, save_path, include_pay,
                       as_rates(pay_rate), title=f"Hours {range_label(start, end)}")
    return _unread_note(picked)


def _decimal_comma(value: float, places: int = 2) -> str:
    return f"{value:.{places}f}".replace(".", ",")


def _csv_text(s: str) -> str:
    """A typed text as text: Excel would run one starting with = + - @ as a formula."""
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s


def export_csv(entries: list[WorkEntry], save_path: str, include_pay: bool = False,
               pay_rate: float | PayRates = 20.0):
    """A CSV that Finnish Excel opens straight into columns: ';' separator,
    decimal comma, UTF-8 with a BOM and CRLF line ends. Hours are decimal
    without the break, with four decimals when two can't give the exact
    minutes (7,50 but 7,3333). A row's earnings are what it adds to the
    running total in cents, so the column adds up to the app's total. A
    shift still in progress has no end, hours, earnings or minutes. Break
    and note columns are there only when some shift has one; the paid
    minutes always come last."""
    import csv
    rates = as_rates(pay_rate)
    breaks = any(_break_minutes(e) for e in entries)
    notes = any(e.note for e in entries)
    header = ["Date", "Shift", "Start", "End", "Hours"]
    if include_pay:
        header.append("Earnings")
    if breaks:
        header.append("Break (min)")
    if notes:
        header.append("Note")
    header.append("Minutes")
    pay = Pay()
    with open(save_path, "w", encoding="utf-8-sig", newline="") as f:
        out = csv.writer(f, delimiter=";", lineterminator="\r\n")
        out.writerow(header)
        for e, d, _week in _in_order(entries):
            start, end = (t if _time_fraction(t) is not None else _csv_text(str(t))
                          for t in (e.time_in, e.time_out))
            done = bool(e.time_in and e.time_out)
            minutes = net_minutes(e) if done else 0
            row = [_day_text(e.date) if d else _csv_text(e.date),
                   _csv_text(str(e.job_shift)), start, end,
                   _decimal_comma(minutes / 60, 4 if minutes % 3 else 2) if done else ""]
            if include_pay:
                before = round_money(pay.total)
                if done:
                    pay.add(minutes, rates.on(e.date), rates.extra(e))
                row.append(_decimal_comma(round_money(pay.total) - before) if done else "")
            if breaks:
                row.append(str(_break_minutes(e) or ""))
            if notes:
                row.append(_csv_text(e.note))
            row.append(str(minutes) if done else "")
            out.writerow(row)


# ── Simple layout ──────────────────────────────────────────────────────────────

def _export_simple(entries: list[WorkEntry], year: int, month: int,
                   save_path: str, include_pay: bool, rates: PayRates,
                   title: str | None = None):
    wb = Workbook()
    wb.calculation.fullCalcOnLoad = True
    ws = wb.active
    ws.title = "Timesheet"

    # Column widths
    ws.column_dimensions["A"].width = 12
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 10
    ws.column_dimensions["D"].width = 10
    ws.column_dimensions["E"].width = 12
    ws.column_dimensions["G"].width = 10
    ws.column_dimensions["H"].width = 12

    bold = Font(bold=True)
    center = Alignment(horizontal="center", vertical="center")

    # Row 1 — headers
    ws["A1"] = "PVM"
    ws["A1"].font = bold
    # the shift keeps a re-import of this file from turning every shift
    # into the default one
    ws["B1"] = "Shift"
    ws["B1"].font = bold
    ws["C1"] = "Start"
    ws["C1"].font = bold
    ws["D1"] = "End"
    ws["D1"].font = bold
    ws["E1"] = "Total (h)"
    ws["E1"].font = bold
    ws["G1"] = "Week (h)"
    ws["G1"].font = bold
    # Break and Note only when some shift has one; A-E stay where every
    # version's import looks for them
    breaks = any(_break_minutes(e) for e in entries)
    notes = any(e.note for e in entries)
    if breaks:
        ws["F1"] = "Break"
        ws["F1"].font = bold
        ws.column_dimensions["F"].width = 10
    if notes:
        ws["I1"] = "Note"
        ws["I1"].font = bold
        ws.column_dimensions["I"].width = 40
    ws.freeze_panes = "A2"
    _set_up_page(ws, heading_row=1, landscape=notes)
    wb.properties.creator = "Työaikaweleho"
    wb.properties.title = title or f"Hours {date(year, month, 1):%B %Y}"

    # Data rows — sorted by (date, time_in), starting at row 2
    sorted_entries = _in_order(entries)
    total = 0.0
    week_total = 0.0

    for i, (entry, d, week) in enumerate(sorted_entries):
        r = i + 2
        ws.row_dimensions[r].height = 16

        ws[f"A{r}"] = d or _plain(entry.date)
        if d:
            ws[f"A{r}"].number_format = "DD.MM.YYYY"
        else:
            ws[f"A{r}"].data_type = "s"

        ws[f"B{r}"] = entry.job_shift
        if isinstance(entry.job_shift, str):
            ws[f"B{r}"].data_type = "s"   # "=Boss" is a name, not a formula

        if entry.time_in:
            _put_time(ws[f"C{r}"], entry.time_in)
            ws[f"C{r}"].alignment = center

        if entry.time_out:
            _put_time(ws[f"D{r}"], entry.time_out,
                      is_overnight(entry.time_in, entry.time_out))
            ws[f"D{r}"].alignment = center

            hours = _shift_fraction(entry)
            if hours is not None:
                total += hours
                week_total += hours
                ws[f"E{r}"] = hours
                ws[f"E{r}"].number_format = "[H]:MM"
                ws[f"E{r}"].alignment = center
        else:
            ws[f"D{r}"] = "In progress"
            ws[f"D{r}"].alignment = center

        if _break_minutes(entry):
            ws[f"F{r}"] = _break_minutes(entry) / (24 * 60)
            ws[f"F{r}"].number_format = "[H]:MM"
            ws[f"F{r}"].alignment = center
        if entry.note:
            ws[f"I{r}"] = entry.note
            ws[f"I{r}"].data_type = "s"   # never a formula

        # Week subtotal (a value, see _shift_fraction) on each week's last row
        nxt = sorted_entries[i + 1] if i + 1 < len(sorted_entries) else None
        if nxt is None or nxt[2] != week:
            ws[f"G{r}"] = week_total
            ws[f"G{r}"].number_format = "[H]:MM"
            ws[f"G{r}"].alignment = center
            week_total = 0.0

    if sorted_entries:
        ws.auto_filter.ref = f"A1:{'F' if breaks else 'E'}{len(sorted_entries) + 1}"

    # Summary — Total label + total hours in column G
    last_data_row = len(sorted_entries) + 1  # row number of last data row
    total_label_row = last_data_row + 2
    total_sum_row   = last_data_row + 3

    ws[f"G{total_label_row}"] = "Total"
    ws[f"G{total_label_row}"].font = bold

    ws[f"G{total_sum_row}"] = total
    ws[f"G{total_sum_row}"].number_format = "[H]:MM"
    ws[f"G{total_sum_row}"].font = bold

    # Optional pay section
    if include_pay:
        rate_row = total_sum_row + 2
        changes = _rate_changes(entries, rates, date(year, month, 1).isoformat())
        for i, (since, rate) in enumerate(changes):
            ws[f"G{rate_row + i}"] = f"From {_day_text(since)}" if i else "Rate"
            ws[f"G{rate_row + i}"].font = bold
            ws[f"H{rate_row + i}"] = rate
            ws[f"H{rate_row + i}"].number_format = "#,##0.00"
        if len(changes) > 1:
            ws.column_dimensions["G"].width = 17   # "From 15.12.2026"
        earned_row = rate_row + len(changes)

        supplements = _supplements(entries, rates)
        if supplements > 0:
            ws[f"G{earned_row}"] = "Supplements"
            ws[f"G{earned_row}"].font = bold
            ws[f"H{earned_row}"] = supplements
            ws[f"H{earned_row}"].number_format = '#,##0.00\\ "€"'
            if len(changes) == 1:
                ws.column_dimensions["G"].width = 13   # the word fits
            earned_row += 1

        ws[f"G{earned_row}"] = "Earned"
        ws[f"G{earned_row}"].font = bold
        ws[f"H{earned_row}"] = _earned(entries, rates)
        ws[f"H{earned_row}"].number_format = '#,##0.00\\ "€"'
        ws[f"H{earned_row}"].font = Font(bold=True)

    wb.save(save_path)


# ── Full layout ──────────────────────────────────────────────────────────

def _put_text(cell, text: str, font):
    """*text* as plain text: a name like "=Boss" is never a formula."""
    cell.value = text
    cell.data_type = "s"
    cell.font = font


def _export_full(entries: list[WorkEntry], year: int, month: int,
                 save_path: str, rates: PayRates, employee_name: str = "",
                 manager_name: str = ""):
    wb = Workbook()
    wb.calculation.fullCalcOnLoad = True
    ws = wb.active
    ws.title = "MONTHLY TIMESHEET"

    # column widths
    widths = {"A": 14, "B": 16, "C": 10, "D": 10, "E": 10,
              "F": 30, "G": 12, "H": 14, "I": 10, "J": 8,
              "K": 8, "L": 8, "M": 10}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w
    _set_up_page(ws, heading_row=11, landscape=True)

    header_font = Font(name="Arial", bold=True, size=10)
    label_font  = Font(name="Arial", bold=True, size=10)
    normal_font = Font(name="Arial", size=10)
    gray_fill   = PatternFill("solid", start_color="D9D9D9")
    center      = Alignment(horizontal="center", vertical="center")
    left        = Alignment(horizontal="left",   vertical="center")

    # Row 1: Title
    ws.merge_cells("A1:M1")
    ws.row_dimensions[1].height = 28
    c = ws["A1"]
    c.value = "MONTHLY TIMESHEET  EAS"
    c.font  = Font(name="Arial", bold=True, size=16)
    c.alignment = center
    c.fill  = gray_fill

    # Row 3: Employee
    ws["A3"] = "EMPLOYEE:"; ws["A3"].font = label_font
    if employee_name:
        _put_text(ws["B3"], employee_name, normal_font)
    ws["D3"] = "SIGNATUR:"; ws["D3"].font = label_font
    ws["G3"] = "DATE:";     ws["G3"].font = label_font
    ws["H3"] = datetime.today().strftime("%d.%m.%Y"); ws["H3"].font = normal_font

    # Row 5: Manager
    ws["A5"] = "MANAGER:";  ws["A5"].font = label_font
    if manager_name:
        _put_text(ws["B5"], manager_name, normal_font)
    ws["D5"] = "SIGNATUR:"; ws["D5"].font = label_font
    ws["G5"] = "DATE:";     ws["G5"].font = label_font

    # Row 7/8: Month and pay rate
    ws["D7"] = "MONTH / YEAR"; ws["D7"].font = label_font
    month_name = date(year, month, 1).strftime("%B %Y").upper()
    ws["E7"] = month_name; ws["E7"].font = normal_font
    ws["G7"] = "STANDARD";  ws["G7"].font = label_font
    ws["G8"] = "PAY RATE:"; ws["G8"].font = label_font
    changes = _rate_changes(entries, rates, date(year, month, 1).isoformat())
    ws["H8"] = changes[0][1]
    ws["H8"].font = Font(name="Arial", bold=True, size=10)
    ws["H8"].number_format = "#,##0.00"
    if len(changes) > 1:
        # beside it, as one text running over the empty cells to the right
        _put_text(ws["I8"], ", ".join(f"from {_day_text(since)}: {rate:.2f}"
                                      for since, rate in changes[1:]), normal_font)

    # Row 10: TOTAL label
    ws["E10"] = "TOTAL"; ws["E10"].font = label_font; ws["E10"].alignment = center

    # Row 11: Column headers
    ws.row_dimensions[11].height = 18
    headers = {"A": "DATE", "B": "JOB / SHIFT", "C": "TIME IN",
               "D": "TIME OUT", "E": "(HOURS)",
               "F": "NOTES"}
    # after the others, so months without breaks look as they always have
    # and every version's import still finds its columns
    if any(_break_minutes(e) for e in entries):
        headers["G"] = "BREAK"
    for col, text in headers.items():
        cell = ws[f"{col}11"]
        cell.value = text; cell.font = header_font
        cell.fill  = gray_fill; cell.alignment = center
        cell.border = _thin_border()

    # Group entries by ISO (year, week): late December can be week 1 of the
    # next year and early January week 53 of the last, so the week number
    # alone sorts them to the wrong end of the month
    by_week: dict[tuple[int, int], list[tuple[WorkEntry, date | None]]] = {}
    for e, d, week in _in_order(entries):
        by_week.setdefault(week, []).append((e, d))

    current_row = 13
    total = 0.0

    for week in sorted(by_week.keys()):
        for entry, d in by_week[week]:
            r = current_row
            ws.row_dimensions[r].height = 16

            _put_text(ws[f"A{r}"], d.strftime("%a %d %b %Y") if d else _plain(entry.date),
                      normal_font)
            ws[f"A{r}"].alignment = left

            ws[f"B{r}"] = entry.job_shift
            if isinstance(entry.job_shift, str):
                ws[f"B{r}"].data_type = "s"   # "=Boss" is a name, not a formula
            ws[f"B{r}"].font = normal_font; ws[f"B{r}"].alignment = center

            if entry.time_in:
                _put_time(ws[f"C{r}"], entry.time_in)
                ws[f"C{r}"].alignment = center; ws[f"C{r}"].font = normal_font

            if entry.time_out:
                _put_time(ws[f"D{r}"], entry.time_out,
                          is_overnight(entry.time_in, entry.time_out))
                ws[f"D{r}"].alignment = center; ws[f"D{r}"].font = normal_font

                hours = _shift_fraction(entry)
                if hours is not None:
                    total += hours
                    ws[f"E{r}"] = hours
                    ws[f"E{r}"].number_format = "[H]:MM"
                    ws[f"E{r}"].alignment = center; ws[f"E{r}"].font = normal_font
            else:
                ws[f"D{r}"] = "In progress"
                ws[f"D{r}"].alignment = center; ws[f"D{r}"].font = normal_font

            if entry.note:
                # text, so a note starting with "=" is not a formula
                _put_text(ws[f"F{r}"], entry.note, normal_font)
                ws[f"F{r}"].alignment = left

            if _break_minutes(entry):
                ws[f"G{r}"] = _break_minutes(entry) / (24 * 60)
                ws[f"G{r}"].number_format = "[H]:MM"
                ws[f"G{r}"].alignment = center; ws[f"G{r}"].font = normal_font

            for col in headers:
                ws[f"{col}{r}"].border = _thin_border()

            current_row += 1
        current_row += 2  # blank spacer rows between weeks

    # Summary section
    summary_start = current_row + 1

    ws[f"H{summary_start}"] = "HOURS"
    ws[f"H{summary_start}"].font = label_font
    ws[f"H{summary_start}"].alignment = center

    ws[f"H{summary_start+1}"] = "THIS MONTH"
    ws[f"H{summary_start+1}"].font = label_font
    ws[f"H{summary_start+1}"].alignment = center

    ws[f"I{summary_start+1}"] = total
    ws[f"I{summary_start+1}"].number_format = "[H]:MM"
    ws[f"I{summary_start+1}"].font = Font(name="Arial", bold=True, size=10)
    ws[f"I{summary_start+1}"].alignment = center
    ws[f"I{summary_start+1}"].border = _thin_border()

    ws[f"E{summary_start+3}"] = "RATE"; ws[f"E{summary_start+3}"].font = label_font

    supplements = _supplements(entries, rates)
    if supplements > 0:
        # right-aligned, so the word runs over the empty cell beside it
        ws[f"D{summary_start+4}"] = "SUPPLEMENTS"
        ws[f"D{summary_start+4}"].font = label_font
        ws[f"D{summary_start+4}"].alignment = Alignment(horizontal="right")
        ws[f"E{summary_start+4}"] = supplements
        ws[f"E{summary_start+4}"].number_format = "#,##0.00"
        ws[f"E{summary_start+4}"].font = normal_font

    subtotal_row = summary_start + 5
    ws[f"D{subtotal_row}"] = "SUB-TOTAL"; ws[f"D{subtotal_row}"].font = label_font
    subtotal = _earned(entries, rates)
    ws[f"E{subtotal_row}"] = subtotal
    ws[f"E{subtotal_row}"].number_format = "#,##0.00"
    ws[f"E{subtotal_row}"].font = Font(name="Arial", bold=True, size=10)
    ws[f"E{subtotal_row}"].border = _thin_border()

    total_row = subtotal_row + 2
    ws[f"L{total_row}"] = "TOTAL"; ws[f"L{total_row}"].font = label_font
    ws[f"M{total_row}"] = subtotal
    ws[f"M{total_row}"].number_format = "#,##0.00"
    ws[f"M{total_row}"].font = Font(name="Arial", bold=True, size=10)
    ws[f"M{total_row}"].border = _thin_border()

    wb.save(save_path)
