"""Auto-Update Module for Wake-on-LAN Manager.

Checks GitHub Releases for a newer version and notifies the user.
Uses only stdlib (urllib) — no external dependencies required.
"""

import json
import logging
import re
import ssl
import tempfile
from typing import Any
from urllib.request import Request, urlopen

from PyQt6.QtCore import QObject, pyqtSignal

_logger = logging.getLogger("wol_app.updater")

GITHUB_RELEASES_URL = "https://api.github.com/repos/pdchristian/WOL/releases/latest"
USER_AGENT = "Wake-on-LAN-Manager"
# GitHub-Antworten brauchen unterwegs gern 3–6 s; 2 s liessen die Prüfung bei
# normalen Verbindungen regelmaessig in den Fehlerpfad laufen.
REQUEST_TIMEOUT_SECONDS = 12


def build_ssl_context() -> ssl.SSLContext:
    """SSLContext with usable CA trust anchors for GitHub's TLS endpoints.

    Windows reads the system certificate store and Ubuntu uses the distro CA
    bundle, so ``ssl.create_default_context()`` works there. The python.org
    framework build used by the macOS .app has an *empty* OpenSSL CA directory
    (``etc/openssl/cert.pem`` is missing until "Install Certificates.command"
    was run once), which made every update check die with
    ``CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate``.

    Fall back to certifi's bundle (shipped in the frozen bundles by the
    ``hook-certifi`` contrib hook) whenever the platform store yields no
    anchors. If neither is available the default context is returned so the
    caller still fails through its normal error path instead of crashing.
    """
    ctx: ssl.SSLContext = ssl.create_default_context()
    if ctx.get_ca_certs():
        return ctx
    try:
        import certifi
    except ImportError:  # pragma: no cover - certifi is a hard requirement
        _logger.warning(
            "Keine System-Zertifikate gefunden und certifi nicht installiert — "
            "Update-Check wird vermutlich mit CERTIFICATE_VERIFY_FAILED scheitern.")
        return ctx
    ctx.load_verify_locations(cafile=certifi.where())
    _logger.info("TLS: Zertifikate aus certifi geladen (%s).", certifi.where())
    return ctx


def normalize_tag(tag: str) -> str:
    """Normalize a GitHub release tag like 'v2.3.5' or 'v.2.3.5' to '2.3.5'.

    GitHub-Tags können sowohl ``v2.3.5`` als auch ``v.2.3.5`` lauten; neben dem
    ``v``/``V``-Präfix müssen daher auch führende Punkte entfernt werden, sonst
    zerfällt die Versionsnummer beim Vergleich in ein leading-leeres Segment.
    """
    if not tag or not isinstance(tag, str):
        return ""
    return tag.strip().lstrip("vV").lstrip(".")


def _parse_version(version_str: str) -> tuple:
    """Parse a version string like '1.2.3' or 'v1.2.3' into a comparable tuple.

    Normalizes to at least 3 numeric segments (e.g. ``1.2`` -> ``(1, 2, 0)``).
    Returns ``(0,)`` for invalid inputs so they are never treated as a valid
    newer version.

    A build stamp is dropped first: releases are ``X.Y.Z`` while a built binary
    may report ``X.Y.Z-2454`` (or ``+dirty``) in the UI. Comparing those with the
    GitHub tag would report an update on every single build. A non-numeric
    suffix (``1.2.3-beta``) is still rejected.
    """
    if not version_str or not isinstance(version_str, str):
        return (0,)
    try:
        clean: str = re.sub(r"[-+]\d{1,9}(?:\+[\w.+-]+)?$", "",
                            normalize_tag(version_str))
        parts: list[int] = [int(part) for part in clean.split(".")]
        # Reject any non-numeric segment (e.g. "1.2.3-beta")
        if len(parts) == 0:
            return (0,)
        # Normalize to at least 3 segments for stable comparisons
        while len(parts) < 3:
            parts.append(0)
        return tuple(parts[:3])
    except (ValueError, AttributeError):
        return (0,)


class UpdateChecker(QObject):
    """Background worker that queries the GitHub API for the latest release.

    Usage:
        checker = UpdateChecker(current_version="1.0.0")
        thread = QThread()
        checker.moveToThread(thread)
        thread.started.connect(checker.run)
        checker.finished.connect(on_update_check_finished)
        checker.finished.connect(thread.quit)
        thread.start()
    """

    # Signals: (release_info_dict | None, has_update: bool)
    finished = pyqtSignal(object, bool)

    def __init__(self, current_version: str) -> None:
        super().__init__()
        self.current_version: str = current_version
        self._cancel = False

    def cancel(self) -> None:
        """Signal the worker to cancel the current operation."""
        self._cancel = True

    def run(self) -> None:
        """Fetch the latest release from GitHub and compare versions."""
        try:
            req = Request(
                GITHUB_RELEASES_URL,
                headers={"Accept": "application/vnd.github.v3+json", "User-Agent": USER_AGENT},
            )
            with urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS,
                         context=build_ssl_context()) as response:
                if self._cancel:
                    self.finished.emit(None, False)
                    return
                release = json.loads(response.read().decode("utf-8"))

            latest_version = normalize_tag(release.get("tag_name", ""))
            has_update: bool = _parse_version(latest_version) > _parse_version(self.current_version)
            self.finished.emit(release, has_update)
        except Exception as exc:
            # Network error or parse error — silently report no update, but keep
            # a trace: the auto-check shows nothing, so the log is the only hint.
            _logger.warning("Automatische Update-Prüfung fehlgeschlagen: %s", exc)
            self.finished.emit(None, False)


class DownloadWorker(QObject):
    """Background worker for downloading an installer file from GitHub.

    Signals:
        progress: (current_bytes, total_bytes)
        finished: (temp_file_path: str)
        error: (message: str)
    """

    progress = pyqtSignal(int, int)   # (downloaded, total)
    finished = pyqtSignal(str)        # temp_file_path
    error = pyqtSignal(str)           # error message

    def __init__(self, download_url: str) -> None:
        super().__init__()
        self.download_url: str = download_url

    def run(self) -> None:
        try:
            req = Request(
                self.download_url,
                headers={"User-Agent": USER_AGENT},
            )
            with urlopen(req, timeout=30, context=build_ssl_context()) as response:
                total = int(response.headers.get("Content-Length", 0))
                downloaded = 0

                # Write to a temp file with .exe extension
                fd, temp_path = tempfile.mkstemp(suffix=".exe")
                try:
                    with open(fd, "wb") as f:
                        while True:
                            chunk = response.read(65536)
                            if not chunk:
                                break
                            f.write(chunk)
                            downloaded += len(chunk)
                            self.progress.emit(downloaded, total)
                except Exception:
                    # Close fd on error
                    import os
                    os.close(fd)
                    raise

            self.finished.emit(temp_path)
        except Exception as e:
            self.error.emit(str(e))


def check_for_updates_sync(current_version: str) -> tuple[Any, bool] | None:
    """Synchronous helper that returns (release_info, has_update).

    Returns ``None`` when the check itself failed (no internet, blocked or
    proxied ``api.github.com``, GitHub API rate limit, malformed response).
    That tri-state matters: a failed check must never be reported as "you are
    on the latest version" — exactly what the manual update check relies on.

    Suitable for quick manual checks where a full thread setup is overkill
    and the call is already user-triggered.
    """
    try:
        req = Request(
            GITHUB_RELEASES_URL,
            headers={"Accept": "application/vnd.github.v3+json", "User-Agent": USER_AGENT},
        )
        with urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS,
                     context=build_ssl_context()) as response:
            release = json.loads(response.read().decode("utf-8"))

        latest_version = normalize_tag(release.get("tag_name", ""))
        has_update: bool = _parse_version(latest_version) > _parse_version(current_version)
        return release, has_update
    except Exception as exc:
        _logger.warning("Manuelle Update-Prüfung fehlgeschlagen: %s", exc)
        return None
