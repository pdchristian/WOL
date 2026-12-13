"""Build-Nummer — identifiziert den Quellcode, aus dem gebaut wurde.

Die Release-Nummer (``__version__`` / ``MOBILE_VERSION``) bleibt ``X.Y.Z`` und
wird in ``wol_app/__init__.py`` gepflegt. Die Build-Nummer wird **nicht**
gepflegt, sondern aus Git abgeleitet::

    BUILD = git rev-list --count HEAD

Das ist auf Windows, macOS, Ubuntu, Android und iOS automatisch dieselbe Zahl,
solange aus demselben Commit gebaut wird — ohne Zählerdatei im Repo und ohne
abgestimmte Build-Uhr. Ein Commit hochzählen ist dabei gewollt: *gleicher Code
= gleicher Build*, zwei Neu-Builds desselben Commits erhalten dieselbe Nummer.

Reihenfolge der Beschaffung:

1. ``WOL_BUILD`` (Build-Skript/CI setzt sie explizit)
2. ``wol_app/_build.py`` — beim Build generiert; im eingefrorenen EXE/.app gibt
   es kein Git mehr, deshalb muss die Zahl dort stehen
3. ``git rev-list --count HEAD`` (Entwicklung direkt aus dem Checkout)
4. ``0`` = kein Build-Stempel (Quell-Tarball ohne ``.git``)

**Wichtige Regel:** Build-Nummern gehören nur in die *Anzeige*. Alle
Versionsvergleiche (Updater, macOS-Payload-Abgleich, Installer-Registry) sehen
ausschließlich ``X.Y.Z`` — sonst hält der Updater ``2.7.4-223`` für neuer als
``2.7.4-222``. dafür ist :func:`release_only` da.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

#: Build-Nummer von außen setzen (Build-Skripte, CI).
BUILD_ENV = "WOL_BUILD"

_REPO_ROOT = Path(__file__).resolve().parents[1]


def _git(args: list[str]) -> str | None:
    """Git-Ausgabe oder ``None`` (kein Git, kein Checkout, Timeout)."""
    try:
        result = subprocess.run(
            ["git", *args], cwd=str(_REPO_ROOT),
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def _generated() -> Any | None:
    """Das beim Build erzeugte Modul ``wol_app._build`` (oder ``None``)."""
    try:
        from . import _build  # erzeugt von write_build_info.py
    except ImportError:
        return None
    return _build


def build_number() -> int:
    """Die mit den Commits wachsende Build-Nummer, ``0`` wenn unbestimmt.

    Aktuell dreistellig (223 Commits) und wächst natürlich weiter — eine feste
    Breite würde zu ``git rev-list`` nicht passen.
    """
    env = os.environ.get(BUILD_ENV, "").strip()
    if env.lstrip("+").isdigit():
        return int(env.lstrip("+"))
    gen = _generated()
    value = getattr(gen, "BUILD_NUMBER", None) if gen is not None else None
    if isinstance(value, int) and value >= 0:
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    count = _git(["rev-list", "--count", "HEAD"])
    return int(count) if count and count.isdigit() else 0


def is_dirty() -> bool:
    """True, wenn zum Build-Zeitpunkt uncommittete Änderungen vorlagen."""
    gen = _generated()
    if gen is not None:
        return bool(getattr(gen, "GIT_DIRTY", False))
    status = _git(["status", "--porcelain"])
    return bool(status)


def display_version(version: str | None = None, *, dirty_suffix: bool = True) -> str:
    """Anzeige-Version ``2.7.4-223`` (Beiwort ``+dirty`` nie bei Vergleichen).

    Ohne Build-Stempel (Entwicklung, Quell-Tarball) bleibt es beim reinen
    ``X.Y.Z``, damit Bestände wie ``assert __version__ in label`` stabil bleiben.
    """
    if version is None:
        from . import __version__
        version = __version__
    build = build_number()
    if build <= 0:
        return version
    out = f"{version}-{build}"
    if dirty_suffix and is_dirty():
        out += "+dirty"
    return out


def release_only(version: str) -> str:
    """Build- und Pre-Release-Suffix entfernen: ``2.7.4-223+dirty`` -> ``2.7.4``.

    Vor jedem Versionsvergleich anwenden, wenn die Zeichenkette irgendwo
    herkommen kann, wo angezeigt wurde (About-Dialog, Logfile, Bridge).
    """
    if not isinstance(version, str):
        return version
    return version.split("+", 1)[0].split("-", 1)[0].strip()
