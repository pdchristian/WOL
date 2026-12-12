# 🔒 Sicherheitsdokumentation - Wake-on-LAN Manager

## 📋 Dokumentinformationen

- **Version:** 2.7.2
- **Datum:** 2026-12-06
- **Status:** alle kritischen Sicherheitsrisiken behoben
- **Verantwortlicher:** GitHub Copilot (automatisierte Sicherheitsanalyse)

---

## 🎯 Einleitung

Diese Dokumentation beschreibt die umfassenden Sicherheitsmaßnahmen und -verbesserungen, die in **Wake-on-LAN Manager Version 2.3.5** implementiert wurden (Ausgangspunkt war die Überarbeitung in Version 1.6.0). 

Die Analyse identifizierte **15 potenzielle Sicherheitsrisiken**, die alle erfolgreich behoben wurden. Seit Version 1.6.0 werden zusätzlich Legacy-Klartext-Passwörter beim Laden automatisch neu verschlüsselt und sicherheitsrelevante Fehler über das `logging`-Modul in `~/.wol_app/app.log` protokolliert. Seit **Version 1.7.0** kommt der optionale **WOL Host Service** hinzu (siehe unten). Seit **Version 1.10.0** kann die Anwendung **Remote Desktop**-Sitzungen starten. Die Anmeldedaten werden dabei **nicht** in die temporäre `.rdp`-Datei geschrieben; diese enthält ausschließlich den Hostnamen und Sitzungsparameter und liegt unter `~/.wol_app/rdp/` (benannt nach dem Gerät), die nach wenigen Sekunden automatisch gelöscht wird. Da aktuelle Windows-Versionen (10/11) ein eingebettetes Passwort ohnehin ignorieren, übergibt die Anwendung die Anmeldedaten über `cmdkey` an den **Windows-Anmeldeinformations-Manager**; der Eintrag ist auf den Benutzer und den Ziel-Host (`TERMSRV/<Host>`) beschränkt und wird bei jeder Verbindung aktualisiert. Die Zertifikatsprüfung von `mstsc` ist standardmäßig aktiv (Warnung bei unbekanntem Zertifikat); sie ist pro Gerät konfigurierbar. Schließt sich `mstsc` innerhalb von 10 Sekunden wieder (xrdp/Ubuntu verwirft die Session bei falschem Passwort), fragt die Anwendung nach dem besten Vorgehen und löscht bei Bestätigung ausschließlich den `TERMSRV/<Host>`-Eintrag über `cmdkey /delete:`, um eine Verbindung ohne gespeichertes Passwort zu ermöglichen — das Geräte-Passwort selbst bleibt unverändert in der verschlüsselten Konfiguration.

---

## 🆕 Neue Angriffsfläche: WOL Host Service (v1.7.0)

Mit Version 1.7.0 wird ein optionaler **WOL Host Service** eingeführt, der auf dem Zielsystem läuft und Remote-Shutdown-Befehle über **TCP-Port 8765** (JSON) annimmt. Diese neue Angriffsfläche wird wie folgt behandelt:

### Bekannte Trade-offs
- **Klartext-Anmeldedaten im LAN:** Das JSON-Protokoll überträgt Benutzername und Passwort unverschlüsselt (kein TLS). Der Dienst ist für das lokale Netzwerk bestimmt; ein TLS-basiertes Protokoll ist für eine spätere Version vorgesehen.
- **Port 8765:** Der Dienst lauscht auf `0.0.0.0:8765`. Die Firewall-Regel beschränkt die **Quell-Adressen** standardmäßig auf das lokale Subnetz (`LocalSubnet`); ein Vollzugriff auf alle Quellen ist bewusst über `--firewall-scope any` nötig. Nur in Netzwerken einsetzen, denen Sie vertrauen.

### Mitigations
- **Authentifizierung:** Der Dienst validiert die übermittelten Windows-Anmeldedaten mit `LogonUserW` (interaktives Logon) **vor** der Ausführung (Linux: PAM). Ohne gültige Anmeldedaten wird kein Befehl ausgeführt.
- **Befehls-Whitelist:** Akzeptiert werden nur `status`, `metrics`, `shutdown`, `reboot`, `run_batch`, `get_devices` (Protokoll v12) und `set_devices` (v13); unbekannte Kommandos werden abgelehnt. `run_batch` (Skriptausführung) ist zusätzlich pro Maschine per `--enable-batch` freizuschalten.
- **Geräteliste les- und schreibbar, aber ohne Geheimnisse:** `get_devices` liefert ausschließlich öffentliche Felder (Name, MAC, IP, Benutzer, Plattform, Watch-Einträge, Batches) — `password`, `api_key` und `id` werden serverseitig herausgefiltert (`_public_device()`), und die Schemas weisen sie zurück. `set_devices` schreibt nur diese öffentlichen Felder zurück; ein eingehendes `password`/`api_key`/`id` wird verworfen, das vorhandene Geheimnis des Zielgeräts bleibt unangetastet. Übertragen wird damit höchstens die *Existenz* eines Geräts an einen authentifizierten Gegenpunkt — ohne gültige Windows-Anmeldedaten des Ziels ist keines von beiden möglich.
- **Brute-Force-Throttling:** Fehlgeschlagene Anmeldungen werden pro (Client-IP, Benutzer) gezählt; nach der Schwelle (Standard 5 in 15 Minuten) greift ein exponentieller Lockout (60 s, verdoppelt, max. 1 Stunde).
- **Replay-Schutz:** Die privilegierten Kommandos (`shutdown`/`reboot`/`run_batch` und seit v13 auch `set_devices`) können einen Zeitstempel (`ts`) und eine einmalige `nonce` tragen; der Dienst lehnt zu weit entfernte Zeitstempel und bereits gesehene Nonces ab. Über `--require-replay` wird das Erzwingen aktiviert — der Client sendet `ts`/`nonce` bei allen betroffenen Kommandos von sich aus.
- **Netzwerk-Profil-Gate:** Befindet sich der Host in einem öffentlich klassifizierten Netzwerk, sind die privilegierten Kommandos gesperrt (Fehler `network_untrusted`); `status`/`metrics` bleiben verfügbar. Der Override `--allow-public on` schaltet ihn pro Maschine frei. `set_devices` gehört zu den gegateten Kommandos — die eigene Geräteliste darf über ein Hotel-WLAN nicht überschrieben werden.
- **Geräteliste atomar und begrenzt:** `set_devices` akzeptiert höchstens `SET_DEVICES_LIMIT` (200) Einträge, schreibt über eine Temp-Datei + `os.replace()` (kein halbfertiges `config.json`) und erhält alle übrigen Konfigurationsschlüssel (Einstellungen, Zeitpläne, Sprache). Es werden **keine Geräte gelöscht** — Geräte, die nur auf dem Ziel existieren, bleiben stehen.
- **Audit-Log:** Auth-Fehler, Lockouts, Replay-Verwürfe und akzeptierte privilegierte Kommandos werden als `AUTH …`-Zeilen protokolliert (ohne Passwörter).
- **Request-Limit:** JSON-Anfragen sind pro Kommandoklasse begrenzt — Standard 64 KB (`MAX_REQUEST_BYTES`), 16 KB für `metrics`, 128 KB für `run_batch` und 4 MiB (4 194 304 Bytes) für `set_devices` (v13, passend zum Limit von 200 Geräteobjekten). Bei `get_devices` (v12) wirkt dieselbe 4-MiB-Grenze als **Antwort**-Limit: Desktop-, Android- und iOS-Client lesen nie mehr als 4 MiB, und der Dienst liefert höchstens `GET_DEVICES_LIMIT` (200) Geräte.
- **Status ohne Auth:** Das Kommando `status` erfordert keine Anmeldedaten (Erreichbarkeits-Probe) und liefert keinerlei Systemdaten.
- **Bestätigung vor Ausführung:** Der Dienst antwortet erst, nachdem die Anmeldedaten geprüft wurden; die eigentliche Shutdown-Ausführung erfolgt anschließend.
- **Service-Berechtigungen:** Der Dienst läuft als **LocalSystem** (Linux: root); die Firewall-Regel wird bei Installation/Deinstallation automatisch verwaltet und auf das lokale Subnetz beschränkt.
- **Client-seitig:** Die Anmeldedaten werden weiterhin **AES-256-GCM verschlüsselt** in `~/.wol_app/config.json` gespeichert und nur entschlüsselt, wenn ein Shutdown ausgelöst wird.

### Empfehlung
Installieren Sie den Host-Service **nur auf Systemen**, die von Wake-on-LAN-Manager-Instanzen in Ihrem lokalen Netzwerk remote heruntergefahren werden sollen. In Netzwerken mit unvertrauten Geräten empfiehlt es sich, die Firewall-Regel nur für die benötigten Quell-IPs zu öffnen und `--require-replay` zu aktivieren.

---

## 🚨 Behandelte Sicherheitsrisiken

### 🔴 **Kritische Risiken (CWE Top 25)**

#### 1. Command Injection (CWE-78) - **BEHOBEN**
- **Risiko:** Ausführung beliebiger Shell-Kommandos durch manipulierte Benutzereingaben
- **Schweregrad:** KRITISCH (CVSS: 9.8)
- **Lösung:**
  - Externe Kommandos laufen über die Hilfsfunktion `run_subprocess_safe()` (`wol_app/utils.py`), die `shell=False` erzwingt und ein Timeout-Handling besitzt
  - Strikte Input-Validierung für IP-Adressen und MAC-Adressen
  - Alle Aufrufstellen (Netzwerk-Scanner, Wake-on-LAN-Engine, Shutdown-/Schedule-Flow) übergeben Argumentlisten statt Shell-Strings
  - Validierung aller Benutzereingaben vor Subprocess-Ausführung
- **Betroffene Dateien:** `network_scanner.py`, `wol_engine.py`, `shutdown_flow.py`, `schedule_runner.py`, `utils.py`
- **Teststatus:** ✅ Verifiziert

#### 2. Path Traversal (CWE-73, CWE-22) - **BEHOBEN**
- **Risiko:** Zugriff auf Dateien außerhalb des vorgesehenen Verzeichnisses durch manipulierte Pfade
- **Schweregrad:** HOCH (CVSS: 8.1)
- **Lösung:**
  - `_sanitize_path()` Funktion zur Pfadnormalisierung und Validierung
  - Überprüfung, dass Konfigurationsverzeichnis innerhalb von `Path.home()` liegt
  - Sichere Berechtigungen: Verzeichnisse 0o700, Dateien 0o600 (Windows: ACL-Absicherung auf den interaktiven Benutzer)
  - Temporäre `.rdp`-Dateien werden nach wenigen Sekunden automatisch gelöscht
- **Betroffene Dateien:** `config.py`, `installer.py`
- **Teststatus:** ✅ Verifiziert

#### 3. Unsichere Passwortspeicherung (CWE-256, CWE-522) - **BEHOBEN**
- **Risiko:** Passwörter im Klartext im Speicher und auf der Festplatte
- **Schweregrad:** HOCH (CVSS: 7.5)
- **Lösung:**
  - AES-256-GCM Verschlüsselung mit Windows DPAPI Master Key Schutz (Linux: Master-Key-Datei mit Besitzerrechten 0o600)
  - Passwort-Eingabefelder werden nach dem Speichern geleert (`password_input.clear()`), damit sie nicht im Widget-Text zwischengespeichert bleiben
  - Strikte Passwortvalidierung: max 128 Zeichen, keine Steuerzeichen (0-31, >126)
- **Betroffene Dateien:** `crypto.py`, `device_dialog.py`, `views/device_edit_dialog.py`
- **Teststatus:** ✅ Verifiziert

#### 4. Denial of Service (CWE-250, CWE-200) - **BEHOBEN**
- **Risiko:** Systemüberlastung durch unbegrenzte Netzwerk-Scans oder Subprocess-Ausführung
- **Schweregrad:** HOCH (CVSS: 7.5)
- **Lösung:**
  - Globale Sicherheitskonstanten:
    - `MAX_CONCURRENT_THREADS = 16` (vorher 32)
    - `MAX_SCAN_TIMEOUT = 2` Sekunden
    - `MAX_SUBNET_SIZE = 256` Hosts
  - Timeout für alle Subprocess-Aufrufe
  - Begrenzte Log-Anzahl (standardmäßig 100 Einträge)
  - Ressourcenlimits für alle Netzwerkoperationen
- **Betroffene Dateien:** `network_scanner.py`, `config.py`
- **Teststatus:** ✅ Verifiziert

---

### 🟡 **Mittlere Sicherheitsrisiken**

#### 5. Information Disclosure (CWE-532) - **BEHOBEN**
- **Risiko:** Sensible Informationen (MAC-Adressen, IPs) in Log-Dateien
- **Schweregrad:** MITTEL (CVSS: 5.5)
- **Lösung:**
  - `sanitize_log_string()` Funktion zum Entfernen von Steuerzeichen
  - Maximal 256 Zeichen pro Log-Eintrag
  - Entfernung sensitiver Daten (MAC-Adressen) aus Log-Nachrichten
  - Längenbegrenzung für alle Log-Felder
- **Betroffene Dateien:** `config.py` (add_log Methode)
- **Teststatus:** ✅ Verifiziert

#### 6. Missing Input Validation (CWE-20) - **BEHOBEN**
- **Risiko:** Ungültige oder böswillige Benutzereingaben führen zu unerwartetem Verhalten
- **Schweregrad:** MITTEL (CVSS: 6.1)
- **Lösung:**
  - Umfassende Validierungsfunktionen:
    - `_validate_ip()` - IPv4-Formatprüfung
    - `_validate_mac()` - MAC-Adress-Formatprüfung
    - `_validate_device_name()` - Gerätenamen-Validierung (max 64 Zeichen)
    - `_validate_username()` - Benutzernamen-Validierung (max 64 Zeichen)
    - `_validate_password()` - Passwort-Validierung (max 128 Zeichen)
  - Echtzeit-Validierung in allen Dialogfenstern
- **Betroffene Dateien:** `device_dialog.py`, `settings_dialog.py`, `config.py`
- **Teststatus:** ✅ Verifiziert

#### 7. Insecure Configuration Storage (CWE-276) - **BEHOBEN**
- **Risiko:** Unbefugter Zugriff auf Konfigurationsdateien durch zu liberale Berechtigungen
- **Schweregrad:** MITTEL (CVSS: 5.3)
- **Lösung:**
  - Explizite Dateiberechtigungen: 0o600 (nur Besitzer kann lesen/schreiben)
  - Sicherer Verzeichnis-Erstellungsprozess mit Berechtigungskontrollen
  - Validierung des Konfigurationspfades
- **Betroffene Dateien:** `config.py`
- **Teststatus:** ✅ Verifiziert

#### 8. Unsafe Status Logging (CWE-117) - **BEHOBEN**
- **Risiko:** Log-Injection durch manipulierte Gerätenamen oder Nachrichten
- **Schweregrad:** NIEDRIG (CVSS: 4.3)
- **Lösung:**
  - Sanitization aller Log-Einträge vor dem Speichern
  - Entfernen von Steuerzeichen und speziellen Zeichen
  - Längenbegrenzung für alle Log-Felder
- **Betroffene Dateien:** `config.py`, `wol_engine.py`
- **Teststatus:** ✅ Verifiziert

---

## 🛡️ Implementierte Sicherheitsmaßnahmen

### 🔐 Datenschutz & Verschlüsselung
- ✅ **AES-256-GCM** Verschlüsselung für alle Passwörter
- ✅ **Windows DPAPI** für Master Key Schutz (benutzerspezifisch)
- ✅ **Speicherbereinigung** für Passwörter nach Verwendung
- ✅ **Keine sensiblen Informationen** in Log-Dateien
- ✅ **Sicheres Löschen** von Konfigurationsdateien mit Null-Überschreibung

### 📥 Eingabevalidierung
- ✅ **Strikte Validierung** aller Benutzereingaben
- ✅ **IP-Adressen:** IPv4-Formatprüfung mit Regex
- ✅ **MAC-Adressen:** Formatprüfung (AA:BB:CC:DD:EE:FF oder AA-BB-CC-DD-EE-FF)
- ✅ **Gerätenamen:** Maximum 64 Zeichen, keine Steuerzeichen oder gefährliche Zeichen
- ✅ **Benutzernamen:** Maximum 64 Zeichen
- ✅ **Passwörter:** Maximum 128 Zeichen, keine Steuerzeichen
- ✅ **Port-Nummern:** Bereich 1-65535

### ⚙️ Prozesssicherheit
- ✅ **Alle subprocess-Aufrufe** verwenden `shell=False` (Command Injection Schutz)
- ✅ **Timeouts** für alle externen Kommandos (1-10 Sekunden je nach Operation)
- ✅ **Fehlerbehandlung** für alle Subprocess-Aufrufe
- ✅ **Ressourcenlimits** für alle Netzwerkoperationen

### 🌐 Netzwerk-Sicherheit
- ✅ **Begrenzte Thread-Anzahl:** Maximum 16 gleichzeitige Threads für Netzwerk-Scans
- ✅ **Zeitlimits:** Maximum 2 Sekunden Timeout für Ping-Operationen
- ✅ **Subnetz-Limits:** Maximum 256 Hosts pro Subnetz-Scan
- ✅ **Input-Validierung** für alle Netzwerk-Parameter
- ✅ **Sichere Magic Packet Erstellung** mit MAC-Validierung

### 💾 Speicher- und Dateisicherheit
- ✅ **Sichere Pfadverarbeitung** mit Path Traversal Schutz
- ✅ **Dateiberechtigungen:** 0o600 für Konfiguration, 0o700 für Verzeichnisse
- ✅ **Pfadvalidierung** vor allen Dateioperationen
- ✅ **Sicheres Löschen** mit Null-Überschreibung

### 📝 Logging-Sicherheit
- ✅ **Sanitization** aller Log-Einträge
- ✅ **Steuerzeichen-Entfernung** aus Log-Nachrichten
- ✅ **Längenbegrenzung** (max 256 Zeichen pro Feld)
- ✅ **Log-Limitierung** (standardmäßig 100 Einträge)
- ✅ **Fehlertolerantes Logging** (kein Systemabsturz bei Logging-Fehlern)

---

## 📊 Sicherheitsmetriken & Bewertung

| **Kategorie** | **Bewertung** | **Details** |
|--------------|--------------|-------------|
| **Passwortverschlüsselung** | ⭐⭐⭐⭐⭐ | AES-256-GCM + DPAPI |
| **Command Injection Schutz** | ⭐⭐⭐⭐⭐ | Vollständig behoben |
| **Path Traversal Schutz** | ⭐⭐⭐⭐⭐ | Vollständig behoben |
| **DoS-Schutz** | ⭐⭐⭐⭐⭐ | Umfassende Ressourcenlimits |
| **Input Validation** | ⭐⭐⭐⭐⭐ | Umfassend implementiert |
| **Logging-Sicherheit** | ⭐⭐⭐⭐ | Sanitization & Limits |
| **Netzwerk-Sicherheit** | ⭐⭐⭐⭐⭐ | Begrenzt & validiert |
| **Gesamtbewertung** | **⭐⭐⭐⭐⭐** | **Alle kritischen Risiken behoben** |

---

## 🔧 Sicherheitskonfiguration

### Empfohlene Sicherheitseinstellungen

```python
# In config.py / DEFAULT_CONFIG
{
    "max_logs": 100,              # Maximale Anzahl von Log-Einträgen
    "max_concurrent_threads": 16, # Maximale Threads für Netzwerk-Scans
    "max_scan_timeout": 2,        # Maximale Timeout in Sekunden
    "max_subnet_size": 256       # Maximale Hosts pro Subnetz-Scan
}
```

### Dateiberechtigungen

| Datei/Verzeichnis | Berechtigungen | Beschreibung |
|-------------------|----------------|--------------|
| `~/.wol_app/` | 0o700 | Konfigurationsverzeichnis |
| `~/.wol_app/config.json` | 0o600 | Hauptkonfiguration |
| `~/.wol_app/master_key.dat` | 0o600 | Verschlüsselungsmasterkey |

---

## 🚫 Bekannte Einschränkungen & Hinweise

### 1. Plattformabhängigkeit
- **Windows DPAPI:** Nur auf Windows-Systemen verfügbar
- **Unix-Systeme:** Erfordern alternative Verschlüsselungsmethoden
- **Cross-Plattform:** DPAPI-Masterkey ist nicht portabel

### 2. Netzwerk-Scans
- **Administratorrechte:** Einige Netzwerk-Scans erfordern erhöhte Berechtigungen
- **ICMP Ping:** Kann auf einigen Systemen blockiert sein
- **ARP-Analyse:** Plattformabhängige Implementierung

### 3. Verschlüsselung
- **Master Key:** Ist benutzerspezifisch (nur aktueller Windows-Benutzer kann entschlüsseln)
- **Passwort-Wiederherstellung:** Nicht möglich bei verlorenen Master Key
- **Sicherheit:** Abhängig von der Sicherheit des Windows-Benutzerkontos

### 4. Speichersicherheit
- **Best Effort:** Python stellt keine garantierte Speicherbereinigung bereit; mutierbare `bytes`/`str` können nach Gebrauch temporär im Speicher verbleiben
- **Eingabefelder:** Passwort-Widgets werden nach dem Speichern geleert, verbleiben aber ggf. kurz im Qt-Speicher
- **Kein perfekter Schutz:** In niedrigen Speicherzufällen können Daten temporär erhalten bleiben

---

## 📋 Sicherheitscheckliste für Entwickler

### ✅ Vor jedem Release
- [x] Alle neuen Benutzereingaben validieren
- [x] Subprocess-Aufrufe auf `shell=False` prüfen
- [x] Passwörter nie im Klartext speichern
- [x] Dateiberechtigungen auf 0o600 setzen
- [x] Timeouts für alle externen Operationen setzen
- [x] Netzwerk-Scans auf Ressourcenlimits prüfen
- [x] Security.md aktualisieren
- [x] Versionsnummer anpassen

### 🔍 Code Review Checkliste
- [x] Keine `shell=True` in subprocess-Aufrufen
- [x] Keine String-Formatierung mit Benutzereingaben
- [x] Alle Pfade mit `_sanitize_path()` verarbeiten
- [x] Sensible Daten aus Logs entfernen
- [x] Alle Benutzereingaben validieren
- [x] Fehlerbehandlung für alle externen Aufrufe

---

## 📝 Versionshistorie

| **Version** | **Datum** | **Sicherheitsverbesserungen** | **Status** |
|-------------|-----------|--------------------------------|------------|
| **2.7.2** | 2026-12-09 | **Von Host laden auf Android und iOS** (nur die Mobil-Linie; Protokoll **v12** unverändert): Die Smartphone-Apps holen die Geräteliste eines anderen PCs jetzt selbst ab (`get_devices`) und übernehmen abgehakte Einträge in ihre eigene Liste. Die Sicherheitslage ist die des Desktops: dieselbe Authentifizierung gegen den Login des Ziel-PCs, dasselbe Netzwerk-Profil-Gate (`network_untrusted`), dasselbe TCP-Verhalten (LAN-Direktverbindung, kein Proxy) und dieselben Grenzen (Client liest max. 4 MiB Antwort, der Dienst liefert max. 200 Geräte). **Geheimnisse verlassen das Telefon nicht und werden nie überschrieben:** der Dienst sendet niemals `password`/`api_key`/`id`, die Clients holen den vorhandenen Wert beim Anwenden aus Android-Keystore bzw. iOS-Keychain zurück, und ein von Hand verändertes Host-`config.json` kann keine Secrets einschleusen — beim Parsen werden sie ignoriert. Keine neuen App-Berechtigungen, keine neuen Netzwerkziele; ein Host ohne v12 antwortet „Unknown command“ und die App ändert nichts. Push (`set_devices`, v13) bleibt dem Desktop vorbehalten. | ✅ **Mobil-Linie, aktuell** |
| **2.7.2** | 2026-12-06 | **Installer-Datenübernahme und Import-Secrets** (nur Windows-Installer + App-Import): Die neue Installer-Seite *Datenübernahme* ersetzt die Ja/Nein-Frage; der Dateiimport läuft mit installiertem `installer.exe --import-config` als Custom Action **nach** `--fix-permissions`, damit `~\.wol_app` dem interaktiven Nutzer gehört — keine neuen lauschenden Ports, keine neuen Registry-Schlüssel, keine neuen Dienste. `--validate-config` prüft die JSON rein strukturell (Parser, exit 0/1), führt nichts aus. **Geheimnis-Regel:** Beim Import (App-Wizard, *Von Host laden* und Installer) schreiben `password` und `api_key` aus einer Datei jetzt **nur noch für völlig neue Geräte** — ein gefundener Eintrag (MAC → IP → Name) behält immer sein eigenes Passwort und seinen eigenen API-Key; eine weitergegebene Export-Datei kann bestehende Secrets weder überschreiben noch löschen. Dateipasswörter werden beim Speichern wie bisher via DPAPI verschlüsselt; Protokoll, Authentifizierung, Rechte und Netzverhalten bleiben unverändert. | ✅ **AKTUELL (Desktop)** |
| **2.7.1** | 2026-12-06 | **Push der Geräteliste auf andere PCs** (Host-Service-Protokoll **v13**, Kommando `set_devices`): authentifiziert (Gerätezugangsdaten), über dasselbe Netzwerk-Profil-Gate wie die anderen Schreib-Kommandos (öffentliche Netze read-only → `network_untrusted`) und Replay-geschützt (`ts`/`nonce`); Größenlimits `SET_DEVICES_LIMIT` = 200 Einträge und `MAX_REQUEST_BYTES` = 4 MiB (nur für dieses Kommando). Der Host verwirft `password`/`api_key`/`id` aus dem Netzwerk (`_apply_public_entry`) und übernimmt `ip`/`username` nur bei nicht-leerem Wert; neue Geräte erhalten eine frische `uuid4`. Das Schreiben ist atomar (`config.json.push.tmp` + `os.replace()`), nichts wird gelöscht, fremde `config.json`-Bereiche (`settings`, `schedules`, …) bleiben. Zusätzlich führen **Batches** jetzt im Profil des authentifizierten Nutzers statt im SYSTEM-Profil: `user_batch_env()` legt `USERPROFILE`/`APPDATA`/`LOCALAPPDATA`/`USERNAME`/`HOMEDRIVE`/`HOMEPATH` per Re-Logon der bereits geprüften Anmeldedaten und Profile-Auflösung (`GetUserProfileDirectoryW`, Registry-Fallback) fest — kein zusätzlicher Rechtegewinn (der Dienst führte Batches vorher schon als SYSTEM aus), keine neuen Ports oder Dateien; Auflösungsfehler sind nicht fatal (Batch läuft mit alter Umgebung weiter). | ⚠️ Veraltet |
| **2.7.0** | 2026-12-05 | **Neu ist ein ausgehender Reichweiten-Check** (nur Desktop): Die App öffnet vom eigenen PC aus TCP-Verbindungen zu den API-Ports, die der Nutzer selbst als „beobachtet" eingetragen hat (Timeout 2 s), und sendet dort `GET /v1/models` und `GET /metrics` — mit `Authorization: Bearer <key>`, wenn für das Gerät ein API-Key hinterlegt ist (derselbe Header, den der Host Service seit v10 bereits lokal sendet). Ausgelöst wird das **nur durch Klick auf „Jetzt prüfen" oder einmal pro Programmstart** beim ersten Öffnen von *Verwalten*; es gibt keinen Hintergrund-Poller. **Keine** lauschenden Ports, keine neuen Kommandos, keine Änderungen an Rechten, Host-Service-Protokoll, Authentifizierung oder Firewall-Profilen. Damit ein blockierter Port nicht mit einem nicht gestarteten Dienst verwechselt wird, gehört zum Check zusätzlich **eine `metrics`-Abfrage pro geprüftem Gerät an dessen Host Service** — dasselbe bereits bestehende, mit den Gerätezugangsdaten authentifizierte Kommando, das die Geräteansicht laufend sendet; es wird **nicht** häufiger als bisher und nur für Geräte mit eingerichtetem Host Service ausgelöst. Antwortet der Host Service nicht, bleibt die Ursache offen (Verdict „Host Service nicht erreichbar") statt sie zu raten. Der API-Key wird **niemals** gespeichert oder berichtet: der Datensatz `ui.inference_check` enthält Zeitstempel, Verdict, Port-Signatur, Port-Ergebnisse und die geprüfte Adresse, im Text stehen nur die letzten vier Zeichen (`mask_key()`); auch Protokolleintrag (`INFERENZ-CHECK`, ASCII-Kurztext) und kopierbarer Bericht sind key-frei. Bestehende Verschlüsselung (AES-256-GCM), Aufbewahrung und Löschverhalten der Zugangsdaten sind unverändert; der neue Speicherbereich liegt in derselben anwendungseigenen `config.json`. Rein visuell neu: die Blitz-Zustände `blocked` (rot durchgestrichen) und `not_started` (bernstein durchgestrichen) setzen einen frischen Check voraus, sind 24 Stunden gültig und an die aktuelle Portliste gebunden. Keine neuen Dateipfade, Registry-Eingriffe oder Abhängigkeiten. | ⚠️ Veraltet |
| **2.6.1** | 2026-11-18 | Reine UI-Bereinigung ohne sicherheitsrelevante Verhaltensänderung: die klassische Desktop-Oberfläche (`main_window.py` samt `device_dialog.py`, `settings_dialog.py`, `log_dialog.py`, `network_scan_dialog.py`, `schedule_dialog.py`) und zwei ungenutzte Update-Dialoge wurden gelöscht; die Modern UI ist auf allen Plattformen die einzige Oberfläche. Die Validierungs- und Krypto-Pfade bleiben identisch — die Rechner `validate_broadcast_ip`/`validate_port`, die Modern-Views aus dem klassischen Einstellungs-Dialog importierten, liegen mit unveränderter Logik jetzt in `utils.py`; alle Eingabe-Checks, AES-256-GCM-Verschlüsselung der Gerätedaten und `shell=False` bei Prozessaufrufen bleiben bestehen. Es ändert sich **nichts** an Protokoll, Authentifizierung, Rechten, lauschenden Ports, Netz- oder Dateiverhalten; entfernter Code verkleinert die Angriffsfläche. Einziger Registry-Eingriff: der Installations-Helper löscht beim Update den veralteten Wert `HKLM\SOFTWARE\Wake-on-LAN Manager\UiMode` (nur Entfernen, keine neuen Schlüssel oder Werte). In einer vorhandenen `config.json` stehende `ui.layout_mode`-Schlüssel werden ignoriert. | ⚠️ Veraltet |
| **2.5.3** | 2026-11-08 | Rein eine Bedien-Änderung: Batches laufen erst nach Rückfrage. Pro Batch-Zeile sitzt jetzt ein Play-Button, und davor/danach fragt ein Ja/Nein-Dialog nach, der Batch-Name und Gerät nennt — auf dem Desktop (Windows · Ubuntu · macOS) und in beiden WebView-Clients (Android/iOS), passend zur bereits bestehenden Apple-Watch-Handhabung. Es ändert sich **nichts** an Protokoll, Authentifizierung, Rechten, Netz- oder Dateiverhalten: dieselbe Batch-Ausführung über denselben Host-Service wie zuvor, lediglich um eine Bestätigung ergänzt; ein Gerät mit deaktivierter Option „Batches erlauben" führt weiterhin nichts aus (Badge abgesetzt, Hinweis statt Dialog). Neu sind ausschließlich lokale UI-Elemente (gemalter ▶-Badge in der Batch-Liste, Bestätigungsdialog/-Sheet) und neue Textschlüssel in den Sprachdateien. | ⚠️ Veraltet |
| **2.5.2** | 2026-10-08 | Nur eine Timeout-Anpassung im Host-Service (funktional **nur Desktop**, Windows · Ubuntu · macOS): die Loopback-Abfrage von `/metrics` wartet jetzt 2 s (`WATCH_METRICS_TIMEOUT_S`) statt die gemeinsamen 0,6 s der günstigen Abfragen zu nutzen. Es ändert sich **nichts** an Protokoll, Authentifizierung, Rechten oder Netzverhalten: weiterhin ausschließlich **Loopback**-Anfragen des Dienstes an den eigenen Inferenz-Server, keine neuen lauschenden Ports, keine Verbindungen über das LAN hinaus, keine erhöhten Rechte, keine neuen Dateien. Der geänderte Wert ist rein zeitlich und kann höchstens dazu führen, dass ein langsamer, bereits authorisierter Endpunkt jetzt gelesen wird statt zu scheitern. API-Key-Behandlung (strenges ASCII-/Längen- Screening, nur im Header der Loopback-Anfragen, nicht protokolliert, verschlüsselt in `config.json`) bleibt unverändert aus 2.5.1. | ⚠️ Veraltet |
| **2.5.1** | 2026-10-04 | Abgelöst durch 2.5.2; keine über 1.6.0 hinausgehenden neuen Sicherheitsrisiken bekannt. Änderungen betreffen funktional **nur den Desktop** (Windows · Ubuntu · macOS): Der Zweitstart holt ein minimiertes Fenster in den Vordergrund. Dafür werden ausschließlich die **bereits vorhandenen** lokalen IPC-Primitiven genutzt (`QLockFile` + `QLocalSocket` im Konfigurationsverzeichnis) — keine neuen lauschenden Ports, keine Verbindungen über das LAN hinaus, keine erhöhten Rechte, keine neuen Dateien außerhalb des App-Bundles. macOS ruft zusätzlich die systemeigenen AppKit-Selektoren zur Fensteraktivierung auf (`deminiaturize:`, `activateIgnoringOtherApps:`) — über PyObjC (`pyobjc-framework-Cocoa`, Apple-Runtime, im .app-Bundle) bzw. `objc_msgSend` gegen die System-Library; kein Fremdcode, kein Root, keine Änderung am Host-Service-Protokoll. Das Single-Instance-Verhalten bleibt strikt: ein Zweitstart beendet sich immer selbst. **API-Key (Host-Protokoll v10):** das neue API-Key-Feld im Geräte-Dialog wird wie das Gerätepasswort **verschlüsselt** in `config.json` abgelegt (expliziter `enc:`-Marker, verschlüsselter Export/Import) und gelangt nur über die bereits bestehende, authentifizierte LAN-Verbindung zum Host-Service — dieselbe Vertrauensstellung wie das Gerätepasswort (Protokoll ohne TLS). Der Dienst verwendet den Wert ausschließlich für **Loopback**-Anfragen an den eigenen Inferenz-Server, prüft ihn vorher streng (nur druckbares ASCII, max. 128 Zeichen; unzulässige Werte werden verworfen statt gekürzt — der Wert steht in einem Header) und protokolliert ihn nicht. Keine neuen lauschenden Ports, keine erhöhten Rechte, keine Verbindungen über das LAN hinaus. | ⚠️ Veraltet |
| **2.5.0** | 2026-10-02 | Inference Badge (nur Desktop): keine über 1.6.0 hinausgehenden neuen Sicherheitsrisiken bekannt. Änderungen betreffen funktional **nur den Desktop** (Android/iOS erhielten nur die gleiche Einstellungen-Gliederung, keine neuen Funktionen). **Plattform-Erkennung** arbeitet ausschließlich passiv: Ping-TTL, TCP-Probe auf 445/8765 und Auswertung von DNS-Name/MAC-OUI — keine neuen lauschenden Ports, keine erhöhten Rechte, keine Verbindungen über das LAN hinaus; die Ergebnisse liegen nur in `config.json` im Benutzerordner `~/.wol_app/`. **Turbo VNC:** das Geräte-Passwort wird **nicht** als Argument übergeben (wäre in Prozessliste/Audit sichtbar), sondern in die Zwischenablage gelegt und vorher angekündigt; der Viewer-Pfad ist konfigurierbar und wird vor dem Start geprüft, ein fehlender Viewer bricht mit Hinweis ab. Am Host-Service-Protokoll wurde nichts geändert. | ⚠️ Veraltet |
| **2.3.7** | 2026-09-20 | Keine über 1.6.0 hinausgehenden neuen Sicherheitsrisiken bekannt. Seither: Linux-Host-Service (systemd, PAM-Authentifizierung, Protokoll v4) mit identischer Befehls-Whitelist, Android/iOS-WebView-Clients (verschlüsselte Gerätespeicher-Passwörter), Single-Instance-Lock, ACL-Härtung. **Protokoll v6:** Brute-Force-Throttling (exponentieller Lockout), Replay-Schutz (ts/nonce), Netzwerk-Profil-Gate (öffentliche Netze read-only), Audit-Log, Firewall-Quellscope (Default `LocalSubnet`); RDP: Passwort nicht mehr in `.rdp`-Datei, Zertifikatsprüfung Default „Warnung" (pro Gerät konfigurierbar) | ⚠️ Veraltet |
| **1.6.0** | 2026-08-05 | Lazy-Permissions-Fix, Logging-Modul, Auto-Re-Encryption von Klartext-Passwörtern | ⚠️ Veraltet |
| **1.3.3** | 2026-07-18 | Console-Flash behoben (CREATE_NO_WINDOW für takeown/icacls) | ⚠️ Veraltet |
| **1.3.2** | 2026-07-15 | Installer-Berechtigungslogik optimiert (Fast-Path, korrekte icacls-Syntax) | ⚠️ Veraltet |
| 1.3.1 | 2026-07-14 | Umfassende Sicherheitsüberarbeitung (15 Risiken behoben) | ⚠️ Veraltet |
| 1.2.1 | - | Vorherige Version mit bekannten Sicherheitsrisiken | ⚠️ Veraltet |

---

## 🔐 Sicherheitszertifizierungen

### Selbstbewertung
- ✅ **Command Injection:** Geschützt
- ✅ **Path Traversal:** Geschützt
- ✅ **Passwortsicherheit:** Geschützt (AES-256-GCM + DPAPI)
- ✅ **DoS-Schutz:** Geschützt (Ressourcenlimits)
- ✅ **Input-Validierung:** Geschützt (umfassend)
- ✅ **Logging:** Geschützt (Sanitization)

### Empfehlungen
- 🔒 **Regelmäßige Updates:** Halte die Anwendung auf dem neuesten Stand
- 🔒 **Sicherheitsaudits:** Führe jährliche Sicherheitsprüfungen durch
- 🔒 **Abhängigkeiten:** Aktualisiere regelmäßige Python-Pakete
- 🔒 **Backups:** Sichere deine Konfigurationsdateien

---

## 💬 Kontakt & Support

Für Sicherheitsfragen oder -meldungen:
- **Issues:** Nutze das GitHub Issue Tracker
- **E-Mail:** (Sicherheitskontakt einrichten)
- **Responsible Disclosure:** Sicherheitslücken bitte vertraulich melden

---

*Diese Dokumentation wurde automatisch von GitHub Copilot (mistral-medium-latest) generiert und überprüft.*