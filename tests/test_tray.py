"""What the tray icon says: plain functions, no WinForms. The real icon is
tried by hand."""
from datetime import datetime

import pytest

from webapp import tray

NOW = datetime(2026, 9, 23, 12, 12, 40)
NINE = datetime(2026, 9, 23, 9, 0, 0)


def _at(h, m=0):
    return datetime(2026, 9, 23, h, m).timestamp()


def _clock(start=NINE, pauses=()):
    return {"start": start, "pauses": [list(p) for p in pauses], "job_shift": "GPSR"}


RUNNING = _clock()
PAUSED = _clock(pauses=[(_at(10), _at(10, 30)), (_at(12), None)])


def test_state():
    assert tray.state_of(None) == tray.IDLE
    assert tray.state_of(RUNNING) == tray.RUNNING
    assert tray.state_of(PAUSED) == tray.PAUSED
    assert tray.state_of(_clock(pauses=[(_at(10), _at(11))])) == tray.RUNNING


def test_tooltip():
    assert tray.tooltip(None, NOW) == "Työaikaweleho"
    assert tray.tooltip(RUNNING, NOW) == "3:12 · since 09:00 · Työaikaweleho"
    assert tray.tooltip(PAUSED, NOW) == "Paused · 2:30 · since 09:00 · Työaikaweleho"


def test_tooltip_fits_notifyicon():
    # over 63 characters NotifyIcon.Text throws
    forgotten = _clock(datetime(1971, 1, 1), pauses=[(_at(12), None)])
    assert len(tray.tooltip(forgotten, NOW)) <= 63


def test_worked_time_never_goes_below_zero():
    assert tray.worked_seconds(_clock(datetime(2026, 9, 23, 13)), NOW) == 0.0


@pytest.mark.parametrize("clock, ids, first", [
    (None, ["state", "start", "open", "quit"], "No shift running"),
    (RUNNING, ["state", "pause", "stop", "open", "quit"], "3:12 · since 09:00"),
    (PAUSED, ["state", "resume", "stop", "open", "quit"], "Paused · 2:30 · since 09:00"),
])
def test_menu(clock, ids, first):
    items = tray.menu_items(clock, NOW)
    assert list(items) == ids
    assert [i for i in tray.MENU_IDS if i in items] == ids   # the order on screen
    assert items["state"] == first


ENTRY = {"time_in": "22:00", "time_out_display": "06:00 +1", "minutes": 450, "job_shift": "GPSR"}


@pytest.mark.parametrize("name, result, note", [
    ("stop", {"status": "saved", "entry": ENTRY},
     ("Shift saved", "22:00–06:00 +1 · 7h 30m · GPSR")),
    ("stop", {"status": "saved", "entry": ENTRY, "ended_at_pause": True},
     ("Shift saved", "22:00–06:00 +1 · 7h 30m · GPSR\nIt ended when the pause began.")),
    ("stop", {"status": "saved", "entry": ENTRY, "clock_change": -60},
     ("Shift saved", "22:00–06:00 +1 · 7h 30m · GPSR\nThe clocks went back, so it goes by clock time.")),
    ("stop", {"status": "saved", "entry": ENTRY, "clock_change": 60},
     ("Shift saved", "22:00–06:00 +1 · 7h 30m · GPSR\nThe clocks went forward, so it goes by clock time.")),
    ("stop", {"status": "discarded", "message": "Shift under a minute — not saved"},
     ("Nothing saved", "Shift under a minute — not saved")),
    ("stop", {"status": "needs_confirm"}, None),   # the page asks
    ("start", {"status": "ok"}, None),
    ("pause", {"status": "error", "error": {"code": "not_running", "message": "x"}}, None),
    ("stop", {"status": "error", "error": {"code": "save_failed", "message": "Locked.\n\nTry again."}},
     ("Shift not saved", "Locked. Try again.")),
    ("start", {"status": "error", "error": {"code": "save_failed", "message": "Locked."}},
     ("That didn't work", "Locked.")),
])
def test_result_note(name, result, note):
    assert tray.result_note(name, result) == note


def test_dispose_after_a_failed_create():
    icon = tray.TrayIcon("missing.ico", lambda: None, lambda name: None)
    icon.balloon("a", "b")
    icon.update()
    icon.dispose()
    icon.dispose()
