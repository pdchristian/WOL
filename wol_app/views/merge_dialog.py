"""Shared 3-step config merge wizard (Import + Load-from-host).

Presentation layer on top of :mod:`wol_app.device_merge`: it shows the
planned lines (new / updated / unchanged / invalid) with per-row checks,
lets the user opt rows and the optional batch/platform fields in or out,
applies the merge and finishes with a result summary. Nothing here decides
merge semantics — that all lives in ``device_merge`` so it stays unit-testable.
"""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QScrollArea,
    QStackedWidget,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from wol_app.device_merge import (
    ACTION_INVALID,
    ACTION_NEW,
    ACTION_UNCHANGED,
    ACTION_UPDATE,
    MergeRow,
    apply_rows,
)
from wol_app.translations import Translations


# ---------------------------------------------------------------------------
# Step bar (shared by the wizard and the host-connect dialog)
# ---------------------------------------------------------------------------

def build_step_bar(labels: list[str], active_index: int) -> QWidget:
    """A row of step labels; earlier = done, active = accent, later = idle."""
    bar = QWidget()
    bar.setObjectName("stepBar")
    lay = QHBoxLayout(bar)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(10)
    for idx, text in enumerate(labels):
        if idx < len(labels) - 1:
            arrow = QLabel("·")
            arrow.setObjectName("stepIdle")
            lay.addWidget(arrow)
        lbl = QLabel(text)
        if idx < active_index:
            lbl.setObjectName("stepDone")
        elif idx == active_index:
            lbl.setObjectName("stepActive")
        else:
            lbl.setObjectName("stepIdle")
        lay.addWidget(lbl)
    lay.addStretch()
    return bar


def field_labels() -> dict[str, str]:
    """Human labels for :attr:`MergeRow.changes` field keys.

    Keys are written as literals (not f-strings) so the translation
    parity checker picks them up.
    """
    return {
        "name": Translations.tr("merge.field.name"),
        "mac": Translations.tr("merge.field.mac"),
        "ip": Translations.tr("merge.field.ip"),
        "username": Translations.tr("merge.field.username"),
        "enabled": Translations.tr("merge.field.enabled"),
        "shutdown_method": Translations.tr("merge.field.shutdown_method"),
        "rdp_auth_level": Translations.tr("merge.field.rdp_auth_level"),
        "rustdesk_id": Translations.tr("merge.field.rustdesk_id"),
        "os": Translations.tr("merge.field.os"),
        "watch_processes": Translations.tr("merge.field.watch_processes"),
        "batches": Translations.tr("merge.field.batches"),
    }


_TAG_OBJECT = {
    ACTION_NEW: "tagNew",
    ACTION_UPDATE: "tagUpdated",
    ACTION_UNCHANGED: "tagUnchanged",
    ACTION_INVALID: "tagInvalid",
}
_TAG_KEY = {
    ACTION_NEW: "merge.tag.new",
    ACTION_UPDATE: "merge.tag.updated",
    ACTION_UNCHANGED: "merge.tag.unchanged",
    ACTION_INVALID: "merge.tag.invalid",
}


class MergeWizardDialog(QDialog):
    """Preview → apply → result modal for a merge plan.

    *source_kind* is ``"import"`` (a file was the source) or ``"load"``
    (a host service). It selects wording and whether a source password may
    be applied. *apply_passwords* must mirror the value used for
    :func:`plan_merge` so the preview labels match the applied result.
    """

    def __init__(self, config_manager, rows: list[MergeRow], *,
                 source_label: str, source_kind: str,
                 batches_default: bool, apply_passwords: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.config = config_manager
        self.rows = rows
        self.source_kind = source_kind
        self.apply_passwords = apply_passwords
        self.stats: dict[str, int] = {}
        self.applied_total = 0

        if source_kind == "load":
            self.setWindowTitle(Translations.tr("merge.title.load"))
            step1_key = "merge.step.host"
        else:
            self.setWindowTitle(Translations.tr("merge.title.import"))
            step1_key = "merge.step.file"

        self._row_checks: list[tuple[MergeRow, QCheckBox]] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 18)
        outer.setSpacing(12)

        # ── Header: title + step bar (merge step active) ──
        title = QLabel(Translations.tr(
            "merge.step.merge" if source_kind == "load"
            else "merge.title.import"))
        title.setObjectName("pageTitle")
        outer.addWidget(title)
        step_labels = [
            Translations.tr(step1_key),
            Translations.tr("merge.step.merge"),
            Translations.tr("merge.step.result"),
        ]
        self._step_bar = build_step_bar(step_labels, 1)
        self._step_labels = step_labels
        outer.addWidget(self._step_bar)

        # ── Source header ──
        src_key = ("merge.source.host" if source_kind == "load"
                   else "merge.source.file")
        src_head = QLabel(Translations.tr(src_key, source=source_label))
        src_head.setObjectName("mergeSource")
        src_head.setWordWrap(True)
        outer.addWidget(src_head)

        banner_key = ("merge.banner.host" if source_kind == "load"
                      else "merge.banner.file")
        banner = QLabel(Translations.tr(banner_key))
        banner.setObjectName("mergeBanner")
        banner.setWordWrap(True)
        outer.addWidget(banner)

        # ── Chips summary ──
        self.chips = QLabel(self._chips_text())
        self.chips.setObjectName("mergeChips")
        self.chips.setWordWrap(True)
        outer.addWidget(self.chips)

        # ── Stacked pages: 0 = preview, 1 = result ──
        self._stack = QStackedWidget()
        outer.addWidget(self._stack, 1)

        # Preview page ──
        preview = QWidget()
        pv = QVBoxLayout(preview)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        container = QWidget()
        container.setObjectName("panel")
        cl = QVBoxLayout(container)
        cl.setContentsMargins(4, 4, 4, 4)
        cl.setSpacing(0)
        for idx, row in enumerate(self.rows):
            self._add_row(cl, row)
            if idx < len(self.rows) - 1:
                sep = QWidget()
                sep.setObjectName("rowSeparator")
                sep.setFixedHeight(1)
                cl.addWidget(sep)
        if not self.rows:
            empty = QLabel(Translations.tr("merge.empty"))
            empty.setObjectName("rowMono")
            cl.addWidget(empty)
        scroll.setWidget(container)
        pv.addWidget(scroll)
        self._stack.addWidget(preview)

        # Result page (filled after apply) ──
        self.result_page = QWidget()
        self._build_result_page()
        self._stack.addWidget(self.result_page)

        # ── Footer: options + summary + buttons ──
        self.options_row = QHBoxLayout()
        self.options_row.setSpacing(16)
        self.batches_cb = QCheckBox(Translations.tr("merge.opt.batches"))
        self.batches_cb.setToolTip(Translations.tr("merge.opt.batches.tip"))
        self.batches_cb.setChecked(batches_default)
        self.platform_cb = QCheckBox(Translations.tr("merge.opt.platform"))
        self.platform_cb.setChecked(True)
        self.options_row.addWidget(self.batches_cb)
        self.options_row.addWidget(self.platform_cb)
        self.options_row.addStretch()
        outer.addLayout(self.options_row)

        self.summary = QLabel(self._summary_text())
        self.summary.setObjectName("mergeSummary")
        self.summary.setWordWrap(True)
        outer.addWidget(self.summary)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.cancel_btn = QPushButton(Translations.tr("merge.button.cancel"))
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)
        self.apply_btn = QPushButton(Translations.tr("merge.button.apply"))
        self.apply_btn.setObjectName("primaryButton")
        self.apply_btn.clicked.connect(self._apply)
        btn_row.addWidget(self.apply_btn)
        self.close_btn = QPushButton(Translations.tr("merge.button.close"))
        self.close_btn.setVisible(False)
        self.close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.close_btn)
        outer.addLayout(btn_row)

        self.setMinimumWidth(720)

    # ── preview row construction ───────────────────────────────────────
    def _add_row(self, layout: QVBoxLayout, row: MergeRow) -> None:
        host = QWidget()
        host.setObjectName("mergeRow")
        hl = QHBoxLayout(host)
        hl.setContentsMargins(10, 8, 10, 8)
        hl.setSpacing(12)

        cb = QCheckBox()
        invalid = row.action == ACTION_INVALID
        cb.setChecked(not invalid)
        cb.setEnabled(not invalid)
        hl.addWidget(cb)

        info = QVBoxLayout()
        info.setSpacing(2)
        title = QLabel(row.display_name)
        title.setObjectName("rowTitle" if not invalid else "rowTitleDisabled")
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
        else:
            if row.changes:
                labels = field_labels()
                parts = [
                    f"{labels.get(key, key)}: {old} → {new}"
                    for key, old, new in row.changes
                ]
                ch = QLabel("   ·   ".join(parts))
                ch.setObjectName("mergeChanges")
                ch.setWordWrap(True)
                info.addWidget(ch)
            if row.password_note:
                note_key = {
                    "kept": "merge.pw.kept",
                    "skipped": "merge.pw.skipped",
                }.get(row.password_note, "merge.pw.imported")
                note = QLabel(Translations.tr(note_key))
                note.setObjectName("mergePwNote")
                info.addWidget(note)

        hl.addLayout(info, 1)

        tag = QLabel(Translations.tr(_TAG_KEY.get(row.action, "")))
        tag.setObjectName(_TAG_OBJECT.get(row.action, "tagUnchanged"))
        hl.addWidget(tag, 0, Qt.AlignmentFlag.AlignTop)

        layout.addWidget(host)
        self._row_checks.append((row, cb))

    # ── result page ────────────────────────────────────────────────────
    def _build_result_page(self) -> None:
        lay = QVBoxLayout(self.result_page)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(8)
        if self.source_kind == "load":
            title = QLabel(Translations.tr("merge.result.title.load"))
        else:
            title = QLabel(Translations.tr("merge.result.title.import"))
        title.setObjectName("sectionHeading")
        lay.addWidget(title)
        self.result_lines: list[QLabel] = []
        for _ in range(4):
            lbl = QLabel("")
            lbl.setObjectName("mergeSummary")
            self.result_lines.append(lbl)
            lay.addWidget(lbl)
        lay.addStretch()

    def _fill_result(self) -> None:
        s = self.stats
        self.result_lines[0].setText(
            Translations.tr("merge.result.new", count=s.get("new", 0)))
        self.result_lines[1].setText(
            Translations.tr("merge.result.updated", count=s.get("updated", 0)))
        self.result_lines[2].setText(
            Translations.tr("merge.result.unchanged", count=s.get("unchanged", 0)))
        self.result_lines[3].setText(Translations.tr("merge.result.nodel"))

    # ── text helpers ───────────────────────────────────────────────────
    def _counts(self) -> dict[str, int]:
        c = {ACTION_NEW: 0, ACTION_UPDATE: 0, ACTION_UNCHANGED: 0,
             ACTION_INVALID: 0}
        for row in self.rows:
            c[row.action] = c.get(row.action, 0) + 1
        return c

    def _chips_text(self) -> str:
        c = self._counts()
        return Translations.tr(
            "merge.chips", new=c[ACTION_NEW], updated=c[ACTION_UPDATE],
            unchanged=c[ACTION_UNCHANGED], invalid=c[ACTION_INVALID])

    def _summary_text(self) -> str:
        c = self._counts()
        total = sum(c.values())
        return Translations.tr("merge.summary", total=total, new=c[ACTION_NEW],
                               updated=c[ACTION_UPDATE])

    # ── apply ──────────────────────────────────────────────────────────
    def _apply(self) -> None:
        selected = [row for row, cb in self._row_checks if cb.isChecked()]
        self.stats = apply_rows(
            self.config, selected,
            include_batches=self.batches_cb.isChecked(),
            include_platform_watch=self.platform_cb.isChecked(),
            apply_passwords=self.apply_passwords)
        self.applied_total = self.stats.get("new", 0) + self.stats.get("updated", 0)
        self._fill_result()
        # Advance the step bar: merge done, result active.
        self._replace_step_bar(build_step_bar(self._step_labels, 2))
        self._stack.setCurrentIndex(1)
        for w in (self.batches_cb, self.platform_cb, self.summary,
                  self.cancel_btn, self.apply_btn):
            w.setVisible(False)
        self.chips.setText(Translations.tr(
            "merge.result.applied", total=self.applied_total))
        self.close_btn.setVisible(True)
        self.close_btn.setDefault(True)

    def _replace_step_bar(self, new_bar: QWidget) -> None:
        """Swap the cached step bar in the outer layout, keeping its slot."""
        outer: QVBoxLayout = self.layout()
        for i in range(outer.count()):
            item = outer.itemAt(i)
            if item.widget() is self._step_bar:
                outer.removeWidget(self._step_bar)
                self._step_bar.deleteLater()
                outer.insertWidget(i, new_bar)
                self._step_bar = new_bar
                return


def run_merge_wizard(config_manager, rows: list[MergeRow], *,
                     source_label: str, source_kind: str,
                     batches_default: bool, apply_passwords: bool = False,
                     parent: QWidget | None = None,
                     exec_fn: Callable[[QDialog], int] | None = None,
                     ) -> dict[str, int]:
    """Convenience wrapper: show the wizard and return its stats.

    ``exec_fn`` lets tests drive the modal without a real event loop.
    Returns ``{}`` when the user cancels.
    """
    dlg = MergeWizardDialog(config_manager, rows, source_label=source_label,
                            source_kind=source_kind,
                            batches_default=batches_default,
                            apply_passwords=apply_passwords, parent=parent)
    runner = exec_fn or (lambda d: d.exec())
    if runner(dlg) == QDialog.DialogCode.Accepted:
        return dlg.stats
    return {}
