"""The tray icon: what it says (plain functions) and the WinForms NotifyIcon
that says it. pythonnet comes with pywebview, so this needs nothing new.

TrayIcon belongs to the GUI thread: create, update, balloon and dispose are
only called there. Its handlers hand the click on and return; they never take
the controller's lock, read disk or wait on the page."""

import traceback
from datetime import date, datetime

import i18n
import storage
import timer as timer_module
from i18n import _
from utils import format_duration
from webapp import win32

APP_NAME = "Työaikaweleho"
TIP_MAX = 63              # NotifyIcon.Text throws above this
BALLOON_TITLE_MAX = 63    # Windows cuts longer ones off by itself
BALLOON_TEXT_MAX = 255
BALLOON_MS = 10_000       # Windows goes by its own setting; kept for old builds

IDLE, RUNNING, PAUSED = "idle", "running", "paused"
DOT = {RUNNING: (0x22, 0xC5, 0x5E), PAUSED: (0xF5, 0x9E, 0x0B)}

# menu order; None is a separator
MENU_IDS = ("state", None, "start", "pause", "resume", "stop", None, "open", "quit")


# ── what it says ─────────────────────────────────────────────────

def state_of(clock: dict | None) -> str:
    """*clock* is controller.clock(): None while no shift runs."""
    if clock is None:
        return IDLE
    pauses = clock["pauses"]
    return PAUSED if pauses and pauses[-1][1] is None else RUNNING


def worked_seconds(clock: dict, now: datetime) -> float:
    """Time on the running clock with the pauses left out. By the epoch, so
    the nights the clocks change add or lose nothing."""
    start = clock["start"]
    total = timer_module.elapsed_between(start, now)
    if clock["pauses"]:
        total -= timer_module.paused_seconds(clock["pauses"], start.timestamp(),
                                             now.timestamp())
    return max(0.0, total)


def h_mm(seconds: float) -> str:
    minutes = int(seconds // 60)
    return f"{minutes // 60}:{minutes % 60:02d}"


def state_line(clock: dict | None, now: datetime) -> str:
    """'3:12 · since 09:00', the menu's first line. Times that aren't today's
    have their weekday: '64:12 · since Fri 09:00'."""
    state = state_of(clock)
    if state == IDLE:
        return _("No shift running")

    def at(when: datetime) -> str:
        return f"{i18n.day_prefix(when, now)}{when:%H:%M}"

    worked, since = h_mm(worked_seconds(clock, now)), at(clock["start"])
    if state == PAUSED:
        return _("Paused {pause} · {worked} · since {time}", worked=worked, time=since,
                 pause=at(timer_module._from_epoch(clock["pauses"][-1][0])))
    return _("{worked} · since {time}", worked=worked, time=since)


def tooltip(clock: dict | None, now: datetime) -> str:
    if clock is None:
        return APP_NAME
    line = state_line(clock, now)
    full = f"{line} · {APP_NAME}"
    # the times matter more than the name
    return full if len(full) <= TIP_MAX else line[:TIP_MAX]


def menu_items(clock: dict | None, now: datetime) -> dict[str, str]:
    """{id: text} of the items shown now; the rest of MENU_IDS is hidden."""
    state = state_of(clock)
    items = {"state": state_line(clock, now)}
    if state == IDLE:
        items["start"] = _("Start shift")
    else:
        if state == PAUSED:
            items["resume"] = _("Resume")
        else:
            items["pause"] = _("Pause")
        items["stop"] = _("Stop and save")
    items["open"] = _("Open {app}", app=APP_NAME)
    items["quit"] = _("Quit")
    return items


def _other_day(iso, today: date) -> str:
    """'Thu 24 Dec · ' in front of a shift that isn't saved for *today*."""
    try:
        day = date.fromisoformat(iso)
    except (TypeError, ValueError):
        return ""
    return "" if day == today else f"{i18n.strftime(day, '%a %d %b')} · "


def result_note(name: str, result: dict, today: date | None = None) -> tuple[str, str] | None:
    """(title, text) of the notification after a menu click, or None when
    there's nothing to say. The Api has already told the page, and opened
    the window for what needs it."""
    status = result.get("status")
    entry = result.get("entry")
    if status == "saved" and entry:
        text = (_other_day(entry.get("date"), today or date.today())
                + f"{entry['time_in']}–{entry['time_out_display']}")
        if entry.get("minutes") is not None:
            text += f" · {format_duration(entry['minutes'])}"
        if entry.get("job_shift"):
            text += f" · {entry['job_shift']}"
        if result.get("ended_at_pause"):
            text += "\n" + _("It ended when the pause began.")
        if result.get("clock_change"):
            text += "\n" + (_("The clocks went back, so it goes by clock time.")
                            if result["clock_change"] < 0
                            else _("The clocks went forward, so it goes by clock time."))
        if result.get("overlap_warning"):
            text += "\n" + _("It overlaps another entry.")
        return _("Shift saved"), text
    if name == "stop" and status == "discarded":
        return _("Nothing saved"), result.get("message") or _("The shift was discarded.")
    if status == "error":
        error = result.get("error") or {}
        if error.get("code") in ("already_running", "not_running"):
            return None   # the menu was behind; the icon is right again by now
        # a balloon has no room for blank lines
        text = " ".join((error.get("message") or _("Something went wrong.")).split())
        return (_("Shift not saved") if name == "stop" else _("That didn't work")), text
    return None


# ── the icon itself (GUI thread only) ────────────────────────────

def _handler(func):
    """A Python error must not reach the message loop: .NET would end the app."""
    def wrapper(*args):
        try:
            func(*args)
        except Exception:
            storage.append_error_log("[tray] handler\n" + traceback.format_exc())
    return wrapper


class TrayIcon:
    def __init__(self, icon_path: str, get_clock, on_click, on_balloon_closed=None,
                 now=datetime.now):
        """*on_click(id)* gets "open", "start", "pause", "resume", "stop" or
        "quit" on the GUI thread, and must return at once, like
        *on_balloon_closed()*."""
        self._icon_path = icon_path
        self._get_clock = get_clock
        self._on_click = on_click
        self._on_balloon_closed = on_balloon_closed or (lambda: None)
        self._now = now
        self._notify = None
        self._menu = None
        self._items: dict = {}
        self._icons: dict = {}
        self._hicons: list[int] = []
        self._shown = (None, None)   # (state, tooltip) on screen now
        self._handlers: list = []    # .NET delegates' Python side, kept alive

    def create(self):
        """Raises when it can't be made; dispose() then clears what there is."""
        import clr
        clr.AddReference("System.Windows.Forms")
        clr.AddReference("System.Drawing")
        import System.Windows.Forms as WinForms

        self._load_icons()
        self._menu = self._build_menu(WinForms)
        self._notify = WinForms.NotifyIcon()
        clicked = self._keep(self._mouse_click)
        # the clock moves between the shell's ticks: right again on hover
        moved = self._keep(lambda *_args: self.update())
        balloon = self._keep(self._balloon_click)
        closed = self._keep(lambda *_args: self._on_balloon_closed())
        self._left = WinForms.MouseButtons.Left
        # a double click starts with a click, so this one covers both
        self._notify.MouseClick += clicked
        self._notify.MouseMove += moved
        self._notify.BalloonTipClicked += balloon
        self._notify.BalloonTipClosed += closed
        self._notify.ContextMenuStrip = self._menu
        self.update()
        self._notify.Visible = True

    def _keep(self, func):
        handler = _handler(func)
        self._handlers.append(handler)
        return handler

    def _mouse_click(self, _sender, e):
        if e.Button == self._left:
            self._on_click("open")

    def _balloon_click(self, *_):
        self._on_click("open")
        self._on_balloon_closed()

    # icons

    def _load_icons(self):
        from System.Windows.Forms import SystemInformation
        # not .NET's Icon(path): it reads the .ico's PNG frames as noise
        handle = win32.load_icon(self._icon_path, SystemInformation.SmallIconSize.Width)
        if not handle:
            raise OSError(f"could not load {self._icon_path}")
        base = self._icons[IDLE] = self._own(handle)
        for state, rgb in DOT.items():
            self._icons[state] = self._with_dot(base, rgb)

    def _own(self, handle: int):
        """Icon for an HICON. It doesn't free the handle, so dispose() does."""
        from System import Int64, IntPtr
        from System.Drawing import Icon
        self._hicons.append(handle)
        return Icon.FromHandle(IntPtr(Int64(handle)))

    def _with_dot(self, base, rgb):
        """The app's icon with a coloured dot in its corner."""
        from System.Drawing import Bitmap, Color, Graphics, SolidBrush
        from System.Drawing.Drawing2D import CompositingMode, SmoothingMode
        size = base.Width
        bitmap = Bitmap(size, size)
        try:
            dot = max(7, round(size * 0.5))
            ring = max(1, round(size / 16))
            at = size - dot
            g = Graphics.FromImage(bitmap)
            clear, fill = SolidBrush(Color.Transparent), SolidBrush(Color.FromArgb(*rgb))
            try:
                g.DrawIcon(base, 0, 0)
                g.SmoothingMode = SmoothingMode.AntiAlias
                # cut a ring out first, so the dot stands clear of the artwork
                g.CompositingMode = CompositingMode.SourceCopy
                g.FillEllipse(clear, at - ring, at - ring, dot + 2 * ring, dot + 2 * ring)
                g.CompositingMode = CompositingMode.SourceOver
                g.FillEllipse(fill, at, at, dot - 1, dot - 1)
            finally:
                clear.Dispose()
                fill.Dispose()
                g.Dispose()
            handle = bitmap.GetHicon().ToInt64()
        finally:
            bitmap.Dispose()
        return self._own(handle)

    # menu

    def _build_menu(self, WinForms):
        menu = WinForms.ContextMenuStrip()
        menu.ShowImageMargin = False
        for item_id in MENU_IDS:
            if item_id is None:
                menu.Items.Add(WinForms.ToolStripSeparator())
                continue
            item = WinForms.ToolStripMenuItem(item_id)
            if item_id == "state":
                item.Enabled = False
            else:
                item.Click += self._keep(lambda *_args, i=item_id: self._on_click(i))
            menu.Items.Add(item)
            self._items[item_id] = item
        menu.Opening += self._keep(lambda *_args: self._fill_menu())
        return menu

    def _fill_menu(self):
        shown = menu_items(self._get_clock(), self._now())
        for item_id, item in self._items.items():
            item.Visible = item_id in shown
            if item_id in shown:
                item.Text = shown[item_id]

    # what the shell calls

    def update(self):
        """Icon and tooltip for the clock as it is now."""
        if self._notify is None:
            return
        clock = self._get_clock()
        state, tip = state_of(clock), tooltip(clock, self._now())
        if state != self._shown[0]:
            self._notify.Icon = self._icons[state]
        if tip != self._shown[1]:
            self._notify.Text = tip
        self._shown = (state, tip)

    def balloon(self, title: str, text: str):
        if self._notify is None:
            return
        from System.Windows.Forms import ToolTipIcon
        # an empty text throws
        self._notify.ShowBalloonTip(BALLOON_MS, title[:BALLOON_TITLE_MAX],
                                    text[:BALLOON_TEXT_MAX] or " ",
                                    getattr(ToolTipIcon, "None"))

    def dispose(self):
        """Safe to call twice, and after a create() that failed halfway."""
        notify, self._notify = self._notify, None
        menu, self._menu = self._menu, None
        icons, self._icons = self._icons, {}
        hicons, self._hicons = self._hicons, []
        self._items = {}
        if notify is not None:
            self._quietly(lambda: setattr(notify, "Visible", False))  # or a ghost stays
            self._quietly(notify.Dispose)
        if menu is not None:
            self._quietly(menu.Dispose)
        for icon in icons.values():
            self._quietly(icon.Dispose)
        for handle in hicons:
            win32.destroy_icon(handle)
        self._handlers = []

    @staticmethod
    def _quietly(func):
        try:
            func()
        except Exception:
            storage.append_error_log("[tray] dispose\n" + traceback.format_exc())
