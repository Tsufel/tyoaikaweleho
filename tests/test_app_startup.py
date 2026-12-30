"""webapp.app startup reads data.json before the window exists: an
unreadable file must not crash it (the UI reports the problem instead)."""
import threading
from datetime import datetime

import pytest

import storage
import webapp.app as app


def _corrupt(*a, **k):
    raise storage.DataFileCorrupt("damaged")


def _locked(*a, **k):
    raise PermissionError(13, "locked")


@pytest.mark.parametrize("fail", [_corrupt, _locked])
def test_shell_opens_when_placement_unreadable(tmp_storage, monkeypatch, fail):
    monkeypatch.setattr(storage, "get_window_placement", fail)
    shell = app._Shell(controller=None, bus=None, smoke=False, dark=False)
    assert shell._placement is None
    assert "window placement unreadable" in (tmp_storage / "error.log").read_text(encoding="utf-8")


def test_shell_reads_placement(tmp_storage, monkeypatch):
    monkeypatch.setattr(storage, "get_window_placement", lambda: {"x": 1})
    assert app._Shell(controller=None, bus=None, smoke=False, dark=False)._placement == {"x": 1}


# ── window title ticker ──────────────────────────────────────────────────────

def _clock(start, pauses=()):
    return {"start": start, "pauses": [list(p) for p in pauses], "job_shift": "GPSR"}


def test_title_for_shows_worked_time_while_running():
    now = datetime(2026, 9, 23, 10, 0, 0)
    ten_past_nine = datetime(2026, 9, 23, 9, 10).timestamp()

    def title(*start, pauses=()):
        return app.title_for(_clock(datetime(*start), pauses), now)

    assert app.title_for(None, now) == app.TITLE
    assert title(2026, 9, 23, 8, 55, 30) == f"1:04 · {app.TITLE}"
    assert title(2026, 9, 22, 9, 0, 0) == f"25:00 · {app.TITLE}"
    assert title(2026, 9, 23, 10, 5, 0) == f"0:00 · {app.TITLE}"
    # a break isn't worked time
    assert title(2026, 9, 23, 9, 0, 0,
                 pauses=[(ten_past_nine, ten_past_nine + 1200)]) == f"0:40 · {app.TITLE}"
    assert title(2026, 9, 23, 9, 0, 0, pauses=[(ten_past_nine, None)]) == f"Paused · {app.TITLE}"


class _Ctrl:
    def __init__(self, start=None, pauses=()):
        self.start = start
        self.pauses = pauses
        self._lock = threading.RLock()
        self.shift_on = False

    def clock(self):
        return None if self.start is None else _clock(self.start, self.pauses)

    def has_shift_on(self, day):
        return self.shift_on

    def is_day_off(self, day):
        return False

    def session_pending(self):
        return False


class _Win:
    """The pywebview window and, as `native`, its form."""

    def __init__(self):
        self.titles = []
        self.calls = []
        self.hidden = True
        self.native = self
        self.InvokeRequired = False   # as if every caller were the GUI thread

    def set_title(self, t):
        self.titles.append(t)

    def show(self):
        self.calls.append("show")
        self.hidden = False

    def Hide(self):
        self.calls.append("hide")
        self.hidden = True

    def maximize(self):
        self.calls.append("maximize")

    def destroy(self):
        self.calls.append("destroy")


def test_tick_loop_sets_changed_titles_only_and_stops(monkeypatch):
    now = datetime(2026, 9, 23, 10, 0, 0)
    ctrl = _Ctrl(datetime(2026, 9, 23, 9, 0, 0))
    shell = app._Shell(controller=ctrl, bus=None, smoke=True, dark=False)
    shell.window = _Win()
    ticks = iter([False, False, True])
    waits = []

    def wait(timeout):
        waits.append(timeout)
        if len(waits) == 2:
            ctrl.start = None  # shift stopped
        return next(ticks)

    monkeypatch.setattr(shell._tick_stop, "wait", wait)
    shell.tick_loop(clock=lambda: now)
    assert shell.window.titles == [f"1:00 · {app.TITLE}", app.TITLE]
    assert waits == [app.TICK_S] * 3


def _run_ticks(shell, monkeypatch, n):
    ticks = iter([False] * (n - 1) + [True])
    monkeypatch.setattr(shell._tick_stop, "wait", lambda timeout: next(ticks))
    shell.tick_loop(clock=lambda: datetime(2026, 9, 23, 10, 0, 0))
    assert next(ticks, None) is None   # every tick ran


def _error_log(folder):
    log = folder / "error.log"
    return log.read_text(encoding="utf-8") if log.exists() else ""


def test_tick_loop_logs_an_error_once_and_goes_on(tmp_storage, monkeypatch):
    class Broken(_Ctrl):
        def clock(self):
            raise RuntimeError("boom")

    shell = app._Shell(controller=Broken(), bus=None, smoke=True, dark=False)
    shell.window = _Win()
    _run_ticks(shell, monkeypatch, 4)
    assert _error_log(tmp_storage).count("[app] window title") == 1


# ── tray, close to tray, reminders ───────────────────────────────────────────

class _Bus:
    def __init__(self):
        self.ready = True
        self.hung = False
        self.events = []

    def emit(self, name, payload=None):
        self.events.append((name, payload))

    def names(self):
        return [n for n, _ in self.events]

    def stalled(self, seconds):
        return self.hung

    def set_ready(self):
        self.ready = True

    def close(self):
        self.ready = False


class _Icon:
    """tray.TrayIcon without WinForms."""
    made = []
    fail = False

    def __init__(self, path, get_clock, on_click, on_balloon_closed=None):
        self.balloons, self.alive, self.updates = [], False, 0
        self.on_balloon_closed = on_balloon_closed

    def create(self):
        if _Icon.fail:
            raise RuntimeError("no tray here")
        self.alive = True
        _Icon.made.append(self)

    def update(self):
        self.updates += 1

    def balloon(self, title, text):
        self.balloons.append((title, text))

    def dispose(self):
        self.alive = False


@pytest.fixture
def make_shell(tmp_storage, monkeypatch):
    """A shell with a fake window, bus and icon; threads run inline."""
    monkeypatch.setattr(_Icon, "made", [])
    monkeypatch.setattr(_Icon, "fail", False)
    monkeypatch.setattr(app.tray, "TrayIcon", _Icon)
    monkeypatch.setattr(app._Shell, "_spawn", staticmethod(lambda f, *a: f(*a)))
    monkeypatch.setattr(app._Shell, "_system_close", lambda self: False)

    class Timer:   # quit()'s short delay
        def __init__(self, delay, func):
            self.start = func

    monkeypatch.setattr(app.threading, "Timer", Timer)

    def make(start=None, start_hidden=False, revealed=True, **prefs):
        shell = app._Shell(_Ctrl(start), _Bus(), smoke=False, dark=False,
                           start_hidden=start_hidden)
        shell._prefs.update(prefs)
        win = shell.window = _Win()
        shell._hwnd = 1
        shell._close_guard = True
        shell.placements = []
        monkeypatch.setattr(shell, "save_placement", lambda: shell.placements.append(win.hidden))
        monkeypatch.setattr(app.win32, "is_hidden", lambda hwnd: win.hidden)
        monkeypatch.setattr(app.win32, "restore_rect", lambda p: ((0, 0, 900, 700), False))
        monkeypatch.setattr(app.win32, "set_normal_rect", lambda *a: True)
        monkeypatch.setattr(app.win32, "bring_to_front", lambda hwnd: win.calls.append("front"))
        monkeypatch.setattr(app.win32, "window_state", lambda hwnd: {
            "visible": not win.hidden, "focused": not win.hidden, "maximized": False})

        def show_minimized(maximized):
            win.calls.append("minimized")
            win.hidden = False
            return True

        monkeypatch.setattr(shell, "_show_minimized", show_minimized)
        if revealed:
            shell._revealed, win.hidden = True, False
        shell._start_tray()
        return shell
    return make


T9 = datetime(2026, 9, 23, 9, 0, 0)


@pytest.mark.parametrize("start", [None, T9])
def test_close_to_tray_hides_without_asking(make_shell, start):
    shell = make_shell(start, close_to_tray=True)
    assert shell.on_closing() is False
    assert shell.window.calls == ["hide"]
    assert shell.placements == [True]
    assert shell._bus.names() == ["window:visibility"]   # no close:requested
    assert shell._bus.events[0][1]["visible"] is False
    icon = shell._tray
    assert icon.alive and len(icon.balloons) == 1
    # said once a run
    shell.open_window()
    assert shell.window.calls[-2:] == ["show", "front"]
    shell.on_closing()
    assert len(icon.balloons) == 1


@pytest.mark.parametrize("prefs", [
    {"close_to_tray": False}, {"close_to_tray": True, "tray_icon": False}])
def test_x_asks_the_page_when_not_closing_to_tray(make_shell, prefs):
    shell = make_shell(T9, **prefs)
    assert shell.on_closing() is False
    assert shell.window.calls == []
    assert shell._bus.names() == ["close:requested"]


def test_still_open_in_the_tray_is_said_once(make_shell, tmp_storage):
    shell = make_shell(None, close_to_tray=True)
    shell.on_closing()
    [(title, text)] = shell._tray.balloons
    assert title == "Still open in the tray" and "^ arrow" in text
    assert storage.get_ui_prefs()["tray_told"] is True
    # after a restart too
    shell = make_shell(None, close_to_tray=True)
    assert shell.on_closing() is False and shell.window.hidden
    assert shell._tray.balloons == []


def test_tray_note_that_cannot_be_noted_down_still_hides(make_shell, tmp_storage, monkeypatch):
    monkeypatch.setattr(storage, "set_ui_prefs", _locked)
    shell = make_shell(None, close_to_tray=True)
    assert shell.on_closing() is False and shell.window.hidden
    assert _error_log(tmp_storage).count("[app] save tray_told") == 1
    shell.open_window()
    shell.on_closing()   # not again in this run
    assert shell.window.hidden and len(shell._tray.balloons) == 1


def test_close_to_tray_is_ignored_without_an_icon(make_shell, tmp_storage):
    _Icon.fail = True
    shell = make_shell(T9, close_to_tray=True)
    shell.tick()
    shell.tick()
    assert _error_log(tmp_storage).count("[app] tray icon") == 1
    assert shell.on_closing() is False
    assert shell._bus.names() == ["close:requested"] and shell.window.calls == []


def test_shutdown_hung_page_and_quit_really_close(make_shell, monkeypatch):
    def closes(shell):
        icon = shell._tray
        return shell.on_closing() is True and not icon.alive and shell._tray is None

    shell = make_shell(T9, close_to_tray=True)
    shell._bus.hung = True
    assert closes(shell)

    shell = make_shell(T9, close_to_tray=True)
    shell._quitting = True
    assert closes(shell)


@pytest.fixture
def seconds(monkeypatch):
    """The shell's time.monotonic, in a list to move it on."""
    now = [1000.0]
    monkeypatch.setattr(app.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(app, "QUIT_WAIT_S", 0.01)
    return now


def _press_x(shell):
    shell.on_closing()


def _press_quit(shell):
    shell.request_quit()


@pytest.mark.parametrize("press", [_press_x, _press_quit])
@pytest.mark.parametrize("start", [None, T9])
def test_a_page_that_never_answers_can_be_closed(make_shell, seconds, press, start):
    shell = make_shell(start)
    icon = shell._tray
    press(shell)
    seconds[0] += 5
    press(shell)
    assert shell._bus.names().count("close:requested") == 2 and not shell._quitting
    seconds[0] += 4.9
    press(shell)
    assert not shell._quitting   # ten seconds from the first one, not the last
    seconds[0] += 0.1
    press(shell)
    assert shell._quitting and not icon.alive and shell.placements
    assert shell._bus.names().count("close:requested") == 3


@pytest.mark.parametrize("press", [_press_x, _press_quit])
def test_a_page_that_answered_is_never_forced(make_shell, seconds, press):
    shell = make_shell(T9)
    for n in range(1, 4):   # its question stays open for as long as it takes
        press(shell)
        shell.close_ack()
        assert not shell._quitting and shell._bus.names().count("close:requested") == n
        seconds[0] += 60


def test_a_page_that_loads_again_owes_no_answer(make_shell, seconds):
    shell = make_shell(T9)
    shell.on_closing()
    shell.set_close_guard(True)   # the new page: a language change, say
    seconds[0] += 60
    assert shell.on_closing() is False and not shell._quitting


def test_a_dead_page_still_hides_to_the_tray(make_shell, seconds):
    shell = make_shell(T9, close_to_tray=True)
    shell.request_quit()
    seconds[0] += 60
    assert shell.on_closing() is False and shell.window.hidden and not shell._quitting
    shell.request_quit()
    assert shell._quitting


def test_a_forced_close_keeps_the_shift_for_recovery(make_shell, seconds, tmp_timer):
    from timer import WorkTimer
    from webapp.controller import ShiftController
    shell = make_shell()
    shell._c = ShiftController(timer=WorkTimer(), clock=lambda: T9)
    assert shell._c.timer_start("now", job_shift="Sales")["ok"]
    before = (tmp_timer / "session.json").read_bytes()
    assert shell.on_closing() is False
    seconds[0] += app.CLOSE_ANSWER_S
    assert shell.on_closing() is True
    assert (tmp_timer / "session.json").read_bytes() == before


def test_shutdown_is_never_held_up_and_can_be_cancelled(make_shell, monkeypatch):
    shell = make_shell(T9, close_to_tray=True)
    shell.on_closing()   # in the tray
    icon = shell._tray
    monkeypatch.setattr(app._Shell, "_system_close", lambda self: True)
    assert shell.on_closing() is True
    assert shell._bus.names() == ["window:visibility"]   # no question
    # another program stopped the shutdown: all goes on as before
    assert icon.alive and shell._tray is icon and not shell._quitting
    shell.open_window()
    assert shell.window.calls[-2:] == ["show", "front"]
    # it went through
    assert shell.on_closing() is True
    shell.on_closed()
    assert shell._quitting and not icon.alive


def test_quit_from_the_tray(make_shell, monkeypatch):
    # never opened and idle: nothing to ask
    shell = make_shell(None, start_hidden=True, revealed=False)
    icon = shell._tray
    shell.request_quit()
    assert shell.window.calls == ["destroy"] and shell._quitting and not icon.alive
    assert "close:requested" not in shell._bus.names()

    # hidden and idle: the page may hold a half-typed edit; it saves that and
    # quits without the window
    shell = make_shell(None, close_to_tray=True)
    shell.on_closing()
    emit = shell._bus.emit

    def page(name, payload=None):
        emit(name, payload)
        if name == "close:requested":
            shell.quit()   # close_app

    shell._bus.emit = page
    shell.request_quit()
    assert shell.window.calls == ["hide", "destroy"]

    # it couldn't: the window shows why
    monkeypatch.setattr(app, "QUIT_WAIT_S", 0.01)
    shell = make_shell(None, close_to_tray=True)
    shell.on_closing()
    shell.request_quit()
    assert not shell._quitting and not shell.window.hidden

    # a shift runs: the window comes up and the page asks, not the X's hide
    shell = make_shell(T9, close_to_tray=True)
    shell.on_closing()
    shell._bus.events.clear()
    shell.request_quit()
    assert not shell._quitting and not shell.window.hidden
    assert shell._bus.names()[-1] == "close:requested"

    # no page to ask it (it never loaded, or hangs)
    shell = make_shell(T9)
    shell._bus.hung = True
    shell.request_quit()
    assert shell._quitting and shell.window.calls == ["destroy"]


def test_tray_start_stays_hidden_until_opened(make_shell):
    shell = make_shell(start_hidden=True, revealed=False)
    shell.show_unless_tray()   # the watchdog
    shell.reveal()             # frontend_ready
    assert shell.window.calls == [] and shell.ready.is_set() and shell._tray.alive
    assert shell._bus.events == [
        ("window:visibility", {"visible": False, "focused": False, "maximized": False})]
    shell._tray_click("open")
    assert shell.window.calls == ["show", "front"]
    assert shell._bus.events[-1][1]["visible"] is True


def test_tray_start_shows_the_window_when_a_shift_is_unfinished(make_shell, monkeypatch):
    monkeypatch.setattr(_Ctrl, "session_pending", lambda self: True)
    shell = make_shell(start_hidden=True, revealed=False)
    assert shell._tray.alive and shell.window.calls == []
    shell.reveal()
    assert shell.window.calls == ["show", "front"]


def test_normal_start_shows_the_window(make_shell):
    shell = make_shell(revealed=False)
    shell.reveal()
    assert shell.window.calls == ["show", "front"]


@pytest.mark.parametrize("fail, prefs", [(True, {}), (False, {"tray_icon": False})])
def test_tray_start_without_an_icon_is_minimised(make_shell, fail, prefs):
    _Icon.fail = fail
    shell = make_shell(start_hidden=True, revealed=False, **prefs)
    assert shell.window.calls == ["minimized"]
    shell.reveal()
    shell.show_unless_tray()
    assert shell.window.calls == ["minimized"]
    shell.open_window()
    assert shell.window.calls == ["minimized", "front"]


def test_turning_the_icon_off_brings_a_hidden_window_back(make_shell):
    shell = make_shell(close_to_tray=True)
    shell.on_closing()
    icon = shell._tray
    shell.prefs_changed({"tray_icon": False, "close_to_tray": True})
    assert not icon.alive and shell._tray is None and not shell.window.hidden
    shell.prefs_changed({"tray_icon": True, "close_to_tray": True})
    assert shell._tray.alive


def test_note_with_the_icon_off_shows_it_for_a_while(make_shell, monkeypatch):
    at = [100.0]
    monkeypatch.setattr(app.time, "monotonic", lambda: at[0])
    shell = make_shell(tray_icon=False)
    assert shell._tray is None
    shell.notify("a", "b")
    icon = shell._tray
    assert icon.balloons == [("a", "b")]
    shell._note_closed()   # the one this replaced
    at[0] += 20
    shell.tick()
    assert icon.alive
    shell._note_closed()
    at[0] += app.NOTE_ICON_AFTER_S + 1
    shell.tick()
    assert not icon.alive and shell._tray is None


def test_reminders_are_shown_once(make_shell, monkeypatch):
    shell = make_shell(datetime(2026, 9, 22, 23, 0, 0))   # 11 h
    _run_ticks(shell, monkeypatch, 3)
    assert [t for t, _ in shell._tray.balloons] == ["Still working?"]


def test_start_reminder_asks_about_time_off(make_shell, monkeypatch):
    rules = {**storage.REMINDERS_DEFAULT, "start": True}   # 9:00, a tick at 10:00
    monkeypatch.setattr(storage, "get_reminders", lambda: rules)
    for off, shown in ((True, 0), (False, 1)):
        shell = make_shell()
        monkeypatch.setattr(shell._c, "is_day_off", lambda day, off=off: off)
        _run_ticks(shell, monkeypatch, 1)
        assert len(shell._tray.balloons if shell._tray else []) == shown


def test_reminder_errors_skip_the_tick(make_shell, tmp_storage, monkeypatch):
    shell = make_shell(datetime(2026, 9, 22, 23, 0, 0))
    good = storage.get_reminders
    calls = []

    def locked_twice():
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError(13, "locked")
        return good()

    monkeypatch.setattr(storage, "get_reminders", locked_twice)
    _run_ticks(shell, monkeypatch, 4)
    assert _error_log(tmp_storage).count("[app] reminders") == 1
    assert len(shell._tray.balloons) == 1

    # a damaged file isn't read again every 15 s: each read writes to error.log
    calls.clear()

    def damaged():
        calls.append(1)
        raise storage.DataFileCorrupt("damaged")

    monkeypatch.setattr(storage, "get_reminders", damaged)
    _run_ticks(shell, monkeypatch, 4)
    assert len(calls) == 1


def test_smoke_has_no_tray_and_no_reminders(make_shell, monkeypatch):
    shell = make_shell(datetime(2026, 9, 22, 23, 0, 0))
    shell._drop_tray()
    _Icon.made.clear()
    shell._smoke = True
    _run_ticks(shell, monkeypatch, 2)
    shell.notify("a", "b")
    assert _Icon.made == []


def test_tray_actions_run_one_at_a_time(make_shell):
    shell = make_shell(T9)
    ran = []

    def action(name):
        ran.append(name)
        shell._tray_click("stop")   # a second click while this one runs
        return {"ok": True, "status": "ok"}

    shell.tray_action = action
    shell._tray_click("pause")
    assert ran == ["pause"]
    shell._tray_click("stop")       # free again
    assert ran == ["pause", "stop"]


def test_stop_from_the_tray_says_what_it_saved(make_shell):
    shell = make_shell(T9)
    shell.tray_action = lambda name: {"ok": True, "status": "saved", "entry": {
        "time_in": "09:00", "time_out_display": "17:12", "minutes": 492, "job_shift": "GPSR"}}
    shell._tray_click("stop")
    assert shell._tray.balloons == [("Shift saved", "09:00–17:12 · 8h 12m · GPSR")]


def test_failing_tray_action_leaves_the_menu_working(make_shell, tmp_storage):
    shell = make_shell(T9)

    def broken(name):
        raise RuntimeError("boom")

    shell.tray_action = broken
    shell._tray_click("stop")
    assert "[app] tray stop" in _error_log(tmp_storage)
    assert not shell._action_busy.locked()


def test_icon_goes_before_the_updater_ends_the_process(make_shell):
    shell = make_shell()
    icon = shell._tray
    shell.before_exit()
    assert not icon.alive


def test_second_launch_opens_a_hidden_window(make_shell, monkeypatch):
    shell = make_shell(close_to_tray=True)
    shell.on_closing()
    signals = iter([True, False])
    monkeypatch.setattr(app.win32, "wait_activate", lambda handle: next(signals))
    shell.activation_loop(1)
    assert not shell.window.hidden and shell._bus.names()[-1] == "app:activate"


# ── main.py --tray ───────────────────────────────────────────────────────────

def test_second_launch_with_tray_leaves_the_first_alone(monkeypatch):
    import main
    focused = []
    monkeypatch.setattr(main, "_install_crash_logging", lambda: None)
    monkeypatch.setattr(main, "_acquire_single_instance_lock", lambda: False)
    monkeypatch.setattr(app.win32, "focus_existing", lambda: focused.append(1) or True)
    assert main.main(["--tray"]) == 0
    assert focused == []
    assert main.main([]) == 0
    assert focused == [1]


@pytest.mark.parametrize("argv, hidden", [(["--tray"], True), ([], False)])
def test_main_passes_tray_on(monkeypatch, argv, hidden):
    import main
    import updater
    seen = {}
    monkeypatch.setattr(main, "_install_crash_logging", lambda: None)
    monkeypatch.setattr(main, "_acquire_single_instance_lock", lambda: True)
    monkeypatch.setattr(updater, "cleanup_old_exe", lambda: None)
    monkeypatch.setattr(app, "run", lambda **k: seen.update(k) or 0)
    assert main.main(argv) == 0
    assert seen == {"dev_url": None, "smoke": False, "start_hidden": hidden}



# ── MIME types for the built-in web server ───────────────────────────────────
@pytest.fixture
def mime_db(monkeypatch):
    """A fresh mimetypes database; the process-wide one is put back after."""
    import mimetypes
    # init() builds a new database and rebinds these, so restoring them is enough
    for name in ("_db", "inited", "types_map", "common_types", "suffix_map", "encodings_map"):
        monkeypatch.setattr(mimetypes, name, getattr(mimetypes, name))
    monkeypatch.setattr(mimetypes, "_db", None)
    return mimetypes


def test_web_mime_types_override_a_bad_registry(mime_db, monkeypatch):
    # Another program left .js and .css typed as text/plain in HKCR, and .webp
    # untyped: the lazy Stats / Pet / Achievements chunks then can't load.
    def bad_registry(self, strict=True):
        self.add_type("text/plain", ".js", strict)
        self.add_type("text/plain", ".css", strict)
    monkeypatch.setattr(mime_db.MimeTypes, "read_windows_registry", bad_registry, raising=False)
    mime_db.init()
    assert mime_db.guess_type("x.css")[0] == "text/plain"  # the bad registry took

    app.register_web_mime_types()
    for ext, mime in app.WEB_MIME_TYPES.items():
        assert mime_db.guess_type("assets/StatsView-abc" + ext)[0] == mime, ext


def test_bottle_serves_bundle_types(mime_db, tmp_path):
    import bottle
    app.register_web_mime_types()
    for name in ("StatsView-abc.js", "StatsView-abc.css", "medal.webp", "inter.woff2"):
        (tmp_path / name).write_bytes(b"x")
    got = {n: bottle.static_file(n, root=str(tmp_path)).headers["Content-Type"].split(";")[0]
           for n in ("StatsView-abc.js", "StatsView-abc.css", "medal.webp", "inter.woff2")}
    assert got == {"StatsView-abc.js": "text/javascript", "StatsView-abc.css": "text/css",
                   "medal.webp": "image/webp", "inter.woff2": "font/woff2"}


# ── the UI is never served stale after an update ─────────────────────────────
# 2.1.6 "Stats, Pet and Achievements won't open, restarting doesn't help":
# pywebview's no-cache headers were dropped, so WebView2 kept the old UI cached
# for hours on the fixed 127.0.0.1:42001 origin, and that UI asked for lazy
# chunks the update had deleted.

def _get(url, headers=None):
    import time
    import urllib.error
    import urllib.request
    for _ in range(50):  # the server thread may not be listening yet
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}))
        except urllib.error.HTTPError as e:
            return e
        except OSError:
            time.sleep(0.1)
    raise AssertionError(f"no answer from {url}")


def test_real_web_server_serves_ui_revalidated(monkeypatch, tmp_path):
    import bottle
    from wsgiref.simple_server import WSGIServer
    from webview.http import BottleServer
    monkeypatch.setattr(bottle, "static_file", bottle.static_file)  # put back after
    monkeypatch.setattr(BottleServer, "common_path", None, raising=False)
    monkeypatch.setattr(WSGIServer, "request_queue_size", WSGIServer.request_queue_size)
    # (the daemon server thread itself lives on until the test run ends)
    app.serve_revalidated()
    wrapped = bottle.static_file
    app.serve_revalidated()
    assert bottle.static_file is wrapped  # wraps once only
    app.widen_listen_backlog()

    (tmp_path / "index.html").write_text("<p>ui</p>", encoding="utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "hidden_silver-x.webp").write_bytes(b"RIFF" + bytes(4) + b"WEBPmedal")
    addr, _, _ = BottleServer.start_server([str(tmp_path / "index.html")], None)
    r = _get(addr + "index.html")
    assert r.status == 200
    # 2.1.7: hidden Silver medals stayed broken images. With no-cache, WebView2
    # revalidated a damaged cached copy (bottle says 304 on the date alone) and
    # kept using it. no-store keeps every UI file out of the disk cache.
    assert r.headers["Cache-Control"] == "no-store"
    assert _get(addr + "assets/StatsView-gone.js").status == 404


def test_real_web_server_answers_a_burst_of_medals(monkeypatch, tmp_path):
    """Opening Achievements asks for ~20 medals at once, each on its own
    connection; socketserver's backlog of 5 lets Windows refuse some under load
    (a broken image). A medal's retry URL (?r=...) serves the same file."""
    from concurrent.futures import ThreadPoolExecutor
    from wsgiref.simple_server import WSGIServer
    from webview.http import BottleServer
    monkeypatch.setattr(BottleServer, "common_path", None, raising=False)
    monkeypatch.setattr(WSGIServer, "request_queue_size", 5)
    app.register_web_mime_types()
    app.widen_listen_backlog()
    assert WSGIServer.request_queue_size == app.LISTEN_BACKLOG >= 64
    app.widen_listen_backlog()
    assert WSGIServer.request_queue_size == app.LISTEN_BACKLOG  # never shrinks or grows

    medal = b"RIFF" + bytes(4) + b"WEBP" + bytes(range(256)) * 160  # ~40 KB, like a medal
    (tmp_path / "index.html").write_text("<p>ui</p>", encoding="utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "hidden_silver-x.webp").write_bytes(medal)
    addr, _, _ = BottleServer.start_server([str(tmp_path / "index.html")], None)
    assert _get(addr + "index.html").status == 200  # listening

    def fetch(i):
        r = _get(addr + f"assets/hidden_silver-x.webp?r={i}")
        return r.status, r.headers["Content-Type"], r.read()

    with ThreadPoolExecutor(max_workers=40) as pool:
        got = list(pool.map(fetch, range(80)))
    assert got == [(200, "image/webp", medal)] * 80


def _webview_dirs(root):
    default = root / "EBWebView" / "Default"
    (default / "Cache" / "Cache_Data").mkdir(parents=True)
    (default / "Cache" / "Cache_Data" / "index.js").write_text("old ui", encoding="utf-8")
    (default / "Local Storage").mkdir()
    (default / "Local Storage" / "leveldb").write_text("prefs", encoding="utf-8")
    return default


def test_update_clears_only_the_http_cache(tmp_path):
    default = _webview_dirs(tmp_path)
    assert app.clear_web_cache_on_update("2.1.7", str(tmp_path)) is True
    assert not (default / "Cache").exists()
    assert (default / "Local Storage" / "leveldb").read_text(encoding="utf-8") == "prefs"
    assert (tmp_path / app.UI_VERSION_FILE).read_text(encoding="utf-8") == "2.1.7"


def test_same_version_keeps_the_cache(tmp_path):
    default = _webview_dirs(tmp_path)
    (tmp_path / app.UI_VERSION_FILE).write_text("2.1.7\n", encoding="utf-8")
    assert app.clear_web_cache_on_update("2.1.7", str(tmp_path)) is False
    assert (default / "Cache" / "Cache_Data" / "index.js").exists()
    # the next update clears it again
    assert app.clear_web_cache_on_update("2.1.8", str(tmp_path)) is True
    assert not (default / "Cache").exists()


def test_first_launch_without_webview_dirs(tmp_path):
    root = tmp_path / "WebView2"
    assert app.clear_web_cache_on_update("2.1.7", str(root)) is True
    assert (root / app.UI_VERSION_FILE).read_text(encoding="utf-8") == "2.1.7"


def test_locked_cache_is_retried_next_launch(tmp_storage, tmp_path, monkeypatch):
    import shutil
    default = _webview_dirs(tmp_path)
    held = [True]  # a lingering WebView2 process holds the cache
    real = shutil.rmtree
    monkeypatch.setattr(app.shutil, "rmtree", lambda *a, **k: None if held[0] else real(*a, **k))
    assert app.clear_web_cache_on_update("2.1.7", str(tmp_path)) is False
    assert not (tmp_path / app.UI_VERSION_FILE).exists()
    assert "could not clear the web cache" in (tmp_storage / "error.log").read_text(encoding="utf-8")
    held[0] = False
    assert app.clear_web_cache_on_update("2.1.7", str(tmp_path)) is True
    assert not (default / "Cache").exists()


class _Event:
    def __iadd__(self, fn):
        return self


class _StubWindow:
    def __init__(self):
        from types import SimpleNamespace
        self.events = SimpleNamespace(**{n: _Event() for n in (
            "initialized", "before_show", "closing", "closed",
            "shown", "minimized", "maximized", "restored")})


@pytest.mark.parametrize("dev_url, smoke, clears", [
    (None, False, True),                       # the installed app
    ("http://localhost:5173", False, False),   # npm run dev: no cache of ours
    (None, True, False),                       # smoke test: a temp profile
])
def test_run_sets_up_the_web_server_before_start(tmp_storage, monkeypatch, tmp_path,
                                                 dev_url, smoke, clears):
    import bottle
    import webview
    monkeypatch.setattr(bottle, "static_file", bottle.static_file)  # put back after
    index = tmp_path / "index.html"
    index.write_text("<p>ui</p>", encoding="utf-8")
    monkeypatch.setattr(app.win32, "webview2_version", lambda: "130.0")
    monkeypatch.setattr(app.win32, "message_box", lambda *a, **k: None)
    monkeypatch.setattr(app, "frontend_index", lambda: str(index))
    monkeypatch.setattr(app, "_say", lambda *a, **k: None)
    monkeypatch.setattr(webview, "create_window", lambda *a, **k: _StubWindow())
    cleared = []
    monkeypatch.setattr(app, "clear_web_cache_on_update", lambda *a: cleared.append(a))
    seen = {}

    from wsgiref.simple_server import WSGIServer
    monkeypatch.setattr(WSGIServer, "request_queue_size", 5)

    def start(*a, **k):  # the window would open here
        seen["revalidated"] = getattr(bottle.static_file, "weleho_revalidate", False)
        seen["backlog"] = WSGIServer.request_queue_size
        seen["cleared"] = list(cleared)
        seen["storage_path"] = k["storage_path"]

    monkeypatch.setattr(webview, "start", start)
    app.run(dev_url=dev_url, smoke=smoke)
    assert seen["revalidated"] is True
    assert seen["backlog"] == app.LISTEN_BACKLOG
    assert seen["cleared"] == ([(app.__version__, seen["storage_path"])] if clears else [])


# ── the app's language ───────────────────────────────────────────────────────

def test_page_url():
    assert app.page_url(r"C:\webui\index.html", "en") == r"C:\webui\index.html"
    assert app.page_url(r"C:\webui\index.html", "fi") == r"C:\webui\index.html?lang=fi"
    assert app.page_url("http://localhost:5173/", "fi") == "http://localhost:5173/?lang=fi"
    assert app.page_url("http://localhost:5173/?mock", "fi") == "http://localhost:5173/?mock&lang=fi"


@pytest.mark.parametrize("fail", [_corrupt, _locked])
def test_ui_language_is_english_when_data_json_is_unreadable(tmp_storage, monkeypatch, fail):
    storage.set_ui_prefs({"language": "fi"})
    assert app.ui_language() == "fi"
    monkeypatch.setattr(storage, "get_ui_prefs", fail)
    assert app.ui_language() == "en"


@pytest.mark.parametrize("language, smoke, query", [
    ("en", False, ""), ("fi", False, "?lang=fi"), ("fi", True, "")])
def test_run_opens_the_page_in_the_saved_language(tmp_storage, monkeypatch, tmp_path,
                                                  language, smoke, query):
    import i18n
    import webview
    storage.set_ui_prefs({"language": language})
    index = tmp_path / "index.html"
    index.write_text("<p>ui</p>", encoding="utf-8")
    monkeypatch.setattr(app.win32, "webview2_version", lambda: "130.0")
    monkeypatch.setattr(app.win32, "message_box", lambda *a, **k: None)
    monkeypatch.setattr(app, "frontend_index", lambda: str(index))
    monkeypatch.setattr(app, "_say", lambda *a, **k: None)
    for name in ("serve_revalidated", "widen_listen_backlog", "clear_web_cache_on_update"):
        monkeypatch.setattr(app, name, lambda *a: None)
    urls = []
    monkeypatch.setattr(webview, "create_window",
                        lambda title, url, **k: urls.append(url) or _StubWindow())
    monkeypatch.setattr(webview, "start", lambda *a, **k: None)
    app.run(smoke=smoke)
    assert urls == [f"{index}{query}"]
    assert i18n.language() == ("fi" if query else "en")


def test_real_web_server_opens_the_finnish_page(monkeypatch, tmp_path):
    """pywebview takes the query for part of the file name: the server's root
    and the window's address must still come out right."""
    import bottle
    from wsgiref.simple_server import WSGIServer
    from webview.http import BottleServer
    from webview.window import Window
    monkeypatch.setattr(bottle, "static_file", bottle.static_file)  # put back after
    monkeypatch.setattr(BottleServer, "common_path", None, raising=False)
    monkeypatch.setattr(WSGIServer, "request_queue_size", WSGIServer.request_queue_size)
    app.serve_revalidated()
    (tmp_path / "index.html").write_text("<p>ui</p>", encoding="utf-8")
    url = app.page_url(str(tmp_path / "index.html"), "fi")
    addr, common, _ = BottleServer.start_server([url], None)

    class W:
        _url_prefix, _common_path = addr, common

    opened = Window._resolve_url(W, url)
    assert opened == addr + "index.html?lang=fi"
    r = _get(opened)
    assert (r.status, r.read(), r.headers["Cache-Control"]) == (200, b"<p>ui</p>", "no-store")


def test_language_change_reaches_python(make_shell):
    import i18n
    shell = make_shell()
    shell.prefs_changed({"tray_icon": True, "close_to_tray": False, "language": "fi"})
    assert i18n.language() == "fi"
    shell.prefs_changed({"tray_icon": True, "close_to_tray": False, "language": "en"})
    assert i18n.language() == "en"


@pytest.mark.parametrize("backup, now, said, title", [
    ("en", "fi", "Restored the backup from ", "Paused · "),
    ("fi", "en", "Palautettiin varmuuskopio päivältä ", "Tauolla · ")])
def test_restored_language_says_so_itself(make_shell, tmp_timer, monkeypatch, backup, now, said,
                                          title):
    """A backup in the other language: its message is in that language, and so
    is the window title of the paused shift, at once."""
    import i18n
    from timer import WorkTimer
    from webapp.api import Api
    from webapp.controller import ShiftController
    at = [datetime(2026, 9, 23, 9, 0)]
    c = ShiftController(timer=WorkTimer(), clock=lambda: at[0])
    shell = make_shell(tray_icon=True)
    shell._c = c
    real = Api(c, shell=shell)
    assert real.timer_start("now", job_shift="Sales")["ok"]
    at[0] = datetime(2026, 9, 23, 10, 0)
    assert real.timer_pause()["ok"]
    monkeypatch.setattr(app, "datetime", type("Now", (), {"now": staticmethod(lambda: at[0])}))
    assert real.save_ui_prefs({"language": backup})["ok"]
    name = real.backup_now()["backup"]
    assert real.save_ui_prefs({"language": now})["ok"]
    token = real.restore_backup(name)["confirm"]["token"]
    assert i18n.language() == now
    shell.window.titles.clear()
    r = real.restore_backup(name, [{"kind": "restore_backup", "choice": "restore",
                                    "token": token}])
    assert r["status"] == "saved" and r["settings"]["ui_prefs"]["language"] == backup
    assert i18n.language() == backup and r["message"].startswith(said), r["message"]
    assert shell.window.titles == [title + app.TITLE]


@pytest.mark.parametrize("paused, title, state, reminder", [
    (False, "3:00 · ", "3:00 · alkoi 09:00", "Vieläkö töissä?"),
    (True, "Tauolla · ", "Tauko 10:00 · 1:00 · alkoi 09:00", "Vieläkö tauolla?")])
def test_language_change_keeps_the_timer(make_shell, tmp_timer, monkeypatch, paused, title,
                                         state, reminder):
    """Settings → Language with the clock running: the same shift goes on, and
    the title, the tray, the notifications and the messages change language."""
    from timer import WorkTimer
    from webapp.api import Api
    from webapp.controller import ShiftController
    now = [datetime(2026, 9, 23, 9, 0)]
    c = ShiftController(timer=WorkTimer(), clock=lambda: now[0])
    shell = make_shell(tray_icon=True)
    shell._c = c
    real = Api(c, shell=shell)
    rules = {**storage.get_reminders(), "long": True, "long_hours": 2}
    assert real.timer_start("now", job_shift="Sales")["ok"]
    if paused:
        now[0] = datetime(2026, 9, 23, 10, 0)
        assert real.timer_pause()["ok"]
    now[0] = datetime(2026, 9, 23, 12, 0)
    monkeypatch.setattr(app, "datetime", type("Now", (), {"now": staticmethod(lambda: now[0])}))
    session = tmp_timer / "session.json"
    before = real.get_timer()["timer"], c.clock(), session.read_bytes()
    english = (app.title_for(c.clock(), now[0]), app.tray.menu_items(c.clock(), now[0]))

    assert real.save_ui_prefs({"language": "fi"})["ok"]
    assert (real.get_timer()["timer"], c.clock(), session.read_bytes()) == before
    assert before[0]["running"] and bool(before[0]["pauses"]) is paused
    assert shell.window.titles[-1] == title + app.TITLE
    items = app.tray.menu_items(c.clock(), now[0])
    assert items["state"] == state and items["stop"] == "Lopeta ja tallenna"
    assert app.tray.tooltip(c.clock(), now[0]).startswith(state)
    due = shell._reminders.due(now[0], c.clock(), rules, c.has_shift_on, c.is_day_off)
    assert [r["title"] for r in due] == [reminder]
    assert real.timer_start("now")["error"]["message"] == "Vuoro on jo käynnissä."

    assert real.save_ui_prefs({"language": "en"})["ok"]
    assert (real.get_timer()["timer"], c.clock(), session.read_bytes()) == before
    assert (shell.window.titles[-1], app.tray.menu_items(c.clock(), now[0])) == english
