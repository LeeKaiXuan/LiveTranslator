from __future__ import annotations

import ctypes
import logging
import platform
import tkinter as tk
from collections import deque
from datetime import datetime
from typing import Optional

from core.config import DisplayConfig
from core.types import TranslationResult
from display.base import Display

logger = logging.getLogger(__name__)

GRIP = 8  # pixels from edge to trigger resize
MIN_WIDTH = 300
MIN_HEIGHT = 150


class SubtitleOverlay(Display):
    """Tkinter always-on-top transparent subtitle overlay with drag-to-resize."""

    def __init__(self, config: DisplayConfig, on_right_click: Optional[callable] = None,
                 on_geometry_changed: Optional[callable] = None) -> None:
        self._config = config
        self._on_right_click = on_right_click
        self._on_geometry_changed = on_geometry_changed
        self._history: list[TranslationResult] = []
        self._base_history_count = config.history_count  # at default height
        self._root: Optional[tk.Tk] = None
        self._drag_data = {"x": 0, "y": 0, "mode": "move"}
        self._scroll_offset = 0

        # UI elements
        self._current_zh_label: Optional[tk.Label] = None
        self._current_ja_label: Optional[tk.Label] = None
        self._current_romaji_label: Optional[tk.Label] = None
        self._current_ts_label: Optional[tk.Label] = None
        self._history_frame: Optional[tk.Frame] = None
        self._status_label: Optional[tk.Label] = None
        self._main_frame: Optional[tk.Frame] = None

    def build(self, root: tk.Tk) -> None:
        """Build the overlay UI. Must be called from the main thread."""
        self._root = root
        c = self._config

        root.title("LiveTranslator")
        root.geometry(f"{c.width}x{c.height}")
        root.attributes("-topmost", True)
        root.attributes("-alpha", c.opacity)
        root.configure(bg=c.color_background)
        root.overrideredirect(True)

        if c.position_x is not None and c.position_y is not None:
            # Ensure at least 100px of the window is visible on-screen
            sw = root.winfo_screenwidth()
            sh = root.winfo_screenheight()
            min_visible = 100
            if (c.position_x + min_visible > 0 and c.position_x < sw
                    and c.position_y + min_visible > 0 and c.position_y < sh):
                root.geometry(f"+{c.position_x}+{c.position_y}")

        # Mouse bindings for move + resize
        root.bind("<Motion>", self._on_mouse_move)
        root.bind("<Button-1>", self._on_press)
        root.bind("<B1-Motion>", self._on_drag)
        root.bind("<ButtonRelease-1>", self._on_drag_end)
        root.bind("<Button-3>", self._on_context_menu)
        root.bind("<MouseWheel>", self._on_scroll)

        # Main container
        self._main_frame = tk.Frame(root, bg=c.color_background)
        self._main_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # Current translation
        self._current_zh_label = tk.Label(
            self._main_frame,
            text="Waiting for audio...",
            font=(c.font_family, c.font_size_translation, "bold"),
            fg=c.color_translation,
            bg=c.color_background,
            wraplength=c.width - 40,
            justify=tk.LEFT,
            anchor=tk.W,
        )
        self._current_zh_label.pack(fill=tk.X, pady=(0, 2))

        self._current_ja_label = tk.Label(
            self._main_frame,
            text="",
            font=(c.font_family, c.font_size_source),
            fg=c.color_source,
            bg=c.color_background,
            wraplength=c.width - 40,
            justify=tk.LEFT,
            anchor=tk.W,
        )
        self._current_ja_label.pack(fill=tk.X, pady=(0, 2))

        self._current_romaji_label = tk.Label(
            self._main_frame,
            text="",
            font=("Arial", c.font_size_romaji, "italic"),
            fg=c.color_romaji,
            bg=c.color_background,
            wraplength=c.width - 40,
            justify=tk.LEFT,
            anchor=tk.W,
        )
        self._current_romaji_label.pack(fill=tk.X, pady=(0, 2))

        # Timestamp for current translation (right-aligned)
        self._current_ts_label = tk.Label(
            self._main_frame,
            text="",
            font=("Arial", 9),
            fg="#888888",
            bg=c.color_background,
            anchor=tk.W,
        )
        self._current_ts_label.pack(fill=tk.X, pady=(0, 2))

        # Separator
        separator = tk.Frame(self._main_frame, height=1, bg="#444444")
        separator.pack(fill=tk.X, pady=5)

        # Status label
        self._status_label = tk.Label(
            self._main_frame,
            text="",
            font=(c.font_family, 9),
            fg="#ffff00",
            bg=c.color_background,
            anchor=tk.W,
        )
        self._status_label.pack(fill=tk.X, pady=(0, 3))

        # History frame
        self._history_frame = tk.Frame(self._main_frame, bg=c.color_background)
        self._history_frame.pack(fill=tk.BOTH, expand=True)

        # Click-through mode (must be after window is fully built)
        if c.click_through and platform.system() == "Windows":
            root.after(100, lambda: self._set_click_through(root, True))

    # ── Live config update ──────────────────────────────────────────

    def apply_config(self, config: DisplayConfig) -> None:
        """Apply new display settings to the live window."""
        if self._root is None:
            return
        self._root.after(0, self._apply_config, config)

    def _apply_config(self, config: DisplayConfig) -> None:
        old_click_through = self._config.click_through
        self._config = config
        root = self._root
        if root is None:
            return

        c = config

        # Always apply all settings (config object may have been mutated in-place)
        root.attributes("-alpha", c.opacity)

        root.configure(bg=c.color_background)
        if self._main_frame:
            self._main_frame.configure(bg=c.color_background)
        if self._history_frame:
            self._history_frame.configure(bg=c.color_background)

        wrap = root.winfo_width() - 40
        if self._current_zh_label:
            self._current_zh_label.config(
                font=(c.font_family, c.font_size_translation, "bold"),
                fg=c.color_translation,
                bg=c.color_background,
                wraplength=wrap,
            )
        if self._current_ja_label:
            self._current_ja_label.config(
                font=(c.font_family, c.font_size_source),
                fg=c.color_source,
                bg=c.color_background,
                wraplength=wrap,
            )
        if self._current_romaji_label:
            self._current_romaji_label.config(
                font=("Arial", c.font_size_romaji, "italic"),
                fg=c.color_romaji,
                bg=c.color_background,
                wraplength=wrap,
            )
        if self._current_ts_label:
            self._current_ts_label.config(bg=c.color_background)
        if self._status_label:
            self._status_label.config(bg=c.color_background)

        # Click-through toggle
        if c.click_through != old_click_through and platform.system() == "Windows":
            self._set_click_through(root, c.click_through)

        self._rebuild_history()

        logger.info("Display config applied (opacity=%.2f, font=%dpt)", c.opacity, c.font_size_translation)

    # ── Display interface ──────────────────────────────────────────

    def show_translation(self, result: TranslationResult) -> None:
        if self._root is None:
            return
        self._root.after(0, self._update_translation, result)

    @staticmethod
    def _format_time(ts: float) -> str:
        return datetime.fromtimestamp(ts).strftime("%H:%M:%S")

    def _update_translation(self, result: TranslationResult) -> None:
        if self._current_zh_label is None:
            return
        self._current_zh_label.config(text=result.translation)
        self._current_ja_label.config(text=result.source)
        self._current_romaji_label.config(text=result.romaji)
        self._current_ts_label.config(text=self._format_time(result.timestamp))
        self._status_label.config(text="")
        self._scroll_offset = 0
        self._history.insert(0, result)
        # Keep a generous buffer so there's meaningful content to scroll through
        if len(self._history) > 200:
            self._history = self._history[:200]
        self._rebuild_history()

    def show_status(self, message: str) -> None:
        if self._root is None:
            return
        self._root.after(0, self._update_status, message)

    def _update_status(self, message: str) -> None:
        if self._status_label:
            self._status_label.config(text=message)

    def clear(self) -> None:
        if self._root is None:
            return
        self._root.after(0, self._clear_display)

    def _clear_display(self) -> None:
        if self._current_zh_label:
            self._current_zh_label.config(text="Waiting for audio...")
        if self._current_ja_label:
            self._current_ja_label.config(text="")
        if self._current_romaji_label:
            self._current_romaji_label.config(text="")
        if self._current_ts_label:
            self._current_ts_label.config(text="")
        if self._status_label:
            self._status_label.config(text="")
        self._history.clear()
        self._scroll_offset = 0
        self._rebuild_history()

    def _max_history(self) -> int:
        """Calculate how many history entries fit based on current window height."""
        if self._root is None:
            return self._base_history_count
        height = self._root.winfo_height()
        default_height = self._config.height  # e.g. 450
        # Each history entry is roughly 45px (zh label + ja label + padding)
        entry_height = 45
        # Current translation area takes ~120px, separator+status ~30px
        fixed_area = 150
        available = height - fixed_area
        count = max(1, available // entry_height)
        return count

    def _on_scroll(self, event: tk.Event) -> None:
        """Scroll history with mouse wheel. Down=older, Up=newer."""
        max_show = self._max_history()
        max_offset = max(0, len(self._history) - 1 - max_show)
        if event.delta > 0:
            self._scroll_offset = max(0, self._scroll_offset - 1)
        else:
            self._scroll_offset = min(max_offset, self._scroll_offset + 1)
        self._rebuild_history()

    def _rebuild_history(self) -> None:
        if self._history_frame is None or self._root is None:
            return
        c = self._config
        wrap = self._root.winfo_width() - 40
        max_show = self._max_history()

        # Clamp scroll offset
        max_offset = max(0, len(self._history) - 1 - max_show)
        self._scroll_offset = min(self._scroll_offset, max_offset)

        for widget in self._history_frame.winfo_children():
            widget.destroy()

        # [0] is current, show offset slice of history
        start = 1 + self._scroll_offset
        for entry in self._history[start: start + max_show]:
            # Row frame for timestamp + translation
            row = tk.Frame(self._history_frame, bg=c.color_background)
            row.pack(fill=tk.X, pady=(0, 1))

            tk.Label(
                row,
                text=self._format_time(entry.timestamp),
                font=("Arial", c.font_size_romaji),
                fg="#666666",
                bg=c.color_background,
                anchor=tk.W,
            ).pack(side=tk.LEFT, padx=(0, 6))

            tk.Label(
                row,
                text=entry.translation,
                font=(c.font_family, c.font_size_source),
                fg="#bbbbbb",
                bg=c.color_background,
                wraplength=wrap - 70,
                justify=tk.LEFT,
                anchor=tk.W,
            ).pack(side=tk.LEFT, fill=tk.X, expand=True)

            tk.Label(
                self._history_frame,
                text=entry.source,
                font=(c.font_family, c.font_size_romaji + 1),
                fg=c.color_romaji,
                bg=c.color_background,
                wraplength=wrap,
                justify=tk.LEFT,
                anchor=tk.W,
            ).pack(fill=tk.X, pady=(0, 4))

    # ── Edge detection ─────────────────────────────────────────────

    def _get_edge(self, event: tk.Event) -> str:
        """Return which edge/corner the mouse is near, or 'move'."""
        if self._root is None:
            return "move"
        w = self._root.winfo_width()
        h = self._root.winfo_height()
        x, y = event.x, event.y

        on_left = x < GRIP
        on_right = x > w - GRIP
        on_top = y < GRIP
        on_bottom = y > h - GRIP

        if on_bottom and on_right:
            return "se"
        if on_bottom and on_left:
            return "sw"
        if on_top and on_right:
            return "ne"
        if on_top and on_left:
            return "nw"
        if on_bottom:
            return "s"
        if on_right:
            return "e"
        if on_left:
            return "w"
        if on_top:
            return "n"
        return "move"

    _CURSOR_MAP = {
        "move": "",
        "n": "top_side",
        "s": "bottom_side",
        "e": "right_side",
        "w": "left_side",
        "ne": "top_right_corner",
        "nw": "top_left_corner",
        "se": "bottom_right_corner",
        "sw": "bottom_left_corner",
    }

    def _on_mouse_move(self, event: tk.Event) -> None:
        """Update cursor when hovering near edges."""
        edge = self._get_edge(event)
        cursor = self._CURSOR_MAP.get(edge, "")
        if self._root:
            self._root.config(cursor=cursor)

    # ── Press / Drag ───────────────────────────────────────────────

    def _on_press(self, event: tk.Event) -> None:
        edge = self._get_edge(event)
        self._drag_data["mode"] = edge
        self._drag_data["x"] = event.x_root
        self._drag_data["y"] = event.y_root
        if self._root:
            self._drag_data["win_x"] = self._root.winfo_x()
            self._drag_data["win_y"] = self._root.winfo_y()
            self._drag_data["win_w"] = self._root.winfo_width()
            self._drag_data["win_h"] = self._root.winfo_height()

    def _on_drag(self, event: tk.Event) -> None:
        if self._root is None:
            return
        mode = self._drag_data["mode"]
        dx = event.x_root - self._drag_data["x"]
        dy = event.y_root - self._drag_data["y"]

        if mode == "move":
            nx = self._drag_data["win_x"] + dx
            ny = self._drag_data["win_y"] + dy
            self._root.geometry(f"+{nx}+{ny}")
            return

        # Resize
        ox = self._drag_data["win_x"]
        oy = self._drag_data["win_y"]
        ow = self._drag_data["win_w"]
        oh = self._drag_data["win_h"]
        nx, ny, nw, nh = ox, oy, ow, oh

        if "e" in mode:
            nw = max(MIN_WIDTH, ow + dx)
        if "s" in mode:
            nh = max(MIN_HEIGHT, oh + dy)
        if "w" in mode:
            nw = max(MIN_WIDTH, ow - dx)
            if nw != ow:
                nx = ox + (ow - nw)
        if "n" in mode:
            nh = max(MIN_HEIGHT, oh - dy)
            if nh != oh:
                ny = oy + (oh - nh)

        self._root.geometry(f"{nw}x{nh}+{nx}+{ny}")
        self._update_wraplength(nw)
        self._rebuild_history()

    def _on_drag_end(self, event: tk.Event) -> None:
        """Save window geometry to config after move or resize."""
        if self._root is None:
            return
        self._config.width = self._root.winfo_width()
        self._config.height = self._root.winfo_height()
        self._config.position_x = self._root.winfo_x()
        self._config.position_y = self._root.winfo_y()
        self._config.history_count = self._max_history()
        if self._on_geometry_changed:
            self._on_geometry_changed(self._config)

    def _update_wraplength(self, width: int) -> None:
        """Update label wraplength after resize."""
        wrap = width - 40
        for label in (self._current_zh_label, self._current_ja_label, self._current_romaji_label):
            if label:
                label.config(wraplength=wrap)

    # ── Context menu ───────────────────────────────────────────────

    def _on_context_menu(self, event: tk.Event) -> None:
        if self._on_right_click:
            self._on_right_click(event)

    # ── Click-through ──────────────────────────────────────────────

    @staticmethod
    def _get_hwnd(root: tk.Tk) -> int:
        """Get the Win32 HWND for a tkinter window."""
        # Force window to exist
        root.update_idletasks()
        wid = root.winfo_id()
        # For overrideredirect windows, winfo_id() is already the top-level HWND.
        # Verify by checking if it's a top-level window.
        parent = ctypes.windll.user32.GetParent(wid)
        if parent == 0:
            # wid IS the top-level window
            return wid
        # Otherwise use the parent
        return parent

    @staticmethod
    def _set_click_through(root: tk.Tk, enable: bool = True) -> None:
        """Toggle click-through on Windows using Win32 API."""
        try:
            hwnd = SubtitleOverlay._get_hwnd(root)
            GWL_EXSTYLE = -20
            WS_EX_LAYERED = 0x00080000
            WS_EX_TRANSPARENT = 0x00000020

            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)

            if enable:
                style |= WS_EX_LAYERED | WS_EX_TRANSPARENT
            else:
                style &= ~WS_EX_TRANSPARENT

            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
            logger.info("Click-through %s (hwnd=0x%x)", "enabled" if enable else "disabled", hwnd)
        except Exception:
            logger.exception("Failed to set click-through mode")
