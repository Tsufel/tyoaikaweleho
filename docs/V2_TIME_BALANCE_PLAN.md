# Työaikaweleho v2.6 — Time off and time balance (design plan)

> Status: **built, not released** (2026-12-29). Listed in [BACKLOG.md](BACKLOG.md).
> Asked for by the user: "add the ability to add holiday days in advance".
> Bound by the "no nagging" non-goal in
> [V2_GAMIFICATION_PLAN.md](V2_GAMIFICATION_PLAN.md).

## Why

Holidays are agreed months ahead, and the app has no place for them. It asks
"Started work?" on the first morning of a holiday, breaks a streak over it and
lets the pet run down. Nor can it say whether you are ahead of or behind your
agreed hours.

## Goals / non-goals

**Goals**
- Add time off as a date range, past or future: holiday, sick leave, flex day,
  other day off, with a note.
- See it in the month it falls in and in one list, with the workdays it takes.
- Time off never breaks a streak, drains the pet or brings a start reminder.
- An optional running balance (saldo) of worked hours against a target.

**Non-goals**
- Half days, hourly absences, holiday accrual, approval, holiday pay.
- Time off on exported sheets (the employer's form has no place for it).
- Fake shifts: time off never adds hours, shifts or money anywhere.

## Time off

### Model
Top-level `absences` in data.json, sorted by `from`:

```json
"absences": [{"id": "…", "from": "2027-07-05", "to": "2027-07-16",
              "kind": "holiday", "note": "Lapland"}]
```

- Both ends inclusive, `from <= to`, at most 366 days. `from` no more than
  10 years back, `to` no more than 3 years ahead (catches a mistyped year).
- `kind`: `holiday` "Holiday", `sick` "Sick leave", `flex` "Flex day",
  `other` "Other day off". `note` is cleaned like an entry's note.
- Two of them can't share a day: `invalid("from", …)` naming the one in the way.
- Bad rows in the file are skipped on read and kept on save; unknown keys
  survive, like entries.
- **Workdays** of a range: its days on the work week (`balance.days`, Mon–Fri
  by default) that aren't public holidays (`holidays.py`).

### API
- `list_absences()` → `ok{absences: AbsenceRow[]}`, by date. `AbsenceRow` = the
  row + `workdays`.
- `save_absence({id?, from, to, kind, note})` → `saved{absence, absences}`,
  `invalid(field)`, `not_found`, `save_failed`. Dates are what
  `parse_date_input` takes; an empty `to` is one day.
- `delete_absence(id)` → `ok{deleted, absences}`. No question; the toast's Undo
  calls `restore_absence(deleted)` → `saved{absence, absences}`, which keeps
  the id and is `invalid` if the days have been taken since.
- `MonthData.absences`: the rows touching that month.
- `data:changed` with reason `absence`.

### Where it counts
- **Start reminder**: not on a day off, nor on a public holiday.
- **Streaks** (achievements and records) and **pet energy**: a day off with no
  hours is like a public holiday, it neither counts nor breaks. A day off that
  was worked anyway counts like any other day.
- **Timer**, idle on a day off: "Holiday today. …" in place of the usual line.

### Screen
- Entries, beside *Add entry*: **Time off** opens a sheet with upcoming time
  off first, past by year, workdays per kind for the year, and an *Add time
  off* form (from, to, kind, note; the workdays shown as you type). Rows can be
  edited and deleted (with Undo).
- The month list shows the month's time off above the shifts, e.g.
  "Holiday 5.–16.7. · 10 workdays", also in a month with no shifts yet; a click
  opens it for editing. The month picker reaches future months.
- Command palette: "Add time off".

## Time balance

### Model
`balance` in data.json, saved with the Settings Save button like `break_rule`:

```json
"balance": {"enabled": false, "from": "2027-01-01", "day_minutes": 450,
            "days": [0,1,2,3,4], "opening_minutes": 0}
```

`day_minutes` 1–1440; `days` unique, sorted, at least one; `opening_minutes`
signed, within ±1000 h, for the saldo carried over; `from` an ISO date. An
unreadable value reads as the default (`from` = the 1st of this month).

### Rules
- Balance = opening + worked − target, over `from` … yesterday, plus today
  once today's hours reach today's target (so a morning never shows −7:30).
- Worked = net minutes of closed shifts, on their start date.
- Target of a day = `day_minutes` on a work-week day, else 0. It is 0 on public
  holidays, and on `holiday`, `sick` and `other` days off. A **flex** day keeps
  its target: that is what uses up the balance.
- The running shift doesn't count until it's saved.
- `balance.py` is pure: `summarize(entries, absences, rule, today)`.

### API and screen
- `get_balance()` → `ok{data: {enabled, from, as_of, opening_minutes,
  balance_minutes, week, month, months}}`; `week` and `month` are
  `{worked, target}` for the current ones, whole period so far by the same
  today rule; `months` the last 12, oldest first,
  `{key, label, worked, target, balance}` (balance at that month's end).
- Stats: a **Time balance** card while it's on: the figure with its sign
  ("+3 h 15 min"), this week, this month, and the months. No colour alarm for
  a minus, and no notification, ever.
- Settings → Timer & Pay: *Time balance* switch, hours per day, workdays,
  counting from, starting balance (`-3:30` style input).

## Testing
Storage round trip and damaged rows; overlap and limits; workdays over
Christmas and Juhannus; streak, pet and reminder over a day off; balance rules
one by one (flex, public holiday, today's rule, opening, open shift); contract
tests; the sheet, the month line and Settings in vitest.

## Downgrade
Older versions keep both keys untouched and ignore them.
