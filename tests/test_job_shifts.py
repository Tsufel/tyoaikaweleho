"""Settings → Job shifts: rename, hide, reorder (storage + controller + api)."""
import json
import os

import pytest

import storage
import timer as timer_module
from storage import WorkEntry
from tests.test_controller import _add, _answer, _started, env  # noqa: F401 - env is a fixture
from webapp.controller import _shift_in


def _file(text=None, newline="\n"):
    if text is not None:
        with open(storage.SHIFTS_FILE, "wb") as f:
            f.write(text.replace("\n", newline).encode("utf-8"))
    with open(storage.SHIFTS_FILE, "rb") as f:
        return f.read().decode("utf-8")


def _uses(*jobs):
    storage.add_entries([WorkEntry(id=f"e{i}", date=f"2026-09-{i + 1:02d}", job_shift=js,
                                   time_in="09:00", time_out="10:00")
                         for i, js in enumerate(jobs)])


def _jobs():
    return [e.job_shift for e in storage.load_all_entries()]


def _hidden():
    return storage._load_raw().get("hidden_shifts")


def _rows(r):
    return [(s["name"], s["hidden"], s["uses"]) for s in r["all"]]


@pytest.fixture
def ctrl(env):   # noqa: F811
    """Sales, Support and Training in the list; Sales used twice, and an
    imported Extra once."""
    _file("Sales\nSupport\nTraining\n")
    _uses("Sales", "sales ", "Extra")
    return env[0]


def test_get_job_shifts(ctrl):
    r = ctrl.get_job_shifts()
    assert r["status"] == "ok"
    assert _rows(r) == [("Sales", False, 2), ("Support", False, 0), ("Training", False, 0),
                        ("Extra", False, 1)]
    assert r["shifts"] == ["Sales", "Support", "Training", "Extra"]
    assert _file() == "Sales\nSupport\nTraining\n"


# ── hide ─────────────────────────────────────────────────────────

def test_hiding_a_used_shift(ctrl):
    r = ctrl.set_job_shift_hidden("sales", True)
    assert r["status"] == "saved" and r["shifts"] == ["Support", "Training", "Extra"]
    assert _rows(r)[-1] == ("Sales", True, 2)
    assert _file() == "Support\nTraining\n" and _hidden() == ["Sales"]
    assert _jobs() == ["Sales", "sales ", "Extra"]          # entries untouched
    assert ctrl.set_job_shift_hidden("Sales", True)["status"] == "ok"   # already


def test_hiding_a_shift_only_entries_name(ctrl):
    r = ctrl.set_job_shift_hidden("Extra", True)
    assert r["shifts"] == ["Sales", "Support", "Training"] and _rows(r)[-1] == ("Extra", True, 1)


def test_hiding_a_shift_nothing_uses_removes_it(ctrl):
    r = ctrl.set_job_shift_hidden("Training", True)
    assert [s["name"] for s in r["all"]] == ["Sales", "Support", "Extra"]
    assert _hidden() is None


def test_showing_a_hidden_shift_again(ctrl):
    ctrl.set_job_shift_hidden("Sales", True)
    r = ctrl.set_job_shift_hidden("Sales", False)
    assert r["status"] == "saved" and r["shifts"] == ["Support", "Training", "Sales", "Extra"]
    assert _hidden() is None
    assert ctrl.set_job_shift_hidden("Sales", False)["status"] == "ok"


def test_adding_a_hidden_name_shows_it_again(ctrl):
    ctrl.set_job_shift_hidden("Sales", True)
    r = ctrl.add_job_shift("sales")
    assert r["added"] is True and "sales" in r["shifts"] and _hidden() is None


def test_a_hidden_name_written_back_by_hand_is_visible(ctrl):
    ctrl.set_job_shift_hidden("Sales", True)
    _file("sales\nSupport\n")
    assert _rows(ctrl.get_job_shifts()) == [("sales", False, 2), ("Support", False, 0),
                                            ("Extra", False, 1)]


def test_the_last_visible_shift_cant_be_hidden(ctrl):
    for name in ("Support", "Training", "Extra"):
        ctrl.set_job_shift_hidden(name, True)
    r = ctrl.set_job_shift_hidden("Sales", True)
    assert r["status"] == "invalid" and r["field"] == "name"
    assert storage.get_job_shift_list() == ["Sales"]


def test_hiding_the_default_clears_it(ctrl):
    storage.set_default_job_shift("Sales")
    ctrl.set_job_shift_hidden("Sales", True)
    assert "default_job_shift" not in storage._load_raw()
    assert storage.get_default_job_shift() == "Support"


@pytest.mark.parametrize("name", ["Sales", "Support", "Training"])
def test_undo_of_hiding_the_default(ctrl, name):
    """What the page's Undo does: show or add, the default, the order."""
    storage.set_default_job_shift(name)
    order = ctrl.get_job_shifts()["shifts"]
    kept = ctrl.set_job_shift_hidden(name, True)["all"][-1]["hidden"]
    assert ctrl.set_default_job_shift(name)["error"]["code"] == "not_found"
    assert (ctrl.set_job_shift_hidden(name, False) if kept else ctrl.add_job_shift(name))["ok"]
    r = ctrl.set_default_job_shift(name)
    assert r["status"] == "saved" and set(r) >= {"all", "shifts"}
    assert ctrl.reorder_job_shifts(order)["shifts"] == order
    assert storage._load_raw()["default_job_shift"] == name


def test_no_default_on_purpose_stays_that_way(ctrl):
    storage.set_default_job_shift("")
    ctrl.set_job_shift_hidden("Sales", True)
    assert storage.get_default_job_shift() == ""


def test_a_stored_default_that_is_hidden_falls_back(ctrl):
    """hidden_shifts can come from a restored backup or another PC."""
    data = storage._load_raw()
    data.update(default_job_shift="Extra", hidden_shifts=["extra", 5, None, "", "Extra "])
    storage._save_raw(data)
    assert storage.get_default_job_shift() == "Sales"
    storage.add_job_shift("Extra")
    assert storage.get_default_job_shift() == "Extra"


def test_the_running_shift_counts_as_use(env):   # noqa: F811
    ctrl, clock = env
    _file("Sales\nTraining\n")
    _started(ctrl, clock, clock.now, "Training")
    r = ctrl.set_job_shift_hidden("Training", True)
    assert _rows(r) == [("Sales", False, 0), ("Training", True, 0)]
    assert ctrl.timer_state()["job_shift"] == "Training"


@pytest.mark.parametrize("bad", [None, 1, "yes"])
def test_hidden_must_be_true_or_false(ctrl, bad):
    assert ctrl.set_job_shift_hidden("Sales", bad)["status"] == "invalid"


# ── rename ───────────────────────────────────────────────────────

def test_renaming_a_shift_nothing_uses(ctrl):
    r = ctrl.rename_job_shift("Support", "  Help   desk ")
    assert r["status"] == "saved" and r["shifts"] == ["Sales", "Help desk", "Training", "Extra"]
    assert _file() == "Sales\nHelp desk\nTraining\n" and _hidden() is None


def _rename(ctrl, old, new, choice):
    ask = ctrl.rename_job_shift(old, new)
    assert ask["status"] == "needs_confirm" and ask["confirm"]["kind"] == "rename_shift"
    c = ask["confirm"]
    return c, ctrl.rename_job_shift(old, new, _answer("rename_shift", choice, c["token"]))


def test_renaming_everywhere(ctrl, monkeypatch):
    saves = []
    real = storage._save_raw
    monkeypatch.setattr(storage, "_save_raw", lambda d: (saves.append(1), real(d)))
    c, r = _rename(ctrl, "Sales", "Shop", "everywhere")
    assert c["title"] == "Rename 'Sales' to 'Shop'?"
    assert c["message"] == "Also rename it in 2 past entries?"
    assert [o["id"] for o in c["options"]] == ["everywhere", "list", "cancel"]
    assert (c["default"], c["cancel"]) == ("everywhere", "cancel")
    assert r["status"] == "saved" and _rows(r)[0] == ("Shop", False, 2)
    assert _jobs() == ["Shop", "Shop", "Extra"] and _hidden() is None and len(saves) == 1


def test_renaming_only_in_the_list_hides_the_old_name(ctrl):
    _c, r = _rename(ctrl, "Sales", "Shop", "list")
    assert r["shifts"] == ["Shop", "Support", "Training", "Extra"]
    assert _rows(r)[-1] == ("Sales", True, 2) and _jobs() == ["Sales", "sales ", "Extra"]


def test_renaming_cancelled(ctrl):
    before = storage._load_raw()
    _c, r = _rename(ctrl, "Sales", "Shop", "cancel")
    assert r["status"] == "cancelled" and storage._load_raw() == before
    assert _file().startswith("Sales\n")


@pytest.mark.parametrize("choice, jobs, hidden", [
    ("everywhere", ["Support", "Support", "Extra"], None),
    ("list", ["Sales", "sales ", "Extra"], ["Sales"])])
def test_renaming_to_a_name_in_the_list_merges(ctrl, choice, jobs, hidden):
    c, r = _rename(ctrl, "Sales", "support", choice)
    assert c["message"] == ("'Support' is already in the list, so the two become one. "
                            "Also rename it in 2 past entries?")
    assert r["shifts"] == ["Support", "Training", "Extra"]   # its spelling stays
    assert _jobs() == jobs and _hidden() == hidden


def test_merging_into_a_name_only_entries_have(ctrl):
    _c, r = _rename(ctrl, "Sales", "Extra", "everywhere")
    assert r["shifts"] == ["Extra", "Support", "Training"] and _jobs() == ["Extra"] * 3


def test_renaming_to_a_hidden_name_shows_it(ctrl):
    ctrl.set_job_shift_hidden("Extra", True)
    c, r = _rename(ctrl, "Sales", "Extra", "everywhere")
    assert c["message"].startswith("'Extra' is already a hidden shift, so the two become one.")
    assert _rows(r) == [("Extra", False, 3), ("Support", False, 0), ("Training", False, 0)]


def test_renaming_a_hidden_shift_keeps_it_hidden(ctrl):
    ctrl.set_job_shift_hidden("Sales", True)
    c, r = _rename(ctrl, "Sales", "Shop", "everywhere")
    assert [o["id"] for o in c["options"]] == ["everywhere", "cancel"]
    assert c["message"] == "This renames it in 2 past entries."
    assert _rows(r)[-1] == ("Shop", True, 2) and _hidden() == ["Shop"]
    # into a visible one: nothing hidden is left
    _c, r = _rename(ctrl, "Shop", "Training", "everywhere")
    assert _hidden() is None and ("Training", False, 2) in _rows(r)


def test_renaming_a_shift_only_entries_name(ctrl):
    _c, r = _rename(ctrl, "Extra", "Overtime", "list")
    assert _file().splitlines()[-1] == "Overtime"
    assert _rows(r)[-1] == ("Extra", True, 1)


def test_changing_only_the_case(ctrl):
    _c, r = _rename(ctrl, "Sales", "SALES", "everywhere")
    assert r["shifts"][0] == "SALES" and _jobs()[:2] == ["SALES", "SALES"]
    assert _hidden() is None
    assert ctrl.rename_job_shift("SALES", "SALES")["status"] == "ok"


def test_the_default_follows_a_rename(ctrl):
    storage.set_default_job_shift("Sales")
    _rename(ctrl, "Sales", "Shop", "list")
    assert storage.get_default_job_shift() == "Shop"


@pytest.mark.parametrize("choice", ["everywhere", "list"])
def test_the_running_shift_follows_a_rename(env, choice):   # noqa: F811
    ctrl, clock = env
    _file("Sales\nSupport\n")
    _uses("Sales")
    _started(ctrl, clock, clock.now, "Sales")
    start = ctrl.timer_state()["start_iso"]
    _rename(ctrl, "Sales", "Shop", choice)
    t = ctrl.timer_state()
    assert (t["job_shift"], t["start_iso"]) == ("Shop", start)
    assert timer_module.load_saved_session()["job_shift"] == "Shop"


def test_a_running_shift_that_cant_be_written_is_reported(env, monkeypatch):   # noqa: F811
    ctrl, clock = env
    _file("Sales\nSupport\n")
    _started(ctrl, clock, clock.now, "Sales")

    def boom(*_a):
        raise OSError("locked")
    monkeypatch.setattr(ctrl._timer, "set_start", boom)
    r = ctrl.rename_job_shift("Sales", "Shop")
    assert r["status"] == "saved" and "stays 'Sales'" in r["message"]


def test_a_shift_waiting_to_be_recovered_follows_a_rename(ctrl):
    session = {"job_shift": "Support", "start": "2026-09-23T08:00:00", "pauses": []}
    with open(timer_module._SESSION_FILE, "w", encoding="utf-8") as f:
        json.dump(session, f)
    assert ctrl.rename_job_shift("Support", "Help desk")["status"] == "saved"
    with open(timer_module._SESSION_FILE, encoding="utf-8") as f:
        assert json.load(f) == {**session, "job_shift": "Help desk"}


def test_a_rename_leaves_rows_it_cant_show_alone(ctrl):
    data = storage._load_raw()
    odd = [{"id": "t", "date": "2026-09-09", "job_shift": "Sales", "deleted": True},
           {"job_shift": "Sales"}, "?", {"id": "n", "date": "2026-09-10", "job_shift": 7}]
    data["entries"][0]["from_v9"] = {"x": 1}
    data["entries"] += odd
    storage._save_raw(data)
    _rename(ctrl, "Sales", "Shop", "everywhere")
    rows = storage._load_raw()["entries"]
    assert all(o in rows for o in odd)
    assert [r for r in rows if isinstance(r, dict) and r.get("from_v9")][0]["job_shift"] == "Shop"


def test_a_rename_question_goes_stale_when_entries_change(ctrl):
    token = ctrl.rename_job_shift("Sales", "Shop")["confirm"]["token"]
    _add("2026-09-20", "09:00", "10:00", "Sales", "new")
    r = ctrl.rename_job_shift("Sales", "Shop", _answer("rename_shift", "everywhere", token))
    assert r["error"]["code"] == "stale" and "Shop" not in _jobs()


@pytest.mark.parametrize("new", ["", "  ", None, "a\nb", "x" * 101, 5])
def test_a_bad_new_name(ctrl, new):
    r = ctrl.rename_job_shift("Sales", new)
    assert r["status"] == "invalid" and r["field"] == "new_name"


def test_a_name_that_is_gone(ctrl):
    for r in (ctrl.rename_job_shift("Nope", "Shop"), ctrl.set_job_shift_hidden("Nope", True),
              ctrl.set_job_shift_hidden(None, True)):
        assert r["error"]["code"] == "not_found"


def test_a_failure_between_the_two_files_loses_no_name(ctrl, monkeypatch):
    def boom(*_a):
        raise OSError("locked")
    monkeypatch.setattr(storage, "_write_shifts_text", boom)
    r = ctrl.set_job_shift_hidden("Sales", True)
    assert r["error"]["code"] == "save_failed"
    assert "Sales" in storage.get_job_shift_list()
    token = ctrl.rename_job_shift("Sales", "Shop")["confirm"]["token"]
    r = ctrl.rename_job_shift("Sales", "Shop", _answer("rename_shift", "everywhere", token))
    assert r["error"]["code"] == "save_failed"
    assert {"Sales", "Shop"} <= set(storage.get_job_shift_list())


# ── reorder ──────────────────────────────────────────────────────

def test_reorder(ctrl):
    _file("Sales\nSupport\nTraining", newline="\r\n")
    r = ctrl.reorder_job_shifts(["Extra", "training", "Sales", "Support"])
    assert r["status"] == "saved" and r["shifts"] == ["Extra", "Training", "Sales", "Support"]
    assert _file() == "Extra\r\nTraining\r\nSales\r\nSupport\r\n"
    assert not os.path.exists(storage.SHIFTS_FILE + ".tmp")
    assert storage.get_default_job_shift() == "Extra"   # none chosen: the first


@pytest.mark.parametrize("names", [
    None, "Sales", [], ["Sales", "Support", "Training"], [1, 2, 3, 4],
    ["Sales", "Support", "Training", "Training"], ["Sales", "Support", "Training", "Extra", "X"]])
def test_reorder_needs_every_visible_name(ctrl, names):
    r = ctrl.reorder_job_shifts(names)
    assert r["status"] == "invalid" and r["field"] == "names"
    assert _file() == "Sales\nSupport\nTraining\n"


# ── image import: the user's own names ───────────────────────────

@pytest.mark.parametrize("line, want", [
    ("12.5. 09:00-17:00 night  DESK", "Night desk"),
    ("12.5. 09:00-17:00 Sales/Support", "Sales/Support"),
    ("12.5. 09:00-17:00 Support", "Support"),
    ("12.5. 09:00-17:00 Supporters", ""), ("Desk/Support 9-17", ""),
    ("12.5. 09-17 yövuoro", "Yövuoro"), ("12.5. 09-17 C++", "C++"), ("", "")])
def test_shift_in_line(line, want):
    names = ["Desk", "Night desk", "Support", "Sales/Support", "Yövuoro", "C++", "09", "A"]
    assert _shift_in(line, names) == want


def test_ocr_prefers_the_users_own_names(ctrl):
    storage.add_job_shift("Night desk")
    ctrl.set_job_shift_hidden("Sales", True)

    class Ocr:
        @staticmethod
        def extract_entries_from_image(_path):
            base = {"date": "2026-05-12", "time_in": "09:00", "time_out": "17:00"}
            return [{**base, "job_shift": "Support", "_raw_line": "12.5. 9-17 night desk"},
                    {**base, "job_shift": "Onboarding", "_raw_line": "12.5. 9-17 Onboarding"},
                    {**base, "job_shift": "Support"}]
    r = ctrl.ocr_extract(["a.png"], module=Ocr)
    assert [c["job_shift"] for c in r["candidates"]] == ["Night desk", "Onboarding", "Support"]


def test_ocr_works_when_the_list_cant_be_read(ctrl, monkeypatch):
    def boom():
        raise OSError("locked")
    monkeypatch.setattr(storage, "get_job_shift_list", boom)

    class Ocr:
        @staticmethod
        def extract_entries_from_image(_path):
            return [{"date": "2026-05-12", "job_shift": "Support", "_raw_line": "Sales"}]
    assert ctrl.ocr_extract(["a.png"], module=Ocr)["candidates"][0]["job_shift"] == "Support"
