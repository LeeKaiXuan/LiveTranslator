"""LiveTranslator launcher — create, edit, start and stop configs in one window.

Each started config runs in its own process with its own subtitles. Closing
the launcher leaves them running.
"""

import argparse
import subprocess
import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Optional

from core import instance
from core.config import AppConfig, save_config
from core.types import AudioSourceType
from ui.settings_panel import SettingsPanel, merge

REFRESH_MS = 1000
QUICK_REFRESH_MS = 200  # what should react to the user at once
STOP_TIMEOUT_S = 20


def without_geometry(config: AppConfig) -> dict:
    """Everything but the subtitle position, which changes as they are dragged."""
    return config.model_dump(
        exclude={"display": {"width", "height", "position_x", "position_y"}}
    )


class Launcher:
    def __init__(self, root: tk.Tk, select: Optional[Path] = None) -> None:
        self._root = root
        self._configs: dict[str, Optional[AppConfig]] = {}  # path -> None if unreadable
        self._panels: dict[str, SettingsPanel] = {}  # kept, so edits survive switching
        self._shown: Optional[SettingsPanel] = None
        self._tab = 0
        self._read_cache: dict[Path, tuple] = {}
        self._processes: dict[str, subprocess.Popen] = {}
        self._stopping: dict[str, float] = {}  # path -> when to give up

        root.title("LiveTranslator")
        root.geometry("1010x640")
        root.minsize(900, 480)
        icon = instance.ROOT / "assets" / "icon.ico"
        if icon.exists():
            root.iconbitmap(default=str(icon))
        root.protocol("WM_DELETE_WINDOW", self._close)

        frame = ttk.Frame(root, padding=12)
        frame.pack(fill=tk.BOTH, expand=True)
        self._message = ttk.Label(frame)
        self._message.pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))
        left = ttk.Frame(frame)
        left.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 12))
        self._build_configs(left)
        right = ttk.Frame(frame)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._build_settings(right)

        self.refresh()
        self._select(self._first_choice(select))
        self._list.focus_set()
        self._root.after(REFRESH_MS, self._tick)
        self._root.after(QUICK_REFRESH_MS, self._quick_tick)

    def _build_configs(self, frame: ttk.Frame) -> None:
        # Packed bottom-up, so that the list is what shrinks with the window
        new = ttk.LabelFrame(frame, text="New config", padding=8)
        new.pack(side=tk.BOTTOM, fill=tk.X, pady=(12, 0))
        self._new_hint = ttk.Label(new, foreground="gray")
        self._new_hint.pack(anchor=tk.W, pady=(0, 6))
        self._new_name = tk.StringVar()
        name_box = ttk.Entry(new, textvariable=self._new_name)
        name_box.pack(side=tk.LEFT, fill=tk.X, expand=True)
        name_box.bind("<Return>", lambda _e: self.create())
        ttk.Button(new, text="Create", command=self.create).pack(side=tk.LEFT, padx=(8, 0))

        bar = ttk.Frame(frame)
        bar.pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))
        self._start_button = ttk.Button(bar, text="Start", command=self.start)
        self._start_button.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._stop_button = ttk.Button(bar, text="Stop", command=self.stop)
        self._stop_button.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 0))

        self._list = ttk.Treeview(frame, columns=("port", "status"), selectmode="browse")
        for column, title, width in (
            ("#0", "Config", 160), ("port", "Port", 55), ("status", "Status", 85),
        ):
            self._list.heading(column, text=title, anchor=tk.W)
            self._list.column(column, width=width, anchor=tk.W)
        self._list.tag_configure("running", foreground="#1a7f37")
        self._list.pack(fill=tk.BOTH, expand=True)
        self._list.bind("<<TreeviewSelect>>", self._on_select)
        self._list.bind("<Double-1>", self._on_double_click)
        self._list.bind("<Return>", lambda _e: self.start())

    def _build_settings(self, frame: ttk.Frame) -> None:
        bar = ttk.Frame(frame)
        bar.pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))
        self._apply_button = ttk.Button(bar, text="Apply", command=self.apply)
        self._apply_button.pack(side=tk.RIGHT)
        self._revert_button = ttk.Button(bar, text="Revert", command=self.revert)
        self._revert_button.pack(side=tk.RIGHT, padx=8)
        self._changed_label = ttk.Label(bar, foreground="gray")
        self._changed_label.pack(side=tk.LEFT)
        self._panel_area = ttk.Frame(frame)
        self._panel_area.pack(fill=tk.BOTH, expand=True)
        self._panel_area.pack_propagate(False)  # tabs must not resize the window

    # -- state --------------------------------------------------------------

    def _tick(self) -> None:
        self.refresh()
        if not self._selected():  # its file was deleted
            self._select(self._first_choice(None))
        for key, process in list(self._processes.items()):
            code = process.poll()
            if code is not None:
                del self._processes[key]
                if code != 0:
                    self._say(f"{Path(key).name} stopped unexpectedly; see the logs folder", True)
        for key, deadline in list(self._stopping.items()):
            name = Path(key).stem
            if not self._is_running(key):
                del self._stopping[key]
                self._say(f"Stopped {name}.")
            elif time.monotonic() > deadline:
                del self._stopping[key]
                self._say(f"{name} does not respond; quit it from its tray icon", True)
            else:  # again, in case it was not listening yet
                instance.send(Path(key), instance.STOP)
        self._root.after(REFRESH_MS, self._tick)

    def _quick_tick(self) -> None:
        self._update_buttons()
        # Requests from the instances, and from a second launcher
        for key in self._configs:
            if instance.received(Path(key), instance.SHOW):
                self._select(key)
                self._raise()
        if instance.received(instance.LAUNCHER, instance.SHOW):
            self._raise()
        self._root.after(QUICK_REFRESH_MS, self._quick_tick)

    def _raise(self) -> None:
        self._root.deiconify()
        self._root.attributes("-topmost", True)
        self._root.lift()
        self._root.focus_force()
        self._root.after(200, lambda: self._root.attributes("-topmost", False))

    def _read(self, path: Path) -> Optional[AppConfig]:
        try:
            stat = path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
            if path not in self._read_cache or self._read_cache[path][0] != stamp:
                self._read_cache[path] = (stamp, instance.read_config(path))
            return self._read_cache[path][1]
        except Exception:  # broken YAML, invalid values, file being written
            return None

    def refresh(self) -> None:
        self._configs = {}
        for index, path in enumerate(instance.list_configs()):
            key = str(path)
            config = self._configs[key] = self._read(path)
            instance.listen(path, instance.SHOW)

            running = self._is_running(key)
            if key in self._stopping:
                status = "Stopping"
            elif running:
                status = "Running"
            else:
                status = "Stopped" if config else "Unreadable"
            port = config.audio.ws_port if config and self._uses_port(config) else "-"
            options = {
                "text": path.stem, "values": (port, status),
                "tags": ("running",) if running else (),
            }
            if self._list.exists(key):
                self._list.item(key, **options)
                self._list.move(key, "", index)
            else:
                self._list.insert("", index, iid=key, **options)
        for key in self._list.get_children():
            if key not in self._configs:
                self._list.delete(key)
                self._drop_panel(key)
        self._show_panel()

    @staticmethod
    def _uses_port(config: AppConfig) -> bool:
        return config.audio.source_type == AudioSourceType.CHROME_TAB

    def _is_running(self, key: str) -> bool:
        process = self._processes.get(key)  # covers the moment before it claims the config
        return instance.is_running(Path(key)) or (process is not None and process.poll() is None)

    def _selected(self) -> Optional[str]:
        selection = self._list.selection()
        return selection[0] if selection else None

    def _select(self, key: Optional[str]) -> None:
        if key:
            self._list.selection_set(key)
            self._list.focus(key)
            self._list.see(key)
            self._show_panel()

    def _first_choice(self, wanted: Optional[Path]) -> Optional[str]:
        keys = list(self._configs)
        if wanted and str(wanted) in keys:
            return str(wanted)
        return next((k for k in keys if not self._is_running(k)), keys[0] if keys else None)

    def _on_select(self, _event=None) -> None:
        self._show_panel()

    def _on_double_click(self, event) -> None:
        if self._list.identify_row(event.y):
            self.start()

    def _say(self, text: str, error: bool = False) -> None:
        self._message.configure(text=text, foreground="#b3261e" if error else "")

    # -- settings -------------------------------------------------------------

    @staticmethod
    def _is_edited(panel: SettingsPanel) -> bool:
        try:
            return bool(panel.changes())
        except ValueError:
            return True

    def _drop_panel(self, key: str) -> None:
        panel = self._panels.pop(key, None)
        if panel:
            if panel is self._shown:
                self._tab = panel.tab
                self._shown = None
            panel.destroy()

    def _show_panel(self) -> None:
        """Show the settings of the selected config."""
        key = self._selected()
        config = self._configs.get(key or "")
        panel = self._panels.get(key or "")
        if panel and config and not self._is_edited(panel):
            # Changed outside this form, e.g. click-through toggled by hotkey
            if without_geometry(panel.config) != without_geometry(config):
                self._drop_panel(key)
                panel = None
        if panel is None and config:
            panel = self._panels[key] = SettingsPanel(self._panel_area, config)
        if panel is not self._shown:
            if self._shown:
                self._tab = self._shown.tab
                self._shown.pack_forget()
            if panel:
                panel.tab = self._tab
                panel.pack(fill=tk.BOTH, expand=True)
            self._shown = panel
        self._update_buttons()

    def _update_buttons(self) -> None:
        key = self._selected()
        config = self._configs.get(key or "")
        panel = self._shown
        edited = panel is not None and self._is_edited(panel)
        running = key is not None and self._is_running(key)
        self._enable(self._start_button, config is not None and not running)
        self._enable(self._stop_button, running and key not in self._stopping)
        self._enable(self._apply_button, edited)
        self._enable(self._revert_button, edited)
        self._changed_label.configure(text="Changes not applied yet" if edited else "")
        self._new_hint.configure(
            text=f"Copies the settings of {Path(key).stem}" if config else "Uses default settings"
        )

    @staticmethod
    def _enable(button: ttk.Button, enabled: bool) -> None:
        button.state(["!disabled" if enabled else "disabled"])

    def apply(self) -> bool:
        """Save the edits; a running instance takes them over right away."""
        self.refresh()
        key = self._selected()
        panel = self._panels.get(key or "")
        config = self._configs.get(key or "")
        if panel is None or config is None:
            self._say("This config file can't be read", True)
            return False
        path = Path(key)
        running = self._is_running(key)
        try:
            changes = panel.changes()
            if not changes:
                return True
            # Onto the file as it is now: the instance also writes to it
            new = merge(config, changes)
            self._check(key, new, starting=False)
            save_config(new, path)
        except (ValueError, OSError) as e:
            self._say(str(e), True)
            return False
        panel.mark_applied(new)
        if not running:
            self._say(f"Saved {path.stem}.")
        elif instance.send(path, instance.RELOAD) or not instance.is_running(path):
            # (one that has not claimed its config yet has yet to read it)
            self._say(f"Applied to {path.stem}.")
        else:
            self._say(f"Saved, but {path.stem} does not respond; stop and start it", True)
        self.refresh()
        return True

    def revert(self) -> None:
        key = self._selected()
        if key:
            self._drop_panel(key)
            self.refresh()
            self._say("")

    def _check(self, key: str, config: AppConfig, starting: bool) -> None:
        """Raise ValueError if config can't run beside the running ones."""
        if config.audio.source_type == AudioSourceType.PROCESS and config.audio.process_pid is None:
            raise ValueError("Choose the program to capture in the Audio tab")
        if not self._uses_port(config):
            return
        port = config.audio.ws_port
        if not 1024 <= port <= 65535:
            raise ValueError("Port must be a number from 1024 to 65535")
        running = self._is_running(key)
        if not starting and not running:
            return
        # An instance only opens its port once its models are loaded, so ask
        # the running configs before asking Windows.
        for other, c in self._configs.items():
            if other != key and c and self._uses_port(c) and c.audio.ws_port == port:
                if self._is_running(other):
                    raise ValueError(f"Port {port} is used by {Path(other).stem}; choose another")
        current = self._configs[key]
        has_port = running and self._uses_port(current) and current.audio.ws_port == port
        if not has_port and not instance.port_is_free(port):
            raise ValueError(f"Port {port} is used by another program; choose another")

    # -- start, stop, create ----------------------------------------------------

    def start(self) -> None:
        self.refresh()
        key = self._selected()
        if key is None or self._is_running(key) or not self.apply():
            return
        path = Path(key)
        try:
            self._check(key, self._configs[key], starting=True)
            self._processes[key] = instance.start(path)
        except (ValueError, OSError) as e:
            self._say(str(e), True)
            return
        self._say(f"Started {path.stem}. Its subtitles appear in a few seconds.")
        self.refresh()

    def stop(self) -> None:
        key = self._selected()
        if key is None or not self._is_running(key):
            return
        instance.send(Path(key), instance.STOP)  # _tick() repeats it until it stops
        self._stopping[key] = time.monotonic() + STOP_TIMEOUT_S
        self._say(f"Stopping {Path(key).stem}...")
        self.refresh()

    def create(self) -> None:
        """Create a config like the selected one, on a port of its own."""
        self.refresh()
        key = self._selected()
        source = Path(key) if key and self._configs[key] else None
        port = instance.next_free_port(c.audio.ws_port for c in self._configs.values() if c)
        try:
            path = instance.create_config(self._new_name.get(), port, source)
        except (ValueError, OSError) as e:
            self._say(str(e), True)
            return
        self._new_name.set("")
        self.refresh()
        self._select(str(path))
        self._say(f"Created {path.name} on port {port}.")

    def _close(self) -> None:
        edited = [Path(k).stem for k, p in self._panels.items() if self._is_edited(p)]
        if edited and not messagebox.askokcancel(
            "LiveTranslator", f"Discard the changes to {', '.join(edited)}?", parent=self._root
        ):
            return
        self._root.destroy()


def main() -> None:
    parser = argparse.ArgumentParser(description="LiveTranslator launcher")
    parser.add_argument("--select", metavar="PATH", type=Path, help="config to select")
    args = parser.parse_args()

    if not instance.claim(instance.LAUNCHER):  # already open: bring that one to the front
        if not (args.select and instance.send(args.select, instance.SHOW)):
            instance.send(instance.LAUNCHER, instance.SHOW)
        sys.exit()
    instance.listen(instance.LAUNCHER, instance.SHOW)
    if not instance.list_configs():  # first run
        save_config(AppConfig(), instance.ROOT / instance.DEFAULT_CONFIG)

    root = tk.Tk()
    Launcher(root, args.select)
    root.mainloop()


if __name__ == "__main__":
    main()
