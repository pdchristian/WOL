"""WOL Host Service - Linux service for remote control via TCP.

This service runs on the *target* Linux machine (Ubuntu port) and listens on
TCP port 8765. It is the Linux counterpart of the Windows
``WOL/wol_host_service.py`` and speaks the exact same single-line JSON
protocol (protocol version 2), so Windows clients, the Ubuntu port and the
Android client (WOL-Android) can all talk to it unchanged:

    {"command": "shutdown" | "reboot" | "status" | "metrics" | "run_batch",
     "username": "...", "password": "..."}

and answers with a single-line JSON response:

    {"status": "ok" | "error", "message": "..."}   (plus command-specific fields)

Authentication: the supplied system credentials are validated through PAM
(``pamela``, service ``login``) - the Linux equivalent of the Windows
``LogonUserW`` path. The macOS variant reuses this core: /etc/pam.d/login
there routes to ``pam_opendirectory``, so the same code authenticates local
and directory accounts. A username of the form ``DOMAIN\\User`` is reduced
to the user part before authentication.

Commands (identical to the Windows service):
    status    - no authentication required, answers ``{"status": "ok", ...}``
                plus the protocol v8 ``os`` field (see :func:`os_id`)
    metrics   - authenticated; answers with CPU/RAM/GPU/VRAM metrics
                (``cpu``, ``ram_used``/``ram_total``, ``gpu``,
                ``vram_used``/``vram_total``, ``gpu_name``, ``hostname``,
                ``os``, ``uptime``, ``protocol``). GPU fields are ``null`` when no
                NVIDIA GPU/``nvidia-smi`` is available.
    run_batch - authenticated AND gated: executes a bash script
                (``script`` field, ``timeout`` optional) and answers with
                ``exit_code``/``stdout``/``stderr``/``duration_ms``.
                Disabled by default - enable per machine with
                ``--enable-batch`` (the service runs as root, so executing
                arbitrary scripts is a powerful operation).
    shutdown  - shut the machine down immediately (``systemctl poweroff``)
    reboot    - reboot the machine immediately (``systemctl reboot``)

CLI usage (run with sudo for install/uninstall/start/stop):

    wol_host_service.py --install        Install systemd unit + firewall rule
    wol_host_service.py --uninstall      Remove firewall rule + systemd unit
    wol_host_service.py --start          Start the service
    wol_host_service.py --stop           Stop the service
    wol_host_service.py --status         Show service status
    wol_host_service.py --enable-batch   Allow run_batch on this machine
    wol_host_service.py --disable-batch  Forbid run_batch (default)
    wol_host_service.py --require-replay Require ts/nonce on privileged commands
    wol_host_service.py --replay-optional Accept legacy requests without ts/nonce
    wol_host_service.py --network-gate on|off  Public-network gate (default on)
    wol_host_service.py --allow-public on|off  Privileged commands on public networks
    wol_host_service.py --run            Run in the foreground (debugging)
    wol_host_service.py --port N         Port override for --run (default 8765)

Note: ``--enable-batch`` must be run as the same user that runs the service
(root under systemd), because the opt-in is stored in the service config
directory (see ``_LOG_DIR`` below).
"""

import http.client
import json
import math
import os
import re
import shlex
import shutil
import socket
import socketserver
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import uuid
from concurrent.futures import ThreadPoolExecutor

SERVICE_NAME = "wol-host-service"
SERVICE_DISPLAY_NAME = "WOL Host Service"
SERVICE_DESCRIPTION = (
    "Accepts remote shutdown/reboot commands from the Wake-on-LAN Manager "
    "over TCP port 8765 (JSON protocol, PAM credential authentication)."
)
FIREWALL_RULE_NAME = "WOL Host Service"
DEFAULT_PORT = 8765
# One JSON line per request. Sized for a whole "set_devices" push (a full
# device list including batches — same ceiling as the client's device wire).
MAX_REQUEST_BYTES = 4_194_304

# Protocol version reported in the "metrics" response so the client can
# detect a host service that is too old for the dashboard features.
# v3 added the optional "watch" field on "metrics" (response: "processes").
# v4 adds "models" per watch entry with an open API port (llama-server
#    GET /v1/models -> the model names currently resident on the server).
# v5 adds "model_metrics" per watch entry: prompt/generation throughput in
#    tokens/s per model (llama.cpp GET /metrics?model=<name> -> the
#    llamacpp:prompt_tokens_seconds / llamacpp:predicted_tokens_seconds
#    Prometheus gauges).
# v6 adds optional anti-replay fields on the privileged commands
#    (shutdown/reboot/run_batch): "ts" (Unix seconds) + "nonce" (random
#    string). The service rejects stale timestamps and reused nonces; with
#    require_replay enabled (service.json) unsigned requests are refused.
# v7 makes the watch entry port-driven: ":8080"/"8080" (no process name)
#    watches just the API, and the port is probed even when no process
#    name matched. Open ports additionally report "api_up" (the OpenAI
#    /v1/models call answered), "api_kind" ("llama.cpp"/"openai"/"unknown"),
#    "api_features" (which endpoints answered: models/health/props/metrics)
#    and "api_info" (server build, context size, slots, queue, state).
#    Non-llama servers whose /metrics answers JSON (e.g. Strata) get their
#    throughput mapped onto the same "model_metrics" keys.
# v8 reports the host platform in "os" - on the unauthenticated "status"
#    response and on "metrics". Values: "windows", "macos", or the Linux
#    distribution id ("ubuntu", "debian", ...; "linux" when not readable).
# v9 adds "requests_active" per watch entry with an open API port: how many
#    inference requests the server is processing RIGHT NOW (llama.cpp
#    Prometheus gauges llamacpp:requests_processing + requests_deferred;
#    JSON servers such as Strata map live.state/live.queued/live.tok_s onto
#    1/0). Unlike the latched throughput gauges this is a fresh reading -
#    the device-list inference badge relies on it.
# v10 adds the optional "api_key" field on "metrics": the key the inference
#    API on a watched port expects. The service presents it as
#    "Authorization: Bearer <key>" on every loopback probe (/v1/models,
#    /health, /props, /metrics). Servers started with an API key
#    (llama-server --api-key, Strata API_KEY) answer 401 without it, which
#    left the dashboard unable to measure activity.
# v11 adds "model_states" per watch entry with an open API port: the
#    residency state of every model the server lists on GET /v1/models
#    ("loaded"/"sleeping"/"unloaded"). A llama-swap/Strata server keeps
#    listing a model after unloading it, which left the dashboard with no
#    model line at all ("models" only carries the resident ones). The field
#    is sent only when it says more than "models" (i.e. a listed model is
#    not resident), so old clients and old hosts behave exactly as before.
# v12 adds the authenticated, network-gated "get_devices" command for the
#    "Load from Host" merge: it returns the configured user's WOL Manager
#    device list (name/mac/ip/username/enabled/shutdown_method/rdp_auth_level/
#    rustdesk_id/os/watch_processes/batches) with the same public shape an
#    export file has. Passwords, dashboard API keys and the internal device
#    id are NEVER transmitted — their master key is machine-local, so a
#    cross-host import can't decrypt them anyway. Answers "error"/"no_config"
#    when that user has no config on this host.
# v13 adds the authenticated, network-gated, replay-protected "set_devices"
#    command for the "Push to Host" feature: the caller offers its own
#    device list (same public shape as get_devices returns) and the service
#    MERGES it into the authenticated user's local config — match by
#    normalised MAC, then IP, then exact name; add/update only, never
#    delete; incoming "password"/"api_key"/"id" fields are dropped, so the
#    target always keeps its own secrets. Options: "include_batches" and
#    "include_platform_watch". Answers new/updated/unchanged/invalid counts.
PROTOCOL_VERSION = 13

# Platform shutdown/reboot commands used by the TCP handler. The macOS
# variant (wol_host_service_macos.py) reuses this module as its core and
# overrides these before serving; the Linux default stays systemctl.
SHUTDOWN_CMD = ["systemctl", "poweroff"]
REBOOT_CMD = ["systemctl", "reboot"]

# Max number of entries in a "watch" list (client configures e.g.
# ["llama-server", "ollama:11434"] - keep the loop bounded).
WATCH_MAX_ENTRIES = 8
# Max characters of the optional "api_key" (v10) accepted from the client.
# Anything longer or containing control characters is ignored, so a hostile
# or malformed request can never inject into the Authorization header.
WATCH_API_KEY_MAX_CHARS = 128
# Seconds for the loopback connect() of the API-port check.
WATCH_PORT_TIMEOUT_S = 0.25
# Seconds for the HTTP GET of the llama-server model list.
WATCH_MODELS_TIMEOUT_S = 0.6
# Seconds for the HTTP GET of ``/metrics``. Building that body is the one
# expensive endpoint on the server side (llama.cpp reads its Prometheus
# gauges, Strata samples every GPU plus psutil), so it needs clearly more
# time than the cheap /v1/models, /health and /props probes. With the
# 0.6 s model timeout a slow /metrics timed out while /v1/models answered
# fine, which left the device list on the amber "activity not measurable"
# bolt although the server was perfectly readable.
WATCH_METRICS_TIMEOUT_S = 2.0
# Max model names surfaced per watch entry.
WATCH_MAX_MODELS = 16
# Seconds an API capability probe result (kind/features/info) is cached per
# port. The identity of a server never changes while it runs, so the
# /health + /props probes run at most every WATCH_PROBE_TTL_S seconds even
# though the dashboard polls every 2-3 s.
WATCH_PROBE_TTL_S = 10.0

# File extensions stripped from model file names for display. ONLY these -
# never a blind splitext(): model ids like "Qwen3.8-Flash-256k-62" contain
# dots that belong to the name (splitext would truncate to "Qwen3").
MODEL_FILE_EXTS = (".gguf", ".ggml", ".safetensors", ".bin", ".pt")

# Limits for run_batch (the service runs as root - keep these strict).
MAX_SCRIPT_CHARS = 32_000
BATCH_TIMEOUT_DEFAULT = 120
BATCH_TIMEOUT_MIN = 5
BATCH_TIMEOUT_MAX = 3600
MAX_BATCH_OUTPUT_CHARS = 64_000

# Seconds a collected GPU sample is reused (nvidia-smi costs ~50-300 ms and
# would otherwise be spawned on every dashboard poll).
GPU_CACHE_SECONDS = 1.5

# PAM service name used for credential validation (present on every PAM
# distribution, same policy set as interactive logins).
PAM_SERVICE = "login"

# --- Service diagnostics logging -------------------------------------------
#
# When started by systemd, stdout/stderr go to the journal; we still keep a
# plain log file (like the Windows service under %ProgramData%) so problems
# are visible even when the journal is not accessible. Root uses
# /var/log/wol-host-service, unprivileged runs fall back to
# ~/.local/share/wol-host-service. The env override is mainly for testing.

if hasattr(os, "geteuid") and os.geteuid() == 0:
    _DEFAULT_DIR = "/var/log/wol-host-service"
else:
    _DEFAULT_DIR = os.path.join(
        os.path.expanduser("~"), ".local", "share", "wol-host-service"
)

_LOG_DIR = os.environ.get("WOL_HOST_SERVICE_DIR", _DEFAULT_DIR)
_LOG_FILE = os.path.join(_LOG_DIR, "wol_host_service.log")

# Persisted service settings (batch opt-in), see "Service configuration".
_CONFIG_FILE = os.path.join(_LOG_DIR, "service.json")

SYSTEMD_UNIT_PATH = f"/etc/systemd/system/{SERVICE_NAME}.service"


def _log(message: str) -> None:
    """Append a timestamped line to the service log file (best effort)."""
    try:
        os.makedirs(_LOG_DIR, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(_LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] {message}\n")
    except Exception:
        pass


def _log_exception(context: str) -> None:
    """Record the current exception to the log file."""
    tb = traceback.format_exc()
    _log(f"EXCEPTION in {context}:\n{tb}")


# --- Credential validation (PAM via pamela) ---

_PAM_LOCK = threading.Lock()


def validate_credentials(username: str, password: str) -> bool:
    """Validate Linux system credentials through PAM.

    Accepts ``User`` or ``DOMAIN\\User`` (the domain part is dropped - PAM
    authenticates local accounts). Returns True only when both PAM
    authentication and account management succeed. A missing/broken
    ``pamela`` module is treated as an authentication failure.
    """
    if not username or not password:
        return False

    candidates = [username]
    if "\\" in username:
        # "DOMAIN\User" -> try the bare local user name as well.
        _, user = username.split("\\", 1)
        if user:
            candidates.append(user)

    try:
        import pamela
    except Exception as e:  # pragma: no cover - depends on system libs
        _log(f"validate_credentials: pamela unavailable: {e}")
        return False

    for candidate in candidates:
        try:
            # PAM modules are not guaranteed to be thread-safe - serialise.
            with _PAM_LOCK:
                _pam_authenticate(pamela, candidate, password)
            return True
        except Exception as e:
            _log(f"validate_credentials: PAM rejected {candidate!r}: {e}")
    return False


def _pam_authenticate(pamela, username: str, password: str) -> None:
    """Run PAM authentication + account management, tolerant of pamela 1.0.

    ``pamela`` >= 1.2 accepts ``check=True`` (runs ``pam_acct_mgmt`` so
    disabled/expired accounts are rejected). The Debian package
    (``python3-pamela`` 1.0.x) has no such keyword, so on a matching
    ``TypeError`` we retry without it (authentication only). Any other error
    - including the PAMError raised on a rejected password - propagates to
    the caller, which treats it as an authentication failure.
    """
    try:
        pamela.authenticate(username, password, service=PAM_SERVICE, check=True)
    except TypeError as te:
        # Only fall back for the missing-keyword case, never mask real errors.
        if "check" not in str(te):
            raise
        pamela.authenticate(username, password, service=PAM_SERVICE)


# --- Service configuration (feature gating) ---
#
# run_batch executes arbitrary scripts as root and is therefore disabled by
# default. --enable-batch/--disable-batch persist the opt-in in a small JSON
# file next to the service log (see _CONFIG_FILE); the running service
# re-reads it on every request (cheap, takes effect without a restart).

_CONFIG_LOCK = threading.Lock()


def _read_config() -> dict:
    try:
        with open(_CONFIG_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _write_config(patch: dict) -> bool:
    """Merge *patch* into the service config file (best effort)."""
    try:
        os.makedirs(_LOG_DIR, exist_ok=True)
        with _CONFIG_LOCK:
            data = _read_config()
            data.update(patch)
            with open(_CONFIG_FILE, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
        return True
    except OSError:
        return False


def is_batch_allowed() -> bool:
    """True when run_batch was explicitly enabled on this machine."""
    with _CONFIG_LOCK:
        return bool(_read_config().get("allow_batch", False))


def set_batch_allowed(allowed: bool) -> bool:
    return _write_config({"allow_batch": bool(allowed)})


# --- Auth throttling (brute-force protection) + auth audit log ---
#
# validate_credentials() checks real OS accounts via PAM, so unlimited
# attempts from the LAN are a brute-force risk. Failed attempts are counted
# per (client IP, username) with an exponential lockout; every auth failure
# and every accepted privileged command goes to the service log (audit
# trail - passwords are NEVER logged). Metrics polls are not audit-logged
# (they would flood the log on a dashboard refresh every few seconds).

AUTH_MAX_ATTEMPTS = 5            # failures per window before the lockout starts
AUTH_WINDOW_SECONDS = 900        # failures older than this are forgotten
AUTH_LOCKOUT_BASE_SECONDS = 60   # first lockout, doubles with every extra failure
AUTH_LOCKOUT_MAX_SECONDS = 3600  # cap for the exponential backoff

_auth_lock = threading.Lock()
_auth_failures: dict[tuple[str, str], list[float]] = {}


def _auth_audit(message: str) -> None:
    """Append an AUTH audit line to the service log (never contains secrets)."""
    _log(f"AUTH {message}")


def auth_reset_state() -> None:
    """Drop all throttling and replay state (tests / service start)."""
    with _auth_lock:
        _auth_failures.clear()
    replay_reset_state()


def auth_max_attempts() -> int:
    """Configurable failure threshold (``auth_max_attempts`` in service.json)."""
    try:
        value = int(_read_config().get("auth_max_attempts", AUTH_MAX_ATTEMPTS))
        return max(1, value)
    except (TypeError, ValueError):
        return AUTH_MAX_ATTEMPTS


def auth_check_allowed(client_ip: str, username: str) -> tuple[bool, int]:
    """Whether *username* from *client_ip* may attempt authentication now.

    Returns ``(allowed, retry_after_seconds)``. After the threshold of
    failures within the window is exceeded, the pair is locked out for an
    exponentially growing period (60 s, 120 s, ... capped at 1 h). When a
    lockout expires, exactly one probe attempt passes; a further failure
    re-locks immediately with the next (doubled) period.
    """
    key = (client_ip or "", username or "")
    now = time.monotonic()
    with _auth_lock:
        fails = _auth_failures.get(key)
        if not fails:
            return True, 0
        fails = [t for t in fails if now - t < AUTH_WINDOW_SECONDS]
        if not fails:
            _auth_failures.pop(key, None)
            return True, 0
        _auth_failures[key] = fails
        if len(fails) < auth_max_attempts():
            return True, 0
        excess = len(fails) - auth_max_attempts()
        lockout = min(
            AUTH_LOCKOUT_BASE_SECONDS * (2 ** excess), AUTH_LOCKOUT_MAX_SECONDS
        )
        elapsed = now - fails[-1]
        if elapsed >= lockout:
            return True, 0
        return False, int(lockout - elapsed) + 1


def auth_record_failure(client_ip: str, username: str) -> None:
    with _auth_lock:
        _auth_failures.setdefault((client_ip or "", username or ""), []).append(
            time.monotonic()
        )


def auth_record_success(client_ip: str, username: str) -> None:
    with _auth_lock:
        _auth_failures.pop((client_ip or "", username or ""), None)


# --- Replay protection (timestamp + nonce) --------------------------------
#
# Every request carries credentials, so a captured request can be replayed
# verbatim by anyone able to observe the (unencrypted) LAN traffic - the
# service cannot tell a replay from the original. For the privileged,
# one-shot commands (shutdown / reboot / run_batch / set_devices) the
# client therefore adds:
#
#   ts    - Unix timestamp (seconds, UTC) at the moment of sending
#   nonce - a fresh random value, unique per request
#
# The service rejects a request whose timestamp is too far from its own
# clock (bounds the replay window) or whose nonce it has already seen
# (kills replays inside that window).
#
# "metrics" is deliberately NOT covered: it is read-only, has no one-shot
# side effect, and a dashboard polls it every few seconds - replaying it
# gains an attacker nothing while a per-poll nonce would only grow state.
#
# Rollout: with require_replay off (the default) unsigned requests are still
# accepted, so an older client keeps working against a newer service. Turn
# the requirement on with --require-replay once every client is updated.

REPLAY_PROTECTED_COMMANDS = ("shutdown", "reboot", "run_batch", "set_devices")
REPLAY_MAX_SKEW_SECONDS = 120   # max |service clock - request ts|
NONCE_TTL_SECONDS = 300         # a nonce stays known for >= the skew window
NONCE_CACHE_MAX = 4096

_nonce_lock = threading.Lock()
_seen_nonces: dict[str, float] = {}


def replay_reset_state() -> None:
    """Forget all known nonces (used by tests and on service start)."""
    with _nonce_lock:
        _seen_nonces.clear()


def require_replay() -> bool:
    """True when privileged commands must carry ts + nonce.

    Configured via ``"require_replay"`` in service.json (default False so a
    service update never breaks an older client).
    """
    return bool(_read_config().get("require_replay", False))


def set_require_replay(enabled: bool) -> bool:
    return _write_config({"require_replay": bool(enabled)})


def _nonce_known(nonce: str) -> bool:
    """True when *nonce* was already used; otherwise record it."""
    now = time.monotonic()
    with _nonce_lock:
        if len(_seen_nonces) > NONCE_CACHE_MAX:
            for stale in [k for k, exp in _seen_nonces.items() if exp <= now]:
                _seen_nonces.pop(stale, None)
            if len(_seen_nonces) > NONCE_CACHE_MAX:
                # Still full of live nonces - drop the oldest quarter.
                for stale, _exp in sorted(_seen_nonces.items(),
                                          key=lambda kv: kv[1],
                                          )[: NONCE_CACHE_MAX // 4]:
                    _seen_nonces.pop(stale, None)
        if nonce in _seen_nonces:
            return True
        _seen_nonces[nonce] = now + NONCE_TTL_SECONDS
        return False


def replay_check(request: dict, command: str) -> str | None:
    """Validate the anti-replay fields of *request*.

    Returns an error message when the request must be rejected, or ``None``
    when it may proceed. The nonce is only registered on success, so a
    request that later fails authentication does not burn its nonce.
    Commands outside :data:`REPLAY_PROTECTED_COMMANDS` are never checked.
    """
    if command not in REPLAY_PROTECTED_COMMANDS:
        return None

    ts = request.get("ts")
    nonce = request.get("nonce")
    has_ts = isinstance(ts, (int, float)) and not isinstance(ts, bool)
    has_nonce = isinstance(nonce, str) and bool(nonce.strip())

    if not has_ts and not has_nonce:
        if require_replay():
            return ("Missing replay protection (ts/nonce): update the "
                    "Wake-on-LAN Manager client")
        return None  # legacy client, replay protection not enforced yet
    if not has_ts:
        return "Invalid request timestamp (ts)"
    if not has_nonce:
        return "Invalid request nonce"
    if abs(time.time() - float(ts)) > REPLAY_MAX_SKEW_SECONDS:
        return f"Request timestamp out of range (>{REPLAY_MAX_SKEW_SECONDS}s skew)"
    if len(nonce) > 64:
        return "Invalid request nonce"
    if _nonce_known(nonce):
        return "Replay detected (nonce already used)"
    return None


# --- Network-profile gate (public networks are read-only) -----------------
#
# On a public network (firewalld zone "public" - hotel/conference Wi-Fi,
# ...) the machine may be reachable from strangers, so the privileged
# one-shot commands (shutdown / reboot / run_batch) are refused even with
# valid credentials - defense in depth. status/metrics stay available.
#
# Controlled on the host:
#   --network-gate on|off    enable/disable the check (default on)
#   --allow-public on|off    permit privileged commands despite "public"
# Detection failures (no firewalld, unknown zone) do NOT block - only an
# explicitly public zone does.

NETWORK_GATE_COMMANDS = ("shutdown", "reboot", "run_batch", "get_devices",
                         "set_devices")
NETWORK_GATE_CACHE_SECONDS = 10.0

CATEGORY_PUBLIC = 0
CATEGORY_PRIVATE = 1
CATEGORY_UNKNOWN = -1

_net_cache: tuple[float, int] = (0.0, CATEGORY_UNKNOWN)
_net_cache_lock = threading.Lock()


def network_gate_enabled() -> bool:
    """True when the public-network gate is active (default on)."""
    return bool(_read_config().get("network_gate", True))


def set_network_gate(enabled: bool) -> bool:
    return _write_config({"network_gate": bool(enabled)})


def allow_in_public_network() -> bool:
    """Per-machine override: privileged commands despite a public zone."""
    return bool(_read_config().get("allow_in_public_network", False))


def set_allow_in_public(allowed: bool) -> bool:
    return _write_config({"allow_in_public_network": bool(allowed)})


def _network_category() -> int:
    """Network category from firewalld's active zones (cached, best effort).

    All active zones "public" -> PUBLIC; any other (trusted) zone ->
    PRIVATE; firewalld absent/inactive -> UNKNOWN (never blocks).
    """
    global _net_cache
    now = time.monotonic()
    with _net_cache_lock:
        if now - _net_cache[0] < NETWORK_GATE_CACHE_SECONDS:
            return _net_cache[1]
        category = CATEGORY_UNKNOWN
        try:
            state = subprocess.run(
                ["firewall-cmd", "--state"],
                capture_output=True, text=True, timeout=3,
            )
            if state.returncode == 0 and state.stdout.strip() == "running":
                zones = subprocess.run(
                    ["firewall-cmd", "--active-zones"],
                    capture_output=True, text=True, timeout=3,
                )
                parts = zones.stdout.replace("active zones:", " ").split()
                if parts:
                    if all(p.strip().lower() == "public" for p in parts):
                        category = CATEGORY_PUBLIC
                    else:
                        category = CATEGORY_PRIVATE
        except (OSError, subprocess.SubprocessError):
            category = CATEGORY_UNKNOWN
        _net_cache = (now, category)
        return category


def network_gate_check(command: str) -> str | None:
    """Reject privileged commands while the host sits on a PUBLIC zone.

    Returns an error message to respond with, or ``None`` when the command
    may proceed. Only an explicitly public zone blocks; unknown/undetectable
    profiles never do (availability over paranoia).
    """
    if command not in NETWORK_GATE_COMMANDS:
        return None
    if not network_gate_enabled() or allow_in_public_network():
        return None
    if _network_category() == CATEGORY_PUBLIC:
        return ("Blocked: host is connected to a public network "
                "(enable on the host with --allow-public on)")
    return None


# --- Metrics collection (psutil + nvidia-smi) ---

_gpu_cache: tuple[float, dict] = (0.0, {})
_gpu_cache_lock = threading.Lock()
_cpu_primed = False


def _query_nvidia_smi() -> dict:
    """Query GPU utilization/VRAM via nvidia-smi (aggregated over all GPUs).

    Returns ``{"gpu": float|None, "vram_used": int|None,
    "vram_total": int|None, "gpu_name": str|None}`` with VRAM in bytes.
    All values are None when nvidia-smi is unavailable (no NVIDIA GPU or
    missing driver).
    """
    empty = {"gpu": None, "vram_used": None, "vram_total": None, "gpu_name": None}
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu,memory.used,memory.total,name",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True, timeout=3,
        )
        if result.returncode != 0:
            return empty
    except (OSError, subprocess.TimeoutExpired):
        return empty

    utils: list[float] = []
    vram_used = 0
    vram_total = 0
    names: list[str] = []
    for line in result.stdout.decode("utf-8", errors="replace").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 4:
            continue
        try:
            utils.append(float(parts[0]))
            vram_used += int(float(parts[1])) * 1024 * 1024  # MiB -> bytes
            vram_total += int(float(parts[2])) * 1024 * 1024
        except ValueError:
            continue  # e.g. "[N/A]" on some drivers
        names.append(parts[3])

    if not utils or vram_total <= 0:
        return empty
    return {
        "gpu": round(sum(utils) / len(utils), 1),
        "vram_used": vram_used,
        "vram_total": vram_total,
        "gpu_name": ", ".join(names) if names else None,
    }


def _gpu_metrics_cached() -> dict:
    """GPU metrics with a short cache (see GPU_CACHE_SECONDS)."""
    global _gpu_cache
    now = time.monotonic()
    with _gpu_cache_lock:
        if now - _gpu_cache[0] < GPU_CACHE_SECONDS:
            return _gpu_cache[1]
        data = _query_nvidia_smi()
        # Replace the tuple as a whole (atomic rebinding for readers).
        _gpu_cache = (now, data)
        return data


# --- Watched processes (shared, platform-neutral via psutil) ---------------
#
# The client sends an optional "watch" list with the "metrics" command; each
# entry is "name" or "name:port" (the port turns the check into "running AND
# API reachable" - a llama-server that exists but does not answer yet shows
# as "starting" on the dashboard). Answers are keyed by the original entry
# string. Process objects are cached per PID so psutil's cpu_percent() has a
# sample window on every poll.

_WATCH_PROCS: dict[int, "object"] = {}
_WATCH_PROCS_LOCK = threading.Lock()


def _parse_watch_entry(entry: str) -> tuple[str, int | None]:
    """``"llama-server:8080"`` -> ``("llama-server", 8080)``.

    Port-only entries (protocol v7) carry no process name: ``":8080"`` and
    a bare ``"8080"`` both parse to ``("", 8080)`` - the dashboard then
    watches just the API on that port, whatever software serves it. A bare
    number is treated as a port, not as a process name.
    """
    name = str(entry).strip()
    if not name:
        return "", None
    base, sep, port_str = name.rpartition(":")
    if sep and port_str.isdigit():
        port = int(port_str)
        if 1 <= port <= 65535:
            return base, port
    if name.isdigit():
        port = int(name)
        if 1 <= port <= 65535:
            return "", port
    return name, None


def _check_port_loopback(port: int) -> bool:
    """True when a TCP connect to 127.0.0.1:*port* succeeds quickly."""
    try:
        with socket.create_connection(("127.0.0.1", port),
                                      timeout=WATCH_PORT_TIMEOUT_S):
            return True
    except OSError:
        return False


def _sanitize_api_key(raw: object) -> str:
    """Normalise the optional ``api_key`` request field (protocol v10).

    The value ends up in an ``Authorization`` header of the loopback probes,
    so it must be printable ASCII and bounded: control characters (CR/LF
    included) would allow header injection, so such values are dropped
    entirely rather than truncated.
    """
    if not isinstance(raw, str):
        return ""
    key = raw.strip()
    if not key or len(key) > WATCH_API_KEY_MAX_CHARS:
        return ""
    if any(ord(c) < 32 or ord(c) > 126 for c in key):
        return ""
    return key


def _http_get_loopback(port: int, path: str, accept: str,
                       max_bytes: int = 262_144,
                       api_key: str = "",
                       timeout: "float | None" = None) -> tuple[int | None, str]:
    """Plain ``http.client`` GET on loopback -> ``(status, body_text)``.

    Any failure (refused, timeout, read error) degrades to ``(None, "")``
    so every watch probe can treat "not there" uniformly. *api_key*
    (protocol v10) is sent as ``Authorization: Bearer <key>`` — required by
    inference servers started with an API key, which otherwise answer 401
    to every probe. *timeout* overrides the socket timeout; the
    ``/metrics`` probes pass :data:`WATCH_METRICS_TIMEOUT_S` because that
    body is built server-side, the cheap probes keep the default.
    """
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port,
                                          timeout=timeout
                                          or WATCH_MODELS_TIMEOUT_S)
        try:
            headers = {"Accept": accept}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            conn.request("GET", path, headers=headers)
            resp = conn.getresponse()
            status = resp.status
            body = resp.read(max_bytes)
        finally:
            conn.close()
        return status, body.decode("utf-8", errors="replace")
    except Exception:
        return None, ""


def _model_display_name(raw: str) -> str:
    """File name of a model path/id for display, dots preserved.

    Takes the last path segment (``/`` or ``\\``) and strips only a known
    model file extension. A blind ``os.path.splitext`` is NOT used: model
    names such as ``Qwen3.8-Flash-256k-62`` contain dots that belong to the
    name and would be truncated to ``Qwen3``.
    """
    name = str(raw or "").replace("\\", "/").rstrip("/").rpartition("/")[2]
    lower = name.lower()
    for ext in MODEL_FILE_EXTS:
        if lower.endswith(ext):
            name = name[: -len(ext)]
            break
    return name.strip()[:64]


# Statuses that mean "the model is resident and answers right now".
# llama-swap keeps an idle model in RAM ("sleeping"); everything else the
# server lists is a model it would still have to load.
_MODEL_STATES_RESIDENT = ("loaded", "sleeping")


def _model_state_of(item: dict) -> str:
    """Normalised residency state of one ``/v1/models`` entry (v11).

    ``status`` is an object (``{"value": "loaded", ...}``) on llama-server
    and llama-swap-style builds, a plain string on some others. Returns
    ``"loaded"``/``"sleeping"`` unchanged, ``"unloaded"`` for any other
    status (llama-swap's ``not_loaded``, llama.cpp router states such as
    ``no_empty_slots`` - the model is listed but not serving), and
    ``"loaded"`` when the field is missing: the plain single-model
    ``/v1/models`` route (llama.cpp without the model router, forks such as
    Aleph-Alpha's Kolibri build) lists only what is actually loaded, so an
    absent state means resident rather than unknown.
    """
    status = item.get("status")
    if status is None:
        return "loaded"
    if isinstance(status, dict):
        state = str(status.get("value", "")).strip().lower()
    else:
        state = str(status or "").strip().lower()
    if not state:
        return "loaded"
    return state if state in _MODEL_STATES_RESIDENT else "unloaded"


def _models_from_api_json(payload: dict) -> tuple[list, dict]:
    """Model names from a llama-server ``/v1/models`` body.

    Returns ``(resident_names, states)``:

    * ``resident_names`` - the models that serve right now (status
      ``loaded``/``sleeping``); this is exactly the v4..v10 ``"models"``
      list, so older dashboards see the same strings as before.
    * ``states`` (v11) - ``{display_name: "loaded"|"sleeping"|"unloaded"}``
      for EVERY model the server listed. A llama-swap/Strata server keeps
      listing a model after unloading it, and the dashboard names it
      "(entladen)" instead of showing nothing.

    The display name is the ``alias`` when the server was started with one,
    else the ``id`` file stem (dots preserved). Both results are
    de-duplicated and capped at ``WATCH_MAX_MODELS``; never raises on
    malformed input.
    """
    data = payload.get("data")
    if not isinstance(data, list):
        return [], {}
    names: list = []
    states: dict = {}
    for item in data:
        if not isinstance(item, dict):
            continue
        name = _model_display_name(
            str(item.get("alias") or "").strip()
            or str(item.get("id") or ""))
        if not name or name in states:
            continue
        state = _model_state_of(item)
        states[name] = state
        if state in _MODEL_STATES_RESIDENT:
            names.append(name)
        if len(states) >= WATCH_MAX_MODELS:
            break
    return names, states


def _fetch_models_and_up(port: int,
                         api_key: str = "") -> tuple[list, dict, bool]:
    """``GET http://127.0.0.1:port/v1/models`` -> ``(names, states, api_up)``.

    ``api_up`` is True when the endpoint answered 200 with a JSON object -
    the OpenAI-compatible contract holds, whatever software serves the port
    (llama.cpp, Strata, vLLM, Ollama, llama-swap ...). The model list is
    split into resident names and the full state map (see
    :func:`_models_from_api_json`); any failure degrades to
    ``([], {}, False)`` so the dashboard falls back to the command-line
    model name.
    """
    status, text = _http_get_loopback(port, "/v1/models",
                                      "application/json", api_key=api_key)
    if status != 200:
        return [], {}, False
    try:
        payload = json.loads(text)
    except ValueError:
        return [], {}, False
    if not isinstance(payload, dict):
        return [], {}, False
    names, states = _models_from_api_json(payload)
    return names, states, True


def _fetch_loaded_models(port: int, api_key: str = "") -> list:
    """Loaded model names only (kept for back-compat with the v4 tests)."""
    return _fetch_models_and_up(port, api_key)[0]


# Prometheus gauge lines of the llama.cpp /metrics endpoint. Body is plain
# text ("# HELP ...\n# TYPE ...\nllamacpp:prompt_tokens_seconds 261.15\n");
# an optional label set ("{...}") is tolerated. Values may use exponent
# notation and the specials NaN/Inf appear until the server has answered a
# request - those are treated as "not measurable".
_PROMPT_TPS_RE = re.compile(
    r"^llamacpp:prompt_tokens_seconds(?:\s*\{[^}]*\})?\s+"
    r"([-+0-9.eE]+|NaN|[+-]Inf)\s*$", re.MULTILINE)
_PREDICTED_TPS_RE = re.compile(
    r"^llamacpp:predicted_tokens_seconds(?:\s*\{[^}]*\})?\s+"
    r"([-+0-9.eE]+|NaN|[+-]Inf)\s*$", re.MULTILINE)
# Cumulative token counters - "Total Tokens" is their sum: every processed
# prompt token plus every decoded token. Both grow monotonically while the
# server runs (reset only on restart), unlike the throughput gauges.
_PROMPT_TOKENS_TOTAL_RE = re.compile(
    r"^llamacpp:prompt_tokens_total(?:\s*\{[^}]*\})?\s+"
    r"([-+0-9.eE]+|NaN|[+-]Inf)\s*$", re.MULTILINE)
# llama.cpp calls the generated-token counter tokens_predicted_total;
# n_decode_total (the fallback for older releases) counts llama_decode()
# CALLS instead, so it badly under-counts a busy server.
_PREDICTED_TOKENS_TOTAL_RE = re.compile(
    r"^llamacpp:tokens_predicted_total(?:\s*\{[^}]*\})?\s+"
    r"([-+0-9.eE]+|NaN|[+-]Inf)\s*$", re.MULTILINE)
# Inference seconds spent on those tokens (llama.cpp b102+). Paired with the
# token counters above they give a throughput llama.cpp's own gauges often
# cannot: every /metrics scrape starts a fresh gauge bucket, and a request
# only contributes its tokens when it FINISHES - so while a big prefill is
# still running the gauges read 0 although these counters keep growing.
_PROMPT_SECONDS_TOTAL_RE = re.compile(
    r"^llamacpp:prompt_seconds_total(?:\s*\{[^}]*\})?\s+"
    r"([-+0-9.eE]+|NaN|[+-]Inf)\s*$", re.MULTILINE)
_PREDICTED_SECONDS_TOTAL_RE = re.compile(
    r"^llamacpp:tokens_predicted_seconds_total(?:\s*\{[^}]*\})?\s+"
    r"([-+0-9.eE]+|NaN|[+-]Inf)\s*$", re.MULTILINE)
_N_DECODE_TOTAL_RE = re.compile(
    r"^llamacpp:n_decode_total(?:\s*\{[^}]*\})?\s+"
    r"([-+0-9.eE]+|NaN|[+-]Inf)\s*$", re.MULTILINE)
# Protocol v9 "requests_active": llama.cpp keeps these two gauges at the
# TRUE current slot/queue count (they do not latch like the throughput
# gauges), so their sum is a reliable "inference running right now" signal.
_REQUESTS_PROCESSING_RE = re.compile(
    r"^llamacpp:requests_processing(?:\s*\{[^}]*\})?\s+"
    r"([-+0-9.eE]+|NaN|[+-]Inf)\s*$", re.MULTILINE)
_REQUESTS_DEFERRED_RE = re.compile(
    r"^llamacpp:requests_deferred(?:\s*\{[^}]*\})?\s+"
    r"([-+0-9.eE]+|NaN|[+-]Inf)\s*$", re.MULTILINE)
# vLLM metric names. vLLM itself - and servers that mirror its naming, such
# as Strata 0.1.40+ as soon as the client's Accept header prefers text/plain
# over the JSON body - answer /metrics with Prometheus text under these
# names. Same semantics as the llama.cpp pair: the TRUE current running and
# queued counts, no latching.
_VLLM_RUNNING_RE = re.compile(
    r"^vllm:num_requests_running(?:\s*\{[^}]*\})?\s+"
    r"([-+0-9.eE]+|NaN|[+-]Inf)\s*$", re.MULTILINE)
_VLLM_WAITING_RE = re.compile(
    r"^vllm:num_requests_waiting(?:\s*\{[^}]*\})?\s+"
    r"([-+0-9.eE]+|NaN|[+-]Inf)\s*$", re.MULTILINE)
# Instantaneous throughput of such servers. Only Strata exports it (its JSON
# "live" object mirrored under strata: names); plain vLLM has no tok/s gauge,
# only histograms, so those two probes simply come back empty there.
_STRATA_PREFILL_TPS_RE = re.compile(
    r"^strata:live_prefill_tok_s_mean(?:\s*\{[^}]*\})?\s+"
    r"([-+0-9.eE]+|NaN|[+-]Inf)\s*$", re.MULTILINE)
_STRATA_TOK_S_RE = re.compile(
    r"^strata:live_tok_s(?:\s*\{[^}]*\})?\s+"
    r"([-+0-9.eE]+|NaN|[+-]Inf)\s*$", re.MULTILINE)
# The same cumulative token counters under the vLLM names.
_VLLM_PROMPT_TOKENS_RE = re.compile(
    r"^vllm:prompt_tokens_total(?:\s*\{[^}]*\})?\s+"
    r"([-+0-9.eE]+|NaN|[+-]Inf)\s*$", re.MULTILINE)
_VLLM_GENERATION_TOKENS_RE = re.compile(
    r"^vllm:generation_tokens_total(?:\s*\{[^}]*\})?\s+"
    r"([-+0-9.eE]+|NaN|[+-]Inf)\s*$", re.MULTILINE)
# JSON /metrics "live.state"/"live.phase" values that mean "nothing
# running" (Strata reports null throughput while idle). Any other present
# value counts as busy.
_API_IDLE_STATES = ("idle", "waiting", "ready")

# llama.cpp zeroes the two throughput gauges while the server idles, so a
# 0 reading means "nothing measured since the last request", not "no
# throughput". The last valid (non-zero) reading per (port, model) is
# latched here and re-sent instead, so the dashboard shows the last known
# value instead of a flickering 0. Hard-capped against model churn in
# llama-swap setups (the entry is replaced wholesale when the cap hits).
_MODEL_TPS_CACHE: dict[tuple[int, str], dict] = {}
_MODEL_TPS_CACHE_LOCK = threading.Lock()


def _parse_prometheus_gauge(text: str,
                            pattern: "re.Pattern") -> "float | None":
    """First match of *pattern* in *text* as float (None when absent/NaN)."""
    match = pattern.search(text)
    if not match:
        return None
    try:
        value = float(match.group(1))
    except ValueError:
        return None
    if not math.isfinite(value):
        return None
    return value


# Last cumulative counter pair per (port, model) and metric, used to derive
# throughput from counters that never reset (see _derive_model_tps_locked).
_METRIC_RATE_ANCHOR: dict[tuple[int, str], dict[str, tuple]] = {}


def _lifetime_tps(pair: tuple) -> "float | None":
    """Rate of the whole measurement span *pair* ``(tokens, seconds)``."""
    tokens, seconds = pair
    if tokens > 0 and seconds > 0:
        return round(tokens / seconds, 3)
    return None


def _derive_model_tps_locked(name: str, key: tuple,
                             pair: tuple) -> "float | None":
    """Tokens/s from two monotonically growing counters (call under the
    ``_MODEL_TPS_CACHE_LOCK``).

    *pair* is the current ``(tokens, inference_seconds)`` reading of e.g.
    ``llamacpp:prompt_tokens_total`` / ``llamacpp:prompt_seconds_total``.
    Dividing the token delta by the *inference-seconds* delta (not by wall
    clock) keeps idle time and the poll period out of the result, so the
    number is the server's real processing speed - and a poll window in
    which the server finished no request yields 0/0, i.e. no value at all
    instead of a too-low one (the latch keeps the last one). The first
    reading of a (port, model) - and any reading after the counters were
    reset by a server restart - falls back to the average over everything
    the server has done so far, so the dashboard has a plausible number
    immediately instead of waiting for the first completed request.
    """
    anchors = _METRIC_RATE_ANCHOR.setdefault(key, {})
    prev = anchors.get(name)
    anchors[name] = pair
    if prev is None or pair[0] < prev[0] or pair[1] < prev[1]:
        return _lifetime_tps(pair)
    d_tokens = pair[0] - prev[0]
    d_seconds = pair[1] - prev[1]
    if d_tokens > 0 and d_seconds > 0:
        return round(d_tokens / d_seconds, 3)
    return None


# JSON /metrics bodies (protocol v7): OpenAI servers that are NOT llama.cpp
# answer /metrics with JSON instead of Prometheus text (verified live on
# Strata 0.1.x). The candidate paths below map such a body onto the same
# "model_metrics" keys the dashboard already renders, first hit wins:
#   prompt_tps    <- live.prefill_tok_s_mean   (input throughput)
#   predicted_tps <- live.tok_s                (decode throughput)
#   total_tokens  <- totals.prompt_tokens + totals.output_tokens
_JSON_TPS_CANDIDATES: dict[str, tuple[tuple[str, str], ...]] = {
    "prompt_tps": (("live", "prefill_tok_s_mean"),
                   ("hardware", "prefill_tok_s_mean")),
    "predicted_tps": (("live", "tok_s"), ("hardware", "tok_s"),
                      ("live", "tok_s_mean"), ("hardware", "tok_s_mean")),
}


def _json_number(payload: dict, path: tuple) -> "float | None":
    """Nested dict lookup *path* in *payload* as finite float (or None)."""
    node = payload
    for key in path:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    if isinstance(node, bool) or not isinstance(node, (int, float)):
        return None
    value = float(node)
    return value if math.isfinite(value) else None


def _parse_json_metrics(text: str) -> dict:
    """Map a JSON ``/metrics`` body onto model_metrics keys (fresh dict).

    Returns ``{}`` when the body is not a JSON object or carries no usable
    number. Throughput values only count when > 0 (idle servers report 0,
    same semantics as the llama.cpp gauges); ``total_tokens`` is the sum of
    the cumulative token counters that are present.
    """
    try:
        payload = json.loads(text)
    except ValueError:
        return {}
    if not isinstance(payload, dict):
        return {}
    fresh: dict = {}
    for key, candidates in _JSON_TPS_CANDIDATES.items():
        for path in candidates:
            value = _json_number(payload, path)
            if value is not None and value > 0:
                fresh[key] = value
                break
    totals = [v for v in (_json_number(payload, ("totals", "prompt_tokens")),
                          _json_number(payload, ("totals", "output_tokens")))
              if v is not None]
    if totals:
        total = sum(totals)
        if total > 0:
            fresh["total_tokens"] = int(total)
    return fresh


def _fetch_model_metrics(port: int, model_name: str,
                         api_key: str = "") -> "dict | None":
    """Per-model throughput from the server's ``GET /metrics`` endpoint.

    Thin wrapper over :func:`_fetch_model_metrics_and_activity` that keeps the
    throughput figure only; that function documents the body formats, the
    latching rules and why one request per model has to answer both questions.
    """
    metrics, _activity = _fetch_model_metrics_and_activity(port, model_name,
                                                          api_key)
    return metrics


def _fetch_model_metrics_and_activity(port: int, model_name: str,
                                      api_key: str = "") -> "tuple":
    """Per-model throughput **and** the activity count of one model.

    One ``GET /metrics?model=<name>`` answers both questions, and that is what
    makes the activity figure work on a **multi-model** server at all:
    llama-swap, a llama.cpp router or Strata running several models refuse a
    plain ``GET /metrics`` with **400 "model name is missing from the
    request"** and serve nothing but the per-model body - which does carry that
    model's own ``requests_processing`` / ``requests_deferred`` pair. Asking
    twice per model is not an option: every llama.cpp ``/metrics`` scrape
    resets that model's gauge bucket, so a second scrape would steal the
    throughput measurement window (see the ordering note in
    :func:`_watched_processes`).

    Returns ``(metrics, activity)`` - either element ``None`` when it is not
    measurable. *activity* is the count of this one model; the caller sums the
    models of a port (:func:`_sum_model_activity`).

    Two body formats are understood (protocol v7):

    * **Prometheus text** (llama.cpp): the ``llamacpp:prompt_tokens_seconds``
      / ``llamacpp:predicted_tokens_seconds`` gauges plus the cumulative
      counters ``llamacpp:prompt_tokens_total`` +
      ``llamacpp:tokens_predicted_total`` (older releases: ``n_decode_total``).
      When those names are absent the equivalent vLLM-era names are used:
      ``strata:live_prefill_tok_s_mean`` / ``strata:live_tok_s`` for the two
      throughputs and ``vllm:prompt_tokens_total`` +
      ``vllm:generation_tokens_total`` for the token sum.
    * **JSON** (other OpenAI-compatible servers, e.g. Strata): mapped by
      :func:`_parse_json_metrics` onto the same keys.

    Returns ``{"prompt_tps": float, "predicted_tps": float,
    "total_tokens": int}`` - keys are omitted while not measurable. The
    two throughput values report 0 while the server idles: a 0 (or NaN)
    reading never overwrites the latched last valid value
    (``_MODEL_TPS_CACHE``), it is just re-sent. ``total_tokens`` grows
    continuously.
    When a llama.cpp gauge reads 0, the rate is recomputed from the
    cumulative counters instead (:func:`_derive_model_tps_locked`) - those
    gauges only cover the few moments since the previous ``/metrics`` scrape
    and stay 0 while a long request is still running, which used to leave
    such servers without any t/s figure at all.
    The throughput element is ``None`` when nothing is known at all -
    servers without /metrics, timeouts, non-200 and non-numeric values all
    degrade quietly so the dashboard shows the plain model line without a
    suffix.
    """
    if not model_name:
        return None, None
    path = "/metrics?model=" + urllib.parse.quote(model_name)
    status, text = _http_get_loopback(port, path,
                                      "text/plain, application/json",
                                      api_key=api_key,
                                      timeout=WATCH_METRICS_TIMEOUT_S)
    if status != 200 or not text:
        return None, None
    fresh: dict = {}
    derived: dict = {}
    total: "float | None" = None
    if text.lstrip()[:1] == "{":
        parsed = _parse_json_metrics(text)
        total = parsed.pop("total_tokens", None)
        fresh = parsed
    else:
        prompt = _parse_prometheus_gauge(text, _PROMPT_TPS_RE)
        if prompt is None:
            prompt = _parse_prometheus_gauge(text, _STRATA_PREFILL_TPS_RE)
        predicted = _parse_prometheus_gauge(text, _PREDICTED_TPS_RE)
        if predicted is None:
            predicted = _parse_prometheus_gauge(text, _STRATA_TOK_S_RE)
        prompt_total = _parse_prometheus_gauge(text, _PROMPT_TOKENS_TOTAL_RE)
        pred_tokens = _parse_prometheus_gauge(text, _PREDICTED_TOKENS_TOTAL_RE)
        n_decode = _parse_prometheus_gauge(text, _N_DECODE_TOTAL_RE)
        if (prompt_total is None and pred_tokens is None
                and n_decode is None):
            prompt_total = _parse_prometheus_gauge(
                text, _VLLM_PROMPT_TOKENS_RE)
            pred_tokens = _parse_prometheus_gauge(
                text, _VLLM_GENERATION_TOKENS_RE)
        token_pair = (prompt_total,
                      pred_tokens if pred_tokens is not None else n_decode)
        counters = [v for v in token_pair if v is not None]
        total = sum(counters) if counters else None
        if prompt is not None and prompt > 0:
            fresh["prompt_tps"] = prompt
        if predicted is not None and predicted > 0:
            fresh["predicted_tps"] = predicted
        # Counter-derived fallback for whichever throughput the gauges could
        # not measure. llama.cpp resets its gauge bucket on EVERY scrape and
        # folds a request's tokens in only when that request FINISHES, so a
        # server busy with long 262k-token prefills reads 0 in both gauges at
        # poll time - permanently. The cumulative counters do not lie.
        if "prompt_tps" not in fresh and prompt_total is not None:
            seconds = _parse_prometheus_gauge(text, _PROMPT_SECONDS_TOTAL_RE)
            if seconds is not None:
                derived["prompt_tps"] = (prompt_total, seconds)
        if "predicted_tps" not in fresh and pred_tokens is not None:
            seconds = _parse_prometheus_gauge(
                text, _PREDICTED_SECONDS_TOTAL_RE)
            if seconds is not None:
                derived["predicted_tps"] = (pred_tokens, seconds)
    result: dict = {}
    with _MODEL_TPS_CACHE_LOCK:
        key = (port, model_name)
        for name, pair in derived.items():
            rate = _derive_model_tps_locked(name, key, pair)
            if rate is not None:
                fresh[name] = rate
        if fresh:
            if (len(_MODEL_TPS_CACHE) > 256
                    and key not in _MODEL_TPS_CACHE):
                _MODEL_TPS_CACHE.clear()
                _METRIC_RATE_ANCHOR.clear()
            _MODEL_TPS_CACHE[key] = {**_MODEL_TPS_CACHE.get(key, {}),
                                     **fresh}
        result.update(_MODEL_TPS_CACHE.get(key, {}))
    if total is not None and total > 0:
        result["total_tokens"] = int(total)
    return (result or None), _parse_api_activity(text)


# --- API capability probe (protocol v7) ---------------------------------
#
# When a watch entry's port is open, the host asks the server which
# endpoints it actually answers and what it is. The identity of a server
# does not change while it runs, so the /health + /props probes are cached
# per port for WATCH_PROBE_TTL_S seconds (the /v1/models list itself is
# re-fetched every poll - models come and go). "api_features" lists the
# endpoints that answered, so the dashboard can show what is available
# instead of failing silently; "api_info" carries the display extras
# (server build, context size, slot count, queue, state).

_API_PROBE_CACHE: dict[tuple[int, str], tuple[float, dict]] = {}
_API_PROBE_CACHE_LOCK = threading.Lock()


def _probe_api_identity(port: int, api_up: bool = False,
                        api_key: str = "") -> dict:
    """TTL-cached ``/health`` + ``/props`` + ``/metrics`` probe.

    Returns a dict with (all optional): ``api_kind`` ("llama.cpp" |
    "openai" | "unknown"), ``api_features_extra`` (health/props/metrics
    hits) and ``api_info`` (the merged display extras). *api_up* is the
    caller's ``/v1/models`` verdict, used to classify plain
    OpenAI-contract servers. *api_key* (v10) authenticates the probes and is
    part of the cache key, so a changed key takes effect immediately. Never
    raises; a server that answers nothing still yields ``{"api_kind":
    "unknown"}`` (no features/info).
    """
    now = time.time()
    cache_key = (port, api_key)
    with _API_PROBE_CACHE_LOCK:
        cached = _API_PROBE_CACHE.get(cache_key)
        if cached and now - cached[0] < WATCH_PROBE_TTL_S:
            return dict(cached[1])

    features: list = []
    info: dict = {}
    kind = "unknown"

    status, text = _http_get_loopback(port, "/health", "application/json",
                                      api_key=api_key)
    health: dict = {}
    if status == 200:
        features.append("health")
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                health = parsed
        except ValueError:
            pass

    status, text = _http_get_loopback(port, "/props", "application/json",
                                      api_key=api_key)
    props: dict = {}
    if status == 200:
        features.append("props")
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                props = parsed
        except ValueError:
            pass

    # llama.cpp (and llama.cpp-compatible forks such as Strata) expose
    # build_info / total_slots / chat_template on /props.
    build_info = str(props.get("build_info") or "").strip()
    if (build_info or "total_slots" in props
            or "chat_template" in props or "use_mlock" in props):
        kind = "llama.cpp"
    elif api_up or health.get("loaded") is not None or health.get(
            "max_context"):
        kind = "openai"

    # /metrics presence decides the throughput source (Prometheus text or
    # JSON body) - probe it once per TTL window, cheaply.
    status, text = _http_get_loopback(port, "/metrics",
                                      "text/plain, application/json",
                                      max_bytes=4096, api_key=api_key,
                                      timeout=WATCH_METRICS_TIMEOUT_S)
    if status == 200:
        features.append("metrics")

    if build_info:
        info["server"] = build_info[:64]
    elif health.get("version"):
        info["server"] = str(health["version"])[:64]
    context = (health.get("max_context") or props.get("n_ctx")
               or (props.get("default_generation_settings") or {}).get(
                   "n_ctx"))
    if isinstance(context, (int, float)) and context > 0:
        info["context"] = int(context)
    slots = props.get("total_slots")
    if isinstance(slots, (int, float)) and slots > 0:
        info["slots"] = int(slots)
    alias = str(props.get("model_alias") or "").strip()
    if alias:
        info["model_alias"] = alias[:64]

    result: dict = {"api_kind": kind}
    if features:
        result["api_features_extra"] = features
    if info:
        result["api_info"] = info
    with _API_PROBE_CACHE_LOCK:
        if len(_API_PROBE_CACHE) > 64:
            _API_PROBE_CACHE.clear()
        _API_PROBE_CACHE[cache_key] = (now, dict(result))
    return result


def _parse_api_activity(text: str) -> "int | None":
    """The "requests right now" count of one ``/metrics`` body (v9).

    Both body formats are understood, the same way for the plain body of a
    single-model server and for the per-model body of a multi-model one:

    * **Prometheus text** (llama.cpp): ``llamacpp:requests_processing`` +
      ``llamacpp:requests_deferred`` summed - unlike the throughput gauges
      these report the true current count, no latching needed. When neither
      is present the vLLM pair ``vllm:num_requests_running`` +
      ``vllm:num_requests_waiting`` is tried instead (vLLM and servers
      mirroring its naming, e.g. Strata answering ``Accept: text/plain``).
    * **JSON** (other OpenAI servers, e.g. Strata): busy (1) when
      ``live.queued`` > 0, ``live.state``/``live.phase`` names a non-idle
      phase, or ``live.tok_s``/``live.prefill_tok_s_mean`` > 0; idle (0)
      otherwise.

    ``None`` when the body carries no activity metric at all, so the caller
    can tell "idle" (0) from "not measurable" (no figure).
    """
    if text.lstrip()[:1] == "{":
        try:
            payload = json.loads(text)
        except ValueError:
            return None
        if not isinstance(payload, dict):
            return None
        live = payload.get("live")
        if not isinstance(live, dict):
            return None
        queued = _json_number(live, ("queued",))
        if queued is not None and queued > 0:
            return 1
        for key in ("state", "phase"):
            value = str(live.get(key) or "").strip().lower()
            if value and value not in _API_IDLE_STATES:
                return 1
        for key in ("tok_s", "prefill_tok_s_mean"):
            value = _json_number(live, (key,))
            if value is not None and value > 0:
                return 1
        return 0
    processing = _parse_prometheus_gauge(text, _REQUESTS_PROCESSING_RE)
    deferred = _parse_prometheus_gauge(text, _REQUESTS_DEFERRED_RE)
    if processing is None and deferred is None:
        # Not llama.cpp naming - try the vLLM pair before giving up.
        processing = _parse_prometheus_gauge(text, _VLLM_RUNNING_RE)
        deferred = _parse_prometheus_gauge(text, _VLLM_WAITING_RE)
    if processing is None and deferred is None:
        return None
    return int(max(0.0, processing or 0.0) + max(0.0, deferred or 0.0))


def _sum_model_activity(counts: "list | None") -> "int | None":
    """Sum the per-model activity counts of one port (None = nothing known).

    A multi-model server only answers ``GET /metrics?model=<name>``, so its
    "is anything running right now" is the sum over its models: one busy model
    among idle ones is enough to make the total > 0, which is exactly what the
    inference badge asks. ``None`` when no model reported a count - the port is
    then unmeasurable as before, and the client keeps its struck bolt instead
    of being told "idle".
    """
    counts = [c for c in (counts or []) if isinstance(c, int)]
    if not counts:
        return None
    return int(sum(max(0, c) for c in counts))


def _fetch_api_activity(port: int, api_key: str = "") -> "int | None":
    """How many inference requests the API is processing right now (v9).

    One plain ``GET /metrics`` (no model filter) per poll, interpreted by
    :func:`_parse_api_activity`.

    ``None`` when nothing is readable (no /metrics endpoint, timeout,
    non-200, unparseable) so the field is simply absent and the client
    hides its badge instead of guessing. A **multi-model** server (llama-swap,
    a llama.cpp router, Strata with several models) answers this very request
    with 400 "model name is missing from the request" - there the caller
    (:func:`_watched_processes`) sums the per-model bodies it read for the
    throughput figures instead.
    """
    status, text = _http_get_loopback(port, "/metrics",
                                      "text/plain, application/json",
                                      max_bytes=32_768, api_key=api_key,
                                      timeout=WATCH_METRICS_TIMEOUT_S)
    if status != 200 or not text:
        return None
    return _parse_api_activity(text)


def _model_from_argv(argv: list) -> str:
    """Best-effort model name from a llama.cpp-style command line.

    Reads ``-m``/``--model`` and returns the file name of the path (e.g.
    ``qwen2.5-coder-14b-q4``), with a known model extension stripped but dots
    inside the name preserved (see :func:`_model_display_name`). Returns ""
    when no such flag is present - never raises.
    """
    if not isinstance(argv, list):
        return ""
    for i, arg in enumerate(argv):
        if arg in ("-m", "--model") and i + 1 < len(argv):
            return _model_display_name(argv[i + 1])
        if arg.startswith("--model="):  # "--model=path" form
            return _model_display_name(arg.split("=", 1)[1])
    return ""


def _watched_processes(watch: list, api_key: str = "") -> dict:
    """Status of the watched process names, keyed by the original entry.

    Each value: ``{"running": bool}`` plus - when running - ``count``,
    ``pid``, ``cpu`` (percent, summed), ``ram`` (bytes, summed), ``uptime``
    (seconds) and, for ``name:port`` entries, ``api_port``/``api_port_open``.

    Protocol v7: port-only entries (``":8080"``/``"8080"``) carry no
    process name - the port is probed regardless of any process match, and
    every entry with an open port reports the API capability fields
    ``api_up`` (the OpenAI ``/v1/models`` contract answered), ``api_kind``,
    ``api_features`` and ``api_info`` (see :func:`_probe_api_identity`).
    A port-only entry keeps ``running: false`` (no process was watched)
    while ``api_port_open``/``api_up`` tell the dashboard it is live.
    """
    entries: dict[str, tuple[str, int | None]] = {}
    for raw in list(watch)[:WATCH_MAX_ENTRIES]:
        name, port = _parse_watch_entry(str(raw))
        if name or port:
            entries[str(raw)] = (name, port)
    result: dict[str, dict] = {key: {"running": False} for key in entries}
    if not entries:
        return result

    found: dict[str, list] = {}
    named = [(name, port) for name, port in entries.values() if name]
    if named:
        try:
            import psutil  # type: ignore
        except Exception:
            psutil = None  # no psutil -> process parts report not running
        if psutil is not None:
            wanted = {name.lower() for name, _port in named}
            found = {name.lower(): [] for name in wanted}
            now = time.time()
            with _WATCH_PROCS_LOCK:
                alive: set[int] = set()
                for proc in psutil.process_iter(["pid", "name"]):
                    try:
                        pname = (proc.info["name"] or "").lower()
                        if pname not in wanted:
                            continue
                        pid = proc.info["pid"]
                        cached = _WATCH_PROCS.get(pid)
                        if cached is None:
                            # First sighting: cpu_percent() needs two
                            # calls, so the first poll reports 0 - keep
                            # the object for the next one.
                            _WATCH_PROCS[pid] = proc
                            cpu = 0.0
                        else:
                            cpu = cached.cpu_percent(interval=None)
                        alive.add(pid)
                        ram = 0
                        try:
                            mem = proc.memory_info()
                            ram = int(mem.rss)
                        except (psutil.Error, OSError):
                            pass
                        # cmdline is only read for matching processes (a
                        # full cmdline scan of every process would be too
                        # expensive on each poll); used to surface the
                        # llama.cpp model name.
                        try:
                            argv = proc.cmdline()
                        except (psutil.Error, OSError):
                            argv = []
                        found[pname].append(
                            (pid, cpu, ram, now - proc.create_time(), argv))
                    except (psutil.NoSuchProcess, psutil.AccessDenied,
                            psutil.ZombieProcess, OSError):
                        continue
                # Drop cached objects of processes that disappeared.
                for dead in [p for p in _WATCH_PROCS if p not in alive]:
                    del _WATCH_PROCS[dead]

    port_tasks: list[tuple[dict, int]] = []
    for key, (name, port) in entries.items():
        procs = found.get(name.lower(), []) if name else []
        entry_result = result[key]
        if procs:
            entry_result = {
                "running": True,
                "count": len(procs),
                "pid": min(p[0] for p in procs),
                "cpu": round(sum(p[1] for p in procs), 1),
                "ram": sum(p[2] for p in procs),
                "uptime": int(max(p[3] for p in procs)),
            }
            model = _model_from_argv(min(procs, key=lambda p: p[0])[4])
            if model:
                entry_result["model"] = model
            result[key] = entry_result
        if port:
            entry_result["api_port"] = port
            entry_result["api_port_open"] = False  # set below
            port_tasks.append((entry_result, port))

    # Loopback checks in parallel so one closed port never adds its full
    # timeout to every other entry (0.25 s worst case for the whole poll).
    if port_tasks:
        with ThreadPoolExecutor(max_workers=len(port_tasks)) as pool:
            futures = {pool.submit(_check_port_loopback, p): e
                       for e, p in port_tasks}
            for fut in futures:
                try:
                    futures[fut]["api_port_open"] = bool(fut.result())
                except Exception:
                    pass
        # On top of the open port, ask the OpenAI-compatible API which
        # models it currently reports as loaded (GET /v1/models) and
        # whether the endpoint answers at all (api_up, protocol v7). Only
        # done for ready entries; failures degrade to no "models" field
        # (the argv-derived "model" above stays as the fallback on the
        # dashboard). v11 additionally reports "model_states" for every
        # listed model, so a llama-swap/Strata server that keeps listing an
        # unloaded model still gets that model named on the dashboard.
        ready = [(e, p) for e, p in port_tasks if e.get("api_port_open")]
        if ready:
            with ThreadPoolExecutor(max_workers=len(ready)) as pool:
                model_futures = {pool.submit(_fetch_models_and_up, p, api_key): e
                                 for e, p in ready}
                for fut in model_futures:
                    try:
                        names, states, api_up = fut.result()
                    except Exception:
                        names, states, api_up = [], {}, False
                    entry = model_futures[fut]
                    if names:
                        entry["models"] = names
                    # Only worth sending when it says more than "models"
                    # does, i.e. when a listed model is not resident.
                    if any(state not in _MODEL_STATES_RESIDENT
                           for state in states.values()):
                        entry["model_states"] = states
                    if api_up:
                        entry["api_up"] = True
            # On top of the model list, read the prompt/generation
            # throughput per model from the server's /metrics endpoint
            # (GET /metrics?model=<name>, protocol v5 "model_metrics"; v7
            # understands both Prometheus text and JSON bodies). One
            # request per loaded model, run in parallel with a bounded
            # worker count; a model whose metrics cannot be read is simply
            # absent from the map (the dashboard omits its t/s suffix).
            #
            # Order matters for llama.cpp: its /metrics gauges are averages
            # over the window between two scrapes, and EVERY scrape resets
            # that bucket (server_task_result_metrics::reset_bucket). The
            # activity probe below and the capability probe after it each
            # scrape /metrics too, so reading the throughput first keeps its
            # measurement window = one whole poll cycle. Scraping it last
            # would leave it a window of a few milliseconds - the gauges
            # then report 0 and the t/s suffix never appears.
            # Keyed by position in "ready", not by port: a watch list may hold
            # two entries for the same port, and each of them must report its
            # own totals.
            tps_tasks: list[tuple[int, dict, int, str]] = []
            for index, (entry_result, port) in enumerate(ready):
                for model in entry_result.get("models", []):
                    tps_tasks.append((index, entry_result, port, model))
            # The same per-model bodies answer the v9 activity question for a
            # multi-model server, which refuses a plain GET /metrics outright.
            per_model_activity: dict[int, list] = {}
            per_model_answered: set = set()
            # How many models each entry was expected to report: the sum may
            # only be read as "idle" when every one of them answered.
            per_model_scraped = {
                index: len(entry_result.get("models", []))
                for index, (entry_result, _port) in enumerate(ready)}
            if tps_tasks:
                with ThreadPoolExecutor(
                        max_workers=min(len(tps_tasks), 8)) as pool:
                    tps_futures = {
                        pool.submit(_fetch_model_metrics_and_activity, port,
                                    model, api_key):
                            (index, entry_result, port, model)
                        for index, entry_result, port, model in tps_tasks}
                    for fut in tps_futures:
                        try:
                            metrics, activity = fut.result()
                        except Exception:
                            metrics, activity = None, None
                        tps_index, tps_entry, _tps_port, tps_model = \
                            tps_futures[fut]
                        if metrics:
                            tps_entry.setdefault(
                                "model_metrics", {})[tps_model] = metrics
                            per_model_answered.add(tps_index)
                        if activity is not None:
                            per_model_activity.setdefault(
                                tps_index, []).append(int(activity))
                            per_model_answered.add(tps_index)
            # v9: the "inference running right now" probe - one extra loopback
            # GET per open port, parallel across ports. Runs after the
            # throughput scrape (see the bucket note above); its own gauges
            # (requests_processing/deferred) are instantaneous, so the order
            # costs them nothing. When that plain scrape does not answer, the
            # activity of a multi-model server is still known: llama-swap, a
            # llama.cpp router and Strata with several models answer
            # GET /metrics only when a model is named, and the per-model
            # bodies read above carry each model's own count - summing them
            # needs no second request and keeps the bolt off its
            # struck-through "not measurable" state.
            with ThreadPoolExecutor(max_workers=len(ready)) as pool:
                activity_futures = {pool.submit(_fetch_api_activity, p, api_key):
                                    (i, e, p)
                                    for i, (e, p) in enumerate(ready)}
                for fut in activity_futures:
                    try:
                        active = fut.result()
                    except Exception:
                        active = None
                    index, entry, _port = activity_futures[fut]
                    if active is None:
                        counts = per_model_activity.get(index)
                        if counts:
                            active = _sum_model_activity(counts)
                            # Any count above 0 proves the server is busy even
                            # when a model did not answer. Zero may only be
                            # reported as idle when EVERY resident model
                            # reported zero - otherwise the busy one is simply
                            # unreadable, and "unmeasurable" would be mistaken
                            # for "idle".
                            if (not active
                                    and len(counts)
                                    < per_model_scraped.get(index, 0)):
                                active = None
                    if active is not None:
                        entry["requests_active"] = int(active)
            # Capability probe (protocol v7): which endpoints answer, what
            # the server is, and the display extras. TTL-cached per port
            # (WATCH_PROBE_TTL_S) so the identity probes run at most every
            # ~10 s even though the dashboard polls every 2-3 s. Last, for
            # the same bucket-reset reason: when its cache expires it scrapes
            # /metrics as well.
            for index, (entry_result, port) in enumerate(ready):
                try:
                    probe = _probe_api_identity(
                        port, bool(entry_result.get("api_up")), api_key)
                except Exception:
                    probe = {}
                kind = probe.get("api_kind")
                if kind:
                    entry_result["api_kind"] = kind
                features = (["models"] if entry_result.get("api_up") else [])
                features += probe.get("api_features_extra", [])
                if "metrics" not in features and index in per_model_answered:
                    # The capability probe asks plain /metrics, which a
                    # multi-model server refuses - the per-model scrapes
                    # above prove the endpoint is there after all.
                    features.append("metrics")
                if features:
                    entry_result["api_features"] = features
                if probe.get("api_info"):
                    entry_result["api_info"] = probe["api_info"]
    return result


_OS_ID_CACHE: "str | None" = None


def os_id() -> str:
    """Normalized platform id of this host ("ubuntu", "debian", "macos", ...).

    Used for the protocol v8 ``os`` field. The macOS variant imports this
    module as its core, so the ``darwin`` branch is what makes the macOS
    service report ``macos``. On Linux the distribution id comes from
    ``/etc/os-release`` (``ID=``); anything unreadable degrades to
    ``"linux"`` rather than failing the request. Cached after the first call.
    """
    global _OS_ID_CACHE
    if _OS_ID_CACHE is not None:
        return _OS_ID_CACHE
    value = "linux"
    try:
        if sys.platform == "darwin":
            value = "macos"
        elif sys.platform.startswith("linux"):
            with open("/etc/os-release", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if line.startswith("ID="):
                        ident = line.split("=", 1)[1].strip().strip('"').lower()
                        if ident:
                            value = ident
                        break
    except Exception:
        value = "linux"
    _OS_ID_CACHE = value
    return value


def collect_metrics(watch: "list | None" = None,
                    api_key: str = "") -> dict:
    """Collect CPU/RAM/GPU/VRAM metrics for the dashboard.

    Watch entries with an open API port additionally report ``models``
    (v4), ``model_metrics`` (v5: per-model prompt/generation throughput in
    tokens/s from ``GET /metrics?model=<name>``), the v7 capability fields
    ``api_up``/``api_kind``/``api_features``/``api_info`` and the v9
    ``requests_active`` count (see :func:`_fetch_api_activity`). Entries that
    list a model which is not resident also get the v11 ``model_states``
    residency map (see :func:`_models_from_api_json`).

    All sizes are bytes, percentages 0-100. psutil is imported lazily so a
    broken/missing psutil in an old build only degrades this command.
    The protocol v8 ``os`` field always carries the platform id
    (:func:`os_id`).
    *watch* (optional list of process names, see :func:`_watched_processes`)
    adds a ``processes`` field to the response. *api_key* (optional, v10)
    authenticates the inference-API probes of the watched ports.
    """
    global _cpu_primed
    metrics: dict = {
        "status": "ok",
        "protocol": PROTOCOL_VERSION,
        "hostname": "",
        "os": os_id(),
        "cpu": None,
        "cpu_count": None,
        "ram_used": None,
        "ram_total": None,
        "uptime": None,
    }
    try:
        metrics["hostname"] = socket.gethostname()
    except Exception:
        pass
    try:
        import psutil  # type: ignore

        if not _cpu_primed:
            # First call with interval=None always returns 0.0 - sample a
            # short blocking window instead so the first poll is plausible.
            _cpu_primed = True
            metrics["cpu"] = psutil.cpu_percent(interval=0.15)
        else:
            metrics["cpu"] = psutil.cpu_percent(interval=None)
        metrics["cpu_count"] = psutil.cpu_count(logical=True)
        vm = psutil.virtual_memory()
        metrics["ram_used"] = vm.used
        metrics["ram_total"] = vm.total
        metrics["uptime"] = max(0, int(time.time() - psutil.boot_time()))
    except Exception as e:
        _log(f"collect_metrics: psutil failed: {e}")

    try:
        metrics.update(_gpu_metrics_cached())
    except Exception as e:
        _log(f"collect_metrics: gpu failed: {e}")
        metrics.update({"gpu": None, "vram_used": None, "vram_total": None, "gpu_name": None})

    if watch:
        try:
            metrics["processes"] = _watched_processes(watch, api_key)
        except Exception as e:
            _log(f"collect_metrics: watch failed: {e}")
    return metrics


# --- Batch execution ---

def _decode_output(data: bytes) -> str:
    """Decode subprocess output (UTF-8, undecodable bytes replaced)."""
    if not data:
        return ""
    return data.decode("utf-8", errors="replace")


# --- Cross-host config load ("get_devices", protocol v12) ---
#
# A WOL Manager on another machine asks this service for the configured
# user's device list so it can be merged. The device master key lives only on
# the source machine, so passwords and dashboard API keys could never be
# decrypted elsewhere — and we never transmit them anyway. The response
# mirrors an export file's *public* fields only. (The macOS service imports
# this module as its core, so it gains the command automatically.)

GET_DEVICES_LIMIT = 200          # devices copied per response (bounded work)
_GETDEV_NAME_CHARS = 64
_GETDEV_IP_CHARS = 253
_GETDEV_USERNAME_CHARS = 64
_GETDEV_REMOTE_CHARS = 64        # rustdesk id
_GETDEV_WATCH_ENTRIES = 8
_GETDEV_WATCH_CHARS = 128
_GETDEV_BATCHES = 50
_GETDEV_SCRIPT_CHARS = 32_000    # must match the app + run_batch ceiling
_GETDEV_TIMEOUT_MIN_S = 5
_GETDEV_TIMEOUT_MAX_S = 3600


def _public_device(dev: object) -> "dict | None":
    """Allowlist copy of one config device (no id/password/api_key).

    Returns ``None`` when the entry lacks a usable name+mac. Every value is
    coerced/truncated defensively — a hand-edited config can never balloon or
    poison the wire response.
    """
    if not isinstance(dev, dict):
        return None
    name = str(dev.get("name", "")).strip()[:_GETDEV_NAME_CHARS]
    mac = str(dev.get("mac", "")).strip()
    if not name or not mac:
        return None
    out: dict = {"name": name, "mac": mac}

    ip = str(dev.get("ip", "") or "").strip()[:_GETDEV_IP_CHARS]
    if ip:
        out["ip"] = ip
    user = str(dev.get("username", "") or "").strip()[:_GETDEV_USERNAME_CHARS]
    if user:
        out["username"] = user
    out["enabled"] = bool(dev.get("enabled", True))

    method = dev.get("shutdown_method")
    if method in ("host_service", "smb"):
        out["shutdown_method"] = method
    try:
        rdp = int(dev.get("rdp_auth_level"))
    except (TypeError, ValueError):
        rdp = None
    if rdp in (0, 1, 2):
        out["rdp_auth_level"] = rdp
    rustdesk = str(dev.get("rustdesk_id", "") or "").strip()[:_GETDEV_REMOTE_CHARS]
    if rustdesk:
        out["rustdesk_id"] = rustdesk

    os_val = str(dev.get("os", "") or "").strip().lower()[:32]
    if os_val:
        out["os"] = os_val
        confidence = str(dev.get("os_confidence", "") or "").strip().lower()
        if confidence in ("high", "medium", "low"):
            out["os_confidence"] = confidence

    watch = dev.get("watch_processes")
    if isinstance(watch, list):
        clean: list[str] = []
        for entry in watch:
            if not isinstance(entry, str):
                continue
            entry = entry.strip()
            if entry and len(entry) <= _GETDEV_WATCH_CHARS and entry not in clean:
                clean.append(entry)
            if len(clean) >= _GETDEV_WATCH_ENTRIES:
                break
        if clean:
            out["watch_processes"] = clean

    batches = dev.get("batches")
    if isinstance(batches, list):
        clean_b: list[dict] = []
        for b in batches:
            if not isinstance(b, dict):
                continue
            script = str(b.get("script", ""))
            if not script.strip():
                continue
            try:
                timeout = int(b.get("timeout", BATCH_TIMEOUT_DEFAULT))
            except (TypeError, ValueError):
                timeout = BATCH_TIMEOUT_DEFAULT
            clean_b.append({
                "id": (str(b.get("id", ""))[:64] or f"b{len(clean_b) + 1}"),
                "name": str(b.get("name", ""))[:64],
                "script": script[:_GETDEV_SCRIPT_CHARS],
                "timeout": min(_GETDEV_TIMEOUT_MAX_S,
                               max(_GETDEV_TIMEOUT_MIN_S, timeout)),
            })
            if len(clean_b) >= _GETDEV_BATCHES:
                break
        if clean_b:
            out["batches"] = clean_b
            out["allow_batch"] = bool(dev.get("allow_batch", False))

    return out


def _user_app_config_path(username: str, password: str = "") -> "str | None":
    """Path to the authenticated user's ``~/.wol_app/config.json``.

    The service runs privileged (shutdown needs it) while the config lives in
    the *user's* home, so resolve that home from the account database rather
    than the service's own environment. ``password`` is unused here (PAM
    already authenticated the caller) but kept for signature parity with the
    Windows core.
    """
    if not username:
        return None
    bare = username.split("\\", 1)[-1]
    home = None
    try:
        import pwd
        home = pwd.getpwnam(bare).pw_dir
    except Exception:
        home = None
    if not home:
        return None
    return os.path.join(home, ".wol_app", "config.json")


def collect_devices(username: str, password: str = "") -> dict:
    """Build the ``get_devices`` response for the authenticated *username*.

    Reads that user's local WOL Manager config and returns its devices with
    secrets stripped. Never deletes anything on either side — the *client*
    decides how to merge. Passwords/API keys/ids are excluded by
    :func:`_public_device`.
    """
    path = _user_app_config_path(username, password)
    if not path or not os.path.isfile(path):
        return {
            "status": "error",
            "message": "No WOL Manager configuration found for this user on "
                       "this host",
            "error": "no_config",
        }
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {
            "status": "error",
            "message": "The WOL Manager configuration on this host could not "
                       "be read",
            "error": "config_unreadable",
        }
    raw_devices = data.get("devices") if isinstance(data, dict) else None
    if not isinstance(raw_devices, list):
        raw_devices = []
    public: list[dict] = []
    for dev in raw_devices[:GET_DEVICES_LIMIT]:
        item = _public_device(dev)
        if item:
            public.append(item)
    hostname = ""
    try:
        hostname = socket.gethostname()
    except Exception:
        pass
    return {
        "status": "ok",
        "protocol": PROTOCOL_VERSION,
        "hostname": hostname,
        "os": os_id(),
        "count": len(public),
        "devices": public,
    }


# --- Cross-host config push ("set_devices", protocol v13) ---
#
# The counterpart of "get_devices": a WOL Manager on another machine pushes
# ITS device list into this user's config. The merge happens HERE on the
# target with the same rules the client-side preview promised: match by
# normalised MAC, then IP, then exact name; add and update only — never
# delete; an existing field survives when the incoming entry does not carry
# a value for it. Incoming entries pass through _public_device first, so a
# "password"/"api_key"/"id" on the wire is dropped — the target keeps its
# own secrets. All other config keys stay untouched and the file is
# rewritten atomically (temp + replace).

SET_DEVICES_LIMIT = 200          # incoming entries per request (bounded work)


def _norm_mac(mac: object) -> str:
    """Strip separators/case so ``aa-bb-cc-dd-ee-ff`` equals ``AA:BB:...``."""
    return re.sub(r"[^0-9a-f]", "", str(mac or "").lower())


def _index_devices(devs: list) -> "tuple[dict, dict, dict]":
    """MAC/IP/name indexes over a raw config device list (first wins)."""
    by_mac: dict = {}
    by_ip: dict = {}
    by_name: dict = {}
    for dev in devs:
        if not isinstance(dev, dict):
            continue
        key = _norm_mac(dev.get("mac", ""))
        if key and key not in by_mac:
            by_mac[key] = dev
        ip = str(dev.get("ip", "") or "").strip().lower()
        if ip and ip not in by_ip:
            by_ip[ip] = dev
        name = str(dev.get("name", ""))
        if name and name not in by_name:
            by_name[name] = dev
    return by_mac, by_ip, by_name


def _match_incoming(dev: dict, by_mac: dict, by_ip: dict,
                    by_name: dict) -> "dict | None":
    """MAC first, then IP, then exact name (same rule as the app's merge)."""
    match = by_mac.get(_norm_mac(dev.get("mac", "")))
    if match:
        return match
    ip = str(dev.get("ip", "") or "").strip().lower()
    if ip:
        match = by_ip.get(ip)
        if match:
            return match
    return by_name.get(str(dev.get("name", "")))


def _apply_public_entry(target: dict, dev: dict, *, include_batches: bool,
                        include_platform_watch: bool) -> None:
    """Copy the offered public fields of *dev* onto *target* (a config device).

    ``password``/``api_key``/``id`` are never in *dev* (allowlist copy) and
    are never written here — the target's own secrets always survive. Fields
    the incoming entry does not carry are left exactly as they are.
    """
    target["name"] = dev["name"]
    target["mac"] = dev["mac"]
    if dev.get("ip"):
        target["ip"] = dev["ip"]
    if dev.get("username"):
        target["username"] = dev["username"]
    target["enabled"] = bool(dev.get("enabled", True))
    for key in ("shutdown_method", "rdp_auth_level", "rustdesk_id"):
        if key in dev:
            target[key] = dev[key]
    if include_platform_watch:
        if "os" in dev:
            target["os"] = dev["os"]
            if "os_confidence" in dev:
                target["os_confidence"] = dev["os_confidence"]
        if "watch_processes" in dev:
            target["watch_processes"] = dev["watch_processes"]
    if include_batches and dev.get("batches"):
        target["batches"] = dev["batches"]
        target["allow_batch"] = bool(dev.get("allow_batch", False))


def apply_devices(username: str, password: str, devices: object,
                  options: object) -> dict:
    """Merge a pushed device list into *username*'s local config.

    Caller must have authenticated (and passed the network gate + replay
    check). Returns ``{"status":"ok", "new": n, "updated": n,
    "unchanged": n, "invalid": n, ...}`` or an ``error`` response with an
    ``error`` code (no_config / config_unreadable / config_unwritable /
    no_devices / too_many). Never deletes anything.
    """
    path = _user_app_config_path(username, password)
    if not path or not os.path.isfile(path):
        return {
            "status": "error",
            "message": "No WOL Manager configuration found for this user on "
                       "this host",
            "error": "no_config",
        }
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {
            "status": "error",
            "message": "The WOL Manager configuration on this host could not "
                       "be read",
            "error": "config_unreadable",
        }
    if not isinstance(data, dict):
        data = {}
    existing = data.get("devices")
    if not isinstance(existing, list):
        existing = []
    if not isinstance(devices, list) or not devices:
        return {
            "status": "error",
            "message": "No devices to merge",
            "error": "no_devices",
        }
    if len(devices) > SET_DEVICES_LIMIT:
        return {
            "status": "error",
            "message": f"Too many devices (max {SET_DEVICES_LIMIT})",
            "error": "too_many",
        }
    opts = options if isinstance(options, dict) else {}
    include_batches = bool(opts.get("include_batches", False))
    include_pw = bool(opts.get("include_platform_watch", True))

    by_mac, by_ip, by_name = _index_devices(existing)
    stats = {"new": 0, "updated": 0, "unchanged": 0, "invalid": 0}
    for raw in devices:
        dev = _public_device(raw)  # drops id/password/api_key, enforces caps
        if dev is None:
            stats["invalid"] += 1
            continue
        match = _match_incoming(dev, by_mac, by_ip, by_name)
        if match is None:
            new_dev: dict = {"id": str(uuid.uuid4())}
            _apply_public_entry(new_dev, dev, include_batches=include_batches,
                                include_platform_watch=include_pw)
            existing.append(new_dev)
            # Index the fresh device so a duplicate entry in the same
            # request merges into it instead of being added twice.
            mkey = _norm_mac(dev["mac"])
            if mkey:
                by_mac.setdefault(mkey, new_dev)
            nip = str(dev.get("ip", "") or "").strip().lower()
            if nip:
                by_ip.setdefault(nip, new_dev)
            nname = str(dev.get("name", ""))
            if nname:
                by_name.setdefault(nname, new_dev)
            stats["new"] += 1
        else:
            before = json.dumps(match, sort_keys=True)
            _apply_public_entry(match, dev, include_batches=include_batches,
                                include_platform_watch=include_pw)
            if json.dumps(match, sort_keys=True) != before:
                stats["updated"] += 1
            else:
                stats["unchanged"] += 1
    data["devices"] = existing

    # Atomic rewrite (same directory, then rename). The file belongs to the
    # authenticated user, so restore the usual ownership when the service
    # runs as root — a root-owned config would break the user's own GUI.
    tmp = path + ".push.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        try:
            st = os.stat(path)
            os.chown(tmp, st.st_uid, st.st_gid)
            os.chmod(tmp, 0o600)
        except (OSError, AttributeError):
            pass
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return {
            "status": "error",
            "message": "The WOL Manager configuration on this host could not "
                       "be written",
            "error": "config_unwritable",
        }

    hostname = ""
    try:
        hostname = socket.gethostname()
    except Exception:
        pass
    response = {"status": "ok", "message": "set_devices accepted"}
    response.update(stats)
    response["protocol"] = PROTOCOL_VERSION
    response["hostname"] = hostname
    response["os"] = os_id()
    return response


def run_batch_script(script: str, timeout: float = BATCH_TIMEOUT_DEFAULT) -> dict:
    """Execute *script* as a temporary .sh file and capture its output.

    Returns a response dict (``status``/``exit_code``/``stdout``/``stderr``/
    ``duration_ms``/``truncated``). Caller must have authenticated and
    checked :func:`is_batch_allowed` first.
    """
    if not script or not script.strip():
        return {"status": "error", "message": "Empty script"}
    if len(script) > MAX_SCRIPT_CHARS:
        return {
            "status": "error",
            "message": f"Script too long (max {MAX_SCRIPT_CHARS} characters)",
        }
    timeout = max(BATCH_TIMEOUT_MIN, min(BATCH_TIMEOUT_MAX, float(timeout)))

    import tempfile

    tmp_fd, tmp_path = tempfile.mkstemp(prefix="wol_batch_", suffix=".sh")
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8", errors="replace") as fh:
            fh.write(script)
        os.chmod(tmp_path, 0o700)
        start = time.monotonic()
        try:
            result = subprocess.run(
                ["/bin/bash", tmp_path],
                capture_output=True,
                timeout=timeout,
                cwd=os.environ.get("HOME", os.path.dirname(tmp_path)),
            )
        except subprocess.TimeoutExpired:
            return {
                "status": "error",
                "message": f"Batch timed out after {int(timeout)} s",
            }
        except OSError as e:
            return {"status": "error", "message": f"Could not run batch: {e}"}
        duration_ms = int((time.monotonic() - start) * 1000)

        stdout = _decode_output(result.stdout)
        stderr = _decode_output(result.stderr)
        truncated = len(stdout) > MAX_BATCH_OUTPUT_CHARS or len(stderr) > MAX_BATCH_OUTPUT_CHARS
        return {
            "status": "ok",
            "exit_code": result.returncode,
            "stdout": stdout[:MAX_BATCH_OUTPUT_CHARS],
            "stderr": stderr[:MAX_BATCH_OUTPUT_CHARS],
            "duration_ms": duration_ms,
            "truncated": truncated,
        }
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass


# --- Power action (shutdown / reboot) ---

def _execute_power(command: str) -> None:
    """Run the OS power command for an accepted shutdown/reboot request.

    ``SHUTDOWN_CMD``/``REBOOT_CMD`` are read at call time so the macOS
    variant can override them.

    SAFETY GUARD: when the environment variable ``WOL_TEST_NO_POWER`` is
    set, the OS command is NOT executed. The test suite sets this variable
    (see tests/conftest.py) so a unit/integration test that drives the
    handler in-process can never shut down or reboot the machine running
    the tests — even if a future test forgets to mock ``subprocess.run``.
    """
    if os.environ.get("WOL_TEST_NO_POWER"):
        return
    if command == "shutdown":
        subprocess.run(SHUTDOWN_CMD, capture_output=True)
    else:
        subprocess.run(REBOOT_CMD, capture_output=True)


# --- TCP command handler ---

class _CommandHandler(socketserver.BaseRequestHandler):
    """Handles one TCP connection: read one JSON line, answer one JSON line."""

    def handle(self) -> None:  # noqa: N802 (socketserver API)
        try:
            data = b""
            while not data.endswith(b"\n") and len(data) < MAX_REQUEST_BYTES:
                chunk = self.request.recv(4096)
                if not chunk:
                    break
                data += chunk
            if not data:
                return

            line = data.strip().decode("utf-8", errors="replace")
            try:
                request = json.loads(line)
            except json.JSONDecodeError:
                self._respond({"status": "error", "message": "Invalid JSON"})
                return
            if not isinstance(request, dict):
                self._respond({"status": "error", "message": "Invalid request"})
                return

            command = str(request.get("command", "")).strip().lower()
            username = str(request.get("username", ""))
            password = str(request.get("password", ""))
            try:
                client_ip = self.client_address[0]
            except Exception:
                client_ip = ""

            if command == "status":
                # Reachability probe - no authentication required. The
                # protocol v8 "os" field lets clients label the platform
                # without credentials (TTL is visible to anyone pinging).
                self._respond(
                    {"status": "ok", "message": "online", "os": os_id()}
                )
                return

            if command not in ("metrics", "shutdown", "reboot", "run_batch",
                               "get_devices", "set_devices"):
                self._respond(
                    {"status": "error", "message": f"Unknown command: {command}"}
                )
                return

            # Brute-force throttling: reject before touching the PAM path.
            allowed, retry_after = auth_check_allowed(client_ip, username)
            if not allowed:
                _auth_audit(
                    f"LOCKED {command} user={username!r} from {client_ip} "
                    f"(retry in {retry_after}s)"
                )
                self._respond({
                    "status": "error",
                    "message": f"Too many failed attempts. Try again in {retry_after}s.",
                    "retry_after": retry_after,
                })
                return

            # Replay protection for the privileged one-shot commands.
            replay_error = replay_check(request, command)
            if replay_error is not None:
                _auth_audit(
                    f"REPLAY-REJECT {command} user={username!r} from {client_ip}: "
                    f"{replay_error}"
                )
                self._respond({"status": "error", "message": replay_error})
                return

            if not validate_credentials(username, password):
                auth_record_failure(client_ip, username)
                _auth_audit(f"FAILED {command} user={username!r} from {client_ip}")
                self._respond({"status": "error", "message": "Authentication failed"})
                return
            auth_record_success(client_ip, username)

            # Public-network gate: privileged commands are refused while the
            # host sits on a public firewalld zone (read-only mode).
            network_error = network_gate_check(command)
            if network_error is not None:
                _auth_audit(
                    f"NETWORK-REJECT {command} user={username!r} from {client_ip}"
                )
                self._respond({
                    "status": "error",
                    "message": network_error,
                    "error": "network_untrusted",
                })
                return

            if command == "metrics":
                # Dashboard metrics - authenticated. Not audit-logged (a live
                # dashboard polls every few seconds and would flood the log).
                watch = request.get("watch")
                api_key = _sanitize_api_key(request.get("api_key"))
                if isinstance(watch, list) and watch:
                    self._respond(collect_metrics(watch=watch,
                                                  api_key=api_key))
                else:
                    self._respond(collect_metrics())
                return

            if command == "run_batch":
                # Arbitrary script execution - the per-machine opt-in
                # (--enable-batch) is required in addition to auth.
                if not is_batch_allowed():
                    self._respond({
                        "status": "error",
                        "message": "Batch execution disabled on host "
                                   "(run: wol_host_service.py --enable-batch)",
                    })
                    return
                _auth_audit(f"RUN_BATCH user={username!r} from {client_ip}")
                script = str(request.get("script", ""))
                try:
                    batch_timeout = float(request.get("timeout", BATCH_TIMEOUT_DEFAULT))
                except (TypeError, ValueError):
                    batch_timeout = BATCH_TIMEOUT_DEFAULT
                self._respond(run_batch_script(script, batch_timeout))
                return

            if command == "get_devices":
                # Cross-host config load. Authenticated + network-gated like
                # the power commands; the payload strips every secret (see
                # collect_devices). Audit-logged like the other privileged ops.
                _auth_audit(f"GET_DEVICES user={username!r} from {client_ip}")
                self._respond(collect_devices(username, password))
                return

            if command == "set_devices":
                # Cross-host config push (v13). Authenticated, network-gated
                # AND replay-protected; incoming entries pass the public
                # allowlist so secrets on the wire are dropped (see
                # apply_devices). Merges into this user's config — never
                # deletes, never touches stored passwords.
                entries = request.get("devices")
                _auth_audit(
                    f"SET_DEVICES user={username!r} from {client_ip} "
                    f"entries={len(entries) if isinstance(entries, list) else -1}"
                )
                self._respond(apply_devices(username, password,
                                            entries, request.get("options")))
                return

            # shutdown / reboot - privileged, always audit-logged.
            _auth_audit(f"{command.upper()} user={username!r} from {client_ip}")

            # Acknowledge first, then execute - the client must receive the
            # confirmation before the machine goes down.
            self._respond({"status": "ok", "message": f"{command} accepted"})
            time.sleep(1.0)
            _execute_power(command)
        except Exception:
            # Never let a handler exception kill the server thread.
            pass

    def _respond(self, payload: dict) -> None:
        try:
            self.request.sendall(json.dumps(payload, ensure_ascii=False).encode("utf-8") + b"\n")
        except OSError:
            pass


def _make_server(port: int) -> socketserver.ThreadingTCPServer:
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    server = socketserver.ThreadingTCPServer(("0.0.0.0", port), _CommandHandler)
    server.daemon_threads = True
    return server


# --- systemd integration ---

def is_root() -> bool:
    """True when the current process may manage the systemd unit."""
    return hasattr(os, "geteuid") and os.geteuid() == 0


def get_exec_start() -> str:
    """ExecStart line for the systemd unit (venv python + this script)."""
    if getattr(sys, "frozen", False):
        return f"{os.path.abspath(sys.executable)} --run"
    return f"{sys.executable} {shlex.quote(os.path.abspath(__file__))} --run"


def build_unit_file() -> str:
    """Systemd unit content (auto-start, restart on failure)."""
    return (
        "[Unit]\n"
        f"Description={SERVICE_DISPLAY_NAME} - remote shutdown/metrics for the "
        "Wake-on-LAN Manager\n"
        "After=network-online.target\n"
        "Wants=network-online.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        f"ExecStart={get_exec_start()}\n"
        "Restart=on-failure\n"
        "RestartSec=5\n"
        "\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n"
    )


def _systemctl(*args: str, timeout: float = 30.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["systemctl", *args], capture_output=True, text=True, timeout=timeout
    )


# Unit paths. --install writes to /etc (the admin location); the Debian
# package ships its unit to /usr/lib (dpkg-owned). Both are checked so the CLI
# never clobbers a packaged installation.
PACKAGED_UNIT_PATHS = (
    f"/usr/lib/systemd/system/{SERVICE_NAME}.service",
    f"/lib/systemd/system/{SERVICE_NAME}.service",
)


def packaged_unit_installed() -> bool:
    """True when the unit comes from the Debian package (dpkg-owned)."""
    return any(os.path.exists(path) for path in PACKAGED_UNIT_PATHS)


def _local_subnet_cidrs() -> list[str]:
    """CIDR strings of all local IPv4 networks (interface address + netmask).

    Used to scope the ufw rule to the machine's own subnets. Best effort:
    returns an empty list when no usable address is found, in which case
    :func:`add_firewall_rule` falls back to the previous unrestricted rule.
    """
    import ipaddress
    import socket as _socket

    try:
        import psutil  # type: ignore
    except ImportError:
        return []
    cidrs: list[str] = []
    try:
        addrs = psutil.net_if_addrs()
    except Exception:
        return []
    for name, entries in addrs.items():
        if name.lower().startswith("lo"):
            continue
        for entry in entries:
            if entry.family != _socket.AF_INET or not entry.address:
                continue
            try:
                net = ipaddress.ip_network(
                    f"{entry.address}/{entry.netmask or ''}", strict=False)
                if net.prefixlen >= 8:  # reject nonsensical /0../7 scopes
                    cidrs.append(str(net))
            except ValueError:
                continue
    return cidrs


def add_firewall_rule() -> bool:
    """Allow inbound TCP 8765 through ufw, scoped to the local subnets.

    The rule is limited to traffic from this machine's own networks
    (``from <CIDR>``) so a routable interface on an untrusted network cannot
    reach the service. When the scope cannot be determined the previous
    unrestricted rule is used as fallback.
    """
    if shutil.which("ufw") is None:
        return True  # no ufw on this machine - nothing to do
    try:
        status = subprocess.run(
            ["ufw", "status"], capture_output=True, text=True, timeout=15
        )
        if "active" not in status.stdout.lower():
            return True  # ufw installed but inactive - ports are open anyway
        cidrs = _local_subnet_cidrs()
        if not cidrs:
            result = subprocess.run(
                ["ufw", "allow", f"{DEFAULT_PORT}/tcp"],
                capture_output=True, text=True, timeout=15,
            )
            return result.returncode == 0
        for cidr in cidrs:
            result = subprocess.run(
                ["ufw", "allow", "from", cidr, "to", "any",
                 f"port {DEFAULT_PORT}/tcp"],
                capture_output=True, text=True, timeout=15,
            )
            if result.returncode != 0:
                return False
        return True
    except Exception:
        return False


def remove_firewall_rule() -> bool:
    """Remove the ufw rule for TCP 8765 (best effort)."""
    if shutil.which("ufw") is None:
        return True
    try:
        subprocess.run(
            ["ufw", "delete", "allow", f"{DEFAULT_PORT}/tcp"],
            capture_output=True, text=True, timeout=15,
        )
        return True
    except Exception:
        return False


def install_service() -> bool:
    """Install + enable the systemd unit (root) and configure the firewall."""
    if not is_root():
        print("ERROR: Root privileges required for --install (use sudo).")
        return False

    if packaged_unit_installed():
        print(f"INFO: The '{SERVICE_DISPLAY_NAME}' is already installed as part")
        print("      of the 'wake-on-lan-manager' Debian package. Managing it")
        print("      with --install would replace the packaged unit file, so")
        print("      nothing was changed. Use --start/--stop/--status instead")
        print("      (or remove the package first to install from source).")
        return True

    unit = build_unit_file()
    try:
        with open(SYSTEMD_UNIT_PATH, "w", encoding="utf-8") as fh:
            fh.write(unit)
    except OSError as e:
        print(f"ERROR: Could not write {SYSTEMD_UNIT_PATH}: {e}")
        return False

    result = _systemctl("daemon-reload")
    if result.returncode != 0:
        print(f"ERROR: systemctl daemon-reload failed: {result.stderr.strip()}")
        return False
    result = _systemctl("enable", "--now", SERVICE_NAME)
    if result.returncode != 0:
        print(f"ERROR: systemctl enable --now failed: {result.stderr.strip()}")
        return False

    if not add_firewall_rule():
        print(f"WARNING: Could not add firewall rule '{FIREWALL_RULE_NAME}'.")
        print(f"         Add it manually: allow inbound TCP port {DEFAULT_PORT}.")

    print(f"Service '{SERVICE_DISPLAY_NAME}' installed (systemd, auto-start).")
    print(f"Unit file: {SYSTEMD_UNIT_PATH}")
    print(f"Firewall:  inbound TCP {DEFAULT_PORT} configured (ufw, when active).")
    print(f"Batch execution is disabled by default "
          f"(enable: sudo {os.path.basename(sys.argv[0])} --enable-batch).")
    return True


def uninstall_service() -> bool:
    """Stop, disable and remove the systemd unit + firewall rule."""
    if not is_root():
        print("ERROR: Root privileges required for --uninstall (use sudo).")
        return False

    if packaged_unit_installed():
        print("INFO: The unit is provided by the 'wake-on-lan-manager' Debian")
        print("      package and will not be removed. Uninstall the package")
        print("      instead:  sudo apt remove wake-on-lan-manager")
        return True

    remove_firewall_rule()

    if not os.path.exists(SYSTEMD_UNIT_PATH):
        print(f"Service '{SERVICE_DISPLAY_NAME}' not installed - nothing to remove.")
        return True

    _systemctl("stop", SERVICE_NAME)
    _systemctl("disable", SERVICE_NAME)
    try:
        os.remove(SYSTEMD_UNIT_PATH)
    except OSError as e:
        print(f"ERROR: Could not remove {SYSTEMD_UNIT_PATH}: {e}")
        return False
    _systemctl("daemon-reload")

    print(f"Service '{SERVICE_DISPLAY_NAME}' removed.")
    return True


def start_service() -> bool:
    if not is_root():
        print("ERROR: Root privileges required for --start (use sudo).")
        return False
    result = _systemctl("start", SERVICE_NAME)
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        if "already running" in detail.lower():
            print(f"Service '{SERVICE_DISPLAY_NAME}' is already running.")
            return True
        print(f"ERROR: Could not start service: {detail}")
        return False
    print(f"Service '{SERVICE_DISPLAY_NAME}' started.")
    return True


def stop_service() -> bool:
    if not is_root():
        print("ERROR: Root privileges required for --stop (use sudo).")
        return False
    result = _systemctl("stop", SERVICE_NAME)
    if result.returncode != 0:
        print(f"ERROR: Could not stop service: {result.stderr.strip()}")
        return False
    print(f"Service '{SERVICE_DISPLAY_NAME}' stopped.")
    return True


def show_status() -> bool:
    active = _systemctl("is-active", SERVICE_NAME).stdout.strip() or "unknown"
    enabled = _systemctl("is-enabled", SERVICE_NAME).stdout.strip() or "unknown"
    if enabled == "not-found" or active == "unknown":
        print(f"Service '{SERVICE_DISPLAY_NAME}' is not installed.")
        return True
    print(f"Service '{SERVICE_DISPLAY_NAME}': {active.upper()} ({enabled}) "
          f"- protocol v{PROTOCOL_VERSION}")
    return True


# --- Foreground mode ---

def run_foreground(port: int = DEFAULT_PORT) -> None:
    """Run the TCP server in the foreground (for debugging)."""
    print(f"{SERVICE_DISPLAY_NAME} (foreground) listening on 0.0.0.0:{port}")
    print("Press Ctrl+C to stop.")
    _log(f"run_foreground: starting, PID={os.getpid()}, port={port}")
    try:
        server = _make_server(port)
    except OSError as e:
        print(f"ERROR: Could not bind TCP port {port}: {e}")
        _log(f"run_foreground: failed to bind port {port}: {e}")
        raise SystemExit(1) from e
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main() -> int:
    args = sys.argv[1:]

    # CLI mode
    port = DEFAULT_PORT
    if "--port" in args:
        idx = args.index("--port")
        try:
            port = int(args[idx + 1])
        except (IndexError, ValueError):
            print("ERROR: --port requires a number.")
            return 1
        args = [a for i, a in enumerate(args) if i not in (idx, idx + 1)]

    if "--install" in args:
        return 0 if install_service() else 1
    if "--uninstall" in args:
        return 0 if uninstall_service() else 1
    if "--start" in args:
        return 0 if start_service() else 1
    if "--stop" in args:
        return 0 if stop_service() else 1
    if "--status" in args:
        return 0 if show_status() else 1
    if "--enable-batch" in args:
        if set_batch_allowed(True):
            print("Batch execution ENABLED on this machine.")
            return 0
        print("ERROR: Could not write the service config file "
              f"({_CONFIG_FILE}). Run with sudo when the service runs as root.")
        return 1
    if "--disable-batch" in args:
        if set_batch_allowed(False):
            print("Batch execution DISABLED on this machine (default).")
            return 0
        print("ERROR: Could not write the service config file "
              f"({_CONFIG_FILE}). Run with sudo when the service runs as root.")
        return 1
    if "--require-replay" in args:
        if set_require_replay(True):
            print("Replay protection REQUIRED for shutdown/reboot/run_batch "
                  "(clients without ts/nonce are rejected).")
            return 0
        print("ERROR: Could not write the service config file "
              f"({_CONFIG_FILE}). Run with sudo when the service runs as root.")
        return 1
    if "--replay-optional" in args:
        if set_require_replay(False):
            print("Replay protection OPTIONAL (legacy clients still accepted).")
            return 0
        print("ERROR: Could not write the service config file "
              f"({_CONFIG_FILE}). Run with sudo when the service runs as root.")
        return 1
    if "--network-gate" in args:
        idx = args.index("--network-gate")
        try:
            mode = args[idx + 1].strip().lower()
        except IndexError:
            print("ERROR: --network-gate requires on or off.")
            return 1
        if mode not in ("on", "off"):
            print("ERROR: --network-gate requires on or off.")
            return 1
        if not set_network_gate(mode == "on"):
            print("ERROR: Could not write the service config file "
                  f"({_CONFIG_FILE}). Run with sudo when the service runs as root.")
            return 1
        print(f"Public-network gate {'ENABLED' if mode == 'on' else 'DISABLED'}.")
        return 0
    if "--allow-public" in args:
        idx = args.index("--allow-public")
        try:
            mode = args[idx + 1].strip().lower()
        except IndexError:
            print("ERROR: --allow-public requires on or off.")
            return 1
        if mode not in ("on", "off"):
            print("ERROR: --allow-public requires on or off.")
            return 1
        if not set_allow_in_public(mode == "on"):
            print("ERROR: Could not write the service config file "
                  f"({_CONFIG_FILE}). Run with sudo when the service runs as root.")
            return 1
        if mode == "on":
            print("WARNING: Privileged commands (shutdown/reboot/run_batch) are "
                  "now allowed on PUBLIC networks.")
        else:
            print("Privileged commands are blocked on public networks (default).")
        return 0
    if "--run" in args:
        run_foreground(port)
        return 0

    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
