"""The Python side's own texts in Finnish: what a missing key or a catalogue
entry of the wrong shape would break."""
import re
from datetime import date, datetime

import pytest

import achievements
import i18n
from i18n import _
from timer import WorkTimer
from webapp import api, tray
from webapp.controller import ShiftController

NOW = datetime(2026, 9, 23, 10, 0)


@pytest.fixture(autouse=True)
def finnish(_english):
    i18n.set_language("fi")


@pytest.fixture()
def ctl(tmp_storage, tmp_timer):
    return ShiftController(timer=WorkTimer(), clock=lambda: NOW)


def test_dialog_filters_suit_pywebview():
    """pywebview refuses a filter whose label has anything but words."""
    for types in (api._EXCEL_TYPES, api._EXPORT_TYPES, api._CSV_TYPES, api._TEXT_TYPES,
                  api._IMAGE_TYPES):
        for text in types:
            assert re.fullmatch(r"[\w ]+\((\*(?:\.(?:\w+|\*))?(?:;\*\.\w+)*)\)", _(text)), _(text)
            assert _(text) != text
            assert text[text.index("("):] == _(text)[_(text).index("("):]


def test_achievements():
    items = {i["id"]: i for i in achievements.evaluate([], today=date(2026, 9, 23))}
    assert items and {i["title"] for i in items.values()} >= {"Ensimmäinen vuoro", "Aamuvirkku"}
    i18n.set_language("en")
    english = {i["id"]: i for i in achievements.evaluate([], today=date(2026, 9, 23))}
    assert [k for k in items if items[k]["desc"] == english[k]["desc"]] == []


def test_the_language_follows_at_once(ctl):
    entry = {"date": "2026-09-22", "job_shift": "Sales", "time_in": "09:00", "time_out": "17:00"}
    row = ctl.save_entry(entry)["entry"]
    asked = ctl.delete_entry(row["id"])["confirm"]
    assert asked["message"] == "Poistetaanko vuoro ti 22.9., 09:00–17:00?"
    assert [o["label"] for o in asked["options"]] == ["Poista", "Peruuta"]
    assert [o["id"] for o in asked["options"]] == ["delete", "cancel"]
    i18n.set_language("en")
    assert ctl.delete_entry(row["id"])["confirm"]["message"] == \
        "Delete the shift on Tue 22 Sep, 09:00–17:00?"


def test_a_failed_save_keeps_the_error(ctl, monkeypatch):
    def locked(*_args, **_kw):
        raise OSError("locked")
    monkeypatch.setattr("webapp.controller.storage.save_absence", locked)
    r = ctl.save_absence({"from": "5.10.2026", "to": "", "kind": "holiday"})
    assert r["error"]["code"] == "save_failed"
    assert r["message"] == ("Poissaoloa ei voitu tallentaa:\n\nlocked\n\nSulje ohjelmat, jotka "
                            "voivat lukita data.json-tiedoston, ja yritä uudelleen.")


@pytest.mark.parametrize("time, title, message", [
    ("12:00", "Aloitusaika on vielä edessä",
     "Kello on nyt 10:00, joten seuraava 12:00 on vielä edessä.\n\nAloitetaanko vuoro nyt, vai "
     "merkitäänkö se alkaneeksi eilen klo 12:00 (ti 22.9.)?"),
    ("16:00", "Aloitetaanko vuoro noin varhain?",
     "Kello on nyt 10:00. Jos vuoro alkoi eilen klo 16:00, ajastimessa on heti 18 h 00 min.\n\n"
     "Aloitetaanko vuoro nyt, vai merkitäänkö se alkaneeksi eilen klo 16:00 (ti 22.9.)?"),
    ("01:00", "Aloitetaanko vuoro noin varhain?",
     "Kello on nyt 10:00. Jos vuoro alkoi tänään klo 01:00, ajastimessa on heti 9 h 00 min.\n\n"
     "Aloitetaanko vuoro nyt, vai merkitäänkö se alkaneeksi tänään klo 01:00 (ke 23.9.)?")])
def test_a_start_in_the_past_is_in_the_past_tense(ctl, time, title, message):
    c = ctl.timer_start("at", time=time)["confirm"]
    assert (c["title"], c["message"].replace("\u00a0", " ")) == (title, message)


def test_no_start_question_speaks_of_a_past_start_in_the_present():
    said = [_(f"It's {{now}} now. Starting from {{time}} {day} puts {{duration}} on the timer{end}")
            for day in ("today", "yesterday") for end in (".", " straight away.")]
    assert all("Jos vuoro alkoi " in s for s in said), said


def test_tray():
    assert tray.menu_items(None, NOW)["start"] == "Aloita vuoro"
    clock = {"start": NOW.replace(hour=0), "pauses": [[NOW.timestamp() - 60, None]]}
    assert tray.menu_items(clock, NOW)["state"].startswith("Tauolla · ")
    assert len(tray.tooltip(clock, NOW)) < tray.TIP_MAX   # nothing cut off
