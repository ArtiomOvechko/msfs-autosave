import json
import os
from pathlib import Path
import sys
import time
from datetime import datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from scheduler import Scheduler
from simconnect import SimConnect
from snapshot import DEFAULT_SAVE_TIME, DEFAULT_SAVE_WEATHER, finalize_snapshot, metadata_path, needs_live_time


class App:
    def __init__(self, root):
        self.root = root
        root.title('MSFS Autosave')
        root.resizable(False, False)
        self.config_dir = Path(os.environ['LOCALAPPDATA']) / 'MSFS2020Autosave'
        self.config_file = self.config_dir / 'settings.json'
        try:
            config = json.loads(self.config_file.read_text(encoding='utf-8'))
            if not isinstance(config, dict):
                config = {}
        except (OSError, ValueError):
            config = {}
        self.enabled = tk.BooleanVar(value=bool(config.get('enabled', True)))
        self.increment = tk.BooleanVar(value=bool(config.get('increment', False)))
        self.save_time = tk.BooleanVar(value=bool(config.get('save_time', DEFAULT_SAVE_TIME)))
        self.save_weather = tk.BooleanVar(value=bool(config.get('save_weather', DEFAULT_SAVE_WEATHER)))
        try:
            interval = max(1, min(60, int(config.get('minutes', 5))))
        except (TypeError, ValueError):
            interval = 5
        self.minutes = tk.IntVar(value=interval)
        self.folder = tk.StringVar(value=config.get('folder') or str(Path.home() / 'Documents' / 'MSFS Autosaves'))
        self.status = tk.StringVar(value='Connecting to Microsoft Flight Simulator…')
        self.last_save = tk.StringVar(value='No saves this session')
        self.policy_status = tk.StringVar(value='Snapshotting is optional. Exact Live Weather snapshots are unsupported.')
        menu = tk.Menu(root)
        settings = tk.Menu(menu, tearoff=False)
        settings.add_checkbutton(label='Enable autosave', variable=self.enabled, command=self.changed)
        settings.add_command(label='Interval (1–60 minutes)…', command=self.interval_dialog)
        settings.add_checkbutton(label='Increment saves', variable=self.increment, command=self.changed)
        settings.add_separator()
        settings.add_checkbutton(label='Snapshot time (off: current time on restore)',
                                 variable=self.save_time, command=self.changed)
        settings.add_checkbutton(label='Snapshot weather (off: Live Weather on restore)',
                                 variable=self.save_weather, command=self.changed)
        settings.add_separator()
        settings.add_command(label='Choose save folder…', command=self.choose_folder)
        menu.add_cascade(label='Settings', menu=settings)
        root.config(menu=menu)
        frame = ttk.Frame(root, padding=24)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='MSFS Autosave', font=('Segoe UI', 18, 'bold')).pack(anchor='w')
        ttk.Checkbutton(frame, text='Enable autosave', variable=self.enabled, command=self.changed).pack(anchor='w', pady=(20, 12))
        ttk.Label(frame, text='Autosave interval (minutes)').pack(anchor='w')
        tk.Scale(frame, from_=1, to=60, orient='horizontal', variable=self.minutes,
                 length=400, command=lambda _: self.changed()).pack(fill='x')
        ttk.Checkbutton(frame, text='Increment saves (keep each save)', variable=self.increment,
                        command=self.changed).pack(anchor='w', pady=12)
        ttk.Label(frame, text='Off: overwrite Autosave.FLT   •   On: timestamped files').pack(anchor='w')
        ttk.Checkbutton(frame, text='Snapshot time', variable=self.save_time,
                        command=self.changed).pack(anchor='w', pady=(12, 0))
        ttk.Checkbutton(frame, text='Snapshot weather', variable=self.save_weather,
                        command=self.changed).pack(anchor='w', pady=(6, 0))
        ttk.Label(frame, text='Turn off to restore with current time and/or Live Weather.\nKeep this app running when loading a save for current time.', wraplength=430).pack(anchor='w', pady=6)
        ttk.Label(frame, text='Local save folder').pack(anchor='w', pady=(20, 4))
        ttk.Entry(frame, textvariable=self.folder, width=58, state='readonly').pack(fill='x')
        ttk.Button(frame, text='Choose save folder…', command=self.choose_folder).pack(anchor='w', pady=6)
        ttk.Separator(frame).pack(fill='x', pady=14)
        ttk.Label(frame, textvariable=self.status, wraplength=430).pack(anchor='w')
        ttk.Label(frame, textvariable=self.last_save, wraplength=430).pack(anchor='w', pady=8)
        ttk.Label(frame, textvariable=self.policy_status, wraplength=430).pack(anchor='w', pady=8)
        ttk.Button(frame, text='Exit', command=self.close).pack(anchor='e')
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.sim = SimConnect()
        self.scheduler = Scheduler()
        self.previous = time.monotonic()
        self.retry_at = 0
        self.pending = None
        self.live_time_restore = None
        self.config_error = None
        self.save_config()
        self.tick()

    def save_config(self):
        try:
            self.config_dir.mkdir(parents=True, exist_ok=True)
            temporary = self.config_file.with_suffix('.tmp')
            temporary.write_text(json.dumps(dict(enabled=self.enabled.get(), increment=self.increment.get(),
                minutes=self.minutes.get(), folder=self.folder.get(), save_time=self.save_time.get(),
                save_weather=self.save_weather.get()), indent=2), encoding='utf-8')
            temporary.replace(self.config_file)
            self.config_error = None
        except OSError as exc:
            self.config_error = f'Could not save settings: {exc}'

    def changed(self):
        if hasattr(self, 'scheduler'):
            self.scheduler.reset()
            self.save_config()

    def choose_folder(self):
        chosen = filedialog.askdirectory(initialdir=self.folder.get())
        if chosen:
            self.folder.set(chosen)
            self.changed()

    def interval_dialog(self):
        dialog = tk.Toplevel(self.root)
        dialog.title('Autosave interval')
        dialog.resizable(False, False)
        ttk.Label(dialog, text='Interval in minutes', padding=12).pack()
        tk.Scale(dialog, from_=1, to=60, orient='horizontal', length=360,
                 variable=self.minutes, command=lambda _: self.changed()).pack(padx=12)
        ttk.Button(dialog, text='Done', command=dialog.destroy).pack(pady=12)

    def tick(self):
        now = time.monotonic()
        elapsed, self.previous = min(now - self.previous, 2), now
        try:
            if not self.sim.handle.value:
                if now >= self.retry_at:
                    self.retry_at = now + 5
                    self.sim.connect()
                    self.scheduler.reset()
            if self.sim.handle.value:
                self.sim.poll()
                for loaded in self.sim.loaded_flights:
                    self.scheduler.reset()
                    self.live_time_restore = (loaded, now + 2) if needs_live_time(loaded) else None
                self.sim.loaded_flights.clear()
                if self.live_time_restore and self.sim.running:
                    loaded, due = self.live_time_restore
                    if now >= due:
                        self.live_time_restore = None
                        if needs_live_time(loaded):
                            self.sim.use_current_time()
                            self.policy_status.set('Current date/time requested for the restored flight (to the nearest minute).')
                if self.pending:
                    path, before, deadline, options, observed, stable_since = self.pending
                    current = self.fingerprint(path)
                    if now >= deadline:
                        self.pending = None
                        self.last_save.set('Save was requested, but file creation and restore settings were not confirmed. Check the save folder.')
                    elif current is not None and current != before and current[1] > 0:
                        if current != observed:
                            self.pending = (path, before, deadline, options, current, now)
                        elif now - stable_since >= 1:
                            self.pending = None
                            try:
                                warning = finalize_snapshot(path, **options)
                                self.last_save.set(f'Saved: {path.name} at {datetime.now():%H:%M:%S}')
                                self.policy_status.set(warning or 'Restore policy saved: current time and Live Weather as selected.')
                            except (OSError, ValueError, UnicodeError) as exc:
                                self.last_save.set(f'Flight file saved, but restore settings could not be applied: {exc}')
                if self.enabled.get() and self.sim.running and not self.sim.paused:
                    remaining = max(0, int(self.minutes.get() * 60 - self.scheduler.elapsed))
                    self.status.set(f'Connected • next autosave in {remaining // 60}:{remaining % 60:02d}')
                else:
                    self.status.set('Autosave disabled' if not self.enabled.get() else 'Waiting for an unpaused flight')
                if not self.pending and not self.live_time_restore and self.scheduler.tick(elapsed, self.enabled.get(), self.sim.running,
                                                            self.sim.paused, self.minutes.get()):
                    folder = Path(self.folder.get())
                    folder.mkdir(parents=True, exist_ok=True)
                    name = f'Autosave-{datetime.now():%Y%m%d-%H%M%S-%f}.FLT' if self.increment.get() else 'Autosave.FLT'
                    path = folder / name
                    before = self.fingerprint(path)
                    metadata_path(path).unlink(missing_ok=True)
                    self.sim.save(path)
                    options = dict(save_time=self.save_time.get(), save_weather=self.save_weather.get())
                    self.pending = (path, before, now + 20, options, None, now)
                    self.last_save.set('Save requested; waiting for the local file…')
        except (OSError, RuntimeError, UnicodeError) as exc:
            self.sim.close()
            self.pending = None
            self.live_time_restore = None
            self.scheduler.reset()
            self.retry_at = now + 5
            self.status.set(f'{exc}. Retrying in 5 seconds.')
        if self.config_error:
            self.status.set(self.config_error)
        self.root.after(250, self.tick)

    @staticmethod
    def fingerprint(path):
        try:
            stat = path.stat()
            return stat.st_mtime_ns, stat.st_size
        except OSError:
            return None

    def close(self):
        self.save_config()
        self.sim.close()
        self.root.destroy()


def main():
    # One process prevents simultaneous writes to the overwrite file/settings.
    import ctypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel.CreateMutexW(None, False, 'Local\\MSFS2020Autosave')
    root = tk.Tk()
    if not mutex or ctypes.get_last_error() == 183:
        root.withdraw()
        messagebox.showinfo('MSFS Autosave', 'MSFS Autosave is already running, or could not acquire its application lock.')
        root.destroy()
        return
    App(root)
    root.mainloop()
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel.CloseHandle(mutex)


if __name__ == '__main__':
    if sys.platform != 'win32':
        raise SystemExit('This utility requires Windows and Microsoft Flight Simulator.')
    main()
