"""pywebview shell: one hidden window, shown once the frontend says it is
ready (or after a watchdog), with the native title bar themed to match."""

import os
import shutil
import sys
import threading
import time
import traceback
from datetime import datetime

import i18n
import storage
import updater
from i18n import N_, _
from services import net
from utils import get_app_dir
from version import __version__
from webapp import tray, win32
from webapp.api import Api
from webapp.controller import ShiftController
from webapp.events import EventBus
from webapp.reminders import Reminders

TITLE = "Työaikaweleho"
BG_DARK, BG_LIGHT = "#0b0b1a", "#f6f5fb"
TEXT_DARK, TEXT_LIGHT = "#ececf6", "#1b1a2e"
REVEAL_WATCHDOG_S = 6.0
SMOKE_TIMEOUT_S = 30.0
PLACEMENT_LOCK_TIMEOUT_S = 2.0
_QUIT_DELAY_S = 0.05
_HUNG_RENDERER_S = 5.0
CLOSE_ANSWER_S = 10.0       # a page that hasn't answered X by then is taken for dead
TICK_S = 15.0               # window title, tray icon and reminders
WINDOW_WAIT_S = 20.0
# tray_icon off: how long the icon stays for a notification
NOTE_ICON_S = 30.0
NOTE_ICON_AFTER_S = 2.0     # once Windows says the notification is gone
QUIT_WAIT_S = 2.0           # Quit in the tray menu: for a hidden page to finish
DAMAGED_WAIT_S = 600.0      # before the reminders read a damaged data.json again

WEBVIEW2_MISSING = N_(
    "Työaikaweleho needs the Microsoft Edge WebView2 Runtime, which was not "
    "found on this PC.\n\nInstall the Evergreen WebView2 Runtime from:\n"
    "{url}\n\nthen start Työaikaweleho again.")


def _webview2_missing_box():
    win32.message_box(_(WEBVIEW2_MISSING, url=win32.WEBVIEW2_DOWNLOAD_URL), TITLE,
                      win32.MB_ICONERROR)


def _say(msg: str):
    """Console output for --smoke-test; the windowed exe has no streams."""
    stream = sys.stderr or sys.stdout
    if stream is not None:
        try:
            print(msg, file=stream, flush=True)
        except (OSError, ValueError):
            pass


def _system_dark() -> bool:
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            value, _kind = winreg.QueryValueEx(key, "AppsUseLightTheme")
    except OSError:
        return False
    return value == 0


def _is_dark(appearance: str) -> bool:
    if appearance == "Dark":
        return True
    if appearance == "Light":
        return False
    return _system_dark()


def title_for(clock: dict | None, now: datetime) -> str:
    """Window title: a running shift's worked H:MM first (pauses left out),
    so it shows on the taskbar button; just the app name while idle.
    *clock* is controller.clock()."""
    state = tray.state_of(clock)
    if state == tray.IDLE:
        return TITLE
    if state == tray.PAUSED:
        return _("Paused · {what}", what=TITLE)
    return f"{tray.h_mm(tray.worked_seconds(clock, now))} · {TITLE}"


def icon_path() -> str:
    return os.path.join(get_app_dir(), "icon.ico")


def frontend_index() -> str:
    if getattr(sys, "frozen", False):
        return os.path.join(get_app_dir(), "webui", "index.html")
    return os.path.join(get_app_dir(), "frontend", "dist", "index.html")


# The built-in web server (bottle) types each file by Python's mimetypes, which on
# Windows also reads HKEY_CLASSES_ROOT\.<ext>\Content Type: another program can
# leave .js or .css typed as text/plain (or worse), and WebView2 then refuses the
# file as a module script / stylesheet. These are what the bundle needs, fixed.
WEB_MIME_TYPES = {
    ".html": "text/html",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".webp": "image/webp",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
}


def page_url(url: str, language: str) -> str:
    """The page's address with the app's language, which it reads once at load
    (frontend/src/lib/i18n). English is the plain address."""
    if language == "en":
        return url
    return f"{url}{'&' if '?' in url else '?'}lang={language}"


def ui_language() -> str:
    """ui_prefs.language, English while data.json can't be read."""
    try:
        return storage.get_ui_prefs()["language"]
    except (OSError, ValueError):
        return "en"


def register_web_mime_types() -> None:
    """Override whatever the registry says for the bundle's file types."""
    import mimetypes
    mimetypes.init()  # read the registry now, so it can't override these later
    for ext, mime in WEB_MIME_TYPES.items():
        mimetypes.add_type(mime, ext)


def serve_revalidated() -> None:
    """Keep the built-in web server's files out of WebView2's disk cache.

    pywebview sets no-cache headers on bottle.response, but bottle.static_file
    returns its own response whose headers replace them (HTTPResponse.apply),
    so only Last-Modified goes out. WebView2 then caches index.html for a while
    by heuristic, on an origin that is the same every launch
    (127.0.0.1:42001): after an update it kept running the old UI, whose lazy
    chunks (Stats, the pet sheet, achievements) the installer had deleted.

    no-store, not no-cache (2.1.8): WebView2 revalidates with If-Modified-Since
    only, and bottle answers 304 on the date alone, so a damaged cached copy
    was approved again on every load. A colleague's hidden Silver medals stayed
    broken images that way. Reading from disk on localhost costs nothing."""
    import bottle
    if getattr(bottle.static_file, "weleho_revalidate", False):
        return
    original = bottle.static_file

    def static_file(*args, **kwargs):
        resp = original(*args, **kwargs)
        resp.set_header("Cache-Control", "no-store")
        return resp

    static_file.weleho_revalidate = True
    bottle.static_file = static_file


# Connections the built-in web server lets wait. socketserver's default is 5,
# and every request is its own connection (HTTP/1.0): opening Achievements asks
# for ~20 medals at once, and Windows refuses what doesn't fit (a broken image).
LISTEN_BACKLOG = 64


def widen_listen_backlog() -> None:
    """Let more connections wait on the built-in web server (pywebview's
    server class derives from wsgiref's WSGIServer)."""
    from wsgiref.simple_server import WSGIServer
    WSGIServer.request_queue_size = max(WSGIServer.request_queue_size, LISTEN_BACKLOG)


# Which version's UI the WebView2 HTTP cache was filled by (in storage_path).
UI_VERSION_FILE = "weleho-ui-version.txt"


def web_cache_dir(storage_path: str) -> str:
    """WebView2's HTTP cache. Only this goes: Local Storage etc. are siblings."""
    return os.path.join(storage_path, "EBWebView", "Default", "Cache")


def clear_web_cache_on_update(version: str, storage_path: str) -> bool:
    """First launch of a new version: drop the HTTP cache, so no UI file an
    older version left fresh in it is used. Returns True if it was cleared.
    Tried again next launch if the cache can't be removed (a lingering
    WebView2 process holds it)."""
    marker = os.path.join(storage_path, UI_VERSION_FILE)
    try:
        with open(marker, encoding="utf-8") as f:
            if f.read().strip() == version:
                return False
    except OSError:
        pass
    cache = web_cache_dir(storage_path)
    shutil.rmtree(cache, ignore_errors=True)
    if os.path.exists(cache):
        storage.append_error_log(f"[app] could not clear the web cache: {cache}")
        return False
    os.makedirs(storage_path, exist_ok=True)
    with open(marker, "w", encoding="utf-8") as f:
        f.write(version)
    return True


def webview_storage_path() -> str:
    override = os.environ.get(storage.DATA_DIR_ENV, "").strip()
    if override:
        return os.path.join(override, "WebView2")
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Tyoaikaweleho", "WebView2")


class _Shell:
    """Window plumbing the Api calls into. Runs on js_api worker threads,
    except the window event handlers noted below. The tray icon lives on the
    GUI thread: everything that touches self._tray goes through _on_gui."""

    def __init__(self, controller: ShiftController, bus: EventBus, smoke: bool,
                 dark: bool, start_hidden: bool = False):
        self.window = None
        self._c = controller
        self._bus = bus
        self._smoke = smoke
        self._dark = dark
        self._hwnd = None
        self._placement = None
        # a copy of ui_prefs: on_closing can't read data.json
        self._prefs = {"tray_icon": True, "close_to_tray": False}
        if not smoke:
            try:
                self._prefs = storage.get_ui_prefs()
            except (OSError, ValueError):
                pass   # the same trouble is logged just below
            try:
                self._placement = storage.get_window_placement()
            except (OSError, ValueError) as exc:
                # data.json unreadable: open at the default size; the UI
                # reports the problem once it has loaded
                storage.append_error_log(f"[app] window placement unreadable: {exc}")
        self._reveal_lock = threading.Lock()
        self._revealed = False
        self._close_guard = False
        # when the page was first asked to close, while it hasn't answered
        self._close_asked: float | None = None
        self._quitting = False
        self.ready = threading.Event()
        self.renderer_ok = True
        self._tick_stop = threading.Event()
        # --tray: nothing shows the window until someone asks for it. Except
        # with an unfinished shift (the PC restarted during it): the page asks
        # what to do with it, and no reminder comes until that's answered.
        self._start_hidden = (start_hidden and not smoke
                              and not controller.session_pending())
        self.tray_action = None                # api._tray_action, set by run()
        self._tray: tray.TrayIcon | None = None
        self._action_busy = threading.Lock()   # one tray action at a time
        self._note_until: float | None = None  # tray_icon off: icon up for a note
        self._note_shown = 0.0
        self._told_where = False               # "still here" is said once (tray_told)
        self._reminders = Reminders()
        self._remind_after = 0.0
        self._logged: set = set()
        self._title = TITLE

    # window events ---------------------------------------------------

    def on_initialized(self, renderer):
        if renderer != "edgechromium":
            self.renderer_ok = False
            return False
        return None

    def on_before_show(self):
        # GUI thread, before the hidden create
        try:
            self._hwnd = int(self.window.native.Handle.ToInt64())
        except Exception:
            self._hwnd = None
        self._title_bar(self._dark)

    def on_closing(self):
        # GUI thread, synchronous: must not call evaluate_js or block long
        if self._quitting or self._smoke:
            self._drop_tray()
            return True
        if self._system_close():
            # someone can still cancel a shutdown, and then the app goes on,
            # so nothing ends here: on_closed does that
            self.save_placement()
            return True
        if not self._bus.stalled(_HUNG_RENDERER_S):
            if (self._prefs.get("close_to_tray") and self._prefs.get("tray_icon")
                    and self._tray is not None):
                self.window.native.Hide()
                self._spawn(self._after_hide)
                return False
            if self._close_guard and self._bus.ready and not self._page_dead():
                self._ask_page_to_close()
                return False
        self.save_placement()
        self._quitting = True
        self._drop_tray()
        return True

    def _after_hide(self):
        self.save_placement()
        self.on_visibility()
        if not self._told_where and not self._prefs.get("tray_told"):
            self._told_where = True
            self.notify(_("Still open in the tray"),
                        _("Click the icon to bring the window back. If you can't see it, "
                          "click the ^ arrow by the clock. Quit is in its menu."))
            self._keep_tray_told()

    def _keep_tray_told(self):
        """The note has been shown: not again after a restart either."""
        lock = self._c._lock
        if not lock.acquire(timeout=PLACEMENT_LOCK_TIMEOUT_S):
            return
        try:
            storage.set_ui_prefs({"tray_told": True})
        except Exception:
            storage.append_error_log("[app] save tray_told\n" + traceback.format_exc())
        finally:
            lock.release()

    def _ask_page_to_close(self):
        # noted first: the page may answer (close_ack) before emit returns
        if self._close_asked is None:
            self._close_asked = time.monotonic()
        self._bus.emit("close:requested")

    def _page_dead(self) -> bool:
        """An earlier close request is still unanswered: the page's script has
        failed, though the browser itself is alive. A page that has a question
        open has answered, however long that takes."""
        asked = self._close_asked
        return asked is not None and time.monotonic() - asked >= CLOSE_ANSWER_S

    def _system_close(self) -> bool:
        """Windows shutdown/logoff, Restart Manager or Task Manager: never
        hold these up; session.json keeps a running shift for recovery."""
        try:
            import clr
            from System.Reflection import BindingFlags
            from System.Windows.Forms import CloseReason, Form
            prop = clr.GetClrType(Form).GetProperty(
                "CloseReason", BindingFlags.Instance | BindingFlags.NonPublic)
            reason = prop.GetValue(self.window.native)
            return reason in (CloseReason.WindowsShutDown, CloseReason.TaskManagerClosing)
        except Exception:
            return False

    def on_closed(self):
        self._quitting = True
        self._tick_stop.set()
        self._bus.close()
        # normally gone since on_closing; a last try, whatever thread this is
        self._drop_tray()

    def on_visibility(self):
        if self._revealed:
            self._bus.emit("window:visibility", win32.window_state(self._hwnd))

    # Api hooks -------------------------------------------------------

    def reveal(self):
        """frontend_ready: start delivering events and show the window."""
        self._bus.set_ready()
        self.ready.set()
        if self._start_hidden:
            self._bus.emit("window:visibility",
                           {"visible": False, "focused": False, "maximized": False})
        elif not self._smoke:
            self.show()

    def show(self, minimized: bool = False):
        """The first time the window shows, where it was last closed."""
        with self._reveal_lock:
            if self._revealed or self._quitting or self.window is None:
                return
            self._revealed = True
        rect, maximized = win32.restore_rect(self._placement)
        win32.set_normal_rect(self._hwnd, rect)
        if not (minimized and self._show_minimized(maximized)):
            if maximized:
                self.window.maximize()
            self.window.show()
            win32.bring_to_front(self._hwnd)
        self._start_hidden = False
        self.on_visibility()

    def _show_minimized(self, maximized: bool) -> bool:
        """Show the window for the first time, on the taskbar only. WinForms
        has to do it: with SetWindowPlacement alone it goes on thinking the
        form is hidden, and the window opens blank from the taskbar."""
        done = []

        def run():
            try:
                from System.Windows.Forms import FormWindowState
                native = self.window.native
                win32.show_minimized(self._hwnd, maximized)
                native.WindowState = FormWindowState.Minimized
                native.Show()
                done.append(True)
            except Exception as exc:
                self._log_once("show minimised", exc)

        try:
            from System import Action
            self.window.native.Invoke(Action(run))
        except Exception as exc:
            self._log_once("show minimised", exc)
        return bool(done)

    def show_unless_tray(self):
        """The watchdog: the page never said it's ready."""
        if not self._start_hidden:
            self.show()

    def open_window(self):
        """Bring the window up: hidden, minimised or not shown yet."""
        if self._quitting or self._smoke or self.window is None:
            return
        if not self._revealed:
            self.show()
            return
        if win32.is_hidden(self._hwnd):
            self.window.show()
        # a minimised window comes back maximised if it was
        win32.bring_to_front(self._hwnd)
        self.on_visibility()
        self._bus.emit("app:activate")

    def save_placement(self):
        if self._smoke or not self._revealed:
            return
        placement = win32.get_placement(self._hwnd)
        if placement is None:
            return
        lock = self._c._lock
        if not lock.acquire(timeout=PLACEMENT_LOCK_TIMEOUT_S):
            return
        try:
            storage.set_window_placement(placement)
        except Exception:
            storage.append_error_log("[app] save placement\n" + traceback.format_exc())
        finally:
            lock.release()

    def apply_theme(self, appearance: str, dark: bool):
        self._dark = bool(dark)
        self._title_bar(self._dark)

    def set_close_guard(self, enabled: bool):
        self._close_guard = bool(enabled)
        # a page that has loaded again: a request to the one before it is void
        self._close_asked = None

    def close_ack(self):
        """The page got close:requested."""
        self._close_asked = None

    def quit(self):
        self._quitting = True
        self._tick_stop.set()
        window = self.window
        if window is not None:
            self._on_gui(self._drop_tray)
            threading.Timer(_QUIT_DELAY_S, window.destroy).start()

    def request_quit(self):
        """Quit in the tray menu: really close, not to the tray. The page asks
        its usual question while a shift runs, and saves a half-typed edit."""
        if self._quitting:
            return
        running = self._c.clock() is not None
        if ((self._revealed or running) and self._close_guard
                and self._bus.ready and not self._bus.stalled(_HUNG_RENDERER_S)
                and not self._page_dead()):
            if running:
                self.open_window()
            self._ask_page_to_close()
            # idle there's normally nothing to see; if the page can't finish
            # (an edit it can't save), show why
            if not running and not self._tick_stop.wait(QUIT_WAIT_S):
                self.open_window()
            return
        # nothing to ask, or no page to ask it: session.json keeps the shift
        self.save_placement()
        self.quit()

    def prefs_changed(self, ui_prefs: dict):
        # not i18n.language(): restoring a backup has changed that already
        before = self._prefs.get("language", "en")
        self._prefs = dict(ui_prefs)
        # the page changes its own by loading again (switchLanguage.ts)
        i18n.set_language(ui_prefs.get("language", "en"))
        if self._smoke or self._quitting or self.window is None:
            return
        self._on_gui(self._sync_tray)
        if i18n.language() != before:
            self._spawn(self.tick)   # "Paused" in the window title
        if not self._prefs.get("tray_icon") and self._is_hidden():
            self._spawn(self.open_window)   # or nothing could bring it back

    def notify(self, title: str, text: str):
        """A Windows notification, from any thread. Clicking it opens the
        window."""
        if self._smoke or self._quitting or self.window is None:
            return
        self._on_gui(lambda: self._show_note(title, text))

    def before_exit(self):
        """For the updater, which ends the process with os._exit: take the
        icon away first, or it stays until the mouse passes over it."""
        gone = threading.Event()

        def drop():
            self._drop_tray()
            gone.set()

        if self.window is not None:
            self._on_gui(drop)
            gone.wait(1.0)

    # helpers ---------------------------------------------------------

    def _title_bar(self, dark: bool):
        win32.set_title_bar(self._hwnd, dark, BG_DARK if dark else BG_LIGHT,
                            TEXT_DARK if dark else TEXT_LIGHT)

    def _is_hidden(self) -> bool:
        return win32.is_hidden(self._hwnd) if self._revealed else self._start_hidden

    @staticmethod
    def _spawn(func, *args):
        threading.Thread(target=func, args=args, name="weleho-shell", daemon=True).start()

    def _on_gui(self, func):
        """Run *func* on the GUI thread, without waiting for it."""
        def run():
            # an error here would reach .NET's message loop and end the app
            try:
                func()
            except Exception as exc:
                self._log_once("gui", exc)

        try:
            native = self.window.native
            if native.InvokeRequired:
                from System import Action
                native.BeginInvoke(Action(run))
            else:
                run()
        except Exception as exc:
            if not self._quitting:   # else the window is gone, and the icon too
                self._log_once("gui", exc)

    def _log_once(self, where: str, exc: Exception):
        """Every tick may fail the same way: once in error.log is enough."""
        key = (where, type(exc).__name__, str(exc))
        if key not in self._logged:
            self._logged.add(key)
            storage.append_error_log(
                f"[app] {where}\n" + "".join(traceback.format_exception(exc)))

    # tray icon (GUI thread) ------------------------------------------

    def _sync_tray(self):
        """Make or drop the icon to match Settings, and bring it up to date."""
        want = self._prefs.get("tray_icon") or self._note_until is not None
        if not want or self._quitting:
            self._drop_tray()
        elif self._tray is None:
            icon = tray.TrayIcon(icon_path(), self._c.clock, self._tray_click,
                                 self._note_closed)
            try:
                icon.create()
            except Exception as exc:
                icon.dispose()
                self._log_once("tray icon", exc)
                return
            self._tray = icon
        else:
            self._tray.update()

    def _drop_tray(self):
        icon, self._tray = self._tray, None
        if icon is not None:
            icon.dispose()

    def _start_tray(self):
        self._sync_tray()
        if self._start_hidden and not (self._tray and self._prefs.get("tray_icon")):
            # no icon to open it from: on the taskbar at least
            self._spawn(self.show, True)

    def _show_note(self, title: str, text: str):
        if not self._prefs.get("tray_icon"):
            self._note_until = time.monotonic() + NOTE_ICON_S
        self._note_shown = time.monotonic()
        self._sync_tray()
        if self._tray is not None:
            self._tray.balloon(title, text)

    def _note_closed(self):
        now = time.monotonic()
        # right after a new note this is the one it replaced
        if self._note_until is not None and now - self._note_shown > 1:
            self._note_until = now + NOTE_ICON_AFTER_S

    def _tray_click(self, name: str):
        if name == "open":
            self._spawn(self.open_window)
        elif name == "quit":
            self._spawn(self.request_quit)
        else:
            self._spawn(self._run_action, name)

    # worker threads --------------------------------------------------

    def _run_action(self, name: str):
        if not self._action_busy.acquire(blocking=False):
            return   # a second click while the first is still at it
        try:
            result = self.tray_action(name)
            self.tick()
            note = tray.result_note(name, result)
            if note is not None:
                self.notify(*note)
        except Exception as exc:
            self._log_once(f"tray {name}", exc)
        finally:
            self._action_busy.release()

    def tick(self, now: datetime | None = None):
        """Title and tray icon for the clock as it is now."""
        now = now or datetime.now()
        for where, step in (("window title", self._tick_title),
                            ("tray icon", self._tick_tray)):
            try:
                step(now)
            except Exception as exc:
                self._log_once(where, exc)

    def _tick_title(self, now: datetime):
        title = title_for(self._c.clock(), now)
        if title != self._title and self.window is not None:
            self.window.set_title(title)
            self._title = title

    def _tick_tray(self, _now: datetime):
        if self._smoke or self._quitting or self.window is None:
            return
        if self._note_until is not None and time.monotonic() > self._note_until:
            self._note_until = None
        self._on_gui(self._sync_tray)

    def _tick_reminders(self, now: datetime):
        if self._smoke or time.monotonic() < self._remind_after:
            return
        lock = self._c._lock   # as every other read of data.json
        if not lock.acquire(timeout=PLACEMENT_LOCK_TIMEOUT_S):
            return
        try:
            due = self._reminders.due(now, self._c.clock(), storage.get_reminders(),
                                      self._c.has_shift_on, self._c.is_day_off)
        except storage.DataFileCorrupt:
            # each read of it writes to error.log
            self._remind_after = time.monotonic() + DAMAGED_WAIT_S
            raise
        finally:
            lock.release()
        for r in due:
            self.notify(r["title"], r["text"])

    def tick_loop(self, clock=datetime.now):
        """Title, tray icon and reminders. One that fails is skipped until
        the next tick; nothing but closing ends the loop."""
        while not self._quitting:
            now = clock()
            self.tick(now)
            try:
                self._tick_reminders(now)
            except Exception as exc:
                self._log_once("reminders", exc)
            if self._tick_stop.wait(TICK_S):
                return

    def start_background(self):
        """The loop's thread: the tray icon needs the window's GUI thread, so
        it waits for that first."""
        if self.window.events.shown.wait(WINDOW_WAIT_S):
            self._on_gui(self._start_tray)
        self.tick_loop()

    def activation_loop(self, handle):
        while win32.wait_activate(handle):
            if self._quitting:
                return
            try:
                self.open_window()
            except Exception as exc:
                self._log_once("activate", exc)


def run(dev_url: str | None = None, smoke: bool = False, start_hidden: bool = False) -> int:
    """*start_hidden* is --tray: only the tray icon shows at first."""
    import webview

    i18n.set_language("en" if smoke else ui_language())
    if win32.IS_WINDOWS and win32.webview2_version() is None:
        if smoke:
            _say("smoke-test: WebView2 Runtime not found")
        else:
            _webview2_missing_box()
        return 2

    if dev_url:
        url = dev_url
    else:
        url = frontend_index()
        if not os.path.isfile(url):
            msg = _("The app's user interface is missing:\n{url}", url=url)
            if not getattr(sys, "frozen", False):
                msg += "\n\nBuild it first: cd frontend && npm ci && npm run build"
            if smoke:
                _say(f"smoke-test: {msg}")
            else:
                win32.message_box(msg, TITLE, win32.MB_ICONERROR)
            return 3

    try:
        appearance = "System" if smoke else storage.get_appearance_mode()
    except (OSError, ValueError):
        # data.json unreadable: open anyway, the UI shows what went wrong
        appearance = "System"
    dark = _is_dark(appearance)
    controller = ShiftController()
    bus = EventBus()
    shell = _Shell(controller, bus, smoke, dark, start_hidden)
    api = Api(controller, bus, shell, dev=bool(dev_url))
    shell.tray_action = api._tray_action
    updater.before_exit = shell.before_exit

    window = webview.create_window(
        TITLE, page_url(url, i18n.language()), js_api=api,
        width=win32.DEFAULT_SIZE[0], height=win32.DEFAULT_SIZE[1],
        min_size=win32.MIN_SIZE, hidden=True,
        background_color=BG_DARK if dark else BG_LIGHT,
        text_select=True, zoomable=False)
    if window is None:
        return 4
    shell.window = window
    bus.attach(window)
    window.events.initialized += shell.on_initialized
    window.events.before_show += shell.on_before_show
    window.events.closing += shell.on_closing
    window.events.closed += shell.on_closed
    for ev in (window.events.shown, window.events.minimized,
               window.events.maximized, window.events.restored):
        ev += shell.on_visibility

    outcome = {"code": 0}

    def started():
        bus.start()
        if smoke:
            if not shell.ready.wait(SMOKE_TIMEOUT_S):
                _say("smoke-test: frontend_ready was not called within "
                      f"{SMOKE_TIMEOUT_S:.0f} s")
                outcome["code"] = 1
            elif not net.has_bundled_roots():
                _say("smoke-test: certifi's cacert.pem is missing (update "
                     "checks would fail on PCs without GitHub's root)")
                outcome["code"] = 1
            else:
                _say("smoke-test: ok")
            shell.quit()
            return
        handle = win32.create_activate_event()
        if handle:
            threading.Thread(target=shell.activation_loop, args=(handle,),
                             name="weleho-activate", daemon=True).start()
        threading.Thread(target=shell.start_background, name="weleho-tick",
                         daemon=True).start()
        watchdog = threading.Timer(REVEAL_WATCHDOG_S, shell.show_unless_tray)
        watchdog.daemon = True
        watchdog.start()
        try:
            api._start_background_checks()
        except Exception:
            storage.append_error_log("[app] background checks\n" + traceback.format_exc())

    icon = icon_path()
    try:
        register_web_mime_types()
        serve_revalidated()
        widen_listen_backlog()
        if not dev_url and not smoke:
            clear_web_cache_on_update(__version__, webview_storage_path())
    except Exception:
        storage.append_error_log("[app] web server setup\n" + traceback.format_exc())
    try:
        webview.start(started, gui="edgechromium", debug=bool(dev_url),
                      http_server=not dev_url, private_mode=False,
                      storage_path=webview_storage_path(),
                      icon=icon if os.path.isfile(icon) else None)
    except Exception:
        storage.append_error_log("[app] webview.start\n" + traceback.format_exc())
        if smoke:
            _say(traceback.format_exc())
        else:
            _webview2_missing_box()
        return 2
    finally:
        bus.close()

    if not shell.renderer_ok:
        if smoke:
            _say("smoke-test: WebView2 could not be loaded")
        else:
            _webview2_missing_box()
        return 2
    return outcome["code"]
