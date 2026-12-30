"""Achievements engine — derives every badge from the stored entries.

Pure: no I/O and no stored counters. Progress is recomputed from the entries
each time, the same way `stats.summarize` works; only "already celebrated" is
stored (by the API layer). See docs/V2_GAMIFICATION_PLAN.md.

Rules shared by every achievement:
- An entry counts on its start date (overnight shifts included), as in Stats.
- Open entries (no time_in/time_out), unparsable dates, zero-length shifts and
  entries dated after *today* are ignored.
- `met_on` is the date the condition first became true when replaying the
  entries in (date, time_in) order, or None.
"""
import math
from datetime import date, timedelta

from holidays import is_holiday
from i18n import N_, _
from utils import Pay, PayRates, as_rates, entry_minutes, is_number, is_rate, net_minutes
from webapp.results import money

TIERS = ("bronze", "silver", "gold", "legendary")

EARLY_BIRD_BEFORE = 6 * 60      # start before 06:00
NIGHT_OWL_AFTER = 22 * 60       # still working after 22:00
MARATHON_MINUTES = 12 * 60
INFERNO_RATIO = 1.25            # fireBadge: p >= 1.25 -> "inferno"
# Blue overtime: the clock-out blast burns blue once the shift is past the
# target (FxDirector onBlast / FireLayer: minutes > target * 60).

LEET_START = 13 * 60 + 37       # 13:37
CHRISTMAS_DAYS = (24, 25, 26)   # Christmas Eve to Boxing Day
ONE_YEAR_DAYS = 365

# Hidden ones show as "???" with the hidden_<tier> medal until met.
# unit: how the UI labels progress.cur / progress.goal.
# icon: the medal art (assets/medals/<icon>.webp); defaults to the id. Later
# milestones reuse an earlier medal until they get art of their own.
CATALOGUE = [
    {"id": "first_shift", "tier": "bronze", "goal": 1, "unit": "shifts",
     "title": N_("First shift"), "desc": N_("Save your first shift.")},
    {"id": "hours_10", "tier": "bronze", "goal": 10, "unit": "h",
     "title": N_("10 hours"), "desc": N_("Log 10 hours in total.")},
    {"id": "target_10", "tier": "bronze", "goal": 10, "unit": "days",
     "title": N_("On target"), "desc": N_("Hit your daily target on 10 days.")},
    {"id": "first_overnight", "tier": "bronze", "goal": 1, "unit": "shifts", "hidden": True,
     "title": N_("Through the night"), "desc": N_("Work a shift past midnight.")},
    {"id": "friday_13", "tier": "bronze", "goal": 1, "unit": "shifts", "hidden": True,
     "icon": "night_owl", "title": N_("Unlucky for some"), "desc": N_("Work a shift on Friday the 13th.")},
    {"id": "leet", "tier": "bronze", "goal": 1, "unit": "shifts", "hidden": True,
     "icon": "early_bird", "title": N_("1337"), "desc": N_("Start a shift at exactly 13:37.")},
    {"id": "double_header", "tier": "bronze", "goal": 1, "unit": "days", "hidden": True,
     "icon": "target_10", "title": N_("Double header"), "desc": N_("Work two shifts on the same day.")},
    {"id": "hours_100", "tier": "silver", "goal": 100, "unit": "h",
     "title": N_("100 hours"), "desc": N_("Log 100 hours in total.")},
    {"id": "streak_5", "tier": "silver", "goal": 5, "unit": "days",
     "title": N_("Full week"), "desc": N_("Hit your target on 5 workdays in a row (weekends, public holidays and time off don't count).")},
    {"id": "weeks_4", "tier": "silver", "goal": 4, "unit": "weeks",
     "title": N_("Regular"), "desc": N_("Work at least one shift in 4 weeks in a row.")},
    {"id": "early_bird", "tier": "silver", "goal": 1, "unit": "shifts", "hidden": True,
     "title": N_("Early bird"), "desc": N_("Start a shift before 06:00.")},
    {"id": "night_owl", "tier": "silver", "goal": 1, "unit": "shifts", "hidden": True,
     "title": N_("Night owl"), "desc": N_("Keep working past 22:00.")},
    {"id": "earned_1k", "tier": "silver", "goal": 1000, "unit": "€",
     "title": N_("€1 000 earned"), "desc": N_("Earn €1 000 in total.")},
    {"id": "hours_250", "tier": "silver", "goal": 250, "unit": "h", "icon": "hours_100",
     "title": N_("250 hours"), "desc": N_("Log 250 hours in total.")},
    {"id": "joulu", "tier": "silver", "goal": 1, "unit": "shifts", "hidden": True,
     "icon": "first_overnight", "title": N_("Joulutonttu"),
     "desc": N_("Work a shift between Christmas Eve and Boxing Day.")},
    {"id": "hours_500", "tier": "gold", "goal": 500, "unit": "h",
     "title": N_("500 hours"), "desc": N_("Log 500 hours in total.")},
    {"id": "target_50", "tier": "gold", "goal": 50, "unit": "days",
     "title": N_("Bullseye"), "desc": N_("Hit your daily target on 50 days.")},
    {"id": "marathon_12h", "tier": "gold", "goal": 12, "unit": "h", "hidden": True,
     "title": N_("Marathon"), "desc": N_("Work a single 12-hour shift.")},
    {"id": "earned_10k", "tier": "gold", "goal": 10000, "unit": "€",
     "title": N_("€10 000 earned"), "desc": N_("Earn €10 000 in total.")},
    {"id": "shifts_100", "tier": "gold", "goal": 100, "unit": "shifts", "icon": "first_shift",
     "title": N_("Centurion"), "desc": N_("Save 100 shifts.")},
    {"id": "streak_10", "tier": "gold", "goal": 10, "unit": "days", "icon": "streak_5",
     "title": N_("Fortnight"), "desc": N_("Hit your target on 10 workdays in a row (weekends, public holidays and time off don't count).")},
    {"id": "weeks_12", "tier": "gold", "goal": 12, "unit": "weeks", "icon": "weeks_4",
     "title": N_("Seasoned"), "desc": N_("Work at least one shift in 12 weeks in a row.")},
    {"id": "no_days_off", "tier": "gold", "goal": 7, "unit": "days", "hidden": True,
     "icon": "weeks_4", "title": N_("No days off"), "desc": N_("Work every day of one week, Monday to Sunday.")},
    {"id": "one_year", "tier": "gold", "goal": 365, "unit": "days", "hidden": True,
     "icon": "target_50", "title": N_("One year in"), "desc": N_("Work a shift a year after your first one.")},
    {"id": "hours_1000", "tier": "legendary", "goal": 1000, "unit": "h",
     "title": N_("1000 hours"), "desc": N_("Log 1000 hours in total.")},
    {"id": "hours_2500", "tier": "legendary", "goal": 2500, "unit": "h", "icon": "hours_1000",
     "title": N_("2500 hours"), "desc": N_("Log 2500 hours in total.")},
    {"id": "lulz_inferno", "tier": "legendary", "goal": None, "unit": "h", "hidden": True,
     "title": N_("Inferno"), "desc": N_("Work a single shift long enough to reach the ☄️ inferno fire (125% of your target).")},
    {"id": "lulz_blue_overtime", "tier": "legendary", "goal": None, "unit": "h", "hidden": True,
     "title": N_("Blue flame"), "desc": N_("Clock out in blue overtime fire (past your daily target).")},
]
IDS = frozenset(a["id"] for a in CATALOGUE)


def norm_target(target_hours) -> float:
    """Daily target in hours, as the timer reads it (timerLogic `normTarget`)."""
    ok = is_number(target_hours) and target_hours > 0
    return max(1.0, float(target_hours) if ok else 8.0)


def _clock(t: str) -> int:
    h, m = map(int, t.split(":"))
    return h * 60 + m


def countable_shifts(entries, today: date):
    """(day, start minute, clock minutes, entry) for every countable entry
    (closed, readable, not zero-length, not after *today*), in replay order.
    The minutes include breaks. Shared with records.py so both engines count
    the same shifts."""
    out = []
    for e in entries:
        if not e.time_in or not e.time_out:
            continue
        try:
            d = date.fromisoformat(e.date)
            start = _clock(e.time_in)
            _clock(e.time_out)
        except (TypeError, ValueError, AttributeError):
            continue
        mins = entry_minutes(e.time_in, e.time_out)
        if d > today or mins <= 0:
            continue
        out.append((d, start, mins, e))
    out.sort(key=lambda s: (s[0], s[1]))
    return out


PET_WINDOW_DAYS = 56


def pet_stats(entries, today: date | None = None, off=()) -> dict:
    """What the pet is derived from (petLogic.ts): lifetime minutes, and minutes
    per start date for the last 8 weeks (today included, days without a shift
    left out). Open and future entries don't count, as for achievements.
    `off`: the days of time off (*off*, dates) in the same weeks.
    `first_shift`: the date of the earliest shift that counts, or None."""
    today = today or date.today()
    first = today - timedelta(days=PET_WINDOW_DAYS - 1)
    lifetime = 0
    days: dict[str, int] = {}
    shifts = countable_shifts(entries, today)
    for d, _start, _gross, e in shifts:
        mins = net_minutes(e)
        lifetime += mins
        if d >= first:
            key = d.isoformat()
            days[key] = days.get(key, 0) + mins
    return {"lifetime_minutes": lifetime, "days": days,
            "off": [d.isoformat() for d in sorted(off) if first <= d <= today],
            "first_shift": shifts[0][0].isoformat() if shifts else None}


def free_days(off, day_min: dict[date, int]) -> set[date]:
    """The days of time off a streak passes over: those with no hours. One
    that was worked anyway counts like any other day."""
    return {d for d in off if not day_min.get(d)}


def is_workday(d: date, free=frozenset()) -> bool:
    """Mon-Fri, not a Finnish public holiday and not one of the *free* days:
    the days a streak counts. Shared with records.py so both streaks agree."""
    return d.weekday() < 5 and d not in free and not is_holiday(d)


def prev_workday(d: date, free=frozenset()) -> date:
    d -= timedelta(days=1)
    while not is_workday(d, free):
        d -= timedelta(days=1)
    return d


def _next_week(monday: date, last: date, free) -> bool:
    """Whether the week from *monday* follows the one from *last*, passing
    over weeks whose every workday was time off or a public holiday."""
    week = monday - timedelta(weeks=1)
    while week > last and not any(is_workday(week + timedelta(days=i), free)
                                  for i in range(5)):
        week -= timedelta(weeks=1)
    return week == last


def _floor(x: float, places: int = 1) -> float:
    f = 10 ** places
    return math.floor(x * f + 1e-9) / f


def evaluate(entries, target_hours=8.0, rates=0.0, today: date | None = None,
             off=()) -> list[dict]:
    """Every catalogue achievement with its progress and `met_on` (ISO date or None).

    Hours, earnings and target days are net of breaks, as in Stats; how long
    and how late a shift ran (marathon, fire, night owl) goes by the clock.
    *rates* is a PayRates, or a number for one rate throughout. *off* is the
    days of time off (dates), which neither count nor break a streak."""
    today = today or date.today()
    target = norm_target(target_hours)
    target_min = target * 60
    if not isinstance(rates, PayRates):
        rates = as_rates(rates if is_rate(rates) else 0.0)
    goals = {a["id"]: a["goal"] for a in CATALOGUE}
    goals["lulz_inferno"] = _floor(target * INFERNO_RATIO, 2)
    goals["lulz_blue_overtime"] = target

    met: dict[str, date] = {}

    def hit(aid: str, d: date) -> None:
        met.setdefault(aid, d)

    shifts = countable_shifts(entries, today)
    first_day = shifts[0][0] if shifts else today
    total_min = 0
    pay = Pay()
    longest = 0
    day_min: dict[date, int] = {}
    day_shifts: dict[date, int] = {}
    for n, (d, start, mins, e) in enumerate(shifts, 1):
        net = net_minutes(e)
        total_min += net
        pay.add(net, rates.on(d), rates.extra(e))
        longest = max(longest, mins)
        day_min[d] = day_min.get(d, 0) + net
        day_shifts[d] = day_shifts.get(d, 0) + 1
        hit("first_shift", d)
        if n >= goals["shifts_100"]:
            hit("shifts_100", d)
        for aid in ("hours_10", "hours_100", "hours_250", "hours_500", "hours_1000", "hours_2500"):
            if total_min >= goals[aid] * 60:
                hit(aid, d)
        for aid in ("earned_1k", "earned_10k"):
            if money(pay.total) >= goals[aid]:
                hit(aid, d)
        # Actually past midnight: a shift ending at 00:00 is not overnight here.
        if start + mins > 24 * 60:
            hit("first_overnight", d)
        if start < EARLY_BIRD_BEFORE:
            hit("early_bird", d)
        if start + mins > NIGHT_OWL_AFTER:
            hit("night_owl", d)
        if mins >= MARATHON_MINUTES:
            hit("marathon_12h", d)
        if mins >= target_min * INFERNO_RATIO:
            hit("lulz_inferno", d)
        if mins > target_min:
            hit("lulz_blue_overtime", d)
        # Calendar Easter eggs, all on the start date.
        if d.weekday() == 4 and d.day == 13:
            hit("friday_13", d)
        if d.month == 12 and d.day in CHRISTMAS_DAYS:
            hit("joulu", d)
        if start == LEET_START:
            hit("leet", d)
        if day_shifts[d] >= 2:
            hit("double_header", d)
        if (d - first_day).days >= ONE_YEAR_DAYS:
            hit("one_year", d)

    # Per-day rules: replayed after each day's total is known.
    free = free_days(off, day_min)
    target_days = 0
    run = best_run = 0
    last_run_day = None
    weeks = best_weeks = 0
    last_week = None
    week_days = best_week_days = 0
    for d in sorted(day_min):
        if day_min[d] >= target_min:
            target_days += 1
            if target_days >= goals["target_10"]:
                hit("target_10", d)
            if target_days >= goals["target_50"]:
                hit("target_50", d)
            if is_workday(d, free):
                # Only worked days are replayed, so a weekday with no shift at
                # all shows up as a gap to the previous workday and breaks it.
                # Weekends, public holidays and time off neither count nor
                # break it.
                run = run + 1 if last_run_day == prev_workday(d, free) else 1
                last_run_day = d
                best_run = max(best_run, run)
                for aid in ("streak_5", "streak_10"):
                    if run >= goals[aid]:
                        hit(aid, d)
        elif is_workday(d, free):
            run, last_run_day = 0, None
        monday = d - timedelta(days=d.weekday())
        if monday != last_week:
            weeks = weeks + 1 if last_week and _next_week(monday, last_week, free) else 1
            last_week = monday
            best_weeks = max(best_weeks, weeks)
            for aid in ("weeks_4", "weeks_12"):
                if weeks >= goals[aid]:
                    hit(aid, d)
            week_days = 0
        # every day of one ISO week, Monday to Sunday
        week_days += 1
        best_week_days = max(best_week_days, week_days)
        if week_days >= goals["no_days_off"]:
            hit("no_days_off", d)

    hours = total_min / 60
    earned = math.floor(money(pay.total))  # same rounding as Stats
    longest_h = longest / 60
    cur = {
        "first_shift": len(shifts), "shifts_100": len(shifts),
        "hours_10": _floor(hours), "hours_100": _floor(hours), "hours_250": _floor(hours),
        "hours_500": _floor(hours), "hours_1000": _floor(hours), "hours_2500": _floor(hours),
        "target_10": target_days, "target_50": target_days,
        "streak_5": best_run, "streak_10": best_run,
        "weeks_4": best_weeks, "weeks_12": best_weeks,
        "friday_13": int("friday_13" in met), "joulu": int("joulu" in met),
        "leet": int("leet" in met), "double_header": int("double_header" in met),
        "no_days_off": best_week_days,
        "one_year": (shifts[-1][0] - first_day).days if shifts else 0,
        "first_overnight": int("first_overnight" in met),
        "early_bird": int("early_bird" in met),
        "night_owl": int("night_owl" in met),
        "marathon_12h": _floor(longest_h),
        "earned_1k": earned, "earned_10k": earned,
        "lulz_inferno": _floor(longest_h), "lulz_blue_overtime": _floor(longest_h),
    }

    items = []
    for a in CATALOGUE:
        aid = a["id"]
        goal = goals[aid]
        done = aid in met
        items.append({
            "id": aid,
            "title": _(a["title"]),
            "desc": _(a["desc"]),
            "icon": a.get("icon", aid),
            "tier": a["tier"],
            "hidden": a.get("hidden", False),
            "progress": {"cur": goal if done else min(cur[aid], goal), "goal": goal,
                         "unit": a["unit"]},
            "met_on": met[aid].isoformat() if done else None,
        })
    return items


def with_seen(items: list[dict], seen: dict) -> list[dict]:
    """Seen achievements stay unlocked on the date they were stored with, even
    if entries were edited or deleted (or the pay rate changed) since."""
    out = []
    for i in items:
        if i["id"] in seen:
            goal = i["progress"]["goal"]
            i = {**i, "met_on": seen[i["id"]], "progress": {**i["progress"], "cur": goal}}
        out.append(i)
    return out


def newly(items: list[dict], seen) -> list[str]:
    """Ids that are met but not yet in *seen* (the stored `achievements_seen`)."""
    return [i["id"] for i in items if i["met_on"] and i["id"] not in seen]
