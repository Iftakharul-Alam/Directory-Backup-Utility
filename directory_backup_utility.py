"""Directory Backup Utility: local ZIP snapshots, verification, and safe restore."""
import csv
import hashlib
import json
import os
import queue
import re
import shutil
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

APP_DIR = Path.home() / '.directory_backup_utility'
CONFIG = APP_DIR / 'config.json'
LOG = APP_DIR / 'history.csv'
APP_DIR.mkdir(parents=True, exist_ok=True)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def valid_destination(source, destination):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if not source.is_dir():
        raise ValueError('Source must be an existing folder.')
    if source == destination or source in destination.parents or destination in source.parents:
        raise ValueError('Source and destination must not contain one another.')
    return source, destination


def backup(source, destination, keep=5, progress=None):
    source, destination = valid_destination(source, destination)
    destination.mkdir(parents=True, exist_ok=True)
    files = [p for p in source.rglob('*') if p.is_file() and not p.is_symlink()]
    files.sort()
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    name = f'backup_{stamp}.zip'
    target = destination / name
    temp = destination / (name + '.partial')
    manifest = {'source': str(source), 'created': datetime.now().isoformat(), 'files': {}}
    try:
        with zipfile.ZipFile(temp, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as z:
            for i, file in enumerate(files, 1):
                relative = file.relative_to(source).as_posix()
                z.write(file, relative)
                manifest['files'][relative] = {'size': file.stat().st_size, 'sha256': sha256_file(file)}
                if progress:
                    progress(i, len(files), relative)
            z.writestr('_backup_manifest.json', json.dumps(manifest, indent=2))
        with zipfile.ZipFile(temp) as z:
            bad = z.testzip()
            if bad:
                raise IOError('ZIP integrity check failed: ' + bad)
        temp.replace(target)
        archives = sorted(destination.glob('backup_*.zip'), key=lambda p: p.name, reverse=True)
        for old in archives[max(1, int(keep)):]:
            old.unlink()
        return target, len(files)
    except Exception:
        temp.unlink(missing_ok=True)
        raise


def verify(archive):
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise ValueError('Archive has a corrupted member.')
        manifest = json.loads(z.read('_backup_manifest.json'))
        for name, info in manifest['files'].items():
            h = hashlib.sha256()
            with z.open(name) as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b''):
                    h.update(chunk)
            if h.hexdigest() != info['sha256']:
                raise ValueError('Checksum mismatch: ' + name)
    return len(manifest['files'])


def restore(archive, destination, progress=None):
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        manifest = json.loads(z.read('_backup_manifest.json'))
        names = list(manifest['files'])
        # Reject path traversal and reserved manifest names before writing anything.
        for name in names:
            p = Path(name)
            if p.is_absolute() or '..' in p.parts or '\\' in name or ':' in name or name == '_backup_manifest.json':
                raise ValueError('Unsafe archive path: ' + name)
            out = (destination / p).resolve()
            if out != destination and destination not in out.parents:
                raise ValueError('Archive entry escapes destination: ' + name)
            if out.exists():
                raise FileExistsError('Restore would overwrite an existing file: ' + str(out))
        # Verify all checksums before extracting.
        verify(archive)
        for i, name in enumerate(names, 1):
            out = destination / name
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(name) as src, open(out, 'xb') as dst:
                shutil.copyfileobj(src, dst)
            if progress:
                progress(i, len(names), name)
    return len(names)


def append_history(action, path, status, details):
    new = not LOG.exists()
    with LOG.open('a', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        if new:
            writer.writerow(['timestamp', 'action', 'path', 'status', 'details'])
        writer.writerow([datetime.now().isoformat(timespec='seconds'), action, str(path), status, details])


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Directory Backup Utility')
        self.geometry('930x680')
        self.minsize(760, 560)
        self.events = queue.Queue()
        self.busy = False
        try:
            cfg = json.loads(CONFIG.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            cfg = {}
        self.source = tk.StringVar(value=cfg.get('source', ''))
        self.destination = tk.StringVar(value=cfg.get('destination', ''))
        self.keep = tk.IntVar(value=cfg.get('keep', 5))
        self.interval = tk.IntVar(value=cfg.get('interval', 0))
        self.last_run = time.monotonic()
        self.status = tk.StringVar(value='Ready. Select a source and a separate backup folder.')
        self.build_ui()
        self.after(150, self.poll)
        self.after(1000, self.schedule_tick)
        self.protocol('WM_DELETE_WINDOW', self.close)

    def build_ui(self):
        self.configure(bg='#eef3f9')
        style = ttk.Style(self)
        style.theme_use('clam')
        style.configure('TFrame', background='#eef3f9')
        style.configure('TLabel', background='#eef3f9', foreground='#14253e', font=('Arial', 10))
        style.configure('Header.TLabel', font=('Arial', 21, 'bold'))
        style.configure('TButton', padding=9, font=('Arial', 10))
        style.configure('TEntry', padding=7)
        style.configure('Treeview', rowheight=27)
        main = ttk.Frame(self, padding=22)
        main.pack(fill='both', expand=True)
        ttk.Label(main, text='Directory Backup Utility', style='Header.TLabel').pack(anchor='w')
        ttk.Label(main, text='Create verified ZIP snapshots and restore files safely.').pack(anchor='w', pady=(0, 18))
        form = ttk.LabelFrame(main, text='Backup Configuration', padding=12)
        form.pack(fill='x')
        for label, var in [('Source folder', self.source), ('Backup destination', self.destination)]:
            row = ttk.Frame(form)
            row.pack(fill='x', pady=5)
            ttk.Label(row, text=label, width=19).pack(side='left')
            ttk.Entry(row, textvariable=var).pack(side='left', fill='x', expand=True, padx=8)
            ttk.Button(row, text='Browse', command=lambda v=var: self.choose_folder(v)).pack(side='left')
        opts = ttk.Frame(form)
        opts.pack(fill='x', pady=7)
        ttk.Label(opts, text='Keep latest snapshots:').pack(side='left')
        ttk.Spinbox(opts, from_=1, to=100, textvariable=self.keep, width=5).pack(side='left', padx=8)
        ttk.Label(opts, text='Auto-backup interval (minutes, 0=off):').pack(side='left', padx=(22, 0))
        ttk.Spinbox(opts, from_=0, to=10080, textvariable=self.interval, width=7).pack(side='left', padx=8)
        actions = ttk.Frame(main)
        actions.pack(fill='x', pady=14)
        for title, callback in [('Backup Now', self.start_backup), ('Verify ZIP', self.start_verify), ('Restore ZIP', self.start_restore), ('Open Backups', self.open_backups), ('Export History', self.export_history)]:
            ttk.Button(actions, text=title, command=callback).pack(side='left', padx=(0, 7))
        self.progress = ttk.Progressbar(main, mode='determinate')
        self.progress.pack(fill='x')
        ttk.Label(main, textvariable=self.status).pack(anchor='w', pady=7)
        ttk.Label(main, text='Activity History', font=('Arial', 12, 'bold')).pack(anchor='w', pady=(8, 5))
        columns = ('time', 'action', 'status', 'details')
        self.table = ttk.Treeview(main, columns=columns, show='headings', height=12)
        for key, label, width in [('time', 'Timestamp', 155), ('action', 'Action', 90), ('status', 'Status', 90), ('details', 'Details', 450)]:
            self.table.heading(key, text=label)
            self.table.column(key, width=width, anchor='w')
        self.table.pack(fill='both', expand=True)
        self.refresh_history()
        ttk.Label(main, text='Auto-backup works only while this application is running. Restore never overwrites existing files.').pack(anchor='w', pady=(10, 0))

    def choose_folder(self, var):
        path = filedialog.askdirectory()
        if path:
            var.set(path)

    def save_config(self):
        CONFIG.write_text(json.dumps({'source': self.source.get(), 'destination': self.destination.get(), 'keep': self.keep.get(), 'interval': self.interval.get()}, indent=2), encoding='utf-8')

    def work(self, action, fn):
        if self.busy:
            return
        self.busy = True
        self.progress['value'] = 0
        self.status.set(action + ' in progress...')
        def run():
            try:
                result = fn(lambda done, total, name: self.events.put(('progress', done, total, name)))
                self.events.put(('done', action, result))
            except Exception as exc:
                self.events.put(('error', action, str(exc)))
        threading.Thread(target=run, daemon=True).start()

    def start_backup(self):
        try:
            self.save_config()
            src, dest = valid_destination(self.source.get(), self.destination.get())
            keep = self.keep.get()
            if keep < 1:
                raise ValueError('Retention must be at least 1.')
        except (ValueError, OSError, tk.TclError) as exc:
            messagebox.showerror('Configuration error', str(exc))
            return
        self.last_run = time.monotonic()
        self.work('Backup', lambda cb: backup(src, dest, keep, cb))

    def start_verify(self):
        path = filedialog.askopenfilename(filetypes=[('ZIP backup', '*.zip')])
        if path:
            self.work('Verify', lambda cb: (path, verify(path)))

    def start_restore(self):
        path = filedialog.askopenfilename(filetypes=[('ZIP backup', '*.zip')])
        if not path:
            return
        dest = filedialog.askdirectory(title='Select EMPTY restore folder')
        if not dest:
            return
        if any(Path(dest).iterdir()):
            messagebox.showerror('Restore blocked', 'Choose an empty folder to prevent accidental file conflicts.')
            return
        if not messagebox.askyesno('Confirm restore', f'Restore backup into:\n{dest}?'):
            return
        self.work('Restore', lambda cb: (dest, restore(path, dest, cb)))

    def open_backups(self):
        path = Path(self.destination.get()).expanduser()
        if not path.is_dir():
            messagebox.showinfo('Backup folder', 'Choose a valid backup destination first.')
            return
        messagebox.showinfo('Backup folder', 'Your backups are located at:\n' + str(path.resolve()))

    def export_history(self):
        if not LOG.exists():
            messagebox.showinfo('No history', 'There is no history to export yet.')
            return
        dest = filedialog.asksaveasfilename(defaultextension='.csv', filetypes=[('CSV', '*.csv')])
        if dest:
            shutil.copyfile(LOG, dest)
            self.status.set('History exported: ' + dest)

    def refresh_history(self):
        for item in self.table.get_children():
            self.table.delete(item)
        if LOG.exists():
            with LOG.open(newline='', encoding='utf-8') as f:
                for row in list(csv.DictReader(f))[-300:][::-1]:
                    self.table.insert('', 'end', values=(row['timestamp'], row['action'], row['status'], row['details']))

    def poll(self):
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == 'progress':
                    _, done, total, name = event
                    self.progress['value'] = 100 * done / max(1, total)
                    self.status.set(f'{done}/{total} files: {name[:90]}')
                elif event[0] == 'done':
                    _, action, result = event
                    self.busy = False
                    self.progress['value'] = 100
                    path, count = result
                    append_history(action, path, 'SUCCESS', f'{count} files')
                    self.status.set(f'{action} completed: {count} files — {path}')
                    self.refresh_history()
                    messagebox.showinfo('Completed', self.status.get())
                elif event[0] == 'error':
                    _, action, detail = event
                    self.busy = False
                    append_history(action, '', 'FAILED', detail)
                    self.status.set(f'{action} failed: {detail}')
                    self.refresh_history()
                    messagebox.showerror('Operation failed', detail)
        except queue.Empty:
            pass
        self.after(150, self.poll)

    def schedule_tick(self):
        try:
            interval = self.interval.get()
            if interval > 0 and not self.busy and time.monotonic() - self.last_run >= interval * 60:
                self.start_backup()
        except (ValueError, tk.TclError):
            pass
        self.after(1000, self.schedule_tick)

    def close(self):
        if self.busy and not messagebox.askyesno('Backup in progress', 'An operation is running. Closing now may leave a partial restore. Close anyway?'):
            return
        try:
            self.save_config()
        except (ValueError, tk.TclError):
            pass
        self.destroy()


if __name__ == '__main__':
    App().mainloop()
