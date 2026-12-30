"""What the tray icon says: plain functions, no WinForms. The real icon is
tried by hand."""
from datetime import date, datetime

import pytest

import i18n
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
    assert tray.tooltip(PAUSED, NOW) == "Paused 12:00 · 2:30 · since 09:00 · Työaikaweleho"


def test_tooltip_fits_notifyicon():
    # over 63 characters NotifyIcon.Text throws
    forgotten = _clock(datetime(1971, 1, 1), pauses=[(_at(12), None)])
    assert len(tray.tooltip(forgotten, NOW)) <= 63


def _stamp(day, h, m=0):
    return datetime(2026, 9, day, h, m).timestamp()


FRIDAY, YESTERDAY = datetime(2026, 9, 18, 9), datetime(2026, 9, 22, 22, 5)


@pytest.mark.parametrize("clock, en, fi", [
    (RUNNING, "3:12 · since 09:00", "3:12 · alkoi 09:00"),
    (_clock(YESTERDAY), "14:07 · since Tue 22:05", "14:07 · alkoi ti 22:05"),
    (_clock(FRIDAY), "123:12 · since Fri 09:00", "123:12 · alkoi pe 09:00"),
    (PAUSED, "Paused 12:00 · 2:30 · since 09:00", "Tauko 12:00 · 2:30 · alkoi 09:00"),
    # paused today, on since yesterday
    (_clock(YESTERDAY, [(_stamp(23, 1), None)]),
     "Paused 01:00 · 2:55 · since Tue 22:05", "Tauko 01:00 · 2:55 · alkoi ti 22:05"),
    # paused overnight
    (_clock(datetime(2026, 9, 22, 9), [(_stamp(22, 11), _stamp(22, 12)), (_stamp(22, 16), None)]),
     "Paused Tue 16:00 · 6:00 · since Tue 09:00", "Tauko ti 16:00 · 6:00 · alkoi ti 09:00"),
])
def test_state_line_names_the_day_when_it_is_not_today(clock, en, fi):
    for language, line in (("en", en), ("fi", fi)):
        i18n.set_language(language)
        assert tray.state_line(clock, NOW) == line
        assert tray.tooltip(clock, NOW) == f"{line} · Työaikaweleho"
        assert len(tray.tooltip(clock, NOW)) <= tray.TIP_MAX


def test_tooltip_drops_the_name_before_it_cuts_a_time(monkeypatch):
    clock = _clock(FRIDAY, [(_stamp(22, 16), None)])
    line = "Paused Tue 16:00 · 103:00 · since Fri 09:00"
    monkeypatch.setattr(tray, "TIP_MAX", len(line) + 5)
    assert tray.tooltip(clock, NOW) == line


def test_worked_time_never_goes_below_zero():
    assert tray.worked_seconds(_clock(datetime(2026, 9, 23, 13)), NOW) == 0.0


@pytest.mark.parametrize("clock, ids, first", [
    (None, ["state", "start", "open", "quit"], "No shift running"),
    (RUNNING, ["state", "pause", "stop", "open", "quit"], "3:12 · since 09:00"),
    (PAUSED, ["state", "resume", "stop", "open", "quit"], "Paused 12:00 · 2:30 · since 09:00"),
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


@pytest.mark.parametrize("today, en, fi", [
    (date(2026, 12, 24), "", ""),
    (date(2026, 12, 25), "Thu 24 Dec · ", "to 24.12. · "),
])
def test_result_note_names_another_day(today, en, fi):
    result = {"status": "saved", "entry": {**ENTRY, "date": "2026-12-24"}}
    for language, day in (("en", en), ("fi", fi)):
        i18n.set_language(language)
        _title, text = tray.result_note("stop", result, today)
        assert text.startswith(f"{day}22:00–06:00 +1 · 7")


def test_result_note_says_why_a_clock_set_back_saves_nothing(tmp_storage, tmp_timer):
    from timer import WorkTimer
    from webapp.controller import ShiftController
    now = [NINE]
    ctrl = ShiftController(timer=WorkTimer(), clock=lambda: now[0])
    ctrl.timer_start("now", job_shift="GPSR")
    now[0] = datetime(2026, 9, 23, 7)
    title, text = tray.result_note("stop", ctrl.timer_stop("tray"))
    assert title == "Shift not saved" and "\n" not in text
    assert "clock shows 07:00" in text and "(09:00)" in text


def test_dispose_after_a_failed_create():
    icon = tray.TrayIcon("missing.ico", lambda: None, lambda name: None)
    icon.balloon("a", "b")
    icon.update()
    icon.dispose()
    icon.dispose()
