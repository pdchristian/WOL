"""Tests for the Host Service "get_devices" command (protocol v12).

Pure unit tests against ``collect_devices`` / ``_public_device`` in both the
Windows and Linux services (macOS reuses the Linux core). No sockets: the
per-user config path is monkeypatched to a temp file so the secrets-stripping,
bounding and error semantics can be checked directly.
"""

import importlib
import json

import pytest

MODS = ["wol_host_service", "wol_host_service_linux"]


@pytest.fixture(params=MODS)
def svc(request):
    return importlib.import_module(request.param)


class TestPublicDevice:
    def test_strips_secrets(self, svc):
        dev = {"id": "secret-id", "name": "PC", "mac": "AA:BB:CC:DD:EE:01",
               "password": "pw", "api_key": "enc:xyz", "ip": "10.0.0.1"}
        out = svc._public_device(dev)
        assert out["name"] == "PC"
        assert out["mac"] == "AA:BB:CC:DD:EE:01"
        assert out["ip"] == "10.0.0.1"
        for banned in ("id", "password", "api_key"):
            assert banned not in out

    def test_requires_name_and_mac(self, svc):
        assert svc._public_device({"name": "x"}) is None
        assert svc._public_device({"mac": "AA:BB:CC:DD:EE:02"}) is None
        assert svc._public_device("not-a-dict") is None

    def test_bounds_and_normalises(self, svc):
        dev = {
            "name": "N" * 200,
            "mac": "AA:BB:CC:DD:EE:03",
            "watch_processes": [f"p{i}.exe" for i in range(20)],
            "batches": [
                {"name": "b", "script": "x" * 40000, "timeout": 999999},
                {"script": "s"},
                {"name": "empty", "script": "   "},
            ],
            "allow_batch": True,
        }
        out = svc._public_device(dev)
        assert len(out["name"]) == 64
        assert len(out["watch_processes"]) == 8
        assert len(out["batches"]) == 2
        assert len(out["batches"][0]["script"]) == 32000
        assert out["batches"][0]["timeout"] == 3600
        assert out["allow_batch"] is True

    def test_drops_bad_enum_values(self, svc):
        dev = {"name": "PC", "mac": "AA:BB:CC:DD:EE:04",
               "shutdown_method": "carrier-pigeon", "rdp_auth_level": 7}
        out = svc._public_device(dev)
        assert "shutdown_method" not in out
        assert "rdp_auth_level" not in out


class TestCollectDevices:
    def test_no_config(self, svc, monkeypatch):
        monkeypatch.setattr(svc, "_user_app_config_path",
                            lambda u, p="": None)
        resp = svc.collect_devices("u", "p")
        assert resp["status"] == "error"
        assert resp["error"] == "no_config"

    def test_config_unreadable(self, svc, monkeypatch, tmp_path):
        bad = tmp_path / "config.json"
        bad.write_text("{not json", encoding="utf-8")
        monkeypatch.setattr(svc, "_user_app_config_path",
                            lambda u, p="": str(bad))
        resp = svc.collect_devices("u", "p")
        assert resp["status"] == "error"
        assert resp["error"] == "config_unreadable"

    def test_ok_strips_and_counts(self, svc, monkeypatch, tmp_path):
        cfg = {"devices": [
            {"id": "1", "name": "A", "mac": "AA:BB:CC:DD:EE:10",
             "password": "s", "api_key": "enc:zz", "ip": "1.1.1.1"},
            {"name": "", "mac": "AA:BB:CC:DD:EE:11"},  # dropped (no name)
        ]}
        path = tmp_path / "config.json"
        path.write_text(json.dumps(cfg), encoding="utf-8")
        monkeypatch.setattr(svc, "_user_app_config_path",
                            lambda u, p="": str(path))
        resp = svc.collect_devices("u", "p")
        assert resp["status"] == "ok"
        assert resp["protocol"] == svc.PROTOCOL_VERSION
        assert resp["count"] == 1
        assert len(resp["devices"]) == 1
        dev = resp["devices"][0]
        assert dev["name"] == "A"
        assert dev["ip"] == "1.1.1.1"
        for banned in ("id", "password", "api_key"):
            assert banned not in dev

    def test_respects_limit(self, svc, monkeypatch, tmp_path):
        devs = [
            {"name": f"D{i}",
             "mac": "AA:BB:CC:00:%02X:%02X" % (i // 256, i % 256)}
            for i in range(svc.GET_DEVICES_LIMIT + 5)
        ]
        path = tmp_path / "config.json"
        path.write_text(json.dumps({"devices": devs}), encoding="utf-8")
        monkeypatch.setattr(svc, "_user_app_config_path",
                            lambda u, p="": str(path))
        resp = svc.collect_devices("u", "p")
        assert resp["status"] == "ok"
        assert resp["count"] == svc.GET_DEVICES_LIMIT

    def test_devices_must_be_list(self, svc, monkeypatch, tmp_path):
        path = tmp_path / "config.json"
        path.write_text(json.dumps({"devices": {"not": "a list"}}),
                        encoding="utf-8")
        monkeypatch.setattr(svc, "_user_app_config_path",
                            lambda u, p="": str(path))
        resp = svc.collect_devices("u", "p")
        assert resp["status"] == "ok"
        assert resp["devices"] == []
        assert resp["count"] == 0
