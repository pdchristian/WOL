# Wake-on-LAN Manager – HTML-App für Android (`android_html/`)

Eigenständige Android-Variante als **WebView-Shell**: Die komplette UI ist HTML/CSS/JS
(abgeleitet vom Prototyp `design_prototype/Android_50.html`) und wird von einer dünnen
Kotlin-Schicht mit nativen Fähigkeiten versorgt. (Eine frühere native Compose-Variante
unter `android/` wurde mit 2.3.1 entfernt; diese App ist die Android-Version.)

## Build

Voraussetzungen (wie in `build_html.ps1` hinterlegt):

- JDK 21: `C:\Program Files\Android\openjdk\jdk-21.0.8`
- Gradle 8.7: `C:\tools\gradle-8.7\bin\gradle.bat` (kein Wrapper)
- Android SDK: `C:\Users\cp\AppData\Local\Android\Sdk` (in `local.properties`)

```powershell
# APK bauen (-> dist_onefile\wolmanager-android-html-<version>-<build>-debug.apk)
.\build_html.ps1

# inklusive Unit-Tests
.\build_html.ps1 -Tests
```

Installation auf dem Gerät: APK kopieren und öffnen (Debug-Signatur), z. B.
`adb install -r dist_onefile\wolmanager-android-html-<version>-<build>-debug.apk`
(`<version>` = `versionName` unten, `<build>` = Git-Commit-Zähler, siehe
[BUILD.md](../BUILD.md)).

Wichtige Parameter: `applicationId de.wolmanager.html`, `versionName 2.7.4`,
`versionCode` = Build-Nummer (automatisch: `-PwolBuild`, `WOL_BUILD` oder `git`
in `wolBuildNumber()` — nicht mehr von Hand erhöhen), minSdk 26, compileSdk 34,
AGP 8.5.2, Kotlin 2.0.21 – **kein Compose**.

## Architektur

```
WebViewActivity (ComponentActivity, fullscreen, edge-to-edge)
 └── WebView  →  file:///android_asset/app/index.html
      ├── bridge.js   – JS-Fassade window.Native (real / Browser-Demo-Stub)
      ├── app.css     – Stil aus Android_50.html, ohne Phone-Frame
      └── app.js      – komplette UI (I18N de/en/fr/es, Screens, Sheets)
 └── Bridge ("Android")  – @JavascriptInterface, JSON camelCase
      ├── AppContainer (WolApplication): Repo, SecureStore, HostServiceClient,
      │   NetworkScanner, ScheduleEngine/Worker (WorkManager), MagicPacket
      └── SAF: CreateDocument/OpenDocument für Geräte-Import/-Export und CSV
```

### Bridge-Protokoll (JS ↔ Kotlin)

- Aufruf: `Android.call(callId, method, paramsJson)` → Antwort asynchron über
  `window.__nativeResult(callId, {ok:true,data}|{ok:false,error})`.
- Events (Streaming): `window.__nativeEvent({type, …})` mit Typen
  `scan-progress`, `scan-found`, `scan-done`, `wake-result`, `wake-all-done`,
  `status`, `status-done`, `exported`, `imported`.
- `Android.setSheetOpen(bool)` –Native meldt offenes Bottom-Sheet; die
  Zurück-Taste schließt zuerst das Sheet (`WebViewActivity.onBackPressed`).

Methoden: `snapshot`, `info`, `saveDevice`, `deleteDevice`, `getPassword`,
`apiKeyShareCount`, `applyApiKey`, `saveSchedule`, `deleteSchedule`, `saveSettings`,
`resetSettings`, `clearLogs`,
`log`, `wake`, `shutdown`, `status`, `ping`, `metrics`, `runBatch`,
`scanIfaces`, `scanStart`, `scanStop`, `wakeAll`, `refreshStatus`,
`exportDevices`, `exportCsv`, `importDevices`, `updateCheck`, `vibrate`,
`hostGetDevices`, `applyHostDevices`, `remote`.

`hostGetDevices({host,username,password})` / `applyHostDevices({indices})` (**Von Host laden**,
Mobil-Version **2.7.3**): die Bridge holt die Geräteliste eines anderen PCs über das bestehende
Host-Service-Kommando `get_devices` (**Protokoll v12**, unverändert) und schickt sie als
Vergleichsliste zurück (`{hostname, os, skippedInvalid, rows}` mit `i, action, name, mac, ip,
username, enabled, watch, allow_batch, batchCount` pro Zeile). `app.js` zeigt daraufhin eine
**Abhak-Liste** im Bottom-Sheet: `new`/`update` vorausgewählt, `unchanged` abgeblendet und
deaktiviert, Filterfeld, Fußzeile `Neue · Aktualisiert · Übersprungen`, Apply zählt die Haken.
`applyHostDevices` übernimmt die markierten Zeilen und antwortet `{added, updated, devices}`;
der Plan liegt zwischenzeitlich in `Bridge.lastHostRows` (danach ohne erfolgreichen Abruf →
Fehler `stale`). Regeln und Grenzen sind die des Desktop-Imports (`util/DeviceMerge.kt` ist der
Port von `wol_app/device_merge.py`): Treffer **MAC (normalisiert) → IP (klein) → exakter Name**,
 nichts wird gelöscht, Grenzen 64/253/64 Zeichen, 8 Merker, 20 Batches, und ein **leerer**
`watch_processes`-/`batches`-Wert bedeutet *bestehende Liste behalten*. Passwörter und API-Keys
verlassen das Telefon nie: `get_devices` sendet sie nicht, und beim Anwenden holt die Bridge den
aktuellen Wert aus dem SecureStore zurück (`repo.snapshot` enthält sie grundsätzlich leer).
Fehler Zuordnung wie am Desktop: `network_untrusted` / `no_config` / Host ohne v12
(„Unknown command“) → Toast `load.err.*`. **Push to Hosts (v13) bleibt dem Desktop vorbehalten.**
Tests: `DeviceMergeTest.kt` (7, im Suite-Lauf mit `.\build_html.ps1 -Tests`).

`apiKeyShareCount({id})` / `applyApiKey({id})` (Parität Desktop, 2026-12-08): nach dem
Speichern fragt die App, ob der API-Key des gespeicherten Geräts auf **alle anderen**
übernommen werden soll (der Key gehört zum Inferenz-Server, nicht zum Login — anders als
beim Passwort, das am Benutzer hängt). Gezählt wird hier, weil die UI die gespeicherten
Keys nie sieht: beide Methoden lesen den Key aus dem SecureStore des Geräts `id`, Kandidaten
sind die Geräte mit abweichendem Key (`SharedSecret.apiKeyShareIds` in `data/SharedSecret.kt`,
ist identisch in iOS `Model/SharedSecret.swift`). Leerer Key → keine Frage.

`remote({id, mode})` öffnet die installierte **Windows App** (früher „Microsoft
Remote Desktop“, `com.microsoft.rdc.androidx`). Reihenfolge:

1. **`.rdp`-Datei** (bevorzugt): Die Bridge schreibt `<cache>/rdp/<Gerätename>.rdp`
   (`full address`, `username`, best effort `password:54:` = base64 UTF-16LE,
   `authentication level:i:0`, `use redirection server name:i:1`, `screen mode id`)
   und übergibt sie per `ACTION_SEND` (`application/rdp`, `FileProvider`
   `${applicationId}.fileprovider`, fest auf das Windows-App-Paket gerichtet).
   Vorteil: Die Verbindung trägt in der Windows App den **Gerätenamen** und bleibt
   dort bestehen.
2. **URI-Fallback** (`rdp://full%20address=s:…&username=s:…` → `ms-rd://add/host/…`),
   wenn die Datei nicht übernommen wird; Profilname ist dann die Adresse.

Zusätzlich legt die Bridge das Geräte-Passwort in die **Zwischenablage** (das
URI-Schema kann kein Passwort übertragen, und mobile Clients lesen `password:`
möglicherweise nicht) und die UI weist per Toast darauf hin. Fehler:
`remote.notinstalled` (keine App), `remote.nohost` (keine Adresse). Antwort enthält
`viaFile` (true → Toast `remote.profile` mit Gerätenamen).
URI-/Datei-Bau und Namensbereinigung: `util/RemoteDesktop.kt` (JVM-testbar).

### Entwicklung im Browser (ohne Gerät)

`app/src/main/assets/app/index.html` direkt im Desktop-Browser öffnen. Ohne
`window.Android` schaltet `bridge.js` automatisch auf einen Demo-Stub mit
Prototyp-Daten (Fractal/A4-H20/A4-TV, simulierte Metriken/Scans) um.
Syntax-Check: `node --check app.js && node --check bridge.js`.

## Unterschiede zur nativen Compose-Variante / Windows-App

- **Entfernt:** Einstellungsfelder „Auflösung“ und „Design (Klassisch/Moderne)“,
  Shutdown-Methode SMB (nur Host Service v4), Statusbar-Uhr/Phone-Rahmen.
- **Einstellungen (ab 2.4.0) wie am Desktop gruppiert:** drei Karten *Netzwerk*
  (Broadcast-IP/Port), *Darstellung* (Sprache/Anzeigemodus) und *Sonstiges*
  (Protokolleintrag, Update-Schalter + Intervall). Keine neuen Felder – die
  Desktop-Gruppe *Remote-Zugang* entfällt, da es auf dem Telefon weder `mstsc`
  noch TurboVNC gibt. Markup: `renderSettings()` in `app.js` (Klasse `.group`,
  i18n `set.group.*`), identisch in `ios/WebApp`; alle Felder linksbündig.
- **Remote-Desktop:** öffnet die Windows App — bevorzugt per `.rdp`-Datei
  (Gerätename = Profilname, Rechner + Benutzer vorausgefüllt), sonst per
  `rdp://`-URI; das Passwort liegt zusätzlich in der Zwischenablage (URI-Schema
  kann es nicht übertragen). Profil bleibt bestehen. Siehe `remote`-Methode oben.
- **Netzwerk-Scan:** TCP-Sweep (Ports 8765, 445, 135, 80, 443, 22). Ab 2.3.4 nur
  über die **tatsächliche Verbindung**: WLAN-Transport (plus VPN-Tunnel), Mobilfunk
  aus; Bereichsfilter blendet `169.*` (APIPA) und komplett `172.*`
  (Virtualisierungs-/VPN-Adapter) aus — Parität zur Desktop-App
  (`is_real_interface`). Die Netzliste wird beim Öffnen des Verwalten-Tabs
  geladen (sichtbar **vor** „Scan starten“) und zeigt die **Netzadresse** des
  Netzes (`network`, z. B. `192.168.2.0/24`) statt der Adapteradresse; der Sweep
  beginnt ebenfalls bei der Subnetzadresse (`NetworkScanner.networkAddress`).
  `scanStart` erhält die UI-Auswahl
  (`{ifaces:[{name,ip,prefix,dns}]}`) und scannt exakt diese. Ohne WLAN: Hinweis
  „Kein WLAN-Netzwerk gefunden“ + deaktivierter Button. Android liefert keine
  MAC-Adressen → gefundene Geräte werden mit Platzhalter-MAC
  `00:00:00:00:00:00` in den Dialog übernommen.
- **Gerätekachel: geladenes Modell + Inferenz-Blitz (Parität Windows, 2026-12-08):** die
  Geräteübersicht zeigt in Kachel **und** Liste nicht mehr die MAC-Adresse, sondern das gerade
  auf dem Host geladene Modell (`modelText()`: erstes Modell + `+N`, bei > 30 Zeichen mit `…`
  abgeschnitten, vollständige Liste im Tooltip `devices.model_tip`; Quelle: `loadedModels()`
  aus `processes` desselben 20-s-`metrics`-Sweeps, nur Entries mit `running` oder
  `api_port_open`, `model_states` (v11) wohnen zuerst). Die MAC bleibt in *Verwalten* und im
  Dashboard. Links neben dem Statuspunkt sitzt der Inferenz-Blitz (SVG-Zap im Wrapper `.stat`,
  CSS `.infer.on|idle|warn`): **active** (Orange, pulsiert) / **idle** (abgedunkelt) /
  **warn** und **warn_key** (amber durchgestrichen: `/metrics` nicht lesbar bzw. API-Key
  gesetzt, aber Host Service < v10) / kein Blitz bei **hidden** (überwachter API-Port zu) oder
  fehlendem Urteil (Host < v9, nicht erreichbar → letzten Zustand behalten) —
  `inferState()` spiegelt das Windows-`derive_inference_state`. Daten: Host-Protokoll v9
  `requests_active`, durchgereicht in `WatchInfo.requestsActive` + `Bridge.metricsToJson`
  (iOS: `Models.swift` + `MetricsUI`). i18n `infer.*` (DE/EN/FR/ES). Prototypen
  `Android_50.html`/`iOS_50.html` zeigen es mit Seed-Modellen + idle/active-Timer.
- **Dashboard:** echte Host-Service-v4-Metriken (CPU/RAM/GPU/VRAM, überwachte
  Prozesse mit PID/API-Port, Modell-Badges) im eingestellten Intervall.
  Wischen nach links/rechts wechselt zum nächsten/vorherigen Gerät – in
  genau der Reihenfolge, die gerade im Gerätemanager sortiert ist
  (`sortDevices()`; Anzeige `Position/Gesamt` neben dem Titel, zyklisch).
- **Batch-Bibliothek (Parität Desktop, 2.3.7):** die Liste zeigt pro Zeile den
  **Titel** (kein Skript/Timeout) mit 6-Punkte-Grip links und **Play-Badge**
  (`.playBtn`) rechts — wie `BatchListWidget` am Desktop. **Drag & Drop**
  sortiert vertikal: Touch =
  300 ms **halten** dann ziehen, Maus = Bewegung > 8 px; Drop-Indikator =
  Akzentlinie. Die visuelle Reihenfolge IST die persistierte Reihenfolge
  (`device.batches` → `saveDeviceNative`), ein Drop löst **kein** Öffnen aus
  (`batchDragEndedAt`-Guard in `batch-sel`). **Klick/Tap** auf einen Titel
  öffnet den Batch-Editor **unterhalb** der Liste (Titel/Skript/Timeout/
  „Batches erlauben“/Speichern/Ausführen + Konsole); erneutes Tippen auf den
  geöffneten Titel schließt ihn wieder. Der Metrik-Tick pausiert `renderDash()`
  während eines Drags (`batchDragActive`), damit die gezogene Zeile nicht aus
  dem DOM gerissen wird; `.batchList` ist vom Wisch-Gesten-Handler ausgenommen.
- **Ausführen mit Rückfrage (Parität Watch/Desktop):** der **Play-Badge**
  (`data-act="batch-play"`) wählt zuerst die Zeile aus (Editor und Konsole
  zeigen danach denselben Batch) und öffnet dann die Bestätigungs-Karte
  (`.playIcon` wie `.powerIcon`, aber Akzentfarbe; Texte `batch.run.title` /
  `batch.run.message` mit `{name}`/`{device}`; Ja/Nein). Auch der
  **Ausführen**-Knopf (`batch-run`) läuft über `requestRunBatch()` – ohne „Ja“
  startet nichts. Ist `allow_batch` aus, ist der Badge abgedunkelt und ein Tap
  zeigt nur den Hinweis `batch.disabled` als Toast; gleiches gilt für einen
  noch ungespeicherten Batch (`batch.save.first`). Der Badge ist ein
  `<button>`, deshalb startet von ihm aus **kein** Drag (`pointerdown`
  ignoriert Buttons). Identisch in `ios/WebApp/`.

## Windows-Kompatibilität der Geräte-Dateien

- `devices.json` im App-Speicher ist ein **JSON-Array** im Windows-Format
  (`name, mac, ip, username, enabled, batches, allow_batch, watch_processes, api_key`).
- Passwörter und API-Keys liegen in `EncryptedSharedPreferences` (`pw_<id>` ·
  `key_<id>`), nie in `devices.json`. Das Geräte-Sheet sendet den API-Key
  (`api_key`) und erhält nur das Flag `hasApiKey` zurück – leeres Feld beim
  Bearbeiten = gespeicherten Key behalten (wie beim Passwort), nur druckbares
  ASCII, max. 128 Zeichen. `metrics` sendet `api_key` an den Host Service
  (Protokoll v10), damit der Inferenz-Blitz auch bei Key-geschützten Servern misst.
- **Export** (SAF): JSON-Array mit **Klartext-Passwörtern** und Klartext-API-Key –
  der Windows-Import (`wol_app/device_io.py`) liest beides und verschlüsselt
  selbst. Überwachte Prozesse (`watch_processes`) werden mit exportiert (leere
  Liste entfällt).
- **Import:** JSON-Array; matching per Name (Update) sonst Neuanlage; ungültige
  MACs werden übersprungen; DPAPI-verschlüsselte Passwörter (Base64 ≥ 13 Bytes)
  und Windows-API-Keys (`enc:` + AES-GCM) können hier nicht entschlüsselt werden
  und werden geleert (fehlender Schlüssel = bestehende behalten);
  `watch_processes` werden übernommen (fehlender Schlüssel = bestehende behalten).

## Bekannte Fallstricke

- `MulticastLock.acquire()` muss **ohne Argument** aufgerufen werden.
- `File.renameTo()` überschreibt nicht – temporäre Datei vorher löschen (Repo-Atomarwrite).
- Dashboard-Tick rendert DOM neu → Event-Delegation nur über
  `[data-act]`/`[data-id]`-Selektoren, nie über gespeicherte Knotenreferenzen.
- `kotlinx.serialization`: `intOrNull`/`booleanOrNull` sind **Properties**, keine Funktionen.
- `Bridge` hat ein Property `host: BridgeHost`. Eine lokale `val host` im selben
  Scope **überschattet** es → `host.openExternal(...)` schlägt fehl (Unresolved).
  Lokale Host-Variable deshalb `rdpHost` nennen.
- Theme-Umschaltung wirkt auf `document.documentElement` (`html[data-theme=…]`),
  nicht mehr auf `#phone`.
- `app.js` und `bridge.js` existieren zweimal (`app/src/main/assets/app/`, `ios/WebApp/`) –
  Funktions-Hunks immer in **beide** Kopien. Die Section-Kommentare aus `═`-Zeichen sind dabei
  **schlechte Anker**: die Anzahl der Boxzeichen unterscheidet sich zwischen den Kopien
  (iOS-Kommentar „Render: Zeitplan“ hat 26 + 30, der Android-Kommentar andere Werte) – immer an
  Code verankern, danach `diff` beider Kopien als Kontrolle.
- `getDevices` muss **`send()`** (Rohtext-Hülle) benutzen, nicht `request()`: `request()`
  verschluckt das `error`-Feld und liefert nur die `message` – die Unterscheidung
  `network_untrusted` / `no_config` und der Host vor v12 (`Unknown command: get_devices` →
  Sentinel `ERR_UNSUPPORTED`) braucht aber beides. Auf der iOS-Seite gilt das spiegelbildlich:
  dort bekommt `requestSync` die alte `status`-Abbildung, dafür existieren jetzt
  `sendRaw`/`requestRawSync` – das `HostResult`-Enum darf **keine** neuen Cases bekommen
  (andere `switch`e sind erschöpfend, hier kompiliert nichts zur Kontrolle).
