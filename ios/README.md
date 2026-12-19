# Wake-on-LAN Manager — iOS (Swift + WKWebView)

Native iOS-App (Swift, UIKit) mit dem Web-Frontend aus `WebApp/` in einer
`WKWebView` — gleiche Architektur wie `android_html/`, identische
Funktionalität wie die Windows- und Android-App (Protokoll v4).

Frontend-Referenz: `../design_prototype/iOS_50.html`

## Aufbau

```
ios/
├── project.yml                 # XcodeGen-Konfiguration (bevorzugt)
├── WolManager.xcodeproj        # Mitgeführtes Fallback-Projekt
├── WebApp/                     # HTML/CSS/JS-Frontend (in den Bundle kopiert)
│   ├── index.html
│   ├── app.css                 # iOS-Optik (Dark/Light, Safe-Area, SF-Fonts)
│   ├── app.js
│   └── bridge.js               # JS-Bridge (window.Android → native)
├── WolManager/                 # Swift-Quellen
│   ├── AppDelegate.swift / SceneDelegate.swift
│   ├── AppContainer.swift      # Services + Scheduler-Ticker
│   ├── Info.plist
│   ├── Assets.xcassets         # AppIcon (1024), AccentColor, LaunchBackground
│   ├── Model/                  # Models, Repo (JSON-Dateien), SecureStore (Keychain)
│   ├── Net/                    # MagicPacket, HostServiceClient (TCP 8765), NetworkScanner, Ipv4Resolver
│   ├── Sched/                  # ScheduleEngine + BGAppRefreshTask
│   ├── Util/                   # Validation, Csv, UpdateCheck, Haptics, RemoteDesktop, MetricsUI
│   ├── Watch/                  # WatchBridgeService (WCSession) + WatchCommandDispatcher
│   └── WebView/                # Bridge (29 Methoden), WebViewController, DocumentPicker
├── WolManagerWatch/            # Apple-Watch-App (SwiftUI, watchOS 10+)
│   ├── WatchApp.swift          # @main + AppState (Geräte, Wake/Shutdown, Batches, Polling)
│   ├── Models.swift            # WatchDevice / WatchBatch / WatchMetrics / WatchProcess (Codable)
│   ├── WatchService.swift      # WCSession-Client (sendMessage → Dispatcher)
│   ├── DeviceListView.swift    # Karten/Liste + Power-Button + Status-Pill + ToastOverlay
│   ├── ShutdownConfirmView.swift  # Bestätigungs-Karte (rote Ja/Nein-Buttons)
│   ├── BatchRunConfirmView.swift  # Bestätigungs-Karte vor der Batch-Ausführung
│   ├── DashboardView.swift     # Dienste-Chips, 2×2-Ringe, Batch-Zeilen (Play-Dreieck)
│   └── Resources/Localizable.xcstrings  # de/en/fr/es
└── WolManagerTests/            # XCTest-Suite (11 Klassen)
```

## Build auf dem Mac (Apple Silicon)

Voraussetzungen: macOS mit **Xcode 15+** (iOS-Simulator 16+), optional Homebrew.

### Variante A — XcodeGen (bevorzugt, Projekt aus `project.yml`)

```bash
brew install xcodegen
python3 write_build_info.py --ios   # Build-Nummer (Git-Commits) in project.yml
cd ios
xcodegen generate
open WolManager.xcodeproj
```

Dann in Xcode: Target *WolManager* → *Signing & Capabilities* → eigenes
Team wählen → ▶ (iPhone 15 Simulator).

### Variante B — mitgeführtes `.xcodeproj` direkt öffnen

```bash
cd ios
open WolManager.xcodeproj
```

Das Projekt ist bereits checkt; nur das Signing-Team eintragen.

> **Neue Quelldateien:** ohne `xcodegen` (z. B. auf Windows) muss eine neue `.swift`
> **von Hand** in `WolManager.xcodeproj/project.pbxproj` eingetragen werden — vier Einträge
> mit je einer frischen 24-Hex-ID: `PBXBuildFile`, `PBXFileReference`, `children` der
> Ziel-Gruppe und `Sources`-Phase. Test-Dateien an eine bestehende Testklasse anhängen
> (z. B. `DeviceMergeTests` in `ValidationTests.swift`) spart den fünften Eintrag.
> `MARKETING_VERSION`/`CURRENT_PROJECT_VERSION` in der pbxproj sind nicht automatisch
> aktuell — `xcodegen generate` auf dem Mac zieht sie aus `project.yml`.

### TestFlight-Bau (Archiv + IPA)

```bash
./packaging/ios/build_ios.sh              # Build-Stempel + xcodegen + Archiv + IPA
./packaging/ios/build_ios.sh --tests      # vorher XCTest auf dem Simulator
./packaging/ios/build_ios.sh --upload \
    --issuer <UUID> --key <KEY-ID> --key-path AuthKey_XXXX.p8
```

Das Skript baut **immer** über `xcodegen generate` — sonst stehen
`MARKETING_VERSION`/`CURRENT_PROJECT_VERSION` in der `pbxproj` noch auf dem alten
Stand, und Xcode zeigt die falsche Version. `python3 write_build_info.py --ios`
(trifft es beim `--ios` alle iOS-Targets) setzt die Build-Nummer von **iPhone und
Apple Watch** auf denselben Git-Wert; App Store Connect verlangt pro Version eine
neue, unbenutzte Build-Nummer. Ausgabe:
`ios/build/WolManager_<version>-<build>.xcarchive` und
`dist/ios/testflight/WolManager.ipa`. Ohne API-Key der zweite Weg: Xcode →
Window → Organizer → dieses Archiv → *Distribute App* (dafür legt Xcode das
Apple-Distribution-Zertifikat an).

### Tests

```bash
cd ios
xcodebuild -scheme WolManager -destination 'platform=iOS Simulator,name=iPhone 15' test
```

### Device-Build (Gratis-Apple-ID reicht zum Testen auf dem eigenen iPhone)

Gerät anschließen, in Xcode Team + Bundle-ID `de.wake-on-lan-manager` setzen,
„Trust" auf dem Gerät bestätigen, ▶ drücken.

## Berechtigungen / Hinweise

- **Lokales Netzwerk**: Beim ersten Wake/Scan/Status fragt iOS
  „Standortfreigabe für das lokale Netzwerk" — zwingend *Erlauben*,
  sonst scheitern WOL, Scan und Host-Service (iOS 14+).
- **Ping**: iOS erlaubt kein ICMP — die Ping-Funktion mißt die
  TCP-Verbindungszeit zu Port 8765 (oder Geräte-Port). Der Ping meldet jetzt
  differenziert, ob die DNS-Auflösung des Host-Namens fehlschlug oder der
  Port nicht erreichbar ist (statt nur „Ziel nicht erreichbar").
- **Host-Name statt IP**: Wie Android löst `Ipv4Resolver.swift` Namen gezielt
  zu **allen** IPv4-A-Records auf, und `HostServiceClient.connectIpv4` probiert
  jeden Kandidaten mit frischem Socket (Status + Ping). Damit werden Geräte mit
  Dual-Stack (AAAA) oder Mehrfach-/veralteten A-Records (z. B.
  `blade-18.fritz.box`) nicht mehr fälschlich als offline angezeigt.
- **Remote-Desktop** (2.3.3): Öffnet die **Windows App** (ehem. Microsoft
  Remote Desktop) per URI – Kandidaten: `rdp://full%20address=s:…&username=s:…`
  (Legacy, für iOS dokumentiert) und `ms-rd://add/host/…?username=…`
  (Schemata in `LSApplicationQueriesSchemes`). Host = IP/Hostname, sonst
  Gerätename; der Benutzer wird vorbefüllt. Kein Schema überträgt Passwörter
  → das Passwort wird in die **Zwischenablage** kopiert und die Web-UI zeigt
  einen Hinweis-Toast. Das beim Verbinden entstehende Profil bleibt auf dem
  Gerät bestehen (gewollt – kein Löschen wie unter Windows). Fehler:
  `remote.notinstalled` / `remote.nohost`.
- **Dashboard-Wischen**: Im Dashboard wechselt ein Wisch nach links/rechts zum
  nächsten/vorherigen Gerät – in genau der Reihenfolge, die gerade im
  Gerätemanager sortiert ist (zyklisch, Anzeige `Position/Gesamt` neben dem
  Titel). Kurzer Haptik-Impuls bei Wechsel; vertikales Scrollen bleibt erhalten.
- **Batch-Ausführen mit Rückfrage** (Parität Apple Watch und Desktop): jede
  Batch-Zeile im Dashboard trägt rechts einen runden Play-Badge (`.playBtn`);
  Tippen wählt zuerst die Zeile und öffnet dann die Bestätigungs-Karte
  (`batch.run.title` / `batch.run.message` mit Batch-Name und Gerät, Ja/Nein).
  Auch der **Ausführen**-Knopf fragt jetzt zuerst – ohne „Ja“ startet nichts.
  Details: `../docs/android/html-app.md` (gleicher Code in `WebApp/` und
  `android_html/`).
- **Passwörter** liegen im Keychain
  (`kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`), `devices.json`
  bleibt frei von Klartext — wie auf Android.
- **Hintergrund**: Zeitpläne laufen best-effort weiter (Timer bei aktiver
  App + `BGAppRefreshTask` `de.wolmanager.schedule-refresh` mit 20-Minuten-
  Nachhol-Fenster). iOS kann Hintergrund-Timer jederzeit pausieren —
  Wecker funktionieren zuverlässig, wenn die App regelmäßig geöffnet wird.
- **Datenformat**: identisch zur Windows-App (`devices.json` als Array,
  snake_case-Felder); Export/Import über den iOS-Datei-Picker.

## Bridge-Vertrag (JS ↔ Swift)

Identisch zu `android_html/`: `window.Android.call(callId, method, paramsJson)`
→ `window.__nativeResult(callId, {ok, data|error})`, Events via
`window.__nativeEvent({type, ...})`. iOS ergänzt `remote {id, mode}` →
`{ok, host, username, passwordCopied, hasPassword}` (Fehler
`remote.notinstalled` / `remote.nohost`). Details: `WolManager/WebView/Bridge.swift`,
`WolManager/Util/RemoteDesktop.swift`.

Seit Mobil-2.7.3 zusätzlich `hostGetDevices {host,username,password}` →
`{hostname, os, skippedInvalid, rows}` und `applyHostDevices {indices}` →
`{added, updated, devices}` („Von Host laden“, Host-Service **v12**): die abgerufene Liste wird in
`Bridge.lastHostRows` gepuffert (Apply ohne vorheriges Fetch → `stale`), Vergleich und Übernehmen
passieren in `WolManager/Util/DeviceMerge.swift` (Port von `wol_app/device_merge.py` — Treffer
MAC → IP → Name, Grenzen 64/253/64, leere `watch_processes`/`batches` bedeuten *behalten*).
Passwort und API-Key werden beim Anwenden aus dem Keychain zurückgelesen (`getPassword` /
`getApiKey`) und niemals übers Netz geschickt; `HostServiceClient.getDevices` nutzt `sendRaw` /
`requestRawSync`, weil die Fehlercodes (`no_config`, `network_untrusted`) und die
„Unknown command“-Meldung eines Hosts < v12 aus dem vollen Body gelesen werden müssen —
das `HostResult`-Enum bekommt deshalb **keine** neuen Cases.

## Apple-Watch-App (`WolManagerWatch/`)

Eigene SwiftUI-App (watchOS 10+) — bewusst minimiert gegenüber iPhone/Android:
Geräte als Karten oder Liste, Power-Icon zum Aufwecken/Herunterfahren,
vereinfachtes Dashboard inklusive der Batches des Geräts. Keine Zeitpläne,
Protokolle, Einstellungen, Verwaltung, kein Remote Desktop (auf der Watch
sinnfrei). Frontend-Referenz: `../design_prototype/Watch.html`.

- **Kommunikation**: ausschließlich via `WatchConnectivity` über das iPhone —
  kein direktes LAN vom Watch. Die Watch sendet Befehle per `sendMessage` an
  `WatchBridgeService`/`WatchCommandDispatcher` (iPhone-Seite), die über
  `AppContainer` (Wake/Shutdown/Metriken/Batches) ausführen. Passwörter verlassen
  niemals das iPhone (Keychain); die Watch sieht nur `hasPassword`.
- **Befehle** (JSON, `{ok:true,…}|{ok:false,error}`):
  `snapshot` (Geräte inkl. Batches), `statusAll` (Online-Flags), `wake {id}`,
  `shutdown {id}`, `metrics {id}` (Prozent/GB über `MetricsUI`),
  `runBatch {id,batchId}` (Start-Bestätigung). Ergebnis eines Batches kommt
  zusätzlich als Push: `{event:"batchResult", id, batchId, name, ok, exitCode,
  durationMs}`. Verträge: `WolManager/Watch/WatchCommandDispatcher.swift`.
- **Batches**: eigenes Feld in `DashboardView` — Titel links, Play-Dreieck
  rechts, **keine** Grip-Punkte und keine Sortierung auf der Watch. Die
  Reihenfolge ist immer die der iOS-App (persistierte `device.batches`-Liste);
  `snapshot` und `applicationContext` nutzen dieselbe Feldmenge
  (`WatchCommandDispatcher.devicePayload`), und `repo.onChange` stößt den
  Snapshot an — nach dem Umsortieren am iPhone folgt die Watch ohne manuelles
  Neuladen. Es reisen nur `id` + `name` zur Watch (Skripte bleiben auf dem
  iPhone). Tippen öffnet erst das Bestätigungs-Popup `BatchRunConfirmView`
  (analog zum Herunterfahren); danach startet `runBatch`, und das Ergebnis
  meldet der Dispatcher per Push als Toast (ein Batch kann Minuten laufen, eine
  synchron beantwortete Nachricht würde am Watch-Timeout scheitern). Ohne
  Freigabe am Gerät (`allow_batch`) bleibt es bei einem Hinweis
  (`batch_disabled`).
- **Offline-Fallback**: `applicationContext` hält den letzten Geräte-Snapshot;
  ist das iPhone nicht erreichbar, zeigt die Watch ihn mit Warnbox
  („iPhone nicht erreichbar"). Wake-Polling prüft nach dem Magic-Packet bis zu
  60 s, wann das Gerät online geht.
- **Aktivierung**: `AppDelegate` ruft `WatchBridgeService.shared.activate()`
  (nur wenn `WCSession.isSupported()`). Die iPhone-App muss installiert und
  mindestens einmal geöffnet sein.
- **Build**: eigenes Schema `WolManagerWatch` (watchOS 10+, Bundle
  `de.wolmanager.watch`, Companion `de.wolmanager`). Auf dem Mac:
  `xcodegen generate` (erzeugt auch den Watch-Target aus `project.yml`) oder
  das mitgeführte `.xcodeproj` öffnen und das Watch-Schema auf einem
  Watch-Simulator (Ultra/9, watchOS 10) starten.
- **Tests**: `WolManagerTests/WatchCommandDispatcherTests.swift` prüft den
  Dispatcher (Passwort-Freiheit im Snapshot, Batch-Reihenfolge ohne Skripte,
  Wake/Shutdown-Delegation, Status-Filter, Metriken, Batch-Start + Ergebnis-Push,
  Fehlerpfade) gegen `FakeWatchActions` — ohne Netzwerk/Watch.
