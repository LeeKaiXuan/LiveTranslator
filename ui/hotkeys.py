from __future__ import annotations

import logging
from typing import Callable, Optional

logger = logging.getLogger(__name__)


class HotkeyManager:
    """Global hotkey registration using the keyboard library."""

    def __init__(self) -> None:
        self._bindings: dict[str, Callable] = {}
        self._active = False

    def register(self, hotkey: str, callback: Callable) -> None:
        self._bindings[hotkey] = callback

    def start(self) -> None:
        try:
            import keyboard
        except ImportError:
            logger.warning("keyboard library not installed, hotkeys disabled")
            return

        for hotkey, callback in self._bindings.items():
            try:
                keyboard.add_hotkey(hotkey, callback)
                logger.info("Registered hotkey: %s", hotkey)
            except Exception:
                logger.exception("Failed to register hotkey: %s", hotkey)

        self._active = True

    def stop(self) -> None:
        if not self._active:
            return
        try:
            import keyboard

            keyboard.unhook_all()
        except Exception:
            pass
        self._active = False
