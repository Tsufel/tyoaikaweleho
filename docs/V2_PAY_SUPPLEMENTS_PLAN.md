# Työaikaweleho v2.7 — Pay supplements (design plan)

> Status: **built, not released** (2026-12-29). Listed in [BACKLOG.md](BACKLOG.md).
> Builds on dated pay rates from [V2_ACCURATE_PAY_PLAN.md](V2_ACCURATE_PAY_PLAN.md).

## Why

Evening, Saturday and Sunday work usually pays more, so the app's earnings are
too low for anyone who does it. The rules differ by collective agreement, so
the app ships **none**: everybody enters their own from their contract.

## Model

Top-level `supplements` in data.json, saved with the Settings Save button:

```json
"supplements": [{"name": "Evening", "days": [0,1,2,3,4], "from": "18:00",
                 "to": "22:00", "unit": "eur", "amount": 1.5,
                 "since": "2027-01-01", "until": null}]
```

- `days`: weekdays Mon = 0 … Sun = 6, and 7 = public holidays. A rule applies
  on a date when its weekday is listed, or it's a public holiday and 7 is.
- `from`/`to`: a window on that date. `to <= from` runs past midnight and
  belongs to the day it starts on; `00:00`–`00:00` is the whole day.
- `unit`: `eur` = euros per hour; `percent` = of the shift's own hourly rate.
  `amount` > 0, at most 1000 (`eur`) or 500 (`percent`).
- `since` (required) and `until` (optional, inclusive) are dates, so a new
  agreement doesn't change months already paid. At most 20 rules. Names are
  trimmed, 1–40 characters, cleaned like the sheet names.
- A bad rule in the file is skipped on read, kept on save if untouched.

## Rules

- Rules that overlap add up; each is worked out on its own.
- The date that decides (weekday, public holiday, since/until) is the calendar
  date the window starts on, so an overnight Friday shift gets Saturday's
  rules after midnight.
- Unpaid breaks: when in the shift they were isn't stored, so a break is taken
  evenly: window minutes × net ÷ gross.
- Clock times as written, like the rest of the pay sums (no DST correction).

`utils.PayRates` carries the rules, so everything that is given `rates` gets
them: `rates.extra(entry) -> float` euros, and `Pay.add(minutes, rate,
extra=0.0)`. With no rules every sum is exactly what it was.

`EntryRow.supplement` (euros, 0 without) is shown in the entry's earnings
tooltip/details; `MonthData`, weeks, Stats, achievements' and exports' earnings
include it. CSV gets no new column: `earnings` includes it. The Timer's live
earnings use a TypeScript twin (`lib/supplements.ts`), both checked against
`tests/fixtures/supplements.json` so they can't drift apart.

## Screen

Settings → Timer & Pay → *Supplements*, under the pay rates: a list of rules
with name, days, times, amount and unit, from and until; *Add* offers Evening,
Saturday, Sunday and Custom, which fill in days and times only. The amount is
always typed. A line says to check the rules in your own collective agreement.

## Testing
The shared fixture (overnight, midnight window, whole day, public holiday,
overlap, percent with a rate change, since/until edges, break shared out);
every total with and without rules; unchanged bytes without rules; settings
validation; UI.

## Downgrade
Older versions keep the key and ignore it: earnings show without supplements.
