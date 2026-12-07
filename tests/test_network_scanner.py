"""Tests for the network scanner helpers."""

import socket

import pytest

import wol_app.network_scanner as ns
from wol_app.network_scanner import (
    get_subnet_range,
    is_local_address,
    is_real_interface,
    netmask_to_cidr,
    network_address,
    subnet_label,
)


class TestIsRealInterface:
    """Dummy/APIPA ranges must be hidden from the UI interface lists."""

    def test_apipa_range_hidden(self):
        assert is_real_interface("169.254.1.5") is False

    def test_any_169_hidden(self):
        assert is_real_interface("169.1.2.3") is False

    def test_private_172_hidden(self):
        assert is_real_interface("172.16.0.1") is False

    def test_any_172_hidden(self):
        # Per user decision: hide the complete 172.* range (virtual adapters)
        assert is_real_interface("172.67.8.9") is False

    def test_typical_lan_visible(self):
        assert is_real_interface("192.168.1.10") is True

    def test_private_10_visible(self):
        assert is_real_interface("10.0.0.5") is True

    def test_public_ip_visible(self):
        assert is_real_interface("8.8.8.8") is True

    def test_empty_ip_hidden(self):
        assert is_real_interface("") is False


class TestNetworkAddress:
    """The scan is anchored at the subnet address, never at the adapter address."""

    def test_adapter_ip_maps_to_subnet(self):
        assert network_address("192.168.2.130", "255.255.255.0") == "192.168.2.0"

    def test_second_adapter_ip_same_subnet(self):
        assert network_address("192.168.2.74", "255.255.255.0") == "192.168.2.0"

    def test_non_default_mask_respected(self):
        assert network_address("10.20.30.77", "255.255.252.0") == "10.20.28.0"

    def test_invalid_netmask_falls_back_to_24(self):
        # netmask_to_cidr() defaults to /24 for unparsable masks
        assert network_address("192.168.2.130", "invalid") == "192.168.2.0"

    def test_cidr_label(self):
        assert subnet_label("192.168.2.130", "255.255.255.0") == "192.168.2.0/24"
        assert subnet_label("10.0.5.9", "255.255.0.0") == "10.0.0.0/16"
        assert netmask_to_cidr("255.255.255.0") == 24


class TestGetSubnetRange:
    """get_subnet_range() must cover the whole subnet of the adapter."""

    def test_range_starts_at_first_host_of_subnet(self):
        hosts = get_subnet_range("192.168.2.130", "255.255.255.0")
        assert hosts[0] == "192.168.2.1"

    def test_range_covers_last_usable_host(self):
        hosts = get_subnet_range("192.168.2.130", "255.255.255.0")
        assert hosts[-1] == "192.168.2.254"
        assert len(hosts) == 254

    def test_adapter_address_is_inside_range(self):
        hosts = set(get_subnet_range("192.168.2.74", "255.255.255.0"))
        assert "192.168.2.1" in hosts and "192.168.2.74" in hosts and "192.168.2.254" in hosts

    def test_same_subnet_for_different_adapters(self):
        assert (get_subnet_range("192.168.2.130", "255.255.255.0")
                == get_subnet_range("192.168.2.74", "255.255.255.0"))

    def test_small_subnet_excludes_broadcast(self):
        hosts = get_subnet_range("192.168.1.5", "255.255.255.248")
        assert hosts == ["192.168.1.1", "192.168.1.2", "192.168.1.3",
                         "192.168.1.4", "192.168.1.5", "192.168.1.6"]

    def test_large_subnet_is_capped(self):
        # /16 would be 65k hosts — capped to MAX_SUBNET_SIZE, still subnet-anchored
        hosts = get_subnet_range("10.20.30.40", "255.255.0.0")
        assert len(hosts) == 256
        assert hosts[0] == "10.20.0.1"


class TestIsLocalAddress:
    """The "(ich)" check must accept hostnames pointing at this machine."""

    LOCAL_IPS = {"192.168.1.10"}

    @pytest.fixture(autouse=True)
    def _clean_state(self, monkeypatch):
        # Never depend on the test host's real name, and never leak the
        # forward-DNS cache between tests (or into the resolver).
        monkeypatch.setattr(ns.socket, "gethostname", lambda: "test-box")
        monkeypatch.setattr(ns.socket, "getfqdn", lambda: "test-box.lan")
        monkeypatch.setattr(ns, "_LOCAL_HOST_CACHE", {})

    @staticmethod
    def _fake_getaddrinfo(ip):
        def _lookup(host, port, family, type_, *args, **kwargs):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]
        return _lookup

    def test_own_ip_is_local(self):
        assert is_local_address("192.168.1.10", self.LOCAL_IPS) is True

    def test_foreign_ip_is_not_local_without_lookup(self, monkeypatch):
        def _boom(*args, **kwargs):
            raise AssertionError("IPv4 addresses must not hit the resolver")
        monkeypatch.setattr(ns.socket, "getaddrinfo", _boom)
        assert is_local_address("192.168.1.99", self.LOCAL_IPS) is False

    def test_own_hostname_matches_directly(self):
        assert is_local_address("test-box", self.LOCAL_IPS) is True
        assert is_local_address("Test-Box.lan", self.LOCAL_IPS) is True

    def test_hostname_resolving_to_own_ip_is_local(self, monkeypatch):
        monkeypatch.setattr(ns.socket, "getaddrinfo",
                            self._fake_getaddrinfo("192.168.1.10"))
        assert is_local_address("a4-tv.lan", self.LOCAL_IPS) is True

    def test_hostname_resolving_elsewhere_is_not_local(self, monkeypatch):
        monkeypatch.setattr(ns.socket, "getaddrinfo",
                            self._fake_getaddrinfo("10.9.8.7"))
        assert is_local_address("other-pc.lan", self.LOCAL_IPS) is False

    def test_unresolvable_hostname_is_not_local(self, monkeypatch):
        def _fail(*args, **kwargs):
            raise socket.gaierror("no such host")
        monkeypatch.setattr(ns.socket, "getaddrinfo", _fail)
        assert is_local_address("ghost.local", self.LOCAL_IPS) is False

    def test_resolution_is_cached_per_ttl(self, monkeypatch):
        calls = []

        def _counting(host, port, family, type_, *args, **kwargs):
            calls.append(host)
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "",
                     ("192.168.1.10", 0))]
        monkeypatch.setattr(ns.socket, "getaddrinfo", _counting)
        assert is_local_address("a4-tv.lan", self.LOCAL_IPS) is True
        assert is_local_address("A4-TV.lan", self.LOCAL_IPS) is True
        assert calls == ["a4-tv.lan"]  # case-normalised, resolved once

    def test_empty_address_is_not_local(self):
        assert is_local_address("", self.LOCAL_IPS) is False
        assert is_local_address(None, self.LOCAL_IPS) is False
