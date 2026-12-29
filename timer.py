import json
import math
import os
from datetime import datetime
from enum import Enum


# WELEHO_DATA_DIR (see storage.py) keeps dev/test sessions out of AppData
_DATA_DIR = (os.path.abspath(os.environ["WELEHO_DATA_DIR"].strip())
             if os.environ.get("WELEHO_DATA_DIR", "").strip()
             else os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Tyoaikaweleho"))
_SESSION_FILE = os.path.join(_DATA_DIR, "session.json")


def _epoch(dt: datetime) -> float:
    """Seconds since the epoch for a naive local time (its fold picks the
    first or second pass of a repeated DST hour)."""
    return dt.timestamp()


def _from_epoch(seconds: float) -> datetime:
    """The naive local time of *seconds* since the epoch (fold included)."""
    return datetime.fromtimestamp(seconds)


def elapsed_between(start: datetime, end: datetime) -> float:
    """Real seconds from *start* to *end*, both naive local times. Goes by
    the epoch, so the night the clocks go back (or forward) doesn't lose
    or add an hour the way plain wall-clock subtraction does."""
    try:
        return _epoch(end) - _epoch(start)
    except (OverflowError, OSError, ValueError):
        return (end - start).total_seconds()


# A pause's times past this are junk (year 3000), and would overflow later on
_MAX_EPOCH = 32503680000


def _is_epoch(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and 0 <= value <= _MAX_EPOCH and math.isfinite(value))


def clean_pauses(raw, start_epoch: float | None = None) -> list[list]:
    """The [start, end] pairs of *raw* that make sense: numbers, in order,
    not overlapping. Only the last may be open (end None). The bad ones are
    dropped, so a damaged session.json never costs the shift itself. With
    *start_epoch*, an open pause from before the shift goes too: stopping
    there would end the shift before it began."""
    if not isinstance(raw, (list, tuple)):
        return []
    pairs = []
    for pair in raw:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            continue
        begin, end = pair
        if not _is_epoch(begin):
            continue
        if end is None:
            if start_epoch is not None and begin < start_epoch:
                continue
        elif not _is_epoch(end) or end < begin:
            continue
        pairs.append([float(begin), None if end is None else float(end)])
    out = []
    for i, (begin, end) in enumerate(pairs):
        if end is None and i != len(pairs) - 1:
            continue
        if out and begin < out[-1][1]:
            continue
        out.append([begin, end])
    return out


def paused_seconds(pauses, start_epoch: float, end_epoch: float) -> float:
    """Seconds of [start, end] spent paused; an open pause runs to the end.
    Pauses are clipped here and not when stored, so moving the start later
    and back again loses nothing."""
    total = 0.0
    for begin, end in pauses or ():
        until = end_epoch if end is None else min(end, end_epoch)
        total += max(0.0, until - max(begin, start_epoch))
    return total


class TimerState(Enum):
    IDLE = "idle"
    RUNNING = "running"


class WorkTimer:
    def __init__(self):
        self.state = TimerState.IDLE
        self._start_dt: datetime | None = None
        self._job_shift: str = "GPSR"
        # [start, end] in epoch seconds, the last end None while paused.
        # Always replaced as a whole, never changed in place: the window
        # title and the reminders read it without a lock.
        self._pauses: list[list] = []

    def start(self, job_shift: str, start_time: datetime | None = None,
              pauses: list | None = None):
        if self.state == TimerState.RUNNING:
            return
        self._start_dt = start_time if start_time is not None else datetime.now()
        self._job_shift = job_shift
        self._pauses = clean_pauses(pauses)
        self.state = TimerState.RUNNING
        self._save_session()

    def set_start(self, start_time: datetime, job_shift: str):
        """Change the running shift's start and job. If session.json can't be
        written the old values are kept and the OSError is raised."""
        if self.state != TimerState.RUNNING:
            return
        old = (self._start_dt, self._job_shift)
        self._start_dt, self._job_shift = start_time, job_shift
        try:
            self._save_session()
        except OSError:
            self._start_dt, self._job_shift = old
            raise

    def pause(self, at: datetime):
        """Pause the running shift from *at*. If session.json can't be
        written the shift stays running and the OSError is raised."""
        if self.state != TimerState.RUNNING or self.is_paused:
            return
        began = max(_epoch(at), _epoch(self._start_dt))
        # the PC's clock may have been set back since an earlier pause: keep
        # only the part of it that's still in the past
        earlier = [[b, min(e, began)] for b, e in self._pauses if b < began]
        self._set_pauses(earlier + [[began, None]])

    def resume(self, at: datetime):
        """End the pause at *at*. If session.json can't be written the shift
        stays paused and the OSError is raised."""
        if self.state != TimerState.RUNNING or not self.is_paused:
            return
        began, until = self._pauses[-1][0], _epoch(at)
        ended = [[began, until]] if until > began else []
        self._set_pauses(self._pauses[:-1] + ended)

    def _set_pauses(self, pauses: list[list]):
        old = self._pauses
        self._pauses = pauses
        try:
            self._save_session()
        except OSError:
            self._pauses = old
            raise

    def stop(self) -> dict | None:
        """Stop and return the finished shift. session.json is left in place
        so the shift can still be recovered if saving it fails — call
        clear_saved_session() once the entry is safely stored."""
        if self.state != TimerState.RUNNING:
            return None
        end_dt = datetime.now()
        result = {
            "date": self._start_dt.strftime("%Y-%m-%d"),
            "job_shift": self._job_shift,
            "time_in": self._start_dt.strftime("%H:%M"),
            "time_out": end_dt.strftime("%H:%M"),
        }
        self.state = TimerState.IDLE
        self._start_dt = None
        self._pauses = []
        return result

    def elapsed_str(self) -> str:
        if self.state != TimerState.RUNNING or self._start_dt is None:
            return "00:00"
        total = max(0, int(self.elapsed_seconds()))
        h = total // 3600
        m = (total % 3600) // 60
        return f"{h:02d}:{m:02d}"

    def elapsed_seconds(self) -> float:
        """Seconds worked so far: pauses are left out."""
        if self.state != TimerState.RUNNING or self._start_dt is None:
            return 0.0
        now = datetime.now()
        elapsed = elapsed_between(self._start_dt, now)
        if self._pauses:
            elapsed -= paused_seconds(self._pauses, _epoch(self._start_dt), _epoch(now))
        return elapsed

    @property
    def start_dt(self) -> datetime | None:
        return self._start_dt

    @property
    def pauses(self) -> list[list]:
        """A copy of the shift's pauses, oldest first."""
        return [list(p) for p in self._pauses]

    @property
    def is_paused(self) -> bool:
        pauses = self._pauses
        return bool(pauses) and pauses[-1][1] is None

    @property
    def paused_since(self) -> datetime | None:
        """When the pause going on now began; None while not paused."""
        pauses = self._pauses
        if not pauses or pauses[-1][1] is not None:
            return None
        return _from_epoch(pauses[-1][0])

    @property
    def job_shift(self) -> str:
        return self._job_shift

    def start_time_str(self) -> str:
        if self._start_dt is None:
            return ""
        return self._start_dt.strftime("%H:%M")

    @property
    def is_running(self) -> bool:
        return self.state == TimerState.RUNNING

    # ── Session persistence ──────────────────────────────────────

    def _save_session(self):
        # temp file + replace: a crash mid-write never leaves a half-written
        # session.json (which would lose the running shift)
        os.makedirs(_DATA_DIR, exist_ok=True)
        tmp = _SESSION_FILE + ".tmp"
        session = {"job_shift": self._job_shift, "start": self._start_dt.isoformat()}
        if self._start_dt.fold:
            # isoformat() drops the fold: without this a start in the second
            # pass of the repeated DST hour would come back an hour early
            session["start_fold"] = 1
        if self._pauses:
            session["pauses"] = self._pauses
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(session, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, _SESSION_FILE)


def load_saved_session() -> dict | None:
    """Return saved session dict or None if no session file exists."""
    if not os.path.exists(_SESSION_FILE):
        return None
    try:
        with open(_SESSION_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        datetime.fromisoformat(data["start"])  # validate
        return data
    except Exception:
        return None


def mark_session_saved(entry_id: str):
    """Record in session.json the id of the entry the shift was saved as,
    just before saving it. If session.json then can't be removed, the next
    launch sees the entry exists and doesn't offer the shift again."""
    data = load_saved_session()
    if data is not None:
        data["saved_entry_id"] = entry_id
        _write_session(data)


def rename_session_shift(job_shift: str):
    """Give the unfinished shift in session.json another job (its shift was
    renamed before the shift was recovered)."""
    data = load_saved_session()
    if data is not None:
        data["job_shift"] = job_shift
        _write_session(data)


def _write_session(data: dict):
    tmp = _SESSION_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, _SESSION_FILE)


def clear_saved_session():
    try:
        os.remove(_SESSION_FILE)
    except FileNotFoundError:
        pass
