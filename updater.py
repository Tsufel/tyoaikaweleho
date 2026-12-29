import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request

from i18n import _
from services import net

_DOWNLOAD_TIMEOUT = 30  # seconds


class UpdateError(Exception):
    """Raised when an update download fails validation."""


# Called just before the update ends this process, which skips every normal
# way out. The app sets it to take its tray icon down.
before_exit = None

_TEMP_PREFIX = "weleho-update-"


def cleanup_old_exe():
    """Remove the .old exe left behind by a previous update, and installers
    downloaded by earlier updates (one still running is skipped)."""
    old = sys.executable + ".old"
    try:
        if os.path.exists(old):
            os.remove(old)
    except OSError:
        pass
    try:
        tmp_dir = tempfile.gettempdir()
        names = os.listdir(tmp_dir)
    except OSError:
        return
    for name in names:
        if name.startswith(_TEMP_PREFIX) and name.endswith(".exe"):
            try:
                os.remove(os.path.join(tmp_dir, name))
            except OSError:
                pass


def _parse_release(data: dict) -> tuple[str, str, str | None] | None:
    """Extract (version, exe_url, sha256_url) from a GitHub release API
    response. Returns None when the release has no .exe asset."""
    latest = data["tag_name"].lstrip("v")
    assets = data.get("assets", [])
    for asset in assets:
        if asset["name"].endswith(".exe"):
            sha_url = next(
                (a["browser_download_url"] for a in assets
                 if a["name"] == asset["name"] + ".sha256"),
                None,
            )
            return latest, asset["browser_download_url"], sha_url
    return None


def fetch_latest_release(timeout: int = 5) -> tuple[str, str, str | None] | None:
    """Query GitHub for the latest release. Returns (version, exe_url,
    sha256_url), or None when no release exists yet or the release has
    no .exe asset. Raises on other network or parse errors — callers
    decide whether to surface them."""
    from version import GITHUB_REPO
    url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
    req = urllib.request.Request(url, headers={"User-Agent": "Tyoaikaweleho"})
    try:
        with net.urlopen(req, timeout) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as exc:
        if exc.code == 404:   # repo has no published releases
            return None
        raise
    return _parse_release(data)


def download_page_url() -> str:
    """Releases page, for installing by hand when an in-app update can't."""
    from version import GITHUB_REPO
    return f"https://github.com/{GITHUB_REPO}/releases/latest"


def fetch_latest_dlc_version(timeout: int = 5) -> str:
    """Return the DLC version published on the dlc branch. Raises on
    network errors."""
    from version import GITHUB_REPO
    url = f"https://raw.githubusercontent.com/{GITHUB_REPO}/dlc/dlc_version.txt"
    req = urllib.request.Request(url, headers={"User-Agent": "Tyoaikaweleho"})
    with net.urlopen(req, timeout) as r:
        return r.read().decode().strip().split()[0]


def check_for_update(current_version: str, on_update_available):
    """Non-blocking background check against GitHub releases.

    Calls on_update_available(new_version, exe_url, sha256_url) on the
    calling thread if a newer .exe release is found. sha256_url is None
    when the release has no matching checksum asset. Network errors are
    silently ignored.
    """
    def _check():
        try:
            release = fetch_latest_release()
            if release and _is_newer(release[0], current_version):
                on_update_available(*release)
        except Exception:
            pass

    threading.Thread(target=_check, daemon=True).start()


def check_for_dlc_update(current_version: str, on_update_available):
    """Non-blocking background check against the dlc branch's dlc_version.txt.

    Calls on_update_available(new_version) if a newer DLC version is published.
    Network errors are silently ignored.
    """
    def _check():
        try:
            latest = fetch_latest_dlc_version()
            if _is_newer(latest, current_version):
                on_update_available(latest)
        except Exception:
            pass

    threading.Thread(target=_check, daemon=True).start()


def _is_newer(latest: str, current: str) -> bool:
    try:
        return (tuple(int(x) for x in latest.split("."))
                > tuple(int(x) for x in current.split(".")))
    except ValueError:
        return False


def _is_safe_download_url(url: str) -> bool:
    """Only allow release assets served over HTTPS from this app's own
    GitHub repository — anything else is rejected before download."""
    from version import GITHUB_REPO
    try:
        parts = urllib.parse.urlparse(url)
    except ValueError:
        return False
    return (parts.scheme == "https"
            and parts.hostname == "github.com"
            and parts.path.startswith(f"/{GITHUB_REPO}/releases/download/"))


def _download_to(url: str, dest_path: str, timeout: int = _DOWNLOAD_TIMEOUT):
    req = urllib.request.Request(url, headers={"User-Agent": "Tyoaikaweleho"})
    with net.urlopen(req, timeout) as r, \
            open(dest_path, "wb") as f:
        try:
            expected = int(r.headers.get("Content-Length") or -1)
        except ValueError:
            expected = -1
        written = 0
        while True:
            chunk = r.read(64 * 1024)
            if not chunk:
                break
            f.write(chunk)
            written += len(chunk)
    # HTTPResponse.read(n) returns b"" (no IncompleteRead) when the server
    # hangs up early, so a cut-off installer would otherwise be launched
    # whenever the release has no .sha256 asset to catch it.
    if expected >= 0 and written != expected:
        raise UpdateError(
            _("Download was incomplete ({written} of {expected} bytes) — update aborted.",
              written=written, expected=expected))


def _fetch_expected_sha256(sha256_url: str) -> str:
    """Download a .sha256 asset and return the hex digest it contains."""
    req = urllib.request.Request(sha256_url, headers={"User-Agent": "Tyoaikaweleho"})
    with net.urlopen(req, _DOWNLOAD_TIMEOUT) as r:
        text = r.read().decode("utf-8", errors="replace")
    # Format: "<hex digest>" or "<hex digest>  <filename>"
    token = text.strip().split()[0].lower()
    if len(token) != 64 or any(c not in "0123456789abcdef" for c in token):
        raise UpdateError(_("Checksum file is malformed."))
    return token


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(64 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def apply_update(download_url: str, sha256_url: str | None = None):
    """Download the new installer, verify it, and run it silently.

    Raises UpdateError if the URL is not a release asset of this app's
    repository or the checksum does not match. The Inno Setup installer
    handles overwriting the app, closing the running instance
    (/CLOSEAPPLICATIONS), and relaunching afterwards (its [Run] section
    starts the app after a silent install). No-op when running from
    Python source.
    """
    if not getattr(sys, "frozen", False):
        return

    if not _is_safe_download_url(download_url):
        raise UpdateError(_("Update download URL is not trusted — update aborted."))
    # every release ships <installer>.exe.sha256; one without it can't be
    # verified, so it is never run
    if not sha256_url:
        raise UpdateError(_(
            "This release has no checksum file, so the installer can't be "
            "verified — update aborted. Download it from the releases page instead."))
    if not _is_safe_download_url(sha256_url):
        raise UpdateError(_("Checksum URL is not trusted — update aborted."))

    fd, tmp = tempfile.mkstemp(prefix=_TEMP_PREFIX, suffix=".exe")
    os.close(fd)
    try:
        _download_to(download_url, tmp)
        expected = _fetch_expected_sha256(sha256_url)
        actual = _file_sha256(tmp)
        if expected != actual:
            raise UpdateError(_(
                "Installer checksum mismatch — the download may be "
                "corrupted or tampered with. Update aborted."))
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise

    # /SILENT      — no wizard UI
    # /CLOSEAPPLICATIONS — gracefully closes the running instance before install
    # /RESTARTAPPLICATIONS — harmless but not what relaunches us: we exit
    #   before Setup's Restart Manager step, so installer.iss [Run] does it
    subprocess.Popen([tmp, "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"])
    # os._exit (not sys.exit) so the interpreter drops all file/DLL handles
    # immediately instead of unwinding through normal Python/Tk teardown —
    # that delay is what lets the installer's file-replace race a handle
    # (e.g. _internal\pyexpat.pyd) still held by our own shutting-down process.
    if before_exit is not None:
        try:
            before_exit()
        except Exception:
            pass  # Setup is already waiting for this process to end
    os._exit(0)
