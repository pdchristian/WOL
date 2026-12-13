; ============================================================================
; Wake-on-LAN Manager - Inno Setup script
;
; This is the user-facing GUI installer. It replaces the old terminal-based
; PyInstaller installer (installer.py with console=True).
;
; Division of labor (wrapper approach):
;   - Inno Setup handles: GUI/wizard (including the reinstall config page:
;     keep data / import a devices.json / start fresh), file copying,
;     Start Menu + Desktop shortcuts, registry (Add/Remove Programs),
;     launching the app, and removing everything it installed on uninstall.
;   - The Python helpers (installer.exe / uninstall.exe) are invoked as
;     custom actions via Exec for what Inno cannot do well:
;       * WOL Host Service SCM registration/removal + firewall rule
;       * .wol_app permission fixes (takeown/icacls)
;       * user-data handling (secure wipe vs. keep)
;       * reinstall cleanup (old install, taskkill, orphaned registry keys)
;
; Build: iscc /DAppVersion=<version> setup.iss   (see build.ps1)
; ============================================================================

#ifndef AppVersion
  #define AppVersion "2.7.4"
#endif

; Build number = git commit count (see write_build_info.py / build.ps1 passes
; /DAppBuild= and /DBuildSuffix=). It identifies the source the installer was
; built from and is identical on Windows, macOS, Ubuntu, Android and iOS for the
; same commit. Deliberately NOT part of AppVersion: the uninstall registry and
; every version comparison keep the plain release number X.Y.Z.
#ifndef AppBuild
  #define AppBuild "0"
#endif
#ifndef BuildSuffix
  #define BuildSuffix ""
#endif

; Single source for the product name: [Setup] entries and the wizard title bar
; both build on this, so a rename cannot silently split them.
#ifndef AppName
  #define AppName "Wake-on-LAN Manager"
#endif

; UI test build: run iscc /DTestBuild=1 to get an unelevated copy under a
; separate file name (never ship/patch this one - it is for page layout
; screenshots only; remove it with Stop-Process, no install state is touched).
#ifdef TestBuild
  #define PrivLevel "lowest"
  #define MutexName "WakeOnLANManagerSetupMutexTEST"
#else
  #define PrivLevel "admin"
  #define MutexName "WakeOnLANManagerSetupMutex"
#endif

; Artefact name: build.ps1 passes /DOutBase including version+build, so the five
; platform builds can never be mixed up. Compiled without that switch the file
; name stays as it always was.
#ifndef OutBase
  #ifdef TestBuild
    #define OutBase "Wake-on-LAN Manager WinInstaller TEST"
  #else
    #define OutBase "Wake-on-LAN Manager WinInstaller"
  #endif
#endif

[Setup]
; A stable AppId is required so Inno recognizes previous installs (reinstall).
AppId={{A7F3C21D-9B6E-4A7F-8C2D-1E5F6A7B8C9D}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}{#BuildSuffix}
AppPublisher=Wake-on-LAN
AppPublisherURL=
AppSupportURL=
AppUpdatesURL=
; Explorer shows the build in the file version: 2.7.4.<build> (Inno requires up
; to four numeric segments here, and VersionInfoProductVersion the same — so the
; readable "2.7.4-<build>" lives in AppVerName, the wizard title and the file name.
VersionInfoVersion={#AppVersion}.{#AppBuild}
VersionInfoProductName=Wake-on-LAN Manager
DefaultDirName={autopf}\WakeOnLAN
DefaultGroupName=Wake-on-LAN Manager
UninstallDisplayName=Wake-on-LAN Manager
UninstallDisplayIcon={app}\icon.ico
; Install for all users with elevation (matches the old installer).
PrivilegesRequired={#PrivLevel}
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist
OutputBaseFilename={#OutBase}
; Same icon as uninstall.exe: plain app icon. The admin shield is added by
; Windows automatically because the manifest (patched by
; patch_setup_manifest.ps1) declares requireAdministrator.
SetupIconFile=icon.ico
SetupMutex={#MutexName}
WizardStyle=modern
; Four-language wizard: always show the language picker. The preselected
; entry follows the OS UI language; if it does not match a bundled language,
; the FIRST listed language (Deutsch) is used as default.
ShowLanguageDialog=yes
Compression=lzma2/max
SolidCompression=yes
; Don't let Inno warn about the large host-service payload.
DisableWelcomePage=no

; Deutsch listed FIRST = installer default when the OS language does not
; match one of the bundled languages.
[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[CustomMessages]
en.task_desktopicon=Create a &desktop icon
en.task_group_icons=Additional icons:
en.task_service_onedir=Install WOL Host Service as a &folder (recommended)
en.task_service_onefile=Install WOL Host Service as a s&ingle file
en.task_service_none=Do &not install WOL Host Service
en.task_group_service=WOL Host Service (lets other PCs shut down this one remotely):
en.cfg_page_title=Configuration
en.cfg_page_desc=An existing installation of Wake-on-LAN Manager was found. Please choose what should happen to the device entries and settings.
en.cfg_keep=Keep existing device entries and settings
en.cfg_keep_desc=The configuration of the current installation (~\.wol_app) remains unchanged.
en.cfg_import=Use a configuration file
en.cfg_import_desc=Import a devices.json (e.g. an app export) into the device list; existing entries keep their password and API key.
en.cfg_fresh=Start fresh - remove existing data
en.cfg_fresh_desc=Device entries and settings (~\.wol_app) are deleted; the installation starts empty.
en.cfg_browse=Browse...
en.cfg_browse_title=Select devices.json
en.cfg_filter=devices.json (*.json)|*.json
en.cfg_found_next=A devices.json was found next to Setup and has been preselected.
en.cfg_none_next=No devices.json next to Setup - select a file manually if needed.
en.cfg_err_nofile=Please select a devices.json file (or choose another option).
en.cfg_err_notfound=The selected file does not exist.
en.cfg_err_invalid=The selected file is not a valid devices.json (expected the JSON device export of the app).
en.cfg_err_browse=Could not open the file dialog - please enter the path manually.
en.msg_remove_service=Remove the WOL Host Service (WOLHostService) and its firewall rule?
en.msg_remove_data=Remove device entries and settings (~/_wol_app)?
en.run_launch=Launch Wake-on-LAN Manager
de.task_desktopicon=&Desktop-Verknüpfung erstellen
de.task_group_icons=Zusätzliche Symbole:
de.task_service_onedir=WOL Host Service als &Ordner installieren (empfohlen)
de.task_service_onefile=WOL Host Service als &einzelne Datei installieren
de.task_service_none=WOL Host Service &nicht installieren
de.task_group_service=WOL Host Service (ermöglicht anderen PCs, diesen PC remote herunterzufahren):
de.cfg_page_title=Konfiguration
de.cfg_page_desc=Eine bestehende Installation von Wake-on-LAN Manager wurde gefunden. Bitte wählen Sie, wie mit den Geräten und Einstellungen verfahren werden soll.
de.cfg_keep=Vorhandene Geräte und Einstellungen behalten
de.cfg_keep_desc=Die Konfiguration der aktuellen Installation (~\.wol_app) bleibt unverändert.
de.cfg_import=Config-Datei übernehmen
de.cfg_import_desc=Eine devices.json (z. B. einen Export der App) in die Geräteliste einfügen; bestehende Einträge behalten Passwort und API-Key.
de.cfg_fresh=Neu beginnen - vorhandene Daten entfernen
de.cfg_fresh_desc=Geräte und Einstellungen (~\.wol_app) werden gelöscht; die Installation startet leer.
de.cfg_browse=Durchsuchen...
de.cfg_browse_title=devices.json auswählen
de.cfg_filter=devices.json (*.json)|*.json
de.cfg_found_next=Eine devices.json im Setup-Verzeichnis wurde gefunden und vorausgewählt.
de.cfg_none_next=Keine devices.json im Setup-Verzeichnis - bei Bedarf Datei manuell auswählen.
de.cfg_err_nofile=Bitte eine devices.json auswählen (oder eine andere Option wählen).
de.cfg_err_notfound=Die ausgewählte Datei existiert nicht.
de.cfg_err_invalid=Die ausgewählte Datei ist keine gültige devices.json (erwartet wird der JSON-Geräteexport der App).
de.cfg_err_browse=Dateiauswahl konnte nicht geöffnet werden - bitte Pfad manuell eingeben.
de.msg_remove_service=WOL Host Service (WOLHostService) und seine Firewall-Regel entfernen?
de.msg_remove_data=Geräte und Einstellungen (~/_wol_app) entfernen?
de.run_launch=Wake-on-LAN Manager starten
fr.task_desktopicon=Créer un raccourci sur le &bureau
fr.task_group_icons=Icônes supplémentaires :
fr.task_service_onedir=Installer WOL Host Service sous forme de &dossier (recommandé)
fr.task_service_onefile=Installer WOL Host Service en &un seul fichier
fr.task_service_none=Ne &pas installer le WOL Host Service
fr.task_group_service=WOL Host Service (permet à d'autres PC d'éteindre celui-ci à distance) :
fr.cfg_page_title=Configuration
fr.cfg_page_desc=Une installation existante de Wake-on-LAN Manager a été trouvée. Veuillez choisir le sort des appareils et des paramètres.
fr.cfg_keep=Conserver les appareils et paramètres existants
fr.cfg_keep_desc=La configuration de l'installation actuelle (~\.wol_app) reste inchangée.
fr.cfg_import=Utiliser un fichier de configuration
fr.cfg_import_desc=Fusionner un devices.json (p. ex. un export de l'application) avec la liste d'appareils ; les entrées existantes conservent leur mot de passe et leur clé API.
fr.cfg_fresh=Repartir à zéro - supprimer les données existantes
fr.cfg_fresh_desc=Les appareils et paramètres (~\.wol_app) sont supprimés ; l'installation démarre à vide.
fr.cfg_browse=Parcourir...
fr.cfg_browse_title=Sélectionner devices.json
fr.cfg_filter=devices.json (*.json)|*.json
fr.cfg_found_next=Un fichier devices.json a été trouvé à côté du Setup et présélectionné.
fr.cfg_none_next=Aucun devices.json à côté du Setup - sélectionnez un fichier si besoin.
fr.cfg_err_nofile=Veuillez sélectionner un fichier devices.json (ou choisir une autre option).
fr.cfg_err_notfound=Le fichier sélectionné n'existe pas.
fr.cfg_err_invalid=Le fichier sélectionné n'est pas un devices.json valide (export JSON des appareils de l'application attendu).
fr.cfg_err_browse=Impossible d'ouvrir la boîte de dialogue - veuillez saisir le chemin manuellement.
fr.msg_remove_service=Supprimer le WOL Host Service (WOLHostService) et sa règle de pare-feu ?
fr.msg_remove_data=Supprimer les entrées d'appareils et les paramètres (~/_wol_app) ?
fr.run_launch=Lancer Wake-on-LAN Manager
es.task_desktopicon=Crear un acceso directo en el &escritorio
es.task_group_icons=Iconos adicionales:
es.task_service_onedir=Instalar WOL Host Service como &carpeta (recomendado)
es.task_service_onefile=Instalar WOL Host Service como &un solo archivo
es.task_service_none=&No instalar WOL Host Service
es.task_group_service=WOL Host Service (permite a otros PC apagar este PC a distancia):
es.cfg_page_title=Configuración
es.cfg_page_desc=Se encontró una instalación existente de Wake-on-LAN Manager. Elija qué hacer con los dispositivos y la configuración.
es.cfg_keep=Conservar dispositivos y configuración existentes
es.cfg_keep_desc=La configuración de la instalación actual (~\.wol_app) permanece sin cambios.
es.cfg_import=Usar un archivo de configuración
es.cfg_import_desc=Combinar un devices.json (p. ej. un export de la aplicación) con la lista de dispositivos; las entradas existentes conservan su contraseña y su clave de API.
es.cfg_fresh=Empezar de cero - eliminar los datos existentes
es.cfg_fresh_desc=Los dispositivos y la configuración (~\.wol_app) se eliminan; la instalación empieza vacía.
es.cfg_browse=Examinar...
es.cfg_browse_title=Seleccionar devices.json
es.cfg_filter=devices.json (*.json)|*.json
es.cfg_found_next=Se encontró un devices.json junto al Setup y se ha preseleccionado.
es.cfg_none_next=No hay devices.json junto al Setup - elija un archivo manualmente si es necesario.
es.cfg_err_nofile=Seleccione un archivo devices.json (o elija otra opción).
es.cfg_err_notfound=El archivo seleccionado no existe.
es.cfg_err_invalid=El archivo seleccionado no es un devices.json válido (se espera el export JSON de dispositivos de la aplicación).
es.cfg_err_browse=No se pudo abrir el diálogo de archivo - introduzca la ruta manualmente.
es.msg_remove_service=¿Eliminar el WOL Host Service (WOLHostService) y su regla de firewall?
es.msg_remove_data=¿Eliminar las entradas de dispositivos y la configuración (~/_wol_app)?
es.run_launch=Iniciar Wake-on-LAN Manager

[Tasks]
Name: "desktopicon"; Description: "{cm:task_desktopicon}"; GroupDescription: "{cm:task_group_icons}"; Flags: unchecked
; The three host-service options are mutually exclusive (radio-button
; behaviour): all carry the `exclusive` flag within the same group, so
; checking one auto-unchecks the others. The user may also uncheck all of
; them to skip the host service entirely (the "none" option).
Name: "service_onedir"; Description: "{cm:task_service_onedir}"; GroupDescription: "{cm:task_group_service}"; Flags: exclusive
Name: "service_onefile"; Description: "{cm:task_service_onefile}"; GroupDescription: "{cm:task_group_service}"; Flags: unchecked exclusive
Name: "service_none"; Description: "{cm:task_service_none}"; GroupDescription: "{cm:task_group_service}"; Flags: unchecked exclusive

[Files]
; Main application
Source: "dist\Wake-on-LAN Manager.exe"; DestDir: "{app}"; Flags: ignoreversion
; Documentation + misc
Source: "Bedienungsanleitung.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "Bedienungsanleitung.pdf"; DestDir: "{app}"; Flags: ignoreversion
Source: "Wake-on-LAN.reg"; DestDir: "{app}"; Flags: ignoreversion
Source: "icon.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "icon_modern.ico"; DestDir: "{app}"; Flags: ignoreversion
; Uninstaller helper (kept in the install dir so the uninstall custom
; actions can invoke it).
Source: "dist\uninstall.exe"; DestDir: "{app}"; Flags: ignoreversion
; Installer helper (embedded only, extracted to {tmp} at runtime; NOT copied
; into the install dir).
Source: "dist\installer.exe"; DestDir: "{tmp}"; Flags: dontcopy ignoreversion
; WOL Host Service - onedir variant (exe + _internal folder)
Source: "dist\WOL Host Service\*"; DestDir: "{app}\WOL Host Service"; Flags: ignoreversion recursesubdirs createallsubdirs; Tasks: service_onedir
; WOL Host Service - onefile variant (single exe)
Source: "dist_onefile\WOL Host Service.exe"; DestDir: "{app}"; Flags: ignoreversion; Tasks: service_onefile

[Icons]
; The app shortcut carries the green modern icon: the Windows taskbar groups
; the running window with its shortcut and shows the shortcut's icon, so the
; shortcut must pin icon_modern.ico.
Name: "{group}\Wake-on-LAN Manager"; Filename: "{app}\Wake-on-LAN Manager.exe"; WorkingDir: "{app}"; IconFilename: "{app}\icon_modern.ico"
Name: "{group}\Uninstall Wake-on-LAN Manager"; Filename: "{app}\uninstall.exe"; WorkingDir: "{app}"; IconFilename: "{app}\icon.ico"
Name: "{autodesktop}\Wake-on-LAN Manager"; Filename: "{app}\Wake-on-LAN Manager.exe"; WorkingDir: "{app}"; IconFilename: "{app}\icon_modern.ico"; Tasks: desktopicon

[Run]
; Launch the app after install, as the ORIGINAL (non-elevated) user, so it
; does not create admin-owned files in .wol_app. Belt-and-braces: even if the
; app ever runs elevated (e.g. "Run as administrator"), every creation of
; ~/.wol_app grants the interactive user full control (see
; wol_app.utils.ensure_user_data_dir), and ssPostInstall below repairs an
; existing data directory for the interactive desktop user.
Filename: "{app}\Wake-on-LAN Manager.exe"; WorkingDir: "{app}"; Description: "{cm:run_launch}"; Flags: nowait postinstall skipifsilent runasoriginaluser

[Code]
var
  ResultCode: Integer;

  // --- Config choice on reinstall ----------------------------------------
  // Replaces the old keep/remove MsgBox in PrepareToInstall with a real
  // wizard page (only shown when an existing installation was found):
  //   keep   = do not touch user data            (old "Ja")
  //   import = wipe user data, then import a devices.json the user picks
  //            (a devices.json sitting next to Setup is preselected)
  //   fresh  = wipe user data                    (old "Nein")
  // In silent mode the page is skipped; the auto-import default (devices.json
  // next to Setup + existing install) is applied in ShouldSkipPage /
  // PrepareToInstall - never in InitializeWizard ({app} not ready yet).
  CfgPage: TWizardPage;
  RbKeep: TRadioButton;
  RbImport: TRadioButton;
  RbFresh: TRadioButton;
  CfgEdit: TNewEdit;
  CfgBrowse: TNewButton;
  CfgNote: TNewStaticText;
  CfgInfo: TNewStaticText;
  DescKeep: TNewStaticText;
  DescImport: TNewStaticText;
  DescFresh: TNewStaticText;
  CfgRadioH: Integer;    // one text line at the current DPI = radio height
  AutoCfgPath: String;   // '{src}\devices.json' when it exists, else ''
  SelMode: String;       // 'keep' | 'import' | 'fresh'
  SelPath: String;       // devices.json path for 'import'
  Decided: Boolean;      // True once the user left the config page

function HasExistingInstall: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\Wake-on-LAN Manager.exe'));
end;

// A wrapping label with an empty caption collapses to height 0; keep a
// minimum one-line height so the gaps between the blocks stay stable.
function CfgRowHeight(Lbl: TNewStaticText): Integer;
begin
  Result := Lbl.Height;
  if Result < ScaleY(15) then
    Result := ScaleY(15);
end;

// A radio button does not grow with the font: at 200% scaling (4K TV) its
// caption was cut at the bottom - the descenders of "Geräte" and "beginnen"
// were simply gone. Measure how tall one line of the wizard font really is
// (a TNewStaticText auto-fits exactly that, and it never gets clipped) and
// give the radios that height instead of a hardcoded ScaleY(20).
function MeasureCfgTextHeight(Page: TWizardPage): Integer;
var
  Probe: TNewStaticText;
begin
  Probe := TNewStaticText.Create(Page);
  Probe.Parent := Page.Surface;
  Probe.AutoSize := True;
  Probe.Caption := 'ÄÖÜäöüfgjpqy';
  Result := Probe.Height;
  Probe.Free;
  if Result < ScaleY(15) then
    Result := ScaleY(15);
end;

// Flow the page top-down. The three description labels AND CfgNote/CfgInfo
// can occupy 1..n lines depending on language, DPI and (for CfgInfo) the
// selected path length, so no fixed Top values can be used - the wrapped
// text would be clipped (that was the invisible "behalten Passwort und
// API-Key." line). The whole column is repositioned whenever a caption
// changes.
procedure LayoutCfgControls;
var
  Y: Integer;
begin
  // The radios never grow with the font, so force the measured one-line height
  // on them here (captions are already assigned, and this runs again whenever
  // a caption changes - nothing can shrink the row back afterwards).
  RbKeep.Height := CfgRadioH;
  RbImport.Height := CfgRadioH;
  RbFresh.Height := CfgRadioH;

  Y := ScaleY(4);
  RbKeep.Top := Y;
  Y := Y + RbKeep.Height + ScaleY(2);
  DescKeep.Top := Y;
  Y := Y + CfgRowHeight(DescKeep) + ScaleY(10);
  RbImport.Top := Y;
  Y := Y + RbImport.Height + ScaleY(2);
  DescImport.Top := Y;
  Y := Y + CfgRowHeight(DescImport) + ScaleY(6);
  CfgNote.Top := Y;
  Y := Y + CfgRowHeight(CfgNote) + ScaleY(8);
  CfgEdit.Top := Y;
  CfgBrowse.Top := Y - ScaleY(1);
  Y := Y + CfgEdit.Height + ScaleY(6);
  CfgInfo.Top := Y;
  Y := Y + CfgRowHeight(CfgInfo) + ScaleY(14);
  RbFresh.Top := Y;
  Y := Y + RbFresh.Height + ScaleY(2);
  DescFresh.Top := Y;
end;

procedure UpdateCfgInfo;
var
  P: String;
begin
  if AutoCfgPath <> '' then
  begin
    CfgNote.Caption := ExpandConstant('{cm:cfg_found_next}');
    CfgNote.Font.Color := clGreen;
  end
  else
  begin
    CfgNote.Caption := ExpandConstant('{cm:cfg_none_next}');
    CfgNote.Font.Color := clGray;
  end;
  P := Trim(CfgEdit.Text);
  if RbImport.Checked and (P <> '') and FileExists(P) then
  begin
    CfgInfo.Caption := P;
    CfgInfo.Font.Color := clBlack;
  end
  else
    CfgInfo.Caption := '';
  LayoutCfgControls;
end;

procedure CfgModeChanged(Sender: TObject);
begin
  CfgEdit.Enabled := RbImport.Checked;
  CfgBrowse.Enabled := RbImport.Checked;
  UpdateCfgInfo;
end;

function PsQuote(const S: String): String;
var
  I: Integer;
begin
  // Escape a value for embedding in a PowerShell single-quoted string.
  Result := '';
  for I := 1 to Length(S) do
  begin
    if S[I] = '''' then
      Result := Result + '''';
    Result := Result + S[I];
  end;
end;

procedure CfgBrowseClick(Sender: TObject);
var
  OutFile, PsCmd, StartDir, Sel: String;
  Raw: AnsiString;
  Code: Integer;
begin
  // Inno Setup 6 has no native open-file dialog in [Code]; drive the
  // standard Windows one via PowerShell (WinForms) and read the result
  // back from a UTF-8 temp file ({tmp} is writable + cleaned by Setup).
  OutFile := ExpandConstant('{tmp}\cfgbrowse.txt');
  DeleteFile(OutFile);
  StartDir := ExpandConstant('{src}');
  if Trim(CfgEdit.Text) <> '' then
    StartDir := ExtractFileDir(CfgEdit.Text);
  PsCmd := '-NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "' +
    'Add-Type -AssemblyName System.Windows.Forms; ' +
    '$d = New-Object System.Windows.Forms.OpenFileDialog; ' +
    '$d.Title = ''' + ExpandConstant('{cm:cfg_browse_title}') + '''; ' +
    '$d.Filter = ''' + PsQuote(ExpandConstant('{cm:cfg_filter}')) + '''; ' +
    '$d.InitialDirectory = ''' + PsQuote(StartDir) + '''; ' +
    '$d.RestoreDirectory = $true; $d.TopMost = $true; ' +
    'if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { ' +
    'Set-Content -LiteralPath ''' + OutFile + ''' -Value $d.FileName -Encoding UTF8 }';
  if not Exec('powershell.exe', PsCmd, '', SW_HIDE, ewWaitUntilTerminated, Code) then
  begin
    MsgBox(ExpandConstant('{cm:cfg_err_browse}'), mbError, MB_OK);
    Exit;
  end;
  Sel := '';
  Raw := '';
  if LoadStringFromFile(OutFile, Raw) then
  begin
    Sel := string(Raw);
    Sel := Trim(Sel);
    if (Length(Sel) >= 3) and (Ord(Sel[1]) = 239) and (Ord(Sel[2]) = 187) and (Ord(Sel[3]) = 191) then
      Sel := Trim(Copy(Sel, 4, Length(Sel)));  // defensive UTF-8 BOM strip
    if (Length(Sel) > 0) and (Ord(Sel[1]) = 65279) then
      Sel := Trim(Copy(Sel, 2, Length(Sel)));
    if Sel <> '' then
    begin
      RbImport.Checked := True;
      CfgEdit.Text := Sel;
      CfgModeChanged(nil);
    end;
  end;
end;

function ValidateImportPath(const Path: String): Boolean;
var
  Code: Integer;
begin
  Result := False;
  if Path = '' then
  begin
    MsgBox(ExpandConstant('{cm:cfg_err_nofile}'), mbError, MB_OK);
    Exit;
  end;
  if not FileExists(Path) then
  begin
    MsgBox(ExpandConstant('{cm:cfg_err_notfound}'), mbError, MB_OK);
    Exit;
  end;
  // Structural check via the installer helper (exit 0 = importable).
  if not Exec(ExpandConstant('{tmp}\installer.exe'),
              '--validate-config "' + Path + '"',
              '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
    MsgBox(ExpandConstant('{cm:cfg_err_invalid}'), mbError, MB_OK)
  else
    Result := True;
end;

// Build a wrapping description label for the config page. TNewStaticText
// instead of TLabel: TLabel's VCL word wrap collapses the width to ~3 px
// when AutoSize is on, and with AutoSize off the label keeps a fixed
// one-line height and silently clips the second wrapped line. TNewStaticText
// keeps the width and auto-fits the height to the wrapped caption - but the
// order matters: AutoSize on, WordWrap on, Width set, Caption assigned LAST
// (assigning the Caption before the Width leaves a stale height behind).
function MakeCfgLabel(Page: TWizardPage): TNewStaticText;
begin
  Result := TNewStaticText.Create(Page);
  Result.Parent := Page.Surface;
  Result.AutoSize := True;
  Result.WordWrap := True;
  Result.Left := ScaleX(24);
  Result.Width := Page.SurfaceWidth - ScaleX(24);
end;

procedure InitializeWizard;
begin
  // The title bar shows the version too: "Setup - Wake-on-LAN Manager - 2.7.4".
  // Appending to Inno's own caption keeps the localized prefix intact
  // ("Setup" de/en, "Installation" fr, "Instalar" es).
  WizardForm.Caption := WizardForm.Caption + ' - {#AppVersion}{#BuildSuffix}';

  // Extract the installer helper to {tmp} so it can be run as a custom action.
  ExtractTemporaryFile('installer.exe');

  // Default decision. NOTE: do NOT consult HasExistingInstall here -
  // InitializeWizard runs before the directory page, so expanding {app}
  // (it did when devices.json sat next to Setup) aborts the script with
  // "attempt to expand the 'app' constant before it was initialized".
  // The auto-import preselection is applied in ShouldSkipPage (page shown)
  // and in PrepareToInstall (silent install / page skipped) instead.
  SelMode := 'keep';
  SelPath := '';
  Decided := False;
  AutoCfgPath := ExpandConstant('{src}\devices.json');
  if not FileExists(AutoCfgPath) then
    AutoCfgPath := '';

  CfgPage := CreateCustomPage(wpSelectTasks,
    ExpandConstant('{cm:cfg_page_title}'), ExpandConstant('{cm:cfg_page_desc}'));
  CfgRadioH := MeasureCfgTextHeight(CfgPage);

  RbKeep := TRadioButton.Create(CfgPage);
  RbKeep.Parent := CfgPage.Surface;
  RbKeep.Left := 0;
  RbKeep.Width := CfgPage.SurfaceWidth;
  RbKeep.Caption := ExpandConstant('{cm:cfg_keep}');
  RbKeep.Checked := (SelMode = 'keep');
  RbKeep.OnClick := @CfgModeChanged;

  DescKeep := MakeCfgLabel(CfgPage);
  DescKeep.Font.Color := clGray;
  DescKeep.Caption := ExpandConstant('{cm:cfg_keep_desc}');

  RbImport := TRadioButton.Create(CfgPage);
  RbImport.Parent := CfgPage.Surface;
  RbImport.Left := 0;
  RbImport.Width := CfgPage.SurfaceWidth;
  RbImport.Caption := ExpandConstant('{cm:cfg_import}');
  RbImport.Checked := (SelMode = 'import');
  RbImport.OnClick := @CfgModeChanged;

  DescImport := MakeCfgLabel(CfgPage);
  DescImport.Font.Color := clGray;
  DescImport.Caption := ExpandConstant('{cm:cfg_import_desc}');

  CfgNote := MakeCfgLabel(CfgPage);

  CfgEdit := TNewEdit.Create(CfgPage);
  CfgEdit.Parent := CfgPage.Surface;
  CfgEdit.Left := ScaleX(24);
  CfgEdit.Width := CfgPage.SurfaceWidth - ScaleX(120);
  CfgEdit.Text := SelPath;

  CfgBrowse := TNewButton.Create(CfgPage);
  CfgBrowse.Parent := CfgPage.Surface;
  CfgBrowse.Left := CfgPage.SurfaceWidth - ScaleX(92);
  CfgBrowse.Width := ScaleX(90);
  CfgBrowse.Height := ScaleY(25);
  CfgBrowse.Caption := ExpandConstant('{cm:cfg_browse}');
  CfgBrowse.OnClick := @CfgBrowseClick;

  CfgInfo := MakeCfgLabel(CfgPage);

  RbFresh := TRadioButton.Create(CfgPage);
  RbFresh.Parent := CfgPage.Surface;
  RbFresh.Left := 0;
  RbFresh.Width := CfgPage.SurfaceWidth;
  RbFresh.Caption := ExpandConstant('{cm:cfg_fresh}');
  RbFresh.Checked := (SelMode = 'fresh');
  RbFresh.OnClick := @CfgModeChanged;

  DescFresh := MakeCfgLabel(CfgPage);
  DescFresh.Font.Color := clGray;
  DescFresh.Caption := ExpandConstant('{cm:cfg_fresh_desc}');

  CfgEdit.Enabled := RbImport.Checked;
  CfgBrowse.Enabled := RbImport.Checked;
  // Sets the CfgNote/CfgInfo captions and lays the column out - their
  // captions change height dynamically, so this also does the first layout.
  UpdateCfgInfo;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := False;
  if (CfgPage <> nil) and (PageID = CfgPage.ID) then
  begin
    if not HasExistingInstall then
      Result := True
    else
    begin
      // First show: preselect the devices.json sitting next to Setup
      // ({app} is valid here - the directory page has been passed).
      if (not Decided) and (AutoCfgPath <> '') and (SelMode = 'keep') then
      begin
        SelMode := 'import';
        SelPath := AutoCfgPath;
      end;
      // Re-apply the stored decision before (re)showing the page.
      RbKeep.Checked := (SelMode = 'keep');
      RbImport.Checked := (SelMode = 'import');
      RbFresh.Checked := (SelMode = 'fresh');
      CfgEdit.Text := SelPath;
      CfgModeChanged(nil);
    end;
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CfgPage <> nil) and (CurPageID = CfgPage.ID) then
  begin
    Decided := True;
    if RbImport.Checked then
      SelMode := 'import'
    else if RbFresh.Checked then
      SelMode := 'fresh'
    else
      SelMode := 'keep';
    SelPath := Trim(CfgEdit.Text);
    if SelMode = 'import' then
      Result := ValidateImportPath(SelPath);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Args: String;
begin
  Result := '';
  // Reinstall: clean up a previous installation before copying new files.
  if FileExists(ExpandConstant('{app}\Wake-on-LAN Manager.exe')) then
  begin
    // Silent install / page skipped: apply the auto-import default here
    // (never consult {app} any earlier - see InitializeWizard).
    if (not Decided) and (AutoCfgPath <> '') and (SelMode = 'keep') then
    begin
      SelMode := 'import';
      SelPath := AutoCfgPath;
    end;
    // keep   -> user data untouched; fresh/import -> wipe user data
    // (the import itself happens in ssPostInstall, after --fix-permissions,
    // so ~/.wol_app is already owned by the interactive desktop user).
    Args := '--preinstall-cleanup --install-dir "' + ExpandConstant('{app}') + '"';
    if (SelMode = 'fresh') or (SelMode = 'import') then
      Args := Args + ' --remove-data';
    Log('Config mode: ' + SelMode + ' (' + SelPath + ')');
    Exec(ExpandConstant('{tmp}\installer.exe'), Args,
         '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    // The installer runs elevated; fix ownership of the user data directory.
    Exec(ExpandConstant('{tmp}\installer.exe'),
         '--fix-permissions', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);

    // Selected "import": apply the devices.json now that the data dir has
    // the right owner. A failure is not fatal - the app just starts without
    // the import (already logged by the helper's exit code).
    if (SelMode = 'import') and (SelPath <> '') then
      if Exec(ExpandConstant('{tmp}\installer.exe'),
              '--import-config "' + SelPath + '"',
              '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
        Log('import-config exit code: ' + IntToStr(ResultCode));

    // Register + start the selected WOL Host Service variant (+ firewall rule).
    if WizardIsTaskSelected('service_onedir') then
      Exec(ExpandConstant('{tmp}\installer.exe'),
           '--install-service onedir --install-dir "' + ExpandConstant('{app}') + '"',
           '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    if WizardIsTaskSelected('service_onefile') then
      Exec(ExpandConstant('{tmp}\installer.exe'),
           '--install-service onefile --install-dir "' + ExpandConstant('{app}') + '"',
           '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  // usUninstall runs BEFORE Inno deletes the installed files, so the
  // uninstall.exe helper (which lives in {app}) is still available here.
  if CurUninstallStep = usUninstall then
  begin
    if MsgBox(ExpandConstant('{cm:msg_remove_service}'), mbConfirmation, MB_YESNO) = idYes then
      Exec(ExpandConstant('{app}\uninstall.exe'),
           '--remove-service', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);

    if MsgBox(ExpandConstant('{cm:msg_remove_data}'), mbConfirmation, MB_YESNO) = idYes then
      Exec(ExpandConstant('{app}\uninstall.exe'),
           '--cleanup-user-data', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);

    // Remove orphaned Add/Remove Programs keys from previous versions.
    Exec(ExpandConstant('{app}\uninstall.exe'),
           '--cleanup-orphaned-registry', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  end;
end;
