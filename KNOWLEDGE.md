# Wake-on-LAN Manager — Open Knowledge Format (OKF)

| Field               | Value                                                                  |
|---------------------|------------------------------------------------------------------------|
| **title**           | Wake-on-LAN Manager                                                    |
| **version**         | 2.7.4                                                                 |
| **build**           | git commit count (`git rev-list --count HEAD`), shared by all platforms |
| **okf_version**     | 1.0                                                                   |
| **created**         | 2026-07-21                                                            |
| **language**        | en                                                                    |
| **license**         | Proprietary                                                           |
| **platform**        | Windows 10/11 · Ubuntu 22.04+ · macOS 11+ (arm64)                    |
| **runtime**         | Python 3.10+                                                          |
| **author**          | pdchristian                                                           |
| **repository**      | https://github.com/pdchristian/WOL                                     |
| **description**     | A powerful desktop application for managing network devices via Wake-on-LAN magic packets, ICMP ping status monitoring, remote shutdown (SMB and Host Service), and automated scheduling. Ships a single modern "Dark Control Center" sidebar UI (new in 2.0.0) — built with PyQt6 and hardened against CWE-2025 top security risks. |

---

## 1. Project Overview

Wake-on-LAN Manager is a cross-platform desktop GUI application (Windows · Ubuntu · macOS) that enables users to discover, manage, and remotely wake network devices using Wake-on-LAN (WoL) magic packets. The application provides device management with encrypted credential storage, automatic status monitoring via ICMP ping, configurable scheduling for automated wake/shutdown operations, network scanning for device discovery, and an auto-update system integrated with GitHub Releases.

### Key Capabilities
- Send WoL magic packets to individual devices or all enabled devices simultaneously
- Real-time device status monitoring (online/offline/unknown) via ICMP ping
- Remote shutdown of devices via Windows SMB net use / shutdown.exe
- Remote shutdown via the optional **WOL Host Service** (Windows service, JSON over TCP port 8765, Windows credential authentication)
- Automated scheduling (cron-like, per-device with day-of-week selection)
- Network discovery scanning across all local interfaces
- Multi-language support (English, German, French, Spanish)
- Auto-update checking and downloading from GitHub Releases
- Professional installer/uninstaller with Windows registry integration
- **Modern UI ("Dark Control Center", new in 2.0.0):** the single main window (`ModernMainWindow`) with native *Devices / Manage / Schedule / Logs / Settings / About* screens — the former classic window and its layout selection have been removed

### Default Configuration Path
```
%USERPROFILE%\.wol_app\config.json     — main configuration file
%USERPROFILE%\.wol_app\master_key.dat  — DPAPI-protected master encryption key
```

---

## 2. Technical Architecture

### 2.1 Runtime & Framework

| Layer            | Technology                                  |
|------------------|---------------------------------------------|
| Language         | Python 3.10+                                |
| GUI Framework    | PyQt6 >= 6.6.0                              |
| Encryption       | cryptography >= 41.0.0 (AES-256-GCM)        |
| Packaging        | PyInstaller                                 |
| OS               | Windows 10 / 11 · Ubuntu 22.04+ · macOS 11+ (arm64)              |
| Key Protection   | Windows DPAPI (CryptProtectData/UnprotectData via ctypes) |

### 2.2 Module Dependency Graph

```
run.py                            (cross-platform entry point, starts the Modern UI)
 └── wol_app/modern_main_window.py  (ModernMainWindow, run_modern_window)
      ├── wol_app/config.py        (ConfigManager singleton, input validation)
      ├── wol_app/crypto.py        (AES-256-GCM encrypt/decrypt, DPAPI key)
      ├── wol_app/wol_engine.py    (WOLEngine: WoL packets, ping, shutdown, scheduler)
      ├── wol_app/app_core.py      (HEADLESS_MODE, StatusWorker, thread registry)
      ├── wol_app/network_scanner.py  (interface detection, subnet scanning)
      ├── wol_app/os_detect.py     (passive platform fingerprinting: TTL, SMB, OUI, host service)
      ├── wol_app/translations.py  (Translations singleton, i18n)
      ├── wol_app/device_io.py     (device import/export helpers)
      ├── wol_app/scan_worker.py   (ScanWorker — subnet scanning QThread)
      ├── wol_app/schedule_runner.py (dispatch_schedule_action)
      ├── wol_app/shutdown_flow.py (host-service shutdown flow)
      ├── wol_app/remote_desktop.py (Remote Desktop launch)
      ├── wol_app/updater.py       (UpdateChecker, DownloadWorker)
      ├── wol_app/update_dialog.py (UpdateAvailableDialog, _launch_installer_safe)
      │
      │  Modern UI screens ("Dark Control Center", new in 2.0.0) — the only UI,
      │  started unconditionally on Windows, Linux and macOS
      │    ├── wol_app/modern_theme.py    (DARK/LIGHT tokens, apply_modern_theme)
      │    ├── wol_app/views/devices_view.py   (DevicesView — status cards + device list)
      │    ├── wol_app/views/manage_view.py    (ManageView — devices + network scan)
      │    ├── wol_app/views/schedule_view.py  (ScheduleView — schedule rows)
      │    ├── wol_app/views/logs_view.py      (LogsView — event log)
      │    ├── wol_app/views/settings_view.py  (SettingsView — native settings screen)
      │    ├── wol_app/views/update_view.py    (UpdateView — about + update check)
      │    └── wol_app/views/dashboard_view.py (DeviceDashboardView — live metrics + batches)
      │
      │  Shared modern dialogs/widgets
      ├── wol_app/views/device_edit_dialog.py  (ModernDeviceDialog)
      ├── wol_app/shared_password.py  (apply password to same-username devices)
      ├── wol_app/views/schedule_edit_dialog.py (ModernScheduleEditDialog)
      ├── wol_app/widgets/toggle_switch.py     (ToggleSwitch / ToggleWithLabel)
      │
      │  Host-service integration
      ├── wol_app/host_service_client.py  (send_host_command, get_metrics, run_batch — TCP 8765)
      ├── wol_app/metrics_worker.py       (MetricsWorker / BatchWorker — cancellable QThread workers)
      └── wol_app/inference_probe.py      (client-side LAN probe of the watched API ports + verdict vocabulary)

installer.py                    (standalone installer, registry integration)
uninstaller.py                  (standalone uninstaller, data wiping)
build.ps1                       (PowerShell build orchestration script)
```

### 2.3 Application Entry Points

| Entry Point         | Purpose                                          |
|---------------------|--------------------------------------------------|
| `run.py`            | Source development entry point                    |
| `dist/Wake-on-LAN Manager.exe` | Production packaged executable (PyInstaller)   |
| `dist/Wake-on-LAN Manager Installer.exe` | Self-contained Windows installer           |
| `dist/uninstall.exe`  | Clean removal with data wiping                   |

### 2.4 Threading Model

The application uses a QThread-based worker pattern for all background operations:

```
ModernMainWindow (QApplication main thread)
 ├── StatusWorker       → QThread for periodic status refresh (30s interval)
 ├── UpdateChecker      → QThread for GitHub release checking
 ├── DownloadWorker     → QThread for update downloads
 └── ScanWorker         → QThread (in scan_worker) for subnet scanning

DeviceDashboardView (modern UI, stack index 6)
 ├── MetricsWorker      → QThread per poll tick (get_metrics, 5 s socket timeout)
 └── BatchWorker        → QThread per batch run (run_batch, timeout + 5 s)
     Both subclass _CancellableWorker: cancel() closes the in-flight socket
     (sock_sink pattern in host_service_client._request) so the thread exits
     immediately — required to avoid "QThread: Destroyed while thread is
     still running" at window teardown. run() returns silently when cancelled.

DeviceListView (modern UI, devices)
 └── OsDetectWorker     → QThread, one fingerprint sweep per session for the
     devices stored without a platform (≤ 8 parallel probes, results are
     persisted with config.set_device_os before the cards are rebuilt)

Scheduler              → threading.Timer (60s recurrence, re-arms on each check)
```

**Module-level thread registry** (`_active_threads` in `app_core.py`):
All created QThread instances are appended to a module-level list `_active_threads` to prevent premature garbage collection during C-level I/O operations. Threads are removed from the registry on the `finished` signal via a connected callback.

**Thread retirement — never `deleteLater()` a QThread** (`retire_thread()` in `app_core.py`):
Finished workers are *retired* instead of scheduled for deferred deletion. `retire_thread(thread, worker)` parks strong Python references to the QThread and its moved `QObject` in the module list `_retiring`; a 100 ms `QTimer` drops them (worker first, then the thread) once `isFinished()` reports true. The view-side helper `release_finished_thread(owner, attr, thread, worker)` clears the view's attribute only while the very same object is still stored there — the callback of an obsolete sweep must never unset the current one — and then retires the pair.

Why this is a hard rule: `QThread::deleteLater()` posts the deletion into the *finishing thread's own* event queue. Qt executes it inside `QThreadPrivate::finish()` while holding that thread's internal mutex, and sip needs the GIL for the Python part of the destructor. A GUI thread that drops the last reference in the meantime blocks in `~QThread` (`wait(Forever)` in state `Finishing`) with the GIL held — a guaranteed deadlock as soon as a nested event loop (native `DoDragDrop`, modal dialogs) pumps the queued deletion: the window stops reacting, no traceback, no crash dialog (older Qt turned the same mistake into `qFatal` → `0xC0000409`). The same applies to any `QObject` whose thread affinity is the worker thread. `thread.wait(timeout)` remains safe because PyQt6 releases the GIL while waiting, so `cancel_workers()` and the `aboutToQuit` handler still call it. While a batch reorder is in flight (`_batch_reordering`), the metrics poller skips its tick so that no new worker is created inside the drag loop.

**HEADLESS_MODE** environment variable:
When set, disables all background threads (status worker, update checker, scheduler) for test/CI environments.

---

## 3. Security Model

### 3.1 Command Injection Protection (CWE-78)

All subprocess calls throughout the codebase enforce `shell=False`. A unified safe wrapper `_run_subprocess_safe()` is used in `wol_engine.py` and `network_scanner.py`:

```python
def _run_subprocess_safe(cmd, timeout=10, **kwargs):
    """Run subprocess with shell=False enforcement and timeout."""
    result = subprocess.run(
        cmd,
        capture_output=True,
        timeout=timeout,
        check=False,
        encoding="utf-8",
        errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        **kwargs,
    )
    return result
```

Key enforcement points:
- All `subprocess.run()` calls use `shell=False` (default when passing a list)
- Fixed command lists are constructed with validated inputs
- Timeouts range from 1s (ping) to 15s (permission fixes)
- `CREATE_NO_WINDOW` flag suppresses console flash on Windows
- `utils.launch_vnc()` builds `[viewer, "-FullScreen", "1", "ip::port"]` as an argument list (no shell); the viewer is either auto-detected in the TurboVNC install directories / on `PATH` or a user-configured path, and the device password is never part of the command line or a file — it is placed on the clipboard (TurboVNC has no secure hand-over channel like the ACL-protected temp `.rdp` file `mstsc` uses)
- `utils.launch_rustdesk()` builds `[client, "--connect", target]` the same way (`shell=False`, `CREATE_NO_WINDOW` on Windows). `target` is either the device's own RustDesk id or `ip:21118` (Direct IP Access), validated by `utils.validate_rustdesk_id()` against `^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}(?::[0-9]{1,5})?$` plus an explicit 1–65535 port check. RustDesk does have a `--password` switch, but it would put the secret into the process list, so the app deliberately omits it and hands the password over via the clipboard instead

### 3.2 Path Traversal Protection (CWE-73, CWE-22)

Path sanitization is enforced in `config.py`:

```python
def _sanitize_path(path_str: str) -> Path:
    """Normalize and validate a file path."""
    path = Path(path_str).resolve()
    home = Path.home().resolve()
    if not str(path).startswith(str(home)):
        raise ValueError(f"Path outside user home directory: {path}")
    return path
```

Configuration directory creation uses restrictive permissions (`0o700` for directories, `0o600` for files). Custom config paths are validated to remain within the user's home directory.

### 3.3 Password Encryption (CWE-256, CWE-522)

Password storage pipeline:
1. **Input validation**: max 128 chars, no control characters (ord < 32 or > 126)
2. **Encryption**: AES-256-GCM with 12-byte random nonce per encryption
3. **Key protection**: Master key cached at module level, persisted via Windows DPAPI in `~/.wol_app/master_key.dat`
4. **Memory clearing**: `_secure_clear_memory()` zeroes sensitive strings after use
5. **Storage format**: `base64(nonce || tag || ciphertext)`

```
┌──────────────┐     ┌───────────────┐     ┌──────────────┐
│ Plaintext    │ ──► │ AES-256-GCM   │ ──► │ base64 blob  │
│ Password     │     │ (nonce + key) │     │ (stored)     │
└──────────────┘     └───────────────┘     └──────────────┘
                                ▲
                                │ loaded from
                        ┌───────────────┐
                        │ DPAPI blob    │
                        │ (master_key.  │
                        │  dat)         │
                        └───────────────┘
```

### 3.4 Denial of Service Protection (CWE-250, CWE-200)

Defined safety constants in `network_scanner.py`:

| Constant              | Value | Purpose                          |
|-----------------------|-------|----------------------------------|
| MAX_CONCURRENT_THREADS| 16    | Max parallel ping threads        |
| MAX_SCAN_TIMEOUT      | 2s    | Per-host ping timeout            |
| MAX_SUBNET_SIZE       | 256   | Max hosts scanned per subnet     |

Additional protections:
- Log entries capped at 100 by default (`max_logs` config)
- All subprocess calls have timeouts (1s–15s range)
- Network scan progress callbacks are bounded

### 3.5 Input Validation Functions

| Function                | Location      | Constraints                                    |
|-------------------------|---------------|-------------------------------------------------|
| `_validate_ip(ip)`      | wol_engine    | IPv4 regex `^\d{1,3}(\.\d{1,3}){3}$`            |
| `_validate_mac(mac)`    | wol_engine    | Format `XX:XX:XX:XX:XX:XX` or `XX-XX-XX-XX-XX-XX` |
| `_validate_device_name(name)` | config   | Max 64 chars, no control chars, no forbidden chars (/, \, :, *, ?, ", <, >, \|) |
| `_validate_username(u)` | config       | Max 64 chars, no control chars                   |
| `_validate_password(p)` | config       | Max 128 chars, no control chars (ord 32–126)     |
| `_validate_broadcast_ip(ip)` | settings | IPv4 pattern allowing `255` suffix for broadcast |

### 3.6 Secure Information Logging

- Log entries sanitized to remove control characters
- Max 256 characters per log field
- Sensitive data (MAC addresses, full passwords) excluded from log messages
- Log length enforced by `max_logs` configuration (default: 100 entries)

---

## 4. Configuration System

### 4.1 ConfigManager (`config.py`)

Thread-safe singleton-style configuration manager with JSON persistence. Key methods:

| Method                          | Return Type       | Description                                  |
|---------------------------------|-------------------|----------------------------------------------|
| `get_devices()`                 | `list[dict]`      | Returns all configured devices               |
| `get_device_by_id(device_id)`   | `Optional[dict]`  | Lookup device by UUID                        |
| `get_devices_by_username(user, exclude_id=None, case_insensitive=True)` | `list` | Devices sharing a username (shared-password feature) |
| `add_device(name, mac)`         | `Optional[dict]`  | Create device (validates inputs)             |
| `remove_device(device_id)`      | `bool`            | Delete device by ID                          |
| `update_device(device_id, **kw)`| `bool`            | Update device fields with validation         |
| `get_schedules()`               | `list[dict]`      | Returns all configured schedules             |
| `add_schedule(...)`             | `Optional[dict]`  | Create schedule entry                        |
| `remove_schedule(schedule_id)`  | `bool`            | Delete schedule by ID                        |
| `update_schedule(schedule_id, **kw)` | `bool`       | Update schedule fields                       |
| `get_logs()`                    | `list[dict]`      | Returns activity log entries                 |
| `add_log(device, action, status, message)` | `None`  | Append log entry with sanitization           |
| `clear_logs()`                  | `None`            | Clear all log entries                        |
| `save()`                        | `None`            | Encrypt passwords and persist to JSON        |
| `should_check_for_updates()`    | `bool`            | Check interval-based update eligibility      |

### 4.2 Default Configuration Schema

```json
{
  "devices": [],
  "network": {
    "broadcast_ip": "255.255.255.255",
    "broadcast_port": 9
  },
  "schedules": [],
  "logs": [],
  "max_logs": 100,
  "ui": {
    "device_sort_column": 0,
    "device_sort_order": "ascending",
    "language": "en",
    "remote_desktop_resolution": "1920x1080",
    "display_mode": "auto",
    "devices_view_mode": "grid",
    "devices_sort_key": "name",
    "dashboard_interval_ms": 3000
  },
  "updates": {
    "auto_check_enabled": true,
    "check_interval_hours": 24,
    "last_check_timestamp": null
  },
  "remote": {
    "protocol_by_os": {
      "windows": "rdp",
      "macos": "rustdesk",
      "linux": "vnc"
    },
    "protocol_user_set": false,
    "vnc_viewer_path": "",
    "vnc_port": 5900,
    "rustdesk_path": "",
    "rustdesk_direct_port": 21118
  }
}
```

> **Remote access routing:** the `remote` section decides which client the Remote buttons open. `remote.protocol_by_os` maps the platform stored on a device (`os` key, normalised via `utils.normalize_os`) to `rdp` (`mstsc`), `vnc` (TurboVNC) or `rustdesk` (RustDesk); an unknown platform — `os` missing or `"unknown"` — always falls back to `rdp`, the historical behaviour. `remote.vnc_viewer_path` overrides auto-detection (`""` = `utils.find_vnc_viewer()`), `remote.vnc_port` is the TCP port (default 5900, clamped 1–65535); the same pattern applies to `remote.rustdesk_path` (`""` = `utils.find_rustdesk_client()`, which looks in the RustDesk install directories, `/Applications/RustDesk.app/Contents/MacOS/RustDesk` and on `PATH`) and `remote.rustdesk_direct_port` (default `DEFAULT_RUSTDESK_DIRECT_PORT = 21118`, clamped 1–65535, the port RustDesk's *Direct IP Access* answers on). Accessors: `ConfigManager.get_remote_protocol(os_id)` / `set_remote_protocol()` / `get_vnc_viewer_path()` / `set_vnc_viewer_path()` / `get_vnc_port()` / `set_vnc_port()` / `get_rustdesk_path()` / `set_rustdesk_path()` / `get_rustdesk_direct_port()` / `set_rustdesk_direct_port()`; invalid stored values fall back to the per-platform default. The section is materialised by the deep-merge in `_load()`, so old config files need no migration.
>
> **macOS default switched to RustDesk (one-time migration):** TurboVNC proved far too slow against Mac targets, so `DEFAULT_REMOTE_PROTOCOL_BY_OS` now maps `macos → rustdesk`. A config that already persisted `macos: "vnc"` would otherwise keep it forever, so `ConfigManager._apply_rustdesk_default()` (called from `__init__`) flips a stored `vnc` to `rustdesk` **once** — but only while `remote.protocol_user_set` is falsy. Any explicit choice (`set_remote_protocol()`, which sets that flag) survives the upgrade, and the flag plus the new value are saved in the same pass.
>
> **RustDesk addressing:** `utils.build_rustdesk_target(peer_id, ip, direct_port)` prefers the device's own RustDesk id and otherwise builds `ip:port`. RustDesk is launched as `rustdesk --connect <target>`; a running instance receives the request through its own IPC (URI scheme on macOS, `WM_USER+2` on Windows, D-Bus on Linux) instead of starting a second process. There is no CLI flag for the display mode — RustDesk remembers it per peer — so `_start_rustdesk()` deliberately ignores the tile's fullscreen flag.

> **Display mode & device view (new in 2.0.0):**
> - `ui.display_mode` — `"auto"` / `"light"` / `"dark"`; respected by the Modern UI (defaults to `"auto"` when absent).
> - `ui.devices_view_mode` — `"grid"` (Kachelansicht) or `"list"` (Geräteliste) on the modern Devices screen; toggled via the toolbar icon, persisted by `ConfigManager.set_devices_view_mode()`.
> - `ui.devices_sort_key` — `"name"` / `"ip"` / `"status"` sort order of the modern Devices screen (status ranks Online → Offline → Unknown); persisted by `ConfigManager.set_devices_sort_key()`. The former `"mac"` value is no longer offered and is mapped back to `"name"` on read.
> - `ui.dashboard_interval_ms` — polling interval of the per-device dashboard (ms, clamped to 2000–60000, default 3000); `ConfigManager.get/set_dashboard_interval_ms()`.
> - `ui.close_to_tray` — closing the window hides it to the system tray (`QSystemTrayIcon`, created lazily by `ModernMainWindow._ensure_tray`) instead of quitting; `app.setQuitOnLastWindowClosed` is flipped by `_apply_tray_mode()`, the real exit path is `_quit_application()` (`_quitting` flag bypasses the `closeEvent` redirect). The quit confirmation gains a *Minimieren* button (`MINIMIZE_RESULT_CODE` from `views/shutdown_confirm_dialog.py`) only while the tray is active; ignored when `HEADLESS_MODE` or `QSystemTrayIcon.isSystemTrayAvailable()` is false. `ConfigManager.get/set_close_to_tray()`, applied live via `settings_saved` → `_apply_tray_mode()`. **Since 2.5.4 the tray icon carries the local machine's inference state** (dot overlay, `modern_theme.tray_icon_with_inference`; polling only while hidden, subject always resolved by `DevicesView.local_inference_target_id()` — the `(ich)` detection via `network_scanner.get_local_ips()`, re-resolved on every tick — see the 2.5.4 changelog row and `DevicesView.inference_state_changed`). **HiDPI traps when drawing that dot:** `QPainter` works in *logical* px while `QIcon.pixmap(64, 64)` returns a physically larger pixmap — on a 150 % display it is 96×96 with `devicePixelRatio() == 1.5`. Geometry taken from `pix.width()/height()` therefore lands the dot outside the canvas: only a corner wedge survives, which users read as a lightning bolt rather than a dot (invisible at ≠100 % scaling, correct at 100 %) — so divide by the ratio. Second trap: with the centre at a fixed 0.8 of the side, the knockout ring hangs over the canvas edge and the dot reads as *cut off* at the corner; `modern_theme.tray_icon_with_inference()` derives the centre from the ring's outer radius instead, so the overlay is always tangent to the edge. **Every state is a filled dot since 2.7.4** (`warn`/`warn_key`/`not_started` lost their hollow amber ring — at a 24 px tray tile a ring collapses into an unreadable blob, colour + tooltip carry the difference). Regression tests: `tests/test_tray_quit.py::test_hidpi_base_places_the_dot_inside_the_icon` and `::test_dot_stays_inside_the_icon`.
> - `ui.allow_multiple_instances` — single-instance lock (default `false` = one process). `wol_app/single_instance.py::ensure_primary_instance(app, config)` is called from the entry point (`run.py::main()`) right after `ConfigManager()`. Key = sha256[:16] of the config path → `QLockFile` `instance-<key>.lock` next to `config.json` plus a `QLocalServer` `WakeOnLAN-<key>`; a second launch sends `RAISE` to the running server (opens/raises the window via `bring_to_front()`) and returns `None` (entry point exits 0). **Raising a minimized window needs the platform helper `utils.force_window_foreground(widget)`** (2.5.1): the running instance is a *background* process, so `showNormal()`/`raise_()`/`activateWindow()` alone leave it behind everything (Windows flashes the taskbar button, macOS keeps the window in the Dock). Windows: `AttachThreadInput` onto the foreground thread + `SetForegroundWindow` (restore only when `IsIconic`, so a maximized window stays maximized). macOS: `winId()` is the `QNSView` → its `window` selector gives the `NSWindow` → `deminiaturize:` + `activateIgnoringOtherApps:` + `NSRunningApplication.activateWithOptions_` (PyObjC via `pyobjc-framework-Cocoa`, `hiddenimports` in the macOS spec; a ctypes `objc_msgSend` fallback covers a plain venv — `objc_getVariable("NSApp")` is not exported, `[NSApplication sharedApplication]` returns Qt's `QNSApplication`). **On macOS the socket `RAISE` is usually never reached at all** (2.5.1): LaunchServices does not start a second process for a running app, it activates the running one and delivers a reopen Apple Event, which Qt's delegate answers without un-miniaturising anything. `utils.install_macos_reopen_handler(callback)` therefore subclasses the class of `NSApp.delegate()` (`QCocoaApplicationDelegate`), overrides `applicationShouldHandleReopen:hasVisibleWindows:` to run `bring_to_front()` and forwards to the superclass via `objc.super` (plain `super()` triggers PyObjC's `ObjCSuperWarning`); installed from `run_modern_window()` regardless of the guard, delegate + callback kept alive in `_macos_reopen_state` because NSApplication holds its delegate weakly, and re-installing only swaps the callback. `open -n`/terminal launches still take the socket path. No-op on X11 (window managers honour `activateWindow()`). **Strict contract:** if the lock is held, the second launch always exits — even when the holder never answers the raise request (the old fail-open path — reclaim the lock and start anyway — was the bug that let two instances coexist with the default setting; it is gone). QLockFile reclaims crashed-process locks inside `tryLock()` (dead PID ⇒ stale), so a failed `tryLock` means the holder is alive. Bypassed entirely when `HEADLESS_MODE` or the setting is on (`_NoopGuard`). Guard is released on `app.aboutToQuit`. `ConfigManager.get/set_allow_multiple_instances()`, toggled in the settings screen, effective on next start. **Self-healing default:** `ConfigManager._ensure_single_instance_key()` writes `ui.allow_multiple_instances: false` into `config.json` on load when the key is absent (first run after install/upgrade), so the effective single-instance default is explicit on disk. **Raise across integrity levels:** an instance started from an elevated installer runs at *high* IL, and the desktop shortcut then starts a *medium* IL process — Windows' NoWriteUp policy denies a read/write open of the high-IL named pipe, so `QLocalSocket.connectToServer()` fails with `UnsupportedSocketOperationError` and the second launch used to log the warning and exit with the window still hidden. The client now falls back to a **read-only** pipe open (`CreateFileW(GENERIC_READ)`, allowed by NoWriteUp) and waits for the `RAISED <hwnd>` the server writes back (`utils.read_local_server_reply()`, Windows only), and `_on_new_connection()` treats *any* accepted connection — including one that never sends bytes — as a raise request. The secondary keeps doing the foreground handoff itself (`set_foreign_window_foreground`) because a high-IL primary may not be allowed to take the foreground on a medium-IL desktop's behalf. Tests: `tests/test_single_instance.py::TestCrossIntegrityRaise`.

### 4.3 Device Schema

```json
{
  "id": "uuid4-string",
  "name": "string (max 64 chars)",
  "mac": "XX:XX:XX:XX:XX:XX",
  "ip": "IPv4 string (optional, max 15 chars)",
  "username": "string (optional, for remote shutdown)",
  "password": "string (optional, AES-256-GCM encrypted at rest)",
  "enabled": true,
  "allow_batch": false,
  "os": "windows|macos|linux (optional, detected platform)",
  "os_confidence": "high|medium|low (optional, how certain the platform read is; estimates are shown with "~")",
  "rustdesk_id": "string (optional, the device's RustDesk peer id)",
  "batches": [
    { "id": "uuid4-string", "name": "string", "script": "cmd/batch text",
      "timeout": 120 }
  ],
  "watch_processes": ["llama-server.exe", "nginx.exe:8080"]
}
```

> **Dashboard fields (protocol v2):** `allow_batch` is the per-device client-side
> opt-in for remote batch execution (the host service has its own independent
> opt-in). `batches` is the per-device batch library (max 50 entries, script
> max 32 000 chars, timeout 5–3600 s, default 120 s) shown in the dashboard
> editor; managed via `ConfigManager.set_device_batches()` /
> `set_device_allow_batch()`. Malformed entries are skipped on read.
> **Watched processes (protocol v3):** `watch_processes` is the per-device list
> of monitored processes (max 8 entries, each ≤ 128 chars; `name.exe` or
> `name.exe:port`) driving the dashboard service chips; managed via
> `ConfigManager.get/set_device_watch_processes()`. It is included in the
> device export/import (`wol_app/device_io.py`, key `watch_processes`) and by
> the Android/iOS bridges; empty lists are omitted from the export and a
> missing key on import keeps the existing list.
> **Platform (protocol v8):** `os` stores the detected platform of a device
> (`windows` / `macos` / `linux`; anything else is normalised to `""` by
> `ConfigManager.normalize_os()` — distro ids such as `ubuntu` or `debian`
> collapse to `linux`) and `os_confidence` how certain that read is
> (`high`/`medium`/`low`; anything else is dropped). Written by the scan
> dialogs and by the automatic backfill in `DevicesView` via
> `ConfigManager.set_device_os(id, os, confidence)`, read with
> `get_device_os()` / `get_device_os_confidence()`. It has no effect on
> wake/shutdown behaviour, but it does decide which Remote-Desktop client the
> Remote buttons launch (see the `remote` section).
> **RustDesk peer id:** `rustdesk_id` is the optional per-device RustDesk id
> (the number shown in the RustDesk window of the target, or a custom alias).
> When it is set, `remote_desktop._start_rustdesk()` connects to that id; when
> it is empty the app addresses the machine through *Direct IP Access* as
> `ip:remote.rustdesk_direct_port` (LAN only, no rendezvous/relay server).
> Values are validated by `utils.validate_rustdesk_id()` — alphanumerics plus
> `_.-`, optional `:port`, ≤ 64 characters before the port, port 1–65535 — and
> an invalid value is dropped rather than truncated
> (`ConfigManager.get_device_rustdesk_id()` / `set_device_rustdesk_id()`,
> edited in both device dialogs).

### 4.4 Schedule Schema

```json
{
  "id": "uuid4-string",
  "device_id": "references device.id",
  "hour": 0,
  "minute": 0,
  "days": ["Mon", "Tue", ...],
  "action": "wake|shutdown",
  "enabled": true
}
```

---

## 5. Core Components

### 5.1 WOLEngine (`wol_engine.py`)

Primary engine for WoL operations, status checking, and scheduling.

**Magic Packet Construction:**
```python
def _create_magic_packet(mac: str) -> bytes:
    """Create a standard WoL magic packet."""
    addr = mac.replace(":", "").replace("-", "")
    byte_addr = bytes.fromhex(addr)
    return b"\xff" * 6 + byte_addr * 16  # 6×FF + 16×MAC = 102 bytes
```

**Key Methods:**

| Method                            | Description                                    |
|-----------------------------------|-------------------------------------------------|
| `send_wake_packet(device_id)`     | Send WoL magic packet with interface detection  |
| `wake_all()`                      | Wake all enabled devices sequentially           |
| `check_device_status(device_id)`  | Ping device, return (status, message) tuple     |
| `check_all_statuses()`            | Check status of all enabled devices             |
| `get_device_status(device_id)`    | Get cached status string                        |
| `remote_shutdown(device_id)`      | Remote shutdown via SMB net use + shutdown.exe  |
| `start_scheduler()`               | Start 60s recurrence scheduler                  |
| `stop_scheduler()`                | Cancel active scheduler timer                   |

**Interface Detection (`find_interface_for_device`):**
Scans all local interfaces via `get_local_interfaces()` and selects the interface whose subnet matches the target device's IP address. Falls back to interface-agnostic broadcast if no match is found.

**Scheduler Signals:**
The engine emits a `schedule_fired(device_id, action)` PyQt signal when a scheduled event triggers. The MainWindow connects this signal to `_on_schedule_fired()` which dispatches the appropriate WoL or shutdown action.

### 5.2 Network Scanner (`network_scanner.py`)

Network discovery module for finding active devices on the local network.

| Function                        | Description                                |
|---------------------------------|--------------------------------------------|
| `get_local_interfaces()`        | Parse ipconfig output for IPv4/netmask pairs|
| `scan_subnet(cidr, timeout, detect_os=True)` | Multi-threaded ping sweep of subnet |
| `scan_network(..., detect_os=)` | Wrapper used by `ScanWorker`, forwards `detect_os` |

**Platform detection (`wol_app/os_detect.py`):** when `detect_os` is enabled,
every responding host is additionally fingerprinted and the result carries
`os` (`windows`/`macos`/`linux`, normalised via `utils.normalize_os()`) plus
`os_confidence` (`high`/`medium`/`low`). `fingerprint_host()` returns
`(os, confidence, source)` and combines, cheapest first:

| Signal | Source | Weight |
|--------|--------|--------|
| `os` from the host service (`status`, protocol ≥ 8, no auth) | TCP 8765 | authoritative → `high` |
| Ping TTL (`128` → Windows, `64` → Linux/macOS) | `ping` output, regex `ttl[:=]\s*(\d+)` | strong |
| Open SMB/CIFS on 445 | TCP probe (0.4 s) | supports Windows, but Samba on Linux/macOS means it never overrides TTL 64 |
| `.local` reverse name (Bonjour) or an Apple product name (`MACBOOKPRO`, `mac-mini`, …) | hostname (`MACOS_NAME_HINTS`) | supports macOS |
| MAC OUI prefix | `OUI_HINTS` table | weak hint only |

macOS and Linux share TTL 64, so they are only separable through the host
service, the `.local` suffix, an Apple product name in the DNS name or the OUI
table. All probes are passive/local
(no privileged sockets, no external tools) and any probe failure is swallowed
— a scan never fails because of platform detection.

**Platform backfill for stored devices (`app_core.OsDetectWorker`):** devices
added by hand or before platform detection existed carry no `os`, which would
leave the platform pill in the modern device views on "Unbekannt" forever.
`DevicesView` therefore runs one fingerprint sweep per session for exactly
those devices: `OsDetectWorker` (a `QThread`, ≤ 8 parallel probes through a
`ThreadPoolExecutor`) selects the enabled devices that have an address but no
stored platform, resolves DNS names to IPv4 first (`os_detect.get_ping_ttl()`
only accepts literal addresses, so a name such as `x15.fritz.box` would
otherwise lose the TTL signal), fingerprints them and emits
`(device_id, os, confidence, source)`. `DevicesView._on_platforms_finished()`
persists the result with `config.set_device_os(id, os, confidence)` and
rebuilds the cards/rows. Each device is probed once per session
(`_os_probed`); the refresh button deliberately clears that memory for the
devices still without a platform, so a machine that was asleep during the
first sweep is retried on demand. In headless mode the sweep is skipped.

**Interface Parsing:**
Handles both English and German `ipconfig` output:
```python
# English:  "IPv4 . . . . . . . . . . . : 192.168.1.10"
# German:   "IPv4-Adresse  . . . . . . . : 192.168.1.10"
```

**Scan Safety:**
- Subnets larger than `/24` (>256 hosts) are capped at 256 targets
- Concurrent threads limited to 16
- Per-host timeout is 2 seconds
- Duplicate IP results are deduplicated across interfaces

### 5.3 Updater (`updater.py`)

GitHub Releases integration for automatic update detection and download.

**Constants:**
```python
GITHUB_RELEASES_URL = "https://api.github.com/repos/pdchristian/WOL/releases/latest"
APP_NAME = "Wake-on-LAN Manager"
INSTALLER_FILENAME = "Wake-on-LAN Manager Installer.exe"
```

| Class/Method              | Description                              |
|---------------------------|------------------------------------------|
| `UpdateChecker`           | QObject worker for background checks     |
| `DownloadWorker`          | QObject worker for file downloads        |
| `_parse_version(version)` | Parse "v1.5.1" → (1, 5, 1) tuple         |
| `check_for_updates_sync()`| Synchronous version check for manual triggers |

**Update Check Flow:**
1. GET `GITHUB_RELEASES_URL` with 2-second timeout
2. Parse JSON response, extract `tag_name` and `body` (release notes)
3. Compare versions via `_parse_version()` tuple comparison
4. Emit `update_available(release_info)` or `no_update_available()` signal

**Download Flow:**
1. Extract download URL from release assets
2. Download to `%TEMP%\{INSTALLER_FILENAME}` via `urllib.request.urlretrieve` with reporthook for progress
3. Signal `download_finished(path)` when complete
4. Launcher calls `_launch_installer_safe()` with UAC elevation via `ShellExecuteW("runas", ...)`

### 5.4 Translations (`translations.py`)

Singleton i18n system with English fallback chain.

**Supported Locales:**

| Code | Language   | File                              |
|------|------------|-----------------------------------|
| en   | English    | `wol_app/locales/en.json`         |
| de   | Deutsch    | `wol_app/locales/de.json`         |
| fr   | Français   | `wol_app/locales/fr.json`         |
| es   | Español    | `wol_app/locales/es.json`         |

**Fallback Chain:**
```
tr("key", **kwargs)
  → look up in active locale JSON
    → NOT FOUND → look up in English (en.json)
      → NOT FOUND → return key string as-is
```

Format placeholders supported via `str.format(**kwargs)`:
```python
Translations.tr("scan.scanning_subnet", ip="192.168.1.0")
# → "Scanning subnet 192.168.1.0..."
```

### 5.5 WOL Host Service Protocol (TCP 8765, JSON lines, protocol v13)

One JSON object per line in, one JSON object per line out. All commands
authenticate first with `validate_credentials(username, password)`
(LogonUserW, interactive profile) unless noted otherwise.

| Command | Request | Response |
|---------|---------|----------|
| `status` | `{"command":"status"}` (no auth) | `{"status":"ok","message":"online","os"}` — `os` added in protocol v8 |
| `shutdown` | `{"command":"shutdown","username","password"}` | `{"status":"ok"\|"error","message"}` |
| `metrics` (v2) | `{"command":"metrics","username","password"}` + optional `"watch"` (v3) and `"api_key"` (v10) | `{"status":"ok","protocol":13,"hostname","os","cpu","cpu_count","ram_used","ram_total","uptime","gpu","vram_used","vram_total","gpu_name"}` — bytes / per-cent, each field `null` when unavailable; with `watch` a `processes` map (v3), per-model `model_metrics` (v5), per-entry `requests_active` (v9) and per-entry `model_states` (v11) |
| `run_batch` (v2) | `{"command":"run_batch","username","password","script","timeout"}` | `{"status":"ok","exit_code","stdout","stderr","duration_ms","truncated"}` or `{"status":"error","message"}` |
| `get_devices` (v12) | `{"command":"get_devices","username","password"}` (+ `ts`/`nonce`) | `{"status":"ok","protocol","hostname","os","count","devices":[publicDevice,…]}` — **public fields only** (see `_public_device`), never `password` / `api_key` / `id`; feeds the *Load from Host* wizard |
| `set_devices` (v13) | `{"command":"set_devices","username","password","devices":[publicDevice,…],"options":{"include_batches":false,"include_platform_watch":true}}` (+ `ts`/`nonce`) | `{"status":"ok","protocol":13,"hostname","os","new","updated","unchanged","invalid","message"}` — merges into the target's `config.json`; errors `no_config` · `config_unreadable` · `config_unwritable` · `no_devices` · `too_many` |

**`os` field (protocol v8):** platform id reported by the service — `windows`
(`wol_host_service.py`), or the `ID=` of `/etc/os-release` (`ubuntu`,
`debian`, …) with `darwin` → `macos` and `linux` as fallback
(`os_id()` in `wol_host_service_linux.py`, cached in `_OS_ID_CACHE`; the
macOS service imports that module as its core). It is present in the
unauthenticated `status` response on purpose, so a scanner can label a host
without credentials; the schemas keep it optional for backwards compatibility
with older services. Client side: `host_service_client.get_host_os()`
(returns `""` for `protocol < 8`).

**`requests_active` field (protocol v9):** how many inference requests a
watched API server is processing *right now* — the clean "a job is running"
signal for the devices-view lightning-bolt badge (unlike the latched
throughput gauges in `model_metrics`). Only present on a port-watched entry
whose `/metrics` is readable; `_fetch_api_activity(port)` sums the llama.cpp
Prometheus gauges `llamacpp:requests_processing` + `llamacpp:requests_deferred`
(true current counts, no latching), falling back to the vLLM pair
`vllm:num_requests_running` + `vllm:num_requests_waiting` when the llama.cpp
names are absent, or for a JSON server (e.g. Strata) maps
`live.queued > 0` / a non-idle `live.state`/`live.phase` / `live.tok_s` > 0 to
`1`, else `0` — all of that lives in `_parse_api_activity(text)`, which both
the plain body and a per-model body go through. Absent when nothing is
readable, so the client hides its badge instead of guessing. Fetched in the
same `_watched_processes` thread pool as the model list (one extra
`GET /metrics`, no model filter).

**Multi-model trap:** a server that hosts several models (llama-swap, a
llama.cpp model router, Strata with more than one model) **refuses the plain
`GET /metrics`** — it answers **400**
`{"error":{"code":400,"message":"model name is missing from the request"}}`
because its metrics are per model. `curl http://host:8080/metrics` shows
exactly that, and it is why a perfectly healthy multi-model llama.cpp sat on
the amber struck-through bolt: only `GET /metrics?model=<name>` answers. Since
the throughput read already fetches that body,
`_fetch_model_metrics_and_activity()` returns **both** the throughput map and
this model's activity count from the *same* request (a second scrape per model
would reset that model's gauge bucket — see the ordering note in
`_watched_processes`), and when the plain probe came back empty the port's
count is `_sum_model_activity()` over its models: idle models add 0, so a
multi-model server finally reports `requests_active: 0` instead of nothing,
and > 0 while a job runs. Two rules keep this safe: only **resident** models
are ever asked (`models` is resident-only since v11), because on llama-swap a
request naming an unloaded model **loads that model** — a metrics poll would
swap the user's server; and the sum only kicks in when the plain probe failed,
so a single-model server keeps its server-wide count. The accumulator is keyed
by **watch entry**, never by port (two entries may name the same port and must
not count each other's scrapes), and a **partial** answer set may only ever
prove „busy": if some model of the port did not answer, an `0` sum would be a
guess about a model that was never read, so the field stays absent.
`inference_probe.probe_endpoint()` does the same on the client side: a
non-200 (but real) HTTP answer on `/metrics` retries
`GET /metrics?model=<name>` with up to `_METRICS_MODEL_ATTEMPTS` resident ids
parsed from the `/v1/models` body it already has
(`resident_models_from_body()`), which turns the stored verdict
`metrics_unreadable` ("reachable · /metrics fehlt") back into `ok`. A port that
never answered `/metrics` at all is not retried — that is a timeout, and each
retry would pay it again.

**`model_states` field (protocol v11):** `{display_name: "loaded"|"sleeping"|"unloaded"}`
for **every** model the watched server lists on `GET /v1/models`, so a model that
was unloaded (llama-swap's `not_loaded`, a llama.cpp router's `no_empty_slots`, …)
stays visible instead of the service showing no model at all. `_model_state_of()`
normalises `status` — object `{"value": …}` or plain string, missing `status`
means resident (the plain single-model llama.cpp route) — and maps everything
that is not `loaded`/`sleeping` to `unloaded`. `models` keeps its v4..v10 meaning
(resident models only), and `model_states` is only sent when it says more than
`models` does, i.e. when at least one listed model is not resident. Client side:
`_model_entries()` (desktop) and `modelEntries()`/`modelHtml()` (Android/iOS)
prefer `model_states`, fall back to `models`, then to the argv-derived `model`;
unloaded ones sort last and render with a dim localized "(entladen)" suffix —
`modern.dashboard.svc.model_unloaded` on the desktop, `dash.model_unloaded` on
mobile, `#svcModelUnloaded` / `.modelOff` in the stylesheets. Throughput
(`model_metrics`) stays resident-only, so an unloaded model has no t/s suffix.

**Content negotiation trap:** `/metrics` bodies are format-negotiated by some
servers — Strata 0.1.40+ answers `Accept: application/json` with its JSON
object but `Accept: text/plain, application/json` (what the host service sends)
with **Prometheus text** under `vllm:`/`strata:` names. A parser that only
knows `llamacpp:` names therefore reads a perfectly healthy server as
"unmeasurable" and shows the struck-through bolt. Both cores now accept the
vLLM activity pair, the `strata:live_prefill_tok_s_mean` / `strata:live_tok_s`
throughputs and the `vllm:prompt_tokens_total` + `vllm:generation_tokens_total`
counters, with the llama.cpp names always taking precedence.

**`api_key` field (protocol v10):** the key an API-key-protected inference
server (llama.cpp `--api-key`, Strata `API_KEY`) expects in
`Authorization: Bearer <key>`. Without it every loopback probe answers 401,
so `requests_active` is absent and the badge stays on the amber "not
measurable" bolt even while inference runs. The desktop app stores it per
device (`"api_key"`, encrypted in `config.json` with an explicit `enc:`
marker — the base64 heuristic in `crypto.is_encrypted()` would misread a long
alphanumeric key as ciphertext and silently drop it) and sends it with each
`metrics` request that carries `watch`. Host side: `_sanitize_api_key()`
drops (never truncates) anything longer than `WATCH_API_KEY_MAX_CHARS` (128)
or outside printable ASCII, because the value ends up in a header — CR/LF
would be header injection. It is threaded through `_http_get_loopback`,
`_fetch_models_and_up`, `_fetch_loaded_models`,
`_fetch_model_metrics_and_activity` (and its `_fetch_model_metrics` wrapper),
`_probe_api_identity` (whose TTL cache is keyed by `(port, api_key)` so a new
key takes effect immediately) and `_fetch_api_activity`. It is **not** the
device login — the service itself still authenticates with
`username`/`password`.

**Device list commands (protocol v12 / v13):** `get_devices` (`_index_devices()` →
`_public_device()`) answers with the configured user's WOL Manager devices, keeping
only public fields — `name`, `mac`, `ip`, `username`, `enabled`, `shutdown_method`,
`rdp_auth_level`, `rustdesk_id`, `os`, `os_confidence`, `watch_processes`, `batches`,
`allow_batch` — and dropping `password`, `api_key` and `id`. `set_devices`
(`apply_devices()`) merges an incoming array into `config.json`: match order
**MAC (normalised via `re.sub(r"[^0-9a-f]", …)`) → IP (lower-cased) → exact name**,
new devices get `str(uuid.uuid4())`, and `_apply_public_entry()` writes name/mac always,
`ip`/`username` only when non-empty, `enabled` always, the optional access fields when
present, with `include_platform_watch` gating `os`/`os_confidence`/`watch_processes` and
`include_batches` gating `batches`/`allow_batch`. Secrets are never taken from the wire,
so a matched entry keeps the target's own password and API key. Nothing is deleted —
devices that only exist on the target survive. `unchanged` is detected by comparing
`json.dumps(..., sort_keys=True)` before and after, the write is atomic
(`config.json.push.tmp` + `os.replace()`), and unrelated config keys are preserved.
A **running WOL Manager on the target adopts the pushed file**: `ConfigManager.reload_if_changed()`
(`wol_app/config.py`) fingerprints `config.json` (`st_mtime_ns` + `st_size`, refreshed on every
load and save) and a 3-second `QTimer` in `ModernMainWindow._check_external_config_change()`
re-reads it, refreshes every view through `_on_devices_changed()` and logs
`log.config_reloaded`. Without that adoption the GUI would keep its in-memory list and its
next `save()` would silently overwrite the push — which made pushes look like they only
worked while the target's app was closed.
Guards: authenticated, `NETWORK_GATE_COMMANDS` (`network_untrusted` on public networks)
and `REPLAY_PROTECTED_COMMANDS` (`ts`/`nonce`); `SET_DEVICES_LIMIT` = 200 entries and
`MAX_REQUEST_BYTES` = 4 194 304 for this command. Both cores (`wol_host_service.py`,
`wol_host_service_linux.py`; macOS imports the Linux core) share the constants, and
`tests/test_protocol_schema.py` asserts the schema's `maxItems` equals them.
Client side: `host_service_client.set_devices()` maps the error names to sentinel
strings, and `PushDevicesDialog` (`wol_app/views/push_devices_dialog.py`) drives the
three-step wizard; the plan itself comes from `plan_merge()` in `wol_app/device_merge.py`
— the same rules the import wizard and *Load from Host* use. Shared secret rule
(`device_merge.py`, applies to all three flows): `password` and `api_key` from the
source are only ever written for **new** devices — `apply_rows()` gates both writes
behind `row.action == ACTION_NEW` — so a matched entry always keeps its own secrets;
`password_note` (`kept` / `imported` / `skipped`) drives the preview labels.

**`metrics` implementation (`wol_host_service.py`):**
- CPU/RAM/uptime via `psutil` (lazy import — the service still starts without it);
  `psutil.cpu_percent` is primed with `interval=0.15` on the first call.
- GPU/VRAM via `nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total,name
  --format=csv,noheader,nounits`; multiple GPUs are aggregated (mean utilisation,
  summed memory); results cached `GPU_CACHE_SECONDS` (1.5 s). No NVIDIA driver,
  timeout, or parse error → all GPU fields `null` ("k/A" in the UI).

**`run_batch` security gating (double opt-in):**
- Host side: disabled by default. Enable per machine with
  `"WOL Host Service.exe" --enable-batch` / `--disable-batch`, persisted in
  `%ProgramData%\WakeOnLAN\WOL Host Service\service.json` (`{"allow_batch": true}`,
  re-read on every request). Requests are rejected with `"disabled"` otherwise.
- Client side: per device `allow_batch` must be checked in the dashboard.
- Execution: script is written to a temp `.cmd` and run as `cmd.exe /d /c`
  (cwd `%TEMP%`, `CREATE_NO_WINDOW`), max 32 000 chars, timeout 5–3600 s
  (default 120 s), combined output truncated at 64 000 chars (`"truncated": true`).
  Output is decoded UTF-8 strict first, then cp850 (console OEM codepage).
- ⚠ Scripts run with the privileges of the service (SYSTEM) — the feature is
  off by default and must stay an explicit admin decision per target machine.

**Client (`host_service_client.py`):** shared `_request()` core (connect →
send line → read line, size-capped: 4 KB request, 16 KB metrics, 128 KB batch,
4 MiB for `set_devices`' device array). `get_metrics()` rejects `protocol < 2`
with "Host service too old for the dashboard". `sock_sink` exposes the connected
socket to the caller so `_CancellableWorker.cancel()` can close it mid-flight.

**Service config file:** `%ProgramData%\WakeOnLAN\WOL Host Service\service.json`
(`_CONFIG_FILE`, guarded by `_CONFIG_LOCK`) — currently only `allow_batch`.

---

## 6. Installer Framework

### 6.1 installer.py

Professional Windows installer with registry-based Add/Remove Programs integration.

**Installer Metadata:**
| Field          | Value                                |
|----------------|--------------------------------------|
| App Name       | "Wake-on-LAN Manager"                |
| Version        | 2.7.4 (from `wol_app.__version__`)   |
| Publisher      | "pdchristian"                        |
| Install Dir    | `%ProgramFiles%\Wake-on-LAN Manager` |
| Registry Key   | `SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\WakeOnLAN` |

**Registry Values Written:**
```
DisplayName     = "Wake-on-LAN Manager"
DisplayVersion  = "2.7.4"
Publisher       = "pdchristian"
InstallLocation = <actual path>
UninstallString = "<path>\uninstall.exe"
ModifyPath      = "<path>\uninstall.exe"
NoModify        = 1
NoRepair        = 1
URLInfoAbout    = "https://github.com/pdchristian/WOL"
EstimatedSize   = <calculated bytes>
```

**Installation Steps:**
1. Admin privilege check via `ctypes.windll.shell32.IsUserAnAdmin()`; re-launch with UAC if needed
2. Detect existing installation and prompt for overwrite or upgrade
3. Copy application and uninstaller to `%ProgramFiles%\Wake-on-LAN Manager`
4. Create Start Menu shortcut (Programs > Wake-on-LAN Manager)
5. Optionally create desktop shortcut
6. Register in Windows Add/Remove Programs
7. Fix permissions on `~/.wol_app/` via `fix_wol_app_permissions()` if needed

**Permission Fix Sequence:**
```powershell
takeown /f "%USERPROFILE%\.wol_app" /r /d y        # Take ownership
icacls "%USERPROFILE%\.wol_app" /reset /t /c /q
# grant the INTERACTIVE desktop user, not the elevated helper's account
icacls "%USERPROFILE%\.wol_app" /grant <DOMAIN\User>:(CI)(OI)F /t
```
Fast-path check `user_has_full_control()` tests current access before running
expensive commands. The target account is resolved by `get_active_user_account()`
(owner of the running `explorer.exe`), because the elevated helper may run under
a *different* admin account ("Run as different administrator").

**App-side ACL hardening (`wol_app.utils.ensure_user_data_dir`):**
`mkdir(mode=0o700)` has no ACL effect on Windows — a new directory only inherits
its parent's DACL. Every creation point of `~/.wol_app` (config dir, log dir,
`master_key.dat` parent, `~/.wol_app/rdp`) therefore goes through
`ensure_user_data_dir()`, which grants the interactive user `(OI)(CI)F` via
`icacls` whenever the process is elevated. If a write still fails with
`PermissionError` (folder left behind by an older elevated start),
`launch_remote_desktop()` calls `_repair_dir_permissions()` — takeown + icacls,
elevated through a single UAC prompt when needed — and retries once.

### 6.2 uninstaller.py

Clean removal with secure data wiping.

**Uninstallation Steps:**
1. Terminate any running instance of the application (`taskkill`)
2. Delete Start Menu shortcut
3. Remove application directory and all contents
4. Securely wipe user data files:
   - `config.json` → overwrite with zeros, then delete
   - `master_key.dat` → overwrite with zeros, then delete
5. Remove `.wol_app` directory if empty
6. Clean up Add/Remove Programs registry key
7. Clean up orphaned registry entries matching "Wake-on-LAN"

**Elevated Process Handling:**
When running under elevation (different user context), the installer resolves the correct user profile via:
```python
username = os.environ.get("USERNAME", "")
user_dir = Path(os.path.expandvars(f"%USERPROFILE%"))
```

---

## 7. UI Components

### 7.1 Modern UI (`modern_main_window.py`, new in 2.0.0)

The application's only main window: a **sidebar-based "Dark Control Center"** layout. `run.py` starts it through `run_modern_window()` on Windows, Linux and macOS — the former classic `MainWindow` and the `ui.layout_mode` setting (including the installer's `UiMode` registry value and the Settings combo box) have been removed.

**`ModernMainWindow` structure:**
- Left **sidebar** (fixed 230 px) with two sections:
  - *Areas*: `Devices` / `Manage` / `Schedule` / `Logs` (exclusive-checked nav buttons)
  - *Application*: `Settings` / `About` / `Quit`
- Right **`QStackedWidget`** with six sidebar screens plus one detail screen:

| Index | Screen            | Module (`views/`)   |
|-------|-------------------|---------------------|
| 0     | Devices           | `devices_view.py`   |
| 1     | Manage            | `manage_view.py`    |
| 2     | Schedule          | `schedule_view.py`  |
| 3     | Logs              | `logs_view.py`      |
| 4     | Settings          | `settings_view.py`  |
| 5     | About / Update    | `update_view.py`    |
| 6     | Device Dashboard  | `dashboard_view.py` |

**Key behaviors:**
- **Dual view** (`DevicesView`): the toolbar toggle (icon top-left, SVG glyphs `#viewListButton` three-lines / `#viewGridButton` four-tiles) switches between
  - **Card grid** — responsive; each card shows a live **status/platform pill** (`widgets/status_pill.py`, see below), the IP plus the **loaded-model line** (`🧠 Modell` — see *Loaded-model line* below; the MAC address is not shown here), Remote-Desktop tiles (fullscreen/window), a 📊 dashboard tile and a primary action button that swaps between *Wake* (offline/unknown) and *Shutdown* (online).
  - **Device list** (`DeviceListRow`) — panel rows with status dot, name, mono "IP · 🧠 Modell", the same **status/platform pill**, and action tiles on the right (🖥️ remote fullscreen / 🪟 remote window / 📊 dashboard / ✏️ edit; double-click also edits), followed by a far-right power icon button (`wakeIconButton`↔`shutdownIconButton`, same wake/shutdown color logic as the card action button).
  Both views share `_statuses` and rebuild via `refresh_devices()`. Auto-refresh every 30 s (`QTimer`), paused when hidden.
 - **Loaded-model line (the MAC is gone from this screen):** the mono block under the name names the model(s) currently loaded on that host — the same values the dashboard chip shows; while nothing is known (offline device, no credentials/watch list, or a host service that reports no model) the block only keeps the IP. The MAC address stays where it is actionable: `ManageView` device rows and scan rows, the device dialog, the dashboard header — and the devices search field still matches it. Helpers live next to `derive_inference_state`: `derive_loaded_models(response)` merges the models of every *ready* watch entry (process running or API port open) in watch order, de-duplicates by name and sorts resident states first; `model_line_text()` renders `🧠 name +N` truncated to `MODEL_LABEL_MAX_CHARS` (32), `model_line_tooltip()` names every model via `modern.devices.model_tip` with the `(entladen)` tag from `dashboard_view._model_tagged_list`. Label/tag building is shared with the dashboard chip through `dashboard_view._model_chip_label()`. `DevicesView` keeps a `_models` cache applied by `_apply_models()` from `_apply_inference_result()` (before the "no verdict" early return, so pre-v9 hosts still show models) and re-applied after `refresh_devices()` rebuilds the widgets; `_forget_models()` drops the entry when a status sweep reports the device offline, so a model never outlives its host. The mobile clients do the same in `app.js`: `loadedModels()`/`modelText()`/`modelMono()`/`modelInfoText()` on top of the existing `modelEntries()`, fed by `refreshDeviceModels()` — one `metrics` call per measurable device every 20 s while the devices screen is visible, plus one round after every `status-done`; replies are guarded by a per-device `modelSeq`, and the rebuild is skipped while the search field has focus.
- **Status/platform pill (`widgets/status_pill.py`, `StatusPill`):** one chip combining the online dot (`pillDotOnline`/`pillDotOffline`/`pillDotUnknown`) with the detected platform (`🪟 Windows` / `🍏 macOS` / `🐧 Linux`, `❓` when never detected). `os_display_text()` (in `utils.py`, shared with the scan tables) prefixes estimated readings with `~`; the confidence of a stored device comes from its `os_confidence` key (`config.get_device_os_confidence()`), which both the scan-import paths and the automatic backfill write, so the tooltip names the source instead of staying neutral. Cards replace the old standalone dot; list rows keep their left dot *and* gain the pill.
- **Automatic platform backfill:** `DevicesView.detect_missing_platforms()` starts `app_core.OsDetectWorker` once per session for every enabled device that has an address but no stored `os` (devices added manually or before detection existed). Results are persisted with `config.set_device_os(id, os, confidence)` and the cards/rows are rebuilt, which also switches the Remote tiles to the right client. Skipped in headless mode; the refresh button re-arms the devices that are still without a platform (they were probably offline).
- **Platform routing (RDP · TurboVNC · RustDesk):** `DevicesView` passes `remote_desktop.resolve_remote_protocol(config, device)` into every `DeviceCard`/`DeviceListRow`, which use it for the remote tile tooltips (`remote_tooltip()` — action + client name) and the card context menu. `start_remote_desktop()` branches on the same call: `vnc` → `_start_vnc()` → `utils.launch_vnc()` (auto-detects `vncviewerw.bat` under `Program Files\TurboVNC`, connects `ip::port`, `-FullScreen 1`; the stored password is put on the **clipboard** with an info dialog — never argv, never disk; a missing viewer raises `RuntimeError` → `dialog.vnc_missing.*` warning; the session is logged as `VNC`). `rustdesk` → `_start_rustdesk()` → `utils.launch_rustdesk()` (`rustdesk --connect <id | ip:21118>`, id preferred over the address, invalid ids ignored; password via the shared `_copy_password_to_clipboard()` helper, logged as `RUSTDESK`, missing client → `dialog.rustdesk_missing.*`). `rdp` keeps the untouched mstsc path (temp `.rdp`, `cmdkey`, fast-exit retry). Desktop only — Android/iOS are unaffected.
- **Sorting** (`DevicesView`): drop-down left of the search field — *Namen* (alphabetical), *IP-Adresse* (numeric via `_ip_sort_key`), *Status* (rank Online → Offline → Unknown, then name). Persisted to `ui.devices_sort_key` (`config.DEVICES_SORT_KEYS`); applies to both views; re-sorts after status updates when sorting by status. *MAC-Adresse* was dropped with the MAC address itself — `get_devices_sort_key()` maps a stored `"mac"` back to `"name"`, and both WebApps use the same three-value whitelist when adopting the persisted `deviceSort` (which the Watch also reads).
- **Cross-sync:** `ModernMainWindow._on_devices_changed` keeps the device lists of `DevicesView` and `ManageView` in sync when a device is added/edited/removed in either area.
- **Inference reachability check (`manage_view.py` section 3 + `inference_probe.py`, since 2.7.0):** the devices-view bolt is computed **on the target** (the host service probes its own loopback), so a firewalled port, a `127.0.0.1`-only bind, a wrong port or a rejected key are invisible there. `ManageView` therefore measures the same endpoint **from this machine**: TCP connect → `GET /v1/models` (with `Authorization: Bearer <key>`) → `GET /metrics`, 2 s per phase, one verdict per port and the worst verdict per device. A silent port proves nothing on its own, so each probed device is asked about **itself** first: `resolve_host_facts()` sends one ordinary `metrics` request to the Host Service (`get_metrics` is injected, same credentials as everywhere else) and reads `processes[].running` / `.api_port_open`; `verdict_for_connect_failure()` then separates **`not_started`** (target says the port is not listening) from **`blocked_net`** (it is listening there, but this PC cannot connect) and **`host_unknown`** (the target did not answer — a guess, so it never colours the bolt). Only devices with a watched port **and** a configured Host Service are probed (`ManageView._has_host_service()`, mirroring `DevicesView._inference_targets()`), the rest are listed in `modern.manage.infer.info.nohost`. A **403 on the device name** is its own verdict `host_reject`: llama.cpp and Strata both run a DNS-rebinding guard that rejects `Host: <name>`, and the probe re-dials the **literal IP with its own Host header** — that answers 200, which proves the endpoint is healthy and only the name is untrusted (`http.client.HTTPConnection` has no `server_hostname` argument before Python 3.13, and sending the rejected name as `Host:` does not help; `tests/test_inference_probe.py::TestRealHttpGet` covers this against a real local server). Results live in `config.json` → `ui.inference_check` (never key material — only `mask_key()`), stay valid for 24 h and only while the device's watched-port signature (`watch_signature()`) is unchanged. `ConfigManager.reachability_verdict()` returns the stored verdict (`blocked` is retaken as `blocked_net`/`not_started` by the current probe, so it stays in the vocabulary), `inference_check_blocked()` maps it through `VERDICTS_UNREACHABLE`. `DevicesView._reachability_verdict()` reads them and `apply_reachability_verdict(state, verdict)` overlays the derived bolt state on a host-side "API answers" state: **`blocked_net`/`blocked` → red struck-through** (`#pillBoltBlocked`), **`not_started` → the amber struck-through bolt** (reuses `#pillBoltWarn`, hollow tray ring, tooltip `modern.devices.infer.not_started`), while `host_reject` and `host_unknown` leave it alone because nothing is broken or proven. `hidden`/`None` are never degraded, so a switched-off server keeps showing no bolt. **A stored verdict is dropped as soon as the live poll refutes it** (`DevicesView._reachability_state()` + `verdict_disproven_by_host()`): `not_started` claims something about the *target's* port, which the host service measures every interval sweep, so once the reply reports every port that produced the verdict open again (`api_port_open`/`api_up`/`running`/an `requests_active` count — a port the reply does not name proves nothing), the host-side state decides alone again; `blocked_net`/`unresolved` stay in force because a loopback probe can never refute a claim about *this* PC. Without that rule a manual check kept painting an amber struck bolt for a server that had long been started (`CHECK_MAX_AGE_S` is 24 h). `StatusPill.set_inference_note(key, **args)` appends the reason to the tooltip (`modern.devices.infer.check_age` / `.check_ignored`, age via `format_check_age_s()`), and the pill keeps the note as a locale key so `retranslate()` re-translates it. Details sheet, counters line, clipboard report and the auto-run-once-per-session policy are described in the 2.7.0 row of §14.
- **Shared flows:** all screens reuse `wol_app/remote_desktop.py` (`start_remote_desktop`) and `wol_app/shutdown_flow.py` (`confirm_shutdown`/`execute_shutdown`), the same `ConfigManager` API, the same `WOLEngine`, and `UpdateAvailableDialog` for downloads.
- **Theming:** `modern_theme.py` provides `DARK`/`LIGHT` token sets and `apply_modern_theme()`; objectName-based QSS. Respects `ui.display_mode` (auto/light/dark).
- **Native dialogs:** `ModernDeviceDialog` (`views/device_edit_dialog.py`) and `ModernScheduleEditDialog` (`views/schedule_edit_dialog.py`); `widgets/toggle_switch.py` provides `ToggleSwitch`/`ToggleWithLabel`.
- **Settings screen (`settings_view.py`):** grouped cards (`Group`, QSS `#settingsGroup` / `#settingsGroupTitle`, heading uppercased in Python since QSS has no `text-transform`) instead of one flat grid — **Network** (broadcast IP/port), **Appearance** (language, display mode), **Remote access** (RDP resolution, `vnc_viewer_path`, `vnc_port`, `rustdesk_path`, `rustdesk_direct_port`, and one protocol combo per platform — RDP · TurboVNC · RustDesk), **Misc** (default shutdown method, log limit, auto-update switch + interval, close-to-tray, multiple instances, public-network privilege gate, macOS host service). `Field(label_key, widget, hint_key=…)` renders label + control + optional `#fieldHint` line. Navigation is unchanged — no new sidebar entries.
- **Settings reset:** `SettingsView._reset_to_defaults()` restores factory defaults for the settings sections only (network, updates, log limit, shutdown method, language, display mode, RDP resolution, close-to-tray, `remote` section) — devices/schedules/logs are preserved.
- **Device Dashboard (`dashboard_view.py`, stack index 6, no sidebar entry):** opened via the 📊 tile on each device card/row (between the remote-desktop tiles and edit) or the context menu — `DevicesView.dashboard_requested(device_id)` → `ModernMainWindow.open_device_dashboard()` (also refreshes the header on `_on_devices_changed`; `closeEvent` and `back_requested` → nav index 0 call `cancel_workers()`). Widgets: `RingGauge` (painted arc, "–" when `None`), `Sparkline` (60-sample deque, gaps break the line), `MetricCard` (CPU/RAM/GPU/VRAM, gauge colours from theme tokens `gauge_cpu`/`gauge_ram`/`gauge_gpu`/`gauge_vram`). Polls `get_metrics()` every `ui.dashboard_interval_ms` (single-flight `_metrics_busy`, paused in `hideEvent`, guarded by `HEADLESS_MODE`); offline keeps the last values but flips the badge and shows the error in `status_line`. Batch library (QListWidget + editor + console) persists via `ConfigManager.set_device_batches()`; running a batch requires the device's `allow_batch` checkbox and the host-side gate (see §5.5). Each library row also carries a ▶ badge (`BatchListWidget.play_requested` → `_run_batch_row()`): the rect comes from `_play_badge_rect()` (shared by painter and hit test), the glyph is painted in `paintEvent` — a delegate would fight the `QListWidget#batchList::item` QSS and the InternalMove drag path — and the press is swallowed so it can never start a drag. Every run (badge or "Ausführen") first asks `ModernShutdownConfirmDialog(..., icon="play")` naming batch + device (`modern.dashboard.batch.run.title` / `.run.message`); if a run is impossible (opt-in off, no credentials, host offline, run in flight) the badge dims and the badge press reports the reason in `status_line` instead of opening the prompt. Same UX as the Watch and both mobile apps.

### 7.3 Dialog Components

| Dialog               | Module                    | Purpose                         |
|----------------------|---------------------------|---------------------------------|
| UpdateAvailableDialog| `update_dialog.py`        | Show release notes + download   |
| ModernShutdownConfirmDialog | `views/shutdown_confirm_dialog.py` | Modern confirm dialog; device shutdown (Ja/Nein) or window quit (Ja/Minimieren/Nein via `min_key`, result `MINIMIZE_RESULT_CODE`); generic reuse via `title_key`/`message_key`/`message_kwargs`/`yes_object_name`/`show_icon` (e.g. shared-password prompt) and `icon` (`"power"` danger glyph, `"play"` accent play badge for batch runs, `"none"`) |

**Shared password (all platforms):** after saving a device with username + password, the app offers to apply the password to every other device with the same (case-insensitive) username. Core helper: `wol_app/shared_password.py` (`collect_share_targets` skips empty user/password and devices that already store the identical password → no popup; `apply_password` loops `update_device`). Desktop: `ModernDeviceDialog._offer_shared_password` (ModernShutdownConfirmDialog, primaryButton, no icon), called before `device_saved.emit`. Mobile: `offerSharedPassword()` in both `app.js` (after `saveDevice`, `openConfirm` sheet, then `saveDeviceNative(d,{password})` per target); empty password = keep stored → never asks.

**Shared API key (all platforms):** the second desktop prompt — an API key belongs to the inference *server*, not to a login, so its offer covers **all** other devices (no username filter). Core helper: `collect_api_key_share_targets`/`apply_api_key` in the same module (empty key or no differing key on any other device → no popup; the desktop only asks when the key was actually re-entered/changed). Mobile: `offerSharedApiKey()` in both `app.js`, reached through `offerSharedSecrets()`; the two confirm sheets run **in sequence** because a bottom sheet cannot stack — `offerSharedPassword` registers its follow-up as `state.ui.onSheetClosed`, which `closeSheet()` fires once. The candidate count is computed **natively** (stored keys never cross the bridge): `apiKeyShareCount({id})` and `applyApiKey({id})` read the key of the just-saved device from SecureStore/Keychain and copy it to the others via `Repo.setApiKey`; candidate detection lives in `SharedSecret.apiKeyShareIds` (`data/SharedSecret.kt`, `Model/SharedSecret.swift`, 4 unit tests each — parity to `tests/test_shared_password.py`). An empty API-key field = keep stored key → never asks. i18n: `device_dialog.apply_shared_key.*` (desktop), `key.share.title|message|done` (mobile).

---

## 8. Build System

### 8.0 Version management (single source of truth, two release lines)

`wol_app/__init__.py` is the only place a version is ever written — but it
carries **two** numbers, because the desktop and the mobile clients do not
always ship the same content:

| Constant | Variants | Files it drives |
|----------|----------|-----------------|
| `__version__` | Windows, Ubuntu, macOS | `setup.iss`, `Wake-on-LAN Manager*.spec`, `build.ps1`, `packaging/build_deb.sh` (reads the constant), README/Bedienungsanleitung/KNOWLEDGE/SECURITY, `docs/ubuntu/*` |
| `MOBILE_VERSION` | Android, iOS (WebView clients) | `android_html/app/build.gradle.kts`, `ios/project.yml`, the WebApp fallbacks (`app.js`/`bridge.js` in both copies), `Bridge.swift`, `docs/android/html-app.md` |

A desktop-only feature (the 2.4.0 platform pill / RDP-VNC routing / the
desktop *Remote access* settings group) does **not** bump the mobile line
while its own code is unchanged. Both lines currently sit at **2.7.2** —
the mobile clients shipped their own changes (model tile, inference bolt,
shared password + API key prompts) and the user asked for a synchronised
release number, so the mobile line jumped from 2.5.3 straight to the
desktop's 2.7.2 (Android `versionCode` 12, iOS `CURRENT_PROJECT_VERSION` 11).

- **Bump desktop:** `python update_version.py 2.5.3`
- **Bump mobile:** `python update_version.py --mobile 2.3.8`
  Both write their constant, propagate via `update_docs_version.py` to the
  files of that line, then run `xcodegen generate` (if installed) to refresh
  `WolManager.xcodeproj`.
- **Verify both lines:** `python update_version.py --check` (exit 1 + list on
  drift) — also covered by `tests/test_version_sync.py` (runs with the normal
  test suite, including a test that the Android/iOS files are never assigned
  to the desktop line).
- **Runtime sources:** Windows/Ubuntu read `__version__` directly
  (`installer.py`, `packaging/build_deb.sh`); the macOS spec reads it at build
  time for `CFBundleShortVersionString`/`CFBundleVersion`. Android uses Gradle
  `versionName` → `BuildConfig.VERSION_NAME` → bridge `info` call; iOS uses
  `MARKETING_VERSION` → `CFBundleShortVersionString` → bridge `info` call.
  The WebApps display the version from the native `info` call; the literal in
  `app.js` is only a browser-preview fallback and is kept in sync by the tool.
- Android `versionCode` must still be bumped manually in `build.gradle.kts`
  (Android requires a monotonically increasing integer).

### 8.0.1 Mobile Settings screen (grouped like the desktop)

`renderSettings()` in **both** WebApp copies (`android_html/app/src/main/
assets/app/app.js` and `ios/WebApp/app.js` — near-duplicates that must be
edited in lockstep) renders the seven mobile settings inside three group
cards that mirror the desktop sections:

| Group (i18n key) | Fields |
|------------------|--------|
| `set.group.network` | `st-ip` (broadcast IP), `st-port` (broadcast port) |
| `set.group.appearance` | `st-lang` (language), `st-disp` (display mode) |
| `set.group.misc` | `st-maxlogs` (log entries), `tog-autoUpdate`, `st-int` (interval — directly below the switch it belongs to, but left-aligned like every other field) |

- The desktop *Remote access* group is deliberately **absent** on phones —
  there is no `mstsc`/TurboVNC/RustDesk there, and no other desktop-only
  setting was introduced when the layout was copied.
- Only wrapper markup changed: element ids and `data-act` handlers are
  unchanged, so the `set-save` payload and every handler still work. New
  i18n keys: `set.group.network|appearance|misc` (de/en/fr/es in both files).
- Styling lives in `app.css` of each copy: `.group` (card + sticky uppercase
  header) plus the separator line above a `.togRow`. Every field keeps the
  same left edge — sub-fields are deliberately **not** indented. The Android
  copy uses `--border`/radius 14, the iOS copy `--sep`/radius 12.
- Prototype of record: `design_prototype/Einstellungen_Mobil_Gruppen.html`.

### 8.1 build.ps1

PowerShell script that orchestrates the PyInstaller build:

```powershell
# Stage 0: version sync across docs (update_docs_version.py)
# Stage 1: Clean previous builds (dist/, dist_onefile/, build/)
# Stage 2: python -m PyInstaller "Wake-on-LAN Manager.spec" → main app EXE
# Stage 3: python -m PyInstaller "wol_host_service[_onefile].spec" → host service
# Stage 4: python -m PyInstaller "uninstaller.spec"          → uninstaller EXE
# Stage 5: python -m PyInstaller "installer.spec" --clean    → installer EXE
# Stage 6: ISCC setup.iss /DAppVersion=<ver>                 → GUI installer
# Stage 7: Verify all outputs exist and report sizes
```

**Interpreter:** the script always builds with the project venv
(`venv\Scripts\python.exe`, Python 3.12) — resolved via `$PY` at the top of
the script, which aborts if the venv is missing. It never uses
`python`/`pyinstaller` from `PATH`: an unrelated interpreter silently
produces EXEs with missing dependencies (e.g. `psutil` absent from the host
service bundle). After each service build,
`build/wol_host_service/warn-wol_host_service.txt` should be free of
`missing module named ...` entries for runtime dependencies.

**PyInstaller Spec Files:**

| Spec File                      | Output                                        | Description                     |
|--------------------------------|-----------------------------------------------|---------------------------------|
| `Wake-on-LAN Manager.spec`     | `dist/Wake-on-LAN Manager.exe`                 | Main application                |
| `Wake-on-LAN Manager-macos.spec` | `dist/Wake-on-LAN Manager.app`              | Main app, macOS .app bundle (arm64, Modern UI) |
| `wol_host_service_macos.spec`  | `dist/WOL Host Service/`                       | macOS host service (onedir, launchd/PAM) |
| `wol_host_service.spec`        | `dist/WOL Host Service/`                       | Host service (onedir)           |
| `wol_host_service_onefile.spec`| `dist_onefile/WOL Host Service.exe`            | Host service (onefile)          |
| `uninstaller.spec`             | `dist/uninstall.exe`                           | Standalone uninstaller          |
| `installer.spec`               | `dist/installer.exe`                           | Custom-action helper (SCM/perms)|
| `setup.iss` (Inno Setup)       | `dist/Wake-on-LAN Manager WinInstaller <version>-<build>.exe` | GUI installer with embedded app |

**Build number (all platforms):** the release (`X.Y.Z`) is maintained in
`wol_app/__init__.py`; the *build* is derived, never maintained:
`git rev-list --count HEAD` (`WOL_BUILD=<n>` overrides). `write_build_info.py`
resolves it and writes the gitignored stamp `wol_app/_build.py`, which the frozen
binary reads at runtime (there is no Git inside an EXE/.app). Because the number
comes from the commit, the Windows, macOS, Ubuntu, Android and iOS builds of one
commit show the same build — rebuilding a commit changes nothing, which is the
point. Each platform stores it where the platform expects a build: Windows file
version `2.7.4.<build>` + product version `2.7.4-<build>`, deb version
`2.7.4+<build>-1` (dpkg forbids a second hyphen), macOS `CFBundleVersion`,
Android `versionCode`, iOS `CURRENT_PROJECT_VERSION`. Comparisons (updater,
macOS `service_version.txt`, installer registry) only ever see `X.Y.Z` —
`build_info.release_only()` and the suffix-stripping in `updater._parse_version`.
A dirty working tree warns and shows `2.7.4-<build>+dirty`. See BUILD.md.

### 8.2 Build Prerequisites

```
Project venv at venv/ (Python 3.12):
  py -3.12 -m venv venv
  .\venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
PyInstaller >= 6.20 (in requirements-dev.txt)
PyQt6>=6.6.0, cryptography>=41.0.0, psutil>=5.9.0, pywin32>=306
Inno Setup 6 (ISCC.exe, winget install JRSoftware.InnoSetup)
PowerShell 5.1+ (for build.ps1)
```

### 8.3 Android HTML App (`android_html/`, new in 2.3.0)

The Android client: fullscreen WebView (UI = HTML/CSS/JS from
`design_prototype/Android_50.html`) inside a thin Kotlin shell. (The earlier
native Compose app in `android/` was removed in 2.3.1.)

- **Build:** `.\build_html.ps1` (adds `-Tests` for unit tests) →
  `dist_onefile/wolmanager-android-html-<ver>-debug.apk`. Requires
  `JAVA_HOME=C:\Program Files\Android\openjdk\jdk-21.0.8`, Gradle 8.7
  (`C:\tools\gradle-8.7`), Android SDK 34. No Gradle wrapper.
- **Architecture:** `WebViewActivity` (shell, SAF file pickers, vibrate,
  back-button) + `Bridge.kt` (`@JavascriptInterface Android.call(...)` →
  async `window.__nativeResult`; events via `window.__nativeEvent`).
  Kotlin core (`data/net/sched/util` packages) talks Host Service protocol
  v4 (metrics, watched processes, llama.cpp models) and sends magic packets.
- **Web assets:** `app/src/main/assets/app/` — `index.html`, `app.css`,
  `bridge.js` (native adapter + browser demo stub), `app.js` (all UI logic).
  Opening `index.html` directly in a desktop browser runs demo mode (no
  native bridge needed).
- **Dashboard swipe:** a left/right swipe on `#s-dash` switches to the
  next/previous device in the *current device-list order* (`sortDevices()`
  extracted from `filteredDevices()`), wrapping around; position shown as
  `n/total` pill next to the title, horizontal slide animation
  (`.dashInLeft`/`.dashInRight`), haptic tick. Vertical scrolling and
  inputs/selects/console/batch widgets are excluded from the gesture.
  Same code in `ios/WebApp/app.js` (iOS uses `Native.call("vibrate")`).
- **Batch run UX (parity with the Watch and the desktop dashboard):** every
  `.batchRow` in the batch library has a round ▶ badge (`.playBtn` + `.tri`,
  `margin-left:auto`, dimmed `.off` variant while `allow_batch` is off) next to
  the batch name. `data-act="batch-play"` selects that row first (editor and
  console then show exactly what runs) and calls `requestRunBatch(b, d)`, which
  runs the same guards as before (run in flight, `allow_batch` → toast
  `batch.disabled`, unsaved batch → toast `batch.save.first`) and then opens the
  confirmation sheet (`openBatchRunConfirm` inlined in `requestRunBatch`,
  `.playIcon` ring+triangle like `.powerIcon` but in the accent colour, texts
  `batch.run.title` / `batch.run.message` with `{name}`/`{device}`, Ja/Nein via
  `confirm-yes` → `runBatch(b, d)`). The "Ausführen" button (`batch-run`) goes
  through `requestRunBatch()` too, so no run starts without the prompt. The
  badge is a `<button>`, so the drag `pointerdown` handler ignores it (no drag
  from the badge). Identical in both WebApp copies.
- **Windows compatibility:** `devices.json` import/export matches the
  desktop format (array of device objects, plaintext passwords in export;
  import clears DPAPI-encrypted values). Export includes `watch_processes`
  (dashboard watched processes) and import restores them (missing key = keep).
- **Per-device API key (mobile parity, added with desktop 2.7.0):** the device
  sheet has an **API-Key (Dashboard)** field (`dev.key`, `ph.key`,
  `ph.key.keep`) below the password, sent as `api_key` in `saveDevice` and
  reported back only as the boolean `hasApiKey` — the JS never sees the value.
  `Bridge.parseDevice` keeps the stored key when the field is left empty (same
  rule as the password) and sanitises input to printable ASCII ≤ 128 chars
  (desktop `validate_api_key`). The key lives in `SecureStore` (Android
  Keystore / iOS Keychain, entry `key_<id>`) next to the password: `Device.apiKey`
  is a transport field only, `Repo.saveDevice` blanks it before writing
  `devices.json`, `migrateSecrets` (was `migratePasswords`) pulls a plaintext
  key out of an imported file into the secure store, and `deleteDevice` removes
  both. `HostServiceClient.metrics(…, apiKey)` adds `api_key` to the `metrics`
  request (protocol v10) — supplied from the secure store in `Bridge.metricsJson`
  (Android) and `Bridge.metricsJson`/`AppContainer.metrics(device:)` (iOS, so the
  **Watch** benefits without ever seeing the key). Import ignores a desktop
  `enc:`-prefixed key (not decryptable on mobile, same policy as DPAPI
  passwords); export writes it in plaintext so the desktop can import and
  re-encrypt it. Both WebApp copies and `bridge.js` demo stub (`hasApiKey`) stay
  in lockstep. Tests: `RepoTest.apiKey_neverStoredInJson` (Kotlin),
  `RepoTests.testSaveDeviceMovesApiKeyToSecureStore` +
  `testMigratePlaintextApiKeysOnLoad` + the extended delete test (Swift).
- **Load from Host (mobile 2.7.3, Android · iOS):** the *Verwalten* toolbar gained
  **Von Host laden** (`data-act="load-host"`, directly after *Gerät hinzufügen* — same toolbar
  order as the desktop *Verwalten* row: add · load · import · export), opening a
  two-step bottom sheet instead of the desktop `LoadDevicesDialog` wizard. **Step 1 · target:**
  address (`load-host` datalist = `state.devices` IPs + `state.status` IPs, deduped, sorted;
  `RE_HOST`/`RE_IP` validated like the scan field), user (datalist = `cfg.username` + device
  users), password (`show-pass` toggle) — prefilled from `state.settings` (same as the desktop),
  a known device's user, and the `getPassword` secret the JS already holds for that IP; every
  re-render of step 1 first calls `captureLoadFields()` so typed values survive. The picked row in
  that candidate list is marked by the class `row64 pick on` — its ring is **inset**
  (`box-shadow:inset 0 0 0 1.5px var(--accent)`), never an `outline`: outlines are drawn outside the
  box and `.panel{overflow:hidden}` would cut them off at the left/right edge of the row. **Step 2 ·
  merge list:** one row per fetched device with a checkbox — `new`/`update` pre-ticked,
  `unchanged` shown dimmed and disabled — plus filter box (`load-filter`), per-row
  name/**MAC**/IP/user/enabled/watch/batch summary, `Neue: n · Aktualisiert: n · Übersprungen: n`
  footer and an Apply button counting the ticks. Both steps run over two new bridge methods
  (`hostGetDevices({host,username,password})` → `{hostname,os,skippedInvalid,rows}`,
  `applyHostDevices({indices})` → `{added,updated,devices}`), so nothing but the credentials
  crosses the socket; the bridge caches the plan in `Bridge.lastHostRows` and answers `stale`
  when Apply follows no successful fetch. `HostServiceClient.getDevices()` reuses the existing
  TCP/credential plumbing (same `NetworkGate` / TLS-pin / proxy-bypass guarantees as `status`)
  with the response cap `MAX_DEVICES = 4 194 304` bytes (the server's `MAX_RESPONSE_BYTES`, same
  value as the desktop client) — and it must call **`send()`** rather than `request()`, because
  `request()` flattens a non-ok body into its `message` and the mapping needs both fields:
  `error` (`network_untrusted` / `no_config`) and the *`Unknown command: get_devices`* text of a
  pre-v12 host (→ sentinel `unsupported`) to the four `load.err.*` toasts in `bridge.js` —
  the same strings as the desktop `_error_text` map. `util/DeviceMerge.kt` is a line-by-line port
  of `wol_app/device_merge.py` (`plan()` / `apply()`): **MAC (normalised) → IP (lower) → exact
  name**, caps 64/253/64 + 8 watch entries + 20 batches, and *empty incoming watch/batches means
  keep the local list*; `apply()` takes the **current** `password`/`apiKey` from `SecureStore`
  because `Repo.saveDevice` blanks those fields in the snapshot. A host's `password`/`api_key`/`id`
  can never arrive (`get_devices` never emits them) and is never read even if a hand-edited host
  injected it. Tests: `DeviceMergeTest.kt` (7) — match priority + normalised MAC, plan actions,
  batch content without ids counts as same, secret retention, empty-list-keeps, defaults.
  Mirrored on iOS (`Util/DeviceMerge.swift`, `DeviceMergeTests` in `ValidationTests.swift`), and
  the `bridge.js` demo stub simulates both calls (`demoHostRows` / `demoPasswords`) so the whole
  flow is clickable in the browser. **Push to Hosts stays desktop-only** (v13 is newer than the
  2.7.2 mobile line).
- **Remote Desktop (new in 2.3.3, reworked):** the *Remote fullscreen/window*
  actions (`rdp-full`/`rdp-win` tiles, `m-rdp` menu) call `Native.call("remote",
  {id, mode})` (previously these were a `remote.soon` stub in `app.js` — now
  actually wired). **Since 2.3.5 the mobile UI only surfaces *fullscreen*
  (`rdp-full` / `m-rdp` full): the 🪟 window tile/menu item was removed from the
  card, list and long-press menu; the `remote` bridge still accepts
  `mode:"win"` for compatibility.** The device list gained a far-right power
  icon button (`powerBtnHtml`, wake↔shutdown, same color logic as the card). `Bridge.remoteJson` opens the installed **Windows App**
  (formerly Microsoft Remote Desktop, `com.microsoft.rdc.androidx`). Order:
  (1) write a `.rdp` file to `<cache>/rdp/<sanitized device name>.rdp` and hand it
  to the Windows App via `ACTION_SEND` (`application/rdp`, `FileProvider`
  `${applicationId}.fileprovider`, package-restricted) so the connection **carries
  the device name** and is pre-filled with host/username (and best-effort
  `password:54:` = base64 UTF-16LE); (2) if that is not handled, fall back to the
  legacy `rdp://full%20address=s:<host>&username=s:<user>` URI then
  `ms-rd://add/host/<host>`. Host = device IP, falling back to name (like iOS).
  The profile **persists** in the Windows App — unlike the desktop app, nothing is
  cleaned up. The bridge also copies the stored password to the clipboard (the URI
  scheme has no password attribute and mobile may ignore `password:`), and the UI
  toasts a hint. Errors `remote.notinstalled` / `remote.nohost` surface as toasts
  (DE/EN/FR/ES). Result carries `viaFile` (true → UI toasts `remote.profile`).
  URI/content building & filename sanitising live in `util/RemoteDesktop.kt` (pure
  Kotlin, `RemoteDesktopTest`); launch uses `BridgeHost.openExternal` /
  `BridgeHost.shareRdpFile` on the main thread; `AndroidManifest` declares
  `<queries>` for `rdp`/`ms-rd` + `SEND`/`application/rdp` and the `FileProvider`
  (`res/xml/file_paths.xml` exposes `<cache>/rdp/`).
- **Network scan (Wi-Fi only, new in 2.3.4):** `NetworkScanner.activeInterfaces()`
  keeps only networks with `TRANSPORT_WIFI` or `TRANSPORT_VPN` (mobile data
  excluded; `NET_CAPABILITY_INTERNET` deliberately *not* required so a gateway-less
  Wi-Fi still scans), and a new `isScannable(ip)` hides `169.*` (APIPA) and the whole
  `172.*` range (VMware/Hyper-V/Docker/VPN dummies) — parity with desktop
  `is_real_interface()`. `scanStart` now accepts the UI selection
  (`{ifaces:[{name,ip,prefix,dns}]}`, fallback = all active when absent); the list is
  re-fetched on every *Manage* tab open (visible before *Start scan*), and an empty
  list shows a “no Wi-Fi” hint with the button disabled. `NetworkScannerTest` covers
  `isScannable`.
- **Device tiles: loaded model + inference bolt (desktop parity, 2026-12-08):** the device view
  (grid *and* list) no longer shows the MAC — the mono line names the model the host has loaded
  right now (`modelText()`: first model + `+N`, label hard-truncated at 30 chars with `…`,
  full list in the `devices.model_tip` tooltip; derived by `loadedModels()` from the `processes`
  of the same 20 s `metrics` sweep, ready = `running || apiPortOpen`, `modelStates` (v11)
  resident-first). MAC stays in *Manage* and the dashboard only. Left of the status dot an
  inference bolt (`ZAP_SVG`, wrapper `.stat`, `.card.ishow` widens the name padding) shows host
  protocol v9 `requests_active` via `inferState()` (mirrors Windows `derive_inference_state`):
  **active** (orange, pulsing `@keyframes zap`) / **idle** (dimmed) / **warn** + **warn_key**
  (amber struck `ZAP_SLASH_SVG` — `/metrics` unreadable, or an API key is set but the host
  service predates v10) / **hidden** (watched API port closed); no verdict (host < v9,
  unreachable) keeps the previous state. Bolt only on online devices; no extra polling.
  Bridge plumbing: Kotlin `WatchInfo.requestsActive` + `Bridge.metricsToJson`
  (`HostServiceProtocolTest` asserts it), Swift `WatchInfo.requestsActive` +
  `MetricsUI.uiJson` (shared with the Watch). i18n `infer.*` ×4 languages. Prototypes
  `Android_50.html`/`iOS_50.html` simulate it (`d.models` seed + idle/active timer).
- **Docs:** `docs/android/html-app.md` (bridge protocol, dev workflow,
  pitfalls — e.g. `addJavascriptInterface` must be called before first load).

### 8.4 macOS Build (`packaging/macos/`, new in 2.3.5)

Apple-Silicon-only port (Modern UI like the Ubuntu build), distribution as an
**unsigned .dmg** (no Developer ID / notarization — first launch needs
right-click → Open). Full working docs: `docs/macos/README.md`.

- **Build:** `./packaging/macos/build_macos.sh` → host-service onedir
  bundle (`dist/WOL Host Service`, version marker included) →
  `dist/Wake-on-LAN Manager.app` (payload embedded under
  `Contents/Resources/WOL Host Service`, build aborts if missing) →
  `dist/Wake-on-LAN Manager_<ver>_arm64.dmg` (UDZO, with an `Applications`
  symlink). Interpreter: project venv `.venv/bin/python` (abort if missing,
  same rule as build.ps1). Steps: version sync → icon `.icns` regeneration
  (`sips` + `iconutil` from `icon_modern.png`) → PyInstaller BUNDLE →
  ad-hoc `codesign -s -` (required: unsigned arm64 binaries are killed by
  macOS) → `hdiutil create`.
- **Bundle identity:** `bundle_identifier='de.wolmanager'`, Info.plist
  version read dynamically from `wol_app/__init__.py` (no drift);
  `NSLocalNetworkUsageDescription` set for LAN scanning.
- **Host Service:** `wol_host_service_macos.py` reuses the Linux core
  (`import wol_host_service_linux as core`, protocol v5, PAM via `pamela`
  service `login`, psutil metrics) and overrides only `SHUTDOWN_CMD` /
  `REBOOT_CMD` (module globals read at request time) plus launchd management
  (LaunchDaemon `de.wolmanager.hostservice`, `launchctl
  bootstrap/kickstart/bootout`, socketfilterfw allow-list best effort).
  End-user install: `packaging/macos/install_host_service.command` (sudo
  re-exec; prefers the frozen bundle, falls back to `.venv` + repo copy).
  `--version` prints the build-time marker next to the binary (fallback:
  system marker, then "0.0.0").
- **In-app service install (2.3.5):** `wol_app/host_service_installer.py`
  (Qt-free core + lazily built QObject worker). Discovery: frozen →
  `Contents/Resources/WOL Host Service`, source → `dist/…` (marker file
  `service_version.txt` = payload version). State machine
  `none|install|update|current` drives the **first-start prompt**
  (`ModernMainWindow._offer_host_service`, only when frozen; "No" remembered
  per payload version via `ui.hostservice_prompted_version` in config) and
  the **Settings row** (`settings_view.py`: status + Install/Update +
  Remove). Privilege escalation: bash script in a 0700 temp file executed
  via `osascript … with administrator privileges` (Touch ID/password; no
  Developer ID needed), output tee'd to `/tmp/wol-host-service-install.log`
  for readable errors, cancel = OSStatus -128 → silent. Root script only
  copies the payload, clears the quarantine xattr and calls the bundle's own
  `--install`/`--uninstall` + writes the version marker
  (`/usr/local/lib/wol-host-service/service_version.txt`; a pre-marker
  manual install counts as "0.0.0" so it is offered an update).
- **Tests:** `tests/test_macos_support.py` (ping args, RDP `open` calls,
  .dmg suffix, dark-mode detection, SMB guard, host-service installer:
  state matrix, prompt gating, script builders, osascript runner via
  injectable fake runner, install/remove flows, config marker round-trip);
  the whole desktop suite is green on
  macOS (`QT_QPA_PLATFORM=offscreen WOL_HEADLESS=1`).

### 8.5 iOS App (`ios/`, XcodeGen project)

- **Build:** macOS only — `xcodegen generate` (from `ios/project.yml`,
  MARKETING_VERSION tracks the app version) then Xcode/`xcodebuild`. Cannot
  be compiled on Windows; Swift edits must be hand-verified. Adding a test
  file (e.g. `RemoteDesktopTests.swift`) requires re-running `xcodegen`.
- **Architecture:** mirror of Android — `WebView` shell + `Bridge.swift`
  (`WKScriptMessageHandler`, same JS contract/method table), `WebApp/app.js`
  is a near-copy of the Android asset, `Repo.swift` persists the same
  `devices.json`, passwords **and API keys** in the Keychain (accounts
  `pw_<id>` / `key_<id>`; the device-sheet API-key field, its keep-when-empty
  rule, migration and metrics wiring are identical to Android — see §8.3).
- **Load from Host (mobile 2.7.3):** same feature as §8.3, same JS (see
  `ios/WebApp/app.js`), Swift side: `HostServiceClient.getDevices(host:username:password:)`
  returns `(HostResult, HostDevices?)` through a new **`sendRaw` / `requestRawSync`** pair —
  the full socket transport moved there so the ok-envelope can be inspected for the pre-v12
  *"Unknown command"* sentinel, while `requestSync` stays a thin wrapper with the old
  `status → .ok / message → .error` mapping. **The `HostResult` enum must not gain cases**
  (other switches are exhaustive and nothing compiles here to catch it).
  `Util/DeviceMerge.swift` mirrors `util/DeviceMerge.kt` / `wol_app/device_merge.py`
  (`plan` / `apply`, caps, MAC → IP → name, empty incoming lists mean *keep*), and
  `Bridge.applyHostDevicesJson` re-reads `password`/`apiKey` from the Keychain
  (`repo.getPassword` / `getApiKey`) before `DeviceMerge.apply` because `saveDevice` blanks
  them in the snapshot. Unit tests live as `DeviceMergeTests` **appended to
  `ValidationTests.swift`** — a new `.swift` test file would need a fifth pbxproj entry.
  **pbxproj gotcha:** `xcodegen` is not installed on Windows, so a new source file needs four
  hand-written entries in `WolManager.xcodeproj/project.pbxproj` (PBXBuildFile,
  PBXFileReference, group `children`, Sources phase) with fresh 24-hex IDs — done for
  `DeviceMerge.swift`. `project.yml` stays the source of truth for the Mac; the pbxproj's
  `MARKETING_VERSION` has drifted (2.5.3) and only `xcodegen generate` repairs it.
- **Remote Desktop (new in 2.3.3, reworked):** `remote {id, mode}` opens the
  **Windows App** via URI candidates from `Util/RemoteDesktop.swift`. **Parsing
  fix:** iOS 17+ `URL(string:)` follows RFC 3986 strictly, so a raw `=`/`:` in the
  authority part (`full%20address=s:host`) made the URL `nil` and the candidate was
  silently skipped (“not installed” even though the Windows App was present). The
  attribute separators are now percent-encoded by us (`rdp://full%20address%3Ds%3A
  <host>%26username%3Ds%3A<user>`; `encodeValue` no longer keeps `:`), the Windows
  App decodes them as it already does for `full%20address`. Second candidate
  `ms-rd://add/host/<host>?username=…&use.maximizewindow=…` (documented for the
  Windows desktop client only → mostly no handler on iOS). If *no* URI handler
  answers, a `.rdp` file (device name as filename → Windows App uses it as the
  connection's display name; **no** password inside) is written to the cache and
  offered via the share sheet (`BridgeHost.presentRdpShare` →
  `UIActivityViewController`); `Info.plist` `LSApplicationQueriesSchemes` lists
  `rdp` + `ms-rd` (canOpenURL fails silently without them). Password →
  `UIPasteboard` (no URI scheme carries passwords); bridge returns
  `{ok, host, username, passwordCopied, hasPassword, viaFile}`, errors
  `remote.notinstalled` / `remote.nohost` (DE/EN/FR/ES); `viaFile` → UI toasts
  `remote.sharesheet`. Profile persists on the device (by design).
  `RemoteDesktopTests.swift` covers the URI builder, content builder, filename
  sanitising, and URL-parsability (incl. `host:port` + `DOMAIN\user`).
- **Network scan (Wi-Fi only, new in 2.3.4):** `NetworkScanner.activeInterfaces()`
  returns only the **`en0`** interface (Wi-Fi) — `awdl`/`utun`/VPN tunnels are
  dropped so they no longer appear as 172.* dummy networks — plus `isScannable()`
  filters `169.*`/`172.*` (parity with desktop). `InterfaceHelper.ipv4Interfaces()`
  stays unfiltered (also used for WOL directed broadcasts). `scanStart` accepts the
  UI selection like Android; *Manage* tab re-fetches the list before *Start scan*.
  `NetworkScannerTests.swift` covers `isScannable` (re-run `xcodegen` after adding).
- **Apple Watch app (`ios/WolManagerWatch/`, SwiftUI, watchOS 10+):** deliberately
  minimal (devices as cards/list with a power icon, simplified dashboard with
  service chips + CPU/RAM/GPU/VRAM rings + the device's batches, shutdown and
  batch-run confirmation). No schedules, logs, settings, management, or Remote
  Desktop. **All communication goes through
  the iPhone via WatchConnectivity** — the Watch never touches the LAN directly.
  iPhone side: `WolManager/Watch/WatchBridgeService.swift` (WCSession delegate,
  activated from `AppDelegate` when `WCSession.isSupported()`; pushes a
  password-free `applicationContext` device snapshot on every repo change) and
  `WatchCommandDispatcher.swift` (commands `snapshot` / `statusAll` / `wake {id}`
  / `shutdown {id}` / `metrics {id}` / `runBatch {id,batchId}` →
  `{ok:true,…}|{ok:false,error}`; delegates
  to the `WatchActions` protocol implemented by `AppContainer` — passwords never
  leave the iPhone Keychain, the Watch only sees `hasPassword`). Watch side:
  `WatchService.swift` (sendMessage with timeout + `applicationContext` offline
  fallback), `AppState` (wake polling up to 60 s), views mirror
  `design_prototype/Watch.html`. Metrics reuse `Util/MetricsUI.swift` (extracted
  from `Bridge.metricsJson` so iPhone and Watch share one UI format). i18n via
  `WolManagerWatch/Resources/Localizable.xcstrings` (de/en/fr/es; error codes
  from the iPhone are translated on the Watch). Target/scheme `WolManagerWatch`
  in `project.yml` (bundle `de.wolmanager.watch`, companion `de.wolmanager`,
  watchOS 10) + hand-maintained entries in the bundled `.xcodeproj` — run
  `xcodegen generate` on the Mac to regenerate. Dispatcher covered by
  `WatchCommandDispatcherTests.swift` (snapshot password-free, delegation,
  status filter, metrics, batches, error paths) with `FakeWatchActions`.
- **Batches on the Apple Watch:** the device dashboard lists the device's
  batches in exactly the order the iOS app shows them (the persisted
  `device.batches` array — reordering stays an iPhone/desktop-only gesture, the
  Watch has no grip/drag UI). Both transports use one field set
  (`WatchCommandDispatcher.devicePayload`): the `snapshot` command *and* the
  `applicationContext`, so the offline fallback shows the same order. Only
  `id` + `name` travel — batch scripts and passwords never leave the iPhone.
  `repo.onChange` → `syncApplicationContext()` pushes a new snapshot, and
  `AppState.applyIncomingContext()` copies `batches`/`allowBatch` into the live
  device list, so reordering on the iPhone is reflected on the Watch without a
  manual refresh. Tapping the row's play triangle opens a confirmation card
  (`BatchRunConfirmView`, styled like the shutdown prompt); `runBatch` then only
  *starts* the run (a synchronous reply would die at the WatchConnectivity
  timeout for long batches) and the result comes back as a fire-and-forget
  `sendMessage` push `{event:"batchResult", id, batchId, name, ok, exitCode,
  durationMs}` → `WatchService.batchResultDidChange` → `AppState.showBatchResult`
  (toast). Without the per-device `allow_batch` flag the run is refused on both
  sides (`batch_disabled`). **The play-badge-plus-confirmation flow is no longer
  Watch-only:** the desktop dashboard (▶ badge painted in each library row →
  `ModernShutdownConfirmDialog(icon="play")`) and both WebApp clients
  (`.playBtn` badge → confirm sheet) ask the same question with the same
  wording, so a batch run always names batch + target device before it happens.

---

## 9. Data Flow Diagrams

### 9.1 Wake Packet Flow
```
User clicks "Wake Selected"
    → MainWindow._wake_selected()
        → WOLEngine.send_wake_packet(device_id)
            → ConfigManager.get_device_by_id(id)
                → _create_magic_packet(mac)  # 102-byte packet
                    → find_interface_for_device(device)
                        → get_local_interfaces()
                            → ipconfig parsing
                                → subnet match calculation
                                    → UDP socket (broadcast)
                                        → sock.sendto(packet, (IP, port))
```

### 9.2 Configuration Save Flow
```
User saves device dialog
    → ConfigManager.save()
        → _encrypt_devices(config)
            → crypto.encrypt_password(plaintext)
                → AES-256-GCM(nonce + key)
                    → base64 encoding
                        → json.dump to config.json (0o600 permissions)
                            → _decrypt_devices(config)  # in-memory stays plaintext
```

### 9.3 Scheduler Flow
```
Application starts
    → WOLEngine.start_scheduler()
        → threading.Timer(60, _run_scheduler_check)
            → every 60 seconds:
                → compare current time/day with each enabled schedule
                    → MATCH → emit schedule_fired(device_id, action)
                        → MainWindow._on_schedule_fired()
                            → send_wake_packet() OR remote_shutdown()
                                → add_log(action, status, message)
```

---

## 10. Version History (Selected Milestones)

| Version | Date       | Edition                    | Key Changes                                    |
|---------|------------|----------------------------|-------------------------------------------------|
| 2.7.4   | 2026-12-12 | Toolbar Order Edition (current) | Current version on **both lines** (desktop 2.7.4, mobile 2.7.4, Android `versionCode` 14, iOS build 12). **One *Verwalten* toolbar everywhere:** both WebView clients now render **Gerät hinzufügen · Von Host laden · Importieren · Exportieren** (previously *Importieren* came before *Von Host laden*), matching the desktop row add · load · *(push)* · import · export. **Desktop German label:** `device_manager.button.load` = **"Von Host laden"** instead of *Laden* — aligned with the mobile `manage.load` and the already-correct `load.title` / `merge.title.load`. **Picker ring no longer clipped:** the selected row in the *Von Host laden* candidate list carried an inline `outline:1.5px solid var(--accent)`; outlines draw *outside* the box, so `.panel{overflow:hidden}` cut it off left/right — replaced by the class `row64 pick on` with `box-shadow:inset 0 0 0 1.5px var(--accent);border-radius:10px` in both `app.css` copies (rule documented in §8.3). Built as `dist\Wake-on-LAN Manager WinInstaller.exe` (Inno `AppVersion` 2.7.4, manifest patched to `requireAdministrator`) and `dist_onefile\wolmanager-android-html-2.7.4-debug.apk`. Android unit suite 71 green; `tests/test_macos_support.py::TestRunPrivileged::test_success` fails on Windows only (it asserts a POSIX `/tmp/…wol-hs-*.sh` path) — pre-existing, unrelated |
| 2.7.3   | 2026-12-09 | Load from Host Edition (mobile line only) | ***Load from Host* on Android and iOS:** the *Verwalten* toolbar gained **Von Host laden**, fetching another PC's device list with the existing Host Service command `get_devices` (protocol **v12**, unchanged) and merging it into the phone's list. Two-step bottom sheet instead of the desktop `LoadDevicesDialog` wizard: **target step** (address datalist from known devices + status IPs, `RE_HOST`/`RE_IP` check, user/password prefilled from settings, a known device's user and the `getPassword` secret already held for that IP, `show-pass` toggle, values captured before every re-render) and a **checkbox merge list** (`new`/`update` pre-ticked, `unchanged` dimmed and disabled, filter box, per-row name/MAC/IP/user/enabled/watch/batch summary, `Neue · Aktualisiert · Übersprungen` footer, Apply counts the ticks). Bridge: `hostGetDevices({host,username,password})` → `{hostname,os,skippedInvalid,rows}` and `applyHostDevices({indices})` → `{added,updated,devices}`, plan cached in `Bridge.lastHostRows` (`stale` when Apply follows no fetch) — only the credentials cross the socket, all comparison data comes from the native side. New **`util/DeviceMerge.kt`** (and `Util/DeviceMerge.swift`) as a line-by-line port of `wol_app/device_merge.py`: **MAC (normalised) → IP (lower-cased) → exact name**, caps 64/253/64 chars, 8 watch entries, 20 batches, *empty incoming watch/batches keeps the local list*, `apply()` re-reads the current `password`/`apiKey` from the Keystore / Keychain because `saveDevice` blanks those fields in the snapshot — **mobile passwords and API keys never travel and are never overwritten**, and a host can never send them (`get_devices` omits them by design). `HostServiceClient` gained `getDevices()` with `MAX_DEVICES = 4194304` (mirrors the server's `MAX_RESPONSE_BYTES`), reusing the same NetworkGate / TLS-pin / no-proxy path as `status`, mapping `network_untrusted` / `no_config` / pre-v12 *"Unknown command"* to the four `load.err.*` toasts (same strings as the desktop `_error_text`); iOS reaches the raw envelope through a new `sendRaw`/`requestRawSync` pair without touching the `HostResult` enum. Four locale keys per language (de/en/fr/es), `bridge.js` demo stub simulates both calls, and **Push to Hosts (v13) stays desktop-only**. Tests: `DeviceMergeTest.kt` (6) inside the 71-test unit suite, `DeviceMergeTests` appended to `ValidationTests.swift` (7). Android `versionCode` 13, iOS `CURRENT_PROJECT_VERSION` 12, `MOBILE_VERSION` 2.7.3 |
| 2.7.2   | 2026-12-06 | Installer Config Choice Edition | **Reinstall prompt offers a config-file choice (Windows installer):** installing over an existing installation now shows a *Datenübernahme* page (Inno `CreateCustomPage`, radio buttons + edit/browse row) between the tasks page and *Ready to Install* — *vorhandene Daten behalten* (default, the old Ja), *Geräte aus einer Datei importieren* and *komplett neu starten* (the old Nein); a `devices.json` next to the setup is preselected when an installation exists, *Durchsuchen…* shells out to a hidden PowerShell `WinForms.OpenFileDialog` (Inno 6.7 has no file dialog in `[Code]`) and validates via `installer.exe --validate-config <path>` before *Weiter*; the import runs in `ssPostInstall` **after** `--fix-permissions` through `installer.exe --import-config <path>`, silent installs never show the page. Plus **an import never replaces passwords or API keys (shared merge rule):** `password` and `api_key` from a file are written for **new** devices only — `apply_rows()` gates both writes behind `row.action == ACTION_NEW` — so a matched entry (MAC → IP → name) always keeps its own secrets and the file can neither overwrite nor wipe them; applies identically to the *Verwalten → Importieren* wizard, *Load from Host* and the installer import (one `plan_merge`/`apply_rows` pipeline). Preview notes `password_note` = `kept` / `imported` / `skipped` (new locale key `merge.pw.skipped` in all four languages, reworded `merge.banner.file` + `merge.pw.*`, `setup.iss` `cfg_import_desc` reworded in all four installer languages). Tests: `tests/test_installer_config.py` (15: validate matrix, DPAPI import round-trip, secret retention on re-import, no duplicates, dispatch), `tests/test_device_merge.py` (`TestSecretRetention`: decryptable file password + API key never reach a matched entry; `kept`/`skipped` notes; new devices still receive both) |
| 2.7.1   | 2026-12-06 | Push & Batch Profile Edition | **Push the device list to other PCs (`set_devices`, Host Service protocol v13):** *Verwalten → Push to Hosts* (next to *Load from Host*) is a three-step wizard — targets (checkbox list of known hosts plus a manual tab, own machine listed but disabled, inline password prompt when a target has no stored Host Service password), per-target preview (target chips, `new / update / unchanged / invalid` rows with a per-device opt-out, grey *stays* rows for devices that only exist on the target) and a result page with per-target counters. `host_service_client.set_devices()` sends `devices` + `options`; on the host `apply_devices()` merges by **MAC (normalised) → IP (lower-cased) → exact name**, new devices get a fresh `uuid4`, `_apply_public_entry()` never accepts `password`/`api_key`/`id` from the wire and only overwrites `ip`/`username` when they are non-empty, `include_platform_watch` gates `os`/`os_confidence`/`watch_processes` and `include_batches` gates `batches`/`allow_batch`; nothing is deleted, unrelated `config.json` keys survive and the write is atomic (`config.json.push.tmp` + `os.replace()`). Guarded by authentication plus `NETWORK_GATE_COMMANDS` and `REPLAY_PROTECTED_COMMANDS`; `SET_DEVICES_LIMIT` = 200 and `MAX_REQUEST_BYTES` = 4 194 304 for that command; explicit errors `no_config` / `config_unreadable` / `config_unwritable` / `no_devices` / `too_many`, and a pre-v13 host surfaces as *update the Host Service*. The client plan reuses `plan_merge()` (`device_merge.py`) over `public_local_entries()`. New `PushDevicesDialog`, QSS `#mergeBannerWarn` / `#tagKeeps`, 47 locale keys in all four languages, `protocol/SPEC.md` §4.6 + `response-set_devices.json` + examples. Tests: `tests/test_set_devices.py` (32) plus gate/replay/schema/client updates (191 green across the five files). Plus **`run_batch` runs in the authenticated user's profile environment (Windows Host Service):** batches executed as the SYSTEM service account inherited `%USERPROFILE%`/`%APPDATA%`/`%LOCALAPPDATA%` of `C:\Windows\System32\config\systemprofile`, so per-user application data was invisible — Strata run configs referencing their engine as `component:...` (resolved under `%LOCALAPPDATA%\Strata\components\shapes\<shape>\engine`) failed with `shape_engine_missing` / exit 5 when started remotely while the same batch worked locally. New `user_batch_env(username, password)` re-logons the already-authenticated credentials (`logon_user_token()`, factored out of `validate_credentials`), resolves the profile folder via `GetUserProfileDirectoryW` (fallbacks: `ProfileList\<SID>` → `ProfileImagePath`, then `%SystemDrive%\Users\<user>`) and re-points `USERPROFILE`/`APPDATA`/`LOCALAPPDATA`/`USERNAME`/`HOMEDRIVE`/`HOMEPATH`; `run_batch_script()` gained an `env_overrides` parameter merged into the child environment. Any resolution failure is non-fatal (empty overrides = previous behaviour). Tests: `TestBatchProfileEnv` (6) + dispatch assertion in `tests/test_host_service_metrics.py` |
| 2.7.0   | 2026-12-05 | Inference Reachability Edition | **Client-side inference reachability check (desktop only, protocol unchanged):** the ⚡ bolt is computed **on the target** (the host service probes `127.0.0.1`), so a firewalled API port, an API bound to loopback only, a wrong port in the device entry and a key rejected from the outside were all invisible — everything read "API up" while this PC could not open a socket. New `wol_app/inference_probe.py` (Qt-free, `connect`/`http_get` injected for tests) probes each **watched** API port from this machine: TCP connect with 2 s timeout, then the existing v9–v11 contract — `GET /v1/models` with `Authorization: Bearer <key>` (v10) and `GET /metrics` with `Accept: text/plain` first (v11) — and classifies `ok` · `open_no_key` · `metrics_unreadable` · `key_missing` · `key_rejected` · `host_reject` · `not_api` · `unresolved` · `not_started` · `blocked_net` · `host_unknown` (plus the legacy `blocked`, same severity as `blocked_net`) through `VERDICT_SEVERITY` (a 401 is never an unreachable verdict), `worst_verdict()` per device, `watch_signature()` (sorted port list) as validity key. A connect failure alone is not a diagnosis, so `resolve_host_facts()` first asks the **target itself** (one ordinary `metrics` request, `get_metrics` injected, `HOST_FACTS_TIMEOUT_S = 4.0`): `port_facts()` turns `processes[].running`/`.api_port_open` into per-port facts and `verdict_for_connect_failure()` separates **`not_started`** (nothing listens there) from **`blocked_net`** (it listens there, this PC cannot connect) and **`host_unknown`** (target did not answer). A **403 on the device name** is `host_reject`: llama.cpp and Strata both enforce a DNS-rebinding guard, and the probe re-dials the **literal IP with its own `Host` header** — that answers 200, proving the endpoint is healthy while only the name is untrusted (remedy: `allowed_hosts` / `STRATA_ALLOWED_HOSTS`, or store the IP). `http.client.HTTPConnection` has **no** `server_hostname` argument before Python 3.13 and sending the rejected name as `Host:` still 403s, so neither is used. `ManageView` section 3 *Inferenz-Erreichbarkeit*: `InferenceCheckRow` per device with a watched port **and a configured Host Service** (`_has_host_service()`, same gate as `DevicesView._inference_targets()`; devices without it are named in `modern.manage.infer.info.nohost` instead of being probed — without the target's answer the verdict would be a guess) (`dot · name · IP · :ports · masked key · verdict · ℹ️`), `InferenceDetailsDialog` with the six steps per port (`host_step_text()` first, then address/TCP/models/key/metrics, via `probe_step_lines()` + `verdict_hint()` remediation hints, single source for dialog and clipboard report), counters line (`modern.manage.infer.summary` with `{ok}`, `{keys}`, `{off}`, `{bad}` — note the placeholder names: `Translations.tr(key, …)` makes `{key}` illegal), **Bericht kopieren** (translated plain text, key masked), single-flight `metrics_worker.InferenceCheckWorker` (4 devices in parallel, `device_ready(str, result)` repaints a row as soon as it is through, `cancel()` only stops collecting), auto-run once per app session on the first `showEvent`. Persistence: `ui.inference_check[device_id] = {ts, verdict, sig, ports, host}` with `ConfigManager.set/get/clear_inference_check()`, `inference_check_age_s()`, `reachability_verdict(device_id, watch_sig)` (exact signature match + 24 h `CHECK_MAX_AGE_S`, falls back to the worst stored port verdict) and `inference_check_blocked(device_id, watch_sig)` = `is_unreachable(verdict)` over `VERDICTS_UNREACHABLE = ("blocked_net", "blocked", "unresolved")`, the raw response cached in `ManageView._infer_results` and dropped with the device. Bolt overlay: `devices_view.apply_reachability_verdict(state, verdict)` (map `_REACHABILITY_BOLT`, `apply_blocked_verdict()` kept as a legacy wrapper) degrades only host-side "API answers" states (active/idle/warn/warn_key) — to `blocked_net` for an unreachable endpoint and to `not_started` when the target itself reports the watched service down — never `hidden`/`None`, and `host_reject`/`host_unknown` leave the host-side state alone. `status_pill._BOLT_NAMES` maps `blocked_net`/`blocked` → `#pillBoltBlocked` (`_bolt_url(danger, slash=surface_hover)`) and `not_started` → the existing `#pillBoltWarn` (amber `#f59e0b`, hollow tray ring in `modern_theme._INFER_TRAY_COLORS`), tooltips `modern.devices.infer.blocked` / `.not_started`; `ManageView.inference_check_changed` → `DevicesView.refresh_inference()` and `_apply_inference_result()` re-overlays on every interval sweep. Approved prototype: `design_prototype/Inferenz_Reichweite_Prototyp.html`. Tests: `tests/test_inference_probe.py` (34, incl. `TestHostFacts` and `TestRealHttpGet` against a real local `http.server`), `tests/test_devices_view.py::TestInferenceReachabilityBolt` (10), `tests/test_modern_ui.py::TestInferenceCheckSection` (8), `tests/test_config.py::TestInferenceCheckStore` (9), `tests/test_metrics_worker.py::TestInferenceCheckWorker` (6). Android/iOS stay on 2.5.3, but both WebView clients gained the per-device **API-Key (Dashboard)** field (Keystore/Keychain storage, `api_key` on `metrics`, details in §8.3) |
| 2.6.1   | 2026-11-18 | Modern UI Edition | **The classic UI is gone — the "Dark Control Center" is the only interface on every platform.** Deleted `main_window.py` and the dialogs only it used (`device_dialog.py`, `settings_dialog.py`, `log_dialog.py`, `network_scan_dialog.py`, `schedule_dialog.py`) plus the classic-only `UpdateInfoDialog`/`UpdateErrorDialog`; `run.py` now calls `run_modern_window()` unconditionally (no `sys.platform` branch), with AppUserModelID `WakeOnLAN.Manager.Modern`. The layout switch disappeared with it: `ui.layout_mode` / `ui.layout_mode_user_set`, `ConfigManager.get/set_layout_mode()`, `read_ui_mode_from_registry()` + `_apply_installer_ui_mode()`, the installer's `HKLM\SOFTWARE\Wake-on-LAN Manager\UiMode` write and its *Modern app / Classic app* tasks, and the Settings combo box with its restart prompt — 7 locale keys removed from all four files. The two pure validators the modern settings screen had imported from the classic dialog moved to `utils.py` (`validate_broadcast_ip` / `validate_port`); `app_icon_for_mode()` / `update_shortcut_icons()` went away because every shortcut now uses `icon_modern.ico`. **Upgrade hygiene:** `installer.py::remove_obsolete_ui_mode_value()` deletes the stale `UiMode` value in the pre-install cleanup; a leftover `ui.layout_mode` key in an existing `config.json` is simply ignored by the deep merge (no migration). Packaging: six `hiddenimports` removed from both specs, `build_deb.sh` no longer excludes classic files, `fix_taskbar_icon.ps1` always uses `icon_modern.ico`. Tests: `tests/test_layout_mode.py` deleted, classic-dialog tests removed |
| 2.5.4   | 2026-11-14 | Tray Inference Dot Edition | **Inference dot on the tray icon (desktop only):** the close-to-tray icon now reports the inference state of the **local machine** — the device the cards mark `(ich)` — as a dot at the icon's bottom right, overlaid in code (`modern_theme.tray_icon_with_inference(base, state)`, no new icon files) with the card badge's colours: llama orange `#f97316` = a job is running right now, grey `#9aa0ab` = server up and ready but idle (same grey as the card's idle bolt), amber = API port reachable but activity unmeasurable, `hidden`/`none` leaves the icon plain. `warn` is a **hollow amber ring** instead of the card's struck bolt (a 3 px strike vanishes at 16 px — the form carries the difference, colour-blind-safe like the bolt's strike). Semantics: grey answers *„kann gerade Jobs annehmen?"*, orange answers *„verarbeitet gerade einen Job?"*. `DevicesView` gained `refresh_inference_single(device_id)` (single-target sweep through the extracted `_start_inference_sweep(targets)`), `local_inference_target_id()` and an `inference_state_changed(str, str)` signal emitted only when a verdict actually changes; the main window maps it to a repaint only while it matches the tracked device (other devices' verdicts are ignored — the tray never aggregates). A `QTimer` (interval `ui.inference_interval_ms`, floor 1 s) polls **only while the window is hidden** and only that one device; on hide the cached verdict is shown immediately (`inference_state_for`). The tooltip gains a second `tray.infer.*` line naming the device (de/en/fr/es). **Follow-up in the same release — the dot's subject is always the local machine:** it first tracked the last dashboard device (session-only, then persisted as `ui.tray_infer_device`), which left the dot missing after a restart and following the wrong device after dashboard switches; all of that is gone. `DevicesView.local_inference_target_id()` picks the watched device whose IP is in `network_scanner.get_local_ips()` — the exact `(ich)` detection of the device cards — `_start_tray_inference_poll` resolves it on every hide and `_tick_tray_inference_poll` re-resolves it on every tick (device edits while hidden take effect), and opening a dashboard never moves the dot. No local watched device ⇒ no dot and no timer. Approved prototype: `design_prototype/Tray_Inferenz_Prototyp.html`. Tests: `tests/test_tray_quit.py::TestTrayInferenceDot` + `::TestTrayInferenceOverlayDrawing` (pixel assertions), `tests/test_devices_view.py::TestInferenceSingleSweep` |
| 2.5.3   | 2026-11-08 | Batch Play Edition | **Running a batch asks first — on every client (desktop, Android, iOS), matching the Apple Watch:** the Watch already had a `play.fill` badge per batch row plus a `BatchRunConfirmView` Ja/Nein prompt, while the desktop dashboard and both WebView apps started the batch on the first tap. **Desktop** (`wol_app/views/dashboard_view.py`): `BatchListWidget` paints an accent ▶ badge at the right of every row (`PLAY_BADGE_SIZE` / `PLAY_ROW_INSET`, `_play_badge_rect()` + `_draw_play_badge()` from `paintEvent`, hit-tested in `mousePressEvent` — painting instead of a delegate keeps the `QListWidget#batchList::item` QSS and the InternalMove drag path intact), emits `play_requested`, and selects the row first because the desktop runs the *editor* content while Watch/mobile run the *stored* batch by id. The run flow is split into `_run_batch_row` → `_batch_run_precheck` → `_confirm_and_run_batch` → `_start_batch_run`, `_update_run_enabled()` also dims the badge via `set_run_enabled()` when the device forbids batches. `ModernShutdownConfirmDialog` gained an `icon` parameter (`"power" | "play" | "none"`, new `_play_icon_pixmap()`) so the prompt shows the play glyph. **Mobile** (both WebApp copies in lockstep): `.playBtn` per `.batchRow` (`data-act="batch-play"`, `.off` when `!d.allow_batch`, `<button>` so the drag `pointerdown` ignores it), `requestRunBatch(pb, pd)` opens the confirm sheet with `.playIcon`, `runBatch(pb, pd)` takes the pair. New keys `modern.dashboard.batch.run.title/.run.message` (de/en/fr/es) and `batch.run.title/.message` in both WebApps (fr „lot", es „lote" like the Watch). Tests: `tests/test_dashboard_view.py::TestBatchRunConfirm` (9); both mobile flows checked end-to-end in a browser (demo mode). Android `versionCode` 11, iOS `CURRENT_PROJECT_VERSION` 10 (the pbxproj had drifted to 9 from the last Mac build while `project.yml` still said 7 — both now say 10) |
| 2.5.2   | 2026-10-08 | Metrics Timeout Edition | **`/metrics` gets its own timeout (host services, both platforms):** a watched Strata server ran, `/v1/models` answered, yet the device card stayed on the amber struck-through `warn` bolt — every loopback probe shared `WATCH_MODELS_TIMEOUT_S` (0.6 s), and `/metrics` is the one endpoint the *server* has to assemble (GPU sampling via NVML + psutil), so it answered just after the probe had given up and `requests_active` was simply absent. New `WATCH_METRICS_TIMEOUT_S = 2.0` threaded through a new `timeout` parameter of `_http_get_loopback()`; only the three `/metrics` hits use it (`_fetch_api_activity`, `_fetch_model_metrics`, the `/metrics` leg of `_probe_api_identity`), while `/v1/models`, `/health` and `/props` keep 0.6 s so an unreachable host is still detected fast. The `warn` bolt tooltip (all four locales) now names the slow-answer case and points at the host-service update, and the manual gained a *„Der durchgestrichene Blitz"* troubleshooting section with a `curl -w "%{time_total}"` latency check. Tests: `tests/test_host_service_metrics.py::TestMetricsTimeout`, `tests/test_protocol_schema.py::test_linux_core_matches_watch_timeouts`; constant documented in `protocol/SPEC.md`. **Follow-up in the same release — the timeout was not the real cause:** the live server answered `GET /metrics` in 2–70 ms, and probing it the way the host service does (`Accept: text/plain, application/json`) revealed a **content-negotiated body**: Strata 0.1.40+ returns its JSON object for `Accept: application/json` but **Prometheus text** with `vllm:`/`strata:` gauge names for text/plain, and the parser only knew the `llamacpp:` pair, so `requests_active` was dropped on a perfectly readable server. Both cores now fall back to `vllm:num_requests_running` + `vllm:num_requests_waiting` for activity, read `strata:live_prefill_tok_s_mean` / `strata:live_tok_s` for the two throughputs and `vllm:prompt_tokens_total` + `vllm:generation_tokens_total` for the token sum, llama.cpp names always winning. Verified against the live body (`requests_active` 1, `total_tokens` 1462348). Tests: `TestRequestsActive` vLLM cases, `TestModelThroughput` vLLM-naming cases, `test_protocol_schema.py::test_linux_core_matches_metrics_gauge_patterns`; SPEC §`requests_active` and the manual's troubleshooting list extended (now four causes) |
| 2.5.1   | 2026-10-04 | API Key & Second-Launch Edition | **API key for protected inference servers (host protocol v10):** an inference API started with a key (llama.cpp `--api-key`, Strata `API_KEY`) answers **401** to every loopback probe, so `requests_active` stayed absent and the badge amber; the device dialog gained an *API-Key (Dashboard):* field, stored encrypted per device (`"api_key"` with an explicit `enc:` marker, carried through export/import) and sent as `api_key` on the `metrics` requests that carry `watch`. Host side `_sanitize_api_key()` drops (never truncates) values outside printable ASCII or longer than `WATCH_API_KEY_MAX_CHARS` (128) because the value ends up in a header, and it is used only for the service's own loopback probes — it is **not** the device login. **Second launch raises a minimized window (desktop, single instance):** with `ui.allow_multiple_instances: false` a start while the app is minimized only reached the running (background) process — the window stayed in the Windows taskbar / in the macOS Dock. `utils.force_window_foreground(widget)` is now called by `bring_to_front()` in both layouts: Windows attaches the input thread of the foreground window (`AttachThreadInput` + `SetForegroundWindow`, bypassing the foreground lock that only flashes the taskbar button); macOS resolves the `NSWindow` behind `winId()` (which is the `QNSView`), `deminiaturize:`s it and activates the app (`activateIgnoringOtherApps:` + `NSRunningApplication.activateWithOptions:`, via PyObjC — new `pyobjc-framework-Cocoa` marker dependency, bundled through the spec's `hiddenimports` — with a ctypes `objc_msgSend` fallback so a plain venv behaves identically). A second macOS launch does not even reach the socket: LaunchServices re-activates the running app and sends a reopen Apple Event, so `utils.install_macos_reopen_handler()` subclasses `QCocoaApplicationDelegate`, answers `applicationShouldHandleReopen:hasVisibleWindows:` with `bring_to_front()` and forwards to Qt's implementation via `objc.super` (installed from `run_modern_window()`). Maximised windows are left untouched (only an iconic/miniaturised window is restored). Tests: `tests/test_macos_support.py::TestSecondLaunchRaise`, `::TestReopenEventHandler` |
| 2.5.0   | 2026-10-03 | Inference Badge Edition    | **Inference badge (desktop only, host protocol v9):** a lightning bolt inside the status pill — left of the online dot, in the card *and* the list row — shows whether a watched API server on the host is processing requests *right now*: new `requests_active` field per watch entry (`_fetch_api_activity` sums llama.cpp `llamacpp:requests_processing` + `requests_deferred`, or maps JSON `live.queued`/`live.state`/`live.tok_s` to 1/0), fetched in the same `_watched_processes` pool (one extra `GET /metrics`). Orange = job running, dimmed = server idle, amber = API up but unmeasurable, hidden on pre-v9 hosts. Own **interval drop-down** (5/10/15/30 s, default 10 s) in the devices toolbar (`ui.inference_interval_ms`), `metrics_worker.InferenceSweepWorker` single-flight sweep (skips credential-less / watch-less / offline devices). Windows + Linux/macOS host service both at protocol v9; `protocol/` schema + SPEC updated. Follow-up fix: a **closed** watched API port no longer shows the amber `warn` bolt — the server being off means there is nothing to report, so the badge is simply hidden (`derive_inference_state` returns `"hidden"`, a real verdict that clears a previously shown bolt); amber is reserved for an open port whose `/metrics` is unreadable (badge precedence active > warn > idle > hidden). Second follow-up: amber (`#f59e0b`) sat too close to llama-orange (`#f97316`) to tell `warn` from `active` at 15 px, so the `warn` bolt is now **drawn with a diagonal strike through it** (`_bolt_url(..., slash=surface_hover)` — knockout stroke in the pill surface colour, then the strike in the badge colour); colour is unchanged, the glyph carries the difference, which also keeps it colour-blind-safe |
| 2.4.0   | 2026-10-02 | Platform Edition           | Platform work is **desktop-only** (Windows/Ubuntu/macOS — see the two release lines `__version__` / `MOBILE_VERSION`): status/platform **pill** in card *and* list (`widgets/status_pill.py`), **automatic platform backfill** for stored devices (`app_core.OsDetectWorker`, new `os_confidence` device key, `MACOS_NAME_HINTS` tie-break), Remote buttons **routed per platform** (`remote_desktop.resolve_remote_protocol()` → `mstsc` for Windows, TurboVNC for macOS/Linux via `utils.launch_vnc`, password only via clipboard) and the **settings screen regrouped** (Network / Appearance / Remote access / Misc, former *Remote Einstellungen* integrated). The Android/iOS clients (also 2.4.0, `versionCode` 8) got the **same settings grouping** without new fields — section 8.0.1 |
| 2.3.7   | 2026-09-11 | Mobile Refinement Edition  | 2.3.x series: **macOS port (Apple Silicon, unsigned .dmg + launchd/PAM Host Service, section 8.4)**, Android HTML WebView client `android_html/` (2.3.0, native Compose app removed in 2.3.1), iOS app with `Ipv4Resolver`, Remote Desktop via Windows App URI (2.3.3, fullscreen-only on mobile since 2.3.5), Wi-Fi-only network scan (2.3.4), dashboard swipe between devices, password sync for devices sharing a user, `watch_processes` in export, close-to-tray + single-instance settings, token/s display in dashboard, **batch library drag & drop reorder** (desktop `BatchListWidget` + Android/iOS title-only list with grip, section 8.3) |
| 2.3.0   | 2026-09-08 | Android HTML Edition       | Standalone Android client (`android_html/`): WebView shell + Kotlin bridge, Host Service protocol v4 dashboard, batch console, network scanner, schedules, CSV/JSON log export; `devices.json` compatible with Windows |
| 2.2.3   | 2026-09-08 | Hostname Fix Edition       | Status ping resolves host names to IPv4 first (`resolve_ipv4_all` in `utils.py`, `ping -4`): Windows preferred AAAA records (IPv6 replies lack `TTL=` → false offline) and a Fritz!Box may return several A records (stale DHCP lease + current) in nondeterministic order — every candidate is now probed until one replies; unresolvable names report `unknown` with a resolve hint; `send_wake_packet` interface selection also resolves names |
| 2.2.2   | 2026-09-06 | Ubuntu Port Edition        | Native Ubuntu/Linux support: `.deb` package (`packaging/`), systemd/PAM Linux Host Service (protocol v4: metrics, watched processes, llama.cpp models), `xfreerdp` Remote Desktop with fast-exit retry; platform shims for crypto (file master key), theme (gsettings) and RDP dispatch; cross-platform ping reply detection (case-insensitive `ttl=`); fixed UI font stack (color emoji + text) for Qt 6.4 |
| 2.2.1   | 2026-09-05 | Service Watch Edition      | Remote Desktop fast-exit retry: `mstsc` process is monitored; an exit within 10 s with a stored password (xrdp/Ubuntu black-screen pattern) prompts the user and reconnects without the stored password (`TERMSRV/<host>` deleted first, `prompt for password:i:1`), logged as `RDP/WARNING`; all `.rdp` files set `use redirection server name:i:1` (required by xrdp) |
| 2.2.0   | 2026-09-04 | Service Watch Edition      | Watched processes on the dashboard (up to 8 per device): live status chips (green/amber/grey), services panel with PID/uptime/RAM/CPU + llama.cpp model, `:port` loopback probing, "⚡ Inference active" GPU heuristic, device-dialog field `watch_processes`; host service protocol v3 (`metrics` + `watch` → `processes` map, back-compatible) |
| 2.1.0   | 2026-09-03 | Dashboard Edition          | Per-device dashboard (CPU/RAM/GPU/VRAM ring gauges + sparklines, 2–10 s polling, NVIDIA-only GPU via nvidia-smi), remote batch execution with per-device library + console, host service protocol v2 (`metrics`/`run_batch`, double opt-in gating via `--enable-batch`), 📊 tile in devices view (no sidebar entry), cancellable socket workers |
| 2.0.0   | 2026-09-01 | Modern UI Edition          | Modern "Dark Control Center" sidebar layout (Devices/Manage/Schedule/Logs/Settings/About screens), installer UI-mode choice, display mode (dark/light/auto), Devices screen with card/list dual view and sort drop-down |
| 1.10.0  | 2026-08-22 | Search & Remote Desktop Edition | Remote Desktop sessions (fullscreen/window), device search in main window/device manager/scanner/schedules |
| 1.6.0   | 2026-08-05 | Improvement Edition        | Lazy permissions fix, logging module, thread tracking, parallel wake/ping |
| 1.5.1   | 2026-07-21 | Scheduler Fix Edition      | Scheduler reliability improvements              |
| 1.5.0   | 2026-07-19 | Installer Pro Edition      | Professional installer with registry integration|
| 1.3.3   | 2026-07-18 | Console Flash Fix Edition  | Fixed console flash on startup, icacls syntax    |
| 1.3.2   | 2026-07-18 | Permission Fix Edition     | Fast-path permission checks, reduced timeouts    |
| 1.3.1   | 2026-07-18 | Security Hardened Edition  | Full security audit, 15 risks remediated         |

---

## 11. Environment Variables

| Variable       | Effect                                       |
|----------------|----------------------------------------------|
| HEADLESS_MODE  | Disables background threads (status worker, update checker, scheduler); intended for test/CI environments |
| WOL_WATCHDOG   | Opt-in GUI freeze diagnostics (`1`/`true` or seconds, default 5 s). A monitor thread watches a GUI-thread heartbeat; when the window stops responding, all Python thread stacks are dumped to `%LOCALAPPDATA%\WakeOnLAN\wol_watchdog.log` (once per hang). Implemented in `wol_app/watchdog.py`, started via `maybe_start_watchdog(app)` in `main()`. |

---

## 12. File Permissions Model

| Path                                  | Permission | Purpose                              |
|---------------------------------------|------------|--------------------------------------|
| `~/.wol_app/`                         | 0o700      | Owner-only directory access           |
| `~/.wol_app/config.json`              | 0o600      | Owner read/write for config data      |
| `~/.wol_app/master_key.dat`           | (default)  | DPAPI-protected binary blob           |

---

## 13. Known Dependencies Matrix

| Package         | Minimum Version | Purpose                            |
|-----------------|-----------------|------------------------------------|
| Python          | 3.10            | Runtime requirement                |
| PyQt6           | 6.6.0           | GUI framework                      |
| cryptography    | 41.0.0          | AES-256-GCM encryption             |
| psutil          | 5.9.0           | Host-service CPU/RAM metrics (dashboard) |
| pywin32         | 306             | WOL Host Service (Windows service) |
| PyInstaller     | (any recent)    | Packaging to standalone EXE        |

All other imports are from the Python standard library (`json`, `socket`, `subprocess`, `threading`, `ctypes`, `urllib`, `uuid`, `datetime`, `tempfile`, `os`, `sys`, `logging`). `psutil` is imported lazily inside `collect_metrics()`; both host-service specs list it in `hiddenimports`.

---

## 14. Glossary

| Term                    | Definition                                                      |
|-------------------------|-----------------------------------------------------------------|
| WoL                     | Wake-on-LAN: network protocol to power on a computer via magic packet |
| Magic Packet            | 102-byte UDP datagram (6×FF + 16×MAC address)                   |
| DPAPI                   | Windows Data Protection API for user-level key encryption       |
| AES-256-GCM             | Advanced Encryption Standard, 256-bit key, Galois/Counter Mode  |
| CIDR                    | Classless Inter-Domain Routing notation for subnet addresses     |
| Broadcast IP            | Network address (typically 255.255.255.255) for UDP broadcast   |
| ICMP Ping               | Internet Control Message Protocol echo request for reachability |
| UAC Elevation           | Windows User Account Control privilege elevation                |
| CREATE_NO_WINDOW        | Windows subprocess flag to suppress console window creation     |

---

*This document was generated in Open Knowledge Format (OKF) v1.0 and serves as the authoritative knowledge source for the Wake-on-LAN Manager project.*
