"""Tests for the dashboard background workers (metrics polling).

The QThread plumbing is exercised by the view tests; here the worker
objects run() directly on the calling thread (like the StatusWorker tests
in test_devices_view do) so no event loop is needed.
"""

import os
from unittest import mock

os.environ.setdefault("WOL_HEADLESS", "1")

import pytest

pytest.importorskip("PyQt6")

from wol_app.metrics_worker import InferenceSweepWorker  # noqa: E402


def _device(device_id: str, **extra) -> dict:
    base = {"id": device_id, "ip": f"10.0.0.{ord(device_id[-1]) % 100}",
            "username": "u", "password": "p",
            "watch": ["llama-server.exe:8080"]}
    base.update(extra)
    return base


class TestInferenceSweepWorker:
    def test_empty_device_list_emits_empty_result(self):
        worker = InferenceSweepWorker([])
        results = []
        worker.finished.connect(results.append)
        worker.run()
        assert results == [[]]

    def test_collects_metrics_response_per_device(self, monkeypatch):
        responses = {
            "10.0.0.49": (True, {"protocol": 9, "processes": {}}),
            "10.0.0.50": (False, "auth failed"),
        }
        monkeypatch.setattr(
            "wol_app.metrics_worker.get_metrics",
            lambda ip, *_a, **_k: responses[ip])
        worker = InferenceSweepWorker([_device("d1"), _device("d2")])
        results = []
        worker.finished.connect(results.append)
        worker.run()
        assert len(results) == 1
        by_id = dict(results[0])
        assert by_id["d1"] == {"protocol": 9, "processes": {}}
        assert by_id["d2"] is None  # failed request -> None verdict

    def test_device_ready_emits_per_host(self, monkeypatch):
        """The fast host reports in before the slow one burns its timeout."""
        import threading

        def fake_get_metrics(ip, *_args, **_kwargs):
            if ip.endswith(".50"):
                threading.Event().wait(0.6)  # asleep machine = slow reply
            return True, {"protocol": 9, "fast": not ip.endswith(".50")}

        monkeypatch.setattr(
            "wol_app.metrics_worker.get_metrics", fake_get_metrics)
        worker = InferenceSweepWorker([_device("d1"), _device("d2")])
        seen: list = []
        worker.device_ready.connect(
            lambda device_id, response: seen.append((device_id, response)))
        worker.run()

        assert [device_id for device_id, _resp in seen] == ["d1", "d2"]
        assert seen[0][1]["fast"] is True
        assert seen[1][1]["fast"] is False

    def test_watch_list_is_forwarded(self, monkeypatch):
        seen = {}

        def fake_get_metrics(ip, user, pw, timeout=5.0, sock_sink=None,
                             watch=None, api_key=""):
            seen["watch"] = watch
            return True, {"protocol": 9}

        monkeypatch.setattr(
            "wol_app.metrics_worker.get_metrics", fake_get_metrics)
        worker = InferenceSweepWorker(
            [_device("d1", watch=["a.exe:1", ":8081"])])
        worker.run()
        assert seen["watch"] == ["a.exe:1", ":8081"]

    def test_cancel_suppresses_the_result(self, monkeypatch):
        monkeypatch.setattr(
            "wol_app.metrics_worker.get_metrics",
            lambda *a, **k: (True, {"protocol": 9}))
        worker = InferenceSweepWorker([_device("d1")])
        results = []
        worker.finished.connect(results.append)
        worker.cancel()
        worker.run()
        # Cancelled before run: the early-out emits [] (nothing to apply).
        assert results in ([], [[]])

    def test_transport_exception_becomes_none(self, monkeypatch):
        def boom(*_a, **_k):
            raise OSError("connection refused")

        monkeypatch.setattr("wol_app.metrics_worker.get_metrics", boom)
        worker = InferenceSweepWorker([_device("d1")])
        results = []
        worker.finished.connect(results.append)
        worker.run()
        assert results == [[("d1", None)]]

    def test_api_key_is_forwarded(self, monkeypatch):
        """v10: the device's dashboard key reaches the metrics request."""
        seen = {}

        def fake_get_metrics(ip, user, pw, timeout=5.0, sock_sink=None,
                             watch=None, api_key=""):
            seen["api_key"] = api_key
            return True, {"protocol": 10}

        monkeypatch.setattr("wol_app.metrics_worker.get_metrics",
                            fake_get_metrics)
        worker = InferenceSweepWorker([_device("d1", api_key="dummy")])
        worker.run()
        assert seen["api_key"] == "dummy"

    def test_device_without_key_sends_empty_string(self, monkeypatch):
        seen = {}

        def fake_get_metrics(ip, user, pw, timeout=5.0, sock_sink=None,
                             watch=None, api_key=""):
            seen["api_key"] = api_key
            return True, {"protocol": 10}

        monkeypatch.setattr("wol_app.metrics_worker.get_metrics",
                            fake_get_metrics)
        worker = InferenceSweepWorker([_device("d1")])
        worker.run()
        assert seen["api_key"] == ""


class TestInferenceCheckWorker:
    """Client-side reachability sweep (manage screen "Inference-Check")."""

    @pytest.fixture(autouse=True)
    def _no_host_service(self, monkeypatch):
        """By default the target-side facts lookup dials nothing out.

        The facts are what the "not started" / "not reachable" split is built
        from, so one test below pins exactly what reaches ``probe_device``; the
        others only need the call to be cheap instead of burning 4 s on a real
        Host Service.
        """
        monkeypatch.setattr("wol_app.metrics_worker.get_metrics",
                            lambda *args, **kwargs: (False, None))

    @staticmethod
    def _target(device_id="d1", **extra):
        base = {"id": device_id, "ip": "192.168.2.62", "ports": [8080],
                "api_key": "secret-key-1", "sig": "8080",
                "username": "u", "password": "p",
                "watch": ["llama-server.exe:8080"]}
        base.update(extra)
        return base

    def test_empty_target_list_emits_empty_result(self):
        from wol_app.metrics_worker import InferenceCheckWorker

        worker = InferenceCheckWorker([])
        results = []
        worker.finished.connect(results.append)
        worker.run()
        assert results == [[]]

    def test_result_carries_the_signature_it_was_measured_for(self, monkeypatch):
        from wol_app.metrics_worker import InferenceCheckWorker

        def fake_probe_device(device, ports, **_kw):
            return {"verdict": "blocked", "ip": device["ip"],
                    "ports": {str(p): {"verdict": "blocked"} for p in ports}}

        monkeypatch.setattr("wol_app.inference_probe.probe_device",
                            fake_probe_device)
        worker = InferenceCheckWorker([self._target(),
                                       self._target("d2", ip="192.168.2.10")])
        results, ready = [], []
        worker.finished.connect(results.append)
        worker.device_ready.connect(lambda did, res: ready.append((did, res["sig"])))
        worker.run()
        assert [(did, res["verdict"], res["sig"]) for did, res in results[0]] == [
            ("d1", "blocked", "8080"), ("d2", "blocked", "8080")]
        # Rows repaint one by one — the reachable ones while the blocked
        # ones are still burning their connect timeouts.
        assert ready == [("d1", "8080"), ("d2", "8080")]

    def test_probing_uses_the_endpoint_the_key_and_the_hosts_own_facts(
            self, monkeypatch):
        from wol_app.metrics_worker import InferenceCheckWorker

        seen = []

        def fake_get_metrics(ip, username, password, timeout=0, watch=None,
                             api_key=""):
            assert (ip, username, password) == ("192.168.2.62", "u", "p")
            return True, {"protocol": 11, "processes": {
                "llama-server.exe:8080": {"api_port": 8080,
                                          "api_port_open": True,
                                          "running": True}}}

        def fake_probe_device(device, ports, host_facts=None, **_kw):
            seen.append((dict(device), list(ports), host_facts))
            return {"verdict": "ok", "ports": {}}

        monkeypatch.setattr("wol_app.metrics_worker.get_metrics",
                            fake_get_metrics)
        monkeypatch.setattr("wol_app.inference_probe.probe_device",
                            fake_probe_device)
        worker = InferenceCheckWorker([self._target(api_key="")])
        worker.run()
        assert seen[0][0] == {"id": "d1", "ip": "192.168.2.62",
                              "ports": [8080], "api_key": "", "sig": "8080",
                              "username": "u", "password": "p",
                              "watch": ["llama-server.exe:8080"]}
        assert seen[0][1] == [8080]
        # The Host Service answer is handed over as per-port facts — the one
        # input that turns a failed connect into "not started" or "blocked".
        assert seen[0][2] == {"ok": True, "ports": {
            "8080": {"running": True, "api_port_open": True}}}

    def test_a_silent_target_leaves_the_probe_on_its_own(self, monkeypatch):
        """No Host Service answer must not crash or invent facts."""
        from wol_app.metrics_worker import InferenceCheckWorker

        seen = []

        def fake_probe_device(device, ports, host_facts=None, **_kw):
            seen.append(host_facts)
            return {"verdict": "host_unknown", "ports": {}}

        monkeypatch.setattr("wol_app.inference_probe.probe_device",
                            fake_probe_device)
        worker = InferenceCheckWorker([self._target()])
        worker.run()
        assert seen == [{"ok": False, "ports": {}}]

    def test_cancel_silences_the_final_result(self, monkeypatch):
        """A check that is cancelled mid-flight never reports into the view."""
        from wol_app.metrics_worker import InferenceCheckWorker

        def fake_probe_device(device, ports, **_kw):
            if device["id"] == "d1":
                worker.cancel()
            return {"verdict": "ok", "ports": {}}

        monkeypatch.setattr("wol_app.inference_probe.probe_device",
                            fake_probe_device)
        targets = [self._target(f"d{i}") for i in range(1, 4)]
        worker = InferenceCheckWorker(targets)
        results = []
        worker.finished.connect(results.append)
        worker.run()
        assert results == []
        assert worker.cancelled is True

    def test_crashing_probe_becomes_an_empty_result_not_a_dead_worker(self,
                                                                      monkeypatch):
        from wol_app.metrics_worker import InferenceCheckWorker

        def fake_probe_device(device, ports, **_kw):
            raise RuntimeError("socket layer blew up")

        monkeypatch.setattr("wol_app.inference_probe.probe_device",
                            fake_probe_device)
        worker = InferenceCheckWorker([self._target()])
        results = []
        worker.finished.connect(results.append)
        worker.run()
        assert results[0][0][0] == "d1"
        assert results[0][0][1]["verdict"] == ""


class TestMetricsWorker:
    def test_api_key_reaches_the_client(self, monkeypatch):
        from wol_app.metrics_worker import MetricsWorker

        seen = {}

        def fake_get_metrics(ip, user, pw, timeout=5.0, sock_sink=None,
                             watch=None, api_key=""):
            seen["api_key"] = api_key
            return True, {"protocol": 10, "cpu": 1.0}

        monkeypatch.setattr("wol_app.metrics_worker.get_metrics",
                            fake_get_metrics)
        worker = MetricsWorker("10.0.0.1", "u", "p",
                               watch=["strata:8080"], api_key="dummy")
        got = []
        worker.metrics_ready.connect(got.append)
        worker.run()
        assert seen["api_key"] == "dummy"
        assert got and got[0]["cpu"] == 1.0
