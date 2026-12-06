"""Modern UI: "Verwalten" screen (device management + network scan).

Layout (top to bottom):

1. Section "Geräte-Verwaltung": toolbar (add / import / export / search)
   and a panel of fixed-height device rows: colored status dot, name,
   mono "IP · MAC" and edit/delete tile buttons.
   Scrolling happens via the page scrollbar, like the scan results.
2. Section "Netzwerk-Scan": interface checkboxes stacked vertically +
   primary scan button, progress bar and a results panel whose rows show
   a status dot, the hostname and a mono line "IPv4 · MAC" with an
   "Hinzufügen" button.
3. Section "Inferenz-Erreichbarkeit": probes every watched API port
   **from this machine** (:class:`wol_app.metrics_worker.InferenceCheckWorker`)
   and shows per device whether the port is reachable, whether the configured
   API key is accepted and whether ``/metrics`` is readable — the three things
   the Host Service's own loopback measurement cannot answer. Results are
   stored via :meth:`wol_app.config.ConfigManager.set_inference_check` and drive
   the red struck-through bolt in the devices view.

All persistence goes through the shared ``ConfigManager``; the modern
``ModernDeviceDialog`` is used for add/edit, while workers and helpers come
from ``ScanWorker``, :mod:`wol_app.app_core`, :mod:`wol_app.device_io` and
:mod:`wol_app.inference_probe`.
"""

from datetime import datetime
from typing import Any

from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from wol_app.app_core import (
    HEADLESS_MODE,
    StatusWorker,
    _track_thread,
    release_finished_thread,
    retire_thread,
)
from wol_app.device_io import export_devices, import_devices
from wol_app.inference_probe import (
    is_unreachable,
    mask_key,
    verdict_severity,
    watch_port,
    watch_signature,
)
from wol_app.metrics_worker import InferenceCheckWorker
from wol_app.network_scanner import (
    get_dns_servers_for_interface,
    get_local_interfaces,
    is_real_interface,
    subnet_label,
)
from wol_app.scan_worker import ScanWorker
from wol_app.translations import Translations
from wol_app.utils import (
    OS_LABEL_KEYS,
    normalize_os,
    os_display_text,
)
from wol_app.views.device_edit_dialog import ModernDeviceDialog
from wol_app.views.load_devices_dialog import LoadDevicesDialog
from wol_app.views.push_devices_dialog import PushDevicesDialog
from wol_app.widgets.toggle_switch import ToggleWithLabel
from wol_app.wol_engine import WOLEngine

# Fixed height of one device / scan result row (px)
ROW_HEIGHT = 64


class ScanResultRow(QWidget):
    """One discovered host: dot · hostname / mono IPv4 · MAC · OS · [Hinzufügen]."""

    add_requested = pyqtSignal(dict)  # host dict from the scanner

    def __init__(self, host: dict, parent=None) -> None:
        super().__init__(parent)
        self.host = host
        self.setObjectName("scanRow")
        self.setFixedHeight(ROW_HEIGHT)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 10, 18, 10)
        layout.setSpacing(16)

        # All discovered hosts answered a ping -> online dot
        self.dot = QLabel()
        self.dot.setObjectName("dotOnline")
        self.dot.setFixedSize(10, 10)
        layout.addWidget(self.dot)

        info = QVBoxLayout()
        info.setSpacing(2)
        hostname = host.get("hostname", "Unknown")
        title = QLabel(hostname)
        title.setObjectName("rowTitle")
        mono_parts = [host.get("ipv4", ""), host.get("mac", "Unknown")]
        os_text = os_display_text(host.get("os", ""), host.get("os_confidence", ""))
        if os_text:
            mono_parts.append(os_text)
        mono = QLabel(" · ".join(mono_parts))
        mono.setObjectName("rowMono")
        info.addWidget(title)
        info.addWidget(mono)
        layout.addLayout(info)

        layout.addStretch()

        self.add_btn = QPushButton(Translations.tr("modern.manage.button.add"))
        self.add_btn.setObjectName("wakeButton")
        self.add_btn.clicked.connect(lambda: self.add_requested.emit(self.host))
        layout.addWidget(self.add_btn)

    def retranslate(self) -> None:
        self.add_btn.setText(Translations.tr("modern.manage.button.add"))


class DeviceRow(QWidget):
    """One configured device: dot · name / mono IP · MAC · OS · action tiles."""

    edit_requested = pyqtSignal(str)
    delete_requested = pyqtSignal(str)

    def __init__(self, device: dict, status: str, parent=None) -> None:
        super().__init__(parent)
        self.device_id: str = device["id"]
        self.setObjectName("deviceRow")
        self.setFixedHeight(ROW_HEIGHT)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 10, 18, 10)
        layout.setSpacing(14)

        # Colored status dot (same look as the scan result rows)
        self.dot = QLabel()
        self.dot.setFixedSize(10, 10)
        layout.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)

        info = QVBoxLayout()
        info.setSpacing(2)
        self.title = QLabel(device.get("name", ""))
        # Disabled devices render the name dimmed
        self.title.setObjectName(
            "rowTitle" if device.get("enabled", True) else "rowTitleDisabled")
        ip = device.get("ip", "")
        mac = device.get("mac", "")
        mono_parts = [p for p in (ip, mac) if p]
        # Stored platform from the last scan ("" when never detected)
        os_label_key = OS_LABEL_KEYS.get(normalize_os(device.get("os")))
        if os_label_key:
            mono_parts.append(Translations.tr(os_label_key))
        self.mono = QLabel(" · ".join(mono_parts))
        self.mono.setObjectName("rowMono")
        info.addWidget(self.title)
        info.addWidget(self.mono)
        layout.addLayout(info)

        layout.addStretch()

        self.set_status(status)

        # Action tiles — exactly 36 px, icon vertically centered.
        # setFixedSize() is required in addition to the QSS min/max rules:
        # the emoji glyph + inherited button padding would otherwise inflate
        # the button beyond the QSS max-height.
        self.edit_btn = QPushButton("✏️")
        self.edit_btn.setObjectName("tileButton")
        self.edit_btn.setFixedSize(36, 36)
        self.edit_btn.setToolTip(Translations.tr("device_manager.button.edit"))
        self.edit_btn.clicked.connect(lambda: self.edit_requested.emit(self.device_id))
        layout.addWidget(self.edit_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.delete_btn = QPushButton("🗑️")
        self.delete_btn.setObjectName("tileDanger")
        self.delete_btn.setFixedSize(36, 36)
        self.delete_btn.setToolTip(Translations.tr("device_manager.button.delete"))
        self.delete_btn.clicked.connect(lambda: self.delete_requested.emit(self.device_id))
        layout.addWidget(self.delete_btn, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_status(self, status: str) -> None:
        """Update the color of the status dot (objectName selects the style)."""
        self.dot.setToolTip(Translations.tr(f"status.{status}"))
        new_name = {"online": "dotOnline", "offline": "dotOffline"}.get(status, "dotUnknown")
        if self.dot.objectName() != new_name:
            self.dot.setObjectName(new_name)
            # Re-polish so the stylesheet rule for the new object name applies
            style = self.dot.style()
            style.unpolish(self.dot)
            style.polish(self.dot)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        self.edit_requested.emit(self.device_id)

    def retranslate(self, status: str | None = None) -> None:
        self.edit_btn.setToolTip(Translations.tr("device_manager.button.edit"))
        self.delete_btn.setToolTip(Translations.tr("device_manager.button.delete"))


#: Reachability verdict -> (status dot, verdict label) QSS object names.
#: Green = all steps measured clean. Amber (``dotUnknown`` is the amber token)
#: = a note the user can act on without a network fix: no key configured,
#: unreadable ``/metrics``, a rejected key, a server that refuses the device
#: name, or a watched service that is simply not started on the target.
#: Red = this machine cannot use the endpoint at all — the state that also
#: turns the bolt in the devices view red-struck ("blocked").
_VERDICT_STYLE = {
    "ok": ("dotOnline", "inferOk"),
    "open_no_key": ("dotUnknown", "inferNote"),
    "metrics_unreadable": ("dotUnknown", "inferNote"),
    "key_missing": ("dotUnknown", "inferNote"),
    "key_rejected": ("dotUnknown", "inferNote"),
    "host_reject": ("dotUnknown", "inferNote"),
    "host_unknown": ("dotUnknown", "inferNote"),
    "not_started": ("dotUnknown", "inferNote"),
    "not_api": ("dotOffline", "inferBad"),
    "unresolved": ("dotOffline", "inferBad"),
    "blocked_net": ("dotOffline", "inferBad"),
    "blocked": ("dotOffline", "inferBad"),   # verdict name written by 2.7.0
}

#: The three marks of the detail sheet. Text, not colour: the same sheet is
#: copied into the clipboard report and must read the same in both display
#: modes (and for colour-blind users).
_MARK_OK, _MARK_BAD, _MARK_NA = "✓", "✕", "–"


def _repolish(widget: QWidget) -> None:
    """Re-apply the stylesheet after an objectName change."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)


def _set_style_name(widget: QWidget, name: str) -> None:
    """Point *widget* at the QSS rule of *name* (re-polish when it changed)."""
    if widget.objectName() != name:
        widget.setObjectName(name)
        _repolish(widget)


def verdict_label(verdict: str) -> str:
    """Translated one-liner for a verdict ("" = nothing measured yet)."""
    if not verdict:
        return "—"
    return Translations.tr(f"modern.manage.infer.verdict.{verdict}")


def worst_port_entry(result: "dict | None") -> dict:
    """The per-port probe result that decided a device verdict ({} = none).

    The hints are per-port text, so the tooltip of a device row needs the one
    port whose verdict the device summary picked — not simply the first port.
    """
    ports = (result or {}).get("ports") or {}
    worst: dict = {}
    for res in ports.values():
        if isinstance(res, dict) and (
                not worst
                or verdict_severity(str(res.get("verdict", "")))
                > verdict_severity(str(worst.get("verdict", "")))):
            worst = res
    return worst


def verdict_hint(verdict: str, ip: str = "", port: int = 0,
                 address: str = "") -> str:
    """What to check for a verdict — the actionable half of the feature.

    *address* is the numeric address a name-bound server answered under (see
    the ``host_reject`` verdict), so the hint can name what to type instead.
    """
    if not verdict:
        return ""
    return Translations.tr(
        f"modern.manage.infer.hint.{verdict}", ip=ip, port=port,
        address=address)


def host_step_text(facts: "dict | None", host_ok: bool) -> str:
    """One line of what the **target** reports about the watched port.

    This is the half the Host Service measures and this PC cannot see: is the
    watched process running, is its API port listening *there*. It is what
    turns "the port did not answer" into either "service not started" or
    "service started, but not reachable over the network".
    """
    if not isinstance(facts, dict) or not facts:
        if not host_ok:
            return Translations.tr("modern.manage.infer.step.host.noanswer")
        return Translations.tr("modern.manage.infer.step.host.noreport")
    run = Translations.tr(
        "modern.manage.infer.step.host.running" if facts.get("running")
        else "modern.manage.infer.step.host.stopped")
    port = Translations.tr(
        "modern.manage.infer.step.host.listening" if facts.get("api_port_open")
        else "modern.manage.infer.step.host.closed")
    return f"{run} · {port}"


def probe_step_lines(result: dict, host: str = "",
                     host_ok: bool = True) -> "list[tuple[str, str, str]]":
    """``(mark, step label, detail)`` for the steps of one probed port.

    Shared by the detail sheet and the copied report, so both say exactly the
    same thing. *result* is one entry of
    :func:`wol_app.inference_probe.probe_endpoint`; *host_ok* says whether the
    Host Service of the device answered at all (a fact the report needs even
    when no port facts came back).
    """
    tcp = str(result.get("tcp", ""))
    status = result.get("status")
    key = str(result.get("key", "-"))
    metrics = str(result.get("metrics", "skipped"))
    ms = result.get("ms") or {}
    facts = result.get("host") if isinstance(result.get("host"), dict) else {}

    def _ms(phase: str) -> str:
        value = ms.get(phase)
        return f"{value} ms" if isinstance(value, int) else ""

    def _joined(*parts: str) -> str:
        return " · ".join(p for p in parts if p)

    if facts:
        host_mark = _MARK_OK if facts.get("api_port_open") else _MARK_NA
    else:
        host_mark = _MARK_NA
    host_detail = host_step_text(facts, host_ok)

    address_mark = _MARK_BAD if tcp == "unresolved" else _MARK_OK
    if tcp == "ok":
        tcp_mark, tcp_detail = _MARK_OK, _ms("tcp")
    elif tcp == "timeout":
        elapsed = _ms("tcp")
        tcp_mark = _MARK_BAD
        tcp_detail = f"timeout ({elapsed})" if elapsed else "timeout"
    elif tcp in ("refused", "error"):
        tcp_mark, tcp_detail = _MARK_BAD, tcp
    else:
        tcp_mark, tcp_detail = _MARK_NA, ""

    if status == 200:
        http_mark, http_detail = _MARK_OK, _joined("200", _ms("http"))
    elif status is None:
        http_mark, http_detail = (_MARK_NA if tcp != "ok" else _MARK_BAD, "")
    else:
        http_mark, http_detail = _MARK_BAD, _joined(str(status), _ms("http"))

    key_mark = {"ok": _MARK_OK, "open": _MARK_OK,
                "rejected": _MARK_BAD, "missing": _MARK_BAD}.get(key, _MARK_NA)
    key_detail = {"ok": str(result.get("key_mask", "")),
                  "open": "",
                  "rejected": "401", "missing": "401"}.get(key, "")

    if metrics == "ok":
        metrics_mark, metrics_detail = _MARK_OK, _ms("metrics")
    elif metrics == "unreadable":
        metrics_mark, metrics_detail = _MARK_BAD, ""
    else:
        metrics_mark, metrics_detail = _MARK_NA, ""

    return [
        (host_mark, Translations.tr("modern.manage.infer.step.host"),
         host_detail),
        # A rejected name is shown where it belongs: the name this PC used, and
        # the address that did answer under it (host_reject).
        (address_mark, Translations.tr("modern.manage.infer.step.address"),
         _joined(host, str(result.get("address", "")))),
        (tcp_mark, Translations.tr("modern.manage.infer.step.tcp"), tcp_detail),
        (http_mark, Translations.tr("modern.manage.infer.step.http"), http_detail),
        (key_mark, Translations.tr("modern.manage.infer.step.key"), key_detail),
        (metrics_mark, Translations.tr("modern.manage.infer.step.metrics"),
         metrics_detail),
    ]


class InferenceCheckRow(QWidget):
    """One watch-configured device in the reachability section.

    Layout mirrors :class:`DeviceRow`: dot · name / mono IP · ports · masked
    key — verdict label — details tile. The dot and the label are repainted by
    :meth:`set_result`; while nothing is measured the label shows an em dash.
    """

    details_requested = pyqtSignal(str)  # device id

    def __init__(self, device: dict, ports: "list[int]", api_key: str,
                 parent=None) -> None:
        super().__init__(parent)
        self.device_id: str = device["id"]
        self.name: str = device.get("name", "") or self.device_id
        self.ip: str = device.get("ip", "")
        self.ports: list[int] = list(ports)
        self.api_key: str = api_key
        self.result: dict = {}
        self.setObjectName("deviceRow")
        self.setFixedHeight(ROW_HEIGHT)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 10, 18, 10)
        layout.setSpacing(14)

        self.dot = QLabel()
        self.dot.setObjectName("dotUnknown")
        self.dot.setFixedSize(10, 10)
        layout.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)

        info = QVBoxLayout()
        info.setSpacing(2)
        self.title = QLabel(self.name)
        self.title.setObjectName("rowTitle")
        mono_parts = [self.ip, " ".join(f":{p}" for p in self.ports)]
        if api_key:
            mono_parts.append(mask_key(api_key))
        self.mono = QLabel(" · ".join(p for p in mono_parts if p))
        self.mono.setObjectName("rowMono")
        info.addWidget(self.title)
        info.addWidget(self.mono)
        layout.addLayout(info)

        layout.addStretch()

        self.verdict = QLabel("—")
        self.verdict.setObjectName("inferNote")
        layout.addWidget(self.verdict, 0, Qt.AlignmentFlag.AlignVCenter)

        self.details_btn = QPushButton("ℹ️")
        self.details_btn.setObjectName("tileButton")
        self.details_btn.setFixedSize(36, 36)
        self.details_btn.setEnabled(False)
        self.details_btn.setToolTip(
            Translations.tr("modern.manage.infer.details"))
        self.details_btn.clicked.connect(
            lambda: self.details_requested.emit(self.device_id))
        layout.addWidget(self.details_btn, 0, Qt.AlignmentFlag.AlignVCenter)

    # ── Result ───────────────────────────────────────────────────────────

    def set_result(self, result: "dict | None") -> None:
        """Paint one probe outcome (``probe_device()`` output, or None)."""
        self.result = result if isinstance(result, dict) else {}
        verdict = str(self.result.get("verdict", ""))
        dot_name, label_name = _VERDICT_STYLE.get(
            verdict, ("dotUnknown", "inferNote"))
        _set_style_name(self.dot, dot_name)
        _set_style_name(self.verdict, label_name)
        self.verdict.setText(verdict_label(verdict))
        self.verdict.setToolTip(self._tooltip())
        self.details_btn.setEnabled(bool(self.result.get("ports")))

    def _tooltip(self) -> str:
        """Per-port verdicts plus the remediation hint of the worst one."""
        ports = self.result.get("ports") or {}
        lines = [
            f":{port} — {verdict_label(str(res.get('verdict', '')))}"
            for port, res in sorted(ports.items(), key=lambda kv: int(kv[0]))
            if isinstance(res, dict)
        ]
        worst = worst_port_entry(self.result)
        hint = verdict_hint(str(self.result.get("verdict", "")), self.ip,
                            self.ports[0] if self.ports else 0,
                            address=str(worst.get("address", "")))
        if hint:
            lines.append(hint)
        return "\n".join(lines)

    def retranslate(self) -> None:
        self.details_btn.setToolTip(
            Translations.tr("modern.manage.infer.details"))
        if self.result:
            self.verdict.setText(verdict_label(
                str(self.result.get("verdict", ""))))
            self.verdict.setToolTip(self._tooltip())


class InferenceDetailsDialog(QDialog):
    """Detail sheet of one device: six steps per port + what to fix.

    The point of the sheet is the contrast the Host Service cannot show: what
    the target sees of its own API (loopback, reported by the bolt) versus what
    **this PC** sees over the LAN. That line plus the concrete commands to
    check are why this exists at all.
    """

    def __init__(self, row: InferenceCheckRow, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(Translations.tr(
            "modern.manage.infer.detail.title", device=row.name))
        self.setMinimumWidth(620)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(12)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setSpacing(10)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        ports = row.result.get("ports") or {}
        for port_key, res in sorted(ports.items(), key=lambda kv: int(kv[0])):
            if not isinstance(res, dict):
                continue
            head = QLabel(f":{port_key} · {verdict_label(str(res.get('verdict', '')))}")
            head.setObjectName("rowTitle")
            body_layout.addWidget(head)
            for mark, label, detail in probe_step_lines(
                    res, row.ip, host_ok=bool(row.result.get("host_ok"))):
                text = f"{mark}  {label}"
                if detail:
                    text += f" — {detail}"
                line = QLabel(text)
                line.setObjectName("rowMono")
                body_layout.addWidget(line)
            hint = verdict_hint(str(res.get("verdict", "")), row.ip,
                                int(port_key),
                                address=str(res.get("address", "")))
            if hint:
                hint_label = QLabel(hint)
                hint_label.setObjectName("fieldHint")
                hint_label.setWordWrap(True)
                body_layout.addWidget(hint_label)
            sep = QWidget()
            sep.setObjectName("rowSeparator")
            sep.setFixedHeight(1)
            body_layout.addWidget(sep)

        if not ports:
            empty = QLabel(Translations.tr("modern.manage.infer.info.initial"))
            empty.setObjectName("pageSubtitle")
            empty.setWordWrap(True)
            body_layout.addWidget(empty)

        close = QPushButton(Translations.tr("dialog.button.close"))
        close.setObjectName("primaryButton")
        close.clicked.connect(self.accept)
        outer.addWidget(close)


class ManageView(QWidget):
    """The modern "Verwalten" screen."""

    devices_changed = pyqtSignal()  # device list changed (add/delete/import)

    # A reachability check finished — the main window lets the devices view
    # re-derive its bolts so the new "blocked" state shows without a restart.
    inference_check_changed = pyqtSignal()

    def __init__(self, config_manager: Any, parent=None) -> None:
        super().__init__(parent)
        self.config: Any = config_manager
        self.engine: WOLEngine = WOLEngine(config_manager)
        self._scan_thread: QThread | None = None
        self._scan_worker: ScanWorker | None = None
        self._status_thread: QThread | None = None
        self._status_worker: StatusWorker | None = None
        self._scan_results: list[dict] = []
        # Inference reachability (section 3): one probe worker per run, results
        # cached per device so the rows can be rebuilt (language switch, device
        # edit) without probing again, and _infer_checked makes the automatic
        # first run happen once per session.
        self._infer_thread: QThread | None = None
        self._infer_worker: InferenceCheckWorker | None = None
        self._infer_results: dict[str, dict] = {}
        self._infer_rows: dict[str, InferenceCheckRow] = {}
        self._infer_targets_map: dict[str, dict] = {}
        self._infer_done = 0
        self._infer_checked = False

        self._setup_ui()
        self._refresh_device_list()

    # ── UI construction ──────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)

        content = QWidget()
        content.setObjectName("pageContent")
        content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(32, 26, 32, 26)
        layout.setSpacing(14)

        # ── Page header ──
        self.title = QLabel(Translations.tr("modern.manage.title"))
        self.title.setObjectName("pageTitle")
        self.subtitle = QLabel(Translations.tr("modern.manage.subtitle"))
        self.subtitle.setObjectName("pageSubtitle")
        layout.addWidget(self.title)
        layout.addWidget(self.subtitle)
        layout.addSpacing(10)

        # ── Section 1: Geräte-Verwaltung ──
        self.devices_heading = QLabel(Translations.tr("modern.manage.section.devices"))
        self.devices_heading.setObjectName("sectionHeading")
        layout.addWidget(self.devices_heading)

        dev_toolbar = QHBoxLayout()
        dev_toolbar.setSpacing(10)

        self.add_btn = QPushButton(Translations.tr("device_manager.button.add"))
        self.add_btn.setObjectName("primaryButton")
        self.add_btn.clicked.connect(self._add_device)
        dev_toolbar.addWidget(self.add_btn)

        self.load_btn = QPushButton(Translations.tr("device_manager.button.load"))
        self.load_btn.setToolTip(Translations.tr("device_manager.button.load.tip"))
        self.load_btn.clicked.connect(self._load_from_host)
        dev_toolbar.addWidget(self.load_btn)

        self.push_btn = QPushButton(Translations.tr("device_manager.button.push"))
        self.push_btn.setToolTip(Translations.tr("device_manager.button.push.tip"))
        self.push_btn.clicked.connect(self._push_to_hosts)
        dev_toolbar.addWidget(self.push_btn)

        self.import_btn = QPushButton(Translations.tr("device_manager.button.import"))
        self.import_btn.clicked.connect(self._import_devices)
        dev_toolbar.addWidget(self.import_btn)

        self.export_btn = QPushButton(Translations.tr("device_manager.button.export"))
        self.export_btn.clicked.connect(self._export_devices)
        dev_toolbar.addWidget(self.export_btn)

        dev_toolbar.addStretch()

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(Translations.tr("ui.search_devices_placeholder"))
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._refresh_device_list)
        self.search_input.setFixedWidth(260)
        dev_toolbar.addWidget(self.search_input)
        layout.addLayout(dev_toolbar)

        # Device list panel (fixed-height rows; page scrollbar scrolls)
        self.device_panel = QWidget()
        self.device_panel.setObjectName("panel")
        self.device_list_layout = QVBoxLayout(self.device_panel)
        self.device_list_layout.setContentsMargins(0, 0, 0, 0)
        self.device_list_layout.setSpacing(0)
        layout.addWidget(self.device_panel)
        layout.addSpacing(18)

        # ── Section 2: Netzwerk-Scan ──
        self.scan_heading = QLabel(Translations.tr("modern.manage.section.scan"))
        self.scan_heading.setObjectName("sectionHeading")
        layout.addWidget(self.scan_heading)

        # Interface toggles stacked vertically (dummy APIPA/virtual ranges hidden)
        iface_col = QVBoxLayout()
        iface_col.setSpacing(6)
        self.iface_checkboxes: list[ToggleWithLabel] = []
        self._ifaces: list[dict] = [
            iface for iface in get_local_interfaces()
            if is_real_interface(iface["ip"])
        ]
        for idx, iface in enumerate(self._ifaces):
            dns_servers = get_dns_servers_for_interface(iface["ip"])
            # Whole subnet (e.g. 192.168.2.0/24) instead of the adapter address
            label_text = subnet_label(iface["ip"], iface["netmask"])
            if dns_servers:
                label_text += f"  |  {Translations.tr('scan_dialog.dns_server', dns=dns_servers[0])}"
            cb = ToggleWithLabel(label_text, checked=idx == 0)
            self.iface_checkboxes.append(cb)
            iface_col.addWidget(cb)

        scan_col = QVBoxLayout()
        scan_col.setSpacing(10)
        scan_col.addLayout(iface_col)

        # "Scan starten" bottom-left, search field right of it (like device mgmt)
        scan_actions = QHBoxLayout()
        scan_actions.setSpacing(10)
        self.scan_btn = QPushButton(Translations.tr("modern.manage.button.scan"))
        self.scan_btn.setObjectName("primaryButton")
        self.scan_btn.clicked.connect(self._start_scan)
        scan_actions.addWidget(self.scan_btn)

        # Platform detection toggle (same semantics as the scan options)
        self.os_detect_toggle = ToggleWithLabel(
            Translations.tr("scan_dialog.opt.detect_os"), checked=True)
        self.os_detect_toggle.setToolTip(
            Translations.tr("scan_dialog.opt.detect_os_tooltip"))
        scan_actions.addWidget(self.os_detect_toggle)

        scan_actions.addStretch()

        self.result_search = QLineEdit()
        self.result_search.setPlaceholderText(Translations.tr("scan_dialog.search_placeholder"))
        self.result_search.setClearButtonEnabled(True)
        self.result_search.textChanged.connect(self._render_results)
        self.result_search.setFixedWidth(260)
        self.result_search.hide()  # Appears together with the results
        scan_actions.addWidget(self.result_search)
        scan_col.addLayout(scan_actions)

        layout.addLayout(scan_col)

        self.scan_info = QLabel(Translations.tr("scan_dialog.info.initial"))
        self.scan_info.setObjectName("pageSubtitle")
        layout.addWidget(self.scan_info)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)

        # Results panel (rows added dynamically)
        self.results_panel = QWidget()
        self.results_panel.setObjectName("panel")
        self.results_panel.setVisible(False)
        self.results_layout = QVBoxLayout(self.results_panel)
        self.results_layout.setContentsMargins(0, 0, 0, 0)
        self.results_layout.setSpacing(0)
        layout.addWidget(self.results_panel)
        layout.addSpacing(18)

        # ── Section 3: Inferenz-Erreichbarkeit ──
        # Measured FROM THIS PC — the deliberate counterpart of the Host
        # Service's loopback probes, which cannot see firewalls, a
        # 127.0.0.1-only bind or a wrong port (see wol_app/inference_probe.py).
        self.infer_heading = QLabel(Translations.tr("modern.manage.infer.title"))
        self.infer_heading.setObjectName("sectionHeading")
        layout.addWidget(self.infer_heading)

        self.infer_subtitle = QLabel(Translations.tr("modern.manage.infer.subtitle"))
        self.infer_subtitle.setObjectName("pageSubtitle")
        self.infer_subtitle.setWordWrap(True)
        layout.addWidget(self.infer_subtitle)

        infer_actions = QHBoxLayout()
        infer_actions.setSpacing(10)
        self.infer_btn = QPushButton(Translations.tr("modern.manage.infer.button.run"))
        self.infer_btn.setObjectName("primaryButton")
        self.infer_btn.clicked.connect(self._start_inference_check)
        infer_actions.addWidget(self.infer_btn)

        self.infer_copy_btn = QPushButton(
            Translations.tr("modern.manage.infer.button.copy"))
        self.infer_copy_btn.setObjectName("smallButton")
        self.infer_copy_btn.setEnabled(False)
        self.infer_copy_btn.clicked.connect(self._copy_inference_report)
        infer_actions.addWidget(self.infer_copy_btn)
        infer_actions.addStretch()
        layout.addLayout(infer_actions)

        self.infer_info = QLabel(Translations.tr("modern.manage.infer.info.initial"))
        self.infer_info.setObjectName("pageSubtitle")
        layout.addWidget(self.infer_info)

        self.infer_summary = QLabel("")
        self.infer_summary.setObjectName("pageSubtitle")
        layout.addWidget(self.infer_summary)

        self.infer_panel = QWidget()
        self.infer_panel.setObjectName("panel")
        self.infer_panel.setVisible(False)
        self.infer_list_layout = QVBoxLayout(self.infer_panel)
        self.infer_list_layout.setContentsMargins(0, 0, 0, 0)
        self.infer_list_layout.setSpacing(0)
        layout.addWidget(self.infer_panel)

        self._refresh_infer_rows()
        layout.addStretch()

    def retranslate(self) -> None:
        """Re-apply all texts after a language switch."""
        self.title.setText(Translations.tr("modern.manage.title"))
        self.subtitle.setText(Translations.tr("modern.manage.subtitle"))
        self.scan_heading.setText(Translations.tr("modern.manage.section.scan"))
        self.devices_heading.setText(Translations.tr("modern.manage.section.devices"))
        self.scan_btn.setText(Translations.tr("modern.manage.button.scan"))
        self.add_btn.setText(Translations.tr("device_manager.button.add"))
        self.load_btn.setText(Translations.tr("device_manager.button.load"))
        self.load_btn.setToolTip(Translations.tr("device_manager.button.load.tip"))
        self.push_btn.setText(Translations.tr("device_manager.button.push"))
        self.push_btn.setToolTip(Translations.tr("device_manager.button.push.tip"))
        self.import_btn.setText(Translations.tr("device_manager.button.import"))
        self.export_btn.setText(Translations.tr("device_manager.button.export"))
        self.search_input.setPlaceholderText(Translations.tr("ui.search_devices_placeholder"))
        self.result_search.setPlaceholderText(Translations.tr("scan_dialog.search_placeholder"))
        for i in range(self.results_layout.count()):
            w = self.results_layout.itemAt(i).widget()
            if isinstance(w, ScanResultRow):
                w.retranslate()
        self.infer_heading.setText(Translations.tr("modern.manage.infer.title"))
        self.infer_subtitle.setText(Translations.tr("modern.manage.infer.subtitle"))
        self.infer_btn.setText(Translations.tr("modern.manage.infer.button.run"))
        self.infer_copy_btn.setText(Translations.tr("modern.manage.infer.button.copy"))
        for i in range(self.infer_list_layout.count()):
            w = self.infer_list_layout.itemAt(i).widget()
            if isinstance(w, InferenceCheckRow):
                w.retranslate()
        # Rebuild device rows so status/tooltip texts use the new language
        self._refresh_device_list()

    # ── Netzwerk-Scan ────────────────────────────────────────────────────

    def _selected_interfaces(self) -> list[dict]:
        return [
            iface for cb, iface in zip(self.iface_checkboxes, self._ifaces, strict=False)
            if cb.isChecked()
        ]

    def _start_scan(self) -> None:
        selected = self._selected_interfaces()
        if not selected:
            QMessageBox.warning(
                self,
                Translations.tr("scan_dialog.no_network_selected"),
                Translations.tr("scan_dialog.no_network_selected_msg"),
            )
            return
        if HEADLESS_MODE:
            return

        # Cancel a previous scan if still running
        if self._scan_thread is not None and self._scan_thread.isRunning():
            self._scan_thread.quit()
            self._scan_thread.wait(1000)
            if self._scan_thread.isRunning():
                # wait() timed out: replacing the attribute would drop the last
                # reference to a still-running QThread, and Qt answers that with
                # qFatal + abort (0xC0000409). Keep it alive until it ends.
                _track_thread(self._scan_thread)

        self._clear_results()
        self.results_panel.setVisible(True)
        self.result_search.clear()
        self.result_search.hide()
        self.progress_bar.show()
        self.progress_bar.setValue(0)
        self.scan_btn.setEnabled(False)
        self.scan_info.setText(Translations.tr("scan_dialog.scanning"))

        self._scan_worker = ScanWorker(
            selected, detect_os=self.os_detect_toggle.isChecked())
        thread = QThread()
        self._scan_thread = thread
        self._scan_worker.moveToThread(thread)
        thread.started.connect(self._scan_worker.run)
        self._scan_worker.progress.connect(self._on_scan_progress)
        self._scan_worker.finished.connect(self._on_scan_finished)
        self._scan_worker.finished.connect(thread.quit)

        thread.finished.connect(
            lambda t=thread, w=self._scan_worker: self._scan_thread_done(t, w))
        thread.start()

    def _scan_thread_done(self, thread: QThread, worker: QObject) -> None:
        """Release *thread*; only the newest scan may re-enable the button."""
        if release_finished_thread(self, "_scan_thread", thread, worker):
            self.scan_btn.setEnabled(True)

    def _on_scan_progress(self, message: str, current: int, total: int) -> None:
        self.scan_info.setText(message)
        if total > 0:
            self.progress_bar.setValue(int(current / total * 100))

    def _on_scan_finished(self, results: list) -> None:
        self.progress_bar.setValue(100)
        self.progress_bar.hide()
        self.scan_info.setText(
            Translations.tr("scan_dialog.complete", count=len(results))
        )
        self._scan_results = results
        self.result_search.show()
        self._render_results()

    def _filtered_results(self) -> list[dict]:
        query = self.result_search.text().strip().lower()
        if not query:
            return self._scan_results
        fields = ("hostname", "ipv4", "ipv6", "mac", "os")
        return [
            h for h in self._scan_results
            if any(query in str(h.get(f, "")).lower() for f in fields)
        ]

    def _render_results(self) -> None:
        """Rebuild the result rows, honouring the search filter."""
        results = self._filtered_results()
        self._clear_results()
        for idx, host in enumerate(results):
            row = ScanResultRow(host)
            row.add_requested.connect(self._add_scanned_device)
            self.results_layout.addWidget(row)
            if idx < len(results) - 1:
                sep = QWidget()
                sep.setObjectName("rowSeparator")
                sep.setFixedHeight(1)
                self.results_layout.addWidget(sep)
        self.results_panel.setVisible(bool(results) or bool(self._scan_results))

    def _clear_results(self) -> None:
        while self.results_layout.count():
            item = self.results_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _add_scanned_device(self, host: dict) -> None:
        """Open the device dialog pre-filled from a scan result."""
        hostname: str = host.get("hostname", "Unknown")
        ipv4: str = host.get("ipv4", "")
        mac: str = host.get("mac", "Unknown")

        if not mac or mac == "Unknown":
            reply: QMessageBox.StandardButton = QMessageBox.question(
                self,
                Translations.tr("scan_dialog.mac_unknown"),
                Translations.tr(
                    "scan_dialog.mac_unknown_msg", hostname=hostname, ip=ipv4
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            mac = "00:00:00:00:00:00"  # Placeholder

        for dev in self.config.get_devices():
            if dev.get("mac", "").upper() == mac.upper():
                QMessageBox.warning(
                    self,
                    Translations.tr("scan_dialog.already_exists"),
                    Translations.tr("scan_dialog.already_exists_msg", mac=mac),
                )
                return

        dialog = ModernDeviceDialog(
            self.config,
            parent=self,
            preset={"name": "" if hostname == "Unknown" else hostname,
                    "mac": mac, "ip": ipv4},
        )

        detected_os: str = host.get("os", "")
        detected_confidence: str = host.get("os_confidence", "")

        def on_saved(saved: dict) -> None:
            # The dialog has no platform field, so persist the scan result
            # here — including the confidence, which is what marks an
            # estimated platform with "~" in the device views.
            if detected_os and saved.get("id"):
                self.config.set_device_os(
                    saved["id"], detected_os, detected_confidence)
            self._on_devices_changed()

        dialog.device_saved.connect(on_saved)
        dialog.exec()

    # ── Geräte-Verwaltung ────────────────────────────────────────────────

    def _filtered_devices(self) -> list[dict]:
        query = self.search_input.text().strip().lower()
        devices = sorted(self.config.get_devices(), key=lambda d: d.get("name", ""))
        if not query:
            return devices
        fields = ("name", "mac", "ip", "username")
        return [
            d for d in devices
            if any(query in str(d.get(f, "")).lower() for f in fields)
        ]

    def _refresh_device_list(self) -> None:
        """Rebuild the device rows; keep cached statuses from the engine."""
        while self.device_list_layout.count():
            item = self.device_list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        devices = self._filtered_devices()
        for idx, device in enumerate(devices):
            status = self.engine.get_device_status(device["id"])
            row = DeviceRow(device, status)
            row.edit_requested.connect(self._edit_device)
            row.delete_requested.connect(self._delete_device)
            self.device_list_layout.addWidget(row)
            if idx < len(devices) - 1:
                sep = QWidget()
                sep.setObjectName("rowSeparator")
                sep.setFixedHeight(1)
                self.device_list_layout.addWidget(sep)

    def _device_rows(self) -> list[DeviceRow]:
        return [
            self.device_list_layout.itemAt(i).widget()
            for i in range(self.device_list_layout.count())
            if isinstance(self.device_list_layout.itemAt(i).widget(), DeviceRow)
        ]

    def _add_device(self) -> None:
        dialog = ModernDeviceDialog(self.config, parent=self)
        dialog.device_saved.connect(lambda _d: self._on_devices_changed())
        dialog.exec()

    def _edit_device(self, device_id: str) -> None:
        device = self.config.get_device_by_id(device_id)
        if device is None:
            return
        dialog = ModernDeviceDialog(self.config, device=device, parent=self)
        dialog.device_saved.connect(lambda _d: self._on_devices_changed())
        dialog.exec()

    def _delete_device(self, device_id: str) -> None:
        device = self.config.get_device_by_id(device_id)
        if device is None:
            return
        reply: QMessageBox.StandardButton = QMessageBox.question(
            self,
            Translations.tr("dialog.confirm_delete.title"),
            Translations.tr("dialog.confirm_delete.message", name=device["name"]),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.config.remove_device(device_id)
            # A verdict belongs to a device entry — drop it, otherwise the id
            # lives on in ui.inference_check forever.
            self.config.clear_inference_check(device_id)
            self._infer_results.pop(device_id, None)
            self._on_devices_changed()

    def _export_devices(self) -> None:
        export_devices(self.config, parent=self)

    def _import_devices(self) -> None:
        if import_devices(self.config, parent=self):
            self._on_devices_changed()

    def _load_from_host(self) -> None:
        """Pull a device list from another host's Host Service and merge it."""
        if HEADLESS_MODE:
            return
        dlg = LoadDevicesDialog(self.config, parent=self)
        dlg.exec()
        if getattr(dlg, "applied_total", 0) > 0:
            self._on_devices_changed()

    def _push_to_hosts(self) -> None:
        """Send this PC's device list to other hosts' Host Services.

        The local list is NOT changed by a push (the result page only mirrors
        what the targets report), so no refresh is needed afterwards.
        """
        if HEADLESS_MODE:
            return
        dlg = PushDevicesDialog(self.config, parent=self)
        dlg.exec()

    def _on_devices_changed(self) -> None:
        self._refresh_device_list()
        self.refresh_statuses()
        self._refresh_infer_rows()
        self.devices_changed.emit()

    # ── Inferenz-Erreichbarkeit ──────────────────────────────────────────
    #
    # The Host Service measures the inference API over loopback ON THE TARGET,
    # so the bolt in the devices view can never notice a host firewall, an API
    # bound to 127.0.0.1 only, a wrong port or a key the server rejects. This
    # section asks the same questions from the machine running the app; the
    # answer is stored per device and turns the bolt red-struck ("blocked").

    def _infer_targets(self) -> list:
        """Devices worth probing: enabled, an address, a watched API port **and
        Host Service credentials**.

        The credentials are not a nicety: without the target's own answer
        (``resolve_host_facts``) a failed connect cannot be told apart from a
        service that never started, so the check would report a guess. Devices
        without a Host Service are therefore not probed at all and named in the
        info line instead.
        """
        targets = []
        for device in self.config.get_devices():
            if not device.get("enabled", True):
                continue
            ip = device.get("ip", "")
            if not ip:
                continue
            entries = self.config.get_device_watch_processes(device)
            ports = sorted({p for p in (watch_port(e) for e in entries) if p})
            if not ports:
                continue
            if not self._has_host_service(device):
                continue
            targets.append({
                "id": device["id"],
                "ip": ip,
                "ports": ports,
                "api_key": self.config.get_device_api_key(device),
                "sig": watch_signature(entries),
                "watch": entries,
                "username": device.get("username", ""),
                "password": device.get("password", ""),
            })
        return targets

    def _skipped_without_host_service(self) -> list:
        """Devices that watch a port but have no Host Service credentials."""
        skipped = []
        for device in self.config.get_devices():
            if not device.get("enabled", True) or not device.get("ip", ""):
                continue
            entries = self.config.get_device_watch_processes(device)
            if not any(watch_port(e) for e in entries):
                continue
            if not self._has_host_service(device):
                skipped.append(device)
        return skipped

    @staticmethod
    def _has_host_service(device: dict) -> bool:
        """True when the Host Service of *device* can be asked (user + password).

        Same gate the inference sweep uses in the devices view: without both
        credentials every ``metrics`` request is rejected by the service, so
        its answer — and with it the whole diagnosis — is unavailable.
        """
        return bool(device.get("username", "") and device.get("password", ""))

    def _refresh_infer_rows(self) -> None:
        """Rebuild the rows from the current device list, keeping verdicts.

        Called on startup, after a device edit and on a language switch, so the
        port list of a row always matches the device entry while a finished
        check stays visible.
        """
        targets = self._infer_targets()
        while self.infer_list_layout.count():
            item = self.infer_list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._infer_rows = {}
        for idx, target in enumerate(targets):
            device = self.config.get_device_by_id(target["id"]) or {}
            row = InferenceCheckRow(device, target["ports"], target["api_key"])
            row.details_requested.connect(self._show_inference_details)
            row.set_result(self._infer_results.get(target["id"]))
            self.infer_list_layout.addWidget(row)
            self._infer_rows[target["id"]] = row
            if idx < len(targets) - 1:
                sep = QWidget()
                sep.setObjectName("rowSeparator")
                sep.setFixedHeight(1)
                self.infer_list_layout.addWidget(sep)
        nohost = self._skipped_without_host_service()
        self.infer_panel.setVisible(bool(targets))
        if not targets:
            self.infer_info.setText(Translations.tr(
                "modern.manage.infer.info.nohost" if nohost
                else "modern.manage.infer.info.none"))
        self._update_infer_summary()

    def _start_inference_check(self) -> None:
        """Probe every watched API port of every device (single-flight)."""
        if HEADLESS_MODE:
            return
        if self._infer_thread is not None and self._infer_thread.isRunning():
            return  # single-flight: never stack checks
        targets = self._infer_targets()
        if not targets:
            self.infer_info.setText(
                Translations.tr("modern.manage.infer.info.none"))
            return
        self._infer_checked = True
        # Keep the verdicts of devices that are not probed this round, but drop
        # the ones being re-measured so a stale row cannot hide a new failure.
        self._infer_targets_map = {t["id"]: t for t in targets}
        for device_id in self._infer_targets_map:
            self._infer_results.pop(device_id, None)
        self._refresh_infer_rows()
        self._infer_done = 0
        self.infer_btn.setEnabled(False)
        self.infer_info.setText(Translations.tr(
            "modern.manage.infer.info.running", current=0, total=len(targets)))

        self._infer_worker = InferenceCheckWorker(targets)
        thread = QThread()
        self._infer_thread = thread
        self._infer_worker.moveToThread(thread)
        thread.started.connect(self._infer_worker.run)
        # One device repaints as soon as IT is through — a blocked endpoint
        # burns its full timeout while the reachable ones are already answered.
        self._infer_worker.device_ready.connect(self._on_inference_ready)
        self._infer_worker.finished.connect(self._on_inference_finished)
        self._infer_worker.finished.connect(thread.quit)

        thread.finished.connect(
            lambda t=thread, w=self._infer_worker: self._infer_thread_done(t, w))
        thread.start()

    def _infer_thread_done(self, thread: QThread, worker: QObject) -> None:
        """Release *thread*; only the newest check may re-enable the button."""
        if release_finished_thread(self, "_infer_thread", thread, worker):
            self.infer_btn.setEnabled(True)

    def _on_inference_ready(self, device_id: str, result: object) -> None:
        """One device answered: repaint its row and store the verdict."""
        result = result if isinstance(result, dict) else {}
        self._infer_results[device_id] = result
        target = self._infer_targets_map.get(device_id, {})
        self.config.set_inference_check(device_id, result, target.get("sig", ""))
        row = self._infer_rows.get(device_id)
        if row is not None:
            row.set_result(result)
        self._infer_done += 1
        total = len(self._infer_targets_map) or self._infer_done
        self.infer_info.setText(Translations.tr(
            "modern.manage.infer.info.running",
            current=self._infer_done, total=total))
        self._update_infer_summary()

    def _on_inference_finished(self, results: list) -> None:
        """Check complete: timestamp line, report button, log, bolt refresh."""
        self.infer_btn.setEnabled(True)
        stamp = datetime.now().strftime("%d.%m.%Y %H:%M")
        self.infer_info.setText(
            Translations.tr("modern.manage.infer.info.done", time=stamp))
        self.infer_copy_btn.setEnabled(bool(self._infer_results))
        self._log_inference_check()
        # The devices view re-derives its badges, so a newly blocked endpoint
        # shows its red struck bolt without restarting the app.
        self.inference_check_changed.emit()

    def _update_infer_summary(self) -> None:
        """One counters line: reachable · key problems · not started · unreachable."""
        if not self._infer_results:
            self.infer_summary.setText("")
            return
        ok = key_bad = not_started = unreachable = 0
        for result in self._infer_results.values():
            verdict = str(result.get("verdict", ""))
            if is_unreachable(verdict):
                unreachable += 1
            elif verdict in ("key_missing", "key_rejected"):
                key_bad += 1
            elif verdict == "not_started":
                # Amber on purpose: a switched-off inference server is not a
                # reachability problem, and counting it as one was the very
                # complaint this split answers.
                not_started += 1
            elif verdict:
                ok += 1
        self.infer_summary.setText(Translations.tr(
            # "keys", not "key": Translations.tr() takes the key name itself as
            # its first positional argument, so a "key" placeholder would clash.
            "modern.manage.infer.summary",
            ok=ok, keys=key_bad, off=not_started, bad=unreachable))

    def _show_inference_details(self, device_id: str) -> None:
        row = self._infer_rows.get(device_id)
        if row is None:
            return
        InferenceDetailsDialog(row, parent=self).exec()

    def _build_inference_report(self) -> str:
        """Plain-text report of the last check (clipboard, not the log store).

        Translated on purpose — the log store strips non-ASCII, so a German
        hint would arrive mangled there; the clipboard has no such limit and
        this is what gets pasted into a forum post or a ticket.
        """
        if not self._infer_results:
            return ""
        stamp = datetime.now().strftime("%d.%m.%Y %H:%M")
        lines = [Translations.tr("modern.manage.infer.report", time=stamp)]
        for row in self._infer_rows.values():
            ports = row.result.get("ports") or {}
            if not ports:
                continue
            lines.append("")
            lines.append(f"{row.name} · {row.ip}")
            for port_key, res in sorted(ports.items(), key=lambda kv: int(kv[0])):
                if not isinstance(res, dict):
                    continue
                lines.append(
                    f"  :{port_key} — {verdict_label(str(res.get('verdict', '')))}")
                for mark, label, detail in probe_step_lines(
                        res, row.ip, host_ok=bool(row.result.get("host_ok"))):
                    text = f"    {mark} {label}"
                    if detail:
                        text += f" — {detail}"
                    lines.append(text)
                hint = verdict_hint(str(res.get("verdict", "")), row.ip,
                                    int(port_key),
                                    address=str(res.get("address", "")))
                if hint:
                    lines.append(f"    → {hint}")
        return "\n".join(lines)

    def _copy_inference_report(self) -> None:
        report = self._build_inference_report()
        if not report:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(report)

    def _log_inference_check(self) -> None:
        """One log entry per check — ASCII only, ``add_log`` strips the rest.

        Kept to a single line for the same reason: the checks run automatically
        when the screen is opened, and the log holds only the last 100 entries.
        The human-readable, translated version goes to the clipboard report.
        """
        if not self._infer_results:
            return
        verdicts = [str(r.get("verdict", ""))
                    for r in self._infer_results.values()]
        ok = sum(1 for v in verdicts if v and not is_unreachable(v))
        total = len(verdicts)
        detail = ", ".join(
            f"{(self.config.get_device_by_id(d) or {}).get('ip', d)}="
            f"{r.get('verdict', '?')}"
            for d, r in self._infer_results.items())
        if any(is_unreachable(str(r.get("verdict", "")))
               for r in self._infer_results.values()):
            status = "ERROR"
        elif ok == total:
            status = "SUCCESS"
        else:
            status = "WARNING"
        self.config.add_log("INFERENZ-CHECK", "INFER", status,
                            f"{ok}/{total} api ports ok from this pc: "
                            f"{detail}"[:200])

    # ── Status checks ────────────────────────────────────────────────────

    def refresh_statuses(self) -> None:
        """Check all device statuses in the background and update the tiles."""
        if HEADLESS_MODE:
            return
        if self._status_thread is not None and self._status_thread.isRunning():
            return

        self._status_worker = StatusWorker(self.engine)
        thread = QThread()
        self._status_thread = thread
        self._status_worker.moveToThread(thread)
        thread.started.connect(self._status_worker.run)
        self._status_worker.finished.connect(self._on_statuses_finished)
        self._status_worker.finished.connect(thread.quit)

        thread.finished.connect(
            lambda t=thread, w=self._status_worker: release_finished_thread(
                self, "_status_thread", t, w))
        thread.start()

    def _on_statuses_finished(self, results: list) -> None:
        """Update the status tiles of the visible device rows in-place."""
        status_by_id = {did: status for did, _name, status, _msg in results}
        for row in self._device_rows():
            status = status_by_id.get(row.device_id)
            if status is not None:
                row.set_status(status)

    def showEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().showEvent(event)
        self.refresh_statuses()
        # Once per session, the first time the screen is opened: the verdict is
        # what makes the device-list bolt meaningful, and a check nobody asked
        # for must not become a poller (unlike the metrics sweep, these probes
        # are TCP connects from this machine).
        if not self._infer_checked:
            self._start_inference_check()

    def cancel_workers(self) -> None:
        """Cancel background work on window close (mirrors MainWindow)."""
        if self._status_worker is not None:
            self._status_worker.cancel()
        if self._infer_worker is not None:
            self._infer_worker.cancel()
        for thread in (self._scan_thread, self._status_thread,
                       self._infer_thread):
            if thread is not None and thread.isRunning():
                thread.quit()
                if not thread.wait(2000):
                    # Keep the wrapper alive until the OS thread ends —
                    # destroying a running QThread is a qFatal + abort.
                    retire_thread(thread)
