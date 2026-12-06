"""Merge planning shared by the Import (file) and Load-from-host flows.

Both features bring device entries in from a foreign source (an exported
JSON file or the host service's ``get_devices`` response) and merge them
into the local config with the same rules:

* **Matching:** normalised MAC first, then IP, then exact name — so a
  renamed or re-IPed device is recognised instead of duplicated.
* **Nothing is ever deleted** — the merge only adds and updates.
* **Secrets of existing entries always survive:** a matched device keeps
  its own ``password`` and ``api_key`` no matter what the file or host
  offers — those two fields are only ever applied to brand-new devices.
  An offered password must additionally decrypt with *this* machine's
  master key (import of an own export) even then. The host service never
  transmits passwords or API keys at all (protocols v12/v13).

Everything here is Qt-free and unit-testable; the dialogs in
``wol_app/views/merge_dialog.py`` are thin presentation layers on top.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from wol_app.config import (
    API_KEY_ENC_PREFIX,
    BATCH_TIMEOUT_MAX_S,
    BATCH_TIMEOUT_MIN_S,
    DEFAULT_BATCH_TIMEOUT_S,
    MAX_BATCH_SCRIPT_CHARS,
    MAX_BATCHES_PER_DEVICE,
    MAX_WATCH_ENTRY_CHARS,
    MAX_WATCH_PROCESSES_PER_DEVICE,
    VALID_OS_CONFIDENCES,
    VALID_SHUTDOWN_METHODS,
    ConfigManager,
)
from wol_app.crypto import decrypt_password, is_encrypted
from wol_app.utils import (
    validate_device_name,
    validate_ip_or_hostname,
    validate_mac,
)

# Per-entry hard caps for merged rows (mirror the config limits so a
# hostile file/host can never balloon the local config).
MAX_IMPORT_BATCHES_PER_DEVICE = MAX_BATCHES_PER_DEVICE
MAX_IMPORT_NAME_CHARS = 64
MAX_IMPORT_IP_CHARS = 253
MAX_IMPORT_USERNAME_CHARS = 64

ACTION_NEW = "new"
ACTION_UPDATE = "update"
ACTION_UNCHANGED = "unchanged"
ACTION_INVALID = "invalid"

def normalize_mac(mac: Any) -> str:
    """Strip separators/case so ``aa-bb-cc-dd-ee-ff`` equals ``AA:BB:...``."""
    return re.sub(r"[^0-9a-f]", "", str(mac or "").lower())


def sanitize_batches(raw: Any) -> list[dict]:
    """Normalise an imported ``batches`` list (defensive: foreign files)."""
    if not isinstance(raw, list):
        return []
    result: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        script = str(item.get("script", ""))
        if not script.strip():
            continue
        try:
            timeout = int(item.get("timeout", DEFAULT_BATCH_TIMEOUT_S))
        except (TypeError, ValueError):
            timeout = DEFAULT_BATCH_TIMEOUT_S
        result.append({
            "id": str(item.get("id", "")) or f"b{len(result) + 1}-imp",
            "name": str(item.get("name", ""))[:64],
            "script": script[:MAX_BATCH_SCRIPT_CHARS],
            "timeout": min(BATCH_TIMEOUT_MAX_S,
                           max(BATCH_TIMEOUT_MIN_S, timeout)),
        })
    return result[:MAX_IMPORT_BATCHES_PER_DEVICE]


def sanitize_watch_processes(raw: Any) -> list[str]:
    """Normalise an imported ``watch_processes`` list.

    Mirrors ``ConfigManager.get_device_watch_processes``: strings only,
    trimmed, deduped and capped so a hand-edited file never breaks the
    dashboard or the host service.
    """
    if not isinstance(raw, list):
        return []
    result: list[str] = []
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


def extract_password(raw: Any) -> str:
    """Plaintext form of a file password, or "" when unusable.

    Export files carry the value encrypted with the *exporting* machine's
    master key. On the same machine it decrypts and the password survives
    the round-trip; on a foreign machine decryption fails and the result
    stays empty — which the merge treats as "no password offered", so a
    cross-machine import can never wipe an existing local password.
    Foreign/hand-written plaintext values are accepted after validation.
    """
    if not isinstance(raw, str) or not raw.strip():
        return ""
    value = raw
    if is_encrypted(value):
        value = decrypt_password(value)
    value = (value or "").strip()
    if not value or len(value) > 128:
        return ""
    if any(ord(c) > 126 for c in value):
        return ""
    return value


def extract_api_key(raw: Any) -> str:
    """Plaintext dashboard API key from a file entry ("" when unusable).

    Exported keys carry the :data:`API_KEY_ENC_PREFIX` marker; a foreign
    file may still hold plaintext, which is accepted after validation.
    """
    if not isinstance(raw, str):
        return ""
    value = raw.strip()
    if value.startswith(API_KEY_ENC_PREFIX):
        try:
            value = decrypt_password(value[len(API_KEY_ENC_PREFIX):])
        except Exception:
            return ""
    return ConfigManager.get_device_api_key({"api_key": value})


@dataclass
class MergeRow:
    """One planned merge line (preview table row)."""

    line: int                              # 1-based source line (file/log)
    incoming: dict = field(default_factory=dict)
    password: str = ""                     # plaintext offered ("" = none)
    api_key: str = ""
    action: str = ACTION_NEW               # new | update | unchanged | invalid
    existing_id: str | None = None
    changes: list[tuple[str, str, str]] = field(default_factory=list)
    #: Invalid rows carry an error code + params; the dialog renders them
    #: via the existing ``dialog.import.*`` message keys.
    error_code: str = ""
    error_params: dict = field(default_factory=dict)
    #: "kept" | "imported" | "skipped" | "" — how the device password and
    #: API key are handled (kept = existing entry keeps its own, imported =
    #: a new device receives the offered ones, skipped = the source offered
    #: secrets but an existing entry never takes them).
    password_note: str = ""

    @property
    def display_name(self) -> str:
        if self.incoming.get("name"):
            return str(self.incoming["name"])
        return self.error_params.get("name") or "?"


def _sanitize_entry(entry: Any, line: int) -> MergeRow:
    """Validate + normalise one incoming entry into a (possibly invalid) row."""
    if not isinstance(entry, dict):
        return MergeRow(line=line, action=ACTION_INVALID,
                        error_code="missing_field", error_params={"line": line})

    name = str(entry.get("name", "")).strip()[:MAX_IMPORT_NAME_CHARS]
    mac = str(entry.get("mac", "")).strip()
    if not name or not mac:
        return MergeRow(line=line, action=ACTION_INVALID,
                        error_code="missing_field",
                        error_params={"line": line, "name": name})
    if not validate_mac(mac):
        return MergeRow(line=line, action=ACTION_INVALID,
                        error_code="invalid_mac",
                        error_params={"line": line, "name": name})
    mac = mac.upper()

    ip = str(entry.get("ip", "") or "").strip()[:MAX_IMPORT_IP_CHARS]
    if ip and not validate_ip_or_hostname(ip):
        return MergeRow(line=line, action=ACTION_INVALID,
                        error_code="invalid_ip",
                        error_params={"line": line, "name": name})

    incoming: dict[str, Any] = {
        "name": name,
        "mac": mac,
        "ip": ip,
        "username": str(entry.get("username", "") or "").strip()[:MAX_IMPORT_USERNAME_CHARS],
        "enabled": bool(entry.get("enabled", True)),
    }
    method = entry.get("shutdown_method")
    if method in VALID_SHUTDOWN_METHODS:
        incoming["shutdown_method"] = method
    if "rdp_auth_level" in entry:
        try:
            level = int(entry["rdp_auth_level"])
        except (TypeError, ValueError):
            level = 1
        incoming["rdp_auth_level"] = level if level in (0, 1, 2) else 1
    rustdesk = str(entry.get("rustdesk_id", "") or "").strip()
    if rustdesk:
        peer_id = ConfigManager.get_device_rustdesk_id({"rustdesk_id": rustdesk})
        if peer_id:
            incoming["rustdesk_id"] = peer_id
    detected = ConfigManager.normalize_os(entry.get("os", ""))
    if detected:
        incoming["os"] = detected
        confidence = entry.get("os_confidence", "")
        if confidence in VALID_OS_CONFIDENCES:
            incoming["os_confidence"] = confidence
    watch = sanitize_watch_processes(entry.get("watch_processes"))
    if watch:
        incoming["watch_processes"] = watch
    batches = sanitize_batches(entry.get("batches"))
    if batches:
        incoming["batches"] = batches
        incoming["allow_batch"] = bool(entry.get("allow_batch", False))

    return MergeRow(
        line=line,
        incoming=incoming,
        password=extract_password(entry.get("password")),
        api_key=extract_api_key(entry.get("api_key")),
    )


def _index_existing(existing: list[dict]) -> tuple[dict, dict, dict]:
    by_mac: dict[str, dict] = {}
    by_ip: dict[str, dict] = {}
    by_name: dict[str, dict] = {}
    for dev in existing:
        if not isinstance(dev, dict):
            continue
        key = normalize_mac(dev.get("mac", ""))
        if key and key not in by_mac:
            by_mac[key] = dev
        ip = str(dev.get("ip", "") or "").strip().lower()
        if ip and ip not in by_ip:
            by_ip[ip] = dev
        name = str(dev.get("name", ""))
        if name and name not in by_name:
            by_name[name] = dev
    return by_mac, by_ip, by_name


def _find_match(row: MergeRow, by_mac: dict, by_ip: dict,
                by_name: dict) -> dict | None:
    """MAC first, then IP, then exact name (prototype rule)."""
    dev = by_mac.get(normalize_mac(row.incoming["mac"]))
    if dev:
        return dev
    ip = row.incoming.get("ip", "").strip().lower()
    if ip:
        dev = by_ip.get(ip)
        if dev:
            return dev
    return by_name.get(row.incoming["name"])


def _change_repr(value: Any) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value)


def _compute_changes(row: MergeRow, existing: dict) -> list[tuple[str, str, str]]:
    changes: list[tuple[str, str, str]] = []
    incoming = row.incoming

    def cmp_text(key: str, only_if_incoming: bool = False) -> None:
        if key not in incoming:
            return
        new = str(incoming[key]).strip()
        if only_if_incoming and not new:
            return
        old = str(existing.get(key, "") or "").strip()
        same = (new.lower() == old.lower()) if key in ("ip",) else (new == old)
        if not same and (new or not only_if_incoming):
            changes.append((key, old, new))

    cmp_text("name")
    if normalize_mac(existing.get("mac", "")) != normalize_mac(incoming["mac"]):
        changes.append(("mac", str(existing.get("mac", "")), incoming["mac"]))
    cmp_text("ip", only_if_incoming=True)
    cmp_text("username", only_if_incoming=True)
    if bool(existing.get("enabled", True)) != incoming["enabled"]:
        changes.append(("enabled",
                        _change_repr(bool(existing.get("enabled", True))),
                        _change_repr(incoming["enabled"])))
    if "shutdown_method" in incoming:
        old = ConfigManager.get_device_shutdown_method(existing)
        new = incoming["shutdown_method"]
        if old != new:
            changes.append(("shutdown_method", old, new))
    if "rdp_auth_level" in incoming:
        old = ConfigManager.get_device_rdp_auth_level(existing)
        new = incoming["rdp_auth_level"]
        if old != new:
            changes.append(("rdp_auth_level", str(old), str(new)))
    cmp_text("rustdesk_id", only_if_incoming=True)
    if "os" in incoming:
        old = ConfigManager.get_device_os(existing)
        new = incoming["os"]
        if old != new:
            changes.append(("os", old, new))

    old_watch = ConfigManager.get_device_watch_processes(existing)
    new_watch = incoming.get("watch_processes", [])
    if new_watch and new_watch != old_watch:
        changes.append(("watch_processes",
                        _change_repr(old_watch), _change_repr(new_watch)))

    old_batches = ConfigManager.get_device_batches(existing)
    new_batches = incoming.get("batches", [])
    key_fn = lambda b: (b.get("name"), b.get("script"), b.get("timeout"))
    if new_batches and [key_fn(b) for b in new_batches] != [key_fn(b) for b in old_batches]:
        changes.append(("batches", str(len(old_batches)), str(len(new_batches))))

    return changes


def plan_merge(existing: list[dict], incoming_entries: list[Any], *,
               apply_passwords: bool = True) -> list[MergeRow]:
    """Build the preview plan for *incoming_entries* against *existing*.

    ``apply_passwords`` must be False for host-service loads (the wire
    never carries a password) so the preview label matches what apply
    will do. Passwords and API keys are only ever offered to *new*
    devices — a matched entry always keeps its own secrets, and the note
    says so (``kept``, or ``skipped`` when the source offered some).
    Entries that are invalid produce ``invalid`` rows: they are shown in
    the table (disabled) but skipped when applying — the old
    silent-skip-with-summary behaviour, now visible per line.
    """
    by_mac, by_ip, by_name = _index_existing(existing)
    rows: list[MergeRow] = []
    for idx, entry in enumerate(incoming_entries, start=1):
        row = _sanitize_entry(entry, idx)
        if row.action == ACTION_INVALID:
            rows.append(row)
            continue
        offered = apply_passwords and bool(row.password or row.api_key)
        match = _find_match(row, by_mac, by_ip, by_name)
        if match is None:
            row.action = ACTION_NEW
            row.password_note = "imported" if offered else ""
        else:
            row.existing_id = match.get("id")
            row.changes = _compute_changes(row, match)
            row.action = ACTION_UPDATE if row.changes else ACTION_UNCHANGED
            if match.get("password") or match.get("api_key"):
                row.password_note = "kept"
            elif offered:
                row.password_note = "skipped"
        rows.append(row)
    return rows


def apply_rows(config_manager: Any, rows: list[MergeRow], *,
               include_batches: bool = True,
               include_platform_watch: bool = True,
               apply_passwords: bool = True) -> dict:
    """Write the plan through the ConfigManager; never deletes anything.

    Only fields actually offered by the source are written — a source
    that omits e.g. ``shutdown_method`` leaves the local value alone.
    ``password`` and ``api_key`` are written for **new devices only**:
    an existing entry always keeps its own secrets, so an import can
    never overwrite (or wipe) them. Returns
    ``{"new": n, "updated": n, "unchanged": n}``.
    """
    stats = {"new": 0, "updated": 0, "unchanged": 0}
    for row in rows:
        if row.action == ACTION_INVALID:
            continue
        incoming = row.incoming

        updates: dict[str, Any] = {}
        if row.action == ACTION_UPDATE:
            # Only push fields the source actually carries and that pass
            # validation (host-provided values are foreign input too).
            if incoming["name"] and validate_device_name(incoming["name"]):
                updates["name"] = incoming["name"]
            if validate_mac(incoming["mac"]):
                updates["mac"] = incoming["mac"]
        if incoming.get("ip"):
            updates["ip"] = incoming["ip"]
        if incoming.get("username"):
            updates["username"] = incoming["username"]
        updates["enabled"] = incoming["enabled"]
        for key in ("shutdown_method", "rdp_auth_level", "rustdesk_id"):
            if key in incoming:
                updates[key] = incoming[key]
        if (row.action == ACTION_NEW and apply_passwords and row.password):
            updates["password"] = row.password

        if row.action == ACTION_NEW:
            device = config_manager.add_device(incoming["name"],
                                               incoming["mac"],
                                               enabled=incoming["enabled"])
            if not device:
                continue
            updates.pop("enabled", None)
            if updates:
                config_manager.update_device(device["id"], **updates)
            target_id = device["id"]
        else:
            target_id = row.existing_id
            if target_id is None:
                continue
            if updates:
                config_manager.update_device(target_id, **updates)

        if include_platform_watch and "os" in incoming:
            config_manager.set_device_os(
                target_id, incoming["os"],
                incoming.get("os_confidence", ""))
        if include_platform_watch and "watch_processes" in incoming:
            config_manager.set_device_watch_processes(
                target_id, incoming["watch_processes"])
        if include_batches and incoming.get("batches"):
            config_manager.set_device_batches(target_id, incoming["batches"])
            config_manager.set_device_allow_batch(
                target_id, incoming["allow_batch"])
        if row.action == ACTION_NEW and row.api_key:
            config_manager.set_device_api_key(target_id, row.api_key)

        if row.action == ACTION_NEW:
            stats["new"] += 1
        elif row.changes:
            stats["updated"] += 1
        else:
            stats["unchanged"] += 1
    return stats


def read_import_file(path: str) -> tuple[list[Any] | None, str, str]:
    """Read an export file; ``(entries, "", "")`` or ``(None, err_key, detail)``.

    ``err_key`` is a translation-key fragment (``read_error`` /
    ``invalid_format``) so the caller can format it under the existing
    ``dialog.import.error.title`` dialog; ``detail`` carries the OS/JSON
    reason for ``read_error`` ("" otherwise).
    """
    import json
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        return None, "read_error", str(exc)
    if not isinstance(data, list):
        return None, "invalid_format", ""
    return data, "", ""


def public_local_entries(config_manager: Any) -> list[dict]:
    """Public ``get_devices``-shaped copies of the local device list.

    This is what a "Push to Host" (protocol v13) puts on the wire: the
    allowlist fields a host service also exposes, with ``password``,
    ``api_key`` and the internal ``id`` left out — secrets never leave this
    machine, and the target keeps its own passwords. Values are copied as
    the local config holds them; the host service re-validates and re-bounds
    every field on its side.
    """
    out: list[dict] = []
    for dev in config_manager.get_devices():
        name = str(dev.get("name", "")).strip()
        mac = str(dev.get("mac", "")).strip()
        if not name or not mac:
            continue
        entry: dict[str, Any] = {"name": name, "mac": mac.upper()}
        for key in ("ip", "username"):
            value = str(dev.get(key, "") or "").strip()
            if value:
                entry[key] = value
        entry["enabled"] = bool(dev.get("enabled", True))
        for key in ("shutdown_method", "rdp_auth_level", "rustdesk_id",
                    "os", "os_confidence"):
            if dev.get(key) not in (None, ""):
                entry[key] = dev[key]
        watch = list(ConfigManager.get_device_watch_processes(dev))
        if watch:
            entry["watch_processes"] = watch
        batches = [dict(b) for b in ConfigManager.get_device_batches(dev)]
        if batches:
            entry["batches"] = batches
            entry["allow_batch"] = bool(dev.get("allow_batch", False))
        out.append(entry)
    return out
