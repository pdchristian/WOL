# Build Guide — Wake-on-LAN Manager

Kurze, pragmatische Bauanleitung für alle Plattformen. Version ist immer
`wol_app/__init__.py` (Single Source of Truth); die Build-Skripte synchronisieren
die Docs automatisch (`update_docs_version.py`). Zusätzlich bekommt jeder Build
eine **Build-Nummer** aus Git (`write_build_info.py`) — siehe
[Build-Nummer](#build-nummer-alle-plattformen).

Vor dem jeweiligen Plattform-Build:

```bash
# Windows
py -3.12 -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt

# macOS / Linux (venv-Name dort: .venv)
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
```

`requirements-dev.txt` bringt PyInstaller, pytest und jsonschema mit.

---

## Windows (v2.7.4)

Kompletter Build in einem Schritt:

```powershell
.\build.ps1
```

Ablauf (8 Schritte): Docs-Sync → Build-Stempel (`write_build_info.py`) → Clean →
App (`Wake-on-LAN Manager.spec`) →
Host Service (`wol_host_service.spec`, onedir) + onefile-Variante → Uninstaller →
Installer-Helper → Inno Setup (`setup.iss` →
`dist\Wake-on-LAN Manager WinInstaller <version>-<build>.exe`).

- **Pflicht:** Projekt-`venv\` muss existieren — das Skript erzwingt
  `venv\Scripts\python.exe -m PyInstaller` (niemals PyInstaller von PATH).
- **Inno Setup 6** wird gebraucht: `winget install --id JRSoftware.InnoSetup`
  (Skript findet ISCC automatisch in LOCALAPPDATA / Program Files).
- Ergebnis: `dist\Wake-on-LAN Manager Setup.exe`, `dist\WOL Host Service\`,
  `dist_onefile\WOL Host Service.exe`.
- Nach Service-Builds die Warn-Datei `build\wol_host_service\warn-wol_host_service.txt`
  auf „missing module" prüfen.

## Ubuntu / Linux (.deb)

```bash
./packaging/build_deb.sh
# → dist/wake-on-lan-manager_<version>-1_all.deb
sudo apt install ./dist/wake-on-lan-manager_*_all.deb
```

- Nutzt nur `dpkg-deb` — kein debhelper, kein fakeroot, kein root nötig.
- Shippt die Modern UI (die einzige UI) + Host Service als
  systemd-Unit (`wol-host-service`, TCP 8765) + CLI `/usr/bin/wol-host-service`.
- **Pitfall:** Build nicht auf NTFS-Mounts (z. B. `/mnt/c` unter WSL) — dpkg-deb
  lehnt das control-Verzeichnis wegen 777-Rechten ab. Projekt nach `/tmp` kopieren:
  ```bash
  tar --exclude=venv --exclude=.venv --exclude=build --exclude='dist*' \
      --exclude=android* --exclude=ios --exclude=design_prototype \
      --exclude=graphify-out --exclude=.git --exclude=__pycache__ \
      -cf - . | (mkdir -p /tmp/wolbuild && tar -xf - -C /tmp/wolbuild)
  cd /tmp/wolbuild && ./packaging/build_deb.sh
  ```
- Alternative ohne Paketierung (Dev-Pfad): `./install.sh` (apt-Deps + venv +
  GNOME-Desktop-Eintrag, optional Host Service).
- Tests: `QT_QPA_PLATFORM=offscreen python -m pytest tests -q`.

## macOS (Apple Silicon, .app + .dmg)

```bash
./packaging/macos/build_macos.sh
# → dist/Wake-on-LAN Manager.app
# → dist/Wake-on-LAN-Manager_<version>_arm64.dmg
```

- Erwartet das venv unter `.venv/` (nicht `venv/`); `requirements.txt` zieht auf
  macOS zusätzlich `pyobjc-framework-Cocoa` (Fenster der laufenden Instanz
  holen beim Zweitstart in den Vordergrund — ohne PyObjC greift der
  ctypes-Fallback in `utils.force_window_foreground`).
- Zweitstart bei minimiertem Fenster (Single Instance): die laufende
  Instanz wird über `bring_to_front()` → `deminiaturize:` + App-Aktivierung
  aus dem Dock geholt; funktioniert auch im Modus „im Hintergrund
  weiterlaufen" (Menüleisten-Icon).
- Baut erst den Host Service (`wol_host_service_macos.spec`) und bettet ihn als
  `Contents/Resources/WOL Host Service` in die App ein — der Build bricht ab,
  wenn die Payload fehlt.
- `icon_macos.icns` wird bei Bedarf aus `icon_modern.png` neu erzeugt (sips/iconutil).
- **Unsigned** (kein Developer-Account): ad-hoc codesign im Skript; Ersterststart
  per Rechtsklick → Öffnen oder `xattr -dr com.apple.quarantine`.
- Host Service manuell/installativ: `packaging/macos/install_host_service.command`.

## Android (WebView-Shell, `android_html/`)

```powershell
.\build_html.ps1          # nur Debug-APK
.\build_html.ps1 -Tests   # erst Unit-Tests (:app:testDebugUnitTest), dann APK
```

- Voraussetzungen: **JDK 21** (`JAVA_HOME`, im Skript auf
  `C:\Program Files\Android\openjdk\jdk-21.0.8` gesetzt) + **Android SDK** +
  Gradle 8.7 (`C:\tools\gradle-8.7\bin\gradle.bat`, kein Wrapper). Pfade ggf.
  im Skript anpassen.
- Ergebnis: `dist_onefile\wolmanager-android-html-<version>-debug.apk`
  (alte APKs werden vorher gelöscht).
- Nach Edits an `app/src/main/assets/app/app.js` immer `node --check app.js`
  laufen lassen — ein Syntaxfehler im I18N-Objekt lässt die WebView-App leer
  erscheinen.
- Bei jedem Fix-Build `versionName` (und `versionCode`) in
  `android_html/app/build.gradle.kts` erhöhen, sonst testet der Nutzer evtl.
  einen alten Stand.

## iOS / watchOS (`ios/`)

**Nur auf einem Mac baubar** (Xcode 15+, Apple Silicon empfohlen). Kompletter
TestFlight-Vorbereitungs-Bau in einem Schritt:

```bash
brew install xcodegen
./packaging/ios/build_ios.sh              # → .xcarchive + IPA (kein Upload)
./packaging/ios/build_ios.sh --tests      # vorher XCTest auf dem Simulator
./packaging/ios/build_ios.sh --upload \
    --issuer <UUID> --key <KEY-ID> --key-path AuthKey_XXXX.p8   # direkt hochladen
```

- Ergebnis: `ios/build/WolManager <version>-<build>.xcarchive` und
  `dist/ios/testflight/WolManager.ipa` (dSYMs + `Packaging.log` daneben).
- **`ios/WolManager.xcodeproj` ist generiert** — das Skript läuft deshalb
  `xcodegen generate`. Ohne diesen Schritt stehen `MARKETING_VERSION` /
  `CURRENT_PROJECT_VERSION` im `project.pbxproj` noch auf dem alten Stand
  (Xcode zeigt dann z. B. 2.7.4/12 statt 2.7.4/226). Nach Swift-Datei-Neuanlagen
  gilt dasselbe (oder Datei manuell in `project.pbxproj` eintragen).
- Jede Info.plist-Änderung gehört in `project.yml` (`info.properties`): XcodeGen
  überschreibt `WolManager/Info.plist`, händische Keys fallen sonst weg.
- **Versions-Stempel:** `write_build_info.py --ios` schreibt
  `CURRENT_PROJECT_VERSION` in **beide** Targets (iPhone und Watch) — App Store
  Connect verlangt pro Version eine neue, unbenutzte Build-Nummer; das Skript
  prüft nach dem Archiv, dass iPhone und Watch dieselbe Release tragen und die
  Watch-App im Archiv/IPA unter `Watch/` eingebettet ist.
- **Signatur:** Automatic Signing, Team `CH9M2M9R7N`, Bundle-IDs
  `de.wake-on-lan-manager` (+ `.watch`). Der Export nach App Store Connect braucht
  ein Apple-Distribution-Zertifikat; fehlt es, legt Xcode es mit `--upload` und
  API-Key an, oder manuell: Xcode → Window → Organizer → Distribute App.
- Tests einzeln: `xcodebuild -scheme WolManager -destination 'platform=iOS Simulator,name=iPhone 17 Pro' test`
- Watch-App einzeln: Schema `WolManagerWatch` (watchOS 10+).
- Device-Build (eigenes iPhone): Gratis-Apple-ID reicht, in Xcode Team +
  Bundle-ID `de.wake-on-lan-manager` setzen, „Trust" auf dem Gerät.
- Details und Plattform-Hinweise: [ios/README.md](ios/README.md).

---

## Versionieren (alle Plattformen)

```bash
python update_version.py <x.y.z>          # Desktop-Linie (Windows/Ubuntu/macOS)
python update_version.py --mobile <x.y.z>  # Android/iOS-Linie
python update_version.py --check           # Drift prüfen (auch als Test)
```

`update_version.py` verteilt `X.Y.Z` auf Specs, `setup.iss`, `build.gradle.kts`,
`project.yml`, WebApp-Fallbacks und die Doku. `CURRENT_PROJECT_VERSION` (iOS) und
`versionCode` (Android) werden **nicht** mehr von Hand erhöht — das ist die
Build-Nummer.

## Build-Nummer (alle Plattformen)

Angezeigt wird `2.7.4-223`: Release-Nummer (gepflegt) + Build (abgeleitet).
Der Build ist der **Git-Commit-Zähler**:

```bash
BUILD = git rev-list --count HEAD      # Überschreiben: WOL_BUILD=<n>
```

Damit ist die Zahl auf Windows, macOS, Ubuntu, Android und iOS **automatisch
dieselbe**, solange aus demselben Commit gebaut wird — kein Zähler im Repo, keine
abgestimmte Build-Uhr, kein Merge-Konflikt. Hoher Build bei niedriger
Release-Nummer ist kein Fehler: desktop- und mobile-Linie sind getrennt, der
Build-Stempel ist gemeinsam.

* **Erzeugt:** `python write_build_info.py` (von allen Build-Skripten aufgerufen)
  schreibt `wol_app/_build.py` (gitignoret) — im eingefrorenen EXE/.app gibt es
  kein Git, dort muss die Zahl stehen.
* **Vierstellig:** der Zähler steht aktuell bei ~223 und wächst natürlich;
  eine feste Breite (oder ein Sockel) gibt es bewusst nicht, weil sie mit
  `git rev-list` nicht kombinierbar ist. `WOL_BUILD=2454` setzt sie manuell.
* **Kein Git** (Export-Tarball, flacher CI-Clone): `--allow-no-git` bzw.
  `WOL_BUILD=<n>` setzen, sonst bricht der Build mit Fehler ab.
* **Dirty Tree:** `git status` nicht leer → Warnung, Anzeige `2.7.4-223+dirty`.
  Releases immer von einem sauberen, getaggten Commit bauen.
* **Nur Anzeige, nie Vergleich:** Updater, macOS-`service_version.txt` und
  Installer-Registry sehen ausschließlich `X.Y.Z`
  (`wol_app.build_info.release_only()`; `_parse_version` im Updater entfernt den
  Build-Suffix zusätzlich). Sonst meldet jeder Build ein Update.

Wo die Nummer pro Plattform steht:

| Plattform | Release | Build |
|---|---|---|
| Windows | `AppVersion` (auch Registry `DisplayVersion`) | Dateiversion `2.7.4.223` + Produktversion `2.7.4-223` im Setup und in der EXE (`version_info` in der Spec), Dateiname `… WinInstaller 2.7.4-223.exe` |
| Ubuntu | `2.7.4` | deb-Version `2.7.4+223-1` (`+`, weil dpkg kein zweites `-` erlaubt), Dateiname `wake-on-lan-manager_2.7.4+223-1_all.deb` |
| macOS | `CFBundleShortVersionString` | `CFBundleVersion`, DMG `Wake-on-LAN Manager_2.7.4-223_arm64.dmg` |
| Android | `versionName` | `versionCode` (Play verlangt streng monoton) → APK `wolmanager-android-html-2.7.4-223-debug.apk` |
| iOS/watchOS | `MARKETING_VERSION` | `CURRENT_PROJECT_VERSION` — `python3 write_build_info.py --ios` setzt sie in **beiden** Targets (iPhone + Watch), danach `xcodegen generate` (oder `build_ios.sh`), sonst bleibt das `.xcodeproj` alt |
| WebApp (iOS/Android) | `APP_VERSION` | `versionCode` aus der Bridge → About-Zeile `2.7.4-223` |
| Desktop-UI | `__version__` | About/„Über" über `build_info.display_version()` |

Nach einem Platform-Build, der Dateien der anderen Plattform anfasst
(iOS `project.yml`), das Ergebnis erst committen, dann die andere Plattform bauen
— sonst zählt Git zwei Commits und die Nummern laufen auseinander.

## Schnell-Referenz

| Plattform | Befehl | Ergebnis | Toolchain |
|---|---|---|---|
| Windows | `.\build.ps1` | Setup-EXE + Service | PyInstaller + Inno Setup 6 |
| Ubuntu | `./packaging/build_deb.sh` | `.deb` | dpkg-deb (kein root) |
| macOS | `./packaging/macos/build_macos.sh` | `.app` + `.dmg` | PyInstaller, unsigned |
| Android | `.\build_html.ps1` | Debug-APK | JDK 21 + Gradle 8.7 + SDK |
| iOS/watchOS | `./packaging/ios/build_ios.sh` | `.xcarchive` + IPA | Xcode + XcodeGen, App Store Connect |
