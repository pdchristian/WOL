"""Tests for the Qt-free merge engine (wol_app.device_merge).

Covers the rules both "Import" and "Load from Host" rely on: MAC/IP/name
matching, never deleting, and the secret policy (a matched entry always
keeps its own password and API key — those fields are only applied to
brand-new devices; host loads never carry secrets at all).
"""

import base64
import json

import pytest

from wol_app.config import ConfigManager
from wol_app.crypto import encrypt_password
from wol_app.device_merge import (
    ACTION_INVALID,
    ACTION_NEW,
    ACTION_UNCHANGED,
    ACTION_UPDATE,
    apply_rows,
    normalize_mac,
    plan_merge,
    read_import_file,
)


@pytest.fixture()
def config(tmp_path):
    return ConfigManager(config_path=str(tmp_path / "config.json"))


def _incoming(name, mac, **kw):
    entry = {"name": name, "mac": mac}
    entry.update(kw)
    return entry


class TestNormalizeMac:
    def test_separators_and_case(self):
        assert normalize_mac("aa-bb-cc-dd-ee-ff") == "aabbccddeeff"
        assert normalize_mac("AA:BB:CC:DD:EE:FF") == "aabbccddeeff"
        assert normalize_mac(None) == ""


class TestMatching:
    def test_match_by_mac_across_formats(self, config):
        d = config.add_device("Old", "AA:BB:CC:DD:EE:01")
        rows = plan_merge(config.get_devices(),
                          [_incoming("Renamed", "aa-bb-cc-dd-ee-01")])
        assert rows[0].action == ACTION_UPDATE
        assert rows[0].existing_id == d["id"]

    def test_match_by_ip_when_mac_changed(self, config):
        d = config.add_device("Box", "AA:BB:CC:DD:EE:02")
        config.update_device(d["id"], ip="10.0.0.5")
        rows = plan_merge(config.get_devices(),
                          [_incoming("Box2", "11:22:33:44:55:66",
                                     ip="10.0.0.5")])
        assert rows[0].action == ACTION_UPDATE
        assert rows[0].existing_id == d["id"]

    def test_match_by_name(self, config):
        d = config.add_device("Same", "AA:BB:CC:DD:EE:03")
        rows = plan_merge(config.get_devices(),
                          [_incoming("Same", "11:22:33:44:55:77")])
        assert rows[0].action == ACTION_UPDATE
        assert rows[0].existing_id == d["id"]

    def test_new_when_no_match(self, config):
        rows = plan_merge(config.get_devices(),
                          [_incoming("Fresh", "AA:BB:CC:DD:EE:10")])
        assert rows[0].action == ACTION_NEW

    def test_identical_entry_is_unchanged(self, config):
        config.add_device("Same", "AA:BB:CC:DD:EE:03")
        rows = plan_merge(config.get_devices(),
                          [_incoming("Same", "AA:BB:CC:DD:EE:03")])
        assert rows[0].action == ACTION_UNCHANGED


class TestNothingDeleted:
    def test_apply_never_deletes(self, config):
        config.add_device("Keep", "AA:BB:CC:DD:EE:20")
        rows = plan_merge(config.get_devices(),
                          [_incoming("New", "AA:BB:CC:DD:EE:21")])
        apply_rows(config, rows)
        names = {d["name"] for d in config.get_devices()}
        assert names == {"Keep", "New"}


class TestPasswords:
    def test_same_machine_ciphertext_applied(self, config):
        enc = encrypt_password("hunter2")
        rows = plan_merge([], [_incoming("P", "AA:BB:CC:DD:EE:30",
                                         password=enc)],
                          apply_passwords=True)
        assert rows[0].password == "hunter2"
        assert rows[0].password_note == "imported"
        apply_rows(config, rows, apply_passwords=True)
        assert config.get_device_by_name("P")["password"] == "hunter2"

    def test_plaintext_from_foreign_file_applied(self, config):
        rows = plan_merge([], [_incoming("P", "AA:BB:CC:DD:EE:33",
                                         password="cleartext")],
                          apply_passwords=True)
        assert rows[0].password == "cleartext"
        apply_rows(config, rows, apply_passwords=True)
        assert config.get_device_by_name("P")["password"] == "cleartext"

    def test_undecryptable_keeps_local(self, config):
        d = config.add_device("P", "AA:BB:CC:DD:EE:31")
        config.update_device(d["id"], password="localpw")
        # Valid base64 that this machine's key cannot open (foreign export).
        foreign = base64.b64encode(b"\x11" * 32).decode("ascii")
        rows = plan_merge(config.get_devices(),
                          [_incoming("P", "AA:BB:CC:DD:EE:31",
                                     password=foreign)],
                          apply_passwords=True)
        assert rows[0].password == ""
        assert rows[0].password_note == "kept"
        apply_rows(config, rows, apply_passwords=True)
        assert config.get_device_by_name("P")["password"] == "localpw"

    def test_load_never_touches_password(self, config):
        d = config.add_device("L", "AA:BB:CC:DD:EE:32")
        config.update_device(d["id"], password="keepme")
        rows = plan_merge(config.get_devices(),
                          [_incoming("L", "AA:BB:CC:DD:EE:32", ip="1.2.3.4")],
                          apply_passwords=False)
        assert rows[0].action == ACTION_UPDATE
        assert rows[0].password_note == "kept"
        apply_rows(config, rows, apply_passwords=False)
        assert config.get_device_by_name("L")["password"] == "keepme"


class TestSecretRetention:
    """A matched entry never receives the file's password or API key."""

    def test_update_never_overwrites_existing_password(self, config):
        d = config.add_device("P", "AA:BB:CC:DD:EE:34")
        config.update_device(d["id"], password="localpw")
        # Even a password this machine CAN decrypt stays out of existing
        # entries — only new devices take secrets from the file.
        own = encrypt_password("filepw")
        rows = plan_merge(config.get_devices(),
                          [_incoming("P", "AA:BB:CC:DD:EE:34",
                                     ip="10.0.0.7", password=own)],
                          apply_passwords=True)
        assert rows[0].action == ACTION_UPDATE
        assert rows[0].password_note == "kept"
        apply_rows(config, rows, apply_passwords=True)
        dev = config.get_device_by_name("P")
        assert dev["password"] == "localpw"
        assert dev["ip"] == "10.0.0.7"  # public fields still merge

    def test_update_never_overwrites_api_key(self, config):
        d = config.add_device("K", "AA:BB:CC:DD:EE:35")
        config.set_device_api_key(d["id"], "local-key")
        rows = plan_merge(config.get_devices(),
                          [_incoming("K", "AA:BB:CC:DD:EE:35",
                                     ip="10.0.0.8", api_key="file-key")],
                          apply_passwords=True)
        assert rows[0].action == ACTION_UPDATE
        assert rows[0].password_note == "kept"
        apply_rows(config, rows, apply_passwords=True)
        dev = config.get_device_by_name("K")
        assert ConfigManager.get_device_api_key(dev) == "local-key"
        assert dev["ip"] == "10.0.0.8"

    def test_api_key_only_local_secret_still_kept(self, config):
        d = config.add_device("K", "AA:BB:CC:DD:EE:36")
        config.set_device_api_key(d["id"], "local-key")
        rows = plan_merge(config.get_devices(),
                          [_incoming("K", "AA:BB:CC:DD:EE:36")],
                          apply_passwords=True)
        assert rows[0].password_note == "kept"
        apply_rows(config, rows, apply_passwords=True)
        assert ConfigManager.get_device_api_key(
            config.get_device_by_name("K")) == "local-key"

    def test_skipped_note_when_existing_has_no_secrets(self, config):
        config.add_device("S", "AA:BB:CC:DD:EE:37")
        rows = plan_merge(config.get_devices(),
                          [_incoming("S", "AA:BB:CC:DD:EE:37",
                                     password="pw", api_key="key")],
                          apply_passwords=True)
        assert rows[0].password_note == "skipped"
        apply_rows(config, rows, apply_passwords=True)
        dev = config.get_device_by_name("S")
        assert not dev.get("password")
        assert "api_key" not in dev

    def test_new_device_receives_api_key(self, config):
        rows = plan_merge([], [_incoming("N", "AA:BB:CC:DD:EE:38",
                                         api_key="file-key")],
                          apply_passwords=True)
        assert rows[0].password_note == "imported"
        apply_rows(config, rows, apply_passwords=True)
        assert ConfigManager.get_device_api_key(
            config.get_device_by_name("N")) == "file-key"


class TestFieldSelectivity:
    def test_empty_username_does_not_overwrite(self, config):
        d = config.add_device("U", "AA:BB:CC:DD:EE:40")
        config.update_device(d["id"], username="alice")
        rows = plan_merge(config.get_devices(),
                          [_incoming("U", "AA:BB:CC:DD:EE:40", username="")])
        assert all(c[0] != "username" for c in rows[0].changes)
        apply_rows(config, rows)
        assert config.get_device_by_name("U")["username"] == "alice"

    def test_nonempty_username_updates(self, config):
        d = config.add_device("U", "AA:BB:CC:DD:EE:45")
        config.update_device(d["id"], username="alice")
        rows = plan_merge(config.get_devices(),
                          [_incoming("U", "AA:BB:CC:DD:EE:45",
                                     username="bob")])
        assert ("username", "alice", "bob") in rows[0].changes
        apply_rows(config, rows)
        assert config.get_device_by_name("U")["username"] == "bob"

    def test_enabled_false_propagates(self, config):
        config.add_device("E", "AA:BB:CC:DD:EE:41")
        rows = plan_merge(config.get_devices(),
                          [_incoming("E", "AA:BB:CC:DD:EE:41",
                                     enabled=False)])
        assert ("enabled", "on", "off") in rows[0].changes
        apply_rows(config, rows)
        assert config.get_device_by_name("E")["enabled"] is False

    def test_batches_opt_out(self, config):
        rows = plan_merge([], [_incoming(
            "B", "AA:BB:CC:DD:EE:42",
            batches=[{"name": "x", "script": "echo hi"}], allow_batch=True)])
        apply_rows(config, rows, include_batches=False)
        dev = config.get_device_by_name("B")
        assert ConfigManager.get_device_batches(dev) == []

    def test_batches_opt_in(self, config):
        rows = plan_merge([], [_incoming(
            "B", "AA:BB:CC:DD:EE:43",
            batches=[{"name": "x", "script": "echo hi"}], allow_batch=True)])
        apply_rows(config, rows, include_batches=True)
        dev = config.get_device_by_name("B")
        assert [b["name"] for b in ConfigManager.get_device_batches(dev)] == ["x"]
        assert dev.get("allow_batch") is True

    def test_platform_watch_opt_out(self, config):
        rows = plan_merge([], [_incoming(
            "W", "AA:BB:CC:DD:EE:44", os="windows",
            watch_processes=["a.exe"])])
        apply_rows(config, rows, include_platform_watch=False)
        dev = config.get_device_by_name("W")
        assert ConfigManager.get_device_os(dev) == ""
        assert ConfigManager.get_device_watch_processes(dev) == []

    def test_platform_watch_opt_in(self, config):
        rows = plan_merge([], [_incoming(
            "W", "AA:BB:CC:DD:EE:46", os="windows",
            watch_processes=["a.exe"])])
        apply_rows(config, rows, include_platform_watch=True)
        dev = config.get_device_by_name("W")
        assert ConfigManager.get_device_os(dev) == "windows"
        assert ConfigManager.get_device_watch_processes(dev) == ["a.exe"]


class TestInvalid:
    def test_missing_field(self):
        rows = plan_merge([], [{"name": "X"}])
        assert rows[0].action == ACTION_INVALID
        assert rows[0].error_code == "missing_field"

    def test_invalid_mac(self):
        rows = plan_merge([], [{"name": "X", "mac": "nope"}])
        assert rows[0].action == ACTION_INVALID
        assert rows[0].error_code == "invalid_mac"

    def test_invalid_ip(self):
        rows = plan_merge([], [{"name": "X", "mac": "AA:BB:CC:DD:EE:50",
                                 "ip": "999.1.1.1"}])
        assert rows[0].action == ACTION_INVALID
        assert rows[0].error_code == "invalid_ip"

    def test_apply_skips_invalid(self, config):
        rows = plan_merge([], [{"name": "Bad", "mac": "zz"},
                                {"name": "Good", "mac": "AA:BB:CC:DD:EE:51"}])
        apply_rows(config, rows)
        names = {d["name"] for d in config.get_devices()}
        assert names == {"Good"}


class TestApplyStats:
    def test_counts(self, config):
        config.add_device("Upd", "AA:BB:CC:DD:EE:60")
        config.add_device("Same", "AA:BB:CC:DD:EE:61")
        rows = plan_merge(config.get_devices(), [
            _incoming("Upd", "AA:BB:CC:DD:EE:60", ip="10.1.1.1"),
            _incoming("Same", "AA:BB:CC:DD:EE:61"),
            _incoming("Fresh", "AA:BB:CC:DD:EE:62"),
        ])
        stats = apply_rows(config, rows)
        assert stats == {"new": 1, "updated": 1, "unchanged": 1}


class TestReadImportFile:
    def test_ok(self, tmp_path):
        p = tmp_path / "d.json"
        p.write_text(json.dumps(
            [{"name": "A", "mac": "AA:BB:CC:DD:EE:60"}]), encoding="utf-8")
        entries, err, detail = read_import_file(str(p))
        assert err == "" and detail == ""
        assert entries and len(entries) == 1

    def test_invalid_format(self, tmp_path):
        p = tmp_path / "d.json"
        p.write_text(json.dumps({"devices": []}), encoding="utf-8")
        entries, err, detail = read_import_file(str(p))
        assert entries is None and err == "invalid_format"

    def test_read_error(self, tmp_path):
        entries, err, detail = read_import_file(str(tmp_path / "missing.json"))
        assert entries is None and err == "read_error" and detail
