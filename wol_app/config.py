"""Wake-on-LAN Application - Configuration Manager"""

import copy
import json
import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path

from wol_app.crypto import decrypt_password, encrypt_password, is_encrypted
from wol_app.inference_probe import CHECK_MAX_AGE_S, is_unreachable
from wol_app.inference_probe import worst_verdict as worst_port_verdict
from wol_app.os_detect import (
    CONFIDENCE_HIGH,
    CONFIDENCE_LOW,
    CONFIDENCE_MEDIUM,
)
from wol_app.utils import (
    OS_LINUX,
    OS_MACOS,
    OS_WINDOWS,
    ensure_user_data_dir,
    normalize_os,
    validate_device_name,
    validate_mac,
    validate_password,
    validate_rustdesk_id,
    validate_username,
)

# ── Logging ─────────────────────────────────────────────────────────────────
# Lightweight file-based logger so security-relevant failures are never
# silently swallowed. Writes to ~/.wol_app/app.log alongside config.json.
_logger = logging.getLogger("wol_app.config")
# Attach the file handler to the package-wide "wol_app" logger, not just
# "wol_app.config": child loggers (updater, watchdog, ...) propagate their
# warnings here, so e.g. a failed GitHub update check (HTTP 403 rate limit,
# TLS/network error) leaves a trace in app.log instead of vanishing into the
# void of a windowed (no-stderr) build.
_pkg_logger = logging.getLogger("wol_app")
if not _pkg_logger.handlers:
    _pkg_logger.setLevel(logging.INFO)
    try:
        _log_dir = Path.home() / ".wol_app"
        ensure_user_data_dir(_log_dir)
        _handler = logging.FileHandler(_log_dir / "app.log", encoding="utf-8")
        _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        _pkg_logger.addHandler(_handler)
    except Exception:
        # If logging cannot be initialized, fall back to stderr only
        _handler = logging.StreamHandler()
        _handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        _pkg_logger.addHandler(_handler)


# Marker file name used to skip redundant permission fixes on subsequent starts
_PERMISSIONS_FIXED_MARKER = "permissions_fixed.marker"


def _fix_directory_permissions(config_dir: Path) -> None:
    """Ensure the config directory is accessible by the current user.

    When the app runs elevated (as admin), the directory may be created
    with admin-only permissions, blocking normal user access.

    **Lazy behaviour:** the fix only runs once per user profile (tracked by a
    marker file). It is re-run automatically only if a later ``PermissionError``
    indicates the directory became inaccessible again.

    Steps:
    1. Take ownership recursively (takeown)
    2. Reset DACL (icacls /reset)
    3. Grant full control to current user (icacls /grant)
    """
    marker = config_dir / _PERMISSIONS_FIXED_MARKER
    if marker.exists():
        return  # Already fixed for this profile — skip subprocess calls

    if os.name != "nt":
        return

    import subprocess
    username: str = os.environ.get("USERNAME", "")
    userdomain: str = os.environ.get("USERDOMAIN", ".")
    if not username:
        return

    user_account: str = f"{userdomain}\\{username}"

    steps = [
        # Step 1: Take ownership recursively
        (["takeown", "/F", str(config_dir), "/R", "/D", "Y"], "takeown"),
        # Step 2: Reset DACL
        (["icacls", str(config_dir), "/reset", "/T", "/C", "/Q"], "icacls/reset"),
        # Step 3: Grant full control to current user recursively
        (["icacls", str(config_dir), "/grant", user_account, "/T", "/C", "/Q"], "icacls/grant"),
    ]

    for cmd, label in steps:
        try:
            subprocess.run(
                cmd, capture_output=True, timeout=10,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except Exception as e:
            _logger.warning("Permission fix step '%s' failed: %s", label, e)
            return  # Do not write marker — fix will retry next start

    try:
        marker.write_text("fixed", encoding="utf-8")
    except Exception as e:
        _logger.warning("Could not write permission marker: %s", e)


def _clear_permissions_fix_marker(config_dir: Path) -> None:
    """Remove the marker so the permission fix re-runs on next start."""
    marker = config_dir / _PERMISSIONS_FIXED_MARKER
    try:
        if marker.exists():
            marker.unlink()
    except Exception:
        pass


def _sanitize_path(path: str) -> Path:
    """Sanitize path to prevent path traversal attacks."""
    if not path:
        raise ValueError("Path cannot be empty")
    # Normalize path (removes .., ., etc.)
    path = os.path.normpath(path)
    # Ensure path is absolute
    path = os.path.abspath(path)
    return Path(path)


# Valid shutdown methods
SHUTDOWN_METHOD_HOST_SERVICE = "host_service"
SHUTDOWN_METHOD_SMB = "smb"
VALID_SHUTDOWN_METHODS = (SHUTDOWN_METHOD_HOST_SERVICE, SHUTDOWN_METHOD_SMB)

# Platform ids for the optional per-device "os" key (OS_WINDOWS/OS_MACOS/
# OS_LINUX, normalize_os) are defined in wol_app.utils: the host service
# reports them verbatim (protocol v8) and the network scan derives them
# from passive fingerprints. Unknown Linux distributions collapse to "linux".

# How a stored platform was obtained — mirrors the CONFIDENCE_* constants of
# wol_app.os_detect. "high" is authoritative (host service), "medium"/"low"
# are estimates the UI marks with "~"; "" means "never recorded".
VALID_OS_CONFIDENCES = (CONFIDENCE_HIGH, CONFIDENCE_MEDIUM, CONFIDENCE_LOW)

# Remote desktop resolutions offered in the settings dialog (windowed mode).
# Order matters: it defines the order in the resolution drop-down.
REMOTE_DESKTOP_RESOLUTIONS = (
    "1280x720",
    "1600x900",      # smaller than 1920x1080 (16:9, no scroll)
    "1920x1080",
    "1920x1200",
    "2400x1350",     # smaller than 2560x1440 (16:9, no scroll)
    "2560x1440",
    "3440x1440",
    "3840x2160",
)
DEFAULT_REMOTE_DESKTOP_RESOLUTION = "1920x1080"

# Sentinel for "Optimized 16:9": instead of a fixed resolution, the windowed
# remote desktop resolution is derived from the primary screen's current
# resolution (a 16:9 value slightly smaller than the display) so the window
# fits without scrolling.
REMOTE_DESKTOP_RESOLUTION_AUTO = "auto"
# Fraction of the screen size used by the auto resolution (window mode).
REMOTE_DESKTOP_AUTO_FRACTION = 0.84
# Minimum auto-resolution size (width, height) to keep the window usable.
REMOTE_DESKTOP_AUTO_MIN = (1280, 720)

# ── Remote access protocol per platform ────────────────────────────────────
# Which client opens the "Remote" buttons for a device, keyed by the detected
# platform (device "os" key). Windows desktops speak RDP (mstsc), Linux x11vnc
# speaks VNC (TurboVNC), and macOS defaults to RustDesk — Screen Sharing over
# VNC is far too slow on Apple hardware, RustDesk uses H264/VP9 with hardware
# encoding. A device with no detected platform keeps the historical RDP
# behaviour.
REMOTE_PROTOCOL_RDP = "rdp"
REMOTE_PROTOCOL_VNC = "vnc"
REMOTE_PROTOCOL_RUSTDESK = "rustdesk"
VALID_REMOTE_PROTOCOLS = (
    REMOTE_PROTOCOL_RDP,
    REMOTE_PROTOCOL_VNC,
    REMOTE_PROTOCOL_RUSTDESK,
)
DEFAULT_REMOTE_PROTOCOL_BY_OS = {
    OS_WINDOWS: REMOTE_PROTOCOL_RDP,
    OS_MACOS: REMOTE_PROTOCOL_RUSTDESK,
    OS_LINUX: REMOTE_PROTOCOL_VNC,
}
# Standard RFB port (display :0); display :n is served on 5900 + n.
DEFAULT_VNC_PORT = 5900
VNC_PORT_MIN = 1
VNC_PORT_MAX = 65535

# ── RustDesk client ────────────────────────────────────────────────────────
# RustDesk addresses a peer by its 9-digit id, but on a LAN it also answers
# "Direct IP Access" on this TCP port, addressed as "<ip>:21118". Direct access
# needs no rendezvous server and no relay, which is what a WOL manager wants.
DEFAULT_RUSTDESK_DIRECT_PORT = 21118
RUSTDESK_DIRECT_PORT_MIN = 1
RUSTDESK_DIRECT_PORT_MAX = 65535
#: Length cap of the optional per-device ``rustdesk_id``; must match the cap in
#: ``utils.validate_rustdesk_id``.
MAX_RUSTDESK_ID_CHARS = 64

# View modes of the modern devices screen: "grid" (Kachelansicht) or
# "list" (Geräteliste). Persisted under ui.devices_view_mode.
DEVICES_VIEW_GRID = "grid"
DEVICES_VIEW_LIST = "list"
VALID_DEVICES_VIEW_MODES = (DEVICES_VIEW_GRID, DEVICES_VIEW_LIST)

# Sort keys of the modern devices screen (drop-down left of the search
# field). Persisted under ui.devices_sort_key; the former "mac" key is gone
# (the MAC address left that screen), and get_devices_sort_key() maps such a
# stored value back to "name".
DEVICES_SORT_KEYS = ("name", "ip", "status")

# Modern sidebar: drag-resizable width range (QSplitter), the icon-only
# collapsed width and the drag threshold below which the sidebar snaps
# shut. Persisted under ui.sidebar_width / ui.sidebar_collapsed.
SIDEBAR_WIDTH_DEFAULT = 230
SIDEBAR_WIDTH_MIN = 180
SIDEBAR_WIDTH_MAX = 360
SIDEBAR_COLLAPSED_WIDTH = 64
SIDEBAR_SNAP_WIDTH = 120

# Dashboard (device metrics view): metrics poll interval and the per-device
# batch library limits. The interval is persisted under ui.dashboard_interval_ms.
DEFAULT_DASHBOARD_INTERVAL_MS = 3000
DASHBOARD_INTERVAL_MIN_MS = 2000
DASHBOARD_INTERVAL_MAX_MS = 60_000
# Devices view: how often the inference-activity badge (host protocol v9,
# "requests_active") is polled per device. Persisted under
# ui.inference_interval_ms; the picker offers 5/10/15/30 s.
DEFAULT_INFERENCE_INTERVAL_MS = 10_000
INFERENCE_INTERVAL_MIN_MS = 5_000
INFERENCE_INTERVAL_MAX_MS = 30_000
MAX_BATCHES_PER_DEVICE = 50
MAX_BATCH_SCRIPT_CHARS = 32_000  # must match the host service limit
# Watched processes per device (dashboard service chips, host protocol v3).
# Entries: "name.exe" or "name.exe:port" (port = "running AND API reachable").
MAX_WATCH_PROCESSES_PER_DEVICE = 8
MAX_WATCH_ENTRY_CHARS = 128
# Dashboard API key (host protocol v10): sent to the host service, which
# presents it as ``Authorization: Bearer <key>`` when probing the local
# inference API. Needed for servers started with an API key (llama-server
# --api-key, Strata API_KEY) — without it their /metrics answers 401 and the
# inference badge can only report "not measurable".
MAX_API_KEY_CHARS = 128
#: Marker on an encrypted ``api_key`` (config file and device export).
#: Unlike passwords — which predate it and are recognised by the base64
#: heuristic in ``crypto.is_encrypted`` — API keys are long random
#: alphanumeric strings the heuristic would misread as ciphertext, so the
#: field carries an explicit prefix.
API_KEY_ENC_PREFIX = "enc:"
DEFAULT_BATCH_TIMEOUT_S = 10
BATCH_TIMEOUT_MIN_S = 5
BATCH_TIMEOUT_MAX_S = 3600


# Default configuration
DEFAULT_CONFIG = {
    "devices": [],
    # Each device: {"id": uuid, "name": str, "mac": str, "ip": str, "username": str,
    #               "password": str, "enabled": bool, "shutdown_method": str,
    #               "allow_batch": bool, "batches": [{"id","name","script","timeout"}],
    #               "watch_processes": ["llama-server.exe", ...],
    #               "api_key": str, "os": str}
    # ("allow_batch"/"batches" are optional, see get_device_batches;
    #  "watch_processes" is optional, see get_device_watch_processes;
    #  "api_key" is optional and encrypted at rest, see get_device_api_key;
    #  "os" is optional, see get_device_os — detected platform, never migrated)
    "network": {
        "broadcast_ip": "255.255.255.255",
        "broadcast_port": 9,
    },
    # Default shutdown method for newly added devices ("host_service" or "smb").
    # Devices created by older versions have no "shutdown_method" key and are
    # treated as "smb" (legacy behaviour).
    "default_shutdown_method": SHUTDOWN_METHOD_HOST_SERVICE,
    "schedules": [],
    # Each schedule: {"id": uuid, "device_id": str, "cron_hour": int, "cron_minute": int, "days": list, "enabled": bool}
    "logs": [],
    # Each log: {"timestamp": str, "device_name": str, "action": str, "status": str, "message": str}
    "max_logs": 100,
    "ui": {
        "device_sort_column": 0,  # 0: Name, 1: MAC, 2: IP, 3: Username, 4: Password
        "device_sort_order": "ascending",
        "language": "en",
        # Windowed remote desktop resolution (see REMOTE_DESKTOP_RESOLUTIONS).
        "remote_desktop_resolution": DEFAULT_REMOTE_DESKTOP_RESOLUTION,
        # Modern devices screen: "grid" (Kacheln) or "list" (Geräteliste).
        "devices_view_mode": DEVICES_VIEW_GRID,
        # Modern devices screen sort: "name" | "ip" | "mac" | "status".
        "devices_sort_key": "name",
        # Modern sidebar: drag-resizable expanded width (px) and icon-only
        # collapsed state (see SIDEBAR_* constants).
        "sidebar_width": SIDEBAR_WIDTH_DEFAULT,
        "sidebar_collapsed": False,
        # Modern layout: keep running in the notification area (system tray)
        # when the window is closed. The window's close button then minimises
        # to the tray; the sidebar "Beenden" action asks
        # (Ja / Minimieren / Nein). Ignored when no tray is available.
        "close_to_tray": True,        # Allow starting several copies of the application in parallel.
        # Default False: a second start signals the running instance to
        # bring its window to the front and exits itself (per config file,
        # see wol_app/single_instance.py).
        "allow_multiple_instances": False,
        # Public-network protection: on a PUBLIC network profile the app keeps
        # privileged host-service commands (shutdown/reboot/batch) disabled.
        # True overrides that client-side check (the host service gates too).
        "allow_privileged_public_network": False,
        # Modern main window rect [x, y, w, h] (normal state, restored on
        # start when it still intersects an attached screen).
        "window_geometry": None,
        # macOS: bundled host-service version the user was asked about (and
        # declined) - the first-start prompt appears at most once per service
        # version. None until the dialog was shown. See host_service_installer.
        "hostservice_prompted_version": None,
        # Device dashboard: metrics poll interval in milliseconds
        # (clamped to DASHBOARD_INTERVAL_MIN_MS..DASHBOARD_INTERVAL_MAX_MS).
        "dashboard_interval_ms": DEFAULT_DASHBOARD_INTERVAL_MS,
        # Devices view: inference-activity poll interval in milliseconds
        # (clamped to INFERENCE_INTERVAL_MIN_MS..INFERENCE_INTERVAL_MAX_MS).
        "inference_interval_ms": DEFAULT_INFERENCE_INTERVAL_MS,
        # Last client-side inference reachability check, keyed by device id
        # ({"ts": epoch, "verdict": str, "ports": {"8080": {...}}}). Written by
        # the Verwalten screen, read by the device-list bolt; never contains an
        # API key. See wol_app/inference_probe.py.
        "inference_check": {},
    },
    "updates": {
        "auto_check_enabled": True,
        "check_interval_hours": 24,
        "last_check_timestamp": None,
    },
    # Remote access: which protocol reaches a device, and how the VNC /
    # RustDesk clients are started. "protocol_by_os" is keyed by the platform
    # ids of the device "os" key; devices without a detected platform always
    # use RDP. "protocol_user_set" records whether the routing was ever changed
    # in the settings (see _apply_rustdesk_default). Empty paths mean
    # auto-detect the installed client.
    "remote": {
        "protocol_by_os": dict(DEFAULT_REMOTE_PROTOCOL_BY_OS),
        "protocol_user_set": False,
        "vnc_viewer_path": "",
        "vnc_port": DEFAULT_VNC_PORT,
        "rustdesk_path": "",
        "rustdesk_direct_port": DEFAULT_RUSTDESK_DIRECT_PORT,
    },
}


class ConfigManager:
    """Manages application configuration stored in a JSON file."""

    def __init__(self, config_path: str | None = None) -> None:
        # Thread-safe access to logs
        self._logs_lock: threading.Lock = threading.Lock()
        
        if config_path is None:
            config_dir: Path = Path.home() / ".wol_app"
            try:
                # Validate that the path is within the user's home directory
                home_path: Path = Path.home().resolve()
                config_dir: Path = config_dir.resolve()
                if not str(config_dir).startswith(str(home_path)):
                    raise ValueError(f"Invalid config directory path: {config_dir}")
                # Create with explicit full control for the interactive user
                # (mkdir mode= has no ACL effect on Windows, see helper docs).
                ensure_user_data_dir(config_dir)
                self.config_path: Path = config_dir / "config.json"
                self._config_dir = config_dir
                # Fix ownership only once per profile (lazy, see marker)
                _fix_directory_permissions(config_dir)
            except Exception as e:
                raise RuntimeError(f"Failed to initialize config directory: {e}") from e
        else:
            # Validate custom path
            self.config_path: Path = _sanitize_path(config_path)
            self._config_dir = self.config_path.parent

        self.config = self._load()
        # Fingerprint of config.json as it was on disk during the last load or
        # save; :meth:`reload_if_changed` compares the live file against it.
        self._disk_stamp: tuple[int, int] | None = self._file_stamp()
        self._ensure_single_instance_key()
        self._apply_rustdesk_default()

    def _ensure_single_instance_key(self) -> None:
        """Persist ``ui.allow_multiple_instances`` when it is still absent.

        Configs written before the single-instance feature lack the key.
        The getter already defaults to ``False`` (single instance), but
        writing it once at load time makes the effective setting explicit
        in ``config.json`` — visible, editable, and unambiguous for every
        future start (first run after install or upgrade).
        """
        # The key is part of DEFAULT_CONFIG, so _load's deep merge always
        # materialises it in memory. A save is only needed when the file on
        # disk does not carry it yet (config written before v2.3.4). Checking
        # the file — not the merged dict — is what makes this persist: the
        # merged dict always contains the key, so a `not in ui` test never
        # fired and the on-disk default was silently skipped.
        try:
            with open(self.config_path, encoding="utf-8") as f:
                on_disk = json.load(f)
        except (OSError, json.JSONDecodeError):
            on_disk = {}
        disk_ui = on_disk.get("ui")
        if not isinstance(disk_ui, dict) or "allow_multiple_instances" not in disk_ui:
            ui = self.config.setdefault("ui", {})
            ui.setdefault("allow_multiple_instances", False)
            try:
                self.save()
            except Exception as e:  # pragma: no cover - non-fatal
                _logger.warning(
                    "Could not persist allow_multiple_instances default: %s", e)

    def _apply_rustdesk_default(self) -> None:
        """Switch the macOS routing from TurboVNC to RustDesk once.

        macOS Screen Sharing over VNC is far too slow to be usable, so RustDesk
        is the new macOS default. Configs written before that change still carry
        ``vnc`` for macOS, so the entry is updated on the first start after the
        upgrade — but only while the routing was never edited in the settings
        (``remote.protocol_user_set``). A deliberate decision for TurboVNC (or
        RDP) therefore survives; the flag also keeps the switch from repeating
        after the user later picks another client.
        """
        section = self.config.setdefault("remote", {})
        if not isinstance(section, dict) or section.get("protocol_user_set"):
            return
        mapping = section.get("protocol_by_os")
        if not isinstance(mapping, dict):
            return
        if mapping.get(OS_MACOS) != REMOTE_PROTOCOL_VNC:
            return
        mapping[OS_MACOS] = REMOTE_PROTOCOL_RUSTDESK
        section["protocol_user_set"] = True
        try:
            self.save()
        except Exception as e:  # pragma: no cover - non-fatal
            _logger.warning("Could not persist RustDesk macOS default: %s", e)

    def _load(self) -> dict:
        """Load configuration from file, auto-decrypt passwords and migrate old format."""
        if self.config_path.exists():
            try:
                with open(self.config_path) as f:
                    data = json.load(f)
                # Deep merge with defaults to ensure all keys exist.
                # deepcopy so the loaded config never shares nested dict/list
                # references with the module-level DEFAULT_CONFIG (mutating a
                # setting must not pollute the defaults for other instances).
                merged = self._deep_merge(copy.deepcopy(DEFAULT_CONFIG), data)
                # Auto-decrypt passwords on load
                self._decrypt_devices(merged)
                # Detect legacy plaintext passwords and re-encrypt them (Phase 1.3)
                self.config = merged
                self._reencrypt_plaintext_passwords(merged)
                return merged
            except (OSError, json.JSONDecodeError) as e:
                _logger.warning("Could not load config file: %s", e)
                return copy.deepcopy(DEFAULT_CONFIG)
        return copy.deepcopy(DEFAULT_CONFIG)

    def _reencrypt_plaintext_passwords(self, config: dict) -> None:
        """Detect legacy plaintext passwords and persist them encrypted.

        Older versions stored passwords unencrypted in JSON. On load we
        encrypt them immediately so nothing sensitive is written back to
        disk as plaintext.
        """
        plaintext_found = False
        for dev in config.get("devices", []):
            pw = dev.get("password", "")
            if pw and not is_encrypted(pw):
                plaintext_found = True
                dev["password"] = encrypt_password(pw)

        if plaintext_found:
            _logger.warning("Legacy plaintext passwords detected — re-encrypting on save")
            self.save()

    # --- External changes (host-service push) ---

    def _file_stamp(self) -> tuple[int, int] | None:
        """Cheap fingerprint (mtime_ns, size) of config.json, None when absent."""
        try:
            st = os.stat(self.config_path)
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    def reload_if_changed(self) -> bool:
        """Re-read config.json when another process wrote it (protocol v13 push).

        The Host Service merges a pushed device list into this user's config
        file while the app may be running. Without a reload the GUI keeps its
        in-memory list — and the next ``save()`` would write the stale devices
        back, silently undoing the push ("push only works while the app is
        closed"). A periodic poll in the main window calls this; it returns
        True only when the in-memory config was actually replaced.

        A file that is momentarily unreadable or invalid (the service writes
        via temp + rename, so this is rare) is skipped instead of adopting the
        defaults — the next poll retries.
        """
        stamp = self._file_stamp()
        if stamp is None or stamp == self._disk_stamp:
            return False
        try:
            with open(self.config_path, encoding="utf-8") as f:
                json.load(f)
        except (OSError, ValueError):
            return False
        self.config = self._load()
        self._disk_stamp = self._file_stamp()
        return True

    @staticmethod
    def _deep_merge(base: dict, override: dict) -> dict:
        """Recursively merge override into base, preserving defaults for missing nested keys."""
        for key, value in override.items():
            if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                ConfigManager._deep_merge(base[key], value)
            else:
                base[key] = value
        return base

    def save(self) -> None:
        """Save current configuration to file with encrypted passwords."""
        # Trim logs if exceeding max
        max_logs = self.config.get("max_logs", 100)
        if len(self.config.get("logs", [])) > max_logs:
            self.config["logs"] = self.config["logs"][-max_logs:]

        # Encrypt passwords before saving
        self._encrypt_devices(self.config)
        try:
            # Save with secure permissions
            with open(self.config_path, "w") as f:
                json.dump(self.config, f, indent=2)
            # Set restrictive permissions (owner read/write only)
            if hasattr(os, 'chmod'):
                os.chmod(self.config_path, 0o600)
        except PermissionError as e:
            # Directory became inaccessible — re-run the permission fix on next start
            _logger.warning("Permission error while saving config: %s", e)
            _clear_permissions_fix_marker(self._config_dir)
            raise RuntimeError(f"Failed to save configuration (permission error): {e}") from e
        except Exception as e:
            _logger.error("Failed to save configuration: %s", e)
            raise RuntimeError(f"Failed to save configuration: {e}") from e
        # Decrypt back so in-memory state stays plaintext
        self._decrypt_devices(self.config)
        # Remember the resulting file state: our own writes must never look
        # like an external change to reload_if_changed().
        self._disk_stamp = self._file_stamp()

    # --- Devices ---

    def get_devices(self) -> list:
        return self.config.get("devices", [])

    def add_device(self, name: str, mac: str, enabled: bool = True) -> dict | None:
        """Add a new device. Returns the device dict or None if inputs invalid."""
        import uuid
        if not validate_mac(mac):
            return None
        if not validate_device_name(name):
            return None

        device = {
            "id": str(uuid.uuid4()),
            "name": name[:64],  # Ensure name is within limits
            "mac": mac.upper(),
            "enabled": enabled,
            "username": "",
            "password": "",
            "shutdown_method": self.get_default_shutdown_method(),
        }
        self.config.setdefault("devices", []).append(device)
        self.save()
        return device

    def remove_device(self, device_id: str) -> bool:
        devices = self.config.get("devices", [])
        for i, dev in enumerate(devices):
            if dev["id"] == device_id:
                devices.pop(i)
                self.save()
                return True
        return False

    def update_device(self, device_id: str, **kwargs) -> bool:
        """Update device fields with validation.

        Updates name, mac, ip, enabled, username, password, shutdown_method,
        rdp_auth_level, rustdesk_id, os, os_confidence.
        """
        for dev in self.config.get("devices", []):
            if dev["id"] == device_id:
                if "name" in kwargs and validate_device_name(kwargs["name"]):
                    dev["name"] = kwargs["name"][:64]
                if "mac" in kwargs and validate_mac(kwargs["mac"]):
                    dev["mac"] = kwargs["mac"].upper()
                if "ip" in kwargs:
                    # IPv4 or hostname (xrdp/Linux hosts often require the
                    # name); 253 is the maximum DNS name length.
                    dev["ip"] = kwargs["ip"].strip()[:253]
                if "enabled" in kwargs:
                    dev["enabled"] = bool(kwargs["enabled"])
                if "username" in kwargs and validate_username(kwargs["username"]):
                    dev["username"] = kwargs["username"][:64]
                if "password" in kwargs and validate_password(kwargs["password"]):
                    dev["password"] = kwargs["password"]
                if "shutdown_method" in kwargs and kwargs["shutdown_method"] in VALID_SHUTDOWN_METHODS:
                    dev["shutdown_method"] = kwargs["shutdown_method"]
                if "rdp_auth_level" in kwargs:
                    # mstsc "authentication level" (0/1/2). Reuse the same
                    # coercion as the getter so an out-of-range or malformed
                    # value falls back to the secure default (1) instead of
                    # being dropped silently.
                    try:
                        level = int(kwargs["rdp_auth_level"])
                    except (TypeError, ValueError):
                        level = 1
                    dev["rdp_auth_level"] = level if level in (0, 1, 2) else 1
                if "rustdesk_id" in kwargs:
                    # Optional RustDesk peer id. "" (or an invalid value) drops
                    # the key entirely so the device stays addressed by Direct IP
                    # Access instead of a half-written id.
                    peer_id = self.get_device_rustdesk_id(
                        {"rustdesk_id": kwargs["rustdesk_id"]})
                    if peer_id:
                        dev["rustdesk_id"] = peer_id
                    else:
                        dev.pop("rustdesk_id", None)
                if "os" in kwargs:
                    # Detected platform ("windows"/"macos"/"linux", "" =
                    # unknown). Normalized so distribution ids collapse.
                    dev["os"] = self.normalize_os(kwargs["os"])
                if "os_confidence" in kwargs:
                    # Confidence of the platform reading; cleared together
                    # with the platform itself so a stale estimate can never
                    # decorate a value that is gone.
                    confidence = kwargs["os_confidence"]
                    dev["os_confidence"] = (
                        confidence if confidence in VALID_OS_CONFIDENCES else ""
                    )
                if not dev.get("os"):
                    dev.pop("os_confidence", None)
                self.save()
                return True
        return False

    # --- Shutdown method ---

    @staticmethod
    def get_device_shutdown_method(device: dict) -> str:
        """Return the shutdown method of a device.

        Legacy devices (created before v1.7.0) have no "shutdown_method" key
        and are treated as "smb" to preserve the previous behaviour.
        """
        method = device.get("shutdown_method", SHUTDOWN_METHOD_SMB)
        return method if method in VALID_SHUTDOWN_METHODS else SHUTDOWN_METHOD_SMB

    @staticmethod
    def get_device_rdp_auth_level(device: dict) -> int:
        """mstsc ``authentication level`` to use when RDP-connecting to *device*.

        ``0`` connect without verifying the server certificate, ``1`` warn on
        an unexpected certificate (default), ``2`` connect only on an exact
        match. Devices predating this setting — or with an out-of-range value
        — fall back to the secure default of ``1``.
        """
        try:
            level = int(device.get("rdp_auth_level", 1))
        except (TypeError, ValueError):
            return 1
        return level if level in (0, 1, 2) else 1

    # --- Platform ("os") ---

    @staticmethod
    def normalize_os(value: object) -> str:
        """Collapse a platform id to ``windows``/``macos``/``linux`` ("" = unknown)."""
        return normalize_os(value)

    @classmethod
    def get_device_os(cls, device: dict) -> str:
        """Return the platform of *device* ("" when never detected).

        Devices predating the ``os`` key simply report "" — nothing is
        migrated, the value is re-detectable at any time.
        """
        return cls.normalize_os(device.get("os", ""))

    @staticmethod
    def get_device_os_confidence(device: dict) -> str:
        """Confidence of the stored platform ("" when not recorded).

        ``high`` = reported by the host service, ``medium``/``low`` = passive
        fingerprint; the UI shows estimates with a ``~`` prefix.
        """
        value = device.get("os_confidence", "")
        return value if value in VALID_OS_CONFIDENCES else ""

    def set_device_os(
        self, device_id: str, value: object, confidence: str = ""
    ) -> bool:
        """Store the detected platform of a device ("" clears it).

        *confidence* records how the value was obtained (see
        :data:`VALID_OS_CONFIDENCES`); an invalid value is dropped rather
        than stored, so the UI never claims more certainty than it has.
        """
        return self.update_device(
            device_id,
            os=self.normalize_os(value),
            os_confidence=confidence if confidence in VALID_OS_CONFIDENCES else "",
        )

    def get_default_shutdown_method(self) -> str:
        """Return the default shutdown method for newly added devices."""
        method = self.config.get("default_shutdown_method", SHUTDOWN_METHOD_HOST_SERVICE)
        return method if method in VALID_SHUTDOWN_METHODS else SHUTDOWN_METHOD_HOST_SERVICE

    def set_default_shutdown_method(self, method: str) -> None:
        """Set the default shutdown method for newly added devices."""
        if method not in VALID_SHUTDOWN_METHODS:
            raise ValueError(f"Invalid shutdown method: {method}")
        self.config["default_shutdown_method"] = method
        self.save()

    def get_device_by_id(self, device_id: str) -> dict | None:
        for dev in self.config.get("devices", []):
            if dev["id"] == device_id:
                return dev
        return None

    def get_device_by_name(self, name: str) -> dict | None:
        for dev in self.config.get("devices", []):
            if dev["name"] == name:
                return dev
        return None

    def get_devices_by_username(self, username: str, exclude_id: str | None = None,
                                case_insensitive: bool = True) -> list:
        """Return all devices that share the given username.

        Used by the "apply password to devices with the same user" feature.
        The comparison ignores leading/trailing whitespace and, by default,
        letter case (Windows user names are case-insensitive). Devices
        without a username never match. Returns the live device dicts.
        """
        name = (username or "").strip()
        if not name:
            return []
        target = name.lower() if case_insensitive else name
        result = []
        for dev in self.config.get("devices", []):
            if exclude_id is not None and dev.get("id") == exclude_id:
                continue
            other = str(dev.get("username") or "").strip()
            if not other:
                continue
            if (other.lower() if case_insensitive else other) == target:
                result.append(dev)
        return result

    # --- Network ---

    def get_network_settings(self) -> dict:
        return self.config.get("network", DEFAULT_CONFIG["network"])

    def update_network_settings(self, broadcast_ip: str = None, broadcast_port: int = None) -> None:
        net = self.config.setdefault("network", {})
        if broadcast_ip is not None:
            net["broadcast_ip"] = broadcast_ip
        if broadcast_port is not None:
            net["broadcast_port"] = broadcast_port
        self.save()
    def update_ui_settings(self, language: str = None, device_sort_column: int = None, device_sort_order: str = None, display_mode: str = None) -> None:
        """Update UI-related settings."""
        ui = self.config.setdefault("ui", {})
        if language is not None:
            ui["language"] = language
        if device_sort_column is not None:
            ui["device_sort_column"] = device_sort_column
        if device_sort_order is not None:
            ui["device_sort_order"] = device_sort_order
        if display_mode is not None:
            ui["display_mode"] = display_mode
        self.save()

    def get_devices_view_mode(self) -> str:
        """Return the modern devices screen mode: "grid" or "list"."""
        mode = self.config.get("ui", {}).get("devices_view_mode", DEVICES_VIEW_GRID)
        return mode if mode in VALID_DEVICES_VIEW_MODES else DEVICES_VIEW_GRID

    def set_devices_view_mode(self, mode: str) -> None:
        """Persist the modern devices screen mode ("grid" or "list")."""
        if mode not in VALID_DEVICES_VIEW_MODES:
            raise ValueError(f"Invalid devices view mode: {mode}")
        self.config.setdefault("ui", {})["devices_view_mode"] = mode
        self.save()

    def get_devices_sort_key(self) -> str:
        """Return the modern devices sort key (name/ip/mac/status)."""
        key = self.config.get("ui", {}).get("devices_sort_key", "name")
        return key if key in DEVICES_SORT_KEYS else "name"

    def set_devices_sort_key(self, key: str) -> None:
        """Persist the modern devices sort key (name/ip/mac/status)."""
        if key not in DEVICES_SORT_KEYS:
            raise ValueError(f"Invalid devices sort key: {key}")
        self.config.setdefault("ui", {})["devices_sort_key"] = key
        self.save()

    # --- Modern sidebar (width + collapsed state) ---

    def get_sidebar_width(self) -> int:
        """Return the modern sidebar expanded width (px, clamped)."""
        try:
            value = int(self.config.get("ui", {}).get(
                "sidebar_width", SIDEBAR_WIDTH_DEFAULT))
        except (TypeError, ValueError):
            return SIDEBAR_WIDTH_DEFAULT
        return min(max(value, SIDEBAR_WIDTH_MIN), SIDEBAR_WIDTH_MAX)

    def set_sidebar_width(self, width: int) -> None:
        """Persist the modern sidebar expanded width (clamped to the range)."""
        value = int(width)
        value = min(max(value, SIDEBAR_WIDTH_MIN), SIDEBAR_WIDTH_MAX)
        self.config.setdefault("ui", {})["sidebar_width"] = value
        self.save()

    def get_sidebar_collapsed(self) -> bool:
        """Return whether the modern sidebar starts icon-only (collapsed)."""
        return bool(self.config.get("ui", {}).get("sidebar_collapsed", False))

    def set_sidebar_collapsed(self, collapsed: bool) -> None:
        """Persist the modern sidebar collapsed (icon-only) state."""
        self.config.setdefault("ui", {})["sidebar_collapsed"] = bool(collapsed)
        self.save()

    # --- Modern notification area (system tray) ---

    def get_close_to_tray(self) -> bool:
        """Return whether closing the modern window keeps the app in the tray."""
        return bool(self.config.get("ui", {}).get("close_to_tray", True))

    def set_close_to_tray(self, enabled: bool) -> None:
        """Persist the "keep running in the notification area" preference."""
        self.config.setdefault("ui", {})["close_to_tray"] = bool(enabled)
        self.save()

    # --- Single instance lock ---

    def get_allow_multiple_instances(self) -> bool:
        """Return whether parallel app instances are allowed (no lock)."""
        return bool(self.config.get("ui", {}).get(
            "allow_multiple_instances", False))

    def set_allow_multiple_instances(self, enabled: bool) -> None:
        """Persist the "allow multiple instances" preference."""
        self.config.setdefault("ui", {})[
            "allow_multiple_instances"] = bool(enabled)
        self.save()

    # --- Public-network protection (privileged host-service commands) ---

    def get_allow_privileged_public_network(self) -> bool:
        """Allow shutdown/reboot/batch while the PC is on a PUBLIC network.

        Default False: on a public network profile the app stays read-only
        (status + metrics). The host service gates independently; this
        setting controls the client-side check (wol_app/network_profile).
        """
        return bool(self.config.get("ui", {}).get(
            "allow_privileged_public_network", False))

    def set_allow_privileged_public_network(self, enabled: bool) -> None:
        """Persist the public-network override (privileged commands)."""
        self.config.setdefault("ui", {})[
            "allow_privileged_public_network"] = bool(enabled)
        self.save()

    # --- macOS host service first-start prompt ---

    def get_hostservice_prompted_version(self) -> str | None:
        """Bundled service version the user was already asked about (macOS)."""
        value = self.config.get("ui", {}).get("hostservice_prompted_version")
        return value if isinstance(value, str) and value else None

    def set_hostservice_prompted_version(self, version: str | None) -> None:
        """Remember (or clear) the prompted host-service version."""
        self.config.setdefault("ui", {})[
            "hostservice_prompted_version"] = version
        self.save()

    # --- Modern main window geometry ---

    def get_window_geometry(self) -> list[int] | None:
        """Return the persisted main-window rect ``[x, y, w, h]`` or None.

        Malformed or incomplete values (wrong type, fewer than 4 entries,
        non-positive size) fall back to None so the window uses its default
        size instead of an unusable rectangle.
        """
        try:
            value = self.config.get("ui", {}).get("window_geometry")
            if not isinstance(value, list) or len(value) != 4:
                return None
            x, y, w, h = (int(value[0]), int(value[1]), int(value[2]), int(value[3]))
        except (TypeError, ValueError):
            return None
        if w <= 0 or h <= 0:
            return None
        return [x, y, w, h]

    def set_window_geometry(self, x: int, y: int, w: int, h: int) -> None:
        """Persist the modern main-window rect (normal, non-maximized state)."""
        self.config.setdefault("ui", {})["window_geometry"] = [
            int(x), int(y), int(w), int(h)]
        self.save()

    # --- Device dashboard (metrics + batches) ---

    def get_dashboard_interval_ms(self) -> int:
        """Return the dashboard metrics poll interval (ms, clamped)."""
        try:
            value = int(self.config.get("ui", {}).get(
                "dashboard_interval_ms", DEFAULT_DASHBOARD_INTERVAL_MS))
        except (TypeError, ValueError):
            return DEFAULT_DASHBOARD_INTERVAL_MS
        return min(max(value, DASHBOARD_INTERVAL_MIN_MS), DASHBOARD_INTERVAL_MAX_MS)

    def set_dashboard_interval_ms(self, interval_ms: int) -> None:
        """Persist the dashboard metrics poll interval (clamped to the range)."""
        value = int(interval_ms)
        value = min(max(value, DASHBOARD_INTERVAL_MIN_MS), DASHBOARD_INTERVAL_MAX_MS)
        self.config.setdefault("ui", {})["dashboard_interval_ms"] = value
        self.save()

    # --- Inference-activity badge (devices view, host protocol v9) ---

    def get_inference_interval_ms(self) -> int:
        """Return the inference-activity poll interval (ms, clamped)."""
        try:
            value = int(self.config.get("ui", {}).get(
                "inference_interval_ms", DEFAULT_INFERENCE_INTERVAL_MS))
        except (TypeError, ValueError):
            return DEFAULT_INFERENCE_INTERVAL_MS
        return min(max(value, INFERENCE_INTERVAL_MIN_MS), INFERENCE_INTERVAL_MAX_MS)

    def set_inference_interval_ms(self, interval_ms: int) -> None:
        """Persist the inference-activity poll interval (clamped to the range)."""
        value = int(interval_ms)
        value = min(max(value, INFERENCE_INTERVAL_MIN_MS), INFERENCE_INTERVAL_MAX_MS)
        self.config.setdefault("ui", {})["inference_interval_ms"] = value
        self.save()

    # --- Client-side inference reachability check (Verwalten screen) ---
    #
    # The bolt in the device list comes from the HOST (it probes 127.0.0.1), so
    # it cannot see a firewall, a 127.0.0.1-only bind or a wrong port. The
    # Verwalten screen probes the same ports FROM THIS MACHINE and stores the
    # outcome here; the devices view reads it to turn the bolt red-struck
    # ("blocked"). Only verdicts and a masked key hint are stored — never a key.

    def get_inference_check(self, device_id: str = "") -> dict:
        """Stored check results: all devices, or the one *device_id*."""
        store = self.config.get("ui", {}).get("inference_check")
        if not isinstance(store, dict):
            return {}
        if not device_id:
            return dict(store)
        entry = store.get(device_id)
        return entry if isinstance(entry, dict) else {}

    def set_inference_check(self, device_id: str, result: dict,
                            watch_sig: str = "") -> None:
        """Store one probe result (``probe_device()`` output) for *device_id*.

        *watch_sig* names the port set that was probed, so an entry left over
        from before a port edit can be recognised as stale instead of painting
        a bolt red for a port nobody watches any more.
        """
        if not device_id or not isinstance(result, dict):
            return
        store = self.config.setdefault("ui", {}).setdefault("inference_check", {})
        if not isinstance(store, dict):
            store = {}
            self.config["ui"]["inference_check"] = store
        store[device_id] = {
            "ts": time.time(),
            "verdict": str(result.get("verdict", "")),
            "sig": str(watch_sig),
            "ports": result.get("ports") or {},
        }
        self.save()

    def clear_inference_check(self, device_id: str = "") -> None:
        """Drop stored check results (one device, or all when no id is given)."""
        ui = self.config.setdefault("ui", {})
        store = ui.get("inference_check")
        if not isinstance(store, dict):
            return
        if device_id:
            store.pop(device_id, None)
        else:
            store.clear()
        self.save()

    def inference_check_age_s(self, device_id: str) -> "float | None":
        """Age of the stored check of *device_id* in seconds (None = none)."""
        ts = self.get_inference_check(device_id).get("ts")
        if not isinstance(ts, (int, float)):
            return None
        return max(0.0, time.time() - float(ts))

    def reachability_verdict(self, device_id: str,
                             watch_sig: str = "") -> str:
        """Verdict of the last client check for *device_id* ("" = none usable).

        Fresh (younger than :data:`CHECK_MAX_AGE_S`) and still describing the
        port set that is watched now — otherwise the Host Service verdict alone
        decides the bolt, which is the state before this feature existed. The
        signature must match exactly, so emptying the watch list of a device
        also drops the stale verdict.
        """
        entry = self.get_inference_check(device_id)
        if not entry:
            return ""
        age = self.inference_check_age_s(device_id)
        if age is None or age > CHECK_MAX_AGE_S:
            return ""
        if entry.get("sig", "") != watch_sig:
            return ""
        return str(entry.get("verdict") or worst_port_verdict(
            [str(port.get("verdict", ""))
             for port in entry.get("ports", {}).values()
             if isinstance(port, dict)]))

    def inference_check_blocked(self, device_id: str,
                                watch_sig: str = "") -> bool:
        """True when the last client check could not reach this device's API.

        Only the verdicts in :data:`wol_app.inference_probe.
        VERDICTS_UNREACHABLE` count: a service that is simply not started on
        the target, and a target whose Host Service never answered, are *not*
        a reachability failure and must not paint the bolt red.
        """
        return is_unreachable(self.reachability_verdict(device_id, watch_sig))

    @staticmethod
    def get_device_batches(device: dict) -> list:
        """Return the (validated) batch list stored on *device*.

        Each batch: {"id": str, "name": str, "script": str, "timeout": int}.
        Malformed entries are skipped so a hand-edited config never crashes
        the dashboard.
        """
        batches = []
        raw = device.get("batches", [])
        if not isinstance(raw, list):
            return batches
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            script = entry.get("script")
            if not isinstance(script, str) or len(script) > MAX_BATCH_SCRIPT_CHARS:
                continue
            try:
                timeout = int(entry.get("timeout", DEFAULT_BATCH_TIMEOUT_S))
            except (TypeError, ValueError):
                timeout = DEFAULT_BATCH_TIMEOUT_S
            batches.append({
                "id": str(entry.get("id", "")),
                "name": str(entry.get("name", ""))[:64],
                "script": script,
                "timeout": min(max(timeout, BATCH_TIMEOUT_MIN_S), BATCH_TIMEOUT_MAX_S),
            })
        return batches

    def set_device_batches(self, device_id: str, batches: list) -> bool:
        """Persist the batch list of a device (see MAX_BATCHES_PER_DEVICE)."""
        if not isinstance(batches, list) or len(batches) > MAX_BATCHES_PER_DEVICE:
            raise ValueError("Invalid batch list")
        cleaned = []
        for entry in batches:
            if not isinstance(entry, dict):
                raise ValueError("Invalid batch entry")
            script = entry.get("script", "")
            if not isinstance(script, str) or len(script) > MAX_BATCH_SCRIPT_CHARS:
                raise ValueError("Batch script too long")
            try:
                timeout = int(entry.get("timeout", DEFAULT_BATCH_TIMEOUT_S))
            except (TypeError, ValueError):
                raise ValueError("Invalid batch timeout")
            cleaned.append({
                "id": str(entry.get("id", "")),
                "name": str(entry.get("name", ""))[:64],
                "script": script,
                "timeout": min(max(timeout, BATCH_TIMEOUT_MIN_S), BATCH_TIMEOUT_MAX_S),
            })
        for dev in self.config.get("devices", []):
            if dev["id"] == device_id:
                dev["batches"] = cleaned
                self.save()
                return True
        return False

    def set_device_allow_batch(self, device_id: str, allowed: bool) -> bool:
        """Persist the per-device batch opt-in (see also the host-side gate)."""
        for dev in self.config.get("devices", []):
            if dev["id"] == device_id:
                dev["allow_batch"] = bool(allowed)
                self.save()
                return True
        return False

    @staticmethod
    def get_device_watch_processes(device: dict) -> list:
        """Return the (validated) watched-process list of *device*.

        Entries are process names like ``"llama-server.exe"`` or
        ``"llama-server.exe:8080"`` (the port turns the dashboard chip into
        "running AND API reachable"). A port-only entry ``":8080"`` watches
        whichever inference API answers on that port, regardless of the
        process behind it (host protocol v7). Malformed/oversized entries
        are skipped and the list is capped at MAX_WATCH_PROCESSES_PER_DEVICE
        so a hand-edited config never breaks the dashboard or the host
        service.
        """
        result: list = []
        raw = device.get("watch_processes", [])
        if not isinstance(raw, list):
            return result
        for entry in raw:
            if not isinstance(entry, str):
                continue
            entry = entry.strip()
            if not entry or len(entry) > MAX_WATCH_ENTRY_CHARS:
                continue
            if entry not in result:
                result.append(entry)
            if len(result) >= MAX_WATCH_PROCESSES_PER_DEVICE:
                break
        return result

    def set_device_watch_processes(self, device_id: str, entries: list) -> bool:
        """Persist the watched-process list of a device (validated, deduped)."""
        if not isinstance(entries, list):
            raise ValueError("Invalid watch list")
        cleaned = self.get_device_watch_processes({"watch_processes": entries})
        for dev in self.config.get("devices", []):
            if dev["id"] == device_id:
                dev["watch_processes"] = cleaned
                self.save()
                return True
        return False

    @staticmethod
    def get_device_api_key(device: dict) -> str:
        """Return the (validated) dashboard API key of *device*.

        The key is what the inference API on a watched port expects in
        ``Authorization: Bearer <key>`` — servers started with an API key
        (llama-server ``--api-key``, Strata ``API_KEY``) answer 401 on
        ``/metrics`` without it, so the dashboard can only show the amber
        "activity not measurable" bolt. Stored encrypted (see
        :meth:`_encrypt_devices`); malformed or oversized values degrade to
        an empty string so a hand-edited config never breaks a save.
        """
        key = device.get("api_key", "")
        if not isinstance(key, str):
            return ""
        key = key.strip()
        if not key or len(key) > MAX_API_KEY_CHARS:
            return ""
        if any(ord(c) < 32 or ord(c) > 126 for c in key):
            return ""
        return key

    def set_device_api_key(self, device_id: str, api_key: str) -> bool:
        """Persist the dashboard API key of a device ("" removes the field)."""
        cleaned = self.get_device_api_key({"api_key": api_key})
        for dev in self.config.get("devices", []):
            if dev["id"] == device_id:
                if cleaned:
                    dev["api_key"] = cleaned
                else:
                    dev.pop("api_key", None)
                self.save()
                return True
        return False

    @staticmethod
    def get_device_rustdesk_id(device: dict) -> str:
        """Return the RustDesk peer id of *device* ("" = address it by IP).

        RustDesk identifies peers by its own 9-digit id (or the UUID used for
        unattended access), which the network scan cannot discover — so the id
        is optional manual data. Without it the launch falls back to Direct IP
        Access (``ip:21118``). Malformed or hand-edited values degrade to ""
        rather than breaking a save.
        """
        value = device.get("rustdesk_id", "")
        if not isinstance(value, str):
            return ""
        value = value.strip()
        if not value or len(value) > MAX_RUSTDESK_ID_CHARS:
            return ""
        return value if validate_rustdesk_id(value) else ""

    def set_device_rustdesk_id(self, device_id: str, peer_id: str) -> bool:
        """Persist the RustDesk peer id of a device ("" removes the field)."""
        cleaned = self.get_device_rustdesk_id({"rustdesk_id": peer_id})
        for dev in self.config.get("devices", []):
            if dev["id"] == device_id:
                if cleaned:
                    dev["rustdesk_id"] = cleaned
                else:
                    dev.pop("rustdesk_id", None)
                self.save()
                return True
        return False

    # --- Schedules ---

    def get_schedules(self) -> list:
        schedules = self.config.get("schedules", [])
        # Ensure all schedules have an "action" field (default: "wake")
        for s in schedules:
            s.setdefault("action", "wake")
        return schedules

    def add_schedule(self, device_id: str, hour: int, minute: int, days: list, enabled: bool = True, action: str = "wake") -> dict:
        import uuid
        schedule = {
            "id": str(uuid.uuid4()),
            "device_id": device_id,
            "hour": hour,
            "minute": minute,
            "days": days,  # e.g. ["Mon", "Tue", "Wed"]
            "enabled": enabled,
            "action": action,  # "wake" or "shutdown"
        }
        self.config.setdefault("schedules", []).append(schedule)
        self.save()
        return schedule

    def remove_schedule(self, schedule_id: str) -> bool:
        schedules = self.config.get("schedules", [])
        for i, sched in enumerate(schedules):
            if sched["id"] == schedule_id:
                schedules.pop(i)
                self.save()
                return True
        return False

    def update_schedule(self, schedule_id: str, **kwargs) -> bool:
        for sched in self.config.get("schedules", []):
            if sched["id"] == schedule_id:
                for key in ["hour", "minute", "days", "enabled", "device_id", "action"]:
                    if key in kwargs:
                        sched[key] = kwargs[key]
                self.save()
                return True
        return False

    # --- Logs ---

    def add_log(self, device_name: str, action: str, status: str, message: str) -> dict[str, str]:
        """Add a log entry with sanitization to prevent injection."""
        # Sanitize inputs to prevent log injection
        def sanitize_log_string(value: str, max_length: int = 256) -> str:
            if not value:
                return ""
            # Truncate to max length
            value = value[:max_length]
            # Remove control characters except basic whitespace
            value = ''.join(c for c in value if 32 <= ord(c) <= 126 or c in '\n\r\t')
            return value
        
        sanitized_device_name: str = sanitize_log_string(device_name, 64)
        sanitized_action: str = sanitize_log_string(action, 32)
        sanitized_status: str = sanitize_log_string(status, 32)
        sanitized_message: str = sanitize_log_string(message)
        
        log_entry: dict[str, str] = {
            "timestamp": datetime.now().isoformat(),
            "device_name": sanitized_device_name,
            "action": sanitized_action,
            "status": sanitized_status,
            "message": sanitized_message,
        }
        with self._logs_lock:
            self.config.setdefault("logs", []).append(log_entry)
            # Trim logs to prevent DoS via log flooding
            max_logs = self.config.get("max_logs", 100)
            if len(self.config.get("logs", [])) > max_logs:
                self.config["logs"] = self.config["logs"][-max_logs:]
        # Only save if config_path exists and is writable
        try:
            if self.config_path and self.config_path.parent.exists():
                self.save()
            elif self.config_path:
                # Ensure directory exists
                self.config_path.parent.mkdir(parents=True, exist_ok=True)
                self.save()
        except Exception:
            # Don't fail if logging fails - just lose the log entry
            # This prevents DoS via log flooding attacks on the filesystem
            pass
        return log_entry

    def get_logs(self, limit: int = None) -> list:
        """Return a **copy** of the logs list to avoid concurrent modification."""
        with self._logs_lock:
            logs = self.config.get("logs", [])
            if limit:
                return copy.deepcopy(logs[-limit:])
            return copy.deepcopy(logs)

    def clear_logs(self) -> None:
        with self._logs_lock:
            self.config["logs"] = []
        self.save()

    # --- UI Settings ---

    def get_device_sort_settings(self):
        ui_config = self.config.get("ui", {})
        return {
            "sort_column": ui_config.get("device_sort_column", 0),
            "sort_order": ui_config.get("device_sort_order", "ascending")
        }

    def set_device_sort_settings(self, sort_column: int, sort_order: str) -> None:
        self.config.setdefault("ui", {})
        self.config["ui"]["device_sort_column"] = sort_column
        self.config["ui"]["device_sort_order"] = sort_order
        self.save()

    # --- Column Widths ---

    def get_column_widths(self) -> list[int]:
        """Return the saved device-table column widths (empty if unset)."""
        ui_config = self.config.get("ui", {})
        widths = ui_config.get("device_column_widths", [])
        return [int(w) for w in widths] if isinstance(widths, list) else []

    def set_column_widths(self, widths: list[int]) -> None:
        """Persist the device-table column widths."""
        self.config.setdefault("ui", {})
        self.config["ui"]["device_column_widths"] = [int(w) for w in widths]
        self.save()

    # --- Encryption Helpers ---

    @staticmethod
    def _encrypt_devices(config: dict) -> None:
        """Encrypt all device secrets (password, dashboard API key) in-place."""
        for dev in config.get("devices", []):
            pw = dev.get("password", "")
            if pw and not is_encrypted(pw):
                dev["password"] = encrypt_password(pw)
            key = dev.get("api_key", "")
            if isinstance(key, str) and key and not key.startswith(
                    API_KEY_ENC_PREFIX):
                clean = ConfigManager.get_device_api_key(dev)
                # An invalid hand-edited value is dropped rather than raising
                # inside save() (encrypt_password rejects oversized input).
                dev["api_key"] = (
                    API_KEY_ENC_PREFIX + encrypt_password(clean)
                    if clean else "")

    @staticmethod
    def _decrypt_devices(config: dict) -> None:
        """Decrypt all device secrets in-place after loading."""
        for dev in config.get("devices", []):
            pw = dev.get("password", "")
            if pw and is_encrypted(pw):
                try:
                    dev["password"] = decrypt_password(pw)
                except Exception:
                    dev["password"] = ""
            key = dev.get("api_key", "")
            if isinstance(key, str) and key.startswith(API_KEY_ENC_PREFIX):
                try:
                    dev["api_key"] = decrypt_password(
                        key[len(API_KEY_ENC_PREFIX):])
                except Exception:
                    dev["api_key"] = ""

    # --- Update Settings ---

    def get_update_settings(self) -> dict:
        """Return the updates configuration block, creating it with defaults if missing."""
        return self.config.setdefault("updates", DEFAULT_CONFIG["updates"].copy())

    def update_last_check_time(self) -> None:
        """Record the current time as the last update check and save."""
        settings = self.get_update_settings()
        settings["last_check_timestamp"] = datetime.now().isoformat()
        self.save()

    def should_check_for_updates(self) -> bool:
        """Determine whether an update check is due based on interval and last-check time."""
        from datetime import timedelta
        settings = self.get_update_settings()
        if not settings.get("auto_check_enabled", True):
            return False

        last_check = settings.get("last_check_timestamp")
        interval_hours = settings.get("check_interval_hours", 24)

        if not last_check:
            return True

        try:
            last_dt: datetime = datetime.fromisoformat(last_check)
        except (ValueError, TypeError):
            return True

        return datetime.now() > last_dt + timedelta(hours=interval_hours)

    def update_update_settings(self, auto_check_enabled: bool = None, check_interval_hours: int = None) -> None:
        """Persist user-chosen update preferences."""
        settings = self.get_update_settings()
        if auto_check_enabled is not None:
            settings["auto_check_enabled"] = bool(auto_check_enabled)
        if check_interval_hours is not None:
            settings["check_interval_hours"] = int(check_interval_hours)
        self.save()

    # --- Log Settings ---

    def get_max_logs(self) -> int:
        """Return the configured maximum number of log entries."""
        return int(self.config.get("max_logs", 100))

    def set_max_logs(self, max_logs: int) -> None:
        """Set the maximum number of log entries to keep."""
        max_logs = max(10, min(int(max_logs), 10000))  # Clamp for safety
        self.config["max_logs"] = max_logs
        self.save()

    # --- Remote Desktop ---

    def get_remote_desktop_resolution(self) -> str:
        """Return the configured windowed remote desktop resolution.

        Falls back to the default when the stored value is missing or
        invalid (e.g. an old config without the key).
        """
        value = self.config.get("ui", {}).get(
            "remote_desktop_resolution", DEFAULT_REMOTE_DESKTOP_RESOLUTION
        )
        if value == REMOTE_DESKTOP_RESOLUTION_AUTO or value in REMOTE_DESKTOP_RESOLUTIONS:
            return value
        return DEFAULT_REMOTE_DESKTOP_RESOLUTION

    def set_remote_desktop_resolution(self, resolution: str) -> None:
        """Set the windowed remote desktop resolution."""
        if resolution != REMOTE_DESKTOP_RESOLUTION_AUTO and resolution not in REMOTE_DESKTOP_RESOLUTIONS:
            raise ValueError(f"Invalid remote desktop resolution: {resolution}")
        ui = self.config.setdefault("ui", {})
        ui["remote_desktop_resolution"] = resolution
        self.save()

    # --- Remote access (protocol routing + VNC client) ---

    def _remote_section(self) -> dict:
        """The ``remote`` config section, created empty when absent.

        Configs written before this feature have no ``remote`` key; the load
        merge normally materialises it, but a stub config (tests) or a hand
        edited file may not, so callers always get a usable dict.
        """
        section = self.config.setdefault("remote", {})
        return section if isinstance(section, dict) else {}

    def get_remote_protocol(self, os_id: str) -> str:
        """Protocol used to reach a device of platform *os_id*.

        *os_id* is the normalised platform id of the device (``windows`` /
        ``macos`` / ``linux``); anything unknown — including the empty string
        of a device whose platform was never detected — falls back to RDP, the
        behaviour all versions before 2.4 shipped. Values outside
        ``VALID_REMOTE_PROTOCOLS`` in a hand-edited config also fall back.
        """
        mapping = self._remote_section().get("protocol_by_os")
        default = DEFAULT_REMOTE_PROTOCOL_BY_OS.get(
            normalize_os(os_id), REMOTE_PROTOCOL_RDP
        )
        if not isinstance(mapping, dict):
            return default
        protocol = mapping.get(normalize_os(os_id), default)
        return protocol if protocol in VALID_REMOTE_PROTOCOLS else default

    def set_remote_protocol(self, os_id: str, protocol: str) -> None:
        """Set the protocol used for devices of platform *os_id*."""
        platform_id = normalize_os(os_id)
        if platform_id not in DEFAULT_REMOTE_PROTOCOL_BY_OS:
            raise ValueError(f"Invalid platform id: {os_id}")
        if protocol not in VALID_REMOTE_PROTOCOLS:
            raise ValueError(f"Invalid remote protocol: {protocol}")
        section = self._remote_section()
        mapping = section.setdefault("protocol_by_os", {})
        mapping[platform_id] = protocol
        # Marks the routing as user-chosen so _apply_rustdesk_default never
        # overwrites an explicit decision.
        section["protocol_user_set"] = True
        self.save()

    def get_vnc_viewer_path(self) -> str:
        """Configured VNC viewer executable ("" = auto-detect)."""
        value = self._remote_section().get("vnc_viewer_path", "")
        return value if isinstance(value, str) else ""

    def set_vnc_viewer_path(self, path: str) -> None:
        """Set the VNC viewer executable; "" restores auto-detection."""
        if not isinstance(path, str):
            raise ValueError("VNC viewer path must be a string")
        self._remote_section()["vnc_viewer_path"] = path.strip()
        self.save()

    def get_vnc_port(self) -> int:
        """TCP port the VNC client connects to (clamped to a valid range)."""
        try:
            port = int(self._remote_section().get("vnc_port", DEFAULT_VNC_PORT))
        except (TypeError, ValueError):
            return DEFAULT_VNC_PORT
        return max(VNC_PORT_MIN, min(port, VNC_PORT_MAX))

    def set_vnc_port(self, port: int) -> None:
        """Set the VNC port (1..65535)."""
        port = int(port)
        if not VNC_PORT_MIN <= port <= VNC_PORT_MAX:
            raise ValueError(f"Invalid VNC port: {port}")
        self._remote_section()["vnc_port"] = port
        self.save()

    def get_rustdesk_path(self) -> str:
        """Configured RustDesk executable ("" = auto-detect)."""
        value = self._remote_section().get("rustdesk_path", "")
        return value if isinstance(value, str) else ""

    def set_rustdesk_path(self, path: str) -> None:
        """Set the RustDesk executable; "" restores auto-detection."""
        if not isinstance(path, str):
            raise ValueError("RustDesk path must be a string")
        self._remote_section()["rustdesk_path"] = path.strip()
        self.save()

    def get_rustdesk_direct_port(self) -> int:
        """Direct IP Access port of the RustDesk peer (clamped).

        RustDesk listens on 21118 for direct (LAN) connections; a device
        without its own ``rustdesk_id`` is addressed as ``ip:port``.
        """
        try:
            port = int(self._remote_section().get(
                "rustdesk_direct_port", DEFAULT_RUSTDESK_DIRECT_PORT))
        except (TypeError, ValueError):
            return DEFAULT_RUSTDESK_DIRECT_PORT
        return max(RUSTDESK_DIRECT_PORT_MIN, min(port, RUSTDESK_DIRECT_PORT_MAX))

    def set_rustdesk_direct_port(self, port: int) -> None:
        """Set the RustDesk Direct IP Access port (1..65535)."""
        port = int(port)
        if not RUSTDESK_DIRECT_PORT_MIN <= port <= RUSTDESK_DIRECT_PORT_MAX:
            raise ValueError(f"Invalid RustDesk port: {port}")
        self._remote_section()["rustdesk_direct_port"] = port
        self.save()


