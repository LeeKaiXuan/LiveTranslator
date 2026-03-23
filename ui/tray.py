from __future__ import annotations

import logging
import threading
from typing import Callable, Optional

logger = logging.getLogger(__name__)


def _make_icon(color: tuple[int, int, int]) -> "Image.Image":
    """Create a tray icon with a colored circle on transparent background."""
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse([8, 8, 56, 56], fill=color + (255,))
    return img


class SystemTray:
    """System tray icon using pystray."""

    def __init__(
        self,
        on_show_hide: Optional[Callable] = None,
        on_settings: Optional[Callable] = None,
        on_pause_resume: Optional[Callable] = None,
        on_music_mode: Optional[Callable] = None,
        on_click_through: Optional[Callable] = None,
        on_quit: Optional[Callable] = None,
    ) -> None:
        self._on_show_hide = on_show_hide
        self._on_settings = on_settings
        self._on_pause_resume = on_pause_resume
        self._on_music_mode = on_music_mode
        self._on_click_through = on_click_through
        self._on_quit = on_quit
        self._icon = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        try:
            import pystray
        except ImportError:
            logger.warning("pystray/Pillow not installed, system tray disabled")
            return

        image = _make_icon((0, 200, 0))

        menu = pystray.Menu(
            pystray.MenuItem("Show/Hide", self._handle_show_hide),
            pystray.MenuItem("Pause/Resume", self._handle_pause_resume),
            pystray.MenuItem("Music Mode", self._handle_music_mode),
            pystray.MenuItem("Click-Through On/Off", self._handle_click_through),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Settings", self._handle_settings),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._handle_quit),
        )

        self._icon = pystray.Icon(
            "LiveTranslator",
            image,
            "LiveTranslator",
            menu,
        )

        self._thread = threading.Thread(target=self._icon.run, daemon=True)
        self._thread.start()
        logger.info("System tray started")

    def stop(self) -> None:
        if self._icon:
            self._icon.stop()
            logger.info("System tray stopped")

    def set_state(self, state: str) -> None:
        """Update tray icon color based on state."""
        if not self._icon:
            return
        try:
            colors = {
                "running": (0, 200, 0),
                "paused": (200, 200, 0),
                "error": (200, 0, 0),
                "starting": (100, 100, 100),
            }
            color = colors.get(state, (100, 100, 100))
            self._icon.icon = _make_icon(color)
        except Exception:
            pass

    def _handle_show_hide(self) -> None:
        if self._on_show_hide:
            self._on_show_hide()

    def _handle_settings(self) -> None:
        if self._on_settings:
            self._on_settings()

    def _handle_pause_resume(self) -> None:
        if self._on_pause_resume:
            self._on_pause_resume()

    def _handle_music_mode(self) -> None:
        if self._on_music_mode:
            self._on_music_mode()

    def _handle_click_through(self) -> None:
        if self._on_click_through:
            self._on_click_through()

    def _handle_quit(self) -> None:
        if self._on_quit:
            self._on_quit()
