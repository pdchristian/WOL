"""Modern UI: device dashboard (live metrics + remote batches).

Layout mirrors design_prototype/Dashboard_Prototyp_Flash.html:

1. Page header: back button, device name + status badge, mono IP · MAC and
   the metrics poll interval.
2. Four metric cards (CPU / RAM / GPU / VRAM), each with a ring gauge, a
   detail line and a 60-sample sparkline.
3. A batch section: the device's batch library on the left (each row carries
   a ▶ play badge), an editor (name / script / timeout) with "Run" on the
   right, and an output console. Every run — from the badge or from "Run" —
   asks for confirmation first, like shutdown and like the Watch/mobile apps.

All data comes from the WOL Host Service on the target machine via
:mod:`wol_app.metrics_worker` (metrics polled on a timer, single-flight);
batches are persisted per device in ``config.json`` and require both the
per-device opt-in (``allow_batch``) and the host-side gate
(``--enable-batch``).

The view is opened from the 📊 tile on the devices screen (no sidebar
entry); ``ModernMainWindow`` switches the stack and calls
:meth:`set_device`.
"""

import math
from collections import deque
from datetime import datetime
from typing import Any

from PyQt6.QtCore import QEvent, QPointF, QRect, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QIcon,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from wol_app.config import (
    BATCH_TIMEOUT_MAX_S,
    BATCH_TIMEOUT_MIN_S,
    DEFAULT_BATCH_TIMEOUT_S,
    MAX_BATCHES_PER_DEVICE,
    ConfigManager,
)
from wol_app.app_core import HEADLESS_MODE, retire_thread
from wol_app.metrics_worker import BatchWorker, MetricsWorker
from wol_app.modern_theme import current_tokens
from wol_app.translations import Translations
from wol_app.utils import ip_sort_key
from wol_app.views.batch_copy_dialog import BatchCopyDialog
from wol_app.views.shutdown_confirm_dialog import ModernShutdownConfirmDialog

#: How long switching dashboards may block the GUI thread waiting for the
#: poll of the device being left. A hung connect (unreachable host, blocked
#: port) keeps that poll busy for its whole socket timeout, so waiting it out
#: would freeze the window for seconds. Threads still alive afterwards are
#: parked in :func:`wol_app.app_core.retire_thread` rather than dropped, and
#: their late replies are ignored — which is what makes a short budget safe.
JOIN_ON_SWITCH_MS = 250

#: Teardown (window close) waits the full timeout instead: no worker thread
#: may still be running once the application exits.
JOIN_ON_SHUTDOWN_MS = 2000

# Ring gauge geometry (prototype .gauge: 86 px, stroke 8)
GAUGE_SIZE = 86
GAUGE_STROKE = 8

# Sparkline history: 60 samples (≈ 3 minutes at the 3 s default interval)
SPARK_SAMPLES = 60

# Interval choices offered in the header (seconds)
INTERVAL_CHOICES = (2, 3, 5, 10)

_GAUGE_TOKENS = {"cpu": "gauge_cpu", "ram": "gauge_ram", "gpu": "gauge_gpu",
                 "vram": "gauge_vram"}

# "Inferenz aktiv" indicator: whole-machine GPU load at/above this percent
# for INFERENCE_GPU_POLLS consecutive polls while a watched service is
# ready. The host service only reports the machine's GPU utilization, so
# this is a heuristic that tells an idle llama-server apart from one
# answering requests (shown as a small badge next to the service name).
INFERENCE_GPU_PCT = 60.0
INFERENCE_GPU_POLLS = 2


def _is_port_only_entry(entry: str) -> bool:
    """True for v7 port-only watch entries (``":8080"``/``"8080"``).

    Such entries name no process - the host watches whichever API answers
    on the port, so the dashboard labels them as an API service.
    """
    base, sep, port = entry.rpartition(":")
    if sep and not base and port.isdigit():
        return True
    return entry.isdigit()


def _watch_display_name(entry: str) -> str:
    """``"llama-server.exe:8080"`` -> ``"llama-server"`` (chip/row label).

    Port-only entries (host protocol v7) become ``"API :8080"``.
    """
    if _is_port_only_entry(entry):
        return f"API :{entry.lstrip(':')}"
    name = entry.rpartition(":")[0] or entry
    if name.lower().endswith(".exe"):
        name = name[:-4]
    return name


def _watch_icon(entry: str) -> str:
    if _is_port_only_entry(entry):
        return "🧠"
    return "🦙" if "llama" in entry.lower() else "⚙️"


# v11: ``model_states`` also lists models the server knows but did not load.
# Resident = in memory; everything else gets the localized "(entladen)" tag so
# a running service never shows up model-less.
_MODEL_STATE_RESIDENT = ("loaded", "sleeping")


def _model_entries(info: dict) -> list[tuple[str, str]]:
    """Models of one watched entry as ``(name, state)`` pairs (dashboard order).

    Prefers the host's ``model_states`` map (protocol v11: every model the
    server lists, loaded or not), then the ``models`` list of resident models
    (host protocol v4, ``GET /v1/models``), and finally the single
    argv-derived ``model`` (``-m`` flag) that older hosts report. Loaded and
    sleeping models come first, unloaded ones last. Names keep their internal
    dots (``Qwen3.8-Flash-256k-62``) - the host already strips only a real
    file extension. Never raises; may return an empty list.
    """
    states = info.get("model_states")
    if isinstance(states, dict) and states:
        pairs = [(str(name).strip(), str(state or "").strip().lower())
                 for name, state in states.items() if str(name or "").strip()]
    else:
        pairs = [(str(model).strip(), "")
                 for model in info.get("models") or []
                 if str(model or "").strip()]
        if not pairs:
            legacy = str(info.get("model") or "").strip()
            if legacy:
                pairs = [(legacy, "")]
    pairs.sort(key=lambda pair: 0 if pair[1] in _MODEL_STATE_RESIDENT else 1)
    return pairs


def _model_is_unloaded(state: str) -> bool:
    """True for a listed model the server has not loaded into memory."""
    return bool(state) and state not in _MODEL_STATE_RESIDENT


def _model_unloaded_tag() -> str:
    """Localized suffix for a model that is not loaded (e.g. " (entladen)")."""
    return Translations.tr("modern.dashboard.svc.model_unloaded")


def _model_tagged_list(entries: list[tuple[str, str]]) -> str:
    """Comma-joined ``name (state)`` list for the chip tooltip."""
    return ", ".join(
        f"{name}{_model_unloaded_tag()}" if _model_is_unloaded(state) else name
        for name, state in entries)


def _model_chip_label(entries: list[tuple[str, str]]) -> str:
    """Compact one-line model label: first model, "+N" for the rest.

    ``_model_entries`` already sorts resident models first, so a loaded model
    wins; a lone unloaded model keeps its "(entladen)" tag. "" for no models.
    Shared with the devices screen (card grid / list row).
    """
    if not entries:
        return ""
    name, state = entries[0]
    label = f"{name}{_model_unloaded_tag()}" if _model_is_unloaded(state) else name
    if len(entries) > 1:
        label = f"{label} +{len(entries) - 1}"
    return label


def _model_tps_suffix(info: dict, model_name: str) -> str:
    """Localized throughput/size suffix for one model (host v5).

    Reads ``model_metrics[model_name]`` from the llama.cpp Prometheus
    endpoint and renders the parts that are available, joined by " · ":

    * ``prompt_tps``/``predicted_tps`` (tokens/s) → the input/output
      throughput phrase, for whichever side(s) the server measured;
    * ``total_tokens`` (``llamacpp:prompt_tokens_total`` +
      ``llamacpp:tokens_predicted_total``, grows continuously) → the localized
      "Total Tokens" phrase (only when a positive number).

    The host latches the last non-zero throughput reading, so an idle
    server keeps showing its last real value rather than 0. Returns ""
    when the host reported nothing usable for this model (older hosts) -
    the plain model line stays unchanged then. Throughput keeps two
    decimals (dot, German-agnostic); the total is a plain integer.
    """
    metrics = info.get("model_metrics")
    if not isinstance(metrics, dict):
        return ""
    entry = metrics.get(model_name)
    if not isinstance(entry, dict):
        return ""
    parts: list[str] = []

    def _tps_value(key: str) -> float:
        try:
            return float(entry.get(key))
        except (TypeError, ValueError):
            return math.nan

    prompt = _tps_value("prompt_tps")
    predicted = _tps_value("predicted_tps")
    if math.isfinite(prompt) and math.isfinite(predicted):
        parts.append(Translations.tr(
            "modern.dashboard.svc.model_tps",
            prompt=f"{prompt:.2f}", predicted=f"{predicted:.2f}"))
    else:
        # llama.cpp measures the two gauges independently - a window with
        # only prefill work leaves predicted_tokens_seconds at 0 (and the
        # other way round while it just decodes). Show the side that IS
        # measurable instead of dropping the whole throughput phrase.
        singles: list[str] = []
        if math.isfinite(prompt):
            singles.append(Translations.tr(
                "modern.dashboard.svc.model_tps_prompt",
                prompt=f"{prompt:.2f}"))
        if math.isfinite(predicted):
            singles.append(Translations.tr(
                "modern.dashboard.svc.model_tps_predicted",
                predicted=f"{predicted:.2f}"))
        if singles:
            parts.append(" - ".join(singles))
    try:
        total = float(entry.get("total_tokens"))
    except (TypeError, ValueError):
        total = math.nan
    if math.isfinite(total) and total > 0:
        parts.append(Translations.tr(
            "modern.dashboard.svc.model_total",
            total=_fmt_int_grouped(int(total))))
    if not parts:
        return ""
    return " · " + " · ".join(parts)


def _api_info_line(info: dict) -> str:
    """Localized capability line from the host's ``api_info`` probe (v7).

    Renders the parts that exist, joined by " · ": server build/version,
    max context size and parallel slots. Returns "" when the host
    reported no usable info (older hosts or a server without /props).
    """
    api_info = info.get("api_info")
    if not isinstance(api_info, dict):
        return ""
    parts: list[str] = []
    server = str(api_info.get("server") or "").strip()
    if server:
        parts.append(Translations.tr("modern.dashboard.svc.info_server",
                                     server=server))
    try:
        context = int(api_info.get("context"))
    except (TypeError, ValueError):
        context = -1
    if context > 0:
        parts.append(Translations.tr("modern.dashboard.svc.info_context",
                                     context=_fmt_int_grouped(context)))
    try:
        slots = int(api_info.get("slots"))
    except (TypeError, ValueError):
        slots = -1
    if slots > 0:
        parts.append(Translations.tr("modern.dashboard.svc.info_slots",
                                     slots=slots))
    return " · ".join(parts)


def _api_features_tip(info: dict) -> str:
    """Tooltip listing the answered API endpoints (host v7), "" if none.

    A llama.cpp-class server whose ``/metrics`` stays silent (started without
    ``--metrics``) can never report token throughput, so the tooltip says so
    explicitly instead of leaving the missing numbers unexplained.
    """
    features = info.get("api_features")
    if not isinstance(features, list) or not features:
        return ""
    tip = Translations.tr("modern.dashboard.svc.tip_features",
                          features=", ".join(str(f) for f in features))
    if (str(info.get("api_kind") or "") == "llama.cpp"
            and "metrics" not in features):
        tip += "\n" + Translations.tr("modern.dashboard.svc.tip_metrics_off")
    return tip


def _fmt_int_grouped(value: int) -> str:
    """Integer with non-breaking-space thousands separators (100 000).

    Language-agnostic grouping (no locale dots/commas); U+00A0 keeps the
    groups together when the label wraps.
    """
    return f"{value:,}".replace(",", "\u00a0")


def _fmt_bytes_gb(value: int | float | None) -> str:
    """Bytes → "12.3" GB string (one decimal, German-agnostic dot)."""
    if value is None:
        return ""
    return f"{value / (1024 ** 3):.1f}"


def _fmt_uptime(seconds: int | None) -> str:
    """Seconds → "3 d 4 h" / "4 h 12 m" / "12 m"."""
    if not seconds or seconds < 0:
        return ""
    days, rem = divmod(int(seconds), 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"{days} d {hours} h"
    if hours:
        return f"{hours} h {minutes} m"
    return f"{minutes} m"


class RingGauge(QWidget):
    """Circular progress ring (prototype .gauge) with a centered value."""

    def __init__(self, color_key: str, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(GAUGE_SIZE, GAUGE_SIZE)
        self._color_key = color_key
        self._pct: float | None = None
        self._value = QLabel("–")
        self._value.setObjectName("gaugeValue")
        self._value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._value)

    def set_value(self, pct: float | None) -> None:
        self._pct = None if pct is None else max(0.0, min(100.0, float(pct)))
        self._value.setText("–" if self._pct is None else str(round(self._pct)))
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = current_tokens()
        radius = (GAUGE_SIZE - GAUGE_STROKE) / 2 - 1
        center = GAUGE_SIZE / 2

        track = QPen(QColor(t["border"]), GAUGE_STROKE)
        painter.setPen(track)
        painter.drawEllipse(
            int(center - radius), int(center - radius),
            int(radius * 2), int(radius * 2),
        )

        if self._pct is not None:
            arc = QPen(QColor(t[self._color_key]), GAUGE_STROKE)
            arc.setCapStyle(Qt.PenCapStyle.FlatCap)
            painter.setPen(arc)
            # Qt angles are 1/16 degree; negative span draws clockwise from 12 o'clock.
            painter.drawArc(
                int(center - radius), int(center - radius),
                int(radius * 2), int(radius * 2),
                90 * 16, -int(self._pct * 360 * 16 / 100),
            )
        painter.end()


class Sparkline(QWidget):
    """Rolling line chart of the last SPARK_SAMPLES values (prototype canvas)."""

    def __init__(self, color_key: str, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(34)
        self.setMinimumWidth(60)
        self._color_key = color_key
        self._values: deque[float | None] = deque(
            [None] * SPARK_SAMPLES, maxlen=SPARK_SAMPLES)

    def push(self, pct: float | None) -> None:
        self._values.append(pct)
        self.update()

    def reset(self) -> None:
        self._values = deque([None] * SPARK_SAMPLES, maxlen=SPARK_SAMPLES)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(current_tokens()[self._color_key])
        pen = QPen(color, 1.5)
        painter.setPen(pen)
        w, h = self.width(), self.height()
        if w < 4 or h < 4:
            return
        # Connect the known samples; gaps (None) break the line.
        step = w / (SPARK_SAMPLES - 1)
        last_x: float | None = None
        last_y: float | None = None
        for i, value in enumerate(self._values):
            if value is None:
                last_x = last_y = None
                continue
            x = i * step
            y = h - 2 - (max(0.0, min(100.0, value)) / 100.0) * (h - 4)
            if last_x is not None:
                painter.drawLine(int(last_x), int(last_y), int(x), int(y))
            last_x, last_y = x, y
        painter.end()


class MetricCard(QWidget):
    """One metric: title + color dot, ring gauge, detail line, sparkline."""

    def __init__(self, key: str, title: str, parent=None) -> None:
        super().__init__(parent)
        self.key = key
        self.setObjectName("metricCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        color_key = _GAUGE_TOKENS[key]

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = QLabel(title.upper())
        self.title.setObjectName("metricTitle")
        dot = QLabel()
        dot.setObjectName("metricDot")
        dot.setFixedSize(8, 8)
        pix = QPixmap(8, 8)
        pix.fill(QColor(current_tokens()[color_key]))
        dot.setPixmap(pix)
        head.addWidget(self.title)
        head.addStretch()
        head.addWidget(dot, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(head)

        gauge_row = QHBoxLayout()
        gauge_row.setSpacing(14)
        self.gauge = RingGauge(color_key)
        self.detail = QLabel("")
        self.detail.setObjectName("rowMono")
        self.detail.setWordWrap(True)
        gauge_row.addWidget(self.gauge, 0, Qt.AlignmentFlag.AlignVCenter)
        gauge_row.addWidget(self.detail, 1, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(gauge_row)

        self.spark = Sparkline(color_key)
        layout.addWidget(self.spark)

    def set_title(self, title: str) -> None:
        self.title.setText(title.upper())

    def set_value(self, pct: float | None, detail: str) -> None:
        self.gauge.set_value(pct)
        self.detail.setText(detail)
        self.spark.push(pct)

    def reset_display(self) -> None:
        self.gauge.set_value(None)
        self.detail.setText("")
        self.spark.reset()


class ServiceChip(QLabel):
    """Header chip for one watched process (prototype .svc-chip).

    Three visual states, matching the design prototype:
    running + API port open → green "aktiv", running but port closed →
    amber "startet…", not found → grey "inaktiv". The chip is hidden when
    the host is offline or the host service is too old (no ``processes``).
    """

    def __init__(self, entry: str, parent=None) -> None:
        super().__init__(parent)
        self.entry = entry
        self.setFixedHeight(20)
        # Chip padding comes from contentsMargins, NOT the QSS padding:
        # the initial set_state(None) hides the label, and a QLabel that was
        # hidden before its first style polish never picks up QSS box-model
        # properties (padding stays 0) - which made the chips render tight.
        self.setContentsMargins(22, 0, 22, 0)
        self.setAlignment(
            Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._state = ""
        self.set_state(None)

    def set_state(self, info: dict | None) -> None:
        """*info* is the per-entry dict from the metrics ``processes`` map.

        ``None`` hides the chip (host offline / host service too old).
        """
        if info is None:
            self.setObjectName("")
            self.setText("")
            self.setToolTip("")
            self.setVisible(False)
            self._repolish("")
            return
        self.setVisible(True)
        running = bool(info.get("running"))
        # v7 readiness is port-first: an open API port is enough even
        # without a watched process (port-only entries like ":8080" never
        # report running=true). Without a port in the entry, "running"
        # alone is enough for the green state.
        wants_port = info.get("api_port") is not None
        port_open = bool(info.get("api_port_open"))
        ready = port_open or (running and not wants_port)
        name = _watch_display_name(self.entry)
        icon = _watch_icon(self.entry)
        if ready:
            state, model = "svcChipRunning", ""
            entries = _model_entries(info)
            if entries:
                # Chip stays compact: first model, "+N" for the rest. v11
                # sorts loaded models first and tags unloaded ones.
                model = f" · {_model_chip_label(entries)}"
            self.setText(f"{icon} {name}{model}")
            if running:
                tip = Translations.tr("modern.dashboard.svc.tip_running",
                                      pid=info.get("pid", "?"),
                                      uptime=_fmt_uptime(info.get("uptime")),
                                      cpu=info.get("cpu", 0.0),
                                      ram=_fmt_bytes_gb(info.get("ram")))
            else:
                # Port-only entry (v7): no process data, show the API kind.
                tip = Translations.tr("modern.dashboard.svc.tip_api",
                                      port=info.get("api_port", ""),
                                      kind=str(info.get("api_kind") or ""))
            if entries:
                tip += "\n" + Translations.tr(
                    "modern.dashboard.svc.tip_models",
                    models=_model_tagged_list(entries))
        elif running:
            state = "svcChipProbing"
            self.setText(f"{icon} {name} · {Translations.tr('modern.dashboard.svc.starting')}")
            tip = Translations.tr("modern.dashboard.svc.tip_no_port",
                                  pid=info.get("pid", "?"),
                                  port=info.get("api_port", ""))
        else:
            state = "svcChipInactive"
            self.setText(f"{icon} {name} · {Translations.tr('modern.dashboard.svc.inactive')}")
            if wants_port:
                tip = Translations.tr("modern.dashboard.svc.tip_api_stopped",
                                      port=info.get("api_port", ""))
            else:
                tip = Translations.tr("modern.dashboard.svc.tip_stopped")
        self.setToolTip(tip)
        self._repolish(state)

    def _repolish(self, state: str) -> None:
        if self._state == state:
            return
        self._state = state
        self.setObjectName(state)
        style = self.style()
        style.unpolish(self)
        style.polish(self)


def _drop_nested_layout(holder: QLayout, row: QLayout) -> None:
    """Unlink a nested row layout from *holder* and drop its widgets.

    ``QVBoxLayout``/``QHBoxLayout`` have no ``removeLayout()`` — only
    ``QGridLayout`` does. The public way is ``takeAt()`` on the item that
    wraps the nested layout (same pattern the other views use when they
    rebuild their rows), so the row is emptied first and its wrapper item
    is then taken out of the parent.
    """
    while (item := row.takeAt(0)) is not None:
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
    for idx in range(holder.count()):
        wrapper = holder.itemAt(idx)
        if wrapper is not None and wrapper.layout() is row:
            holder.takeAt(idx)          # Qt-owned wrapper -> deleted here
            return


class ServiceRow(QWidget):
    """One row of the services panel: icon, status line, model/API info."""

    def __init__(self, entry: str, parent=None) -> None:
        super().__init__(parent)
        self.entry = entry
        self.setObjectName("svcRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(16)

        self.icon = QLabel(_watch_icon(entry))
        self.icon.setObjectName("svcIcon")
        self.icon.setFixedSize(42, 42)
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        self.name = QLabel(_watch_display_name(entry))
        self.name.setObjectName("svcName")
        self.live = QLabel("")
        self.live.setObjectName("svcStatusWarn")
        name_row.addWidget(self.name)
        name_row.addWidget(self.live, 0, Qt.AlignmentFlag.AlignVCenter)
        name_row.addStretch()
        text_col.addLayout(name_row)
        self.status = QLabel("")
        self.status.setObjectName("svcStatusOff")
        text_col.addWidget(self.status)
        # One mono line per loaded model (OpenAI API GET /v1/models, host
        # protocol v4); hidden until the metrics carry a model list. Since v11
        # each line can carry a dim "(entladen)" tag for models the server
        # lists without having them loaded.
        self._model_holder = QVBoxLayout()
        self._model_holder.setSpacing(1)
        self._model_rows: list[QHBoxLayout] = []
        self._model_labels: list[QLabel] = []
        self._model_tags: list[QLabel] = []
        text_col.addLayout(self._model_holder)
        # v7 capability line (server build · context · slots) from the
        # host's api_info probe; hidden when the host reports nothing.
        self._api_info = QLabel("")
        self._api_info.setObjectName("svcApiInfo")
        self._api_info.setVisible(False)
        text_col.addWidget(self._api_info)
        layout.addLayout(text_col, 1)
        # No per-process metric columns (uptime/RAM/CPU): they duplicate the
        # service chip's tooltip (tip_running) and showed only "–" for
        # port-only entries.

    def update_info(self, info: dict | None, inferring: bool = False) -> None:
        if info is None:
            self.setVisible(False)
            return
        self.setVisible(True)
        running = bool(info.get("running"))
        wants_port = info.get("api_port") is not None
        port_open = bool(info.get("api_port_open"))
        # v7: an open API port makes the service ready even without a
        # watched process (port-only entries, or the process running under
        # a different name than configured).
        ready = port_open or (running and not wants_port)
        if ready:
            if wants_port:
                status_obj = "svcStatusRunning"
                if running:
                    status_txt = Translations.tr(
                        "modern.dashboard.svc.status_ready",
                        pid=info.get("pid", "?"), port=info.get("api_port", ""))
                else:
                    # Port-only entry (v7): API answers, no process watched.
                    status_txt = Translations.tr("modern.dashboard.svc.status_api",
                                                 port=info.get("api_port", ""),
                                                 kind=str(info.get("api_kind") or ""))
            else:
                status_obj = "svcStatusRunning"
                status_txt = Translations.tr(
                    "modern.dashboard.svc.status_running",
                    pid=info.get("pid", "?"))
        elif running:
            status_obj, status_txt = "svcStatusWarn", Translations.tr(
                "modern.dashboard.svc.status_no_port", pid=info.get("pid", "?"),
                port=info.get("api_port", ""))
        elif wants_port:
            # Port-only entry (v7) with a closed port: no process is watched,
            # so the message talks about the API instead of a process.
            status_obj, status_txt = "svcStatusOff", Translations.tr("modern.dashboard.svc.status_api_stopped",
                                                                     port=info.get("api_port", ""))
        else:
            status_obj, status_txt = "svcStatusOff", Translations.tr(
                "modern.dashboard.svc.stopped")
        if self.status.objectName() != status_obj:
            self.status.setObjectName(status_obj)
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)
        self.status.setText(status_txt)

        # Loaded models: one line per model (OpenAI API list when the host
        # reports it, else the single argv-derived name). v7: the API list
        # is also available for port-only entries without a process. v11 adds
        # the models the server lists without loading them, dim-tagged.
        entries = _model_entries(info) if (running or port_open) else []
        while len(self._model_labels) < len(entries):
            row_layout = QHBoxLayout()
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(6)
            lbl = QLabel("")
            lbl.setObjectName("rowMono")
            tag = QLabel(_model_unloaded_tag().strip())
            tag.setObjectName("svcModelUnloaded")
            tag.setVisible(False)
            row_layout.addWidget(lbl)
            row_layout.addWidget(tag, 0, Qt.AlignmentFlag.AlignVCenter)
            row_layout.addStretch()
            self._model_holder.addLayout(row_layout)
            self._model_rows.append(row_layout)
            self._model_labels.append(lbl)
            self._model_tags.append(tag)
        while len(self._model_labels) > len(entries):
            _drop_nested_layout(self._model_holder, self._model_rows.pop())
            self._model_labels.pop()
            self._model_tags.pop()
        for idx, (model_name, state) in enumerate(entries):
            lbl = self._model_labels[idx]
            tag = self._model_tags[idx]
            unloaded = _model_is_unloaded(state)
            # Host protocol v5 appends the per-model prompt/generation
            # throughput (GET /metrics?model=<name>, Prometheus or JSON).
            # An unloaded model has no throughput, only the dim status tag.
            suffix = "" if unloaded else _model_tps_suffix(info, model_name)
            lbl.setText(f"🧠 {model_name}{suffix}")
            if unloaded:
                lbl.setToolTip(Translations.tr(
                    "modern.dashboard.svc.tip_model_unloaded",
                    model=model_name, state=state))
            else:
                lbl.setToolTip(model_name)
            tag.setVisible(unloaded)
            lbl.setVisible(True)

        # v7 capability line: server build · context · slots from api_info.
        api_line = _api_info_line(info)
        self._api_info.setText(api_line)
        self._api_info.setToolTip(_api_features_tip(info))
        self._api_info.setVisible(bool(api_line))

        # "Inferenz aktiv" badge next to the service name (heuristic, see
        # INFERENCE_GPU_PCT - only meaningful while the service is ready).
        if inferring and ready:
            self.live.setText(Translations.tr("modern.dashboard.svc.inferring"))
            self.live.setVisible(True)
        else:
            self.live.setText("")
            self.live.setVisible(False)


def _grip_pixmap(size: int = 16, color: str | None = None,
                 dpr: float = 1.0) -> QPixmap:
    """Drag handle glyph: 6 dots (2 columns × 3 rows) rendered as a QPixmap.

    Drawn with QPainter so it picks up the current theme's dim text color
    and stays crisp on HiDPI screens (same pattern as the power glyph in
    shutdown_confirm_dialog.py).
    """
    dpr = dpr or 1.0
    pixmap = QPixmap(int(size * dpr), int(size * dpr))
    if dpr != 1.0:
        pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color or current_tokens()["text_dim"]))
        r = size * 0.09                      # dot radius
        col_dx = size * 0.19                 # half distance between columns
        # Slightly left of the icon slot's center so the grip hugs the
        # row's left edge instead of floating in the middle.
        cx = size * 0.35
        for cy in (size * 0.26, size * 0.5, size * 0.74):
            painter.drawEllipse(QPointF(cx - col_dx, cy), r, r)
            painter.drawEllipse(QPointF(cx + col_dx, cy), r, r)
    finally:
        painter.end()
    return pixmap


PLAY_BADGE_SIZE = 22     # play badge diameter inside a batch row
PLAY_ROW_INSET = 12      # gap to the row's right edge (QSS padding 8 + margin 4)


def _play_badge_rect(row_rect: QRect) -> QRect:
    """Square play badge at the right edge of a batch row.

    Shared by the painter and the hit test so the clickable area and the
    glyph can never drift apart. *row_rect* is the item rect in viewport
    coordinates (``QListWidget.visualItemRect``).
    """
    return QRect(row_rect.right() - PLAY_ROW_INSET - PLAY_BADGE_SIZE,
                 row_rect.center().y() - PLAY_BADGE_SIZE // 2,
                 PLAY_BADGE_SIZE, PLAY_BADGE_SIZE)


def _draw_play_badge(painter: QPainter, rect: QRect, enabled: bool) -> None:
    """Tinted circle + play triangle — same badge the Watch and mobile
    apps show on a batch row.

    Drawn directly onto the list viewport instead of via a delegate: the
    rows keep their QSS styling (``QListWidget#batchList::item``) and the
    drag & drop path stays untouched. *enabled* dims the badge while a run
    is impossible (opt-in off, no credentials, host offline).
    """
    tokens = current_tokens()
    color = QColor(tokens["accent"] if enabled else tokens["text_dim"])
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    tint = QColor(color)
    tint.setAlpha(int(255 * 0.15))
    painter.setBrush(tint)
    painter.drawEllipse(rect)

    # Triangle, optically centred (a geometrically centred triangle sits
    # visibly left of the circle's centre).
    w = PLAY_BADGE_SIZE * 0.34
    h = PLAY_BADGE_SIZE * 0.38
    cx = rect.center().x() + PLAY_BADGE_SIZE * 0.045 - w / 2
    cy = rect.center().y()
    painter.setBrush(color)
    painter.drawPolygon(QPolygonF([
        QPointF(cx, cy - h / 2),
        QPointF(cx, cy + h / 2),
        QPointF(cx + w, cy),
    ]))


class BatchListWidget(QListWidget):
    """Batch library list with internal drag & drop reordering.

    The visual order of this list IS the persisted batch order, so every
    completed move has to be written back to the config. Qt runs an
    ``InternalMove`` entirely inside :meth:`startDrag` (nested event loop)
    and re-creates the dropped item from the mime payload, so neither item
    identity nor ``rowsMoved`` can be relied on. Instead :meth:`dropEvent`
    reports the drag source row and the drop indicator's insertion index
    to the view, which moves the whole batch dict (name + script +
    timeout) in the config as a unit — a title can never end up paired
    with another batch's script.

    ``setDefaultDropAction(MoveAction)`` prevents a Ctrl modifier (or a
    mis-drag) from silently COPYING items and producing duplicate batch ids.

    The grip icon (6 dots) is only shown on the row under the cursor:
    the viewport's ``MouseMove``/``Leave`` events toggle the item icon, so
    the list stays clean until a drag is actually possible. ``entered()``
    alone is not enough — it only fires when the cursor moves ONTO an
    item, so the grip would linger when the pointer moves to the empty
    area below the rows or leaves the list without a final item hover.
    """

    #: Row index whose play badge was pressed — the view confirms and runs it.
    play_requested = pyqtSignal(int)

    def __init__(self, view: "DeviceDashboardView") -> None:
        super().__init__()
        self._view = view
        self.setObjectName("batchList")
        self.currentRowChanged.connect(self._view._on_batch_selected)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDragDropOverwriteMode(False)
        self.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection)
        # Hover-only grip: the icon appears on the row under the cursor.
        # MouseMove on the viewport reports the row under the pointer (or
        # -1 over empty space), Leave fires when the pointer exits.
        self._grip = QIcon(_grip_pixmap(16, dpr=self.devicePixelRatioF()))
        self._hover_row = -1
        # Row the current drag started on (Qt's current item is the dragged
        # one); -1 while no drag is running. See dropEvent().
        self._drag_source_row = -1
        # Whether a batch run is currently possible — dims the play badges
        # (mirrors the Watch refusing to run without the per-device opt-in).
        self._run_enabled = False
        self.setMouseTracking(True)
        self.viewport().installEventFilter(self)

    # ── play badge (run a batch straight from its row) ───────────────

    def set_run_enabled(self, enabled: bool) -> None:
        """Enable/dim the row play badges (:meth:`_update_run_enabled`)."""
        if enabled == self._run_enabled:
            return
        self._run_enabled = enabled
        self.viewport().update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().paintEvent(event)
        if self.count() == 0:
            return
        painter = QPainter(self.viewport())
        try:
            for row in range(self.count()):
                item = self.item(row)
                if item is None:
                    continue
                rect = self.visualItemRect(item)
                if not rect.isValid() or rect.isEmpty():
                    continue
                _draw_play_badge(painter, _play_badge_rect(rect),
                                 self._run_enabled)
        finally:
            painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        """A press inside a row's play badge runs that batch, not the row.

        Swallowing the press keeps Qt from starting an ``InternalMove``
        drag from the badge; the row is still selected so the editor below
        shows exactly the batch that is about to run.
        """
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            row = self._row_at(pos)
            if row >= 0 and self._play_hit(row, pos):
                self.setCurrentRow(row)
                self.play_requested.emit(row)
                event.accept()
                return
        super().mousePressEvent(event)

    def _play_hit(self, row: int, pos) -> bool:
        item = self.item(row)
        if item is None:
            return False
        rect = self.visualItemRect(item)
        return rect.isValid() and _play_badge_rect(rect).contains(pos)

    # ── hover-only grip icon ─────────────────────────────────────────

    def eventFilter(self, watched, event) -> bool:
        if watched is self.viewport():
            etype = event.type()
            if etype == QEvent.Type.MouseMove:
                pos = event.position().toPoint()
                row = self._row_at(pos)
                self._set_hover_row(row)
                hand = row >= 0 and self._play_hit(row, pos)
                self.viewport().setCursor(
                    Qt.CursorShape.PointingHandCursor if hand
                    else Qt.CursorShape.ArrowCursor)
            elif etype == QEvent.Type.Leave:
                self._set_hover_row(-1)
        return super().eventFilter(watched, event)

    def _row_at(self, pos) -> int:
        # itemAt() returns a QListWidgetItem, which has no .row() (unlike
        # QTableWidgetItem) — the row comes from the list widget itself.
        item = self.itemAt(pos)
        return self.row(item) if item is not None else -1

    def _apply_grip(self, row: int, show: bool) -> None:
        if 0 <= row < self.count():
            self.item(row).setIcon(self._grip if show else QIcon())

    def _set_hover_row(self, row: int) -> None:
        if row == self._hover_row:
            return
        self._apply_grip(self._hover_row, False)
        self._hover_row = row
        self._apply_grip(row, True)

    def reset_hover(self) -> None:
        """Forget the hover row (list rebuilt) — re-shown on next move."""
        self._hover_row = -1

    def rebuild_grip_icon(self) -> None:
        """Re-render the grip glyph (dark/light switch re-colors it)."""
        self._grip = QIcon(_grip_pixmap(16, dpr=self.devicePixelRatioF()))
        self._apply_grip(self._hover_row, True)
        # The play badges are painted, not icon-based — they pick up the new
        # theme tokens on the next repaint.
        self.viewport().update()

    def sync_hover_after_move(self) -> None:
        """Re-establish the hover grip after an InternalMove drop.

        The dropped item is re-created from the mime payload (icon
        included), so every row could now show a grip. Clear them all and
        re-show only the row currently under the cursor.
        """
        self.reset_hover()
        for i in range(self.count()):
            self.item(i).setIcon(QIcon())
        if not self.underMouse():
            return
        pos = self.viewport().mapFromGlobal(QCursor.pos())
        under = (self.itemAt(pos)
                 if self.viewport().rect().contains(pos) else None)
        if under is not None:
            self._hover_row = self.row(under)
            self._apply_grip(self._hover_row, True)

    def dropEvent(self, event) -> None:
        # Record source row + insertion index BEFORE Qt applies its own
        # InternalMove (the model is still untouched here), then let Qt do
        # the visual move. The view applies the authoritative config move
        # in startDrag's finally block and re-syncs the list from the
        # config right after the drag finished.
        if self._drag_source_row >= 0:
            index = self.indexAt(event.position().toPoint())
            if index.isValid():
                below = (self.dropIndicatorPosition()
                         == QAbstractItemView.DropIndicatorPosition.BelowItem)
                target = index.row() + (1 if below else 0)
            else:
                target = self.count()  # dropped into the empty area below
            self._view._record_batch_move(self._drag_source_row, target)
        super().dropEvent(event)

    def startDrag(self, supportedActions) -> None:
        # The whole move happens inside super().startDrag(), so the config
        # write belongs in the finally block, not in a dropEvent override.
        self._drag_source_row = self.currentRow()
        self._view._begin_batch_drag()
        try:
            super().startDrag(supportedActions)
        finally:
            self._drag_source_row = -1
            self._view._commit_batch_reorder()
            self._view._end_batch_drag()
            self.sync_hover_after_move()


class DeviceDashboardView(QWidget):
    """Per-device dashboard: live metrics + remote batch execution."""

    back_requested = pyqtSignal()
    prev_requested = pyqtSignal()
    next_requested = pyqtSignal()

    def __init__(self, config_manager: ConfigManager, parent=None) -> None:
        super().__init__(parent)
        self.config: Any = config_manager
        self._device_id: str | None = None
        self._device: dict | None = None
        self._metrics_ok = False
        self._metrics_busy = False
        self._metrics_thread: QThread | None = None
        self._metrics_worker: MetricsWorker | None = None
        self._batch_thread: QThread | None = None
        self._batch_worker: BatchWorker | None = None
        self._batch_active: int = -1
        self._batch_dirty = False
        # Cached "a batch run is possible right now" (see _update_run_enabled)
        # — drives the run button and the play badges in the library rows.
        self._run_enabled = False
        # True while a drag & drop move is being written back to the config
        # (guards _on_batch_selected against the shifting currentRowChanged
        # signals Qt fires during an InternalMove).
        self._batch_reordering = False
        # (source row, insertion index) recorded by
        # BatchListWidget.dropEvent() during one drag and applied by
        # _commit_batch_reorder() when the drag finishes.
        self._pending_batch_move: tuple[int, int] | None = None
        # Popup about missing/incorrect credentials: once per opened device
        # (the host service rejects every request without them, so polling
        # would repeat the same error every interval).
        self._cred_warned = False
        # Watched processes (dashboard service chips). _watch_entries is the
        # per-device config; _gpu_high_counts consecutive GPU samples feeding
        # the "inference active" heuristic (see INFERENCE_GPU_PCT).
        self._watch_entries: list[str] = []
        self._gpu_high_count = 0
        self._chip_widgets: dict[str, ServiceChip] = {}
        self._svc_row_widgets: dict[str, ServiceRow] = {}
        # Last metrics "processes" map (re-painted on retranslate()).
        self._last_processes: dict | None = None
        # Host service protocol version from the last metrics response
        # (shown behind the MAC in the header); None until metrics arrive.
        self._host_protocol: int | None = None
        # Last known ping statuses from the devices screen (device id ->
        # status), injected by ModernMainWindow; prev/next navigation skips
        # devices that are explicitly "offline". None = never probed.
        self._nav_statuses: dict[str, str] | None = None

        self._setup_ui()

        self._timer = QTimer(self)
        self._timer.setInterval(self.config.get_dashboard_interval_ms())
        self._timer.timeout.connect(self._poll_metrics)

    # ── UI construction ──────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        # No spacing: the gap between the header bar and the scrolled body
        # comes from their margins, so nothing of the (unpainted) page
        # background peeks through between the two.
        outer.setSpacing(0)

        # Sticky header: the row lives *above* the scroll area (not inside
        # the scrolled content), so the device name stays visible while the
        # metric cards and the batch editor scroll away underneath it.
        header_bar = QWidget()
        header_bar.setObjectName("stickyPageHeader")
        header_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(header_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)

        content = QWidget()
        content.setObjectName("pageContent")
        content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(32, 8, 32, 26)
        layout.setSpacing(14)

        # ── Header: back · title/badge · mono … interval · refresh ──
        header = QHBoxLayout(header_bar)
        header.setContentsMargins(32, 26, 32, 8)
        header.setSpacing(14)
        self.back_btn = QPushButton(Translations.tr("modern.dashboard.back"))
        self.back_btn.setObjectName("backButton")
        self.back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_btn.clicked.connect(self.back_requested.emit)
        header.addWidget(self.back_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        # Prev/next device (analog to the mobile swipe gesture); hidden when
        # only one device is configured, disabled at the first/last device.
        self.prev_btn = QPushButton("‹")
        self.prev_btn.setObjectName("navArrowButton")
        self.prev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.prev_btn.clicked.connect(self.prev_requested.emit)
        self.prev_btn.setVisible(False)
        header.addWidget(self.prev_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self.next_btn = QPushButton("›")
        self.next_btn.setObjectName("navArrowButton")
        self.next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_btn.clicked.connect(self.next_requested.emit)
        self.next_btn.setVisible(False)
        header.addWidget(self.next_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        name_row = QHBoxLayout()
        name_row.setSpacing(10)
        self.title = QLabel("—")
        self.title.setObjectName("pageTitle")
        # Position badge "x / n" between name and status pill (like the
        # mobile dashPos pill); hidden when only one device is configured.
        self.pos_label = QLabel("")
        self.pos_label.setObjectName("posBadge")
        self.pos_label.setFixedHeight(20)
        self.pos_label.setAlignment(
            Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter)
        self.badge = QLabel("")
        self.badge.setObjectName("badgeUnknown")
        self.badge.setFixedHeight(20)
        self.badge.setAlignment(
            Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter)
        name_row.addWidget(self.title)
        name_row.addWidget(self.pos_label, 0, Qt.AlignmentFlag.AlignVCenter)
        name_row.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        # Watched-process chips (e.g. llama-server) - hidden until the host
        # service reports a "processes" map (protocol v3 + watch config).
        self._chip_widgets: dict[str, ServiceChip] = {}
        self._chip_holder = QHBoxLayout()
        self._chip_holder.setSpacing(8)
        name_row.addLayout(self._chip_holder)
        name_row.addStretch()
        self.mono = QLabel("")
        self.mono.setObjectName("rowMono")
        title_col.addLayout(name_row)
        title_col.addWidget(self.mono)
        header.addLayout(title_col, 1)

        lbl_interval = QLabel(Translations.tr("modern.dashboard.interval"))
        lbl_interval.setObjectName("pageSubtitle")
        header.addWidget(lbl_interval, 0, Qt.AlignmentFlag.AlignVCenter)
        self.interval_combo = QComboBox()
        self.interval_combo.setFixedWidth(90)
        current_ms = self.config.get_dashboard_interval_ms()
        for seconds in INTERVAL_CHOICES:
            self.interval_combo.addItem(f"{seconds} s", seconds * 1000)
        idx = self.interval_combo.findData(current_ms)
        if idx >= 0:
            self.interval_combo.setCurrentIndex(idx)
        self.interval_combo.currentIndexChanged.connect(self._on_interval_changed)
        header.addWidget(self.interval_combo, 0, Qt.AlignmentFlag.AlignVCenter)
        # Added last so the header bar sits above the scrollable body.
        outer.addWidget(scroll)

        # ── Services panel (watched processes, hidden when none) ─────
        self.svc_panel = QFrame()
        self.svc_panel.setObjectName("panel")
        self.svc_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        svc_layout = QVBoxLayout(self.svc_panel)
        svc_layout.setContentsMargins(0, 0, 0, 0)
        svc_layout.setSpacing(0)

        svc_head = QHBoxLayout()
        svc_head.setContentsMargins(14, 10, 10, 10)
        self.svc_title = QLabel(Translations.tr("modern.dashboard.svc.title"))
        self.svc_title.setObjectName("sectionHeading")
        svc_head.addWidget(self.svc_title)
        svc_head.addStretch()
        self.svc_subtitle = QLabel("")
        self.svc_subtitle.setObjectName("pageSubtitle")
        svc_head.addWidget(self.svc_subtitle)
        svc_layout.addLayout(svc_head)

        self._svc_row_holder = QVBoxLayout()
        self._svc_row_holder.setSpacing(0)
        svc_layout.addLayout(self._svc_row_holder)
        self.svc_panel.setVisible(False)
        layout.addWidget(self.svc_panel)

        # ── Metric cards ─────────────────────────────────────────────
        cards_row = QHBoxLayout()
        cards_row.setSpacing(16)
        self.cards: dict[str, MetricCard] = {}
        for key in ("cpu", "ram", "gpu", "vram"):
            card = MetricCard(key, Translations.tr(f"modern.dashboard.metric.{key}"))
            self.cards[key] = card
            cards_row.addWidget(card, 1)
        layout.addLayout(cards_row)
        layout.addSpacing(6)

        # ── Batch section ────────────────────────────────────────────
        batch_row = QHBoxLayout()
        batch_row.setSpacing(16)

        # Left: batch library panel. Width is driven by the action buttons:
        # "Duplizieren" (~158 px) + "Neu" (~62 px) in the header and
        # "Kopieren nach" (~185 px) + "Löschen" (~110 px) in the footer,
        # plus margins/spacing. Anything below ~350 px clips their text.
        lib_panel = QFrame()
        lib_panel.setObjectName("panel")
        lib_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lib_panel.setFixedWidth(360)
        lib_layout = QVBoxLayout(lib_panel)
        lib_layout.setContentsMargins(0, 0, 0, 0)
        lib_layout.setSpacing(0)

        lib_head = QHBoxLayout()
        lib_head.setContentsMargins(14, 10, 10, 10)
        lib_head.setSpacing(8)
        self.lib_title = QLabel(Translations.tr("modern.dashboard.batch.title"))
        self.lib_title.setObjectName("sectionHeading")
        lib_head.addWidget(self.lib_title)
        lib_head.addStretch()
        # "Duplizieren" lives in the header: three compact buttons never fit
        # side by side in this panel, and the footer keeps copy + delete.
        self.dup_btn = QPushButton(Translations.tr("modern.dashboard.batch.duplicate"))
        self.dup_btn.setObjectName("smallButton")
        self.dup_btn.clicked.connect(self._duplicate_batch)
        lib_head.addWidget(self.dup_btn)
        self.new_btn = QPushButton(Translations.tr("modern.dashboard.batch.new"))
        self.new_btn.setObjectName("smallButton")
        self.new_btn.clicked.connect(self._new_batch)
        lib_head.addWidget(self.new_btn)
        lib_layout.addLayout(lib_head)

        # Drag & drop reordering: the list order IS the persisted batch
        # order, so BatchListWidget writes every move back to the config.
        self.batch_list = BatchListWidget(self)
        self.batch_list.setToolTip(Translations.tr("modern.dashboard.batch.reorder_tip"))
        self.batch_list.play_requested.connect(self._run_batch_row)
        lib_layout.addWidget(self.batch_list, 1)

        lib_foot = QHBoxLayout()
        lib_foot.setContentsMargins(10, 6, 10, 10)
        lib_foot.setSpacing(6)
        self.copy_btn = QPushButton(Translations.tr("modern.dashboard.batch.copy"))
        self.copy_btn.setObjectName("smallButton")
        self.copy_btn.clicked.connect(self._copy_batches)
        self.delete_btn = QPushButton(Translations.tr("modern.dashboard.batch.delete"))
        self.delete_btn.setObjectName("smallDanger")
        self.delete_btn.clicked.connect(self._delete_batch)
        lib_foot.addWidget(self.copy_btn)
        lib_foot.addWidget(self.delete_btn)
        lib_layout.addLayout(lib_foot)
        batch_row.addWidget(lib_panel)

        # Right: editor + console
        right = QVBoxLayout()
        right.setSpacing(12)

        edit_panel = QFrame()
        edit_panel.setObjectName("panel")
        edit_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        edit_layout = QVBoxLayout(edit_panel)
        edit_layout.setContentsMargins(0, 0, 0, 0)
        edit_layout.setSpacing(0)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(
            Translations.tr("modern.dashboard.batch.untitled"))
        self.name_edit.setContentsMargins(14, 10, 14, 4)
        self.name_edit.textChanged.connect(self._mark_dirty)
        edit_layout.addWidget(self.name_edit)

        self.script_edit = QPlainTextEdit()
        self.script_edit.setObjectName("codeEdit")
        self.script_edit.setPlaceholderText("@echo off\r\n")
        self.script_edit.setMinimumHeight(130)
        f = QFont("Consolas")
        f.setStyleHint(QFont.StyleHint.Monospace)
        self.script_edit.setFont(f)
        self.script_edit.textChanged.connect(self._mark_dirty)
        edit_layout.addWidget(self.script_edit)

        tool = QHBoxLayout()
        tool.setContentsMargins(14, 8, 14, 12)
        tool.setSpacing(10)
        lbl_timeout = QLabel(Translations.tr("modern.dashboard.timeout"))
        lbl_timeout.setObjectName("pageSubtitle")
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(BATCH_TIMEOUT_MIN_S, BATCH_TIMEOUT_MAX_S)
        self.timeout_spin.setValue(DEFAULT_BATCH_TIMEOUT_S)
        self.timeout_spin.setSuffix(" s")
        self.timeout_spin.valueChanged.connect(self._mark_dirty)
        tool.addWidget(lbl_timeout, 0, Qt.AlignmentFlag.AlignVCenter)
        tool.addWidget(self.timeout_spin, 0, Qt.AlignmentFlag.AlignVCenter)
        tool.addStretch()
        self.allow_batch_check = QCheckBox(
            Translations.tr("modern.dashboard.allow_batch"))
        self.allow_batch_check.setToolTip(
            Translations.tr("modern.dashboard.allow_batch_tip"))
        self.allow_batch_check.toggled.connect(self._on_allow_batch_toggled)
        tool.addWidget(self.allow_batch_check, 0, Qt.AlignmentFlag.AlignVCenter)
        self.save_btn = QPushButton(Translations.tr("modern.dashboard.batch.save"))
        self.save_btn.setDisabled(True)
        self.save_btn.clicked.connect(self._save_batches)
        tool.addWidget(self.save_btn)
        self.run_btn = QPushButton(Translations.tr("modern.dashboard.batch.run"))
        self.run_btn.setObjectName("primaryButton")
        self.run_btn.clicked.connect(self._run_batch)
        tool.addWidget(self.run_btn)
        edit_layout.addLayout(tool)
        right.addWidget(edit_panel)

        console_panel = QFrame()
        console_panel.setObjectName("panel")
        console_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        console_layout = QVBoxLayout(console_panel)
        console_layout.setContentsMargins(0, 0, 0, 0)
        console_layout.setSpacing(0)

        console_head = QHBoxLayout()
        console_head.setContentsMargins(14, 10, 10, 10)
        self.console_title = QLabel(Translations.tr("modern.dashboard.console"))
        self.console_title.setObjectName("sectionHeading")
        console_head.addWidget(self.console_title)
        console_head.addStretch()
        self.clear_btn = QPushButton(Translations.tr("modern.dashboard.batch.clear"))
        self.clear_btn.setObjectName("smallButton")
        self.clear_btn.clicked.connect(lambda: self.console_edit.clear())
        console_head.addWidget(self.clear_btn)
        console_layout.addLayout(console_head)

        self.console_edit = QPlainTextEdit()
        self.console_edit.setObjectName("consoleEdit")
        self.console_edit.setReadOnly(True)
        # Bound the buffer: an unbounded QPlainTextEdit slows down repaints
        # (notably after window activation) once batches ran often.
        self.console_edit.setMaximumBlockCount(5000)
        self.console_edit.setMinimumHeight(140)
        self.console_edit.setFont(f)
        console_layout.addWidget(self.console_edit)

        self.status_line = QLabel("")
        self.status_line.setObjectName("statusLine")
        self.status_line.setContentsMargins(14, 6, 14, 8)
        console_layout.addWidget(self.status_line)
        right.addWidget(console_panel)

        batch_row.addLayout(right, 1)
        layout.addLayout(batch_row)
        layout.addStretch()

    # ── Public API ───────────────────────────────────────────────────────

    def set_device(self, device_id: str) -> None:
        """Open the dashboard for *device_id* (reset state, start polling)."""
        # Drop any in-flight work for the previous device: its results would
        # otherwise paint the old host's metrics into the new dashboard (and
        # a finished old thread could clear the *new* thread's references).
        self._stop_metrics_worker()
        self._stop_batch_worker()
        device = self.config.get_device_by_id(device_id)
        self._device_id = device_id
        self._device = device
        self._metrics_ok = False
        self._cred_warned = False
        self._watch_entries = (
            ConfigManager.get_device_watch_processes(device)
            if device is not None else [])
        self._gpu_high_count = 0
        self._host_protocol = None
        self._rebuild_service_widgets()
        for card in self.cards.values():
            card.reset_display()
        self.console_edit.clear()
        self.status_line.setText("")
        self.refresh_device_header()
        self._load_batches()
        self._update_run_enabled()
        if self._device is not None:
            self._poll_metrics()
        self._timer.start()

    def refresh_device_header(self) -> None:
        """Refresh name/IP after an edit while the dashboard is open."""
        if self._device_id is None:
            return
        device = self.config.get_device_by_id(self._device_id)
        self._device = device
        if device is None:
            self.title.setText("—")
            self.mono.setText("")
            self._update_nav_ui()
            return
        self.title.setText(device.get("name", ""))
        self._update_mono_line()
        self._update_nav_ui()
        # Watch list may have changed in the device dialog while open.
        watch = ConfigManager.get_device_watch_processes(device)
        if watch != self._watch_entries:
            self._watch_entries = watch
            self._rebuild_service_widgets()

    # ── Prev/next device navigation ──────────────────────────────────────

    def set_nav_statuses(self, statuses: dict[str, str]) -> None:
        """Inject last known ping statuses (prev/next skips offline ones)."""
        self._nav_statuses = dict(statuses)
        self._update_nav_ui()

    def _nav_candidates(self) -> list[dict]:
        """Devices reachable via prev/next, in the devices-screen order.

        Devices whose last known ping status is explicitly ``"offline"`` are
        skipped; ``"unknown"``/``"waking"`` stay reachable. The currently
        open device is always part of the sequence (position badge and
        border checks keep working even when it went offline).
        """
        devices = self._ordered_devices()
        if self._nav_statuses is None:
            return devices
        return [
            d for d in devices
            if d.get("id") == self._device_id
            or self._nav_statuses.get(d.get("id")) != "offline"
        ]

    def _ordered_devices(self) -> list[dict]:
        """Devices in the devices-screen order (shared sort key).

        The "status" sort needs live ping results that only the devices
        screen has; the dashboard falls back to name order for it (like an
        all-unknown status list).
        """
        devices = list(self.config.get_devices())
        key = self.config.get_devices_sort_key()
        if key == "ip":
            return sorted(devices, key=lambda d: ip_sort_key(str(d.get("ip", ""))))
        if key == "mac":
            return sorted(devices, key=lambda d: str(d.get("mac", "")).upper())
        return sorted(devices, key=lambda d: str(d.get("name", "")).lower())

    def _nav_index(self) -> int:
        """Index of the open device in the reachable sequence (-1 if none)."""
        if self._device_id is None:
            return -1
        return next(
            (i for i, d in enumerate(self._nav_candidates())
             if d.get("id") == self._device_id), -1)

    def neighbour_device_id(self, direction: int) -> str | None:
        """Id of the previous (-1) / next (+1) device, None at the border.

        Offline devices are not part of the sequence (see
        :meth:`_nav_candidates`), so they are skipped in both directions.
        """
        devices = self._nav_candidates()
        i = self._nav_index()
        if i < 0:
            return None
        j = i + direction
        if j < 0 or j >= len(devices):
            return None
        return devices[j].get("id")

    def _update_nav_ui(self) -> None:
        """Position badge + prev/next sensitivity (hidden with one device)."""
        devices = self._nav_candidates()
        i = self._nav_index()
        many = len(devices) > 1 and i >= 0
        self.pos_label.setVisible(many)
        self.prev_btn.setVisible(many)
        self.next_btn.setVisible(many)
        if not many:
            self.pos_label.setText("")
            return
        self.pos_label.setText(Translations.tr(
            "modern.dashboard.position", index=i + 1, total=len(devices)))
        self.prev_btn.setEnabled(i > 0)
        self.next_btn.setEnabled(i < len(devices) - 1)

    def _update_mono_line(self) -> None:
        """Header line: ``IP · MAC · Host Service vN`` (version once known)."""
        if self._device is None:
            self.mono.setText("")
            return
        ip = self._device.get("ip", "")
        mac = self._device.get("mac", "")
        parts = [p for p in (ip, mac) if p]
        if self._host_protocol is not None:
            parts.append(Translations.tr(
                "modern.dashboard.svc.version", version=self._host_protocol))
        self.mono.setText(" · ".join(parts))

    def retranslate(self) -> None:
        self.back_btn.setText(Translations.tr("modern.dashboard.back"))
        self.prev_btn.setToolTip(Translations.tr("modern.dashboard.prev"))
        self.next_btn.setToolTip(Translations.tr("modern.dashboard.next"))
        self._update_nav_ui()
        self.lib_title.setText(Translations.tr("modern.dashboard.batch.title"))
        self.batch_list.setToolTip(Translations.tr("modern.dashboard.batch.reorder_tip"))
        # Re-render the grip glyph so its color follows a dark/light switch
        # (apply_modern_theme runs right before retranslate()).
        self.batch_list.rebuild_grip_icon()
        self.new_btn.setText(Translations.tr("modern.dashboard.batch.new"))
        self.dup_btn.setText(Translations.tr("modern.dashboard.batch.duplicate"))
        self.copy_btn.setText(Translations.tr("modern.dashboard.batch.copy"))
        self.delete_btn.setText(Translations.tr("modern.dashboard.batch.delete"))
        self.save_btn.setText(Translations.tr("modern.dashboard.batch.save"))
        self.run_btn.setText(Translations.tr("modern.dashboard.batch.run"))
        self.clear_btn.setText(Translations.tr("modern.dashboard.batch.clear"))
        self.console_title.setText(Translations.tr("modern.dashboard.console"))
        self.allow_batch_check.setText(
            Translations.tr("modern.dashboard.allow_batch"))
        self.allow_batch_check.setToolTip(
            Translations.tr("modern.dashboard.allow_batch_tip"))
        self.name_edit.setPlaceholderText(
            Translations.tr("modern.dashboard.batch.untitled"))
        for key, card in self.cards.items():
            card.set_title(Translations.tr(f"modern.dashboard.metric.{key}"))
        # Watched-process widgets: rebuild (static labels) + repaint state
        if self._watch_entries:
            self._rebuild_service_widgets()
            if self._metrics_ok:
                self._update_services(self._last_processes)
        # Re-apply metric-dependent texts (detail lines, status line)
        if self._device is not None:
            self._update_mono_line()
            self._load_batches()

    def cancel_workers(self) -> None:
        self._timer.stop()
        self._stop_metrics_worker(JOIN_ON_SHUTDOWN_MS)
        self._stop_batch_worker(JOIN_ON_SHUTDOWN_MS)

    # ── Lifecycle: pause polling while hidden ────────────────────────────

    def hideEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        self._timer.stop()
        super().hideEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().showEvent(event)
        if self._device_id is not None:
            self._timer.start()

    # ── Metrics polling ──────────────────────────────────────────────────

    def _on_interval_changed(self, index: int) -> None:
        ms = self.interval_combo.itemData(index)
        if ms:
            self.config.set_dashboard_interval_ms(int(ms))
            self._timer.setInterval(int(ms))

    def _poll_metrics(self) -> None:
        if self._device is None or self._metrics_busy:
            return  # single-flight: skip while a request is still running
        if self._batch_reordering:
            # A batch drag runs a nested Qt event loop (DoDragDrop). Starting a
            # poll — and rebuilding the panel from its reply — inside that loop
            # is churn at exactly the wrong moment, so this tick is skipped.
            return
        if HEADLESS_MODE:
            # No network I/O in headless/test runs (mirrors DevicesView).
            return
        ip = self._device.get("ip", "")
        if not ip:
            self._show_offline(Translations.tr("dialog.no_ip.message",
                                               name=self._device.get("name", "")))
            return
        if not (self._device.get("username", "")
                and self._device.get("password", "")):
            # Without credentials every host-service request is rejected —
            # skip the network round-trip and tell the user once.
            self._show_offline(
                "", text=Translations.tr("modern.dashboard.creds.message"))
            self._warn_credentials()
            return
        self._metrics_busy = True
        worker = MetricsWorker(
            ip, self._device.get("username", ""), self._device.get("password", ""),
            watch=self._watch_entries or None,
            api_key=ConfigManager.get_device_api_key(self._device))
        thread = QThread()
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        # Reply handlers check WHICH poll answered: ``run()`` suppresses its
        # signal once cancelled, but a reply can already be queued in the GUI
        # event loop when a device switch cancels it. Delivering that late
        # answer would paint the previous host's metrics (or its offline
        # badge) into the freshly opened dashboard.
        worker.metrics_ready.connect(
            lambda data, w=worker: self._on_metrics_reply(w, data))
        worker.failed.connect(
            lambda message, w=worker: self._on_metrics_failure(w, message))
        worker.metrics_ready.connect(thread.quit)
        worker.failed.connect(thread.quit)
        # Capture thread *and* worker: a stale poll finishing late must not
        # clear the references of a newer one (device switch / restart), and
        # neither object may go through deleteLater() — see app_core's note on
        # QThread retirement.
        thread.finished.connect(
            lambda t=thread, w=worker: self._metrics_thread_done(t, w))
        self._metrics_worker = worker
        self._metrics_thread = thread
        thread.start()

    def _metrics_thread_done(self, thread: QThread | None = None,
                             worker: MetricsWorker | None = None) -> None:
        if thread is not None:
            retire_thread(thread, worker)
        if thread is not None and self._metrics_thread is not thread:
            return  # stale worker — the current poll keeps its state
        self._metrics_busy = False
        self._metrics_thread = None
        self._metrics_worker = None

    def _stop_metrics_worker(self,
                            join_ms: int = JOIN_ON_SWITCH_MS) -> None:
        # cancel() closes the in-flight socket so a blocked recv() aborts and
        # run() returns; then the thread's event loop can quit and be joined.
        worker, thread = self._metrics_worker, self._metrics_thread
        self._metrics_worker = None
        self._metrics_thread = None
        if worker is not None:
            worker.cancel()
        if thread is not None:
            thread.quit()
            if not thread.wait(join_ms):
                # Join timed out — a request to a slow host (a name with
                # several unreachable DNS records) outlives the budget. The
                # attribute is already cleared, so the only references left
                # to this QThread are the ones inside its own ``finished``
                # connection: a reference cycle the garbage collector is free
                # to break, which would destroy the QThread while its OS
                # thread is still running. Qt answers that with
                # qFatal("QThread: Destroyed while thread is still running")
                # followed by abort() — a hard crash without a Python
                # traceback (seen when switching dashboards quickly).
                # ``retire_thread`` parks it until the OS thread really ends.
                retire_thread(thread, worker)
        self._metrics_busy = False

    def _on_metrics_reply(self, worker: "MetricsWorker | None",
                          data: dict) -> None:
        """``metrics_ready`` relay — only the current poll may paint."""
        if worker is not self._metrics_worker:
            return
        self._on_metrics(data)

    def _on_metrics_failure(self, worker: "MetricsWorker | None",
                            message: str) -> None:
        """``failed`` relay — only the current poll may report offline."""
        if worker is not self._metrics_worker:
            return
        self._on_metrics_failed(message)

    def _on_metrics(self, data: dict) -> None:
        if not self._metrics_ok:
            self._metrics_ok = True
            self._set_badge("online")
        na = Translations.tr("modern.dashboard.metric.na")

        # Host service protocol version behind the MAC in the header.
        protocol = data.get("protocol")
        new_proto = protocol if isinstance(protocol, int) else None
        if new_proto != self._host_protocol:
            self._host_protocol = new_proto
            self._update_mono_line()

        cpu = data.get("cpu")
        cpu_count = data.get("cpu_count")
        cpu_detail = (
            Translations.tr("modern.dashboard.metric.cpu_detail", count=cpu_count)
            if cpu_count else "")
        uptime = _fmt_uptime(data.get("uptime"))
        if uptime:
            cpu_detail = f"{cpu_detail}\n{Translations.tr('modern.dashboard.uptime', value=uptime)}" if cpu_detail else Translations.tr("modern.dashboard.uptime", value=uptime)
        self.cards["cpu"].set_value(cpu, cpu_detail)

        ram_used, ram_total = data.get("ram_used"), data.get("ram_total")
        ram_detail = ""
        if ram_used is not None and ram_total:
            ram_detail = Translations.tr(
                "modern.dashboard.metric.mem_detail",
                used=_fmt_bytes_gb(ram_used), total=_fmt_bytes_gb(ram_total))
        ram_pct = data.get("ram_percent")
        if ram_pct is None and ram_used is not None and ram_total:
            ram_pct = ram_used / ram_total * 100.0
        self.cards["ram"].set_value(ram_pct, ram_detail)

        self.cards["gpu"].set_value(data.get("gpu"), str(data.get("gpu_name") or na))

        vram_used, vram_total = data.get("vram_used"), data.get("vram_total")
        vram_detail = na
        vram_pct = None
        if vram_used is not None and vram_total:
            vram_detail = Translations.tr(
                "modern.dashboard.metric.mem_detail",
                used=_fmt_bytes_gb(vram_used), total=_fmt_bytes_gb(vram_total))
            vram_pct = vram_used / vram_total * 100.0
        self.cards["vram"].set_value(vram_pct, vram_detail)

        # Watched processes (chips + services panel). The GPU-load counter
        # feeds the "inference active" heuristic and counts consecutive
        # high samples; a missing/None GPU sample resets it.
        gpu_pct = data.get("gpu")
        if gpu_pct is not None and gpu_pct >= INFERENCE_GPU_PCT:
            self._gpu_high_count += 1
        else:
            self._gpu_high_count = 0
        self._update_services(data.get("processes"))
        # The host just became reachable — "run_btn" may have been disabled
        # because metrics had not arrived yet when the opt-in was toggled.
        self._update_run_enabled()

    def _on_metrics_failed(self, message: str) -> None:
        if "authentication" in message.lower():
            # Stored credentials were rejected by the host service — the
            # generic "host unreachable" text would be misleading here.
            self._show_offline(
                message, text=Translations.tr("modern.dashboard.creds.message"))
            self._warn_credentials()
            return
        self._show_offline(message)

    def _show_offline(self, message: str,
                      text: "str | None" = None) -> None:
        self._metrics_ok = False
        self._gpu_high_count = 0
        # The version is only known while the host service answers.
        if self._host_protocol is not None:
            self._host_protocol = None
            self._update_mono_line()
        self._hide_services()
        self._set_badge("offline")
        for card in self.cards.values():
            card.gauge.set_value(None)
        self.status_line.setText(
            text or Translations.tr("modern.dashboard.offline", message=message))
        self._update_run_enabled()

    def _warn_credentials(self) -> None:
        """Popup about missing/incorrect credentials (once per device open)."""
        if self._cred_warned:
            return
        self._cred_warned = True
        QMessageBox.warning(
            self,
            Translations.tr("modern.dashboard.creds.title"),
            Translations.tr("modern.dashboard.creds.message"),
        )

    def _set_badge(self, status: str) -> None:
        name = {"online": "badgeOnline", "offline": "badgeOffline"}.get(
            status, "badgeUnknown")
        if self.badge.objectName() != name:
            self.badge.setObjectName(name)
            style = self.badge.style()
            style.unpolish(self.badge)
            style.polish(self.badge)
        self.badge.setText(Translations.tr(f"status.{status}"))
        # Keep the nav status cache in sync with what the dashboard learns
        # live, so prev/next reflects this device going up/down too.
        if self._device_id is not None and self._nav_statuses is not None:
            if self._nav_statuses.get(self._device_id) != status:
                self._nav_statuses[self._device_id] = status
                self._update_nav_ui()

    # ── Watched processes (service chips + services panel) ───────────────

    def _rebuild_service_widgets(self) -> None:
        """(Re)create chips + panel rows for the current watch entries."""
        for chip in self._chip_widgets.values():
            chip.setParent(None)
            chip.deleteLater()
        self._chip_widgets.clear()
        for row in self._svc_row_widgets.values():
            row.setParent(None)
            row.deleteLater()
        self._svc_row_widgets.clear()
        for entry in self._watch_entries:
            chip = ServiceChip(entry)
            self._chip_holder.addWidget(chip)
            self._chip_widgets[entry] = chip
            row = ServiceRow(entry)
            row.setObjectName("svcRow")
            if self._svc_row_holder.count():
                sep = QFrame()
                sep.setObjectName("rowSeparator")
                sep.setFrameShape(QFrame.Shape.HLine)
                self._svc_row_holder.addWidget(sep)
            self._svc_row_holder.addWidget(row)
            self._svc_row_widgets[entry] = row
        has_watch = bool(self._watch_entries)
        self.svc_panel.setVisible(False)  # hidden until processes data arrives
        self.svc_title.setText(Translations.tr("modern.dashboard.svc.title"))
        self.svc_subtitle.setText("")

    def _update_services(self, processes: dict | None) -> None:
        """Paint chips + panel from the metrics ``processes`` map.

        *processes* is None while the host is unreachable or its service is
        too old (no watch support) - then everything service-related hides.
        """
        if not self._watch_entries:
            return
        supported = isinstance(processes, dict)
        self._last_processes = processes if supported else None
        self.svc_panel.setVisible(supported)
        inferring = self._gpu_high_count >= INFERENCE_GPU_POLLS
        for entry, chip in self._chip_widgets.items():
            info = processes.get(entry) if supported else None
            chip.set_state(info)
        for entry, row in self._svc_row_widgets.items():
            info = processes.get(entry) if supported else None
            row.update_info(info, inferring=inferring)
        if supported:
            self.svc_subtitle.setText(
                Translations.tr("modern.dashboard.svc.subtitle"))

    def _hide_services(self) -> None:
        """Host offline / no watch config: hide chips and panel."""
        for chip in self._chip_widgets.values():
            chip.set_state(None)
        self.svc_panel.setVisible(False)

    # ── Batch library ────────────────────────────────────────────────────

    def _batches(self) -> list[dict]:
        if self._device is None:
            return []
        return self.config.get_device_batches(self._device)

    def _load_batches(self) -> None:
        self.batch_list.blockSignals(True)
        self.batch_list.clear()
        self.batch_list.reset_hover()
        for batch in self._batches():
            # No grip icon here: BatchListWidget shows the 6-dot handle
            # only on the row under the mouse (entered/left signals).
            # No per-item payload either: reordering is driven by the
            # source/target rows reported by dropEvent, so the list is
            # always rebuilt from the config and can never drift from it.
            item = QListWidgetItem(
                batch.get("name") or
                Translations.tr("modern.dashboard.batch.untitled"))
            self.batch_list.addItem(item)
        self.batch_list.blockSignals(False)
        # Copying needs at least one batch AND another device to copy to.
        others = [d for d in self._ordered_devices()
                  if d.get("id") != self._device_id]
        self.copy_btn.setEnabled(bool(self._batches()) and bool(others))
        if self._batch_active >= len(self._batches()):
            self._batch_active = -1
        if self._batches() and self._batch_active < 0:
            self.batch_list.setCurrentRow(0)
        elif self._batch_active >= 0:
            self.batch_list.setCurrentRow(self._batch_active)
        else:
            self._show_batch(None)
        self._update_batch_actions()

    def _update_batch_actions(self) -> None:
        """Duplizieren/Löschen need a selected batch to have a target."""
        has_current = 0 <= self._batch_active < len(self._batches())
        self.dup_btn.setEnabled(has_current)
        self.delete_btn.setEnabled(has_current)

    def _on_batch_selected(self, row: int) -> None:
        if self._batch_reordering:
            # During an InternalMove the view fires currentRowChanged with
            # shifting indices (the source row is removed before the drop
            # lands); _commit_batch_reorder applies the final row.
            return
        # Store pending edits of the previous batch before switching
        self._commit_editor()
        self._batch_active = row
        batches = self._batches()
        self._show_batch(batches[row] if 0 <= row < len(batches) else None)
        self._update_batch_actions()

    # ── Drag & drop reordering ──────────────────────────────────────

    def _begin_batch_drag(self) -> None:
        """Flush pending editor edits before a drag starts."""
        self._commit_editor()
        self._pending_batch_move = None
        self._batch_reordering = True

    def _end_batch_drag(self) -> None:
        self._batch_reordering = False
        self._pending_batch_move = None

    def _record_batch_move(self, source: int, target: int) -> None:
        """Remember the drop reported by BatchListWidget.dropEvent().

        *target* is the drop indicator's insertion index in the list
        BEFORE the source row is removed (Qt's moveRow convention).
        """
        if self._batch_reordering:
            self._pending_batch_move = (source, target)

    def _commit_batch_reorder(self) -> None:
        """Apply the drop recorded during the drag (startDrag finally)."""
        move, self._pending_batch_move = self._pending_batch_move, None
        if move is None:
            return
        self._apply_batch_move(*move)

    def _apply_batch_move(self, source: int, target: int) -> None:
        """Move one batch dict in the config to the dropped position.

        The whole batch (name + script + timeout) travels as a unit, so a
        title can never end up paired with another batch's script. Runs
        inside Qt's drag event loop, so the list is NOT rebuilt here — a
        singleShot :meth:`_load_batches` right after the drag finished
        re-syncs the visible order with the persisted one.
        """
        if self._device is None or self._device_id is None:
            return
        batches = self._batches()
        if not (0 <= source < len(batches)):
            # Stale drag (e.g. the config changed underneath): restore.
            QTimer.singleShot(0, self._load_batches)
            return
        insert_at = target - 1 if target > source else target
        insert_at = max(0, min(insert_at, len(batches) - 1))
        if insert_at == source:
            return  # dropped back in place — nothing changed
        batches.insert(insert_at, batches.pop(source))
        try:
            self.config.set_device_batches(self._device_id, batches)
        except (ValueError, RuntimeError):
            QTimer.singleShot(0, self._load_batches)
            return
        self._batch_active = insert_at
        self._show_batch(batches[insert_at])
        self._update_batch_actions()
        QTimer.singleShot(0, self._load_batches)

    def _show_batch(self, batch: dict | None) -> None:
        self._batch_dirty = False
        self.save_btn.setDisabled(True)
        if batch is None:
            self.name_edit.blockSignals(True)
            self.script_edit.blockSignals(True)
            self.timeout_spin.blockSignals(True)
            self.name_edit.setText("")
            self.script_edit.setPlainText("")
            self.timeout_spin.setValue(DEFAULT_BATCH_TIMEOUT_S)
            self.name_edit.blockSignals(False)
            self.script_edit.blockSignals(False)
            self.timeout_spin.blockSignals(False)
            return
        self.name_edit.blockSignals(True)
        self.script_edit.blockSignals(True)
        self.timeout_spin.blockSignals(True)
        self.name_edit.setText(batch.get("name", ""))
        self.script_edit.setPlainText(batch.get("script", ""))
        self.timeout_spin.setValue(int(batch.get("timeout", DEFAULT_BATCH_TIMEOUT_S)))
        self.name_edit.blockSignals(False)
        self.script_edit.blockSignals(False)
        self.timeout_spin.blockSignals(False)

    def _commit_editor(self) -> None:
        """Write the editor content back into the active batch (in memory)."""
        if not self._batch_dirty or self._batch_active < 0 or self._device is None:
            return
        batches = self._batches()
        if self._batch_active >= len(batches):
            return
        batches[self._batch_active].update({
            "name": self.name_edit.text().strip(),
            "script": self.script_edit.toPlainText(),
            "timeout": self.timeout_spin.value(),
        })
        try:
            self.config.set_device_batches(self._device_id, batches)
        except (ValueError, RuntimeError):
            pass  # keep the editor state; user can retry with Save
        self._batch_dirty = False
        self.save_btn.setDisabled(True)
        item = self.batch_list.item(self._batch_active)
        if item is not None:
            item.setText(batches[self._batch_active]["name"] or
                         Translations.tr("modern.dashboard.batch.untitled"))

    def _mark_dirty(self) -> None:
        self._batch_dirty = True
        self.save_btn.setEnabled(True)

    def _new_batch(self) -> None:
        self._commit_editor()
        batches = self._batches()
        batches.append({
            "id": f"b{len(batches) + 1}-{datetime.now().strftime('%H%M%S')}",
            "name": Translations.tr("modern.dashboard.batch.untitled"),
            "script": "@echo off\r\n",
            "timeout": DEFAULT_BATCH_TIMEOUT_S,
        })
        self.config.set_device_batches(self._device_id, batches)
        self._batch_active = len(batches) - 1
        self._load_batches()
        self.batch_list.setCurrentRow(self._batch_active)

    def _duplicate_batch(self) -> None:
        self._commit_editor()
        batches = self._batches()
        if not (0 <= self._batch_active < len(batches)):
            return
        clone = dict(batches[self._batch_active])
        clone["id"] = f"b{len(batches) + 1}-{datetime.now().strftime('%H%M%S')}"
        clone["name"] = f"{clone['name']} (2)"[:64]
        batches.insert(self._batch_active + 1, clone)
        self.config.set_device_batches(self._device_id, batches)
        self._batch_active += 1
        self._load_batches()
        self.batch_list.setCurrentRow(self._batch_active)

    def _delete_batch(self) -> None:
        batches = self._batches()
        if not (0 <= self._batch_active < len(batches)):
            return
        name = batches[self._batch_active].get("name", "")
        answer = QMessageBox.question(
            self,
            Translations.tr("modern.dashboard.batch.delete"),
            Translations.tr("modern.dashboard.batch.confirm_delete", name=name),
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        batches.pop(self._batch_active)
        self.config.set_device_batches(self._device_id, batches)
        self._batch_active = min(self._batch_active, len(batches) - 1)
        self._load_batches()

    def _save_batches(self) -> None:
        self._commit_editor()

    def _copy_batches(self) -> None:
        """Copy the selected batches onto one or more other devices.

        The copy MERGES into each target's batch list: only target batches
        whose name matches a copied batch are overwritten, every other
        target batch stays untouched. The dialog warns about the number of
        name collisions and a confirmation precedes the write. Fresh ids
        are generated (same pattern as :meth:`_duplicate_batch`) so no id
        ever appears twice. This is pure local config work: no host
        command, hence no network-profile gating; execution on the target
        still needs its own opt-in.
        """
        if self._device is None or self._device_id is None:
            return
        self._commit_editor()
        batches = self._batches()
        targets = [d for d in self._ordered_devices()
                   if d.get("id") != self._device_id]
        if not batches or not targets:
            return
        dialog = BatchCopyDialog(self._device, batches, targets,
                                 self._nav_statuses, parent=self)
        if dialog.exec() != BatchCopyDialog.DialogCode.Accepted:
            return
        chosen_ids = set(dialog.target_device_ids)
        chosen = [d for d in targets if d.get("id") in chosen_ids]
        if not chosen:
            return
        selected = dialog.selected_batches()
        if not selected:
            return
        selected_names = {b.get("name", "") for b in selected}
        # (target, existing batches, same-name collision count) per target
        plan = []
        for target in chosen:
            existing = ConfigManager.get_device_batches(target)
            colliding = sum(1 for b in existing
                            if b.get("name", "") in selected_names)
            plan.append((target, existing, colliding))
        total_colliding = sum(c for _, _, c in plan)
        if total_colliding:
            if len(chosen) == 1:
                message = Translations.tr(
                    "modern.dashboard.batch.copy.confirm_replace",
                    name=chosen[0].get("name", ""),
                    count=total_colliding)
            else:
                names = ", ".join(t.get("name", "") for t in chosen)
                message = Translations.tr(
                    "modern.dashboard.batch.copy.confirm_replace_multi",
                    name=names, count=total_colliding)
            answer = QMessageBox.question(
                self,
                Translations.tr("modern.dashboard.batch.copy.title"),
                message,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        for target, existing_batches, colliding in plan:
            target_id = target.get("id")
            now = datetime.now().strftime("%H%M%S")
            # Merge by name: a copied batch replaces the target batch with
            # the same name in place (keeping its id); the rest are
            # appended with fresh ids. Target batches with a different
            # name stay untouched.
            merged = [dict(b) for b in existing_batches]
            by_name = {b.get("name", ""): i for i, b in enumerate(merged)}
            for batch in selected:
                clone = dict(batch)
                name = clone.get("name", "")
                if name in by_name:
                    clone["id"] = merged[by_name[name]]["id"]
                    merged[by_name[name]] = clone
                else:
                    clone["id"] = f"b{len(merged) + 1}-{now}"
                    by_name[name] = len(merged)
                    merged.append(clone)
            if len(merged) > MAX_BATCHES_PER_DEVICE:
                self._log(Translations.tr(
                    "modern.dashboard.batch.copy.limit_target",
                    name=target.get("name", ""),
                    limit=MAX_BATCHES_PER_DEVICE))
                continue
            try:
                self.config.set_device_batches(target_id, merged)
            except (ValueError, RuntimeError):
                self._log(Translations.tr(
                    "modern.dashboard.batch.copy.failed_target",
                    name=target.get("name", "")))
                continue
            if dialog.allow_batch_enabled():
                self.config.set_device_allow_batch(target_id, True)
            if colliding:
                message = Translations.tr(
                    "modern.dashboard.batch.copy.done_replaced",
                    name=target.get("name", ""),
                    count=len(selected), replaced=colliding)
            else:
                message = Translations.tr(
                    "modern.dashboard.batch.copy.done",
                    name=target.get("name", ""),
                    count=len(selected))
            self._log(message)
            self.status_line.setText(message)

    def _on_allow_batch_toggled(self, allowed: bool) -> None:
        if self._device_id is None:
            return
        self.config.set_device_allow_batch(self._device_id, allowed)
        self._update_run_enabled()

    # ── Batch execution ──────────────────────────────────────────────────

    def _update_run_enabled(self) -> None:
        device = self._device or {}
        enabled = bool(
            self._metrics_ok
            and device.get("allow_batch", False)
            and device.get("username")
            and not (self._batch_thread is not None)
        )
        self._run_enabled = enabled
        self.run_btn.setEnabled(enabled)
        self.batch_list.set_run_enabled(enabled)
        self.allow_batch_check.blockSignals(True)
        self.allow_batch_check.setChecked(bool(device.get("allow_batch", False)))
        self.allow_batch_check.blockSignals(False)

    def _log(self, text: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.console_edit.appendPlainText(f"[{stamp}] {text}")

    def _run_batch_row(self, row: int) -> None:
        """Play badge in a library row: select it, then confirm + run.

        Selecting first keeps the editor in sync with what actually runs
        (the row's stored batch), exactly like tapping the row does.
        """
        batches = self._batches()
        if not (0 <= row < len(batches)):
            return
        if self._batch_thread is not None:
            return  # a run is already in flight — the console reports it
        self.batch_list.setCurrentRow(row)
        if not self._run_enabled:
            # Parität Watch/mobile: the badge is visible but the run is
            # refused with the reason instead of silently doing nothing.
            self.status_line.setText(
                Translations.tr("modern.dashboard.batch.disabled"))
            return
        self._run_batch()

    def _run_batch(self) -> None:
        """Run button: the editor content runs after an explicit prompt."""
        if self._batch_run_precheck():
            self._confirm_and_run_batch()

    def _batch_run_precheck(self) -> bool:
        """Guards that run before the confirmation popup is worth showing."""
        if self._device is None or self._batch_thread is not None:
            return False
        # Public-network protection: run_batch is a privileged host-service
        # command and stays disabled on a PUBLIC network unless the user
        # opted in (settings). The host service gates independently.
        from wol_app.network_profile import is_privileged_command_blocked
        if is_privileged_command_blocked(
                self.config.get_allow_privileged_public_network()):
            QMessageBox.warning(
                self,
                Translations.tr("network.public_blocked.title"),
                Translations.tr("network.public_blocked.message"),
            )
            return False
        if not self.script_edit.toPlainText().strip():
            return False
        return True

    def _confirm_and_run_batch(self) -> None:
        """Ja/Nein prompt before the batch reaches the host service.

        Same question the Apple Watch app and both mobile apps ask
        (play badge + batch name + device), styled like the shutdown
        prompt. Batches run with SYSTEM rights on the target, so an
        accidental click must not be enough.
        """
        device = self._device or {}
        name = (self.name_edit.text().strip()
                or Translations.tr("modern.dashboard.batch.untitled"))
        dialog = ModernShutdownConfirmDialog(
            "",
            self,
            title_key="modern.dashboard.batch.run.title",
            message_key="modern.dashboard.batch.run.message",
            message_kwargs={"name": name,
                            "device": device.get("name", "")},
            yes_object_name="primaryButton",
            icon="play")
        if not dialog.exec():
            return
        self._start_batch_run()

    def _start_batch_run(self) -> None:
        """Send the (unsaved) editor content to the host service."""
        # Run the editor content (even unsaved), after committing to the library
        self._commit_editor()
        script = self.script_edit.toPlainText()
        if not script.strip():
            return
        name = self.name_edit.text().strip() or \
            Translations.tr("modern.dashboard.batch.untitled")
        self._log(Translations.tr("modern.dashboard.batch.started", name=name))
        self.status_line.setText(Translations.tr("modern.dashboard.batch.running"))
        self.run_btn.setEnabled(False)
        # Badges dim while the run is in flight; _batch_thread_done() restores.
        self._run_enabled = False
        self.batch_list.set_run_enabled(False)

        device = self._device or {}
        worker = BatchWorker(
            device.get("ip", ""), script,
            device.get("username", ""), device.get("password", ""),
            timeout=float(self.timeout_spin.value()))
        thread = QThread()
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        # The relays drop answers of a run that was cancelled by a device
        # switch: its output belongs to another dashboard.
        worker.batch_finished.connect(
            lambda result, w=worker: self._on_batch_reply(w, result))
        worker.failed.connect(
            lambda message, w=worker: self._on_batch_failure(w, message))
        worker.batch_finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        # No deleteLater() for the thread or the worker moved into it; both are
        # retired once the OS thread has really ended (see app_core).
        thread.finished.connect(
            lambda t=thread, w=worker: self._batch_thread_done(t, w))
        self._batch_worker = worker
        self._batch_thread = thread
        thread.start()

    def _batch_thread_done(self, thread: QThread | None = None,
                           worker: BatchWorker | None = None) -> None:
        if thread is not None:
            retire_thread(thread, worker)
        if thread is not None and self._batch_thread is not thread:
            return  # stale worker — the current batch keeps its state
        self._batch_thread = None
        self._batch_worker = None
        self._update_run_enabled()

    def _stop_batch_worker(self,
                           join_ms: int = JOIN_ON_SWITCH_MS) -> None:
        # cancel() closes the in-flight socket so the batch request aborts and
        # the thread can be joined (see _stop_metrics_worker).
        worker, thread = self._batch_worker, self._batch_thread
        self._batch_worker = None
        self._batch_thread = None
        if worker is not None:
            worker.cancel()
        if thread is not None:
            thread.quit()
            if not thread.wait(join_ms):
                # Park instead of dropping the last reference to a running
                # QThread — same abort as described in _stop_metrics_worker.
                retire_thread(thread, worker)

    def _on_batch_reply(self, worker: "BatchWorker | None",
                        result: dict) -> None:
        """``batch_finished`` relay — only the current run may report."""
        if worker is not self._batch_worker:
            return
        self._on_batch_finished(result)

    def _on_batch_failure(self, worker: "BatchWorker | None",
                          message: str) -> None:
        """``failed`` relay — only the current run may report."""
        if worker is not self._batch_worker:
            return
        self._on_batch_failed(message)

    def _on_batch_finished(self, result: dict) -> None:
        stdout = str(result.get("stdout", ""))
        stderr = str(result.get("stderr", ""))
        if stdout.strip():
            self.console_edit.appendPlainText(stdout.rstrip())
        if stderr.strip():
            self.console_edit.appendPlainText(stderr.rstrip())
        if result.get("truncated"):
            self._log(Translations.tr("modern.dashboard.batch.truncated"))
        exit_code = result.get("exit_code")
        duration = result.get("duration_ms", 0)
        self._log(Translations.tr("modern.dashboard.batch.exit", code=exit_code))
        self.status_line.setText(Translations.tr(
            "modern.dashboard.batch.duration",
            seconds=f"{duration / 1000:.1f}"))

    def _on_batch_failed(self, message: str) -> None:
        self._log(f"✗ {message}")
        self.status_line.setText("")
