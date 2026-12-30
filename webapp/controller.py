"""All v1.3 UI rules (timer panel, main window, entries table, edit dialog,
settings view) as plain methods returning result envelopes. No pywebview,
no dialogs: the api layer passes file paths in and shows the confirms.
See docs/V2_UI_API.md."""
import calendar
import copy
import json
import os
import re
import sys
import threading
import time
import uuid
from datetime import date, datetime, timedelta

import balance
import holidays
import i18n
import missing
import storage
import timer as timer_module
from i18n import N_, _, _n
from services import dlc, net
from timer import WorkTimer
from utils import (MIN_SHIFT_SECONDS, Pay, apply_break_rule, entry_minutes,
                   format_duration, format_rate, gross_minutes, guessed_shift_date,
                   is_long_shift, is_overnight, overlapping, parse_date_input,
                   parse_pay_rate, parse_shift_date, parse_time_input,
                   resolve_start_time, round_shift, start_far_behind,
                   start_time_needs_confirm, week_key)
from webapp import results as R
from webapp.results import Stale, answer, describe, entry_row, money, opt, stored_entry_dict

MAX_ENTRY_MINUTES = 24 * 60
RECOVERY_LIMIT = timedelta(hours=8)
UPDATE_RECHECK_SECONDS = 24 * 60 * 60   # automatic update checks: at most daily


def _session_start(session: dict) -> datetime | None:
    try:
        start = datetime.fromisoformat(session["start"])
    except (TypeError, ValueError, KeyError):
        return None
    if start.tzinfo is not None:
        # via the epoch, so a start in a repeated DST hour keeps its fold
        return datetime.fromtimestamp(start.timestamp())
    if session.get("start_fold") == 1:
        start = start.replace(fold=1)
    return start
MAX_STATS_DAYS = 3700
# a date outside these is a mistyped year
ABSENCE_YEARS_BACK = 10
ABSENCE_YEARS_AHEAD = 3

# the way out in a save_failed message
_LOCKED = N_("Close any program that may be locking data.json and try again.")
_LOCKED_STOP = N_("Close any program that may be locking data.json and press STOP again.")
_LOCKED_SAVE = N_("Close any program that may be locking data.json and press Save again.")
_LOCKED_RESUME = N_("Close any program that may be locking data.json and try again, "
                    "or resume the shift for now.")


def _failed(what: str, exc: Exception, hint: str = _LOCKED) -> str:
    """The message of a write that failed; *what* is translated already."""
    return f"{what}\n\n{exc}\n\n{_(hint)}"


_BALANCE_PROBLEMS = {   # storage._balance_error, in the user's words
    "from:": N_("The balance can count from 1.1.2000 at the earliest."),
    "from": N_("The balance needs a date to count from (e.g. 1.1.2027)."),
    "day_minutes": N_("Hours per day must be more than 0 and at most 24."),
    "days": N_("Choose at least one workday."),
    "opening_minutes": N_("The starting balance can be at most 1000 hours either way."),
}
_SUPPLEMENT_PROBLEMS = {   # storage._supplement_error, in the user's words
    "name": N_("Give each supplement a name of at most {max} "
               "characters, with no control characters."),
    "days": N_("Choose at least one day."),
    "from": N_("The start must be a time like 18:00."),
    "to": N_("The end must be a time like 22:00."),
    "amount": N_("The amount must be more than 0, and at most {eur} € an hour or "
                 "{percent} %."),
    "since": N_("Give the first day it applies (e.g. 1.1.2027)."),
    "until": N_("The last day must be a date, and not before the first."),
}


def _supplements_problem(rules) -> str | None:
    """Why *rules* can't be saved as Settings → Supplements, for the user."""
    if not isinstance(rules, list):
        return _("The supplements could not be read.")
    if len(rules) > storage.SUPPLEMENTS_MAX:
        return _("There can be at most {max} supplements.", max=storage.SUPPLEMENTS_MAX)
    for rule in rules:
        problem = storage._supplement_error(rule)
        if not problem:
            continue
        key = problem.split(" ")[0].removeprefix("supplement.")
        text = _SUPPLEMENT_PROBLEMS.get(key)
        if text is None:
            return _("The supplements could not be read.")
        text = _(text, max=storage.SUPPLEMENT_NAME_MAX, **storage.SUPPLEMENT_AMOUNT_MAX)
        # the name is checked first, so any other problem has one to go by
        return text if key == "name" else f"{' '.join(rule['name'].split())}: {text}"
    return None


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _years_from(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:   # 29 February
        return d.replace(year=d.year + years, day=28)


def _describe_absence(a: dict) -> str:
    """'Holiday 5.–16.7.2027': the kind and the days, each part once."""
    d0, d1 = date.fromisoformat(a["from"]), date.fromisoformat(a["to"])
    last = f"{d1.day}.{d1.month}.{d1.year}"
    if d0 == d1:
        days = last
    elif d0.year != d1.year:
        days = f"{d0.day}.{d0.month}.{d0.year}–{last}"
    elif d0.month != d1.month:
        days = f"{d0.day}.{d0.month}.–{last}"
    else:
        days = f"{d0.day}.–{last}"
    return f"{_(storage.ABSENCE_KINDS[a['kind']])} {days}"


def _epoch_ms(dt: datetime) -> int:
    return int(timer_module._epoch(dt) * 1000)


def _elapsed_minutes(start: datetime, end: datetime) -> int:
    """Whole real minutes from start to end, right across a DST change."""
    return max(0, int(timer_module.elapsed_between(start, end) // 60))


def _wall_minutes(start: datetime, end: datetime) -> int:
    """Whole clock minutes from start to end, the way the HH:MM entry
    counts them (seconds dropped on both ends)."""
    a = start.replace(second=0, microsecond=0)
    b = end.replace(second=0, microsecond=0)
    return max(0, int((b - a).total_seconds() // 60))


def _end_after(start: datetime, minutes: int) -> datetime:
    """The moment an entry starting at *start* and *minutes* long ends."""
    end = start.replace(second=0, microsecond=0) + timedelta(minutes=minutes)
    if timer_module.elapsed_between(start, end) < 0:
        end = end.replace(fold=1)   # both in the hour the clocks repeat
    return end


def _pauses_ms(pauses) -> list[list]:
    return [[round(b * 1000), None if e is None else round(e * 1000)] for b, e in pauses]


def _autostart_module():
    """Start with Windows, imported when it's needed (it reads the registry)."""
    from webapp import autostart
    return autostart


def _autostart_state() -> dict:
    """Settings.autostart. Whatever goes wrong reads as "can't be used here"
    (Settings then hides it); it never stops the settings from loading."""
    try:
        autostart = _autostart_module()
        if autostart.available():
            return {"available": True, "on": bool(autostart.is_on())}
    except Exception as exc:  # noqa: BLE001 - see the docstring
        storage.append_error_log(f"could not read Start with Windows: {exc!r}")
    return {"available": False, "on": False}


def _fingerprint(e) -> str:
    return (f"{e.id}|{e.date}|{e.job_shift}|{e.time_in}|{e.time_out}"
            f"|{e.break_minutes}|{int(e.break_auto)}|{e.note}")


def _row_list(rows: list[str]) -> str:
    """The rows an import note names: ten at most."""
    return ", ".join(rows[:10] + (["…"] if len(rows) > 10 else []))


def _same_times(a, b) -> bool:
    return (a.time_in, a.time_out) == (b.time_in, b.time_out)


def _shift_in(line: str, names: list[str]) -> str:
    """The longest of *names* that stands in *line* as words of its own, or
    "". The Image OCR add-on only knows a fixed list of names; this finds the
    user's. "Support" isn't found in "Sales/Support", nor a name without
    letters (it could be a time)."""
    for js in sorted(names, key=len, reverse=True):
        if len(js) < 2 or not any(c.isalpha() for c in js):
            continue
        words = r"\s+".join(map(re.escape, js.split()))
        if re.search(rf"(?<![\w/]){words}(?![\w/])", line, re.IGNORECASE):
            return js
    return ""


# a year in a line of OCR text: "2026", "31.12.26" (what the add-on reads as one)
_LINE_YEAR = re.compile(r"\b20\d\d\b|\b\d{1,2}[.\-/]\d{1,2}[.\-/]\d{2}\b")


def _photo_date(iso: str, line: str, today: date) -> str:
    """The date the add-on read from *line*. It gives a date without a year
    today's, so December's list photographed in January needs the last one."""
    if _LINE_YEAR.search(line):
        return iso
    try:
        return guessed_shift_date(iso, today)
    except ValueError:   # no date read
        return iso


def _ver_tuple(v) -> tuple:
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (0, 0, 0)


class ShiftController:
    def __init__(self, timer: WorkTimer | None = None, clock=datetime.now):
        self._lock = threading.RLock()
        self._timer = timer if timer is not None else WorkTimer()
        self._clock = clock
        self._update: tuple[str, str, str | None] | None = None
        # automatic re-checks: when the last check started (monotonic) and
        # whether an update is downloading/installing right now
        self._update_check_lock = threading.Lock()
        self._last_update_check: float | None = None
        self._update_busy = False
        self.dlc_update_version: str | None = None
        self._last_export: str | None = None
        # the latest import that added something: {token, rows: {id: fingerprint}}
        self._last_import: dict | None = None

    # ── helpers ──────────────────────────────────────────────────

    def _now(self) -> datetime:
        return self._clock()

    def _session_pending(self) -> bool:
        """An unfinished shift waits in session.json. One that names an
        entry already saved (STOP saved it, then session.json couldn't be
        removed) doesn't count: recovery() just tidies it away."""
        if self._timer.is_running:
            return False
        session = timer_module.load_saved_session()
        return session is not None and not self._already_saved(session)

    @staticmethod
    def _setting(getter, fallback):
        # data.json may be locked/corrupt; the timer state must still render
        try:
            return getter()
        except (OSError, ValueError) as exc:
            storage.append_error_log(f"timer_state: {getter.__name__} failed: {exc}")
            return fallback

    def _row(self, entry) -> dict:
        """entry_row with the rate for its date; None while data.json can't
        be read (the shift itself is already saved then)."""
        return entry_row(entry, self._setting(storage.get_pay_rates, None))

    def timer_state(self) -> dict:
        with self._lock:
            t = self._timer
            running = t.is_running and t.start_dt is not None
            default_js = self._setting(storage.get_default_job_shift, "")
            rates = self._setting(storage.get_pay_rates, None)
            # a running shift earns the rate of the day it started, like
            # the entry it's saved as
            if rates is None:
                rate = 0.0
            else:
                rate = rates.on(t.start_dt.date()) if running else rates.current()
            return {
                "running": running,
                "start_iso": _iso(t.start_dt) if running else None,
                "start_epoch_ms": _epoch_ms(t.start_dt) if running else None,
                "job_shift": t.job_shift if running else default_js,
                "default_job_shift": default_js,
                "default_start_time": self._setting(storage.get_default_start_time, ""),
                "pay_rate": rate,
                "recovery_pending": self._session_pending(),
                "pauses": _pauses_ms(t.pauses) if running else [],
                "day_off": self._setting(self._day_off_today, None),
            }

    def _day_off_today(self) -> str | None:
        return balance.day_off(storage.get_absences(), self._now().date())

    def clock(self) -> dict | None:
        """{start, pauses, job_shift} of the running shift, or None. Takes no
        lock and reads no disk: the window title, the tray and the reminders
        ask for it all the time, and must not wait for a slow save."""
        t = self._timer
        start = t.start_dt
        if start is None or not t.is_running:
            return None
        return {"start": start, "pauses": t.pauses, "job_shift": t.job_shift}

    def session_pending(self) -> bool:
        """Whether the page will ask about an unfinished shift when it opens."""
        with self._lock:
            return self._session_pending()

    def has_shift_on(self, day: date) -> bool:
        """Whether a shift is dated *day*. Also True while an unfinished shift
        waits to be recovered: that one comes first. Raises when data.json
        can't be read."""
        with self._lock:
            if self._session_pending():
                return True
            wanted = day.isoformat()
            return any(e.date == wanted for e in storage.load_all_entries())

    def is_day_off(self, day: date) -> bool:
        """Whether *day* is time off. Raises when data.json can't be read."""
        with self._lock:
            return balance.day_off(storage.get_absences(), day) is not None

    def _start(self, job_shift: str, start: datetime, pauses: list | None = None) -> dict | None:
        """Start the timer; an error result if session.json can't be written."""
        try:
            self._timer.start(job_shift, start_time=start, pauses=pauses)
        except OSError as exc:
            self._timer = type(self._timer)()
            return R.error("save_failed",
                           _failed(_("The shift could not be started:"), exc),
                           timer=self.timer_state())
        return None

    def _end_shift(self):
        self._timer.stop()
        self._clear_session()

    @staticmethod
    def _read_session() -> dict | None:
        """session.json's content; {} when it can't be parsed, None when it
        is missing or can't be read right now (kept for a later try)."""
        path = timer_module._SESSION_FILE
        if not os.path.exists(path):
            return None
        try:
            with open(path, "rb") as f:
                raw = f.read()
        except OSError as exc:
            storage.append_error_log(f"could not read session.json: {exc}")
            return None
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _mark_saved(entry_id: str):
        try:
            timer_module.mark_session_saved(entry_id)
        except OSError as exc:
            storage.append_error_log(f"could not mark session.json as saved: {exc}")

    @staticmethod
    def _already_saved(session: dict) -> bool:
        """True when session.json names the entry it was saved as and that
        entry exists (a matching date/time alone proves nothing: a second
        shift may start at the same minute)."""
        sid = session.get("saved_entry_id")
        if not isinstance(sid, str) or not sid:
            return False
        try:
            entries = storage.load_all_entries()
        except (OSError, ValueError):
            return False
        return any(e.id == sid for e in entries)

    @staticmethod
    def _set_aside_session():
        """session.json can't be understood: keep it under another name (it
        may still tell the user when a lost shift began) instead of
        deleting it."""
        path = timer_module._SESSION_FILE
        kept = os.path.join(os.path.dirname(path),
                            f"session.bad-{datetime.now():%Y%m%d-%H%M%S}.json")
        try:
            os.replace(path, kept)
            storage.append_error_log(f"session.json could not be read; kept as {kept}")
        except OSError as exc:
            storage.append_error_log(f"session.json could not be read or set aside: {exc}")

    @staticmethod
    def _clear_session():
        try:
            timer_module.clear_saved_session()
        except OSError as exc:
            storage.append_error_log(f"could not remove session.json: {exc}")

    def _find(self, entry_id: str):
        return next((e for e in storage.load_all_entries() if e.id == entry_id), None)

    @staticmethod
    def _not_found() -> dict:
        return R.error("not_found", _("That entry no longer exists."))

    @staticmethod
    def _long_entry_confirm(t_in: str, t_out: str, minutes: int,
                            token: str | None = None, **payload) -> dict:
        overnight = is_overnight(t_in, t_out)
        return R.needs_confirm(
            "long_entry", _("Long shift"),
            _("{time_in}–{time_out} is {duration} (ending the next day).\n\nSave it anyway?"
              if overnight else "{time_in}–{time_out} is {duration}.\n\nSave it anyway?",
              time_in=t_in, time_out=t_out, duration=format_duration(minutes)),
            [opt("save", _("Save anyway"), "primary"), opt("cancel", _("Cancel"), "neutral")],
            default="save", cancel="cancel", icon="warning", token=token,
            details={"time_in": t_in, "time_out": t_out, "overnight": overnight,
                     "elapsed_minutes": minutes}, **payload)

    def _backdate_confirm(self, t: str, earlier: datetime, now: datetime) -> dict:
        minutes = _elapsed_minutes(earlier, now)
        today = earlier.date() == now.date()
        return R.needs_confirm(
            "start_backdate", _("Start that far back?"),
            _("It's {now} now. Starting from {time} today puts {duration} on the timer "
              "straight away." if today else
              "It's {now} now. Starting from {time} yesterday puts {duration} on the timer "
              "straight away.",
              now=f"{now:%H:%M}", time=t, duration=format_duration(minutes))
            + "\n\n" + self._now_or_earlier(t, earlier, today),
            [opt("now", _("Start now ({time})", time=f"{now:%H:%M}"), "primary"),
             opt("earlier", self._from_day(t, today), "neutral"),
             opt("cancel", _("Cancel"), "neutral")],
            default="now", cancel="cancel", icon="warning",
            details={"start_iso": _iso(earlier), "elapsed_minutes": minutes},
            timer=self.timer_state())

    @staticmethod
    def _now_or_earlier(t: str, earlier: datetime, today: bool) -> str:
        return _("Start the shift now, or from {time} today ({date})?" if today else
                 "Start the shift now, or from {time} yesterday ({date})?",
                 time=t, date=i18n.strftime(earlier, "%a %d %b"))

    @staticmethod
    def _from_day(t: str, today: bool) -> str:
        return _("From today {time}" if today else "From yesterday {time}", time=t)

    @staticmethod
    def _overlaps(entry, before=None) -> list:
        """Saved entries that *entry* overlaps. When editing (*before* is the
        stored version), overlaps it already had aren't reported again."""
        others = storage.load_all_entries()
        hits = overlapping(entry, others)
        if before is not None and hits:
            known = {o.id for o in overlapping(before, others)}
            if all(o.id in known for o in hits):
                return []
        return hits

    @staticmethod
    def _overlap_lines(hits) -> str:
        lines = [f"• {o.job_shift or '—'} {describe(o)}" for o in hits[:3]]
        if len(hits) > 3:
            lines.append(_("• and {n} more", n=len(hits) - 3))
        return "\n".join(lines)

    @staticmethod
    def _overlap_head(hits) -> str:
        return _n(len(hits), "This shift overlaps another entry:",
                  "This shift overlaps {n} other entries:")

    def _overlap_confirm(self, hits) -> dict:
        return R.needs_confirm(
            "overlap", _("Overlapping shift"),
            f"{self._overlap_head(hits)}\n\n{self._overlap_lines(hits)}\n\n"
            + _("Both would count on the timesheet. Save it anyway?"),
            [opt("save", _("Save anyway"), "neutral"), opt("cancel", _("Go back"), "primary")],
            default="cancel", cancel="cancel", icon="warning",
            details={"overlaps": len(hits)})

    def _overlap_warning(self, entry) -> dict:
        """Extra payload for a shift saved without asking (timer stop,
        recovery): the UI shows it as a warning toast."""
        try:
            hits = self._overlaps(entry)
        except (OSError, ValueError):
            return {}
        if not hits:
            return {}
        return {"overlap_warning":
                f"{self._overlap_head(hits)}\n{self._overlap_lines(hits)}"}

    # ── app / lifecycle ──────────────────────────────────────────

    def changelog(self, current_version: str) -> list[dict] | None:
        """Versions newer than the last one run, newest first (or None), and
        records *current_version* as seen."""
        import changelog as cl
        last = storage.get_last_seen_version()
        if last != current_version:   # an unchanged version writes nothing
            try:
                storage.set_last_seen_version(current_version)
            except OSError as exc:
                storage.append_error_log(f"could not store last_seen_version: {exc}")
        if last is None or last == current_version:
            return None
        newer = [v for v in cl.CHANGELOG if _ver_tuple(v) > _ver_tuple(last)]
        if not newer:
            return None
        newer.sort(key=_ver_tuple, reverse=True)
        return [{"version": v, "items": list(cl.CHANGELOG[v])} for v in newer]

    @staticmethod
    def _take_data_recovery() -> dict | None:
        """The note left by storage when a damaged data.json was replaced
        by a backup, shown to the user once."""
        note, storage.last_recovery = storage.last_recovery, None
        return note

    def bootstrap(self, version: str, frozen: bool = False, dev: bool = False) -> dict:
        with self._lock:
            changelog = self.changelog(version)
            try:
                storage.settle_pay_rates()
            except (OSError, ValueError) as exc:
                storage.append_error_log(f"could not settle pay rates: {exc}")
            recovery = self.recovery()
            now = self._now()
            return R.ok(data={
                "version": version, "frozen": bool(frozen), "dev": bool(dev),
                "today": now.date().isoformat(), "now_epoch_ms": _epoch_ms(now),
                "settings": self._settings(), "shifts": storage.get_job_shift_list(),
                "timer": self.timer_state(), "dlc": self.dlc_status(),
                "changelog": changelog, "recovery": recovery,
                "data_recovery": self._take_data_recovery(),
                "month": {"year": now.year, "month": now.month},
                "error_log": storage.ERROR_LOG, "data_dir": storage.DATA_DIR,
                "shifts_file": storage.SHIFTS_FILE,
            })

    def ensure_shifts_file(self) -> str:
        with self._lock:
            storage._ensure_shifts_file()
            return storage.SHIFTS_FILE

    def close_app(self, confirm=None) -> dict:
        """Success results carry quit=True: the api layer then saves the
        window placement and destroys the window."""
        with self._lock:
            t = self._timer
            if not t.is_running:
                # the tray menu can stop the shift while the page still asks
                # about it: Stay open keeps the window, anything else closes
                if answer(confirm, "close_running") == "cancel":
                    return R.cancelled(timer=self.timer_state())
                return R.ok(quit=True)
            token, pressed = self._press_token(confirm, t.start_dt, self._now())
            try:
                choice = answer(confirm, "close_running", token)
            except Stale:
                return R.stale(timer=self.timer_state())
            if choice is None:
                end, at_pause = self._stop_end(pressed)
                minutes = _elapsed_minutes(t.start_dt, end)
                state = (_("A shift is paused (started {start}, paused since {since}).",
                           start=f"{t.start_dt:%H:%M}", since=f"{end:%H:%M}") if at_pause else
                         _("A shift is running (started {start}, {duration} ago).",
                           start=f"{t.start_dt:%H:%M}", duration=format_duration(minutes)))
                return R.needs_confirm(
                    "close_running", _("Shift still running"),
                    "\n".join([
                        state, "",
                        _("Stop, save & close  →  save the shift, then close"),
                        _("Close anyway  →  the shift will be recovered on next open"),
                        _("Stay open  →  keep it paused" if at_pause else
                          "Stay open  →  keep working")]),
                    [opt("stop_close", _("Stop, save & close"), "primary"),
                     opt("close", _("Close anyway"), "neutral"),
                     opt("cancel", _("Stay open"), "neutral")],
                    default="stop_close", cancel="cancel", icon="warning", token=token,
                    details={"start_iso": _iso(t.start_dt), "elapsed_minutes": minutes})
            if choice == "close":
                return R.ok(quit=True)
            if choice != "stop_close":
                return R.cancelled(timer=self.timer_state())
            result = self.timer_stop("close", confirm)
            if result["status"] in ("saved", "discarded"):
                result["quit"] = True
            return result

    # ── timer ────────────────────────────────────────────────────

    def get_timer(self) -> dict:
        return R.ok(timer=self.timer_state())

    def timer_start(self, mode: str, time: str | None = None,
                    job_shift: str | None = None, confirm=None) -> dict:
        with self._lock:
            if self._timer.is_running:
                return R.error("already_running", _("A shift is already running."),
                               timer=self.timer_state())
            if self._session_pending():
                return R.error("recovery_pending",
                               _("An unfinished shift from last time needs to be "
                                 "saved, resumed or discarded first."),
                               timer=self.timer_state())
            try:
                typed = storage.clean_job_shift(job_shift)
            except ValueError as exc:
                return R.invalid("job_shift", str(exc), timer=self.timer_state())
            js = (typed or storage.get_default_job_shift() or "").strip() or "—"
            now = self._now().replace(microsecond=0)
            if mode == "now":
                start = now
            elif mode == "at":
                t = parse_time_input(time or "")
                if t is None:
                    return R.invalid("time", _("Start time must be a valid time (e.g. 09:30)."),
                                     timer=self.timer_state())
                h, m = map(int, t.split(":"))
                earlier = resolve_start_time(h, m, now)
                if not start_time_needs_confirm(h, m, now):
                    start = earlier
                    if start_far_behind(earlier, now):
                        choice = answer(confirm, "start_backdate")
                        if choice is None:
                            return self._backdate_confirm(t, earlier, now)
                        if choice == "now":
                            start = now
                        elif choice != "earlier":
                            return R.cancelled(timer=self.timer_state())
                else:
                    choice = answer(confirm, "start_ahead")
                    if choice is None:
                        today = earlier.date() == now.date()
                        return R.needs_confirm(
                            "start_ahead", _("Start time hasn't come yet"),
                            _("It's {now} now, so the next {time} is still ahead.",
                              now=f"{now:%H:%M}", time=t)
                            + "\n\n" + self._now_or_earlier(t, earlier, today),
                            [opt("now", _("Start now ({time})", time=f"{now:%H:%M}"), "primary"),
                             opt("earlier", self._from_day(t, today), "neutral"),
                             opt("cancel", _("Cancel"), "neutral")],
                            default="now", cancel="cancel",
                            details={"start_iso": _iso(earlier)},
                            timer=self.timer_state())
                    if choice == "now":
                        start = now
                    elif choice == "earlier":
                        start = earlier
                    else:
                        return R.cancelled(timer=self.timer_state())
            else:
                return R.invalid("mode", _("Unknown start mode."), timer=self.timer_state())
            failed = self._start(js, start)
            return failed or R.ok(timer=self.timer_state())

    def timer_stop(self, source: str = "button", confirm=None) -> dict:
        with self._lock:
            t = self._timer
            if not t.is_running:
                return R.ok(timer=self.timer_state())
            try:
                return self._stop(source, confirm)
            except Stale:
                return R.stale(timer=self.timer_state())

    @staticmethod
    def _press_token(confirm, start: datetime, now: datetime) -> tuple[str, datetime]:
        """The token for a stop's confirms and the moment STOP was pressed.
        The token is `start_iso@press_iso`, so the press time comes back with
        the answers and the shift ends at the press minute, not when the
        question was answered. A plain `start_iso` answer (older callers)
        stops at *now*; a token naming another start doesn't match (stale)."""
        base = _iso(start)
        answers = [a for a in confirm if isinstance(a, dict)] if isinstance(confirm, (list, tuple)) else []
        for a in reversed(answers):
            tok = a.get("token")
            if isinstance(tok, str) and tok.startswith(base + "@"):
                try:
                    pressed = datetime.fromisoformat(tok[len(base) + 1:])
                except ValueError:
                    continue
                if pressed.tzinfo is None and pressed <= now:
                    # pressed with the PC's clock behind the start: the answer
                    # counts, but that time can't end the shift
                    return tok, pressed if pressed >= start else now
        if any(a.get("token") == base for a in answers):
            return base, now
        return f"{base}@{_iso(now)}", now

    def _stop_end(self, pressed: datetime) -> tuple[datetime, bool]:
        """When a STOP pressed at *pressed* ends the shift, and whether that's
        the start of the pause going on: nothing was worked after it."""
        since = self._timer.paused_since
        # by the second, like the press time in the token
        if since is None or timer_module.elapsed_between(since.replace(microsecond=0), pressed) < 0:
            return pressed, False
        return since, True

    def _stop(self, source: str, confirm) -> dict:
        t = self._timer
        start, job_shift = t.start_dt, t.job_shift
        token, pressed = self._press_token(confirm, start, self._now())
        now, at_pause = self._stop_end(pressed)
        elapsed = timer_module.elapsed_between(start, now)
        minutes = max(0, int(elapsed // 60))
        details = {"start_iso": _iso(start), "elapsed_minutes": minutes}
        # the entry keeps HH:MM only, so the limits go by whole clock minutes:
        # 09:00:30 → 09:00:10 next day is 1439 elapsed but 1440 on the sheet
        wall = _wall_minutes(start, now)
        long = is_long_shift(wall)
        # for the questions below; a paused shift isn't running, and "keep"
        # leaves it paused
        began, clock_in = i18n.strftime(start, "%a %d %b %H:%M"), f"{start:%H:%M}"
        duration = format_duration(minutes)

        if elapsed <= -MIN_SHIFT_SECONDS:
            # the PC's clock went back to before the start: not a mis-click,
            # so the shift stays as it is, pauses and session.json too
            return R.error(
                "clock_behind",
                _("The computer's clock shows {now}, which is before the shift started "
                  "({start}), so nothing was saved and the timer is still on. Set the "
                  "clock right or change the start time, then stop again.",
                  now=f"{i18n.day_prefix(now, start)}{now:%H:%M}",
                  start=f"{i18n.day_prefix(start, now)}{clock_in}"),
                timer=self.timer_state())

        if source == "shortcut":
            choice = answer(confirm, "stop_shift", token)
            if choice is None:
                return R.needs_confirm(
                    "stop_shift", _("Stop shift?"),
                    _("Stop the shift started at {start} and save it? It ends "
                      "at {end}, when it was paused.",
                      start=clock_in, end=f"{now:%H:%M}") if at_pause else
                    _("Stop the shift started at {start} ({duration} ago) and save it?",
                      start=clock_in, duration=duration),
                    [opt("stop", _("Yes"), "primary"), opt("keep", _("No"), "neutral")],
                    default="stop", cancel="keep",
                    icon="warning" if long else "question", token=token, details=details,
                    timer=self.timer_state())
            if choice != "stop":
                return R.cancelled(timer=self.timer_state())

        if elapsed < MIN_SHIFT_SECONDS:
            self._end_shift()
            return R.discarded(_("Shift under a minute — not saved"), timer=self.timer_state())

        if wall >= MAX_ENTRY_MINUTES:
            capped = _end_after(start, 8 * 60)
            choice = answer(confirm, "over_24h", token)
            if choice is None:
                return R.needs_confirm(
                    "over_24h", _("Shift over 24 hours"),
                    _("This shift started {start} and was paused after {duration}, longer "
                      "than one entry can hold." if at_pause else
                      "This shift has been running for {duration} (since {start}), longer "
                      "than one entry can hold.", start=began, duration=duration)
                    + "\n\n"
                    + _("Save it ending at the 8-hour mark ({time}) and fix "
                        "the end time in the table, or discard it?", time=f"{capped:%H:%M}"),
                    [opt("save", _("Save until {time}", time=f"{capped:%H:%M}"), "primary"),
                     opt("discard", _("Discard"), "danger"),
                     opt("keep", _("Keep paused" if at_pause else "Keep running"), "neutral")],
                    default="keep", cancel="keep", icon="warning", token=token,
                    details={**details, "capped_end": f"{capped:%H:%M}"},
                    timer=self.timer_state())
            if choice == "discard":
                sure = answer(confirm, "discard_shift", token)
                if sure is None:
                    return self._discard_confirm(token, details, timer=self.timer_state())
                if sure == "discard":
                    self._end_shift()
                    return R.discarded(_("Shift discarded"), timer=self.timer_state())
                return R.cancelled(timer=self.timer_state())
            if choice != "save":
                return R.cancelled(timer=self.timer_state())
            now, at_pause = capped, False
        elif source in ("button", "tray") and long:
            choice = answer(confirm, "long_shift", token)
            if choice is None:
                return R.needs_confirm(
                    "long_shift", _("Long shift"),
                    _("This shift started {start} and was paused after {duration}.\n\n"
                      "Stop and save it?\n\nNo keeps it paused." if at_pause else
                      "This shift has been running for {duration} (since {start}).\n\n"
                      "Stop and save it?\n\nNo keeps the timer running.",
                      start=began, duration=duration),
                    [opt("stop", _("Yes"), "primary"), opt("keep", _("No"), "neutral")],
                    default="stop", cancel="keep", icon="warning", token=token,
                    details=details, timer=self.timer_state())
            if choice != "stop":
                return R.cancelled(timer=self.timer_state())

        result = self._save_stopped(start, job_shift, now)
        if at_pause and result["status"] == "saved":
            result["ended_at_pause"] = True
        return result

    @staticmethod
    def _auto_break(entry):
        """Settings → Automatic break on a timer shift. Never stops it from
        being saved: whatever goes wrong here saves it without a break."""
        try:
            apply_break_rule(entry, storage.get_break_rule())
        except Exception as exc:  # noqa: BLE001 - never lose the shift over a break
            storage.append_error_log(f"automatic break failed, saved without: {exc!r}")
            entry.break_minutes, entry.break_auto = 0, False

    @staticmethod
    def _paused_minutes(start: datetime, end: datetime, pauses) -> int:
        """Minutes of start–end spent paused, to the nearest one."""
        if not pauses:
            return 0
        try:
            epoch = timer_module._epoch
            seconds = timer_module.paused_seconds(pauses, epoch(start), epoch(end))
            return int(seconds / 60 + 0.5)
        except Exception as exc:  # noqa: BLE001 - never lose the shift over a pause
            storage.append_error_log(f"pauses could not be read, saved without: {exc!r}")
            return 0

    @staticmethod
    def _set_break(entry, paused: int, round_step: int | None = None):
        """The break of a timer shift: the automatic one, or the *paused*
        minutes when they're longer (the automatic break is the least that's
        taken off). A pause that wins is a typed break, so later edits keep
        it. With *round_step* (rounding is on), the pause of a shift that's a
        whole step long goes to the nearest 15 minutes, or the paid time
        wouldn't be whole after all."""
        ShiftController._auto_break(entry)
        gross = gross_minutes(entry)
        if round_step and gross % round_step == 0:
            rounded = (paused + 7) // 15 * 15
            if rounded < gross:
                paused = rounded
        paused = min(paused, gross - 1)
        if paused > entry.break_minutes:
            entry.break_minutes, entry.break_auto = paused, False
        elif paused > 0:
            # what stays when a later edit takes the automatic break away
            entry.paused_minutes = paused

    @staticmethod
    def _timer_entry(start: datetime, job_shift: str, end: datetime, pauses=()) -> tuple:
        """The entry a timer shift start–end is saved as, with its times
        rounded while Settings → Round shift times is on, and the payload
        that says so: {"rounded": {before, token}}, where *before* is the
        entry with the exact times and break and *token* the saved one's
        fingerprint, so "Keep exact" is a revert_entry(before, token). The
        times can be the same when only a pause was rounded. {"clock_change":
        minutes} says how much longer (or, negative, shorter) than it took
        the shift is by the clock, when the clocks changed during it; the pay
        goes by the clock. Rounding never stops a shift from being saved: an
        unreadable setting saves it exact.
        The break goes by the times it's saved with (see _set_break)."""
        t_in, time_out = start.strftime("%H:%M"), end.strftime("%H:%M")
        paused = ShiftController._paused_minutes(start, end, pauses)
        entry = storage.WorkEntry(
            id=storage.new_entry_id(), date=start.strftime("%Y-%m-%d"),
            job_shift=job_shift, time_in=t_in, time_out=time_out)
        try:
            rule = storage.get_rounding()
        except (OSError, ValueError):
            rule = None
        try:
            times = (round_shift(t_in, time_out, rule["mode"], rule["step"])
                     if rule and rule["enabled"] else None)
        except Exception as exc:  # noqa: BLE001 - never lose the shift over rounding
            storage.append_error_log(f"rounding failed, saved the exact times: {exc!r}")
            times = None
        said = {}
        moved = (end - start).total_seconds() - timer_module.elapsed_between(start, end)
        if round(moved / 60):
            said["clock_change"] = round(moved / 60)
        exact = copy.copy(entry)
        ShiftController._set_break(exact, paused)
        if times is not None:
            entry.time_in, entry.time_out = times
        ShiftController._set_break(entry, paused,
                                   rule["step"] if rule and rule["enabled"] else None)
        if times is None and entry.break_minutes == exact.break_minutes:
            return exact, said
        return entry, {**said, "rounded": {"before": stored_entry_dict(exact),
                                           "token": _fingerprint(entry)}}

    def _save_stopped(self, start: datetime, job_shift: str, end: datetime) -> dict:
        """Stop the running shift and save it as start–end (rounded while
        that's on), the time it was paused as its break."""
        t = self._timer
        pauses = t.pauses
        entry, said = self._timer_entry(start, job_shift, end, pauses)
        t.stop()
        self._mark_saved(entry.id)
        try:
            storage.save_entry(entry)
        except OSError as exc:
            # session.json is still on disk; keep the shift running so the
            # user can press STOP again
            try:
                t.start(job_shift, start_time=start, pauses=pauses)
            except OSError:
                pass
            return R.error("save_failed",
                           _failed(_("The shift could not be saved and is still running."),
                                   exc, _LOCKED_STOP),
                           timer=self.timer_state())
        self._clear_session()
        return R.saved(entry=self._row(entry), timer=self.timer_state(), **said,
                       **self._overlap_warning(entry))

    @staticmethod
    def _discard_confirm(token: str, details: dict | None = None, **payload) -> dict:
        return R.needs_confirm(
            "discard_shift", _("Discard shift"),
            _("Discard this shift? It will not be saved."),
            [opt("discard", _("Discard"), "danger"), opt("cancel", _("Cancel"), "neutral")],
            default="cancel", cancel="cancel", icon="warning", token=token,
            details=details, **payload)

    def timer_discard(self, confirm=None) -> dict:
        with self._lock:
            t = self._timer
            if not t.is_running:
                return R.error("not_running", _("No shift is running."), timer=self.timer_state())
            token = _iso(t.start_dt)
            try:
                choice = answer(confirm, "discard_shift", token)
            except Stale:
                return R.stale(timer=self.timer_state())
            if choice is None:
                return self._discard_confirm(token, {"start_iso": token},
                                             timer=self.timer_state())
            if choice != "discard":
                return R.cancelled(timer=self.timer_state())
            self._end_shift()
            return R.discarded(_("Shift discarded"), timer=self.timer_state())

    # ── pause ────────────────────────────────────────────────────

    def timer_pause(self) -> dict:
        """Stop the clock for a break; pausing twice changes nothing."""
        return self._set_paused(True)

    def timer_resume(self) -> dict:
        return self._set_paused(False)

    def _set_paused(self, on: bool) -> dict:
        with self._lock:
            t = self._timer
            if not t.is_running:
                return R.error("not_running", _("No shift is running."), timer=self.timer_state())
            now = self._now()
            if on and not t.is_paused and \
                    timer_module.elapsed_between(t.start_dt, now) <= -MIN_SHIFT_SECONDS:
                # paused at its own start, the shift would later end there
                # and be thrown away as under a minute
                return R.error(
                    "clock_behind",
                    _("The computer's clock shows {now}, which is before the shift started "
                      "({start}), so the shift was not paused and the timer is still on. Set "
                      "the clock right or change the start time, then pause again.",
                      now=f"{i18n.day_prefix(now, t.start_dt)}{now:%H:%M}",
                      start=f"{i18n.day_prefix(t.start_dt, now)}{t.start_dt:%H:%M}"),
                    timer=self.timer_state())
            try:
                (t.pause if on else t.resume)(now)
            except OSError as exc:
                return R.error("save_failed",
                               _failed(_("The shift could not be paused:" if on else
                                         "The shift could not be resumed:"), exc),
                               timer=self.timer_state())
            return R.ok(timer=self.timer_state())

    # ── running shift: stop at a past time, fix the start or job ─────

    def timer_stop_at(self, end: str, confirm=None) -> dict:
        """Stop and save the running shift as ending at *end* (HH:MM), the
        first such time after the start. A time still ahead is refused."""
        with self._lock:
            t = self._timer
            if not t.is_running:
                return R.error("not_running", _("No shift is running."), timer=self.timer_state())
            t_out = parse_time_input(end or "")
            if t_out is None:
                return R.invalid("end", _("End time must be a valid time (e.g. 17:00)."),
                                 timer=self.timer_state())
            start, job_shift = t.start_dt, t.job_shift
            t_in = start.strftime("%H:%M")
            minutes = entry_minutes(t_in, t_out)
            if minutes == 0:
                return R.invalid("end", _("End time must be after the start ({time}).", time=t_in),
                                 timer=self.timer_state())
            now = self._now()
            if _wall_minutes(start, now) < minutes:
                return R.invalid("end", _("{time} hasn't come yet (it's {now} now).",
                                          time=t_out, now=f"{now:%H:%M}"),
                                 timer=self.timer_state())
            if is_long_shift(minutes):
                token = _iso(start)
                try:
                    choice = answer(confirm, "long_entry", token)
                except Stale:
                    return R.stale(timer=self.timer_state())
                if choice is None:
                    return self._long_entry_confirm(t_in, t_out, minutes, token,
                                                    timer=self.timer_state())
                if choice != "save":
                    return R.cancelled(timer=self.timer_state())
            return self._save_stopped(start, job_shift, _end_after(start, minutes))

    def timer_adjust(self, start_iso: str, time: str | None = None,
                     job_shift: str | None = None, confirm=None) -> dict:
        """Move the running shift's start to *time* (the last HH:MM at or
        before now) and/or change its job. *start_iso* is the start the user
        saw; another one means the shift changed meanwhile."""
        with self._lock:
            t = self._timer
            if not t.is_running:
                return R.error("not_running", _("No shift is running."), timer=self.timer_state())
            old = t.start_dt
            if start_iso != _iso(old):
                return R.stale(timer=self.timer_state())
            try:
                typed = storage.clean_job_shift(job_shift)
            except ValueError as exc:
                return R.invalid("job_shift", str(exc), timer=self.timer_state())
            job = t.job_shift if job_shift is None else (typed or "—")
            start = old
            if time is not None:
                tm = parse_time_input(time)
                if tm is None:
                    return R.invalid("time", _("Start time must be a valid time (e.g. 09:30)."),
                                     timer=self.timer_state())
                now = self._now().replace(microsecond=0)
                h, m = map(int, tm.split(":"))
                if start_time_needs_confirm(h, m, now):
                    return R.invalid("time", _("{time} hasn't come yet (it's {now} now).",
                                               time=tm, now=f"{now:%H:%M}"),
                                     timer=self.timer_state())
                start = resolve_start_time(h, m, now)
                if start.replace(second=0) == old.replace(second=0, microsecond=0):
                    start = old
                since = t.paused_since
                # by the minute, as the message says it: a start in the pause's
                # own minute would leave seconds of work, and STOP drops those
                if (since is not None and start != old and timer_module.elapsed_between(
                        start, since.replace(second=0, microsecond=0)) <= 0):
                    return R.invalid("time", _("The shift was paused at {time}, so it "
                                               "has to start before that.",
                                               time=f"{since:%H:%M}"),
                                     timer=self.timer_state())
                if start < old and start_far_behind(start, now):
                    try:
                        choice = answer(confirm, "start_backdate", start_iso)
                    except Stale:
                        return R.stale(timer=self.timer_state())
                    if choice is None:
                        today = start.date() == now.date()
                        # what the clock will show: pauses left out
                        worked = max(0, _wall_minutes(start, now)
                                     - self._paused_minutes(start, now, t.pauses))
                        return R.needs_confirm(
                            "start_backdate", _("Move the start that far back?"),
                            _("It's {now} now. Starting from {time} today puts {duration} "
                              "on the timer." if today else
                              "It's {now} now. Starting from {time} yesterday puts {duration} "
                              "on the timer.",
                              now=f"{now:%H:%M}", time=tm, duration=format_duration(worked)),
                            [opt("earlier", self._from_day(tm, today), "primary"),
                             opt("cancel", _("Keep {time}", time=f"{old:%H:%M}"), "neutral")],
                            default="cancel", cancel="cancel", icon="warning",
                            token=start_iso,
                            details={"start_iso": _iso(start), "elapsed_minutes": worked},
                            timer=self.timer_state())
                    if choice != "earlier":
                        return R.cancelled(timer=self.timer_state())
            if start == old and job == t.job_shift:
                return R.ok(timer=self.timer_state())
            try:
                t.set_start(start, job)
            except OSError as exc:
                return R.error("save_failed",
                               _failed(_("The change could not be saved:"), exc),
                               timer=self.timer_state())
            return R.ok(timer=self.timer_state())

    # ── crash recovery ───────────────────────────────────────────

    def recovery(self) -> dict | None:
        """The unfinished shift in session.json (Recovery), or None. An
        unreadable session file is removed."""
        with self._lock:
            if self._timer.is_running:
                return None
            session = self._read_session()
            if session is None:
                return None
            start = _session_start(session)
            if start is None:
                self._set_aside_session()
                return None
            job_shift = session.get("job_shift")
            if self._already_saved(session):
                # saved by STOP or a recovery save whose session.json
                # couldn't be removed: offering it again would duplicate it
                storage.append_error_log(
                    f"session.json from {_iso(start)} was already saved; removed it")
                self._clear_session()
                return None
            now = self._now()
            pauses = self._session_pauses(session, start)
            limit = RECOVERY_LIMIT
            if pauses and pauses[-1][1] is None:
                # the work ended when the pause began, a known time: only one
                # too long to save falls back to the 8-hour mark
                since = timer_module._from_epoch(pauses[-1][0])
                now, limit = min(since, now), timedelta(minutes=MAX_ENTRY_MINUTES)
            over_limit = timer_module.elapsed_between(start, now) >= limit.total_seconds()
            suggested = start + RECOVERY_LIMIT if over_limit else now
            return {
                "start_iso": _iso(start), "start_epoch_ms": _epoch_ms(start),
                "job_shift": job_shift if isinstance(job_shift, str) else "?",
                "elapsed_minutes": _elapsed_minutes(start, now),
                "over_limit": over_limit, "suggested_end": suggested.strftime("%H:%M"),
                "pauses": _pauses_ms(pauses),
            }

    @staticmethod
    def _session_pauses(session: dict, start: datetime) -> list[list]:
        return timer_module.clean_pauses(session.get("pauses"), timer_module._epoch(start))

    # get_recovery: re-offer recovery without re-running bootstrap
    def get_recovery(self) -> dict:
        """The pending recovery and the timer, re-read without bootstrap's
        writes. Also hands over a data.json repair note left since then."""
        with self._lock:
            return R.ok(recovery=self.recovery(), timer=self.timer_state(),
                        data_recovery=self._take_data_recovery())

    def recovery_resolve(self, action: str, end: str | None = None, confirm=None) -> dict:
        with self._lock:
            rec = self.recovery()
            if rec is None:
                return R.ok(timer=self.timer_state(), recovery=None)
            # session.json again: rec's start_iso has no fold for a start in
            # the repeated DST hour, and its pauses are in whole milliseconds
            session = self._read_session() or {}
            start = _session_start(session) or datetime.fromisoformat(rec["start_iso"])
            pauses = self._session_pauses(session, start)
            token = rec["start_iso"]

            if action == "resume":
                failed = self._start(rec["job_shift"], start, pauses)
                if failed:
                    failed["recovery"] = rec
                    return failed
                return R.ok(timer=self.timer_state(), recovery=None)

            if action == "save":
                t_out = parse_time_input(end or "")
                if t_out is None:
                    return R.invalid("end", _("End time must be a valid time (e.g. 17:00)."),
                                     timer=self.timer_state(), recovery=rec)
                t_in = start.strftime("%H:%M")
                minutes = entry_minutes(t_in, t_out)
                if minutes == 0:
                    return R.invalid("end",
                                     _("End time must be after the start ({time}).", time=t_in),
                                     timer=self.timer_state(), recovery=rec)
                if is_long_shift(minutes):
                    try:
                        choice = answer(confirm, "long_entry", token)
                    except Stale:
                        return R.stale(timer=self.timer_state(), recovery=rec)
                    if choice is None:
                        return self._long_entry_confirm(t_in, t_out, minutes, token,
                                                        timer=self.timer_state(), recovery=rec)
                    if choice != "save":
                        return R.cancelled(timer=self.timer_state(), recovery=rec)
                entry, said = self._timer_entry(start, rec["job_shift"],
                                                _end_after(start, minutes), pauses)
                self._mark_saved(entry.id)
                try:
                    storage.save_entry(entry)
                except OSError as exc:
                    return R.error("save_failed",
                                   _failed(_("The shift could not be saved:"), exc,
                                           _LOCKED_RESUME),
                                   timer=self.timer_state(),
                                   recovery={**rec, "suggested_end": t_out})
                self._clear_session()
                return R.saved(entry=self._row(entry), timer=self.timer_state(),
                               recovery=None, **said, **self._overlap_warning(entry))

            if action == "discard":
                try:
                    choice = answer(confirm, "discard_shift", token)
                except Stale:
                    return R.stale(timer=self.timer_state(), recovery=rec)
                if choice is None:
                    return self._discard_confirm(
                        token, {"start_iso": token, "elapsed_minutes": rec["elapsed_minutes"]},
                        timer=self.timer_state(), recovery=rec)
                if choice != "discard":
                    return R.cancelled(timer=self.timer_state(), recovery=rec)
                self._clear_session()
                return R.discarded(_("Shift discarded"), timer=self.timer_state(),
                                   recovery=None)

            return R.invalid("action", _("Unknown recovery action."),
                             timer=self.timer_state(), recovery=rec)

    # ── entries ──────────────────────────────────────────────────

    def list_month(self, year: int, month: int) -> dict:
        try:
            first = date(int(year), int(month), 1)
        except (TypeError, ValueError):
            return R.invalid("month", _("Not a valid month."))
        with self._lock:
            entries = sorted(storage.load_month(first.year, first.month),
                             key=lambda e: (e.date, e.time_in))
            rates = storage.get_pay_rates()
            # an overnight shift on the last day of the previous month can
            # overlap the 1st, so the neighbouring days are compared too
            lo = (first - timedelta(days=1)).isoformat()
            hi = (date(first.year + first.month // 12, first.month % 12 + 1, 1)).isoformat()
            saved = storage.load_all_entries()
            nearby = [e for e in saved if lo <= e.date <= hi]
            # hi is the 1st of the next month
            absences = [a for a in self._absences()
                        if a["from"] < hi and a["to"] >= first.isoformat()]
            running = self.clock()
            open_start = running["start"] if running else None
            if open_start is None and self._session_pending():
                # a shift waiting to be recovered has its day too
                open_start = _session_start(timer_module.load_saved_session() or {})
            no_shift = missing.missing_days(
                saved, absences, storage.get_balance_rule()["days"], first.year, first.month,
                self._now().date(),
                busy=[open_start.date().isoformat()] if open_start else ())
        rows, extra = [], []
        pay = Pay()
        for e in entries:
            row = entry_row(e, rates)
            extra.append(rates.extra(e))
            row["supplement_exact"] = extra[-1]   # so a filtered list adds up the same
            pay.add(row["minutes"] or 0, row["rate"], extra[-1])
            hits = overlapping(e, nearby)
            row["overlap"] = bool(hits)
            # which shifts it clashes with, so the list can name and jump to them
            row["overlap_with"] = [{"id": o.id, "date": o.date, "job_shift": o.job_shift,
                                    "time_in": o.time_in, "time_out": o.time_out}
                                   for o in hits]
            rows.append(row)
        weeks: dict[tuple[int, int], dict] = {}
        week_pay: dict[tuple[int, int], Pay] = {}
        for row, more in zip(rows, extra):
            try:
                key = week_key(date.fromisoformat(row["date"]))
            except ValueError:
                continue
            w = weeks.setdefault(key, {"key": f"{key[0]}-W{key[1]:02d}", "iso_year": key[0],
                                       "week": key[1], "entry_ids": [], "minutes": 0,
                                       "earnings": 0.0})
            w["entry_ids"].append(row["id"])
            w["minutes"] += row["minutes"] or 0
            week_pay.setdefault(key, Pay()).add(row["minutes"] or 0, row["rate"], more)
        for key, w in weeks.items():
            w["earnings"] = money(week_pay[key].total)
        return R.ok(data={
            "year": first.year, "month": first.month, "label": i18n.strftime(first, "%B %Y"),
            "pay_rate": rates.current(), "entries": rows,
            "weeks": [weeks[k] for k in sorted(weeks)],
            "total_minutes": sum(r["minutes"] or 0 for r in rows),
            "earnings": money(pay.total),
            "holidays": holidays.holidays_in_month(first.year, first.month),
            "absences": absences,
            "missing_days": no_shift,
        })

    def get_entry(self, entry_id: str) -> dict:
        with self._lock:
            entry = self._find(entry_id)
        return R.ok(entry=self._row(entry)) if entry else self._not_found()

    @staticmethod
    def _settle_break(entry, stored) -> dict | None:
        """The break of *entry* after an edit of *stored* (None: it's new),
        or an invalid result. Entries made before a rule keep what they
        have, and so does one whose times didn't change."""
        if stored is not None and _same_times(entry, stored):
            return None
        gross = gross_minutes(entry)
        # a shift that had no end yet gets its break as it's closed
        if stored is None or entry.break_auto or gross_minutes(stored) <= 0:
            apply_break_rule(entry, storage.get_break_rule())
        elif gross <= 0:
            entry.break_minutes = 0
        elif entry.break_minutes >= gross:
            return R.invalid("break_minutes",
                             _("The {n} min break doesn't fit in a {duration} shift. "
                               "Shorten the break first.",
                               n=entry.break_minutes, duration=format_duration(gross)))
        return None

    @staticmethod
    def _typed_break(draft: dict, gross: int) -> dict | None:
        """An invalid result when the break typed in *draft* can't be right."""
        brk = draft["break_minutes"]
        if type(brk) is not int or brk < 0:
            return R.invalid("break_minutes", _("Break must be whole minutes (e.g. 30)."))
        if brk and gross <= 0:
            return R.invalid("break_minutes", _("Add an end time to save a break."))
        if brk and brk >= gross:
            return R.invalid("break_minutes", _("The break must be shorter than the shift."))
        return None

    def save_entry(self, draft: dict, confirm=None) -> dict:
        """Create or edit an entry. The break: `break_minutes` is one the
        user typed; `break_auto: true`, or a new entry without either, goes
        by Settings → Automatic break; an edit without either keeps it."""
        draft = draft if isinstance(draft, dict) else {}
        d = parse_shift_date(str(draft.get("date") or ""), self._now().date())
        if d is None:
            return R.invalid("date", _("Enter the date as YYYY-MM-DD or D.M.YYYY "
                                       "(e.g. 2026-09-23 or 23.9.2026)."))
        t_in = parse_time_input(str(draft.get("time_in") or ""))
        if t_in is None:
            return R.invalid("time_in", _("Time In must be a valid time (e.g. 09:30)."))
        out_raw = str(draft.get("time_out") or "").strip()
        t_out = parse_time_input(out_raw) if out_raw else ""
        if t_out is None:
            return R.invalid("time_out", _("Time Out must be a valid time (e.g. 17:00)."))
        try:
            job_shift = storage.clean_job_shift(draft.get("job_shift"))
        except ValueError as exc:
            # an entry imported before the name rules can hold a job they
            # refuse; editing its times must not fail on a job left as is
            try:
                kept = self._kept_job(draft)
            except OSError as os_exc:
                return R.error("save_failed",
                               _failed(_("The entry could not be saved:"), os_exc,
                                       _LOCKED_SAVE))
            if kept is None:
                return R.invalid("job_shift", str(exc))
            job_shift = kept
        try:
            note = storage.clean_note(draft.get("note"))
        except ValueError as exc:
            return R.invalid("note", str(exc))
        by_rule = draft.get("break_auto") is True
        typed_break = not by_rule and draft.get("break_minutes") is not None
        if typed_break:
            problem = self._typed_break(draft, entry_minutes(t_in, t_out))
            if problem:
                return problem
        if t_out:
            minutes = entry_minutes(t_in, t_out)
            if is_long_shift(minutes):
                choice = answer(confirm, "long_entry")
                if choice is None:
                    return self._long_entry_confirm(t_in, t_out, minutes)
                if choice != "save":
                    return R.cancelled()
        entry = storage.WorkEntry(
            id=str(draft.get("id") or "") or storage.new_entry_id(), date=d,
            job_shift=job_shift,
            time_in=t_in, time_out=t_out, note=note)
        with self._lock:
            choice = answer(confirm, "overlap")
            if choice is not None and choice != "save":
                return R.cancelled()
            try:
                # the reads hit data.json too: a locked file gets the same
                # save_failed message as the write
                # editing keeps what a newer version stored on the entry
                stored = self._find(entry.id) if draft.get("id") else None
                if stored is not None:
                    entry.extra = dict(stored.extra)
                    if "note" not in draft:   # a draft without the field keeps it
                        entry.note = stored.note
                    entry.break_minutes = stored.break_minutes
                    entry.break_auto = stored.break_auto
                    entry.paused_minutes = stored.paused_minutes
                if typed_break or by_rule:   # chosen by hand, so the pause no longer counts
                    entry.paused_minutes = 0
                if typed_break:
                    entry.break_minutes, entry.break_auto = draft["break_minutes"], False
                elif by_rule:
                    apply_break_rule(entry, storage.get_break_rule())
                else:
                    problem = self._settle_break(entry, stored)
                    if problem:
                        return problem
                if choice is None:
                    hits = self._overlaps(entry, stored)
                    if hits:
                        return self._overlap_confirm(hits)
                storage.save_entry(entry)
            except OSError as exc:
                return R.error("save_failed",
                               _failed(_("The entry could not be saved:"), exc,
                                       _LOCKED_SAVE))
        # token + before let the UI undo this save (§6.6)
        return R.saved(entry=self._row(entry), token=_fingerprint(entry),
                       before=stored_entry_dict(stored) if stored is not None else None)

    def _kept_job(self, draft: dict) -> str | None:
        """The stored job of the entry *draft* edits when the draft sends it
        back unchanged, else None. "Unchanged" allows what the text field
        does to it on the way: trimmed, and line breaks dropped (a one-line
        input strips them)."""
        typed = draft.get("job_shift")
        entry_id = draft.get("id")
        if not isinstance(typed, str) or not entry_id:
            return None
        with self._lock:
            stored = self._find(str(entry_id))
        job = stored.job_shift if stored is not None else None
        if not isinstance(job, str):
            return None
        shown = job.replace("\r", "").replace("\n", "")
        return job if typed.strip() in (job, job.strip(), shown, shown.strip()) else None

    def update_entry_field(self, entry_id: str, field: str, value: str,
                           confirm=None) -> dict:
        if field not in ("time_in", "time_out"):
            return R.invalid("field", _("Only Time In and Time Out can be edited here."))
        with self._lock:
            try:
                entry = self._find(entry_id)
            except OSError as exc:
                return self._field_save_failed(exc)
            if entry is None:
                return self._not_found()
            original = getattr(entry, field)
            text = str(value or "").strip()
            token = text.split()[0] if text else ""   # drops a " +1" suffix
            parsed = parse_time_input(token) if token else None
            if parsed is None:
                if text == original:
                    return R.ok(unchanged=True)
                return R.invalid(field, _("Invalid time, not saved"))
            if parsed == original:
                return R.ok(unchanged=True)
            before = copy.copy(entry)
            setattr(entry, field, parsed)
            try:
                problem = self._settle_break(entry, before)
            except OSError as exc:
                return self._field_save_failed(exc)
            if problem:
                return problem
            if entry.time_in and entry.time_out:
                minutes = entry_minutes(entry.time_in, entry.time_out)
                if is_long_shift(minutes):
                    choice = answer(confirm, "long_entry")
                    if choice is None:
                        return self._long_entry_confirm(entry.time_in, entry.time_out,
                                                        minutes)
                    if choice != "save":
                        return R.cancelled()
            choice = answer(confirm, "overlap")
            if choice is not None and choice != "save":
                return R.cancelled()
            try:
                if choice is None:
                    hits = self._overlaps(entry, before)
                    if hits:
                        return self._overlap_confirm(hits)
                storage.update_entry(entry)
            except OSError as exc:
                return self._field_save_failed(exc)
            return R.saved(entry=self._row(entry), token=_fingerprint(entry),
                           before=stored_entry_dict(before))

    @staticmethod
    def _field_save_failed(exc) -> dict:
        return R.error("save_failed",
                       _failed(_("The change could not be saved:"), exc,
                               N_("Close any program using data.json and try again.")))

    def delete_entry(self, entry_id: str, confirm=None) -> dict:
        with self._lock:
            entry = self._find(entry_id)
            if entry is None:
                return self._not_found()
            desc = describe(entry)
            try:
                choice = answer(confirm, "delete_entry", _fingerprint(entry))
            except Stale:
                return R.stale()
            if choice is None:
                return R.needs_confirm(
                    "delete_entry", _("Delete entry"), _("Delete the shift {shift}?", shift=desc),
                    [opt("delete", _("Delete"), "danger"),
                     opt("cancel", _("Cancel"), "neutral")],
                    default="cancel", cancel="cancel", icon="warning",
                    token=_fingerprint(entry), details={"description": desc})
            if choice != "delete":
                return R.cancelled()
            try:
                storage.delete_entry(entry.id)
            except OSError as exc:
                return R.error("save_failed",
                               _failed(_("The entry could not be deleted:"), exc))
            return R.ok(_("Deleted the shift {shift}.", shift=desc), deleted=stored_entry_dict(entry),
                        description=desc)

    @staticmethod
    def _restorable(entry):
        """The WorkEntry a stored entry dict (`deleted` / `before`) stands
        for, or None when it is not one."""
        if not isinstance(entry, dict) or not all(
                isinstance(entry.get(k), str) for k in ("id", "date", "time_in")):
            return None
        # a date nothing can read would hide the entry from every month
        if not entry["id"] or parse_date_input(entry["date"]) is None:
            return None
        # the note and keys a newer version wrote (a break) come back too; a
        # restored entry is never a tombstone
        rest = {k: v for k, v in entry.items()
                if isinstance(k, str) and k not in storage.ENTRY_FIELDS and k != "deleted"}
        try:
            json.dumps(rest)
        except (TypeError, ValueError):
            return None
        return storage.WorkEntry.from_dict(
            {**rest, **{k: str(entry.get(k) or "") for k in storage.ENTRY_FIELDS}})

    def restore_entry(self, entry: dict) -> dict:
        restored = self._restorable(entry)
        if restored is None:
            return R.invalid("entry", _("That is not a saved entry."))
        desc = describe(restored)
        with self._lock:
            try:
                storage.save_entry(restored)
            except OSError as exc:
                return R.error("save_failed", _("The entry could not be restored:") + f"\n\n{exc}",
                               description=desc)
        return R.saved(_("Restored the shift {shift}.", shift=desc), entry=self._row(restored),
                       description=desc)

    def revert_entry(self, entry: dict, token: str) -> dict:
        """Undo of an edit: put back *entry* (a save's `before`) only while the
        saved entry still matches *token* (that save's `token`)."""
        restored = self._restorable(entry)
        if restored is None:
            return R.invalid("entry", _("That is not a saved entry."))
        desc = describe(restored)
        with self._lock:
            try:
                current = self._find(restored.id)
                if current is None:
                    return self._not_found()
                if not isinstance(token, str) or _fingerprint(current) != token:
                    return R.error("stale", _("That shift was changed again since, "
                                              "so the earlier change was not undone."))
                storage.save_entry(restored)
            except OSError as exc:
                return R.error("save_failed", _("The change could not be undone:") + f"\n\n{exc}",
                               description=desc)
        return R.saved(_("Undid the change to the shift {shift}.", shift=desc),
                       entry=self._row(restored), description=desc)

    # ── shifts & settings ────────────────────────────────────────

    def _settings(self) -> dict:
        rates = storage.get_pay_rates()
        rate = rates.current()
        fmt = storage.get_export_format()
        return {
            "appearance": storage.get_appearance_mode(),
            "default_start_time": storage.get_default_start_time(),
            "pay_rate": rate, "pay_rate_text": format_rate(rate),
            "pay_rates": rates.rows,
            "default_job_shift": storage.get_default_job_shift(),
            "export_format": fmt if fmt in storage.EXPORT_FORMATS else "Simple",
            "export_include_pay": storage.get_export_include_pay(),
            "export_include_names": storage.get_export_include_names(),
            **storage.get_sheet_names(),
            "rounding": storage.get_rounding(),
            "break_rule": storage.get_break_rule(),
            "reminders": storage.get_reminders(),
            "balance": storage.get_balance_rule(self._now().date()),
            "supplements": storage.get_supplements(),
            "ui_prefs": storage.get_ui_prefs(),
            "autostart": _autostart_state(),
        }

    def get_settings(self) -> dict:
        with self._lock:
            return R.ok(settings=self._settings(), shifts=storage.get_job_shift_list())

    def save_settings(self, draft: dict) -> dict:
        draft = draft if isinstance(draft, dict) else {}
        t = parse_time_input(str(draft.get("default_start_time") or ""))
        if t is None:
            return R.invalid("default_start_time",
                             _("Default start time must be a valid time (e.g. 09:30)."))
        # the whole rate history, or one new rate from today
        if "pay_rates" in draft:
            if storage._pay_rates_error(draft["pay_rates"]):
                return R.invalid("pay_rates", _("Give each pay rate a date of its own and a "
                                                "positive number (e.g. 20 or 20,50)."))
            pay = {"pay_rates": draft["pay_rates"]}
        else:
            rate = parse_pay_rate(str(draft.get("pay_rate") or ""))
            if rate is None:
                return R.invalid("pay_rate",
                                 _("Pay rate must be a positive number (e.g. 20 or 20,50)."))
            pay = {"pay_rate": rate}
        values = {
            "default_start_time": t, **pay,
            "default_job_shift": str(draft.get("default_job_shift") or "").strip(),
            "export_include_pay": bool(draft.get("export_include_pay")),
        }
        fmt = draft.get("export_format")
        if fmt is not None:
            if fmt not in storage.EXPORT_FORMATS:
                return R.invalid("export_format", _("Export format must be Simple or Full."))
            values["export_format"] = fmt
        if draft.get("appearance") in storage.APPEARANCE_MODES:
            values["appearance_mode"] = draft["appearance"]
        if "export_include_names" in draft:  # optional: left out = unchanged
            values["export_include_names"] = bool(draft["export_include_names"])
        for key in storage.SHEET_NAME_KEYS:  # optional: left out = unchanged
            if key in draft:
                problem = storage._sheet_name_error(key, draft[key])
                if problem:
                    return R.invalid(key, _("Names can't contain control characters.")
                                     if "control" in problem else
                                     _("Keep names to at most {max} characters.",
                                       max=storage.SHEET_NAME_MAX))
                values[key] = draft[key]
        if "rounding" in draft:  # optional: left out = unchanged
            if storage._rounding_error(draft["rounding"]):
                return R.invalid("rounding", _("Rounding must be up, down or to the nearest "
                                               "15, 30 or 60 minutes."))
            values["rounding"] = draft["rounding"]
        if "break_rule" in draft:  # optional: left out = unchanged
            if storage._break_rule_error(draft["break_rule"]):
                return R.invalid("break_rule", _("The break must be 1 to {max} minutes and "
                                                 "shorter than the shift it's for.",
                                                 max=storage.BREAK_MAX))
            values["break_rule"] = draft["break_rule"]
        if "reminders" in draft:  # optional: left out = unchanged
            problem = storage._reminders_error(draft["reminders"])
            if problem:
                return R.invalid("reminders",
                                 _("The reminder time must be a time like 09:00.")
                                 if problem.startswith("reminders.start_time") else
                                 _("Choose at least one day for the reminder.")
                                 if problem.startswith("reminders.start_days") else
                                 _("Remind after a whole number of hours, 1 to 23."))
            values["reminders"] = draft["reminders"]
        if "balance" in draft:  # optional: left out = unchanged
            problem = storage._balance_error(draft["balance"])
            if problem:
                return R.invalid("balance", next(
                    (_(text) for key, text in _BALANCE_PROBLEMS.items()
                     if problem.startswith(f"balance.{key} ")),
                    _("The time balance could not be read.")))
            values["balance"] = draft["balance"]
        if "supplements" in draft:  # optional: left out = unchanged
            problem = _supplements_problem(draft["supplements"])
            if problem:
                return R.invalid("supplements", problem)
            values["supplements"] = draft["supplements"]
        prefs = draft.get("ui_prefs")
        if prefs is not None:
            invalid = self._check_prefs(prefs)
            if invalid:
                return invalid
            values["ui_prefs"] = prefs
        with self._lock:
            try:
                storage.save_settings(values)
            except OSError as exc:
                return R.error("save_failed", _("Settings could not be written:") + f"\n\n{exc}")
            return R.saved(settings=self._settings(), shifts=storage.get_job_shift_list())

    @staticmethod
    def _check_prefs(prefs) -> dict | None:
        try:
            storage.merge_ui_prefs(None, prefs)
        except ValueError as exc:
            if isinstance(prefs, dict) and "target_hours" in prefs and "target_hours" in str(exc):
                return R.invalid("target_hours",
                                 _("Daily target must be between 1 and 24 hours."))
            if isinstance(prefs, dict) and "pet_name" in prefs and "pet_name" in str(exc):
                if "control characters" in str(exc):
                    return R.invalid("pet_name", _("Pet names can't contain control characters."))
                return R.invalid("pet_name", _("Give your pet a name of at most 24 characters."))
            return R.invalid("ui_prefs", str(exc))
        return None

    def save_ui_prefs(self, prefs: dict) -> dict:
        invalid = self._check_prefs(prefs)
        if invalid:
            return invalid
        with self._lock:
            try:
                storage.set_ui_prefs(prefs)
            except OSError as exc:
                return R.error("save_failed", _("Settings could not be written:") + f"\n\n{exc}")
            return R.saved(settings=self._settings())

    def set_autostart(self, on: bool) -> dict:
        """Start with Windows, on or off. Kept by Windows and not in
        data.json, so it's written at once and not with the other settings."""
        if not isinstance(on, bool):
            return R.invalid("autostart", _("Start with Windows can only be on or off."))
        with self._lock:
            try:
                autostart = _autostart_module()
                if not autostart.available():
                    return R.error("save_failed", _("Start with Windows only works in the "
                                                    "installed app."))
                autostart.set_on(on)
            except (ImportError, OSError) as exc:
                return R.error("save_failed",
                               _("Start with Windows could not be changed:") + f"\n\n{exc}")
            return R.saved(settings=self._settings())

    def add_job_shift(self, name: str) -> dict:
        try:
            js = storage.clean_job_shift(name)
        except ValueError as exc:
            return R.invalid("name", str(exc))
        if not js:
            return R.invalid("name", _("Enter a shift name."))
        with self._lock:
            try:
                added = storage.add_job_shift(js)
            except OSError as exc:
                return R.error("save_failed",
                               _("The shift list could not be written:") + f"\n\n{exc}")
            shifts = storage.get_job_shift_list()
        if not added:
            return R.ok(_("'{name}' is already in the shift list.", name=js), added=False,
                            shifts=shifts)
        return R.ok(added=True, shifts=shifts)

    # Settings → Job shifts. Each change is written at once.

    @staticmethod
    def _job_shifts(result=R.saved, message: str | None = None) -> dict:
        rows = storage.get_job_shifts()
        return result(message, all=rows, shifts=[r["name"] for r in rows if not r["hidden"]])

    @staticmethod
    def _find_job_shift(name) -> dict | None:
        """The row of get_job_shifts() for *name*, ignoring case."""
        key = storage._shift_key(name)
        return next((r for r in storage.get_job_shifts()
                     if storage._shift_key(r["name"]) == key), None)

    @staticmethod
    def _no_such_shift(name) -> dict:
        return R.error("not_found", _("'{name}' isn't in the shift list any more.", name=name))

    def _open_job(self) -> str:
        """The job of the running shift, or of one waiting to be recovered."""
        if self._timer.is_running:
            return self._timer.job_shift
        job = (self._read_session() or {}).get("job_shift")
        return job if isinstance(job, str) else ""

    def get_job_shifts(self) -> dict:
        with self._lock:
            return self._job_shifts(R.ok)

    def rename_job_shift(self, name: str, new_name: str, confirm=None) -> dict:
        try:
            new = storage.clean_job_shift(new_name)
        except ValueError as exc:
            return R.invalid("new_name", str(exc))
        if not new:
            return R.invalid("new_name", _("Enter a shift name."))
        with self._lock:
            row = self._find_job_shift(name)
            if row is None:
                return self._no_such_shift(name)
            old, other = row["name"], self._find_job_shift(new)
            if other is not None and other["name"] != old:
                new = other["name"]   # the two become one: its spelling stays
            else:
                other = None
            if new == old:
                return self._job_shifts(R.ok)
            uses = storage.count_job_shift_renames(old, new)
            choice = None
            if uses:
                token = json.dumps([old, new, uses, other is not None])
                try:
                    choice = answer(confirm, "rename_shift", token)
                except Stale:
                    return R.stale()
                if choice == "cancel":
                    return R.cancelled()
                title = _("Rename '{old}' to '{new}'?", old=old, new=new)
                merge = ""
                if other is not None:
                    merge = _("'{name}' is already a hidden shift, so the two become one."
                              if other["hidden"] else
                              "'{name}' is already in the list, so the two become one.",
                              name=new) + " "
                if row["hidden"]:   # only there for the entries: no "list" answer
                    if choice != "everywhere":
                        return R.needs_confirm(
                            "rename_shift", title,
                            merge + _n(uses, "This renames it in {n} past entry.",
                                       "This renames it in {n} past entries."),
                            [opt("everywhere", _("Rename"), "primary"),
                             opt("cancel", _("Cancel"), "neutral")],
                            default="everywhere", cancel="cancel", token=token)
                elif choice not in ("everywhere", "list"):
                    return R.needs_confirm(
                        "rename_shift", title,
                        merge + _n(uses, "Also rename it in {n} past entry?",
                                   "Also rename it in {n} past entries?"),
                        [opt("everywhere", _("Rename everywhere"), "primary"),
                         opt("list", _("Only in the list"), "neutral"),
                         opt("cancel", _("Cancel"), "neutral")],
                        default="everywhere", cancel="cancel", token=token)
            follows = storage._shift_key(self._open_job()) == storage._shift_key(old)
            try:
                storage.rename_job_shift(old, new, everywhere=choice == "everywhere")
            except OSError as exc:
                return R.error("save_failed", _("The shift could not be renamed:") + f"\n\n{exc}")
            note = None
            if follows:
                try:
                    if self._timer.is_running:
                        self._timer.set_start(self._timer.start_dt, new)
                    else:
                        timer_module.rename_session_shift(new)
                except OSError as exc:
                    storage.append_error_log(f"the open shift kept its old name: {exc}")
                    note = _("The shift that is still open could not be renamed "
                             "and stays '{name}'.", name=old)
            return self._job_shifts(message=note)

    def set_job_shift_hidden(self, name: str, hidden: bool) -> dict:
        if not isinstance(hidden, bool):
            return R.invalid("hidden", _("A shift is either hidden or not."))
        with self._lock:
            row = self._find_job_shift(name)
            if row is None:
                return self._no_such_shift(name)
            if row["hidden"] is hidden:
                return self._job_shifts(R.ok)
            js = row["name"]
            try:
                if not hidden:
                    storage.add_job_shift(js)
                elif len(storage.get_job_shift_list()) == 1:
                    return R.invalid("name", _("Keep at least one shift in the list."))
                else:
                    storage.hide_job_shift(js, in_use=storage._shift_key(self._open_job())
                                           == storage._shift_key(js))
            except OSError as exc:
                return R.error("save_failed",
                               _("The shift list could not be written:") + f"\n\n{exc}")
            return self._job_shifts()

    def set_default_job_shift(self, name: str) -> dict:
        """Undo of hiding the default; Settings itself saves the whole form."""
        with self._lock:
            row = self._find_job_shift(name)
            if row is None or row["hidden"]:
                return self._no_such_shift(name)
            try:
                storage.set_default_job_shift(row["name"])
            except OSError as exc:
                return R.error("save_failed",
                               _("Settings could not be written:") + f"\n\n{exc}")
            return self._job_shifts()

    def reorder_job_shifts(self, names: list) -> dict:
        with self._lock:
            try:
                done = storage.reorder_job_shifts(names)
            except OSError as exc:
                return R.error("save_failed",
                               _("The shift list could not be written:") + f"\n\n{exc}")
            if not done:
                return R.invalid("names", _("The shift list has changed. Please try again."))
            return self._job_shifts()

    # ── your data: backups & restore (Settings → Your data) ──────

    def list_backups(self) -> dict:
        with self._lock:
            return R.ok(backups=storage.list_backups(), data_dir=storage.DATA_DIR,
                        backups_dir=storage.backups_dir())

    def backup_now(self) -> dict:
        with self._lock:
            try:
                path = storage.manual_backup()
            except OSError as exc:
                return R.error("save_failed", _("The backup could not be written:") + f"\n\n{exc}")
            backups = storage.list_backups()
        if not path:
            return R.ok(_("Nothing to back up yet: no shifts have been saved."),
                        backup=None, backups=backups)
        name = os.path.basename(path)
        return R.saved(_("Backed up to backups\\{name}.", name=name), backup=name,
                       backups=backups)

    @staticmethod
    def _backup_token(b: dict) -> str:
        return f"{b['name']}|{b['size']}|{b['saved_at']}"

    def restore_backup(self, name, confirm=None) -> dict:
        """Swap a listed backup in for data.json, after a pre-restore copy
        of the current file. A running shift is untouched (it lives in
        session.json) and is saved into the restored data when stopped."""
        with self._lock:
            b = next((x for x in storage.list_backups() if x["name"] == name), None) \
                if isinstance(name, str) else None
            if b is None:
                return R.invalid("name", _("That backup no longer exists."))
            if not b["ok"]:
                return R.invalid("name", _("That backup can't be read, so it can't be restored."))
            token = self._backup_token(b)
            try:
                choice = answer(confirm, "restore_backup", token)
            except Stale:
                return R.stale()
            if choice is None:
                try:
                    current = len(storage.load_all_entries())
                except (OSError, storage.DataFileCorrupt):
                    current = None
                when = i18n.strftime(datetime.fromisoformat(b["saved_at"]), "%a %d %b %Y, %H:%M")
                n = b["entries"]
                now_part = "" if current is None else \
                    " " + _n(current, "You have {n} shift now.", "You have {n} shifts now.")
                return R.needs_confirm(
                    "restore_backup", _("Restore backup"),
                    _n(n, "Replace your shifts and settings with the copy from {when} "
                          "({n} shift)?",
                       "Replace your shifts and settings with the copy from {when} "
                       "({n} shifts)?", when=when) + now_part + "\n\n"
                    + _("Your current data is copied to the backups folder first, "
                        "so you can go back."),
                    [opt("restore", _("Restore"), "danger"),
                     opt("cancel", _("Cancel"), "neutral")],
                    default="cancel", cancel="cancel", icon="warning", token=token,
                    details={"name": b["name"], "entries": n, "current_entries": current,
                             "saved_at": b["saved_at"]})
            if choice != "restore":
                return R.cancelled()
            try:
                safety = storage.restore_backup(name)
            except LookupError:
                return R.invalid("name", _("That backup can't be read, so it can't be restored."))
            except OSError as exc:
                return R.error("save_failed",
                               _failed(_("The backup could not be restored, nothing "
                                         "was changed:"), exc,
                                       N_("Close any program that may be locking data.json.")))
            safety_name = os.path.basename(safety) if safety else None
            # the page opens again in the restored language and shows this there
            i18n.set_language(storage.get_ui_prefs()["language"])
            saved_on = date.fromisoformat(b["saved_at"][:10])
            msg = _("Restored the backup from {date}.",
                    date=f"{saved_on.day}.{saved_on.month}.{saved_on.year}"
                    if i18n.finnish() else saved_on.isoformat())
            if safety_name:
                msg += " " + _("Your previous data is in backups\\{name}.", name=safety_name)
            return R.saved(msg, restored=b["name"], safety_copy=safety_name,
                           settings=self._settings(), shifts=storage.get_job_shift_list(),
                           timer=self.timer_state(), backups=storage.list_backups())

    # ── time off and time balance ────────────────────────────────

    def _absences(self) -> list[dict]:
        """Every time off by date, each with the workdays it takes."""
        days = storage.get_balance_rule()["days"]
        return [self._absence_row(a, days) for a in storage.get_absences()]

    @staticmethod
    def _absence_row(a: dict, days: list[int]) -> dict:
        return {**a, "workdays": balance.workdays(date.fromisoformat(a["from"]),
                                                  date.fromisoformat(a["to"]), days)}

    @staticmethod
    def _days_off():
        """The dates of time off (as a dict's keys), past and future."""
        return balance.days_off(storage.get_absences())

    @staticmethod
    def _no_absence() -> dict:
        return R.error("not_found", _("That time off no longer exists."))

    @staticmethod
    def _taken(other: dict) -> dict:
        return R.invalid("from", _("{absence} is already on those days.",
                                   absence=_describe_absence(other)))

    def _absence_saved(self, absence_id: str) -> dict:
        rows = self._absences()
        return R.saved(absence=next(a for a in rows if a["id"] == absence_id), absences=rows)

    def list_absences(self) -> dict:
        with self._lock:
            return R.ok(absences=self._absences())

    def save_absence(self, draft: dict) -> dict:
        """Add time off, or change the one with the draft's id. Dates as
        typed; an empty `to` is one day, and one without a year is in the
        first day's year."""
        draft = draft if isinstance(draft, dict) else {}
        today = self._now().date()
        first = parse_date_input(str(draft.get("from") or ""), today)
        if first is None:
            return R.invalid("from", _("Enter the first day (e.g. 5.7.2027)."))
        d0 = date.fromisoformat(first)
        if d0 < _years_from(today, -ABSENCE_YEARS_BACK):
            return R.invalid("from", _("Time off can start at most {n} years back. "
                                       "Check the year.", n=ABSENCE_YEARS_BACK))
        latest = _years_from(today, ABSENCE_YEARS_AHEAD)
        ahead = _("Time off can be planned at most {n} years ahead. "
                  "Check the year.", n=ABSENCE_YEARS_AHEAD)
        if d0 > latest:
            return R.invalid("from", ahead)
        typed = str(draft.get("to") or "").strip()
        last = parse_date_input(typed, d0) if typed else first
        if last is None or last < first:
            return R.invalid("to", _("Enter a last day on or after the first (e.g. 16.7.2027)."))
        d1 = date.fromisoformat(last)
        if d1 > latest:
            return R.invalid("to", ahead)
        if (d1 - d0).days >= storage.ABSENCE_DAYS_MAX:
            return R.invalid("to", _("Time off can be at most {n} days at a time.",
                                     n=storage.ABSENCE_DAYS_MAX))
        kind = draft.get("kind")
        if not isinstance(kind, str) or kind not in storage.ABSENCE_KINDS:
            return R.invalid("kind", _("Choose what kind of time off it is."))
        try:
            note = storage.clean_note(draft.get("note"))
        except ValueError as exc:
            return R.invalid("note", str(exc))
        absence_id = draft.get("id")
        with self._lock:
            if absence_id is None:
                absence_id = storage.new_entry_id()
            elif not any(a["id"] == absence_id for a in storage.get_absences()):
                return self._no_absence()
            other = storage.absence_overlapping(first, last, besides=absence_id)
            if other is not None:
                return self._taken(other)
            try:
                storage.save_absence({"id": absence_id, "from": first, "to": last,
                                      "kind": kind, "note": note})
            except OSError as exc:
                return R.error("save_failed", _failed(_("The time off could not be saved:"), exc))
            return self._absence_saved(absence_id)

    def delete_absence(self, absence_id: str) -> dict:
        """No question: the toast's Undo hands `deleted` to restore_absence."""
        with self._lock:
            try:
                deleted = storage.delete_absence(absence_id)
            except OSError as exc:
                return R.error("save_failed",
                               _failed(_("The time off could not be deleted:"), exc))
            if deleted is None:
                return self._no_absence()
            return R.ok(deleted=deleted, absences=self._absences())

    def restore_absence(self, absence: dict) -> dict:
        """Undo of delete_absence: the same row, id included, unless its days
        have been taken since."""
        bad = R.invalid("absence", _("That is not a saved time off."))
        if not storage.is_absence(absence):
            return bad
        # keys a newer version wrote come back too; workdays is worked out
        row = {k: v for k, v in absence.items() if isinstance(k, str) and k != "workdays"}
        try:
            row["note"] = storage.clean_note(row.get("note"))
            json.dumps(row)
        except (TypeError, ValueError):
            return bad
        with self._lock:
            other = (next((a for a in storage.get_absences() if a["id"] == row["id"]), None)
                     or storage.absence_overlapping(row["from"], row["to"]))
            if other is not None:
                return self._taken(other)
            try:
                storage.save_absence(row)
            except OSError as exc:
                return R.error("save_failed",
                               _("The time off could not be restored:") + f"\n\n{exc}")
            return self._absence_saved(row["id"])

    def get_balance(self) -> dict:
        """The running balance of worked hours (balance.py), worked out even
        while it's off in Settings (`enabled`). Read-only."""
        today = self._now().date()
        with self._lock:
            entries = storage.load_all_entries()
            absences = storage.get_absences()
            rule = storage.get_balance_rule(today)
        return R.ok(data=balance.summarize(entries, absences, rule, today))

    # ── stats ────────────────────────────────────────────────────

    def get_stats(self, start_iso: str, end_iso: str, granularity: str = "day") -> dict:
        import stats
        try:
            start = date.fromisoformat(str(start_iso))
            end = date.fromisoformat(str(end_iso))
        except ValueError:
            return R.invalid("range", _("Pick a valid date range."))
        if end < start or (end - start).days > MAX_STATS_DAYS:
            return R.invalid("range", _("Pick a range of at most about ten years, "
                                        "with the end after the start."))
        if granularity not in stats.GRANULARITIES:
            return R.invalid("granularity", _("Group by day, week or month."))
        with self._lock:
            entries = storage.load_all_entries()
            rates = storage.get_pay_rates()
        return R.ok(data=stats.summarize(entries, start, end, granularity, rates))

    def get_stats_span(self) -> dict:
        """First and last entry date, for the All time range. Read-only."""
        import stats
        with self._lock:
            entries = storage.load_all_entries()
        first, last = stats.span(entries)
        return R.ok(first=first, last=last)

    # ── achievements ─────────────────────────────────────────────

    def _evaluate_achievements(self) -> tuple[list[dict], dict | None]:
        import achievements
        with self._lock:
            entries = storage.load_all_entries()
            rates = storage.get_pay_rates()
            target = storage.get_ui_prefs()["target_hours"]
            seen = storage.get_achievements_seen()
            off = self._days_off()
        items = achievements.evaluate(entries, target, rates, self._now().date(), off)
        return items, seen

    def get_achievements(self) -> dict:
        """items: every achievement (seen ones stay unlocked); newly: met but not
        yet acknowledged. first_run: nothing was ever acknowledged, so the UI
        shows one summary toast for `newly` instead of one per unlock."""
        import achievements
        items, seen = self._evaluate_achievements()
        known = seen or {}
        return R.ok(items=achievements.with_seen(items, known),
                    newly=achievements.newly(items, known), first_run=seen is None)

    def ack_achievements(self, ids) -> dict:
        """Store *ids* as celebrated. Ids that are not met right now are skipped;
        an empty list still ends the first run."""
        import achievements
        if (not isinstance(ids, list)
                or not all(isinstance(i, str) and i in achievements.IDS for i in ids)):
            return R.invalid("ids", _("Unknown achievement."))
        items, _seen = self._evaluate_achievements()
        met = {i["id"]: i["met_on"] for i in items if i["met_on"]}
        with self._lock:
            try:
                storage.add_achievements_seen({i: met[i] for i in ids if i in met})
            except OSError as exc:
                return R.error("save_failed", _("Achievements could not be saved:") + f"\n\n{exc}")
        return R.ok()

    def get_pet_stats(self) -> dict:
        """lifetime_minutes, and days {iso: minutes} and off [iso] (time off)
        for the last 8 weeks; the frontend derives the pet's energy, level and
        pose from them."""
        import achievements
        with self._lock:
            entries = storage.load_all_entries()
            off = self._days_off()
        return R.ok(**achievements.pet_stats(entries, self._now().date(), off))

    # Personal records (Hall of fame in the Achievements sheet).
    def get_records(self) -> dict:
        """Personal records derived from the entries (records.py). Read-only."""
        import records
        with self._lock:
            entries = storage.load_all_entries()
            target = storage.get_ui_prefs()["target_hours"]
            off = self._days_off()
        return R.ok(**records.records(entries, target, self._now().date(), off))

    # ── import / export / OCR ────────────────────────────────────

    @staticmethod
    def export_filename(year: int, month: int) -> str:
        return f"Hours {date(int(year), int(month), 1):%B %Y}.xlsx"

    def _timer_note(self, start: date, end: date) -> str:
        """A line for an export of *start*–*end* when the shift in the timer
        belongs there: it isn't saved yet, so the file goes without it."""
        now = self.clock()
        if now is None or not start <= now["start"].date() <= end:
            return ""
        d = now["start"].date()
        return _("The shift you started on {date} is still open in the timer, "
                 "so it isn't in the file.", date=f"{d.day}.{d.month}.{d.year}")

    @staticmethod
    def _exported(msg: str, path: str, *notes: str | None) -> dict:
        lines = "\n".join(n for n in notes if n)
        return R.saved(msg + (f"\n\n{lines}" if lines else ""), path=path)

    def export_month(self, year: int, month: int, path: str | None) -> dict:
        try:
            first = date(int(year), int(month), 1)
        except (TypeError, ValueError):
            return R.invalid("month", _("Not a valid month."))
        if not path:
            return R.cancelled()
        import excel_export
        with self._lock:
            entries = storage.load_month(int(year), int(month))
            fmt = storage.get_export_format()
            include_pay = storage.get_export_include_pay()
            rates = storage.get_pay_rates()
            # the names are printed only when the user turned that on
            names = storage.get_sheet_names() if storage.get_export_include_names() else {}
            timer_note = self._timer_note(first, first.replace(
                day=calendar.monthrange(first.year, first.month)[1]))
        try:
            note = excel_export.export_month(
                entries=entries, year=int(year), month=int(month), save_path=path,
                fmt=fmt, include_pay=include_pay, pay_rate=rates, **names)
        except PermissionError:
            return R.error("file_locked",
                           _("Could not write:\n{path}\n\n"
                             "The file is probably open in Excel — close it and try again.",
                             path=path))
        except Exception as exc:
            return R.error("internal", _("Could not export:") + f"\n\n{exc}")
        self._last_export = path
        return self._exported(_("Timesheet saved to:\n{path}", path=path), path,
                              note, timer_note)

    # ── export a date range (CSV or Simple workbook) ──

    EXPORT_RANGE_KINDS = ("xlsx", "csv")

    @staticmethod
    def _export_range_args(start_iso, end_iso, kind) -> tuple[date, date, str] | dict:
        if kind not in ShiftController.EXPORT_RANGE_KINDS:
            return R.invalid("kind", _("Export as xlsx or csv."))
        try:
            start = date.fromisoformat(str(start_iso))
            end = date.fromisoformat(str(end_iso))
        except ValueError:
            return R.invalid("range", _("Pick a valid date range."))
        if end < start or (end - start).days > MAX_STATS_DAYS:
            return R.invalid("range", _("Pick a range of at most about ten years, "
                                        "with the end after the start."))
        return start, end, kind

    @staticmethod
    def export_range_filename(start_iso, end_iso, kind) -> str | None:
        """'Hours 1.1.–31.12.2026.csv', or None when the arguments are invalid."""
        import excel_export
        args = ShiftController._export_range_args(start_iso, end_iso, kind)
        if isinstance(args, dict):
            return None
        start, end, kind = args
        return f"Hours {excel_export.range_label(start, end)}.{kind}"

    def export_range(self, start_iso, end_iso, kind, path: str | None) -> dict:
        args = self._export_range_args(start_iso, end_iso, kind)
        if isinstance(args, dict):
            return args
        if not path:
            return R.cancelled()
        start, end, kind = args
        import excel_export
        with self._lock:
            entries = storage.load_all_entries()
            include_pay = storage.get_export_include_pay()
            rates = storage.get_pay_rates()
            timer_note = self._timer_note(start, end)
        try:
            note = excel_export.export_range(entries, start, end, path, kind=kind,
                                             include_pay=include_pay, pay_rate=rates)
        except PermissionError:
            return R.error("file_locked",
                           _("Could not write:\n{path}\n\n"
                             "The file is probably open in Excel — close it and try again.",
                             path=path))
        except Exception as exc:
            return R.error("internal", _("Could not export:") + f"\n\n{exc}")
        self._last_export = path
        return self._exported(_("Hours saved to:\n{path}", path=path), path, note, timer_note)

    def last_export(self) -> str | None:
        """The file the last successful export wrote (for "Show in folder";
        the UI never passes a path of its own)."""
        return self._last_export

    def import_excel(self, paths) -> dict:
        paths = [p for p in (paths or []) if p]
        if not paths:
            return R.cancelled()
        import import_excel
        from openpyxl.utils.exceptions import InvalidFileException
        imported = skipped = 0
        errors = []
        notes = []
        ids: list[str] = []
        with self._lock:
            for path in paths:
                name = os.path.basename(path)
                report = {}
                try:
                    imp, skp = import_excel.import_from_file(path, report)
                    imported += imp
                    skipped += skp
                except InvalidFileException:
                    errors.append(_("{file}: this isn't an .xlsx workbook. "
                                    "Open it in Excel and save it as .xlsx first.", file=name))
                    continue
                except Exception as exc:
                    errors.append(f"{name}: {exc}")
                    continue
                ids += report.get("ids", [])
                # a file that gave nothing gets one note about its start times
                none_read = not (imp or skp) and report.get("unreadable")
                if (rows := report.get("bad_starts")) and not none_read:
                    notes.append(_n(len(rows),
                                    "{file}: could not read the start time on row {rows}. "
                                    "That row was left out.",
                                    "{file}: could not read the start times on rows {rows}. "
                                    "Those rows were left out.",
                                    file=name, rows=_row_list(rows)))
                if ends := report.get("bad_ends"):
                    notes.append(_n(len(ends),
                                    "{file}: could not read the end time on row {rows}. "
                                    "That shift was imported without an end.",
                                    "{file}: could not read the end times on rows {rows}. "
                                    "Those shifts were imported without an end.",
                                    file=name, rows=_row_list(ends)))
                if breaks := report.get("bad_breaks"):
                    notes.append(_n(len(breaks),
                                    "{file}: could not use the break on row {rows}. "
                                    "That shift was imported with no break.",
                                    "{file}: could not use the break on rows {rows}. "
                                    "Those shifts were imported with no break.",
                                    file=name, rows=_row_list(breaks)))
                if imp or skp:
                    continue
                if none_read:
                    notes.append(_("{file}: found dates, but the start times weren't "
                                   "readable times (e.g. 9:30 or 9.30).", file=name))
                elif not rows:
                    notes.append(_("No timesheet rows found in {file}: dates go in "
                                   "column A, times in B/C (or C/D with a shift in B).",
                                   file=name))
            undo = self._remember_import(ids)
        n = len(paths)
        if n == 1:
            msg = _n(imported, "Imported {n} entry from 1 file.",
                     "Imported {n} entries from 1 file.")
        else:
            msg = _n(imported, "Imported {n} entry from {files} files.",
                     "Imported {n} entries from {files} files.", files=n)
        if skipped:
            msg += "\n" + _n(skipped, "{n} duplicate skipped.", "{n} duplicates skipped.")
        if notes:
            msg += "\n\n" + "\n".join(notes)
        if errors:
            msg += "\n\n" + _("Errors:") + "\n" + "\n".join(errors)
        return R.ok(msg, imported=imported, skipped=skipped, files=n, errors=errors,
                    notes=notes, **undo)

    def _remember_import(self, ids) -> dict:
        """Keep what an import added for undo_import. Returns the `undo` token
        and the `months` it added to; None and [] when it added nothing, and
        then the import before it can still be undone."""
        ids = set(ids)
        added = []
        if ids:
            try:
                added = [e for e in storage.load_all_entries() if e.id in ids]
            except (OSError, ValueError) as exc:   # the shifts are saved already
                storage.append_error_log(f"an import can't be undone: {exc!r}")
        if not added:
            return {"undo": None, "months": []}
        self._last_import = {"token": uuid.uuid4().hex,
                             "rows": {e.id: _fingerprint(e) for e in added}}
        return {"undo": self._last_import["token"],
                "months": sorted({e.date[:7] for e in added if parse_date_input(e.date)})}

    def undo_import(self, token: str) -> dict:
        """Remove what the import with this `undo` token added, except the
        shifts edited since."""
        with self._lock:
            last = self._last_import
            if last is None or token != last["token"]:
                return R.error("stale", _("That import can no longer be undone."))
            try:
                there = [e for e in storage.load_all_entries() if e.id in last["rows"]]
                same = [e.id for e in there if _fingerprint(e) == last["rows"][e.id]]
                removed = storage.delete_entries(same)
            except OSError as exc:
                return R.error("save_failed",
                               _("The import could not be undone:") + f"\n\n{exc}")
            self._last_import = None
        if not removed:   # all edited, deleted or gone with a restored backup
            return R.error("stale", _("That import can no longer be undone."))
        kept = len(there) - len(same)
        msg = _n(removed, "Removed {n} imported shift.", "Removed {n} imported shifts.")
        if kept:
            msg += " " + _n(kept, "{n} was edited since and stays.",
                            "{n} were edited since and stay.")
        return R.saved(msg, removed=removed, kept=kept)

    @staticmethod
    def _dlc_unavailable() -> dict:
        return R.error("dlc_unavailable", _("The Image OCR DLC is not installed."))

    def _own_shifts(self) -> list[str]:
        try:
            with self._lock:
                return storage.get_job_shift_list()
        except (OSError, ValueError):   # the add-on's own names still work
            return []

    def ocr_extract(self, paths, module=None) -> dict:
        """Runs the OCR without holding the lock (it only reads images)."""
        paths = [p for p in (paths or []) if p]
        if not paths:
            return R.cancelled()
        mod = module or dlc.module()
        if mod is None:
            return self._dlc_unavailable()
        candidates, errors = [], []
        own = self._own_shifts()
        for path in paths:
            try:
                found = mod.extract_entries_from_image(path)
            except Exception as exc:
                errors.append(f"{os.path.basename(path)}: {exc}")
                continue
            for c in found:
                conf = c.get("_confidence")
                raw_line = str(c.get("_raw_line") or "")
                candidates.append({
                    "date": _photo_date(str(c.get("date") or ""), raw_line, self._now().date()),
                    "job_shift": _shift_in(raw_line, own) or str(c.get("job_shift") or ""),
                    "time_in": str(c.get("time_in") or ""),
                    "time_out": str(c.get("time_out") or ""),
                    "raw_line": raw_line,
                    "confidence": conf if conf in ("ok", "uncertain") else "uncertain",
                })
        if errors and not candidates:
            return R.error("ocr_failed", "\n".join(errors), errors=errors)
        if not candidates:
            return R.ok(_("No timesheet entries could be detected in the image(s)."),
                        candidates=[], errors=errors)
        return R.ok(candidates=candidates, errors=errors)

    @staticmethod
    def _break_new_entries(known: set[str]):
        """Settings → Automatic break on the entries not in *known*. The
        Image OCR add-on saves them itself, and an older one knows nothing
        of breaks. The rows are saved by now, so a failure is only logged."""
        try:
            rule = storage.get_break_rule()
            if not rule["enabled"]:
                return
            new = [e for e in storage.load_all_entries()
                   if e.id not in known and gross_minutes(e) > 0]
            for e in new:
                apply_break_rule(e, rule)
            storage.add_entries(new)   # one save, so .bak rotates once
        except Exception as exc:  # noqa: BLE001 - the shifts are saved already
            storage.append_error_log(f"automatic break failed after an image import: {exc!r}")

    @staticmethod
    def _ids_besides(known: set[str]) -> list[str]:
        try:
            return [e.id for e in storage.load_all_entries() if e.id not in known]
        except (OSError, ValueError) as exc:   # the shifts are saved already
            storage.append_error_log(f"an image import can't be undone: {exc!r}")
            return []

    def ocr_save(self, rows, module=None) -> dict:
        mod = module or dlc.module()
        if mod is None:
            return self._dlc_unavailable()
        valid, invalid_skipped = [], 0
        for r in rows or []:
            row = {k: str((r or {}).get(k) or "").strip()
                   for k in ("date", "job_shift", "time_in", "time_out")}
            if row["date"] and row["time_in"]:
                valid.append(row)
            else:
                invalid_skipped += 1
        with self._lock:
            try:
                known = {e.id for e in storage.load_all_entries()}
                imported, skipped = mod.save_confirmed_entries(valid)
            except OSError as exc:
                return R.error("save_failed", _("The entries could not be saved:") + f"\n\n{exc}")
            self._break_new_entries(known)
            undo = self._remember_import(self._ids_besides(known))
        msg = _n(imported, "Imported {n} entry.", "Imported {n} entries.")
        if skipped:
            msg += "\n" + _n(skipped, "{n} duplicate skipped.", "{n} duplicates skipped.")
        if invalid_skipped:
            msg += "\n" + _("{n} row(s) had no date or start time and were skipped.",
                            n=invalid_skipped)
        return R.saved(msg, imported=imported, skipped=skipped,
                       invalid_skipped=invalid_skipped, **undo)

    # ── updates & DLC ────────────────────────────────────────────

    def dlc_status(self) -> dict:
        import updater
        st = dlc.load_status()
        ok = st["state"] == "ok"
        built_in = not dlc.managed()   # from source: the checkout's own file
        newer = self.dlc_update_version
        if built_in or not (ok and newer and updater._is_newer(newer, st["version"] or "0.0.0")):
            newer = None
        message = None
        if st["state"] == "incompatible" and built_in:
            message = _("The Image OCR DLC in the source folder could not be loaded ({error}).",
                        error=st["error"] or dlc.DLC_FILENAME)
        elif st["state"] == "incompatible":
            message = (_("The installed Image OCR DLC could not be loaded ({error}). "
                         "Reinstall or remove it.", error=st["error"]) if st["error"] else
                       _("The installed Image OCR DLC could not be loaded. "
                         "Reinstall or remove it."))
        return {"state": st["state"], "version": st["version"], "update_version": newer,
                "message": message, "ocr_available": ok, "built_in": built_in}

    def get_dlc_status(self) -> dict:
        return R.ok(dlc=self.dlc_status())

    def dlc_install(self) -> dict:
        """Blocks on the download; the lock is not held."""
        try:
            verified = dlc.install()
        except dlc.DlcError as exc:
            return R.error("dlc_failed", str(exc), dlc=self.dlc_status())
        except Exception as exc:
            return R.error("dlc_failed", _("Could not install the DLC:") + "\n\n"
                           + net.describe_error(exc), dlc=self.dlc_status())
        dlc.reload()
        return R.ok(verified=verified, dlc=self.dlc_status())

    def dlc_remove(self, confirm=None) -> dict:
        try:
            dlc.check_managed()
        except dlc.DlcError as exc:
            return R.error("dlc_failed", str(exc), dlc=self.dlc_status())
        choice = answer(confirm, "remove_dlc")
        if choice is None:
            return R.needs_confirm(
                "remove_dlc", _("Remove Image OCR"),
                _("Remove the Image OCR DLC?\n\nYour saved entries are not affected."),
                [opt("remove", _("Remove"), "danger"),
                 opt("cancel", _("Cancel"), "neutral")],
                default="cancel", cancel="cancel", icon="warning")
        if choice != "remove":
            return R.cancelled(dlc=self.dlc_status())
        try:
            dlc.remove()
        except dlc.DlcError as exc:
            return R.error("dlc_failed", str(exc), dlc=self.dlc_status())
        dlc.reload()
        return R.ok(dlc=self.dlc_status())

    def remember_update(self, version: str, url: str, sha_url: str | None = None):
        """Called by the background check so install_update can use it."""
        self._update = (version, url, sha_url)

    @property
    def pending_update(self) -> tuple[str, str, str | None] | None:
        return self._update

    def note_update_check(self, now: float | None = None):
        """A check (startup, manual or automatic) is starting now."""
        with self._update_check_lock:
            self._last_update_check = time.monotonic() if now is None else now

    def claim_auto_update_check(self, now: float | None = None) -> bool:
        """True (and the check is noted) when an automatic re-check may run:
        none in the last UPDATE_RECHECK_SECONDS and no install under way."""
        now = time.monotonic() if now is None else now
        with self._update_check_lock:
            if self._update_busy:
                return False
            last = self._last_update_check
            if last is not None and now - last < UPDATE_RECHECK_SECONDS:
                return False
            self._last_update_check = now
            return True

    def check_updates(self, current_version: str) -> dict:
        """Manual check; network calls run without the lock."""
        import updater
        self.note_update_check()
        try:
            release = updater.fetch_latest_release()
        except Exception as exc:
            # the raw error goes to the log only; the user gets plain words
            storage.append_error_log(
                f"[updates] check failed: {type(exc).__name__}: {exc}")
            return R.error("network", _("Could not check for updates:") + "\n"
                                      + net.describe_check_failure(exc))
        available = bool(release and updater._is_newer(release[0], current_version))
        if available:
            self.remember_update(*release)
        app = {"current": current_version, "latest": release[0] if release else None,
               "available": available}
        dlc_info = None
        st = dlc.load_status()
        if st["state"] == "ok" and dlc.managed():
            try:
                latest = updater.fetch_latest_dlc_version()
            except Exception:
                latest = None   # a DLC check failure must not mask the app result
            current = st["version"] or "0.0.0"
            newer = bool(latest and updater._is_newer(latest, current))
            if newer:
                self.dlc_update_version = latest
            dlc_info = {"current": st["version"], "latest": latest, "available": newer}
        message = None
        if not available:
            message = _("You're up to date (v{version}).", version=current_version)
            if dlc_info and dlc_info["available"]:
                message += "\n\n" + _("A newer Image OCR DLC (v{version}) is available — "
                                      "see the DLC Store below.", version=dlc_info["latest"])
        return R.ok(message, app=app, dlc=dlc_info)

    def install_update(self, frozen: bool | None = None, current: str = "") -> dict:
        """Download/verify/run the remembered installer (lock not held, bar
        the pre-update copy of the user's files, which must succeed first)."""
        import updater
        if frozen is None:
            frozen = bool(getattr(sys, "frozen", False))
        if not frozen:
            return R.error("not_frozen", _("Updates can only be installed from the "
                                           "installed app, not when running from source."))
        if self._update is None:
            return R.error("update_failed", _("No update has been found yet — "
                                              "check for updates first."))
        version, url, sha = self._update
        try:
            with self._lock:
                storage.pre_update_copy(current, version)
        except OSError as exc:
            return R.error("update_failed", _("Your data couldn't be backed up, so the "
                                              "update was not installed:") + f"\n\n{exc}")
        with self._update_check_lock:
            self._update_busy = True
        try:
            updater.apply_update(url, sha)
        except Exception as exc:
            return R.error("update_failed", _("The update could not be installed:") + "\n\n"
                                            + net.describe_error(exc))
        finally:
            with self._update_check_lock:
                self._update_busy = False
        return R.ok(version=version)

    @property
    def update_busy(self) -> bool:
        return self._update_busy
