"""Client-side reachability probe for watched inference APIs.

The inference bolt in the status pill is computed **on the target**: the Host
Service probes ``http://127.0.0.1:<port>`` and reports ``api_port_open``,
``api_up`` and ``requests_active`` (host protocol v9-v11). That answers
"is the API up over there" and never "can **this** machine reach it". A
server bound to ``127.0.0.1``, a host firewall that only accepts local
connections, a wrong port in the device entry or a rejected API key all look
perfectly healthy from the loopback side.

This module asks the other question, from the machine running the app: TCP
connect, then ``GET /v1/models`` (and ``GET /metrics``) with the same
``Authorization: Bearer`` header the Host Service uses since protocol v10.

A failed connect alone is not a diagnosis, so the **same** metrics request the
devices view sends (:func:`wol_app.host_service_client.get_metrics`) is asked
for the target's own facts — is the watched process running, is the port
listening *there*. That is what separates the two answers users act on
differently: „service not started" (amber, nothing to fix on the network) from
„started, but not reachable over the network" (red: firewall, or a server bound
to ``127.0.0.1``).

It is deliberately Qt-free and network-injected (:func:`probe_endpoint` takes
the connect/GET callables) so the verdict logic is unit-testable without a
LAN, and it never logs or returns an API key — only :func:`mask_key` output.
Unlike the Host Service this probe speaks **plain HTTP only**, exactly like
the host's own loopback probes; an ``https://`` endpoint is reported as
"not an OpenAI-style API" rather than guessed at.
"""

import http.client
import json
import re
import socket
import time
from urllib.parse import quote

#: Seconds a TCP connect may take. Twice the host's own loopback probe
#: (``WATCH_PORT_TIMEOUT_S`` = 0.25 s): a LAN round-trip through a real
#: firewall DROP burns the whole timeout, and a typical Windows firewall
#: drop needs a full second or more before the OS gives up.
CONNECT_TIMEOUT_S = 2.0
#: Seconds an HTTP GET may take. Matches the host's ``WATCH_METRICS_TIMEOUT_S``
#: so a slow ``/metrics`` body times out here for the same reason it does there.
HTTP_TIMEOUT_S = 2.0
#: A stored check older than this no longer drives the device-list bolt —
#: the pill falls back to the Host Service's own verdict.
CHECK_MAX_AGE_S = 24 * 3600

#: Verdict per probed port, most severe first. The device-level result is the
#: most severe verdict of its ports, which is what the bolt and the summary
#: counters use. The order encodes how much is *known*: a port that never
#: connected outranks one that answered, because the answer already names the
#: problem (a key, a missing endpoint) while a silent port needs the target's
#: own facts to say whether the service even runs.
VERDICT_SEVERITY = {
    "blocked_net": 7,        # service runs there, this machine cannot connect
    "blocked": 7,            # legacy name of ``blocked_net`` (checks < 2.7.1)
    "not_started": 6,        # watched service does not run on the target
    "unresolved": 5,         # the device address cannot be resolved at all
    "not_api": 4,            # port answers, but not with an OpenAI-style API
    "key_rejected": 3,       # 401 although a key is configured
    "key_missing": 3,        # 401 and no key configured
    "host_reject": 3,        # 403 for the device name (DNS-rebinding guard)
    "metrics_unreadable": 2,  # API fine, activity not measurable
    "open_no_key": 1,        # reachable without a key — note, not a fault
    "host_unknown": 1,       # Host Service unreachable: cause stays open
    "ok": 0,
}

#: Verdicts that mean "this machine cannot use the API" — the states that turn
#: the inference bolt red-struck (``blocked``) in the device list. ``
#: not_started`` is deliberately **not** in here: an inference server that is
#: switched off is not a network fault, and painting it red was exactly the
#: complaint this split answers. Same for ``host_unknown`` — nothing was
#: proven, so the Host Service verdict alone decides the bolt.
VERDICTS_UNREACHABLE = ("blocked_net", "blocked", "unresolved")

#: Verdicts of a failed connect, resolved with the target's own facts.
VERDICT_NOT_REACHABLE = "blocked_net"
VERDICT_NOT_STARTED = "not_started"
VERDICT_HOST_UNKNOWN = "host_unknown"
#: Seconds one Host Service metrics request may take. Shorter than the devices
#: view (6 s): a reachability check must stay responsive, and a host that needs
#: longer than this is reported as "not answerable" instead of stalling rows.
HOST_FACTS_TIMEOUT_S = 4.0

_KEY_TAIL_RE = re.compile(r"[A-Za-z0-9_-]{4}$")


def watch_port(entry: object) -> int | None:
    """Port of a ``watch_processes`` entry, or ``None`` when it names none.

    Mirrors ``wol_host_service._parse_watch_entry``: ``"llama-server.exe:8080"``
    and the port-only forms ``":8080"`` / ``"8080"`` (protocol v7) all yield
    ``8080``; a name without a port yields ``None``, because without a port the
    dashboard chip only reports "process runs" and nothing can be probed.
    """
    name = str(entry or "").strip()
    if not name:
        return None
    base, sep, port_str = name.rpartition(":")
    candidate = port_str if sep and port_str.isdigit() else (
        name if name.isdigit() else "")
    if candidate:
        port = int(candidate)
        if 1 <= port <= 65535:
            return port
    return None


def mask_key(key: str) -> str:
    """Short, safe hint for a configured API key ("" when absent/short).

    Only the last four characters survive, so a report or a log line can name
    the key that was tried without ever carrying the secret.
    """
    key = str(key or "")
    if not key:
        return ""
    if len(key) < 8:
        # Too short for a tail that would not basically echo the key itself.
        return "…"
    return "…" + key[-4:]


def tcp_connect(host: str, port: int, timeout: float = CONNECT_TIMEOUT_S) -> str:
    """TCP connect probe -> ``ok`` / ``timeout`` / ``refused`` / ``error`` / ``unresolved``.

    A name is resolved first so DNS trouble is reported as such instead of
    being mistaken for a blocked port. ``socket.timeout`` is a subclass of
    ``OSError``, so it is checked first: a firewall that silently DROPs the
    SYN times out, while a REFUSE (nothing listening, or a REJECT rule) comes
    back as ``ConnectionRefusedError`` — the distinction matters because only
    the first one points at a firewall.
    """
    try:
        infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
    except OSError:
        return "unresolved"
    if not infos:
        return "unresolved"
    address = infos[0][4][0]
    try:
        with socket.create_connection((address, port), timeout=timeout):
            return "ok"
    except TimeoutError:
        return "timeout"
    except ConnectionRefusedError:
        return "refused"
    except OSError:
        # Host unreachable / no route — an active answer, not a silent drop.
        return "error"


def http_get(host: str, port: int, path: str, api_key: str = "",
             timeout: float = HTTP_TIMEOUT_S,
             accept: str = "application/json") -> tuple[int | None, str]:
    """Plain ``http.client`` GET -> ``(status, body_text)``, ``(None, "")`` on any failure.

    Same request shape as the Host Service's loopback probes
    (``wol_host_service._http_get_loopback``) so both sides ask the server the
    same question; *api_key* goes out as ``Authorization: Bearer <key>``. The
    ``Host`` header is therefore whatever *host* is — which is exactly what the
    DNS-rebinding guards of llama.cpp and Strata compare against their
    allow-list, and why a request by name and a request by IP can end
    differently (see the ``host_reject`` verdict).
    """
    try:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
        try:
            headers = {"Accept": accept}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            conn.request("GET", path, headers=headers)
            resp = conn.getresponse()
            status = resp.status
            body = resp.read(65_536)
        finally:
            conn.close()
        return status, body.decode("utf-8", errors="replace")
    except Exception:
        return None, ""


def _literal_address(host: str) -> str:
    """First numeric address *host* resolves to ("" = none / already numeric).

    Used to retry a rejected request by IP, which is what a name-bound server
    accepts; "" means there is nothing to retry with.
    """
    try:
        infos = socket.getaddrinfo(host, None, socket.AF_INET,
                                   socket.SOCK_STREAM)
    except OSError:
        return ""
    for info in infos:
        address = str(info[4][0] or "")
        if address and address != host:
            return address
    return ""


def _server_hint(status_body: str) -> str:
    """Tiny human hint about the server software from a ``/v1/models`` body.

    Only used to make the detail dialog readable ("llama.cpp", "openai");
    empty when nothing recognisable is there.
    """
    if not status_body:
        return ""
    if '"data"' in status_body and '"object"' in status_body:
        return "openai"
    if "<html" in status_body.lower()[:200]:
        return "html"
    return ""


#: ``/v1/models`` statuses that mean "this model serves right now" (host
#: protocol v11). Everything else is a model the server would still have to
#: load — and on a llama-swap-style server even a ``GET /metrics?model=<name>``
#: triggers exactly that, which a read-only reachability probe must never do.
_MODEL_STATES_RESIDENT = ("loaded", "sleeping")

#: How many resident models ``probe_endpoint`` may ask for a model-filtered
#: ``/metrics`` answer. Each attempt costs a full HTTP timeout on its own
#: connection and the ports of a device run one after another, so the cap keeps
#: a multi-model endpoint from stretching a device check by several seconds.
_METRICS_MODEL_ATTEMPTS = 3


def resident_models_from_body(body: str) -> list:
    """Model ids that serve right now from a ``/v1/models`` body ([] = none).

    Same residency rule as the Host Service: the entry's ``status`` is an
    object (``{"value": "loaded"}``) on llama-server and llama-swap-style
    builds, a plain string on some others, and **absent** on a plain
    single-model server — where what is listed is what is loaded.
    """
    if not body:
        return []
    try:
        payload = json.loads(body)
    except ValueError:
        return []
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        return []
    names: list = []
    for item in data:
        if not isinstance(item, dict):
            continue
        name = str(item.get("id") or item.get("name") or "").strip()
        if not name or name in names:
            continue
        status = item.get("status")
        if isinstance(status, dict):
            state = str(status.get("value", "")).strip().lower()
        else:
            state = str(status or "").strip().lower()
        if state and state not in _MODEL_STATES_RESIDENT:
            continue
        names.append(name)
    return names


def verdict_severity(verdict: str) -> int:
    return VERDICT_SEVERITY.get(str(verdict), 0)


def watch_signature(entries: "list | tuple | None") -> str:
    """Stable key of the ports a device watches ("" when it watches none).

    ``["llama-server.exe:8080", ":11434"]`` -> ``"8080,11434"``. A stored
    reachability result carries this, so a check from before a port edit is
    recognised as stale rather than painting a bolt for a port nobody watches.
    """
    ports = sorted({p for p in (watch_port(e) for e in (entries or ())) if p})
    return ",".join(str(p) for p in ports)


def resolve_host_facts(ip: str, username: str = "", password: str = "",
                       watch: "list | None" = None, api_key: str = "",
                       timeout: float = HOST_FACTS_TIMEOUT_S,
                       get_metrics=None) -> dict:
    """Ask the target's Host Service what *it* sees on the watched ports.

    ``get_metrics`` is injected (defaults to
    :func:`wol_app.host_service_client.get_metrics`) so no Qt and no LAN is
    needed in tests. Returns ``{"ok": bool, "ports": {"8080": {"running":
    bool, "api_port_open": bool}}}`` — ``ok`` is False when the Host Service
    did not answer at all, which is a fact in itself: without it a failed
    connect can only be called "unknown", never "blocked".

    A pre-v9 host answers without a ``processes`` block; that is treated like
    "did not answer" (``ok`` True, no port facts) because the caller then has
    nothing to distinguish "not started" from "blocked".
    """
    if get_metrics is None:
        from wol_app.host_service_client import get_metrics as _get_metrics

        get_metrics = _get_metrics
    try:
        ok, response = get_metrics(ip, username, password, timeout=timeout,
                                   watch=watch, api_key=api_key)
    except Exception:
        return {"ok": False, "ports": {}}
    if not ok or not isinstance(response, dict):
        return {"ok": False, "ports": {}}
    processes = response.get("processes")
    if not isinstance(processes, dict):
        return {"ok": True, "ports": {}}
    ports: dict = {}
    for entry in processes.values():
        if not isinstance(entry, dict):
            continue
        port = entry.get("api_port")
        if not isinstance(port, int):
            continue
        ports[str(port)] = {
            "running": bool(entry.get("running")),
            "api_port_open": bool(entry.get("api_port_open")),
        }
    return {"ok": True, "ports": ports}


def port_facts(host_facts: "dict | None", port: int) -> dict:
    """The reported facts of one watched port ({} = nothing reported)."""
    ports = (host_facts or {}).get("ports")
    if not isinstance(ports, dict):
        return {}
    facts = ports.get(str(port))
    return facts if isinstance(facts, dict) else {}


def verdict_for_connect_failure(host_facts: "dict | None",
                               facts: "dict | None") -> str:
    """What a TCP failure means, given what the target reports about itself.

    Three honest answers instead of one guess:

    * ``not_started`` — the target says the watched process is not running or
      the port is not listening *there*: nothing is wrong with the network.
    * ``blocked_net`` — it is listening there, but this machine could not open
      a socket: firewall, or a server bound to ``127.0.0.1`` only.
    * ``host_unknown`` — the Host Service did not answer, so the cause cannot
      be told apart. Reporting "blocked" here would be a guess.
    """
    if facts.get("api_port_open") or facts.get("running"):
        return VERDICT_NOT_REACHABLE
    if (host_facts or {}).get("ok"):
        return VERDICT_NOT_STARTED
    return VERDICT_HOST_UNKNOWN


def worst_verdict(verdicts: "list[str]") -> str:
    """Most severe verdict of several ports ("" when the list is empty)."""
    known = [v for v in verdicts if v in VERDICT_SEVERITY]
    if not known:
        return ""
    return max(known, key=verdict_severity)


def is_unreachable(verdict: str) -> bool:
    """True when *verdict* means "this machine could not reach the API"."""
    return str(verdict) in VERDICTS_UNREACHABLE


def probe_endpoint(host: str, port: int, api_key: str = "",
                   connect_timeout: float = CONNECT_TIMEOUT_S,
                   http_timeout: float = HTTP_TIMEOUT_S,
                   connect=tcp_connect, http_get=http_get,
                   host_facts: "dict | None" = None) -> dict:
    """Probe one inference API **from this machine**.

    Returns a small JSON-safe dict (no key material, only
    :func:`mask_key` output):

    ``tcp``     ``"ok"`` / ``"timeout"`` / ``"refused"`` / ``"unresolved"``
    ``status``  HTTP status of ``GET /v1/models`` (``None`` = no HTTP answer)
    ``key``     ``"ok"`` (200 with key) · ``"open"`` (200 without key) ·
                ``"rejected"`` (401 with key) · ``"missing"`` (401 without) ·
                ``"-"`` (never got that far)
    ``metrics`` ``"ok"`` · ``"unreadable"`` · ``"skipped"``
    ``verdict`` one of :data:`VERDICT_SEVERITY` keys
    ``host``    what the target reported about this port ({} = nothing)
    ``ms``      measured phases, so a 2000 ms TCP entry reads as a timeout
    ``server``  recognisable server kind ("" = unknown)

    *host_facts* is :func:`resolve_host_facts` output; it is what turns a
    silent port into either ``not_started`` (nothing listens there) or
    ``blocked_net`` (it listens there, but not for us).
    """
    out: dict = {"port": port, "tcp": "", "status": None, "key": "-",
                 "metrics": "skipped", "verdict": "", "ms": {}, "server": "",
                 "host": port_facts(host_facts, port)}
    if not host or not port:
        out["verdict"] = "unresolved"
        return out

    # 1 + 2 · address and port
    started = time.monotonic()
    out["tcp"] = connect(host, port, connect_timeout)
    out["ms"]["tcp"] = int((time.monotonic() - started) * 1000)
    if out["tcp"] == "unresolved":
        out["verdict"] = "unresolved"
        return out
    if out["tcp"] != "ok":
        # A silent port used to be called "blocked" straight away. Whether the
        # service even runs on the target decides between "not started" (amber,
        # nothing to unblock) and "not reachable over the network" (red).
        out["verdict"] = verdict_for_connect_failure(
            host_facts, out["host"])
        return out

    # 3 + 4 · OpenAI contract and the API key
    started = time.monotonic()
    status, body = http_get(host, port, "/v1/models", api_key, http_timeout)
    out["ms"]["http"] = int((time.monotonic() - started) * 1000)
    out["status"] = status
    out["server"] = _server_hint(body)
    if status is None:
        out["verdict"] = "not_api"
        return out
    if status == 401:
        out["key"] = "rejected" if api_key else "missing"
        out["verdict"] = "key_rejected" if api_key else "key_missing"
        return out
    if status == 403:
        # A 403 is not automatically a key problem: llama.cpp/llama-swap and
        # Strata answer 403 with "Host 'x' is not allowed (DNS rebinding
        # protection)" when the server refuses the *name* in the device entry
        # while the very same endpoint answers under its IP. Ask once more by
        # numeric address (its own ``Host`` header, which is what those guards
        # compare) — if that answers, the endpoint is healthy and only the name
        # is rejected: a different fault with a different remedy than "no API".
        address = _literal_address(host)
        if address:
            retry_status, retry_body = http_get(address, port, "/v1/models",
                                               api_key, http_timeout)
            if retry_status == 200:
                out["status"] = retry_status
                out["server"] = _server_hint(retry_body) or out["server"]
                out["verdict"] = "host_reject"
                out["address"] = address
                return out
        out["verdict"] = "not_api"
        return out
    if status != 200:
        out["verdict"] = "not_api"
        return out
    out["key"] = "ok" if api_key else "open"
    out["key_mask"] = mask_key(api_key)

    # 5 · activity measurability (the same /metrics the host reads)
    started = time.monotonic()
    metrics_status, _ = http_get(host, port, "/metrics", api_key, http_timeout,
                                 accept="text/plain, application/json")
    if metrics_status not in (None, 200):
        # A **multi-model** server (llama-swap, a llama.cpp model router,
        # Strata with several models) refuses the plain form with
        # 400 "model name is missing from the request" and serves only
        # GET /metrics?model=<name>. The model names came with the
        # /v1/models answer above; only resident ones are asked, because on
        # such a server a request for an unloaded model LOADS that model.
        # A port that never answered the plain form at all is not asked
        # either: that is a timeout, and every retry would pay it again.
        for name in resident_models_from_body(body)[:_METRICS_MODEL_ATTEMPTS]:
            metrics_status, _ = http_get(
                host, port, "/metrics?model=" + quote(name, safe=""), api_key,
                http_timeout, accept="text/plain, application/json")
            if metrics_status == 200:
                out["metrics_model"] = name
                break
    out["ms"]["metrics"] = int((time.monotonic() - started) * 1000)
    out["metrics"] = "ok" if metrics_status == 200 else "unreadable"
    out["verdict"] = "ok" if out["metrics"] == "ok" else "metrics_unreadable"
    if out["key"] == "open":
        # Reachable and unauthenticated: workable, but worth noting in the
        # report — an open API in the LAN is what "open_no_key" ranks for.
        out["verdict"] = "open_no_key"
    return out


def probe_device(device: dict, ports: "list[int]",
                 connect=tcp_connect, http_get=http_get,
                 host_facts: "dict | None" = None) -> dict:
    """Probe every watched port of *device* and summarise them.

    Returns ``{"verdict": <worst>, "ports": {"<port>": <probe result>},
    "host_ok": bool, "host": {"<port>": {...}}}`` — the shape
    :meth:`wol_app.config.ConfigManager.set_inference_check` stores.
    *host_facts* (:func:`resolve_host_facts` output) is passed through to every
    port; without it a connect failure can only ever be ``host_unknown``.
    """
    api_key = device.get("api_key", "")
    host = device.get("ip", "")
    ports = sorted({p for p in ports if p})
    results = {str(p): probe_endpoint(host, p, api_key, connect=connect,
                                      http_get=http_get,
                                      host_facts=host_facts) for p in ports}
    return {
        "verdict": worst_verdict([r["verdict"] for r in results.values()]),
        "ports": results,
        "host_ok": bool((host_facts or {}).get("ok")),
        "host": dict((host_facts or {}).get("ports") or {}),
    }
