"""Per-user installer. Never removes user flight saves or settings."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

PACKAGE = 'msfs-autosave'
OWNER = 'msfs-autosave-plugin-v1'
COMMUNITY_NAMES = ('community', 'community2024')
SIMULATORS = (
    ('2024', 'Microsoft Flight Simulator 2024', 'Microsoft.Limitless_8wekyb3d8bbwe', '2537590'),
    ('2020', 'Microsoft Flight Simulator', 'Microsoft.FlightSimulator_8wekyb3d8bbwe', '1250410'),
)


def wine_host_root():
    if sys.platform == 'win32' and hasattr(ctypes.WinDLL('ntdll'), 'wine_get_version'):
        return Path('Z:/')
    return None


HOST_ROOT = wine_host_root()
PAYLOAD_FILES = (
    Path('modules/Autosave.wasm'),
    Path('InGamePanels/InGamePanel_Autosave.spb'),
    Path('html_ui/InGamePanels/Autosave/Autosave.html'),
    Path('html_ui/InGamePanels/Autosave/Autosave.js'),
    Path('html_ui/InGamePanels/Autosave/Autosave.css'),
    Path('html_ui/icons/toolbar/ICON_TOOLBAR_MSFS_AUTOSAVE.svg'),
    Path('layout.json'),
    Path('manifest.json'),
)
LEGACY_ICON = Path('html_ui/Textures/Menu/toolbar/ICON_TOOLBAR_MSFS_AUTOSAVE.svg')
MANAGED_FILES = PAYLOAD_FILES + (LEGACY_ICON,)


def input_path(value):
    value = os.path.expandvars(value.strip().strip('"'))
    if HOST_ROOT is not None and value.startswith('/') and not value.startswith('//'):
        return HOST_ROOT / value.lstrip('/')
    if HOST_ROOT is not None and value.startswith('~/'):
        return proton_home() / value[2:]
    return Path(value).expanduser()


def proton_home():
    home = os.environ.get('HOME', '')
    return HOST_ROOT / (home.lstrip('/') if home.startswith('/') else 'home/deck')


def steam_libraries():
    home = proton_home()
    roots = [home / '.local/share/Steam', home / '.steam/steam']
    for variable in ('STEAM_COMPAT_CLIENT_INSTALL_PATH', 'XDG_DATA_HOME'):
        value = os.environ.get(variable, '')
        if value:
            path = input_path(value)
            if path.is_absolute():
                roots.insert(0, path / 'Steam' if variable == 'XDG_DATA_HOME' else path)
    libraries = dict.fromkeys(roots)
    for root in libraries.copy():
        try:
            data = (root / 'steamapps/libraryfolders.vdf').read_text(encoding='utf-8-sig')
        except (OSError, UnicodeError):
            continue
        for value in re.findall(r'^\s*"path"\s*"([^"]+)"', data, re.MULTILINE):
            path = input_path(value.replace('\\\\', '\\'))
            if path.is_absolute():
                libraries[path] = None
    return libraries


def configured_content():
    roaming = os.environ.get('APPDATA')
    local = os.environ.get('LOCALAPPDATA')
    libraries = steam_libraries() if HOST_ROOT is not None else ()
    compat_data = os.environ.get('STEAM_COMPAT_DATA_PATH', '')
    for version, steam, store, app_id in SIMULATORS:
        if roaming:
            yield version, Path(roaming) / steam
        if local:
            yield version, Path(local) / 'Packages' / store / 'LocalCache'
        if HOST_ROOT is not None:
            prefixes = [root / 'steamapps/compatdata' / app_id for root in libraries]
            if compat_data:
                active_prefix = input_path(compat_data)
                if active_prefix.is_absolute() and active_prefix.name == app_id:
                    prefixes.insert(0, active_prefix)
            for prefix in dict.fromkeys(prefixes):
                yield version, prefix / 'pfx/drive_c/users/steamuser/AppData/Roaming' / steam


def configured_packages(config_dir):
    try:
        raw = (config_dir / 'UserCfg.opt').read_bytes()
        text = raw.decode('utf-16') if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else raw.decode('utf-8-sig')
        match = re.search(r'^\s*InstalledPackagesPath\s+"([^"]+)"', text, re.MULTILINE)
        if match:
            content = input_path(match[1])
            windows_path = PureWindowsPath(os.path.expandvars(match[1]))
            if HOST_ROOT is not None and windows_path.drive.lower() == 'c:' and windows_path.is_absolute():
                for parent in config_dir.parents:
                    if parent.name.lower() == 'drive_c' and parent.parent.name.lower() == 'pfx':
                        content = parent.joinpath(*windows_path.parts[1:])
                        break
            if content.is_absolute() and content.is_dir():
                return content
    except (OSError, UnicodeError, RuntimeError, ValueError):
        pass
    return None


def registered_content():
    for version, config_dir in configured_content():
        content = configured_packages(config_dir)
        if content is not None:
            yield version, content


def detect_content():
    for version, content in registered_content():
        try:
            community = community_path(str(content))
        except ValueError:
            continue
        if version == '2024' or community.name.lower() == 'community':
            return version, content
    return None


def community_path(value):
    try:
        base = input_path(value)
    except RuntimeError as exc:
        raise ValueError('Choose an existing MSFS root folder.') from exc
    if not base.is_absolute() or not base.is_dir():
        raise ValueError('Choose an existing MSFS root folder.')
    if base.name.lower() in COMMUNITY_NAMES:
        return base
    for content in (base, base / 'Packages'):
        for name in ('Community', 'Community2024'):
            if (content / name).is_dir():
                return content / name
    raise ValueError('Choose the MSFS root folder configured in the simulator.')


def identify_location(value):
    try:
        base = input_path(value)
    except RuntimeError as exc:
        raise ValueError('Choose an existing MSFS root folder.') from exc
    if base.is_absolute():
        for version, steam, _, _ in SIMULATORS:
            if base.name.casefold() == steam.casefold():
                content = configured_packages(base)
                if content is not None:
                    community = community_path(str(content))
                    if version == '2024' or community.name.lower() == 'community':
                        return version, community
    community = community_path(value)
    content = community.parent
    if community.name.lower() == 'community2024':
        return '2024', community
    for version, registered in registered_content():
        try:
            if content == registered or content.samefile(registered):
                return version, community
        except OSError:
            continue
    if any((content / name).is_dir() for name in ('Community2024', 'Official2024', 'Official2020')):
        return '2024', community
    if (content / 'Official').is_dir():
        return '2020', community
    raise ValueError('Could not identify the MSFS version. Choose the MSFS root folder configured in the simulator.')


def redirected(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def owned(target):
    marker = target / 'installer-owner.json'
    try:
        return not redirected(marker) and json.loads(marker.read_text()) == {'owner': OWNER}
    except (OSError, ValueError):
        return False


def package_directories(target):
    parents = {target / parent for file in MANAGED_FILES for parent in file.parents}
    return sorted(parents, key=lambda path: len(path.parts), reverse=True)


def install_plugin(payload, target):
    if any(not (payload / file).is_file() for file in PAYLOAD_FILES):
        raise ValueError('The built Autosave package is missing. Build it with the MSFS Package Tool.')
    expected = {file.as_posix().lower() for file in PAYLOAD_FILES[:-2]}
    try:
        layout = json.loads((payload / 'layout.json').read_text(encoding='utf-8-sig'))
        assets = {file['path'].replace('\\', '/').lower() for file in layout['content']}
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError('The Autosave package layout is invalid.') from exc
    if assets != expected:
        raise ValueError('The Autosave package layout does not match the installer payload.')
    target.mkdir(exist_ok=True)
    (target / 'installer-owner.json').write_text(json.dumps({'owner': OWNER}), encoding='utf-8')
    for file in PAYLOAD_FILES:
        destination = target / file
        destination.parent.mkdir(exist_ok=True, parents=True)
        shutil.copy2(payload / file, destination)
    (target / LEGACY_ICON).unlink(missing_ok=True)


def uninstall_plugin(target):
    for file in reversed(MANAGED_FILES):
        (target / file).unlink(missing_ok=True)
    (target / 'installer-owner.json').unlink(missing_ok=True)
    for directory in package_directories(target):
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()


def clipboard_text(widget):
    try:
        return widget.clipboard_get()
    except tk.TclError:
        if sys.platform != 'win32':
            return ''
    user = ctypes.windll.user32
    kernel = ctypes.windll.kernel32
    user.GetClipboardData.argtypes = (wintypes.UINT,)
    user.GetClipboardData.restype = wintypes.HANDLE
    kernel.GlobalLock.argtypes = (wintypes.HGLOBAL,)
    kernel.GlobalLock.restype = ctypes.c_void_p
    kernel.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
    if not user.OpenClipboard(None):
        return ''
    try:
        handle = user.GetClipboardData(13)  # CF_UNICODETEXT
        address = kernel.GlobalLock(handle) if handle else None
        if not address:
            return ''
        try:
            return ctypes.wstring_at(address)
        finally:
            kernel.GlobalUnlock(handle)
    finally:
        user.CloseClipboard()


def add_path_paste(entry, status):
    def paste(_event=None, *, replace=False):
        text = clipboard_text(entry).strip()
        if text:
            if replace:
                entry.delete(0, 'end')
            elif entry.selection_present():
                entry.delete('sel.first', 'sel.last')
            entry.insert('insert', text)
            entry.focus_set()
        else:
            status.set('No text is available on the clipboard.')
        return 'break'

    for sequence in ('<Control-Key-v>', '<Control-Key-V>', '<Shift-Insert>'):
        entry.bind(sequence, paste)
    return paste


def browse_proton(parent, initial):
    dialog = tk.Toplevel(parent)
    dialog.title('Choose MSFS root folder')
    dialog.transient(parent)
    frame = ttk.Frame(dialog, padding=12)
    frame.pack(fill='both', expand=True)
    address = tk.StringVar()
    status = tk.StringVar()
    current = initial
    selected = None
    paths = []

    top = ttk.Frame(frame)
    top.pack(fill='x')
    entry = ttk.Entry(top, textvariable=address, width=65)
    entry.pack(side='left', fill='x', expand=True)
    add_path_paste(entry, status)
    contents = ttk.Frame(frame)
    contents.pack(fill='both', expand=True, pady=8)
    folders = tk.Listbox(contents, height=14, exportselection=False)
    scrollbar = ttk.Scrollbar(contents, orient='vertical', command=folders.yview)
    folders.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side='right', fill='y')
    folders.pack(side='left', fill='both', expand=True)

    def show(path):
        nonlocal current, paths
        try:
            items = sorted((child for child in path.iterdir() if child.is_dir()), key=lambda child: child.name.casefold())
        except OSError:
            status.set('Could not open that folder.')
            return
        paths = items
        current = path
        address.set(str(path))
        folders.delete(0, 'end')
        for child in paths:
            folders.insert('end', child.name)
        status.set('')

    def go(_event=None):
        try:
            path = input_path(address.get())
            if path.is_absolute():
                show(path)
                return
        except (RuntimeError, ValueError):
            pass
        status.set('Enter an absolute folder path.')

    def highlighted():
        indices = folders.curselection()
        return paths[indices[0]] if indices else current

    def choose():
        nonlocal selected
        selected = str(highlighted())
        dialog.destroy()

    ttk.Button(top, text='Go', command=go).pack(side='left', padx=(6, 0))
    ttk.Button(top, text='Up', command=lambda: show(current.parent)).pack(side='left', padx=(6, 0))
    entry.bind('<Return>', go)
    folders.bind('<Double-1>', lambda _: show(highlighted()))
    folders.bind('<Return>', lambda _: show(highlighted()))
    ttk.Label(frame, textvariable=status).pack(anchor='w')
    bottom = ttk.Frame(frame)
    bottom.pack(fill='x', pady=(6, 0))
    ttk.Button(bottom, text='Select folder', command=choose).pack(side='right')
    ttk.Button(bottom, text='Cancel', command=dialog.destroy).pack(side='right', padx=6)
    dialog.bind('<Escape>', lambda _: dialog.destroy())
    show(initial)
    dialog.wait_visibility()
    dialog.grab_set()
    entry.focus_set()
    parent.wait_window(dialog)
    return selected


class Installer:
    def __init__(self, root):
        self.root = root
        root.title('MSFS Autosave Setup')
        root.resizable(False, False)
        self.assets = Path(getattr(sys, '_MEIPASS', Path(__file__).parent))
        icon = self.assets / 'setup.ico'
        if sys.platform == 'win32' and icon.is_file():
            try:
                root.iconbitmap(default=str(icon))
            except tk.TclError:
                pass
        frame = ttk.Frame(root, padding=24)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='MSFS Autosave', font=('Segoe UI', 18, 'bold')).pack(anchor='w')
        ttk.Label(frame, text='Install the Autosave add-on in Microsoft Flight Simulator.\n'
                             'Works with MSFS 2024 and MSFS 2020.').pack(anchor='w', pady=8)
        detected = detect_content()
        self.path = tk.StringVar(value=str(detected[1]) if detected else '')
        self.location = tk.StringVar(value=f'MSFS {detected[0]} discovered' if detected else 'No MSFS found')
        self.status = tk.StringVar()
        ttk.Label(frame, text='MSFS root folder').pack(anchor='w', pady=(12, 4))
        entry = ttk.Entry(frame, textvariable=self.path, width=75, exportselection=False)
        entry.pack(fill='x')
        ttk.Label(frame, textvariable=self.location).pack(anchor='w', pady=(4, 0))
        path_buttons = ttk.Frame(frame)
        path_buttons.pack(fill='x', pady=8)
        ttk.Button(path_buttons, text='Browse…', command=self.browse).pack(side='left')
        paste = add_path_paste(entry, self.status)
        ttk.Button(path_buttons, text='Paste', command=lambda: paste(replace=True)).pack(side='left', padx=6)
        ttk.Label(frame, textvariable=self.status, wraplength=550).pack(anchor='w', pady=8)
        self.progress = ttk.Progressbar(frame, maximum=100, length=550)
        self.progress.pack(fill='x', pady=12)
        row = ttk.Frame(frame)
        row.pack(fill='x')
        self.install_button = ttk.Button(row, text='Install', command=lambda: self.action(False))
        self.install_button.pack(side='left', padx=(0, 10))
        self.uninstall_button = ttk.Button(row, text='Uninstall', command=lambda: self.action(True))
        ttk.Label(frame, text='Developed by Artem Ovechko 2026. GNU GPL license').pack(anchor='w', pady=(20, 0))
        self.busy = False
        self.show_location(discovered=detected is not None)
        self.path.trace_add('write', self.show_location)
        root.protocol('WM_DELETE_WINDOW', lambda: None if self.busy else root.destroy())

    def update_buttons(self):
        try:
            installed = self.target is not None and not redirected(self.target) and owned(self.target)
        except OSError:
            installed = False
        state = 'normal' if self.target is not None and not self.busy else 'disabled'
        self.install_button.configure(text='Reinstall' if installed else 'Install', state=state)
        self.uninstall_button.configure(state=state)
        if installed:
            self.uninstall_button.pack(side='left')
        else:
            self.uninstall_button.pack_forget()

    def show_location(self, *_, discovered=False):
        self.progress['value'] = 0
        self.status.set('')
        try:
            version, community = identify_location(self.path.get())
            self.target = community / PACKAGE
            self.location.set(f'MSFS {version}' + (' discovered' if discovered else ''))
        except (OSError, ValueError):
            self.location.set('No MSFS found')
            self.target = None
        self.update_buttons()

    def browse(self):
        try:
            current = input_path(self.path.get())
            if not current.is_absolute() or not current.is_dir():
                current = None
        except (OSError, RuntimeError, ValueError):
            current = None
        if HOST_ROOT is not None:
            home = proton_home()
            selected = browse_proton(self.root, current or (home if home.is_dir() else HOST_ROOT))
        else:
            selected = filedialog.askdirectory(parent=self.root, title='Choose MSFS root folder',
                                               initialdir=str(current) if current else None)
        if selected:
            self.path.set(selected)

    def advance(self, value, status):
        self.progress['value'] = value
        self.status.set(status)
        self.root.update_idletasks()

    def action(self, uninstall):
        self.busy = True
        self.update_buttons()
        try:
            version, community = identify_location(self.path.get())
            target = community / PACKAGE
            self.advance(10, f'Checking MSFS {version} installation…')
            if redirected(target) or (target.exists() and not owned(target)):
                raise ValueError('This folder is not owned by this installer. No files were changed.')
            if any(redirected(path) for path in package_directories(target) + [target / file for file in MANAGED_FILES]):
                raise ValueError('An installation file or folder points to another location.')
            if uninstall:
                if not target.exists():
                    self.advance(100, 'No installation found at this path.')
                    return
                uninstall_plugin(target)
                self.advance(100, f'Uninstalled from MSFS {version}.')
                return
            payload = self.assets / 'payload'
            install_plugin(payload, target)
            self.advance(100, f'Installed for MSFS {version}. Restart MSFS and open Autosave from the in-flight toolbar.')
        except ValueError as exc:
            self.advance(0, str(exc))
            messagebox.showerror('MSFS Autosave Setup', str(exc))
        except OSError as exc:
            status = 'Operation incomplete. Close Microsoft Flight Simulator, then retry.'
            self.advance(0, status)
            messagebox.showerror('MSFS Autosave Setup', f'{status}\n\n{exc.strerror or "File operation failed."}')
        finally:
            self.busy = False
            self.update_buttons()


if __name__ == '__main__':
    if sys.platform != 'win32':
        raise SystemExit('The installer requires Windows.')
    root = tk.Tk()
    Installer(root)
    root.mainloop()
