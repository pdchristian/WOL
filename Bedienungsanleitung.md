# Wake-on-LAN Manager – Bedienungsanleitung

## Inhaltsverzeichnis
1. [Installation](#installation)
2. [Deinstallation](#deinstallation)
3. [Start der Anwendung](#start-der-anwendung)
4. [Die moderne Benutzeroberfläche](#die-moderne-benutzeroberfläche)
5. [Geräte verwalten](#geräte-verwalten)
6. [Wake-on-LAN senden](#wake-on-lan-senden)
7. [Status prüfen](#status-prüfen)
8. [Remote Shutdown](#remote-shutdown)
9. [Herunterfahren mit Host-Service](#herunterfahren-mit-host-service)
10. [Remote Desktop](#remote-desktop)
11. [Geräte-Dashboard (Performance & Batches)](#geräte-dashboard-performance--batches)
12. [Zeitpläne erstellen](#zeitpläne-erstellen)
13. [Netzwerkeinstellungen](#netzwerkeinstellungen)
14. [Protokoll anzeigen](#protokoll-anzeigen)
15. [Passwort-Verschlüsselung](#passwort-verschlüsselung)
16. [Tastenkürzel](#tastenkürzel)
17. [Häufige Fragen](#häufige-fragen)
18. [Systemanforderungen](#systemanforderungen)

---

## Installation

### Mit dem Installer (empfohlen)
1. Die Datei `Wake-on-LAN Manager Installer.exe` herunterladen.
2. Doppelklicken Sie auf die Datei – der Installer fordert automatisch Administratorrechte an (UAC-Abfrage).
3. Der Installer führt folgende Schritte durch:
   - Kopiert die Anwendung nach `C:\Program Files\WakeOnLAN`
   - Erstellt einen Startmenü-Eintrag unter **Wake-on-LAN Manager**
   - Erstellt eine Desktop-Verknüpfung
   - Registriert die Anwendung in der Windows-Programmliste (Deinstallationsprogramme)
4. Bei einer **Neuinstallation** werden Sie gefragt, ob vorhandene Geräteeinträge und Einstellungen behalten oder gelöscht werden sollen.
5. Der Installer fragt, ob der **WOL Host Service** mitinstalliert werden soll (Standard: **Ja**). Dieser Dienst erlaubt es anderen Wake-on-LAN-Manager-Instanzen (Windows oder Android), diesen PC remote herunterzufahren.

### Aus dem Quellcode starten
1. Python 3.10+ installieren.
2. Abhängigkeiten installieren: `pip install -r requirements.txt`
3. App starten: `python run.py`

---

## Deinstallation

### Über das Startmenü
1. Öffnen Sie das Windows-Startmenü.
2. Navigieren Sie zu **Wake-on-LAN Manager → Uninstall Wake-on-LAN Manager**.
3. Bestätigen Sie die Deinstallation.

### Über die Windows-Programmliste
1. Öffnen Sie **Einstellungen → Apps → Installierte Apps** (oder *Systemsteuerung → Programme deinstallieren*).
2. Suchen Sie **Wake-on-LAN Manager** und klicken Sie auf **Deinstallieren**.
3. Bestätigen Sie die Abfrage – alle Dateien, Verknüpfungen und Registrierungseinträge werden entfernt.

> **Hinweis:** Bei der Deinstallation werden auch alle Geräteeinträge und Einstellungen gelöscht. Der Uninstaller fragt zusätzlich, ob der **WOL Host Service** entfernt werden soll (Standard: **Ja**).

---

## Start der Anwendung

Starten Sie die Anwendung über:
- Die **Desktop-Verknüpfung** (Doppelklick)
- Das **Windows-Startmenü** → *Wake-on-LAN Manager*

> **Hinweis:** Die App startet immer in der **modernen** Oberfläche
> ("Dark Control Center"). Die frühere klassische Fensteransicht mit Menüleiste
> und Gerätetabelle wurde mitsamt der Design-Auswahl entfernt; Details im
> [nächsten Kapitel](#die-moderne-benutzeroberfläche).

---

## Die moderne Benutzeroberfläche

Mit **Version 2.0.0** wurde das moderne App-Design (**"Dark Control Center"**) eingeführt: Statt einer Fensteransicht mit Menüleiste und Tabelle führt die Oberfläche eine **Seitenleiste (Sidebar)** mit **vier nativen Bereichen** und zwei nativen App-Bildschirmen ein. **Version 2.1.0** ergänzt das **Geräte-Dashboard** mit Live-Performance-Werten (CPU/RAM/GPU/VRAM) und entfernter Batch-Ausführung. **Version 2.2.0** fügt dem Dashboard die **Prozess-Überwachung** hinzu: benannte Prozesse (z. B. `llama-server.exe`) werden auf dem Zielsystem beobachtet und als Live-Status-Chips mit Details (PID, Uptime, RAM/CPU, API-Port, geladenes llama.cpp-Modell) angezeigt – konfigurierbar direkt im Geräte-Dialog (Details im Kapitel [Geräte-Dashboard](#geräte-dashboard-performance--batches)). **Version 2.6.0** macht diese Oberfläche zur **einzigen**: die frühere Fensteransicht mit Menüleiste und Gerätetabelle wurde mitsamt ihrer Dialoge entfernt, damit entfallen auch die UI-Auswahl im Installer und die Design-Auswahl in den Einstellungen.

### Anzeige-Modus (dunkel / hell / automatisch)
Im Bereich **Darstellung** der Einstellungen wählen Sie den **Anzeige-Modus**:
- **Automatisch** – folgt dem Windows-Systemthema
- **Hell** – helles Design
- **Dunkel** – dunkles Design

Der gewählte Modus gilt für die gesamte App.

### Im Iconbereich bleiben beim Schließen

Standardmäßig beendet das Schließen des Fensters (✕) die App. Mit der Option
**„Beim Schließen im Iconbereich bleiben"** (Bildschirm
**Einstellungen → Beim Schließen im Iconbereich bleiben**) ändert sich das:

- **Schließen-Button (✕)** – das Fenster verschwindet, die App läuft im
  **Iconbereich** (System-Tray, rechts in der Taskleiste) weiter. Geplante
  **Zeitpläne** (automatisches Aufwecken/Herunterfahren) werden weiterhin
  ausgeführt.
- **Fenster wieder öffnen** – **Doppelklick** auf das Tray-Symbol, oder
  Rechtsklick → **Fenster öffnen**.
- **App wirklich beenden** – Rechtsklick auf das Tray-Symbol → **Beenden**,
  oder ⏻ in der Seitenleiste.
- **Beenden-Dialog:** Ist die Option aktiv, fragt ⏻ mit drei Buttons nach:
  **Ja** (App beenden) · **Minimieren** (in den Iconbereich) · **Nein**
  (nichts tun). Ohne aktivierte Option bleibt es beim bekannten **Ja / Nein**.

> **Hinweis:** Die Option ist nur wirksam, wenn Ihr System einen Iconbereich
> bereitstellt (unter Windows immer). Deaktivieren Sie die Option, verhält sich
> die App wieder wie gewohnt.

**Inferenz-Punkt am Tray-Symbol:** Ist Ihr eigenes Gerät als Inferenz-Gerät
überwacht (siehe [Inferenz-Anzeige](#inferenz-anzeige-blitz-in-der-statusanzeige)),
trägt das Tray-Symbol unten rechts einen **Punkt**: **orange** = auf diesem
Gerät läuft gerade ein Inferenz-Job, **grau** = der überwachte Server ist
bereit, aber idle, **bernsteinfarben** = Port erreichbar, Aktivität nicht
messbar (oder der überwachte Dienst läuft nicht), **rot** = der Host meldet
seine API, aber dieser PC erreicht den Port nicht. Kein Punkt = nichts zu
melden. Das ist die Antwort auf die Frage
*„Läuft meine Inferenz gerade?“*, ohne das Fenster holen zu müssen. Gemeint ist
immer das **eigene Gerät** – also das Gerät, dessen IP zu diesem Rechner gehört
und das auf den Karten mit *(ich)* markiert ist; das geöffnete Dashboard ändert
nichts daran. Ist Ihr eigenes Gerät nicht als Inferenz-Gerät überwacht, zeigt
das Symbol keinen Punkt. Andere Geräte werden nicht zusammengefasst.
Anders als auf der Geräte-Kachel steht im Tray für alle Zustände derselbe
gefüllte Punkt – nur die Farbe unterscheidet sich, denn ein Blitz oder Ring
wäre in der Größe des Taskleisten-Symbols nicht mehr zu erkennen. Der graue
Punkt entspricht dabei dem grauen Blitz der Geräte-Kachel: Server
bereit, aber idle. Abgefragt wird
nur dieses eine Gerät, und nur solange das Fenster versteckt ist (Intervall wie
im Geräte-Intervall-Dropdown); der Tooltip des Symbols nennt Gerät und Zustand.

### Mehrere Instanzen

Standardmäßig läuft die App **nur einmal gleichzeitig**. Starten Sie sie zum
zweiten Mal (z. B. über das Desktop-Symbol, während sie bereits im
Iconbereich läuft), öffnet die neue Instanz das Fenster der laufenden
App und beendet sich selbst – es entstehen keine doppelten Tray-Symbole und
keine konkurrierenden Prozesse. Ein Lockfile neben der Konfigurationsdatei
(`~/.wol_app/instance-<Kennung>.lock`) sorgt dafür; ein Lock eines
abgestürzten Prozesses wird automatisch freigegeben.

Möchten Sie die App mehrfach parallel starten, aktivieren Sie **„Mehrere
Instanzen gleichzeitig erlauben"** auf dem Bildschirm **Einstellungen**.
Nach dem nächsten Start verhält sich jede Instanz wieder
vollständig eigenständig.

> **Hinweis:** Die Einstellung wirkt erst beim nächsten Start. Nutzen Sie
> die Parallelität nur mit getrennten Konfigurationsdateien – Instanzen,
> die sich dieselbe Datei teilen, überschreiben sich gegenseitig ihre
> Einstellungen und Geräte.

### Aufbau der modernen Oberfläche

Die moderne Oberfläche besteht aus zwei Teilen:

**1. Seitenleiste (links)** mit zwei Abschnitten:

| Abschnitt | Einträge |
|-----------|----------|
| **Bereiche** | 💻 **Geräte** · 🔧 **Verwalten** · 🕒 **Zeitplan** · 📋 **Protokolle** |
| **Applikation** | ⚙ **Einstellungen** · ℹ **Über** · ⏻ (App beenden) |

**2. Arbeitsbereich (rechts)** – je nach gewähltem Eintrag wird der passende Bildschirm angezeigt:

| Bildschirm | Inhalt |
|------------|--------|
| **💻 Geräte** | Alle Geräte mit Live-Status, wahlweise als **Kacheln** oder **Geräteliste** (Umschalter links oben), mit Sortier-Drop-down und Suchfeld |
| **🔧 Verwalten** | **Geräte-Verwaltung** (Hinzufügen, Bearbeiten, Löschen, Import/Export, Suchen) und **Netzwerk-Scan** |
| **🕒 Zeitplan** | Zeitpläne für automatisches Aufwecken/Herunterfahren (mit Live-Suche) |
| **📋 Protokolle** | Alle Ereignisse der App (mit Suchfeld, Level-Filter und CSV-Export) |
| **⚙ Einstellungen** | Alle App- und Netzwerkeinstellungen (natives Bildschirm statt Dialog) |
| **ℹ Über** | Versionsinfo, **Nach Updates suchen** und **Changelog** |
| **📊 Geräte-Dashboard** | Live-Performance (CPU/RAM/GPU/VRAM) und Batch-Ausführung für ein einzelnes Gerät – wird nur über das 📊-Symbol in der Geräteansicht geöffnet (kein Seitenleisten-Eintrag) |

### Die Geräteansicht (Bereiche → Geräte)
Der Bildschirm **Geräte** zeigt alle Geräte in **zwei Ansichten**, die Sie über das **Umschalt-Icon links oben** in der Symbolleiste wechseln können:

- **Kachelansicht** (Standard) – Icon mit **drei horizontalen Linien** → wechselt zur Listenansicht
- **Listenansicht** – Icon mit **vier Kacheln** → wechselt zurück zur Kachelansicht

Die zuletzt gewählte Ansicht wird **gespeichert** und beim nächsten Start wiederhergestellt.

#### Kachelansicht
Jedes Gerät wird als **Karte** dargestellt:
- **Name** und rechts oben die **Status-/Plattform-Anzeige** (Pill): Status-Punkt (🟢 online / 🔴 offline / 🟡 unbekannt) zusammen mit dem erkannten Betriebssystem (🪟 Windows / 🍏 macOS / 🐧 Linux). Geschätzte Plattformen sind mit `~` markiert, ohne Erkennung steht **❓ Unbekannt**. Der Tooltip der Anzeige erklärt, wie der Wert zustande kam. Läuft auf einem überwachten API-Server gerade ein Inferenz-Job, erscheint **links neben dem Status-Punkt ein Blitz** (⚡) – siehe [Inferenz-Anzeige](#inferenz-anzeige-blitz-in-der-statusanzeige).
- **IP-Adresse** und darunter das **gerade geladene Modell** des Hosts (🧠 `qwen3-8b:4bit`), siehe [Modell-Anzeige](#modell-anzeige-geladenes-modell-statt-mac-adresse)
- **Remote-Desktop-Kacheln** (🖥️ Vollbild / 🪟 Fenster) und **📊 Dashboard** (öffnet das [Geräte-Dashboard](#geräte-dashboard-performance--batches))
- **Aktions-Button:**
  - Gerät **offline/unbekannt** → **Aufwecken** (sendet das Wake-on-LAN-Signal)
  - Gerät **online** → **Herunterfahren** (Remote-Shutdown)

#### Listenansicht
Jedes Gerät wird als **Zeile** dargestellt:
- **Status-Punkt** (🟢 online / 🔴 offline / 🟡 unbekannt)
- **Name** sowie **IP-Adresse und geladenes Modell** (🧠 …) in einer Mono-Zeile darunter, siehe [Modell-Anzeige](#modell-anzeige-geladenes-modell-statt-mac-adresse)
- **Status-/Plattform-Anzeige** (wie in der Kachel) rechts neben der Zeile – inklusive des Inferenz-Blitzes (⚡), siehe [Inferenz-Anzeige](#inferenz-anzeige-blitz-in-der-statusanzeige)
- **Drei Aktions-Icons rechts:**
  - 🖥️ **Remote Vollbild** – startet die Remote-Sitzung im Vollbild
  - 🪟 **Remote Fenster** – startet die Remote-Sitzung im Fenster
  - ✏️ **Bearbeiten** – öffnet den Geräte-Dialog (alternativ **Doppelklick** auf die Zeile)

> **Welches Programm die Remote-Icons öffnen**, hängt von der Plattform des Geräts ab: Windows → Remotedesktop (`mstsc`), macOS → **RustDesk**, Linux → **Turbo VNC**. Die Tooltipps der Icons nennen das Programm, siehe [Welcher Client gestartet wird](#welcher-client-gestartet-wird-rdp-rustdesk-oder-turbo-vnc).

#### Inferenz-Anzeige (Blitz in der Statusanzeige)
Haben Sie für ein Gerät **überwachte Prozesse** mit API-Port hinterlegt (z. B. `llama-server.exe:8080`, siehe [Geräte-Dashboard](#geräte-dashboard-performance--batches)), zeigt die Statusanzeige zusätzlich einen **Blitz (⚡) links neben dem Status-Punkt** – in Kachel **und** Liste. Er beantwortet auf einen Blick die Frage *„Läuft da gerade ein Inferenz-Job?“*:

- **Oranger Blitz** – der überwachte Server verarbeitet **gerade jetzt** eine oder mehrere Anfragen.
- **Grauer (abgedunkelter) Blitz** – der Server ist erreichbar, aber **idle** (nichts läuft).
- **Bernsteinfarbener, durchgestrichener Blitz (⊘-Optik)** – zwei Fälle, deren gemeinsamer Nenner ist: **am Netzwerk gibt es nichts zu reparieren.** Entweder ist der API-Port erreichbar, die Aktivität aber **nicht messbar** (der Server antwortet nicht auf `/metrics`) – dann nennt der Tooltip die Ursache: der Server läuft **mit API-Key** (er antwortet auf jede Abfrage ohne Schlüssel mit **401**) – tragen Sie den Schlüssel im Geräte-Dialog unter **API-Key (Dashboard):** ein, siehe [API-Key (Dashboard)](#api-key-dashboard) – oder der API-Key ist hinterlegt, aber der **Host Service auf dem Gerät ist zu alt** (vor Protokoll v10) und sendet ihn nicht; hier hilft nur ein Update des Host Service. Oder aber der Erreichbarkeits-Check hat gemessen, dass der **überwachte Dienst auf dem Ziel gar nicht läuft** („Dienst nicht gestartet") – dann hilft nur Starten, siehe [Inferenz-Erreichbarkeit prüfen](#inferenz-erreichbarkeit-prüfen). Der Strich durch den Blitz unterscheidet diese Zustände klar vom orangenen „läuft"-Blitz, die Farbe allein wäre dafür zu ähnlich. Der Zustand **„Dienst nicht gestartet"** stammt aus dem gespeicherten Erreichbarkeits-Check und gilt nur, solange das Ziel seinen Port **weiterhin geschlossen** meldet: meldet der Host Service in der nächsten Abfrage, dass die API offen ist, verwirft die Geräteansicht dieses überholte Ergebnis und zeigt wieder den normalen Blitz. In beiden Fällen nennt der Tooltip das **Alter des letzten Checks** („Letzter Inferenz-Reichweiten-Check von diesem PC: vor 8 h") bzw. dass er verworfen wurde — ein Blitz, der nicht zur aktuellen Meldung des Ziels passt, bleibt damit erklärbar.
- **Kein Blitz** – das Gerät hat keine überwachten Prozesse mit Port, der überwachte Server ist **ausgeschaltet** (sein API-Port antwortet nicht – dann gibt es nichts zu melden), oder der Host Service ist **zu alt** (Protokoll unter v9). Dann wird nichts geraten, sondern die Anzeige ausgeblendet.
- **Roter, durchgestrichener Blitz (seit 2.7.0)** – der Host Service meldet sein API **lokal** offen, **von diesem PC aus ist der Port aber nicht erreichbar** („Dienst im Netzwerk nicht erreichbar"). Das sind die Fälle, die der Host Service per Definition nicht sehen kann: Firewall blockt den Port von außen, die API bindet nur an `127.0.0.1`, oder im Geräte-Eintrag steht eine falsche Portnummer. Ausgelöst wird dieser Zustand ausschließlich durch den gespeicherten **Inferenz-Erreichbarkeits-Check** unter *Verwalten*, siehe [Inferenz-Erreichbarkeit prüfen](#inferenz-erreichbarkeit-prüfen) – ohne diesen Check gibt es keinen roten Blitz. Ebenso wenig aus einem Check, dessen Ursache offen bleibt (Gerät offline, Host Service antwortet nicht): dann entscheidet wieder allein die Meldung des Host Service.

Der Blitz braucht den aktualisierten **Host Service ab Protokoll v9** (Windows · Ubuntu · macOS); ältere Hosts lassen ihn weg. Abgefragt werden die echten aktuellen Zähler des Servers (bei llama.cpp `requests_processing` + `requests_deferred`), **nicht** der zuletzt gemessene Durchsatz – deshalb ist das Signal zuverlässig, auch wenn die t/s-Werte im Dashboard noch den letzten Wert zeigen.

**Abfrageintervall:** In der Symbolleiste der Geräteansicht steht ein **Intervall-Dropdown** (5 / 10 / 15 / 30 Sekunden, Standard **10 s**). Es steuert nur den Blitz – die Status-Punkte (online/offline) bleiben wie gewohnt alle 30 Sekunden frisch. Geräte **ohne Zugangsdaten**, **ohne überwachte Prozesse** oder die gerade **offline** sind, werden übersprungen. Die Einstellung wird gespeichert (`config.json` → `"inference_interval_ms"`).

#### Modell-Anzeige (geladenes Modell statt MAC-Adresse)
In **Kachel- und Listenansicht** steht in der Mono-Zeile nicht mehr die MAC-Adresse, sondern das **Modell, das auf dem Host gerade geladen ist** – dieselben Modelle, die im [Geräte-Dashboard](#geräte-dashboard-performance--batches) am überwachten Service erscheinen:

- **Ein Modell** → `🧠 qwen3-8b:4bit`
- **Mehrere Modelle** (mehrere API-Server auf einem Rechner) → erstes Modell plus `+N` für den Rest; lange Namen enden mit `…` und der **Tooltip** nennt alle vollständig
- **Modell entladen** → zusätzlich der Zusatz `(entladen)`, wenn der Server das Modell zwar kennt, es aber nicht im Speicher hat (Host Service ab Protokoll v11)
- **Kein Modell bekannt** → die Zeile nennt dann nur die **IP-Adresse**: das gilt für **offline** gemeldete Geräte, für Geräte **ohne Zugangsdaten oder ohne überwachte Prozesse** und für Hosts, deren Service kein Modell meldet

Abgefragt wird zusammen mit dem Blitz (demselben **Intervall-Dropdown**), in der Android-/iOS-App alle 20 Sekunden, solange die Geräteübersicht sichtbar ist. Die **MAC-Adresse gehört nicht mehr zu dieser Übersicht** – sie bleibt in *Verwalten*, im Geräte-Dialog und im Geräte-Dashboard zu sehen, und über das **Suchfeld** finden Sie ein Gerät weiterhin auch an ihrer MAC-Adresse.

#### Plattform-Erkennung
Damit die Anzeige und die Remote-Icons funktionieren, muss die Plattform des Geräts bekannt sein:

- Geräte, die Sie über den **Netzwerk-Scanner** hinzufügen, bringen die Plattform direkt mit.
- Für alle anderen Geräte (manuell angelegt oder vor der Einführung der Plattform-Erkennung gespeichert) stellt die App **beim Start automatisch** die Plattform fest: Sie werden wie beim Scanner passiv untersucht (Ping-TTL, offener SMB-Port, Name, MAC-Herstellerbereich). Gefundene Werte werden **gespeichert** und sind ab sofort in Kachel, Liste und Tooltip zu sehen.
- **Geschätzte** Plattformen tragen ein `~` (z. B. `~ 🍏 macOS`). Die Zuordnung macOS/Linux ist nur sicher, wenn das Gerät den Host Service nutzt, ein `.local`-Name vorliegt oder der Name ein Apple-Produkt enthält (z. B. `MACBOOKPRO`).
- Ein Gerät, das gerade **offline** ist, bleibt beim automatischen Durchlauf **❓ Unbekannt** – jeder Rechner wird pro Start nur einmal untersucht. Klicken Sie auf **Aktualisieren**, wenn das Gerät später eingeschaltet war: dann werden alle Geräte erneut untersucht, die noch ohne Plattform sind.
- Im Geräte-Dialog gibt es **kein Plattform-Feld** – die Plattform wird ausschließlich erkannt bzw. aus dem Scanner übernommen. Korrekturen sind direkt in `config.json` möglich (Schlüssel `"os"` mit `windows`, `macos` oder `linux`, optional `"os_confidence"`).

#### Sortierung und Suche
Links neben dem Suchfeld befindet sich ein **Sortier-Drop-down** mit folgenden Optionen:

| Sortierung | Reihenfolge |
|------------|-------------|
| **Namen** | alphabetisch (A–Z) |
| **IP-Adresse** | numerisch (z. B. 192.168.2.9 vor 192.168.2.50) |
| **Status** | **Online → Offline → Unbekannt** (bei Gleichstand alphabetisch nach Name) |

Die gewählte Sortierung wird **gespeichert** und gilt für **beide Ansichten**. Über das Suchfeld können Sie die Geräte zusätzlich **live filtern** (nach Name, MAC, IP oder Benutzername). Die Status-Punkte werden **alle 30 Sekunden automatisch** aktualisiert — bei Sortierung nach **Status** sortiert sich die Liste nach jedem Update neu.

> **Tipp:** Die Bereiche *Verwalten*, *Zeitplan*, *Protokolle*, *Einstellungen* und *Über* sind **eigene Bildschirme** (keine Dialoge). Ein Menü (Datei, Tools, Hilfe) existiert nicht – alle Funktionen sind über die Seitenleiste erreichbar.

---

## Geräte verwalten

> Die Geräte-Verwaltung finden Sie unter **Bereiche → Verwalten**. Dort können Sie Geräte hinzufügen, bearbeiten, löschen, importieren/exportieren und mit Suchfeld filtern – zusätzlich ist der **Netzwerk-Scan** direkt auf demselben Bildschirm integriert.

### Geräte suchen
Über dem Suchfeld des Bildschirms **Verwalten** (und der Geräteübersicht **Geräte**) können Sie die Liste **live filtern**. Geben Sie einen Begriff ein – die Liste zeigt nur noch Geräte, deren **Name**, **MAC-Adresse**, **IP-Adresse** oder **Benutzername** den Suchbegriff enthält. Ein leeres Feld zeigt wieder alle Geräte.

### Gerät hinzufügen
1. Seitenleiste: **Verwalten**, Abschnitt *Geräte-Verwaltung*
2. Klicken Sie auf **+ Hinzufügen**.
3. Geben Sie folgende Daten ein:
   - **Gerätename:** Ein sprechender Name (z. B. "Büro-PC", "Gaming-Rig")
   - **MAC-Adresse:** Die MAC-Adresse des Zielsystems (Format: `AA:BB:CC:DD:EE:FF`)
   - **IP-Adresse / Hostname:** Optional, für Status-Prüfung per Ping. Neben IPv4-Adressen sind auch Hostnamen erlaubt (z. B. `ubuntu-mercury` oder `nas01.lan`) – nützlich für Geräte mit wechselnder DHCP-Adresse und für Linux-/xrdp-Rechner, die per Namen erreichbar sein müssen
   - **Nutzer:** Optional, Benutzername für Remote-Shutdown (z. B. `Administrator` oder `Benutzername`)
   - **Passwort:** Optional, Passwort für Remote-Shutdown (wird verschlüsselt gespeichert)
4. Klicken Sie auf **Speichern**.

### Gerät bearbeiten
1. Seitenleiste: **Verwalten**, Abschnitt *Geräte-Verwaltung*
2. Suchen Sie das Gerät in der Liste.
3. Klicken Sie auf das Bearbeiten-Symbol (oder doppelklicken Sie auf die Zeile).
4. Ändern Sie die gewünschten Felder und klicken Sie auf **Speichern**.

### Gerät löschen
1. Seitenleiste: **Verwalten**, Abschnitt *Geräte-Verwaltung*
2. Klicken Sie bei dem Gerät auf das Löschen-Symbol.
3. Bestätigen Sie die Abfrage.

### Geräteliste zwischen PCs übertragen (Laden und Pushen)
Zwei Knöpfe in der Werkzeugleiste der *Geräte-Verwaltung* übertragen Ihre Geräte zwischen
Rechnern – praktisch für einen zweiten PC, einen neuen Laptop oder eine Neuinstallation:

- **Laden** (*Von Host laden*): holt die Geräteliste eines anderen PCs auf **diesen** Rechner.
- **Auf Hosts pushen** (*Geräte auf Hosts pushen*, **ab Version 2.7.1**): schickt Ihre Geräteliste
  an einen oder mehrere andere PCs und führt sie dort zusammen.

Beide Richtungen nutzen denselben Abgleich: ein Eintrag wird wiedererkannt über
**MAC-Adresse → IP-Adresse → exakter Name**. Ein vorhandener Eintrag behält dabei seine eigene
**Kennung, sein Passwort und seinen API-Key** – nichts davon wandert über das Netzwerk.
Übertragen werden ausschließlich öffentliche Felder (Name, MAC, IP, Benutzer, Plattform,
beobachtete Prozesse, optional Batches); ein `password` oder `api_key`, der über die Leitung
ankommt, wird vom Host verworfen. **Gelöscht wird niemals etwas**: Geräte, die nur auf dem
Ziel existieren, bleiben stehen, und die übrigen Einstellungen, Zeitpläne und Batches des
Ziels bleiben unberührt.

**Voraussetzungen:** Auf dem Ziel muss der **WOL Host Service** laufen (siehe
[Herunterfahren mit Host-Service](#herunterfahren-mit-host-service)); für *Auf Hosts pushen*
in **Version 13 oder neuer** – ältere Dienste lehnen den Push ab, und das Programm weist
darauf hin. Sie benötigen außerdem das **Host-Service-Passwort des Ziels** (den Benutzer und
das Passwort, die auch für Shutdown auf diesem PC verwendet werden).

#### Geräteliste an andere PCs senden
1. Seitenleiste: **Verwalten**, Abschnitt *Geräte-Verwaltung* → **Auf Hosts pushen**.
2. **Schritt 1 – Ziele:** kreuzen Sie in der Liste *Bekannte Geräte* die Ziele an; Adresse und
   Login werden dann automatisch übernommen. Über den Reiter *Manuell* (Host, Benutzer, Passwort,
   **Ziel hinzufügen**) lassen sich Rechner ergänzen, die nicht in Ihrer Liste stehen. Dieser PC
   selbst ist markiert, aber gesperrt. Hat ein Ziel kein gespeichertes Host-Service-Passwort,
   fragt das Programm beim Ankreuzen danach (*Ziel-Passwort*, einmalig – es wird nicht gespeichert);
   ohne Passwort bleibt das Ziel abgewählt.
3. **Schritt 2 – Vorschau:** das Programm holt die Geräteliste jedes Ziels und zeigt, was passieren
   würde. Oben wechseln Chips zwischen den Zielen (*neu* · *Update* · *unverändert*); **jede**
   Gerätezeile hat ein Ankreuzfeld, mit dem Sie einzelne Geräte für dieses Ziel ausnehmen können –
   auch solche, die unverändert wären. Abgewählte Geräte tragen das Tag **übersprungen**, werden
   nicht gesendet (das Ziel behält seinen eigenen Eintrag) und fehlen in den Zahlen oben sowie in
   der Zeile unten, die zusätzlich *x übersprungen* ausweist. Sind für ein Ziel gar keine Geräte
   mehr angehakt, weist das Programm darauf hin und sendet nichts. Graue Zeilen mit **behält** sind
   Geräte, die **nur auf dem Ziel** existieren – sie bleiben, wie sie sind.
4. Mit **Alle pushen (n)** (oder *Jetzt pushen* für ein einzelnes Ziel) wird gesendet.
5. **Schritt 3 – Fertig:** pro Ziel steht, wie viele Geräte **neu**, **aktualisiert** und
   **unverändert** sind, darunter die Gesamtzahl der Änderungen und der Hinweis, dass Geräte,
   die nur auf einem Ziel existieren, behalten wurden.

> **Wichtig:** Die Änderung passiert **erst** nach dem Push – die Vorschau ist unverbindlich.
> Ein Ziel muss **Host Service v13 oder neuer** ausführen; ältere Versionen zeigen eine
> Fehlermeldung, an Ihrer Konfiguration ändert sich dann nichts.
>
> **Läuft auf dem Ziel die WOL-Manager-App**, muss sie nicht geschlossen werden: Sie bemerkt
> den Push innerhalb weniger Sekunden, lädt die Geräteliste neu und meldet das im
> *Protokoll* („Konfiguration wurde vom Host-Dienst geändert“).

#### Geräteliste von einem anderen PC holen
1. Seitenleiste: **Verwalten**, Abschnitt *Geräte-Verwaltung* → **Laden**.
2. Im Feld *Bekannte Geräte filtern …* erscheinen Ihre bekannten Hosts – inklusive Markierung,
   ob ein Passwort hinterlegt ist (🔑) oder nicht (⚠️). Ein Klick übernimmt Adresse, Benutzer
   und Passwort in die Felder darunter.
3. Das Programm ruft die Geräteliste des Hosts ab und zeigt einen Assistenten, der wie der
   Geräte-Import jeden **neuen**, **aktualisierten** und **übersprungenen** Eintrag einzeln
   aufzählt. Erst danach wird übernommen.

> **Auch auf Android und iOS** (Mobil-Version **2.7.3**): dort heißt der Knopf **Von Host laden** im
> Tab *Verwalten*. Gleiche Vorbereitung – Adresse (auch aus der Netzwerk-Scan-/Statusliste), Benutzer,
> Passwort – und gleiche Treffer-Regel (**MAC → IP → Name**), aber statt des Assistenten erscheint eine
> **Abhak-Liste**: neue und aktualisierte Einträge sind vorausgewählt, unveränderte sind abgeblendet.
> Passwörter und API-Keys bleiben auf dem Telefon (Keychain/Keystore), werden **nie** übertragen und
> beim Übernehmen **nie** überschrieben; Host-Service jünger als Protokoll **v12** ist Voraussetzung.
> **Pushen** (v13) bleibt dem Desktop vorbehalten.

### Inferenz-Erreichbarkeit prüfen
Der dritte Abschnitt des Bildschirms **Verwalten** beantwortet die Frage, die der Blitz in der Geräteansicht nicht beantworten kann: **„Ist das überwachte API von *diesem* Rechner aus erreichbar, läuft der Dienst dort überhaupt – und wird der hinterlegte API-Key akzeptiert?"**

Der Unterschied ist wichtig: der **Host Service misst auf dem Zielrechner selbst** (Loopback `127.0.0.1`). Meldet er „API offen", heißt das nur, dass der Server auf dem Ziel antwortet. Ob der Port auch **über das lokale Netz** von Ihrem PC aus erreichbar ist, kann er nicht prüfen. Umgekehrt kann ein fehlgeschlagener Verbindungsaufbau von Ihrem PC aus nichts darüber sagen, ob der Dienst auf dem Ziel läuft – deshalb fragt der Check dafür **zuerst das Gerät selbst** (dieselbe `metrics`-Abfrage, die auch die Geräteansicht sendet: läuft der überwachte Prozess, lauscht sein Port dort). Genau diese Gegenüberstellung liefert die zwei Antworten, die man unterschiedlich behandelt:

- **„Dienst nicht gestartet"** (bernsteinfarben) – auf dem Ziel läuft der überwachte Prozess nicht bzw. sein Port lauscht dort nicht. Es gibt **nichts freizuschalten**; starten Sie den Dienst oder prüfen Sie den Watch-Eintrag.
- **„Dienst im Netzwerk nicht erreichbar"** (rot) – der Dienst läuft auf dem Ziel, aber Ihr PC bekommt keine TCP-Verbindung zum Port. Ursache ist die Firewall des Ziels oder eine API, die nur an `127.0.0.1` gebunden ist (`--host 0.0.0.0` bzw. `OLLAMA_HOST=0.0.0.0`).

1. Seitenleiste: **Verwalten**, Abschnitt *Inferenz-Erreichbarkeit*
2. Klicken Sie auf **Jetzt prüfen**. Untersucht werden Geräte mit **überwachten Prozessen inkl. Port** (z. B. `llama-server.exe:8080`) **und eingerichtetem Host Service** (Benutzer und Passwort im Geräte-Dialog). Ohne Host Service bleibt die zweite Hälfte der Antwort aus – dann würde der Check nur raten, und das Gerät wird in der Hinweisleiste genannt statt geprüft.
3. Jede Zeile zeigt danach ihr Ergebnis: **erreichbar · Key ok** · **erreichbar · ohne Key** · **401 – kein Key gesetzt** · **401 – Key abgelehnt** · **Server lehnt Host-Namen ab** · **Port offen, keine Inferenz-API** · **Dienst nicht gestartet** · **Dienst im Netzwerk nicht erreichbar** · **Adresse nicht auflösbar**. Die Zählzeile darunter fasst zusammen: erreichbar · Key-Problem · nicht gestartet · nicht erreichbar.
4. Mit **ℹ️** öffnen Sie die **Einzelheiten** zu einem Gerät: sechs Schritte pro Port (**Dienst auf dem Ziel** → Adresse → TCP → `GET /v1/models` → API-Key → `GET /metrics`), jeweils mit Messwert und einem konkreten **Nachschlage-Hinweis**, was Sie prüfen sollten.
5. **Bericht kopieren** legt dieselben Zeilen als Klartext in die Zwischenablage – für ein Forum, ein Ticket oder den Kollegen nebenan. Der API-Key erscheint darin **nur maskiert** (letzte vier Zeichen).

Der Check läuft **beim ersten Öffnen von** *Verwalten* **einmal pro Programmstart** automatisch; danach nur noch per Klick. Die Ergebnisse werden **pro Gerät gespeichert** (24 Stunden gültig, und nur solange die überwachten Ports unverändert sind) und sind die Grundlage des **roten** bzw. **bernsteinfarbenen durchgestrichenen Blitzes** in der Geräteansicht, siehe [Inferenz-Anzeige](#inferenz-anzeige-blitz-in-der-statusanzeige). Angewendet wird ein Ergebnis allerdings nur, solange die **laufenden Meldungen des Host Service ihm nicht widersprechen**: meldet der Host Service beim nächsten Blitz-Durchlauf, dass der Port offen ist, gilt ein gespeichertes „Dienst nicht gestartet" als überholt und wird nicht mehr angezeigt (der Tooltip sagt das). Ein Urteil über *Ihren* PC – „im Netzwerk nicht erreichbar" – kann der Host Service dagegen niemals widerlegen, es bleibt bis zur nächsten Prüfung bestehen.

> **Wichtig:** Ein **abgelehnter API-Key (401)** ist *kein* blockierter Port – der Server ist erreichbar, nur der Schlüssel stimmt nicht. Solche Geräte behalten den bernsteinfarbenen Blitz; nur wenn von diesem PC aus **keine Verbindung** zustande kommt **und** das Ziel meldet, dass sein Port lauscht, wird der Blitz rot durchgestrichen. Umgekehrt gilt: meldet der Host Service sein API als **zu** (Server ausgeschaltet), bleibt der Blitz ganz weg – ein heruntergefahrener Server ist kein Reichweitenproblem, und antwortet der Host Service gar nicht (Gerät offline), wird **nicht** geraten: dann entscheidet wieder allein seine letzte Meldung.

Ein Sonderfall ist **„Server lehnt Host-Namen ab"**: einige Server (llama.cpp, Strata) schützen sich gegen DNS-Rebinding und beantworten Anfragen mit einem `Host`-Namen, der nicht auf ihrer Freigabeliste steht, mit **403** – unter der reinen IP-Adresse antwortet derselbe Server aber. Der Prüfling ist also gesund, nur der Name im Geräte-Eintrag ist es nicht. Abhilfe: den Namen in `allowed_hosts` des Servers aufnehmen (Strata: `allowed_hosts` in der Config bzw. `STRATA_ALLOWED_HOSTS`) oder im Geräte-Dialog die IP-Adresse eintragen.

Für die Handprüfung vom PC aus nutzt derselbe Check genau das, was Sie auch selbst eingeben können: TCP-Verbindung auf `IP:Port`, dann `GET /v1/models` (mit `Authorization: Bearer <key>`, falls ein Key hinterlegt ist) und `GET /metrics`. Es werden **keine** neuen Ports gelauscht; an den Host Service geht nur die reguläre, bereits aus der Geräteansicht bekannte `metrics`-Abfrage mit den Zugangsdaten des Geräts.

---

## Wake-on-LAN senden

### Einzelnes Gerät wecken
1. Öffnen Sie die Seitenleiste **Geräte**.
2. Klicken Sie auf der Geräte-Kachel auf **Aufwecken** (in der Listenansicht auf das Power-Symbol am Zeilenende, oder per Rechtsklick → **Aufwecken**).
3. Ein Magic Packet wird an die MAC-Adresse gesendet.

### Alle Geräte wecken
1. Klicken Sie oben auf der Seite **Geräte** auf **Alle starten**.
2. Bestätigen Sie die Abfrage.
3. Alle aktivierten Geräte erhalten ein Wake-on-LAN-Signal.

> **Voraussetzung:** Wake-on-LAN muss im BIOS/UEFI und in den Netzwerkeinstellungen des Zielsystems aktiviert sein.

### Kontextmenü (Rechtsklick)
Ein Rechtsklick auf eine Geräte-Kachel oder eine Zeile der Geräteliste öffnet ein Kontextmenü mit weiteren Aktionen:
- **Remote Vollbild** / **Remote Fenster** – startet eine Remote-Desktop-Sitzung im Vollbild bzw. in einem Fenster (mit der in den Einstellungen gewählten Auflösung); der Menüpunkt nennt zusätzlich den verwendeten Client (Remotedesktop, TurboVNC oder RustDesk)
- **Dashboard** – öffnet das Geräte-Dashboard (Live-Werte, Batches)
- **Herunterfahren** (wenn das Gerät online ist) bzw. **Aufwecken** (wenn offline/unbekannt)
- **Ping** – prüft den Status genau dieses Geräts
- **Bearbeiten** – öffnet den Geräte-Dialog

---

## Status prüfen

### Manuelles Aktualisieren
Klicken Sie oben auf der Seite **Geräte** auf **Aktualisieren**. Die App pingt alle konfigurierten IPs und aktualisiert die Status-Pills der Kacheln und Listenzeilen:
- 🟢 **Online** – Gerät antwortet auf Ping
- 🔴 **Offline** – Gerät antwortet nicht (aus oder im Ruhezustand)
- 🟡 **Unbekannt** – Keine IP konfiguriert oder Fehler beim Prüfen

### Automatisches Aktualisieren
Der Status wird alle **30 Sekunden** automatisch aktualisiert – solange die Seite **Geräte** sichtbar ist.

### Einzelnes Gerät prüfen
1. Klicken Sie mit der **rechten Maustaste** auf die Geräte-Kachel (oder die Zeile in der Geräteliste).
2. Wählen Sie **Ping**.
3. Die Status-Pill des Geräts zeigt das Ergebnis an.

---

## Remote Shutdown

Mit dieser Funktion können Sie ein konfiguriertes Gerät über das Netzwerk herunterfahren. Es gibt zwei Varianten: **Shutdown ohne Anmeldedaten** (für Systeme mit offenen Freigaben) und **Shutdown mit Benutzername und Passwort** (für Systeme mit geschützten Freigaben).

### Voraussetzungen am Zielsystem
Bevor Remote-Shutdown funktioniert, müssen folgende Einstellungen am **Zielsystem** vorgenommen werden:

1. **Registry-Eintrag hinzufügen:**
   ```
   [HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System]
     "LocalAccountTokenFilterPolicy"=dword:00000001
   ```
   > Dieser Eintrag ermöglicht den Zugriff auf lokale Administrator-Konten über das Netzwerk.

2. **Date- und Druckerfreigabe** muss aktiviert sein.
3. Eine **IP-Adresse** muss für das Gerät konfiguriert sein.
4. **Firewall-Einstellungen:** Stellen Sie sicher, dass der Zugriff auf **IPC$** (SMB, Port 445) nicht blockiert wird.

---

### Shutdown ohne Benutzername und Passwort
Falls das Zielsystem keine Authentifizierung für die Remote-Shutdown-Funktion erfordert (z. B. bei offenen Freigaben oder lokalen Konten mit Standardberechtigungen), gehen Sie wie folgt vor:

1. **Gerät auswählen:**
   Öffnen Sie die Seitenleiste **Geräte** und wählen Sie die Kachel (bzw. die Zeile) des gewünschten Rechners.

2. **Shutdown auslösen:**
   Klicken Sie auf **Herunterfahren**.

3. **Bestätigen:**
   Ein Dialogfenster erscheint zur Bestätigung. Klicken Sie auf **Ja**, um den Shutdown-Befehl zu senden.

4. **Ausführung:**
   Die Anwendung sendet den Shutdown-Befehl über das Netzwerk an das Zielsystem. Das Gerät wird heruntergefahren.

> **Hinweis:** Diese Methode funktioniert nur, wenn das Zielsystem keine Authentifizierung für Remote-Befehle erfordert. Falls der Shutdown fehlschlägt, verwenden Sie die Methode **mit Benutzername und Passwort**.

---

### Shutdown mit Benutzername und Passwort
Falls das Zielsystem eine Authentifizierung erfordert (z. B. bei Domänen-Konten oder geschützten Freigaben), müssen Sie **Nutzername** und **Passwort** für das Gerät hinterlegen:

1. **Gerät konfigurieren:**
   - Öffnen Sie die Seitenleiste **Verwalten** (Abschnitt *Geräte-Verwaltung*).
   - Klicken Sie bei dem Gerät auf das Bearbeiten-Symbol.
   - Tragen Sie im Feld **Nutzer** den Benutzernamen ein (z. B. `Administrator` oder `Domain\Benutzername`).
   - Tragen Sie im Feld **Passwort** das zugehörige Passwort ein.
     > **Sicherheit:** Das Passwort wird **automatisch verschlüsselt** gespeichert (siehe [Passwort-Verschlüsselung](#passwort-verschlüsselung)).
   - Klicken Sie auf **Aktualisieren**, um die Änderungen zu speichern.

2. **Shutdown auslösen:**
   - Öffnen Sie die Seitenleiste **Geräte** und wählen Sie die Kachel des Geräts.
   - Klicken Sie auf **Herunterfahren**.

3. **Verbindung herstellen:**
   Die Anwendung stellt eine Verbindung zum Zielsystem her, indem sie den Befehl `net use` verwendet, um eine Sitzung mit der Freigabe `IPC$` herzustellen. Dabei werden die hinterlegten Anmeldedaten verwendet.

4. **Shutdown-Befehl senden:**
   Nach erfolgreicher Authentifizierung wird der Shutdown-Befehl (`shutdown /s /t 0`) an das Zielsystem gesendet. Das Gerät wird sofort heruntergefahren.

> **Hinweis:**
> - Die Authentifizierung erfolgt über **Windows SMB (Server Message Block)**.
> - Falls die Verbindung fehlschlägt, prüfen Sie die **Berechtigungen** des Benutzers auf dem Zielsystem.
> - Das Passwort wird **verschlüsselt** gespeichert und ist nur auf dem aktuellen System lesbar.

---

## Herunterfahren mit Host-Service

Diese zweite Shutdown-Variante setzt einen kleinen Windows-Dienst (**WOL Host Service**) auf dem Zielsystem voraus. Der Dienst lauscht auf **TCP-Port 8765** und akzeptiert JSON-Befehle (`shutdown`, `reboot`, `status`). Die Authentifizierung erfolgt mit den **im Geräteeintrag hinterlegten Windows-Benutzerdaten** – es sind also keine offenen Freigaben oder Registry-Anpassungen am Zielsystem nötig.

> **Windows- und Android-Clients:** Mit dem **WOL Host Service** können sowohl **Windows-Clients** (diese Anwendung) als auch **Android-Clients** ([WOL-Android](https://github.com/pdchristian/WOL-Android)) Windows-PCs über das Netzwerk herunterfahren. Die Android-App spricht denselben Host-Service auf Port 8765 an.

### Voraussetzungen am Zielsystem
1. Der **WOL Host Service** muss installiert und gestartet sein (Auto-Start). Installation bequem über den Installer oder manuell:
   ```
   "C:\Program Files\WakeOnLAN\WOL Host Service.exe" --install
   ```
2. Die **Inbound-Firewall-Regel** für TCP-Port 8765 muss vorhanden sein (wird bei `--install` automatisch angelegt).
3. Eine **IP-Adresse** muss für das Gerät konfiguriert sein.
4. Für das Gerät müssen **Benutzername und Passwort** eines Kontos mit Shutdown-Berechtigung hinterlegt sein (z. B. `Administrator` oder `DOMAIN\Benutzer`).

### Shutdown-Methode pro Gerät wählen
1. Öffnen Sie die Seitenleiste **Verwalten** (Abschnitt *Geräte-Verwaltung*).
2. Klicken Sie bei dem Gerät auf das Bearbeiten-Symbol.
3. Setzen Sie im Feld **Shutdown-Methode** den Wert **Host-Service (empfohlen)** oder **SMB (Windows-Freigabe)**.
4. Speichern Sie die Änderungen.

> **Standard-Methode:** Auf dem Bildschirm **Einstellungen** (Bereich **Sonstiges**) legen Sie die Standard-Methode für **neue** Geräte fest. Der anfängliche Standard ist **Host-Service**. Bestehende Geräte (vor v1.7.0) behalten die bisherige SMB-Methode.

### Herunterfahren auslösen
1. Öffnen Sie die Seitenleiste **Geräte** und wählen Sie die Geräte-Kachel.
2. Klicken Sie auf **Herunterfahren** und bestätigen Sie den Dialog.
3. Die Anwendung sendet den JSON-Befehl an den Host-Service des Zielsystems. Das Gerät wird sofort heruntergefahren.

> **Hinweis:** Auch **geplante Shutdowns** (Zeitpläne) verwenden die pro Gerät gewählte Methode. Die **Android-App** ([WOL-Android](https://github.com/pdchristian/WOL-Android)) nutzt ausschließlich den Host-Service – so lassen sich auch von Android-Geräten aus Windows-PCs herunterfahren.

### Protokoll (Übersicht)
- **Anfrage:** `{"command": "shutdown", "username": "...", "password": "..."}` (eine Zeile)
- **Antwort:** `{"status": "ok", "message": "..."}` (eine Zeile)
- Der Dienst prüft die Anmeldedaten vor der Ausführung und bestätigt die Anfrage, bevor das System heruntergefahren wird.

### Bedienung des WOL Host Service
Der **WOL Host Service** kann über die Kommandozeile gesteuert werden. Führen Sie die folgenden Befehle **als Administrator** aus (Rechtsklick → „Als Administrator ausführen“):

| Befehl | Wirkung |
|--------|---------|
| `"WOL Host Service.exe" --install` | Dienst installieren (Auto-Start) + Firewall-Regel für TCP 8765 anlegen |
| `"WOL Host Service.exe" --start` | Dienst starten |
| `"WOL Host Service.exe" --stop` | Dienst stoppen |
| `"WOL Host Service.exe" --status` | Dienststatus anzeigen (`RUNNING`, `STOPPED`, ...) |
| `"WOL Host Service.exe" --uninstall` | Dienst entfernen (stoppt und löscht ihn) + Firewall-Regel entfernen |
| `"WOL Host Service.exe" --run` | Dienst im Vordergrund ausführen (nur zum Testen/Debuggen, ohne Dienstcontroller) |

**Beispiel (Installation, Start und Status):**
```
cd "C:\Program Files\WakeOnLAN"
"WOL Host Service.exe" --install
"WOL Host Service.exe" --start
"WOL Host Service.exe" --status
```

> **Hinweis:** `--run` startet den TCP-Server nur im Vordergrund und ist für kurze Tests gedacht. Für den Dauerbetrieb (auch nach einem Neustart) muss der Dienst über `--install` + `--start` als Windows-Dienst registriert werden.

### Dienst manuell entfernen (falls `--uninstall` nicht funktioniert)
In seltenen Fällen kann der Dienst einen defekten Zustand haben – z. B. wenn die registrierte Binärdatei (`ImagePath`) nicht mehr existiert. Dann schlagen `--uninstall` oder `--install` mit dem Fehler *„Das System kann die angegebene Datei nicht finden“* fehl. In diesem Fall kann der Dienst **manuell** mit dem Windows-Befehl `sc.exe` entfernt werden:

```
sc.exe delete WOLHostService
```

**Ablauf:**
1. **Als Administrator** eine Eingabeaufforderung oder PowerShell öffnen.
2. Den Dienst löschen:
   ```
   sc.exe delete WOLHostService
   ```
3. Prüfen, dass der Dienst entfernt wurde:
   ```
   sc.exe query WOLHostService
   ```
   Erwartete Antwort: *„Der angegebene Dienst ist nicht als installierter Dienst vorhanden.“*

Falls `sc.exe delete` ebenfalls fehlschlägt, kann der Registry-Schlüssel des Dienstes direkt gelöscht werden:
```
reg delete "HKLM\SYSTEM\CurrentControlSet\Services\WOLHostService" /f
```

Nach der Entfernung kann der Dienst mit `--install` und `--start` sauber neu registriert werden.

---

## Remote Desktop

Die Anwendung kann für ein Gerät eine **Remote-Sitzung** starten. Dazu werden die im Geräteeintrag gespeicherten **IP-Adresse**, **Benutzername** und **Passwort** verwendet. Welches Programm dabei geöffnet wird – die Windows-Remotedesktopverbindung (`mstsc`), **RustDesk** oder **Turbo VNC** – entscheidet die **Plattform des Geräts**.

### Welcher Client gestartet wird (RDP, RustDesk oder Turbo VNC)
Die Plattform stammt aus der Geräteerkennung (Spalte **Plattform** im Netzwerk-Scan, siehe [Netzwerkeinstellungen](#netzwerkeinstellungen)) oder aus der automatischen Erkennung beim Start (siehe [Plattform-Erkennung](#plattform-erkennung)) und ist im Geräteeintrag unter `"os"` gespeichert. Nach Zuordnung öffnet die Anwendung:

| Plattform | Standard-Client |
|-----------|-----------------|
| **Windows** | Remotedesktop (`mstsc`, RDP) |
| **macOS** | **RustDesk** |
| **Linux** | **Turbo VNC** |
| **Unbekannt** (nie erkannt) | Remotedesktop (`mstsc`, RDP) |

> **Umstellung bei bestehenden Installationen:** macOS lief früher standardmäßig auf **Turbo VNC**. Eine bestehende Installation wird beim ersten Start automatisch auf **RustDesk** umgestellt – **außer** Sie hatten die Zuordnung selbst geändert (dann bleibt Ihre Wahl erhalten). Einmal umgestellt, bleibt es dabei; eine Umkehr ist jederzeit über das Drop-Down möglich.

Die Zuordnung ist einstellbar: **Einstellungen → Bereich „Remote-Zugang“ → „Welchen Client öffnen die Remote-Buttons?“** – je Plattform ein Drop-Down (**RDP (mstsc)** / **Turbo VNC** / **RustDesk**). In der Geräteansicht zeigt die **Status-/Plattform-Anzeige** und der Tooltip der Remote-Icons, welches Programm ein Klick öffnet.

**Voraussetzungen für VNC:** Auf dem Zielsystem muss ein VNC-Server laufen (z. B. `x11vnc`, der GNOME-Bildschirmdienst oder der macOS-Fernbildschirm). Die Anwendung startet den installierten **TurboVNC-Client** (`vncviewerw.bat`) und verbindet direkt auf Port **5900** (einstellbar unter **VNC-Port**). Ist kein Client gefunden worden, erscheint ein Hinweis; der Pfad lässt sich im Bereich **Remote-Zugang** manuell setzen.

**Voraussetzungen für RustDesk:** Auf dem Zielsystem muss RustDesk installiert und gestartet sein (macOS: **RustDesk** aus dem Programme-Ordner, Windows: `C:\Program Files\RustDesk\RustDesk.exe`). Die Anwendung ruft den Client mit `rustdesk --connect <Ziel>` auf und verbindet damit im **Direct IP Access** direkt über das LAN – ohne Rendezvous-/Relay-Server. Standardmäßig wird die Geräteadresse mit dem Port **21118** verwendet (einstellbar unter **RustDesk-Port**); wer die Nummer des Zielrechners kennt, kann sie im Geräte-Dialog im Feld **RustDesk-ID** eintragen – dann verbindet die Anwendung über diese ID statt über die IP-Adresse. Der Client-Pfad wird automatisch gefunden und lässt sich über **RustDesk-Client (Pfad)** überschreiben; ist kein RustDesk gefunden worden, erscheint ein Hinweis.

> **Passwort:** Weder TurboVNC noch RustDesk bekommen das Passwort als Befehlszeilenargument – bei RustDesk würde es sonst offen im Prozessverzeichnis stehen. Die Anwendung legt das gespeicherte Passwort deshalb **in die Zwischenablage** und teilt das vorab mit; Sie fügen es im Verbindungsfenster ein. RustDesk merkt sich das Passwort anschließend pro Gegenstelle. Jede gestartete Sitzung wird im Protokoll als `VNC` bzw. `RUSTDESK` vermerkt.

### Remote Desktop starten
1. Öffnen Sie die Seitenleiste **Geräte** und wählen Sie die Geräte-Kachel.
2. Klicken Sie auf eines der Remote-Desktop-Symbole der Kachel:
   - **Vollbild** – öffnet die Sitzung im Vollbild
   - **Fenster** – öffnet die Sitzung in einem Fenster mit der konfigurierten Auflösung
3. Die Windows-Remotedesktopverbindung (`mstsc`) startet und verbindet sich mit dem Gerät.

> **Voraussetzung:** Auf dem Zielsystem muss **Remotedesktop** aktiviert sein (Systemeigenschaften → Remotefunktionen → „Remotedesktopverbindungen zulassen“). Das Gerät muss eine **IP-Adresse oder einen Hostnamen** besitzen; Benutzername und Passwort sind optional – ohne Passwort fragt `mstsc` beim Verbinden danach.

> **Linux-/xrdp-Gegenstellen:** Manche xrdp-Konfigurationen (typisch für Ubuntu) trennen Verbindungen auf die rohe IPv4-Adresse sofort wieder. Tragen Sie in diesem Fall den **Hostnamen** des Rechners (z. B. `ubuntu-mercury`) im Feld *IP-Adresse / Hostname* ein – die Anwendung verbindet Remote Desktop dann über den Namen.

> **Passwort-Anmeldung:** Aktuelle Windows-Versionen (10/11) übernehmen das Passwort aus Sicherheitsgründen nicht mehr aus der `.rdp`-Datei. Die Anwendung legt die Anmeldedaten daher beim Start einer Remote-Desktop-Sitzung automatisch über `cmdkey` im **Windows-Anmeldeinformations-Manager** ab – zwingend mit dem Ziel-Präfix `TERMSRV/`, da `mstsc` sonst keinen Eintrag findet (`/generic:TERMSRV/<IP> /user:<Benutzer> /pass:<Passwort>`). `mstsc` liest diesen Eintrag beim Verbinden aus – Sie müssen das Passwort dann nicht neu eingeben. Ist die Registrierung nicht möglich, fragt `mstsc` wie bisher nach dem Passwort.

> **Linux-/xrdp-Gegenstellen:** Gegenüber Windows-Hosts, die ohne passenden Anmelde-Eintrag einfach noch einmal nachfragen, bricht `xrdp` (Ubuntu) eine Verbindung ohne Passwort sofort ab – das `mstsc`-Fenster öffnet und schließt sich in diesem Fall innerhalb einer Sekunde. Stellen Sie daher sicher, dass Benutzername **und** Passwort am Gerät hinterlegt sind. Zusätzlich setzt die Anwendung `authentication level:i:0`, damit bei selbstsignierten Server-Zertifikaten (bei xrdp üblich) nicht bei jeder Verbindung die Sicherheitswarnung erscheint, sowie `use redirection server name:i:1`, damit der Client nach einem RDP-Redirection-Hop die verbundene Adresse als Server-Identität behält – was xrdp-Server zwingend erwarten.

> **Automatischer 2. Versuch ohne Passwort:** Wird ein gespeichertes Passwort verwendet und schließt sich `mstsc` innerhalb von 10 Sekunden wieder (schwarzes Bild, Fenster verschwindet – das typische Antwortverhalten von xrdp/Ubuntu auf ein falsches Passwort), fragt die Anwendung nach, ob **ohne das gespeicherte Passwort** neu verbunden werden soll. Bestätigen Sie die Rückfrage, entfernt die Anwendung den Eintrag `TERMSRV/<Host>` aus dem Windows-Anmeldeinformations-Manager und startet `mstsc` erneut – mit vor ausgefülltem Benutzernamen, sodass Sie das Passwort direkt im Remotedesktop-Fenster eingeben können. Das im Geräteeintrag gespeicherte Passwort bleibt dabei unverändert; im Protokoll wird der Vorfall als Warnung (`RDP`) festgehalten. Verbindungen, die länger als 10 Sekunden bestehen, sowie Verbindungen ganz ohne gespeichertes Passwort lösen keine Rückfrage aus.

### Auflösung für das Fenster einstellen
1. Seitenleiste **Einstellungen**, Bereich **Remote-Zugang**.
2. Wählen Sie im Drop-Down **Auflösung** die gewünschte Fensterauflösung (z. B. `1920 × 1080`) oder **Optimiert (Bildschirmgröße)**.
3. Klicken Sie auf **Speichern**.

> Die Auflösung gilt nur für die **RDP-Fenstersitzung**. VNC-Sitzungen starten immer Vollbild; das Fenster-Icon öffnet den Viewer ebenfalls ohne eigene Größenangabe. RustDesk kennt keine Auflösung auf der Befehlszeile – der Client merkt sich die Anzeige pro Gegenstelle.

> **Hinweis:** Die Anmeldedaten werden in einer temporären `.rdp`-Datei abgelegt, die wenige Sekunden nach dem Start automatisch gelöscht wird, damit das Passwort nicht auf der Festplatte verbleibt.

### Aufbau des Einstellungs-Bildschirms
Der Bildschirm **Einstellungen** (Seitenleiste → ⚙ **Einstellungen**) gliedert sich in vier Bereiche:

| Bereich | Inhalt |
|---------|--------|
| **Netzwerk** | Broadcast-IP, Broadcast-Port |
| **Darstellung** | Sprache, Farbschema (hell/dunkel/auto) |
| **Remote-Zugang** | **Auflösung** (RDP-Fenster), **VNC-Client (Pfad)**, **VNC-Port**, **RustDesk-Client (Pfad)**, **RustDesk-Port**, **Client je Plattform** (Windows/macOS/Linux → RDP, Turbo VNC oder RustDesk) |
| **Sonstiges** | Standard-Herunterfahrmethode, max. Protokolleinträge, **Automatisch nach Updates suchen** + Intervall, **Im Iconbereich bleiben beim Schließen**, mehrere Instanzen, Berechtigung in öffentlichen Netzwerken, Host Service (macOS) |

> Die Einstellungen zum Remote-Zugang liegen gesammelt in einem Bereich: die RDP-Auflösung (früher eine eigene Gruppe „Remote-Desktop“ im Einstellungs-Dialog) zusammen mit VNC-Client, VNC-Port, RustDesk-Client, RustDesk-Port und der Client-Zuordnung.

---

## Geräte-Dashboard (Performance & Batches)

Das **Geräte-Dashboard** zeigt für ein einzelnes Gerät live **CPU-Auslastung**, **RAM-Nutzung**, **GPU-Auslastung** und **VRAM-Nutzung** – zusätzlich können auf dem Zielsystem **Batch-Skripte** ausgeführt werden. Das Dashboard ist ein eigener Bildschirm innerhalb der modernen Oberfläche (kein eigener Menüpunkt).

### Dashboard öffnen
- **Kachelansicht:** klicken Sie auf der Gerätekarte auf das **📊**-Symbol (neben 🖥️ und 🪟).
- **Listenansicht:** klicken Sie in der Zeile rechts auf das **📊**-Symbol.
- **Kontextmenü (Rechtsklick auf das Gerät):** **Dashboard öffnen**.

Mit **← Zurück** (links oben) kehren Sie zur Geräteansicht zurück.

### Live-Metriken
Vier Karten zeigen jeweils einen Ring-Gauge mit Prozentwert, eine Detailzeile (z. B. `12,0 / 32,0 GB` oder die GPU-Bezeichnung) und einen kleinen **Verlaufs-Sparkline** der letzten Messungen. Oberhalb der Karten stehen Hostname, IP/MAC, Online-Status und die **Uptime**.

Das Dashboard aktualisiert die Werte automatisch im gewählten **Intervall** (Drop-down rechts oben: 2 / 3 / 5 / 10 Sekunden; Standard 3 s). Im Hintergrund wird jeweils nur eine Messung gleichzeitig ausgeführt; ist das Gerät nicht erreichbar, wechselt das Abzeichen auf **Offline** und die Fehlerursache erscheint unter der Konsole.

**Voraussetzungen am Zielsystem:**
1. Aktualisierter **WOL Host Service** (Protokollversion 3 – enthalten ab dieser Version; ältere Dienste melden *„Host service too old for the dashboard“*).
2. Im Dashboard ist das Kontrollkästchen **Batch-Ausführung auf diesem Gerät erlauben** aktiviert (siehe unten) – es wird nur einmal pro Gerät gesetzt.
3. Für **GPU/VRAM**: NVIDIA-Grafikkarte mit aktuellem Treiber (`nvidia-smi` im Systempfad). Ohne NVIDIA-GPU stehen die beiden Karten auf **k/A**.

> Die Messwerte werden mit den Anmeldedaten des Geräts abgefragt (wie beim Remote Shutdown). Ohne gültige Benutzerdaten im Geräteeintrag liefert das Dashboard keine Werte.

### Beobachtete Prozesse (Service-Status)

Das Dashboard kann **benannte Prozesse auf dem Zielsystem beobachten** – z. B. einen lokalen llama.cpp-Server. Pro Gerät sind bis zu **8 Prozesse** konfigurierbar:

1. Öffnen Sie den **Geräte-Dialog** (Bearbeiten-Symbol bzw. Rechtsklick → *Bearbeiten*).
2. Tragen Sie das Feld **Beobachtete Prozesse** ein – kommagetrennt, z. B. `llama-server.exe, ollama.exe`.
3. Mit einem **Port-Suffix** (`llama-server.exe:8080`) prüfen Sie zusätzlich, ob die API des Prozesses antwortet.

Im Dashboard erscheint daraufhin:

- Ein **Status-Chip** pro Prozess im Kopfbereich: **grün** (läuft, API-Port erreichbar bzw. kein Port geprüft), **gelb** (*startet…* – Prozess läuft, Port noch geschlossen) oder **grau** (läuft nicht). Ist das Gerät offline oder der Host Service zu alt (vor Protokoll v3), werden die Chips ausgeblendet.
- Ein **Service-Panel** mit **PID** und API-Status – **Laufzeit**, **Prozess-RAM** und **Prozess-CPU** stehen (wie bisher) im **Tooltip des Status-Chips**, nicht mehr als Spalten im Panel; bei llama.cpp-Prozessen zusätzlich das **geladene Modell** (aus der Kommandozeile erkannt, 🦙-Symbol).
- **Token-Ermittlung:** Pro geladenem Modell erscheint eine eigene Zeile (🧠) mit dem **Durchsatz** (*Eingabe-Tokens x t/s – Ausgabe-Tokens y t/s*) und der kumulierten **Gesamt-Tokens**-Anzahl. llama.cpp muss dafür mit dem Parameter **`--metrics`** gestartet werden – dieser aktiviert den Prometheus-Endpunkt `/metrics`, aus dem die Werte gelesen werden. Ohne `--metrics` (oder ohne Port-Suffix am Prozesseintrag) bleibt die Token-Zeile unverändert bzw. ohne Zahlenwerte. Ruht der Server, wird der zuletzt gemessene Durchsatz weiter angezeigt (kein Absturz auf 0). Bei llama.cpp sind das **Durchschnittswerte über das Messfenster** (der Server berichtet Tokens erst beim Abschluss eines Requests, und jeder Abruf setzt sein Messfenster zurück) – der Host leitet sie aus den kumulierten Zählern `prompt_tokens_total`/`prompt_seconds_total` bzw. `tokens_predicted_total`/`tokens_predicted_seconds_total` ab, deshalb weichen sie von den Momentwerten anderer Server ab; ist nur eine der beiden Seiten messbar, wird nur diese angezeigt. Der Tooltip der API-Zeile listet die antwortenden Endpunkte; beantwortet ein llama.cpp-Server `/metrics` nicht, weist der Tooltip zusätzlich auf den fehlenden Parameter **`--metrics`** hin.
- **Entladene Modelle:** Listet der Server unter `/v1/models` auch Modelle, die er **nicht** geladen hat (llama-swap, Strata, llama.cpp-Router), bleiben sie in der Anzeige – im Service-Panel als eigene Zeile (🧠) und im Status-Chip, jeweils mit gedimmtem, kursivem Zusatz **„(entladen)"** und ohne Token-Werte. Ein gerade entladenes Modell verschwindet also nicht mehr aus dem Dashboard, solange der API-Port aktiv ist. Der Host Service meldet das ab **Protokoll v11** im Feld `model_states` (`loaded`/`sleeping`/`unloaded`); ältere Dienste melden weiterhin nur die geladenen Modelle.
- Ein **⚡ Inferenz aktiv**-Abzeichen, wenn ein bereiter Service mit dauerhaft hoher GPU-Auslastung (≥ 60 %) zusammenfällt.

> **Hinweis:** Die Prozess-Beobachtung erfordert den **WOL Host Service ab Protokollversion 3** auf dem Zielsystem. Ältere Dienste ignorieren die Anfrage einfach – es erscheint kein Fehler, das Panel wird nur nicht angezeigt. Die **Token-Ermittlung** (Durchsatz und Gesamt-Tokens) ist zusätzlich ab **Protokollversion 5** verfügbar und setzt voraus, dass `llama-server` mit **`--metrics`** läuft.

### API-Key (Dashboard)

Ihr Inferenz-Server läuft **mit API-Key** (llama.cpp `--api-key`, Strata `API_KEY`)? Dann beantwortet die API **jede** Anfrage ohne Schlüssel mit **401** – auch `/metrics`. Der Host Service kann die Aktivität nicht messen, und der Blitz bleibt **bernsteinfarben durchgestrichen**, obwohl längst inference läuft.

Tragen Sie den Schlüssel im **Geräte-Dialog** im Feld **API-Key (Dashboard):** ein (direkt unter *Überwachte Prozesse (Dashboard)*):

- Gespeichert wird er **verschlüsselt** in `config.json` (wie das Kennwort); in exportierten Geräte-Dateien steht er mit dem Marker `enc:`.
- Sobald Sie einen Schlüssel **neu eingetragen oder geändert** haben, fragt die App nach dem Speichern, ob der Schlüssel **an alle anderen Geräte** übertragen werden soll – ein zentral verteilter Key ist damit mit einem Klick gesetzt. Speichern Sie ein Gerät ohne Änderung am Feld, fragt sie nicht. Anders als beim Kennwort ist diese Frage **nicht** an denselben Benutzernamen gebunden, denn der Key gehört zum Inferenz-Server, nicht zum Login.
- Erlaubt sind bis zu **128 Zeichen** aus dem druckbaren ASCII-Bereich. Der Host Service sendet den Wert als `Authorization: Bearer <key>` bei seinen Loopback-Abfragen (`/v1/models`, `/health`, `/props`, `/metrics`).
- Das Feld hat **nichts** mit der Anmeldung zu tun: Der Host Service selbst meldet sich weiterhin mit Benutzername und Kennwort des Geräts an.

> **Voraussetzung:** **WOL Host Service ab Protokollversion 10** auf dem Zielsystem (Windows · Ubuntu · macOS). Ältere Dienste ignorieren das Feld – der Blitz bleibt bernsteinfarben und der Tooltip weist auf das veraltete Protokoll hin. Prüfen Sie die Version auf dem Zielsystem mit:
> ```
> "C:\Program Files\WakeOnLAN\WOL Host Service\WOL Host Service.exe" --status
> ```
> Die Antwort endet auf `(protocol v10)`. Erscheint dieser Zusatz **nicht**, ist ein älterer Dienst installiert – neu bauen und mit `--install` aktualisieren (Ubuntu/macOS: `wol_host_service_linux.py --status`).

### Der durchgestrichene Blitz

Der Blitz in der Geräte-Kachel ist **bernsteinfarben durchgestrichen**, wenn der überwachte Inferenz-Server zwar läuft (API-Port offen, `/v1/models` antwortet), der Host Service seine **Aktivität aber nicht messen** kann. Fünf Ursachen sind möglich:

1. Der Server hat **keinen `/metrics`-Endpunkt** – dann ist die Aktivität prinzipiell nicht messbar.
2. Der Server verlangt einen **API-Key**, der nicht im Geräte-Dialog steht (siehe oben).
3. `/metrics` **antwortet zu langsam**. Der Endpunkt wird serverseitig aufgebaut (GPU-Abfragen, Systemstatistik); ältere Host Services gaben nach **0,6 s** auf, obwohl der Server kurz danach korrekt geantwortet hätte. Ab dem aktuellen Dienst wartet die `/metrics`-Abfrage **2 s** (`WATCH_METRICS_TIMEOUT_S`), die günstigen Abfragen (`/v1/models`, `/health`, `/props`) bleiben bei 0,6 s.
4. `/metrics` antwortet, aber unter **Metrik-Namen, die der Dienst nicht kannte**. Gelesen werden die llama.cpp-Namen (`llamacpp:requests_processing` / `llamacpp:requests_deferred`) und seit dem aktuellen Dienst zusätzlich die **vLLM-Namen** (`vllm:num_requests_running` / `vllm:num_requests_waiting`). Das ist wichtig, weil viele Server den Format **aushandeln**: Strata liefert auf `Accept: application/json` seinen JSON-Body, auf `Accept: text/plain` dagegen Prometheus-Text mit `vllm:`- und `strata:`-Zeilen.
5. Der Server betreut **mehrere Modelle** (llama-swap, ein llama.cpp-Model-Router, Strata mit mehreren Modellen). Dann gibt es **keine** Metrik für den ganzen Server: `http://RECHNER:PORT/metrics` antwortet mit **400** und der Meldung `model name is missing from the request`, weil die Zahlen **pro Modell** geführt werden. Ältere Host Services hatten danach aufgegeben — der Blitz blieb durchgestrichen, obwohl inference lief. Der aktuelle Dienst liest die Aktivität in diesem Fall aus demselben Body, den er für die tokens/s ohnehin holt (`/metrics?model=<Modellname>`) und addiert sie über alle **geladenen** Modelle des Ports: ein beschäftigtes Modell zwischen ruhenden reicht für den orangenen Blitz. Entladene Modelle werden **nicht** abgefragt — bei llama-swap würde so eine Anfrage das Modell **laden** und damit den laufenden Betrieb stören. Antwortet nicht jedes geladene Modell des Ports, gilt die Addition nur bei einem Wert über 0 (mindestens ein Modell arbeitet nachweislich); eine Null wäre eine Aussage über ein Modell, das nie gelesen wurde — dann bleibt der Blitz solange durchgestrichen, bis alle erreichbaren Modelle geantwortet haben.

Prüfen Sie Latenz und Antwort auf dem Zielsystem:

```
curl.exe -s -o NUL -w "%{http_code} in %{time_total}s`n" http://127.0.0.1:PORT/metrics
curl.exe -s -H "Accept: text/plain" http://127.0.0.1:PORT/metrics | Select-String "requests_running|requests_processing"
```

Liegt die Zeit über 0,6 s, hilft ein aktualisierter Host Service (`--install`). Findet der zweite Befehl keine Zeile, exportiert der Server keine Aktivitäts-Metrik — bei **400** in der ersten Zeile ist die Ursache Nummer 5: dann gehört die Abfrage mit Modellnamen gestellt, und nur **geladene** Modelle sind erlaubt (sie stehen in `http://127.0.0.1:PORT/v1/models` unter `status.value = loaded` bzw. `sleeping`):

```
curl.exe -s "http://127.0.0.1:PORT/v1/models" | Select-String -Pattern '"id"|"value"'
curl.exe -s -H "Accept: text/plain" "http://127.0.0.1:PORT/metrics?model=MODELLNAME" | Select-String "requests_processing"
```

Ob die Abfrage grundsätzlich klappt, sehen Sie im Dashboard am Tooltip der API-Zeile: dort listet die App die Endpunkte auf, die geantwortet haben – fehlt **`metrics`**, während `models` genannt wird, scheitert genau diese Abfrage. (Bei einem Mehr-Modell-Server meldet der aktuelle Dienst `metrics`, sobald die Modell-Form geantwortet hat.)

### Batches erstellen und ausführen
Im unteren Bereich verwalten Sie eine **Batch-Bibliothek pro Gerät**:

1. **Neu** – legt einen leeren Batch an.
2. **Name**, **Skript** (beliebiger `cmd`-Batchtext, bis 32.000 Zeichen) und **Timeout** (5–3600 s, Standard 120 s) im Editor ausfüllen – Änderungen werden mit **Speichern** dauerhaft im Geräteeintrag gesichert.
3. **Duplizieren** / **Löschen** – Batch vervielfältigen oder entfernen (mit Rückfrage).
4. **▶ am rechten Rand der Batch-Zeile** – führt genau diesen Batch direkt aus, ohne Umweg über den Editor. Die Zeile wird dabei ausgewählt, sodass Editor und Konsole denselben Batch zeigen. Ist die Ausführung nicht möglich (Freischaltung aus, kein Anmeldedaten, Zielsystem offline), bleibt das Symbol abgedunkelt und die Statuszeile nennt den Grund.
5. **Ausführen** – sendet das Skript des geöffneten Batches an das Zielsystem; **stdout/stderr**, **Exit-Code** und **Laufzeit** erscheinen in der **Konsole** darunter. Sehr lange Ausgaben werden gekürzt und mit *[… gekürzt …]* markiert. Mit **Stop** brechen Sie die laufende Ausführung ab.
6. **Rückfrage vor jedem Lauf:** sowohl **▶** als auch **Ausführen** öffnen zuerst das Bestätigungsfenster *„Batch ausführen?"* mit dem Namen des Batches und dem Zielgerät. **Ja** startet den Lauf, **Nein** verwirft ihn. Diese Rückfrage gibt es genauso in der iOS-, der Android- und der Apple-Watch-App.

**Sicherheit – doppelte Freischaltung:** Batch-Skripte laufen auf dem Zielsystem mit den Rechten des Host Service (**SYSTEM**!). Deshalb ist die Ausführung **zweifelt abgesichert**:
- **Clientseitig:** das Kontrollkästchen **Batch-Ausführung auf diesem Gerät erlauben** im Dashboard (pro Gerät gespeichert).
- **Zielsystemseitig:** der Host Service ist standardmäßig gesperrt. Ein Administrator muss es einmalig pro Rechner aktivieren:
  ```
  "C:\Program Files\WakeOnLAN\WOL Host Service\WOL Host Service.exe" --enable-batch
  ```
  Rückgängig mit `--disable-batch`. Die Einstellung wird in `%ProgramData%\WakeOnLAN\WOL Host Service\service.json` gespeichert und bei jeder Anfrage neu gelesen. Ohne diese Freigabe antwortet der Dienst mit *„Batch execution is disabled on this host“*.

> **Warnung:** Aktivieren Sie `--enable-batch` nur auf Rechnern, denen Sie vertrauen, und verwenden Sie ausschließlich starke Kennwörter – jeder mit gültigen Anmeldedaten kann dann Befehle mit SYSTEM-Rechten ausführen.

---

## Zeitpläne erstellen

1. Seitenleiste: **Zeitplan**
2. Klicken Sie auf **+ Zeitplan erstellen**.
3. Konfigurieren Sie:
   - **Gerät:** Wählen Sie das Zielgerät
   - **Stunde & Minute:** Wann soll das Gerät geweckt werden?
   - **Tage:** An welchen Wochentagen? (Mo–So)
   - **Aktiviert:** Haken setzen, um den Zeitplan zu aktivieren
4. Klicken Sie auf **Speichern**.

> Der Zeitplan-Checker läuft im Hintergrund und löst Wake-on-LAN-Signale automatisch aus.

> **Tipp:** Über dem Suchfeld des Bildschirms **Zeitplan** können Sie die Liste **live filtern** – nach Gerätename, Zeit (HH:MM), Aktion, Wochentagen oder Aktiviert-Zustand.

---

## Netzwerkeinstellungen

1. Seitenleiste: **Einstellungen**, Bereich *Netzwerk*
2. Konfigurieren Sie:
   - **Broadcast-IP:** Standard `255.255.255.255` (für lokales Netzwerk)
   - **Broadcast-Port:** Standard `7` (oder `9`)
3. Klicken Sie auf **Speichern**.

> Ändern Sie die Broadcast-IP nur, wenn Sie ein spezifisches Subnetz ansprechen müssen (z. B. `192.168.2.255`).

> **Netzwerkscanner:** Der Scanner entdeckt Geräte im lokalen Netzwerk. Er durchsucht immer das **komplette Subnetz** des gewählten Adapters – die Netzliste zeigt deshalb die Netzadresse (z. B. `192.168.2.0/24`) und nicht die Adapteradresse (z. B. `192.168.2.130`); gescannt werden alle Host-Adressen dieses Netzes (bei `/24` also `192.168.2.1` … `192.168.2.254`). Über dem Suchfeld der Ergebnis-Tabelle können Sie die Liste **live filtern** – nach Hostname, IPv4, IPv6, MAC-Adresse oder Plattform. Die Spalte **Plattform** zeigt das erkannte Betriebssystem (**Windows**, **macOS** oder **Linux**): Geräte mit installiertem Host Service melden es direkt (Protokoll v8, ohne Anmeldung); bei allen anderen Geräten schätzt der Scanner es anhand der Ping-TTL (128 → Windows, 64 → Linux/macOS), eines offenen SMB-Ports (445), von `.local`-Namen (Bonjour) und der MAC-Herstellerbereiche. Geschätzte Werte sind mit `~` markiert; die Checkbox **Plattform erkennen** schaltet die Zusatzuntersuchung ab. Beim Hinzufügen eines Geräts werden die Plattform als `"os"` und die Sicherheit der Schätzung als `"os_confidence"` im Gerät gespeichert.

---

## Protokoll anzeigen

1. Seitenleiste: **Protokolle**
2. Das Protokoll zeigt alle Aktionen mit Zeitstempel:
   - Wake-on-LAN-Sendungen (erfolgreich/fehlerhaft)
   - Automatische Zeitplan-Auslösungen
   - Fehlermeldungen
3. Klicken Sie auf **Protokoll löschen**, um den Verlauf zu leeren.

---

## Passwort-Verschlüsselung

Der **Wake-on-LAN Manager** schützt alle gespeicherten Passwörter durch eine starke Verschlüsselung, um die Sicherheit Ihrer Anmeldedaten zu gewährleisten. Diese Funktion ist besonders wichtig, wenn Sie die **Shutdown-Funktion mit Benutzername und Passwort** nutzen.

---

### Wie funktioniert die Verschlüsselung?

Die Passwort-Verschlüsselung basiert auf einer Kombination aus **AES-256-GCM** und **Windows DPAPI** (Data Protection API):

1. **AES-256-GCM-Verschlüsselung:**
   - Passwörter werden mit dem **AES-256-GCM-Algorithmus** verschlüsselt, einem der sicherten Verschlüsselungsstandards.
   - Dieser Algorithmus bietet **Authentizität** (Datenintegrität) und **Vertraulichkeit** (Geheimhaltung).

2. **Schlüsselverwaltung mit Windows DPAPI:**
   - Der **Verschlüsselungsschlüssel** selbst wird nicht in der Konfigurationsdatei gespeichert, sondern über die **Windows Data Protection API (DPAPI)** geschützt.
   - DPAPI bindet den Schlüssel an den aktuellen **Windows-Benutzer** und das **System**, auf dem die Verschlüsselung stattfindet.
   - Dadurch können **nur der aktuelle Benutzer auf demselben System** die Passwörter entschlüsseln.

3. **Sicherer Speicherort:**
   - Verschlüsselte Passwörter werden in der Datei `config.json` im Ordner `%USERPROFILE%\.wol_app\` gespeichert.
   - Selbst wenn die Datei kopiert oder gestohlen wird, sind die Passwörter **nicht lesbar**, da der Schlüssel fehlt.

---

### Sicherheit und Nutzung

#### Vorteile der Verschlüsselung
✅ **Kein Klartext:** Passwörter werden **nie** im Klartext in Dateien oder der Registry gespeichert.
✅ **Systemspezifisch:** Passwörter sind nur auf dem System lesbar, auf dem sie verschlüsselt wurden.
✅ **Benutzerspezifisch:** Jeder Windows-Benutzer hat seinen eigenen Verschlüsselungsschlüssel. Passwörter eines Benutzers sind für andere Benutzer **nicht zugänglich**.<|reserved_token_163700|>
✅ **Export/Import:** Auch beim Exportieren oder Importieren von Geräten bleiben die Passwörter verschlüsselt und werden automatisch entschlüsselt, wenn sie auf demselben System importiert werden. Beim Überschreiben bestehender Einträge werden Passwort und API-Key aus der Datei **nie** übernommen – bestehende Geräte behalten immer ihre eigenen Werte; Passwort und API-Key setzt die Datei nur bei völlig neuen Einträgen.

#### Wichtige Hinweise
⚠ **Systemwechsel:**
   - Wenn Sie die Konfigurationsdatei (`config.json`) auf ein **anderes System** kopieren, können die Passwörter **nicht entschlüsselt** werden, da der DPAPI-Schlüssel systemspezifisch ist.
   - In diesem Fall müssen Sie die Passwörter manuell erneut eingeben.

⚠ **Benutzerwechsel:**
   - Falls ein anderer Windows-Benutzer auf demselben System die Anwendung nutzt, kann dieser die Passwörter **nicht entschlüsseln**, da sie an Ihren Benutzerkonten gebunden sind.

⚠ **Sicherheitskopie:**
   - Erstellen Sie regelmäßig **Sicherheitskopien** Ihrer Geräteeinstellungen (über **Verwalten → Exportieren**).
   - Beachten Sie, dass die exportierten Passwörter **nur auf demselben System und Benutzer** entschlüsselt werden können.

---

### Technische Details
| Komponente | Beschreibung |
|------------|-------------|
| **Algorithmus** | AES-256-GCM (256-Bit-Schlüssel, Galois/Counter Mode) |
| **Schlüsselverwaltung** | Windows DPAPI (Data Protection API) |
| **Speicherort** | `%USERPROFILE%\.wol_app\config.json` |
| **Kompatibilität** | Windows 10/11 (64-Bit) |
| **Performance** | Verschlüsselung/Entschlüsselung erfolgt in Echtzeit und ist nicht spürbar.

---

### Häufige Fragen zur Verschlüsselung

#### Werden meine Passwörter beim Speichern verschlüsselt?
Ja, **sofort nach dem Speichern** eines Geräts mit Passwort wird dieses verschlüsselt. Sie sehen das Passwort policier in der Geräteverwaltung, aber in der Datei `config.json` ist es verschlüsselt.

#### Kann ich die verschlüsselten Passwörter manuell entschlüsseln?
Nein. Die Entschlüsselung erfolgt automatisch durch die Anwendung und ist **nicht manuell möglich**, um die Sicherheit zu gewährleisten.

#### Was passiert, wenn ich Windows neu installiere?
Bei einer Neuinstallation von Windows geht der DPAPI-Schlüssel verloren. In diesem Fall müssen Sie die Passwörter **manuell erneut eingeben**, sobald Sie die Anwendung wieder verwenden.

#### Funktioniert die Verschlüsselung auch auf älteren Windows-Versionen?
Die Verschlüsselung ist für **Windows 10 und 11** optimiert. Ältere Versionen werden nicht unterstützt.

---

## Tastenkürzel

| Taste | Aktion |
|-------|--------|
| `Strg+B` | Seitenleiste ein-/ausklappen |

---

## Häufige Fragen

### Warum wird mein Gerät nicht geweckt?
- Wake-on-LAN ist im BIOS/UEFI deaktiviert → Aktivieren Sie "Wake-on-LAN" oder "PME Event Wake".
- Die MAC-Adresse ist falsch → Prüfen Sie die Adresse im Zielsystem (`ipconfig /all` unter Windows).
- Firewall blockiert UDP-Pakete → Erlauben Sie UDP-Port 7/9.

### Warum zeigt der Status "Unbekannt" an?
- Keine IP-Adresse wurde für das Gerät konfiguriert. Fügen Sie die IP in den Geräteeinstellungen hinzu.

### Wo werden die Einstellungen gespeichert?
- Alle Daten werden in `%USERPROFILE%\.wol_app\` gespeichert.

---

## Systemanforderungen

| Komponente | Anforderung |
|------------|-------------|
| Betriebssystem | Windows 10/11 (64-Bit) |
| Python | 3.10+ (nur für Quellcode-Variante) |
| Netzwerk | Lokales Netzwerk (LAN), UDP-Port 7 oder 9 offen |
| BIOS/UEFI | Wake-on-LAN aktiviert auf den Zielsystemen |

---

*Version 2.7.4 | Wake-on-LAN Manager*
