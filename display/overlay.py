from __future__ import annotations

import ctypes
import logging
import platform
import tkinter as tk
import tkinter.font as tkfont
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
PADDING = 10
# Pixels of this color in the text window are fully transparent
TRANSPARENT = "#010101"
OUTLINE = "#000000"


class SubtitleOverlay(Display):
    """Tkinter always-on-top transparent subtitle overlay with drag-to-resize.

    Opacity applies to a whole window, so there are two: the root window is
    the see-through background, and the text is drawn in a second window on
    top of it that stays opaque.
    """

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

        self._status = ""
        self._text_window: Optional[tk.Toplevel] = None
        self._canvas: Optional[tk.Canvas] = None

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

        # Text window: covers the background window exactly
        self._text_window = tk.Toplevel(root, bg=TRANSPARENT)
        self._text_window.overrideredirect(True)
        self._text_window.attributes("-topmost", True)
        self._text_window.attributes("-transparentcolor", TRANSPARENT)
        self._canvas = tk.Canvas(self._text_window, bg=TRANSPARENT, highlightthickness=0)
        self._canvas.pack(fill=tk.BOTH, expand=True)
        root.bind("<Configure>", self._on_configure)
        if platform.system() == "Windows":
            self._keep_text_above_background()

        # Mouse bindings for move + resize. The text window only gets the
        # mouse on the letters themselves; elsewhere it falls through to root.
        for window in (root, self._text_window):
            window.bind("<Motion>", self._on_mouse_move)
            window.bind("<Button-1>", self._on_press)
            window.bind("<B1-Motion>", self._on_drag)
            window.bind("<ButtonRelease-1>", self._on_drag_end)
            window.bind("<Button-3>", self._on_context_menu)
            window.bind("<MouseWheel>", self._on_scroll)

        # Click-through mode (must be after window is fully built)
        if c.click_through and platform.system() == "Windows":
            root.after(100, self.set_click_through, True)

    # ── Live config update ──────────────────────────────────────────

    def apply_config(self, config: DisplayConfig) -> None:
        """Apply new display settings to the live window."""
        if self._root is None:
            return
        self._schedule(self._apply_config, config)

    def _apply_config(self, config: DisplayConfig) -> None:
        old_click_through = self._config.click_through
        self._config = config
        self._base_history_count = config.history_count
        root = self._root
        if root is None:
            return

        c = config

        # Always apply all settings (config object may have been mutated in-place)
        root.attributes("-alpha", c.opacity)

        root.configure(bg=c.color_background)
        # Click-through toggle
        if c.click_through != old_click_through and platform.system() == "Windows":
            self.set_click_through(c.click_through)

        self._render()

        logger.info("Display config applied (opacity=%.2f, font=%dpt)", c.opacity, c.font_size_translation)

    def _schedule(self, func, *args) -> None:
        """Run func on the UI thread. Other threads may still call this while
        the application is quitting; the update is then pointless."""
        try:
            self._root.after(0, func, *args)
        except (RuntimeError, tk.TclError):
            logger.debug("Window is closing, dropped %s", func.__name__)

    # ── Display interface ──────────────────────────────────────────

    def show_translation(self, result: TranslationResult) -> None:
        if self._root is None:
            return
        self._schedule(self._update_translation, result)

    @staticmethod
    def _format_time(ts: float) -> str:
        return datetime.fromtimestamp(ts).strftime("%H:%M:%S")

    def _update_translation(self, result: TranslationResult) -> None:
        self._status = ""
        self._scroll_offset = 0
        self._history.insert(0, result)
        # Keep a generous buffer so there's meaningful content to scroll through
        if len(self._history) > 200:
            self._history = self._history[:200]
        self._render()

    def show_status(self, message: str) -> None:
        if self._root is None:
            return
        self._schedule(self._update_status, message)

    def _update_status(self, message: str) -> None:
        self._status = message
        self._render()

    def clear(self) -> None:
        if self._root is None:
            return
        self._schedule(self._clear_display)

    def _clear_display(self) -> None:
        self._status = ""
        self._history.clear()
        self._scroll_offset = 0
        self._render()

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
        self._render()

    # ── Drawing ────────────────────────────────────────────────────

    def _on_configure(self, event: tk.Event) -> None:
        """Keep the text window on top of the background window."""
        if event.widget is not self._root:
            return
        self._text_window.geometry(f"{event.width}x{event.height}+{event.x}+{event.y}")
        if int(self._canvas.cget("width")) != event.width or int(self._canvas.cget("height")) != event.height:
            self._canvas.config(width=event.width, height=event.height)
            self._render()

    def _draw_text(self, x: int, y: int, text: str, font: tuple, color: str,
                   outline: int = 1) -> int:
        """Draw outlined text, wrapped at the window edge. Returns its bottom y."""
        width = max(1, self._root.winfo_width() - x - PADDING)
        offsets = [(dx, dy) for dx in (-outline, 0, outline) for dy in (-outline, 0, outline)
                   if dx or dy]
        for dx, dy in offsets:
            self._canvas.create_text(x + dx, y + dy, text=text, font=font, fill=OUTLINE,
                                     width=width, anchor=tk.NW)
        item = self._canvas.create_text(x, y, text=text, font=font, fill=color,
                                        width=width, anchor=tk.NW)
        return self._canvas.bbox(item)[3]

    def _render(self) -> None:
        if self._canvas is None or self._root is None:
            return
        c = self._config
        self._canvas.delete("all")
        x, y = PADDING, PADDING

        # Current translation
        title_font = (c.font_family, c.font_size_translation, "bold")
        if self._history:
            current = self._history[0]
            y = self._draw_text(x, y, current.translation, title_font, c.color_translation, 2) + 2
            y = self._draw_text(x, y, current.source, (c.font_family, c.font_size_source),
                                c.color_source) + 2
            if current.romaji:
                y = self._draw_text(x, y, current.romaji, ("Arial", c.font_size_romaji, "italic"),
                                    c.color_romaji) + 2
            y = self._draw_text(x, y, self._format_time(current.timestamp), ("Arial", 9),
                                c.color_romaji) + 2
        else:
            y = self._draw_text(x, y, "Waiting for audio...", title_font, c.color_translation, 2) + 2

        # Separator and status
        y += 5
        self._canvas.create_line(x, y, self._root.winfo_width() - PADDING, y, fill="#444444")
        y = self._draw_text(x, y + 5, self._status, (c.font_family, 9), "#ffff00") + 3

        # History: [0] is current, show offset slice of the rest
        max_show = self._max_history()
        max_offset = max(0, len(self._history) - 1 - max_show)
        self._scroll_offset = min(self._scroll_offset, max_offset)
        start = 1 + self._scroll_offset
        time_font = tkfont.Font(root=self._root, font=("Arial", c.font_size_romaji))
        time_width = time_font.measure("00:00:00") + 6
        for entry in self._history[start: start + max_show]:
            if y > self._root.winfo_height():
                break
            self._draw_text(x, y + 3, self._format_time(entry.timestamp),
                            ("Arial", c.font_size_romaji), c.color_romaji)
            y = self._draw_text(x + time_width, y, entry.translation,
                                (c.font_family, c.font_size_source), c.color_source) + 1
            y = self._draw_text(x, y, entry.source, (c.font_family, c.font_size_romaji + 1),
                                c.color_romaji) + 4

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
        event.widget.winfo_toplevel().config(cursor=cursor)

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

    # ── Context menu ───────────────────────────────────────────────

    def _on_context_menu(self, event: tk.Event) -> None:
        if self._on_right_click:
            self._on_right_click(event)

    # ── Visibility ─────────────────────────────────────────────────

    def set_visible(self, visible: bool) -> None:
        for window in (self._root, self._text_window):
            window.deiconify() if visible else window.withdraw()

    # ── Click-through ──────────────────────────────────────────────

    def set_click_through(self, enable: bool) -> None:
        for window in (self._root, self._text_window):
            self._set_click_through(window, enable)

    @staticmethod
    def _get_hwnd(root: tk.Tk) -> int:
        """Get the Win32 HWND for a tkinter window."""
        # Force window to exist
        root.update_idletasks()
        GA_ROOT = 2
        get_ancestor = ctypes.windll.user32.GetAncestor
        get_ancestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        get_ancestor.restype = ctypes.c_void_p
        return get_ancestor(root.winfo_id(), GA_ROOT)

    def _keep_text_above_background(self) -> None:
        """Make root the owner of the text window: Windows always keeps an
        owned window above its owner. (Tk's transient() has no such effect
        on borderless windows, and undoes this.)"""
        GWLP_HWNDPARENT = -8
        set_window_long = ctypes.windll.user32.SetWindowLongPtrW
        set_window_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        set_window_long.restype = ctypes.c_void_p
        set_window_long(self._get_hwnd(self._text_window), GWLP_HWNDPARENT, self._get_hwnd(self._root))
        self._text_window.lift()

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
