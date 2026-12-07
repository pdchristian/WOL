"""Network Scanner - Discover active devices on the local subnet."""

import platform
import socket
import struct
import subprocess
import threading
import time

from wol_app.os_detect import fingerprint_host
from wol_app.translations import Translations
from wol_app.utils import (
    build_ping_args,
    normalize_os,
    run_subprocess_safe,
    validate_ip,
    validate_mac,
)

# Safety constants
MAX_CONCURRENT_THREADS = 16
MAX_SCAN_TIMEOUT = 2
MAX_SUBNET_SIZE = 256


def get_local_interfaces() -> list[dict]:
    """Get all local network interfaces with their IPv4 addresses and netmasks.

    Preferred path: psutil (robust, locale-independent). Falls back to parsing
    ``ipconfig`` output when psutil is unavailable.
    """
    # 1) Try psutil first — it is locale-independent and cross-platform
    try:
        import psutil  # type: ignore
        interfaces = []
        for _name, addrs in psutil.net_if_addrs().items():
            netmask = None
            ip = None
            for addr in addrs:
                if addr.family == getattr(__import__("socket"), "AF_INET", None):
                    ip = addr.address
                    netmask = addr.netmask
                    break
            if ip and netmask and not ip.startswith("127."):
                interfaces.append({"ip": ip, "netmask": netmask})
        return interfaces
    except ImportError:
        pass
    except Exception:
        pass

    # 2) Fallback: parse ipconfig output (English/German/French/Spanish labels)
    interfaces = []
    try:
        creation_flags = subprocess.CREATE_NO_WINDOW if platform.system() == "Windows" else 0
        result = run_subprocess_safe(
            ["ipconfig"],
            timeout=10,
            creationflags=creation_flags,
            capture_output=True,
            text=True
        )
        lines = result.stdout.splitlines()
        current_ip = None
        current_mask = None

        for line in lines:
            line_stripped = line.strip()
            lower = line_stripped.lower()
            # IPv4 address labels across languages
            ipv4_keywords = ("ipv4", "adresse ipv4", "dirección ipv4", "adresse ip")
            if any(k in lower for k in ipv4_keywords) and ":" in line_stripped:
                current_ip = line_stripped.split(":")[-1].strip()
            # Subnet mask labels across languages
            mask_keywords = ("subnet mask", "subnetzmaske", "masque de sous-réseau",
                             "máscara de subred", "masque sous-réseau")
            if any(k in lower for k in mask_keywords) and ":" in line_stripped:
                current_mask = line_stripped.split(":")[-1].strip()

            if current_ip and current_mask:
                # Skip loopback
                if not current_ip.startswith("127."):
                    interfaces.append({
                        "ip": current_ip,
                        "netmask": current_mask,
                    })
                current_ip = None
                current_mask = None
    except Exception:
        pass

    return interfaces


def is_real_interface(ip: str) -> bool:
    """Return True for "real" (usable) interface addresses only.

    Hides dummy / auto-assigned ranges from the UI:
    - 169.*   APIPA / link-local (no DHCP lease, e.g. 169.254.x.x)
    - 172.*   virtualization / dummy adapter ranges (VMware, Hyper-V, Docker, VPN)
    """
    if not ip:
        return False
    return not (ip.startswith("169.") or ip.startswith("172."))


def get_local_ips() -> set[str]:
    """Return the set of this machine's local IPv4 addresses (no loopback).

    Reuses :func:`get_local_interfaces` and caches the result, because
    enumerating network interfaces is comparatively expensive and rarely
    changes while the app is running. Returns an empty set on any error.
    """
    global _LOCAL_IPS_CACHE
    if _LOCAL_IPS_CACHE is not None:
        return _LOCAL_IPS_CACHE
    ips: set[str] = set()
    try:
        for iface in get_local_interfaces():
            ip = iface.get("ip", "")
            if validate_ip(ip):
                ips.add(ip)
    except Exception:
        pass
    _LOCAL_IPS_CACHE = ips
    return ips


_LOCAL_IPS_CACHE: set[str] | None = None

# Forward-DNS cache for device addresses entered as hostnames (the device
# dialog accepts "a4-tv.lan" next to a plain IPv4): host -> (monotonic, ips).
_LOCAL_HOST_CACHE: dict[str, tuple[float, set[str]]] = {}
_LOCAL_HOST_TTL_SECONDS = 300.0


def resolve_host_ipv4(host: str) -> set[str]:
    """Forward-resolve *host* to its IPv4 addresses (cached, TTL-refreshed).

    Failures are cached as an empty set so a rebuild storm of device cards
    does not re-enter the system resolver for the same unknown name. The
    call itself blocks for as long as the OS resolver needs — UI code should
    prefer :func:`is_local_address`, which only resolves when the cheap
    checks did not already decide.
    """
    key = (host or "").strip().lower().rstrip(".")
    if not key:
        return set()
    now = time.monotonic()
    cached = _LOCAL_HOST_CACHE.get(key)
    if cached is not None and now - cached[0] < _LOCAL_HOST_TTL_SECONDS:
        return cached[1]
    ips: set[str] = set()
    try:
        for info in socket.getaddrinfo(key, None, socket.AF_INET,
                                       socket.SOCK_STREAM):
            addr = info[4][0] if len(info) > 4 and info[4] else ""
            if addr:
                ips.add(addr)
    except (socket.gaierror, OSError, UnicodeError):
        pass
    _LOCAL_HOST_CACHE[key] = (now, ips)
    return ips


def is_local_address(address: str,
                     local_ips: set[str] | None = None) -> bool:
    """True when *address* (IPv4 or hostname) points at THIS machine.

    Plain IPv4 addresses are matched directly against :func:`get_local_ips`.
    A hostname counts as local when it equals this machine's host name/FQDN
    or forward-resolves to one of its adapter IPs — the "(ich)" marker must
    not depend on whether the user stored their own PC as IP or as name
    (e.g. ``a4-tv.lan`` on the machine at 192.168.x.x).
    """
    address = (address or "").strip()
    if not address:
        return False
    if local_ips is None:
        local_ips = get_local_ips()
    if address in local_ips:
        return True
    if validate_ip(address):
        return False  # a real IPv4 address that is not one of ours
    host = address.lower().rstrip(".")
    try:
        own_names = {
            socket.gethostname().lower().rstrip("."),
            socket.getfqdn().lower().rstrip("."),
        }
    except OSError:
        own_names = set()
    if host in own_names:
        return True
    return bool(resolve_host_ipv4(host) & local_ips)


def netmask_to_cidr(netmask: str) -> int:
    """Convert netmask to CIDR prefix length."""
    try:
        packed = struct.unpack("!I", socket.inet_aton(netmask))[0]
        return bin(packed).count("1")
    except Exception:
        return 24


def network_address(ip: str, netmask: str) -> str:
    """Network (subnet) address of ``ip``/``netmask``, e.g. 192.168.2.130/24 -> 192.168.2.0."""
    try:
        cidr = netmask_to_cidr(netmask)
        ip_int = struct.unpack("!I", socket.inet_aton(ip))[0]
        mask = 0xFFFFFFFF & (0xFFFFFFFF << (32 - cidr))
        return socket.inet_ntoa(struct.pack("!I", ip_int & mask))
    except Exception:
        return ip


def subnet_label(ip: str, netmask: str) -> str:
    """CIDR label of the whole subnet an adapter belongs to, e.g. "192.168.2.0/24"."""
    return f"{network_address(ip, netmask)}/{netmask_to_cidr(netmask)}"


def get_subnet_range(ip: str, netmask: str) -> list[str]:
    """Get all host addresses of the *subnet* containing ``ip``.

    The range is anchored at the network address, never at the adapter address:
    a /24 adapter on 192.168.2.130 yields 192.168.2.1 … 192.168.2.254.
    """
    cidr = netmask_to_cidr(netmask)
    ip_int = struct.unpack("!I", socket.inet_aton(ip))[0]
    network = ip_int & (0xFFFFFFFF << (32 - cidr))

    if cidr >= 30:
        hosts = 2 ** (32 - cidr) - 1
    else:
        hosts = 2 ** (32 - cidr) - 2

    # Cap the list so very large subnets cannot exhaust memory. scan_subnet()
    # applies the same MAX_SUBNET_SIZE limit afterwards.
    return [socket.inet_ntoa(struct.pack("!I", network + i))
            for i in range(1, min(hosts + 1, MAX_SUBNET_SIZE + 1))]


def ping_host(ip: str, timeout: int = 1) -> bool:
    """Ping a host and return True if reachable."""
    if not validate_ip(ip):
        return False
    if timeout > MAX_SCAN_TIMEOUT:
        timeout = MAX_SCAN_TIMEOUT
    try:
        creation_flags = subprocess.CREATE_NO_WINDOW if platform.system() == "Windows" else 0
        result = run_subprocess_safe(
            build_ping_args(ip, 1, timeout * 1000),
            timeout=timeout + 1,
            creationflags=creation_flags,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
        return result.returncode == 0
    except Exception:
        return False


def _parse_dns_servers_from_ipconfig() -> list[dict]:
    """Parse ``ipconfig /all`` into per-interface DNS server lists.

    Returns a list of dicts: ``{"ip": iface_ip, "dns_servers": [server, ...]}``.
    IPv4 servers are collected before IPv6 servers per interface so callers
    can prefer IPv4 when available.

    Handles multi-line DNS values (continuation lines) and the
    ``(Bevorzugt)``/``(Preferred)`` suffixes on IPv4 addresses.
    """
    entries: list[dict] = []
    current: dict | None = None
    collecting_dns = False
    try:
        creation_flags = subprocess.CREATE_NO_WINDOW if platform.system() == "Windows" else 0
        result = run_subprocess_safe(
            ["ipconfig", "/all"],
            timeout=10,
            creationflags=creation_flags,
            capture_output=True,
        )
        # Decode bytes manually to survive non-ASCII / locale-specific output
        output = result.stdout.decode("utf-8", errors="replace")

        # Locale-independent labels for interface sections
        section_keywords = ("ethernet adapter", "wireless lan adapter", "local area connection",
                            "drahtlose lan", "lan-verbindung", "ethernet-adapter",
                            "connexion au réseau", "adaptateur", "conexión de área local",
                            "adaptador", "connexion réseau")
        ipv4_keywords = ("ipv4", "adresse ipv4", "dirección ipv4", "adresse ip")
        dns_keywords = ("dns servers", "dns-server", "dns-servers",
                        "serveurs dns", "serveur dns",
                        "servidores dns", "servidor dns")

        lines = output.splitlines()
        for line in lines:
            stripped = line.strip()
            lower = stripped.lower()

            # Start a new interface section when a new adapter header appears
            if any(k in lower for k in section_keywords) and ":" in stripped:
                current = {"ip": "", "dns_servers": []}
                entries.append(current)
                collecting_dns = False
                continue

            if current is None:
                continue

            # Capture the interface IPv4 address (strip (Preferred) suffix)
            if any(k in lower for k in ipv4_keywords) and ":" in stripped:
                value = stripped.split(":", 1)[1].strip()
                value = value.split("(")[0].strip()
                if validate_ip(value):
                    current["ip"] = value
                collecting_dns = False
                continue

            # DNS servers may span multiple continuation lines
            if any(k in lower for k in dns_keywords) and ":" in stripped:
                collecting_dns = True
                value = stripped.split(":", 1)[1].strip()
                for token in value.replace(",", " ").split():
                    _append_dns_token(current, token)
                continue

            # Continuation lines of the DNS server list (indented, no label)
            if collecting_dns and stripped and ":" not in stripped:
                for token in stripped.replace(",", " ").split():
                    _append_dns_token(current, token)
                continue

            # Any other labelled line ends the DNS continuation
            if ":" in stripped:
                collecting_dns = False
    except Exception:
        pass

    return entries


def _append_dns_token(current: dict, token: str) -> None:
    """Append a single DNS server token (IPv4 or IPv6) to the current entry."""
    candidate = token.split("%")[0]
    if validate_ip(candidate):
        current["dns_servers"].append(candidate)
    elif ":" in candidate:
        try:
            socket.inet_pton(socket.AF_INET6, candidate)
            current["dns_servers"].append(candidate)
        except (OSError, ValueError):
            return


def get_dns_servers() -> list[str]:
    """Return the configured DNS server IPs from the local system.

    IPv4 servers are listed before IPv6 servers so callers naturally prefer
    IPv4 when both are configured.
    """
    servers: list[str] = []
    for entry in _parse_dns_servers_from_ipconfig():
        ipv4 = [s for s in entry["dns_servers"] if validate_ip(s)]
        ipv6 = [s for s in entry["dns_servers"] if ":" in s and not validate_ip(s)]
        servers.extend(ipv4)
        servers.extend(ipv6)
    return servers


def get_dns_servers_for_interface(iface_ip: str) -> list[str]:
    """Return the DNS servers configured for the interface with *iface_ip*.

    IPv4 servers are preferred and listed first; IPv6 servers follow only if
    no IPv4 server is available for that interface.
    """
    for entry in _parse_dns_servers_from_ipconfig():
        if entry["ip"] == iface_ip:
            ipv4 = [s for s in entry["dns_servers"] if validate_ip(s)]
            ipv6 = [s for s in entry["dns_servers"] if ":" in s and not validate_ip(s)]
            return ipv4 + ipv6
    return []


def _strip_domain(name: str | None) -> str | None:
    """Strip the domain part from a resolved hostname (FQDN).

    Returns only the first label before the first dot (e.g.
    ``pc.example.local`` -> ``pc``). IP addresses are returned unchanged
    as a safety guard, and empty/None inputs are returned as-is.
    """
    if not name:
        return name
    if validate_ip(name):
        return name
    return name.split(".", 1)[0]


def resolve_hostname(ip: str) -> str | None:
    """Try to resolve the hostname for an IP address.

    1. First uses ``socket.gethostbyaddr`` (system reverse-DNS lookup).
    2. Falls back to querying each configured DNS server directly via
       ``nslookup`` for the PTR record, so name resolution works even
       when the system resolver fails.

    The resolved FQDN is reduced to the bare hostname (without domain)
    via :func:`_strip_domain`.
    """
    if not validate_ip(ip):
        return None

    # 1) System reverse-DNS lookup
    try:
        hostname, _, _ = socket.gethostbyaddr(ip)
        if hostname:
            return _strip_domain(hostname)
    except Exception:
        pass

    # 2) Query each configured DNS server directly via nslookup
    for dns_server in get_dns_servers():
        try:
            creation_flags = subprocess.CREATE_NO_WINDOW if platform.system() == "Windows" else 0
            result = run_subprocess_safe(
                ["nslookup", ip, dns_server],
                timeout=5,
                creationflags=creation_flags,
                capture_output=True,
                text=True,
            )
            output = result.stdout + "\n" + result.stderr
            for line in output.splitlines():
                lower = line.strip().lower()
                # nslookup prints the resolved name as: "Name:   hostname"
                if lower.startswith("name:") and ":" in line:
                    name = line.split(":", 1)[1].strip()
                    if name and name.lower() != ip.lower():
                        return _strip_domain(name)
        except Exception:
            continue

    return None


def get_ipv6_from_nd(mac: str) -> str | None:
    """Look up IPv6 address for a MAC from the Neighbor Discovery cache.

    ``netsh`` on Windows, ``ndp -an`` on macOS (BSD output:
    ``? (fe80::1%en0) at aa:bb:... on en0 [routeable]``), ``ip -6 neigh``
    on Linux.
    """
    if not mac or mac == "Unknown":
        return None
    if not validate_mac(mac):
        return None
    system = platform.system()
    if system == "Windows":
        cmd = ["netsh", "interface", "ipv6", "show", "neighbors"]
    elif system == "Darwin":
        cmd = ["ndp", "-an"]
    else:
        cmd = ["ip", "-6", "neigh", "show"]
    try:
        creation_flags = subprocess.CREATE_NO_WINDOW if system == "Windows" else 0
        result = run_subprocess_safe(
            cmd,
            timeout=5,
            creationflags=creation_flags,
            capture_output=True,
            text=True
        )
        # Normalize MAC: remove all separators and uppercase for comparison
        mac_normalized = mac.replace(":", "").replace("-", "").upper()
        for line in result.stdout.splitlines():
            if mac_normalized in line.upper().replace(":", "").replace("-", ""):
                parts = line.split()
                for part in parts:
                    # IPv6 addresses contain colons and hex digits;
                    # BSD tools wrap the address in parentheses with an
                    # optional %scope suffix.
                    part = part.strip("()")
                    if ":" in part and len(part) >= 8:
                        part = part.split("%", 1)[0]
                        try:
                            socket.inet_pton(socket.AF_INET6, part)
                            return part
                        except (OSError, ValueError):
                            continue
    except Exception:
        pass
    return None


def get_mac_from_arp(ip: str) -> str | None:
    """Get MAC address from ARP cache after pinging the host."""
    if not validate_ip(ip):
        return None
    # First ping to ensure ARP entry exists
    try:
        creation_flags = subprocess.CREATE_NO_WINDOW if platform.system() == "Windows" else 0
        run_subprocess_safe(
            build_ping_args(ip, 1, 1000),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2,
            creationflags=creation_flags
        )
    except Exception:
        pass

    # Read ARP table
    try:
        creation_flags = subprocess.CREATE_NO_WINDOW if platform.system() == "Windows" else 0
        result = run_subprocess_safe(
            ["arp", "-a"],
            timeout=5,
            creationflags=creation_flags,
            capture_output=True,
            text=True
        )
        for line in result.stdout.splitlines():
            if ip.lower() in line.lower():
                # Extract MAC address. Windows: "... (ip) at xx-xx-...";
                # macOS/BSD: "? (ip) at xx:xx:.. on en0 ..." — the IP sits
                # inside parentheses, so compare tokens stripped of them.
                parts = line.split()
                for i, part in enumerate(parts):
                    if part.strip("()").lower() == ip.lower():
                        if i + 1 < len(parts):
                            nxt = parts[i + 1].lower()
                            if nxt == "at" and i + 2 < len(parts):
                                candidate = parts[i + 2]
                            else:
                                candidate = parts[i + 1]
                            if candidate in ("(incomplete)", "(expired)"):
                                continue
                            mac = candidate.replace("-", ":").strip("()")
                            return mac.upper()
    except Exception:
        pass

    return None


def calculate_broadcast_address(ip: str, netmask: str) -> str:
    """Calculate the directed broadcast address for a subnet."""
    try:
        ip_int = struct.unpack("!I", socket.inet_aton(ip))[0]
        mask_int = struct.unpack("!I", socket.inet_aton(netmask))[0]
        network = ip_int & mask_int
        broadcast = network | (mask_int ^ 0xFFFFFFFF)
        return socket.inet_ntoa(struct.pack("!I", broadcast))
    except Exception:
        return "255.255.255.255"


def ip_in_subnet(ip: str, subnet_ip: str, netmask: str) -> bool:
    """Check if an IP address belongs to a given subnet."""
    try:
        ip_int = struct.unpack("!I", socket.inet_aton(ip))[0]
        subnet_int = struct.unpack("!I", socket.inet_aton(subnet_ip))[0]
        mask_int = struct.unpack("!I", socket.inet_aton(netmask))[0]
        return (ip_int & mask_int) == (subnet_int & mask_int)
    except Exception:
        return False


def find_interface_for_device(target_ip: str) -> dict | None:
    """
    Find the local network interface that can reach the target IP.
    Returns dict with 'local_ip', 'netmask', and 'broadcast_ip' or None if no match.
    """
    if not target_ip:
        return None

    interfaces = get_local_interfaces()
    for iface in interfaces:
        if ip_in_subnet(target_ip, iface["ip"], iface["netmask"]):
            broadcast = calculate_broadcast_address(iface["ip"], iface["netmask"])
            return {
                "local_ip": iface["ip"],
                "netmask": iface["netmask"],
                "broadcast_ip": broadcast,
            }
    return None


def scan_subnet(ip: str, netmask: str, timeout: int = 1,
                progress_callback=None, detect_os: bool = True) -> list[dict]:
    """Scan a subnet for active hosts with safety limits.

    *detect_os* additionally fingerprints every live host (host-service
    query plus TTL/SMB/name/MAC heuristics) and stores the result in the
    ``os``/``os_confidence`` keys. It costs one extra ping and two bounded
    TCP probes per live host, so very large subnets can skip it.
    """
    if not validate_ip(ip):
        return []
    if timeout > MAX_SCAN_TIMEOUT:
        timeout = MAX_SCAN_TIMEOUT
    try:
        hosts = get_subnet_range(ip, netmask)
        # Limit the number of hosts to scan
        if len(hosts) > MAX_SUBNET_SIZE:
            hosts = hosts[:MAX_SUBNET_SIZE]
    except Exception:
        return []
    
    results = []

    def scan_host(target_ip: str):
        if ping_host(target_ip, timeout):
            hostname = resolve_hostname(target_ip)
            mac = get_mac_from_arp(target_ip)
            ipv6_addr = get_ipv6_from_nd(mac) or ""
            host = {
                "hostname": hostname or "Unknown",
                "ipv4": target_ip,
                "ipv6": ipv6_addr,
                "mac": mac or "Unknown",
                "os": "",
                "os_confidence": "",
            }
            if detect_os:
                try:
                    os_id, confidence, _source = fingerprint_host(
                        target_ip,
                        hostname=host["hostname"],
                        mac=host["mac"],
                        ping_timeout=timeout,
                    )
                    host["os"] = normalize_os(os_id)
                    host["os_confidence"] = confidence
                except Exception:
                    # Fingerprinting must never fail the scan itself.
                    pass
            results.append(host)

    threads = []
    # Limit concurrent threads to avoid overwhelming the network
    max_threads = min(MAX_CONCURRENT_THREADS, len(hosts))

    for i, host_ip in enumerate(hosts):
        if progress_callback:
            progress_callback(i + 1, len(hosts), host_ip)
        thread = threading.Thread(target=scan_host, args=(host_ip,))
        threads.append(thread)
        if len(threads) >= max_threads or i == len(hosts) - 1:
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=timeout + 3)
            threads = []

    return results


def scan_network(timeout: int = 1, progress_callback=None,
                 detect_os: bool = True) -> list[dict]:
    """Scan all local subnets for active hosts."""
    if timeout > MAX_SCAN_TIMEOUT:
        timeout = MAX_SCAN_TIMEOUT
    interfaces = get_local_interfaces()
    all_results = []
    seen_ips = set()

    for iface in interfaces:
        if progress_callback:
            progress_callback(
                None, None,
                Translations.tr("scan.scanning_subnet",
                                ip=subnet_label(iface["ip"], iface["netmask"]))
            )
        hosts = scan_subnet(iface["ip"], iface["netmask"], timeout,
                           progress_callback, detect_os=detect_os)
        for host in hosts:
            if host["ipv4"] not in seen_ips:
                seen_ips.add(host["ipv4"])
                all_results.append(host)

    return all_results
