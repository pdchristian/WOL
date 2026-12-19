"""Tests for the WOL Host Service dashboard features (metrics + run_batch).

wol_host_service imports ctypes at module level but only touches
ctypes.windll inside functions, so importing is safe on Windows; on other
platforms the tests that need Windows-only behaviour are skipped.
"""

import http.client
import json
import os
import subprocess
import sys
from unittest import mock

import pytest

wol_host_service = pytest.importorskip(
    "wol_host_service", reason="Windows service module")


class TestCollectMetrics:
    def test_metrics_with_mocked_psutil_and_gpu(self, monkeypatch):
        class _VM:
            used = 8 * 1024**3
            total = 32 * 1024**3

        fake_psutil = mock.MagicMock()
        fake_psutil.cpu_percent.return_value = 42.0
        fake_psutil.cpu_count.return_value = 8
        fake_psutil.virtual_memory.return_value = _VM()
        fake_psutil.boot_time.return_value = 0
        monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
        monkeypatch.setattr(
            wol_host_service, "_gpu_metrics_cached",
            lambda: {"gpu": 30.0, "vram_used": 1024, "vram_total": 4096,
                     "gpu_name": "FakeGPU"})

        metrics = wol_host_service.collect_metrics()
        assert metrics["status"] == "ok"
        assert metrics["protocol"] == wol_host_service.PROTOCOL_VERSION
        assert metrics["cpu"] == 42.0
        assert metrics["cpu_count"] == 8
        assert metrics["ram_used"] == 8 * 1024**3
        assert metrics["vram_total"] == 4096
        assert metrics["gpu_name"] == "FakeGPU"
        assert metrics["uptime"] >= 0

    def test_metrics_survive_psutil_failure(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "psutil", None)  # import fails
        monkeypatch.setattr(wol_host_service, "_gpu_metrics_cached",
                            lambda: {"gpu": None, "vram_used": None,
                                     "vram_total": None, "gpu_name": None})
        metrics = wol_host_service.collect_metrics()
        assert metrics["status"] == "ok"
        assert metrics["cpu"] is None
        assert metrics["hostname"] != ""

    def test_nvidia_query_parses_csv(self):
        completed = subprocess.CompletedProcess(
            args=[], returncode=0,
            stdout=b"25, 2048, 8192, NVIDIA GeForce RTX 4070\n")
        with mock.patch.object(wol_host_service.subprocess, "run",
                               return_value=completed):
            data = wol_host_service._query_nvidia_smi()
        assert data["gpu"] == 25.0
        assert data["vram_used"] == 2048 * 1024 * 1024
        assert data["vram_total"] == 8192 * 1024 * 1024
        assert "RTX 4070" in data["gpu_name"]

    def test_nvidia_query_multi_gpu_aggregates(self):
        completed = subprocess.CompletedProcess(
            args=[], returncode=0,
            stdout=b"10, 1000, 4000, A\n30, 3000, 8000, B\n")
        with mock.patch.object(wol_host_service.subprocess, "run",
                               return_value=completed):
            data = wol_host_service._query_nvidia_smi()
        assert data["gpu"] == 20.0
        assert data["vram_used"] == 4000 * 1024 * 1024
        assert data["vram_total"] == 12000 * 1024 * 1024

    def test_nvidia_query_missing_binary(self):
        with mock.patch.object(
                wol_host_service.subprocess, "run",
                side_effect=FileNotFoundError("nvidia-smi")):
            data = wol_host_service._query_nvidia_smi()
        assert data == {"gpu": None, "vram_used": None, "vram_total": None,
                        "gpu_name": None}

    def test_gpu_cache_reuses_sample(self, monkeypatch):
        calls = {"n": 0}

        def _fake_query():
            calls["n"] += 1
            return {"gpu": 1.0, "vram_used": 1, "vram_total": 2, "gpu_name": "X"}

        monkeypatch.setattr(wol_host_service, "_query_nvidia_smi", _fake_query)
        monkeypatch.setattr(wol_host_service, "_gpu_cache", (0.0, {}))
        wol_host_service._gpu_metrics_cached()
        wol_host_service._gpu_metrics_cached()
        assert calls["n"] == 1  # second call hits the cache


class TestWatchedProcesses:
    """The optional "watch" field on the metrics command (protocol v3)."""

    def test_protocol_version_at_least_3(self):
        assert wol_host_service.PROTOCOL_VERSION >= 3

    def test_parse_watch_entry(self):
        assert wol_host_service._parse_watch_entry(
            "llama-server.exe:8080") == ("llama-server.exe", 8080)
        assert wol_host_service._parse_watch_entry(
            "llama-server.exe") == ("llama-server.exe", None)
        # A non-numeric or out-of-range "port" stays part of the name
        assert wol_host_service._parse_watch_entry(
            "agent:service") == ("agent:service", None)
        assert wol_host_service._parse_watch_entry(
            "x.exe:99999") == ("x.exe:99999", None)
        # v7 port-only entries: no process name, just the port
        assert wol_host_service._parse_watch_entry(":8080") == ("", 8080)
        assert wol_host_service._parse_watch_entry("8080") == ("", 8080)
        assert wol_host_service._parse_watch_entry(":99999") == (":99999", None)

    def test_watched_processes_not_running(self, monkeypatch):
        fake_psutil = mock.MagicMock()
        fake_psutil.process_iter.return_value = []
        monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
        result = wol_host_service._watched_processes(["llama-server.exe"])
        assert result == {"llama-server.exe": {"running": False}}

    def test_watched_processes_running_with_port(self, monkeypatch):
        proc = mock.MagicMock()
        proc.info = {"pid": 4711, "name": "llama-server.exe"}
        proc.cpu_percent.return_value = 12.5
        proc.memory_info.return_value = mock.MagicMock(rss=5 * 1024**3)
        proc.create_time.return_value = 0
        proc.cmdline.return_value = ["llama-server.exe", "-m",
                                     "models/qwen2.5.gguf", "--port", "8080"]
        fake_psutil = mock.MagicMock()
        fake_psutil.process_iter.return_value = [proc]
        monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
        monkeypatch.setattr(wol_host_service, "_check_port_loopback",
                            lambda port: True)
        monkeypatch.setattr(wol_host_service, "_fetch_models_and_up",
                            lambda port, api_key="": ([], {}, False))
        monkeypatch.setattr(wol_host_service, "_probe_api_identity",
                            lambda port, api_up=False, api_key="": {})
        monkeypatch.setattr(wol_host_service.time, "time", lambda: 3600.0)
        wol_host_service._WATCH_PROCS.clear()
        try:
            result = wol_host_service._watched_processes(
                ["llama-server.exe:8080"])
        finally:
            wol_host_service._WATCH_PROCS.clear()
        info = result["llama-server.exe:8080"]
        assert info["running"] is True
        assert info["pid"] == 4711
        assert info["api_port"] == 8080
        assert info["api_port_open"] is True
        assert info["model"] == "qwen2.5"
        assert info["ram"] == 5 * 1024**3

    def test_watched_processes_port_closed(self, monkeypatch):
        proc = mock.MagicMock()
        proc.info = {"pid": 1, "name": "llama-server.exe"}
        proc.cpu_percent.return_value = 0.0
        proc.memory_info.return_value = mock.MagicMock(rss=1)
        proc.create_time.return_value = 0
        proc.cmdline.return_value = ["llama-server.exe"]
        fake_psutil = mock.MagicMock()
        fake_psutil.process_iter.return_value = [proc]
        monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
        monkeypatch.setattr(wol_host_service, "_check_port_loopback",
                            lambda port: False)
        wol_host_service._WATCH_PROCS.clear()
        try:
            result = wol_host_service._watched_processes(
                ["llama-server.exe:8080"])
        finally:
            wol_host_service._WATCH_PROCS.clear()
        info = result["llama-server.exe:8080"]
        assert info["running"] is True
        assert info["api_port_open"] is False

    def test_collect_metrics_adds_processes_only_with_watch(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "psutil", None)  # base metrics degrade
        monkeypatch.setattr(wol_host_service, "_gpu_metrics_cached",
                            lambda: {"gpu": None, "vram_used": None,
                                     "vram_total": None, "gpu_name": None})
        assert "processes" not in wol_host_service.collect_metrics()
        metrics = wol_host_service.collect_metrics(watch=["x.exe"])
        assert metrics["processes"] == {"x.exe": {"running": False}}


class TestLoadedModels:
    """GET /v1/models on the watched port -> the "models" field (v4)."""

    def test_protocol_version_at_least_4(self):
        assert wol_host_service.PROTOCOL_VERSION >= 4

    def test_model_display_name_keeps_dots(self):
        # The regression: splitext truncated "Qwen3.8-Flash-256k-62" to "Qwen3".
        assert wol_host_service._model_display_name(
            "Qwen3.8-Flash-256k-62") == "Qwen3.8-Flash-256k-62"
        # Only a real model extension is stripped.
        assert wol_host_service._model_display_name(
            "models/qwen2.5-coder-14b-q4.gguf") == "qwen2.5-coder-14b-q4"
        assert wol_host_service._model_display_name(
            r"C:\models\My Model.safetensors") == "My Model"
        # A dot that is not a known extension stays part of the name.
        assert wol_host_service._model_display_name(
            "unsloth/Qwen3.8-27B-GGUF:Q4_K_M") == "Qwen3.8-27B-GGUF:Q4_K_M"

    def test_parse_api_json_prefers_alias_resident_only(self):
        payload = {"data": [
            {"id": "qwen.gguf", "alias": "Qwen3.8-Flash-256k-62",
             "status": {"value": "loaded"}},
            {"id": "idle/Idle-Model-1.5", "status": {"value": "sleeping"}},
            {"id": "other/model.gguf", "status": {"value": "unloaded"}},
            {"id": "plain.gguf", "status": "loaded"},
            "junk",
        ]}
        names, states = wol_host_service._models_from_api_json(payload)
        # alias preferred; loaded + sleeping stay in `names`, every listed
        # model (loaded or not) lands in `states` (host protocol v11); dots
        # inside names preserved, real extension stripped.
        assert names == ["Qwen3.8-Flash-256k-62", "Idle-Model-1.5", "plain"]
        assert states == {
            "Qwen3.8-Flash-256k-62": "loaded",
            "Idle-Model-1.5": "sleeping",
            # "other/model.gguf" -> file stem, directory dropped.
            "model": "unloaded",
            "plain": "loaded",
        }

    def test_parse_api_json_without_status_counts(self):
        # Plain llama.cpp (no model router) - and builds such as the Kolibri
        # fork - answer /v1/models without any "status" field: everything in
        # the list is resident, so it must not be filtered away.
        payload = {"object": "list", "data": [
            {"id": "Kolibri-1.1-256k", "aliases": ["Kolibri-1.1-256k"],
             "object": "model", "owned_by": "llamacpp"},
            {"id": "models/other.gguf"},
        ]}
        assert wol_host_service._models_from_api_json(payload) == (
            ["Kolibri-1.1-256k", "other"],
            {"Kolibri-1.1-256k": "loaded", "other": "loaded"})
        # An explicit non-resident state leaves the model out of `names` but
        # keeps it in `states` (v11) so the UI can label it "(entladen)".
        assert wol_host_service._models_from_api_json(
            {"data": [{"id": "x", "status": {"value": "unloaded"}}]}) == (
            [], {"x": "unloaded"})

    def test_parse_api_json_router_states_unloaded(self):
        """llama-swap / router states are listed but not serving (v11)."""
        payload = {"data": [
            {"id": "a.gguf", "status": {"value": "not_loaded"}},
            {"id": "b.gguf", "status": {"value": "no_empty_slots"}},
            {"id": "c.gguf", "status": {"value": "Sleeping"}},
        ]}
        assert wol_host_service._models_from_api_json(payload) == (
            ["c"],
            {"a": "unloaded", "b": "unloaded", "c": "sleeping"})

    def test_parse_api_json_malformed(self):
        assert wol_host_service._models_from_api_json({}) == ([], {})
        assert wol_host_service._models_from_api_json(
            {"data": "nope"}) == ([], {})
        assert wol_host_service._models_from_api_json(
            {"data": [{"status": {"value": "loaded"}}]}) == ([], {})

    def test_fetch_loaded_models_ok(self, monkeypatch):
        body = json.dumps({"data": [
            {"id": "x.gguf", "alias": "MyModel",
             "status": {"value": "loaded"}}]}).encode()
        fake_conn = mock.MagicMock()
        fake_conn.getresponse.return_value.status = 200
        fake_conn.getresponse.return_value.read.return_value = body
        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_conn)
        assert wol_host_service._fetch_loaded_models(8080) == ["MyModel"]
        fake_conn.request.assert_called_once_with(
            "GET", "/v1/models", headers={"Accept": "application/json"})

    def test_fetch_loaded_models_degrades(self, monkeypatch):
        # non-200 -> []
        fake_conn = mock.MagicMock()
        fake_conn.getresponse.return_value.status = 404
        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_conn)
        assert wol_host_service._fetch_loaded_models(1) == []
        # connection error -> []
        def boom(*a, **k):
            raise ConnectionRefusedError()
        monkeypatch.setattr(wol_host_service.http.client, "HTTPConnection",
                            boom)
        assert wol_host_service._fetch_loaded_models(1) == []

    def test_watched_processes_reports_models(self, monkeypatch):
        proc = mock.MagicMock()
        proc.info = {"pid": 4711, "name": "llama-server.exe"}
        proc.cpu_percent.return_value = 0.0
        proc.memory_info.return_value = mock.MagicMock(rss=1)
        proc.create_time.return_value = 0
        proc.cmdline.return_value = ["llama-server.exe", "-m", "a.gguf"]
        fake_psutil = mock.MagicMock()
        fake_psutil.process_iter.return_value = [proc]
        monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
        monkeypatch.setattr(wol_host_service, "_check_port_loopback",
                            lambda port: True)
        monkeypatch.setattr(
            wol_host_service, "_fetch_models_and_up",
            lambda port, api_key="": (["Qwen3.8-Flash-256k-50", "glm-4.7-air"], {}, True))
        monkeypatch.setattr(wol_host_service, "_probe_api_identity",
                            lambda port, api_up=False, api_key="": {})
        wol_host_service._WATCH_PROCS.clear()
        try:
            result = wol_host_service._watched_processes(
                ["llama-server.exe:8080"])
        finally:
            wol_host_service._WATCH_PROCS.clear()
        info = result["llama-server.exe:8080"]
        assert info["api_port_open"] is True
        assert info["api_up"] is True
        assert info["api_features"] == ["models"]
        assert info["models"] == ["Qwen3.8-Flash-256k-50", "glm-4.7-air"]

    def test_watched_processes_no_models_when_port_closed(self, monkeypatch):
        proc = mock.MagicMock()
        proc.info = {"pid": 1, "name": "llama-server.exe"}
        proc.cpu_percent.return_value = 0.0
        proc.memory_info.return_value = mock.MagicMock(rss=1)
        proc.create_time.return_value = 0
        proc.cmdline.return_value = ["llama-server.exe"]
        fake_psutil = mock.MagicMock()
        fake_psutil.process_iter.return_value = [proc]
        monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
        monkeypatch.setattr(wol_host_service, "_check_port_loopback",
                            lambda port: False)
        called = []
        monkeypatch.setattr(
            wol_host_service, "_fetch_models_and_up",
            lambda port, api_key="": called.append(port) or ([], {}, False))
        wol_host_service._WATCH_PROCS.clear()
        try:
            result = wol_host_service._watched_processes(
                ["llama-server.exe:8080"])
        finally:
            wol_host_service._WATCH_PROCS.clear()
        assert "models" not in result["llama-server.exe:8080"]
        assert called == []  # API never queried while the port is closed

    def test_watched_processes_reports_model_metrics(self, monkeypatch):
        """v5: per-model t/s from GET /metrics?model=<name>."""
        proc = mock.MagicMock()
        proc.info = {"pid": 4711, "name": "llama-server.exe"}
        proc.cpu_percent.return_value = 0.0
        proc.memory_info.return_value = mock.MagicMock(rss=1)
        proc.create_time.return_value = 0
        proc.cmdline.return_value = ["llama-server.exe", "-m", "a.gguf"]
        fake_psutil = mock.MagicMock()
        fake_psutil.process_iter.return_value = [proc]
        monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
        monkeypatch.setattr(wol_host_service, "_check_port_loopback",
                            lambda port: True)
        monkeypatch.setattr(
            wol_host_service, "_fetch_models_and_up",
            lambda port, api_key="": (["Qwen3.8-Flash-256k-62", "glm-4.7-air"], {}, True))
        monkeypatch.setattr(wol_host_service, "_probe_api_identity",
                            lambda port, api_up=False, api_key="": {})
        monkeypatch.setattr(
            wol_host_service, "_fetch_model_metrics_and_activity",
            lambda port, name, api_key="": (({"prompt_tps": 261.15,
                                  "predicted_tps": 26.65}
                                 if name == "Qwen3.8-Flash-256k-62"
                                 else None), None))
        wol_host_service._WATCH_PROCS.clear()
        try:
            result = wol_host_service._watched_processes(
                ["llama-server.exe:8080"])
        finally:
            wol_host_service._WATCH_PROCS.clear()
        info = result["llama-server.exe:8080"]
        assert info["model_metrics"] == {
            "Qwen3.8-Flash-256k-62": {"prompt_tps": 261.15,
                                      "predicted_tps": 26.65}}


class TestModelThroughput:
    """llama.cpp Prometheus endpoint -> "model_metrics" (protocol v5)."""

    @pytest.fixture(autouse=True)
    def _clear_tps_cache(self):
        """The latch cache is module-level - keep tests independent."""
        wol_host_service._MODEL_TPS_CACHE.clear()
        yield
        wol_host_service._MODEL_TPS_CACHE.clear()

    def test_protocol_version_at_least_5(self):
        assert wol_host_service.PROTOCOL_VERSION >= 5

    def test_parse_prometheus_gauge(self):
        text = ("# HELP llamacpp:prompt_tokens_seconds Average\n"
                "# TYPE llamacpp:prompt_tokens_seconds gauge\n"
                "llamacpp:prompt_tokens_seconds 261.15\n"
                "llamacpp:predicted_tokens_seconds 26.6524\n")
        assert wol_host_service._parse_prometheus_gauge(
            text, wol_host_service._PROMPT_TPS_RE) == 261.15
        assert wol_host_service._parse_prometheus_gauge(
            text, wol_host_service._PREDICTED_TPS_RE) == 26.6524

    def test_parse_prometheus_gauge_edge_cases(self):
        g = wol_host_service._parse_prometheus_gauge
        p = wol_host_service._PROMPT_TPS_RE
        # Labels, exponent notation and zero parse fine.
        assert g('llamacpp:prompt_tokens_seconds{model="m"} 1.5e2', p) == 150.0
        assert g("llamacpp:prompt_tokens_seconds 0", p) == 0.0
        # NaN/Inf (server without traffic yet) = not measurable.
        assert g("llamacpp:prompt_tokens_seconds NaN", p) is None
        assert g("llamacpp:prompt_tokens_seconds -Inf", p) is None
        # Cumulative counters parse like any other gauge.
        pt = wol_host_service._PROMPT_TOKENS_TOTAL_RE
        nd = wol_host_service._N_DECODE_TOTAL_RE
        assert g("llamacpp:prompt_tokens_total 75873", pt) == 75873.0
        assert g('llamacpp:n_decode_total{model="m"} 1554', nd) == 1554.0
        # Missing metric and near-miss names never match.
        assert g("llamacpp:prompt_tokens_total 5", p) is None
        assert g("", p) is None

    def test_fetch_model_metrics_ok(self, monkeypatch):
        body = (b"# TYPE llamacpp:prompt_tokens_seconds gauge\n"
                b"llamacpp:prompt_tokens_seconds 261.15\n"
                b"# TYPE llamacpp:predicted_tokens_seconds gauge\n"
                b"llamacpp:predicted_tokens_seconds 26.6524\n")
        fake_conn = mock.MagicMock()
        fake_conn.getresponse.return_value.status = 200
        fake_conn.getresponse.return_value.read.return_value = body
        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_conn)
        assert wol_host_service._fetch_model_metrics(
            8080, "Qwen3.8-Flash-256k-62") == {
                "prompt_tps": 261.15, "predicted_tps": 26.6524}
        # Model name is URL-encoded into the query string. v7 accepts both
        # Prometheus text and a JSON body from the same endpoint.
        fake_conn.request.assert_called_once_with(
            "GET", "/metrics?model=Qwen3.8-Flash-256k-62",
            headers={"Accept": "text/plain, application/json"})

    def test_fetch_model_metrics_partial(self, monkeypatch):
        # Only the prompt gauge present -> predicted key is omitted.
        fake_conn = mock.MagicMock()
        fake_conn.getresponse.return_value.status = 200
        fake_conn.getresponse.return_value.read.return_value = (
            b"llamacpp:prompt_tokens_seconds 100\n")
        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_conn)
        assert wol_host_service._fetch_model_metrics(8080, "m") == {
            "prompt_tps": 100.0}

    def test_fetch_model_metrics_zero_latches_last_valid(self, monkeypatch):
        """Idle servers report 0 - the last non-zero reading is re-sent."""
        def fake_http(body):
            fake_conn = mock.MagicMock()
            fake_conn.getresponse.return_value.status = 200
            fake_conn.getresponse.return_value.read.return_value = body
            return fake_conn

        # 1) Fresh reading is latched.
        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_http(
                b"llamacpp:prompt_tokens_seconds 261.15\n"
                b"llamacpp:predicted_tokens_seconds 26.65\n"))
        assert wol_host_service._fetch_model_metrics(8080, "m") == {
            "prompt_tps": 261.15, "predicted_tps": 26.65}
        # 2) Idle poll (both gauges 0) -> last valid values are re-sent.
        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_http(
                b"llamacpp:prompt_tokens_seconds 0\n"
                b"llamacpp:predicted_tokens_seconds 0\n"))
        assert wol_host_service._fetch_model_metrics(8080, "m") == {
            "prompt_tps": 261.15, "predicted_tps": 26.65}
        # 3) Partial update: only a non-zero gauge replaces its latch slot.
        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_http(
                b"llamacpp:prompt_tokens_seconds 0\n"
                b"llamacpp:predicted_tokens_seconds 40\n"))
        assert wol_host_service._fetch_model_metrics(8080, "m") == {
            "prompt_tps": 261.15, "predicted_tps": 40.0}
        # 4) A different (port, model) key never sees another key's latch.
        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_http(
                b"llamacpp:prompt_tokens_seconds 0\n"
                b"llamacpp:predicted_tokens_seconds 0\n"))
        assert wol_host_service._fetch_model_metrics(8081, "m") is None

    def test_fetch_model_metrics_total_tokens(self, monkeypatch):
        """total_tokens = prompt_tokens_total + n_decode_total (fresh)."""
        def fake_http(body):
            fake_conn = mock.MagicMock()
            fake_conn.getresponse.return_value.status = 200
            fake_conn.getresponse.return_value.read.return_value = body
            return fake_conn

        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_http(
                b"llamacpp:prompt_tokens_seconds 0\n"
                b"llamacpp:predicted_tokens_seconds 0\n"
                b"llamacpp:prompt_tokens_total 75873\n"
                b"llamacpp:n_decode_total 1554\n"))
        # Nothing latched yet, but the growing counters alone are usable.
        assert wol_host_service._fetch_model_metrics(8080, "tot") == {
            "total_tokens": 77427}
        # Only one counter present -> it alone is the total.
        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_http(
                b"llamacpp:prompt_tokens_total 100\n"))
        assert wol_host_service._fetch_model_metrics(8080, "one") == {
            "total_tokens": 100}
        # Both counters 0 (fresh server) -> key omitted entirely.
        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_http(
                b"llamacpp:prompt_tokens_total 0\n"
                b"llamacpp:n_decode_total 0\n"))
        assert wol_host_service._fetch_model_metrics(8080, "zero") is None
        # Combined with a latched t/s reading.
        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_http(
                b"llamacpp:prompt_tokens_seconds 100\n"
                b"llamacpp:predicted_tokens_seconds 10\n"
                b"llamacpp:prompt_tokens_total 50\n"
                b"llamacpp:n_decode_total 5\n"))
        assert wol_host_service._fetch_model_metrics(8080, "both") == {
            "prompt_tps": 100.0, "predicted_tps": 10.0,
            "total_tokens": 55}

    def test_fetch_model_metrics_predicted_counter_preferred(self, monkeypatch):
        """tokens_predicted_total beats n_decode_total (decode CALLS only)."""
        def fake_http(body):
            fake_conn = mock.MagicMock()
            fake_conn.getresponse.return_value.status = 200
            fake_conn.getresponse.return_value.read.return_value = body
            return fake_conn

        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_http(
                b"llamacpp:prompt_tokens_total 1000\n"
                b"llamacpp:tokens_predicted_total 8000\n"
                b"llamacpp:n_decode_total 200\n"))
        assert wol_host_service._fetch_model_metrics(8080, "pred") == {
            "total_tokens": 9000}
        # Body without the real counter -> n_decode_total keeps working
        # (older llama.cpp releases).
        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_http(
                b"llamacpp:prompt_tokens_total 1000\n"
                b"llamacpp:n_decode_total 200\n"))
        assert wol_host_service._fetch_model_metrics(8080, "old") == {
            "total_tokens": 1200}

    def test_fetch_model_metrics_derives_throughput_from_counters(
            self, monkeypatch):
        """Gauges stuck at 0 (llama.cpp only fills them when a request
        FINISHES) still yield t/s - from the counter deltas instead."""
        bodies = [
            b"llamacpp:prompt_tokens_total 1000\n"
            b"llamacpp:prompt_seconds_total 20\n"
            b"llamacpp:tokens_predicted_total 500\n"
            b"llamacpp:tokens_predicted_seconds_total 25\n",
            b"llamacpp:prompt_tokens_total 3000\n"
            b"llamacpp:prompt_seconds_total 30\n"
            b"llamacpp:tokens_predicted_total 1500\n"
            b"llamacpp:tokens_predicted_seconds_total 45\n",
            # Nothing finished since the last scrape: counters unchanged,
            # gauges still 0 -> the last measured rate stays on screen.
            b"llamacpp:prompt_tokens_total 3000\n"
            b"llamacpp:prompt_seconds_total 30\n"
            b"llamacpp:tokens_predicted_total 1500\n"
            b"llamacpp:tokens_predicted_seconds_total 45\n",
            # Server restarted and reset its counters: no nonsense rate out
            # of the negative delta, but the new run's own average is used.
            b"llamacpp:prompt_tokens_total 10\n"
            b"llamacpp:prompt_seconds_total 1\n"
            b"llamacpp:tokens_predicted_total 5\n"
            b"llamacpp:tokens_predicted_seconds_total 0.5\n",
        ]

        def next_conn(*a, **k):
            body = bodies.pop(0)
            fake_conn = mock.MagicMock()
            fake_conn.getresponse.return_value.status = 200
            fake_conn.getresponse.return_value.read.return_value = body
            return fake_conn

        monkeypatch.setattr(wol_host_service.http.client, "HTTPConnection",
                            next_conn)
        # 1) First reading: average over everything the server did so far,
        #    so the dashboard has a number without waiting for a completion.
        assert wol_host_service._fetch_model_metrics(8080, "derive") == {
            "prompt_tps": 50.0, "predicted_tps": 20.0,
            "total_tokens": 1500}
        # 2) 2000 prompt tokens in 10 *inference* seconds, 1000 decoded
        #    tokens in 20 seconds - idle time and the poll period are not
        #    part of the divisor.
        assert wol_host_service._fetch_model_metrics(8080, "derive") == {
            "prompt_tps": 200.0, "predicted_tps": 50.0,
            "total_tokens": 4500}
        # 3) Quiet window: latched rates survive.
        assert wol_host_service._fetch_model_metrics(8080, "derive") == {
            "prompt_tps": 200.0, "predicted_tps": 50.0,
            "total_tokens": 4500}
        # 4) Reset counters: fresh average, fresh total.
        assert wol_host_service._fetch_model_metrics(8080, "derive") == {
            "prompt_tps": 10.0, "predicted_tps": 10.0,
            "total_tokens": 15}

    def test_fetch_model_metrics_derives_prompt_rate_only(self, monkeypatch):
        """One-sided measurement is fine: a decode-only window leaves the
        latched prefill rate alone instead of zeroing it."""
        def fake_http(body):
            fake_conn = mock.MagicMock()
            fake_conn.getresponse.return_value.status = 200
            fake_conn.getresponse.return_value.read.return_value = body
            return fake_conn

        # Older llama.cpp: no prompt_seconds_total -> nothing to derive, the
        # gauge pair is all there is.
        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_http(
                b"llamacpp:prompt_tokens_total 1000\n"
                b"llamacpp:tokens_predicted_total 500\n"
                b"llamacpp:tokens_predicted_seconds_total 25\n"))
        assert wol_host_service._fetch_model_metrics(8080, "oneside") == {
            "predicted_tps": 20.0, "total_tokens": 1500}

    def test_throughput_scrape_runs_before_other_metrics_probes(self,
                                                                monkeypatch):
        """llama.cpp resets its gauge bucket on EVERY /metrics scrape, so the
        throughput read must come first in a poll - the activity probe and
        the identity probe would otherwise leave it a millisecond window."""
        order: list = []
        proc = mock.MagicMock()
        proc.info = {"pid": 1, "name": "llama-server.exe"}
        proc.cpu_percent.return_value = 0.0
        proc.memory_info.return_value = mock.MagicMock(rss=1)
        proc.create_time.return_value = 0
        proc.cmdline.return_value = ["llama-server.exe"]
        fake_psutil = mock.MagicMock()
        fake_psutil.process_iter.return_value = [proc]
        monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
        monkeypatch.setattr(wol_host_service, "_check_port_loopback",
                            lambda port: True)

        def models(port, api_key=""):
            order.append("models")
            return ["M"], {}, True

        def tps(port, model, api_key=""):
            order.append("throughput")
            return ({"prompt_tps": 100.0, "predicted_tps": 10.0}, 0)

        def activity(port, api_key=""):
            order.append("activity")
            return 0

        def probe(port, api_up=False, api_key=""):
            order.append("probe")
            return {"api_kind": "llama.cpp"}

        monkeypatch.setattr(wol_host_service, "_fetch_models_and_up", models)
        monkeypatch.setattr(wol_host_service, "_fetch_model_metrics_and_activity",
                            tps)
        monkeypatch.setattr(wol_host_service, "_fetch_api_activity", activity)
        monkeypatch.setattr(wol_host_service, "_probe_api_identity", probe)
        wol_host_service._WATCH_PROCS.clear()
        try:
            info = wol_host_service._watched_processes(
                ["llama-server.exe:8080"])["llama-server.exe:8080"]
        finally:
            wol_host_service._WATCH_PROCS.clear()
        assert order.index("throughput") < order.index("activity")
        assert order.index("throughput") < order.index("probe")
        assert info["model_metrics"] == {"M": {"prompt_tps": 100.0,
                                              "predicted_tps": 10.0}}
        assert info["requests_active"] == 0

    def test_fetch_model_metrics_vllm_naming(self, monkeypatch):
        """strata:live_* throughputs + vllm: token counters (live Strata body)."""
        def fake_http(body):
            fake_conn = mock.MagicMock()
            fake_conn.getresponse.return_value.status = 200
            fake_conn.getresponse.return_value.read.return_value = body
            return fake_conn

        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_http(
                'vllm:num_requests_running{model_name="m"} 0\n'.encode()
                + b'vllm:prompt_tokens_total{model_name="m"} 516556\n'
                + b'vllm:generation_tokens_total{model_name="m"} 8377\n'
                + b'strata:live_prefill_tok_s_mean{model_name="m"} 210.5\n'
                + b'strata:live_tok_s{model_name="m"} 65.9\n'))
        assert wol_host_service._fetch_model_metrics(8080, "vllm") == {
            "prompt_tps": 210.5, "predicted_tps": 65.9,
            "total_tokens": 524933}

    def test_fetch_model_metrics_llamacpp_names_win(self, monkeypatch):
        """llama.cpp names are preferred when a server exports both."""
        def fake_http(body):
            fake_conn = mock.MagicMock()
            fake_conn.getresponse.return_value.status = 200
            fake_conn.getresponse.return_value.read.return_value = body
            return fake_conn

        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_http(
                b"llamacpp:prompt_tokens_seconds 100\n"
                b"llamacpp:predicted_tokens_seconds 10\n"
                b"llamacpp:prompt_tokens_total 50\n"
                b"llamacpp:n_decode_total 5\n"
                b"strata:live_prefill_tok_s_mean 999\n"
                b"strata:live_tok_s 999\n"
                b"vllm:prompt_tokens_total 999\n"
                b"vllm:generation_tokens_total 999\n"))
        assert wol_host_service._fetch_model_metrics(8080, "vllm-win") == {
            "prompt_tps": 100.0, "predicted_tps": 10.0,
            "total_tokens": 55}

    def test_fetch_model_metrics_vllm_counters_only(self, monkeypatch):
        """Plain vLLM has no tok/s gauge - the counters alone are usable."""
        def fake_http(body):
            fake_conn = mock.MagicMock()
            fake_conn.getresponse.return_value.status = 200
            fake_conn.getresponse.return_value.read.return_value = body
            return fake_conn

        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_http(
                b'vllm:prompt_tokens_total{model_name="m"} 100\n'
                b'vllm:generation_tokens_total{model_name="m"} 7\n'))
        assert wol_host_service._fetch_model_metrics(8080, "vllm-counters") \
            == {"total_tokens": 107}

    def test_fetch_model_metrics_degrades(self, monkeypatch):
        # non-200 -> None
        fake_conn = mock.MagicMock()
        fake_conn.getresponse.return_value.status = 404
        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_conn)
        assert wol_host_service._fetch_model_metrics(1, "m") is None
        # connection error -> None
        def boom(*a, **k):
            raise ConnectionRefusedError()
        monkeypatch.setattr(wol_host_service.http.client, "HTTPConnection",
                            boom)
        assert wol_host_service._fetch_model_metrics(1, "m") is None
        # empty model name -> no request at all
        assert wol_host_service._fetch_model_metrics(8080, "") is None


class TestApiCapabilityProbe:
    """Protocol v7: port-only watch entries + API capability fields."""

    @pytest.fixture(autouse=True)
    def _clear_caches(self):
        """Module-level caches would leak between tests."""
        wol_host_service._MODEL_TPS_CACHE.clear()
        wol_host_service._API_PROBE_CACHE.clear()
        yield
        wol_host_service._MODEL_TPS_CACHE.clear()
        wol_host_service._API_PROBE_CACHE.clear()

    def test_protocol_version_at_least_7(self):
        assert wol_host_service.PROTOCOL_VERSION >= 7

    def test_parse_json_metrics_strata_body(self):
        """A JSON /metrics body maps onto the model_metrics keys (v7)."""
        body = json.dumps({
            "live": {"tok_s": 72.2, "prefill_tok_s_mean": 398.0},
            "totals": {"prompt_tokens": 19000000, "output_tokens": 456405},
            "hardware": {"gpu": "RTX 5070 Ti"},
        })
        assert wol_host_service._parse_json_metrics(body) == {
            "prompt_tps": 398.0, "predicted_tps": 72.2,
            "total_tokens": 19456405}

    def test_parse_json_metrics_zero_and_garbage(self):
        # Idle server (all zeros) -> nothing usable.
        assert wol_host_service._parse_json_metrics(
            json.dumps({"live": {"tok_s": 0, "prefill_tok_s_mean": 0}})) == {}
        # Non-JSON / non-object bodies never raise.
        assert wol_host_service._parse_json_metrics("not json") == {}
        assert wol_host_service._parse_json_metrics("[1,2]") == {}

    def test_fetch_model_metrics_json_body(self, monkeypatch):
        """A JSON /metrics body flows through the same latch logic."""
        body = json.dumps({
            "live": {"tok_s": 30.0, "prefill_tok_s_mean": 200.0},
            "totals": {"prompt_tokens": 100, "output_tokens": 50},
        }).encode()
        fake_conn = mock.MagicMock()
        fake_conn.getresponse.return_value.status = 200
        fake_conn.getresponse.return_value.read.return_value = body
        monkeypatch.setattr(
            wol_host_service.http.client, "HTTPConnection",
            lambda *a, **k: fake_conn)
        assert wol_host_service._fetch_model_metrics(8090, "strata-m") == {
            "prompt_tps": 200.0, "predicted_tps": 30.0,
            "total_tokens": 150}

    def test_probe_api_identity_llama_cpp(self, monkeypatch):
        """/props with build_info -> kind llama.cpp + info extras."""
        def fake_get(port, path, accept, max_bytes=262_144, api_key="",
                     timeout=None):
            if path == "/health":
                return 200, json.dumps({"status": "ok", "loaded": True,
                                        "max_context": 8192})
            if path == "/props":
                return 200, json.dumps({"build_info": "build 5023",
                                        "total_slots": 4,
                                        "chat_template": "chatml"})
            if path == "/metrics":
                return 200, "# TYPE llamacpp:prompt_tokens_seconds gauge\n"
            return 404, ""
        monkeypatch.setattr(wol_host_service, "_http_get_loopback", fake_get)
        probe = wol_host_service._probe_api_identity(8080, api_up=True)
        assert probe["api_kind"] == "llama.cpp"
        assert probe["api_features_extra"] == ["health", "props", "metrics"]
        assert probe["api_info"] == {"server": "build 5023",
                                     "context": 8192, "slots": 4}

    def test_probe_api_identity_openai(self, monkeypatch):
        """No /props, but /health + api_up -> plain OpenAI server."""
        def fake_get(port, path, accept, max_bytes=262_144, api_key="",
                     timeout=None):
            if path == "/health":
                return 200, json.dumps({"status": "ok", "loaded": True,
                                        "max_context": 262144,
                                        "version": "Strata 0.1.30"})
            if path == "/props":
                return 404, ""
            if path == "/metrics":
                return 200, '{"live": {"tok_s": 1}}'
            return 404, ""
        monkeypatch.setattr(wol_host_service, "_http_get_loopback", fake_get)
        probe = wol_host_service._probe_api_identity(8081, api_up=True)
        assert probe["api_kind"] == "openai"
        assert probe["api_features_extra"] == ["health", "metrics"]
        assert probe["api_info"] == {"server": "Strata 0.1.30",
                                     "context": 262144}

    def test_probe_api_identity_silent_server(self, monkeypatch):
        """Nothing answers -> kind "unknown", no features/info; TTL-cached."""
        monkeypatch.setattr(wol_host_service, "_http_get_loopback",
                            lambda *a, **k: (None, ""))
        assert wol_host_service._probe_api_identity(8082) == {
            "api_kind": "unknown"}
        # Second call within the TTL window hits the cache (no re-probe).
        calls = []
        monkeypatch.setattr(
            wol_host_service, "_http_get_loopback",
            lambda *a, **k: calls.append(a[1]) or (None, ""))
        wol_host_service._probe_api_identity(8082)
        assert calls == []

    def test_port_only_entry_without_process_reports_api(self, monkeypatch):
        """:8080 with no matching process still probes port + API (v7)."""
        fake_psutil = mock.MagicMock()
        fake_psutil.process_iter.return_value = []
        monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
        monkeypatch.setattr(wol_host_service, "_check_port_loopback",
                            lambda port: True)
        monkeypatch.setattr(
            wol_host_service, "_fetch_models_and_up",
            lambda port, api_key="": (["qwen3.8-flash-next-iq3_s"], {}, True))
        monkeypatch.setattr(
            wol_host_service, "_probe_api_identity",
            lambda port, api_up=False, api_key="": {
                "api_kind": "openai",
                "api_features_extra": ["health", "metrics"],
                "api_info": {"server": "Strata 0.1.30",
                             "context": 262144, "slots": 1}})
        monkeypatch.setattr(
            wol_host_service, "_fetch_model_metrics_and_activity",
            lambda port, name, api_key="": ({"prompt_tps": 398.0,
                                             "predicted_tps": 72.2,
                                             "total_tokens": 19456405}, None))
        wol_host_service._WATCH_PROCS.clear()
        try:
            result = wol_host_service._watched_processes([":8081"])
        finally:
            wol_host_service._WATCH_PROCS.clear()
        info = result[":8081"]
        assert info["running"] is False          # no process watched
        assert info["api_port"] == 8081
        assert info["api_port_open"] is True
        assert info["api_up"] is True
        assert info["api_kind"] == "openai"
        assert info["api_features"] == ["models", "health", "metrics"]
        assert info["api_info"]["server"] == "Strata 0.1.30"
        assert info["models"] == ["qwen3.8-flash-next-iq3_s"]
        assert info["model_metrics"]["qwen3.8-flash-next-iq3_s"][
            "predicted_tps"] == 72.2

    def test_port_only_entry_closed_port_minimal(self, monkeypatch):
        """Closed port -> only running:false + api_port/api_port_open."""
        monkeypatch.setattr(wol_host_service, "_check_port_loopback",
                            lambda port: False)
        wol_host_service._WATCH_PROCS.clear()
        try:
            result = wol_host_service._watched_processes(["8081"])
        finally:
            wol_host_service._WATCH_PROCS.clear()
        info = result["8081"]
        assert info == {"running": False, "api_port": 8081,
                        "api_port_open": False}

    def test_named_entry_port_open_without_process_match(self, monkeypatch):
        """v7: process name misses but the port still gets probed."""
        fake_psutil = mock.MagicMock()
        fake_psutil.process_iter.return_value = []
        monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
        monkeypatch.setattr(wol_host_service, "_check_port_loopback",
                            lambda port: True)
        monkeypatch.setattr(
            wol_host_service, "_fetch_models_and_up",
            lambda port, api_key="": (["srv-model"], {}, True))
        monkeypatch.setattr(wol_host_service, "_probe_api_identity",
                            lambda port, api_up=False, api_key="": {"api_kind": "openai"})
        wol_host_service._WATCH_PROCS.clear()
        try:
            result = wol_host_service._watched_processes(
                ["llama-server.exe:8080"])
        finally:
            wol_host_service._WATCH_PROCS.clear()
        info = result["llama-server.exe:8080"]
        assert info["running"] is False
        assert info["api_port_open"] is True
        assert info["api_up"] is True
        assert info["models"] == ["srv-model"]


class TestRequestsActive:
    """Protocol v9 "requests_active": is an inference job running right now?"""

    def test_prometheus_processing_plus_deferred(self, monkeypatch):
        body = (
            "# TYPE llamacpp:requests_processing gauge\n"
            'llamacpp:requests_processing{model="m"} 2\n'
            "# TYPE llamacpp:requests_deferred gauge\n"
            "llamacpp:requests_deferred 3\n")
        monkeypatch.setattr(wol_host_service, "_http_get_loopback",
                            lambda port, path, accept, max_bytes=262_144, api_key="",
                            timeout=None:
                            (200, body) if path == "/metrics" else (404, ""))
        assert wol_host_service._fetch_api_activity(8080) == 5

    def test_prometheus_both_zero_is_idle(self, monkeypatch):
        body = ("llamacpp:requests_processing 0\n"
                "llamacpp:requests_deferred 0\n")
        monkeypatch.setattr(wol_host_service, "_http_get_loopback",
                            lambda *a, **k: (200, body))
        assert wol_host_service._fetch_api_activity(8080) == 0

    def test_prometheus_only_processing_present(self, monkeypatch):
        """One gauge missing is fine — the other alone is the count."""
        monkeypatch.setattr(
            wol_host_service, "_http_get_loopback",
            lambda *a, **k: (200, "llamacpp:requests_processing 1\n"))
        assert wol_host_service._fetch_api_activity(8080) == 1

    def test_prometheus_no_gauges_returns_none(self, monkeypatch):
        """A /metrics body without either gauge = not measurable."""
        monkeypatch.setattr(
            wol_host_service, "_http_get_loopback",
            lambda *a, **k: (200, "llamacpp:prompt_tokens_total 5\n"))
        assert wol_host_service._fetch_api_activity(8080) is None

    def test_vllm_running_plus_waiting(self, monkeypatch):
        """vLLM naming (and Strata answering Accept: text/plain)."""
        body = (
            "# TYPE vllm:num_requests_running gauge\n"
            'vllm:num_requests_running{model_name="qwen3.8-flash"} 1\n'
            "# TYPE vllm:num_requests_waiting gauge\n"
            'vllm:num_requests_waiting{model_name="qwen3.8-flash"} 2\n')
        monkeypatch.setattr(wol_host_service, "_http_get_loopback",
                            lambda *a, **k: (200, body))
        assert wol_host_service._fetch_api_activity(8080) == 3

    def test_vllm_both_zero_is_idle(self, monkeypatch):
        body = ('vllm:num_requests_running{model_name="m"} 0\n'
                'vllm:num_requests_waiting{model_name="m"} 0\n')
        monkeypatch.setattr(wol_host_service, "_http_get_loopback",
                            lambda *a, **k: (200, body))
        assert wol_host_service._fetch_api_activity(8080) == 0

    def test_llamacpp_names_take_precedence(self, monkeypatch):
        """A server exporting both name sets is read with llama.cpp first."""
        body = ("llamacpp:requests_processing 2\n"
                "llamacpp:requests_deferred 0\n"
                "vllm:num_requests_running 5\n"
                "vllm:num_requests_waiting 5\n")
        monkeypatch.setattr(wol_host_service, "_http_get_loopback",
                            lambda *a, **k: (200, body))
        assert wol_host_service._fetch_api_activity(8080) == 2

    def test_vllm_body_without_request_gauges_returns_none(self, monkeypatch):
        """Other vllm: gauges alone must not be mistaken for activity."""
        body = ("vllm:kv_cache_usage_perc{model_name=\"m\"} 0.0\n"
                "vllm:prompt_tokens_total{model_name=\"m\"} 516556\n")
        monkeypatch.setattr(wol_host_service, "_http_get_loopback",
                            lambda *a, **k: (200, body))
        assert wol_host_service._fetch_api_activity(8080) is None

    def test_json_queued_counts_as_active(self, monkeypatch):
        body = json.dumps({"live": {"queued": 2, "state": "idle"}})
        monkeypatch.setattr(wol_host_service, "_http_get_loopback",
                            lambda *a, **k: (200, body))
        assert wol_host_service._fetch_api_activity(8081) == 1

    def test_json_non_idle_state_counts_as_active(self, monkeypatch):
        body = json.dumps({"live": {"state": "decoding", "tok_s": None}})
        monkeypatch.setattr(wol_host_service, "_http_get_loopback",
                            lambda *a, **k: (200, body))
        assert wol_host_service._fetch_api_activity(8081) == 1

    def test_json_throughput_above_zero_counts_as_active(self, monkeypatch):
        body = json.dumps({"live": {"state": "idle", "tok_s": 0,
                                    "prefill_tok_s_mean": 210.0}})
        monkeypatch.setattr(wol_host_service, "_http_get_loopback",
                            lambda *a, **k: (200, body))
        assert wol_host_service._fetch_api_activity(8081) == 1

    def test_json_idle_returns_zero(self, monkeypatch):
        body = json.dumps({"live": {"queued": 0, "state": "idle",
                                    "tok_s": None}})
        monkeypatch.setattr(wol_host_service, "_http_get_loopback",
                            lambda *a, **k: (200, body))
        assert wol_host_service._fetch_api_activity(8081) == 0

    def test_json_without_live_returns_none(self, monkeypatch):
        monkeypatch.setattr(
            wol_host_service, "_http_get_loopback",
            lambda *a, **k: (200, json.dumps({"totals": {}})))
        assert wol_host_service._fetch_api_activity(8081) is None

    def test_degrades_to_none(self, monkeypatch):
        # non-200 -> None
        monkeypatch.setattr(wol_host_service, "_http_get_loopback",
                            lambda *a, **k: (404, ""))
        assert wol_host_service._fetch_api_activity(8080) is None
        # no answer at all -> None
        monkeypatch.setattr(wol_host_service, "_http_get_loopback",
                            lambda *a, **k: (None, ""))
        assert wol_host_service._fetch_api_activity(8080) is None
        # unparseable JSON-looking body -> None
        monkeypatch.setattr(wol_host_service, "_http_get_loopback",
                            lambda *a, **k: (200, "{not json"))
        assert wol_host_service._fetch_api_activity(8080) is None

    # ── multi-model servers (llama-swap, llama.cpp model router) ────────
    # A plain GET /metrics is refused there with
    # 400 {"error":{"message":"model name is missing from the request"}};
    # only GET /metrics?model=<name> answers, and that body carries the
    # model's own requests_processing/requests_deferred pair. The host
    # already reads it for the throughput figures, so the activity count
    # costs nothing extra - and without it a multi-model llama.cpp sat on
    # the amber struck-through "activity not measurable" bolt forever.

    @staticmethod
    def _multi_model_http(bodies: "dict[str, str]"):
        """``_http_get_loopback`` stand-in of such a server.

        Plain ``/metrics`` -> 400 with that error body, ``/metrics?model=<name>``
        -> 200 with the body given for *name* in *bodies*.
        """
        def fake_get(port, path, accept, max_bytes=262_144, api_key="",
                     timeout=None):
            if path == "/metrics":
                return 400, ('{"error":{"code":400,"message":"model name is '
                             'missing from the request",'
                             '"type":"invalid_request_error"}}')
            if path.startswith("/metrics?model="):
                name = path.split("=", 1)[1]
                if name in bodies:
                    return 200, bodies[name]
            return 404, ""
        return fake_get

    def _patch_watch_machinery(self, monkeypatch, models):
        proc = mock.MagicMock()
        proc.info = {"pid": 1, "name": "llama-server.exe"}
        proc.cpu_percent.return_value = 0.0
        proc.memory_info.return_value = mock.MagicMock(rss=1)
        proc.create_time.return_value = 0
        proc.cmdline.return_value = ["llama-server.exe"]
        fake_psutil = mock.MagicMock()
        fake_psutil.process_iter.return_value = [proc]
        monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
        monkeypatch.setattr(wol_host_service, "_check_port_loopback",
                            lambda port: True)
        monkeypatch.setattr(
            wol_host_service, "_fetch_models_and_up",
            lambda port, api_key="": (list(models), {}, True))
        monkeypatch.setattr(wol_host_service, "_probe_api_identity",
                            lambda port, api_up=False, api_key="": {})

    def test_per_model_probe_returns_activity_too(self, monkeypatch):
        """One per-model body yields throughput AND the activity count."""
        body = ("llamacpp:prompt_tokens_seconds 261.15\n"
                "llamacpp:predicted_tokens_seconds 26.65\n"
                "llamacpp:requests_processing 2\n"
                "llamacpp:requests_deferred 1\n")
        monkeypatch.setattr(
            wol_host_service, "_http_get_loopback",
            lambda *a, **k: (200, body))
        metrics, activity = wol_host_service._fetch_model_metrics_and_activity(
            8080, "MM0-One")
        assert metrics == {"prompt_tps": 261.15, "predicted_tps": 26.65}
        assert activity == 3

    def test_sum_model_activity(self):
        """No count at all stays None; counts sum, negatives clamp to 0."""
        assert wol_host_service._sum_model_activity(None) is None
        assert wol_host_service._sum_model_activity([None, None]) is None
        assert wol_host_service._sum_model_activity([0, 0]) == 0
        assert wol_host_service._sum_model_activity([2, None, 1]) == 3
        assert wol_host_service._sum_model_activity([-1, 2]) == 2

    def test_multi_model_activity_summed_over_models(self, monkeypatch):
        """400 on plain /metrics -> the per-model counts add up instead."""
        busy = ("llamacpp:prompt_tokens_seconds 261.15\n"
                "llamacpp:requests_processing 2\n"
                "llamacpp:requests_deferred 1\n")
        idle = "llamacpp:requests_processing 0\n"
        monkeypatch.setattr(
            wol_host_service, "_http_get_loopback",
            self._multi_model_http({"MM1-Mistral": busy, "MM1-Gemma": idle}))
        self._patch_watch_machinery(monkeypatch, ["MM1-Mistral", "MM1-Gemma"])
        wol_host_service._WATCH_PROCS.clear()
        try:
            info = wol_host_service._watched_processes(
                ["llama-server.exe:8080"])["llama-server.exe:8080"]
        finally:
            wol_host_service._WATCH_PROCS.clear()
        assert info["requests_active"] == 3
        assert info["model_metrics"]["MM1-Mistral"]["prompt_tps"] == 261.15
        # the endpoint is there, only its plain form is refused
        assert "metrics" in info["api_features"]

    def test_multi_model_all_idle_is_idle_not_warn(self, monkeypatch):
        """Every model idle -> requests_active 0, not a missing field."""
        idle = "llamacpp:requests_processing 0\n"
        monkeypatch.setattr(
            wol_host_service, "_http_get_loopback",
            self._multi_model_http({"MM2-Mistral": idle, "MM2-Gemma": idle}))
        self._patch_watch_machinery(monkeypatch, ["MM2-Mistral", "MM2-Gemma"])
        wol_host_service._WATCH_PROCS.clear()
        try:
            info = wol_host_service._watched_processes(
                ["llama-server.exe:8080"])["llama-server.exe:8080"]
        finally:
            wol_host_service._WATCH_PROCS.clear()
        assert info["requests_active"] == 0

    def test_plain_activity_answer_wins_over_the_sum(self, monkeypatch):
        """A single-model server keeps its server-wide count (no summing)."""
        plain = ("llamacpp:requests_processing 5\n"
                 "llamacpp:requests_deferred 0\n")
        per_model = ("llamacpp:requests_processing 2\n"
                     "llamacpp:prompt_tokens_seconds 100\n")

        def fake_get(port, path, accept, max_bytes=262_144, api_key="",
                     timeout=None):
            if path == "/metrics":
                return 200, plain
            if path == "/metrics?model=MM3-Mistral":
                return 200, per_model
            return 404, ""

        monkeypatch.setattr(wol_host_service, "_http_get_loopback", fake_get)
        self._patch_watch_machinery(monkeypatch, ["MM3-Mistral"])
        wol_host_service._WATCH_PROCS.clear()
        try:
            info = wol_host_service._watched_processes(
                ["llama-server.exe:8080"])["llama-server.exe:8080"]
        finally:
            wol_host_service._WATCH_PROCS.clear()
        assert info["requests_active"] == 5

    def test_multi_model_without_activity_gauges_omits_field(self, monkeypatch):
        """No activity gauge anywhere -> still unmeasurable, never "idle"."""
        body = "llamacpp:prompt_tokens_total 100\n"
        monkeypatch.setattr(
            wol_host_service, "_http_get_loopback",
            self._multi_model_http({"MM4-Mistral": body, "MM4-Gemma": body}))
        self._patch_watch_machinery(monkeypatch, ["MM4-Mistral", "MM4-Gemma"])
        wol_host_service._WATCH_PROCS.clear()
        try:
            info = wol_host_service._watched_processes(
                ["llama-server.exe:8080"])["llama-server.exe:8080"]
        finally:
            wol_host_service._WATCH_PROCS.clear()
        assert "requests_active" not in info

    def test_partial_coverage_may_not_be_reported_as_idle(self, monkeypatch):
        """A model that did not answer stays unknown - unknown is not "idle"."""
        idle = "llamacpp:requests_processing 0\n"
        monkeypatch.setattr(
            wol_host_service, "_http_get_loopback",
            self._multi_model_http({"MM5-Mistral": idle}))  # MM5-Gemma -> 404
        self._patch_watch_machinery(monkeypatch, ["MM5-Mistral", "MM5-Gemma"])
        wol_host_service._WATCH_PROCS.clear()
        try:
            info = wol_host_service._watched_processes(
                ["llama-server.exe:8080"])["llama-server.exe:8080"]
        finally:
            wol_host_service._WATCH_PROCS.clear()
        assert "requests_active" not in info

    def test_partial_coverage_still_reports_a_busy_model(self, monkeypatch):
        """One count above 0 is proof enough, however incomplete the rest is."""
        busy = "llamacpp:requests_processing 1\n"
        monkeypatch.setattr(
            wol_host_service, "_http_get_loopback",
            self._multi_model_http({"MM6-Mistral": busy}))  # MM6-Gemma -> 404
        self._patch_watch_machinery(monkeypatch, ["MM6-Mistral", "MM6-Gemma"])
        wol_host_service._WATCH_PROCS.clear()
        try:
            info = wol_host_service._watched_processes(
                ["llama-server.exe:8080"])["llama-server.exe:8080"]
        finally:
            wol_host_service._WATCH_PROCS.clear()
        assert info["requests_active"] == 1

    def test_two_entries_on_one_port_do_not_share_one_sum(self, monkeypatch):
        """Each watch entry reports its own count, not the port's doubled one."""
        busy = "llamacpp:requests_processing 1\n"
        monkeypatch.setattr(
            wol_host_service, "_http_get_loopback",
            self._multi_model_http({"MM7-Mistral": busy}))
        self._patch_watch_machinery(monkeypatch, ["MM7-Mistral"])
        wol_host_service._WATCH_PROCS.clear()
        try:
            result = wol_host_service._watched_processes(
                ["llama-server.exe:8080", ":8080"])
        finally:
            wol_host_service._WATCH_PROCS.clear()
        assert result["llama-server.exe:8080"]["requests_active"] == 1
        assert result[":8080"]["requests_active"] == 1

    def test_watched_processes_reports_requests_active(self, monkeypatch):
        """v9: the watch entry carries requests_active when measurable."""
        proc = mock.MagicMock()
        proc.info = {"pid": 4711, "name": "llama-server.exe"}
        proc.cpu_percent.return_value = 0.0
        proc.memory_info.return_value = mock.MagicMock(rss=1)
        proc.create_time.return_value = 0
        proc.cmdline.return_value = ["llama-server.exe", "-m", "a.gguf"]
        fake_psutil = mock.MagicMock()
        fake_psutil.process_iter.return_value = [proc]
        monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
        monkeypatch.setattr(wol_host_service, "_check_port_loopback",
                            lambda port: True)
        monkeypatch.setattr(
            wol_host_service, "_fetch_models_and_up",
            lambda port, api_key="": (["m"], {}, True))
        monkeypatch.setattr(wol_host_service, "_probe_api_identity",
                            lambda port, api_up=False, api_key="": {})
        monkeypatch.setattr(wol_host_service, "_fetch_model_metrics_and_activity",
                            lambda port, name, api_key="": (None, None))
        monkeypatch.setattr(wol_host_service, "_fetch_api_activity",
                            lambda port, api_key="": 2)
        wol_host_service._WATCH_PROCS.clear()
        try:
            result = wol_host_service._watched_processes(
                ["llama-server.exe:8080"])
        finally:
            wol_host_service._WATCH_PROCS.clear()
        assert result["llama-server.exe:8080"]["requests_active"] == 2

    def test_watched_processes_omits_field_when_unmeasurable(self, monkeypatch):
        """No /metrics answer -> the key is absent, the client hides its badge."""
        proc = mock.MagicMock()
        proc.info = {"pid": 4711, "name": "llama-server.exe"}
        proc.cpu_percent.return_value = 0.0
        proc.memory_info.return_value = mock.MagicMock(rss=1)
        proc.create_time.return_value = 0
        proc.cmdline.return_value = ["llama-server.exe"]
        fake_psutil = mock.MagicMock()
        fake_psutil.process_iter.return_value = [proc]
        monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
        monkeypatch.setattr(wol_host_service, "_check_port_loopback",
                            lambda port: True)
        monkeypatch.setattr(
            wol_host_service, "_fetch_models_and_up",
            lambda port, api_key="": (["m"], {}, True))
        monkeypatch.setattr(wol_host_service, "_probe_api_identity",
                            lambda port, api_up=False, api_key="": {})
        monkeypatch.setattr(wol_host_service, "_fetch_model_metrics_and_activity",
                            lambda port, name, api_key="": (None, None))
        monkeypatch.setattr(wol_host_service, "_fetch_api_activity",
                            lambda port, api_key="": None)
        wol_host_service._WATCH_PROCS.clear()
        try:
            result = wol_host_service._watched_processes(
                ["llama-server.exe:8080"])
        finally:
            wol_host_service._WATCH_PROCS.clear()
        assert "requests_active" not in result["llama-server.exe:8080"]

    def test_watched_processes_no_activity_fetch_when_port_closed(
            self, monkeypatch):
        """Closed API port -> /metrics is never queried for activity."""
        proc = mock.MagicMock()
        proc.info = {"pid": 1, "name": "llama-server.exe"}
        proc.cpu_percent.return_value = 0.0
        proc.memory_info.return_value = mock.MagicMock(rss=1)
        proc.create_time.return_value = 0
        proc.cmdline.return_value = ["llama-server.exe"]
        fake_psutil = mock.MagicMock()
        fake_psutil.process_iter.return_value = [proc]
        monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
        monkeypatch.setattr(wol_host_service, "_check_port_loopback",
                            lambda port: False)
        called = []
        monkeypatch.setattr(
            wol_host_service, "_fetch_api_activity",
            lambda port, api_key="": called.append(port) or None)
        wol_host_service._WATCH_PROCS.clear()
        try:
            result = wol_host_service._watched_processes(
                ["llama-server.exe:8080"])
        finally:
            wol_host_service._WATCH_PROCS.clear()
        assert called == []
        assert "requests_active" not in result["llama-server.exe:8080"]


class TestMetricsTimeout:
    """``/metrics`` gets its own, longer timeout.

    Building the /metrics body is expensive server-side (Strata samples
    every GPU plus psutil), so the 0.6 s model timeout timed a readable
    server out while /v1/models answered fine — the device list then sat
    on the amber "activity not measurable" bolt.
    """

    def test_metrics_timeout_exceeds_model_timeout(self):
        assert (wol_host_service.WATCH_METRICS_TIMEOUT_S
                > wol_host_service.WATCH_MODELS_TIMEOUT_S)

    def test_default_connection_keeps_model_timeout(self, monkeypatch):
        conn = mock.MagicMock()
        conn.getresponse.return_value.status = 200
        conn.getresponse.return_value.read.return_value = b"{}"
        factory = mock.MagicMock(return_value=conn)
        monkeypatch.setattr(wol_host_service.http.client, "HTTPConnection",
                            factory)
        wol_host_service._http_get_loopback(8080, "/health",
                                            "application/json")
        assert factory.call_args.kwargs["timeout"] == (
            wol_host_service.WATCH_MODELS_TIMEOUT_S)

    def test_explicit_timeout_reaches_connection(self, monkeypatch):
        conn = mock.MagicMock()
        conn.getresponse.return_value.status = 200
        conn.getresponse.return_value.read.return_value = b"{}"
        factory = mock.MagicMock(return_value=conn)
        monkeypatch.setattr(wol_host_service.http.client, "HTTPConnection",
                            factory)
        wol_host_service._http_get_loopback(
            8080, "/metrics", "application/json",
            timeout=wol_host_service.WATCH_METRICS_TIMEOUT_S)
        assert factory.call_args.kwargs["timeout"] == (
            wol_host_service.WATCH_METRICS_TIMEOUT_S)

    def test_activity_probe_uses_metrics_timeout(self, monkeypatch):
        seen = []
        body = json.dumps({"live": {"state": "idle", "queued": 0}})
        monkeypatch.setattr(
            wol_host_service, "_http_get_loopback",
            lambda port, path, accept, max_bytes=262_144, api_key="",
            timeout=None: seen.append((path, timeout)) or (200, body))
        assert wol_host_service._fetch_api_activity(8080) == 0
        assert seen == [("/metrics", wol_host_service.WATCH_METRICS_TIMEOUT_S)]

    def test_model_metrics_probe_uses_metrics_timeout(self, monkeypatch):
        seen = []
        monkeypatch.setattr(
            wol_host_service, "_http_get_loopback",
            lambda port, path, accept, max_bytes=262_144, api_key="",
            timeout=None: seen.append((path, timeout)) or (200, "{}"))
        wol_host_service._fetch_model_metrics(8080, "m")
        assert [call[1] for call in seen] == [
            wol_host_service.WATCH_METRICS_TIMEOUT_S]

    def test_identity_probe_splits_cheap_and_metrics_timeout(
            self, monkeypatch):
        """health/props stay fast; only the /metrics hit is patient."""
        wol_host_service._API_PROBE_CACHE.clear()
        seen = []

        def fake_get(port, path, accept, max_bytes=262_144, api_key="",
                     timeout=None):
            seen.append((path, timeout))
            return 200, json.dumps({"max_context": 8192})

        monkeypatch.setattr(wol_host_service, "_http_get_loopback", fake_get)
        wol_host_service._probe_api_identity(8096)
        by_path = dict(seen)
        assert by_path["/health"] is None
        assert by_path["/props"] is None
        assert by_path["/metrics"] == wol_host_service.WATCH_METRICS_TIMEOUT_S


class TestBatchGating:
    def test_default_is_disabled(self, tmp_path, monkeypatch):
        monkeypatch.setattr(wol_host_service, "_CONFIG_FILE",
                            str(tmp_path / "service.json"))
        assert wol_host_service.is_batch_allowed() is False

    def test_enable_and_disable(self, tmp_path, monkeypatch):
        monkeypatch.setattr(wol_host_service, "_CONFIG_FILE",
                            str(tmp_path / "service.json"))
        assert wol_host_service.set_batch_allowed(True) is True
        assert wol_host_service.is_batch_allowed() is True
        wol_host_service.set_batch_allowed(False)
        assert wol_host_service.is_batch_allowed() is False


@pytest.mark.skipif(os.name != "nt", reason="cmd.exe required")
class TestRunBatchScript:
    def test_exit_code_and_output(self):
        result = wol_host_service.run_batch_script("@echo off\r\necho hello\r\n")
        assert result["status"] == "ok"
        assert result["exit_code"] == 0
        assert "hello" in result["stdout"]
        assert result["duration_ms"] >= 0

    def test_nonzero_exit_code(self):
        result = wol_host_service.run_batch_script("@echo off\r\nexit /b 3\r\n")
        assert result["status"] == "ok"
        assert result["exit_code"] == 3

    def test_timeout(self):
        result = wol_host_service.run_batch_script(
            "@echo off\r\nping -n 30 127.0.0.1 >nul\r\n", timeout=1)
        assert result["status"] == "error"
        assert "timed out" in result["message"]

    def test_empty_script_rejected(self):
        result = wol_host_service.run_batch_script("   ")
        assert result["status"] == "error"

    def test_too_long_script_rejected(self):
        result = wol_host_service.run_batch_script("x" * (
            wol_host_service.MAX_SCRIPT_CHARS + 1))
        assert result["status"] == "error"
        assert "too long" in result["message"]


@pytest.mark.skipif(os.name != "nt", reason="Windows profile env only")
class TestBatchProfileEnv:
    """Profile-env injection: a batch must see the authenticated user's
    %USERPROFILE%/%APPDATA%/%LOCALAPPDATA%, not the SYSTEM service ones."""

    def _capture_run(self, monkeypatch):
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["env"] = kwargs.get("env")

            class _Result:
                returncode = 0
                stdout = b"ok"
                stderr = b""

            return _Result()

        monkeypatch.setattr(wol_host_service.subprocess, "run", fake_run)
        return captured

    def test_env_overrides_merge_into_child_env(self, monkeypatch):
        captured = self._capture_run(monkeypatch)
        result = wol_host_service.run_batch_script(
            "echo hi", env_overrides={"LOCALAPPDATA": r"C:\Users\u\AppData\Local"})
        assert result["status"] == "ok"
        env = captured["env"]
        assert env is not None
        assert env["LOCALAPPDATA"] == r"C:\Users\u\AppData\Local"
        # merged with, not replacing, the inherited environment:
        assert env.get("PATH") == os.environ.get("PATH")

    def test_no_overrides_inherits_service_env(self, monkeypatch):
        captured = self._capture_run(monkeypatch)
        wol_host_service.run_batch_script("echo hi")
        assert captured["env"] is None

    def test_user_batch_env_from_resolved_profile(self, monkeypatch, tmp_path):
        monkeypatch.setattr(wol_host_service, "logon_user_token",
                            lambda u, p: object())
        monkeypatch.setattr(wol_host_service, "_profile_dir_from_token",
                            lambda tok: str(tmp_path))
        monkeypatch.setattr(wol_host_service.ctypes.windll.kernel32,
                            "CloseHandle", lambda h: None)
        env = wol_host_service.user_batch_env("DOMAIN\\cp", "pw")
        assert env["USERPROFILE"] == str(tmp_path)
        assert env["USERNAME"] == "cp"
        assert env["LOCALAPPDATA"] == os.path.join(
            str(tmp_path), "AppData", "Local")
        assert env["APPDATA"] == os.path.join(
            str(tmp_path), "AppData", "Roaming")

    def test_user_batch_env_falls_back_to_default_layout(self, monkeypatch,
                                                         tmp_path):
        (tmp_path / "Users" / "stratauser").mkdir(parents=True)
        monkeypatch.setenv("SystemDrive", str(tmp_path))
        monkeypatch.setattr(wol_host_service, "logon_user_token",
                            lambda u, p: object())
        monkeypatch.setattr(wol_host_service, "_profile_dir_from_token",
                            lambda tok: None)
        monkeypatch.setattr(wol_host_service.ctypes.windll.kernel32,
                            "CloseHandle", lambda h: None)
        env = wol_host_service.user_batch_env("stratauser", "pw")
        assert env["USERPROFILE"].lower() == str(
            tmp_path / "Users" / "stratauser").lower()
        assert env["USERNAME"] == "stratauser"

    def test_user_batch_env_bad_credentials_is_empty(self):
        assert wol_host_service.user_batch_env(
            "wol_no_such_user_xyz", "x") == {}

    def test_user_batch_env_needs_credentials(self):
        assert wol_host_service.user_batch_env("", "") == {}


class TestCommandDispatch:
    """_CommandHandler.handle routing for the new commands (mocked auth)."""

    class _Sock:
        def __init__(self, request: bytes):
            self._request = request
            self.sent = b""

        def recv(self, _size):
            data, self._request = self._request, b""
            return data

        def sendall(self, data):
            self.sent += data

    def _handle(self, request: bytes, **patches):
        import contextlib
        import json

        handler = wol_host_service._CommandHandler.__new__(
            wol_host_service._CommandHandler)
        handler.request = self._Sock(request)
        # handler.handle() reads self.client_address for the auth throttle /
        # audit log; __new__ skips socketserver's constructor, so fake it.
        handler.client_address = ("127.0.0.1", 12345)
        # Each dispatch starts from a clean throttle state.
        wol_host_service.auth_reset_state()
        ctx = (mock.patch.multiple(wol_host_service, **patches)
               if patches else contextlib.nullcontext())
        with ctx:
            handler.handle()
        return json.loads(handler.request.sent.decode("utf-8").strip())

    def test_metrics_requires_auth(self):
        response = self._handle(
            b'{"command":"metrics","username":"u","password":"p"}\n',
            validate_credentials=lambda u, p: False,
            collect_metrics=lambda: {"status": "ok"},
        )
        assert response["status"] == "error"
        assert "Authentication failed" in response["message"]

    def test_metrics_ok(self):
        response = self._handle(
            b'{"command":"metrics","username":"u","password":"p"}\n',
            validate_credentials=lambda u, p: True,
            collect_metrics=lambda: {"status": "ok", "cpu": 1.0,
                                     "protocol": 2},
        )
        assert response["cpu"] == 1.0

    def test_run_batch_gated(self):
        response = self._handle(
            b'{"command":"run_batch","username":"u","password":"p","script":"echo"}\n',
            validate_credentials=lambda u, p: True,
            is_batch_allowed=lambda: False,
        )
        assert response["status"] == "error"
        assert "disabled" in response["message"]

    def test_run_batch_executes_when_allowed(self):
        seen = {}

        def _fake_batch(script, timeout, env_overrides):
            seen["env_overrides"] = env_overrides
            return {"status": "ok", "exit_code": 0, "stdout": "hi",
                    "stderr": "", "duration_ms": 1, "truncated": False}

        response = self._handle(
            b'{"command":"run_batch","username":"u","password":"p","script":"echo hi"}\n',
            validate_credentials=lambda u, p: True,
            is_batch_allowed=lambda: True,
            user_batch_env=lambda u, p: {"LOCALAPPDATA": r"Z:\profile\AppData\Local"},
            run_batch_script=_fake_batch,
        )
        assert response["exit_code"] == 0
        assert seen["env_overrides"] == {"LOCALAPPDATA": r"Z:\profile\AppData\Local"}

    def test_unknown_command(self):
        response = self._handle(b'{"command":"nuke"}\n')
        assert response["status"] == "error"
        assert "Unknown command" in response["message"]


class TestAuthThrottling:
    """auth_check_allowed/record_* exponential lockout logic."""

    def setup_method(self):
        wol_host_service.auth_reset_state()

    def test_no_failures_allows(self):
        allowed, retry = wol_host_service.auth_check_allowed("1.2.3.4", "u")
        assert (allowed, retry) == (True, 0)

    def test_below_threshold_allows(self):
        for _ in range(wol_host_service.auth_max_attempts() - 1):
            wol_host_service.auth_record_failure("1.2.3.4", "u")
        allowed, _ = wol_host_service.auth_check_allowed("1.2.3.4", "u")
        assert allowed is True

    def test_at_threshold_locks_out(self):
        for _ in range(wol_host_service.auth_max_attempts()):
            wol_host_service.auth_record_failure("1.2.3.4", "u")
        allowed, retry = wol_host_service.auth_check_allowed("1.2.3.4", "u")
        assert allowed is False
        assert retry > 0

    def test_lockout_is_per_ip_and_user(self):
        for _ in range(wol_host_service.auth_max_attempts()):
            wol_host_service.auth_record_failure("1.2.3.4", "u")
        # A different IP or user is unaffected.
        assert wol_host_service.auth_check_allowed("5.6.7.8", "u")[0] is True
        assert wol_host_service.auth_check_allowed("1.2.3.4", "other")[0] is True

    def test_success_resets_state(self):
        for _ in range(wol_host_service.auth_max_attempts()):
            wol_host_service.auth_record_failure("1.2.3.4", "u")
        wol_host_service.auth_record_success("1.2.3.4", "u")
        assert wol_host_service.auth_check_allowed("1.2.3.4", "u")[0] is True

    def test_lockout_scales_exponentially(self, monkeypatch):
        # After the base threshold, each additional failure doubles the window.
        base = wol_host_service.AUTH_LOCKOUT_BASE_SECONDS
        n = wol_host_service.auth_max_attempts()
        for _ in range(n):
            wol_host_service.auth_record_failure("1.2.3.4", "u")
        first = wol_host_service.auth_check_allowed("1.2.3.4", "u")[1]
        wol_host_service.auth_record_failure("1.2.3.4", "u")
        second = wol_host_service.auth_check_allowed("1.2.3.4", "u")[1]
        assert first <= base + 1
        assert second > first  # strictly longer after another failure


class TestHandlerAudit:
    """_CommandHandler emits AUTH audit lines and enforces the lockout."""

    class _Sock:
        def __init__(self, request: bytes):
            self._request = request
            self.sent = b""

        def recv(self, _size):
            data, self._request = self._request, b""
            return data

        def sendall(self, data):
            self.sent += data

    def _handle(self, request: bytes, audit, *, seed=None, **patches):
        import contextlib
        import json

        handler = wol_host_service._CommandHandler.__new__(
            wol_host_service._CommandHandler)
        handler.request = self._Sock(request)
        handler.client_address = ("10.0.0.9", 40000)
        wol_host_service.auth_reset_state()
        # *seed* runs after the reset so a test can pre-load throttle state.
        if seed is not None:
            seed()
        patches.setdefault("_auth_audit", audit)
        ctx = (mock.patch.multiple(wol_host_service, **patches)
               if patches else contextlib.nullcontext())
        with ctx:
            handler.handle()
        return json.loads(handler.request.sent.decode("utf-8").strip())

    def test_auth_failure_is_audited(self):
        lines = []
        resp = self._handle(
            b'{"command":"shutdown","username":"u","password":"x"}\n',
            lines.append,
            validate_credentials=lambda u, p: False,
        )
        assert resp["status"] == "error"
        assert any("FAILED" in ln and "shutdown" in ln for ln in lines)

    def test_privileged_command_is_audited(self):
        lines = []
        self._handle(
            b'{"command":"reboot","username":"admin","password":"p"}\n',
            lines.append,
            validate_credentials=lambda u, p: True,
            # Never let the real shutdown/reboot run in tests.
            subprocess=mock.MagicMock(),
        )
        assert any("REBOOT" in ln and "admin" in ln for ln in lines)

    def test_status_never_audited_or_throttled(self):
        lines = []
        resp = self._handle(b'{"command":"status"}\n', lines.append)
        assert resp["status"] == "ok"
        assert lines == []

    def test_locked_out_pair_rejected_before_auth(self):
        lines = []
        n = wol_host_service.auth_max_attempts()

        def _seed_lockout():
            # Seed the lockout after the reset, then confirm auth is never
            # consulted for a throttled (ip, user) pair.
            for _ in range(n):
                wol_host_service.auth_record_failure("10.0.0.9", "u")

        called = {"v": False}

        def _vc(u, p):
            called["v"] = True
            return True

        resp = self._handle(
            b'{"command":"shutdown","username":"u","password":"p"}\n',
            lines.append,
            seed=_seed_lockout,
            validate_credentials=_vc,
        )
        assert resp["status"] == "error"
        assert "retry_after" in resp
        assert called["v"] is False  # throttled before touching OS auth
        assert any("LOCKED" in ln for ln in lines)


class TestReplayProtection:
    """replay_check(): timestamp skew + nonce reuse for privileged commands."""

    def setup_method(self):
        wol_host_service.replay_reset_state()

    def _fresh(self, command="shutdown", skew=0.0):
        import secrets
        import time
        return {
            "command": command,
            "ts": time.time() + skew,
            "nonce": secrets.token_hex(16),
        }

    def test_unprotected_command_never_checked(self):
        # metrics/status carry no replay fields and must pass untouched.
        assert wol_host_service.replay_check({"command": "metrics"}, "metrics") is None

    def test_legacy_request_allowed_when_not_required(self, monkeypatch):
        monkeypatch.setattr(wol_host_service, "require_replay", lambda: False)
        assert wol_host_service.replay_check(
            {"command": "shutdown"}, "shutdown") is None

    def test_missing_fields_rejected_when_required(self, monkeypatch):
        monkeypatch.setattr(wol_host_service, "require_replay", lambda: True)
        err = wol_host_service.replay_check({"command": "shutdown"}, "shutdown")
        assert err and "Missing replay protection" in err

    def test_timestamp_only_rejected(self):
        import time
        err = wol_host_service.replay_check(
            {"command": "shutdown", "ts": time.time()}, "shutdown")
        assert err and "nonce" in err

    def test_nonce_only_rejected(self):
        err = wol_host_service.replay_check(
            {"command": "shutdown", "nonce": "abc"}, "shutdown")
        assert err and "timestamp" in err

    def test_stale_timestamp_rejected(self):
        req = self._fresh(skew=-(wol_host_service.REPLAY_MAX_SKEW_SECONDS + 10))
        err = wol_host_service.replay_check(req, "shutdown")
        assert err and "timestamp out of range" in err

    def test_future_timestamp_rejected(self):
        req = self._fresh(skew=wol_host_service.REPLAY_MAX_SKEW_SECONDS + 10)
        err = wol_host_service.replay_check(req, "shutdown")
        assert err and "timestamp out of range" in err

    def test_overlong_nonce_rejected(self):
        import time
        err = wol_host_service.replay_check(
            {"command": "shutdown", "ts": time.time(), "nonce": "x" * 65},
            "shutdown")
        assert err and "nonce" in err

    def test_bool_timestamp_rejected(self):
        # ts must be a real number, not a JSON true/false.
        err = wol_host_service.replay_check(
            {"command": "shutdown", "ts": True, "nonce": "abc"}, "shutdown")
        assert err and "timestamp" in err

    def test_valid_request_passes(self):
        assert wol_host_service.replay_check(self._fresh(), "shutdown") is None

    def test_nonce_reuse_detected(self):
        req = self._fresh()
        assert wol_host_service.replay_check(dict(req), "shutdown") is None
        err = wol_host_service.replay_check(dict(req), "shutdown")
        assert err and "Replay detected" in err

    def test_nonce_scoped_per_request_not_command(self):
        # A fresh nonce for run_batch is accepted even after shutdown used one.
        assert wol_host_service.replay_check(
            self._fresh("run_batch"), "run_batch") is None

    def test_set_devices_is_replay_protected(self, monkeypatch):
        # v13: the write command gets the same replay hardening as the
        # power commands — both services list it, fresh ts+nonce pass.
        assert "set_devices" in wol_host_service.REPLAY_PROTECTED_COMMANDS
        monkeypatch.setattr(wol_host_service, "require_replay", lambda: True)
        err = wol_host_service.replay_check({"command": "set_devices"},
                                            "set_devices")
        assert err and "Missing replay protection" in err
        assert wol_host_service.replay_check(
            self._fresh("set_devices"), "set_devices") is None


class TestHandlerReplay:
    """The handler enforces replay_check before authentication."""

    class _Sock:
        def __init__(self, request: bytes):
            self._request = request
            self.sent = b""

        def recv(self, _size):
            data, self._request = self._request, b""
            return data

        def sendall(self, data):
            self.sent += data

    def _handle(self, request: bytes, *, seed=None, **patches):
        import contextlib
        import json

        handler = wol_host_service._CommandHandler.__new__(
            wol_host_service._CommandHandler)
        handler.request = self._Sock(request)
        handler.client_address = ("10.0.0.9", 40000)
        wol_host_service.auth_reset_state()
        if seed is not None:
            seed()
        ctx = (mock.patch.multiple(wol_host_service, **patches)
               if patches else contextlib.nullcontext())
        with ctx:
            handler.handle()
        return json.loads(handler.request.sent.decode("utf-8").strip())

    def test_replayed_request_rejected_before_auth(self):
        import secrets
        import time

        called = {"v": False}

        def _vc(u, p):
            called["v"] = True
            return True

        # Fresh nonce + valid ts; the nonce is registered in seed() so it
        # survives the auth_reset_state() that _handle runs first (which also
        # clears the replay cache).
        nonce = secrets.token_hex(16)
        request = (
            '{"command":"shutdown","username":"u","password":"p",'
            f'"nonce":"{nonce}","ts":{time.time()}}}\n'
        ).encode("utf-8")

        resp = self._handle(
            request,
            seed=lambda: wol_host_service._nonce_known(nonce),
            validate_credentials=_vc,
            require_replay=lambda: True,
        )
        assert resp["status"] == "error"
        assert "Replay detected" in resp["message"]
        assert called["v"] is False  # replay rejected before OS auth

    def test_missing_replay_rejected_when_required(self):
        resp = self._handle(
            b'{"command":"reboot","username":"u","password":"p"}\n',
            validate_credentials=lambda u, p: True,
            require_replay=lambda: True,
        )
        assert resp["status"] == "error"
        assert "Missing replay protection" in resp["message"]

    def test_valid_replay_reaches_auth(self):
        import secrets
        import time
        nonce = secrets.token_hex(16)
        resp = self._handle(
            ('{"command":"reboot","username":"u","password":"p",'
             f'"nonce":"{nonce}","ts":{time.time()}}}\n').encode("utf-8"),
            validate_credentials=lambda u, p: True,
            require_replay=lambda: True,
            subprocess=mock.MagicMock(),
        )
        assert resp["status"] == "ok"


class TestApiKeyProbing:
    """protocol v10: probes authenticate with ``Authorization: Bearer``.

    A server started with an API key (llama-server ``--api-key``, Strata
    ``API_KEY``) answers 401 to every loopback probe, which left the
    dashboard stuck on the amber "activity not measurable" bolt.
    """

    def test_sanitize_normalises_key(self):
        assert wol_host_service._sanitize_api_key("  dummy  ") == "dummy"
        ok = "k" * wol_host_service.WATCH_API_KEY_MAX_CHARS
        assert wol_host_service._sanitize_api_key(ok) == ok

    def test_sanitize_drops_unsafe_values(self):
        bad = ["", "   ",
               "k" * (wol_host_service.WATCH_API_KEY_MAX_CHARS + 1),
               "a\r\nX-Injected: 1", "a\nb", "a\tb", "schl\xfcssel",
               None, 42, ["x"], {"k": 1}]
        for value in bad:
            assert wol_host_service._sanitize_api_key(value) == "", repr(value)

    def _fake_conn(self, monkeypatch, status=200, body=b"{}"):
        conn = mock.MagicMock()
        conn.getresponse.return_value.status = status
        conn.getresponse.return_value.read.return_value = body
        monkeypatch.setattr(wol_host_service.http.client, "HTTPConnection",
                            lambda *a, **k: conn)
        return conn

    def test_bearer_header_sent_when_key_given(self, monkeypatch):
        conn = self._fake_conn(monkeypatch)
        assert wol_host_service._http_get_loopback(
            8080, "/metrics", "text/plain", api_key="dummy") == (200, "{}")
        headers = conn.request.call_args.kwargs["headers"]
        assert headers["Authorization"] == "Bearer dummy"

    def test_no_authorization_header_without_key(self, monkeypatch):
        conn = self._fake_conn(monkeypatch)
        wol_host_service._http_get_loopback(8080, "/health",
                                            "application/json")
        headers = conn.request.call_args.kwargs["headers"]
        assert "Authorization" not in headers

    def test_watch_probes_receive_the_key(self, monkeypatch):
        proc = mock.MagicMock()
        proc.info = {"pid": 4711, "name": "llama-server.exe"}
        proc.cpu_percent.return_value = 0.0
        proc.memory_info.return_value = mock.MagicMock(rss=1)
        proc.create_time.return_value = 0
        proc.cmdline.return_value = ["llama-server.exe"]
        fake_psutil = mock.MagicMock()
        fake_psutil.process_iter.return_value = [proc]
        monkeypatch.setitem(sys.modules, "psutil", fake_psutil)

        seen: dict = {}

        def fake_models(port, api_key=""):
            seen["models"] = api_key
            return (["strata-m"], {}, True)

        def fake_activity(port, api_key=""):
            seen["activity"] = api_key
            return 3

        def fake_identity(port, api_up=False, api_key=""):
            seen["identity"] = api_key
            return {"api_kind": "openai"}

        monkeypatch.setattr(wol_host_service, "_check_port_loopback",
                            lambda port: True)
        monkeypatch.setattr(wol_host_service, "_fetch_models_and_up",
                            fake_models)
        monkeypatch.setattr(wol_host_service, "_fetch_api_activity",
                            fake_activity)
        monkeypatch.setattr(wol_host_service, "_probe_api_identity",
                            fake_identity)
        wol_host_service._WATCH_PROCS.clear()
        try:
            result = wol_host_service._watched_processes(
                ["llama-server.exe:8080"], api_key="dummy")
        finally:
            wol_host_service._WATCH_PROCS.clear()
        assert seen == {"models": "dummy", "activity": "dummy",
                        "identity": "dummy"}
        assert result["llama-server.exe:8080"]["requests_active"] == 3

    def test_probe_cache_is_keyed_by_port_and_key(self, monkeypatch):
        """A changed key must not be hidden behind the TTL cache."""
        monkeypatch.setattr(wol_host_service, "_http_get_loopback",
                            lambda *a, **k: (None, ""))
        wol_host_service._API_PROBE_CACHE.clear()
        try:
            wol_host_service._probe_api_identity(8095, api_key="one")
            calls: list = []
            monkeypatch.setattr(
                wol_host_service, "_http_get_loopback",
                lambda port, path, accept, max_bytes=262_144, api_key="",
                timeout=None:
                calls.append(api_key) or (None, ""))
            wol_host_service._probe_api_identity(8095, api_key="one")
            assert calls == []                      # same key -> cached
            wol_host_service._probe_api_identity(8095, api_key="two")
            assert calls and set(calls) == {"two"}  # new key -> re-probe
        finally:
            wol_host_service._API_PROBE_CACHE.clear()
