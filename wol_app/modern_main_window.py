"""Modern "Dark Control Center" main window for the Wake-on-LAN application.

Sidebar-based layout mirroring design_prototype/dark_control_center_full.html:
Geräte / Verwalten / Zeitplan / Protokolle + application footer (settings,
about, quit). It is the application's only layout — the classic single-window
``MainWindow`` and the ``ui.layout_mode`` switch were removed.

Started by :func:`run_modern_window` from ``run.py`` on every platform.
"""

import os
import sys
from typing import Any, NoReturn

from PyQt6.QtCore import QEvent, QRect, QSize, Qt, QTimer
from PyQt6.QtGui import QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QSystemTrayIcon,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from wol_app.config import (
    ConfigManager,
    SIDEBAR_COLLAPSED_WIDTH,
    SIDEBAR_SNAP_WIDTH,
    SIDEBAR_WIDTH_MAX,
    SIDEBAR_WIDTH_MIN,
)
from wol_app.app_core import HEADLESS_MODE
from wol_app.modern_theme import (
    DARK,
    LIGHT,
    app_icon_pixmap,
    apply_modern_theme,
    tray_icon_with_inference,
)
from wol_app.schedule_runner import dispatch_schedule_action
from wol_app.translations import Translations
from wol_app.utils import (
    force_window_foreground,
    get_resource_path,
    install_macos_reopen_handler,
)
from wol_app.views.dashboard_view import DeviceDashboardView
from wol_app.views.devices_view import DevicesView
from wol_app.views.logs_view import LogsView
from wol_app.views.manage_view import ManageView
from wol_app.views.schedule_view import ScheduleView
from wol_app.views.settings_view import SettingsView
from wol_app.views.shutdown_confirm_dialog import (
    MINIMIZE_RESULT_CODE,
    ModernShutdownConfirmDialog,
)
from wol_app.views.update_view import UpdateView
from wol_app.wol_engine import WOLEngine


def nav_text(icon: str, key: str) -> str:
    """Sidebar button label: emoji + translated text without menu mnemonics."""
    return f"{icon}  {Translations.tr(key).replace('&', '')}"


# Stack index of the native settings screen (after devices/manage/schedule/logs).
SETTINGS_NAV_INDEX = 4

# Stack index of the native "Über" screen (about + update check).
UPDATE_NAV_INDEX = 5

# Stack index of the per-device dashboard (opened via the 📊 tile on the
# devices screen — intentionally NOT a sidebar entry).
DASHBOARD_NAV_INDEX = 6

# Sidebar area entries (icon, translation key) in stack order 0..3. Single
# source of truth for _build_sidebar, _retranslate and the collapsed
# icon-only rendering.
NAV_DEFS = [
    ("💻", "modern.nav.devices"),
    ("🔧", "modern.nav.manage"),
    ("🕒", "modern.nav.schedule"),
    ("📋", "modern.nav.logs"),
]

#: Tray tooltip line per inference dot state (the dot alone cannot say
#: WHICH device it refers to — the tooltip must name it).
TRAY_INFER_TIPS = {
    "active": "tray.infer.active",
    "idle": "tray.infer.idle",
    "warn": "tray.infer.warn",
    "warn_key": "tray.infer.warn_key",
    "blocked": "tray.infer.blocked",
    "not_started": "tray.infer.not_started",
}





class ModernMainWindow(QMainWindow):
    """Sidebar control-center window (modern layout)."""

    def __init__(self, config_manager: ConfigManager, dark_mode: bool = True) -> None:
        super().__init__()
        self.config: Any = config_manager
        self.dark_mode = dark_mode
        self._tokens = DARK if dark_mode else LIGHT

        self.setWindowTitle(Translations.tr("app.name"))
        # Use the modern logo in the taskbar (WM_SETICON uses the window icon,
        # not the app icon, so this must be set on the window itself).
        # Linux packages ship only PNGs, hence the .png fallback before .ico.
        icon_path = get_resource_path("icon_modern.ico")
        if not os.path.exists(icon_path):
            icon_path = get_resource_path("icon_modern.png")
        if not os.path.exists(icon_path):
            icon_path = get_resource_path("icon.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        self.resize(1180, 740)
        # Restore the last window rect (ui.window_geometry) when it still
        # intersects an attached screen; otherwise keep the default size.
        self._restore_window_geometry()

        # Scheduler engine (wake/shutdown for fired schedule entries)
        self.engine: WOLEngine = WOLEngine(self.config)

        # Sidebar collapse/resize state (persisted under ui.sidebar_*).
        self._sidebar_collapsed: bool = self.config.get_sidebar_collapsed()
        self._sidebar_last_width: int = self.config.get_sidebar_width()
        self._sidebar_save_timer: QTimer | None = None
        self._sidebar_applying: bool = False
        self._active_nav_btn: QPushButton | None = None

        # Notification area (system tray) state — see _apply_tray_mode.
        # _quitting marks the one real shutdown path so closeEvent stops
        # redirecting closes to the tray.
        self._tray: QSystemTrayIcon | None = None
        self._tray_menu: QMenu | None = None
        self._quitting: bool = False
        # Inference dot on the tray icon: follows the LAST dashboard device
        # (the one the user was looking at when the window was hidden) —
        # never an aggregate over all devices. Polled only while hidden.
        # Restored from the config so a fresh start straight into the tray
        # still reports the device the user cares about.
        self._tray_infer_device: str | None = None
        self._tray_infer_state: str = "none"
        self._tray_infer_timer: QTimer | None = None
        self._tray_base_icon: QIcon | None = None

        self._setup_ui()
        self._apply_sidebar_mode()
        self._select_nav(0)

        # Start the schedule engine (skip in headless mode)
        if not HEADLESS_MODE:
            self.engine.schedule_fired.connect(self._on_schedule_fired)
            self.engine.start_scheduler()

        # A "push" from another PC is merged into THIS user's config.json by
        # the Host Service while the app may be running. Poll the file and
        # adopt its content so the GUI shows the pushed devices — and so the
        # next save() cannot silently write the old list back over them.
        self._config_poll_timer: QTimer | None = None
        if not HEADLESS_MODE:
            self._config_poll_timer = QTimer(self)
            self._config_poll_timer.setInterval(3000)
            self._config_poll_timer.timeout.connect(self._check_external_config_change)
            self._config_poll_timer.start()

        # Honour the "keep running in the notification area" preference
        # (ui.close_to_tray) from the very first start.
        self._apply_tray_mode()

        # macOS: offer the bundled WOL Host Service shortly after the window
        # appeared (once per service version; see _offer_host_service).
        # _hostservice_holder keeps the QThread/worker alive while running.
        self._hostservice_holder: dict[str, Any] = {}
        if (sys.platform == "darwin" and not HEADLESS_MODE
                and getattr(sys, "frozen", False)):
            QTimer.singleShot(1200, self._offer_host_service)

        # Remove the tray icon on EVERY exit path — including the update
        # flow, which leaves via QApplication.exit() without ever calling
        # closeEvent/_quit_application (ghost icon on Windows otherwise).
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._on_about_to_quit)

    # ── UI construction ──────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        central = QWidget()
        central.setObjectName("modernCentral")
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Sidebar and content live in a splitter so the sidebar width is
        # drag-resizable (design_prototype/Sidebar.html).
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setObjectName("modernSplitter")
        self.splitter.setHandleWidth(5)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        root.addWidget(self.splitter)

        self.sidebar = self._build_sidebar()
        self.splitter.addWidget(self.sidebar)

        # Stacked screens
        self.stack = QStackedWidget()
        self.splitter.addWidget(self.stack)
        self.splitter.setCollapsible(0, False)
        self.splitter.setCollapsible(1, False)

        self.devices_view = DevicesView(self.config)
        self.manage_view = ManageView(self.config)
        self.schedule_view = ScheduleView(self.config)
        self.logs_view = LogsView(self.config)
        self.settings_view = SettingsView(self.config)
        self.settings_view.settings_saved.connect(self._on_settings_saved)
        self.update_view = UpdateView(self.config)
        self.dashboard_view = DeviceDashboardView(self.config)
        self.stack.addWidget(self.devices_view)   # index 0
        self.stack.addWidget(self.manage_view)    # index 1
        self.stack.addWidget(self.schedule_view)  # index 2
        self.stack.addWidget(self.logs_view)      # index 3
        self.stack.addWidget(self.settings_view)  # index 4
        self.stack.addWidget(self.update_view)    # index 5
        self.stack.addWidget(self.dashboard_view)  # index 6 (no sidebar entry)

        # Keep the device lists of both areas in sync
        self.manage_view.devices_changed.connect(self._on_devices_changed)
        self.devices_view.devices_changed.connect(self._on_devices_changed)
        # A reachability check finished on the Verwalten screen: re-derive the
        # bolts so a port that is up on the host but blocked for this PC shows
        # its red struck-through badge right away.
        self.manage_view.inference_check_changed.connect(
            self.devices_view.refresh_inference)

        # Dashboard: opened from the 📊 tile, returns to the devices screen
        self.devices_view.dashboard_requested.connect(self.open_device_dashboard)
        self.dashboard_view.back_requested.connect(lambda: self._select_nav(0))
        # Prev/next device arrows (analog to the mobile swipe gesture): the
        # stack stays on the dashboard, only the polled device changes.
        self.dashboard_view.prev_requested.connect(
            lambda: self._step_dashboard_device(-1))
        self.dashboard_view.next_requested.connect(
            lambda: self._step_dashboard_device(1))
        # Prev/next skips devices whose last ping said "offline".
        self.devices_view.statuses_refreshed.connect(
            self.dashboard_view.set_nav_statuses)
        # Inference dot on the tray icon (always the local machine).
        self.devices_view.inference_state_changed.connect(
            self._on_tray_inference_state)

        # Sidebar resize/collapse wiring (after the widgets exist).
        self._sidebar_save_timer = QTimer(self)
        self._sidebar_save_timer.setSingleShot(True)
        self._sidebar_save_timer.timeout.connect(self._save_sidebar_state)
        self.splitter.splitterMoved.connect(self._on_splitter_moved)
        # Double-click the drag handle toggles the sidebar (like the
        # prototype's resizer dblclick).
        self.splitter.handle(1).installEventFilter(self)
        shortcut = QShortcut(QKeySequence("Ctrl+B"), self)
        shortcut.activated.connect(self._toggle_sidebar)

    def eventFilter(self, obj, event) -> bool:
        # Toggle on double-click of the splitter handle.
        if (obj is self.splitter.handle(1)
                and event.type() == QEvent.Type.MouseButtonDblClick):
            self._toggle_sidebar()
            return True
        return super().eventFilter(obj, event)

    def _on_devices_changed(self) -> None:
        """A device was added/edited/removed in either area — refresh both."""
        self.devices_view.refresh_devices()
        self.devices_view.refresh_statuses()
        self.manage_view._refresh_device_list()
        # Keep an open dashboard's header in sync with edits
        self.dashboard_view.refresh_device_header()
        # New/removed devices change the prev/next sequence as well.
        self.dashboard_view.set_nav_statuses(self.devices_view.device_statuses())

    def _check_external_config_change(self) -> None:
        """Adopt config.json when the Host Service changed it (push from a peer).

        Without this the running app would keep its stale device list and the
        next save() would overwrite the pushed entries — the push appeared to
        "only work" while the target's app was closed.
        """
        if not self.config.reload_if_changed():
            return
        # The device list (and everything else) now mirrors the file — the
        # existing sync path refreshes devices, manage and dashboard views.
        self._on_devices_changed()
        try:
            self.config.add_log("HOST-SERVICE", "CONFIG", "INFO",
                                Translations.tr("log.config_reloaded"))
        except Exception:
            pass

    def open_device_dashboard(self, device_id: str) -> None:
        """Show the per-device dashboard (stack switch, no sidebar entry)."""
        self.dashboard_view.set_device(device_id)
        # Fresh offline knowledge for prev/next (skips offline neighbours);
        # ongoing ping results arrive via statuses_refreshed.
        self.dashboard_view.set_nav_statuses(self.devices_view.device_statuses())
        self.stack.setCurrentIndex(DASHBOARD_NAV_INDEX)
        self._clear_nav_check()

    def _step_dashboard_device(self, direction: int) -> None:
        """Switch the open dashboard to the previous/next device."""
        neighbour = self.dashboard_view.neighbour_device_id(direction)
        if neighbour is not None:
            self.dashboard_view.set_device(neighbour)

    def _clear_nav_check(self) -> None:
        """Uncheck every nav button (dashboard screen has no nav entry)."""
        for btn in self.nav_buttons:
            btn.setChecked(False)
        self.settings_btn.setChecked(False)
        self.about_btn.setChecked(False)
        # No active entry → the next icon click navigates, never toggles.
        self._active_nav_btn = None

    def _build_sidebar(self) -> QWidget:
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(12, 20, 12, 16)
        layout.setSpacing(4)

        # Logo — the app icon doubles as the collapse toggle (v4: no arrow).
        logo_row = QHBoxLayout()
        logo_row.setSpacing(12)
        self.logo_mark = QToolButton()
        self.logo_mark.setObjectName("logoMark")
        self.logo_mark.setFixedSize(40, 40)
        self.logo_mark.setCursor(Qt.CursorShape.PointingHandCursor)
        self.logo_mark.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        _pix = app_icon_pixmap(40)
        if _pix is not None:
            self.logo_mark.setIcon(QIcon(_pix))
            self.logo_mark.setIconSize(QSize(40, 40))
        self.logo_mark.clicked.connect(self._toggle_sidebar)
        self.logo_text = QLabel(Translations.tr("app.name.short"))
        self.logo_text.setObjectName("logoText")
        logo_row.addWidget(self.logo_mark)
        logo_row.addWidget(self.logo_text)
        logo_row.addStretch()
        layout.addLayout(logo_row)
        layout.addSpacing(18)

        # Area section
        self.lbl_areas = QLabel(Translations.tr("modern.nav.areas").upper())
        self.lbl_areas.setObjectName("sectionLabel")
        layout.addWidget(self.lbl_areas)

        self.nav_buttons: list[QPushButton] = []
        for idx, (icon, key) in enumerate(NAV_DEFS):
            btn = QPushButton(nav_text(icon, key))
            btn.setObjectName("navItem")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(Translations.tr(key).replace("&", ""))
            btn.clicked.connect(lambda _c=False, i=idx, b=btn: self._select_nav(i, b))
            self.nav_buttons.append(btn)
            layout.addWidget(btn)

        layout.addStretch()

        # Application section
        sep = QFrame()
        sep.setObjectName("navSeparator")
        sep.setFixedHeight(1)
        layout.addWidget(sep)
        self.lbl_app = QLabel(Translations.tr("modern.nav.application").upper())
        self.lbl_app.setObjectName("sectionLabel")
        layout.addWidget(self.lbl_app)

        self.settings_btn = self._nav_action(
            "⚙", "menu.tools.settings", lambda: None)
        self.settings_btn.setCheckable(True)
        self.settings_btn.clicked.connect(
            lambda _c=False, b=self.settings_btn: self._select_nav(SETTINGS_NAV_INDEX, b))
        # The native update/about screen is opened via "Über"; the update
        # check itself is the primary button on that screen.
        self.about_btn = self._nav_action(
            "\u2139\ufe0f", "menu.help.about", lambda: None)
        self.about_btn.setCheckable(True)
        self.about_btn.clicked.connect(
            lambda _c=False, b=self.about_btn: self._select_nav(UPDATE_NAV_INDEX, b))
        self.quit_btn = self._nav_action("⏻", "menu.file.exit", self._confirm_quit)
        layout.addWidget(self.settings_btn)
        layout.addWidget(self.about_btn)
        layout.addWidget(self.quit_btn)
        return sidebar

    def _nav_action(self, icon: str, text_key: str, handler) -> QPushButton:
        btn = QPushButton(nav_text(icon, text_key))
        btn.setObjectName("navItem")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip(Translations.tr(text_key).replace("&", ""))
        btn.clicked.connect(handler)
        return btn

    # ── Sidebar collapse / resize ────────────────────────────────────────

    def _toggle_sidebar(self) -> None:
        """Switch between expanded (icon + label) and icon-only sidebar."""
        if not self._sidebar_collapsed:
            # Remember the intentional width before collapsing.
            current = self.splitter.sizes()[0] if len(self.splitter.sizes()) else 0
            if current >= SIDEBAR_WIDTH_MIN:
                self._sidebar_last_width = min(current, SIDEBAR_WIDTH_MAX)
        self._sidebar_collapsed = not self._sidebar_collapsed
        self._apply_sidebar_mode()
        self._save_sidebar_state()

    def _apply_sidebar_mode(self) -> None:
        """Push the collapsed state onto splitter, widgets and QSS."""
        collapsed = self._sidebar_collapsed
        if collapsed:
            self.sidebar.setMinimumWidth(SIDEBAR_COLLAPSED_WIDTH)
            self.sidebar.setMaximumWidth(SIDEBAR_COLLAPSED_WIDTH)
        else:
            # The minimum is the snap threshold so the user can drag into
            # the collapse zone; widths below SIDEBAR_WIDTH_MIN bounce back
            # (see _on_splitter_moved, mirrors the prototype).
            self.sidebar.setMinimumWidth(SIDEBAR_SNAP_WIDTH)
            self.sidebar.setMaximumWidth(SIDEBAR_WIDTH_MAX)

        # Labels vanish in icon-only mode (hide() instead of QSS width:0 —
        # hidden widgets with QSS padding keep stale layout gaps).
        self.logo_text.setVisible(not collapsed)
        self.lbl_areas.setVisible(not collapsed)
        self.lbl_app.setVisible(not collapsed)

        footer_defs = [
            (self.settings_btn, "⚙", "menu.tools.settings"),
            (self.about_btn, "\u2139\ufe0f", "menu.help.about"),
            (self.quit_btn, "⏻", "menu.file.exit"),
        ]
        for btn, (icon, key) in zip(
                self.nav_buttons, NAV_DEFS, strict=True):
            self._set_nav_button_text(btn, icon, key)
        for btn, icon, key in footer_defs:
            self._set_nav_button_text(btn, icon, key)

        total = sum(self.splitter.sizes()) or self.width()
        width = (SIDEBAR_COLLAPSED_WIDTH if collapsed
                 else min(max(self._sidebar_last_width, SIDEBAR_WIDTH_MIN),
                          SIDEBAR_WIDTH_MAX))
        self._sidebar_applying = True
        self.splitter.setSizes([width, max(total - width, 100)])
        self._sidebar_applying = False
        self.logo_mark.setToolTip(Translations.tr(
            "modern.nav.expand" if collapsed else "modern.nav.collapse"))

    def _set_nav_button_text(self, btn: QPushButton, icon: str, key: str) -> None:
        """Icon-only while collapsed, icon + label while expanded."""
        btn.setText(icon if self._sidebar_collapsed else nav_text(icon, key))
        btn.setProperty("collapsed", "true" if self._sidebar_collapsed else None)
        style = btn.style()
        style.unpolish(btn)
        style.polish(btn)

    def _on_splitter_moved(self, pos: int, index: int) -> None:
        """Track drag width, snap shut below the threshold, persist width."""
        if self._sidebar_save_timer is None or self._sidebar_applying:
            return  # signal fired during __init__ or a programmatic resize
        if self._sidebar_collapsed:
            return  # fixed-width while collapsed; re-expand via click
        width = self.splitter.sizes()[0]
        if width <= SIDEBAR_SNAP_WIDTH:
            # Snap: collapse instead of letting the sidebar shrink further.
            self._sidebar_collapsed = True
            self._apply_sidebar_mode()
            self._save_sidebar_state()
            return
        if width < SIDEBAR_WIDTH_MIN:
            # Between snap threshold and minimum: bounce back to the minimum
            # (the prototype clamps the same way).
            self._sidebar_applying = True
            total = sum(self.splitter.sizes()) or self.width()
            self.splitter.setSizes([SIDEBAR_WIDTH_MIN, max(total - SIDEBAR_WIDTH_MIN, 100)])
            self._sidebar_applying = False
            return
        self._sidebar_last_width = min(width, SIDEBAR_WIDTH_MAX)
        self._sidebar_save_timer.start(400)

    def _save_sidebar_state(self) -> None:
        """Persist sidebar width + collapsed flag (debounced via the timer)."""
        try:
            self.config.set_sidebar_width(self._sidebar_last_width)
            self.config.set_sidebar_collapsed(self._sidebar_collapsed)
        except OSError:
            pass  # non-fatal: sidebar cosmetics only

    # ── Window geometry persistence ──────────────────────────────────────

    def _restore_window_geometry(self) -> None:
        """Apply the saved window rect if it is still on a connected screen."""
        try:
            rect = self.config.get_window_geometry()
        except OSError:
            return
        if not rect:
            return
        x, y, w, h = rect
        candidate = QRect(x, y, w, h)
        app = QApplication.instance()
        screens = app.screens() if app is not None else []
        # Guard against unplugged monitors: only restore when the saved rect
        # overlaps one of the available geometries.
        if any(g.availableGeometry().intersects(candidate) for g in screens):
            self.setGeometry(candidate)

    def _save_window_geometry(self) -> None:
        """Persist the normal (non-maximized) window rect on close."""
        # normalGeometry() keeps the restored size while the window is
        # maximized, so a maximized session does not lock the next start to
        # the maximized state.
        rect = self.normalGeometry()
        try:
            self.config.set_window_geometry(
                rect.x(), rect.y(), rect.width(), rect.height())
        except OSError:
            pass  # non-fatal: window cosmetics only

    # ── Navigation ───────────────────────────────────────────────────────

    def _select_nav(self, index: int, trigger: QPushButton | None = None) -> None:
        # v4 UX: clicking the already-active entry toggles the sidebar
        # instead of re-selecting the screen (footer entries included;
        # "Beenden" is not checkable and never routes here). Qt flips
        # isChecked() before emitting clicked, so restore the highlight.
        if trigger is not None and trigger is self._active_nav_btn:
            trigger.setChecked(True)
            self._toggle_sidebar()
            return
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self.nav_buttons):
            btn.setChecked(i == index)
        # The footer entries (settings / about) participate in the same
        # exclusive checked state as the area buttons.
        self.settings_btn.setChecked(trigger is self.settings_btn)
        self.about_btn.setChecked(trigger is self.about_btn)
        if trigger is not None:
            self._active_nav_btn = trigger
        elif index < len(self.nav_buttons):
            self._active_nav_btn = self.nav_buttons[index]

    # ── Application actions (shared dialogs) ─────────────────────────────

    def _confirm_quit(self) -> None:
        """Ask for confirmation before closing the window (modern layout).

        Reuses the modern shutdown-confirm dialog with quit-specific texts;
        the application name is substituted into the ``{app}`` placeholder.
        Always shown — even with WOL_HEADLESS set — because a stray
        environment variable in the user's shell must not silently disable
        the confirmation (automated tests call ``close()`` directly and
        never route through here).

        With "keep running in the notification area" enabled the dialog
        gains a third button (Ja / Minimieren / Nein); without a usable
        tray it stays a plain Ja / Nein question.
        """
        dialog = ModernShutdownConfirmDialog(
            "",
            self,
            title_key="modern.quit_confirm.title",
            message_key="modern.quit_confirm.message",
            yes_key="modern.quit_confirm.yes",
            no_key="modern.quit_confirm.no",
            min_key=("modern.quit_confirm.minimize"
                     if self._close_to_tray_active() else None),
            message_kwargs={"app": Translations.tr("app.name")},
        )
        result = dialog.exec()
        if result == QDialog.DialogCode.Accepted:
            self._quit_application()
        elif result == MINIMIZE_RESULT_CODE:
            self._hide_to_tray()

    def _on_settings_saved(self) -> None:
        """React to a save/reset on the native settings screen.

        Re-apply the modern theme (the display mode may have changed) and
        refresh every screen (the language may have changed).
        """
        from wol_app.theme import _system_uses_dark

        display_mode = self.config.config.get("ui", {}).get("display_mode", "auto")
        self.dark_mode = display_mode == "dark" or (
            display_mode == "auto" and _system_uses_dark()
        )
        self._tokens = DARK if self.dark_mode else LIGHT
        app = QApplication.instance()
        if app is not None:
            apply_modern_theme(app, self.dark_mode)
        # The "keep running in the notification area" toggle may have
        # changed — apply it live, no restart required.
        self._apply_tray_mode()
        self._retranslate()

    def _on_schedule_fired(self, device_id: str, action: str) -> None:
        """Dispatch a fired schedule entry (wake / shutdown).

        Dispatches a fired schedule entry (wake / shutdown) through
        :func:`wol_app.schedule_runner.dispatch_schedule_action`.
        """
        dispatch_schedule_action(
            self.config, self.engine, device_id, action,
            lambda msg, _ms: None,  # no status bar in the modern layout
        )

    # ── Notification area (system tray) ──────────────────────────────────

    @staticmethod
    def _tray_supported() -> bool:
        """Whether a system tray can be offered in this environment.

        False in headless/offscreen runs and on desktops without a tray
        host — hiding the window there would make it unreachable.
        """
        if HEADLESS_MODE:
            return False
        return QSystemTrayIcon.isSystemTrayAvailable()

    def _close_to_tray_active(self) -> bool:
        """Effective tray preference: setting AND a usable tray."""
        return self.config.get_close_to_tray() and self._tray_supported()

    def _apply_tray_mode(self) -> None:
        """Sync tray icon and quit-on-last-window behaviour with the setting.

        Called at startup and after every settings save. With tray mode on,
        a closed window must NOT end the application, so Qt's default
        ``quitOnLastWindowClosed`` is switched off (and back on otherwise —
        otherwise ``close()`` alone would no longer quit).
        """
        app = QApplication.instance()
        if app is not None:
            app.setQuitOnLastWindowClosed(not self._close_to_tray_active())
        if self._close_to_tray_active():
            self._ensure_tray()
        elif self._tray is not None:
            self._tray.hide()
            self._tray = None
            self._tray_menu = None
            self._stop_tray_inference_poll()

    def _ensure_tray(self) -> QSystemTrayIcon | None:
        """Create the tray icon lazily (visible only while the window hides)."""
        if self._tray is not None:
            return self._tray
        icon = self.windowIcon()
        if icon.isNull():
            pixmap = app_icon_pixmap(64)
            if pixmap is not None and not pixmap.isNull():
                icon = QIcon(pixmap)
        if icon.isNull():
            icon_path = get_resource_path("icon.ico")
            if os.path.exists(icon_path):
                icon = QIcon(icon_path)
        if icon.isNull():
            return None  # no usable icon at all — keep window-close behaviour
        self._tray_base_icon = icon
        tray = QSystemTrayIcon(self._tray_infer_icon(), self)
        self._tray_menu = QMenu(self)
        open_action = self._tray_menu.addAction(
            Translations.tr("tray.menu.open"))
        open_action.triggered.connect(self._show_from_tray)
        quit_action = self._tray_menu.addAction(
            Translations.tr("tray.menu.quit"))
        quit_action.triggered.connect(self._quit_application)
        tray.setContextMenu(self._tray_menu)
        tray.setToolTip(self._tray_tooltip())
        tray.activated.connect(self._on_tray_activated)
        self._tray = tray
        return tray

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        """Double-click / single-click on the tray icon restores the window."""
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self._show_from_tray()

    # ── Inference dot on the tray icon (always the local machine) ─────

    def _start_tray_inference_poll(self) -> None:
        """Sweep only the local device while the window is hidden.

        The tray dot reports the machine this app runs on — resolved with
        the same "(ich)" detection as the device cards
        (``DevicesView.local_inference_target_id()``), so opening a
        dashboard never moves the dot's subject. No local watched device
        means no dot and no timer.
        """
        device_id = self.devices_view.local_inference_target_id()
        if device_id is None:
            return
        self._tray_infer_device = device_id
        interval = max(1000, self.config.get_inference_interval_ms())
        if self._tray_infer_timer is None:
            self._tray_infer_timer = QTimer(self)
            self._tray_infer_timer.timeout.connect(
                self._tick_tray_inference_poll)
        self._tray_infer_timer.setInterval(interval)
        # Show the last known verdict right away, then fetch a fresh one.
        self._tray_infer_state = (
            self.devices_view.inference_state_for(device_id) or "none")
        self._apply_tray_infer_icon()
        self.devices_view.refresh_inference_single(device_id)
        self._tray_infer_timer.start()

    def _tick_tray_inference_poll(self) -> None:
        """Timer tick: re-resolve the local device, then sweep it.

        Re-resolving keeps the dot honest when devices are edited while
        the window is hidden (IP change, watch toggled).
        """
        device_id = self.devices_view.local_inference_target_id()
        if device_id != self._tray_infer_device:
            self._tray_infer_device = device_id
            self._tray_infer_state = (
                self.devices_view.inference_state_for(device_id)
                if device_id else None) or "none"
            self._apply_tray_infer_icon()
        if device_id is not None:
            self.devices_view.refresh_inference_single(device_id)

    def _stop_tray_inference_poll(self) -> None:
        if self._tray_infer_timer is not None:
            self._tray_infer_timer.stop()

    def _on_tray_inference_state(self, device_id: str, state: str) -> None:
        """Devices-view sweep verdict — repaint the dot if it is ours."""
        if device_id != self._tray_infer_device or self._tray is None:
            return
        if state == self._tray_infer_state:
            return
        self._tray_infer_state = state
        if self._tray.isVisible():
            self._apply_tray_infer_icon()

    def _tray_infer_icon(self) -> QIcon:
        """App icon plus the inference dot of the tracked device."""
        base = self._tray_base_icon
        if base is None:
            return QIcon()
        if self._tray_infer_state in ("none", "hidden"):
            return base
        pix = tray_icon_with_inference(
            base.pixmap(64, 64), self._tray_infer_state)
        return QIcon(pix) if not pix.isNull() else base

    def _apply_tray_infer_icon(self) -> None:
        if self._tray is None:
            return
        self._tray.setIcon(self._tray_infer_icon())
        self._tray.setToolTip(self._tray_tooltip())

    def _tray_tooltip(self) -> str:
        """Tray tooltip: base line plus the inference line (names the device).

        The dot alone cannot say WHICH device it refers to, so the tooltip
        must name it — otherwise a grey dot reads as "nothing runs anywhere".
        """
        base = Translations.tr("tray.tooltip", app=Translations.tr("app.name"))
        key = TRAY_INFER_TIPS.get(self._tray_infer_state)
        if key is None or self._tray_infer_device is None:
            return base
        device = self.config.get_device_by_id(self._tray_infer_device) or {}
        name = device.get("name", "") or self._tray_infer_device
        return base + "\n" + Translations.tr(key, device=name)

    def _on_about_to_quit(self) -> None:
        """Hide the tray icon when the process ends, however it ends."""
        if self._tray is not None:
            self._tray.hide()

    def bring_to_front(self) -> int | None:
        """Restore and focus the window (single-instance raise request).

        ``activateWindow()`` alone fails while the process is backgrounded
        (Windows foreground lock — only the taskbar button flashes; macOS
        keeps the window miniaturised in the Dock), so the platform
        force-foreground helper is applied as well. The native window
        handle is returned to the guard, which forwards it to the
        (user-launched) secondary instance — that process still holds the
        foreground right and performs the final raise with it.
        """
        self._show_from_tray()
        force_window_foreground(self)
        try:
            return int(self.winId()) or None
        except Exception:
            return None

    def _show_from_tray(self) -> None:
        """Restore the window from the notification area.

        The tray icon disappears with the restore — while the window is
        visible there is exactly one app symbol (the taskbar button).
        """
        if self._tray is not None:
            self._tray.hide()
        self._stop_tray_inference_poll()
        self.showNormal()
        self.raise_()
        self.activateWindow()

    # ── macOS: bundled WOL Host Service ─────────────────────────────

    def _offer_host_service(self) -> None:
        """Ask once per service version whether to install/update the host
        service bundled in this .app (macOS first-start flow).

        Silent no-op when the payload is absent, the service is current or
        the user already declined this bundled version
        (ui.hostservice_prompted_version).
        """
        if self._hostservice_holder:
            return  # an operation is already in flight
        from wol_app import host_service_installer as hsi

        if not hsi.is_macos() or not getattr(sys, "frozen", False):
            return
        state, payload, _installed = hsi.describe_state()
        if not hsi.should_prompt(
                self.config.get_hostservice_prompted_version(),
                state, payload):
            return
        # Remember the answer up-front: the prompt shows at most once per
        # bundled version, even when the install attempt itself fails.
        self.config.set_hostservice_prompted_version(payload)

        message_key = ("dialog.hostservice.update.message" if state == "update"
                       else "dialog.hostservice.install.message")
        dialog = ModernShutdownConfirmDialog(
            "", self,
            title_key="dialog.hostservice.title",
            message_key=message_key,
            message_kwargs={"version": payload or ""},
            yes_object_name="primaryButton",
            show_icon=False)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self._start_host_service_install()

    def _start_host_service_install(self) -> None:
        """Install/update the bundled service off the UI thread (admin dialog)."""
        from wol_app import host_service_installer as hsi

        texts = {
            "prompt_install": Translations.tr("dialog.hostservice.prompt.install"),
            "prompt_update": Translations.tr("dialog.hostservice.prompt.update"),
        }
        hsi.run_privileged_action(
            "install", texts, self._on_host_service_result,
            self._hostservice_holder)

    def _on_host_service_result(self, outcome: str, message: str) -> None:
        """Report the install/update result (worker thread finished)."""
        if outcome == "cancelled":
            return  # user dismissed the macOS admin dialog: stays silent
        if outcome in ("failed", "no_payload") or message:
            QMessageBox.warning(
                self, Translations.tr("dialog.hostservice.failed.title"),
                Translations.tr("dialog.hostservice.failed.message")
                + "\n\n" + (message or outcome))
            return
        # Success: the worker emits the installed version as `outcome`.
        QMessageBox.information(
            self, Translations.tr("dialog.hostservice.success.title"),
            Translations.tr("dialog.hostservice.success.message",
                            version=outcome))

    def _hide_to_tray(self) -> None:
        """Hide the window to the notification area.

        ``hide()`` deliberately bypasses ``closeEvent``: schedulers and
        workers keep running so planned wake-ups still fire.
        """
        tray = self._ensure_tray()
        if tray is None:
            return
        tray.show()
        self.hide()
        self._start_tray_inference_poll()

    def _quit_application(self) -> None:
        """The one real exit path while tray mode is active."""
        self._quitting = True
        if self._tray is not None:
            self._tray.hide()
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.setQuitOnLastWindowClosed(True)
            app.quit()

    # ── Language / theme ─────────────────────────────────────────────────

    def _retranslate(self) -> None:
        """Refresh all UI text after a language change in the settings dialog."""
        self.setWindowTitle(Translations.tr("app.name"))
        # Section labels (hidden while collapsed — text still refreshed).
        self.lbl_areas.setText(Translations.tr("modern.nav.areas").upper())
        self.lbl_app.setText(Translations.tr("modern.nav.application").upper())
        # Navigation labels: collapse-aware (icon-only must stay icon-only).
        for btn, (icon, key) in zip(self.nav_buttons, NAV_DEFS, strict=True):
            self._set_nav_button_text(btn, icon, key)
            btn.setToolTip(Translations.tr(key).replace("&", ""))
        footer_defs = [
            (self.settings_btn, "⚙", "menu.tools.settings"),
            (self.about_btn, "\u2139\ufe0f", "menu.help.about"),
            (self.quit_btn, "⏻", "menu.file.exit"),
        ]
        for btn, icon, key in footer_defs:
            self._set_nav_button_text(btn, icon, key)
            btn.setToolTip(Translations.tr(key).replace("&", ""))
        self.logo_mark.setToolTip(Translations.tr(
            "modern.nav.expand" if self._sidebar_collapsed
            else "modern.nav.collapse"))

        self.devices_view.retranslate()
        self.manage_view.retranslate()
        self.schedule_view.retranslate()
        self.logs_view.retranslate()
        self.settings_view.retranslate()
        self.update_view.retranslate()
        self.dashboard_view.retranslate()

        # Tray icon tooltip + context menu (only while the tray exists).
        if self._tray is not None and self._tray_menu is not None:
            self._tray.setToolTip(self._tray_tooltip())
            open_action, quit_action = self._tray_menu.actions()
            open_action.setText(Translations.tr("tray.menu.open"))
            quit_action.setText(Translations.tr("tray.menu.quit"))

    # ── Lifecycle ────────────────────────────────────────────────────────

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        # "Keep running in the notification area": the close button hides
        # the window instead of quitting — schedulers keep working. The
        # cleanup below runs only on the real exit (_quitting) or when the
        # feature is off. A hidden window must always be allowed to close
        # (otherwise the app could never quit again without a tray).
        if (not self._quitting and self._close_to_tray_active()
                and self.isVisible() and not self.isMinimized()):
            event.ignore()
            self._hide_to_tray()
            return
        # Flush any pending debounced sidebar width save.
        if self._sidebar_save_timer is not None:
            self._sidebar_save_timer.stop()
        self._save_sidebar_state()
        self._save_window_geometry()
        self.devices_view.cancel_workers()
        self.manage_view.cancel_workers()
        self.dashboard_view.cancel_workers()
        self.update_view.cancel_checks()
        self.engine.stop_scheduler()
        event.accept()


def run_modern_window(config: ConfigManager, dark_mode: bool,
                      guard: Any | None = None) -> NoReturn:
    """Show the modern window on an existing QApplication and enter the loop.

    ``guard`` is the optional :class:`wol_app.single_instance` guard; when
    given, a second launch raises this window instead of starting twice.
    """
    import sys

    from PyQt6.QtWidgets import QApplication

    apply_modern_theme(QApplication.instance(), dark_mode)
    icon_path: str = get_resource_path("icon_modern.ico")
    if not os.path.exists(icon_path):
        icon_path = get_resource_path("icon_modern.png")
    if not os.path.exists(icon_path):
        icon_path = get_resource_path("icon.ico")
    if os.path.exists(icon_path):
        QApplication.instance().setWindowIcon(QIcon(icon_path))
    window = ModernMainWindow(config, dark_mode=dark_mode)
    window.show()
    if guard is not None:
        guard.set_raise_handler(window.bring_to_front)
    # macOS: a second launch does not start a second process (LaunchServices
    # re-activates this one), so the socket RAISE above never fires. Hook the
    # Cocoa reopen event to get the same "raise the running app" behaviour.
    install_macos_reopen_handler(window.bring_to_front)
    sys.exit(QApplication.instance().exec())
