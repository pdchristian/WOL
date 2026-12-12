"""Tests for the modern devices screen (DevicesView / DeviceCard)."""

import json
import os
import time
from pathlib import Path

# Grid tests show() the view — keep those windows offscreen so no real
# windows flash during the suite (same pattern as test_sidebar.py).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("WOL_HEADLESS", "1")

import pytest

from wol_app.config import ConfigManager
from wol_app.translations import Translations

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from wol_app.config import DEVICES_VIEW_LIST  # noqa: E402
from wol_app.views.devices_view import (  # noqa: E402
    CARD_MIN_WIDTH,
    GRID_SPACING,
    INFERENCE_INTERVAL_CHOICES_MS,
    MODEL_ICON,
    MODEL_LABEL_MAX_CHARS,
    PAGE_MARGIN_H,
    DeviceCard,
    DeviceListRow,
    DevicesView,
    apply_blocked_verdict,
    apply_reachability_verdict,
    derive_inference_state,
    derive_loaded_models,
    format_check_age_s,
    verdict_disproven_by_host,
)
from wol_app.widgets.status_pill import StatusPill  # noqa: E402

# Translation keys asserted below — must exist in every locale so the
# locale-synchronous assertions never fall back to the raw key string.
_ACTION_KEYS = ("modern.devices.button.wake", "button.shutdown")
_NAME_KEYS = ("device.me", "device.disabled")


def _neutral_names(monkeypatch, ns):
    """Pin the machine-name checks so tests never depend on the test host."""
    monkeypatch.setattr(ns.socket, "gethostname", lambda: "test-box")
    monkeypatch.setattr(ns.socket, "getfqdn", lambda: "test-box.lan")


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(scope="module", autouse=True)
def _translations():
    from wol_app.translations import Translations

    Translations().load("de")


@pytest.fixture
def tmp_config(tmp_path):
    cfg_path = tmp_path / "devices.json"
    return ConfigManager(str(cfg_path))


@pytest.fixture
def config_with_devices(tmp_config):
    tmp_config.config["devices"] = [
        {"id": "d1", "name": "Desktop", "mac": "AA:BB:CC:DD:EE:01", "ip": "192.168.1.10", "enabled": True},
        {"id": "d2", "name": "Server", "mac": "AA:BB:CC:DD:EE:02", "ip": "192.168.1.20", "enabled": True},
        {"id": "d3", "name": "Laptop", "mac": "AA:BB:CC:DD:EE:03", "ip": "192.168.1.30", "enabled": False},
    ]
    return tmp_config


class TestDeviceCard:
    def test_offline_card_shows_wake_button(self, qapp, config_with_devices):
        card = DeviceCard(config_with_devices.config["devices"][0], "offline", set())
        assert card.action_btn.text() == Translations.tr("modern.devices.button.wake")
        assert card.action_btn.objectName() == "wakeButton"
        assert card.pill.dot.objectName() == "pillDotOffline"

    def test_online_card_shows_shutdown_button(self, qapp, config_with_devices):
        card = DeviceCard(config_with_devices.config["devices"][0], "online", set())
        assert card.action_btn.text() == Translations.tr("button.shutdown")
        assert card.action_btn.objectName() == "shutdownButton"
        assert card.pill.dot.objectName() == "pillDotOnline"

    def test_status_swap_updates_button(self, qapp, config_with_devices):
        card = DeviceCard(config_with_devices.config["devices"][0], "offline", set())
        card.set_status("online")
        assert card.action_btn.objectName() == "shutdownButton"
        card.set_status("unknown")
        assert card.action_btn.objectName() == "wakeButton"
        assert card.pill.dot.objectName() == "pillDotUnknown"

    def test_action_click_emits_wake_or_shutdown(self, qapp, config_with_devices):
        card = DeviceCard(config_with_devices.config["devices"][0], "offline", set())
        fired = []
        card.wake_requested.connect(lambda did: fired.append(("wake", did)))
        card.shutdown_requested.connect(lambda did: fired.append(("shutdown", did)))
        card._action_clicked()  # offline -> wake
        card.set_status("online")
        card._action_clicked()  # online -> shutdown
        assert fired == [("wake", "d1"), ("shutdown", "d1")]

    def test_local_device_marked_with_me(self, qapp, config_with_devices):
        card = DeviceCard(
            config_with_devices.config["devices"][0], "unknown", {"192.168.1.10"})
        assert Translations.tr("device.me") in card.title.text()

    def test_local_device_marked_with_me_for_hostname(self, qapp,
                                                      config_with_devices,
                                                      monkeypatch):
        """A hostname that resolves to our own adapter IP is also "(ich)"."""
        import wol_app.network_scanner as ns

        _neutral_names(monkeypatch, ns)
        monkeypatch.setattr(ns, "resolve_host_ipv4",
                            lambda host: {"192.168.1.10"})
        device = dict(config_with_devices.config["devices"][0],
                      ip="a4-tv.lan")
        card = DeviceCard(device, "unknown", {"192.168.1.10"})
        assert Translations.tr("device.me") in card.title.text()

    def test_foreign_hostname_not_marked_with_me(self, qapp,
                                                 config_with_devices,
                                                 monkeypatch):
        """A hostname resolving to ANOTHER machine must not get the marker."""
        import wol_app.network_scanner as ns

        _neutral_names(monkeypatch, ns)
        monkeypatch.setattr(ns, "resolve_host_ipv4",
                            lambda host: {"10.9.8.7"})
        device = dict(config_with_devices.config["devices"][0],
                      ip="other-pc.lan")
        card = DeviceCard(device, "unknown", {"192.168.1.10"})
        assert Translations.tr("device.me") not in card.title.text()

    def test_disabled_device_buttons_disabled(self, qapp, config_with_devices):
        card = DeviceCard(config_with_devices.config["devices"][2], "unknown", set())
        assert not card.action_btn.isEnabled()
        assert not card.remote_fs_btn.isEnabled()
        assert not card.remote_win_btn.isEnabled()
        assert Translations.tr("device.disabled") in card.title.text()

    def test_remote_buttons_emit_signal(self, qapp, config_with_devices):
        card = DeviceCard(config_with_devices.config["devices"][0], "unknown", set())
        fired = []
        card.remote_requested.connect(lambda did, fs: fired.append((did, fs)))
        card.remote_fs_btn.click()
        card.remote_win_btn.click()
        assert fired == [("d1", True), ("d1", False)]


class TestDeviceListRow:
    """List row: power icon button (wake ↔ shutdown) at the far right."""

    def test_offline_row_shows_wake_icon_button(self, qapp, config_with_devices):
        row = DeviceListRow(config_with_devices.config["devices"][0], "offline", set())
        assert row.action_btn.objectName() == "wakeIconButton"
        assert row.action_btn.toolTip() == Translations.tr("modern.devices.button.wake")
        assert row.dot.objectName() == "dotOffline"

    def test_online_row_shows_shutdown_icon_button(self, qapp, config_with_devices):
        row = DeviceListRow(config_with_devices.config["devices"][0], "online", set())
        assert row.action_btn.objectName() == "shutdownIconButton"
        assert row.action_btn.toolTip() == Translations.tr("button.shutdown")
        assert row.dot.objectName() == "dotOnline"

    def test_status_swap_updates_icon_button(self, qapp, config_with_devices):
        row = DeviceListRow(config_with_devices.config["devices"][0], "offline", set())
        row.set_status("online")
        assert row.action_btn.objectName() == "shutdownIconButton"
        row.set_status("unknown")
        assert row.action_btn.objectName() == "wakeIconButton"
        assert row.dot.objectName() == "dotUnknown"

    def test_action_click_emits_wake_or_shutdown(self, qapp, config_with_devices):
        row = DeviceListRow(config_with_devices.config["devices"][0], "offline", set())
        fired = []
        row.wake_requested.connect(lambda did: fired.append(("wake", did)))
        row.shutdown_requested.connect(lambda did: fired.append(("shutdown", did)))
        row._action_clicked()  # offline -> wake
        row.set_status("online")
        row._action_clicked()  # online -> shutdown
        assert fired == [("wake", "d1"), ("shutdown", "d1")]

    def test_local_device_marked_with_me_for_hostname(self, qapp,
                                                      config_with_devices,
                                                      monkeypatch):
        """List rows share the card's hostname-aware "(ich)" detection."""
        import wol_app.network_scanner as ns

        _neutral_names(monkeypatch, ns)
        monkeypatch.setattr(ns, "resolve_host_ipv4",
                            lambda host: {"192.168.1.10"})
        device = dict(config_with_devices.config["devices"][0],
                      ip="a4-tv.lan")
        row = DeviceListRow(device, "unknown", {"192.168.1.10"})
        assert Translations.tr("device.me") in row.title.text()

    def test_disabled_device_action_button_disabled(self, qapp, config_with_devices):
        row = DeviceListRow(config_with_devices.config["devices"][2], "unknown", set())
        assert not row.action_btn.isEnabled()

    def test_view_rows_wired_to_wake_and_shutdown(self, qapp, config_with_devices):
        """DeviceListRow signals are connected to the same flows as the cards."""
        view = DevicesView(config_with_devices)
        row = view._rows["d1"]
        fired = []
        # Disconnect the real flows for this assertion and watch the signal.
        row.wake_requested.disconnect()
        row.shutdown_requested.disconnect()
        row.wake_requested.connect(lambda did: fired.append(("wake", did)))
        row.shutdown_requested.connect(lambda did: fired.append(("shutdown", did)))
        row.set_status("offline")
        row._action_clicked()
        row.set_status("online")
        row._action_clicked()
        assert fired == [("wake", "d1"), ("shutdown", "d1")]
        view.cancel_workers()
        view.deleteLater()


class TestDevicesView:
    def test_cards_built_for_all_devices(self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        assert set(view._cards) == {"d1", "d2", "d3"}

    def test_summary_counts_devices_and_online(self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        view._statuses = {"d1": "online", "d2": "offline", "d3": "unknown"}
        view._update_summary()
        assert "3" in view.subtitle.text()
        assert "1" in view.subtitle.text()

    def test_search_filters_cards(self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        view.search_input.setText("Server")
        assert set(view._cards) == {"d2"}
        view.search_input.setText("")
        assert set(view._cards) == {"d1", "d2", "d3"}

    def test_statuses_finished_updates_cards(self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        results = [("d1", "Desktop", "online", ""), ("d2", "Server", "offline", "")]
        view._on_statuses_finished(results)
        assert view._cards["d1"].action_btn.objectName() == "shutdownButton"
        assert view._cards["d2"].action_btn.objectName() == "wakeButton"

    def test_empty_state_visible_without_devices(self, qapp, tmp_config):
        view = DevicesView(tmp_config)
        assert view.empty_label.isVisibleTo(view)

    def test_retranslate_keeps_status_text(self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        view._on_statuses_finished([("d1", "Desktop", "online", "")])
        view.retranslate()
        assert view._cards["d1"].action_btn.text() == Translations.tr("button.shutdown")


class TestGridColumnCount:
    """Column count comes from the *real* viewport width — never a pre-layout guess.

    Regression: measuring in the constructor (before Qt lays the widget out)
    produced a bogus column count that visibly "jumped" to more/other columns
    on the first window resize.
    """

    @staticmethod
    def _expected_cols(viewport_w: int) -> int:
        avail = max(viewport_w - 2 * PAGE_MARGIN_H, CARD_MIN_WIDTH)
        return max(1, (avail + GRID_SPACING) // (CARD_MIN_WIDTH + GRID_SPACING))

    @pytest.fixture()
    def shown_view(self, qapp, config_with_devices, monkeypatch):
        """DevicesView factory: shown at a given width with pings silenced."""
        views = []

        def _make(width: int) -> DevicesView:
            view = DevicesView(config_with_devices)
            # showEvent triggers refresh_statuses → skip real ICMP pings in tests
            monkeypatch.setattr(view, "refresh_statuses", lambda: None)
            view.resize(width, 700)
            view.show()
            qapp.processEvents()  # includes the deferred singleShot reflow
            views.append(view)
            return view

        yield _make
        for v in views:
            v.cancel_workers()
            v.deleteLater()

    def test_unmeasured_view_uses_placeholder_not_bogus_count(self, qapp, config_with_devices):
        # Not shown yet → viewport has no width: cards stack in one column and
        # the sentinel stays 0 so the first real layout reflows.
        view = DevicesView(config_with_devices)
        assert view._grid_cols == 0
        # All 3 cards placed in a single column (rows 0, 1, 2 / col 0).
        # getItemPosition returns (row, column, rowspan, colspan).
        positions = [view.grid.getItemPosition(i) for i in range(3)]
        assert [p[0] for p in positions] == [0, 1, 2]
        assert all(p[1] == 0 for p in positions)
        view.cancel_workers()
        view.deleteLater()

    def test_show_without_resize_reflows_to_real_width(self, shown_view):
        view = shown_view(930)
        assert view._grid_cols == self._expected_cols(view._scroll.viewport().width())
        assert view._grid_cols >= 2

    @pytest.mark.parametrize("width", [620, 930, 1080, 1500])
    def test_columns_track_width(self, shown_view, width):
        view = shown_view(width)
        assert view._grid_cols == self._expected_cols(view._scroll.viewport().width())
        # Cards fill exactly the computed columns: no card beyond the last one
        max_col = max(
            view.grid.getItemPosition(i)[1] for i in range(view.grid.count()))
        assert max_col < view._grid_cols

    def test_three_columns_at_default_window_width(self, shown_view):
        """With CARD_MIN_WIDTH=300 three columns start at ≈ 1004 px viewport.

        3 columns need 3·300 + 2·16 = 932 px of grid width; plus the 2·36 px
        page margins the viewport must be ≥ 1004 px — e.g. a 1230 px window
        behind the 230 px sidebar. Below that the row drops to two wider
        cards (never narrower than 300 px, so "Herunterfahren" always fits).
        """
        view = shown_view(1020)
        assert view._grid_cols == 3
        view_2col = shown_view(935)
        assert view_2col._grid_cols == 2

    def test_list_mode_resize_does_not_reflow(self, qapp, config_with_devices, monkeypatch):
        config_with_devices.set_devices_view_mode(DEVICES_VIEW_LIST)
        view = DevicesView(config_with_devices)
        monkeypatch.setattr(view, "refresh_statuses", lambda: None)
        view.resize(935, 700)
        view.show()
        qapp.processEvents()
        before = view._grid_cols
        view.resize(1500, 700)
        qapp.processEvents()
        assert view._grid_cols == before  # early-return while the list is shown
        view.cancel_workers()
        view.deleteLater()

    def test_refresh_while_hidden_restores_columns_on_show(self, qapp, config_with_devices, monkeypatch):
        """Hidden rebuild (device edited on "Verwalten") must not keep a 1-col placeholder.

        Regression: refresh_devices() while the view is hidden lays out with
        the cols=1 placeholder but left _grid_cols at the old column count,
        so showEvent's `if _grid_cols == 0` guard skipped the reflow and the
        cards stayed one-per-row very wide after switching back to "Geräte".
        """
        view = DevicesView(config_with_devices)
        monkeypatch.setattr(view, "refresh_statuses", lambda: None)
        view.resize(1020, 700)
        view.show()
        qapp.processEvents()
        assert view._grid_cols == 3

        # Simulate leaving the view, editing a device there, coming back.
        view.hide()
        qapp.processEvents()
        view.refresh_devices()  # fires while hidden → placeholder layout
        assert view._grid_cols == 0  # sentinel reset, not stale 3
        view.show()
        qapp.processEvents()
        assert view._grid_cols == 3
        positions = [view.grid.getItemPosition(i) for i in range(3)]
        assert sorted(p[1] for p in positions) == [0, 1, 2]
        view.cancel_workers()
        view.deleteLater()


class TestGridRightEdgeFlush:
    """The right edge of the last card is flush with the search field.

    Regression (2026-09-06): two separate bugs left a dead margin on the
    right of the card grid:

    1. "ratchet" — a plain QScrollArea never makes its content narrower
       than the layout minimum (fixed toolbar widths), so shrinking the
       window never delivered a smaller resizeEvent and the column formula
       saw a stale, too-large width.
    2. phantom columns — QGridLayout keeps columnStretch permanently, so a
       column left over from a wider layout kept stretch=1 and split the
       row into an extra narrow column.
    """

    @pytest.fixture()
    def many_devices_config(self, tmp_path, monkeypatch):
        """6 devices: enough that every tested width's row ends in a real card."""
        cfg = ConfigManager(str(tmp_path / "flush.json"))
        cfg.config["devices"] = [
            {
                "id": f"f{i}",
                "name": f"Flush{i}",
                "mac": f"AA:BB:CC:DD:EE:{i:02X}",
                "ip": f"192.168.1.{i}",
                "enabled": True,
            }
            for i in range(1, 7)
        ]
        return cfg

    @pytest.fixture()
    def shown_view(self, qapp, many_devices_config, monkeypatch):
        views = []

        def _make(width: int) -> DevicesView:
            view = DevicesView(many_devices_config)
            monkeypatch.setattr(view, "refresh_statuses", lambda: None)
            view.resize(width, 700)
            view.show()
            qapp.processEvents()
            views.append(view)
            return view

        yield _make
        for v in views:
            v.cancel_workers()
            v.deleteLater()

    @staticmethod
    def _settle(qapp, view: DevicesView, width: int) -> None:
        view.resize(width, 700)
        for _ in range(5):
            qapp.processEvents()

    def test_content_width_tracks_viewport(self, qapp, shown_view):
        """No ratchet: pageContent follows the viewport when shrinking."""
        view = shown_view(1400)
        for width in (1100, 900, 760, 620, 900, 1400):
            self._settle(qapp, view, width)
            vp = view._scroll.viewport().width()
            assert view._scroll.widget().width() <= vp + 1

    def test_last_card_flush_with_search_field(self, qapp, shown_view):
        """Right card edge == search field right edge at every width."""
        view = shown_view(1400)
        content = view._scroll.widget()
        for width in (1400, 1200, 1000, 900, 760, 700, 600, 900, 1400):
            self._settle(qapp, view, width)
            cards = list(view._cards.values())
            assert cards, f"no cards at width {width}"
            rightmost = max(
                c.mapTo(content, c.rect().topRight()).x() for c in cards)
            search_right = view.search_input.mapTo(
                content, view.search_input.rect().topRight()).x()
            assert abs(rightmost - search_right) <= 2, (
                f"width {width}: card edge {rightmost} vs search {search_right}")

    def test_no_phantom_column_after_shrinking(self, qapp, shown_view):
        """Cards fill the row after a wide→narrow step (stretch reset)."""
        view = shown_view(1400)
        self._settle(qapp, view, 1400)
        wide_cols = view._grid_cols
        self._settle(qapp, view, 900)
        assert view._grid_cols < wide_cols
        # Every card is (near) as wide as the formula promises — a leftover
        # stretch column would leave the cards much narrower.
        avail = view._grid_host.width()
        expected = (avail - (view._grid_cols - 1) * GRID_SPACING) // view._grid_cols
        for card in view._cards.values():
            assert card.width() >= expected - 2

    def test_search_field_right_edge_at_content_edge(self, qapp, shown_view):
        """FlexToolbar keeps the search field right-aligned when shrinking."""
        view = shown_view(1400)
        content = view._scroll.widget()
        for width in (1400, 900, 760, 620, 1400):
            self._settle(qapp, view, width)
            right = view.search_input.mapTo(
                content, view.search_input.rect().topRight()).x()
            assert abs(right - (content.width() - PAGE_MARGIN_H)) <= 2


class TestInferenceSingleSweep:
    """Tray dot support: sweep ONE device, announce verdicts via signal."""

    @staticmethod
    def _watched_config(tmp_config):
        tmp_config.config["devices"] = [
            {"id": "d1", "name": "Box A", "mac": "AA:BB:CC:DD:EE:01",
             "ip": "192.168.1.10", "enabled": True,
             "username": "u", "password": "p",
             "watch_processes": ["strata:8080"]},
            {"id": "d2", "name": "Box B", "mac": "AA:BB:CC:DD:EE:02",
             "ip": "192.168.1.20", "enabled": True,
             "username": "u", "password": "p",
             "watch_processes": ["llama-server.exe:8081"]},
            {"id": "d3", "name": "No watch", "mac": "AA:BB:CC:DD:EE:03",
             "ip": "192.168.1.30", "enabled": True,
             "username": "u", "password": "p"},
        ]
        return tmp_config

    def test_single_sweep_targets_only_that_device(self, qapp, tmp_config,
                                                   monkeypatch):
        view = DevicesView(self._watched_config(tmp_config))
        captured: list = []
        monkeypatch.setattr(view, "_start_inference_sweep", captured.append)
        view.refresh_inference_single("d1")
        assert [[t["id"] for t in batch] for batch in captured] == [["d1"]]

    def test_single_sweep_of_unwatched_device_stays_empty(self, qapp,
                                                          tmp_config,
                                                          monkeypatch):
        view = DevicesView(self._watched_config(tmp_config))
        captured: list = []
        monkeypatch.setattr(view, "_start_inference_sweep", captured.append)
        view.refresh_inference_single("d3")
        assert captured == [[]]

    def test_full_sweep_still_targets_every_watched_device(self, qapp,
                                                           tmp_config,
                                                           monkeypatch):
        view = DevicesView(self._watched_config(tmp_config))
        captured: list = []
        monkeypatch.setattr(view, "_start_inference_sweep", captured.append)
        view.refresh_inference()
        assert sorted(t["id"] for t in captured[0]) == ["d1", "d2"]

    def test_state_change_emits_signal_once_per_verdict(self, qapp, tmp_config):
        view = DevicesView(self._watched_config(tmp_config))
        got: list = []
        view.inference_state_changed.connect(
            lambda did, st: got.append((did, st)))
        resp = {"protocol": 9, "processes": {
            "strata:8080": {"api_port": 8080, "api_port_open": True,
                            "running": True, "requests_active": 1}}}
        view._on_inference_finished([("d1", resp)])
        assert got == [("d1", "active")]
        assert view.inference_state_for("d1") == "active"
        # Same verdict again — the tray must not be repainted needlessly.
        view._on_inference_finished([("d1", resp)])
        assert got == [("d1", "active")]

    def test_state_for_never_polled_device_is_none(self, qapp, tmp_config):
        view = DevicesView(self._watched_config(tmp_config))
        assert view.inference_state_for("d1") is None

    def test_local_target_is_the_ich_device(self, qapp, tmp_config,
                                            monkeypatch):
        import wol_app.views.devices_view as dv

        view = DevicesView(self._watched_config(tmp_config))
        monkeypatch.setattr(dv, "get_local_ips", lambda: {"192.168.1.20"})
        assert view.local_inference_target_id() == "d2"

    def test_local_target_requires_a_watched_local_device(self, qapp,
                                                          tmp_config,
                                                          monkeypatch):
        import wol_app.views.devices_view as dv

        view = DevicesView(self._watched_config(tmp_config))
        # Local machine is d3 — no watch list, nothing to report.
        monkeypatch.setattr(dv, "get_local_ips", lambda: {"192.168.1.30"})
        assert view.local_inference_target_id() is None
        monkeypatch.setattr(dv, "get_local_ips", lambda: set())
        assert view.local_inference_target_id() is None

    def test_local_target_matches_hostname_address(self, qapp, tmp_config,
                                                   monkeypatch):
        """The tray subject matches a local device stored as hostname too."""
        import wol_app.network_scanner as ns
        import wol_app.views.devices_view as dv

        config = self._watched_config(tmp_config)
        config.config["devices"][1]["ip"] = "box-b.lan"
        view = DevicesView(config)
        _neutral_names(monkeypatch, ns)
        monkeypatch.setattr(dv, "get_local_ips",
                            lambda: {"192.168.1.20"})
        monkeypatch.setattr(ns, "resolve_host_ipv4",
                            lambda host: {"192.168.1.20"})
        assert view.local_inference_target_id() == "d2"


class TestLocaleKeyConsistency:
    """Guard against one-sided locale maintenance (C5).

    ``test_devices_view`` (de) and ``test_modern_ui`` (en) drive the same
    ``DevicesView``/``DeviceCard`` widgets. The keys they exercise must exist
    in BOTH English and German; otherwise a missing key silently falls back
    to the raw key string and the UI shows untranslated keys.
    """

    def _locale_keys(self, lang: str) -> set:
        path = Path(__file__).resolve().parent.parent / "wol_app" / "locales" / f"{lang}.json"
        with open(path, encoding="utf-8") as fh:
            return set(json.load(fh).keys())

    @pytest.mark.parametrize("lang", ["en", "de"])
    def test_action_keys_present_in_both_locales(self, lang):
        keys = self._locale_keys(lang)
        missing = [k for k in _ACTION_KEYS if k not in keys]
        assert not missing, f"Keys missing from {lang}.json: {missing}"

    @pytest.mark.parametrize("lang", ["en", "de"])
    def test_name_marker_keys_present_in_both_locales(self, lang):
        keys = self._locale_keys(lang)
        missing = [k for k in _NAME_KEYS if k not in keys]
        assert not missing, f"Keys missing from {lang}.json: {missing}"


class TestPlatformPill:
    """Status + platform chip on cards and rows, and the client tooltips."""

    def test_card_pill_shows_detected_platform(self, qapp, config_with_devices):
        device = dict(config_with_devices.config["devices"][0], os="ubuntu")
        card = DeviceCard(device, "online", set())
        assert "Linux" in card.pill.text.text()
        assert card.pill.dot.objectName() == "pillDotOnline"

    def test_card_pill_marks_unknown_platform(self, qapp, config_with_devices):
        card = DeviceCard(config_with_devices.config["devices"][0], "online", set())
        assert Translations.tr("scan_dialog.os.unknown") in card.pill.text.text()

    def test_list_row_keeps_dot_and_adds_pill(self, qapp, config_with_devices):
        device = dict(config_with_devices.config["devices"][0], os="windows")
        row = DeviceListRow(device, "online", set())
        assert row.dot.objectName() == "dotOnline"
        assert "Windows" in row.pill.text.text()
        assert row.pill.dot.objectName() == "pillDotOnline"

    def test_status_update_moves_pill_dot(self, qapp, config_with_devices):
        card = DeviceCard(config_with_devices.config["devices"][0], "offline", set())
        card.set_status("online")
        assert card.pill.dot.objectName() == "pillDotOnline"

    def test_estimate_and_service_show_platform_without_tilde(self, qapp):
        from wol_app.widgets.status_pill import StatusPill

        estimated = StatusPill("windows", "ttl", "online")
        assert "Windows" in estimated.text.text()
        assert not estimated.text.text().startswith("~")
        service = StatusPill("windows", "high", "online")
        assert "Windows" in service.text.text()
        assert not service.text.text().startswith("~")
        # the confidence is still spelled out in the tooltip, not the label
        assert Translations.tr("scan_dialog.os.tip_estimate") in estimated.toolTip()
        assert Translations.tr("scan_dialog.os.tip_service") in service.toolTip()

    def test_pill_tooltip_combines_status_and_platform(self, qapp):
        from wol_app.widgets.status_pill import StatusPill

        pill = StatusPill("linux", "", "online")
        tip = pill.toolTip()
        assert Translations.tr("status.online") in tip
        assert Translations.tr("modern.devices.pill_detected") in tip
        pill.set_platform("", "")
        assert Translations.tr("modern.devices.pill_unknown") in pill.toolTip()

    def test_remote_tooltips_name_the_client_for_the_protocol(
            self, qapp, config_with_devices):
        from wol_app.config import REMOTE_PROTOCOL_VNC

        device = dict(config_with_devices.config["devices"][0], os="linux")
        card = DeviceCard(
            device, "online", set(), remote_protocol=REMOTE_PROTOCOL_VNC)
        assert card.remote_fs_btn.toolTip().endswith(
            Translations.tr("modern.devices.client_vnc"))
        assert card.remote_win_btn.toolTip().endswith(
            Translations.tr("modern.devices.client_vnc"))
        # default (windows / unknown) keeps the RDP client in the tooltip
        plain = DeviceCard(config_with_devices.config["devices"][0], "online", set())
        assert plain.remote_fs_btn.toolTip().endswith(
            Translations.tr("modern.devices.client_rdp"))

    def test_view_routes_protocol_per_device(self, qapp, config_with_devices):
        config_with_devices.config["devices"][0]["os"] = "linux"
        view = DevicesView(config_with_devices)
        assert view._cards["d1"].remote_fs_btn.toolTip().endswith(
            Translations.tr("modern.devices.client_vnc"))
        assert view._cards["d2"].remote_fs_btn.toolTip().endswith(
            Translations.tr("modern.devices.client_rdp"))


class TestPlatformDetection:
    """Automatic platform fingerprinting for devices without a stored platform."""

    def test_probe_targets_resolves_hostnames(self, monkeypatch):
        from wol_app.app_core import OsDetectWorker

        monkeypatch.setattr(
            "wol_app.utils.resolve_ipv4_all",
            lambda v: ["10.0.0.9", "10.0.0.10"])
        targets, hint = OsDetectWorker.probe_targets(
            {"ip": "ubuntu-mercury.fritz.box", "name": "mercury"})
        assert targets == ["10.0.0.9", "10.0.0.10"]
        assert hint == "ubuntu-mercury.fritz.box"

    def test_probe_targets_keeps_plain_ipv4(self):
        from wol_app.app_core import OsDetectWorker

        assert OsDetectWorker.probe_targets(
            {"ip": "10.0.0.5", "name": "PC"}) == (["10.0.0.5"], "PC")

    def test_probe_targets_unresolvable_name_is_tried_as_is(self, monkeypatch):
        from wol_app.app_core import OsDetectWorker

        monkeypatch.setattr("wol_app.utils.resolve_ipv4_all", lambda v: [])
        assert OsDetectWorker.probe_targets({"ip": "gone.local"}) == (
            ["gone.local"], "gone.local")

    def test_worker_tries_further_addresses_until_one_answers(
            self, config_with_devices, monkeypatch):
        from wol_app.app_core import OsDetectWorker

        config_with_devices.config["devices"][0]["ip"] = "pc.fritz.box"
        monkeypatch.setattr(
            "wol_app.utils.resolve_ipv4_all",
            lambda v: ["10.0.0.1", "10.0.0.2"])

        def fake_fingerprint(ip, hostname="", mac="", **_kw):
            if ip == "10.0.0.1":
                return "", "", ""       # stale lease, no signal at all
            return "windows", "medium", "fingerprint"

        monkeypatch.setattr("wol_app.os_detect.fingerprint_host",
                            fake_fingerprint)
        worker = OsDetectWorker(config_with_devices)
        results: list = []
        worker.finished.connect(results.extend)
        worker.run()

        d1 = next(r for r in results if r[0] == "d1")
        assert d1[1:3] == ("windows", "medium")

    def test_worker_probes_only_devices_without_platform(
            self, config_with_devices, monkeypatch):
        from wol_app.app_core import OsDetectWorker
        from wol_app.os_detect import CONFIDENCE_MEDIUM

        config_with_devices.config["devices"][0]["os"] = "windows"
        probed: list[str] = []

        def fake_fingerprint(ip, hostname="", mac="", **_kw):
            probed.append(hostname or ip)
            return "linux", CONFIDENCE_MEDIUM, "fingerprint"

        monkeypatch.setattr("wol_app.os_detect.fingerprint_host",
                            fake_fingerprint)
        worker = OsDetectWorker(config_with_devices)
        results: list = []
        worker.finished.connect(results.extend)
        worker.run()

        # d1 already has a platform and d3 is disabled -> only d2 is probed.
        assert sorted(r[0] for r in results) == ["d2"]
        assert all(r[1] == "linux" for r in results)
        assert len(probed) == 1

    def test_worker_survives_probe_errors(self, config_with_devices, monkeypatch):
        from wol_app.app_core import OsDetectWorker

        def boom(*_a, **_kw):
            raise OSError("network down")

        monkeypatch.setattr("wol_app.os_detect.fingerprint_host", boom)
        worker = OsDetectWorker(config_with_devices)
        results: list = []
        worker.finished.connect(results.extend)
        worker.run()
        assert results
        assert all(r[1] == "" for r in results)

    def test_headless_mode_skips_detection(self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        assert view._os_thread is None

    def test_cancel_workers_stops_the_constructor_sweep(
            self, qapp, config_with_devices, monkeypatch):
        """Regression: the sweep starts in the constructor, not on show().

        Every device without a stored platform is fingerprinted while the view
        is built, so a view that is torn down without ``cancel_workers()`` kept
        a live QThread whose ``finished`` signal pointed at a deleted receiver
        — that aborted the interpreter instead of warning.
        """
        monkeypatch.setattr("wol_app.views.devices_view.HEADLESS_MODE", False)
        monkeypatch.setattr("wol_app.app_core.OsDetectWorker.probe_targets",
                            staticmethod(lambda _d: (["192.168.1.10"], "")))
        monkeypatch.setattr("wol_app.os_detect.fingerprint_host",
                            lambda *_a, **_kw: ("", "", ""))
        view = DevicesView(config_with_devices)
        assert view._os_thread is not None and view._os_thread.isRunning()

        view.cancel_workers()

        assert not view._os_thread.isRunning()
        assert view._os_worker is None or view._os_worker._cancelled

    def test_results_persist_and_update_the_cards(self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        view._on_platforms_finished([("d1", "linux", "low", "fingerprint")])

        stored = config_with_devices.get_device_by_id("d1")
        assert stored["os"] == "linux"
        assert stored["os_confidence"] == "low"
        # Rebuilt cards show the platform and route the Remote buttons to VNC.
        card = view._cards["d1"]
        assert "Linux" in card.pill.text.text()
        assert not card.pill.text.text().startswith("~")
        assert card.remote_fs_btn.toolTip().endswith(
            Translations.tr("modern.devices.client_vnc"))

    def test_unknown_result_leaves_device_untouched(self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        view._on_platforms_finished([("d1", "", "", "")])
        stored = config_with_devices.get_device_by_id("d1")
        assert "os" not in stored or not stored["os"]
        assert "d1" in view._os_probed

    def test_manual_refresh_forgets_missing_platforms(self, qapp,
                                                       config_with_devices,
                                                       monkeypatch):
        view = DevicesView(config_with_devices)
        view._os_probed = {"d1", "d2", "d3"}
        started: list[bool] = []
        monkeypatch.setattr(view, "refresh_statuses", lambda: started.append(True))
        monkeypatch.setattr(view, "detect_missing_platforms", lambda: None)
        view._on_refresh_clicked()
        assert started == [True]
        # All three devices lack a platform -> the memory is cleared again.
        assert view._os_probed == set()


class TestInferenceBadge:
    """Protocol v9 "requests_active" -> lightning bolt inside the pill."""

    # ── State derivation (pure function) ────────────────────────────────

    def test_no_response_is_no_verdict(self):
        assert derive_inference_state(None) is None
        assert derive_inference_state("garbage") is None

    def test_pre_v9_host_is_no_verdict(self):
        resp = {"protocol": 8, "processes": {
            "llama-server.exe:8080": {"api_port": 8080,
                                      "api_port_open": True, "running": True}}}
        assert derive_inference_state(resp) is None

    def test_requests_active_above_zero_is_active(self):
        resp = {"protocol": 9, "processes": {
            "llama-server.exe:8080": {"api_port": 8080, "api_port_open": True,
                                      "running": True, "requests_active": 2}}}
        assert derive_inference_state(resp) == "active"

    def test_active_wins_over_idle_and_warn(self):
        resp = {"protocol": 9, "processes": {
            ":8081": {"api_port": 8081, "api_port_open": True,
                      "running": False, "requests_active": 0},
            "gone.exe:8090": {"api_port": 8090, "api_port_open": False,
                              "running": False},
            "llama-server.exe:8080": {"api_port": 8080, "api_port_open": True,
                                      "running": True, "requests_active": 1}}}
        assert derive_inference_state(resp) == "active"

    def test_zero_requests_is_idle(self):
        resp = {"protocol": 9, "processes": {
            "llama-server.exe:8080": {"api_port": 8080, "api_port_open": True,
                                      "running": True, "requests_active": 0}}}
        assert derive_inference_state(resp) == "idle"

    def test_open_port_without_field_is_warn(self):
        """v9 host, API up but /metrics unreadable -> amber bolt."""
        resp = {"protocol": 9, "processes": {
            "llama-server.exe:8080": {"api_port": 8080, "api_port_open": True,
                                      "api_up": True, "running": True}}}
        assert derive_inference_state(resp) == "warn"

    def test_closed_port_hides_badge(self):
        """Watched API port down = server off — no bolt at all."""
        resp = {"protocol": 9, "processes": {
            "llama-server.exe:8080": {"api_port": 8080, "api_port_open": False,
                                      "running": True}}}
        assert derive_inference_state(resp) == "hidden"

    def test_unmeasurable_open_port_outranks_closed_port(self):
        """One open-but-unmeasurable port keeps the amber warn verdict."""
        resp = {"protocol": 9, "processes": {
            "gone.exe:8090": {"api_port": 8090, "api_port_open": False,
                              "running": False},
            "llama-server.exe:8080": {"api_port": 8080, "api_port_open": True,
                                      "api_up": True, "running": True}}}
        assert derive_inference_state(resp) == "warn"

    def test_idle_outranks_closed_port(self):
        resp = {"protocol": 9, "processes": {
            "gone.exe:8090": {"api_port": 8090, "api_port_open": False,
                              "running": False},
            "x:8080": {"api_port": 8080, "api_port_open": True,
                       "running": True, "requests_active": 0}}}
        assert derive_inference_state(resp) == "idle"

    def test_name_only_entries_have_no_verdict(self):
        resp = {"protocol": 9, "processes": {
            "backup-sync.exe": {"running": True, "pid": 5}}}
        assert derive_inference_state(resp) is None

    # ── API key vs. host service version (protocol v10) ─────────────────

    def test_api_key_on_pre_v10_host_explains_itself(self):
        """Key configured, host too old to send it -> warn_key verdict."""
        resp = {"protocol": 9, "processes": {
            "strata.exe:8080": {"api_port": 8080, "api_port_open": True,
                                "api_up": True, "running": True}}}
        assert derive_inference_state(resp, "dummy") == "warn_key"
        # even a pre-v9 host is explained instead of staying silent
        old = {"protocol": 8, "processes": {}}
        assert derive_inference_state(old, "dummy") == "warn_key"

    def test_api_key_with_v10_host_keeps_plain_warn(self):
        resp = {"protocol": 10, "processes": {
            "strata.exe:8080": {"api_port": 8080, "api_port_open": True,
                                "api_up": True, "running": True}}}
        assert derive_inference_state(resp, "dummy") == "warn"
        assert derive_inference_state(resp) == "warn"

    def test_api_key_still_reports_active(self):
        resp = {"protocol": 10, "processes": {
            "strata.exe:8080": {"api_port": 8080, "api_port_open": True,
                                "api_up": True, "running": True,
                                "requests_active": 3}}}
        assert derive_inference_state(resp, "dummy") == "active"

    def test_warn_key_bolt_reuses_amber_style_with_own_tip(self, qapp):
        pill = StatusPill(os_id="windows", status="online")
        pill.set_inference("warn_key")
        assert pill.bolt.objectName() == "pillBoltWarn"
        assert pill.bolt.isVisibleTo(pill)
        assert Translations.tr("modern.devices.infer.warn_key") in pill.toolTip()

    # ── Card / row / pill plumbing ──────────────────────────────────────

    def test_card_bolt_object_names(self, qapp, config_with_devices):
        card = DeviceCard(config_with_devices.config["devices"][0], "online", set())
        assert not card.pill.bolt.isVisibleTo(card)
        card.set_inference("active")
        assert card.pill.bolt.objectName() == "pillBoltActive"
        assert card.pill.bolt.isVisibleTo(card)
        card.set_inference("idle")
        assert card.pill.bolt.objectName() == "pillBoltIdle"
        card.set_inference("none")
        assert not card.pill.bolt.isVisibleTo(card)

    def test_row_bolt_shows_through_pill(self, qapp, config_with_devices):
        row = DeviceListRow(config_with_devices.config["devices"][0], "online", set())
        row.set_inference("warn")
        assert row.pill.bolt.objectName() == "pillBoltWarn"

    def test_bolt_tooltip_added(self, qapp, config_with_devices):
        card = DeviceCard(config_with_devices.config["devices"][0], "online", set())
        assert Translations.tr("modern.devices.infer.active") not in card.pill.toolTip()
        card.set_inference("active")
        assert Translations.tr("modern.devices.infer.active") in card.pill.toolTip()

    # ── View wiring ─────────────────────────────────────────────────────

    def test_interval_combo_defaults_to_config_value(self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        assert view.inference_combo.currentData() == 10_000
        assert [view.inference_combo.itemData(i)
                for i in range(view.inference_combo.count())] == \
            list(INFERENCE_INTERVAL_CHOICES_MS)

    def test_interval_change_persists_and_retimes(self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        idx = view.inference_combo.findData(30_000)
        view.inference_combo.setCurrentIndex(idx)
        assert config_with_devices.get_inference_interval_ms() == 30_000
        assert view._inference_timer.interval() == 30_000

    def test_stored_off_interval_gets_own_entry(self, qapp, config_with_devices):
        config_with_devices.set_inference_interval_ms(7_000)  # clamps to 7000
        view = DevicesView(config_with_devices)
        assert view.inference_combo.currentData() == 7_000

    def test_targets_require_watch_and_credentials(self, qapp, config_with_devices):
        devices = config_with_devices.config["devices"]
        devices[0]["username"] = "u"
        devices[0]["password"] = "p"
        devices[0]["watch_processes"] = ["llama-server.exe:8080"]
        devices[1]["watch_processes"] = ["llama-server.exe:8080"]  # no creds
        devices[2]["username"] = "u"
        devices[2]["password"] = "p"  # disabled + no watch
        view = DevicesView(config_with_devices)
        targets = view._inference_targets()
        assert [t["id"] for t in targets] == ["d1"]
        assert targets[0]["watch"] == ["llama-server.exe:8080"]

    def test_targets_carry_dashboard_api_key(self, qapp, config_with_devices):
        """v10: the sweep sends the device's key so /metrics is measurable."""
        device = config_with_devices.config["devices"][0]
        device["username"] = "u"
        device["password"] = "p"
        device["watch_processes"] = ["strata:8080"]
        config_with_devices.set_device_api_key(device["id"], "dummy")
        view = DevicesView(config_with_devices)
        targets = view._inference_targets()
        assert targets[0]["api_key"] == "dummy"

    def test_targets_skip_offline_devices(self, qapp, config_with_devices):
        device = config_with_devices.config["devices"][0]
        device["username"] = "u"
        device["password"] = "p"
        device["watch_processes"] = ["x.exe:8080"]
        view = DevicesView(config_with_devices)
        assert [t["id"] for t in view._inference_targets()] == ["d1"]
        view._statuses["d1"] = "offline"
        assert view._inference_targets() == []

    def test_finished_updates_cards_rows_and_cache(self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        resp = {"protocol": 9, "processes": {
            "llama-server.exe:8080": {"api_port": 8080, "api_port_open": True,
                                      "running": True, "requests_active": 3}}}
        view._on_inference_finished([("d1", resp), ("d2", None)])
        assert view._inference_states == {"d1": "active"}
        assert view._cards["d1"].pill.bolt.objectName() == "pillBoltActive"
        assert view._rows["d1"].pill.bolt.objectName() == "pillBoltActive"
        assert not view._rows["d2"].pill.bolt.isVisibleTo(view._rows["d2"])

    def test_single_host_reply_updates_its_tile(self, qapp, config_with_devices):
        """The per-host slot applies a reply without waiting for the sweep."""
        view = DevicesView(config_with_devices)
        view._apply_inference_result("d1", {"protocol": 9, "processes": {
            "x:8080": {"api_port": 8080, "api_port_open": True,
                       "running": True, "requests_active": 2}}})
        assert view.inference_state_for("d1") == "active"
        assert view._cards["d1"].pill.bolt.objectName() == "pillBoltActive"
        # Unreachable host = no verdict, so nothing is recorded for it.
        view._apply_inference_result("d2", None)
        assert "d2" not in view._inference_states

    def test_no_verdict_keeps_previous_state(self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        resp = {"protocol": 9, "processes": {
            "x:8080": {"api_port": 8080, "api_port_open": True,
                       "running": True, "requests_active": 1}}}
        view._on_inference_finished([("d1", resp)])
        view._on_inference_finished([("d1", None)])  # host unreachable now
        assert view._inference_states["d1"] == "active"
        assert view._cards["d1"].pill.bolt.objectName() == "pillBoltActive"

    def test_hidden_verdict_clears_a_shown_bolt(self, qapp, config_with_devices):
        """Server stops (port closes) -> the badge is cleared, not stuck."""
        view = DevicesView(config_with_devices)
        view._on_inference_finished([("d1", {"protocol": 9, "processes": {
            "x:8080": {"api_port": 8080, "api_port_open": True,
                       "running": True, "requests_active": 1}}})])
        assert view._cards["d1"].pill.bolt.isVisibleTo(view._cards["d1"])
        view._on_inference_finished([("d1", {"protocol": 9, "processes": {
            "x:8080": {"api_port": 8080, "api_port_open": False,
                       "running": False}}})])
        assert view._inference_states["d1"] == "hidden"
        assert not view._cards["d1"].pill.bolt.isVisibleTo(view._cards["d1"])
        assert not view._rows["d1"].pill.bolt.isVisibleTo(view._rows["d1"])

    def test_rebuild_reapplies_cached_state(self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        resp = {"protocol": 9, "processes": {
            "x:8080": {"api_port": 8080, "api_port_open": True,
                       "running": True, "requests_active": 0}}}
        view._on_inference_finished([("d1", resp)])
        view.refresh_devices()  # sort/filter/edit rebuild
        assert view._cards["d1"].pill.bolt.objectName() == "pillBoltIdle"
        assert view._rows["d1"].pill.bolt.objectName() == "pillBoltIdle"


class TestInferenceReachabilityBolt:
    """What the client-side check adds to the bolt: "blocked" or "not started".

    The Host Service measures the API over loopback, so "API up" there and
    "unreachable from this PC" here are two independent facts. The red
    struck-through bolt may only appear when both are true — and when the
    target itself reports the service as stopped, the bolt goes amber instead,
    because a switched-off server is nothing to fix on the network.
    """

    _HOST_UP = {"protocol": 10, "processes": {
        "llama-server.exe:8080": {"api_port": 8080, "api_port_open": True,
                                  "api_up": True, "running": True,
                                  "requests_active": 0}}}

    # Same host, but a second watched port (:8081) that still does not listen.
    _HOST_ONE_UP_ONE_DOWN = {"protocol": 10, "processes": {
        ":8080": {"api_port": 8080, "api_port_open": True, "api_up": True,
                  "running": False, "requests_active": 0},
        ":8081": {"api_port": 8081, "api_port_open": False,
                  "running": False}}}

    @staticmethod
    def _backdate_check(config, device_id="d1", hours=8):
        """Make a stored check *hours* old, so the tooltip age text is fixed."""
        config.config["ui"]["inference_check"][device_id]["ts"] = (
            time.time() - hours * 3600)

    def test_only_states_that_claim_an_answer_api_can_degrade(self):
        assert apply_blocked_verdict("active", True) == "blocked"
        assert apply_blocked_verdict("idle", True) == "blocked"
        assert apply_blocked_verdict("warn", True) == "blocked"
        assert apply_blocked_verdict("warn_key", True) == "blocked"

    def test_a_switched_off_server_never_turns_red(self):
        # "hidden" = the watched port is closed *on the host*: no bolt, no
        # matter what this machine can or cannot reach.
        assert apply_blocked_verdict("hidden", True) == "hidden"
        assert apply_blocked_verdict(None, True) is None

    def test_blocked_never_appears_without_a_failed_check(self):
        for state in ("active", "idle", "warn", "warn_key", "hidden"):
            assert apply_blocked_verdict(state, False) == state
        assert apply_blocked_verdict(None, False) is None

    def test_blocked_bolt_has_its_own_style_and_tip(self, qapp):
        pill = StatusPill(os_id="windows", status="online")
        pill.set_inference("blocked")
        assert pill.bolt.objectName() == "pillBoltBlocked"
        assert pill.bolt.isVisibleTo(pill)
        assert Translations.tr("modern.devices.infer.blocked") in pill.toolTip()

    def test_store_drives_the_verdict_only_for_the_current_port_set(
            self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        device = config_with_devices.config["devices"][0]
        device["watch_processes"] = ["llama-server.exe:8080"]
        config_with_devices.set_inference_check(
            "d1", {"verdict": "blocked_net",
                   "ports": {"8080": {"verdict": "blocked_net",
                                      "tcp": "timeout"}}},
            "8080")
        assert view._reachability_verdict("d1", device) == "blocked_net"
        # Port edit → the old verdict says nothing about the new endpoint.
        device["watch_processes"] = ["ollama:11434"]
        assert view._reachability_verdict("d1", device) == ""
        # Emptying the watch list drops the verdict as well.
        device["watch_processes"] = []
        assert view._reachability_verdict("d1", device) == ""

    def test_a_service_reported_not_started_paints_the_amber_bolt(
            self, qapp, config_with_devices):
        """The whole point of the split: switched off ≠ blocked.

        Two watched ports: :8080 answers (host badge "idle"), :8081 still has
        nothing listening — the stored verdict is about that port and stays in
        force, so the amber bolt is justified rather than a stale memory.
        """
        view = DevicesView(config_with_devices)
        device = config_with_devices.config["devices"][0]
        device["watch_processes"] = [":8080", ":8081"]
        config_with_devices.set_inference_check(
            "d1", {"verdict": "not_started",
                   "ports": {"8080": {"verdict": "ok"},
                             "8081": {"verdict": "not_started",
                                      "tcp": "refused"}}},
            "8080,8081")
        view._apply_inference_result("d1", self._HOST_ONE_UP_ONE_DOWN)
        assert view._inference_states["d1"] == "not_started"
        assert view._cards["d1"].pill.bolt.objectName() == "pillBoltWarn"
        assert Translations.tr("modern.devices.infer.not_started") in \
            view._cards["d1"].pill.toolTip()

    def test_a_not_started_verdict_the_host_contradicts_is_dropped(
            self, qapp, config_with_devices):
        """A one-off check must not outlive the service it measured.

        The stored verdict says "nothing listens on :8080", every live poll now
        says the opposite — the amber struck bolt would otherwise sit there for
        the whole 24 h validity window and read as "inference broken".
        """
        view = DevicesView(config_with_devices)
        device = config_with_devices.config["devices"][0]
        device["watch_processes"] = ["llama-server.exe:8080"]
        config_with_devices.set_inference_check(
            "d1", {"verdict": "not_started",
                   "ports": {"8080": {"verdict": "not_started",
                                      "tcp": "timeout"}}},
            "8080")
        self._backdate_check(config_with_devices)
        view._apply_inference_result("d1", self._HOST_UP)
        assert view._inference_states["d1"] == "idle"
        assert view._cards["d1"].pill.bolt.objectName() == "pillBoltIdle"
        assert Translations.tr("modern.devices.infer.check_ignored",
                               age="8 h") in view._cards["d1"].pill.toolTip()

    def test_a_reachability_verdict_the_host_cannot_refute_stays(self, qapp,
                                                                config_with_devices):
        """"This PC cannot reach the port" is no claim about the target."""
        view = DevicesView(config_with_devices)
        device = config_with_devices.config["devices"][0]
        device["watch_processes"] = ["llama-server.exe:8080"]
        config_with_devices.set_inference_check(
            "d1", {"verdict": "blocked_net",
                   "ports": {"8080": {"verdict": "blocked_net",
                                      "tcp": "timeout"}}},
            "8080")
        self._backdate_check(config_with_devices)
        view._apply_inference_result("d1", self._HOST_UP)
        assert view._inference_states["d1"] == "blocked"
        assert Translations.tr("modern.devices.infer.check_age",
                               age="8 h") in view._cards["d1"].pill.toolTip()

    def test_verdict_disproven_needs_every_claimed_port_open(self):
        """One port coming back says nothing about the other one."""
        both = {"verdict": "not_started",
                "ports": {"8080": {"verdict": "not_started"},
                          "8081": {"verdict": "not_started"}}}
        # :8081 is not reported at all → nothing proven, verdict stays.
        assert not verdict_disproven_by_host(both, self._HOST_UP)
        # :8081 is still reported closed → the verdict stands.
        assert not verdict_disproven_by_host(both, self._HOST_ONE_UP_ONE_DOWN)
        # Every port that produced the verdict is now open → disproven.
        assert verdict_disproven_by_host(both, {"protocol": 10, "processes": {
            ":8080": {"api_port": 8080, "api_port_open": True},
            ":8081": {"api_port": 8081, "api_port_open": True,
                      "api_up": True}}})
        # Naming one port only: that one port decides.
        only = {"verdict": "not_started",
                "ports": {"8080": {"verdict": "not_started"}}}
        assert verdict_disproven_by_host(only, self._HOST_UP)
        # Verdicts about this PC's path are no claim about the target.
        blocked = {"verdict": "blocked_net",
                   "ports": {"8080": {"verdict": "blocked_net"}}}
        assert not verdict_disproven_by_host(blocked, self._HOST_UP)
        assert not verdict_disproven_by_host({}, self._HOST_UP)

    def test_check_age_text(self):
        assert format_check_age_s(45) == "45 s"
        assert format_check_age_s(12 * 60) == "12 min"
        assert format_check_age_s(8 * 3600) == "8 h"
        assert format_check_age_s(3 * 86_400) == "3 d"
        assert format_check_age_s(None) == "0 s"

    def test_an_undecidable_cause_leaves_the_host_side_bolt_alone(
            self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        device = config_with_devices.config["devices"][0]
        device["watch_processes"] = ["llama-server.exe:8080"]
        config_with_devices.set_inference_check(
            "d1", {"verdict": "host_unknown",
                   "ports": {"8080": {"verdict": "host_unknown",
                                      "tcp": "timeout"}}},
            "8080")
        view._apply_inference_result("d1", self._HOST_UP)
        assert view._inference_states["d1"] == "idle"

    def test_a_stored_2_7_0_blocked_verdict_still_degrades(self, qapp):
        # Checks written by 2.7.0 store the old name; it must keep working.
        assert apply_reachability_verdict("idle", "blocked") == "blocked"
        assert apply_reachability_verdict("idle", "blocked_net") == "blocked"
        assert apply_reachability_verdict("active", "not_started") == "not_started"
        assert apply_reachability_verdict("idle", "") == "idle"

    def test_card_and_row_paint_blocked_when_both_sides_disagree(
            self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        device = config_with_devices.config["devices"][0]
        device["watch_processes"] = ["llama-server.exe:8080"]
        view._apply_inference_result("d1", self._HOST_UP)
        assert view._cards["d1"].pill.bolt.objectName() == "pillBoltIdle"
        config_with_devices.set_inference_check(
            "d1", {"verdict": "blocked",
                   "ports": {"8080": {"verdict": "blocked", "tcp": "timeout"}}},
            "8080")
        view._apply_inference_result("d1", self._HOST_UP)
        assert view._inference_states["d1"] == "blocked"
        assert view._cards["d1"].pill.bolt.objectName() == "pillBoltBlocked"
        assert view._rows["d1"].pill.bolt.objectName() == "pillBoltBlocked"

    def test_host_side_hidden_wins_over_a_failed_client_probe(
            self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        device = config_with_devices.config["devices"][0]
        device["watch_processes"] = ["llama-server.exe:8080"]
        config_with_devices.set_inference_check(
            "d1", {"verdict": "blocked",
                   "ports": {"8080": {"verdict": "blocked", "tcp": "timeout"}}},
            "8080")
        resp = {"protocol": 10, "processes": {
            "llama-server.exe:8080": {"api_port": 8080, "api_port_open": False,
                                      "api_up": False, "running": False}}}
        view._apply_inference_result("d1", resp)
        assert view._inference_states["d1"] == "hidden"
        assert not view._cards["d1"].pill.bolt.isVisibleTo(
            view._cards["d1"])


class TestLoadedModelLine:
    """The mono block names the model loaded on the host — no MAC on this screen."""

    def test_card_shows_ip_until_a_model_arrives(self, qapp, config_with_devices):
        card = DeviceCard(config_with_devices.config["devices"][0], "online", set())
        assert card.mono.text() == "192.168.1.10"
        assert "AA:BB:CC:DD:EE:01" not in card.mono.text()
        card.set_models([("qwen4-35b-a3b-ud-q4_k_xl", "")])
        assert card.mono.text() == "192.168.1.10\n🧠 qwen4-35b-a3b-ud-q4_k_xl"

    def test_row_shows_ip_until_a_model_arrives(self, qapp, config_with_devices):
        row = DeviceListRow(config_with_devices.config["devices"][0], "online", set())
        assert row.mono.text() == "192.168.1.10"
        assert "AA:BB:CC:DD:EE:01" not in row.mono.text()
        row.set_models([("Qwen3.8-Flash-256k-50", "")])
        assert row.mono.text() == "192.168.1.10 · 🧠 Qwen3.8-Flash-256k-50"

    def test_models_merge_entries_with_a_ready_service_only(self):
        """Stopped servers and duplicate model names never show up twice."""
        resp = {"protocol": 11, "processes": {
            "llama-server.exe:8080": {
                "running": True, "api_port": 8080, "api_port_open": True,
                "model_states": {"Kolibri-1.1-256k": "unloaded",
                                 "Qwen3.8-Flash-256k-50": "loaded"}},
            "ollama.exe:11434": {"running": False, "api_port": 11434,
                                 "api_port_open": False,
                                 "models": ["mistral-7b"]},
            ":8081": {"api_port": 8081, "api_port_open": True,
                      "models": ["Qwen3.8-Flash-256k-50"]}}}
        assert derive_loaded_models(resp) == [
            ("Qwen3.8-Flash-256k-50", "loaded"), ("Kolibri-1.1-256k", "unloaded")]

    def test_host_without_processes_has_no_model(self):
        assert derive_loaded_models(None) == []
        assert derive_loaded_models({"protocol": 2}) == []

    def test_long_name_elided_but_full_list_in_tooltip(self, qapp,
                                                       config_with_devices):
        card = DeviceCard(config_with_devices.config["devices"][0], "online", set())
        assert card.mono.toolTip() == ""  # no verdict yet: no model tooltip
        long_name = "qwen3-vl-32b-instruct-abliterated-Q8_0"
        card.set_models([(long_name, ""), ("other-model", "")])
        label = card.mono.text().split("\n")[1]
        assert label.endswith("…")
        assert len(label) <= len(MODEL_ICON) + 1 + MODEL_LABEL_MAX_CHARS
        assert long_name in card.mono.toolTip()
        assert "other-model +0" not in card.mono.text()

    def test_metrics_reply_paints_both_views_and_survives_rebuild(
            self, qapp, config_with_devices):
        """A pre-v9 host has no activity verdict but still names its model."""
        view = DevicesView(config_with_devices)
        view._apply_inference_result("d1", {"protocol": 4, "processes": {
            "llama-server.exe:8080": {"running": True,
                                      "model": "BigModel-72B"}}})
        assert view.inference_state_for("d1") is None
        assert view._cards["d1"].mono.text().endswith("🧠 BigModel-72B")
        assert view._rows["d1"].mono.text().endswith("🧠 BigModel-72B")
        view.refresh_devices()  # sort/filter/edit rebuild re-applies the cache
        assert view._cards["d1"].mono.text().endswith("🧠 BigModel-72B")
        view.cancel_workers()
        view.deleteLater()

    def test_offline_status_drops_the_stale_model(self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        view._apply_inference_result("d1", {"protocol": 9, "processes": {
            "x:8080": {"api_port": 8080, "api_port_open": True, "running": True,
                       "requests_active": 0, "models": ["BigModel-72B"]}}})
        assert "BigModel-72B" in view._cards["d1"].mono.text()
        view._on_statuses_finished([("d1", "Desktop", "offline", "")])
        assert view._cards["d1"].mono.text() == "192.168.1.10"
        assert view._rows["d1"].mono.text() == "192.168.1.10"
        view.cancel_workers()
        view.deleteLater()


class TestSortOptions:
    """Sortierung der Geräteübersicht: ohne MAC, Altvalues fallen auf Name."""

    def test_combo_offers_no_mac_entry(self, qapp, config_with_devices):
        view = DevicesView(config_with_devices)
        assert view._sort_keys == ["name", "ip", "status"]
        assert view.sort_combo.count() == 3
        view.cancel_workers()
        view.deleteLater()

    def test_legacy_mac_sort_key_falls_back_to_name(self, qapp, config_with_devices):
        config_with_devices.config.setdefault("ui", {})["devices_sort_key"] = "mac"
        assert config_with_devices.get_devices_sort_key() == "name"
        view = DevicesView(config_with_devices)
        assert view._sort_key == "name"
        assert view.sort_combo.currentData() == "name"
        names = [d["name"] for d in view._sort_devices(
            config_with_devices.config["devices"])]
        assert names == ["Desktop", "Laptop", "Server"]
        view.cancel_workers()
        view.deleteLater()
