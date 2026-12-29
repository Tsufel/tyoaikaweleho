"""Totals for the Stats view (docs/V2_UI_API.md §10). Pure: takes entries,
returns the StatsData dict."""
from datetime import date, timedelta

from i18n import finnish, strftime
from utils import Pay, as_rates, gross_minutes, net_minutes, week_key
from webapp.results import entry_row, money

GRANULARITIES = ("day", "week", "month")


def _bucket_start(d: date, granularity: str) -> date:
    if granularity == "week":
        return d - timedelta(days=d.weekday())
    if granularity == "month":
        return d.replace(day=1)
    return d


def _next_start(d: date, granularity: str) -> date:
    if granularity == "week":
        return d + timedelta(weeks=1)
    if granularity == "month":
        return date(d.year + d.month // 12, d.month % 12 + 1, 1)
    return d + timedelta(days=1)


def _key_label(d: date, granularity: str) -> tuple[str, str]:
    if granularity == "week":
        y, w = week_key(d)
        return f"{y}-W{w:02d}", f"vk {w}" if finnish() else f"W{w}"
    if granularity == "month":
        return d.strftime("%Y-%m"), strftime(d, "%b %Y")
    return d.isoformat(), f"{strftime(d, '%a')} {d.day}{'.' if finnish() else ''}"


def span(entries) -> tuple[str | None, str | None]:
    """(first, last) ISO date of the stored entries, open ones included, for
    the All time range; (None, None) when there are none."""
    dates = []
    for e in entries:
        try:
            dates.append(date.fromisoformat(e.date))
        except ValueError:
            continue
    if not dates:
        return None, None
    return min(dates).isoformat(), max(dates).isoformat()


def summarize(entries, start: date, end: date, granularity: str,
              rates, today: date | None = None) -> dict:
    """StatsData for entries dated start..end (inclusive). An entry counts
    on its start date; entries without a time_out are only counted in
    open_entries. Zero-length entries (time_in == time_out, or times that
    can't be read) add no minutes and are not counted as shifts, as for
    achievements, so Shifts, Worked days and Longest agree.

    Minutes are net of breaks. *rates* is a PayRates, or a number for one
    rate throughout; each shift earns its own date's rate and supplements.
    `pay_rate` is the one in effect *today*, and `mixed_rates` says the
    shifts counted here don't all have the same one."""
    if granularity not in GRANULARITIES:
        raise ValueError(f"granularity must be one of {GRANULARITIES}")
    rates = as_rates(rates)

    buckets, index = [], {}
    b = _bucket_start(start, granularity)
    while b <= end:
        key, label = _key_label(b, granularity)
        index[key] = len(buckets)
        buckets.append({"key": key, "label": label, "start": b.isoformat(),
                        "minutes": 0, "earnings": 0.0, "shifts": 0})
        b = _next_start(b, granularity)
    bucket_pay = [Pay() for _ in buckets]
    shift_pay: dict[str, Pay] = {}
    total_pay = Pay()
    used_rates = set()

    open_entries = 0
    by_shift: dict[str, dict] = {}
    day_minutes: dict[str, int] = {}
    longest = None
    total_minutes = shifts = 0
    for e in entries:
        try:
            d = date.fromisoformat(e.date)
        except ValueError:
            continue
        if not start <= d <= end:
            continue
        if not (e.time_in and e.time_out):
            open_entries += 1
            continue
        if gross_minutes(e) <= 0:
            continue
        minutes = net_minutes(e)
        rate, extra = rates.on(d), rates.extra(e)
        used_rates.add(rate)
        total_minutes += minutes
        total_pay.add(minutes, rate, extra)
        shifts += 1
        at = index[_key_label(_bucket_start(d, granularity), granularity)[0]]
        bucket = buckets[at]
        bucket["minutes"] += minutes
        bucket["shifts"] += 1
        bucket_pay[at].add(minutes, rate, extra)
        s = by_shift.setdefault(e.job_shift, {"job_shift": e.job_shift, "minutes": 0,
                                              "earnings": 0.0, "shifts": 0})
        s["minutes"] += minutes
        s["shifts"] += 1
        shift_pay.setdefault(e.job_shift, Pay()).add(minutes, rate, extra)
        day_minutes[e.date] = day_minutes.get(e.date, 0) + minutes
        if longest is None or minutes > longest[1] or (
                minutes == longest[1] and (e.date, e.time_in) < (longest[0].date, longest[0].time_in)):
            longest = (e, minutes)

    for row, pay in zip(buckets, bucket_pay):
        row["earnings"] = money(pay.total)
    for js, row in by_shift.items():
        row["earnings"] = money(shift_pay[js].total)

    worked_days = sum(1 for m in day_minutes.values() if m > 0)
    avg = total_minutes / worked_days if worked_days else 0
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "granularity": granularity,
        "pay_rate": rates.current(today),
        "mixed_rates": len(used_rates) > 1,
        "buckets": buckets,
        "totals": {"minutes": total_minutes,
                   "earnings": money(total_pay.total),
                   "shifts": shifts, "worked_days": worked_days},
        "by_shift": sorted(by_shift.values(), key=lambda s: (-s["minutes"], s["job_shift"])),
        "avg_per_worked_day": {"minutes": round(avg),
                               "earnings": money(total_pay.total / worked_days)
                               if worked_days else 0.0},
        "longest": ({"entry": entry_row(longest[0], rates), "minutes": longest[1]}
                    if longest else None),
        "open_entries": open_entries,
    }
