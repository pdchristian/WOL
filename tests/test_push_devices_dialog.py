"""Push-to-hosts wizard: the preview lets you tick every device off.

Offscreen Qt tests — no network: the plans are built locally with
:func:`wol_app.device_merge.plan_merge` and ``_run_worker`` is captured
instead of starting the fetch/push thread.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("WOL_HEADLESS", "1")

import pytest  # noqa: E402

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication, QCheckBox, QLabel  # noqa: E402

from wol_app.config import ConfigManager  # noqa: E402
from wol_app.device_merge import (  # noqa: E402
    ACTION_INVALID,
    plan_merge,
    public_local_entries,
)
from wol_app.translations import Translations  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(scope="module", autouse=True)
def _translations():
    Translations().load("en")


@pytest.fixture()
def config(tmp_path):
    cfg = ConfigManager(config_path=str(tmp_path / "config.json"))
    cfg.add_device("Alpha", "AA:BB:CC:00:00:01")
    cfg.update_device(cfg.get_devices()[0]["id"], ip="192.168.1.11")
    cfg.add_device("Beta", "AA:BB:CC:00:00:02")
    cfg.update_device(cfg.get_devices()[1]["id"], ip="192.168.1.12")
    return cfg


def _plan(cfg: ConfigManager, remote: list[dict], name: str = "Target-1"):
    from wol_app.views.push_devices_dialog import PushDevicesDialog

    rows = plan_merge(remote, public_local_entries(cfg), apply_passwords=False)
    return {
        "target": {"name": name, "ip": "192.168.9.9", "username": "u",
                   "password": "p", "port": 8765},
        "rows": rows,
        "remote_only": PushDevicesDialog._remote_only(remote, rows),
        "selected": [row.action != ACTION_INVALID for row in rows],
        "result": None,
    }


def _dialog(config, plans):
    from wol_app.views import push_devices_dialog as mod

    dlg = mod.PushDevicesDialog(config)
    dlg._plans = plans
    dlg._current = 0
    dlg._render_preview()
    return dlg


def _boxes(dlg) -> list[QCheckBox]:
    """The checkboxes of the plan currently on screen, in row order."""
    return [dlg._pv_ui[i][0] for i in sorted(dlg._pv_ui)]


def _tags(dlg) -> list[QLabel]:
    return [dlg._pv_ui[i][2] for i in sorted(dlg._pv_ui)]


def test_unchanged_rows_can_be_ticked_off(qapp, config):
    """The bug: "unchanged" rows had a locked checkbox, so nothing could be
    deselected — only new/update rows were clickable."""
    local = public_local_entries(config)
    dlg = _dialog(config, [_plan(config, [local[0]])])

    boxes = _boxes(dlg)
    assert len(boxes) == 2  # Alpha (unchanged) + Beta (new on target)
    assert all(b.isEnabled() for b in boxes)
    assert all(b.isChecked() for b in boxes)


def test_ticking_off_marks_row_skipped_and_updates_summary(qapp, config):
    local = public_local_entries(config)
    dlg = _dialog(config, [_plan(config, [local[0]])])
    plan = dlg._plans[0]
    unchanged_idx = [i for i, r in enumerate(plan["rows"])
                     if r.action == "unchanged"][0]

    _boxes(dlg)[unchanged_idx].setChecked(False)

    assert plan["selected"][unchanged_idx] is False
    tags = [t for t in _tags(dlg) if t.objectName() == "tagSkipped"]
    assert [t.text() for t in tags] == [Translations.tr("push.tag.skipped")]
    assert Translations.tr("push.sum.skipped", skipped=1) in dlg.pv_sum.text()
    assert Translations.tr("push.chip.skipped", n=1) in dlg.chips.text()

    _boxes(dlg)[unchanged_idx].setChecked(True)
    assert plan["selected"][unchanged_idx] is True
    assert Translations.tr("push.sum.skipped", skipped=1) \
        not in dlg.pv_sum.text()


def test_tick_off_survives_target_switch(qapp, config):
    local = public_local_entries(config)
    plans = [_plan(config, [local[0]], name="Target-1"),
             _plan(config, [local[1]], name="Target-2")]
    dlg = _dialog(config, plans)

    _boxes(dlg)[0].setChecked(False)
    dlg._select_target(1)          # widgets of plan 0 are deleted here
    assert plans[0]["selected"][0] is False
    assert all(b.isChecked() for b in _boxes(dlg))  # plan 1 unaffected

    dlg._select_target(0)
    assert _boxes(dlg)[0].isChecked() is False


def test_push_sends_only_ticked_devices(qapp, config):
    local = public_local_entries(config)
    dlg = _dialog(config, [_plan(config, [local[0]])])
    plan = dlg._plans[0]
    unchanged_idx = [i for i, r in enumerate(plan["rows"])
                     if r.action == "unchanged"][0]
    _boxes(dlg)[unchanged_idx].setChecked(False)

    sent = {}
    dlg._run_worker = lambda kind, targets, entries, options: sent.update(
        kind=kind, entries=entries)

    dlg._start_push()

    assert sent["kind"] == "push"
    names = sorted(d["name"] for d in sent["entries"][plan["target"]["name"]])
    assert names == ["Beta"]  # Alpha was ticked off, so it is not sent


def test_push_with_everything_ticked_off_is_refused(qapp, config):
    local = public_local_entries(config)
    dlg = _dialog(config, [_plan(config, [local[0]])])
    for box in _boxes(dlg):
        box.setChecked(False)

    called = []
    dlg._run_worker = lambda *a: called.append(a)

    dlg._start_push()

    assert called == []
    assert "Target-1" in dlg.error_label2.text()
