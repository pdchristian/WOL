"""Push the local device list to one or more hosts (protocol v13).

Wizard mirroring :mod:`wol_app.views.load_devices_dialog`, but inverted:
instead of pulling a foreign list into this machine, the local device list
is pushed to a peer WOL Host Service which merges it into the *logged-in
user's* config there (see ``apply_devices`` in the host services).

Steps:

1. **Targets** — locally known devices become checkboxes (multiple targets
   at once, same picker as the load dialog); "Manuell" adds hosts that are
   not in the list. Devices without a stored password ask for one inline.
2. **Preview** — for every target the service's current ``get_devices``
   list is fetched and the merge planned locally
   (:func:`wol_app.device_merge.plan_merge`, arguments swapped); the user
   opts every row in or out per target — a ticked-off device is simply not
   sent, so the target keeps its own values for it. The selection is stored
   per plan (``plan["selected"]``), not in the widgets, so it survives
   switching between targets. Devices that only exist on the target are
   shown as "keeps" rows — nothing is ever deleted.
3. **Push + result** — :func:`wol_app.host_service_client.set_devices`
   applies the merge on each target; the result lists per-target counts.

Passwords and API keys never leave this machine: the wire carries only the
public fields (the target keeps its own stored passwords), and the login
password of a target is used solely to authenticate there.
"""

from __future__ import annotations

import socket

from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from wol_app.app_core import _track_thread, release_finished_thread
from wol_app.device_merge import (
    ACTION_INVALID,
    ACTION_NEW,
    ACTION_UNCHANGED,
    ACTION_UPDATE,
    MergeRow,
    normalize_mac,
    plan_merge,
    public_local_entries,
)
from wol_app.host_service_client import (
    HOST_SERVICE_PORT,
    get_devices,
    set_devices,
)
from wol_app.translations import Translations
from wol_app.views.merge_dialog import build_step_bar, field_labels

_TAG_OBJECT = {
    ACTION_NEW: "tagNew",
    ACTION_UPDATE: "tagUpdated",
    ACTION_UNCHANGED: "tagUnchanged",
    ACTION_INVALID: "tagInvalid",
    "keeps": "tagKeeps",
    "skipped": "tagSkipped",
}
_TAG_KEY = {
    ACTION_NEW: "merge.tag.new",
    ACTION_UPDATE: "merge.tag.updated",
    ACTION_UNCHANGED: "merge.tag.unchanged",
    ACTION_INVALID: "merge.tag.invalid",
    "keeps": "push.tag.keeps",
    "skipped": "push.tag.skipped",
}


class _SeqWorker(QObject):
    """Fetches or pushes per target, sequentially, off the GUI thread."""

    progress = pyqtSignal(int, int, str)   # i (1-based), n, target name
    done = pyqtSignal(list)                # [{"target","ok","payload"}, ...]

    def __init__(self, kind: str, targets: list[dict],
                 entries_by_target: "dict | None",
                 options: "dict | None") -> None:
        super().__init__()
        self.kind = kind                    # "fetch" | "push"
        self.targets = targets
        self.entries_by_target = entries_by_target or {}
        self.options = options or {}

    def run(self) -> None:
        results: list[dict] = []
        total = len(self.targets)
        for idx, target in enumerate(self.targets, start=1):
            self.progress.emit(idx, total, target["name"])
            try:
                if self.kind == "fetch":
                    ok, payload = get_devices(
                        target["ip"], target["username"], target["password"],
                        port=target["port"], timeout=10.0)
                else:
                    ok, payload = set_devices(
                        target["ip"], target["username"], target["password"],
                        self.entries_by_target.get(target["name"], []),
                        include_batches=bool(
                            self.options.get("include_batches", False)),
                        include_platform_watch=bool(
                            self.options.get("include_platform_watch", True)),
                        port=target["port"], timeout=15.0)
            except Exception as exc:  # defensive: never kill the thread
                ok, payload = False, str(exc)
            results.append({"target": target, "ok": ok, "payload": payload})
        self.done.emit(results)


class PushDevicesDialog(QDialog):
    """Modal push wizard; ``applied_total`` counts changed devices overall."""

    def __init__(self, config, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.config = config
        self.stats: dict[str, int] = {}
        self.applied_total = 0
        self._seq_thread: QThread | None = None
        self._seq_worker: _SeqWorker | None = None
        self._candidates = self._build_candidates()
        self._device_mode = False
        self._suppress_checks = False
        self._plans: list[dict] = []   # one per selected target
        self._current = 0
        # current preview rows: idx -> (checkbox, title, tag)
        self._pv_ui: dict[int, tuple] = {}

        self.setWindowTitle(Translations.tr("push.title"))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 18)
        outer.setSpacing(12)

        self._stack = QStackedWidget()
        outer.addWidget(self._stack, 1)
        self._stack.addWidget(self._build_targets_page())
        self._stack.addWidget(self._build_preview_page())
        self._stack.addWidget(self._build_result_page())

        self.setMinimumWidth(640)
        self._set_mode(any(not c["self"] for c in self._candidates))

    # ── page 1: choose targets ─────────────────────────────────────────
    def _build_targets_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        lay.addWidget(build_step_bar(
            [Translations.tr("push.step.targets"),
             Translations.tr("push.step.preview"),
             Translations.tr("push.step.result")], 0))

        title = QLabel(Translations.tr("push.title"))
        title.setObjectName("pageTitle")
        lay.addWidget(title)
        subtitle = QLabel(Translations.tr("push.subtitle"))
        subtitle.setObjectName("pageSubtitle")
        lay.addWidget(subtitle)

        info = QLabel(Translations.tr("push.banner.info"))
        info.setObjectName("mergeBanner")
        info.setWordWrap(True)
        lay.addWidget(info)

        svc = QLabel(Translations.tr("push.banner.service"))
        svc.setObjectName("mergeBannerWarn")
        svc.setWordWrap(True)
        lay.addWidget(svc)

        tab_row = QHBoxLayout()
        tab_row.setSpacing(4)
        self.dev_tab = QPushButton(Translations.tr("push.tab.devices"))
        self.man_tab = QPushButton(Translations.tr("load.tab.manual"))
        for b in (self.dev_tab, self.man_tab):
            b.setCheckable(True)
        self.dev_tab.clicked.connect(lambda: self._set_mode(True))
        self.man_tab.clicked.connect(lambda: self._set_mode(False))
        tab_row.addWidget(self.dev_tab)
        tab_row.addWidget(self.man_tab)
        tab_row.addStretch()
        lay.addLayout(tab_row)

        self.pick_filter = QLineEdit()
        self.pick_filter.setPlaceholderText(Translations.tr("load.pick.filter"))
        self.pick_filter.setClearButtonEnabled(True)
        self.pick_filter.textChanged.connect(self._refresh_picks)
        lay.addWidget(self.pick_filter)

        self.pick_list = QListWidget()
        self.pick_list.setObjectName("loadPickList")
        self.pick_list.setMaximumHeight(240)
        self.pick_list.itemChanged.connect(self._on_check)
        lay.addWidget(self.pick_list)

        hint = QLabel(Translations.tr("push.pick.hint"))
        hint.setObjectName("rowMono")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        # ── manual target form (hidden unless the tab is active) ──
        self.man_form = QWidget()
        form = QFormLayout(self.man_form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(10)
        self.m_host = QLineEdit()
        self.m_host.setPlaceholderText(Translations.tr("load.placeholder.host"))
        self.m_port = QLineEdit(str(HOST_SERVICE_PORT))
        self.m_port.setFixedWidth(96)
        self.m_user = QLineEdit()
        self.m_pass = QLineEdit()
        self.m_pass.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow(Translations.tr("push.label.host"), self.m_host)
        form.addRow(Translations.tr("load.label.port"), self.m_port)
        form.addRow(Translations.tr("load.label.user"), self.m_user)
        form.addRow(Translations.tr("load.label.password"), self.m_pass)
        lay.addWidget(self.man_form)

        add_row = QHBoxLayout()
        self.add_btn = QPushButton(Translations.tr("push.button.add"))
        self.add_btn.clicked.connect(self._add_manual)
        add_row.addWidget(self.add_btn)
        add_row.addStretch()
        lay.addLayout(add_row)

        self.man_chips = QHBoxLayout()
        self.man_chips.setSpacing(8)
        lay.addLayout(self.man_chips)

        self.status_note = QLabel("")
        self.status_note.setObjectName("mergeBanner")
        self.status_note.setWordWrap(True)
        self.status_note.setVisible(False)
        lay.addWidget(self.status_note)

        self.error_label = QLabel("")
        self.error_label.setObjectName("mergeBannerError")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        lay.addWidget(self.error_label)

        self.summary = QLabel("")
        self.summary.setObjectName("mergeSummary")
        lay.addWidget(self.summary)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.cancel_btn = QPushButton(Translations.tr("merge.button.cancel"))
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)
        self.next_btn = QPushButton(Translations.tr("push.button.next"))
        self.next_btn.setObjectName("primaryButton")
        self.next_btn.setDefault(True)
        self.next_btn.clicked.connect(self._start_fetch)
        btn_row.addWidget(self.next_btn)
        lay.addLayout(btn_row)
        return page

    # ── page 2: per-target merge preview ───────────────────────────────
    def _build_preview_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        self.pv_step = build_step_bar(
            [Translations.tr("push.step.targets"),
             Translations.tr("push.step.preview"),
             Translations.tr("push.step.result")], 1)
        lay.addWidget(self.pv_step)

        title = QLabel(Translations.tr("push.title"))
        title.setObjectName("pageTitle")
        lay.addWidget(title)

        self.dir_label = QLabel("")
        self.dir_label.setObjectName("mergeSource")
        self.dir_label.setWordWrap(True)
        lay.addWidget(self.dir_label)

        self.tgt_bar = QHBoxLayout()
        self.tgt_bar.setSpacing(8)
        lay.addLayout(self.tgt_bar)

        banner = QLabel(Translations.tr("push.banner.preview"))
        banner.setObjectName("mergeBanner")
        banner.setWordWrap(True)
        lay.addWidget(banner)

        self.chips = QLabel("")
        self.chips.setObjectName("mergeChips")
        self.chips.setWordWrap(True)
        lay.addWidget(self.chips)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.pv_container = QWidget()
        self.pv_container.setObjectName("panel")
        self.pv_list = QVBoxLayout(self.pv_container)
        self.pv_list.setContentsMargins(4, 4, 4, 4)
        self.pv_list.setSpacing(0)
        scroll.setWidget(self.pv_container)
        lay.addWidget(scroll, 1)

        opt_row = QHBoxLayout()
        opt_row.setSpacing(16)
        self.batches_cb = QCheckBox(Translations.tr("merge.opt.batches"))
        self.batches_cb.setToolTip(Translations.tr("merge.opt.batches.tip"))
        self.platform_cb = QCheckBox(Translations.tr("merge.opt.platform"))
        self.platform_cb.setChecked(True)
        opt_row.addWidget(self.batches_cb)
        opt_row.addWidget(self.platform_cb)
        opt_row.addStretch()
        lay.addLayout(opt_row)

        self.error_label2 = QLabel("")
        self.error_label2.setObjectName("mergeBannerError")
        self.error_label2.setWordWrap(True)
        self.error_label2.setVisible(False)
        lay.addWidget(self.error_label2)

        self.status_note2 = QLabel("")
        self.status_note2.setObjectName("mergeBanner")
        self.status_note2.setWordWrap(True)
        self.status_note2.setVisible(False)
        lay.addWidget(self.status_note2)

        self.pv_sum = QLabel("")
        self.pv_sum.setObjectName("mergeSummary")
        self.pv_sum.setWordWrap(True)
        lay.addWidget(self.pv_sum)

        btn_row = QHBoxLayout()
        self.back_btn = QPushButton(Translations.tr("push.button.back"))
        self.back_btn.clicked.connect(lambda: self._stack.setCurrentIndex(0))
        btn_row.addWidget(self.back_btn)
        btn_row.addStretch()
        self.push_btn = QPushButton(Translations.tr("push.button.push"))
        self.push_btn.setObjectName("primaryButton")
        self.push_btn.clicked.connect(self._start_push)
        btn_row.addWidget(self.push_btn)
        lay.addLayout(btn_row)
        return page

    # ── page 3: per-target result ──────────────────────────────────────
    def _build_result_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        lay.addWidget(build_step_bar(
            [Translations.tr("push.step.targets"),
             Translations.tr("push.step.preview"),
             Translations.tr("push.step.result")], 2))

        title = QLabel(Translations.tr("push.result.title"))
        title.setObjectName("pageTitle")
        lay.addWidget(title)

        self.result_box = QVBoxLayout()
        self.result_box.setSpacing(6)
        lay.addLayout(self.result_box)
        lay.addStretch()

        self.result_sum = QLabel("")
        self.result_sum.setObjectName("mergeSummary")
        self.result_sum.setWordWrap(True)
        lay.addWidget(self.result_sum)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.close_btn = QPushButton(Translations.tr("push.button.close"))
        self.close_btn.setObjectName("primaryButton")
        self.close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.close_btn)
        lay.addLayout(btn_row)
        return page

    # ── target picker (checkbox list, mirrors the load dialog) ─────────
    def _build_candidates(self) -> list[dict]:
        """Local devices usable as push targets, with a "this PC" marker.

        Only entries with an IP/hostname qualify (that is the connect host);
        passwords stay machine-local and are only used to log in there.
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
                "pw_stored": bool(str(dev.get("password", "") or "")),
                "port": HOST_SERVICE_PORT,
                "self": is_self,
                "checked": False,
                "man": False,
            })
        out.sort(key=lambda c: (c["self"], not c["pw_stored"],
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
        self.man_form.setVisible(not device_mode)
        if device_mode:
            self._refresh_picks()

    def _refresh_picks(self) -> None:
        """Rebuild the checkbox list for the current filter text."""
        needle = self.pick_filter.text().strip().lower()
        self._suppress_checks = True
        self.pick_list.blockSignals(True)
        self.pick_list.clear()
        for idx, cand in enumerate(self._candidates):
            hay = f"{cand['name']} {cand['ip']}".lower()
            if needle and needle not in hay:
                continue
            if cand["self"]:
                tail = f" · {Translations.tr('load.pick.self')}"
            else:
                if cand["pw_stored"]:
                    mark = f"🔑 {Translations.tr('load.pick.pw')}"
                elif cand["password"]:
                    mark = f"🔑 {Translations.tr('push.pick.pw_entered')}"
                else:
                    mark = f"⚠️ {Translations.tr('load.pick.nopw')}"
                tail = f" · 👤 {cand['username']} · {mark}"
            item = QListWidgetItem(f"{cand['name']}  ·  {cand['ip']}{tail}")
            # an int index, not the dict: PyQt6 deep-copies dicts passed
            # through QVariant, so mutating item.data() would be lost
            item.setData(Qt.ItemDataRole.UserRole, idx)
            if cand["self"]:
                item.setFlags(item.flags()
                              & ~Qt.ItemFlag.ItemIsEnabled
                              & ~Qt.ItemFlag.ItemIsSelectable)
            else:
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(
                    Qt.CheckState.Checked if cand["checked"]
                    else Qt.CheckState.Unchecked)
            self.pick_list.addItem(item)
        self.pick_list.blockSignals(False)
        self._suppress_checks = False
        self._update_summary()

    def _on_check(self, item: QListWidgetItem) -> None:
        """Checkbox toggled: enforce a password for password-less targets."""
        if self._suppress_checks:
            return
        idx = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(idx, int) or idx >= len(self._candidates):
            return
        cand = self._candidates[idx]
        checked = item.checkState() == Qt.CheckState.Checked
        if checked and not cand["password"]:
            pw, ok = QInputDialog.getText(
                self, Translations.tr("push.pw.title"),
                Translations.tr("push.pw.ask", name=cand["name"]),
                QLineEdit.EchoMode.Password)
            if not ok or not pw.strip():
                self._suppress_checks = True
                item.setCheckState(Qt.CheckState.Unchecked)
                self._suppress_checks = False
                self._show_error(Translations.tr("push.err.pw_needed"))
                cand["checked"] = False
                self._update_summary()
                return
            cand["password"] = pw.strip()
        cand["checked"] = checked
        self._show_error("")
        # re-render the chip (stored vs entered password)
        self._refresh_picks()

    def _add_manual(self) -> None:
        host = self.m_host.text().strip()
        user = self.m_user.text().strip()
        pw = self.m_pass.text()
        try:
            port = int(self.m_port.text().strip())
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            self._show_error(Translations.tr("load.err.bad_port"))
            self.m_port.setFocus()
            return
        if not host or not user or not pw:
            self._show_error(Translations.tr("push.err.manual"))
            return
        self._candidates.append({
            "name": host, "ip": host, "username": user, "password": pw,
            "pw_stored": False, "port": port, "self": False,
            "checked": True, "man": True,
        })
        self.m_host.clear()
        self.m_user.clear()
        self.m_pass.clear()
        self._show_error("")
        self._render_man_chips()
        if self._device_mode:
            self._refresh_picks()
        else:
            self._update_summary()

    def _remove_manual(self, cand: dict) -> None:
        if cand in self._candidates:
            self._candidates.remove(cand)
        self._render_man_chips()
        if self._device_mode:
            self._refresh_picks()
        else:
            self._update_summary()

    def _render_man_chips(self) -> None:
        while self.man_chips.count():
            item = self.man_chips.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for cand in self._candidates:
            if not cand["man"]:
                continue
            chip = QPushButton(f"👤 {cand['username']} · {cand['name']} ×")
            chip.setObjectName("loadTabOn")
            chip.clicked.connect(
                lambda _=False, c=cand: self._remove_manual(c))
            self.man_chips.addWidget(chip)
        self.man_chips.addStretch()

    def _update_summary(self) -> None:
        checked = [c for c in self._candidates if c["checked"]]
        if not checked:
            self.summary.setText(Translations.tr("push.summary.none"))
        else:
            self.summary.setText(Translations.tr(
                "push.summary.count", n=len(checked)))

    # ── step 1 → 2: fetch the current device list of every target ──────
    def _start_fetch(self) -> None:
        self._show_error("")
        self.status_note.setVisible(False)
        targets = [dict(c) for c in self._candidates if c["checked"]]
        if not targets:
            self._show_error(Translations.tr("push.err.no_targets"))
            return
        self._plans = []
        self._run_worker("fetch", targets, {}, {})

    def _run_worker(self, kind: str, targets: list[dict],
                    entries_by_target: dict, options: dict) -> None:
        # Tear down a still-running previous attempt before starting new.
        if self._seq_thread is not None and self._seq_thread.isRunning():
            self._seq_thread.quit()
            self._seq_thread.wait(1000)
            if self._seq_thread.isRunning():
                _track_thread(self._seq_thread)

        if kind == "fetch":
            self.next_btn.setEnabled(False)
        else:
            self.push_btn.setEnabled(False)
            self.back_btn.setEnabled(False)
        self._seq_worker = _SeqWorker(kind, targets, entries_by_target, options)
        thread = QThread()
        self._seq_thread = thread
        self._seq_worker.moveToThread(thread)
        thread.started.connect(self._seq_worker.run)
        self._seq_worker.progress.connect(self._on_progress)
        self._seq_worker.done.connect(
            self._on_fetch_done if kind == "fetch" else self._on_push_done)
        self._seq_worker.done.connect(thread.quit)
        thread.finished.connect(
            lambda t=thread, w=self._seq_worker: self._thread_done(t, w, kind))
        thread.start()

    def _thread_done(self, thread: QThread, worker: QObject,
                     kind: str) -> None:
        if release_finished_thread(self, "_seq_thread", thread, worker):
            self.next_btn.setEnabled(True)
            self.push_btn.setEnabled(True)
            self.back_btn.setEnabled(True)

    def _on_progress(self, i: int, n: int, name: str) -> None:
        key = ("push.status.fetching" if self._seq_worker
               and self._seq_worker.kind == "fetch" else "push.status.pushing")
        text = Translations.tr(key, i=i, n=n, name=name)
        for note in (self.status_note, self.status_note2):
            note.setText(text)
            note.setObjectName("mergeBanner")
            note.setVisible(True)

    def _on_fetch_done(self, results: list[dict]) -> None:
        self.status_note.setVisible(False)
        self.status_note2.setVisible(False)
        local_entries = public_local_entries(self.config)
        plans: list[dict] = []
        for res in results:
            target = res["target"]
            if not res["ok"]:
                self._show_error(Translations.tr(
                    "push.err.fetch", name=target["name"],
                    error=self._error_text(res["payload"])))
                return
            remote = res["payload"].get("devices") or []
            rows = plan_merge(remote, local_entries, apply_passwords=False)
            plans.append({
                "target": target,
                "rows": rows,
                "remote_only": self._remote_only(remote, rows),
                # one bool per row: invalid rows can never be sent
                "selected": [row.action != ACTION_INVALID for row in rows],
                "result": None,
            })
        self._plans = plans
        self._current = 0
        self._render_preview()
        self._stack.setCurrentIndex(1)

    @staticmethod
    def _remote_only(remote: list, rows: list[MergeRow]) -> list[dict]:
        """Remote devices no incoming row matches — they simply stay ("keeps")."""
        macs, ips, names = set(), set(), set()
        for row in rows:
            if row.action == ACTION_INVALID:
                continue
            macs.add(normalize_mac(row.incoming["mac"]))
            ip = str(row.incoming.get("ip", "")).strip().lower()
            if ip:
                ips.add(ip)
            names.add(row.incoming["name"])
        out: list[dict] = []
        for dev in remote:
            if not isinstance(dev, dict):
                continue
            if normalize_mac(dev.get("mac", "")) in macs:
                continue
            ip = str(dev.get("ip", "") or "").strip().lower()
            if ip and ip in ips:
                continue
            if str(dev.get("name", "")) in names:
                continue
            out.append(dev)
        return out

    # ── step 2: preview per target ─────────────────────────────────────
    def _render_preview(self) -> None:
        plan = self._plans[self._current]
        names = " · ".join(p["target"]["name"] for p in self._plans)
        self.dir_label.setText(Translations.tr("push.dir", targets=names))

        while self.tgt_bar.count():
            item = self.tgt_bar.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for idx, p in enumerate(self._plans):
            chip = QPushButton(
                f"{p['target']['name']} · {p['target']['ip']}")
            chip.setObjectName(
                "loadTabOn" if idx == self._current else "loadTabIdle")
            chip.clicked.connect(
                lambda _=False, i=idx: self._select_target(i))
            self.tgt_bar.addWidget(chip)
        self.tgt_bar.addStretch()

        while self.pv_list.count():
            item = self.pv_list.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._pv_ui = {}
        for idx, row in enumerate(plan["rows"]):
            self._add_pv_row(plan, idx, row)
            if plan["rows"] and idx < len(plan["rows"]) - 1:
                sep = QWidget()
                sep.setObjectName("rowSeparator")
                sep.setFixedHeight(1)
                self.pv_list.addWidget(sep)
        for dev in plan["remote_only"]:
            self._add_keep_row(dev)
            sep = QWidget()
            sep.setObjectName("rowSeparator")
            sep.setFixedHeight(1)
            self.pv_list.addWidget(sep)

        self._update_preview_totals()
        if len(self._plans) > 1:
            self.push_btn.setText(Translations.tr(
                "push.button.push_all", n=len(self._plans)))
        else:
            self.push_btn.setText(Translations.tr("push.button.push"))

    def _select_target(self, idx: int) -> None:
        self._current = idx
        self._render_preview()

    @staticmethod
    def _counts(plan: dict) -> dict[str, int]:
        """Rows that would really be sent, plus the ticked-off "skipped" ones."""
        c = {ACTION_NEW: 0, ACTION_UPDATE: 0, ACTION_UNCHANGED: 0,
             ACTION_INVALID: 0, "skipped": 0}
        for row, selected in zip(plan["rows"], plan["selected"], strict=True):
            if row.action == ACTION_INVALID:
                c[ACTION_INVALID] += 1
            elif selected:
                c[row.action] = c.get(row.action, 0) + 1
            else:
                c["skipped"] += 1
        return c

    def _update_preview_totals(self) -> None:
        """Refresh chip + summary line after a device was ticked off."""
        plan = self._plans[self._current]
        target = plan["target"]
        counts = self._counts(plan)

        chips = Translations.tr(
            "push.chip.summary", name=target["name"],
            new=counts[ACTION_NEW], updated=counts[ACTION_UPDATE],
            unchanged=counts[ACTION_UNCHANGED])
        if counts["skipped"]:
            chips += Translations.tr("push.chip.skipped",
                                     n=counts["skipped"])
        self.chips.setText(chips)

        summary = Translations.tr(
            "push.sum.target", i=self._current + 1, n=len(self._plans),
            name=target["name"], new=counts[ACTION_NEW],
            updated=counts[ACTION_UPDATE])
        if counts["skipped"]:
            summary += Translations.tr("push.sum.skipped",
                                       skipped=counts["skipped"])
        self.pv_sum.setText(summary)

    @staticmethod
    def _set_object_name(widget: QWidget, name: str) -> None:
        """Point *widget* at the QSS rule of *name* (re-polish on change)."""
        if widget.objectName() == name:
            return
        widget.setObjectName(name)
        style = widget.style()
        style.unpolish(widget)
        style.polish(widget)

    def _add_pv_row(self, plan: dict, idx: int, row: MergeRow) -> None:
        host = QWidget()
        host.setObjectName("mergeRow")
        hl = QHBoxLayout(host)
        hl.setContentsMargins(10, 8, 10, 8)
        hl.setSpacing(12)

        invalid = row.action == ACTION_INVALID
        cb = QCheckBox()
        cb.setToolTip(Translations.tr("push.row.tip"))
        cb.setChecked(bool(plan["selected"][idx]))
        cb.setEnabled(not invalid)
        hl.addWidget(cb)

        info = QVBoxLayout()
        info.setSpacing(2)
        title = QLabel(row.display_name)
        title.setObjectName("rowTitle")
        info.addWidget(title)

        mono_bits = []
        if row.incoming.get("mac"):
            mono_bits.append(str(row.incoming["mac"]))
        if row.incoming.get("ip"):
            mono_bits.append(str(row.incoming["ip"]))
        if mono_bits:
            mono = QLabel("  ·  ".join(mono_bits))
            mono.setObjectName("rowMono")
            info.addWidget(mono)

        if invalid:
            err = QLabel(Translations.tr(
                f"dialog.import.{row.error_code}", **row.error_params))
            err.setObjectName("tagInvalid")
            info.addWidget(err)
        elif row.action == ACTION_NEW:
            sub = QLabel(Translations.tr("push.sub.new_on_target"))
            sub.setObjectName("mergeChanges")
            info.addWidget(sub)
        elif row.action == ACTION_UNCHANGED:
            sub = QLabel(Translations.tr("push.sub.no_diffs"))
            sub.setObjectName("mergeChanges")
            info.addWidget(sub)
        elif row.changes:
            labels = field_labels()
            parts = [f"{labels.get(key, key)}: {old} → {new}"
                     for key, old, new in row.changes]
            ch = QLabel("   ·   ".join(parts))
            ch.setObjectName("mergeChanges")
            ch.setWordWrap(True)
            info.addWidget(ch)

        hl.addLayout(info, 1)
        tag = QLabel("")
        hl.addWidget(tag, 0, Qt.AlignmentFlag.AlignTop)

        self.pv_list.addWidget(host)
        self._pv_ui[idx] = (cb, title, tag)
        self._apply_row_state(plan, idx)
        if not invalid:
            cb.toggled.connect(
                lambda on, i=idx: self._on_row_toggle(plan, i, on))

    def _on_row_toggle(self, plan: dict, idx: int, on: bool) -> None:
        """Device ticked off in the preview: it is simply not sent."""
        plan["selected"][idx] = on
        self._apply_row_state(plan, idx)
        self._update_preview_totals()

    def _apply_row_state(self, plan: dict, idx: int) -> None:
        """Tag and title colouring follow the row's current selection."""
        row = plan["rows"][idx]
        _cb, title, tag = self._pv_ui[idx]
        if row.action == ACTION_INVALID or plan["selected"][idx]:
            key = row.action
        else:
            key = "skipped"
        self._set_object_name(
            title, "rowTitle" if key == row.action else "rowTitleDisabled")
        tag.setText(Translations.tr(_TAG_KEY.get(key, "")))
        self._set_object_name(tag, _TAG_OBJECT.get(key, "tagUnchanged"))

    def _add_keep_row(self, dev: dict) -> None:
        host = QWidget()
        host.setObjectName("mergeRow")
        hl = QHBoxLayout(host)
        hl.setContentsMargins(10, 8, 10, 8)
        hl.setSpacing(12)
        cb = QCheckBox()
        cb.setChecked(True)
        cb.setEnabled(False)
        hl.addWidget(cb)
        info = QVBoxLayout()
        info.setSpacing(2)
        title = QLabel(str(dev.get("name", "?")))
        title.setObjectName("rowTitleDisabled")
        info.addWidget(title)
        sub = QLabel(Translations.tr("push.only_remote"))
        sub.setObjectName("mergeChanges")
        info.addWidget(sub)
        hl.addLayout(info, 1)
        tag = QLabel(Translations.tr("push.tag.keeps"))
        tag.setObjectName("tagKeeps")
        hl.addWidget(tag, 0, Qt.AlignmentFlag.AlignTop)
        self.pv_list.addWidget(host)

    # ── step 2 → 3: push ───────────────────────────────────────────────
    def _start_push(self) -> None:
        self._show_error("", self.error_label2)
        options = {
            "include_batches": self.batches_cb.isChecked(),
            "include_platform_watch": self.platform_cb.isChecked(),
        }
        entries_by_target: dict[str, list] = {}
        targets: list[dict] = []
        for plan in self._plans:
            entries = [dict(row.incoming)
                       for row, selected in zip(plan["rows"],
                                                plan["selected"],
                                                strict=True)
                       if selected and row.action != ACTION_INVALID]
            if not entries:
                self._show_error(
                    Translations.tr("push.err.no_rows",
                                    name=plan["target"]["name"]),
                    self.error_label2)
                return
            entries_by_target[plan["target"]["name"]] = entries
            targets.append(plan["target"])
        self._run_worker("push", targets, entries_by_target, options)

    def _on_push_done(self, results: list[dict]) -> None:
        self.status_note.setVisible(False)
        self.status_note2.setVisible(False)
        by_name = {res["target"]["name"]: res for res in results}
        totals = {"new": 0, "updated": 0, "unchanged": 0, "invalid": 0}
        while self.result_box.count():
            item = self.result_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for plan in self._plans:
            target = plan["target"]
            res = by_name.get(target["name"])
            line = QLabel("")
            line.setObjectName("mergeSummary")
            line.setWordWrap(True)
            if res is None or not res["ok"]:
                error = self._error_text(res["payload"]) if res else "?"
                plan["result"] = {"error": error}
                line.setText(Translations.tr(
                    "push.result.failed", name=target["name"], error=error))
            else:
                payload = res["payload"]
                stats = {k: int(payload.get(k, 0))
                         for k in totals}
                plan["result"] = stats
                for k in totals:
                    totals[k] += stats[k]
                line.setText(Translations.tr(
                    "push.result.ok_line", name=target["name"],
                    new=stats["new"], updated=stats["updated"],
                    unchanged=stats["unchanged"]) + "  ✓")
            self.result_box.addWidget(line)
        never = QLabel(Translations.tr("push.result.deleted_never"))
        never.setObjectName("mergeSummary")
        self.result_box.addWidget(never)

        changed = totals["new"] + totals["updated"]
        self.applied_total = changed
        self.stats = totals
        if len(self._plans) == 1:
            self.result_sum.setText(
                Translations.tr("push.result.sum_one", devices=changed))
        else:
            self.result_sum.setText(Translations.tr(
                "push.result.sum_multi", devices=changed,
                targets=len(self._plans)))
        self._stack.setCurrentIndex(2)
        self.close_btn.setDefault(True)

    # ── shared helpers ─────────────────────────────────────────────────
    def _error_text(self, payload) -> str:
        if payload == "network_untrusted":
            return Translations.tr("load.err.network")
        if payload == "no_config":
            return Translations.tr("load.err.no_config")
        if payload == "unsupported":
            return Translations.tr("load.err.old_service")
        if payload == "config_unreadable":
            return Translations.tr("push.err.config_read")
        if payload == "config_unwritable":
            return Translations.tr("push.err.config_write")
        if payload == "no_devices":
            return Translations.tr("push.err.no_devices")
        if payload == "too_many":
            return Translations.tr("push.err.too_many")
        return Translations.tr("load.err.generic", error=str(payload))

    def _show_error(self, text: str, label: QLabel | None = None) -> None:
        target = label if label is not None else self.error_label
        if not text:
            target.setVisible(False)
            return
        target.setText(text)
        target.setVisible(True)
