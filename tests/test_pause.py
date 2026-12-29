"""Pausing the timer (2.4): the pauses in timer.py and session.json, every
way a shift can end while paused or after, and the break it's saved with."""
import json
import math
from datetime import date, datetime, timedelta

import pytest

import storage
import timer as tm
from timer import WorkTimer, clean_pauses, paused_seconds
from webapp.controller import ShiftController

T0 = datetime(2026, 9, 23, 9, 0, 0)


class Clock:
    def __init__(self, now: datetime):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture()
def env(tmp_storage, tmp_timer):
    clock = Clock(T0)
    return ShiftController(timer=WorkTimer(), clock=clock), clock


@pytest.fixture()
def helsinki(monkeypatch):
    """Local time = Europe/Helsinki, wherever the tests run; on 2026-10-25
    04:00 the clocks go back to 03:00."""
    from zoneinfo import ZoneInfo
    zone = ZoneInfo("Europe/Helsinki")
    monkeypatch.setattr(tm, "_epoch", lambda dt: dt.replace(tzinfo=zone).timestamp())
    monkeypatch.setattr(tm, "_from_epoch",
                        lambda s: datetime.fromtimestamp(s, zone).replace(tzinfo=None))


def _at(hour, minute=0, second=0, days=0):
    return T0.replace(hour=hour, minute=minute, second=second) + timedelta(days=days)


def _ep(*a, **kw):
    return tm._epoch(_at(*a, **kw))


def _ms(*a, **kw):
    return round(_ep(*a, **kw) * 1000)


def _started(ctrl, clock, *pauses, start=T0):
    """A shift running since *start*; each pause is (from, to), to None for
    one still going on."""
    clock.now = start
    assert ctrl.timer_start("now", job_shift="Sales")["status"] == "ok"
    for begin, end in pauses:
        clock.now = begin
        assert ctrl.timer_pause()["status"] == "ok"
        if end is not None:
            clock.now = end
            assert ctrl.timer_resume()["status"] == "ok"


def _reply(r, choice, earlier=()):
    c = r["confirm"]
    return [*earlier, {"kind": c["kind"], "choice": choice, "token": c["token"]}]


def _brk(e):
    # a stored entry (rounded.before) only has break_auto when it's true
    return e["break_minutes"], e.get("break_auto", False)


def _times(e):
    return e["time_in"], e["time_out"]


def _auto(minutes=30, after=360):
    storage.save_settings({"break_rule": {"enabled": True, "min_shift_minutes": after,
                                          "deduct_minutes": minutes}})


def _rounding(mode="nearest", step=30):
    storage.save_settings({"rounding": {"enabled": True, "mode": mode, "step": step}})


def _session():
    with open(tm._SESSION_FILE, encoding="utf-8") as f:
        return json.load(f)


def _no_writes(monkeypatch):
    def fail(self):
        raise OSError("locked")
    monkeypatch.setattr(WorkTimer, "_save_session", fail)


# ── timer.py ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,expected", [
    (None, []), ("x", []), ({"0": [1, 2]}, []), ([], []),
    ([[100, 200], [300, None]], [[100, 200], [300, None]]),
    ([[100, 200], [200, 250]], [[100, 200], [200, 250]]),
    # the bad pair goes, the rest stay
    ([[100, 200], "x", [1], [1, 2, 3], [300, 400]], [[100, 200], [300, 400]]),
    ([[200, 100], [300, 400]], [[300, 400]]),
    ([[100, 300], [200, 400]], [[100, 300]]),
    ([[100, "200"], [True, 5], [None, 5], [300, 400]], [[300, 400]]),
    ([[math.nan, 5], [1, math.inf], [-5, 5], [300, 400]], [[300, 400]]),
    ([[10 ** 400, None], [300, 10 ** 400]], []),
    # only the last may be open
    ([[100, None], [300, 400]], [[300, 400]]),
    ([[100, 200], [150, None]], [[100, 200]]),
])
def test_clean_pauses(raw, expected):
    assert clean_pauses(raw) == expected


def test_clean_pauses_drops_an_open_pause_from_before_the_shift():
    assert clean_pauses([[100, None]], 200) == []
    assert clean_pauses([[100, 150], [250, None]], 200) == [[100, 150], [250, None]]


@pytest.mark.parametrize("start,end,seconds", [
    (0, 1000, 150 + 100), (120, 1000, 130 + 100), (0, 950, 150 + 50), (0, 90, 0), (300, 800, 0),
])
def test_paused_seconds_are_clipped(start, end, seconds):
    assert paused_seconds([[100, 250], [900, 1000]], start, end) == seconds
    assert paused_seconds([[100, 250], [900, None]], start, end) == seconds


def test_pause_and_resume_go_through_session_json(tmp_timer):
    t = WorkTimer()
    t.start("Sales", T0)
    assert "pauses" not in _session() and not t.is_paused and t.paused_since is None
    t.pause(_at(11, 30))
    assert t.is_paused and t.paused_since == _at(11, 30)
    assert _session()["pauses"] == [[_ep(11, 30), None]]
    t.pause(_at(11, 45))   # twice changes nothing
    assert t.pauses == [[_ep(11, 30), None]]
    t.resume(_at(12))
    t.resume(_at(12, 30))
    assert t.pauses == [[_ep(11, 30), _ep(12)]] == _session()["pauses"]
    again = WorkTimer()
    again.start("Sales", T0, pauses=_session()["pauses"])
    assert again.pauses == t.pauses
    t.stop()
    assert t.pauses == [] and not t.is_paused


def test_pauses_is_a_copy(tmp_timer):
    t = WorkTimer()
    t.start("Sales", T0)
    t.pause(_at(10))
    t.pauses[0][1] = 5
    assert t.is_paused


def test_pause_does_nothing_while_idle(tmp_timer):
    t = WorkTimer()
    t.pause(T0)
    t.resume(T0)
    assert t.pauses == [] and tm.load_saved_session() is None


def test_a_failed_write_undoes_the_pause_and_the_resume(tmp_timer, monkeypatch):
    t = WorkTimer()
    t.start("Sales", T0)
    with monkeypatch.context() as m:
        _no_writes(m)
        with pytest.raises(OSError):
            t.pause(_at(10))
    assert not t.is_paused and t.pauses == []
    t.pause(_at(10))
    with monkeypatch.context() as m:
        _no_writes(m)
        with pytest.raises(OSError):
            t.resume(_at(11))
    assert t.paused_since == _at(10)


def test_a_clock_set_back_never_breaks_the_list(tmp_timer):
    t = WorkTimer()
    t.start("Sales", T0)
    t.pause(_at(11))
    t.resume(_at(10, 30))   # before the pause began: as if there was none
    assert t.pauses == []
    t.pause(_at(11))
    t.resume(_at(12))
    t.pause(_at(11, 30))    # inside the earlier pause
    assert t.pauses == [[_ep(11), _ep(11, 30)], [_ep(11, 30), None]]
    assert clean_pauses(t.pauses, _ep(9)) == t.pauses
    t.resume(_at(11, 40))
    t.pause(_at(8))         # before the shift
    assert t.pauses == [[_ep(9), None]]


def test_elapsed_leaves_pauses_out(tmp_timer):
    now = datetime.now()
    t = WorkTimer()
    t.start("Sales", now - timedelta(hours=3))
    t.pause(now - timedelta(hours=2))
    t.resume(now - timedelta(hours=1))
    assert t.elapsed_seconds() == pytest.approx(7200, abs=5) and t.elapsed_str() == "02:00"
    t.pause(now - timedelta(minutes=30))
    assert t.elapsed_seconds() == pytest.approx(5400, abs=5)   # stands still


# ── the clock ────────────────────────────────────────────────────────────────

def test_timer_state_carries_the_pauses(env):
    ctrl, clock = env
    assert ctrl.timer_state()["pauses"] == []
    _started(ctrl, clock, (_at(10), _at(10, 15)), (_at(11, 30), None))
    assert ctrl.timer_state()["pauses"] == [[_ms(10), _ms(10, 15)], [_ms(11, 30), None]]
    assert ctrl.clock() == {"start": T0, "job_shift": "Sales",
                            "pauses": [[_ep(10), _ep(10, 15)], [_ep(11, 30), None]]}
    clock.now = _at(12)
    ctrl.timer_stop()
    assert ctrl.timer_state()["pauses"] == [] and ctrl.clock() is None


def test_clock_does_not_wait_for_the_lock(env):
    import threading
    ctrl, clock = env
    _started(ctrl, clock)
    got = []
    with ctrl._lock:
        worker = threading.Thread(target=lambda: got.append(ctrl.clock()), daemon=True)
        worker.start()
        worker.join(5)
    assert got and got[0]["start"] == T0


def test_pause_twice_and_resume_twice_are_ok(env):
    ctrl, clock = env
    _started(ctrl, clock, (_at(10), None))
    clock.now = _at(10, 30)
    assert ctrl.timer_pause()["timer"]["pauses"] == [[_ms(10), None]]
    ctrl.timer_resume()
    clock.now = _at(11)
    r = ctrl.timer_resume()
    assert r["status"] == "ok" and r["timer"]["pauses"] == [[_ms(10), _ms(10, 30)]]


def test_pause_while_idle_is_not_running(env):
    ctrl, _ = env
    for r in (ctrl.timer_pause(), ctrl.timer_resume()):
        assert r["error"]["code"] == "not_running" and r["timer"]["running"] is False


def test_a_pause_that_cannot_be_written_is_reported(env, monkeypatch):
    ctrl, clock = env
    _started(ctrl, clock)
    _no_writes(monkeypatch)
    r = ctrl.timer_pause()
    assert r["error"]["code"] == "save_failed" and "paused" in r["message"]
    assert r["timer"]["running"] and r["timer"]["pauses"] == []


# ── stopping ─────────────────────────────────────────────────────────────────

def test_a_pause_becomes_the_break(env):
    ctrl, clock = env
    _started(ctrl, clock, (_at(10), _at(10, 12, 20)), (_at(11, 30), _at(12, 0, 15)))
    clock.now = _at(17)
    r = ctrl.timer_stop()
    assert _times(r["entry"]) == ("09:00", "17:00")
    assert _brk(r["entry"]) == (43, False)   # 12:20 + 30:15 = 42:35
    assert r["entry"]["minutes"] == 480 - 43
    assert "ended_at_pause" not in r and "rounded" not in r


@pytest.mark.parametrize("source", ["button", "shortcut", "tray"])
def test_stopping_while_paused_ends_at_the_pause(env, source):
    ctrl, clock = env
    _started(ctrl, clock, (_at(10), _at(10, 15)), (_at(16, 2), None))
    clock.now = _at(21)
    r = ctrl.timer_stop(source)
    if source == "shortcut":
        assert "It ends at 16:02, when it was paused." in r["confirm"]["message"]
        assert r["confirm"]["details"]["elapsed_minutes"] == 7 * 60 + 2
        r = ctrl.timer_stop(source, _reply(r, "stop"))
    assert r["status"] == "saved" and r["ended_at_pause"] is True
    assert _times(r["entry"]) == ("09:00", "16:02") and _brk(r["entry"]) == (15, False)


def test_a_pause_begun_after_stop_was_pressed_does_not_move_the_end(env):
    ctrl, clock = env
    _started(ctrl, clock)
    clock.now = _at(16)
    ask = ctrl.timer_stop("shortcut")
    clock.now = _at(16, 5)
    ctrl.timer_pause()
    r = ctrl.timer_stop("shortcut", _reply(ask, "stop"))
    assert _times(r["entry"]) == ("09:00", "16:00") and _brk(r["entry"]) == (0, False)
    assert "ended_at_pause" not in r


def test_a_resume_after_stop_was_pressed_counts_the_pause_up_to_the_press(env):
    ctrl, clock = env
    _started(ctrl, clock, (_at(15), None))
    clock.now = _at(15, 40)
    ask = ctrl.timer_stop("shortcut")
    clock.now = _at(15, 45)
    ctrl.timer_resume()
    r = ctrl.timer_stop("shortcut", _reply(ask, "stop"))
    assert _times(r["entry"]) == ("09:00", "15:40") and _brk(r["entry"]) == (40, False)


def test_paused_within_a_minute_is_discarded(env):
    ctrl, clock = env
    _started(ctrl, clock, (_at(9, 0, 40), None))
    clock.now = _at(12)
    r = ctrl.timer_stop()
    assert r["status"] == "discarded" and "ended_at_pause" not in r
    assert storage.load_all_entries() == [] and tm.load_saved_session() is None


def test_a_break_is_always_shorter_than_the_shift(env):
    ctrl, clock = env
    _started(ctrl, clock, (_at(9, 0, 5), _at(9, 29, 55)))
    clock.now = _at(9, 30)
    assert _brk(ctrl.timer_stop()["entry"]) == (29, False)


@pytest.mark.parametrize("source,asks", [("button", True), ("tray", True), ("close", False)])
def test_long_shift_goes_by_the_time_on_the_clock(env, source, asks):
    ctrl, clock = env
    _started(ctrl, clock, (_at(11), _at(13)))
    clock.now = _at(23, 30)
    r = ctrl.timer_stop(source)
    assert (r["status"] == "needs_confirm") is asks
    if asks:
        assert r["confirm"]["kind"] == "long_shift"
        r = ctrl.timer_stop(source, _reply(r, "stop"))
    assert _brk(r["entry"]) == (120, False)


def test_a_night_paused_is_not_a_long_shift(env):
    ctrl, clock = env
    _started(ctrl, clock, (_at(17), None))
    clock.now = _at(9, days=2)
    r = ctrl.timer_stop()
    assert r["status"] == "saved" and _times(r["entry"]) == ("09:00", "17:00")


def test_over_24h_keeps_the_pauses_before_the_cap(env):
    ctrl, clock = env
    _started(ctrl, clock, (_at(11), _at(11, 30)), (_at(16, 50), _at(18)))
    clock.now = _at(10, days=1)
    ask = ctrl.timer_stop()
    assert ask["confirm"]["kind"] == "over_24h"
    r = ctrl.timer_stop("button", _reply(ask, "save"))
    assert _times(r["entry"]) == ("09:00", "17:00") and _brk(r["entry"]) == (40, False)
    assert "ended_at_pause" not in r


def test_a_failed_save_keeps_the_pauses(env, monkeypatch):
    ctrl, clock = env
    _started(ctrl, clock, (_at(10), _at(10, 30)), (_at(16), None))
    before = ctrl.timer_state()["pauses"]
    clock.now = _at(18)

    def locked(entry):
        raise OSError("locked")
    with monkeypatch.context() as m:
        m.setattr(storage, "save_entry", locked)
        r = ctrl.timer_stop()
    assert r["error"]["code"] == "save_failed" and "ended_at_pause" not in r
    assert r["timer"]["pauses"] == before and len(_session()["pauses"]) == 2
    r = ctrl.timer_stop()
    assert _times(r["entry"]) == ("09:00", "16:00") and _brk(r["entry"]) == (30, False)


def test_a_broken_pause_never_loses_the_shift(env, monkeypatch):
    ctrl, clock = env
    _started(ctrl, clock, (_at(10), _at(11)))

    def broken(*a):
        raise RuntimeError("boom")
    monkeypatch.setattr(tm, "paused_seconds", broken)
    clock.now = _at(17)
    r = ctrl.timer_stop()
    assert r["status"] == "saved" and _brk(r["entry"]) == (0, False)


def test_a_pause_across_the_repeated_hour(env, helsinki):
    ctrl, clock = env
    night = datetime(2026, 10, 25)
    _started(ctrl, clock, (night.replace(hour=3, minute=30),
                           night.replace(hour=3, minute=30, fold=1)),
             start=night.replace(hour=1))
    clock.now = night.replace(hour=6)
    r = ctrl.timer_stop()
    assert _times(r["entry"]) == ("01:00", "06:00") and _brk(r["entry"]) == (60, False)


# ── the automatic break and rounding ─────────────────────────────────────────

@pytest.mark.parametrize("paused,expected", [
    (0, (30, True)), (20, (30, True)), (30, (30, True)), (45, (45, False)),
])
def test_the_longer_of_the_pause_and_the_automatic_break(env, paused, expected):
    ctrl, clock = env
    _auto(30)
    _started(ctrl, clock, *([(_at(11), _at(11, paused))] if paused else []))
    clock.now = _at(17)
    assert _brk(ctrl.timer_stop()["entry"]) == expected


def test_a_pause_counts_when_the_rule_cannot_be_read(env, monkeypatch):
    ctrl, clock = env
    _started(ctrl, clock, (_at(11), _at(11, 20)))

    def broken():
        raise RuntimeError("boom")
    monkeypatch.setattr(storage, "get_break_rule", broken)
    clock.now = _at(17)
    assert _brk(ctrl.timer_stop()["entry"]) == (20, False)


def test_rounding_rounds_the_pause_and_keep_exact_brings_it_back(env):
    ctrl, clock = env
    _rounding()
    _started(ctrl, clock, (_at(11), _at(11, 33)), start=_at(9, 4))
    clock.now = _at(17, 11)
    r = ctrl.timer_stop()
    assert _times(r["entry"]) == ("09:00", "17:00") and _brk(r["entry"]) == (30, False)
    exact = r["rounded"]["before"]
    assert _times(exact) == ("09:04", "17:11") and _brk(exact) == (33, False)
    back = ctrl.revert_entry(exact, r["rounded"]["token"])
    assert back["status"] == "saved"
    assert _times(back["entry"]) == ("09:04", "17:11") and _brk(back["entry"]) == (33, False)


def test_rounding_only_the_pause_can_be_undone_too(env):
    ctrl, clock = env
    _rounding()
    _started(ctrl, clock, (_at(11), _at(11, 38)))
    clock.now = _at(17)
    r = ctrl.timer_stop()
    assert _times(r["entry"]) == ("09:00", "17:00") and _brk(r["entry"]) == (45, False)
    assert _times(r["rounded"]["before"]) == ("09:00", "17:00")
    assert _brk(r["rounded"]["before"]) == (38, False)
    back = ctrl.revert_entry(r["rounded"]["before"], r["rounded"]["token"])
    assert _brk(back["entry"]) == (38, False)


def test_a_whole_shift_with_a_whole_pause_is_not_rounded(env):
    ctrl, clock = env
    _rounding()
    _started(ctrl, clock, (_at(11), _at(11, 30)))
    clock.now = _at(17)
    r = ctrl.timer_stop()
    assert "rounded" not in r and _brk(r["entry"]) == (30, False)


def test_rounding_a_pause_away_leaves_the_automatic_break(env):
    ctrl, clock = env
    _auto(30)
    _rounding()
    _started(ctrl, clock, (_at(11), _at(11, 35)), start=_at(9, 4))
    clock.now = _at(17, 11)
    r = ctrl.timer_stop()
    assert _brk(r["entry"]) == (30, True)             # 35 → 30, no longer than the rule's
    assert _brk(r["rounded"]["before"]) == (35, False)


def test_a_pause_that_would_round_to_the_whole_shift_stays_exact(env):
    ctrl, clock = env
    _rounding()
    _started(ctrl, clock, (_at(9, 2), _at(9, 27)))
    clock.now = _at(9, 30)
    r = ctrl.timer_stop()
    assert _times(r["entry"]) == ("09:00", "09:30") and _brk(r["entry"]) == (25, False)


# ── stop at, moving the start, closing ───────────────────────────────────────

@pytest.mark.parametrize("end,brk", [("17:00", 60), ("12:00", 30), ("11:00", 0)])
def test_stop_at_takes_the_time_as_given(env, end, brk):
    ctrl, clock = env
    _started(ctrl, clock, (_at(11, 30), _at(12)), (_at(16, 30), None))
    clock.now = _at(19)
    r = ctrl.timer_stop_at(end)
    assert _times(r["entry"]) == ("09:00", end) and _brk(r["entry"]) == (brk, False)
    assert "ended_at_pause" not in r


def test_moving_the_start_and_back_keeps_the_pauses(env):
    ctrl, clock = env
    _started(ctrl, clock, (_at(10), _at(10, 30)))
    clock.now = _at(12)
    later = ctrl.timer_adjust("2026-09-23T09:00:00", "11:00")
    assert later["timer"]["pauses"] == [[_ms(10), _ms(10, 30)]]
    ctrl.timer_adjust("2026-09-23T11:00:00", "09:00")
    clock.now = _at(17)
    assert _brk(ctrl.timer_stop()["entry"]) == (30, False)


def test_a_start_moved_past_a_finished_pause_leaves_it_out(env):
    ctrl, clock = env
    _started(ctrl, clock, (_at(10), _at(10, 30)))
    clock.now = _at(12)
    ctrl.timer_adjust("2026-09-23T09:00:00", "10:20")
    clock.now = _at(17)
    assert _brk(ctrl.timer_stop()["entry"]) == (10, False)


@pytest.mark.parametrize("time,ok", [("11:00", True), ("11:30", False), ("11:45", False)])
def test_the_start_stays_before_the_pause_going_on(env, time, ok):
    ctrl, clock = env
    _started(ctrl, clock, (_at(11, 30), None))
    clock.now = _at(12)
    r = ctrl.timer_adjust("2026-09-23T09:00:00", time)
    if ok:
        assert r["status"] == "ok"
    else:
        assert r["status"] == "invalid" and r["field"] == "time" and "11:30" in r["message"]
        assert r["timer"]["start_iso"] == "2026-09-23T09:00:00"
    # the job alone can always be changed
    assert ctrl.timer_adjust(r["timer"]["start_iso"], None, "Support")["status"] == "ok"


def test_stop_questions_while_paused_do_not_offer_to_keep_it_running(env):
    ctrl, clock = env
    _started(ctrl, clock, (_at(9, 30, days=1), None))
    clock.now = _at(10, days=1)
    c = ctrl.timer_stop("button")["confirm"]
    assert c["kind"] == "over_24h" and "running" not in c["message"]
    assert [o["label"] for o in c["options"] if o["id"] == "keep"] == ["Keep paused"]
    r = ctrl.timer_stop("button", _reply({"confirm": c}, "keep"))
    assert r["status"] == "cancelled" and r["timer"]["pauses"][-1][1] is None


def test_the_long_shift_question_while_paused(env):
    ctrl, clock = env
    _started(ctrl, clock, (_at(23, 30), None))
    clock.now = _at(6, days=1)
    c = ctrl.timer_stop("button")["confirm"]
    assert c["kind"] == "long_shift" and "running" not in c["message"]
    assert c["message"].endswith("No keeps it paused.")


def test_closing_while_paused(env):
    ctrl, clock = env
    _started(ctrl, clock, (_at(16), None))
    clock.now = _at(18)
    ask = ctrl.close_app()
    assert "paused since 16:00" in ask["confirm"]["message"]
    assert "keep it paused" in ask["confirm"]["message"]
    assert ask["confirm"]["details"]["elapsed_minutes"] == 7 * 60
    r = ctrl.close_app(_reply(ask, "stop_close"))
    assert r["quit"] and r["ended_at_pause"] is True
    assert _times(r["entry"]) == ("09:00", "16:00")


# ── recovery ─────────────────────────────────────────────────────────────────

def _relaunched(clock):
    return ShiftController(timer=WorkTimer(), clock=clock)


def test_recovery_resumes_with_the_pauses(env):
    ctrl, clock = env
    _started(ctrl, clock, (_at(10), _at(10, 30)), (_at(12), None))
    clock.now = _at(12, 40)
    ctrl2 = _relaunched(clock)
    rec = ctrl2.recovery()
    assert rec["pauses"] == [[_ms(10), _ms(10, 30)], [_ms(12), None]]
    assert rec["suggested_end"] == "12:00" and rec["elapsed_minutes"] == 180
    r = ctrl2.recovery_resolve("resume")
    assert r["timer"]["pauses"] == rec["pauses"]
    ctrl2.timer_resume()
    clock.now = _at(17)
    assert _brk(ctrl2.timer_stop()["entry"]) == (70, False)


def test_recovery_saves_the_pauses_as_the_break(env):
    ctrl, clock = env
    _started(ctrl, clock, (_at(11), _at(11, 45)))
    clock.now = _at(16)
    r = _relaunched(clock).recovery_resolve("save", "15:00")
    assert _times(r["entry"]) == ("09:00", "15:00") and _brk(r["entry"]) == (45, False)


@pytest.mark.parametrize("pause,now,suggested,over", [
    (_at(12), _at(9, days=3), "12:00", False),
    (_at(19), _at(9, days=3), "19:00", False),       # a known end, past 8 h or not
    (_at(10, days=1), _at(9, days=3), "17:00", True),
])
def test_recovery_suggests_when_the_pause_began(env, pause, now, suggested, over):
    ctrl, clock = env
    _started(ctrl, clock, (pause, None))
    clock.now = now
    rec = _relaunched(clock).recovery()
    assert (rec["suggested_end"], rec["over_limit"]) == (suggested, over)


def test_damaged_pauses_never_cost_the_shift(env):
    ctrl, clock = env
    _started(ctrl, clock)
    good = [_ep(11), _ep(11, 20)]
    for raw, kept in (("x", 0), ([[1, None]], 0), ([good, ["a", 2], [_ep(10), None]], 1)):
        with open(tm._SESSION_FILE, "w", encoding="utf-8") as f:
            json.dump({"job_shift": "Sales", "start": T0.isoformat(), "pauses": raw}, f)
        clock.now = _at(13)
        rec = _relaunched(clock).recovery()
        assert rec["job_shift"] == "Sales" and rec["suggested_end"] == "13:00"
        assert rec["pauses"] == [[_ms(11), _ms(11, 20)]][:kept]


# ── has_shift_on ─────────────────────────────────────────────────────────────

def test_has_shift_on(env):
    ctrl, clock = env
    today, tomorrow = date(2026, 9, 23), date(2026, 9, 24)
    assert ctrl.has_shift_on(today) is False
    _started(ctrl, clock)
    assert _relaunched(clock).has_shift_on(tomorrow) is True   # one waits to be recovered
    assert _relaunched(clock).session_pending() is True and ctrl.session_pending() is False
    clock.now = _at(12)
    ctrl.timer_stop()
    assert ctrl.has_shift_on(today) is True and ctrl.has_shift_on(tomorrow) is False


def test_start_cannot_move_into_the_minute_the_pause_began(env):
    """It would leave seconds of work, and STOP throws those away."""
    ctrl, clock = env
    _started(ctrl, clock, (_at(11, 30, 20), None))
    clock.now = _at(12)
    r = ctrl.timer_adjust("2026-09-23T09:00:00", "11:30")
    assert r["status"] == "invalid" and "paused at 11:30" in json.dumps(r)
    assert ctrl.timer_adjust("2026-09-23T09:00:00", "11:29")["status"] == "ok"


@pytest.mark.parametrize("pause, says", [
    ((_at(11), None), "3h 00m"),
    ((_at(10), _at(14)), "7h 00m"),
])
def test_far_back_question_counts_worked_time(env, pause, says):
    ctrl, clock = env
    _started(ctrl, clock, pause)
    clock.now = _at(19)
    r = ctrl.timer_adjust("2026-09-23T09:00:00", "08:00")
    assert r["status"] == "needs_confirm"
    assert f"puts {says} on the timer" in r["confirm"]["message"]


# ── the pause outlives the automatic break ───────────────────────────────────

def _auto_over_pause(env):
    # 08:00–14:05 with 20 min paused: the automatic 30 min is the longer
    ctrl, clock = env
    _auto(30)
    _started(ctrl, clock, (_at(11), _at(11, 20)), start=_at(8))
    clock.now = _at(14, 5)
    e = ctrl.timer_stop()["entry"]
    assert _brk(e) == (30, True) and e["paused_minutes"] == 20
    return ctrl, e


def _edit(ctrl, e, how, end, **kw):
    if how == "inline":
        return ctrl.update_entry_field(e["id"], "time_out", end)
    draft = {k: e[k] for k in ("id", "date", "job_shift", "time_in")}
    return ctrl.save_entry({**draft, "time_out": end, **kw})


@pytest.mark.parametrize("how", ["modal", "inline"])
def test_a_shorter_shift_keeps_its_pause(env, how):
    ctrl, e = _auto_over_pause(env)
    r = _edit(ctrl, e, how, "13:50")             # under 6 h: no automatic break
    assert r["status"] == "saved"
    assert r["entry"]["break_minutes"] == 20 and r["entry"]["minutes"] == 330
    # undo puts back all of it
    back = ctrl.revert_entry(r["before"], r["token"])["entry"]
    assert _brk(back) == (30, True) and back["paused_minutes"] == 20
    # and a shift made long enough again gets the automatic break back
    _edit(ctrl, e, how, "13:50")
    assert _edit(ctrl, e, how, "14:10")["entry"]["break_minutes"] == 30


def test_a_kept_pause_is_shorter_than_the_shift(env):
    ctrl, e = _auto_over_pause(env)
    r = _edit(ctrl, e, "inline", "08:15")
    assert r["entry"]["break_minutes"] == 14 and r["entry"]["minutes"] == 1


def test_a_reopened_shift_gets_its_pause_back(env):
    ctrl, e = _auto_over_pause(env)
    assert _edit(ctrl, e, "modal", "")["entry"]["break_minutes"] == 0
    storage.save_settings({"break_rule": {"enabled": False, "min_shift_minutes": 360,
                                          "deduct_minutes": 30}})
    assert _edit(ctrl, e, "modal", "14:05")["entry"]["break_minutes"] == 20


@pytest.mark.parametrize("typed, now", [({"break_minutes": 5}, 5), ({"break_auto": True}, 0)])
def test_a_chosen_break_forgets_the_pause(env, typed, now):
    ctrl, e = _auto_over_pause(env)
    r = _edit(ctrl, e, "modal", "13:50", **typed)
    assert r["entry"]["break_minutes"] == now and "paused_minutes" not in r["entry"]
    [stored] = storage.load_all_entries()
    assert "paused_minutes" not in stored.to_dict()


def test_only_an_automatic_break_stores_the_pause(env):
    ctrl, clock = env
    _auto(30)
    _started(ctrl, clock, (_at(11), _at(11, 45)))
    clock.now = _at(17)
    assert "paused_minutes" not in ctrl.timer_stop()["entry"]


@pytest.mark.parametrize("value", [True, "20", -1, 1440, None])
def test_a_strange_stored_pause_is_kept_and_ignored(value):
    e = storage.WorkEntry.from_dict({"id": "a", "date": "2026-09-23", "paused_minutes": value})
    assert e.paused_minutes == 0 and e.to_dict()["paused_minutes"] == value
