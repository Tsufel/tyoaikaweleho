"""The js_api object (window.pywebview.api). A thin layer over ShiftController
that adds native dialogs, window plumbing and events (docs/V2_UI_API.md §5).

pywebview exposes every public attribute it finds, and recurses into public
non-callable ones, so everything that is not an API method is _-prefixed."""

import functools
import os
import platform
import subprocess
import sys
import threading
import traceback
from datetime import datetime

import storage
from i18n import N_, _
from version import __version__
from webapp import results as R
from webapp.controller import ShiftController

# no *.xls: openpyxl can't read the old binary format
# pywebview only takes letters, digits and spaces before the (
_EXCEL_TYPES = (N_("Excel workbooks (*.xlsx;*.xlsm)"), N_("All files (*.*)"))
_EXPORT_TYPES = (N_("Excel workbook (*.xlsx)"),)
_CSV_TYPES = (N_("CSV for Excel (*.csv)"),)
_TEXT_TYPES = (N_("Text file (*.txt)"),)
_IMAGE_TYPES = (N_("Image files (*.png;*.jpg;*.jpeg;*.bmp;*.tiff;*.tif;*.webp)"),
                N_("All files (*.*)"))
_DIALOG_OPEN = 10
_DIALOG_SAVE = 30
_CLIENT_ERROR_MAX = 8000


def _guarded(func):
    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        try:
            # one API call parses data.json once (storage.read_cache)
            with storage.read_cache():
                return func(self, *args, **kwargs)
        except Exception as exc:
            storage.append_error_log(f"[api] {func.__name__}\n{traceback.format_exc()}")
            return R.error("internal", _("Unexpected error: {error}", error=exc))
    return wrapper


class _NullShell:
    """Stands in for the window shell (webapp.app) in tests."""
    window = None

    def reveal(self):
        pass

    def save_placement(self):
        pass

    def apply_theme(self, appearance: str, dark: bool):
        pass

    def set_close_guard(self, enabled: bool):
        pass

    def close_ack(self):
        pass

    def quit(self):
        pass

    def open_window(self):
        pass

    def notify(self, title: str, text: str):
        pass

    def request_quit(self):
        pass

    def prefs_changed(self, ui_prefs: dict):
        pass


class Api:
    def __init__(self, controller: ShiftController | None = None, bus=None,
                 shell=None, version: str = __version__,
                 frozen: bool | None = None, dev: bool = False):
        self._c = controller or ShiftController()
        self._bus = bus
        self._shell = shell or _NullShell()
        self._version = version
        self._frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)
        self._dev = bool(dev)
        self._dialog_lock = threading.Lock()
        self._last_dir: str | None = None
        self._error_log_copy: str | None = None

    def _emit(self, name: str, payload=None):
        if self._bus is not None:
            self._bus.emit(name, payload)

    # ── native dialogs (never under the controller lock) ─────────

    def _dialog_dir(self) -> str:
        if self._last_dir and os.path.isdir(self._last_dir):
            return self._last_dir
        docs = os.path.join(os.path.expanduser("~"), "Documents")
        return docs if os.path.isdir(docs) else os.path.expanduser("~")

    def _dialog(self, kind: int, file_types, multiple: bool = False,
                save_filename: str = "") -> list[str]:
        window = self._shell.window
        if window is None:
            return []
        with self._dialog_lock:
            picked = window.create_file_dialog(kind, self._dialog_dir(), multiple,
                                               save_filename,
                                               tuple(_(t) for t in file_types))
        if not picked:
            return []
        if isinstance(picked, str):
            picked = [picked]
        paths = [str(p) for p in picked if p]
        if paths:
            self._last_dir = os.path.dirname(paths[0])
        return paths

    # ── app / lifecycle ──────────────────────────────────────────

    @_guarded
    def bootstrap(self):
        return self._c.bootstrap(self._version, self._frozen, self._dev)

    @_guarded
    def frontend_ready(self):
        self._shell.reveal()
        return R.ok()

    @_guarded
    def set_close_guard(self, enabled):
        self._shell.set_close_guard(bool(enabled))
        return R.ok()

    @_guarded
    def close_ack(self):
        self._shell.close_ack()
        return R.ok()

    @_guarded
    def open_window(self):
        self._shell.open_window()
        return R.ok()

    @_guarded
    def close_app(self, confirm=None):
        result = self._c.close_app(confirm)
        if result.get("quit"):
            if "timer" in result:
                self._emit("timer:changed", result["timer"])
            self._shell.save_placement()
            self._shell.quit()
        return result

    @_guarded
    def set_theme(self, appearance, dark):
        if appearance not in ("System", "Light", "Dark"):
            return R.invalid("appearance", _("Unknown appearance mode."))
        self._shell.apply_theme(appearance, bool(dark))
        return R.ok()

    @_guarded
    def log_client_error(self, message, stack=None):
        text = str(message or "")[:_CLIENT_ERROR_MAX]
        if stack:
            text += "\n" + str(stack)[:_CLIENT_ERROR_MAX]
        storage.append_error_log(f"[frontend] {text}")
        return R.ok()

    @_guarded
    def open_shifts_file(self):
        path = self._c.ensure_shifts_file()
        try:
            os.startfile(path)
        except OSError as exc:
            return R.error("internal", _("Could not open:\n{path}\n\n{error}", path=path, error=exc))
        return R.ok()

    # ── timer ────────────────────────────────────────────────────

    @_guarded
    def get_timer(self):
        return self._c.get_timer()

    @_guarded
    def timer_start(self, mode, time=None, job_shift=None, confirm=None):
        return self._c.timer_start(mode, time, job_shift, confirm)

    @_guarded
    def timer_stop(self, source="button", confirm=None):
        return self._c.timer_stop(source or "button", confirm)

    @_guarded
    def timer_pause(self):
        return self._c.timer_pause()

    @_guarded
    def timer_resume(self):
        return self._c.timer_resume()

    @_guarded
    def _tray_action(self, name: str) -> dict:
        """What the tray menu does: "start", "pause", "resume" or "stop". The
        page didn't ask, so it's told by events; whatever needs an answer or
        went wrong brings the window up. Returns the controller's result, for
        the tray's notification. On a worker thread, never the GUI's."""
        if name == "start":
            result = self.timer_start("now")
        elif name == "pause":
            result = self.timer_pause()
        elif name == "resume":
            result = self.timer_resume()
        elif name == "stop":
            result = self.timer_stop("tray")
        else:
            return R.invalid("action", _("Unknown tray action."))
        if result["status"] == "needs_confirm":
            # the page runs its normal STOP, which asks the question
            self._shell.open_window()
            self._emit("timer:stop-requested", {})
            return result
        code = (result.get("error") or {}).get("code")
        if code in ("save_failed", "recovery_pending", "internal"):
            self._shell.open_window()
        self._emit("timer:changed", result.get("timer") or self._c.timer_state())
        if result["status"] == "saved":
            self._emit("data:changed", {"reason": "timer"})
        return result

    @_guarded
    def timer_discard(self, confirm=None):
        return self._c.timer_discard(confirm)

    # get_recovery: re-offer recovery without re-running bootstrap
    @_guarded
    def get_recovery(self):
        return self._c.get_recovery()

    # running shift: stop at a past time, fix the start or job

    @_guarded
    def timer_stop_at(self, end, confirm=None):
        return self._c.timer_stop_at(end, confirm)

    @_guarded
    def timer_adjust(self, start_iso, time=None, job_shift=None, confirm=None):
        return self._c.timer_adjust(start_iso, time, job_shift, confirm)

    @_guarded
    def recovery_resolve(self, action, end=None, confirm=None):
        result = self._c.recovery_resolve(action, end, confirm)
        if result.get("status") == "saved":
            self._emit("data:changed", {"reason": "recovery"})
        return result

    # ── entries ──────────────────────────────────────────────────

    @_guarded
    def list_month(self, year, month):
        return self._c.list_month(year, month)

    @_guarded
    def get_entry(self, id):
        return self._c.get_entry(id)

    @_guarded
    def save_entry(self, draft, confirm=None):
        return self._c.save_entry(draft, confirm)

    @_guarded
    def update_entry_field(self, id, field, value, confirm=None):
        return self._c.update_entry_field(id, field, value, confirm)

    @_guarded
    def delete_entry(self, id, confirm=None):
        return self._c.delete_entry(id, confirm)

    @_guarded
    def restore_entry(self, entry):
        result = self._c.restore_entry(entry)
        if result.get("ok"):
            self._emit("data:changed", {"reason": "restore"})
        return result

    @_guarded
    def revert_entry(self, entry, token):
        result = self._c.revert_entry(entry, token)
        if result.get("ok"):
            self._emit("data:changed", {"reason": "restore"})
        return result

    # ── shifts & settings ────────────────────────────────────────

    @_guarded
    def get_settings(self):
        return self._c.get_settings()

    @_guarded
    def save_settings(self, draft):
        return self._prefs_changed(self._c.save_settings(draft))

    @_guarded
    def save_ui_prefs(self, prefs):
        return self._prefs_changed(self._c.save_ui_prefs(prefs))

    def _prefs_changed(self, result: dict) -> dict:
        """Tell the shell once settings are saved (the tray icon comes and
        goes with them). They are saved by then, whatever happens here."""
        if result.get("status") == "saved" and "settings" in result:
            try:
                self._shell.prefs_changed(result["settings"]["ui_prefs"])
            except Exception:  # noqa: BLE001 - see the docstring
                storage.append_error_log(f"[prefs_changed]\n{traceback.format_exc()}")
        return result

    @_guarded
    def set_autostart(self, on):
        return self._c.set_autostart(on)

    @_guarded
    def add_job_shift(self, name):
        result = self._c.add_job_shift(name)
        if result.get("added"):
            self._emit("data:changed", {"reason": "shifts"})
        return result

    @_guarded
    def get_job_shifts(self):
        return self._c.get_job_shifts()

    @_guarded
    def rename_job_shift(self, name, new_name, confirm=None):
        return self._shifts_changed(self._c.rename_job_shift(name, new_name, confirm))

    @_guarded
    def set_job_shift_hidden(self, name, hidden):
        return self._shifts_changed(self._c.set_job_shift_hidden(name, hidden))

    @_guarded
    def set_default_job_shift(self, name):
        return self._shifts_changed(self._c.set_default_job_shift(name))

    @_guarded
    def reorder_job_shifts(self, names):
        return self._shifts_changed(self._c.reorder_job_shifts(names))

    def _shifts_changed(self, result: dict) -> dict:
        """The running shift's name and the default may have changed too. A
        failed write can come after data.json was saved: the page rereads."""
        if (result.get("status") == "saved"
                or (result.get("error") or {}).get("code") == "save_failed"):
            self._emit("data:changed", {"reason": "shifts"})
            self._emit("timer:changed", self._c.timer_state())
        return result

    # ── your data: folder, backups, restore (Settings → Your data) ──

    @_guarded
    def open_data_folder(self):
        path = storage.DATA_DIR
        try:
            os.startfile(path)
        except OSError as exc:
            return R.error("internal", _("Could not open:\n{path}\n\n{error}", path=path, error=exc))
        return R.ok()

    # error log (Settings → Your data): save a copy to send, or show it

    @_guarded
    def get_error_log_info(self):
        return R.ok(path=storage.ERROR_LOG, **storage.error_log_info())

    def _error_log_report(self) -> str:
        """The copy the user sends: app version, Windows and WebView2, then the log."""
        try:
            from webapp.win32 import webview2_version
            webview2 = webview2_version() or "not found"
        except Exception:  # never let the header stop the copy
            webview2 = "unknown"
        text = storage.read_error_log()
        info = storage.error_log_info(text)
        build = "dev" if self._dev else ("installed" if self._frozen else "from source")
        header = [
            "Weleho error log",
            f"Saved:    {datetime.now().isoformat(sep=' ', timespec='seconds')}",
            f"Version:  {self._version} ({build})",
            f"Windows:  {platform.platform()}",
            f"WebView2: {webview2}",
            f"Entries:  {info['entries']}",
            "=" * 60,
            "",
        ]
        body = text.rstrip() if text.strip() else "No errors have been logged."
        return "\n".join(header) + body + "\n"

    @_guarded
    def save_error_log(self):
        name = f"Weleho error log {datetime.now():%Y-%m-%d}.txt"
        picked = self._dialog(_DIALOG_SAVE, _TEXT_TYPES, save_filename=name)
        if not picked:
            return R.cancelled()
        path = picked[0]
        if not path.lower().endswith(".txt"):
            path += ".txt"
        report = self._error_log_report()
        try:
            with open(path, "w", encoding="utf-8", newline="\r\n") as f:
                f.write(report)
        except OSError as exc:
            return R.error("save_failed", _("Could not save the error log:\n{path}\n\n{error}",
                                            path=path, error=exc))
        self._error_log_copy = path
        return R.saved(path=path, **storage.error_log_info())

    @_guarded
    def reveal_error_log(self, copy=False):
        """Explorer with error.log selected (the data folder when there is no
        log yet), or with the copy save_error_log last made when *copy*."""
        if copy:
            path = self._error_log_copy
            if not path:
                return R.error("not_found", _("No copy of the error log has been saved yet."))
        else:
            path = storage.ERROR_LOG
        path = os.path.normpath(path)
        folder = os.path.dirname(path)
        try:
            if os.path.isfile(path):
                subprocess.Popen(f'explorer /select,"{path}"')
            elif os.path.isdir(folder):
                os.startfile(folder)
            else:
                return R.error("not_found", _("The folder is gone:\n{folder}", folder=folder))
        except OSError as exc:
            return R.error("internal", _("Could not open the folder:\n\n{error}", error=exc))
        return R.ok()

    @_guarded
    def list_backups(self):
        return self._c.list_backups()

    @_guarded
    def backup_now(self):
        return self._c.backup_now()

    @_guarded
    def restore_backup(self, name, confirm=None):
        result = self._prefs_changed(self._c.restore_backup(name, confirm))
        if result.get("status") == "saved":
            self._emit("data:changed", {"reason": "restore_backup"})
            if "timer" in result:
                self._emit("timer:changed", result["timer"])
        return result

    # ── time off and time balance ────────────────────────────────

    @_guarded
    def list_absences(self):
        return self._c.list_absences()

    @_guarded
    def save_absence(self, draft):
        return self._absences_changed(self._c.save_absence(draft))

    @_guarded
    def delete_absence(self, absence_id):
        return self._absences_changed(self._c.delete_absence(absence_id))

    @_guarded
    def restore_absence(self, absence):
        return self._absences_changed(self._c.restore_absence(absence))

    def _absences_changed(self, result: dict) -> dict:
        """Today's time off is part of the timer state."""
        if result.get("ok"):
            self._emit("data:changed", {"reason": "absence"})
            self._emit("timer:changed", self._c.timer_state())
        return result

    @_guarded
    def get_balance(self):
        return self._c.get_balance()

    @_guarded
    def get_stats(self, start_iso, end_iso, granularity="day"):
        return self._c.get_stats(start_iso, end_iso, granularity or "day")

    @_guarded
    def get_stats_span(self):
        return self._c.get_stats_span()

    @_guarded
    def get_achievements(self):
        return self._c.get_achievements()

    @_guarded
    def ack_achievements(self, ids):
        return self._c.ack_achievements(ids)

    @_guarded
    def get_pet_stats(self):
        return self._c.get_pet_stats()

    # Personal records (Hall of fame)
    @_guarded
    def get_records(self):
        return self._c.get_records()

    # ── import / export / OCR ────────────────────────────────────

    @_guarded
    def export_month(self, year, month):
        try:
            name = self._c.export_filename(year, month)
        except (TypeError, ValueError):
            return R.invalid("month", _("Not a valid month."))
        picked = self._dialog(_DIALOG_SAVE, _EXPORT_TYPES, save_filename=name)
        if not picked:
            return R.cancelled()
        path = picked[0]
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        return self._c.export_month(year, month, path)

    # export a date range (CSV or Simple workbook)
    @_guarded
    def export_range(self, start, end, kind="xlsx"):
        kind = kind or "xlsx"
        name = self._c.export_range_filename(start, end, kind)
        if name is None:  # bad range or kind: no dialog, just the invalid result
            return self._c.export_range(start, end, kind, None)
        types = _CSV_TYPES if kind == "csv" else _EXPORT_TYPES
        picked = self._dialog(_DIALOG_SAVE, types, save_filename=name)
        if not picked:
            return R.cancelled()
        path = picked[0]
        if not path.lower().endswith("." + kind):
            path += "." + kind
        return self._c.export_range(start, end, kind, path)

    @_guarded
    def reveal_export(self):
        """Explorer with the last exported file selected (its folder when
        the file has since been moved or deleted)."""
        path = self._c.last_export()
        if not path:
            return R.error("not_found", _("Nothing has been exported yet."))
        path = os.path.normpath(path)
        try:
            if os.path.isfile(path):
                # one string: explorer wants /select,"path" exactly
                subprocess.Popen(f'explorer /select,"{path}"')
            elif os.path.isdir(os.path.dirname(path)):
                os.startfile(os.path.dirname(path))
            else:
                return R.error("not_found", _("The folder is gone:\n{folder}",
                                               folder=os.path.dirname(path)))
        except OSError as exc:
            return R.error("internal", _("Could not open the folder:\n\n{error}", error=exc))
        return R.ok()

    @_guarded
    def import_excel(self):
        paths = self._dialog(_DIALOG_OPEN, _EXCEL_TYPES, multiple=True)
        result = self._c.import_excel(paths)
        if result.get("ok") and result.get("imported"):
            self._emit("data:changed", {"reason": "import"})
        return result

    @_guarded
    def undo_import(self, token):
        result = self._c.undo_import(token)
        if result.get("ok"):
            self._emit("data:changed", {"reason": "restore"})
        return result

    @_guarded
    def ocr_pick_and_extract(self):
        status = self._c.dlc_status()
        if not status.get("ocr_available"):
            return R.error("dlc_unavailable", _("The Image OCR DLC is not installed."))
        paths = self._dialog(_DIALOG_OPEN, _IMAGE_TYPES, multiple=True)
        return self._c.ocr_extract(paths)

    @_guarded
    def ocr_save(self, rows):
        result = self._c.ocr_save(rows)
        if result.get("ok") and result.get("status") != "cancelled":
            self._emit("data:changed", {"reason": "ocr"})
        return result

    # ── updates & DLC ────────────────────────────────────────────

    @_guarded
    def check_updates(self):
        result = self._c.check_updates(self._version)
        app = result.get("app") or {}
        if result.get("ok") and app.get("available"):
            self._emit("update:available", {"version": app.get("latest"),
                                            "current": self._version})
        return result

    @_guarded
    def open_download_page(self):
        """Releases page in the browser: the way out when an in-app update
        can't connect. Fixed URL, nothing comes from the page."""
        import updater
        url = updater.download_page_url()
        try:
            os.startfile(url)
        except OSError as exc:
            return R.error("internal", _("Could not open:\n{path}\n\n{error}", path=url, error=exc))
        return R.ok()

    @_guarded
    def install_update(self):
        pending = self._c.pending_update
        if self._frozen and pending is not None:
            self._shell.save_placement()
            self._emit("update:installing", {"version": pending[0]})
        result = self._c.install_update(self._frozen, self._version)
        if not result.get("ok") and result.get("error", {}).get("code") == "update_failed":
            self._emit("update:failed", {"message": result.get("message", "")})
        return result

    @_guarded
    def get_dlc_status(self):
        return self._c.get_dlc_status()

    @_guarded
    def dlc_install(self):
        result = self._c.dlc_install()
        if "dlc" in result:
            self._emit("dlc:status", result["dlc"])
        return result

    @_guarded
    def dlc_remove(self, confirm=None):
        result = self._c.dlc_remove(confirm)
        if result.get("status") != "needs_confirm" and "dlc" in result:
            self._emit("dlc:status", result["dlc"])
        return result

    # ── startup background checks (called by webapp.app) ─────────

    # how often the re-check thread wakes to see whether a daily check is due
    _RECHECK_POLL_SECONDS = 15 * 60

    def _on_update_found(self, version, url, sha_url=None):
        previous = self._c.pending_update
        self._c.remember_update(version, url, sha_url)
        # a daily re-check finding the version already announced stays quiet
        if previous is None or previous[0] != version:
            self._emit("update:available", {"version": version, "current": self._version})

    def _recheck_updates_if_due(self, now: float | None = None) -> bool:
        """Run the background app-update check again when the last one is
        24 h old and no update is being installed. True when it started."""
        import updater
        if not self._c.claim_auto_update_check(now):
            return False
        updater.check_for_update(self._version, self._on_update_found)
        return True

    def _start_update_rechecks(self):
        """While the app stays open, re-check for updates once a day."""
        if getattr(self, "_recheck_thread", None) is not None:
            return

        def loop():
            while not self._recheck_stop.wait(self._RECHECK_POLL_SECONDS):
                try:
                    self._recheck_updates_if_due()
                except Exception:
                    storage.append_error_log("[api] update re-check\n"
                                             + traceback.format_exc())

        self._recheck_stop = threading.Event()
        self._recheck_thread = threading.Thread(target=loop, daemon=True,
                                                name="update-recheck")
        self._recheck_thread.start()

    def _start_background_checks(self):
        import updater
        from services import dlc

        self._c.note_update_check()
        updater.check_for_update(self._version, self._on_update_found)
        self._start_update_rechecks()
        try:
            st = dlc.load_status()
        except Exception:
            return
        if st.get("state") != "ok" or not dlc.managed():
            return

        def on_dlc(version):
            self._c.dlc_update_version = version
            self._emit("dlc:update", {"version": version})
            try:
                self._emit("dlc:status", self._c.dlc_status())
            except Exception:
                storage.append_error_log("[api] dlc status\n" + traceback.format_exc())

        updater.check_for_dlc_update(st.get("version") or "0.0.0", on_dlc)
