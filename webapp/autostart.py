"""Start with Windows: one value under HKCU\\...\\Run that starts this exe with
--tray. The registry is the only place it's kept, so Settings shows what
Windows will really do, and data.json moved to another PC doesn't bring it."""

import os
import sys

from i18n import _

try:
    import winreg
except ImportError:  # not on Windows
    winreg = None

VALUE_NAME = "Tyoaikaweleho"   # also in installer.iss, which deletes it on uninstall
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# Task Manager's (and Settings → Startup apps') on/off switch: the first byte
# is odd while the entry is disabled
APPROVED_KEY = (r"Software\Microsoft\Windows\CurrentVersion\Explorer"
                r"\StartupApproved\Run")


def available() -> bool:
    """Only the packaged exe can start by itself."""
    return winreg is not None and bool(getattr(sys, "frozen", False))


def command() -> str:
    return f'"{sys.executable}" --tray'


def _read(key_path: str):
    """(data, type) of our value, or None when there is none."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            return winreg.QueryValueEx(key, VALUE_NAME)
    except OSError:
        return None


def _delete(key_path: str):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0,
                            winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, VALUE_NAME)
    except FileNotFoundError:
        pass


def _program(cmd: str) -> str:
    """The exe a Run value starts: the quoted part, or what's before the
    first switch when someone wrote it without quotes."""
    cmd = cmd.strip()
    if cmd.startswith('"'):
        return cmd[1:].split('"', 1)[0]
    return cmd.split(" --", 1)[0].strip()


def _same_file(a: str, b: str) -> bool:
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def is_on() -> bool:
    """Windows will start this very exe at sign-in."""
    if not available():
        return False
    found = _read(RUN_KEY)
    if found is None or not isinstance(found[0], str):
        return False
    program = _program(os.path.expandvars(found[0]))
    if not program or not _same_file(program, sys.executable):
        return False
    mark = _read(APPROVED_KEY)
    return not (mark is not None and isinstance(mark[0], bytes) and mark[0]
                and mark[0][0] & 1)


def set_on(on: bool):
    """Raises OSError when the registry can't be written."""
    if not available():
        # python.exe --tray at every sign-in would be no use to anyone
        raise OSError(_("Only the installed app can start with Windows."))
    if not on:
        _delete(RUN_KEY)
        return
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, command())
    # turned off in Task Manager before: our switch means on again
    _delete(APPROVED_KEY)
