#!/usr/bin/env bash
# ============================================================================
# Wake-on-LAN Manager - iOS Build Script (Apple Silicon, TestFlight-Vorbereitung)
# ============================================================================
# Entspricht build.ps1 (Windows) / build_macos.sh (macOS) / build_deb.sh
# (Ubuntu) fuer die iOS-Linie: Version und Build-Nummer in project.yml und im
# Xcode-Projekt (iPhone- UND Apple-Watch-Target) sichern, Archiv bauen, IPA fuer
# App Store Connect exportieren.
#
#   ./packaging/ios/build_ios.sh                     # Archiv + IPA (kein Upload)
#   ./packaging/ios/build_ios.sh --tests             # vorher XCTest auf dem Simulator
#   ./packaging/ios/build_ios.sh --no-export         # nur Archiv (ohne Distributions-Zertifikat)
#   ./packaging/ios/build_ios.sh --export-only       # IPA aus vorhandenem Archiv neu exportieren
#   ./packaging/ios/build_ios.sh --upload \
#       --issuer <ISSUER-UUID> --key <KEY-ID> --key-path /pfad/AuthKey_XXXX.p8
#
# Ergebnis:
#   ios/build/WolManager_<version>-<build>.xcarchive
#   dist/ios/testflight/WolManager.ipa   (+ dSYMs, Packaging.log, ExportOptions.plist)
#
# Wichtig: ios/WolManager.xcodeproj ist GENERIERT. Ohne `xcodegen generate`
# bleiben MARKETING_VERSION / CURRENT_PROJECT_VERSION im project.pbxproj auf dem
# letzten Stand (zuletzt 2.7.3 / 12) - Xcode zeigt dann die falsche Version.
#
# Signatur: Automatic Signing mit Team aus project.yml. Der Export nach App
# Store Connect braucht ein Apple-Distribution-Zertifikat; fehlt es, entweder
# --upload mit App-Store-Connect-API-Key (Xcode legt das Zertifikat dann an)
# oder manuell: Xcode > Window > Organizer > Distribute App.
# ============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
IOS_DIR="$PROJECT_DIR/ios"
BUILD_DIR="$IOS_DIR/build"
OUT_DIR="$PROJECT_DIR/dist/ios"
XCODEPROJ="$IOS_DIR/WolManager.xcodeproj"

SCHEME="WolManager"
TESTS=0
UPLOAD=0
NO_EXPORT=0
EXPORT_ONLY=0
API_KEY_PATH=""
API_KEY_ID=""
API_ISSUER=""
SIM_NAME="${WOL_IOS_SIM:-iPhone 17 Pro}"

while [ $# -gt 0 ]; do
    case "$1" in
        --tests)       TESTS=1 ;;
        --no-export)   NO_EXPORT=1 ;;
        --export-only) EXPORT_ONLY=1 ;;
        --upload)      UPLOAD=1 ;;
        --issuer)    API_ISSUER="${2:?--issuer braucht die Issuer-UUID}"; shift ;;
        --key)       API_KEY_ID="${2:?--key braucht die Key-ID}"; shift ;;
        --key-path)  API_KEY_PATH="${2:?--key-path braucht den .p8-Pfad}"; shift ;;
        --sim)       SIM_NAME="${2:?--sim braucht einen Simulator-Namen}"; shift ;;
        -h|--help)   sed -n '2,27p' "${BASH_SOURCE[0]}"; exit 0 ;;
        *)           echo "Unbekannte Option: $1" >&2; exit 2 ;;
    esac
    shift
done

if [ "$UPLOAD" = "1" ] && { [ -z "$API_KEY_PATH" ] || [ -z "$API_KEY_ID" ] || [ -z "$API_ISSUER" ]; }; then
    echo "FEHLER: --upload braucht --issuer, --key und --key-path (App-Store-Connect-API-Key)." >&2
    exit 2
fi

# --- Interpreter: immer das Projekt-venv (.venv auf macOS) ------------------
PY="$PROJECT_DIR/.venv/bin/python"
if [ ! -x "$PY" ]; then
    echo "FEHLER: venv nicht gefunden: $PY" >&2
    echo "  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt" >&2
    exit 1
fi
echo "  Interpreter: $PY"

if ! command -v xcodegen >/dev/null 2>&1; then
    echo "FEHLER: xcodegen fehlt - 'brew install xcodegen' (project.pbxproj ist generiert)." >&2
    exit 1
fi

# --- Step 1: Version + Build-Nummer -----------------------------------------
# Build = git rev-list --count HEAD (write_build_info.py), dieselbe Zahl wie im
# Desktop-Build desselben Commits. --ios patcht CURRENT_PROJECT_VERSION in ALLEN
# iOS-Targets (iPhone und Watch); MARKETING_VERSION bleibt X.Y.Z aus
# wol_app/__init__.py (App Store Connect verlangt dort max. drei Zahlen).
echo "[1/6] Setze Version/Build in ios/project.yml..."
BUILD="$("$PY" write_build_info.py --ios --allow-no-git --print 2>/dev/null || echo 0)"
case "$BUILD" in ''|*[!0-9]*) BUILD=0 ;; esac
VERSION="$("$PY" -c 'import sys; sys.path.insert(0, "'"$PROJECT_DIR"'"); import wol_app; print(wol_app.__version__)')"
if [ "$BUILD" -gt 0 ]; then
    echo "  Version: $VERSION (Build $BUILD)"
else
    echo "  WARNUNG: keine Build-Nummer (kein Git?) - project.yml bleibt unangetastet" >&2
    echo "  Version: $VERSION" >&2
fi

# --- Step 2: Xcode-Projekt neu generieren -----------------------------------
echo "[2/6] xcodegen generate (project.pbxproj aus project.yml)..."
(cd "$IOS_DIR" && xcodegen generate)

SETTINGS="$(xcodebuild -showBuildSettings -scheme "$SCHEME" -project "$XCODEPROJ" 2>/dev/null || true)"
TEAM="$(printf '%s\n' "$SETTINGS" | sed -n 's/^[[:space:]]*DEVELOPMENT_TEAM = \(.*\)/\1/p' | head -1)"
if [ -z "$TEAM" ]; then
    echo "FEHLER: DEVELOPMENT_TEAM im Projekt nicht gefunden (project.yml?)." >&2
    exit 1
fi

ARCHIVE="$BUILD_DIR/${SCHEME}_${VERSION}-${BUILD}.xcarchive"
EXPORT_DIR="$OUT_DIR/testflight"
echo "  Team: $TEAM"
echo "  Archiv: $ARCHIVE"

# --- Step 3: Tests (optional) -----------------------------------------------
if [ "$TESTS" = "1" ]; then
    echo "[3/6] XCTest auf Simulator '$SIM_NAME'..."
    xcodebuild -scheme "$SCHEME" -project "$XCODEPROJ" \
        -destination "platform=iOS Simulator,name=$SIM_NAME" \
        -derivedDataPath "$BUILD_DIR/DerivedData" test
else
    echo "[3/6] Tests uebersprungen (--tests fuer XCTest auf dem Simulator)"
fi

# --- Step 4: Archiv bauen ---------------------------------------------------
if [ "$EXPORT_ONLY" = "1" ]; then
    if [ ! -d "$ARCHIVE" ]; then
        echo "FEHLER: --export-only braucht ein bestehendes Archiv: $ARCHIVE" >&2
        exit 1
    fi
    echo "[4/6] Archiv wiederverwendet: $ARCHIVE"
else
    echo "[4/6] Baue Archiv (Release, generic iOS Device)..."
    rm -rf "$ARCHIVE"
    xcodebuild -scheme "$SCHEME" -project "$XCODEPROJ" \
        -configuration Release -destination 'generic/platform=iOS' \
        -archivePath "$ARCHIVE" -allowProvisioningUpdates \
        -derivedDataPath "$BUILD_DIR/DerivedData" archive
fi

APP="$ARCHIVE/Products/Applications/WolManager.app"
# watchOS 10+ (companion-App) bettet Xcode unter Watch/ ein;aeltere Baurichtungen
# nutzten WatchApps/ - beide Pfade akzeptieren.
WATCH="$APP/Watch/WolManagerWatch.app"
[ -d "$WATCH" ] || WATCH="$APP/WatchApps/WolManagerWatch.app"
if [ ! -d "$APP" ]; then
    echo "FEHLER: App im Archiv nicht gefunden: $APP" >&2
    exit 1
fi
# Ohne eingebettete Watch-App listet das iPhone keine Companion-App.
if [ ! -d "$WATCH" ]; then
    echo "FEHLER: WolManagerWatch.app fehlt im Archiv (Watch/)." >&2
    exit 1
fi
plist() { /usr/libexec/PlistBuddy -c "Print :$2" "$1/Info.plist" 2>/dev/null; }
I_VERSION="$(plist "$APP" CFBundleShortVersionString)"
I_BUILD="$(plist "$APP" CFBundleVersion)"
W_VERSION="$(plist "$WATCH" CFBundleShortVersionString)"
W_BUILD="$(plist "$WATCH" CFBundleVersion)"
if [ -z "$I_VERSION" ] || [ -z "$I_BUILD" ] || [ -z "$W_VERSION" ] || [ -z "$W_BUILD" ]; then
    echo "FEHLER: Version/Build nicht lesbar (iPhone oder Watch Info.plist)." >&2
    exit 1
fi
echo "  Archiv: iPhone $I_VERSION ($I_BUILD) / Watch $W_VERSION ($W_BUILD)"
if [ "$I_VERSION" != "$VERSION" ] || [ "$W_VERSION" != "$VERSION" ]; then
    echo "FEHLER: Version im Archiv weicht von $VERSION ab (xcodegen generate gelaufen?)." >&2
    exit 1
fi

# --- Step 5: Export fuer App Store Connect ----------------------------------
IPA="$EXPORT_DIR/WolManager.ipa"
if [ "$NO_EXPORT" = "1" ]; then
    echo "[5/6] Export uebersprungen (--no-export: nur Archiv)"
    echo "[6/6] --"
else
echo "[5/6] Exportiere IPA (method=app-store-connect)..."
mkdir -p "$EXPORT_DIR"
rm -f "$EXPORT_DIR/WolManager.ipa"
EXPORT_PLIST="$EXPORT_DIR/ExportOptions.plist"
DEST="export"
[ "$UPLOAD" = "1" ] && DEST="upload"
# manageAppVersionAndBuildNumber=NO: Xcode darf die Build-Nummer nicht verbiegen.
cat > "$EXPORT_PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>method</key><string>app-store-connect</string>
    <key>signingStyle</key><string>automatic</string>
    <key>teamID</key><string>$TEAM</string>
    <key>destination</key><string>$DEST</string>
    <key>uploadSymbols</key><true/>
    <key>manageAppVersionAndBuildNumber</key><false/>
    <key>compileBitcode</key><false/>
</dict>
</plist>
EOF

AUTH_KEY_PATH=""; AUTH_KEY_ID=""; AUTH_ISSUER=""
if [ "$UPLOAD" = "1" ]; then
    AUTH_KEY_PATH="$API_KEY_PATH"; AUTH_KEY_ID="$API_KEY_ID"; AUTH_ISSUER="$API_ISSUER"
fi
if ! xcodebuild -exportArchive -archivePath "$ARCHIVE" \
    -exportPath "$EXPORT_DIR" -exportOptionsPlist "$EXPORT_PLIST" \
    -allowProvisioningUpdates \
    ${AUTH_KEY_PATH:+-authenticationKeyPath "$AUTH_KEY_PATH"} \
    ${AUTH_KEY_ID:+-authenticationKeyID "$AUTH_KEY_ID"} \
    ${AUTH_ISSUER:+-authenticationKeyIssuerID "$AUTH_ISSUER"}; then
    echo "FEHLER: Export/Upload fehlgeschlagen. Haeufige Ursachen:" >&2
    echo "  - kein Apple-Distribution-Zertifikat mit privatem Schluessel im Schluesselbund" >&2
    echo "    (Xcode > Settings > Accounts > Team > 'Get Statements', oder Organizer >" >&2
    echo "    Distribute App legt es an; alternativ --upload mit API-Key eines Admin-Kontos)" >&2
    echo "  - Apple-Programmvertrag (PLA) noch nicht angenommen:" >&2
    echo "    https://appstoreconnect.apple.com -> Vertraege/Agreements annehmen" >&2
    echo "  - Xcode-Account ohne Zugang zu Team $TEAM" >&2
    echo "Das Archiv bleibt gueltig: Xcode > Window > Organizer > Distribute App." >&2
    exit 70
fi

# --- Step 6: Kontrolle ------------------------------------------------------
echo "[6/6] Prüfe IPA..."
if [ ! -f "$IPA" ]; then
    echo "FEHLER: IPA nicht gefunden: $IPA" >&2
    exit 1
fi
TMP="$(mktemp -d)"
unzip -q "$IPA" -d "$TMP"
codesign -dvv "$TMP/Payload/WolManager.app" 2>&1 | grep -E '^(Authority|Identifier|TeamIdentifier)' || true
WATCH_IN_IPA="$TMP/Payload/WolManager.app/Watch/WolManagerWatch.app"
[ -d "$WATCH_IN_IPA" ] || WATCH_IN_IPA="$TMP/Payload/WolManager.app/WatchApps/WolManagerWatch.app"
if [ -d "$WATCH_IN_IPA" ]; then
    echo "  Watch-App im IPA: ja"
else
    echo "  FEHLER: Watch-App fehlt im IPA." >&2; rm -rf "$TMP"; exit 1
fi
rm -rf "$TMP"
fi

echo ""
echo "==========================================="
echo "  Build fertig:"
echo "  Archiv: $ARCHIVE"
if [ -f "$IPA" ]; then
    echo "  IPA:    $IPA ($(du -h "$IPA" | cut -f1))"
else
    echo "  IPA:    (kein IPA - --no-export oder Export blockiert)"
fi
echo "  Version: iPhone $I_VERSION ($I_BUILD) / Watch $W_VERSION ($W_BUILD)"
if [ "$UPLOAD" = "1" ]; then
    echo "  Upload: Build $I_BUILD sollte jetzt in App Store Connect gelistet sein."
else
    echo "  Upload manuell: Xcode > Window > Organizer > dieses Archiv > Distribute App"
    echo "                  oder Transporter mit dem IPA."
    echo "  Upload per CLI: ./packaging/ios/build_ios.sh --upload --issuer ... --key ... --key-path ..."
fi
echo "==========================================="
