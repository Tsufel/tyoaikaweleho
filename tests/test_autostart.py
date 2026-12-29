"""Start with Windows, against a fake registry: the real Run key is never
touched."""
import sys

import pytest

from webapp import autostart

EXE = r"C:\Users\x\AppData\Local\Programs\Tyoaikaweleho\Tyoaikaweleho.exe"
ENABLED, DISABLED = b"\x02" + bytes(11), b"\x03" + bytes(11)


class FakeWinreg:
    HKEY_CURRENT_USER = "HKCU"
    KEY_SET_VALUE = 2
    REG_SZ = 1
    REG_BINARY = 3

    def __init__(self):
        self.keys = {autostart.RUN_KEY: {}}
        self.locked = False

    class _Key:
        def __init__(self, values):
            self.values = values

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def OpenKey(self, root, path, reserved=0, access=0):
        assert root == "HKCU"
        if self.locked and access:
            raise PermissionError(5, "Access is denied")
        if path not in self.keys:
            raise FileNotFoundError(2, path)
        return self._Key(self.keys[path])

    def CreateKeyEx(self, root, path, reserved=0, access=0):
        self.keys.setdefault(path, {})
        return self.OpenKey(root, path, reserved, access)

    def QueryValueEx(self, key, name):
        if name not in key.values:
            raise FileNotFoundError(2, name)
        return key.values[name]

    def SetValueEx(self, key, name, reserved, kind, data):
        key.values[name] = (data, kind)

    def DeleteValue(self, key, name):
        if name not in key.values:
            raise FileNotFoundError(2, name)
        del key.values[name]


@pytest.fixture
def reg(monkeypatch):
    fake = FakeWinreg()
    monkeypatch.setattr(autostart, "winreg", fake)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", EXE)
    return fake


def _run(reg):
    return reg.keys[autostart.RUN_KEY]


def test_off_until_turned_on(reg):
    assert autostart.available() is True
    assert autostart.is_on() is False
    autostart.set_on(True)
    assert _run(reg) == {"Tyoaikaweleho": (f'"{EXE}" --tray', reg.REG_SZ)}
    assert autostart.is_on() is True
    autostart.set_on(False)
    assert _run(reg) == {} and autostart.is_on() is False
    autostart.set_on(False)   # already off


def test_other_programs_values_stay(reg):
    _run(reg)["OneDrive"] = ("x", reg.REG_SZ)
    autostart.set_on(True)
    autostart.set_on(False)
    assert _run(reg) == {"OneDrive": ("x", reg.REG_SZ)}


def test_task_manager_switch(reg):
    autostart.set_on(True)
    marks = reg.keys[autostart.APPROVED_KEY] = {"Tyoaikaweleho": (ENABLED, reg.REG_BINARY)}
    assert autostart.is_on() is True
    marks["Tyoaikaweleho"] = (DISABLED, reg.REG_BINARY)
    assert autostart.is_on() is False
    autostart.set_on(True)    # our switch turns it on again
    assert "Tyoaikaweleho" not in marks and autostart.is_on() is True
    marks["Tyoaikaweleho"] = (b"", reg.REG_BINARY)
    assert autostart.is_on() is True


@pytest.mark.parametrize("data, on", [
    (f'"{EXE.upper()}" --tray', True),
    (f"{EXE} --tray", True),          # by hand, without the quotes
    (EXE, True),
    (r'"D:\old\Tyoaikaweleho.exe" --tray', False),   # another copy of the app
    ("", False),
    (7, False),
])
def test_only_this_exe_counts(reg, data, on):
    _run(reg)["Tyoaikaweleho"] = (data, reg.REG_SZ)
    assert autostart.is_on() is on


def test_a_locked_registry_raises(reg):
    autostart.set_on(True)
    reg.locked = True
    for on in (True, False):
        with pytest.raises(OSError):
            autostart.set_on(on)


def test_not_available_from_source_or_elsewhere(reg, monkeypatch):
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert autostart.available() is False and autostart.is_on() is False
    with pytest.raises(OSError):
        autostart.set_on(True)
    assert _run(reg) == {}
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(autostart, "winreg", None)
    assert autostart.available() is False and autostart.is_on() is False
