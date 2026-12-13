"""Build-Nummer ermitteln und in die Build-Dateien schreiben (alle Plattformen).

Einmal pro Plattform-Build aufrufen — die Zahl kommt aus Git und ist damit auf
jeder Maschine für denselben Commit identisch::

    BUILD = git rev-list --count HEAD        # Überschreiben mit WOL_BUILD=<n>

Das Skript

  1. ermittelt die Build-Nummer und warnt bei unverschmutztem Arbeitsbaum
     (``git status`` nicht leer -> Build bekommt den Zusatz ``+dirty``),
  2. schreibt ``wol_app/_build.py`` (gitignoret) — im eingefrorenen EXE/.app
     gibt es kein Git mehr, dort muss die Zahl stehen,
  3. patcht auf Wunsch ``CURRENT_PROJECT_VERSION`` in ``ios/project.yml``
     (``--ios``), damit ``xcodegen generate`` auf dem Mac den Build übernimmt.

Android liest die Nummer selbst (``-PwolBuild=<n>``, Fallback: Umgebungsvariable
``WOL_BUILD`` oder ``git`` in ``build.gradle.kts``); Ubuntu/macOS/Windows fragen
sie hier ab::

    BUILD="$(python write_build_info.py --print)"

Ausgabe mit ``--print`` ist *nur* die Zahl (Meldungen gehen nach stderr), damit
Shell-Skripte sie in eine Variable lesen können.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import subprocess
import sys
from pathlib import Path

import update_docs_version as sync
from wol_app.build_info import BUILD_ENV

ROOT = Path(__file__).resolve().parent
BUILD_MODULE = ROOT / "wol_app" / "_build.py"
IOS_PROJECT = ROOT / "ios" / "project.yml"


def git(args: list[str]) -> str | None:
    try:
        result = subprocess.run(["git", *args], cwd=str(ROOT),
                                capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def resolve_build(strict: bool = True) -> tuple[int, bool]:
    """(Build-Nummer, dirty). Reihenfolge: ``WOL_BUILD`` -> Git -> Abbruch."""
    env = (os.environ.get(BUILD_ENV) or "").strip()
    if env:
        if not env.isdigit():
            raise SystemExit(f"ERROR: {BUILD_ENV}={env!r} ist keine Zahl")
        number = int(env)
        source = f"{BUILD_ENV}-Umgebung"
    else:
        count = git(["rev-list", "--count", "HEAD"])
        if not count or not count.isdigit():
            if strict:
                raise SystemExit(
                    "ERROR: Build-Nummer nicht ermittelbar — Git fehlt oder "
                    f"kein Checkout. Setze {BUILD_ENV}=<n> oder baue aus dem "
                    "Git-Checkout.")
            number, source = 0, "kein Git"
        else:
            number, source = int(count), "git rev-list --count HEAD"
    dirty = bool(git(["status", "--porcelain"]))
    print(f"Build-Nummer: {number} ({source})", file=sys.stderr)
    if dirty:
        print("WARNUNG: Arbeitsbaum ist nicht sauber (git status) — der Build "
              "erhält '+dirty' und ist nicht reproduzierbar. Für Releases erst "
              "committen und taggen.", file=sys.stderr)
    return number, dirty


def write_build_module(number: int, dirty: bool) -> str:
    """Schreibt ``wol_app/_build.py`` und gibt die Anzeige-Version zurück."""
    release = sync.read_version()
    display = f"{release}-{number}" + ("+dirty" if dirty else "") if number else release
    describe = git(["describe", "--tags", "--always"]) or "unbekannt"
    sha = git(["rev-parse", "HEAD"]) or "unbekannt"
    stamp = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    BUILD_MODULE.write_text(
        '"""GENERIERT von write_build_info.py — nicht editieren, nicht committen.\n'
        f'\nQuelle: git rev-list --count HEAD (Repo-Stand {describe}).\n'
        '"""\n\n'
        f"BUILD_NUMBER = {number}\n"
        f'RELEASE = "{release}"\n'
        f'DISPLAY = "{display}"\n'
        f'GIT_SHA = "{sha}"\n'
        f'GIT_DESCRIBE = "{describe}"\n'
        f"GIT_DIRTY = {bool(dirty)}\n"
        f'BUILT_AT = "{stamp}"\n',
        encoding="utf-8",
    )
    print(f"  wrote {BUILD_MODULE.name} in {BUILD_MODULE.parent} -> {display}",
          file=sys.stderr)
    return display


def read_build_module(path: Path = BUILD_MODULE) -> tuple[int, str, str]:
    """(Build-Nummer, Release, Anzeige) aus einem erzeugten Stempel lesen."""
    ns: dict[str, object] = {}
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), ns)
    return int(ns["BUILD_NUMBER"]), str(ns["RELEASE"]), str(ns["DISPLAY"])


def patch_ios_project(number: int) -> None:
    """``CURRENT_PROJECT_VERSION`` in ``ios/project.yml`` auf *number* setzen."""
    if not IOS_PROJECT.exists():
        print(f"  SKIP ios/project.yml (nicht gefunden)", file=sys.stderr)
        return
    text = IOS_PROJECT.read_text(encoding="utf-8")
    new_text, count = re.subn(
        r'("CURRENT_PROJECT_VERSION":\s*")\d+(")',
        rf'\g<1>{number}\g<2>',
        text,
    )
    if count == 0:
        print("WARNUNG: CURRENT_PROJECT_VERSION in ios/project.yml nicht gefunden",
              file=sys.stderr)
        return
    if new_text != text:
        IOS_PROJECT.write_text(new_text, encoding="utf-8")
    print(f"  patched ios/project.yml: CURRENT_PROJECT_VERSION = {number} "
          f"({count} Ziel/targets)", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--print", action="store_true", dest="quiet",
                        help="Nur die Build-Nummer auf stdout ausgeben.")
    parser.add_argument("--ios", action="store_true",
                        help="Aktuellen Wert in ios/project.yml setzen "
                             "(vor 'xcodegen generate' auf dem Mac).")
    parser.add_argument("--allow-no-git", action="store_true",
                        help="Ohne Git mit Build-Nummer 0 weitermachen.")
    args = parser.parse_args(argv)

    number, dirty = resolve_build(strict=not args.allow_no_git)
    write_build_module(number, dirty)
    if args.ios:
        patch_ios_project(number)

    if args.quiet:
        print(number)
    else:
        print(f"BUILD={number}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
