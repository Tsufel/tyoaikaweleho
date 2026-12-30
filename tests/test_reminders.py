"""Settings → Reminders (2.4): when each one is due (webapp/reminders.py), and
the setting itself in storage and the controller."""
from datetime import date, datetime, timedelta

import pytest

import storage
from timer import WorkTimer
from webapp import controller
from webapp.controller import ShiftController
from webapp.reminders import Reminders

T0 = datetime(2026, 9, 23, 7, 58)   # a Wednesday
RULES = {**storage.REMINDERS_DEFAULT, "start": True}


def _never(day):
    raise AssertionError("entries read for nothing")


def _no_shift(day):
    return False


def _clock(start=T0, *pauses):
    return {"start": start, "job_shift": "Sales",
            "pauses": [[b.timestamp(), e and e.timestamp()] for b, e in pauses]}


def _kinds(found):
    return [f["kind"] for f in found]


def _after(**kw):
    return T0 + timedelta(**kw)


# ── still running ────────────────────────────────────────────────────────────

def test_long_comes_once_at_the_hours_set():
    r = Reminders()
    assert r.due(_after(hours=9, minutes=59), _clock(), RULES, _never) == []
    [found] = r.due(_after(hours=10), _clock(), RULES, _never)
    assert found == {"kind": "long", "title": "Still working?",
                     "text": "The timer has been running for 10h 00m (since 07:58)."}
    for h in (10, 11, 23):
        assert r.due(_after(hours=h, minutes=1), _clock(), RULES, _never) == []


def test_long_names_the_day_once_it_is_another_one():
    [found] = Reminders().due(_after(hours=20), _clock(), RULES, _never)
    assert "(since Wed 07:58)" in found["text"]


def test_long_comes_again_for_the_next_shift():
    r = Reminders()
    assert _kinds(r.due(_after(hours=10), _clock(), RULES, _never)) == ["long"]
    r.due(_after(hours=11), None, {**RULES, "start": False}, _never)
    later = _after(hours=24)
    assert r.due(_after(hours=25), _clock(later), RULES, _never) == []
    assert _kinds(r.due(_after(hours=34), _clock(later), RULES, _never)) == ["long"]


def test_a_moved_start_or_another_limit_rearms_long():
    r = Reminders()
    r.due(_after(hours=11), _clock(), RULES, _never)
    moved = _clock(_after(minutes=30))
    assert _kinds(r.due(_after(hours=11), moved, RULES, _never)) == ["long"]
    assert r.due(_after(hours=11, minutes=1), moved, RULES, _never) == []
    longer = {**RULES, "long_hours": 12}
    assert r.due(_after(hours=11, minutes=2), moved, longer, _never) == []
    assert _kinds(r.due(_after(hours=13), moved, longer, _never)) == ["long"]


# ── still on the next morning ────────────────────────────────────────────────

def _day(d, h, m=0):
    return datetime(2026, 9, 23 + d, h, m)


NIGHT_START = _day(0, 21)
# what's left on, and which reminder it gets
LEFT_ON = [(_clock(), "long"), (_clock(T0, (_day(0, 16), None)), "paused")]


@pytest.mark.parametrize("clock, kind", LEFT_ON)
def test_left_on_is_mentioned_again_each_morning(clock, kind):
    r = Reminders()
    assert _kinds(r.due(_day(0, 18), clock, RULES, _never)) == [kind]
    for at in (_day(0, 23), _day(1, 0, 5), _day(1, 6, 59)):
        assert r.due(at, clock, RULES, _never) == []
    [found] = r.due(_day(1, 7), clock, RULES, _never)
    assert found["kind"] == kind and "since Wed " in found["text"]
    for at in (_day(1, 7, 1), _day(1, 12), _day(1, 23, 59), _day(2, 6, 59)):
        assert r.due(at, clock, RULES, _never) == []
    assert _kinds(r.due(_day(2, 9), clock, RULES, _never)) == [kind]
    assert r.due(_day(2, 15), clock, RULES, _never) == []


@pytest.mark.parametrize("clock", [
    _clock(NIGHT_START), _clock(NIGHT_START, (_day(1, 5), None))])
def test_shown_early_in_the_morning_waits_four_hours(clock):
    r = Reminders()
    rules = {**RULES, "long_hours": 9}
    assert len(r.due(_day(1, 6), clock, rules, _never)) == 1
    assert r.due(_day(1, 7), clock, rules, _never) == []
    assert r.due(_day(1, 9, 59), clock, rules, _never) == []
    assert len(r.due(_day(1, 10), clock, rules, _never)) == 1
    assert r.due(_day(1, 20), clock, rules, _never) == []


@pytest.mark.parametrize("clock, kind", LEFT_ON)
def test_a_clock_set_back_repeats_nothing(clock, kind):
    r = Reminders()
    assert _kinds(r.due(_day(0, 18), clock, RULES, _never)) == [kind]
    # two hours back: under the limit, and over it again
    for at in (_day(0, 16), _day(0, 16, 30), _day(0, 17), _day(0, 18, 1)):
        assert r.due(at, clock, RULES, _never) == []
    # shown "tomorrow" by a clock that was wrong: that was today
    assert _kinds(r.due(_day(1, 9), clock, RULES, _never)) == [kind]
    assert r.due(_day(0, 19), clock, RULES, _never) == []
    assert r.due(_day(0, 23, 30), clock, RULES, _never) == []
    assert _kinds(r.due(_day(1, 7), clock, RULES, _never)) == [kind]


@pytest.mark.parametrize("clock, kind", LEFT_ON)
def test_the_morning_goes_with_the_long_switch(clock, kind):
    r = Reminders()
    assert _kinds(r.due(_day(0, 18), clock, RULES, _never)) == [kind]
    assert r.due(_day(1, 8), clock, {**RULES, "long": False}, _never) == []


def test_the_next_shift_starts_afresh():
    r = Reminders()
    for clock, kind in LEFT_ON:
        assert _kinds(r.due(_day(0, 18), clock, RULES, _never)) == [kind]
        r.due(_day(0, 18, 1), None, storage.REMINDERS_DEFAULT, _never)
        assert _kinds(r.due(_day(0, 18, 2), clock, RULES, _never)) == [kind]


def test_turning_long_on_or_lowering_the_hours_shows_it_next_time():
    r = Reminders()
    assert r.due(_after(hours=11), _clock(), {**RULES, "long": False}, _never) == []
    assert r.due(_after(hours=11), _clock(), {**RULES, "long_hours": 12}, _never) == []
    assert _kinds(r.due(_after(hours=11), _clock(), RULES, _never)) == ["long"]


def test_long_goes_by_the_time_on_the_clock_and_waits_for_the_pause_to_end():
    r = Reminders()
    lunch = (_after(hours=4), _after(hours=5))
    paused = _clock(T0, lunch, (_after(hours=9, minutes=50), None))
    assert r.due(_after(hours=10, minutes=10), paused, RULES, _never) == []
    [found] = r.due(_after(hours=10, minutes=10), _clock(T0, lunch), RULES, _never)
    assert found["kind"] == "long"
    assert found["text"] == "The shift started 10h 10m ago (07:58), breaks included."


# ── still paused ─────────────────────────────────────────────────────────────

def test_paused_comes_once_per_pause():
    r = Reminders()
    first = (_after(hours=3), None)
    assert r.due(_after(hours=3, minutes=59), _clock(T0, first), RULES, _never) == []
    [found] = r.due(_after(hours=4), _clock(T0, first), RULES, _never)
    assert found["kind"] == "paused" and "1h 00m (since 10:58)" in found["text"]
    assert r.due(_after(hours=6), _clock(T0, first), RULES, _never) == []
    done = (_after(hours=3), _after(hours=6))
    second = _clock(T0, done, (_after(hours=7), None))
    assert r.due(_after(hours=7, minutes=30), second, RULES, _never) == []
    assert _kinds(r.due(_after(hours=8), second, RULES, _never)) == ["paused"]


def test_paused_goes_with_the_long_switch():
    paused = _clock(T0, (_after(hours=3), None))
    assert Reminders().due(_after(hours=5), paused, {**RULES, "long": False}, _never) == []


# ── not started ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("hhmm,due", [
    ("09:00", False), ("09:14", False), ("09:15", True), ("11:00", True),
    ("13:00", True), ("13:01", False), ("23:00", False),
])
def test_start_window(hhmm, due):
    now = datetime.combine(T0.date(), datetime.strptime(hhmm, "%H:%M").time())
    found = Reminders().due(now, None, RULES, _no_shift if due else _never)
    assert _kinds(found) == (["start"] if due else [])


def test_start_comes_once_a_day():
    r = Reminders()
    now = datetime(2026, 9, 23, 9, 20)
    assert _kinds(r.due(now, None, RULES, _no_shift)) == ["start"]
    assert r.due(now + timedelta(hours=1), None, RULES, _never) == []
    assert _kinds(r.due(now + timedelta(days=1), None, RULES, _no_shift)) == ["start"]
    # Saturday isn't a chosen day
    assert r.due(now + timedelta(days=3), None, RULES, _never) == []


def test_start_stays_quiet_with_a_shift_a_running_timer_or_when_off():
    now = datetime(2026, 9, 23, 9, 20)
    asked = []
    assert Reminders().due(now, None, RULES, lambda d: asked.append(d) or True) == []
    assert asked == [date(2026, 9, 23)]
    assert Reminders().due(now, _clock(), RULES, _never) == []
    assert Reminders().due(now, None, storage.REMINDERS_DEFAULT, _never) == []


def test_start_window_past_midnight_belongs_to_the_day_it_began():
    rules = {**RULES, "start_time": "22:00", "start_days": [4]}   # Fridays
    now = datetime(2026, 9, 26, 0, 30)
    asked = []
    [found] = Reminders().due(now, None, rules, lambda d: asked.append(d))
    assert "Friday" in found["text"]
    assert asked == [date(2026, 9, 25), date(2026, 9, 26)]
    r = Reminders()
    assert _kinds(r.due(datetime(2026, 9, 25, 23, 0), None, rules, _no_shift)) == ["start"]
    assert r.due(now, None, rules, _never) == []
    # Saturday 22:30: not a chosen day
    assert Reminders().due(datetime(2026, 9, 26, 22, 30), None, rules, _never) == []


def test_start_stays_quiet_on_a_day_off():
    now = datetime(2026, 9, 23, 9, 20)
    off = {date(2026, 9, 23)}
    assert Reminders().due(now, None, RULES, _never, off.__contains__) == []
    r = Reminders()
    assert r.due(now, None, RULES, _never, off.__contains__) == []
    off.clear()   # deleted again: it still comes
    assert _kinds(r.due(now, None, RULES, _no_shift, off.__contains__)) == ["start"]


def test_start_goes_by_the_day_it_began_for_time_off_too():
    rules = {**RULES, "start_time": "22:00"}
    now = datetime(2026, 9, 24, 0, 30)   # Wednesday's window
    assert _kinds(Reminders().due(now, None, rules, _no_shift,
                                  {date(2026, 9, 24)}.__contains__)) == ["start"]
    assert Reminders().due(now, None, rules, _never, {date(2026, 9, 23)}.__contains__) == []


def test_start_stays_quiet_on_a_public_holiday():
    # Christmas Eve 2026 is a Thursday; nothing is even read
    assert Reminders().due(datetime(2026, 12, 24, 9, 20), None, RULES, _never, _never) == []


def test_an_error_reading_entries_leaves_the_reminder_for_the_next_time():
    r = Reminders()
    now = datetime(2026, 9, 23, 9, 20)

    def locked(day):
        raise OSError("locked")
    with pytest.raises(OSError):
        r.due(now, None, RULES, locked)
    assert _kinds(r.due(now, None, RULES, _no_shift)) == ["start"]


# ── the setting ──────────────────────────────────────────────────────────────

SET = {"long": False, "long_hours": 8, "start": True, "start_time": "07:30",
       "start_days": [0, 5]}
DRAFT = {"default_start_time": "9:30", "pay_rate": "20", "default_job_shift": "Sales",
         "export_include_pay": True, "appearance": "Dark"}


@pytest.fixture()
def ctrl(tmp_storage, tmp_timer):
    return ShiftController(timer=WorkTimer(), clock=lambda: T0)


def test_reminders_round_trip(tmp_storage):
    assert storage.get_reminders() == {"long": True, "long_hours": 10, "start": False,
                                       "start_time": "09:00", "start_days": [0, 1, 2, 3, 4]}
    storage.save_settings({"reminders": SET})
    assert storage.get_reminders() == SET
    storage.save_settings({"reminders": {**SET, "start": False, "start_days": []}})
    assert storage.get_reminders()["start_days"] == []


def test_the_default_cannot_be_changed_by_a_caller(tmp_storage):
    storage.get_reminders()["start_days"].append(6)
    assert storage.get_reminders()["start_days"] == [0, 1, 2, 3, 4]


@pytest.mark.parametrize("bad", [
    None, [], {}, {"long": True}, {**SET, "extra": 1},
    {**SET, "long": 1}, {**SET, "start": "yes"},
    {**SET, "long_hours": 0}, {**SET, "long_hours": 24}, {**SET, "long_hours": 8.0},
    {**SET, "long_hours": True}, {**SET, "start_time": "7:30"}, {**SET, "start_time": "25:00"},
    {**SET, "start_time": 730}, {**SET, "start_days": []}, {**SET, "start_days": [5, 0]},
    {**SET, "start_days": [0, 0]}, {**SET, "start_days": [7]}, {**SET, "start_days": [True]},
    {**SET, "start_days": "01"},
])
def test_bad_reminders_write_nothing_and_read_as_the_default(ctrl, bad):
    storage.save_settings({"reminders": SET})
    with pytest.raises(ValueError):
        storage.save_settings({"default_job_shift": "Support", "reminders": bad})
    r = ctrl.save_settings({**DRAFT, "reminders": bad})
    assert r["status"] == "invalid" and r["field"] == "reminders"
    assert storage.get_reminders() == SET
    storage._save_raw({**storage._load_raw(), "reminders": bad})
    readable = isinstance(bad, dict) and "extra" in bad
    assert storage.get_reminders() == (SET if readable else storage.REMINDERS_DEFAULT)


def test_reminders_in_settings(ctrl):
    assert ctrl.get_settings()["settings"]["reminders"] == storage.REMINDERS_DEFAULT
    assert ctrl.save_settings({**DRAFT, "reminders": SET})["settings"]["reminders"] == SET
    # left out: unchanged
    assert ctrl.save_settings(DRAFT)["settings"]["reminders"] == SET


def test_tray_prefs(ctrl):
    prefs = ctrl.get_settings()["settings"]["ui_prefs"]
    assert prefs["tray_icon"] is True and prefs["close_to_tray"] is False
    prefs = ctrl.save_ui_prefs({"tray_icon": False, "close_to_tray": True})["settings"]["ui_prefs"]
    assert prefs["tray_icon"] is False and prefs["close_to_tray"] is True
    assert ctrl.save_ui_prefs({"tray_icon": 1})["status"] == "invalid"


# ── start with Windows (webapp/autostart.py itself is tested on its own) ─────

class FakeAutostart:
    def __init__(self, available=True, error=None):
        self._available, self._error, self.on = available, error, False

    def available(self):
        return self._available

    def is_on(self):
        if self._error:
            raise self._error
        return self.on

    def set_on(self, on):
        if self._error:
            raise self._error
        self.on = on


def _fake(monkeypatch, *a, **kw):
    fake = FakeAutostart(*a, **kw)
    monkeypatch.setattr(controller, "_autostart_module", lambda: fake)
    return fake


def test_autostart_on_and_off(ctrl, monkeypatch):
    fake = _fake(monkeypatch)
    assert ctrl.get_settings()["settings"]["autostart"] == {"available": True, "on": False}
    r = ctrl.set_autostart(True)
    assert r["status"] == "saved" and r["settings"]["autostart"] == {"available": True, "on": True}
    assert ctrl.set_autostart(False)["settings"]["autostart"]["on"] is False
    assert ctrl.set_autostart("yes")["status"] == "invalid" and fake.on is False
    assert "autostart" not in storage._load_raw()


def test_autostart_where_it_cannot_be_used(ctrl, monkeypatch):
    fake = _fake(monkeypatch, available=False)
    assert ctrl.get_settings()["settings"]["autostart"] == {"available": False, "on": False}
    assert ctrl.set_autostart(True)["error"]["code"] == "save_failed" and not fake.on


def test_autostart_errors(ctrl, monkeypatch):
    _fake(monkeypatch, error=OSError("denied"))
    assert ctrl.get_settings()["settings"]["autostart"] == {"available": False, "on": False}
    r = ctrl.set_autostart(True)
    assert r["error"]["code"] == "save_failed" and "denied" in r["message"]

    def missing():
        raise ImportError("no module")
    monkeypatch.setattr(controller, "_autostart_module", missing)
    assert ctrl.get_settings()["settings"]["autostart"] == {"available": False, "on": False}
    assert ctrl.set_autostart(True)["error"]["code"] == "save_failed"
