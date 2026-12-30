"""Settings → Reminders: which notification is due now. Plain logic: the
shell (webapp.app) calls due() every minute or so and shows what it returns.
Nothing here has a clock, a thread or a file of its own.

Texts are facts and a way out, never guilt. Each one comes once, except that a
shift or a break left on is mentioned again each morning it's still on: the
evening's note may have come up with nobody at the PC."""

from datetime import datetime, timedelta

import holidays
import i18n
import timer as timer_module
from i18n import _
from utils import format_duration

PAUSE_MINUTES = 60
# the start reminder: not on the dot, and not hours late when the PC was off
START_AFTER = timedelta(minutes=15)
START_UNTIL = timedelta(hours=4)
# a shift or a break still on: said again from this hour, unless it was only just said
MORNING_HOUR = 7
MORNING_GAP = timedelta(hours=4)


class _Shown:
    """What a reminder was last shown for, and when."""

    def __init__(self):
        self._what, self._at = None, datetime.min

    def wants(self, what, now: datetime) -> bool:
        """*what* hasn't been shown yet, or it's a new morning."""
        if self._what != what:
            return True
        if self._at > now:
            self._at = now   # the clock was set back: that counts as today's
        morning = now.replace(hour=MORNING_HOUR, minute=0, second=0, microsecond=0)
        return self._at < morning <= now and now - self._at >= MORNING_GAP

    def set(self, what, now: datetime):
        self._what, self._at = what, now

    def forget(self):
        self._what = None


class Reminders:
    """Remembers what it has shown, in memory only: a restart may show a
    reminder again. A long shift is remembered by its start and the hours set,
    a pause by when it began, so a clock set back repeats neither."""

    def __init__(self):
        self._long_shown = _Shown()
        self._pause_shown = _Shown()
        self._start_shown = None                 # the day it was shown for

    def due(self, now: datetime, clock: dict | None, rules: dict, has_shift_on,
            is_day_off=lambda day: False) -> list[dict]:
        """[{kind, title, text}] to show now, counted as shown. *clock* is
        controller.clock(), *rules* storage.get_reminders(). *is_day_off* and
        *has_shift_on* (day) read data.json, so they're asked last; what they
        raise comes through, and the reminder is tried again at the next call."""
        if clock is None:
            self._long_shown.forget()
            self._pause_shown.forget()
            return self._start(now, rules, has_shift_on, is_day_off)
        pauses = clock["pauses"]
        if pauses and pauses[-1][1] is None:
            return self._paused(now, clock, rules)
        self._pause_shown.forget()
        return self._long(now, clock, rules)

    def _long(self, now, clock, rules) -> list[dict]:
        # the time on the clock, breaks included, like the "Long shift?"
        # question: being away from the start is what makes it look forgotten
        start = clock["start"]
        minutes = int(timer_module.elapsed_between(start, now) // 60)
        what = (start, rules["long_hours"])
        if (not rules["long"] or minutes < rules["long_hours"] * 60
                or not self._long_shown.wants(what, now)):
            return []
        self._long_shown.set(what, now)
        since = f"{i18n.day_prefix(start, now)}{start:%H:%M}"
        text = (_("The shift started {duration} ago ({since}), breaks included.",
                  duration=format_duration(minutes), since=since)
                if clock["pauses"] else
                _("The timer has been running for {duration} (since {since}).",
                  duration=format_duration(minutes), since=since))
        return [{"kind": "long", "title": _("Still working?"), "text": text}]

    def _paused(self, now, clock, rules) -> list[dict]:
        began = clock["pauses"][-1][0]
        since = timer_module._from_epoch(began)
        minutes = int(timer_module.elapsed_between(since, now) // 60)
        if (not rules["long"] or minutes < PAUSE_MINUTES
                or not self._pause_shown.wants(began, now)):
            return []
        self._pause_shown.set(began, now)
        return [{"kind": "paused", "title": _("Still on a break?"),
                 "text": _("The shift has been paused for {duration} (since {since}). "
                           "Stopping it now ends it there.",
                           duration=format_duration(minutes),
                           since=f"{i18n.day_prefix(since, now)}{since:%H:%M}")}]

    def _start(self, now, rules, has_shift_on, is_day_off) -> list[dict]:
        if not rules["start"]:
            return []
        h, m = map(int, rules["start_time"].split(":"))
        # yesterday's too: a night shift's window can run past midnight
        for day in (now.date(), now.date() - timedelta(days=1)):
            at = datetime(day.year, day.month, day.day, h, m)
            if not at + START_AFTER <= now <= at + START_UNTIL:
                continue
            if day.weekday() not in rules["start_days"] or self._start_shown == day:
                continue
            if holidays.is_holiday(day) or is_day_off(day):
                continue
            if has_shift_on(day) or (day != now.date() and has_shift_on(now.date())):
                continue   # asked again next time: that shift may be deleted
            self._start_shown = day
            text = (_("The timer isn't running and no shift is saved for today.")
                    if day == now.date() else
                    _("The timer isn't running and no shift is saved for {weekday}.",
                      weekday=i18n.weekday_on(day)))
            return [{"kind": "start", "title": _("Started work?"), "text": text}]
        return []
