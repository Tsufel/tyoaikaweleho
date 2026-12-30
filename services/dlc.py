"""Secure install/remove of the optional Image OCR DLC.

The DLC is a single Python file (image_ocr.py) published on the repo's
``dlc`` branch alongside ``dlc_version.txt``. Because the DLC is executable
code, the download is verified against a SHA-256 hash published in
``dlc_version.txt`` (format: ``<version> <sha256>`` on the first line; without
a hash nothing is installed) and only moved into place atomically once it is
complete and valid. Run from source, image_ocr.py is part of the checkout and
the app leaves it alone.
"""
import hashlib
import importlib
import os
import sys
import tempfile
import urllib.parse
import urllib.request

from i18n import _
from services import net

_DOWNLOAD_TIMEOUT = 30  # seconds

DLC_FILENAME = "image_ocr.py"


class DlcError(Exception):
    """Raised when a DLC download fails or fails validation."""


def load_module():
    """Import and return the optional image_ocr DLC module, or None when
    it isn't installed (or its dependencies are missing)."""
    try:
        import image_ocr
        return image_ocr
    except ImportError:
        return None


_REQUIRED = ("extract_entries_from_image", "save_confirmed_entries")
_status: dict | None = None
_module = None


def _load() -> dict:
    global _module
    _module = None
    if not is_installed():
        return {"state": "missing", "version": None, "error": None}
    try:
        import image_ocr
    except Exception as exc:   # ImportError for missing deps, or a broken file
        return {"state": "incompatible", "version": None, "error": str(exc)}
    version = getattr(image_ocr, "__version__", None)
    missing = [n for n in _REQUIRED if not callable(getattr(image_ocr, n, None))]
    if missing:
        return {"state": "incompatible", "version": version,
                "error": _("missing {names}", names=", ".join(missing))}
    _module = image_ocr
    return {"state": "ok", "version": version, "error": None}


def load_status() -> dict:
    """{state: 'missing'|'ok'|'incompatible', version, error}, computed on
    first call and cached until reload()."""
    global _status
    if _status is None:
        _status = _load()
    return dict(_status)


def module():
    """The loaded DLC module when load_status() is 'ok', else None."""
    load_status()
    return _module


def reload() -> dict:
    """Re-import the DLC (after install/remove) and return the new status."""
    global _status
    sys.modules.pop("image_ocr", None)
    importlib.invalidate_caches()
    _status = None
    return load_status()


def dlc_path() -> str:
    """Where the DLC file must live: next to the exe when frozen,
    next to the source tree otherwise."""
    if getattr(sys, "frozen", False):
        return os.path.join(os.path.dirname(sys.executable), DLC_FILENAME)
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), DLC_FILENAME)


def managed() -> bool:
    """True when the app may install and remove the DLC: only the installed
    app. From source, dlc_path() is the repository's own image_ocr.py."""
    return bool(getattr(sys, "frozen", False))


def check_managed():
    """Raise DlcError unless managed()."""
    if not managed():
        raise DlcError(_(
            "The Image OCR DLC is part of the source folder here, so it "
            "can't be installed or removed from the app."))


def is_installed() -> bool:
    return os.path.exists(dlc_path())


def _check_repo_configured() -> str:
    try:
        from version import GITHUB_REPO
    except ImportError:
        GITHUB_REPO = ""
    if not GITHUB_REPO or "YOUR_GITHUB_USERNAME" in GITHUB_REPO:
        raise DlcError(_(
            "The GitHub repository hasn't been set up yet.\n"
            "Update GITHUB_REPO in version.py first."))
    return GITHUB_REPO


def _is_safe_url(url: str, repo: str) -> bool:
    try:
        parts = urllib.parse.urlparse(url)
    except ValueError:
        return False
    return (parts.scheme == "https"
            and parts.hostname == "raw.githubusercontent.com"
            and parts.path.startswith(f"/{repo}/dlc/"))


def _fetch(url: str, repo: str) -> bytes:
    if not _is_safe_url(url, repo):
        raise DlcError(_("DLC download URL is not trusted — install aborted."))
    req = urllib.request.Request(url, headers={"User-Agent": "Tyoaikaweleho"})
    with net.urlopen(req, _DOWNLOAD_TIMEOUT) as r:
        return r.read()


def fetch_expected_hash(repo: str) -> str | None:
    """Return the published SHA-256 of the current DLC, or None when
    dlc_version.txt holds only a version."""
    url = f"https://raw.githubusercontent.com/{repo}/dlc/dlc_version.txt"
    fields = _fetch(url, repo).decode("utf-8", errors="replace").strip().split()
    if len(fields) < 2:
        return None
    token = fields[1].lower()
    if len(token) != 64 or any(c not in "0123456789abcdef" for c in token):
        raise DlcError(_("Published DLC checksum is malformed."))
    return token


def install() -> bool:
    """Download, verify, and atomically install the DLC.

    Returns True: what got installed was hash-verified. Raises DlcError on
    any failure, a missing hash included — the previous DLC file (if any)
    is left untouched.
    """
    check_managed()
    repo = _check_repo_configured()
    expected = fetch_expected_hash(repo)
    if expected is None:
        raise DlcError(_(
            "The DLC has no published checksum, so it was not installed."))
    payload = _fetch(
        f"https://raw.githubusercontent.com/{repo}/dlc/{DLC_FILENAME}", repo)
    if hashlib.sha256(payload).hexdigest() != expected:
        raise DlcError(_(
            "DLC checksum mismatch — the download may be corrupted "
            "or tampered with. Install aborted."))

    dest = dlc_path()
    fd, tmp = tempfile.mkstemp(suffix=".py", dir=os.path.dirname(dest))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(payload)
        os.replace(tmp, dest)
    except OSError as exc:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise DlcError(_("Could not write DLC file: {error}", error=exc)) from exc
    return True


def remove():
    """Delete the installed DLC file. Raises DlcError on failure."""
    check_managed()
    try:
        os.remove(dlc_path())
    except OSError as exc:
        raise DlcError(_("Could not remove DLC file: {error}", error=exc)) from exc
