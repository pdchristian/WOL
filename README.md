# Wake-on-LAN Manager

**Version 2.7.4 - Toolbar Order Edition**

A modern GUI application (Windows · Ubuntu · macOS) for sending Wake-on-LAN magic packets to devices on your local network.

> **New in 2.7.4:** **One *Verwalten* toolbar everywhere.** The buttons now read **Gerät hinzufügen · Von Host laden · Importieren · Exportieren** on Windows · Android · iOS (on mobile *Importieren* came first before), and the German desktop button says **Von Host laden** instead of just *Laden* — the same wording the mobile clients and the wizard title already used. On the phone the selected device in the *Von Host laden* list now shows its highlight ring fully: it was an `outline`, drawn outside the row, so the panel clipped it left and right. *Load from Host* itself arrived on Android · iOS with mobile 2.7.3 — the phone fetches the device list of another PC (Host Service protocol **v12**) right on the phone: address from the network-scan / status chips (or typed by hand), user and password, then a **checkbox list** that pre-ticks every **new** and **updated** entry and dims the unchanged ones — the compact mobile sibling of the desktop import wizard. Same merge rules as everywhere (**MAC → IP → exact name**), **passwords and API keys never travel and are never overwritten** (the Host Service never sends them, and the phone re-reads its own from the Keystore / Keychain when applying). Hosts older than v12 are reported as *update the Host Service*; **Push to Hosts** (v13) remains desktop-only.
> **New in 2.7.2 (mobile):** **The Android · iOS line now matches the desktop — version 2.7.2.** The device card's mono line shows the **loaded model** instead of the MAC (first model + `+N`, full list in the tooltip), the **inference bolt** moved into the mobile card next to the status dot (pulsing = job running, dimmed = idle, amber struck-through = unmeasurable, hidden = watched port closed — Host Service v9 `requests_active`, same 20-s sweep, no extra requests), and saving a device now also asks whether the **API key** should be applied to all other devices — both secret prompts (password + key) run in sequence, counted natively so stored keys never cross the bridge.
> **New in 2.7.1:** **Push your device list to other PCs (desktop only, Host Service protocol v13)** — the *Verwalten* screen now has **Push to Hosts** next to *Load from Host*: tick one or several known hosts (or add an address by hand), review **per target** what would be added, updated or left alone, and send. The merge matches devices the same way the import wizard does — **MAC → IP → exact name** — so an existing entry keeps its **id, password and API key**: only public fields travel (name, MAC, IP, user, platform, watched processes, batches), and a `password`, `api_key` or `id` arriving from the network is **rejected**, never stored. **Nothing is ever deleted** — devices that exist only on the target survive, and the target's other settings, schedules and batches are untouched. Targets without a stored Host Service password ask for it inline when ticked; your own machine is listed but disabled. Older hosts answer *“update the Host Service”* instead of failing silently.
> **New in 2.7.0:** **Inference reachability check (desktop only)** — the *Verwalten* screen gained a third section that probes every watched API port **from the PC you are sitting at**: TCP connect, `GET /v1/models` (with `Authorization: Bearer <key>` when a key is stored) and `GET /metrics`, 2 s per phase. The Host Service can only measure its **own loopback**, so this is the half that finally shows a **firewalled port, an API bound to 127.0.0.1 only, a wrong port number or a rejected API key**. Because a silent port proves nothing by itself, every device is asked about **itself** first (one `metrics` request to its Host Service: does the watched process run, does its port listen *there*), and that is what separates the two answers you act on differently: **service not started** (amber — start it, there is nothing to unblock) from **service started, but not reachable from this PC** (red — firewall, or a loopback-only bind). The other verdicts: reachable · open without key · key rejected · server rejects the host name (403 DNS-rebinding guard; the same endpoint answers under its IP) · not an API · name unresolvable. The ℹ️ sheet lists all six steps with the concrete thing to fix, and **Copy report** puts the whole result on the clipboard — with the key masked to its last four characters. Two bolt states follow from it: **red struck-through** = up over there, unreachable here; **amber struck-through** = the watched service is not running on the target. Only devices whose Host Service is configured (user + password) are probed — without its answer the check would be guessing. It runs once per app start when *Verwalten* is first opened, and its verdicts are stored per device for 24 h (dropped as soon as the watched ports change).
> **New in 2.6.0:** **the classic UI is gone** — the **"Dark Control Center"** (sidebar layout) is now the only interface on Windows · Ubuntu · macOS. `run.py` starts it unconditionally; the old window with the menu bar and its dialogs (`device_dialog`, `settings_dialog`, `log_dialog`, `network_scan_dialog`, `schedule_dialog`) was deleted, and so was the design choice: no *Modern app / Classic app* installer task, no `UiMode` registry hint, no **Settings → Design** drop-down and no restart prompt any more. Existing installs keep working — a stale `ui.layout_mode` entry in `config.json` is ignored, and the installer removes the obsolete registry value.
> **New in 2.5.3:** **Batches now ask before they run — on every client.** The Apple Watch already had a play button per batch and a confirmation prompt; the desktop dashboard (Windows · Ubuntu · macOS) and both WebView apps (Android · iOS) got the same flow: a ▶ badge in every batch row opens a Ja/Nein prompt naming the batch and the device, and nothing runs until it is confirmed. If the device forbids batches, the badge is dimmed and the prompt is skipped with a hint.
> **New in 2.5.2:** **Inference activity is now measurable on vLLM-style servers too** — many OpenAI servers **negotiate the `/metrics` format**: `Accept: application/json` returns a JSON object, `Accept: text/plain` returns Prometheus text. The Host Service asks for text first, so it read a body whose gauge names (`vllm:num_requests_running` / `vllm:num_requests_waiting`, `strata:live_tok_s`, `vllm:prompt_tokens_total`) it did not know, and the device card stayed on the amber struck-through bolt although the server was perfectly readable. The `/metrics` probes additionally understand those names now (llama.cpp names keep precedence) and also got their own **2 s** timeout (`WATCH_METRICS_TIMEOUT_S`, was 0.6 s) because the body is built server-side; the cheap probes stay at 0.6 s. Requires an updated **WOL Host Service** (Windows · Ubuntu · macOS).
> **New in 2.5.1:** **Second launch raises the minimized app (desktop)** — with *only one instance* allowed (default) and the window minimized, starting the app again now opens it out of the taskbar (Windows) / out of the Dock (macOS) instead of only flashing the button. Implemented platform-correctly in `utils.force_window_foreground()` (Windows `AttachThreadInput` + `SetForegroundWindow`; macOS `NSWindow.deminiaturize:` + app activation, PyObjC with a ctypes fallback). On macOS a second launch never starts a second process — LaunchServices re-activates the running app — so `utils.install_macos_reopen_handler()` hooks the Cocoa *reopen* event and runs the same raise code there.
> **New in 2.5.1:** **API-key-protected inference servers** — if the inference API is started with a key (llama.cpp `--api-key`, Strata `API_KEY`), enter it under *API-Key (Dashboard):* in the device dialog; the Host Service then sends `Authorization: Bearer <key>` on its loopback probes and the bolt reports real activity instead of staying amber. Stored encrypted per device, with a "apply to all devices?" prompt on save. Requires Host Service **protocol v10**
> **New in 2.5.0:** **Inference badge (desktop only)** — a lightning bolt inside the status pill (left of the online dot, in the card *and* the list row) shows whether a watched API server on the host is running an inference job **right now**: the Host Service reports a fresh `requests_active` count per watch entry (protocol **v9** — llama.cpp `requests_processing` + `requests_deferred`, or JSON `live.*` for other OpenAI servers). Orange = job running · dimmed = server idle · amber = API port open but unmeasurable · hidden when the watched server is off (port closed) or on older hosts. A new **interval drop-down** (5/10/15/30 s, default 10 s) in the devices toolbar controls how often it polls. Requires the updated **WOL Host Service** (Windows · Ubuntu · macOS).
> **New in 2.4.0:** **Platform-aware remote access (desktop only)** — every device card and list row now shows the detected operating system next to the online dot (`🪟 Windows` / `🍏 macOS` / `🐧 Linux`, `~` marks an estimate, `❓` when nothing was detected), and the Remote buttons open the right client for that platform: **Remotedesktop (`mstsc`) for Windows, TurboVNC for macOS/Linux** — configurable per platform in the regrouped **Settings → Remote access** screen (the former *Remote Einstellungen* menu is now part of Settings). Devices stored without a platform are **fingerprinted automatically** at startup (passive TTL/SMB/name/OUI probes, results persisted). The **Android and iOS** apps move to 2.4.0 as well and their Settings screen is **grouped the same way** (*Network* · *Appearance* · *Miscellaneous*) — no new settings on mobile.
> **New in 2.3.6:** **Apple Watch app** (watchOS 10+, companion to the iOS app) and **security hardening** — Remote Desktop credentials are never written to the temporary `.rdp` file again (Windows Credential Manager / `mstsc` prompt only) with a per-device **certificate-verification level** (default *warn*), and **privileged host-service commands are read-only on public networks**. Plus: **token throughput (tokens/s)** in the dashboard model line, a **power button on the list view** and dashboard navigation buttons, **unified version numbering** across all apps, and assorted fixes.
> **New in 2.2.3:** **Hostname status fix** — devices configured with a host name (e.g. `blade-18` or `blade-18.fritz.box`) are now resolved to IPv4 before the status ping. Windows preferred the AAAA record when the router (e.g. a Fritz!Box) publishes IPv6, and IPv6 replies carry no `TTL=` token the reply detector relies on; additionally every A record is probed, so a stale DHCP lease next to the current address no longer masks an online device. Unresolvable names report *unknown* with an explicit hint instead of a misleading *offline*.
> **New in 2.2.2:** **Ubuntu / Linux support** — the app now runs natively on Ubuntu (Modern UI) with a `.deb` package, a systemd-based **Linux Host Service** (protocol v4: metrics, watched processes, llama.cpp models — PAM-authenticated), and `xfreerdp`-based Remote Desktop with the same fast-exit retry. Also: cross-platform ping reply detection (case-insensitive TTL) and a fixed UI font stack so emoji icons and text render correctly on Qt 6.4.
> **New in 2.2.1:** **Remote Desktop auto-retry for xrdp/Ubuntu hosts** — if a session with a stored password closes within 10 seconds (black screen, window vanishes), the app offers to reconnect **without the stored password** so it can be typed directly into the Remote Desktop prompt.
> **New in 2.2.0:** **Watched processes / service status** on the dashboard — watch named processes (e.g. `llama-server.exe`) on the target and see live status chips, PID, uptime, RAM/CPU, API-port reachability and the loaded llama.cpp model. Configured per device directly in the device dialog. Requires **WOL Host Service protocol v3** (older hosts simply hide the panel).
> **New in 2.1.0:** a per-device **Dashboard** — live **CPU / RAM / GPU / VRAM** gauges with rolling sparklines plus **remote batch execution** (per-device script library, console output, exit code & duration). Opened via the 📊 tile on each device (no sidebar entry). Requires the updated **WOL Host Service** (protocol v2); batch runs need a double opt-in (per-device checkbox + `--enable-batch` on the target).
> **New in 2.0.0:** a redesigned **Modern UI** ("Dark Control Center") with a sidebar and four native areas — *Geräte* (device status cards or device list), *Verwalten* (device management + network scan), *Zeitplan* (schedules) and *Protokolle* (activity log) — plus native *Einstellungen* and *Über* screens. It is now the **only** UI: the classic window and the design selection in the installer/Settings have been removed.

🔒 **Security Note:** Passwords are encrypted with AES-256-GCM (DPAPI-protected master key), legacy plaintext passwords are auto-re-encrypted on load, and all subprocess calls use `shell=False` with input validation. See [SECURITY.md](SECURITY.md) for details.

## Features

- **Modern UI (new in 2.0.0)** — A redesigned "Dark Control Center" layout with a sidebar and native *Geräte* / *Verwalten* / *Zeitplan* / *Protokolle* / *Einstellungen* / *Über* screens (dark or light display mode). The *Geräte* screen offers a **card view and a list view** (toggle icon) plus a **sort drop-down** (name / IP / status)
- **Device Dashboard (new in 2.1.0)** — Per-device live metrics (CPU / RAM / GPU / VRAM ring gauges + rolling sparklines, hostname & uptime, configurable 2–10 s polling) and **remote batch execution** with a per-device script library, console output (stdout/stderr, exit code, duration) and cancellation. GPU/VRAM via `nvidia-smi` (NVIDIA only, "n/a" otherwise). Opened via the 📊 tile on each device — no sidebar entry. Batch runs are double-gated: a per-device checkbox plus `--enable-batch` on the target host (SYSTEM privileges!)
- **Watched processes / service status (new in 2.2.0)** — The dashboard can watch named processes on the target (e.g. `llama-server.exe`) and shows a live **status chip** in the header plus a **Services panel** (PID, uptime, process RAM/CPU, API-port reachability and the loaded llama.cpp model). Configure per device via `config.json` → `"watch_processes": ["llama-server.exe:8080"]` (the `:port` turns the chip green only once the API also answers; without it, "running" is enough). Requires Host Service **protocol v3** — older hosts simply omit it (chip hidden, no error). A heuristic "⚡ Inference active" badge lights up while a ready service coincides with high GPU load.
- **Inference badge in the device list (new in 2.5.0)** — The status pill of every device card/list row shows a **lightning bolt** while a watched API server processes requests *right now* (Host Service **protocol v9**, `requests_active` — llama.cpp `requests_processing`/`requests_deferred` or JSON `live.*`). Orange = job running, dimmed = idle, amber = API port open but unmeasurable, hidden while the watched server is off (port closed); the toolbar drop-down sets the poll interval (5–30 s, default 10 s). Requires the updated Host Service — older hosts simply hide the badge
- **API-key-protected inference servers (new in 2.5.1)** — if the inference API is started with a key (llama.cpp `--api-key`, Strata `API_KEY`), enter it under *API-Key (Dashboard):* in the device dialog; the Host Service then sends `Authorization: Bearer <key>` on its loopback probes and the bolt reports real activity instead of staying amber. Stored encrypted per device, with a "apply to all devices?" prompt on save. Requires Host Service **protocol v10**
- **Inference reachability check (new in 2.7.0)** — *Verwalten* probes every watched API port **from this machine** (`wol_app/inference_probe.py`: TCP → `GET /v1/models` → API key → `GET /metrics`, 2 s per phase) and asks the device's Host Service what *it* sees on that port. That is the measurement the Host Service structurally cannot make — it only asks its own `127.0.0.1` — so host firewalls, an API bound to loopback only, a wrong port and a wrong key finally get a name, and a silent port is told apart into **service not started** (amber) versus **running, but not reachable from this PC** (red). Details sheet per device (six steps + what to check), *Copy report* for the clipboard (key masked), and two derived bolt states in the device list: **amber struck-through** = not started on the target, **red struck-through** = up there, unreachable here. Results persist in `config.json` → `ui.inference_check` for 24 h and only while the watched port set is unchanged
- **Loaded model instead of the MAC (new)** — the mono line of every device card and list row names the model that is **currently loaded on that host** (`🧠 qwen3-8b:4bit`, `+N` when several API servers share the host, ` (entladen)` for a model the server lists without having it loaded — Host Service **protocol v11**), with a tooltip naming all of them. The **MAC address is gone from the *Geräte* screen**: with no model known (offline device, no credentials or watch list, older host service) the line simply shows the IP, while the MAC stays in *Verwalten*, the device dialog and the dashboard header — and the search field still matches devices by MAC. The sort drop-down offers *Name / IP / Status*; the former *MAC-Adresse* option was removed and a stored `"mac"` value falls back to *Name*. Queried with the same metrics sweep as the inference bolt (desktop: the interval drop-down; Android/iOS: every 20 s while the device list is visible)
- **Device Management** — Add, edit, and remove devices with friendly names, MAC addresses, and optional IP addresses (no device limit)
- **Device list in both directions (new in 2.7.1)** — *Verwalten* offers **Load from Host** and, next to it, **Push to Hosts**: tick one or several known hosts (or type an address by hand) and review **per target** what would be added, updated or left alone before anything is sent. The merge matches by **MAC → IP → exact name**, so an existing entry keeps its `id`, **password and API key** — only public fields cross the network (name, MAC, IP, user, platform, watched processes, optionally batches), and a `password`/`api_key`/`id` arriving from the network is rejected. **Nothing is deleted**: devices that only exist on the target stay, and unrelated settings, schedules and batches are untouched. Requires Host Service **protocol v13** — older hosts are reported as *update the Host Service*. **Loading also works on Android and iOS since 2.7.3** — the same v12 `get_devices` call and the same merge rules, presented as a checkbox list on the *Verwalten* tab instead of the desktop wizard; pushing stays desktop-only
- **Wake-on-LAN** — Send magic packets to individual devices or wake all at once (parallel, up to 8 concurrent)
- **Status Monitoring** — Ping devices to check online/offline status (auto-refresh every 30 seconds, up to 16 concurrent)
- **Scheduling** — Schedule automatic wake-ups and remote shutdowns by time and day of week
- **Network Scanner** — Auto-discover devices across all local network interfaces with DNS name resolution
- **Platform detection (new)** — The scanner adds a *Plattform* column: hosts running the Host Service report their OS directly (protocol **v8**, no login needed), everything else is estimated passively from ping TTL (128 → Windows, 64 → Linux/macOS), an open SMB port 445, `.local` (Bonjour) names and MAC OUI ranges. Estimates are marked `~` and stored per device as `"os"` (`windows` / `macos` / `linux`)
- **Remote access per platform** — the Remote buttons open the client that fits the device's platform: **Remotedesktop** (`mstsc`) on Windows, **RustDesk** on macOS (fast LAN alternative to VNC), **TurboVNC** on macOS/Linux. Choose the client per platform under **Settings → Remote access**, together with the RustDesk path and its *Direct IP Access* port (default `21118`). A device can carry its own **RustDesk-ID** (device dialog) — without it the machine is reached as `IP:21118`. Passwords are never passed on the command line; they go to the clipboard
- **Remote Shutdown** — Two methods: SMB (Windows shared folder) and **Host Service** (a small Windows service on the target machine, JSON over TCP port 8765)
- **Host Service** — Optional Windows service (`WOL Host Service`) that accepts remote shutdown/reboot/status commands over TCP port 8765. With it, both **Windows** and **Android** clients can shut down this PC remotely (Android: [pdchristian/WOL-Android](https://github.com/pdchristian/WOL-Android)); installable via the installer
- **Network Settings** — Configure broadcast IP and port
- **Activity Log** — Full history of all wake attempts with timestamps and CSV export
- **Multi-Language** — English, German, French, and Spanish
- **Auto-Update** — Checks GitHub Releases for new versions on startup

## Requirements

- Windows 10/11 (64-Bit) — or — Ubuntu 22.04+ (Modern UI) — or — macOS 11+ (Apple Silicon, Modern UI)
- Python 3.10+ (only for source installation)

## Installation

### Installer (recommended)

Download `Wake-on-LAN Manager Installer.exe` and double-click to run. The installer:

- Automatically requests administrator privileges via UAC
- Installs the application to `C:\Program Files\WakeOnLAN`
- Creates a **Start Menu** entry and a **Desktop shortcut**
- Registers the app in Windows **Add/Remove Programs**
- On reinstall, asks whether to **keep or remove** existing device entries and settings
- Asks whether to install the **WOL Host Service** (default: yes) — enables other Wake-on-LAN Manager instances (Windows/Android) to shut down this PC remotely
- The uninstaller asks whether to remove the host service (default: yes)

### macOS (Apple Silicon, new in 2.3.5)

Download `Wake-on-LAN Manager_<version>_arm64.dmg` from the GitHub Releases, open it and drag
*Wake-on-LAN Manager* into **Applications**. The build is **unsigned** (no Apple Developer account):
macOS Gatekeeper blocks the first start — open the app via **right-click → Open** once (or run
`xattr -dr com.apple.quarantine "/Applications/Wake-on-LAN Manager.app"` after copying).

- Modern UI (like the Ubuntu port); Remote Desktop uses the free **Microsoft Remote Desktop** app (`rdp://` URI, credentials pre-filled)
- Auto-Update downloads the `.dmg` and opens it (drag to Applications to finish the update)
- **macOS Host Service** (launchd daemon, TCP 8765, PAM-authenticated — lets the app remotely control this Mac): the `.app` **embeds the service** — on first start the app asks whether to install it (password or Touch ID dialog), and **Settings → WOL Host Service** installs, updates or removes it later. For manual/CI installs use `packaging/macos/install_host_service.command`; see [docs/macos/README.md](docs/macos/README.md)

### From Source

```bash
pip install -r requirements.txt
```

## Usage

### Installed Version

Launch via the Desktop shortcut or from the Start Menu → *Wake-on-LAN Manager*.

### From Source

```bash
python run.py
```

### Quick Start

1. **Add Devices**: File → Manage Devices → Add Device (enter name, MAC address, optional IP)
2. **Wake a Device**: Select from the table and click "Wake Selected", or click "Wake All Devices"
3. **Configure Network**: Tools → Network Settings (broadcast IP/port)
4. **Set Schedules**: File → Manage Schedules
5. **View Logs**: Tools → View Logs

## Uninstallation

- **Start Menu** → *Wake-on-LAN Manager → Uninstall Wake-on-LAN Manager*
- Or via Windows **Settings → Apps → Installed Apps**

> All device entries and settings are removed during uninstallation.

## Configuration

All data is stored in `%USERPROFILE%\.wol_app\` (Windows) or `~/.wol_app/` (Linux / macOS).

## Documentation

A detailed user manual is available in German:

- [Bedienungsanleitung.md](Bedienungsanleitung.md)
- [Bedienungsanleitung.pdf](Bedienungsanleitung.pdf)

### Build Documentation

- [BUILD.md](BUILD.md) - How to compile the app for Windows, Ubuntu, macOS, Android and iOS

### Security Documentation

- [SECURITY.md](SECURITY.md) - Comprehensive security measures and improvements

### Android App (HTML variant, new in 2.3.0)

A companion Android client lives in [`android_html/`](android_html/) — a
fullscreen WebView app (HTML/CSS/JS UI) with a thin Kotlin bridge to the real
Host Service protocol v4 (live dashboard metrics, watched processes, batch
execution), magic-packet wake, network scanner, schedules and encrypted
password storage. `devices.json` import/export is compatible with the
Windows app. Build with `.\build_html.ps1` (requires JDK 21 + Android SDK);
see [docs/android/html-app.md](docs/android/html-app.md) for architecture,
the bridge protocol and a browser demo mode.

### macOS Port (new in 2.3.5)

The desktop app ships an Apple-Silicon build (`.app` + `.dmg`, unsigned, Modern
UI like the Ubuntu port) with a launchd-based **macOS Host Service** embedded in
the `.app` — installed on first start after an admin confirmation (or later from
Settings). Build and installation details, platform decisions and known
limitations: [docs/macos/README.md](docs/macos/README.md).

## 📝 Changelog

### Version 2.7.2 (Mobile) - Mobile Inference Edition (2026-12-09)

> Android- und iOS-WebView-Clients + Prototypen — die Mobile-Linie wird mit dem Desktop synchrongehalten und springt von 2.5.3 direkt auf **2.7.2**; der Desktop hat alle drei Funktionen schon länger.

#### 🧠 Geräte-Kachel zeigt das geladene Modell statt der MAC
- Die Mono-Zeile in Kachel- **und** Listenansicht nennt jetzt das gerade auf dem Host geladene Modell (erstes Modell + `+N`, lange Namen werden mit `…` abgeschnitten, der Tooltip nennt alle vollständig). Die MAC-Adresse bleibt den Ansichten *Verwalten* und *Dashboard* vorbehalten — gleiche Regel wie am Desktop

#### ⚡ Inferenz-Blitz links neben dem Statuspunkt
- Ein Blitz zeigt live, ob auf dem überwachten Inferenz-Server gerade ein Job läuft (Host Service v9 `requests_active`): pulsierend orange = Job läuft, abgedunkelt = idle, amber durchgestrichen = nicht messbar (`/metrics` antwortet nicht, oder API-Key gesetzt aber Host Service < v10), gar kein Blitz = überwachter API-Port zu. Der Zustand kommt aus demselben 20-s-Metrics-Sweep wie die Modell-Zeile — keine zusätzlichen Requests. Bridges erweitert: Kotlin `WatchInfo.requestsActive`/`Bridge.metricsToJson`, Swift `WatchInfo.requestsActive`/`MetricsUI`; i18n `infer.*` in DE/EN/FR/ES. Die Prototypen `Android_50.html`/`iOS_50.html` zeigen beides mit Seed-Daten und idle/active-Simulation

#### 🔑 Passwort- und API-Key-Übernahme auf alle Geräte
- Wer beim Desktop eine Datei mit User + Passwort oder einem API-Key speichert, wird danach gefragt, ob das Secret auf die anderen Geräte übernommen werden soll — das gab es mobil bisher nur fürs Passwort, jetzt auch für den **API-Key** (Parität Desktop `wol_app/shared_password.py`). Beide Fragen erscheinen nacheinander, denn ein Bottom-Sheet kann nicht zwei Dialoge übereinander legen: `offerSharedSecrets()` → `offerSharedPassword()` (wie bisher) → neu `offerSharedApiKey()`, verkettet über den `onSheetClosed`-Hook in `closeSheet()`. Der API-Key filtert **nicht** nach Benutzer (er gehört zum Inferenz-Server, nicht zum Login) und zählt nur Geräte mit abweichendem Key — sonst wäre die Frage Lärm. Gezählt wird nativ, der gespeicherte Key verlässt SecureStore/Keychain nie: neue Bridge-Methoden `apiKeyShareCount({id})` und `applyApiKey({id})`, Kandidaten-Erkennung in `SharedSecret.apiKeyShareIds` (Kotlin `data/SharedSecret.kt` + Swift `Model/SharedSecret.swift`, je 4 Unit-Tests), neu `Repo.setApiKey`. Leeres API-Key-Feld = gespeicherten Key behalten → nie fragen. i18n `key.share.title|message|done` in DE/EN/FR/ES; identisch in `ios/WebApp/`. iOS: vor dem Bauen `xcodegen generate` laufen lassen, sonst fehlen `Model/SharedSecret.swift` und `WolManagerTests/SharedSecretTests.swift` im committeten `.xcodeproj`

### Version 2.7.2 - Installer Config Choice Edition (2026-12-06)

> Desktop release (Windows) — new *Datenübernahme* installer page and the shared import secret rule; Android and iOS WebView clients stay on 2.5.3.

#### 💾 The reinstall prompt now offers a config file choice, not just Ja/Nein
- **The gap:** installing over an existing installation asked one yes/no question (*keep data?*). A `devices.json` sitting next to the `WinInstaller.exe` — the file the app writes with *Verwalten → Push/Export* — was silently ignored, so "start fresh with these devices" meant importing by hand after the install
- **The flow:** the old task dialog is replaced by a wizard page (*Datenübernahme*) between the tasks page and *Ready to Install*: **vorhandene Daten behalten** (default, = the old Ja), **Geräte aus einer Datei importieren** (existing data is replaced — like the app's import wizard: merge by `MAC → IP → Name`, local passwords/API keys kept, passwords in the file auto-decrypted on save, nothing deleted that the file does not mention) and **komplett neu starten** (= the old Nein). A `devices.json` next to the installer is preselected automatically when an existing installation is found; *Durchsuchen…* opens a file dialog that validates the JSON before *Weiter* is allowed. No existing installation → the page is skipped entirely, and a silent install never shows it (defaults: auto-import iff `devices.json` sits next to the setup **and** an installation exists)
- **Implementation:** `setup.iss` gained a `CreateCustomPage` with radio buttons + edit/browse row; because Inno Setup 6.7 has no file dialog in `[Code]`, *Durchsuchen…* shells out to a hidden PowerShell `WinForms.OpenFileDialog`. `installer.exe` gained two custom actions — `--validate-config <path>` (structural JSON check, exit 0/1) and `--import-config <path>` (reuse of `read_import_file` / `plan_merge` / `apply_rows` from `wol_app.device_merge`, then `ConfigManager.save()` which encrypts passwords via DPAPI); the import runs in `ssPostInstall` **after** `--fix-permissions` so `~\.wol_app` is already owned by the interactive user. Tests: `tests/test_installer_config.py` (15: validate matrix incl. password-only entries, import round-trip with DPAPI password preservation, secret retention on re-import, no duplicates on re-run, dispatch)

#### 🔐 An import never replaces passwords or API keys
- **The rule:** importing devices — through the *Verwalten → Importieren* wizard or the installer's *Geräte aus einer Datei importieren* option — now takes `password` and `api_key` from the file **only for brand-new devices**. An entry matched by `MAC → IP → name` always keeps its own password and API key; the file can no longer overwrite (or wipe) them. Every other field still merges as before, and nothing is deleted
- **The preview says it:** matched rows now carry *Password and API key kept (local)* — or *not applied to an existing entry* when the file offers secrets the entry will ignore (`password_note` values `kept` / `imported` / `skipped`; new locale key `merge.pw.skipped` in all four languages, reworded `merge.banner.file` and `merge.pw.*` strings; `setup.iss` `cfg_import_desc` reworded in all four installer languages)
- **One pipeline, one rule:** both flows share `plan_merge` / `apply_rows` from `wol_app.device_merge`, so the change covers manual import and installer import at once — `apply_rows` gates the `password` write and `set_device_api_key` behind `row.action == ACTION_NEW`. Tests: `tests/test_device_merge.py` (new `TestSecretRetention`: even a fully decryptable file password and an API key never reach a matched entry; `kept` / `skipped` notes; new devices still receive both)

### Version 2.7.1 - Push & Batch Profile Edition (2026-12-06)

> Desktop release (Windows) — **Host Service protocol v13** for *Push to Hosts*; Android and iOS WebView clients stay on 2.5.3.

#### 📤 Push the device list to other PCs — *Push to Hosts* (Windows desktop, protocol v13)
- **The gap:** *Load from Host* (v12) copies a device list in one direction. Setting up a second PC — or repairing one after a reinstall — meant doing every device entry by hand on each machine, MAC, IP, watched processes and batches included
- **The flow:** *Verwalten → Push to Hosts* (next to *Load from Host*) opens a three-step wizard. **1 · Targets:** every known host with an IP, as checkboxes, plus a *Manual* tab for an address that is not in the list; the own machine is listed but disabled, a target without a stored Host Service password asks for it inline, and cancelling that prompt un-ticks the row with a hint instead of failing later. **2 · Preview per target:** chips switch between the targets, each row shows *new / update / unchanged / invalid* with a check box to opt a single device out, and grey *stays* rows name the devices that only exist on the target. **3 · Result:** per-target counters (new · updated · unchanged · invalid) plus the total applied
- **Merge rules (same as the import wizard):** `MAC (normalised) → IP (lower-cased) → exact name`. A matched entry keeps its **`id`, `password` and `api_key`** — the client sends only public fields (`public_local_entries()`) and the host strips any `password`/`api_key`/`id` that arrives (`_apply_public_entry`); empty incoming `ip`/`username` never overwrite existing values. New devices get a fresh `uuid4` id. `include_platform_watch` (default on) gates `os` / `os_confidence` / `watch_processes`, `include_batches` (default off) gates `batches` and `allow_batch`
- **Nothing is deleted:** devices that only exist on the target survive; unrelated `config.json` keys (`settings`, `schedules`, `language`, …) are preserved. The write is atomic — `config.json.push.tmp` + `os.replace()` — so a crash mid-push cannot leave a half-written config
- **Guarded like the other privileged commands:** `set_devices` is authenticated, gated on public networks (`network_untrusted`) and replay-protected (`ts`/`nonce`); `SET_DEVICES_LIMIT` = 200 devices per request, `MAX_REQUEST_BYTES` raised to 4 MiB for that command only. Errors are explicit (`no_config`, `config_unreadable`, `config_unwritable`, `no_devices`, `too_many`), and a host older than v13 answers *Unknown command* → the dialog says *“update the Host Service”* instead of a stack of red rows
- **Tests / docs:** `tests/test_set_devices.py` (32: every error path, MAC/IP/name matching, dropped secrets, uuid for new devices, option matrix, atomic write, unrelated keys preserved), schema + example coverage in `tests/test_protocol_schema.py` (password and `id` inside a pushed device are rejected, 201 devices rejected, the 200-limit invariant between schema and both service cores), gate matrix and replay membership in `tests/test_network_gate.py` / `tests/test_host_service_metrics.py`, transport in `tests/test_host_service_client.py` (191 green across the five files); `protocol/SPEC.md` §4.6 + `request.json`/`response-set_devices.json` + examples; 47 new locale keys in all four files

#### 🖥️ Host Service batches now run in the *authenticated user's* profile, not SYSTEM's
- **The gap:** `run_batch` executes as the SYSTEM service account, so a batch inherited `%USERPROFILE%`/`%APPDATA%`/`%LOCALAPPDATA%` pointing at `C:\Windows\System32\config\systemprofile` — applications that keep per-user data looked in the wrong place. The visible symptom: Strata run configs that reference their engine as `component:...` (resolved under `%LOCALAPPDATA%\Strata\components\shapes\<shape>\engine`) died with `shape_engine_missing` / exit 5 when started from the dashboard, while the same batch worked when launched locally; configs with an absolute engine path were unaffected
- **The fix:** `user_batch_env(username, password)` re-logons the already-authenticated credentials (`logon_user_token()`, factored out of `validate_credentials`), resolves the user's profile folder via `GetUserProfileDirectoryW` (fallbacks: `ProfileList\<SID>` → `ProfileImagePath`, then `%SystemDrive%\Users\<user>`) and re-points `USERPROFILE`/`APPDATA`/`LOCALAPPDATA`/`USERNAME`/`HOMEDRIVE`/`HOMEPATH` before `cmd.exe` starts; `run_batch_script()` merges the overrides into the child environment (`env_overrides`)
- **Never fatal:** any resolution failure returns empty overrides and the batch runs with the old (inherited) environment instead of failing
- **Tests:** `TestBatchProfileEnv` in `tests/test_host_service_metrics.py` (merge-not-replace, no-overrides passthrough, profile resolution with a mocked token, default-layout fallback, empty result on bad credentials) + dispatch assertion that the handler passes them through

### Version 2.7.0 - Inference Reachability Edition (2026-12-05)

> Desktop-only release (Windows · Ubuntu · macOS) — the Android and iOS WebView clients stay on 2.5.3.

#### 🔌 Is the inference API reachable *from this PC*? — reachability check on the Verwalten screen
- **The gap:** the ⚡ bolt is computed **on the target** — the Host Service probes its own `127.0.0.1`. So it cannot see a host **firewall** that only allows local connections, an API **bound to 127.0.0.1** instead of `0.0.0.0`, a **wrong port** in the device entry, or a key that the server rejects from the outside. Everything reads "API up" while this PC cannot open a socket at all
- **New measurement (`wol_app/inference_probe.py`, Qt-free):** TCP connect (2 s, distinguishes **timeout** = dropped/firewalled from **refused** = nothing listening), then the same OpenAI contract the host uses — `GET /v1/models` with `Authorization: Bearer <key>` since protocol v10, and `GET /metrics` with `Accept: text/plain` first. A failed connect alone is not a diagnosis, so each device is asked about **itself** first (`resolve_host_facts()` = one ordinary `metrics` request to its Host Service: does the watched process run, is its port listening *there*). Verdicts: `ok` · `open_no_key` · `metrics_unreadable` · `key_missing` · `key_rejected` · `host_reject` (403 DNS-rebinding guard on the device name — the same endpoint answers under its IP) · `not_api` · `unresolved` · `not_started` · `blocked_net` · `host_unknown`, ranked by severity so a device's verdict is the worst over its watched ports
- **Verwalten section 3 (*Inferenz-Erreichbarkeit*):** one row per device that watches a port **and has a Host Service configured** (`dot · name · IP · :port · masked key · verdict · ℹ️`) — without the target's own answer the check would only guess, so devices without user/password are named in the info line instead of probed. Counters line (reachable · key problems · not started · unreachable), **Jetzt prüfen** (single-flight `metrics_worker.InferenceCheckWorker`, 4 devices in parallel, one row repaints as soon as *it* is through), a **details sheet** with the six steps per port plus the concrete fix (`Test-NetConnection …`, `--host 0.0.0.0`, `OLLAMA_HOST`, `allowed_hosts`), and **Bericht kopieren** — a translated plain-text report for tickets and forum posts
- **Two bolt states, deliberately narrow:** `apply_reachability_verdict()` degrades a host-side "API answers" state (active/idle/warn/warn_key) — to **`blocked`** (a **red struck-through bolt** in card, list row and tray) when the target reports the port listening but this machine cannot open a socket, and to **`not_started`** (the **amber struck-through** bolt) when the target itself reports the watched process down. `None` and `hidden` stay untouched, so a device that is off never turns red, and a **401 is never `blocked`** (that stays amber `warn_key` territory). No check, no bolt change
- **Stored, not polled:** `config.json` → `ui.inference_check[device_id] = {ts, verdict, sig, ports, host}`; `ConfigManager.reachability_verdict()` honours a verdict only while it is younger than **24 h** *and* its port-set signature still matches the device's watch entries — a port edit or an emptied watch list retires the verdict, and `inference_check_blocked()` maps it to the bolt (`not_started` and `host_unknown` deliberately do **not** make it red). The **API key itself is never stored or reported**, only `mask_key()` (last four characters). The check runs **once per app start** on the first visit of *Verwalten*; there is no background poller, and deleting a device drops its verdict
- **Protocol unchanged:** the probe reuses the existing v9–v11 server contract, no Host Service update required. `protocol/SPEC.md` now documents the loopback-vs-LAN difference (and the `api_bind` field a future v12 could report to close it from the host side)
- **Mobile parity for the key itself (Android · iOS, version line still 2.5.3):** the device sheet in both WebView clients gained the **API-Key (Dashboard)** field, so an inference server started with `--api-key` is measurable on mobile too. The key is stored per device in the Android Keystore / iOS Keychain (never in `devices.json`, never in the WebView), sent as `api_key` on `metrics` (protocol v10) — the Watch inherits it without ever seeing the value — and exported in plaintext so the desktop can import and re-encrypt it. Desktop → mobile import ignores an `enc:`-protected key (not decryptable there), exactly like the DPAPI password
- **Tests / docs:** `tests/test_inference_probe.py` (34: the connect-failure split with and without target facts, 403-by-name-vs-IP, timeout/refused/401 with and without key, 200-plus-missing-`/metrics`, non-HTTP, plain-`http.client` regression against a real local server, port parsing, key masking), reachability wiring in `tests/test_devices_view.py::TestInferenceReachabilityBolt` (10) and `tests/test_modern_ui.py::TestInferenceCheckSection` (8, incl. the `tr()` placeholder regression), store round-trip/staleness in `tests/test_config.py::TestInferenceCheckStore` (9), worker in `tests/test_metrics_worker.py::TestInferenceCheckWorker` (6); 34 new locale keys in all four files; manual section *Inferenz-Erreichbarkeit prüfen* + the amber and red bolt in *Inferenz-Anzeige*, PDF regenerated

### Version 2.6.1 - llama.cpp Token Edition (2026-11-28)

> Desktop-only release (Windows · Ubuntu · macOS) — the Android and iOS WebView clients stay on 2.5.3.

#### 🧠 llama.cpp throughput and total tokens stop showing 0 during long prefills
- **The gap:** llama.cpp reports its throughput only as an average over the window between two `/metrics` scrapes, and it books the tokens when a request *finishes*. During a long prefill (262k context) no request finishes inside one poll cycle, so both gauges read 0 — the model line showed no input/output t/s and no plausible total tokens
- **Window preserved:** `model_metrics` is now scraped *before* the other `/metrics` probes of a poll, so the activity/identity probes no longer shrink the measurement window to a few milliseconds
- **Derived rates:** if a gauge is missing, the host derives the rate from the cumulative counters (`prompt_tokens_total`/`prompt_seconds_total`, `tokens_predicted_total`/`tokens_predicted_seconds_total`) — divided by inference seconds, not by window wall time; the total uses `tokens_predicted_total` ( `n_decode_total` counts decode calls only)
- **Models without status:** `/v1/models` entries with no `status` field (plain route, e.g. Kolibri builds) now count as loaded, so the 🧠 line no longer disappears
- **Dashboard:** shows whichever side is measurable on its own (`model_tps_prompt` / `model_tps_predicted`, de · en · fr · es), and the API line's tooltip points at the missing **`--metrics`** flag when a llama.cpp server does not answer `/metrics`; `protocol/SPEC.md` documents the v11 metric rules, plus tests in `tests/test_host_service_metrics.py` and `tests/test_dashboard_view.py`

#### 🗑️ Redundant per-process columns dropped from the services panel
- **What was removed:** the right-hand columns *Laufzeit · RAM · Prozess-CPU* in `ServiceRow` (plus the `#svcMetricValue` / `#svcMetricCaption` QSS rules and the now unused `modern.dashboard.svc.uptime|ram|cpu` keys in all four locales)
- **Why:** for port-only entries (`:8080` without a process name) they could only ever show „–", and for watched processes they duplicated the service chip's tooltip (PID · running time · CPU · RAM) — the row keeps its icon, PID/API status line, model lines and the `Server · Kontext · Slots` capability line
- **Docs:** the manual's *Beobachtete Prozesse* section now describes those values as chip tooltip content; `Bedienungsanleitung.pdf` regenerated for 2.6.1

### Version 2.6.0 - Modern UI Edition (2026-11-18)

> Desktop-only cleanup (Windows · Ubuntu · macOS) — the Android and iOS WebView clients stay on 2.5.3.

#### 🗑️ One interface instead of two: the classic UI removed
- **What was removed:** the classic window `main_window.py` (menu bar, device table, status bar) together with the dialogs only it used — `device_dialog.py`, `settings_dialog.py`, `log_dialog.py`, `network_scan_dialog.py`, `schedule_dialog.py` — plus the two classic-only update dialogs (`UpdateInfoDialog`, `UpdateErrorDialog`)
- **One entry point:** `run.py` calls `run_modern_window()` on every platform — no `sys.platform` branch and no layout decision at startup; on Windows the AppUserModelID is `WakeOnLAN.Manager.Modern`
- **The design switch went away with it:** `ui.layout_mode` / `ui.layout_mode_user_set`, `ConfigManager.get_layout_mode()` / `set_layout_mode()`, the registry read of `HKLM\SOFTWARE\Wake-on-LAN Manager\UiMode`, the installer's *Modern app / Classic app* task and the drop-down in **Settings → Design** (including the restart prompt) are gone — the sidebar UI always starts
- **Nothing was re-implemented:** the modern screens had already covered every feature; the two pure validators the modern settings screen had imported from the classic dialog (`validate_broadcast_ip`, `validate_port`) now live in `wol_app/utils.py`
- **Upgrading:** a leftover `ui.layout_mode` key in an existing `config.json` is simply ignored, and the installer deletes the obsolete `UiMode` registry value during its pre-install cleanup
- **Packaging & docs:** both PyInstaller specs dropped the six modules, `packaging/build_deb.sh` no longer excludes classic files, every shortcut uses `icon_modern.ico`, and the manual / KNOWLEDGE / docs were rewritten for the single UI

### Version 2.5.3 - Batch Play Edition (2026-11-08)

> Desktop **and** both WebView clients move together (Android `versionCode` 11, iOS build 10) — the mobile apps carry real changes this time, not just the number.

#### ▶ Running a batch needs a play button and a confirmation prompt
- **The gap:** the Apple Watch app asks first — a `play.fill` badge per batch row, then a *Batch ausführen?* prompt naming the batch and the device, answered with Ja/Nein. The desktop dashboard and both WebView apps started the batch on the first tap, which is a quick way to shut down the wrong machine
- **Desktop:** every row in the batch library now paints an accent ▶ badge on the right (`_play_badge_rect()` / `_draw_play_badge()` inside `BatchListWidget.paintEvent`, hit-tested in `mousePressEvent`, so it never collides with drag-to-reorder). Tapping it selects the row — the desktop runs the *editor* content, the Watch and the mobile apps run the *stored* batch, so selecting first keeps both identical — and opens the confirmation. The run flow is now `_run_batch_row` → `_batch_run_precheck` → `_confirm_and_run_batch` → `_start_batch_run`
- **Shared dialog:** `ModernShutdownConfirmDialog` gained an `icon` parameter (`"power" | "play" | "none"`) with a new play glyph, so the Ja/Nein dialog looks like the Watch's `BatchRunConfirmView` instead of the power-off dialog
- **Mobile (both WebApp copies):** a `.playBtn` in every batch row (`data-act="batch-play"`, `.off` when the device has *Batches erlauben* disabled), `requestRunBatch(pb, pd)` opens the confirmation sheet with a `.playIcon`, and `runBatch()` now takes the batch/device pair. A dimmed badge shows the *batches disabled* toast instead of the sheet
- **Texts:** new keys `modern.dashboard.batch.run.title` / `.run.message` (de · en · fr · es) on the desktop and `batch.run.title` / `batch.run.message` in both WebApps — French „lot" and Spanish „lote" follow the Watch wording
- **Tests:** `tests/test_dashboard_view.py::TestBatchRunConfirm` (9 tests: badge geometry, hit test, prompt wording, cancel, disabled device); both mobile flows verified end-to-end in a browser (demo mode)

### Version 2.5.2 - Metrics Timeout Edition (2026-10-08)

> Desktop fix shipped in step with the WebView clients (Android `versionCode` 10, iOS build 7) so all variants keep one number; the mobile code itself is unchanged.

#### ⚡ `/metrics` gets its own timeout — the struck-through bolt on slow servers
- **The problem:** a watched Strata server ran fine, `/v1/models` answered, yet the device card kept the amber struck-through bolt ("activity not measurable"). Every loopback probe shared `WATCH_MODELS_TIMEOUT_S` (0.6 s), and `/metrics` is the one endpoint the *server* has to build (GPU sampling plus system stats) — it answered just after the probe had given up, so `requests_active` was simply absent
- **Fix:** new `WATCH_METRICS_TIMEOUT_S` (2.0 s) in `wol_host_service.py` and `wol_host_service_linux.py`, passed through a new `timeout` parameter of `_http_get_loopback()`. Only the three `/metrics` hits use it (`_fetch_api_activity`, `_fetch_model_metrics`, and the `/metrics` leg of `_probe_api_identity`); `/v1/models`, `/health` and `/props` stay at 0.6 s, so an unreachable server is still detected quickly
- **Visible cause:** the `warn` bolt tooltip now names the slow-answer case and points at the host-service update; the manual gained a *„Der durchgestrichene Blitz"* section with a `curl -w "%{time_total}"` check

#### 🔍 Follow-up: the real cause was metric *naming*, not the timeout
- **Measured, not guessed:** the live server answered `/metrics` in **2–70 ms**, so the 2 s timeout changed nothing — the bolt stayed. Probing the endpoint exactly as the host service does (`Accept: text/plain, application/json`) showed why: such servers **negotiate the format**. `Accept: application/json` yields the JSON object, `Accept: text/plain` yields **Prometheus text** — and that text uses `vllm:` / `strata:` gauge names, which the parser did not know
- **Fix:** both host services now fall back to the vLLM activity pair `vllm:num_requests_running` + `vllm:num_requests_waiting`, read the throughputs from `strata:live_prefill_tok_s_mean` / `strata:live_tok_s` and the token sum from `vllm:prompt_tokens_total` + `vllm:generation_tokens_total`. The llama.cpp names always take precedence, so nothing that worked before changed
- Tests: `tests/test_host_service_metrics.py::TestMetricsTimeout`, `tests/test_protocol_schema.py::test_linux_core_matches_watch_timeouts`; constant documented in `protocol/SPEC.md`

### Version 2.5.1 - API Key & Second-Launch Edition (2026-10-04)

> Desktop only (Windows · Ubuntu · macOS) — the Android and iOS clients move to the same number (2.5.1, Android `versionCode` 9, iOS build 6) without new features so all variants ship in step.

#### 🔁 A second launch brings the minimized app back to the front
- **The problem:** with *only one instance* enabled (default) and the window minimized, starting the app again reached the running process but did not show it — Windows flashed the taskbar button, macOS left the window in the Dock. The app looked like it "did not start"
- **Why:** the running instance is a *background* application at that moment, and a background process may not steal focus. `showNormal()` + `raise_()` + `activateWindow()` un-minimise the window, but it stays behind everything else
- **Windows fix:** `utils.force_window_foreground()` attaches our input thread to the foreground thread (the classic `AttachThreadInput` trick) so `SetForegroundWindow` is accepted; the window is only restored when it is actually iconic — a maximized window stays maximized
- **macOS fix, part 1 — the second launch never happens:** macOS does not start a second process for an app that is already running. LaunchServices activates the running one and sends a *reopen* Apple Event, so the `RAISE` handshake is bypassed entirely and nothing showed. `utils.install_macos_reopen_handler()` (called from `run_modern_window()`) subclasses Qt's `QCocoaApplicationDelegate` and answers `applicationShouldHandleReopen:hasVisibleWindows:` with `bring_to_front()`, keeping Qt's own implementation in the chain
- **macOS fix, part 2 — getting it out of the Dock:** the `NSWindow` behind `winId()` (which is the `QNSView`) is resolved and `deminiaturize:`d, a hidden app is un-hidden, then the app is activated (`activateIgnoringOtherApps:` + `NSRunningApplication.activateWithOptions:`). PyObjC is used when available (`pyobjc-framework-Cocoa`, new macOS requirement, bundled into the .app); without it the same calls run through the Objective-C runtime via ctypes, so a plain venv behaves identically
- Both window layouts (`MainWindow`, `ModernMainWindow`) call it from `bring_to_front()`, i.e. from the single-instance `RAISE` handler and from the reopen event; covered by `tests/test_macos_support.py::TestSecondLaunchRaise` and `::TestReopenEventHandler`

#### 🔑 API key for protected inference servers (Host Service protocol v10)
- **New "API-Key (Dashboard):" field** in the device dialog, directly below *Überwachte Prozesse (Dashboard):* — a server started with an API key (llama.cpp `--api-key`, Strata `API_KEY`) answers **401** to every loopback probe, so the bolt stayed amber "activity not measurable" although inference was running
- **Stored encrypted** like the password (`config.json` → `"api_key"`, with an explicit `enc:` marker so a long random alphanumeric key is never mistaken for ciphertext), travels through device export/import encrypted, and is cleared from the dialog after saving
- **"Apply to all devices?" prompt** after saving — the same flow as the shared password, but deliberately *not* scoped by username: the key belongs to the inference server, not to a login
- **Protocol v10:** optional `api_key` on the `metrics` request (≤ 128 printable ASCII characters, `WATCH_API_KEY_MAX_CHARS`). The host service sends `Authorization: Bearer <key>` on `/v1/models`, `/health`, `/props` and `/metrics`, and its capability-probe cache is keyed by `(port, api_key)` so a changed key takes effect at once. Unsafe values (control characters, oversized) are dropped rather than truncated — the value ends up in a header. Older hosts ignore the field

- **The amber bolt now names the cause:** its tooltip distinguishes "server needs a key" from "key configured, but the host service on this device predates v10 and never sends it". `WOL Host Service --status` also prints the installed build's protocol (`… RUNNING (protocol v10)`), so an outdated service is easy to spot

### Version 2.5.0 - Inference Badge Edition (2026-10-03)

> Desktop only (Windows · Ubuntu · macOS) — the badge needs the native status pill, which the WebView clients do not have.

#### ⚡ Inference activity in the device list (Host Service protocol v9)
- **Lightning bolt inside the status pill** — left of the online dot, in the device card *and* the list row: orange while a watched API server is processing requests, dimmed while it idles, amber when the API port is open but the activity cannot be measured. Hidden entirely while the watched server is off (its API port is closed), for hosts without watch entries, and for older Host Services (no guessing)
- **New `requests_active` field per watch entry** (`wol_host_service.py` / `wol_host_service_linux.py`, protocol **v9**): one extra `GET /metrics` per poll, read in the same thread pool as the model list. llama.cpp: `llamacpp:requests_processing` + `llamacpp:requests_deferred` summed — unlike the throughput gauges these report the true current count (no latching). JSON servers (e.g. Strata): `live.queued > 0`, a non-idle `live.state`/`live.phase`, or `live.tok_s > 0` → busy. The field is simply absent when `/metrics` is unreadable, so the client hides the badge instead of guessing
- **Own interval drop-down** in the devices toolbar (5/10/15/30 s, default 10 s, persisted as `ui.inference_interval_ms`) — the status ping stays at 30 s while "is a job running" polls faster; devices without credentials, without watch entries, or currently offline are skipped
- `metrics_worker.InferenceSweepWorker` polls all watch-configured devices in one sweep (≤ 8 parallel, single-flight — never stacks); `protocol/` schema, SPEC.md and examples updated to v9

### Version 2.4.0 - Platform Edition (2026-10-02)

> Platform work is **desktop only** (Windows · Ubuntu · macOS); the Android and iOS WebView clients ship the same number (2.4.0) with their Settings screen regrouped to match. `wol_app/__init__.py` carries two release lines (`__version__` for the desktop, `MOBILE_VERSION` for mobile), and `update_version.py --check` verifies both — a desktop-only release can still leave the mobile number behind.

#### 🖥️ Platform-aware remote access
- **Status/platform pill** in the device card *and* the device list: the online dot is combined with the detected operating system — `🪟 Windows`, `🍏 macOS`, `🐧 Linux`, or `❓ Unbekannt`; an estimated reading is prefixed with `~`, and the tooltip explains how the value was derived (`wol_app/widgets/status_pill.py`)
- **Remote buttons open the right client per platform** (`remote_desktop.resolve_remote_protocol()`): Windows → Remotedesktop (`mstsc`, unchanged), macOS/Linux → **TurboVNC** (`utils.launch_vnc` auto-detects `vncviewerw.bat`, connects `host::port`, `-FullScreen 1`). The tile tooltips and the card context menu name the client that a click starts
- **VNC password handling:** TurboVNC has no secure hand-off like the temporary `.rdp` file, so the stored password is placed on the **clipboard** and announced in advance — never on the command line, never on disk; sessions are logged as `VNC`
- **Automatic platform backfill:** devices stored without a platform (added by hand or before detection existed) are fingerprinted once per session by `app_core.OsDetectWorker` (≤ 8 parallel passive probes, DNS names resolved to IPv4 first); results are persisted with the new `os_confidence` key and the cards/rows are rebuilt. The refresh button re-probes the devices that are still without a platform
- **Settings screen regrouped** into *Network*, *Appearance*, *Remote access* and *Misc* — the former *Remote Einstellungen* menu is integrated (VNC viewer path, VNC port, one protocol drop-down per platform) and the *automatically search for updates* switch moved next to the other toggles. Navigation is unchanged

#### 📱 Settings structure in the mobile apps (Android · iOS)
- The WebView Settings screen is now split into the same **group cards** as the desktop — **Network** (broadcast IP/port), **Appearance** (language/display mode) and **Miscellaneous** (log entries, update switch with its interval below it). The *Remote access* group has no fields on phones (no `mstsc`/TurboVNC), so it is simply absent
- **No new settings and no behaviour change:** the same seven fields, the same element ids (`st-ip`, `st-port`, `st-lang`, `st-disp`, `st-int`, `st-maxlogs`) and the same `data-act` handlers — only wrapper `<div class="group">` cards, three i18n keys per language (`set.group.*`) and a handful of CSS lines were added (`app.js` `renderSettings()`, `app.css` `.group`). Every field keeps the same left edge, including the update interval below the auto-update switch
- Both release lines are at **2.4.0** (Android `versionCode` 8); the group headers stick to the top while scrolling, which keeps long settings pages orientable on a phone

### Version 2.3.6 - Service Watch Edition (2026-09-26)

#### 🕐 Apple Watch app (watchOS 10+)
- **New Apple Watch companion app** (`ios/WolManagerWatch/`, watchOS 10+, SwiftUI, bundle `de.wolmanager.watch`): device list (card / list toggle), wake & remote shutdown with confirmation, and a per-device dashboard (service chips + 2×2 metric rings, 5 s refresh while visible and online). Passwords never leave the iPhone — the Watch only ever sees `hasPassword`
- **No direct LAN access from the Watch:** everything is routed over `WCSession` to the iPhone (commands `snapshot`, `statusAll`, `wake`, `shutdown`, `metrics` → `{ok:true,…}|{ok:false,error}`); the iPhone-side `WatchBridgeService` + `WatchCommandDispatcher` delegate to the existing wake/shutdown/status/metrics actions, so a stale snapshot can be recovered from the `applicationContext`
- **Shared UI formatting:** the Watch reuses the same metrics rendering as the iPhone (`MetricsUI.swift`), and i18n (DE/EN/FR/ES) covers the Watch UI — iPhone error codes are translated on the Watch (`String.LocalizationValue`)
- **Wake polling** refreshes the device list every 60 s while the Watch app is open; tested with `WatchCommandDispatcherTests` (8 tests, no network)

#### 🔒 Security hardening
- **RDP credentials are never written to the temporary `.rdp` file** anymore (SEC-002): the generated file carries no `password:` line and no `prompt:i:0`; the stored credentials are delivered exclusively via the Windows Credential Manager (`TERMSRV/<host>`) or the `mstsc` login prompt, so no plaintext password ever touches disk
- **Per-device Remote Desktop certificate-verification level** (`rdp_auth_level`): *Warn* (default, `i:1`), *Exact match* (`i:2`) or *No verification* (`i:0`), configurable in both device editors (modern + classic); invalid values fall back to *Warn*. *Warn* is the default so self-signed LAN / xrdp hosts are not blocked
- **Public-network gate (read-only on untrusted networks):** privileged Host Service commands (*shutdown / reboot / run_batch*) are blocked on a network classified as **public** (hotel / conference Wi-Fi) on both the client (UX) and the host service (authoritative, audited as `NETWORK-REJECT`) — status and metrics still work. Undetectable profiles never block (availability over paranoia). Settings: *Allow privileged commands on public networks* (default off); host service: `--network-gate on|off`, `--allow-public on|off`
- **`SECURITY.md` accuracy fixes** and the security-check results are now in line with the shipped behaviour

#### 📊 Token throughput in the dashboard model line
- The **tokens/s throughput** (`prompt_tps` / `predicted_tps` from Host Service v5) is now shown in the dashboard model line next to the total token count — desktop and both WebView apps (*Android* / *iOS*)

#### ⚡ Power button on the list view (mobile apps)
- The **list view** of *Android* and *iOS* now carries the same **power button** (wake / shutdown, teal/red, blinking while waking) as the card view — previously the list rows had no quick action; the remote-desktop window tile is hidden in the mobile list (no remote window on phones)

#### 🧭 Dashboard navigation (all platforms)
- **Buttons to flip between devices** on the dashboard (prev / next in sorted order, wrapping around), complementing the swipe gesture on mobile and available on desktop too; plus **Wi-Fi-only mobile network scan after network selection** and assorted *iOS* fixes (layout, full-size, host-name scan)

#### 🐛 Fixes
- **Token counter fix** — total token figures in the dashboard model line were off; the cumulative prompt+decode counter is now displayed correctly
- **Unified version numbering** — *iOS* (and the Watch target) and the desktop app now report one consistent version; a version-check fix ensures the update check compares the right fields
- **Remote Desktop window scaling** — the remote *windowed* mode scaling factor was corrected (`0.88` → `0.84`) so the windowed session matches the intended geometry
- **Android host-detection fix** and an **Ubuntu icon bugfix**; the **Android HTML app** is final (APK built and verified)

#### 📚 Documentation
- **Build Guide** (`BUILD.md`) added/expanded — full build & packaging walkthrough for desktop, host services and the mobile clients
- **User guide updated** (`Bedienungsanleitung.md` / PDF)

#### 🍎 macOS port (Apple Silicon)
- **The desktop app now runs natively on macOS 11+ (arm64)** with the Modern UI — same feature set as the Ubuntu port: WOL magic packets, ping status, network scanner (BSD `ping`/`arp`/`ndp`), schedules, logs, dark/light mode (follows the system via `AppleInterfaceStyle`), DE/EN/FR/ES
- **Remote Desktop** opens the free **Microsoft Remote Desktop** app with device IP + username pre-filled via the documented `rdp://` URI scheme (password is not transferable — same limitation as iOS/Android); the fast-exit retry reopens the session without the stored password
- **Auto-Update** fetches the `.dmg` asset from GitHub Releases and opens the disk image on macOS
- **macOS Host Service** (`wol_host_service_macos.py`): reuses the Linux core (protocol v5, PAM auth via `pamela`, service `login`) with a LaunchDaemon (`de.wolmanager.hostservice`), `shutdown -h/-r now` power commands, firewall allow-listing — install via `packaging/macos/install_host_service.command` or from inside the app (see next bullet)
- **One-click service install from the app**: the `.app` embeds the frozen host-service bundle (`Contents/Resources/WOL Host Service`), asks on **first start** whether to install/update it ("No" is remembered per app version), and **Settings** offers *Installieren / Aktualisieren / Entfernen* with a live status line — privilege escalation via the built-in macOS admin dialog (`osascript … with administrator privileges`, password or Touch ID), no Developer ID needed
- **Fixed (2.3.5): macOS UI font resolved to Apple Color Emoji** — none of the stack's text families (Segoe UI / Noto Sans / Ubuntu) exists on macOS, so Qt fell through to the color-emoji font and every label rendered with huge letter gaps; the stack now lists the macOS system fonts (`.AppleSystemUIFont` / SF Pro / Helvetica Neue) before the emoji fonts
- **SMB remote shutdown is Windows-only** and shows a clear localized hint on macOS/Linux (use the Host Service instead)
- Packaging: `Wake-on-LAN Manager-macos.spec` (PyInstaller `.app` bundle with embedded service payload, ad-hoc signed), `packaging/macos/build_macos.sh` (builds the service bundle first, then `.app` + `.dmg`), `icon_macos.icns` generated from `icon_modern.png`; distribution is **unsigned** → first launch via right-click → Open. Working docs: [docs/macos/README.md](docs/macos/README.md)

#### 📏 Dashboard model line wraps on mobile (Android & iOS)
- **The model / token-throughput line under a watched service no longer gets cut off** with an ellipsis when it is too long for the screen width — on *Android* and *iOS* it now wraps onto additional lines instead, so the full model name and the throughput / total-token figures stay readable

#### 🔢 Thousands separators for token counts (all apps)
- **Total token counts are now grouped with thousands separators** (`100 000` instead of `100000`) on the dashboard — desktop, *Android* and *iOS*. The separator is a non-breaking space (U+00A0), locale-agnostic and safe against line wrapping inside a number

#### 🔑 Apply password to devices with the same user
- **After saving a device with a username and password, the app asks** whether the password should also be applied to every other device that has the **same username** (case-insensitive). A modern Ja/Nein confirmation appears — *Apply* copies the password to all matching devices, *No* keeps them unchanged
- No popup when the password field is empty (mobile: empty = keep stored password), when no other device shares the user, or when every matching device already stores the identical password
- Available on all platforms: desktop (modern dialog and classic dialog) and the WebView apps (*Android* / *iOS* — bottom-sheet confirmation, one `saveDevice` call per affected device)

#### �👉 Dashboard: swipe between devices (Android & iOS)
- **Swipe left or right on the dashboard** to jump to the next / previous device — in exactly the order the devices are currently sorted in the device manager (name / IP / MAC / status), wrapping around at the ends. The device title shows a `position/total` pill (with a swipe hint) and the content slides in horizontally, with a short haptic tick on each change
- Vertical scrolling stays untouched, and the gesture is ignored while interacting with inputs, the interval selector, the batch console or any sheet — so it never fights with normal dashboard use. Implemented once per WebView app (`android_html/` and `ios/WebApp/` share the `app.js` gesture code)

#### 📦 Export includes watched processes (all platforms)
- **Device export now carries `watch_processes`** (the *Watched processes (Dashboard)* field): Windows/Ubuntu (`wol_app/device_io.py`), Android (`Bridge.kt`) and iOS (`Bridge.swift`) write the per-device watch list into `devices.json` (key `watch_processes`, Windows format). Empty lists are omitted; on import a missing key keeps the existing list, and entries are sanitised (trimmed, deduped, max 8 × 128 chars) just like the config editor does — so a watch list survives a round-trip between desktop and mobile

#### 🔔 Stay in the notification area (close to tray)
- **New setting "Keep running in the notification area when closed"** (modern layout, *Settings* screen): the window's close button now hides the app to the system tray instead of quitting — scheduled wake-ups and shutdowns keep firing while hidden. Double-click the tray icon (or *Open Window* in its context menu) to restore it; *Quit* in the tray menu ends the app
- **Third button on the quit dialog:** the sidebar ⏻ confirmation now offers **Ja / Minimieren / Nein** while the option is active (plain Ja / Nein otherwise, and whenever no system tray is available)
- Persisted as `ui.close_to_tray` (default `false`); applied live without an app restart

#### 🔒 Single instance by default
- **Launching the app a second time now raises the running window** instead of starting a duplicate process (which used to leave a second tray icon behind). The first instance keeps an OS-level lock next to the config file (`instance-<hash>.lock`); every further launch signals "open window" to it and exits silently. A lock left behind by a crashed process is reclaimed automatically
- **New setting "Allow multiple instances at the same time"** (modern *Settings* screen, classic *Settings* dialog → *Application*) opts out and restores the previous behaviour — every launch starts its own app. Takes effect on the next start; persisted as `ui.allow_multiple_instances` (default `false`)

#### � Network scan: Wi-Fi only (Android & iOS)
- **The network scan is now restricted to the actual connection:** Android lists only **Wi-Fi** networks (plus VPN tunnels into your network — mobile data is excluded), iOS only the **`en0` interface** (Wi-Fi), so virtual adapters (`awdl`, `utun`, VPN dummies) no longer show up as scannable networks
- **Same range filter as the desktop app:** `169.*` (APIPA / link-local) and the complete `172.*` range (VMware / Hyper-V / Docker / VPN dummy adapters) are hidden from the network list (mirrors `is_real_interface()` in `wol_app/network_scanner.py`)
- **Selection is respected:** the network list is refreshed every time the *Manage* tab opens — visible **before** pressing *Start scan* — and `scanStart` now receives the toggled selection from the UI (`{ifaces:[{name,ip,prefix,dns}]}`) instead of re-scanning everything natively. Without Wi-Fi the list shows a hint and the button is disabled (DE/EN/FR/ES)

#### �📱 Android HTML app (`android_html/`)
- New companion Android client based on the *Android 5.0* prototype: fullscreen WebView (dark/light theme, DE/EN/FR/ES), Kotlin shell + `@JavascriptInterface` bridge, real Host Service v4 dashboard (CPU/RAM/GPU/VRAM, uptime, watched llama.cpp services), batch console, network scanner, schedules, CSV/JSON log export and update check. Device import/export matches the Windows `devices.json` format. Debug APK via `.\build_html.ps1`
- **Fixed (2.3.1): host names as device addresses** — status checks and ping now resolve the name to IPv4 explicitly and try every A record (the Host Service listens on IPv4 only, so a dual-stack AAAA preference or a stale DHCP lease no longer marks devices like `blade-18.fritz.box` offline). The Ping action reports what failed (DNS vs. port) directly in the message
- **Fixed (2.3.2): blank screen after startup** — a stray brace broke the JS language packs, leaving the WebView empty; also bumped so the installed build is identifiable (2.3.1 shipped that regression)
- **Remote Desktop now launches the Windows App:** the *Remote fullscreen* / *Remote window* actions (device tiles and long-press menu) open the installed **Windows App** (formerly Microsoft Remote Desktop) with a ready-made profile — PC address (device IP, falling back to the device name) and username are pre-filled via the documented Android `rdp://` URI scheme, and the profile **stays** in the Windows App (no clean-up, unlike the desktop app). The Android URI scheme cannot carry a password (no attribute, no Credential Manager access), so the stored device password is placed on the clipboard and a toast asks you to paste it in the connect window. Missing app or missing address report a localised error (DE/EN/FR/ES)

#### 📱 iOS app (`ios/`)
- **Remote Desktop now launches the Windows App:** the *Remote fullscreen* / *Remote window* actions (device tiles and context menu) open the installed **Windows App** (formerly Microsoft Remote Desktop) with a ready-made profile — PC address (device IP, falling back to the device name) and username are pre-filled via URI (`rdp://full%20address=s:…&username=s:…`, with `ms-rd://add/host/…` as fallback candidate), and the profile **stays** in the Windows App (no clean-up, unlike the desktop app). No iOS URI scheme can carry a password, so the stored device password is placed on the clipboard (paste into the connect window, toast hint) and reported as `passwordCopied`. Missing app or missing address report a localised error (DE/EN/FR/ES). URI building lives in `Util/RemoteDesktop.swift` (pure builder, covered by `RemoteDesktopTests`); `Info.plist` lists `rdp` + `ms-rd` under `LSApplicationQueriesSchemes`
- **Fixed (2.3.2): host names as device addresses** — same as Android: `Ipv4Resolver.swift` resolves names to all IPv4 A records (deduplicated) and `HostServiceClient.connectIpv4` tries every candidate with a fresh socket for status checks and ping, so devices like `blade-18.fritz.box` (dual-stack or stale DHCP lease) are no longer shown offline. The Ping action now reports whether DNS resolution or the TCP port failed (DE/EN/FR/ES)
- The native Compose app under `android/` has been removed; `android_html/` is the Android client

#### 🔄 Remote Desktop: automatic second attempt without password
- **Fast-exit detection for xrdp/Ubuntu hosts:** when a stored password is used and `mstsc` closes again within 10 seconds (black screen, window vanishes — the typical response of an xrdp host to a wrong password), the app now asks whether to reconnect **without the stored password**. Confirming deletes the `TERMSRV/<host>` entry from the Windows Credential Manager and reopens `mstsc` with the username pre-filled, so the password can be typed directly into the Remote Desktop prompt. The password stored in the device record stays untouched, and a `RDP/WARNING` entry is written to the log
- **No false alarms:** sessions that survive the 10-second window, connections without a stored password (mstsc prompts anyway) and the retry attempt itself are never watched or re-prompted
- **`use redirection server name:i:1`:** every generated `.rdp` file now carries this option, which xrdp (Ubuntu) hosts require so the client keeps the address it connected to as the server identity after the RDP redirection hop

#### 🌐 Host names as device addresses
- **The device address field accepts host names:** besides IPv4 addresses, entries like `ubuntu-mercury` or `nas01.lan` are now valid (RFC 1123). Ping status checks, SMB shutdown and Remote Desktop all resolve names natively — useful for devices with changing DHCP addresses and for xrdp/Linux hosts that must be reached by name
- **Fixed:** `update_device()` truncated the IP field to 15 characters (IPv4 limit), silently cutting host names short; the limit is now 253 (max DNS name length)
- **Fixed (RDP to xrdp):** credentials are registered with the Credential Manager under the `TERMSRV/<host>` target that `mstsc` actually reads (previously a prefix-less generic entry that mstsc never picked up — xrdp hosts dropped the session immediately); generated `.rdp` files set `authentication level:i:0` so self-signed server certificates no longer trigger the per-connect security warning

### Version 2.2.0 - Service Watch Edition (2026-09-04)

#### 👁 Watched processes / service status
- **Process watching on the dashboard:** each device can watch up to 8 named processes on the target (e.g. `llama-server.exe`). The dashboard header shows a live **status chip** per watched process — green (running, API port answers), amber (*starting…*, process runs but the port is closed) or grey (not running); chips are hidden while the device is offline or the host service is too old
- **Services panel with details:** per watched process the dashboard shows PID, uptime, process RAM and CPU, plus the **loaded llama.cpp model** (parsed from the command line, `-m` / `--model`) when detected; llama.cpp processes get a 🦙 icon
- **API-port probing:** an entry may carry a port suffix (`llama-server.exe:8080`); the host service checks loopback reachability (250 ms, parallel) and the chip only turns green once the API also answers
- **"⚡ Inference active" badge:** heuristic indicator that lights up on the dashboard while a watched service is ready and GPU load stays high (≥ 60 % over consecutive polls)
- **Device dialog field:** watched processes are configured directly in the device dialog (*Beobachtete Prozesse*, comma-separated) — no manual `config.json` editing needed; stored per device as `"watch_processes"`
- **Host service protocol v3:** the `metrics` request accepts an optional `"watch"` list (max 8 entries); the response gains a `"processes"` map keyed by the original entry. Fully back-compatible — v2 clients and v3 clients behave correctly in both directions; older hosts simply omit the field

### Version 2.1.0 - Dashboard Edition (2026-09-03)

#### 📊 Device Dashboard (per device)
- **Live performance metrics:** a new dashboard screen shows **CPU load, RAM usage, GPU load and VRAM usage** as ring gauges with rolling sparklines (last 60 samples), plus hostname, IP · MAC, online badge and uptime. Polling interval selectable (2 / 3 / 5 / 10 s, default 3 s), auto-pauses when hidden, single-flight requests
- **Opened via the 📊 tile** on each device card/row (between the remote-desktop tiles and edit) and the context menu — deliberately **no sidebar entry**
- **GPU/VRAM via `nvidia-smi`** (utilisation + memory, multi-GPU aggregated, cached 1.5 s); machines without an NVIDIA GPU show "k/A"
- **Remote batch execution:** per-device script library (new/duplicate/delete, persisted in `config.json`), script editor with per-batch timeout (5–3600 s) and a console showing stdout/stderr, exit code and duration; running batches can be stopped
- **Double opt-in for batches (security):** a per-device "allow batch execution" checkbox in the dashboard **and** an admin-side `--enable-batch` switch on the WOL Host Service (persisted in `%ProgramData%\...\service.json`, re-read per request). Scripts run with SYSTEM privileges — disabled by default on both sides
- **Host service protocol v2:** new authenticated `metrics` and `run_batch` commands (psutil-based CPU/RAM/uptime; output size caps, UTF-8/cp850 decoding); older services are detected and reported ("Host service too old for the dashboard")
- **Cancellable workers:** dashboard metric/batch threads close their in-flight socket on cancel/back-navigation, so switching devices or closing the window never blocks

### Version 2.0.0 - Modern UI Edition (2026-09-01)

#### 🎨 Modern UI ("Dark Control Center")
- **New application design:** a sidebar-based control center with four native areas — *Geräte* (device status cards), *Verwalten* (device management + network scan), *Zeitplan* (schedules) and *Protokolle* (activity log) — plus native *Einstellungen* and *Über* screens
- **Device cards:** each device is shown as a card with a live status dot, IP/MAC, Remote-Desktop tiles (fullscreen/window) and a primary action button that switches between *Aufwecken* (wake, while offline) and *Herunterfahren* (shutdown, while online); auto-refresh every 30 s
- **Card / list dual view:** the *Geräte* screen toggles between the card grid and a **device list** (rows with status dot, name, IP · MAC and three action tiles: remote fullscreen / remote window / edit) via the icon in the top-left of the toolbar; the chosen view is persisted
- **Sort drop-down:** left of the search field — *Namen* (alphabetical), *IP-Adresse* (numeric), *MAC-Adresse* (ascending) or *Status* (online → offline → unknown); applies to both views and is persisted
- **Native settings & update screens:** *Einstellungen* (network, language, display mode, design, updates, log limit, shutdown method, RDP resolution) and *Über* (about + "Nach Updates suchen" / changelog) are full screens instead of dialogs
- **Design choice at install time:** the installer asks for **Modern app** or **Classic app** (recorded in the registry); the layout can be changed later in **Settings → Design** (requires an app restart)
- **Display mode:** dark / light / auto is respected by both layouts
- **Feature parity:** both layouts share the same engine, config, dialogs and workers — only the presentation differs

### Version 1.10.3 (2026-08-25)

#### 🖥️ Remote Desktop
- **Automatic RDP password fill-in:** Windows 10/11 `mstsc` ignores a password embedded in the `.rdp` file. The app now registers the device credentials with the **Windows Credential Manager** via `cmdkey` (`/generic:<host> /user:<user> /pass:<pass>`) before starting `mstsc`, so the password no longer has to be re-entered for each connection (falls back to the `mstsc` login prompt if registration fails)

### Version 1.10.0 - Search & Remote Desktop Edition (2026-08-22)

#### 🖥️ Remote Desktop
- **Remote Desktop sessions** from the device table context menu: right-click a device → **Remote Fullscreen** or **Remote Window**
- Uses the device's IP, username and password (credentials embedded in a temporary `.rdp` file, auto-deleted after a few seconds)
- Because Windows 10/11 `mstsc` ignores an embedded password, the app also registers the credentials with the **Windows Credential Manager** via `cmdkey` before connecting — so the password is filled in automatically (falls back to the mstsc prompt if registration fails)
- **Windowed mode** uses the resolution configured in **Settings → Remote Desktop** (`1920x1080` default, 6 presets)
- Session geometry is forced via `mstsc` command-line arguments (`/f`, `/w:`, `/h:`) for reliable full-screen/window behavior

#### 🔍 Device Search
- **Search field** above the device table in the main window and the device manager — live-filters by name, MAC, IP or user
- **Search field** in the network scanner (filters by hostname/IPv4/IPv6/MAC)
- **Search field** in the schedule manager (filters by device, time, action, days and enabled state)

### Version 1.6.0 - Improvement Edition (2026-08-05)

#### 🔒 Security & Startup
- **Lazy permissions fix:** `_fix_directory_permissions()` uses a `permissions_fixed.marker` file in `~/.wol_app/` — the `takeown`/`icacls` subprocess calls only run once per user profile (no more slow startup)
- **Logging via `logging` module** to `~/.wol_app/app.log` — security-relevant failures are never silently swallowed (`except: pass` removed)
- **Legacy plaintext passwords** are auto-re-encrypted on load (`_reencrypt_plaintext_passwords`)

#### 🛠️ Reliability
- **Thread tracking:** `_track_thread()` in `app_core.py` auto-removes QThread references on finish — no memory leak
- **Version parsing:** `_parse_version()` in `updater.py` normalizes to 3 segments and rejects invalid versions

#### ⚡ Performance
- **`wake_all()`** uses a `ThreadPoolExecutor` (max 8 concurrent)
- **Status checks** run parallel pings (max 16 concurrent)

#### 🧪 Tests & Maintenance
- **pytest suite** in `tests/` (37 tests)
- **`get_local_interfaces()`** prefers psutil, falls back to locale-aware `ipconfig` parsing
- **ruff config** in `pyproject.toml` (runs clean)

### Version 1.5.x - Scheduler/Installer Fix Editions (2026-07-19/21)

- **1.5.1 (2026-07-21) — Scheduler Fix Edition:** Scheduler reliability improvements
- **1.5.0 (2026-07-19) — Installer Pro Edition:** Professional installer with Windows registry (Add/Remove Programs) integration

### Version 1.4.x - Feature Editions

- Multi-language support (English, German, French, Spanish)
- Network scanner with DNS name resolution
- Remote shutdown via TCP shutdown client
- Auto-update checking from GitHub Releases

### Version 1.3.3 - Console Flash Fix Edition (2026-07-18)

#### 🐛 Bug Fixes
- **Eliminated console flash on startup:** Added `creationflags=subprocess.CREATE_NO_WINDOW` to all permission-related subprocess calls (`takeown`/`icacls`) in `_fix_directory_permissions()` — no more flickering terminal windows at app launch

### Version 1.3.2 - Installer Permissions Fix Edition (2026-07-15)

#### 🔧 Installer Improvements
- **Permissions Fast-Path:** Added pre-check to skip permission fixes when user already has full control (~1 sec vs ~30+ sec on data migration)
- **Fixed icacls syntax:** Corrected `/grant:f` (invalid) to `/grant` with `(CI)(OI)F` flag
- **Removed parent directory fix:** Eliminated unnecessary `icacls` on entire user home directory (`C:\Users\cp`) that caused 30-second timeouts
- **Reduced timeouts:** All permission commands reduced from 30s to 15s per step

### Version 1.3.1 - Security Enhanced Edition (2026-07-14)

#### 🔒 Security Improvements
- **Command Injection Protection:** All subprocess calls use `shell=False` with input validation
- **Path Traversal Protection:** Secure path processing with permission controls
- **Password Security:** AES-256-GCM encryption with DPAPI, memory sanitization
- **DoS Protection:** Resource limits for network scans (16 threads, 2s timeout, 256 hosts)
- **Input Validation:** Comprehensive validation of all user inputs
- **Security Documentation:** Added SECURITY.md with detailed analysis

#### 🔧 Technical Changes
- `network_scanner.py`: Secure subprocess execution with resource limits
- `crypto.py`: Memory sanitization for passwords, input validation
- `config.py`: Path validation, secure file permissions, log sanitization
- `views/device_edit_dialog.py`: Input validation for devices
- `utils.py`: Input validation for network settings
- `wol_engine.py`: Secure magic packet creation and status checks
- `installer.py`: Secure deletion of user data, version 1.3.1

#### ✅ Tests
- All security tests pass successfully
- Comprehensive input validation verified
- Encryption/decryption functionality confirmed

### Version 1.2.1
- Previous stable release
