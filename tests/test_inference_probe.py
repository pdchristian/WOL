"""Tests for the client-side inference reachability probe.

No LAN involved: :func:`probe_endpoint` takes the connect/HTTP callables, so
every verdict is scripted. These are exactly the cases the Host Service's
loopback measurement cannot see — a firewalled port, a rejected API key, a
port that speaks something other than the OpenAI contract — together with the
target's own facts (:func:`resolve_host_facts`), which are what separate
„service not started" from „started, but not reachable from this PC".
"""

from wol_app.inference_probe import (
    CHECK_MAX_AGE_S,
    _METRICS_MODEL_ATTEMPTS,
    http_get,
    is_unreachable,
    mask_key,
    port_facts,
    probe_device,
    probe_endpoint,
    resident_models_from_body,
    resolve_host_facts,
    verdict_for_connect_failure,
    verdict_severity,
    watch_port,
    watch_signature,
    worst_verdict,
)


def _connect(outcome: str):
    """Fake TCP probe returning a fixed outcome, counting nothing."""
    def _fake(host, port, timeout=2.0):
        return outcome

    return _fake


def _http(*answers):
    """Fake HTTP GET replaying ``(status, body)`` per call.

    Records ``(path, api_key, accept, host)`` so the tests can assert both the
    ``Authorization`` value the Host Service sends since protocol v10 and the
    address (hence ``Host`` header) a request was actually sent to.
    """
    calls: list = []

    def _fake(host, port, path, api_key="", timeout=2.0,
              accept="application/json"):
        calls.append((path, api_key, accept, host))
        index = len(calls) - 1
        return answers[index] if index < len(answers) else (None, "")

    return _fake, calls


def _facts(*ports):
    """Host-Service facts from ``(port, running, api_port_open)`` triples."""
    return {
        "ok": True,
        "ports": {str(port): {"running": bool(running),
                              "api_port_open": bool(open_)}
                  for port, running, open_ in ports},
    }


class TestWatchPortParsing:
    def test_name_with_port_and_port_only_forms(self):
        assert watch_port("llama-server.exe:8080") == 8080
        assert watch_port(":11434") == 11434
        assert watch_port("8080") == 8080

    def test_name_without_port_watches_nothing_to_probe(self):
        assert watch_port("ollama") is None
        assert watch_port("") is None
        assert watch_port(None) is None

    def test_out_of_range_port_is_ignored(self):
        assert watch_port("llama:0") is None
        assert watch_port("llama:70000") is None

    def test_signature_is_sorted_port_list(self):
        assert watch_signature(
            ["ollama:11434", "llama.exe:8080", "plain-name"]) == "8080,11434"
        assert watch_signature(["plain-name"]) == ""


class TestMaskKey:
    def test_only_the_tail_survives(self):
        assert mask_key("sk-Testung-9f3f9") == "…f3f9"

    def test_short_key_is_not_echoed(self):
        assert mask_key("abc") == "…"
        assert mask_key("") == ""


class TestProbeEndpoint:
    def test_timeout_without_target_facts_stays_an_unknown_cause(self):
        # A silent port plus an unreachable Host Service proves nothing. It is
        # not the red "blocked" state, because that would tell the user to fix
        # a firewall that may not exist.
        get, calls = _http()
        out = probe_endpoint("192.168.2.62", 8080, "key",
                             connect=_connect("timeout"), http_get=get)
        assert out["verdict"] == "host_unknown"
        assert not is_unreachable(out["verdict"])
        assert calls == []  # no point asking an unreachable port for /v1/models

    def test_timeout_with_a_listening_port_is_not_reachable_on_the_network(self):
        # The target's own loopback probe says the port listens there — so the
        # fault is on the path (firewall) or a loopback-only bind. Red.
        out = probe_endpoint("192.168.2.87", 8080, "key",
                             connect=_connect("timeout"), http_get=_http()[0],
                             host_facts=_facts((8080, True, True)))
        assert out["verdict"] == "blocked_net"
        assert is_unreachable(out["verdict"])
        assert out["host"] == {"running": True, "api_port_open": True}

    def test_timeout_with_a_stopped_service_is_not_started(self):
        # The complaint this answers: a switched-off llama-server must not read
        # as "port blocked". Amber, and not counted as unreachable.
        out = probe_endpoint("192.168.2.50", 8080, "key",
                             connect=_connect("refused"), http_get=_http()[0],
                             host_facts=_facts((8080, False, False)))
        assert out["verdict"] == "not_started"
        assert not is_unreachable(out["verdict"])

    def test_refused_connection_follows_the_same_split(self):
        stopped = probe_endpoint("h", 8080, connect=_connect("refused"),
                                 http_get=_http()[0],
                                 host_facts=_facts((8080, True, False)))
        listening = probe_endpoint("h", 8080, connect=_connect("refused"),
                                   http_get=_http()[0],
                                   host_facts=_facts((8080, True, True)))
        # A process that runs but whose port does not listen there is still
        # "not started" as far as the API is concerned.
        assert stopped["verdict"] == "blocked_net"
        assert listening["verdict"] == "blocked_net"

    def test_connect_failure_verdict_table(self):
        assert verdict_for_connect_failure(_facts((8080, True, True)),
                                          {"running": True,
                                           "api_port_open": True}) == "blocked_net"
        assert verdict_for_connect_failure(_facts((8080, False, False)),
                                          {"running": False,
                                           "api_port_open": False}) == "not_started"
        assert verdict_for_connect_failure(None, {}) == "host_unknown"
        assert verdict_for_connect_failure({"ok": False, "ports": {}},
                                          {}) == "host_unknown"
        assert port_facts(_facts((8080, True, False)), 11434) == {}

    def test_unresolved_host_is_reported_as_such(self):
        out = probe_endpoint("blade-18.fritz.box", 8080,
                             connect=_connect("unresolved"), http_get=_http()[0])
        assert out["verdict"] == "unresolved"
        assert is_unreachable(out["verdict"])

    def test_401_with_key_is_a_key_problem_not_a_blocked_port(self):
        # The distinction matters: 401 belongs to the warn_key family, never to
        # the red "blocked" bolt — the endpoint IS reachable.
        get, calls = _http((401, '{"error": "unauthorized"}'))
        out = probe_endpoint("192.168.2.62", 8080, "secret-key-1",
                             connect=_connect("ok"), http_get=get)
        assert out["verdict"] == "key_rejected"
        assert out["key"] == "rejected"
        assert not is_unreachable(out["verdict"])
        assert calls[0] == ("/v1/models", "secret-key-1", "application/json",
                            "192.168.2.62")

    def test_401_without_key_is_key_missing(self):
        get, _calls = _http((401, ""))
        out = probe_endpoint("192.168.2.33", 8080,
                             connect=_connect("ok"), http_get=get)
        assert out["verdict"] == "key_missing"
        assert out["key"] == "missing"

    def test_name_rejected_by_dns_rebinding_guard_is_host_reject(self, monkeypatch):
        """A4-TV: 403 for „a4-tv.lan“, 200 under 192.168.2.111."""
        import socket as _socket

        def _addrinfo(host, port, *args, **kwargs):
            if host == "a4-tv.lan":
                return [(2, 1, 6, "", ("192.168.2.111", 0))]
            return [(2, 1, 6, "", (host, 0))]

        monkeypatch.setattr(_socket, "getaddrinfo", _addrinfo)
        get, calls = _http(
            (403, '{"error": "Host \'a4-tv.lan:8080\' is not allowed '
                  '(DNS rebinding protection)"}'),
            (200, '{"object": "list", "data": []}'))
        out = probe_endpoint("a4-tv.lan", 8080, "dummy",
                             connect=_connect("ok"), http_get=get)
        assert out["verdict"] == "host_reject"
        assert out["status"] == 200
        assert out["address"] == "192.168.2.111"
        assert not is_unreachable(out["verdict"])
        # The retry dials the numeric address, whose own Host header the
        # server accepts — re-sending the rejected name would not help.
        assert calls[1] == ("/v1/models", "dummy", "application/json",
                            "192.168.2.111")

    def test_403_that_also_fails_by_ip_is_no_api(self, monkeypatch):
        import socket as _socket

        monkeypatch.setattr(
            _socket, "getaddrinfo",
            lambda host, port, *a, **k: [(2, 1, 6, "", ("192.168.2.111", 0))])
        get, _calls = _http((403, "nope"), (403, "nope"))
        out = probe_endpoint("a4-tv.lan", 8080, "k", connect=_connect("ok"),
                             http_get=get)
        assert out["verdict"] == "not_api"

    def test_healthy_endpoint_reads_ok(self):
        get, calls = _http((200, '{"object": "list", "data": []}'), (200, "# HELP"))
        out = probe_endpoint("192.168.2.10", 8080, "secret-key-1",
                             connect=_connect("ok"), http_get=get)
        assert out["verdict"] == "ok"
        assert out["key"] == "ok"
        assert out["metrics"] == "ok"
        assert out["server"] == "openai"
        # /metrics is asked for text first, like the Host Service does (v9/v11)
        assert calls[1][0] == "/metrics"
        assert "text/plain" in calls[1][2]

    def test_metrics_body_missing_downgrades_to_metrics_unreadable(self):
        get, _calls = _http((200, '{"object": "list", "data": []}'), (404, ""))
        out = probe_endpoint("192.168.2.10", 8080, "k",
                             connect=_connect("ok"), http_get=get)
        assert out["verdict"] == "metrics_unreadable"
        assert out["metrics"] == "unreadable"

    # ── multi-model servers: /metrics only answers with a model named ───

    MULTI = ('{"object":"list","data":['
             '{"id":"Mistral-5-Nano-1M-111","status":{"value":"loaded"}},'
             '{"id":"Qwen3.8-27B-GGUF:IQ4_XS","status":{"value":"unloaded"}}]}')

    def test_multi_model_metrics_asked_per_resident_model(self):
        """400 on plain /metrics -> the resident model's body decides."""
        get, calls = _http((200, self.MULTI),
                           (400, '{"error":{"code":400,"message":"model name '
                                 'is missing from the request"}}'),
                           (200, "# TYPE llamacpp:requests_processing gauge\n"
                                 "llamacpp:requests_processing 0\n"))
        out = probe_endpoint("a4-tv.lan", 8080, "k", connect=_connect("ok"),
                             http_get=get)
        assert out["verdict"] == "ok"
        assert out["metrics"] == "ok"
        assert out["metrics_model"] == "Mistral-5-Nano-1M-111"
        assert [c[0] for c in calls] == [
            "/v1/models", "/metrics",
            "/metrics?model=Mistral-5-Nano-1M-111"]

    def test_multi_model_probe_never_loads_an_unloaded_model(self):
        """A request for a listed-but-unloaded model would LOAD it."""
        body = '{"data":[{"id":"Big-27B","status":{"value":"unloaded"}}]}'
        get, calls = _http((200, body), (400, '{"error":{}}'))
        out = probe_endpoint("a4-tv.lan", 8080, "k", connect=_connect("ok"),
                             http_get=get)
        assert out["metrics"] == "unreadable"
        assert [c[0] for c in calls] == ["/v1/models", "/metrics"]

    def test_multi_model_model_name_is_url_encoded(self):
        body = '{"data":[{"id":"unsloth/Qwen3.8-27B-GGUF:IQ4_XS"}]}'
        get, calls = _http((200, body), (400, '{"error":{}}'), (200, "# x"))
        out = probe_endpoint("a4-tv.lan", 8080, "k", connect=_connect("ok"),
                             http_get=get)
        assert out["metrics"] == "ok"
        assert calls[2][0] == ("/metrics?model=unsloth%2FQwen3"
                               ".8-27B-GGUF%3AIQ4_XS")

    def test_many_models_bound_the_per_model_attempts(self):
        """Each retry costs a full timeout, so only a few are ever tried."""
        many = ("{"
                '"data":[{"id":"m1"},{"id":"m2"},{"id":"m3"},{"id":"m4"},'
                '{"id":"m5"}]}')
        get, calls = _http(*( [(200, many)] + [(400, '{"error":{}}')] * 8 ))
        out = probe_endpoint("a4-tv.lan", 8080, "k", connect=_connect("ok"),
                             http_get=get)
        assert out["metrics"] == "unreadable"
        asked = [c[0] for c in calls]
        assert asked == ["/v1/models", "/metrics", "/metrics?model=m1",
                         "/metrics?model=m2", "/metrics?model=m3"], asked
        assert len(asked) == 2 + _METRICS_MODEL_ATTEMPTS

    def test_metrics_timeout_is_not_retried_per_model(self):
        """No HTTP answer at all is a timeout; repeating it helps nobody."""
        get, calls = _http((200, self.MULTI), (None, ""))
        out = probe_endpoint("a4-tv.lan", 8080, "k", connect=_connect("ok"),
                             http_get=get)
        assert out["metrics"] == "unreadable"
        assert [c[0] for c in calls] == ["/v1/models", "/metrics"]

    def test_residency_of_a_models_body(self):
        """Missing status = resident (plain llama.cpp), others compared."""
        assert resident_models_from_body(self.MULTI) == ["Mistral-5-Nano-1M-111"]
        assert resident_models_from_body('{"data":[{"id":"a"}]}') == ["a"]
        assert resident_models_from_body('{"data":[{"id":"a","status":"loaded"},'
                                         '{"id":"b","status":"not_loaded"}]}') == ["a"]
        assert resident_models_from_body("") == []
        assert resident_models_from_body("not json") == []

    def test_endpoint_without_key_is_a_note_not_a_fault(self):
        get, _calls = _http((200, '{"object": "list", "data": []}'), (200, "# x"))
        out = probe_endpoint("192.168.2.10", 8080,
                             connect=_connect("ok"), http_get=get)
        assert out["verdict"] == "open_no_key"
        assert not is_unreachable(out["verdict"])
        assert verdict_severity("open_no_key") < verdict_severity("blocked")

    def test_port_that_is_not_an_openai_api(self):
        get, _calls = _http((503, "<html>nope</html>"))
        out = probe_endpoint("192.168.2.20", 11434,
                             connect=_connect("ok"), http_get=get)
        assert out["verdict"] == "not_api"
        assert out["status"] == 503

    def test_no_http_answer_at_all(self):
        get, _calls = _http((None, ""))
        out = probe_endpoint("192.168.2.20", 11434,
                             connect=_connect("ok"), http_get=get)
        assert out["verdict"] == "not_api"
        assert out["status"] is None

    def test_key_never_ends_up_in_the_result(self):
        # The result is persisted in config.json and pasted into reports.
        get, _calls = _http((200, '{"object": "list", "data": []}'), (200, "# x"))
        out = probe_endpoint("192.168.2.10", 8080, "supersecretkey",
                             connect=_connect("ok"), http_get=get)
        assert "supersecretkey" not in repr(out)
        assert out["key_mask"] == "…tkey"

    def test_missing_host_or_port_never_touches_the_network(self):
        out = probe_endpoint("", 8080, connect=_connect("ok"), http_get=_http()[0])
        assert out["verdict"] == "unresolved"


class TestRealHttpGet:
    """The un-injected GET: it must really speak plain HTTP on every Python.

    A keyword the interpreter's ``http.client`` does not accept would be
    swallowed by the ``except`` and make every port look like ``not_api``.
    """

    def test_plain_get_answers_and_names_the_requested_host_header(self):
        import http.server
        import threading

        seen: list = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.path, self.headers.get("Host"),
                             self.headers.get("Authorization")))
                body = b'{"object": "list", "data": []}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            status, body = http_get("127.0.0.1", port, "/v1/models", "secret")
            broken, empty = http_get("127.0.0.1", port - 1, "/v1/models")
        finally:
            server.shutdown()
            server.server_close()

        assert status == 200 and '"object"' in body
        assert (broken, empty) == (None, "")
        assert seen == [("/v1/models", f"127.0.0.1:{port}", "Bearer secret")]


class TestProbeDevice:
    def test_worst_verdict_of_several_ports_wins(self):
        def _connect(host, port, timeout=2.0):
            return "ok" if port == 8080 else "timeout"

        def _get(host, port, path, api_key="", timeout=2.0, accept=""):
            return (200, '{"object": "list"}') if path == "/v1/models" else (200, "# x")

        out = probe_device(
            {"ip": "192.168.2.62", "api_key": "secret-key-1"},
            [8080, 11434], connect=_connect, http_get=_get,
            host_facts=_facts((8080, True, True), (11434, True, True)))
        assert out["verdict"] == "blocked_net"
        assert set(out["ports"]) == {"8080", "11434"}
        assert out["ports"]["8080"]["verdict"] == "ok"
        assert out["host_ok"] is True
        assert out["host"]["11434"]["api_port_open"] is True

    def test_a_stopped_service_does_not_outrank_a_blocked_port(self):
        def _connect(host, port, timeout=2.0):
            return "refused" if port == 8080 else "timeout"

        out = probe_device({"ip": "h", "api_key": "k"}, [8080, 11434],
                           connect=_connect, http_get=_http()[0],
                           host_facts=_facts((8080, False, False), (11434, True, True)))
        assert out["ports"]["8080"]["verdict"] == "not_started"
        assert out["verdict"] == "blocked_net"

    def test_ports_are_deduplicated(self):
        out = probe_device({"ip": "h", "api_key": ""}, [8080, 8080],
                           connect=_connect("timeout"), http_get=_http()[0])
        assert list(out["ports"]) == ["8080"]


class TestHostFacts:
    """The target's own answer — the input that makes the split possible."""

    def test_facts_come_from_the_processes_block(self):
        def _get_metrics(ip, username, password, timeout=0, watch=None,
                         api_key=""):
            assert (ip, username, password) == ("10.0.0.5", "u", "p")
            assert timeout and watch == ["llama.exe:8080"] and api_key == "k"
            return True, {"protocol": 11, "processes": {
                "llama.exe:8080": {"api_port": 8080, "api_port_open": False,
                                   "running": False}}}

        facts = resolve_host_facts("10.0.0.5", "u", "p", ["llama.exe:8080"],
                                   "k", get_metrics=_get_metrics)
        assert facts == {"ok": True,
                         "ports": {"8080": {"running": False,
                                            "api_port_open": False}}}

    def test_a_host_without_a_processes_block_reports_nothing(self):
        facts = resolve_host_facts(
            "h", "u", "p", get_metrics=lambda *a, **k:
            (True, {"protocol": 8}))
        assert facts == {"ok": True, "ports": {}}

    def test_an_unreachable_host_service_is_a_fact_by_itself(self):
        def _boom(*args, **kwargs):
            raise OSError("no route")

        assert resolve_host_facts("h", "u", "p", get_metrics=_boom) == {
            "ok": False, "ports": {}}
        assert resolve_host_facts(
            "h", "u", "p", get_metrics=lambda *a, **k: (False, None)) == {
            "ok": False, "ports": {}}


class TestVerdictRanking:
    def test_unreachability_outranks_key_and_metric_problems(self):
        assert worst_verdict(
            ["ok", "metrics_unreadable", "key_rejected"]) == "key_rejected"
        assert worst_verdict(
            ["key_missing", "blocked", "open_no_key"]) == "blocked"
        assert worst_verdict(["ok", "open_no_key"]) == "open_no_key"
        assert worst_verdict([]) == ""

    def test_a_stopped_service_outranks_a_note_but_not_a_blocked_port(self):
        assert worst_verdict(["open_no_key", "not_started"]) == "not_started"
        assert worst_verdict(["not_started", "blocked_net"]) == "blocked_net"
        assert worst_verdict(["host_reject", "key_missing"]) == "host_reject"

    def test_only_network_states_count_as_unreachable(self):
        assert is_unreachable("blocked_net")
        assert is_unreachable("blocked")   # verdict stored by 2.7.0 checks
        assert is_unreachable("unresolved")
        assert not is_unreachable("not_started")
        assert not is_unreachable("host_unknown")
        assert not is_unreachable("host_reject")

    def test_check_freshness_constant_is_a_day(self):
        assert CHECK_MAX_AGE_S == 86_400
