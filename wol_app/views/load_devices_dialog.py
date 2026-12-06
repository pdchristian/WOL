"""Step 1 of "Load from Host": connect to a peer WOL Host Service.

Offers two input modes (like the Ladeprototyp):

* **Known device** — the locally saved device list is searchable; selecting
  an entry prefills host, username *and* the password already stored for
  that device (the same credentials the shutdown feature uses — they are
  decrypted locally only and never leave the machine any further).
* **Manual** — the plain host/port/user/password form for PCs that are not
  in the list.

Connecting calls :func:`wol_app.host_service_client.get_devices` on a worker
thread (same QThread discipline as the network scan) and hands the fetched
device list to :class:`~wol_app.views.merge_dialog.MergeWizardDialog`. The
remote host never sees or sends passwords — the merge always keeps local ones.
"""

from __future__ import annotations

import socket

from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from wol_app.app_core import _track_thread, release_finished_thread
from wol_app.device_merge import plan_merge
from wol_app.host_service_client import HOST_SERVICE_PORT, get_devices
from wol_app.translations import Translations
from wol_app.views.merge_dialog import MergeWizardDialog, build_step_bar


class _FetchWorker(QObject):
    """Runs the blocking ``get_devices`` call off the GUI thread."""

    done = pyqtSignal(dict)  # {"ok": bool, "payload": dict | str}

    def __init__(self, host: str, username: str, password: str,
                 port: int) -> None:
        super().__init__()
        self.host = host
        self.username = username
        self.password = password
        self.port = port

    def run(self) -> None:
        try:
            ok, payload = get_devices(self.host, self.username, self.password,
                                      port=self.port, timeout=10.0)
        except Exception as exc:  # defensive: never let the thread die silently
            ok, payload = False, str(exc)
        self.done.emit({"ok": ok, "payload": payload})


class LoadDevicesDialog(QDialog):
    """Modal host-connect dialog; ``applied_total`` reports merge result."""

    def __init__(self, config, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.config = config
        self.stats: dict[str, int] = {}
        self.applied_total = 0
        self._fetch_thread: QThread | None = None
        self._fetch_worker: _FetchWorker | None = None
        self._picked: dict | None = None   # selected known device (candidate)
        self._candidates = self._build_candidates()
        self._device_mode = False

        self.setWindowTitle(Translations.tr("load.title"))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 18)
        outer.setSpacing(12)

        outer.addWidget(build_step_bar(
            [Translations.tr("merge.step.host"),
             Translations.tr("merge.step.merge"),
             Translations.tr("merge.step.result")], 0))

        title = QLabel(Translations.tr("load.title"))
        title.setObjectName("pageTitle")
        outer.addWidget(title)
        subtitle = QLabel(Translations.tr("load.subtitle"))
        subtitle.setObjectName("pageSubtitle")
        outer.addWidget(subtitle)

        banner = QLabel(Translations.tr("load.banner.info"))
        banner.setObjectName("mergeBanner")
        banner.setWordWrap(True)
        outer.addWidget(banner)

        # ── Mode tabs: known device from the list, or manual entry ──
        tab_row = QHBoxLayout()
        tab_row.setSpacing(4)
        self.dev_tab = QPushButton(Translations.tr("load.tab.devices"))
        self.man_tab = QPushButton(Translations.tr("load.tab.manual"))
        for b in (self.dev_tab, self.man_tab):
            b.setCheckable(True)
        self.dev_tab.clicked.connect(lambda: self._set_mode(True))
        self.man_tab.clicked.connect(lambda: self._set_mode(False))
        tab_row.addWidget(self.dev_tab)
        tab_row.addWidget(self.man_tab)
        tab_row.addStretch()
        outer.addLayout(tab_row)

        self.pick_filter = QLineEdit()
        self.pick_filter.setPlaceholderText(Translations.tr("load.pick.filter"))
        self.pick_filter.setClearButtonEnabled(True)
        self.pick_filter.textChanged.connect(self._refresh_picks)
        outer.addWidget(self.pick_filter)

        self.pick_list = QListWidget()
        self.pick_list.setObjectName("loadPickList")
        self.pick_list.setMaximumHeight(210)
        self.pick_list.itemSelectionChanged.connect(self._on_pick)
        outer.addWidget(self.pick_list)

        # "… password taken over" banner with a link back to manual entry
        self.takeover_note = QLabel("")
        self.takeover_note.setObjectName("mergeBanner")
        self.takeover_note.setWordWrap(True)
        self.takeover_note.setVisible(False)
        outer.addWidget(self.takeover_note)
        reset_row = QHBoxLayout()
        reset_row.addStretch()
        self.reset_btn = QPushButton(Translations.tr("load.takeover.manual"))
        self.reset_btn.setObjectName("loadResetBtn")
        self.reset_btn.clicked.connect(lambda: self._clear_pick(keep_values=True))
        self.reset_btn.setVisible(False)
        reset_row.addWidget(self.reset_btn)
        outer.addLayout(reset_row)

        form = QFormLayout()
        form.setSpacing(10)
        self.host_input = QLineEdit()
        self.host_input.setPlaceholderText(
            Translations.tr("load.placeholder.host"))
        self.port_input = QLineEdit(str(HOST_SERVICE_PORT))
        self.port_input.setFixedWidth(96)
        self.user_input = QLineEdit()
        self.pass_input = QLineEdit()
        self.pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow(Translations.tr("load.label.host"), self.host_input)
        form.addRow(Translations.tr("load.label.port"), self.port_input)
        form.addRow(Translations.tr("load.label.user"), self.user_input)
        form.addRow(Translations.tr("load.label.password"), self.pass_input)
        outer.addLayout(form)

        hint = QLabel(Translations.tr("load.hint"))
        hint.setObjectName("rowMono")
        hint.setWordWrap(True)
        outer.addWidget(hint)

        self.status_note = QLabel("")
        self.status_note.setObjectName("mergeBanner")
        self.status_note.setWordWrap(True)
        self.status_note.setVisible(False)
        outer.addWidget(self.status_note)

        self.error_label = QLabel("")
        self.error_label.setObjectName("mergeBannerError")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        outer.addWidget(self.error_label)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.cancel_btn = QPushButton(Translations.tr("merge.button.cancel"))
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)
        self.connect_btn = QPushButton(Translations.tr("load.button.connect"))
        self.connect_btn.setObjectName("primaryButton")
        self.connect_btn.setDefault(True)
        self.connect_btn.clicked.connect(self._connect)
        btn_row.addWidget(self.connect_btn)
        outer.addLayout(btn_row)

        self.setMinimumWidth(520)
        # Default to the picker whenever there is something to pick from.
        self._set_mode(any(not c["self"] for c in self._candidates))
        if not self._device_mode:
            self.host_input.setFocus()

    # ── known-device picker ────────────────────────────────────────────────────────
    def _build_candidates(self) -> list[dict]:
        """Local devices usable as load targets, with a "this PC" marker.

        Only entries with an IP/hostname qualify (that is the connect host);
        passwords are read from the already-decrypted in-memory config and
        stay on this machine. Sorted: password-carrying devices first, own
        PC last, then by name.
        """
        host = socket.gethostname().lower()
        out: list[dict] = []
        for dev in self.config.get_devices():
            ip = str(dev.get("ip", "") or "").strip()
            if not ip:
                continue
            low = ip.lower()
            is_self = (low in ("localhost", "127.0.0.1", "::1")
                       or low == host or low.startswith(host + "."))
            out.append({
                "name": str(dev.get("name", "")),
                "ip": ip,
                "username": str(dev.get("username", "") or ""),
                "password": str(dev.get("password", "") or ""),
                "self": is_self,
            })
        out.sort(key=lambda c: (c["self"], not c["password"],
                                c["name"].lower()))
        return out

    def _set_mode(self, device_mode: bool) -> None:
        if device_mode and not any(not c["self"] for c in self._candidates):
            device_mode = False
        self._device_mode = device_mode
        self.dev_tab.setObjectName("loadTabOn" if device_mode else "loadTabIdle")
        self.man_tab.setObjectName("loadTabOn" if not device_mode else "loadTabIdle")
        self.dev_tab.setChecked(device_mode)
        self.man_tab.setChecked(not device_mode)
        self.dev_tab.setEnabled(any(not c["self"] for c in self._candidates))
        self.pick_filter.setVisible(device_mode)
        self.pick_list.setVisible(device_mode)
        if not device_mode:
            self._clear_pick(keep_values=True)   # values stay, just editable
        else:
            self._refresh_picks()

    def _refresh_picks(self) -> None:
        """Rebuild the list for the current filter text (keeping selection)."""
        needle = self.pick_filter.text().strip().lower()
        self.pick_list.blockSignals(True)
        self.pick_list.clear()
        for cand in self._candidates:
            hay = f"{cand['name']} {cand['ip']}".lower()
            if needle and needle not in hay:
                continue
            if cand["self"]:
                tail = f" · {Translations.tr('load.pick.self')}"
            else:
                mark = "🔑 " if cand["password"] else "⚠️ "
                key = "load.pick.pw" if cand["password"] else "load.pick.nopw"
                tail = f" · 👤 {cand['username']} · {mark}{Translations.tr(key)}"
            item = QListWidgetItem(f"{cand['name']}  ·  {cand['ip']}{tail}")
            item.setData(Qt.ItemDataRole.UserRole, cand)
            if cand["self"]:
                item.setFlags(item.flags()
                              & ~Qt.ItemFlag.ItemIsEnabled
                              & ~Qt.ItemFlag.ItemIsSelectable)
            self.pick_list.addItem(item)
            if (self._picked is not None
                    and cand["ip"] == self._picked["ip"]
                    and cand["name"] == self._picked["name"]):
                self.pick_list.setCurrentItem(item)
        self.pick_list.blockSignals(False)

    def _on_pick(self) -> None:
        items = self.pick_list.selectedItems()
        if not items:
            return
        cand = items[0].data(Qt.ItemDataRole.UserRole)
        if not cand or cand["self"]:
            return
        self._picked = cand
        self.host_input.setText(cand["ip"])
        self.user_input.setText(cand["username"])
        self.pass_input.setText(cand["password"])
        self._set_prefill_look(True)
        if cand["password"]:
            self.takeover_note.setText(Translations.tr(
                "load.takeover.pw", name=cand["name"],
                user=cand["username"] or "?"))
        else:
            self.takeover_note.setText(Translations.tr(
                "load.takeover.nopw", name=cand["name"]))
        self.takeover_note.setVisible(True)
        self.reset_btn.setVisible(True)
        self.error_label.setVisible(False)

    def _clear_pick(self, keep_values: bool) -> None:
        """Drop the known-device selection (fields may keep their values)."""
        self._picked = None
        if not keep_values:
            self.host_input.clear()
            self.user_input.clear()
            self.pass_input.clear()
        self._set_prefill_look(False)
        self.takeover_note.setVisible(False)
        self.reset_btn.setVisible(False)
        self.pick_list.blockSignals(True)
        self.pick_list.clearSelection()
        self.pick_list.blockSignals(False)

    def _set_prefill_look(self, on: bool) -> None:
        """Accent the borders of auto-filled fields (QSS property selector)."""
        for w in (self.host_input, self.user_input, self.pass_input):
            w.setProperty("prefilled", "1" if on else "")
            w.style().unpolish(w)
            w.style().polish(w)

    # ── connect ────────────────────────────────────────────────────────
    def _connect(self) -> None:
        self.error_label.setVisible(False)
        self.status_note.setVisible(False)

        host = self.host_input.text().strip()
        if not host:
            self._show_error(Translations.tr("load.err.no_host"))
            self.host_input.setFocus()
            return
        try:
            port = int(self.port_input.text().strip())
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            self._show_error(Translations.tr("load.err.bad_port"))
            self.port_input.setFocus()
            return
        if not self.pass_input.text():
            if self._picked is not None and not self._picked["password"]:
                self._show_error(Translations.tr("load.err.no_pw_device"))
            else:
                self._show_error(Translations.tr("load.err.no_pw"))
            self.pass_input.setFocus()
            return

        # Tear down a still-running previous attempt before starting a new one.
        if self._fetch_thread is not None and self._fetch_thread.isRunning():
            self._fetch_thread.quit()
            self._fetch_thread.wait(1000)
            if self._fetch_thread.isRunning():
                _track_thread(self._fetch_thread)

        self.connect_btn.setEnabled(False)
        self._fetch_worker = _FetchWorker(
            host, self.user_input.text(), self.pass_input.text(), port)
        thread = QThread()
        self._fetch_thread = thread
        self._fetch_worker.moveToThread(thread)
        thread.started.connect(self._fetch_worker.run)
        self._fetch_worker.done.connect(self._on_reply)
        self._fetch_worker.done.connect(thread.quit)
        thread.finished.connect(
            lambda t=thread, w=self._fetch_worker: self._thread_done(t, w))
        thread.start()

    def _thread_done(self, thread: QThread, worker: QObject) -> None:
        if release_finished_thread(self, "_fetch_thread", thread, worker):
            self.connect_btn.setEnabled(True)

    # ── reply handling ─────────────────────────────────────────────────
    def _on_reply(self, result: dict) -> None:
        if not result.get("ok"):
            self._show_error(self._error_text(result.get("payload")))
            return

        payload = result["payload"]
        devices = payload.get("devices") or []
        if not devices:
            self.status_note.setText(Translations.tr("load.empty"))
            self.status_note.setObjectName("mergeBanner")
            self.status_note.setVisible(True)
            return

        rows = plan_merge(self.config.get_devices(), devices,
                          apply_passwords=False)
        source_label = self._source_label(payload)

        # Hand off to the shared wizard (merge → result) and hide this form.
        self.hide()
        wizard = MergeWizardDialog(
            self.config, rows, source_label=source_label,
            source_kind="load", batches_default=False, apply_passwords=False,
            parent=self.parent())
        accepted = wizard.exec() == QDialog.DialogCode.Accepted
        self.stats = wizard.stats
        self.applied_total = wizard.applied_total
        if accepted:
            self.accept()
        else:
            self.show()  # user cancelled the merge — let them retry/cancel

    def _source_label(self, payload: dict) -> str:
        host = self.host_input.text().strip()
        hn = str(payload.get("hostname") or "").strip()
        parts: list[str] = []
        if hn:
            parts.append(hn)
        if host and host != hn:
            parts.append(host)
        osv = str(payload.get("os") or "").strip()
        if osv:
            parts.append(osv)
        return "  ·  ".join(parts) or host

    def _error_text(self, payload) -> str:
        if payload == "network_untrusted":
            return Translations.tr("load.err.network")
        if payload == "no_config":
            return Translations.tr("load.err.no_config")
        if payload == "unsupported":
            return Translations.tr("load.err.old_service")
        return Translations.tr("load.err.generic", error=str(payload))

    def _show_error(self, text: str) -> None:
        self.error_label.setText(text)
        self.error_label.setVisible(True)
