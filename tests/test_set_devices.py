"""Tests for the Host Service "set_devices" command (protocol v13).

Unit tests against ``apply_devices`` in both the Windows and Linux services
(macOS reuses the Linux core). No sockets: the per-user config path is
monkeypatched to a temp file so the merge semantics — match by MAC/IP/name,
add/update only, never delete, target secrets always survive, options,
counters and error codes — can be checked directly.
"""

import importlib
import json

import pytest

MODS = ["wol_host_service", "wol_host_service_linux"]


@pytest.fixture(params=MODS)
def svc(request):
    return importlib.import_module(request.param)


def _write_cfg(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def _read_cfg(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def cfg_file(svc, monkeypatch, tmp_path):
    path = tmp_path / "config.json"
    monkeypatch.setattr(svc, "_user_app_config_path",
                        lambda u, p="": str(path))
    return path


class TestApplyDevicesErrors:
    def test_no_config(self, svc, cfg_file):
        resp = svc.apply_devices("u", "p", [{"name": "A", "mac": "AA:BB"}], {})
        assert resp["status"] == "error" and resp["error"] == "no_config"

    def test_config_unreadable(self, svc, cfg_file):
        cfg_file.write_text("{not json", encoding="utf-8")
        resp = svc.apply_devices("u", "p", [{"name": "A", "mac": "AA:BB"}], {})
        assert resp["status"] == "error" and resp["error"] == "config_unreadable"

    def test_no_devices_rejected(self, svc, cfg_file):
        _write_cfg(cfg_file, {"devices": []})
        for bad in ([], None, "nope", {"a": 1}):
            resp = svc.apply_devices("u", "p", bad, {})
            assert resp["status"] == "error" and resp["error"] == "no_devices"

    def test_too_many_rejected(self, svc, cfg_file):
        _write_cfg(cfg_file, {"devices": []})
        devs = [{"name": f"D{i}", "mac": f"AA:BB:CC:{i:02X}:00:01"}
                for i in range(svc.SET_DEVICES_LIMIT + 1)]
        resp = svc.apply_devices("u", "p", devs, {})
        assert resp["status"] == "error" and resp["error"] == "too_many"

    def test_missing_config_is_created_as_dict(self, svc, cfg_file):
        # A config file that exists but holds no "devices" key still works.
        _write_cfg(cfg_file, {"theme": "dark"})
        resp = svc.apply_devices(
            "u", "p", [{"name": "A", "mac": "AA:BB:CC:DD:EE:01"}], None)
        assert resp["status"] == "ok" and resp["new"] == 1
        saved = _read_cfg(cfg_file)
        assert saved["theme"] == "dark"
        assert saved["devices"][0]["name"] == "A"


class TestApplyDevicesMerge:
    def test_match_by_mac_regardless_of_format(self, svc, cfg_file):
        _write_cfg(cfg_file, {"devices": [
            {"id": "keep-id", "name": "Old", "mac": "aa-bb-cc-dd-ee-ff",
             "password": "secret", "ip": "10.0.0.5"},
        ]})
        resp = svc.apply_devices("u", "p", [
            {"name": "New name", "mac": "AA:BB:CC:DD:EE:FF"},
        ], {})
        assert resp["status"] == "ok"
        assert (resp["new"], resp["updated"], resp["unchanged"],
                resp["invalid"]) == (0, 1, 0, 0)
        dev = _read_cfg(cfg_file)["devices"][0]
        assert dev["name"] == "New name"
        assert dev["id"] == "keep-id"          # id never touched
        assert dev["password"] == "secret"     # target secret survives
        assert dev["ip"] == "10.0.0.5"         # absent field not overwritten

    def test_match_by_ip_then_name(self, svc, cfg_file):
        _write_cfg(cfg_file, {"devices": [
            {"id": "x1", "name": "Box", "mac": "11:22:33:44:55:66",
             "ip": "192.168.1.50"},
            {"id": "x2", "name": "NameOnly", "mac": "99:88:77:66:55:44"},
        ]})
        resp = svc.apply_devices("u", "p", [
            {"name": "Box", "mac": "AA:AA:AA:AA:AA:AA",
             "ip": "192.168.1.50"},                  # matches via IP
            {"name": "NameOnly", "mac": "BB:BB:BB:BB:BB:BB"},  # via name
        ], {})
        assert resp["new"] == 0 and resp["updated"] == 2
        devs = {d["id"]: d for d in _read_cfg(cfg_file)["devices"]}
        assert devs["x1"]["mac"] == "AA:AA:AA:AA:AA:AA"
        assert devs["x2"]["mac"] == "BB:BB:BB:BB:BB:BB"
        assert len(devs) == 2                        # nothing added/deleted

    def test_new_device_gets_uuid_id(self, svc, cfg_file):
        _write_cfg(cfg_file, {"devices": []})
        resp = svc.apply_devices("u", "p", [
            {"name": "Fresh", "mac": "AA:BB:CC:DD:EE:10"},
        ], {})
        assert resp["new"] == 1
        dev = _read_cfg(cfg_file)["devices"][0]
        assert len(dev["id"]) == 36 and dev["id"].count("-") == 4

    def test_incoming_secrets_are_dropped(self, svc, cfg_file):
        _write_cfg(cfg_file, {"devices": [
            {"id": "t", "name": "T", "mac": "AA:BB", "password": "target-pw",
             "api_key": "enc:target"},
        ]})
        resp = svc.apply_devices("u", "p", [
            {"name": "T", "mac": "AA:BB", "password": "INJECTED",
             "api_key": "enc:injected", "id": "hijack"},
        ], {})
        assert resp["status"] == "ok" and resp["updated"] == 1
        dev = _read_cfg(cfg_file)["devices"][0]
        assert dev["password"] == "target-pw"
        assert dev["api_key"] == "enc:target"
        assert dev["id"] == "t"

    def test_empty_ip_username_do_not_overwrite(self, svc, cfg_file):
        _write_cfg(cfg_file, {"devices": [
            {"id": "t", "name": "T", "mac": "AA:BB", "ip": "1.2.3.4",
             "username": "admin"},
        ]})
        svc.apply_devices("u", "p", [
            {"name": "T", "mac": "AA:BB", "ip": "  ", "username": ""},
        ], {})
        dev = _read_cfg(cfg_file)["devices"][0]
        assert dev["ip"] == "1.2.3.4" and dev["username"] == "admin"

    def test_unchanged_when_nothing_differs(self, svc, cfg_file):
        dev = {"id": "t", "name": "T", "mac": "AA:BB:CC:DD:EE:EF",
               "ip": "1.2.3.4", "enabled": True, "password": "pw"}
        _write_cfg(cfg_file, {"devices": [dev]})
        resp = svc.apply_devices("u", "p", [
            {"name": "T", "mac": "AA:BB:CC:DD:EE:EF", "ip": "1.2.3.4",
             "enabled": True},
        ], {})
        assert resp["updated"] == 0 and resp["unchanged"] == 1
        assert _read_cfg(cfg_file)["devices"][0] == dev

    def test_invalid_entries_counted_not_applied(self, svc, cfg_file):
        _write_cfg(cfg_file, {"devices": []})
        resp = svc.apply_devices("u", "p", [
            {"name": "", "mac": "AA:BB"},     # no name -> invalid
            {"mac": "CC:DD"},                 # no name -> invalid
            {"name": "no-mac"},               # no mac -> invalid
            "not-a-dict",                     # -> invalid
            {"name": "Fine", "mac": "11:22"},  # ok
        ], {})
        assert resp["new"] == 1 and resp["invalid"] == 4
        assert len(_read_cfg(cfg_file)["devices"]) == 1

    def test_remote_only_devices_survive(self, svc, cfg_file):
        _write_cfg(cfg_file, {"devices": [
            {"id": "only", "name": "TargetOnly", "mac": "77:66:55:44:33:22"},
        ]})
        resp = svc.apply_devices("u", "p", [
            {"name": "Sender", "mac": "AA:BB:CC:DD:EE:01"},
        ], {})
        assert resp["new"] == 1 and resp["updated"] == 0
        ids = [d["id"] for d in _read_cfg(cfg_file)["devices"]]
        assert "only" in ids and len(ids) == 2

    def test_options_control_batches_and_platform_watch(self, svc, cfg_file):
        _write_cfg(cfg_file, {"devices": [
            {"id": "t", "name": "T", "mac": "AA:BB", "os": "windows",
             "watch_processes": ["a.exe:8080"],
             "batches": [{"id": "b1", "script": "keep me"}],
             "allow_batch": True},
        ]})
        incoming = [{"name": "T", "mac": "AA:BB", "os": "linux",
                     "os_confidence": "high",
                     "watch_processes": ["b.exe:8080"],
                     "batches": [{"script": "replace me"}],
                     "allow_batch": False}]
        # Defaults: platform/watch merged, batches NOT.
        resp = svc.apply_devices("u", "p", incoming, {})
        assert resp["updated"] == 1
        dev = _read_cfg(cfg_file)["devices"][0]
        assert dev["os"] == "linux" and dev["os_confidence"] == "high"
        assert dev["watch_processes"] == ["b.exe:8080"]
        assert dev["batches"][0]["script"] == "keep me"
        assert dev["allow_batch"] is True
        # include_batches=True, include_platform_watch=False (flip).
        _write_cfg(cfg_file, {"devices": [
            {"id": "t", "name": "T", "mac": "AA:BB", "os": "windows",
             "watch_processes": ["a.exe:8080"],
             "batches": [{"id": "b1", "script": "keep me"}]},
        ]})
        resp = svc.apply_devices("u", "p", incoming, {
            "include_batches": True, "include_platform_watch": False})
        assert resp["updated"] == 1
        dev = _read_cfg(cfg_file)["devices"][0]
        assert dev["os"] == "windows"
        assert dev["watch_processes"] == ["a.exe:8080"]
        assert dev["batches"][0]["script"] == "replace me"
        assert dev["allow_batch"] is False

    def test_ok_response_shape(self, svc, cfg_file):
        _write_cfg(cfg_file, {"devices": []})
        resp = svc.apply_devices("u", "p", [
            {"name": "A", "mac": "AA:BB:CC:DD:EE:01"},
        ], {})
        assert resp["status"] == "ok"
        assert resp["protocol"] == svc.PROTOCOL_VERSION
        assert resp["hostname"]
        assert resp["os"] in ("windows", "linux", "macos")
        assert resp["message"] == "set_devices accepted"

    def test_other_config_keys_preserved(self, svc, cfg_file):
        _write_cfg(cfg_file, {
            "language": "de", "version": "2.7.0",
            "schedules": [{"id": "s1"}],
            "devices": [{"id": "d", "name": "D", "mac": "AA:BB",
                         "password": "keep"}],
            "settings": {"network_gate_check": True},
        })
        resp = svc.apply_devices("u", "p", [
            {"name": "New", "mac": "11:22:33:44:55:66"},
        ], {})
        assert resp["new"] == 1
        saved = _read_cfg(cfg_file)
        assert saved["language"] == "de"
        assert saved["version"] == "2.7.0"
        assert saved["schedules"] == [{"id": "s1"}]
        assert saved["settings"] == {"network_gate_check": True}
        assert saved["devices"][0]["password"] == "keep"
