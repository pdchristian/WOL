"""Build-Stempel testen — die Build-Nummer kommt aus Git, nicht aus einer Datei.

``tests/test_version_sync.py`` prüft die gepflegten Release-Linien (``X.Y.Z``).
Hier geht es um den zusätzlichen Build-Stempel ``X.Y.Z-<build>``, der beim Build
aus ``git rev-list --count HEAD`` erzeugt wird und auf allen Plattformen gleich
sein muss.
"""

import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import update_docs_version as sync  # noqa: E402
import write_build_info as wbi  # noqa: E402
from wol_app import build_info  # noqa: E402


@pytest.fixture
def stamp(tmp_path, monkeypatch):
    """Den erzeugten Build-Stempel in eine temporäre Datei legen."""
    module = tmp_path / "_build.py"
    monkeypatch.setattr(wbi, "BUILD_MODULE", module)
    monkeypatch.delenv(build_info.BUILD_ENV, raising=False)
    return module


def git_count() -> int:
    out = subprocess.run(["git", "rev-list", "--count", "HEAD"],
                         cwd=str(ROOT), capture_output=True, text=True).stdout
    return int(out.strip())


def test_number_comes_from_the_commit_not_the_machine(stamp):
    """Gleicher Commit -> gleiche Nummer, egal auf welcher Maschine gebaut wird."""
    number, _dirty = wbi.resolve_build()
    assert number == git_count()


def test_env_override_for_ci_and_shallow_copies(stamp):
    """``WOL_BUILD`` gewinnt (CI, Tarball-Exporte ohne .git)."""
    import os
    os.environ[build_info.BUILD_ENV] = "2454"
    try:
        number, _dirty = wbi.resolve_build()
    finally:
        del os.environ[build_info.BUILD_ENV]
    assert number == 2454


def test_stamped_binary_reports_the_number_without_git(stamp, monkeypatch):
    """Im eingefrorenen EXE/.app gibt es kein Git mehr: _build.py muss reichen."""
    number, dirty = wbi.resolve_build()
    display = wbi.write_build_module(number, dirty)
    assert display.startswith(f"{sync.read_version()}-{number}")

    stamp_ns = types.SimpleNamespace()
    exec(compile(stamp.read_text(encoding="utf-8"), str(stamp), "exec"),
         stamp_ns.__dict__)
    monkeypatch.setattr(build_info, "_generated", lambda: stamp_ns)
    assert stamp_ns.BUILD_NUMBER == number
    assert build_info.build_number() == number
    assert build_info.display_version("2.7.4").startswith(f"2.7.4-{number}")


def test_dirty_tree_is_marked_on_the_build(stamp, monkeypatch):
    """Uncommittete Änderungen machen einen Build sichtbar nicht reproduzierbar."""

    def fake_git(args: list[str]) -> str | None:
        return "2454" if args[:2] == ["rev-list", "--count"] else " M wol_app/config.py"

    monkeypatch.setattr(wbi, "git", fake_git)
    number, dirty = wbi.resolve_build()
    assert (number, dirty) == (2454, True)
    display = wbi.write_build_module(number, dirty)
    assert display == f"{sync.read_version()}-2454+dirty"
    assert "GIT_DIRTY = True" in stamp.read_text(encoding="utf-8")
    assert wbi.read_build_module(stamp)[2] == display


def test_dirty_display_appends_metadata(stamp, monkeypatch):
    monkeypatch.setattr(build_info, "build_number", lambda: 2454)
    monkeypatch.setattr(build_info, "is_dirty", lambda: True)
    assert build_info.display_version("2.7.4") == "2.7.4-2454+dirty"


def test_display_without_a_stamp_stays_the_release(stamp, monkeypatch):
    """Quell-Tarball ohne .git und ohne Stempel: Anzeige bleibt ``X.Y.Z``."""
    monkeypatch.setattr(build_info, "build_number", lambda: 0)
    monkeypatch.setattr(build_info, "is_dirty", lambda: False)
    assert build_info.display_version("2.7.4") == "2.7.4"


def test_generated_stamp_is_gitignored():
    """Der Stempel darf nicht ins Repo — sonst zählt er maschinenabhängig hoch."""
    probe = subprocess.run(["git", "check-ignore", "-q", "wol_app/_build.py"],
                           cwd=str(ROOT), capture_output=True, text=True)
    assert probe.returncode == 0, "wol_app/_build.py muss in .gitignore stehen"


def test_comparisons_never_see_the_build(stamp, monkeypatch):
    """Der Updater darf ``2.7.4-2454`` nicht für neuer als Release ``2.7.4`` halten."""
    from wol_app.updater import _parse_version

    monkeypatch.setattr(build_info, "build_number", lambda: 2454)
    assert build_info.release_only(build_info.display_version("2.7.4")) == "2.7.4"
    assert _parse_version(build_info.display_version("2.7.4")) == _parse_version("2.7.4")
    assert _parse_version("2.7.4-2454+dirty") == (2, 7, 4)
    # Nicht-numerische Vorab-Suffixe bleiben dagegen ungültig wie bisher.
    assert _parse_version("1.2.3-beta") == (0,)


def test_ios_project_patch_uses_the_same_number(tmp_path, monkeypatch):
    """iOS bekommt die Nummer in CURRENT_PROJECT_VERSION, nicht in die Release."""
    project = tmp_path / "project.yml"
    project.write_text('"MARKETING_VERSION": "2.7.4",\n'
                       '"CURRENT_PROJECT_VERSION": "12",\n'
                       '"CURRENT_PROJECT_VERSION": "6",\n', encoding="utf-8")
    monkeypatch.setattr(wbi, "IOS_PROJECT", project)
    wbi.patch_ios_project(2454)
    text = project.read_text(encoding="utf-8")
    assert '"CURRENT_PROJECT_VERSION": "2454"' in text
    assert text.count('"2454"') == 2
    assert '"MARKETING_VERSION": "2.7.4"' in text


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
