"""Tests for the installer helper's non-interactive config validation/import.

These are the custom actions behind the Inno Setup "Configuration" page
(installer.py --validate-config / --import-config): validate gate on the
page, import in ssPostInstall after --fix-permissions.
"""

import json
import sys
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("installer.py is a Windows-only helper (winreg)",
                allow_module_level=True)

import installer  # noqa: E402  (project root added by tests/conftest.py)


@pytest.fixture()
def fake_home(tmp_path, monkeypatch):
    """Redirect the default ConfigManager location (~/.wol_app) into tmp."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    import wol_app.config as cfg
    monkeypatch.setattr(cfg, "ensure_user_data_dir",
                        lambda d: d.mkdir(parents=True, exist_ok=True))
    monkeypatch.setattr(cfg, "_fix_directory_permissions", lambda d: None)
    return home


def _write(tmp_path, name, data):
    p = tmp_path / name
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


class TestValidateConfig:
    def test_accepts_export_format(self, tmp_path):
        p = _write(tmp_path, "devices.json", [
            {"name": "PC1", "mac": "AA:BB:CC:DD:EE:01", "ip": "192.168.1.10"},
        ])
        assert installer.cmd_validate_config(str(p)) == 0

    def test_tolerates_invalid_rows(self, tmp_path):
        # Row-level problems (bad MAC) are skipped during the import, so the
        # file as a whole stays importable.
        p = _write(tmp_path, "devices.json", [
            {"name": "Good", "mac": "AA:BB:CC:DD:EE:02"},
            {"name": "Bad", "mac": "not-a-mac"},
        ])
        assert installer.cmd_validate_config(str(p)) == 0

    def test_rejects_missing_file(self, tmp_path):
        assert installer.cmd_validate_config(str(tmp_path / "none.json")) == 1

    def test_rejects_empty_path(self):
        assert installer.cmd_validate_config("") == 1

    def test_rejects_non_list(self, tmp_path):
        p = tmp_path / "bad.json"
        p.write_text('{"devices": []}', encoding="utf-8")
        assert installer.cmd_validate_config(str(p)) == 1

    def test_rejects_broken_json(self, tmp_path):
        p = tmp_path / "broken.json"
        p.write_text("no json [", encoding="utf-8")
        assert installer.cmd_validate_config(str(p)) == 1

    def test_rejects_file_without_complete_entries(self, tmp_path):
        assert installer.cmd_validate_config(str(_write(
            tmp_path, "devices.json", []))) == 1
        assert installer.cmd_validate_config(str(_write(
            tmp_path, "devices2.json", [{"name": "no mac here"}]))) == 1


class TestImportConfig:
    def test_writes_devices_to_user_config(self, fake_home, tmp_path):
        src = _write(tmp_path, "devices.json", [
            {"name": "PC1", "mac": "AA:BB:CC:DD:EE:01",
             "ip": "10.0.0.5", "username": "u1", "password": "secret"},
        ])
        assert installer.cmd_import_config(str(src)) == 0

        from wol_app.config import ConfigManager
        cm = ConfigManager(config_path=str(fake_home / ".wol_app" / "config.json"))
        devs = {d["name"]: d for d in cm.get_devices()}
        assert devs["PC1"]["mac"] == "AA:BB:CC:DD:EE:01"
        assert devs["PC1"]["ip"] == "10.0.0.5"
        assert devs["PC1"]["username"] == "u1"
        # Decrypted back through the same user's store (DPAPI round-trip).
        assert devs["PC1"]["password"] == "secret"
        assert (fake_home / ".wol_app" / "config.json").exists()

    def test_skips_invalid_rows(self, fake_home, tmp_path):
        src = _write(tmp_path, "devices.json", [
            {"name": "Good", "mac": "AA:BB:CC:DD:EE:02"},
            {"name": "Bad", "mac": "not-a-mac"},
        ])
        assert installer.cmd_import_config(str(src)) == 0
        from wol_app.config import ConfigManager
        cm = ConfigManager(config_path=str(fake_home / ".wol_app" / "config.json"))
        assert [d["name"] for d in cm.get_devices()] == ["Good"]

    def test_rerun_does_not_duplicate(self, fake_home, tmp_path):
        src = _write(tmp_path, "devices.json",
                     [{"name": "PC1", "mac": "AA:BB:CC:DD:EE:03"}])
        assert installer.cmd_import_config(str(src)) == 0
        assert installer.cmd_import_config(str(src)) == 0
        from wol_app.config import ConfigManager
        cm = ConfigManager(config_path=str(fake_home / ".wol_app" / "config.json"))
        assert len(cm.get_devices()) == 1

    def test_existing_secrets_survive_import(self, fake_home, tmp_path):
        """An installer devices.json never overwrites password/API key."""
        from wol_app.config import ConfigManager
        cfg_path = fake_home / ".wol_app" / "config.json"
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cm = ConfigManager(config_path=str(cfg_path))
        d = cm.add_device("PC1", "AA:BB:CC:DD:EE:09")
        cm.update_device(d["id"], password="local-pw", ip="192.168.1.5")
        cm.set_device_api_key(d["id"], "local-key")

        src = _write(tmp_path, "devices.json", [
            {"name": "PC1", "mac": "AA:BB:CC:DD:EE:09", "ip": "10.0.0.9",
             "username": "u", "password": "file-pw", "api_key": "file-key"},
        ])
        assert installer.cmd_import_config(str(src)) == 0

        cm2 = ConfigManager(config_path=str(fake_home / ".wol_app" / "config.json"))
        dev = cm2.get_device_by_name("PC1")
        assert dev["password"] == "local-pw"
        assert ConfigManager.get_device_api_key(dev) == "local-key"
        # Public fields still merge normally.
        assert dev["ip"] == "10.0.0.9"
        assert dev["username"] == "u"

    def test_invalid_file_returns_1(self, fake_home, tmp_path):
        p = tmp_path / "broken.json"
        p.write_text("{ not json", encoding="utf-8")
        assert installer.cmd_import_config(str(p)) == 1

    def test_missing_file_returns_1(self, fake_home, tmp_path):
        assert installer.cmd_import_config(str(tmp_path / "none.json")) == 1


class TestDispatch:
    """The new flags must be reachable through the custom-action parser."""

    def test_validate_flag_dispatches(self, tmp_path):
        p = _write(tmp_path, "devices.json",
                   [{"name": "PC1", "mac": "AA:BB:CC:DD:EE:04"}])
        assert installer._dispatch_custom_action(
            ["--validate-config", str(p)]) == 0
        assert installer._dispatch_custom_action(
            ["--validate-config", str(tmp_path / "none.json")]) == 1

    def test_import_flag_dispatches(self, fake_home, tmp_path):
        src = _write(tmp_path, "devices.json",
                     [{"name": "PC1", "mac": "AA:BB:CC:DD:EE:05"}])
        assert installer._dispatch_custom_action(
            ["--import-config", str(src)]) == 0
