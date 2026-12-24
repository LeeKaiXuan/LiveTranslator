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
from core.config import AppConfig, move_api_keys, read_config, save_config
from core.types import AudioSourceType
from ui import theme
from ui.settings_panel import SettingsPanel, describe_audio, merge
from ui.theme import px
from ui.widgets import ConfigList, Row, wrap

REFRESH_MS = 1000
QUICK_REFRESH_MS = 200  # what should react to the user at once
STOP_TIMEOUT_S = 20

STATUS_COLORS = {
    "Running": theme.GREEN, "Starting": theme.YELLOW, "Stopping": theme.YELLOW,
    "Stopped": theme.MUTED, "Unreadable": theme.RED,
}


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
        self._edited = False  # whether the shown panel is
        self._read_cache: dict[Path, tuple] = {}
        self._processes: dict[str, subprocess.Popen] = {}
        self._stopping: dict[str, float] = {}  # path -> when to give up

        root.title("LiveTranslator")
        theme.apply(root)
        width = min(px(1060), root.winfo_screenwidth() - px(40))
        height = min(px(740), root.winfo_screenheight() - px(100))
        root.geometry(f"{width}x{height}")
        root.minsize(min(px(900), width), min(px(480), height))
        icon = instance.ROOT / "assets" / "icon.ico"
        if icon.exists():
            root.iconbitmap(default=str(icon))
        theme.dark_title_bar(root)
        root.protocol("WM_DELETE_WINDOW", self._close)

        side = ttk.Frame(root, style="Side.TFrame", padding=px(12), width=px(270))
        side.pack(side=tk.LEFT, fill=tk.Y)
        side.pack_propagate(False)
        self._build_configs(side)
        main = ttk.Frame(root, padding=(px(24), px(16), px(8), px(16)))
        main.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._build_settings(main)

        self.refresh()
        self._select(self._first_choice(select))
        self._list.focus_set()
        self._root.after(REFRESH_MS, self._tick)
        self._root.after(QUICK_REFRESH_MS, self._quick_tick)

    def _build_configs(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Configs", style="SideTitle.TLabel").pack(
            anchor=tk.W, padx=px(8), pady=(px(4), px(10)))

        # Packed bottom-up, so that the list is what shrinks with the window
        self._new_button = ttk.Button(
            frame, text="New config", style="Side.TButton", command=self._open_new)
        self._new_button.pack(side=tk.BOTTOM, fill=tk.X, pady=(px(12), 0))

        # Takes the place of the button while a config is being named
        form = self._new_form = ttk.Frame(frame, style="Side.TFrame")
        ttk.Label(form, text="Name of the new config", style="Side.TLabel").pack(anchor=tk.W)
        self._new_name = tk.StringVar()
        self._name_box = ttk.Entry(form, textvariable=self._new_name, style="Side.TEntry")
        self._name_box.pack(fill=tk.X, pady=px(6))
        self._name_box.bind("<Return>", lambda _e: self.create())
        self._name_box.bind("<Escape>", lambda _e: self._close_new())
        self._new_hint = ttk.Label(form, style="SideMuted.TLabel", wraplength=px(240))
        self._new_hint.pack(anchor=tk.W, pady=(0, px(8)))
        ttk.Button(form, text="Create", style="Side.TButton", command=self.create).pack(
            side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(form, text="Cancel", style="Side.TButton", command=self._close_new).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(px(8), 0))

        self._list = ConfigList(frame, on_select=self._show_panel, on_open=self.start)
        self._list.pack(fill=tk.BOTH, expand=True)

    def _open_new(self) -> None:
        self._new_button.pack_forget()
        self._new_form.pack(side=tk.BOTTOM, fill=tk.X, pady=(px(12), 0), before=self._list)
        self._name_box.focus_set()

    def _close_new(self) -> None:
        self._new_name.set("")
        self._new_form.pack_forget()
        self._new_button.pack(side=tk.BOTTOM, fill=tk.X, pady=(px(12), 0), before=self._list)
        self._list.focus_set()

    def _build_settings(self, frame: ttk.Frame) -> None:
        header = ttk.Frame(frame, padding=(0, 0, px(16), px(12)))
        header.pack(fill=tk.X)
        # Start and Stop share one place: only one of them can apply
        self._run_button = ttk.Button(header, width=10)
        self._run_button.pack(side=tk.RIGHT, padx=(px(16), 0), ipady=px(3))
        self._title = ttk.Label(header, style="Title.TLabel")
        self._title.pack(anchor=tk.W)
        self._status = ttk.Label(header)
        self._status.pack(anchor=tk.W)

        footer = ttk.Frame(frame, padding=(0, px(12), px(16), 0))
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        self._apply_button = ttk.Button(
            footer, text="Apply", style="Apply.TButton", command=self.apply)
        self._apply_button.pack(side=tk.RIGHT)
        self._revert_button = ttk.Button(footer, text="Revert", command=self.revert)
        self._revert_button.pack(side=tk.RIGHT, padx=px(8))
        self._message = ttk.Label(footer, justify=tk.LEFT)
        self._message.pack(side=tk.LEFT, fill=tk.X, expand=True)
        wrap(self._message)

        self._panel_area = ttk.Frame(frame)
        self._panel_area.pack(fill=tk.BOTH, expand=True)
        self._panel_area.pack_propagate(False)  # tabs must not resize the window
        self._problem = ttk.Label(self._panel_area, foreground=theme.MUTED, justify=tk.LEFT)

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
        self._update_state()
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
                self._read_cache[path] = (stamp, read_config(path))
            return self._read_cache[path][1]
        except Exception:  # broken YAML, invalid values, file being written
            return None

    def refresh(self) -> None:
        self._configs = {}
        for path in instance.list_configs():
            self._configs[str(path)] = self._read(path)
            instance.listen(path, instance.SHOW)
        for key in list(self._panels):
            if key not in self._configs:
                self._drop_panel(key)
        self._update_list()
        self._show_panel()

    def _update_list(self) -> None:
        rows = []
        for key, config in self._configs.items():
            status = self._status_of(key)
            detail = describe_audio(config.audio.source_type.value, config.audio.ws_port) \
                if config else "The file has an error"
            rows.append(Row(key, Path(key).stem, detail, status, STATUS_COLORS[status]))
        self._list.show(rows)

    def _status_of(self, key: str) -> str:
        if key in self._stopping:
            return "Stopping"
        if instance.is_running(Path(key)):
            return "Running"
        if self._is_running(key):
            return "Starting"
        return "Stopped" if self._configs.get(key) else "Unreadable"

    @staticmethod
    def _uses_port(config: AppConfig) -> bool:
        return config.audio.source_type == AudioSourceType.CHROME_TAB

    def _is_running(self, key: str) -> bool:
        process = self._processes.get(key)  # covers the moment before it claims the config
        return instance.is_running(Path(key)) or (process is not None and process.poll() is None)

    def _selected(self) -> Optional[str]:
        return self._list.selected

    def _select(self, key: Optional[str]) -> None:
        if key:
            self._list.select(key)
            self._show_panel()

    def _first_choice(self, wanted: Optional[Path]) -> Optional[str]:
        keys = list(self._configs)
        if wanted and str(wanted) in keys:
            return str(wanted)
        return next((k for k in keys if not self._is_running(k)), keys[0] if keys else None)

    def _say(self, text: str, error: bool = False) -> None:
        self._message.configure(text=text, foreground=theme.RED if error else theme.MUTED)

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
        if panel:
            self._problem.pack_forget()
        else:
            self._problem.configure(text=(
                f"{Path(key).name} can't be read. Correct it in a text editor, "
                "and its settings appear here." if key else
                "There are no configs yet. Create one with New config."))
            self._problem.pack(anchor=tk.W, pady=px(12))
        self._update_state()

    def _update_state(self) -> None:
        """Show what is running and what has been edited."""
        self._update_list()
        key = self._selected()
        config = self._configs.get(key or "")
        panel = self._shown
        if panel:
            panel.show_values()

        status = self._status_of(key) if key else ""
        self._title.configure(text=Path(key).stem if key else "LiveTranslator")
        self._status.configure(
            text=status,
            foreground=STATUS_COLORS.get(status, ""))
        if status in ("Running", "Stopping"):
            self._run_button.configure(text="Stop", style="Stop.TButton", command=self.stop)
        else:
            self._run_button.configure(text="Start", style="Start.TButton", command=self.start)
        self._enable(self._run_button, status in ("Running", "Stopped"))

        edited = panel is not None and self._is_edited(panel)
        self._enable(self._apply_button, edited)
        self._enable(self._revert_button, edited)
        if edited != self._edited:  # else keep the message, such as why Apply failed
            self._edited = edited
            if edited:
                self._say("Changes not applied yet")
            elif self._message.cget("text") == "Changes not applied yet":
                self._say("")
        self._new_hint.configure(
            text=f"Starts with the settings of {Path(key).stem}" if config
            else "Starts with the default settings"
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
        self._close_new()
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
    for path in instance.list_configs():
        move_api_keys(path)

    theme.use_real_pixels()
    root = tk.Tk()
    Launcher(root, args.select)
    root.mainloop()


if __name__ == "__main__":
    main()
