"""The browser mock (frontend/src/lib/api/mock.ts) must answer like the real
Api. tests/fixtures/api_parity.json is one run through job shifts, time off,
the time balance, supplements and what they change elsewhere, with every result
and event; frontend/tests/apiParity.test.ts plays the same steps on the mock.

A "$name.path" argument is read from the result of the step with that name.
After a wanted change in Python, or a new step:
    UPDATE_API_PARITY=1 python -m pytest tests/test_api_parity.py"""
import json
import os
from datetime import datetime

import pytest

from timer import WorkTimer
from webapp import controller
from webapp.api import Api
from webapp.controller import ShiftController

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "api_parity.json")


class _Autostart:
    def available(self):
        return True

    def is_on(self):
        return False


class _Bus:
    def __init__(self):
        self.events: list = []

    def emit(self, name, payload=None):
        self.events.append([name, payload])


class _Shell:
    window = None

    def prefs_changed(self, ui_prefs):
        pass


def _resolve(value, named):
    if isinstance(value, str) and value.startswith("$"):
        name, *path = value[1:].split(".")
        out = named[name]
        for key in path:
            out = out[key]
        return out
    if isinstance(value, list):
        return [_resolve(v, named) for v in value]
    if isinstance(value, dict):
        return {k: _resolve(v, named) for k, v in value.items()}
    return value


def _plain(value, ids, key=None):
    """Ids by first appearance and tokens masked: they differ on each side."""
    if isinstance(value, dict):
        return {k: _plain(value[k], ids, k) for k in sorted(value)}
    if isinstance(value, list):
        return [_plain(v, ids, "id" if key == "entry_ids" else None) for v in value]
    if key == "id" and value not in ("everywhere", "list", "cancel"):
        return ids.setdefault(value, f"#{len(ids)}")
    return "token" if key == "token" else value


@pytest.fixture()
def play(tmp_storage, tmp_timer, monkeypatch):
    monkeypatch.setattr(controller, "_autostart_module", _Autostart)

    def run(now, steps):
        bus = _Bus()
        ctrl = ShiftController(timer=WorkTimer(), clock=lambda: datetime.fromisoformat(now))
        api = Api(ctrl, bus, _Shell(), version="2.0.0", frozen=False, dev=True)
        named: dict = {}
        ids: dict = {}
        for step in steps:
            bus.events = []
            result = getattr(api, step["call"])(*_resolve(step["args"], named))
            # what the page gets has been through JSON
            result, events = json.loads(json.dumps([result, bus.events], allow_nan=False))
            if "name" in step:
                named[step["name"]] = result
            yield step, _plain({"events": events, "result": result}, ids)
    return run


def test_api_answers_as_recorded(play):
    with open(FIXTURE, encoding="utf-8") as f:
        case = json.load(f)
    played = list(play(case["now"], case["steps"]))
    if os.environ.get("UPDATE_API_PARITY"):
        rows = ",\n".join(json.dumps(
            {**{k: step[k] for k in ("name", "call", "args") if k in step}, **got},
            ensure_ascii=False) for step, got in played)
        with open(FIXTURE, "w", encoding="utf-8", newline="\n") as f:
            f.write(f'{{"now": "{case["now"]}", "steps": [\n{rows}\n]}}\n')
        return
    for i, (step, got) in enumerate(played):
        want = {"events": step["events"], "result": step["result"]}
        assert got == want, f"step {i}: {step['call']} {step['args']}"
