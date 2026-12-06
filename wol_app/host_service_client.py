"""Client for the WOL Host Service (TCP port 8765, JSON protocol).

The host service runs on the *target* Windows machine. It accepts a single
JSON line and answers with a single JSON line. This module exposes three
facades over the shared :func:`_request` core:

- :func:`send_host_command` — ``shutdown`` / ``reboot`` / ``status``
- :func:`get_host_os`       — platform id via the unauthenticated ``status``
- :func:`get_metrics`       — CPU/RAM/GPU/VRAM metrics for the dashboard
- :func:`run_batch`         — run a cmd batch script (host must opt in)

Authentication uses the device's stored Windows credentials (validated on
the host via LogonUserW).
"""

import json
import secrets
import socket
import time

# Default TCP port of the WOL Host Service
HOST_SERVICE_PORT = 8765

# Maximum size of a single JSON line (request or response), per command.
_MAX_LINE_BYTES = 4096
_MAX_METRICS_BYTES = 16_384
_MAX_BATCH_BYTES = 131_072
_MAX_DEVICES_BYTES = 4_194_304  # "get_devices" — a whole (batch-carrying) config

# Protocol version that introduced "metrics" / "run_batch" (host service
# responses without a "protocol" field are older than that).
_MIN_PROTOCOL_DASHBOARD = 2

# Protocol version that introduced the "os" field on "status"/"metrics".
# Older hosts simply omit it; clients then fall back to fingerprinting.
_MIN_PROTOCOL_OS = 8

#: Hard ceiling for the *connect* phase of a request. A long ``timeout`` (a
#: batch run waits minutes) must not turn into minutes of connect retries.
_MAX_CONNECT_S = 6.0

#: Smallest slice one address may use when a name has several candidates.
#: Without it a single black-holed address (a stale DHCP lease that Fritz!Box
#: still publishes) eats the whole budget and the live address is never
#: reached — the dashboard then shows a running machine as offline.
_MIN_CONNECT_ATTEMPT_S = 1.5


def _is_numeric_host(host: str) -> bool:
    """True when *host* is already an IPv4/IPv6 literal (no lookup needed)."""
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            socket.inet_pton(family, host)
            return True
        except (OSError, ValueError):
            continue
    return False


def _is_ipv4(addr: str) -> bool:
    """True for a dotted-quad literal (``inet_pton`` rejects names)."""
    try:
        socket.inet_pton(socket.AF_INET, addr)
    except (OSError, ValueError):
        return False
    return True


def _connect(ip: str, port: int, timeout: float) -> socket.socket:
    """Open the connection to ``ip:port`` within *timeout* — all attempts together.

    ``socket.create_connection`` tries **every** address the resolver returns
    and gives each one the full timeout. A dual-stack name whose machine is
    asleep therefore costs ``addresses * timeout`` (~24 s for six AAAA/AAAA
    addresses of a Fritz!Box-registered host with timeout=4), which is what
    made the inference badge react late: the whole device sweep waited for the
    slowest entry, so a job that started right after a sweep kept the grey
    "idle" bolt for up to that whole round.

    Resolving once up front and sharing one deadline bounds the whole connect
    phase to *timeout* (capped at :data:`_MAX_CONNECT_S`); the remaining time
    is what each attempt may use, and an unresolvable name falls back to the
    plain address so the caller still gets the usual error message. Two extra
    rules keep a *reachable* host from being reported offline:

    * **IPv4 candidates first.** Every WOL Host Service listens on
      ``0.0.0.0`` (IPv4 only — the macOS variant reuses the Linux core), while
      a Fritz!Box name also publishes AAAA records that the target's firewall
      never answers. ``getaddrinfo`` sorts those AAAA records in front, so an
      unordered sweep burned the entire budget on addresses that can never
      accept the connection and never reached the working IPv4 one (same
      lesson as ``WOLEngine.check_device_status``, which pings IPv4 only).
    * **A fair share per candidate.** Each address gets at least
      :data:`_MIN_CONNECT_ATTEMPT_S` of what is left (or everything that is
      left when it is the last one), so a black-holed stale lease cannot
      starve the live address that follows it.
    """
    deadline = time.monotonic() + min(max(timeout, 0.1), _MAX_CONNECT_S)
    targets = [ip]
    if not _is_numeric_host(ip):
        try:
            infos = socket.getaddrinfo(ip, port, 0, socket.SOCK_STREAM)
        except OSError:
            infos = []  # resolver failed/hung: let create_connection retry it
        addrs = list(dict.fromkeys(info[4][0] for info in infos))
        if addrs:
            v4 = [addr for addr in addrs if _is_ipv4(addr)]
            if v4:
                # IPv6 stays at the end as a fallback (a future dual-stack
                # host), but never in front of an address the service can
                # actually answer on.
                targets = v4 + [a for a in addrs if a not in v4]
            else:
                targets = addrs
    last_error: OSError | None = None
    total = len(targets)
    for index, addr in enumerate(targets):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            last_error = TimeoutError("Connection timed out")
            break
        attempt = remaining
        if index < total - 1:
            share = max(_MIN_CONNECT_ATTEMPT_S, remaining / (total - index))
            attempt = min(remaining, share)
        try:
            return socket.create_connection((addr, port), timeout=attempt)
        except OSError as e:
            last_error = e
    if last_error is None:
        last_error = OSError(f"No address for {ip}")
    raise last_error


def _replay_fields() -> dict:
    """Anti-replay fields (protocol v6) for the privileged commands.

    ``ts`` (Unix seconds) lets the host bound the replay window, ``nonce``
    (fresh random value) lets it reject duplicates inside that window. The
    host service ignores both fields when it is older than v6, so sending
    them unconditionally is safe.
    """
    return {"ts": time.time(), "nonce": secrets.token_hex(16)}


def _request(
    ip: str,
    payload: dict,
    port: int,
    timeout: float,
    max_bytes: int,
    sock_sink: "callable | None" = None,
) -> tuple[bool, dict | str]:
    """Send one JSON request line and return ``(ok, response_dict|error_str)``.

    ``ok`` is True only when a JSON object could be read back. Transport and
    parse errors return ``(False, human_readable_message)``.

    *sock_sink*, when given, receives the connected socket as soon as it is
    established. Callers use this to close the socket from another thread
    (``cancel``) so a blocked ``recv``/``sendall`` aborts immediately instead
    of running until the timeout — important when a dashboard is closed while
    a request is still in flight.
    """
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    try:
        with _connect(ip, port, timeout) as sock:
            # Read phase gets the full request timeout again: the connect
            # budget above only bounds establishing the TCP session.
            sock.settimeout(timeout)
            if sock_sink is not None:
                sock_sink(sock)
            sock.sendall(data + b"\n")
            buf = b""
            while not buf.endswith(b"\n") and len(buf) < max_bytes:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                buf += chunk
    except TimeoutError:
        return False, "Connection timed out"
    except OSError as e:
        return False, f"Could not connect to {ip}:{port} ({e})"

    if not buf:
        return False, "No response from host service"

    try:
        response = json.loads(buf.strip().decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return False, "Invalid response from host service"

    if not isinstance(response, dict):
        return False, "Invalid response from host service"
    return True, response


def send_host_command(
    ip: str,
    command: str,
    username: str = "",
    password: str = "",
    port: int = HOST_SERVICE_PORT,
    timeout: float = 10.0,
) -> tuple[bool, str]:
    """Send a command to the WOL Host Service on *ip*.

    Args:
        ip: IPv4 address (or hostname) of the target machine.
        command: "shutdown", "reboot" or "status".
        username: Windows username (optionally "DOMAIN\\User").
        password: Windows password.
        port: TCP port of the host service (default 8765).
        timeout: socket timeout in seconds.

    Returns:
        (success, message) tuple. The message is a short, human-readable
        description suitable for logs and dialogs.
    """
    if command not in ("shutdown", "reboot", "status"):
        return False, f"Unknown command: {command}"

    payload: dict = {
        "command": command,
        "username": username or "",
        "password": password or "",
    }
    if command in ("shutdown", "reboot"):
        payload.update(_replay_fields())

    ok, response = _request(
        ip,
        payload,
        port,
        timeout,
        _MAX_LINE_BYTES,
    )
    if not ok:
        return False, str(response)

    status = str(response.get("status", "error"))
    message = str(response.get("message", ""))
    if status == "ok":
        return True, message or "Command accepted"
    return False, message or "Command rejected by host service"


def get_host_os(
    ip: str,
    port: int = HOST_SERVICE_PORT,
    timeout: float = 3.0,
) -> str | None:
    """Ask the host service which platform it runs on (protocol v8).

    Uses the unauthenticated ``status`` probe, so it works without stored
    credentials — that is what lets the network scan label devices. Returns
    the normalized id (``"windows"``, ``"macos"``, ``"ubuntu"``, …) or
    ``None`` when the host is unreachable, refuses, or runs a service older
    than v8 (callers then fall back to passive fingerprinting).
    """
    ok, response = _request(
        ip, {"command": "status"}, port, timeout, _MAX_LINE_BYTES
    )
    if not ok or str(response.get("status", "error")) != "ok":
        return None
    value = response.get("os")
    if not isinstance(value, str):
        return None
    value = value.strip().lower()[:32]
    return value or None


def get_metrics(
    ip: str,
    username: str = "",
    password: str = "",
    port: int = HOST_SERVICE_PORT,
    timeout: float = 5.0,
    sock_sink: "callable | None" = None,
    watch: "list[str] | None" = None,
    api_key: str = "",
) -> tuple[bool, dict | str]:
    """Fetch CPU/RAM/GPU/VRAM metrics from the host service.

    *watch* (optional, host service protocol ≥ 3) is a list of process
    names (``"llama-server.exe"`` or ``"name.exe:port"``); the response then
    contains a ``processes`` map with their status. Older hosts simply
    ignore the field.

    *api_key* (optional, host service protocol ≥ 10) is the key the
    inference API on a watched port expects in ``Authorization: Bearer``.
    Servers started with an API key answer 401 on ``/metrics`` without it,
    which leaves the dashboard's inference badge at "not measurable". Older
    hosts ignore the field.

    Returns:
        (True, metrics_dict) on success — keys include ``cpu``, ``cpu_count``,
        ``ram_used``/``ram_total``, ``gpu``, ``vram_used``/``vram_total``,
        ``gpu_name``, ``hostname``, ``uptime``, ``protocol`` (individual
        values may be ``None`` when unavailable).
        (False, error_message) on any transport/auth/protocol error. A host
        service without dashboard support is reported explicitly.
    """
    payload: dict = {"command": "metrics",
                     "username": username or "", "password": password or ""}
    if watch:
        payload["watch"] = [str(w) for w in watch][:8]
    if api_key:
        payload["api_key"] = str(api_key)[:128]
    ok, response = _request(
        ip,
        payload,
        port,
        timeout,
        _MAX_METRICS_BYTES,
        sock_sink,
    )
    if not ok:
        return False, str(response)

    if str(response.get("status", "error")) != "ok":
        return False, str(response.get("message") or "Metrics rejected by host service")

    protocol = response.get("protocol")
    if isinstance(protocol, int) and protocol < _MIN_PROTOCOL_DASHBOARD:
        return False, "Host service too old for the dashboard (update WOL Host Service)"

    return True, response


def run_batch(
    ip: str,
    script: str,
    username: str = "",
    password: str = "",
    timeout: float = 120.0,
    port: int = HOST_SERVICE_PORT,
    sock_sink: "callable | None" = None,
) -> tuple[bool, dict | str]:
    """Run a cmd batch *script* on the host machine.

    The host must have enabled batch execution (``--enable-batch``); the
    credentials are validated there. The socket stays open until the script
    finishes, so the socket timeout is *timeout* plus a small margin.

    Returns:
        (True, result_dict) with ``exit_code``/``stdout``/``stderr``/
        ``duration_ms``/``truncated`` on success.
        (False, error_message) on transport/auth/gating errors.
    """
    payload: dict = {
        "command": "run_batch",
        "username": username or "",
        "password": password or "",
        "script": script,
        "timeout": timeout,
    }
    payload.update(_replay_fields())
    ok, response = _request(
        ip,
        payload,
        port,
        timeout + 5.0,
        _MAX_BATCH_BYTES,
        sock_sink,
    )
    if not ok:
        return False, str(response)

    if str(response.get("status", "error")) != "ok":
        return False, str(response.get("message") or "Batch rejected by host service")

    return True, response


def get_devices(
    ip: str,
    username: str,
    password: str,
    port: int = HOST_SERVICE_PORT,
    timeout: float = 10.0,
    sock_sink: "callable | None" = None,
) -> tuple[bool, dict | str]:
    """Fetch the host's device list for the "Load from Host" merge (v12).

    Authenticated and network-gated like the privileged commands, but the
    host service strips every device's ``password``, ``api_key`` and internal
    ``id`` before answering — those never leave the source machine (their
    master key is machine-local). The response carries ``hostname``, ``os``,
    ``count`` and a ``devices`` list of public entry dicts.

    Returns ``(True, response_dict)`` on success. On failure the second
    element is a sentinel string the caller maps to a message:
      * ``"network_untrusted"`` — host is on a public network profile.
      * ``"no_config"``         — the user has no WOL Manager config here.
      * ``"unsupported"``       — the host service predates protocol v12.
    Any other transport/auth error is the human-readable message.
    """
    payload: dict = {
        "command": "get_devices",
        "username": username or "",
        "password": password or "",
    }
    ok, response = _request(
        ip, payload, port, timeout, _MAX_DEVICES_BYTES, sock_sink
    )
    if not ok:
        return False, str(response)

    if str(response.get("status", "error")) != "ok":
        error = response.get("error")
        if error == "network_untrusted":
            return False, "network_untrusted"
        if error == "no_config":
            return False, "no_config"
        message = str(response.get("message") or "")
        if message.startswith("Unknown command"):
            return False, "unsupported"
        return False, message or "Host service rejected the request"

    if not isinstance(response.get("devices"), list):
        return False, "unsupported"
    return True, response


def set_devices(
    ip: str,
    username: str,
    password: str,
    devices: list,
    *,
    include_batches: bool = False,
    include_platform_watch: bool = True,
    port: int = HOST_SERVICE_PORT,
    timeout: float = 15.0,
    sock_sink: "callable | None" = None,
) -> tuple[bool, dict | str]:
    """Merge our device list into the host user's config (v13 "push").

    *devices* must be public entry dicts in ``get_devices`` shape — the
    host service drops ``password``/``api_key``/``id`` fields defensively,
    but callers must never put secrets on the wire in the first place. The
    target merges add/update only (never deletes) and keeps its own stored
    passwords; ``include_batches``/``include_platform_watch`` mirror the
    wizard options.

    Replay-protected like the power commands (fresh ts + nonce per call).
    Returns ``(True, response_dict)`` with ``new``/``updated``/
    ``unchanged``/``invalid`` counts. On failure the second element is a
    sentinel string:
      * ``"network_untrusted"``  — host is on a public network profile.
      * ``"no_config"``          — the user has no WOL Manager config here.
      * ``"config_unreadable"`` / ``"config_unwritable"`` — target config
        could not be read/rewritten.
      * ``"unsupported"``        — the host service predates protocol v13.
    Any other transport/auth error is the human-readable message.
    """
    payload: dict = {
        "command": "set_devices",
        "username": username or "",
        "password": password or "",
        "devices": devices,
        "options": {"include_batches": bool(include_batches),
                    "include_platform_watch": bool(include_platform_watch)},
    }
    payload.update(_replay_fields())
    ok, response = _request(
        ip, payload, port, timeout, _MAX_DEVICES_BYTES, sock_sink
    )
    if not ok:
        return False, str(response)

    if str(response.get("status", "error")) != "ok":
        error = response.get("error")
        if error in ("network_untrusted", "no_config", "config_unreadable",
                     "config_unwritable", "no_devices", "too_many"):
            return False, str(error)
        message = str(response.get("message") or "")
        if message.startswith("Unknown command"):
            return False, "unsupported"
        return False, message or "Host service rejected the request"

    return True, response
