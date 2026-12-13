# -*- mode: python ; coding: utf-8 -*-


# Wake-on-LAN Manager Version 2.7.4 - Service Watch Edition
# Generated on 2026-09-03

import os
import re

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)


def _release_and_build():
    """Release-Nummer (wol_app/__init__.py) und Build-Stempel (wol_app/_build.py).

    write_build_info.py erzeugt _build.py vor dem PyInstaller-Lauf (build.ps1,
    Schritt 0b). Ohne Stempel bleibt der Build 0 — dann steht in der Dateiversion
    nur X.Y.Z.0. Die Build-Nummer ist der Git-Commit-Zähler und damit auf allen
    Plattformen gleich.
    """
    with open(os.path.join(SPECPATH, 'wol_app', '__init__.py'), encoding='utf-8') as fh:
        release = re.search(r'__version__\s*=\s*["\'](\d+\.\d+\.\d+)["\']',
                            fh.read()).group(1)
    build = 0
    stamp = os.path.join(SPECPATH, 'wol_app', '_build.py')
    if os.path.exists(stamp):
        with open(stamp, encoding='utf-8') as fh:
            found = re.search(r'BUILD_NUMBER\s*=\s*(\d+)', fh.read())
        if found:
            build = int(found.group(1))
    return release, build


_release, _build = _release_and_build()
# Windows will have four numeric segments (each <= 65535) in the file version;
# the build fits into the fourth segment, the text version keeps X.Y.Z-<build>.
_filevers = tuple([int(p) for p in _release.split('.')] + [_build % 65536])
_version_info = VSVersionInfo(
    ffi=FixedFileInfo(
        filevers=_filevers,
        prodvers=_filevers,
        mask=0x3f,
        flags=0x0,
        fileType=0x1,   # VFT_APP
        subtype=0x0,
        date=(0, 0),
    ),
    kids=[
        StringFileInfo([
            # StringTable-Name = Sprache/Codeseite (0409 = en-US, 04b0 = 1200),
            # muss zu VarFileInfo/Translation unten passen, sonst lesen Windows
            # und Explorer die Strings nicht.
            StringTable(
                '040904b0',
                [
                    StringStruct('CompanyName', 'Wake-on-LAN'),
                    StringStruct('FileDescription', 'Wake-on-LAN Manager'),
                    StringStruct('FileVersion',
                                 '.'.join(str(p) for p in _filevers)),
                    StringStruct('LegalCopyright', 'Wake-on-LAN'),
                    StringStruct('OriginalFilename',
                                 'Wake-on-LAN Manager.exe'),
                    StringStruct('ProductName', 'Wake-on-LAN Manager'),
                    StringStruct('ProductVersion',
                                 f'{_release}-{_build}' if _build else _release),
                ],
            ),
        ]),
        VarFileInfo([VarStruct('Translation', [1033, 1200])]),
    ],
)

a = Analysis(
    ['run.py'],
    pathex=[],
    binaries=[],
    datas=[('icon.ico', '.'), ('icon_modern.ico', '.'), ('icon_modern.png', '.'), ('wol_app/locales/*.json', 'wol_app/locales')],
    hiddenimports=[
        'PyQt6.QtNetwork',
        'wol_app',
        'wol_app.__init__',
        'wol_app.config',
        'wol_app.crypto',
        'wol_app.network_scanner',
        'wol_app.translations',
        'wol_app.update_dialog',
        'wol_app.updater',
        'wol_app.utils',
        'wol_app.wol_engine',
        'wol_app.device_io',
        'wol_app.host_service_client',
        'wol_app.remote_desktop',
        'wol_app.scan_worker',
        'wol_app.schedule_runner',
        'wol_app.shutdown_flow',
        'wol_app.single_instance',
        'wol_app.modern_main_window',
        'wol_app.modern_theme',
        'wol_app.theme',
        'wol_app.views',
        'wol_app.views.devices_view',
        'wol_app.views.device_edit_dialog',
        'wol_app.views.logs_view',
        'wol_app.views.manage_view',
        'wol_app.views.schedule_edit_dialog',
        'wol_app.views.schedule_view',
        'wol_app.views.settings_view',
        'wol_app.views.shutdown_confirm_dialog',
        'wol_app.views.update_view',
        'wol_app.widgets',
        'wol_app.widgets.toggle_switch',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='Wake-on-LAN Manager',
    icon='icon.ico',
    version=_version_info,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
