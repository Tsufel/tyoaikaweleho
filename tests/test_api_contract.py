"""Contract tests for webapp.api.Api — the js_api object pywebview exposes.
Uses a fake window; no pywebview window is created and no real data is
touched (tmp_storage/tmp_timer)."""
import inspect
import json
import os
import re
from datetime import datetime

import pytest

import storage
from services import dlc
from timer import WorkTimer
from webapp import controller
from webapp.api import Api
from webapp.controller import ShiftController
from webapp.events import CHANNEL, EventBus

TYPES_TS = os.path.join(os.path.dirname(__file__), "..", "frontend", "src", "lib",
                        "api", "types.ts")


class FakeWindow:
    def __init__(self):
        self.dialogs: list = []
        self.dialog_calls: list = []
        self.scripts: list[str] = []

    def create_file_dialog(self, dialog_type, directory="", allow_multiple=False,
                           save_filename="", file_types=()):
        self.dialog_calls.append((dialog_type, directory, allow_multiple,
                                  save_filename, tuple(file_types)))
        return self.dialogs.pop(0) if self.dialogs else None

    def evaluate_js(self, script):
        self.scripts.append(script)


class FakeShell:
    def __init__(self, window):
        self.window = window
        self.calls: list = []

    def reveal(self):
        self.calls.append("reveal")

    def save_placement(self):
        self.calls.append("save_placement")

    def apply_theme(self, appearance, dark):
        self.calls.append(("theme", appearance, dark))

    def set_close_guard(self, enabled):
        self.calls.append(("guard", enabled))

    def close_ack(self):
        self.calls.append("close_ack")

    def quit(self):
        self.calls.append("quit")

    def open_window(self):
        self.calls.append("open_window")

    def notify(self, title, text):
        self.calls.append(("notify", title, text))

    def request_quit(self):
        self.calls.append("request_quit")

    def prefs_changed(self, ui_prefs):
        self.calls.append(("prefs", ui_prefs))


class FakeAutostart:
    """webapp.autostart without the registry."""
    def __init__(self):
        self.on = False

    def available(self):
        return True

    def is_on(self):
        return self.on

    def set_on(self, on):
        self.on = on


class RecordingBus:
    def __init__(self):
        self.events: list = []

    def emit(self, name, payload=None):
        json.dumps(payload, allow_nan=False)
        self.events.append((name, payload))


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture()
def offline(monkeypatch):
    """No network, no DLC file changes, no shell launches."""
    import updater
    monkeypatch.setattr(updater, "fetch_latest_release", lambda *a, **k: None)
    monkeypatch.setattr(updater, "fetch_latest_dlc_version", lambda *a, **k: "0.0.0")
    monkeypatch.setattr(updater, "apply_update",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(dlc, "managed", lambda: True)
    monkeypatch.setattr(dlc, "install", lambda *a, **k: True)
    monkeypatch.setattr(dlc, "remove", lambda *a, **k: None)
    monkeypatch.setattr(dlc, "reload", lambda *a, **k: {})
    monkeypatch.setattr(os, "startfile", lambda *a, **k: None, raising=False)
    autostart = FakeAutostart()
    monkeypatch.setattr(controller, "_autostart_module", lambda: autostart)


@pytest.fixture()
def rig(tmp_storage, tmp_timer, offline):
    window = FakeWindow()
    shell = FakeShell(window)
    bus = RecordingBus()
    clock = Clock(datetime(2026, 9, 23, 10, 0, 0))
    ctrl = ShiftController(timer=WorkTimer(), clock=clock)
    api = Api(ctrl, bus, shell, version="2.0.0", frozen=False, dev=True)
    return api, window, shell, bus, tmp_storage


def _public(api):
    return {n: getattr(api, n) for n in dir(api) if not n.startswith("_")}


def _contract_methods() -> set[str]:
    with open(TYPES_TS, encoding="utf-8") as f:
        src = f.read()
    m = re.search(r"export interface Api \{(.*?)\n\}", src, re.S)
    assert m, "Api interface not found in types.ts"
    return set(re.findall(r"^\s+(\w+)\(", m.group(1), re.M))


def _check(result):
    assert isinstance(result, dict), result
    json.dumps(result, allow_nan=False)
    assert isinstance(result.get("ok"), bool)
    assert isinstance(result.get("status"), str)
    return result


def test_public_attributes_are_all_callable(rig):
    api = rig[0]
    public = _public(api)
    assert public
    for name, attr in public.items():
        assert callable(attr), f"public non-callable attribute: {name}"
        assert inspect.ismethod(attr), f"{name} is not a bound method"


@pytest.mark.skipif(not os.path.isfile(TYPES_TS), reason="frontend not present")
def test_public_methods_match_types_ts(rig):
    assert set(_public(rig[0])) == _contract_methods()


def test_main_args():
    import main
    assert main._parse_args(["--dev"]).dev == main.DEV_URL
    assert main._parse_args(["--dev", "http://localhost:5174/"]).dev == "http://localhost:5174/"
    a = main._parse_args(["--smoke-test"])
    assert a.smoke_test and a.dev is None
    assert not hasattr(a, "legacy")
    assert main.DATA_DIR_ENV == storage.DATA_DIR_ENV


def test_every_method_returns_json(rig):
    api, window, shell, bus, tmp = rig
    calls = [
        ("bootstrap", ()), ("frontend_ready", ()), ("set_close_guard", (True,)), ("close_ack", ()),
        ("open_window", ()),
        ("set_theme", ("Dark", True)), ("set_theme", ("Nope", True)),
        ("log_client_error", ("boom", "at x")), ("open_shifts_file", ()),
        ("get_timer", ()), ("timer_start", ("now", None, None, None)),
        ("timer_stop", ("button", None)), ("timer_discard", (None,)),
        ("get_recovery", ()), ("recovery_resolve", ("discard", None, None)),
        ("timer_stop_at", ("17:00", None)), ("timer_pause", ()), ("timer_resume", ()),
        ("timer_adjust", ("2026-09-23T09:00:00", "09:00", None, None)),
        ("list_month", (2026, 9)), ("get_entry", ("missing",)),
        ("save_entry", ({"date": "2026-09-01", "time_in": "08:00", "time_out": "16:00",
                         "job_shift": "Sales"}, None)),
        ("update_entry_field", ("missing", "time_in", "09:00", None)),
        ("delete_entry", ("missing", None)), ("restore_entry", ({"bad": 1},)),
        ("revert_entry", ({"bad": 1}, "x")),
        ("get_settings", ()), ("save_settings", ({},)), ("save_ui_prefs", ({"lulz": True},)),
        ("set_autostart", (True,)), ("add_job_shift", ("Night",)),
        ("get_job_shifts", ()), ("rename_job_shift", ("Support", "Help desk", None)),
        ("set_job_shift_hidden", ("Night", True)), ("reorder_job_shifts", ([],)),
        ("set_default_job_shift", ("Help desk",)),
        ("open_data_folder", ()), ("list_backups", ()), ("backup_now", ()),
        ("restore_backup", ("nope", None)),
        # error log; reveal_error_log(True) before any copy is not_found (no Explorer)
        ("get_error_log_info", ()), ("save_error_log", ()), ("reveal_error_log", (True,)),
        ("get_stats", ("2026-09-01", "2026-09-30", "day")), ("get_stats_span", ()),
        ("get_achievements", ()), ("ack_achievements", (["first_shift"],)),
        ("ack_achievements", (["nope"],)), ("get_pet_stats", ()), ("get_records", ()),
        ("list_absences", ()), ("get_balance", ()), ("delete_absence", ("missing",)),
        ("save_absence", ({"from": "5.7.2027", "to": "", "kind": "holiday", "note": ""},)),
        ("restore_absence", ({"id": "x"},)),
        ("export_month", (2026, 9)), ("reveal_export", ()), ("import_excel", ()), ("ocr_pick_and_extract", ()),
        ("undo_import", ("x",)),
        ("ocr_save", ([],)), ("check_updates", ()), ("open_download_page", ()),
        ("install_update", ()),
        ("get_dlc_status", ()), ("dlc_install", ()), ("dlc_remove", (None,)),
        ("close_app", (None,)),
        # export a date range
        ("export_range", ("2026-09-01", "2026-09-30", "csv")),
    ]
    called = set()
    for name, args in calls:
        _check(getattr(api, name)(*args))
        called.add(name)
    assert called == set(_public(api))
    for _name, payload in bus.events:
        json.dumps(payload, allow_nan=False)


def test_js_undefined_args_arrive_as_none(rig):
    api = rig[0]
    _check(api.timer_stop(None, None))
    _check(api.get_stats("2026-09-01", "2026-09-30", None))


def test_guarded_logs_and_returns_internal_error(rig, monkeypatch):
    api, *_rest, tmp = rig
    monkeypatch.setattr(api._c, "list_month", lambda *a: 1 / 0)
    res = _check(api.list_month(2026, 9))
    assert res["ok"] is False and res["status"] == "error"
    assert res["error"]["code"] == "internal"
    assert res["message"]
    with open(storage.ERROR_LOG, encoding="utf-8") as f:
        assert "ZeroDivisionError" in f.read()


def test_wrong_arity_is_guarded(rig):
    res = _check(rig[0].list_month(2026))
    assert res["error"]["code"] == "internal"


def test_frontend_ready_reveals(rig):
    api, _w, shell, *_ = rig
    _check(api.frontend_ready())
    assert shell.calls == ["reveal"]


def test_close_app_idle_quits_after_saving_placement(rig):
    api, _w, shell, *_ = rig
    res = _check(api.close_app())
    assert res["quit"] is True
    assert shell.calls == ["save_placement", "quit"]


def test_close_app_running_needs_confirm_and_does_not_quit(rig):
    api, _w, shell, *_ = rig
    _check(api.timer_start("now"))
    res = _check(api.close_app())
    assert res["status"] == "needs_confirm"
    assert "quit" not in shell.calls


def test_export_appends_xlsx_and_saves(rig):
    api, window, _s, _b, tmp = rig
    target = tmp / "out"
    window.dialogs.append((str(target),))
    res = _check(api.export_month(2026, 9))
    assert res["status"] == "saved"
    assert res["path"].endswith("out.xlsx")
    assert os.path.isfile(res["path"])
    kind, _dir, multiple, name, types = window.dialog_calls[0]
    assert kind == 30 and not multiple
    assert name == "Hours September 2026.xlsx"


@pytest.mark.parametrize("kind, types", [("csv", ("CSV for Excel (*.csv)",)),
                                         ("xlsx", ("Excel workbook (*.xlsx)",))])
def test_export_range_names_the_file_and_adds_the_extension(rig, kind, types):
    api, window, _s, _b, tmp = rig
    window.dialogs.append((str(tmp / "year"),))
    res = _check(api.export_range("2026-01-01", "2026-12-31", kind))
    assert res["status"] == "saved"
    assert res["path"].endswith(f"year.{kind}")
    assert os.path.isfile(res["path"])
    dkind, _dir, multiple, name, dtypes = window.dialog_calls[0]
    assert dkind == 30 and not multiple
    assert name == f"Hours 1.1.–31.12.2026.{kind}"
    assert dtypes == types
    # Show in folder finds it
    assert api._c.last_export() == res["path"]


def test_export_range_rejects_a_bad_range_without_a_dialog(rig):
    api, window, *_ = rig
    assert _check(api.export_range("2026-02-01", "2026-01-01", "csv"))["status"] == "invalid"
    assert _check(api.export_range("nope", "2026-01-01", "csv"))["status"] == "invalid"
    res = _check(api.export_range("2026-01-01", "2026-01-31", "pdf"))
    assert res["status"] == "invalid" and res["field"] == "kind"
    assert window.dialog_calls == []
    assert _check(api.export_range("2026-01-01", "2026-01-31", "csv"))["status"] == "cancelled"


def test_reveal_export_before_any_export(rig):
    res = _check(rig[0].reveal_export())
    assert res["error"]["code"] == "not_found"


def test_reveal_export_selects_the_file(rig, monkeypatch):
    import subprocess
    api, window, _s, _b, tmp = rig
    launched = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, *a, **k: launched.append(cmd))
    window.dialogs.append((str(tmp / "out"),))
    path = _check(api.export_month(2026, 9))["path"]
    assert _check(api.reveal_export())["ok"]
    assert launched == [f'explorer /select,"{os.path.normpath(path)}"']


def test_reveal_export_opens_the_folder_when_the_file_is_gone(rig, monkeypatch):
    api, window, _s, _b, tmp = rig
    opened = []
    monkeypatch.setattr(os, "startfile", opened.append, raising=False)
    window.dialogs.append((str(tmp / "out"),))
    path = _check(api.export_month(2026, 9))["path"]
    os.remove(path)
    assert _check(api.reveal_export())["ok"]
    assert opened == [os.path.dirname(os.path.normpath(path))]


def test_reveal_export_folder_gone(rig, monkeypatch):
    api, window, _s, _b, tmp = rig
    sub = tmp / "sub"
    sub.mkdir()
    window.dialogs.append((str(sub / "out"),))
    path = _check(api.export_month(2026, 9))["path"]
    os.remove(path)
    sub.rmdir()
    assert _check(api.reveal_export())["error"]["code"] == "not_found"


def test_dialog_cancel_is_cancelled(rig):
    api, window, *_ = rig
    assert _check(api.export_month(2026, 9))["status"] == "cancelled"
    assert _check(api.import_excel())["status"] == "cancelled"
    assert window.dialog_calls[1][2] is True      # import allows multiple


def test_export_bad_month_is_invalid_without_a_dialog(rig):
    api, window, *_ = rig
    r = _check(api.export_month(2026, 13))
    assert r["status"] == "invalid" and r["field"] == "month"
    assert window.dialog_calls == []


def test_file_types_are_valid_for_pywebview(rig):
    util = pytest.importorskip("webview.util")
    from webapp import api as api_mod
    for ft in api_mod._EXCEL_TYPES + api_mod._EXPORT_TYPES + api_mod._IMAGE_TYPES:
        util.parse_file_type(ft)


def test_ocr_without_dlc_skips_dialog(rig, monkeypatch):
    api, window, *_ = rig
    monkeypatch.setattr(dlc, "load_status",
                        lambda: {"state": "missing", "version": None, "error": None})
    res = _check(api.ocr_pick_and_extract())
    assert res["error"]["code"] == "dlc_unavailable"
    assert window.dialog_calls == []


def test_install_update_from_source_is_not_frozen(rig):
    api, _w, shell, bus, _t = rig
    res = _check(api.install_update())
    assert res["error"]["code"] == "not_frozen"
    assert "save_placement" not in shell.calls
    assert not any(n.startswith("update:") for n, _ in bus.events)


def test_install_update_frozen_saves_placement_and_reports(rig):
    api, _w, shell, bus, _t = rig
    api._frozen = True
    api._c.remember_update("9.9.9", "https://example.invalid/x.exe", None)
    res = _check(api.install_update())
    assert res["error"]["code"] == "update_failed"
    assert shell.calls[0] == "save_placement"
    names = [n for n, _ in bus.events]
    assert names == ["update:installing", "update:failed"]
    assert bus.events[0][1] == {"version": "9.9.9"}


def test_dlc_install_emits_status(rig):
    api, _w, _s, bus, _t = rig
    _check(api.dlc_install())
    assert [n for n, _ in bus.events] == ["dlc:status"]


def test_dlc_remove_needs_confirm_without_event(rig):
    api, _w, _s, bus, _t = rig
    res = _check(api.dlc_remove())
    assert res["status"] == "needs_confirm"
    assert bus.events == []


def test_set_theme_and_close_guard_reach_shell(rig):
    api, _w, shell, *_ = rig
    _check(api.set_theme("Light", False))
    _check(api.set_close_guard(1))
    _check(api.close_ack())
    _check(api.open_window())
    assert shell.calls == [("theme", "Light", False), ("guard", True), "close_ack", "open_window"]


def test_log_client_error_is_truncated_and_tagged(rig):
    api = rig[0]
    _check(api.log_client_error("x" * 50000))
    with open(storage.ERROR_LOG, encoding="utf-8") as f:
        text = f.read()
    assert "[frontend]" in text and len(text) < 20000


# ── EventBus ─────────────────────────────────────────────────────

def test_event_script_shape():
    script = EventBus.script("timer:changed", {"label": "Työ €"})
    assert f'new CustomEvent("{CHANNEL}"' in script
    assert '"name": "timer:changed"' in script and '"payload"' in script
    assert script.isascii()
    detail = json.loads(script[script.index("detail: ") + 8:script.rindex("}));")])
    assert detail == {"name": "timer:changed", "payload": {"label": "Työ €"}}


def test_event_bus_waits_for_ready_and_keeps_order(tmp_storage):
    window = FakeWindow()
    bus = EventBus(window)
    bus.start()
    bus.emit("a", {"n": 1})
    bus.emit("b")
    import time
    time.sleep(0.05)
    assert window.scripts == []
    bus.set_ready()
    deadline = time.time() + 2
    while len(window.scripts) < 2 and time.time() < deadline:
        time.sleep(0.01)
    bus.close()
    assert ['"name": "a"' in window.scripts[0], '"name": "b"' in window.scripts[1]] == [True, True]


def test_event_bus_drops_unserialisable_payload(tmp_storage):
    window = FakeWindow()
    bus = EventBus(window)
    bus.set_ready()
    bus.start()
    bus.emit("bad", {"x": object()})
    bus.emit("good")
    import time
    deadline = time.time() + 2
    while not window.scripts and time.time() < deadline:
        time.sleep(0.01)
    bus.close()
    assert len(window.scripts) == 1 and '"good"' in window.scripts[0]


def test_certificate_failures_get_a_plain_explanation(rig, monkeypatch):
    import ssl
    import urllib.error

    import updater

    def boom(*a, **k):
        raise urllib.error.URLError(
            ssl.SSLCertVerificationError(1, "unable to get local issuer certificate"))

    monkeypatch.setattr(updater, "fetch_latest_release", boom)
    res = _check(rig[0].check_updates())
    assert res["error"]["code"] == "network"
    assert "certificate could not be verified" in res["error"]["message"]
    assert "CERTIFICATE_VERIFY_FAILED" not in res["error"]["message"]


def test_open_download_page_opens_the_releases_page(rig, monkeypatch):
    from version import GITHUB_REPO
    opened = []
    monkeypatch.setattr(os, "startfile", opened.append, raising=False)
    assert _check(rig[0].open_download_page())["ok"]
    assert opened == [f"https://github.com/{GITHUB_REPO}/releases/latest"]


def test_open_data_folder_opens_the_data_dir(rig, monkeypatch):
    opened = []
    monkeypatch.setattr(os, "startfile", opened.append, raising=False)
    assert _check(rig[0].open_data_folder())["ok"]
    assert opened == [storage.DATA_DIR]


# ── error log (Settings → Your data → Error log) ─────────────────

def test_error_log_info_without_a_log(rig):
    res = _check(rig[0].get_error_log_info())
    assert res["ok"] and res["path"] == storage.ERROR_LOG
    assert (res["exists"], res["size"], res["entries"], res["last_at"]) == (False, 0, 0, None)


def test_error_log_info_counts_entries(rig):
    storage.append_error_log("[api] first\nTraceback ...")
    storage.append_error_log("[frontend] second")
    res = _check(rig[0].get_error_log_info())
    assert res["exists"] and res["entries"] == 2 and res["size"] > 0
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", res["last_at"])


def test_save_error_log_cancelled(rig):
    assert _check(rig[0].save_error_log())["status"] == "cancelled"


def test_save_error_log_writes_a_header_and_the_log(rig):
    api, window, _s, _b, tmp = rig
    storage.append_error_log("[api] export_month\nTraceback: boom")
    window.dialogs.append((str(tmp / "sent"),))
    res = _check(api.save_error_log())
    assert res["status"] == "saved" and res["entries"] == 1
    assert res["path"] == str(tmp / "sent") + ".txt"  # .txt added
    _kind, _dir, _multi, name, types = window.dialog_calls[-1]
    assert re.fullmatch(r"Weleho error log \d{4}-\d\d-\d\d\.txt", name)
    assert types == ("Text file (*.txt)",)
    with open(res["path"], "rb") as f:
        raw = f.read()
    assert b"\r\n" in raw and b"\r\r" not in raw  # Notepad-friendly line ends
    text = raw.decode("utf-8")
    assert text.startswith("Weleho error log\r\n")
    assert "Version:  2.0.0 (dev)" in text
    assert "Windows:  " in text and "WebView2: " in text and "Entries:  1" in text
    assert "[api] export_month\r\nTraceback: boom" in text
    # the log itself is left alone
    with open(storage.ERROR_LOG, encoding="utf-8") as f:
        assert "Weleho error log" not in f.read()


def test_save_error_log_with_no_log_says_so(rig):
    api, window, _s, _b, tmp = rig
    window.dialogs.append((str(tmp / "none.txt"),))
    res = _check(api.save_error_log())
    assert res["status"] == "saved" and res["entries"] == 0
    with open(res["path"], encoding="utf-8") as f:
        assert f.read().rstrip().endswith("No errors have been logged.")


def test_save_error_log_unwritable(rig):
    api, window, _s, _b, tmp = rig
    window.dialogs.append((str(tmp / "missing-folder" / "log.txt"),))
    res = _check(api.save_error_log())
    assert res["status"] == "error" and res["error"]["code"] == "save_failed"


def test_reveal_error_log_selects_the_log(rig, monkeypatch):
    import subprocess
    launched = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, *a, **k: launched.append(cmd))
    storage.append_error_log("x")
    assert _check(rig[0].reveal_error_log())["ok"]
    assert launched == [f'explorer /select,"{os.path.normpath(storage.ERROR_LOG)}"']


def test_reveal_error_log_without_a_log_opens_the_folder(rig, monkeypatch):
    opened = []
    monkeypatch.setattr(os, "startfile", opened.append, raising=False)
    assert _check(rig[0].reveal_error_log())["ok"]
    assert opened == [os.path.dirname(os.path.normpath(storage.ERROR_LOG))]


def test_reveal_error_log_copy(rig, monkeypatch):
    import subprocess
    api, window, _s, _b, tmp = rig
    assert _check(api.reveal_error_log(True))["error"]["code"] == "not_found"
    launched = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, *a, **k: launched.append(cmd))
    window.dialogs.append((str(tmp / "copy.txt"),))
    path = _check(api.save_error_log())["path"]
    assert _check(api.reveal_error_log(True))["ok"]
    assert launched == [f'explorer /select,"{os.path.normpath(path)}"']


def test_restore_backup_emits_data_changed_only_when_saved(rig):
    api, _w, _s, bus, _t = rig
    storage.save_entry(storage.WorkEntry(id="a1", date="2026-09-01", job_shift="Sales",
                                         time_in="09:00", time_out="17:00"))
    name = _check(api.backup_now())["backup"]
    ask = _check(api.restore_backup(name))
    assert ask["status"] == "needs_confirm" and bus.events == []
    token = ask["confirm"]["token"]
    res = _check(api.restore_backup(
        name, [{"kind": "restore_backup", "choice": "restore", "token": token}]))
    assert res["status"] == "saved"
    assert [n for n, _ in bus.events] == ["data:changed", "timer:changed"]
    assert bus.events[0][1] == {"reason": "restore_backup"}


def test_job_shift_changes_tell_the_page(rig):
    api, _w, _s, bus, _t = rig
    changed = [("data:changed", {"reason": "shifts"}), ("timer:changed", api._c.timer_state())]
    storage.save_entry(storage.WorkEntry(id="e", date="2026-09-01", job_shift="Sales",
                                         time_in="09:00", time_out="17:00"))
    bus.events.clear()
    names = _check(api.get_job_shifts())["shifts"]
    ask = _check(api.rename_job_shift("Sales", "Shop"))
    assert ask["confirm"]["kind"] == "rename_shift"
    assert _check(api.reorder_job_shifts(["Sales"]))["status"] == "invalid"
    assert _check(api.set_job_shift_hidden("Sales", False))["status"] == "ok"
    assert _check(api.add_job_shift("Sales"))["added"] is False
    assert bus.events == []   # nothing changed yet
    assert _check(api.set_job_shift_hidden("Support", True))["status"] == "saved"
    assert bus.events == changed
    bus.events.clear()
    assert _check(api.add_job_shift("Support"))["added"] is True
    assert bus.events == changed[:1]
    bus.events.clear()
    assert _check(api.set_default_job_shift("Nope"))["error"]["code"] == "not_found"
    assert bus.events == []
    assert _check(api.set_default_job_shift("Sales"))["status"] == "saved"
    assert bus.events == [changed[0], ("timer:changed", api._c.timer_state())]
    bus.events.clear()
    assert set(names) == set(api.get_job_shifts()["shifts"])
    # the default is the first shift here, so the idle timer shows the new name
    r = _check(api.rename_job_shift("Sales", "Shop", [
        {"kind": "rename_shift", "choice": "everywhere", "token": ask["confirm"]["token"]}]))
    assert r["status"] == "saved"
    assert [n for n, _ in bus.events] == ["data:changed", "timer:changed"]
    assert bus.events[1][1]["default_job_shift"] == "Shop"


def test_restored_tray_settings_reach_the_shell(rig):
    api, _w, shell, _b, _t = rig
    storage.set_ui_prefs({"tray_icon": False, "close_to_tray": False})
    name = _check(api.backup_now())["backup"]
    storage.set_ui_prefs({"tray_icon": True, "close_to_tray": True})
    ask = _check(api.restore_backup(name))
    assert shell.calls == []   # only once it's restored
    token = ask["confirm"]["token"]
    res = _check(api.restore_backup(
        name, [{"kind": "restore_backup", "choice": "restore", "token": token}]))
    assert res["status"] == "saved"
    [(what, prefs)] = shell.calls
    assert what == "prefs" and prefs == storage.get_ui_prefs()
    assert prefs["tray_icon"] is False and prefs["close_to_tray"] is False


@pytest.mark.parametrize("choice, closes", [
    ("stop_close", True), ("close", True), (None, True), ("cancel", False)])
def test_shift_stopped_from_the_tray_while_closing_asks(rig, choice, closes):
    api, _w, shell, bus, _t = rig
    api._tray_action("start")
    api._c._clock.now = datetime(2026, 9, 23, 12, 0)
    ask = _check(api.close_app())
    assert ask["confirm"]["kind"] == "close_running"
    assert _check(api._tray_action("stop"))["status"] == "saved"
    # what the page needs to drop its question
    assert [p["running"] for n, p in bus.events if n == "timer:changed"][-1] is False
    bus.events.clear()
    reply = choice and [{"kind": "close_running", "choice": choice,
                         "token": ask["confirm"]["token"]}]
    r = _check(api.close_app(reply))
    assert bool(r.get("quit")) is closes and ("quit" in shell.calls) is closes
    assert r["status"] == ("ok" if closes else "cancelled")
    assert len(storage.load_all_entries()) == 1


# ── settings reach the shell, and the tray's own actions ─────────────────────

def test_saved_settings_are_passed_to_the_shell(rig):
    api, _w, shell, _b, _t = rig
    prefs = _check(api.save_ui_prefs({"tray_icon": False}))["settings"]["ui_prefs"]
    assert shell.calls == [("prefs", prefs)] and prefs["tray_icon"] is False
    shell.calls.clear()
    assert _check(api.save_ui_prefs({"tray_icon": "no"}))["status"] == "invalid"
    assert _check(api.save_settings({}))["status"] == "invalid"
    assert shell.calls == []
    draft = {"default_start_time": "09:00", "pay_rate": "20"}
    assert _check(api.save_settings(draft))["status"] == "saved"
    assert shell.calls == [("prefs", prefs)]


def test_a_shell_error_does_not_undo_a_saved_setting(rig, monkeypatch):
    api, _w, shell, _b, _t = rig
    monkeypatch.setattr(shell, "prefs_changed", lambda prefs: 1 / 0)
    assert _check(api.save_ui_prefs({"tray_icon": False}))["status"] == "saved"


def test_tray_start_pause_resume_stop(rig):
    api, _w, shell, bus, _t = rig
    clock = api._c._clock
    for name, minute in (("start", 0), ("pause", 20), ("resume", 30)):
        clock.now = datetime(2026, 9, 23, 10, minute)
        r = _check(api._tray_action(name))
        assert r["status"] == "ok"
        assert bus.events == [("timer:changed", r["timer"])] and r["timer"]["running"]
        bus.events.clear()
    clock.now = datetime(2026, 9, 23, 12, 0)
    r = _check(api._tray_action("stop"))
    assert r["status"] == "saved" and r["entry"]["break_minutes"] == 10
    assert bus.events == [("timer:changed", r["timer"]), ("data:changed", {"reason": "timer"})]
    assert shell.calls == []   # the window stays where it was


def test_tray_stop_that_must_ask_opens_the_window(rig):
    api, _w, shell, bus, _t = rig
    api._tray_action("start")
    bus.events.clear()
    api._c._clock.now = datetime(2026, 9, 24, 8, 0)
    r = _check(api._tray_action("stop"))
    assert r["confirm"]["kind"] == "long_shift" and r["timer"]["running"]
    assert shell.calls == ["open_window"] and bus.events == [("timer:stop-requested", {})]


def test_tray_start_with_a_shift_to_recover_opens_the_window(rig):
    api, _w, shell, bus, _t = rig
    api._c.timer_start("now")
    api._c._timer = WorkTimer()   # as after a restart
    r = _check(api._tray_action("start"))
    assert r["error"]["code"] == "recovery_pending" and shell.calls == ["open_window"]
    assert bus.events == [("timer:changed", r["timer"])]


def test_tray_action_that_fails_shows_the_real_state(rig, monkeypatch):
    api, _w, shell, bus, _t = rig
    api._tray_action("start")
    bus.events.clear()
    api._c._clock.now = datetime(2026, 9, 23, 12, 0)

    def locked(entry):
        raise OSError("locked")
    monkeypatch.setattr(storage, "save_entry", locked)
    r = _check(api._tray_action("stop"))
    assert r["error"]["code"] == "save_failed" and shell.calls == ["open_window"]
    assert bus.events == [("timer:changed", r["timer"])] and r["timer"]["running"]
    monkeypatch.setattr(api._c, "timer_pause", lambda: 1 / 0)
    bus.events.clear()
    assert _check(api._tray_action("pause"))["error"]["code"] == "internal"
    assert bus.events == [("timer:changed", r["timer"])]


def test_tray_action_it_does_not_know(rig):
    api, _w, _s, bus, _t = rig
    assert _check(api._tray_action("explode"))["status"] == "invalid" and bus.events == []
