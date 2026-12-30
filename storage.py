import contextlib
import json
import os
import re
import shutil
import sys
import threading
import time as _time
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime

from i18n import N_, _
from utils import (PAY_RATES_START, PUBLIC_HOLIDAYS, ROUND_MODES, ROUND_STEPS, PayRates,
                   is_number, is_rate, parse_date_input, parse_time_input)

# Dev / test / smoke runs point this at a scratch folder so they never touch
# the real data next to the exe (timer.py honours it for session.json too)
DATA_DIR_ENV = "WELEHO_DATA_DIR"
_DATA_DIR_OVERRIDE = os.environ.get(DATA_DIR_ENV, "").strip()

if _DATA_DIR_OVERRIDE:
    DATA_DIR = os.path.abspath(_DATA_DIR_OVERRIDE)
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
    except OSError:
        pass
elif getattr(sys, "frozen", False):
    # Running as PyInstaller bundle — data lives next to the .exe
    DATA_DIR = os.path.dirname(sys.executable)
else:
    DATA_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(DATA_DIR, "data.json")

# never migrate the real AppData copy into an overridden data dir
_APPDATA_FILE = "" if _DATA_DIR_OVERRIDE else os.path.join(
    os.environ.get("APPDATA", ""), "Tyoaikaweleho", "data.json")


@dataclass
class WorkEntry:
    id: str
    date: str        # ISO format: "2025-06-02"
    job_shift: str
    time_in: str     # "HH:MM"
    time_out: str    # "HH:MM" or "" if still running
    # Optional one-line note. Stored only when not blank, so a plain entry
    # keeps the five-key 2.1 shape and older versions carry it as an extra.
    note: str = ""
    # Unpaid break, in minutes, and whether Settings → Automatic break set it
    # (then a change of times works it out again). Stored only when not the
    # default, like the note.
    break_minutes: int = 0
    break_auto: bool = False
    # How long the timer was paused, when the automatic break was the longer
    # one and became the break: the least that stays if that break goes.
    # Stored only when there is some.
    paused_minutes: int = 0
    # Keys this version doesn't know (written by a newer one).
    # Carried through load, save and undo so going back a version never
    # strips them; never shown or compared.
    extra: dict = field(default_factory=dict, compare=False, repr=False)

    def to_dict(self) -> dict:
        """The stored form: the known fields win over any extra of the same name."""
        out = {**self.extra, **{k: getattr(self, k) for k in ENTRY_FIELDS}}
        if self.note:
            out["note"] = self.note
        if self.break_minutes:
            out["break_minutes"] = self.break_minutes
        if self.break_auto:
            out["break_auto"] = True
        if self.paused_minutes:
            out["paused_minutes"] = self.paused_minutes
        return out

    @classmethod
    def from_dict(cls, e: dict) -> "WorkEntry":
        """Tolerant reader: unknown keys go to `extra`, missing text fields
        are blank (only id and date are required). A note or break of the
        wrong type (some newer shape) stays in `extra` untouched."""
        known = {k: e.get(k, "") for k in ENTRY_FIELDS}
        known = {k: "" if v is None else v for k, v in known.items()}
        note = e.get("note")
        note = note if isinstance(note, str) else ""
        brk = e.get("break_minutes")
        paused = e.get("paused_minutes")
        # type(): True is an int to isinstance
        brk_ok, paused_ok = (type(m) is int and 0 <= m < 24 * 60 for m in (brk, paused))
        auto = e.get("break_auto")
        auto_ok = isinstance(auto, bool)
        read = {"note": isinstance(e.get("note"), str),
                "break_minutes": brk_ok, "break_auto": auto_ok,
                "paused_minutes": paused_ok}
        extra = {k: v for k, v in e.items()
                 if k not in ENTRY_FIELDS and not read.get(k, False)}
        return cls(**known, note=note, break_minutes=brk if brk_ok else 0,
                   break_auto=auto if auto_ok else False,
                   paused_minutes=paused if paused_ok else 0, extra=extra)


ENTRY_FIELDS = ("id", "date", "job_shift", "time_in", "time_out")
NOTE_MAX = 200


def _migrate_from_appdata():
    """Copy AppData data.json to local folder on first run."""
    if _APPDATA_FILE and os.path.exists(_APPDATA_FILE) and not os.path.exists(DATA_FILE):
        shutil.copy2(_APPDATA_FILE, DATA_FILE)


class DataFileCorrupt(ValueError):
    """data.json can't be read and no backup could stand in for it."""


# Set when _load_raw had to stand in a backup for a damaged or missing
# data.json: {"source": <file used>, "damaged_copy": <where the damaged file
# was kept, "" if none>, "reason": "damaged" | "missing"}.
# Read once by the controller's bootstrap to tell the user.
last_recovery: dict | None = None

# How many times data.json has been read and parsed (for tests and profiling)
load_count = 0


def _parse_data(raw: bytes) -> dict | None:
    """data.json's content as a dict, or None if it isn't a JSON object."""
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _read_data_file(path: str) -> dict | None:
    try:
        with open(path, "rb") as f:
            return _parse_data(f.read())
    except OSError:
        return None


def _backup_candidates() -> list[str]:
    """Where a damaged data.json can be restored from, best first: the copy
    from one save ago, then the daily snapshots, newest first."""
    out = [DATA_FILE + ".bak"]
    backup_dir = os.path.join(os.path.dirname(DATA_FILE), "backups")
    try:
        snaps = sorted((f for f in os.listdir(backup_dir)
                        if _DAILY_SNAPSHOT.fullmatch(f)), reverse=True)
    except OSError:
        snaps = []
    out += [os.path.join(backup_dir, f) for f in snaps]
    return out


def _keep_damaged(raw: bytes) -> str:
    """Keep the damaged bytes next to data.json (one copy per distinct
    content, so repeated reads don't pile up copies). Returns its path, or
    "" if it couldn't be written."""
    import hashlib
    path = os.path.join(os.path.dirname(DATA_FILE),
                        f"data.damaged-{hashlib.sha1(raw).hexdigest()[:10]}.json")
    try:
        if not os.path.exists(path):
            with open(path, "wb") as f:
                f.write(raw)
        return path
    except OSError:
        return ""


def _restore_from_backup(reason: str, damaged: str = "") -> dict | None:
    """Stand in the newest backup that reads for data.json and write it
    back, so the next save doesn't back up a bad (or empty) file over a
    good one. None when no backup reads."""
    global last_recovery
    for path in _backup_candidates():
        data = _read_data_file(path)
        if data is None:
            continue
        note = (f" (damaged copy: {damaged or 'could not be kept'})"
                if reason == "damaged" else "")
        append_error_log(f"data.json was {reason}; restored from {path}{note}")
        try:
            _save_raw(data)
        except OSError as exc:
            append_error_log(f"could not write the restored data.json: {exc}")
        last_recovery = {"source": path, "damaged_copy": damaged, "reason": reason}
        return data
    return None


def _recover(raw: bytes) -> dict:
    """data.json is damaged (a crash mid-write, a disk error): keep a copy
    and stand in the newest backup that reads."""
    damaged = _keep_damaged(raw)
    data = _restore_from_backup("damaged", damaged)
    if data is not None:
        return data
    append_error_log(f"data.json is damaged and no backup could be read"
                     f" (damaged copy: {damaged or 'could not be kept'})")
    raise DataFileCorrupt(
        _("Your hours file (data.json) is damaged and no backup of it could be "
          "read.\n\n"
          "The damaged file was kept as {file}. "
          "Backups are in {folder}.",
          file=damaged or DATA_FILE, folder=os.path.join(DATA_DIR, "backups")))


def _load_raw() -> dict:
    """data.json freshly read and parsed: the caller may change and save it."""
    global load_count
    _migrate_from_appdata()
    if not os.path.exists(DATA_FILE):
        # Gone while backups remain (deleted by hand, a sync client, a bad
        # copy of the folder): starting empty would make the first save's
        # snapshot an empty file and push the good ones out of rotation.
        data = _restore_from_backup("missing")
        return data if data is not None else {"entries": [], "pay_rate": 20.0}
    load_count += 1
    with open(DATA_FILE, "rb") as f:   # a locked file raises OSError: not damage
        raw = f.read()
    data = _parse_data(raw)
    return data if data is not None else _recover(raw)


# ── per-call read cache ──────────────────────────────────────────────────────
# One API call can ask for the entries, the pay rate, the prefs... and each
# used to read and parse data.json again. Inside read_cache() the getters
# share one parsed copy instead. It is only trusted while data.json's
# (mtime, size, file id) are unchanged and no save has happened since (every
# _save_raw bumps _write_gen), so a change from this process or another one
# is picked up on the next read. Scopes are per thread: pywebview runs each
# API call on its own thread. Outside a scope nothing is cached.

_cache_local = threading.local()
_write_gen = 0


@contextlib.contextmanager
def read_cache():
    """Share one parsed data.json between the reads in this block (one API
    call). Nests; the cache is dropped when the outermost block ends."""
    depth = getattr(_cache_local, "depth", 0)
    _cache_local.depth = depth + 1
    try:
        yield
    finally:
        _cache_local.depth = depth
        if depth == 0:
            _cache_local.entry = None


def _file_key() -> tuple | None:
    try:
        st = os.stat(DATA_FILE)
    except OSError:
        return None
    return (DATA_FILE, st.st_mtime_ns, st.st_size, st.st_ino)


def _read_raw() -> dict:
    """data.json for reading only: never change or save the result (use
    _load_raw for that). Inside read_cache() it is parsed once per version
    of the file."""
    if not getattr(_cache_local, "depth", 0):
        return _load_raw()
    # key and generation are taken before reading: a change that lands
    # while we read leaves the cached copy already stale, never wrongly fresh
    key, gen = _file_key(), _write_gen
    cached = getattr(_cache_local, "entry", None)
    if key is not None and cached is not None and cached[0] == key and cached[1] == gen:
        return cached[2]
    data = _load_raw()
    _cache_local.entry = (key, gen, data) if key is not None else None
    return data


def _encode(data: dict) -> bytes:
    """data.json's bytes, as text mode wrote them before (os.linesep line
    ends). Raises (UnicodeEncodeError for a lone surrogate) before anything
    touches the disk."""
    text = json.dumps(data, indent=2, ensure_ascii=False)
    return text.replace("\n", os.linesep).encode("utf-8")


# Antivirus, the Search indexer or OneDrive can hold data.json for a moment,
# which makes os.replace fail with PermissionError on Windows
_REPLACE_TRIES = 5
_REPLACE_WAIT = 0.05


def _replace(src: str, dst: str):
    for attempt in range(_REPLACE_TRIES):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == _REPLACE_TRIES - 1:
                raise
            _time.sleep(_REPLACE_WAIT * (attempt + 1))


def _save_raw(data: dict):
    global _write_gen
    _write_gen += 1   # whatever happens below, cached reads are stale now
    # Atomic write: serialize to a temp file, back up the previous good
    # file, then swap the temp file into place. A crash at any point
    # leaves either the old file or the new file intact — never a
    # half-written data.json.
    blob = _encode(data)
    try:
        with open(DATA_FILE, "rb") as f:
            current = f.read()
    except OSError:   # missing, or locked (the replace below reports that)
        current = None
    if current == blob:
        # nothing changed: rewriting would turn .bak into a copy of this
        # file and lose the state from one real save ago
        return
    tmp = DATA_FILE + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        # only a file that reads is worth backing up: copying a damaged one
        # would replace the last good .bak / snapshot with it
        if current is not None and _parse_data(current) is not None:
            try:
                shutil.copy2(DATA_FILE, DATA_FILE + ".bak")
            except OSError:
                pass
            _daily_snapshot()
        _replace(tmp, DATA_FILE)
    except BaseException:
        try:   # never leave a half-written temp file behind
            os.remove(tmp)
        except OSError:
            pass
        raise


# Daily snapshots are kept grandfather-father-son style: the newest
# _SNAPSHOT_KEEP days, plus the newest of each of the _SNAPSHOT_WEEKS newest
# ISO weeks and of the _SNAPSHOT_MONTHS newest months that have one, so a
# mistake noticed weeks later still has a copy from before it.
_SNAPSHOT_KEEP = 14
_SNAPSHOT_WEEKS = 8
_SNAPSHOT_MONTHS = 12
# Only exactly this name is a daily snapshot: pruning and recovery never
# touch anything else in backups/ (a copy made in Explorer, a manual or
# pre-import/-restore/-update copy).
_DAILY_SNAPSHOT = re.compile(r"data-(\d{4}-\d{2}-\d{2})\.json")


def _snapshots_to_keep(days) -> set:
    days = sorted(set(days), reverse=True)
    keep = set(days[:_SNAPSHOT_KEEP])
    weeks: dict = {}
    months: dict = {}
    for d in days:   # newest first: the first one seen is its period's newest
        weeks.setdefault(d.isocalendar()[:2], d)
        months.setdefault((d.year, d.month), d)
    keep.update(sorted(weeks.values(), reverse=True)[:_SNAPSHOT_WEEKS])
    keep.update(sorted(months.values(), reverse=True)[:_SNAPSHOT_MONTHS])
    return keep


def _prune_snapshots(backup_dir: str):
    """Delete the daily snapshots _snapshots_to_keep doesn't keep. A name
    that doesn't parse as a date is left alone."""
    dated = {}
    for f in os.listdir(backup_dir):
        m = _DAILY_SNAPSHOT.fullmatch(f)
        if not m:
            continue
        try:
            dated[f] = date.fromisoformat(m.group(1))
        except ValueError:
            continue
    keep = _snapshots_to_keep(dated.values())
    for f, d in dated.items():
        if d not in keep:
            os.remove(os.path.join(backup_dir, f))


def _daily_snapshot():
    """Keep one copy of data.json per day (as it was before the day's first
    save) in backups/, pruned by _prune_snapshots. The .bak file only ever
    holds the state from one save ago."""
    try:
        backup_dir = os.path.join(os.path.dirname(DATA_FILE), "backups")
        target = os.path.join(backup_dir, f"data-{date.today().isoformat()}.json")
        if os.path.exists(target):
            return
        os.makedirs(backup_dir, exist_ok=True)
        shutil.copy2(DATA_FILE, target)
        _prune_snapshots(backup_dir)
    except OSError:
        pass


_PRE_IMPORT_KEEP = 5


def pre_import_snapshot() -> str:
    """Copy data.json to backups/pre-import-<timestamp>.json before a bulk
    import, keeping the newest _PRE_IMPORT_KEEP. The name must not start
    with "data-": those are the daily snapshots that pruning and recovery
    key on. Returns the copy's path ("" when there is no data.json yet).
    Raises OSError so the caller can refuse to import without a copy."""
    if not os.path.exists(DATA_FILE):
        return ""
    backup_dir = os.path.join(os.path.dirname(DATA_FILE), "backups")
    os.makedirs(backup_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = os.path.join(backup_dir, f"pre-import-{stamp}.json")
    if not os.path.exists(target):   # same second: keep the older state
        shutil.copy2(DATA_FILE, target)
    try:
        copies = sorted(f for f in os.listdir(backup_dir)
                        if f.startswith("pre-import-") and f.endswith(".json"))
        for old in copies[:-_PRE_IMPORT_KEEP]:
            os.remove(os.path.join(backup_dir, old))
    except OSError:
        pass
    return target


_PRE_UPDATE_KEEP = 3


def pre_update_copy(current: str, new: str) -> str:
    """Copy data.json, shifts.txt and session.json to
    backups/pre-update-v<current>-to-v<new>/ before an installer runs over
    the folder they live in, keeping the newest _PRE_UPDATE_KEEP such
    folders. Raises OSError: the update must not run without the copy."""
    def tag(v):
        return re.sub(r"[^0-9A-Za-z.+-]", "_", str(v or "unknown"))
    data_dir = os.path.dirname(DATA_FILE)
    backup_dir = os.path.join(data_dir, "backups")
    target = os.path.join(backup_dir, f"pre-update-v{tag(current)}-to-v{tag(new)}")
    os.makedirs(target, exist_ok=True)
    for src in (DATA_FILE, SHIFTS_FILE, os.path.join(data_dir, "session.json")):
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(target, os.path.basename(src)))
    os.utime(target)   # a retried update counts as the newest copy
    try:
        folders = [os.path.join(backup_dir, f) for f in os.listdir(backup_dir)
                   if f.startswith("pre-update-")]
        folders = [f for f in folders if os.path.isdir(f)]
        folders.sort(key=os.path.getmtime)
        for old in folders[:-_PRE_UPDATE_KEEP]:
            if os.path.normcase(old) != os.path.normcase(target):
                shutil.rmtree(old, ignore_errors=True)
    except OSError:
        pass
    return target


# ── backups the user can see and restore (Settings → Your data) ──────────────
# Every kind below is a copy this app made. Anything else in backups/ (a copy
# made by hand) is neither listed, restored from, nor pruned.

_BACKUP_KINDS = (   # (kind, file-name pattern inside backups/)
    ("daily", _DAILY_SNAPSHOT),
    ("manual", re.compile(r"manual-\d{8}-\d{6}(?:-\d+)?\.json")),
    ("pre-import", re.compile(r"pre-import-\d{8}-\d{6}\.json")),
    ("pre-restore", re.compile(r"pre-restore-\d{8}-\d{6}(?:-\d+)?\.json")),
)
_PRE_UPDATE_DIR = re.compile(r"pre-update-v[0-9A-Za-z.+_-]+-to-v[0-9A-Za-z.+_-]+")
# path -> ((mtime_ns, size), summary): a listing doesn't re-parse old copies
_backup_summaries: dict = {}


def backups_dir() -> str:
    return os.path.join(os.path.dirname(DATA_FILE), "backups")


def _backup_files() -> list[tuple[str, str, str]]:
    """(name, kind, path) for every backup this app made. *name* is the
    only handle the UI gets: restore looks it up here again, so no path from
    outside is ever opened."""
    out = []
    bak = DATA_FILE + ".bak"
    if os.path.isfile(bak):
        out.append(("data.json.bak", "bak", bak))
    folder = backups_dir()
    try:
        names = os.listdir(folder)
    except OSError:
        return out
    for f in names:
        path = os.path.join(folder, f)
        kind = next((k for k, rx in _BACKUP_KINDS if rx.fullmatch(f)), None)
        if kind and os.path.isfile(path):
            out.append((f, kind, path))
        elif _PRE_UPDATE_DIR.fullmatch(f) and os.path.isfile(os.path.join(path, "data.json")):
            out.append((f"{f}/data.json", "pre-update", os.path.join(path, "data.json")))
    return out


def _check_backup(data) -> bool:
    """A copy is restorable when it reads as this app's data: a JSON object
    whose entries (if any) are a list the normal loader can read."""
    if not isinstance(data, dict) or not isinstance(data.get("entries", []), list):
        return False
    try:
        _entries(data)
    except (TypeError, ValueError, AttributeError):
        return False
    return True


def _summarise(path: str) -> dict:
    st = os.stat(path)
    key = (st.st_mtime_ns, st.st_size)
    hit = _backup_summaries.get(path)
    if hit and hit[0] == key:
        return dict(hit[1])
    data = _read_data_file(path)
    ok = _check_backup(data)
    entries = _entries(data) if ok else []
    summary = {
        "ok": ok,
        "entries": len(entries) if ok else None,
        "last_entry_date": max((e.date for e in entries), default=None),
        "size": st.st_size,
        "saved_at": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
    }
    _backup_summaries[path] = (key, summary)
    return dict(summary)


def list_backups() -> list[dict]:
    """Every backup this app made, newest first: {name, kind, saved_at (when
    that data was last saved), size, ok, entries, last_entry_date}. Read-only."""
    out = []
    for name, kind, path in _backup_files():
        try:
            out.append({"name": name, "kind": kind, **_summarise(path)})
        except OSError:
            continue   # vanished or locked mid-listing
    out.sort(key=lambda b: (b["saved_at"], b["name"]), reverse=True)
    return out


def _stamped_copy(prefix: str) -> str:
    """Copy data.json to backups/<prefix>-<timestamp>.json, never over an
    existing file. Raises OSError."""
    folder = backups_dir()
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = os.path.join(folder, f"{prefix}-{stamp}.json")
    n = 2
    while os.path.exists(target):
        target = os.path.join(folder, f"{prefix}-{stamp}-{n}.json")
        n += 1
    shutil.copy2(DATA_FILE, target)
    return target


def manual_backup() -> str:
    """'Back up now': copy data.json to backups/manual-<timestamp>.json.
    Never pruned. Returns the copy's path ("" when there is no data.json yet).
    Raises OSError."""
    if not os.path.exists(DATA_FILE):
        return ""
    return _stamped_copy("manual")


def read_backup(name: str) -> dict | None:
    """The data in the listed backup *name*, or None when there is no such
    backup or it doesn't read as app data."""
    path = next((p for n, _k, p in _backup_files() if n == name), None)
    data = _read_data_file(path) if path else None
    return data if _check_backup(data) else None


def restore_backup(name: str) -> str:
    """Replace data.json with the listed backup *name*. The current
    data.json is copied to backups/pre-restore-<timestamp>.json first (never
    pruned); if that copy fails nothing is replaced. Returns the copy's path
    ("" when there was no data.json). Raises LookupError for an unknown or
    unreadable backup, OSError when a write fails."""
    data = read_backup(name)
    if data is None:
        raise LookupError(name)
    safety = _stamped_copy("pre-restore") if os.path.exists(DATA_FILE) else ""
    _save_raw(data)
    return safety


_ISO_DATE =re.compile(r"\d{4}-\d{2}-\d{2}")


def _normalise_date(s: str) -> str:
    """ISO form of a stored date. Older versions could save loose input such
    as '20250602' verbatim, which hid the entry from every month view."""
    if _ISO_DATE.fullmatch(s):
        return s
    return parse_date_input(s) or s


def _is_entry(e) -> bool:
    """A row this version can show. Rows a newer version may write that
    aren't shifts (a sync tombstone, `{"id", "deleted": true, ...}`) or that
    lack an id or date are skipped, but left untouched on disk."""
    return (isinstance(e, dict) and e.get("deleted") is not True
            and isinstance(e.get("id"), str) and isinstance(e.get("date"), str))


def _entry(e: dict) -> WorkEntry:
    entry = WorkEntry.from_dict(e)
    entry.date = _normalise_date(entry.date)
    return entry


def _entries(data: dict) -> list[WorkEntry]:
    return [_entry(e) for e in data.get("entries", []) if _is_entry(e)]


def load_month(year: int, month: int) -> list[WorkEntry]:
    prefix = f"{year:04d}-{month:02d}"
    return [e for e in _entries(_read_raw()) if e.date.startswith(prefix)]


def load_all_entries() -> list[WorkEntry]:
    return _entries(_read_raw())


def _sort_key(e) -> tuple:
    if not isinstance(e, dict):
        return ("", "")
    return (str(e.get("date") or ""), str(e.get("time_in") or ""))


def save_entry(entry: WorkEntry):
    add_entries([entry])


def add_entries(entries: list[WorkEntry]):
    """Add or replace entries by id with a single save, so a bulk import
    rotates .bak once and is all-or-nothing on disk."""
    if not entries:
        return
    ids = {e.id for e in entries}
    data = _load_raw()
    rows = [e for e in data.get("entries", [])
            if not (isinstance(e, dict) and e.get("id") in ids)]
    rows.extend(e.to_dict() for e in entries)
    for e in rows:
        if _is_entry(e):  # rows load skips (tombstones, bad rows) stay as they are
            e["date"] = _normalise_date(e["date"])
    rows.sort(key=_sort_key)
    data["entries"] = rows
    _save_raw(data)


def delete_entry(entry_id: str):
    data = _load_raw()
    data["entries"] = [e for e in data.get("entries", [])
                       if not (isinstance(e, dict) and e.get("id") == entry_id)]
    _save_raw(data)


def delete_entries(ids) -> int:
    """Remove the entries with these ids with a single save (none when there
    is nothing to remove) and return how many there were. Rows that load
    skips stay, as everywhere."""
    ids = set(ids)
    data = _load_raw()
    rows = data.get("entries", [])
    left = [e for e in rows if not (_is_entry(e) and e.get("id") in ids)]
    if len(left) < len(rows):
        data["entries"] = left
        _save_raw(data)
    return len(rows) - len(left)


def update_entry(entry: WorkEntry):
    save_entry(entry)


_DEFAULT_PAY_RATE = 20.0
PAY_RATES_MAX = 100


def _is_iso_date(v) -> bool:
    return isinstance(v, str) and len(v) == 10 and parse_date_input(v) == v


def _pay_rates(data: dict, today: date | None = None) -> PayRates:
    """The rate history in *data*. Missing (2.1 and older) or unreadable, it
    is the one pay_rate for every date. When pay_rate isn't the rate this
    version last wrote beside the history (`mirror`), an older version
    changed it: that counts from today on. It's compared with the mirror,
    not with today's rate, so a raise dated ahead doesn't look like one."""
    top = data.get("pay_rate", _DEFAULT_PAY_RATE)
    top_ok = is_rate(top)
    top = float(top) if top_ok else _DEFAULT_PAY_RATE
    saved = data.get("pay_rates")
    saved = saved if isinstance(saved, dict) else {}
    raw = saved.get("rows")
    by_day = {r["from"]: {"from": r["from"], "rate": float(r["rate"])}
              for r in (raw if isinstance(raw, list) else [])
              if isinstance(r, dict) and _is_iso_date(r.get("from")) and is_rate(r.get("rate"))}
    if not by_day:
        return PayRates([{"from": PAY_RATES_START, "rate": top}])
    rates = PayRates([by_day[d] for d in sorted(by_day)])
    mirror = saved.get("mirror")
    if top_ok and is_rate(mirror) and top != float(mirror):
        rates = rates.changed_from((today or date.today()).isoformat(), top)
    return rates


def get_pay_rates() -> PayRates:
    """The rate history, with the supplements that go on top."""
    data = _read_raw()
    return PayRates(_pay_rates(data).rows, _supplements(data))


def get_pay_rate() -> float:
    """The rate in effect today."""
    return get_pay_rates().current()


def _put_pay_rates(data: dict, rates: PayRates):
    """Store *rates* in *data*, with today's rate beside them as `pay_rate`,
    which is all an older version reads."""
    now = rates.current()
    saved = data.get("pay_rates")
    data["pay_rates"] = {**(saved if isinstance(saved, dict) else {}),
                         "rows": rates.rows, "mirror": now}
    data["pay_rate"] = now


def settle_pay_rates():
    """Write down what reading the history works out: a rate an older
    version changed gets its row (dated today, so it mustn't wait for a
    later day), and a raise that has come due becomes `pay_rate`. Run at
    startup; writes only when something differs."""
    data = _read_raw()
    if not isinstance(data.get("pay_rates"), dict):
        return
    now = _pay_rates(data).current()
    if data.get("pay_rate") == now and data["pay_rates"].get("mirror") == now:
        return
    data = _load_raw()
    _put_pay_rates(data, _pay_rates(data))
    _save_raw(data)


def set_pay_rate(rate: float):
    """One rate for every date, with no history."""
    data = _load_raw()
    data.pop("pay_rates", None)
    data["pay_rate"] = rate
    _save_raw(data)


def _pay_rates_error(rows) -> str | None:
    """Why *rows* can't be stored as the rate history, or None."""
    if not isinstance(rows, list) or not 1 <= len(rows) <= PAY_RATES_MAX:
        return f"pay_rates must be a list of 1 to {PAY_RATES_MAX} rows"
    for r in rows:
        if not isinstance(r, dict) or set(r) != {"from", "rate"}:
            return "a pay_rates row must be {from, rate}"
        if not _is_iso_date(r["from"]):
            return "pay_rates from must be YYYY-MM-DD"
        if not is_rate(r["rate"]):
            return "a pay_rates rate must be a positive number"
    days = [r["from"] for r in rows]
    if any(a >= b for a, b in zip(days, days[1:])):
        return "pay_rates rows must be in date order, one per date"
    return None


# Settings → Supplements: extra pay by time of day, weekday (Monday = 0) and
# public holiday (7), worked out by PayRates.extra. The agreements differ, so
# there are none until the user adds them.
SUPPLEMENTS_MAX = 20
SUPPLEMENT_KEYS = ("name", "days", "from", "to", "unit", "amount", "since", "until")
SUPPLEMENT_NAME_MAX = 40
SUPPLEMENT_AMOUNT_MAX = {"eur": 1000, "percent": 500}


def _supplement_name_error(v) -> str | None:
    if not isinstance(v, str) or not 1 <= len(" ".join(v.split())) <= SUPPLEMENT_NAME_MAX:
        return f"supplement.name must be text of 1 to {SUPPLEMENT_NAME_MAX} characters"
    if any(unicodedata.category(c) in _BAD_NAME_CATEGORIES or c in _BIDI_CONTROLS for c in v):
        return "supplement.name has control characters"
    return None


def _supplement_error(v) -> str | None:
    """Why *v* can't be stored as one of the supplements, or None."""
    if not isinstance(v, dict) or set(v) != set(SUPPLEMENT_KEYS):
        return "a supplement must be {" + ", ".join(SUPPLEMENT_KEYS) + "}"
    problem = _supplement_name_error(v["name"])
    if problem:
        return problem
    days = v["days"]
    if (not isinstance(days, list) or not days
            or not all(type(d) is int and 0 <= d <= PUBLIC_HOLIDAYS for d in days)):
        return "supplement.days must be weekdays 0 to 6 or 7 (public holidays), at least one"
    for key in ("from", "to"):
        if not isinstance(v[key], str) or parse_time_input(v[key]) != v[key]:
            return f"supplement.{key} must be HH:MM"
    if not isinstance(v["unit"], str) or v["unit"] not in SUPPLEMENT_AMOUNT_MAX:
        return "supplement.unit must be eur or percent"
    if not is_number(v["amount"]) or not 0 < v["amount"] <= SUPPLEMENT_AMOUNT_MAX[v["unit"]]:
        return "supplement.amount must be above 0 and at most " \
               f"{SUPPLEMENT_AMOUNT_MAX[v['unit']]}"
    if not _is_iso_date(v["since"]):
        return "supplement.since must be YYYY-MM-DD"
    if v["until"] is not None and not (_is_iso_date(v["until"]) and v["until"] >= v["since"]):
        return "supplement.until must be null or YYYY-MM-DD, not before since"
    return None


def _supplements_error(v) -> str | None:
    """Why *v* can't be stored as supplements, or None when it can."""
    if not isinstance(v, list) or len(v) > SUPPLEMENTS_MAX:
        return f"supplements must be a list of at most {SUPPLEMENTS_MAX}"
    return next(filter(None, map(_supplement_error, v)), None)


def _clean_supplement(v: dict) -> dict:
    return {**v, "name": " ".join(v["name"].split()), "days": sorted(set(v["days"])),
            "amount": float(v["amount"])}


def _read_supplements(data: dict) -> tuple[list[tuple[dict, dict]], list]:
    """([(rule, its row as stored)], the rows this version can't use)."""
    rows = data.get("supplements")
    good, rest = [], []
    for row in rows if isinstance(rows, list) else []:
        rule = {k: row.get(k) for k in SUPPLEMENT_KEYS} if isinstance(row, dict) else None
        if rule is None or len(good) == SUPPLEMENTS_MAX or _supplement_error(rule):
            rest.append(row)
        else:
            good.append((_clean_supplement(rule), row))
    return good, rest


def _supplements(data: dict) -> list[dict]:
    return [rule for rule, _row in _read_supplements(data)[0]]


def get_supplements() -> list[dict]:
    """[{name, days, from, to, unit, amount, since, until}]. A hand-edited
    rule that can't be right is left out."""
    return _supplements(_read_raw())


def _put_supplements(data: dict, rules: list[dict]):
    """Store *rules* in *data*. A rule that didn't change keeps its row as it
    is, and rows this version can't use stay, after the others."""
    rules = [_clean_supplement(r) for r in rules]
    good, rest = _read_supplements(data)
    if rules == [rule for rule, _row in good]:
        return
    out = []
    for rule in rules:
        same = next((i for i, (old, _row) in enumerate(good) if old == rule), None)
        out.append(rule if same is None else good.pop(same)[1])
    data["supplements"] = out + rest


# Settings → Automatic break (off by default): shifts at least this long get
# this many unpaid minutes as they're saved. Stamped on the entry, so turning
# it on or off never changes shifts already saved.
BREAK_RULE_DEFAULT = {"enabled": False, "min_shift_minutes": 360, "deduct_minutes": 30}
BREAK_SHIFT_MAX = 24 * 60 - 1
BREAK_MAX = 240


def _break_rule_error(v) -> str | None:
    """Why *v* can't be stored as break_rule, or None when it can."""
    if not isinstance(v, dict) or set(v) != set(BREAK_RULE_DEFAULT):
        return "break_rule must be {enabled, min_shift_minutes, deduct_minutes}"
    if not isinstance(v["enabled"], bool):
        return "break_rule.enabled must be true or false"
    shift, deduct = v["min_shift_minutes"], v["deduct_minutes"]
    if type(deduct) is not int or not 1 <= deduct <= BREAK_MAX:
        return f"break_rule.deduct_minutes must be 1 to {BREAK_MAX}"
    if type(shift) is not int or not deduct < shift <= BREAK_SHIFT_MAX:
        return "break_rule.min_shift_minutes must be longer than the break"
    return None


def get_break_rule() -> dict:
    """{enabled, min_shift_minutes, deduct_minutes}. A hand-edited rule that
    can't be right reads as the default, which is off."""
    v = _read_raw().get("break_rule")
    if not isinstance(v, dict):
        return dict(BREAK_RULE_DEFAULT)
    rule = {k: v.get(k) for k in BREAK_RULE_DEFAULT}
    return dict(BREAK_RULE_DEFAULT) if _break_rule_error(rule) else rule


# Settings → Reminders. "long": the timer has run for long_hours (or a pause
# for an hour); "start": no shift by start_time on one of start_days (Monday
# = 0). The app can't know anyone's hours, so "start" is off until asked for.
REMINDERS_DEFAULT = {"long": True, "long_hours": 10,
                     "start": False, "start_time": "09:00", "start_days": [0, 1, 2, 3, 4]}


def _reminders_error(v) -> str | None:
    """Why *v* can't be stored as reminders, or None when it can."""
    if not isinstance(v, dict) or set(v) != set(REMINDERS_DEFAULT):
        return "reminders must be {long, long_hours, start, start_time, start_days}"
    if not isinstance(v["long"], bool) or not isinstance(v["start"], bool):
        return "reminders.long and reminders.start must be true or false"
    if type(v["long_hours"]) is not int or not 1 <= v["long_hours"] <= 23:
        return "reminders.long_hours must be 1 to 23"
    at, days = v["start_time"], v["start_days"]
    if not isinstance(at, str) or parse_time_input(at) != at:
        return "reminders.start_time must be HH:MM"
    if (not isinstance(days, list) or not all(type(d) is int and 0 <= d <= 6 for d in days)
            or days != sorted(set(days))):
        return "reminders.start_days must be weekdays 0 to 6, in order, once each"
    if v["start"] and not days:
        return "reminders.start_days needs at least one day"
    return None


def _copy_reminders(v: dict) -> dict:
    return {**v, "start_days": list(v["start_days"])}


def get_reminders() -> dict:
    """{long, long_hours, start, start_time, start_days}. A hand-edited value
    that can't be right reads as the default."""
    v = _read_raw().get("reminders")
    if not isinstance(v, dict):
        return _copy_reminders(REMINDERS_DEFAULT)
    rules = {k: v.get(k) for k in REMINDERS_DEFAULT}
    return _copy_reminders(REMINDERS_DEFAULT if _reminders_error(rules) else rules)


# Settings → Time balance (balance.py; off by default). `days` is the work
# week (Monday = 0), which time off counts its workdays by even while the
# balance is off. The default counts from the 1st of the current month.
BALANCE_DEFAULT = {"enabled": False, "day_minutes": 450, "days": [0, 1, 2, 3, 4],
                   "opening_minutes": 0}
BALANCE_OPENING_MAX = 1000 * 60
BALANCE_FROM_MIN = "2000-01-01"   # every day since is counted: year 1 would take seconds


def _balance_error(v) -> str | None:
    """Why *v* can't be stored as balance, or None when it can."""
    if not isinstance(v, dict) or set(v) != {"from", *BALANCE_DEFAULT}:
        return "balance must be {enabled, from, day_minutes, days, opening_minutes}"
    if not isinstance(v["enabled"], bool):
        return "balance.enabled must be true or false"
    first = v["from"]
    if (isinstance(first, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", first)
            and first < BALANCE_FROM_MIN):
        return f"balance.from: must be {BALANCE_FROM_MIN} or later"
    if not _is_iso_date(first):
        return "balance.from must be YYYY-MM-DD"
    if type(v["day_minutes"]) is not int or not 1 <= v["day_minutes"] <= 24 * 60:
        return f"balance.day_minutes must be 1 to {24 * 60}"
    days = v["days"]
    if (not isinstance(days, list) or not days
            or not all(type(d) is int and 0 <= d <= 6 for d in days)
            or days != sorted(set(days))):
        return "balance.days must be weekdays 0 to 6, in order, once each, at least one"
    opening = v["opening_minutes"]
    if type(opening) is not int or abs(opening) > BALANCE_OPENING_MAX:
        return f"balance.opening_minutes must be within {BALANCE_OPENING_MAX} either way"
    return None


def _copy_balance(v: dict) -> dict:
    return {**v, "days": list(v["days"])}


def get_balance_rule(today: date | None = None) -> dict:
    """{enabled, from, day_minutes, days, opening_minutes}. A hand-edited
    value that can't be right reads as the default."""
    v = _read_raw().get("balance")
    if isinstance(v, dict):
        rule = {k: v.get(k) for k in ("enabled", "from", "day_minutes", "days",
                                      "opening_minutes")}
        if not _balance_error(rule):
            return _copy_balance(rule)
    first = (today or date.today()).replace(day=1).isoformat()
    return _copy_balance({"from": first, **BALANCE_DEFAULT})


# Time off (`absences`): date ranges, both ends included, sorted by `from`.
# Rows this version can't read are skipped but stay in the file.
ABSENCE_KINDS = {"holiday": N_("Holiday"), "sick": N_("Sick leave"), "flex": N_("Flex day"),
                 "other": N_("Other day off")}
ABSENCE_KEYS = ("id", "from", "to", "kind", "note")
ABSENCE_DAYS_MAX = 366


def is_absence(a) -> bool:
    return (isinstance(a, dict) and a.get("deleted") is not True
            and isinstance(a.get("id"), str) and bool(a["id"])
            and isinstance(a.get("kind"), str) and a["kind"] in ABSENCE_KINDS
            and _is_iso_date(a.get("from")) and _is_iso_date(a.get("to"))
            and 0 <= (date.fromisoformat(a["to"])
                      - date.fromisoformat(a["from"])).days < ABSENCE_DAYS_MAX)


def _absence_rows(data: dict) -> list:
    """The stored list, unreadable rows and all. Readable rows that share an
    id (a hand-edited file) get one of their own after the first, "id#2" and
    so on, the same at every read: an id must name one row, or an edit or
    delete would take the others with it. Written with the next change."""
    rows = data.get("absences")
    if not isinstance(rows, list):
        return []
    taken = {a["id"] for a in rows if is_absence(a)}
    seen, out = set(), []
    for a in rows:
        if is_absence(a):
            if a["id"] in seen:
                n = 2
                while f"{a['id']}#{n}" in taken:
                    n += 1
                a = {**a, "id": f"{a['id']}#{n}"}
                taken.add(a["id"])
            seen.add(a["id"])
        out.append(a)
    return out


def get_absences() -> list[dict]:
    """[{id, from, to, kind, note}], by date."""
    out = []
    for a in _absence_rows(_read_raw()):
        if is_absence(a):
            note = a.get("note")
            out.append({**{k: a[k] for k in ABSENCE_KEYS[:-1]},
                        "note": note if isinstance(note, str) else ""})
    out.sort(key=lambda a: a["from"])
    return out


def absence_overlapping(first: str, last: str, besides: str = "") -> dict | None:
    """The time off that shares a day with first..last (ISO dates), if any,
    other than the row with id *besides*."""
    return next((a for a in get_absences()
                 if a["id"] != besides and a["from"] <= last and a["to"] >= first), None)


def save_absence(row: dict):
    """Add *row*, or put it in place of the one with its id, whose keys this
    version doesn't know are kept. The caller has checked it."""
    data = _load_raw()
    rows, old = [], {}
    for a in _absence_rows(data):
        if is_absence(a) and a["id"] == row["id"]:
            old = a
        else:
            rows.append(a)
    rows.append({**old, **row})
    rows.sort(key=lambda a: str(a.get("from") or "") if isinstance(a, dict) else "")
    data["absences"] = rows
    _save_raw(data)


def delete_absence(absence_id: str) -> dict | None:
    """Remove one and return it, with the keys this version doesn't know, for
    save_absence to put back; None (and no write) when there is no such row."""
    data = _load_raw()
    rows = _absence_rows(data)
    gone = next((a for a in rows
                 if is_absence(a) and a["id"] == absence_id), None)
    if gone is None:
        return None
    data["absences"] = [a for a in rows if a is not gone]
    _save_raw(data)
    note = gone.get("note")
    return {**gone, "note": note if isinstance(note, str) else ""}


def get_default_start_time() -> str:
    return _read_raw().get("default_start_time", "09:30")


def set_default_start_time(t: str):
    data = _load_raw()
    data["default_start_time"] = t
    _save_raw(data)


def new_entry_id() -> str:
    return str(uuid.uuid4())


SHIFTS_FILE = os.path.join(DATA_DIR, "shifts.txt")
_DEFAULT_SHIFTS = ["Sales", "Support", "Warehouse", "Sales/Support", "Training", "Onboarding"]


def _ensure_shifts_file():
    """Create shifts.txt with defaults if it doesn't exist."""
    if not os.path.exists(SHIFTS_FILE):
        with open(SHIFTS_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(_DEFAULT_SHIFTS) + "\n")


def _read_shifts_text() -> str:
    """shifts.txt as text. Notepad may have saved it as ANSI or with a BOM;
    both read. latin-1 decodes any byte, so this never raises for content."""
    with open(SHIFTS_FILE, "rb") as f:
        raw = f.read()
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1")


def _shift_lines(text: str) -> list[str]:
    lines = (ln.replace("﻿", "").strip() for ln in text.splitlines())
    return [ln for ln in lines if ln]


def _shift_key(js) -> str:
    """What makes two shift names the same one: case and outer spaces don't."""
    return js.strip().casefold() if isinstance(js, str) else ""


def _unique_shifts(names, seen=()) -> list[str]:
    """*names* trimmed, blanks and repeats (ignoring case) left out, and
    those whose key is in *seen*. The first spelling wins."""
    seen, out = set(seen), []
    for js in names:
        key = _shift_key(js)
        if key and key not in seen:
            seen.add(key)
            out.append(js.strip())
    return out


def _hidden_shifts(data: dict) -> list[str]:
    """data.json's hidden_shifts. One that is also in shifts.txt is visible."""
    v = data.get("hidden_shifts")
    return _unique_shifts(v) if isinstance(v, list) else []


def _put_hidden_shifts(data: dict, names: list[str]):
    if names:
        data["hidden_shifts"] = names
    else:
        data.pop("hidden_shifts", None)


def _visible_shifts(data: dict, lines: list[str]) -> list[str]:
    """*lines* (shifts.txt), then names used in entries that are neither in
    the file nor hidden, so an imported name still turns up."""
    listed = _unique_shifts(lines)
    known = {_shift_key(js) for js in (*listed, *_hidden_shifts(data))}
    return listed + _unique_shifts((e.job_shift for e in _entries(data)), known)


def get_job_shift_list() -> list[str]:
    """The visible shifts: those in shifts.txt (created with defaults if
    missing) in its order, then previously-used ones that aren't hidden.
    Names are de-duplicated ignoring case; the first spelling (the file's)
    wins."""
    _ensure_shifts_file()
    return _visible_shifts(_read_raw(), _shift_lines(_read_shifts_text()))


def get_job_shifts() -> list[dict]:
    """[{name, hidden, uses}] for Settings → Job shifts: the visible ones in
    order, then the hidden. uses = how many entries have it."""
    visible = get_job_shift_list()
    data = _read_raw()
    hidden = _unique_shifts(_hidden_shifts(data), {_shift_key(js) for js in visible})
    uses: dict[str, int] = {}
    for e in _entries(data):
        key = _shift_key(e.job_shift)
        uses[key] = uses.get(key, 0) + 1
    return [{"name": js, "hidden": i >= len(visible), "uses": uses.get(_shift_key(js), 0)}
            for i, js in enumerate((*visible, *hidden))]


def get_job_shift_history() -> list[str]:
    """Alias for get_job_shift_list() — kept for backward compat."""
    return get_job_shift_list()


def add_job_shift(js: str) -> bool:
    """Append *js* to shifts.txt; a hidden name is visible again with that.
    Returns True if added, False if already present.

    Every other line is kept as it is. A last line Notepad saved without a
    newline doesn't get the new name glued on."""
    _ensure_shifts_file()
    text = _read_shifts_text()
    if _shift_key(js) in map(_shift_key, _shift_lines(text)):
        return False
    newline = _newline_of(text)
    if text and not text.endswith(("\n", "\r")):
        text += newline
    _write_shifts_text(text + js + newline)
    _unhide_shift(js)
    return True


def _unhide_shift(js: str):
    """Take *js* out of hidden_shifts once it's in shifts.txt. The file
    already makes it visible, so a failure is only logged."""
    try:
        data = _load_raw()
        hidden = _hidden_shifts(data)
        left = [h for h in hidden if _shift_key(h) != _shift_key(js)]
        if left != hidden:
            _put_hidden_shifts(data, left)
            _save_raw(data)
    except (OSError, ValueError) as exc:
        append_error_log(f"could not update hidden_shifts: {exc}")


def _newline_of(text: str) -> str:
    return "\r\n" if "\r\n" in text else ("\n" if "\n" in text else os.linesep)


def _write_shifts_text(text: str):
    """Replace shifts.txt whole through a temp file, always as UTF-8, so an
    ANSI file doesn't end up half ANSI, half UTF-8."""
    tmp = SHIFTS_FILE + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(text.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        _replace(tmp, SHIFTS_FILE)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _write_shift_lines(names: list[str], text: str):
    """Make *names* the lines of shifts.txt; *text* is what it holds now."""
    if names != _shift_lines(text):
        newline = _newline_of(text)
        _write_shifts_text("".join(js + newline for js in names))


# The changes below touch data.json first and shifts.txt second: a failure in
# between leaves a name visible, never lost. (Showing one again only needs the
# file, so add_job_shift writes that first.)

def _rows_to_rename(data: dict, old: str, new: str) -> list[dict]:
    return [e for e in data.get("entries", [])
            if _is_entry(e) and _shift_key(e.get("job_shift")) == _shift_key(old)
            and e["job_shift"] != new]


def count_job_shift_renames(old: str, new: str) -> int:
    """How many entries rename_job_shift(old, new, everywhere=True) changes."""
    return len(_rows_to_rename(_read_raw(), old, new))


def rename_job_shift(old: str, new: str, everywhere: bool):
    """Rename *old* in the shift list, and in the entries when *everywhere*.
    Entries that keep the old name get it hidden, or it would come back
    through them. A *new* that is another shift already makes the two one.
    The default shift follows; a hidden shift stays hidden."""
    _ensure_shifts_file()
    text = _read_shifts_text()
    lines, data = _shift_lines(text), _load_raw()
    old_key, new_key = _shift_key(old), _shift_key(new)
    visible = {_shift_key(js) for js in _visible_shifts(data, lines)}
    if everywhere:
        for row in _rows_to_rename(data, old, new):
            row["job_shift"] = new
    hidden = [h for h in _hidden_shifts(data) if _shift_key(h) not in (old_key, new_key)]
    if old_key != new_key and any(_shift_key(e.job_shift) == old_key for e in _entries(data)):
        hidden.append(old)
    if not visible & {old_key, new_key}:
        hidden.append(new)
    _put_hidden_shifts(data, hidden)
    if _shift_key(data.get("default_job_shift")) == old_key:
        data["default_job_shift"] = new
    _save_raw(data)
    if old_key not in visible:
        return
    if old_key != new_key and new_key in map(_shift_key, lines):
        lines = [js for js in lines if _shift_key(js) != old_key]
    elif old_key in map(_shift_key, lines):
        lines = _unique_shifts(new if _shift_key(js) == old_key else js for js in lines)
    else:   # it was only listed through the entries
        lines = [*lines, new]
    _write_shift_lines(lines, text)


def hide_job_shift(js: str, in_use: bool = False):
    """Take *js* off the shift list. Entries keep it; one that no entry uses
    (nor the caller, *in_use*) is forgotten. A default that was *js* goes
    back to the first visible shift."""
    _ensure_shifts_file()
    text = _read_shifts_text()
    lines, data, key = _shift_lines(text), _load_raw(), _shift_key(js)
    hidden = [h for h in _hidden_shifts(data) if _shift_key(h) != key]
    if in_use or any(_shift_key(e.job_shift) == key for e in _entries(data)):
        hidden.append(js)
    was_default = _shift_key(data.get("default_job_shift")) == key
    if was_default:
        del data["default_job_shift"]
    if was_default or hidden != _hidden_shifts(data):
        _put_hidden_shifts(data, hidden)
        _save_raw(data)
    _write_shift_lines([ln for ln in lines if _shift_key(ln) != key], text)


def reorder_job_shifts(names: list[str]) -> bool:
    """Put the visible shifts in the order of *names*. False, changing
    nothing, when those aren't exactly the visible ones."""
    if not isinstance(names, list):
        return False
    visible = {_shift_key(js): js for js in get_job_shift_list()}
    keys = [_shift_key(js) for js in names]
    if len(keys) != len(visible) or set(keys) != set(visible):
        return False
    _write_shift_lines([visible[k] for k in keys], _read_shifts_text())
    return True


def get_default_job_shift() -> str:
    """The shift chosen in Settings ("" = none chosen on purpose). Never set,
    or hidden since: the first visible shift."""
    data = _read_raw()
    stored = data.get("default_job_shift")
    hidden = {_shift_key(js) for js in _hidden_shifts(data)}
    if isinstance(stored, str) and _shift_key(stored) not in hidden:
        return stored
    try:
        shifts = get_job_shift_list()
    except (OSError, ValueError):  # shifts.txt unreadable: the defaults plus shifts in use
        shifts = [js for js in _visible_shifts(data, _DEFAULT_SHIFTS)
                  if _shift_key(js) not in hidden]
    if isinstance(stored, str) and _shift_key(stored) in map(_shift_key, shifts):
        return stored
    return shifts[0] if shifts else ""


def set_default_job_shift(js: str):
    data = _load_raw()
    data["default_job_shift"] = js
    _save_raw(data)


def get_export_format() -> str:
    """Return saved export format: 'Simple' or 'Full'. Default: 'Simple'."""
    return _read_raw().get("export_format", "Simple")


def set_export_format(fmt: str):
    data = _load_raw()
    data["export_format"] = fmt
    _save_raw(data)


def get_export_include_pay() -> bool:
    return bool(_read_raw().get("export_include_pay", False))


def set_export_include_pay(val: bool):
    data = _load_raw()
    data["export_include_pay"] = val
    _save_raw(data)


def get_export_include_names() -> bool:
    """Print employee_name / manager_name on the Full sheet (default off)."""
    return _read_raw().get("export_include_names", False) is True


# Settings → Round shift times (off by default). A top-level key, so an older
# version keeps it when it saves; a hand-edited bad part reads as its default.
ROUNDING_DEFAULT = {"enabled": False, "mode": "nearest", "step": 30}


def _rounding_error(v) -> str | None:
    """Why *v* can't be stored as rounding, or None when it can."""
    if not isinstance(v, dict) or set(v) != set(ROUNDING_DEFAULT):
        return "rounding must be {enabled, mode, step}"
    if not isinstance(v["enabled"], bool):
        return "rounding.enabled must be true or false"
    if v["mode"] not in ROUND_MODES:
        return f"rounding.mode must be one of {ROUND_MODES}"
    if type(v["step"]) is not int or v["step"] not in ROUND_STEPS:
        return f"rounding.step must be one of {ROUND_STEPS}"
    return None


def get_rounding() -> dict:
    """{enabled, mode, step} for rounding timer shifts as they're saved."""
    v = _read_raw().get("rounding")
    v = v if isinstance(v, dict) else {}
    step = v.get("step")
    return {
        "enabled": v.get("enabled") is True,
        "mode": v.get("mode") if v.get("mode") in ROUND_MODES else ROUNDING_DEFAULT["mode"],
        # type() rather than isinstance: neither True nor 30.0 is a step
        "step": step if type(step) is int and step in ROUND_STEPS
        else ROUNDING_DEFAULT["step"],
    }


def get_last_seen_version() -> str | None:
    """Return the version string from the last time the app ran, or None on first install."""
    return _read_raw().get("last_seen_version")


def set_last_seen_version(v: str):
    data = _load_raw()
    data["last_seen_version"] = v
    _save_raw(data)


APPEARANCE_MODES = ("System", "Light", "Dark")


def get_appearance_mode() -> str:
    """'System', 'Light' or 'Dark'. Default: 'System' (follow Windows)."""
    mode = _read_raw().get("appearance_mode", "System")
    return mode if mode in APPEARANCE_MODES else "System"


def set_appearance_mode(mode: str):
    if mode not in APPEARANCE_MODES:
        raise ValueError(f"appearance mode must be one of {APPEARANCE_MODES}")
    data = _load_raw()
    data["appearance_mode"] = mode
    _save_raw(data)


_GEOMETRY = re.compile(r"\d+x\d+[+-]-?\d+[+-]-?\d+")
# the form Tk's wm_geometry() reports ("+-1500" for a negative position)
_TK_GEOMETRY = re.compile(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)")


def _legacy_geometry(saved) -> tuple[str, bool] | None:
    if not isinstance(saved, dict):
        return None
    geom = saved.get("geometry")
    if not isinstance(geom, str) or not _GEOMETRY.fullmatch(geom):
        return None
    return geom, bool(saved.get("zoomed", False))


def get_window_geometry() -> tuple[str, bool] | None:
    """(Tk geometry string of the restored window, was it maximised) from
    the last close, or None if never saved or unreadable."""
    return _legacy_geometry(_read_raw().get("window_geometry"))


def set_window_geometry(geom: str, zoomed: bool):
    data = _load_raw()
    data["window_geometry"] = {"geometry": geom, "zoomed": bool(zoomed)}
    _save_raw(data)


_PLACEMENT_VERSION = 2
_PLACEMENT_KEYS = ("left", "top", "right", "bottom")


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _clean_placement(p) -> dict | None:
    if not isinstance(p, dict) or p.get("v") != _PLACEMENT_VERSION:
        return None
    if not all(_is_int(p.get(k)) for k in _PLACEMENT_KEYS):
        return None
    if p["right"] <= p["left"] or p["bottom"] <= p["top"]:
        return None
    return {"v": _PLACEMENT_VERSION,
            **{k: p[k] for k in _PLACEMENT_KEYS},
            "maximized": bool(p.get("maximized", False))}


def get_window_placement() -> dict | None:
    """Restored-window rectangle and maximised flag from the last close:
    {v: 2, left, top, right, bottom, maximized}. Falls back to the v1 Tk
    geometry ("WxH+X+Y"); None if neither is usable."""
    data = _read_raw()
    placement = _clean_placement(data.get("window_placement"))
    if placement is not None:
        return placement
    legacy = _legacy_geometry(data.get("window_geometry"))
    m = _TK_GEOMETRY.fullmatch(legacy[0]) if legacy else None
    if m is None:
        return None
    w, h, x, y = (int(g) for g in m.groups())
    if w <= 0 or h <= 0:
        return None
    return {"v": _PLACEMENT_VERSION, "left": x, "top": y, "right": x + w,
            "bottom": y + h, "maximized": legacy[1]}


def set_window_placement(placement: dict):
    """Store a placement (see get_window_placement). The v1 geometry key is
    written too, so a downgrade to v1.3 still restores the window."""
    clean = _clean_placement({**placement, "v": _PLACEMENT_VERSION}
                             if isinstance(placement, dict) else None)
    if clean is None:
        raise ValueError(f"invalid window placement: {placement!r}")
    w, h = clean["right"] - clean["left"], clean["bottom"] - clean["top"]
    data = _load_raw()
    data["window_placement"] = clean
    data["window_geometry"] = {"geometry": f"{w}x{h}+{clean['left']}+{clean['top']}",
                               "zoomed": clean["maximized"]}
    _save_raw(data)


UI_PREF_DEFAULTS = {"lulz": False, "reduce_effects": False, "lulz_sound": False,
                    "liquid_glass": False, "target_hours": 8.0, "pet": "off", "pet_name": "",
                    "pet_hint_seen": False, "pet_skin": "classic", "zoom": 100,
                    "tray_icon": True, "close_to_tray": False, "tray_told": False,
                    "language": "en"}
_BOOL_PREFS = ("lulz", "reduce_effects", "lulz_sound", "liquid_glass", "pet_hint_seen",
               "tray_icon", "close_to_tray", "tray_told")
TARGET_HOURS_RANGE = (1.0, 24.0)
PETS = ("off", "familiar", "wizard")
PET_NAME_MAX = 24
# Pet looks (frontend/src/views/pet/petSkins.ts). Each unlocks at a pet level;
# the app shows a locked choice as classic, so only the id is checked here.
PET_SKINS = ("classic", "cosmic", "neon", "gilded", "legend")
LANGUAGES = ("en", "fi")
# In-app UI zoom, percent (Ctrl+= / Ctrl+- / Ctrl+0): 80 to 150 in steps of 10.
ZOOM_LEVELS = tuple(range(80, 151, 10))


# Control, surrogate, private-use and line/paragraph separator characters, and
# the bidi overrides. Joiners (ZWJ in emoji, ZWNJ in Persian/Indic names) and
# variation selectors are fine.
_BAD_NAME_CATEGORIES = ("Cc", "Cs", "Co", "Zl", "Zp")
_BIDI_CONTROLS = {chr(c) for c in (*range(0x202A, 0x202F), *range(0x2066, 0x206A))}


def _pet_name_error(v) -> str | None:
    """Why *v* can't be a pet name, or None when it can."""
    if not isinstance(v, str):
        return f"pet_name must be text of at most {PET_NAME_MAX} characters"
    if any(unicodedata.category(c) in _BAD_NAME_CATEGORIES or c in _BIDI_CONTROLS for c in v):
        return "pet_name has control characters"
    if len(" ".join(v.split())) > PET_NAME_MAX:
        return f"pet_name must be text of at most {PET_NAME_MAX} characters"
    return None


JOB_SHIFT_MAX = 100


def clean_job_shift(v) -> str:
    """A job/shift name as typed, trimmed with inner runs of spaces made one.
    Raises ValueError (worded for the user) for non-text, a line break, tab
    or other control character (a newline would split shifts.txt), or a name
    over JOB_SHIFT_MAX characters. None is ""."""
    if v is None:
        return ""
    if not isinstance(v, str):
        raise ValueError(_("The shift name must be text."))
    if any(unicodedata.category(c) in _BAD_NAME_CATEGORIES or c in _BIDI_CONTROLS for c in v):
        raise ValueError(_("Shift names can't contain line breaks, tabs or other "
                           "control characters."))
    name = " ".join(v.split())
    if len(name) > JOB_SHIFT_MAX:
        raise ValueError(_("Shift names can be at most {max} characters.", max=JOB_SHIFT_MAX))
    return name


def clean_note(v) -> str:
    """A shift note as typed: one line, trimmed, inner whitespace (line
    breaks and tabs included) made single spaces. None is "". Raises
    ValueError (worded for the user) for non-text, other control characters
    or a note over NOTE_MAX characters."""
    if v is None:
        return ""
    if not isinstance(v, str):
        raise ValueError(_("The note must be text."))
    note = " ".join(v.split())
    if any(unicodedata.category(c) in _BAD_NAME_CATEGORIES or c in _BIDI_CONTROLS
           for c in note):
        raise ValueError(_("Notes can't contain control characters."))
    if len(note) > NOTE_MAX:
        raise ValueError(_("Notes can be at most {max} characters.", max=NOTE_MAX))
    return note


def _clean_pet_name(v) -> str | None:
    """Trimmed name, or None when *v* is not a usable one ("" = default name)."""
    if _pet_name_error(v):
        return None
    return " ".join(v.split())


def _valid_target_hours(v) -> bool:
    return is_number(v) and TARGET_HOURS_RANGE[0] <= v <= TARGET_HOURS_RANGE[1]


def _valid_zoom(v) -> bool:
    return is_number(v) and v == int(v) and int(v) in ZOOM_LEVELS


def _clean_ui_prefs(raw) -> dict:
    prefs = dict(UI_PREF_DEFAULTS)
    if isinstance(raw, dict):
        for key in _BOOL_PREFS:
            if isinstance(raw.get(key), bool):
                prefs[key] = raw[key]
        if _valid_target_hours(raw.get("target_hours")):
            prefs["target_hours"] = float(raw["target_hours"])
        if raw.get("pet") in PETS:
            prefs["pet"] = raw["pet"]
        name = _clean_pet_name(raw.get("pet_name"))
        if name is not None:
            prefs["pet_name"] = name
        if raw.get("pet_skin") in PET_SKINS:
            prefs["pet_skin"] = raw["pet_skin"]
        if _valid_zoom(raw.get("zoom")):
            prefs["zoom"] = int(raw["zoom"])
        if raw.get("language") in LANGUAGES:
            prefs["language"] = raw["language"]
    return prefs


def merge_ui_prefs(base, changes: dict) -> dict:
    """*base* (cleaned) with the keys in *changes* applied. Raises
    ValueError for an unknown key or a bad value."""
    if not isinstance(changes, dict):
        raise ValueError("ui_prefs must be an object")
    prefs = _clean_ui_prefs(base)
    for key, value in changes.items():
        if key in _BOOL_PREFS:
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be true or false")
            # "Still open in the tray" has been said: the app sets this itself,
            # and a page that loaded its settings earlier must not undo it
            prefs[key] = value or (key == "tray_told" and prefs[key])
        elif key == "target_hours":
            if not _valid_target_hours(value):
                raise ValueError("target_hours must be between 1 and 24")
            prefs[key] = float(value)
        elif key == "pet":
            if value not in PETS:
                raise ValueError("pet must be off, familiar or wizard")
            prefs[key] = value
        elif key == "pet_name":
            problem = _pet_name_error(value)
            if problem:
                raise ValueError(problem)
            prefs[key] = " ".join(value.split())
        elif key == "pet_skin":
            if value not in PET_SKINS:
                raise ValueError(f"pet_skin must be one of {', '.join(PET_SKINS)}")
            prefs[key] = value
        elif key == "zoom":
            if not _valid_zoom(value):
                raise ValueError("zoom must be 80 to 150 in steps of 10")
            prefs[key] = int(value)
        elif key == "language":
            if value not in LANGUAGES:
                raise ValueError("language must be en or fi")
            prefs[key] = value
        else:
            raise ValueError(f"unknown ui pref: {key}")
    return prefs


def get_ui_prefs() -> dict:
    """{lulz, reduce_effects, lulz_sound, liquid_glass, target_hours, pet, pet_name,
    pet_hint_seen, pet_skin, zoom, tray_icon, close_to_tray, tray_told, language},
    defaults for anything unset."""
    return _clean_ui_prefs(_read_raw().get("ui_prefs"))


def set_ui_prefs(changes: dict) -> dict:
    """Apply a partial ui_prefs update; returns the stored prefs."""
    data = _load_raw()
    prefs = merge_ui_prefs(data.get("ui_prefs"), changes)
    data["ui_prefs"] = prefs
    _save_raw(data)
    return prefs


def _clean_achievements_seen(raw) -> dict:
    out = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(k, str) and isinstance(v, str) and _ISO_DATE.fullmatch(v):
                out[k] = v
    return out


def get_achievements_seen() -> dict | None:
    """{achievement id: "YYYY-MM-DD" it was met}, or None if achievements have
    never been acknowledged (first run: everything already met is backfilled)."""
    raw = _read_raw().get("achievements_seen")
    return None if raw is None else _clean_achievements_seen(raw)


def add_achievements_seen(seen: dict) -> dict:
    """Merge *seen* into the stored set (earliest date wins) and return it.
    Always writes, so an empty dict ends the first run."""
    data = _load_raw()
    merged = _clean_achievements_seen(data.get("achievements_seen"))
    for k, v in _clean_achievements_seen(seen).items():
        merged[k] = min(v, merged.get(k, v))
    data["achievements_seen"] = merged
    _save_raw(data)
    return merged


EXPORT_FORMATS = ("Simple", "Full")

# names printed on the Full (EAS) sheet while export_include_names is on;
# "" leaves the line blank
SHEET_NAME_KEYS = ("employee_name", "manager_name")
SHEET_NAME_MAX = 60


def _sheet_name_error(key: str, v) -> str | None:
    """Why *v* can't be stored as *key*, or None when it can."""
    if not isinstance(v, str):
        return f"{key} must be text of at most {SHEET_NAME_MAX} characters"
    if any(unicodedata.category(c) in _BAD_NAME_CATEGORIES or c in _BIDI_CONTROLS for c in v):
        return f"{key} has control characters"
    if len(" ".join(v.split())) > SHEET_NAME_MAX:
        return f"{key} must be text of at most {SHEET_NAME_MAX} characters"
    return None


def get_sheet_names() -> dict:
    """{employee_name, manager_name}: trimmed, "" when unset or unusable."""
    data = _read_raw()
    out = {}
    for key in SHEET_NAME_KEYS:
        v = data.get(key, "")
        out[key] = "" if _sheet_name_error(key, v) else " ".join(v.split())
    return out


def _check_setting(key: str, value):
    if key == "pay_rate":
        if not is_rate(value):
            raise ValueError("pay_rate must be a positive number")
    elif key == "pay_rates":
        problem = _pay_rates_error(value)
        if problem:
            raise ValueError(problem)
    elif key == "break_rule":
        problem = _break_rule_error(value)
        if problem:
            raise ValueError(problem)
    elif key == "reminders":
        problem = _reminders_error(value)
        if problem:
            raise ValueError(problem)
    elif key == "balance":
        problem = _balance_error(value)
        if problem:
            raise ValueError(problem)
    elif key == "supplements":
        problem = _supplements_error(value)
        if problem:
            raise ValueError(problem)
    elif key == "default_start_time":
        if not isinstance(value, str) or parse_time_input(value) != value:
            raise ValueError("default_start_time must be HH:MM")
    elif key == "default_job_shift":
        if not isinstance(value, str):
            raise ValueError("default_job_shift must be a string")
    elif key == "export_format":
        if value not in EXPORT_FORMATS:
            raise ValueError(f"export_format must be one of {EXPORT_FORMATS}")
    elif key in ("export_include_pay", "export_include_names"):
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be true or false")
    elif key == "appearance_mode":
        if value not in APPEARANCE_MODES:
            raise ValueError(f"appearance mode must be one of {APPEARANCE_MODES}")
    elif key in SHEET_NAME_KEYS:
        problem = _sheet_name_error(key, value)
        if problem:
            raise ValueError(problem)
    elif key == "rounding":
        problem = _rounding_error(value)
        if problem:
            raise ValueError(problem)
    elif key != "ui_prefs":
        raise ValueError(f"unknown setting: {key}")


def save_settings(values: dict):
    """Write several settings in one load/save, so either all or none of
    them are stored. Keys are the data.json names (pay_rate,
    default_start_time, default_job_shift, export_format,
    export_include_pay, export_include_names, appearance_mode,
    employee_name, manager_name, rounding, break_rule, reminders, balance,
    supplements, ui_prefs — which may be partial). pay_rates is the whole rate history as a list of
    rows; a pay_rate on its own is a new rate from today.
    Raises ValueError, writing nothing, for a bad key or value."""
    for key, value in values.items():
        _check_setting(key, value)
    data = _load_raw()
    if "pay_rates" in values:
        _put_pay_rates(data, PayRates([{"from": r["from"], "rate": float(r["rate"])}
                                       for r in values["pay_rates"]]))
    elif "pay_rate" in values:
        rates = _pay_rates(data)
        # the rate already in effect is no change (and starts no history)
        if float(values["pay_rate"]) != rates.current():
            _put_pay_rates(data, rates.changed_from(date.today().isoformat(),
                                                    values["pay_rate"]))
        elif "pay_rates" not in data:
            data["pay_rate"] = float(values["pay_rate"])  # may have been unreadable
    for key, value in values.items():
        if key in ("pay_rate", "pay_rates"):
            continue
        if key == "supplements":
            _put_supplements(data, value)
            continue
        if key == "ui_prefs":
            value = merge_ui_prefs(data.get("ui_prefs"), value)
        elif key in SHEET_NAME_KEYS:
            value = " ".join(value.split())
        elif key in ("rounding", "break_rule"):
            value = dict(value)
        elif key == "reminders":
            value = _copy_reminders(value)
        elif key == "balance":
            value = _copy_balance(value)
        data[key] = value
    _save_raw(data)


ERROR_LOG = os.path.join(DATA_DIR, "error.log")
_ERROR_LOG_MAX = 256 * 1024
_ERROR_LOG_LOCK = threading.Lock()


def append_error_log(text: str):
    """Append a timestamped traceback to error.log next to data.json (the
    exe has no console). Once over _ERROR_LOG_MAX, the older half is
    dropped. Never raises. Serialised, so threads logging at once can't
    interleave lines or race the trim."""
    try:
        with _ERROR_LOG_LOCK:
            if os.path.exists(ERROR_LOG) and os.path.getsize(ERROR_LOG) > _ERROR_LOG_MAX:
                with open(ERROR_LOG, "r", encoding="utf-8", errors="replace") as f:
                    kept = f.read()[-_ERROR_LOG_MAX // 2:]
                with open(ERROR_LOG, "w", encoding="utf-8") as f:
                    f.write(kept)
            with open(ERROR_LOG, "a", encoding="utf-8") as f:
                f.write(f"--- {datetime.now().isoformat(timespec='seconds')}\n{text.rstrip()}\n")
    except OSError:
        pass


_ERROR_LOG_STAMP = re.compile(r"^--- (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)$", re.M)


def read_error_log() -> str:
    """error.log's text, or "" when there is none (Settings → Save a copy)."""
    with _ERROR_LOG_LOCK:
        try:
            with open(ERROR_LOG, "r", encoding="utf-8", errors="replace") as f:
                return f.read()
        except FileNotFoundError:
            return ""


def error_log_info(text: str | None = None) -> dict:
    """How big error.log is, how many entries it holds and when the newest
    one was written (a local-naive ISO datetime, or None)."""
    if text is None:
        text = read_error_log()
    stamps = _ERROR_LOG_STAMP.findall(text)
    try:
        size = os.path.getsize(ERROR_LOG)
    except OSError:
        size = 0
    return {"exists": os.path.exists(ERROR_LOG), "size": size,
            "entries": len(stamps), "last_at": stamps[-1] if stamps else None}
