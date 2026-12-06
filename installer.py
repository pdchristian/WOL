"""Wake-on-LAN Manager - Professional Windows Installer

Features:
- Registry-based Add/Remove Programs registration
- Start Menu folder with application and uninstall shortcuts
- Desktop shortcut
- Proper .exe uninstaller via registry integration
- Admin privilege detection and elevation
- Rollback on installation failure
- User data cleanup on reinstall
- Non-interactive config import (devices.json chosen in the Inno wizard)
"""

import argparse
import ctypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import winreg
from datetime import datetime
from pathlib import Path

from wol_app import __version__
from wol_app.utils import get_resource_path

# --- Application Metadata ---
APP_NAME = "Wake-on-LAN Manager"
APP_VERSION = __version__
APP_PUBLISHER = "Wake-on-LAN"
APP_INSTALL_DIR_NAME = "WakeOnLAN"
APP_EXE_NAME = "Wake-on-LAN Manager.exe"
UNINSTALLER_NAME = "uninstall.exe"
SERVICE_EXE_NAME = "WOL Host Service.exe"
SERVICE_DIR_NAME = "WOL Host Service"
# Bundle folder for the onefile variant (single .exe, no _internal)
SERVICE_ONEFILE_BUNDLE_DIR = "WOL Host Service OneFile"
ICON_NAME = "icon.ico"
REG_KEY_NAME = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\WakeOnLAN"


def is_admin():
    """Check if running with administrator privileges."""
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False


# --- Host Service helpers ---

def find_installed_service_exe():
    """Locate the installed WOL Host Service exe (onedir or onefile layout)."""
    base = os.path.join(os.environ["ProgramFiles"], APP_INSTALL_DIR_NAME)
    candidates = [
        os.path.join(base, SERVICE_DIR_NAME, SERVICE_EXE_NAME),   # onedir
        os.path.join(base, SERVICE_EXE_NAME),                     # onefile
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def stop_and_remove_service():
    """Stop and remove the WOL Host Service (used before removing the install dir)."""
    # Try the service's own uninstall first (removes firewall rule too)
    service_exe = find_installed_service_exe()
    if service_exe:
        try:
            result = subprocess.run(
                [service_exe, "--uninstall"],
                capture_output=True, text=True, timeout=60,
            )
            if result.returncode == 0:
                print("  Host service removed.")
                return True
            print(f"  Warning: service --uninstall failed (rc={result.returncode}): {result.stderr.strip()}")
        except Exception as e:
            print(f"  Warning: could not run service --uninstall: {e}")
    # Fallback: remove directly via sc.exe
    try:
        subprocess.run(["sc.exe", "stop", "WOLHostService"], capture_output=True, timeout=30)
        subprocess.run(["sc.exe", "delete", "WOLHostService"], capture_output=True, timeout=30)
        subprocess.run(
            ["netsh", "advfirewall", "firewall", "delete", "rule", "name=WOL Host Service"],
            capture_output=True, timeout=15,
        )
        print("  Host service removed (fallback).")
        return True
    except Exception as e:
        print(f"  Warning: could not remove host service: {e}")
        return False


def install_host_service(install_dir, variant="onedir"):
    """Install and start the WOL Host Service + firewall rule.

    variant: 'onedir' (exe in WOL Host Service\\ folder) or
             'onefile' (single exe in the install dir root).
    """
    if variant == "onefile":
        service_exe = os.path.join(install_dir, SERVICE_EXE_NAME)
    else:
        service_exe = os.path.join(install_dir, SERVICE_DIR_NAME, SERVICE_EXE_NAME)
    if not os.path.exists(service_exe):
        print(f"  Warning: {SERVICE_EXE_NAME} not found.")
        return False
    try:
        result = subprocess.run(
            [service_exe, "--install"],
            capture_output=True, text=True, timeout=60,
        )
        if result.returncode != 0:
            print(f"  Warning: service install failed (rc={result.returncode}): {result.stderr.strip()}")
            return False
        # Start it right away
        subprocess.run([service_exe, "--start"], capture_output=True, timeout=30)
        print("  Host service installed and started.")
        return True
    except Exception as e:
        print(f"  Warning: could not install host service: {e}")
        return False


def _find_host_service_resource(relative_path):
    """Resolve a bundled host service resource path.

    Frozen mode: resources live under sys._MEIPASS.
    Dev mode:    onedir lives in dist/, onefile in dist_onefile/.
    """
    import sys as _sys
    if getattr(_sys, "frozen", False):
        return os.path.join(_sys._MEIPASS, relative_path)
    # installer.py lives in the project root
    project_dir = os.path.dirname(os.path.abspath(__file__))
    if relative_path.startswith(SERVICE_ONEFILE_BUNDLE_DIR):
        candidates = [os.path.join(project_dir, "dist_onefile", SERVICE_EXE_NAME)]
    else:
        candidates = [os.path.join(project_dir, "dist", relative_path)]
    for path in candidates:
        if os.path.exists(path):
            return path
    return candidates[0]


def copy_host_service_files(install_dir, variant="onedir"):
    r"""Copy the bundled host service into the install dir according to variant.

    onedir:  <install_dir>\WOL Host Service\  (exe + _internal)
    onefile: <install_dir>\WOL Host Service.exe (single exe)
    """
    if variant == "onefile":
        source = _find_host_service_resource(
            os.path.join(SERVICE_ONEFILE_BUNDLE_DIR, SERVICE_EXE_NAME)
        )
        dest = os.path.join(install_dir, SERVICE_EXE_NAME)
        if os.path.exists(source):
            try:
                shutil.copy2(source, dest)
                print(f"  Copied: {SERVICE_EXE_NAME} (onefile)")
                return True
            except Exception as e:
                print(f"  Warning: Could not copy onefile host service: {e}")
        else:
            print(f"  Warning: {SERVICE_EXE_NAME} (onefile) not found in bundle.")
        return False

    # onedir (default)
    service_source = get_resource_path(SERVICE_DIR_NAME)
    if os.path.isdir(service_source):
        service_dest = os.path.join(install_dir, SERVICE_DIR_NAME)
        try:
            shutil.copytree(service_source, service_dest, dirs_exist_ok=True)
            print(f"  Copied: {SERVICE_DIR_NAME}\\")
            return True
        except Exception as e:
            print(f"  Warning: Could not copy host service: {e}")
    else:
        # Fallback: single-file build (copy the bare exe)
        service_exe_source = get_resource_path(SERVICE_EXE_NAME)
        if os.path.exists(service_exe_source):
            try:
                shutil.copy2(
                    service_exe_source,
                    os.path.join(install_dir, SERVICE_DIR_NAME, SERVICE_EXE_NAME),
                )
                print(f"  Copied: {SERVICE_EXE_NAME}")
                return True
            except Exception as e:
                print(f"  Warning: Could not copy host service: {e}")
    print(f"  Warning: {SERVICE_DIR_NAME} not found in bundle.")
    return False


def ask_service_variant():
    """Ask the user which host service variant to install.

    Returns 'onedir', 'onefile', or None (skip installation).
    """
    print()
    print("The WOL Host Service lets other Wake-on-LAN Manager instances")
    print("shut down this PC remotely (TCP port 8765).")
    print()
    print("  [1] Install as folder (recommended)")
    print("      WOL Host Service\\WOL Host Service.exe + support files")
    print("  [2] Install as single file")
    print("      WOL Host Service.exe (no extra folder)")
    print("  [3] Do not install")
    response = input("Choose [1]: ").strip().lower()
    if response in ("2", "onefile"):
        return "onefile"
    if response in ("3", "n", "no"):
        return None
    return "onedir"


def remove_user_data():
    """Remove user configuration data from ~/.wol_app/ securely."""
    try:
        wol_dir = Path.home() / ".wol_app"
        if wol_dir.exists():
            # First, securely wipe files containing sensitive data
            config_file = wol_dir / "config.json"
            master_key_file = wol_dir / "master_key.dat"
            
            if config_file.exists():
                try:
                    # Overwrite config file with zeros before deletion
                    config_file.write_bytes(b'\x00' * config_file.stat().st_size)
                except Exception:
                    pass
                config_file.unlink()
            
            if master_key_file.exists():
                try:
                    # Overwrite master key file with zeros before deletion
                    master_key_file.write_bytes(b'\x00' * master_key_file.stat().st_size)
                except Exception:
                    pass
                master_key_file.unlink()
            
            # Remove the entire directory
            shutil.rmtree(wol_dir, ignore_errors=True)
            print("  Securely removed existing user data.")
            return True
        return True
    except Exception as e:
        print(f"  Warning: Could not remove user data: {e}")
        return False


def get_active_user_account():
    """Return the ``DOMAIN\\User`` of the interactive desktop session.

    The installer helper runs elevated, possibly under a *different* admin
    account ("Run as different administrator"). Granting the data directory
    to ``USERNAME`` would then fix permissions for the wrong account. The
    owner of the running ``explorer.exe`` is the user actually sitting at
    the console, so prefer that; fall back to ``USERNAME``/``USERDOMAIN``
    and finally to the owner of ``%USERPROFILE%``.
    """
    try:
        result = subprocess.run(
            ["wmic", "process", "where", "name='explorer.exe'",
             "get", "Owner,Name", "/value"],
            capture_output=True, text=True, timeout=10
        )
        # Output lines look like:  Name=explorer.exe / Owner=DOMAIN\user
        owner = ""
        for line in result.stdout.splitlines():
            line = line.strip()
            if line.startswith("Owner="):
                owner = line[len("Owner="):].strip()
                if owner and "\\" in owner:
                    return owner
    except Exception:
        pass

    username = os.environ.get("USERNAME", "")
    userdomain = os.environ.get("USERDOMAIN", ".")
    if username:
        return f"{userdomain}\\{username}"

    # Last resort: read the ACL owner of the user profile directory.
    try:
        profile = os.environ.get("USERPROFILE", "")
        if profile:
            result = subprocess.run(
                ["icacls", profile],
                capture_output=True, text=True, timeout=10
            )
            # First line:  C:\Users\x NT AUTHORITY\SYSTEM (I)(OI)(CI)(F)
            m = re.search(r"(\S+\\\S+)", result.stdout)
            if m:
                return m.group(1)
    except Exception:
        pass
    return ""


def user_has_full_control(directory, user_account=None):
    """Check if the target user already has full control on a directory.
    Uses icacls query to check effective permissions - much faster than
    trying to fix permissions that are already correct."""
    try:
        result = subprocess.run(
            ["icacls", str(directory)],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode != 0:
            return False  # Can't read permissions, assume we need to fix

        if user_account is None:
            username = os.environ.get("USERNAME", "")
            userdomain = os.environ.get("USERDOMAIN", ".")
            user_account = f"{userdomain}\\{username}" if username else ""
        output = result.stdout.lower()
        # Check if the target user has (F)ull or (M)odify access
        user_lower = user_account.lower()
        return user_lower in output and ("(f)" in output or "(m)" in output)
    except Exception:
        return False  # On any error, assume fix is needed


def fix_wol_app_permissions():
    """Ensure the .wol_app directory is owned by the current user, not Administrator.
    This is important because the installer runs with elevated privileges,
    which can cause the directory to be created with admin-only permissions.

    Steps:
    1. Check if user already has full control - skip if yes (fast path)
    2. Take ownership for the current user (takeown)
    3. Reset DACL and grant full control recursively (icacls)
    """
    try:
        wol_dir = Path.home() / ".wol_app"
        if not wol_dir.exists():
            return True

        # The elevated helper may run as a different admin account — always
        # grant access to the interactive desktop user instead.
        user_account = get_active_user_account()
        if not user_account:
            return False

        # Fast path: skip if user already has full control
        # This is common when migrating data from a previous installation
        if user_has_full_control(wol_dir, user_account):
            print(f"  Permissions OK for: {wol_dir}")
            return True

        # Step 1: Take ownership recursively (including all files/subdirs)
        takeown_result = subprocess.run(
            ["takeown", "/F", str(wol_dir), "/R", "/D", "Y"],
            capture_output=True, timeout=15
        )
        if takeown_result.returncode != 0:
            print(f"  Warning: takeown failed (rc={takeown_result.returncode})")

        # Step 2: Reset the DACL and grant full control to the current user recursively
        icacls_result = subprocess.run(
            ["icacls", str(wol_dir), "/reset", "/T", "/C", "/Q"],
            capture_output=True, timeout=15
        )
        if icacls_result.returncode != 0:
            print(f"  Warning: icacls reset failed (rc={icacls_result.returncode})")

        # Step 3: Grant full control to the current user recursively
        # Note: use /grant with (F) flag, NOT /grant:f (which is invalid syntax)
        icacls_grant = subprocess.run(
            ["icacls", str(wol_dir), "/grant", f"{user_account}:(CI)(OI)F", "/T", "/C", "/Q"],
            capture_output=True, timeout=15
        )
        if icacls_grant.returncode != 0:
            print(f"  Warning: icacls grant failed (rc={icacls_grant.returncode})")

        print(f"  Fixed permissions for: {wol_dir}")
        return True
    except Exception as e:
        print(f"  Warning: Could not fix .wol_app permissions: {e}")
        return False


def rollback_installation(install_dir, created_items):
    """Rollback installation if something fails."""
    print("\nERROR: Installation failed! Rolling back...")

    # Remove shortcuts
    for item in created_items:
        if item.endswith('.lnk'):
            try:
                if os.path.exists(item):
                    os.remove(item)
            except Exception:
                pass

    # Remove registry entry
    try:
        winreg.DeleteKey(winreg.HKEY_LOCAL_MACHINE, REG_KEY_NAME)
    except Exception:
        pass

    # Remove install directory
    try:
        if os.path.exists(install_dir):
            shutil.rmtree(install_dir)
    except Exception:
        pass

    print("  Rollback complete.")


def create_shortcut(target_path, shortcut_path, work_dir="", icon_path=""):
    """Create a Windows shortcut using WScript.Shell COM object via temp PS script."""
    ps_script = f'''
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut("{shortcut_path}")
$shortcut.TargetPath = "{target_path}"
$shortcut.WorkingDirectory = "{work_dir}"
if ("{icon_path}") {{ $shortcut.IconLocation = "{icon_path}" }}
$shortcut.Description = "{APP_NAME} v{APP_VERSION}"
$shortcut.WindowStyle = 1
$shortcut.Save()
'''
    tmp_file = None
    try:
        fd, tmp_file = tempfile.mkstemp(suffix='.ps1')
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(ps_script)
        subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", tmp_file],
            capture_output=True, check=True, timeout=10
        )
        return True
    except Exception as e:
        print(f"  Warning: Could not create shortcut: {e}")
        return False
    finally:
        if tmp_file and os.path.exists(tmp_file):
            try:
                os.remove(tmp_file)
            except Exception:
                pass

def register_app_in_registry(install_dir, exe_path, uninstaller_path):
    """Register the application in Windows Add/Remove Programs list."""
    reg_key_path = REG_KEY_NAME

    try:
        key = winreg.CreateKey(winreg.HKEY_LOCAL_MACHINE, reg_key_path)

        display_name = APP_NAME
        uninstall_string = f'"{uninstaller_path}"'
        quiet_uninstall = f'"{uninstaller_path}" /S'
        install_location = install_dir
        publisher = APP_PUBLISHER
        version = APP_VERSION
        help_link = ""
        url_info_about = ""
        no_modify = 1
        no_repair = 1

        values = [
            ("DisplayName", display_name),
            ("DisplayVersion", version),
            ("Publisher", publisher),
            ("InstallLocation", install_location),
            ("InstallDate", datetime.now().strftime("%Y%m%d")),
            ("UninstallString", uninstall_string),
            ("QuietCustomActions", quiet_uninstall),
            ("NoModify", no_modify),
            ("NoRepair", no_repair),
        ]

        # Set DisplayIcon so the icon appears in Add/Remove Programs
        icon_dest = os.path.join(install_dir, ICON_NAME)
        if os.path.exists(icon_dest):
            values.append(("DisplayIcon", f'"{icon_dest}"'))

        if help_link:
            values.append(("HelpLink", help_link))
        if url_info_about:
            values.append(("URLInfoAbout", url_info_about))

        for name, value in values:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(value))

        winreg.CloseKey(key)
        print("  Registered in Add/Remove Programs.")
        return True
    except Exception as e:
        print(f"  Warning: Could not register in registry: {e}")
        return False


def unregister_app_from_registry():
    """Remove the application from Windows Add/Remove Programs list,
    including any orphaned keys from previous versions."""
    reg_key_path = REG_KEY_NAME

    try:
        # Try to delete the key
        subkeys = []
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall") as key:
            i = 0
            while True:
                try:
                    subkeys.append(winreg.EnumKey(key, i))
                    i += 1
                except OSError:
                    break

        if "WakeOnLAN" in subkeys:
            winreg.DeleteKey(winreg.HKEY_LOCAL_MACHINE, reg_key_path)
            print("  Removed from Add/Remove Programs.")

        # Also clean up any orphaned keys from previous versions
        for subkey_name in subkeys:
            if subkey_name == "WakeOnLAN":
                continue  # Already handled above
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                    rf"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{subkey_name}") as subkey:
                    display_name = winreg.QueryValueEx(subkey, "DisplayName")[0]
                    if "Wake-on-LAN" in display_name or "wake-on-lan" in display_name.lower():
                        winreg.DeleteKey(winreg.HKEY_LOCAL_MACHINE,
                                        rf"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{subkey_name}")
                        print(f"  Removed orphaned registry key: {subkey_name}")
            except (FileNotFoundError, OSError):
                pass

        return True
    except FileNotFoundError:
        print("  Not registered in Add/Remove Programs (already clean).")
        return True
    except Exception as e:
        print(f"  Warning: Could not unregister from registry: {e}")
        return False


def copy_uninstaller(install_dir):
    """Copy the uninstaller executable to the install directory."""
    uninstaller_source = get_resource_path(UNINSTALLER_NAME)
    uninstaller_dest = os.path.join(install_dir, UNINSTALLER_NAME)

    if not os.path.exists(uninstaller_source):
        print("  Warning: Uninstaller not found.")
        return None

    try:
        shutil.copy2(uninstaller_source, uninstaller_dest)
        print(f"  Copied: {UNINSTALLER_NAME}")
        return uninstaller_dest
    except Exception as e:
        print(f"  Error copying uninstaller: {e}")
        return None


def create_start_menu_folder(install_dir, exe_dest):
    """Create Start Menu folder with application and uninstall shortcuts."""
    start_menu_folder = os.path.join(
        os.environ["ProgramData"], "Microsoft", "Windows",
        "Start Menu", "Programs", APP_NAME
    )

    try:
        os.makedirs(start_menu_folder, exist_ok=True)
    except Exception as e:
        print(f"  Error creating Start Menu folder: {e}")
        raise

    app_link = os.path.join(start_menu_folder, f"{APP_NAME}.lnk")
    uninstall_link = os.path.join(start_menu_folder, "Uninstall Wake-on-LAN Manager.lnk")

    # Get icon path
    icon_dest = os.path.join(install_dir, ICON_NAME)
    icon_location = icon_dest if os.path.exists(icon_dest) else exe_dest

    create_shortcut(exe_dest, app_link, install_dir, icon_location)
    print("  Created application shortcut in Start Menu.")

    uninstaller_path = os.path.join(install_dir, UNINSTALLER_NAME)
    create_shortcut(uninstaller_path, uninstall_link, install_dir, icon_location)
    print("  Created uninstall shortcut in Start Menu.")

    return app_link, uninstall_link


# --- Custom Action modes (invoked by the Inno Setup installer via Exec) ---

def remove_obsolete_ui_mode_value():
    """Delete the ``UiMode`` value written by installers before 2.6.0.

    Up to 2.5.4 the Inno Setup wizard asked for the app design and recorded
    it in ``HKLM\\SOFTWARE\\Wake-on-LAN Manager``. The classic layout is gone,
    so the app no longer reads the value — remove it on the next install so
    no orphaned setting lingers.
    """
    try:
        winreg.DeleteValue(winreg.HKEY_LOCAL_MACHINE,
                           r"SOFTWARE\Wake-on-LAN Manager", "UiMode")
        print("  Removed obsolete UiMode registry value.")
    except FileNotFoundError:
        pass  # nothing to clean up
    except Exception as e:
        print(f"  Warning: Could not remove UiMode value: {e}")


def cmd_preinstall_cleanup(install_dir, remove_data=False):
    """Remove a previous installation before a fresh install.

    Invoked by the Inno Setup installer (PrepareToInstall) when an existing
    installation is detected. Non-interactive: the keep/remove-user-data
    decision is passed in by the installer UI (``remove_data``).
    """
    # Kill a running application instance
    try:
        subprocess.run(["taskkill", "/f", "/im", APP_EXE_NAME],
                       capture_output=True, timeout=5)
    except Exception:
        pass

    # Remove the host service (SCM + firewall rule) before the dir is deleted
    stop_and_remove_service()

    # Remove the Add/Remove Programs registry entry
    unregister_app_from_registry()

    # Remove the UI-design choice recorded by installers up to 2.5.4
    remove_obsolete_ui_mode_value()

    # Remove Start Menu shortcuts (all users)
    start_menu_folder = os.path.join(
        os.environ.get("ProgramData", ""),
        "Microsoft", "Windows", "Start Menu", "Programs", APP_NAME,
    )
    try:
        if os.path.exists(start_menu_folder):
            shutil.rmtree(start_menu_folder)
    except Exception:
        pass

    # Remove the public desktop shortcut
    desktop_link = os.path.join(
        os.environ.get("PUBLIC", ""), "Desktop", f"{APP_NAME}.lnk"
    )
    try:
        if os.path.exists(desktop_link):
            os.remove(desktop_link)
    except Exception:
        pass

    # Remove the installation directory
    try:
        if os.path.exists(install_dir):
            shutil.rmtree(install_dir, ignore_errors=True)
    except Exception:
        pass

    # Optionally wipe user data (devices, settings, master key)
    if remove_data:
        remove_user_data()

    return 0


def cmd_install_service(install_dir, variant):
    """Install + start the WOL Host Service for the chosen variant.

    Invoked by the Inno Setup installer (ssPostInstall). The host service
    files themselves are copied by Inno; this only registers the Windows
    service and the firewall rule.
    """
    ok = install_host_service(install_dir, variant)
    return 0 if ok else 1


def cmd_fix_permissions():
    """Fix ownership/permissions on the user data directory.

    Invoked by the Inno Setup installer (ssPostInstall). The installer runs
    elevated, so the .wol_app directory may end up owned by the admin account.
    """
    fix_wol_app_permissions()
    return 0


def _read_config_entries(path):
    """Parse a devices.json export: ``(entries, "", "")`` or ``(None, err, detail)``.

    Uses the app's own reader (wol_app.device_merge) so the installer accepts
    exactly what the in-app "Import" dialog accepts.
    """
    if not path or not os.path.exists(path):
        return None, "read_error", "file not found"
    try:
        from wol_app.device_merge import read_import_file
    except Exception as exc:  # pragma: no cover - bundling safety net
        return None, "read_error", str(exc)
    return read_import_file(path)


def cmd_validate_config(path):
    """Validate a devices.json export without touching anything.

    Invoked by the Inno Setup installer when the user leaves the config page
    with "import" selected. Exit codes: 0 = importable, 1 = rejected.
    Per-entry problems (bad MAC etc.) are tolerated on purpose: the import
    skips them row-by-row exactly like the in-app merge wizard, so only a
    structurally broken or device-free file is rejected here.
    """
    entries, err_key, detail = _read_config_entries(path)
    if err_key:
        print(f"  Config file rejected ({err_key}): {detail}")
        return 1
    complete = [e for e in entries
                if isinstance(e, dict) and e.get("name") and e.get("mac")]
    if not complete:
        print("  Config file rejected: no complete device entry (name + mac).")
        return 1
    print(f"  Config file OK: {len(complete)} valid device entr"
          f"{'y' if len(complete) == 1 else 'ies'} "
          f"({len(entries)} entries total).")
    return 0


def cmd_import_config(path):
    """Import a devices.json export into the user's config (non-interactive).

    Invoked by the Inno Setup installer (ssPostInstall, after
    --fix-permissions) when the config page selected "import". The file is
    applied through the same merge pipeline the in-app import uses
    (plan_merge + apply_rows); invalid entries are skipped, never deleted.
    Existing devices always keep their own password and API key — those
    fields only apply to new devices. Failure is not fatal for the
    installation: the app simply starts with whatever the user already has.
    """
    entries, err_key, detail = _read_config_entries(path)
    if err_key:
        print(f"  Config import skipped (invalid file: {err_key}: {detail})")
        return 1
    try:
        from wol_app.config import ConfigManager
        from wol_app.device_merge import ACTION_INVALID, apply_rows, plan_merge
    except Exception as exc:  # pragma: no cover - bundling safety net
        print(f"  Config import skipped (helper unavailable: {exc})")
        return 1
    try:
        # Default path (~/.wol_app/config.json); ConfigManager creates the
        # directory with full control for the interactive desktop user.
        config = ConfigManager()
        rows = plan_merge(config.get_devices(), entries, apply_passwords=True)
        stats = apply_rows(config, rows, include_batches=True,
                           include_platform_watch=True, apply_passwords=True)
        config.save()
    except Exception as exc:
        print(f"  Config import failed: {exc}")
        return 1
    invalid = sum(1 for row in rows if row.action == ACTION_INVALID)
    suffix = f", {invalid} invalid skipped" if invalid else ""
    print(f"  Config imported: {stats['new']} new, {stats['updated']} updated"
          f"{suffix}.")
    return 0


def main():
    app_name = APP_NAME
    install_dir = os.path.join(os.environ["ProgramFiles"], APP_INSTALL_DIR_NAME)

    print("=" * 50)
    print(f"  {app_name} - Installer")
    print("=" * 50)
    print()

    # Check admin rights
    if not is_admin():
        print("ERROR: Administrator privileges required!")
        print("Please right-click and 'Run as Administrator'.")
        input("\nPress Enter to exit...")
        sys.exit(1)

    # Get paths to bundled files
    exe_source = get_resource_path(APP_EXE_NAME)
    manual_source = get_resource_path("Bedienungsanleitung.md")

    if not os.path.exists(exe_source):
        print("ERROR: Application file not found!")
        input("\nPress Enter to exit...")
        sys.exit(1)

    # Track created items for rollback
    created_items = []

    # Ask which host service variant to install (before copying files)
    service_variant = ask_service_variant()

    # Check if already installed - clean up old installation first
    exe_dest = os.path.join(install_dir, APP_EXE_NAME)
    if os.path.exists(exe_dest):
        print(f"INFO: {app_name} is already installed at:")
        print(f"  {install_dir}")
        response = input("\nReinstall? (This will remove old data) [y]: ").lower()
        if response not in ('', 'y'):
            print("Installation cancelled.")
            return
        # Clean up old installation
        print("\nRemoving old installation...")
        try:
            # Kill running process
            subprocess.run(
                ["taskkill", "/f", "/im", APP_EXE_NAME],
                capture_output=True, timeout=5
            )
        except Exception:
            pass

        # Remove host service before the install directory is deleted
        print("Removing host service (if installed)...")
        stop_and_remove_service()

        # Remove old registry entry
        unregister_app_from_registry()

        # Remove old Start Menu shortcuts
        start_menu_folder = os.path.join(
            os.environ.get("ProgramData", ""),
            "Microsoft", "Windows",
            "Start Menu", "Programs", APP_NAME,
        )
        try:
            if os.path.exists(start_menu_folder):
                shutil.rmtree(start_menu_folder)
        except Exception:
            pass

        desktop_link = os.path.join(
            os.environ.get("PUBLIC", ""), "Desktop", f"{APP_NAME}.lnk"
        )
        try:
            if os.path.exists(desktop_link):
                os.remove(desktop_link)
        except Exception:
            pass

        # Remove old install directory
        try:
            if os.path.exists(install_dir):
                shutil.rmtree(install_dir)
        except Exception:
            pass

        # Ask whether to keep or remove existing user data (devices, settings, etc.)
        wol_dir = Path.home() / ".wol_app"
        if wol_dir.exists():
            response = input(
                "\nExisting device entries and settings found.\n"
                "Keep them? (y=keep / n=remove) [y]: ").lower()
            if response == 'n':
                remove_user_data()
            else:
                print("  Keeping existing user data.")
        else:
            print("  No existing user data found.")

    # Create install directory
    print(f"\nInstalling to: {install_dir}")
    try:
        os.makedirs(install_dir, exist_ok=True)
    except Exception as e:
        print(f"ERROR: Could not create install directory: {e}")
        rollback_installation(install_dir, created_items)
        input("\nPress Enter to exit...")
        sys.exit(1)

    # Copy application files
    print("Copying files...")
    try:
        shutil.copy2(exe_source, exe_dest)
        print(f"  Copied: {APP_EXE_NAME}")
    except Exception as e:
        print(f"ERROR: Could not copy application file: {e}")
        rollback_installation(install_dir, created_items)
        input("\nPress Enter to exit...")
        sys.exit(1)

    # Copy host service (only the chosen variant)
    if service_variant:
        copy_host_service_files(install_dir, service_variant)
    else:
        print("  Skipping host service files (user declined).")

    if os.path.exists(manual_source):
        try:
            shutil.copy2(manual_source, os.path.join(install_dir, "Bedienungsanleitung.md"))
            print("  Copied: Bedienungsanleitung.md")
        except Exception as e:
            print(f"ERROR: Could not copy manual: {e}")
            rollback_installation(install_dir, created_items)
            input("\nPress Enter to exit...")
            sys.exit(1)

    # Copy PDF manual
    pdf_source = get_resource_path("Bedienungsanleitung.pdf")
    if os.path.exists(pdf_source):
        try:
            shutil.copy2(pdf_source, os.path.join(install_dir, "Bedienungsanleitung.pdf"))
            print("  Copied: Bedienungsanleitung.pdf")
        except Exception as e:
            print(f"ERROR: Could not copy PDF manual: {e}")
            rollback_installation(install_dir, created_items)
            input("\nPress Enter to exit...")
            sys.exit(1)

    # Copy registry file
    reg_source = get_resource_path("Wake-on-LAN.reg")
    if os.path.exists(reg_source):
        try:
            shutil.copy2(reg_source, os.path.join(install_dir, "Wake-on-LAN.reg"))
            print("  Copied: Wake-on-LAN.reg")
        except Exception as e:
            print(f"ERROR: Could not copy registry file: {e}")
            rollback_installation(install_dir, created_items)
            input("\nPress Enter to exit...")
            sys.exit(1)

    # Copy icon for Add/Remove Programs display
    icon_source = get_resource_path(ICON_NAME)
    if os.path.exists(icon_source):
        try:
            shutil.copy2(icon_source, os.path.join(install_dir, ICON_NAME))
            print(f"  Copied: {ICON_NAME}")
        except Exception as e:
            print(f"  Warning: Could not copy icon: {e}")

    # Copy uninstaller
    print("Copying uninstaller...")
    uninstall_path = copy_uninstaller(install_dir)
    if uninstall_path is None:
        print("ERROR: Could not copy uninstaller!")
        rollback_installation(install_dir, created_items)
        input("\nPress Enter to exit...")
        sys.exit(1)

    # Create Start Menu folder with shortcuts
    print("Creating Start Menu entries...")
    try:
        app_link, uninstall_link = create_start_menu_folder(install_dir, exe_dest)
        created_items.append(app_link)
        created_items.append(uninstall_link)
    except Exception as e:
        print(f"ERROR: Could not create Start Menu entries: {e}")
        rollback_installation(install_dir, created_items)
        input("\nPress Enter to exit...")
        sys.exit(1)

    # Create desktop shortcut
    print("Creating desktop shortcut...")
    desktop_link = os.path.join(
        os.environ.get("PUBLIC", ""), "Desktop", f"{APP_NAME}.lnk"
    )
    create_shortcut(exe_dest, desktop_link, install_dir, exe_dest)
    created_items.append(desktop_link)

    # Register in Windows Add/Remove Programs
    print("Registering application...")
    if not register_app_in_registry(install_dir, exe_dest, uninstall_path):
        print("WARNING: Registry registration failed, but installation will continue.")

    # Fix permissions on user data directory (installer runs as admin)
    print("Fixing user data permissions...")
    fix_wol_app_permissions()

    # Register the host service (variant was chosen earlier)
    if service_variant:
        print()
        print(f"Installing host service ({service_variant})...")
        if not install_host_service(install_dir, service_variant):
            print("  WARNING: Host service installation failed. You can retry later:")
            exe_path = (os.path.join(install_dir, SERVICE_EXE_NAME)
                        if service_variant == "onefile"
                        else os.path.join(install_dir, SERVICE_DIR_NAME, SERVICE_EXE_NAME))
            print(f'    "{exe_path}" --install')
    else:
        print("\n  Host service skipped. You can install it later by running:\n"
              f'    "{os.path.join(install_dir, SERVICE_DIR_NAME, SERVICE_EXE_NAME)}" --install')

    # Summary
    print("\n" + "=" * 50)
    print("  Installation Complete!")
    print("=" * 50)
    print(f"\nInstall Location: {install_dir}")
    print(f"Start Menu: {APP_NAME}")
    print(f"Desktop Shortcut: {APP_NAME}")
    print("Uninstall via: Start Menu or Add/Remove Programs")
    print()

    # Launch app?
    response = input("Start Wake-on-LAN Manager now? [y]: ").lower()
    if response in ('', 'y'):
        # Launch without elevation so the app doesn't create admin-only files in .wol_app.
        # Use ShellExecute with "open" verb which runs under the standard user token.
        try:
            import ctypes
            SW_SHOWNORMAL = 1
            ctypes.windll.shell32.ShellExecuteW(
                None, "open", exe_dest, None, None, SW_SHOWNORMAL
            )
        except Exception:
            # Fallback: launch normally (may still be elevated, but permission fix in config.py will handle it)
            subprocess.Popen([exe_dest])

    input("\nPress Enter to exit...")


def _dispatch_custom_action(argv):
    """Dispatch a non-interactive custom action (called by Inno Setup).

    Returns an exit code. Used when the installer is launched with a leading
    ``--`` argument; otherwise the interactive terminal installer runs.
    """
    parser = argparse.ArgumentParser(prog="installer", add_help=False)
    parser.add_argument("--preinstall-cleanup", action="store_true")
    parser.add_argument("--install-service", nargs="?", const="onedir")
    parser.add_argument("--fix-permissions", action="store_true")
    parser.add_argument("--install-dir", default=None)
    parser.add_argument("--remove-data", action="store_true")
    parser.add_argument("--validate-config", default=None)
    parser.add_argument("--import-config", default=None)
    args = parser.parse_args(argv)

    default_dir = os.path.join(os.environ["ProgramFiles"], APP_INSTALL_DIR_NAME)

    if args.preinstall_cleanup:
        return cmd_preinstall_cleanup(args.install_dir or default_dir,
                                      args.remove_data)
    if args.install_service:
        return cmd_install_service(args.install_dir or default_dir,
                                   args.install_service)
    if args.fix_permissions:
        return cmd_fix_permissions()
    if args.validate_config is not None:
        return cmd_validate_config(args.validate_config)
    if args.import_config is not None:
        return cmd_import_config(args.import_config)
    return 2


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1].startswith("--"):
        sys.exit(_dispatch_custom_action(sys.argv[1:]))
    # Invoked directly (not by Inno Setup). This helper is normally launched
    # by the installer as a custom action; running it directly does nothing.
    try:
        print("Wake-on-LAN Manager installer helper.")
        print("This program is invoked automatically by the Inno Setup installer.")
        print("To install, run: Wake-on-LAN Manager WinInstaller.exe")
        input("\nPress Enter to exit...")
    except Exception:
        pass
