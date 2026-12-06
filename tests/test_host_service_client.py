"""Tests for wol_app.host_service_client send_host_command."""

import json
import socket
import time
import unittest
from unittest import mock

from wol_app.host_service_client import (
    get_devices,
    get_metrics,
    run_batch,
    send_host_command,
    set_devices,
)


class TestGetDevices(unittest.TestCase):
    """Facade mapping for the v12 get_devices command (no real socket)."""

    def _patch(self, result):
        return mock.patch("wol_app.host_service_client._request",
                          return_value=result)

    def test_ok_passthrough(self):
        resp = {"status": "ok", "protocol": 12, "hostname": "H",
                "os": "windows", "count": 1,
                "devices": [{"name": "A", "mac": "AA:BB:CC:DD:EE:01"}]}
        with self._patch((True, resp)):
            ok, out = get_devices("1.2.3.4", "u", "p")
        self.assertTrue(ok)
        self.assertEqual(out, resp)

    def test_network_untrusted_sentinel(self):
        with self._patch((True, {"status": "error",
                                 "error": "network_untrusted"})):
            ok, out = get_devices("1.2.3.4", "u", "p")
        self.assertFalse(ok)
        self.assertEqual(out, "network_untrusted")

    def test_no_config_sentinel(self):
        with self._patch((True, {"status": "error", "error": "no_config"})):
            ok, out = get_devices("1.2.3.4", "u", "p")
        self.assertFalse(ok)
        self.assertEqual(out, "no_config")

    def test_unknown_command_maps_unsupported(self):
        with self._patch((True, {"status": "error",
                                 "message": "Unknown command: get_devices"})):
            ok, out = get_devices("1.2.3.4", "u", "p")
        self.assertFalse(ok)
        self.assertEqual(out, "unsupported")

    def test_ok_without_devices_list_is_unsupported(self):
        with self._patch((True, {"status": "ok", "message": "no key"})):
            ok, out = get_devices("1.2.3.4", "u", "p")
        self.assertFalse(ok)
        self.assertEqual(out, "unsupported")

    def test_generic_error_message(self):
        with self._patch((True, {"status": "error",
                                 "message": "Authentication failed"})):
            ok, out = get_devices("1.2.3.4", "u", "p")
        self.assertFalse(ok)
        self.assertEqual(out, "Authentication failed")

    def test_transport_error_passthrough(self):
        with self._patch((False, "Connection timed out")):
            ok, out = get_devices("1.2.3.4", "u", "p")
        self.assertFalse(ok)
        self.assertEqual(out, "Connection timed out")


class TestSetDevices(unittest.TestCase):
    """Facade mapping for the v13 set_devices command (no real socket)."""

    DEVS = [{"name": "A", "mac": "AA:BB:CC:DD:EE:01"}]

    def _patch(self, result):
        return mock.patch("wol_app.host_service_client._request",
                          return_value=result)

    def test_ok_passthrough_with_counts(self):
        resp = {"status": "ok", "message": "set_devices accepted",
                "protocol": 13, "hostname": "H", "os": "windows",
                "new": 1, "updated": 2, "unchanged": 3, "invalid": 0}
        with self._patch((True, resp)):
            ok, out = set_devices("1.2.3.4", "u", "p", self.DEVS)
        self.assertTrue(ok)
        self.assertEqual(out["new"], 1)
        self.assertEqual(out["updated"], 2)

    def test_payload_carries_devices_options_and_replay_fields(self):
        with mock.patch("wol_app.host_service_client._request",
                        return_value=(True, {"status": "ok"})) as req:
            ok, _ = set_devices("1.2.3.4", "u", "p", self.DEVS,
                                include_batches=True,
                                include_platform_watch=False)
        self.assertTrue(ok)
        payload = req.call_args[0][1]
        self.assertEqual(payload["command"], "set_devices")
        self.assertEqual(payload["devices"], self.DEVS)
        self.assertEqual(payload["options"], {"include_batches": True,
                                              "include_platform_watch": False})
        self.assertIn("ts", payload)
        self.assertIn("nonce", payload)

    def test_error_sentinels(self):
        for sentinel in ("network_untrusted", "no_config",
                         "config_unreadable", "config_unwritable",
                         "no_devices", "too_many"):
            with self._patch((True, {"status": "error",
                                     "error": sentinel})):
                ok, out = set_devices("1.2.3.4", "u", "p", self.DEVS)
            self.assertFalse(ok)
            self.assertEqual(out, sentinel)

    def test_unknown_command_maps_unsupported(self):
        with self._patch((True, {"status": "error",
                                 "message": "Unknown command: set_devices"})):
            ok, out = set_devices("1.2.3.4", "u", "p", self.DEVS)
        self.assertFalse(ok)
        self.assertEqual(out, "unsupported")

    def test_generic_error_message(self):
        with self._patch((True, {"status": "error",
                                 "message": "Authentication failed"})):
            ok, out = set_devices("1.2.3.4", "u", "p", self.DEVS)
        self.assertFalse(ok)
        self.assertEqual(out, "Authentication failed")

    def test_transport_error_passthrough(self):
        with self._patch((False, "Connection timed out")):
            ok, out = set_devices("1.2.3.4", "u", "p", self.DEVS)
        self.assertFalse(ok)
        self.assertEqual(out, "Connection timed out")


def _fake_socket_responding(response_payload: dict):
    """Return a context-manager socket that answers with a JSON line."""
    class _FakeSock:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def settimeout(self, timeout):
            pass

        def sendall(self, data):
            pass

        def recv(self, size):
            line = json.dumps(response_payload).encode("utf-8") + b"\n"
            return line[:size]

    return _FakeSock()


class TestSendHostCommand(unittest.TestCase):
    def test_invalid_command(self):
        ok, msg = send_host_command("1.2.3.4", "nuke", "u", "p")
        self.assertFalse(ok)
        self.assertIn("Unknown command", msg)

    def test_success(self):
        with mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            return_value=_fake_socket_responding({"status": "ok", "message": "shutdown accepted"}),
        ):
            ok, msg = send_host_command("1.2.3.4", "shutdown", "u", "p")
        self.assertTrue(ok)
        self.assertEqual(msg, "shutdown accepted")

    def test_auth_failure(self):
        with mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            return_value=_fake_socket_responding({"status": "error", "message": "Authentication failed"}),
        ):
            ok, msg = send_host_command("1.2.3.4", "shutdown", "u", "p")
        self.assertFalse(ok)
        self.assertEqual(msg, "Authentication failed")

    def test_timeout(self):
        with mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            side_effect=socket.timeout,
        ):
            ok, msg = send_host_command("1.2.3.4", "shutdown", "u", "p")
        self.assertFalse(ok)
        self.assertIn("timed out", msg)

    def test_connection_refused(self):
        with mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            side_effect=ConnectionRefusedError("refused"),
        ):
            ok, msg = send_host_command("1.2.3.4", "shutdown", "u", "p")
        self.assertFalse(ok)
        self.assertIn("Could not connect", msg)

    def test_invalid_response_json(self):
        class _FakeSock:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def sendall(self, data):
                pass

            def recv(self, size):
                return b"not json\n"

            def settimeout(self, timeout):
                pass

        with mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            return_value=_FakeSock(),
        ):
            ok, msg = send_host_command("1.2.3.4", "shutdown", "u", "p")
        self.assertFalse(ok)
        self.assertIn("Invalid response", msg)

    def test_no_response(self):
        class _FakeSock:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def sendall(self, data):
                pass

            def recv(self, size):
                return b""

            def settimeout(self, timeout):
                pass

        with mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            return_value=_FakeSock(),
        ):
            ok, msg = send_host_command("1.2.3.4", "shutdown", "u", "p")
        self.assertFalse(ok)
        self.assertIn("No response", msg)


class TestGetMetrics(unittest.TestCase):
    def test_success(self):
        payload = {
            "status": "ok", "protocol": 2, "hostname": "PC-01",
            "cpu": 42.0, "cpu_count": 8, "ram_used": 8, "ram_total": 16,
            "gpu": 30.0, "vram_used": 1, "vram_total": 12,
            "gpu_name": "RTX", "uptime": 100,
        }
        with mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            return_value=_fake_socket_responding(payload),
        ):
            ok, result = get_metrics("1.2.3.4", "u", "p")
        self.assertTrue(ok)
        self.assertEqual(result["cpu"], 42.0)
        self.assertEqual(result["hostname"], "PC-01")

    def test_auth_failure(self):
        with mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            return_value=_fake_socket_responding(
                {"status": "error", "message": "Authentication failed"}),
        ):
            ok, msg = get_metrics("1.2.3.4", "u", "p")
        self.assertFalse(ok)
        self.assertEqual(msg, "Authentication failed")

    def test_old_protocol_rejected(self):
        with mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            return_value=_fake_socket_responding({"status": "ok", "protocol": 1}),
        ):
            ok, msg = get_metrics("1.2.3.4", "u", "p")
        self.assertFalse(ok)
        self.assertIn("too old", msg)

    def test_timeout(self):
        with mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            side_effect=socket.timeout,
        ):
            ok, msg = get_metrics("1.2.3.4", "u", "p")
        self.assertFalse(ok)
        self.assertIn("timed out", msg)


class TestGetMetricsApiKey(unittest.TestCase):
    """protocol v10: the dashboard API key rides along in the metrics request."""

    def _sent_payload(self, **kwargs):
        sent: dict = {}

        class _FakeSock:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def settimeout(self, timeout):
                pass

            def sendall(self, data):
                sent.update(json.loads(data.decode("utf-8")))

            def recv(self, size):
                line = json.dumps({"status": "ok", "protocol": 2,
                                   "cpu": 1.0}).encode("utf-8") + b"\n"
                return line[:size]

        with mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            return_value=_FakeSock(),
        ):
            ok, result = get_metrics("1.2.3.4", "u", "p", **kwargs)
        self.assertTrue(ok, result)
        return sent

    def test_api_key_included_when_set(self):
        sent = self._sent_payload(watch=["strata:8080"], api_key="dummy")
        self.assertEqual(sent["api_key"], "dummy")
        self.assertEqual(sent["watch"], ["strata:8080"])

    def test_api_key_omitted_when_empty(self):
        sent = self._sent_payload(watch=["strata:8080"])
        self.assertNotIn("api_key", sent)

    def test_api_key_truncated_to_schema_limit(self):
        sent = self._sent_payload(api_key="x" * 300)
        self.assertEqual(len(sent["api_key"]), 128)


class TestRunBatch(unittest.TestCase):
    def test_success(self):
        payload = {
            "status": "ok", "exit_code": 0, "stdout": "hi\n",
            "stderr": "", "duration_ms": 12, "truncated": False,
        }
        with mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            return_value=_fake_socket_responding(payload),
        ):
            ok, result = run_batch("1.2.3.4", "echo hi", "u", "p")
        self.assertTrue(ok)
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["stdout"], "hi\n")

    def test_batch_disabled_on_host(self):
        with mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            return_value=_fake_socket_responding(
                {"status": "error", "message": "Batch execution disabled on host"}),
        ):
            ok, msg = run_batch("1.2.3.4", "echo hi", "u", "p")
        self.assertFalse(ok)
        self.assertIn("disabled", msg)


def _addr_infos(*addrs: str) -> list:
    """Minimal getaddrinfo() results — only the sockaddr string matters."""
    return [
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", (addr, 0, 0, 0))
        for addr in addrs
    ]


class TestConnectDeadline(unittest.TestCase):
    """The whole connect phase shares ONE deadline (dual-stack hosts).

    A sleeping Fritz!Box-registered host resolves to several IPv6 addresses;
    ``socket.create_connection`` gives each of them the full timeout, so a
    single request took ~24 s and dragged the inference badge behind.
    """

    def test_attempts_share_the_timeout(self):
        infos = _addr_infos(*["fd00::%d" % i for i in range(6)])
        calls: list = []

        def _slow_timeout(address, timeout=None):
            calls.append((address, timeout))
            time.sleep(0.2)
            raise socket.timeout

        with mock.patch(
            "wol_app.host_service_client.socket.getaddrinfo", return_value=infos,
        ), mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            side_effect=_slow_timeout,
        ):
            started = time.monotonic()
            ok, msg = send_host_command(
                "asleep.fritz.box", "status", "u", "p", timeout=0.5)
            elapsed = time.monotonic() - started

        self.assertFalse(ok)
        self.assertIn("timed out", msg)
        self.assertLess(elapsed, 1.0, "six full timeouts instead of one shared")
        self.assertLessEqual(len(calls), 4)
        self.assertTrue(all(t <= 0.5 for _, t in calls))

    def test_falls_through_to_the_next_address(self):
        with mock.patch(
            "wol_app.host_service_client.socket.getaddrinfo",
            return_value=_addr_infos("fd00::1", "192.0.2.5"),
        ), mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            side_effect=lambda address, timeout=None: (
                (_ for _ in ()).throw(socket.timeout)
                if str(address[0]).startswith("fd")
                else _fake_socket_responding({"status": "ok", "message": "ok"})
            ),
        ):
            ok, msg = send_host_command("dual.fritz.box", "status", "u", "p")
        self.assertTrue(ok, msg)

    def test_numeric_host_skips_the_resolver(self):
        with mock.patch(
            "wol_app.host_service_client.socket.getaddrinfo",
            side_effect=AssertionError("no lookup expected"),
        ) as resolver, mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            return_value=_fake_socket_responding({"status": "ok", "message": "ok"}),
        ):
            ok, msg = send_host_command("192.0.2.7", "status", "u", "p")
        self.assertTrue(ok, msg)
        resolver.assert_not_called()

    def test_ipv4_candidates_are_tried_first(self):
        """A Fritz!Box name publishes AAAA records a firewall never answers.

        The host service listens on 0.0.0.0 (IPv4) only, so an unordered
        sweep burned the whole connect budget on unreachable IPv6 addresses
        and a running machine showed as offline in the dashboard.
        """
        infos = _addr_infos("2001:db8::1", "fd00::1", "192.0.2.5")
        seen: list = []

        def _probe(address, timeout=None):
            addr = str(address[0])
            seen.append(addr)
            if ":" in addr:
                raise socket.timeout
            return _fake_socket_responding({"status": "ok", "message": "ok"})

        with mock.patch(
            "wol_app.host_service_client.socket.getaddrinfo", return_value=infos,
        ), mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            side_effect=_probe,
        ):
            ok, msg = send_host_command("x15.fritz.box", "status", "u", "p",
                                        timeout=8.0)
        self.assertTrue(ok, msg)
        self.assertEqual(seen, ["192.0.2.5"], "IPv6 in front starves the live IPv4")

    def test_ipv6_only_host_is_still_probed(self):
        """No A record at all: the IPv6 candidates keep their chance."""
        infos = _addr_infos("2001:db8::1")
        seen: list = []

        def _probe(address, timeout=None):
            seen.append(str(address[0]))
            return _fake_socket_responding({"status": "ok", "message": "ok"})

        with mock.patch(
            "wol_app.host_service_client.socket.getaddrinfo", return_value=infos,
        ), mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            side_effect=_probe,
        ):
            ok, msg = send_host_command("v6only.host", "status", "u", "p")
        self.assertTrue(ok, msg)
        self.assertEqual(seen, ["2001:db8::1"])

    def test_stale_candidate_gets_only_a_share_of_the_budget(self):
        """A black-holed stale lease must not consume the whole deadline.

        Fritz!Box often lists an old DHCP lease next to the current address;
        connecting to it hangs until the timeout, so each candidate needs its
        own slice for the live one behind it to be reached at all.
        """
        infos = _addr_infos("192.0.2.9", "192.0.2.5")
        calls: list = []

        def _probe(address, timeout=None):
            addr = str(address[0])
            calls.append((addr, timeout))
            if addr.endswith(".9"):
                time.sleep(timeout or 0)  # black-holed: burns its whole slice
                raise socket.timeout
            return _fake_socket_responding({"status": "ok", "message": "ok"})

        with mock.patch(
            "wol_app.host_service_client.socket.getaddrinfo", return_value=infos,
        ), mock.patch(
            "wol_app.host_service_client.socket.create_connection",
            side_effect=_probe,
        ):
            ok, msg = send_host_command("blade-18.fritz.box", "status", "u", "p",
                                        timeout=3.0)
        self.assertTrue(ok, msg)
        self.assertEqual([addr for addr, _ in calls], ["192.0.2.9", "192.0.2.5"])
        self.assertLess(calls[0][1], 3.0, "first attempt ate the whole budget")
        self.assertGreaterEqual(calls[0][1], 1.0)


if __name__ == "__main__":
    unittest.main()
