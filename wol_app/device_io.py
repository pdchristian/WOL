"""Device import/export for the modern UI.

The functions show their own file dialogs and result message boxes (with
*parent* as owner) and report success via return values, so callers can
simply call them and refresh their views afterwards.
"""

import json
from typing import Any

from PyQt6.QtWidgets import QDialog, QFileDialog, QMessageBox

from wol_app.config import API_KEY_ENC_PREFIX, ConfigManager
from wol_app.crypto import encrypt_password
from wol_app.device_merge import (
    plan_merge,
    read_import_file,
    sanitize_watch_processes,
)
from wol_app.translations import Translations
from wol_app.views.merge_dialog import MergeWizardDialog


def _export_api_key(api_key: str) -> str:
    """Return the export form of a dashboard API key ("" when unset)."""
    clean = ConfigManager.get_device_api_key({"api_key": api_key})
    if not clean:
        return ""
    return API_KEY_ENC_PREFIX + encrypt_password(clean)


def export_devices(config_manager: Any, parent=None) -> bool:
    """Export configured devices to a JSON file.

    Returns True when the export succeeded (view should refresh is not
    required — export does not modify data).
    """
    file_path, _ = QFileDialog.getSaveFileName(
        parent, Translations.tr("dialog.export.title"), "", "JSON Files (*.json)"
    )
    if not file_path:
        return False

    devices = config_manager.get_devices()
    # Export only relevant fields (exclude internal/status fields).
    # Passwords are encrypted in the export file for security.
    export_data = []
    for dev in devices:
        entry = {
            "name": dev.get("name", ""),
            "mac": dev.get("mac", ""),
            "ip": dev.get("ip", ""),
            "username": dev.get("username", ""),
            "password": encrypt_password(dev.get("password", "")),
            "enabled": dev.get("enabled", True),
        }
        # Dashboard batches (scripts may contain credentials, just like the
        # password field — they travel with the device).
        batches = dev.get("batches") or []
        if batches:
            entry["batches"] = batches
            entry["allow_batch"] = bool(dev.get("allow_batch", False))
        # Watched processes (dashboard service chips, host protocol v3+).
        watch = sanitize_watch_processes(dev.get("watch_processes"))
        if watch:
            entry["watch_processes"] = watch
        # Dashboard API key (inference probes, host protocol v10+). Stored
        # encrypted with the explicit "enc:" marker, like the config file.
        api_key = _export_api_key(dev.get("api_key", ""))
        if api_key:
            entry["api_key"] = api_key
        export_data.append(entry)

    try:
        with open(file_path, "w") as f:
            json.dump(export_data, f, indent=2)
        QMessageBox.information(
            parent,
            Translations.tr("dialog.export.success.title"),
            Translations.tr("dialog.export.success.message", count=len(export_data), path=file_path),
        )
        return True
    except OSError as e:
        QMessageBox.critical(
            parent,
            Translations.tr("dialog.export.error.title"),
            Translations.tr("dialog.export.error.message", error=str(e)),
        )
        return False


def import_devices(config_manager: Any, parent=None) -> bool:
    """Import devices from a JSON file through the merge wizard.

    The file is never applied blindly: the same preview → apply → result
    wizard used by "Load from Host" shows every add / update / skip. An
    existing device always keeps its own password and API key — those two
    fields are only taken from the file for brand-new devices — and
    nothing is ever deleted. Returns True when at least one device was
    added or updated.
    """
    file_path, _ = QFileDialog.getOpenFileName(
        parent, Translations.tr("dialog.import.title"), "", "JSON Files (*.json)"
    )
    if not file_path:
        return False

    entries, err_key, detail = read_import_file(file_path)
    if err_key:
        message = (Translations.tr("dialog.import.invalid_format")
                   if err_key == "invalid_format"
                   else Translations.tr("dialog.import.read_error", error=detail))
        QMessageBox.critical(
            parent, Translations.tr("dialog.import.error.title"), message)
        return False

    rows = plan_merge(config_manager.get_devices(), entries,
                      apply_passwords=True)
    wizard = MergeWizardDialog(
        config_manager, rows, source_label=file_path, source_kind="import",
        batches_default=True, apply_passwords=True, parent=parent)
    if wizard.exec() != QDialog.DialogCode.Accepted:
        return False
    return wizard.applied_total > 0
