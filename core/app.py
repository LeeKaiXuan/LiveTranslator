from __future__ import annotations

import logging
import os
import threading
import tkinter as tk
from typing import Optional

from core.config import AppConfig, get_config_path, load_config, save_config
from core.events import EventBus, EventType
from core.instance import RELOAD, STOP, open_launcher, read_config, received
from core.pipeline import Pipeline
from core.pipeline_manager import PipelineManager
from core.types import AppState, AudioSourceType, STTEngineType
from display.overlay import SubtitleOverlay
from plugins.loader import load_plugins
from ui.hotkeys import HotkeyManager
from ui.tray import SystemTray

logger = logging.getLogger(__name__)


class Application:
    """Main application lifecycle manager."""

    def __init__(self) -> None:
        self._config: Optional[AppConfig] = None
        self._bus = EventBus()
        self._pipeline_mgr: Optional[PipelineManager] = None
        self._overlay: Optional[SubtitleOverlay] = None
        self._tray: Optional[SystemTray] = None
        self._hotkeys: Optional[HotkeyManager] = None
        self._root: Optional[tk.Tk] = None
        self._overlay_visible = True
        # The config the pipeline was last started with, and whether it is
        # still starting. Settings applied meanwhile wait until it is done.
        self._pipeline_config: Optional[AppConfig] = None
        self._pipeline_busy = False
        self._quitting = False

    @property
    def _pipeline(self) -> Optional[Pipeline]:
        return self._pipeline_mgr.pipeline if self._pipeline_mgr else None

    def run(self) -> None:
        """Main entry point. Load config, build UI, start pipeline."""
        self._config = load_config()

        # Check if first run (no config file exists)
        if not get_config_path().exists():
            logger.info("First run detected, saving default config")
            try:
                save_config(self._config)
            except Exception:
                logger.warning("Failed to save default config")

        # Load plugins
        load_plugins(self._bus)

        # Create tkinter root
        self._root = tk.Tk()

        # Build overlay
        self._overlay = SubtitleOverlay(
            self._config.display,
            on_right_click=self._show_context_menu,
            on_geometry_changed=self._on_geometry_changed,
        )
        self._overlay.build(self._root)

        # Create pipeline (managed: settings-driven restarts, crash containment)
        self._pipeline_mgr = PipelineManager(event_bus=self._bus, display=self._overlay)
        self._pipeline_mgr.create(self._config)
        self._pipeline_config = self._config
        self._pipeline_busy = True

        # Setup system tray
        self._tray = SystemTray(
            on_show_hide=self._toggle_overlay,
            on_settings=self._open_settings,
            on_pause_resume=self._toggle_pause,
            on_music_mode=self._toggle_music,
            on_click_through=self._toggle_click_through,
            on_quit=self._quit,
        )
        self._tray.start()

        self._start_hotkeys()

        # Listen for state changes
        self._bus.subscribe(EventType.STATE_CHANGED, self._on_state_changed)

        # Start pipeline in a thread (to not block UI)
        self._root.after(100, self._start_pipeline)
        self._root.after(300, self._poll_commands)

        # Handle window close
        self._root.protocol("WM_DELETE_WINDOW", self._quit)

        # Run tkinter main loop
        try:
            self._root.mainloop()
        except KeyboardInterrupt:
            self._quit()

    def _start_hotkeys(self) -> None:
        # Hotkeys are global: of the instances running together, only one
        # should have them enabled, or all would react to every press
        hk = self._config.hotkeys
        if not hk.enabled:
            logger.info("Global hotkeys disabled by config")
            return
        self._hotkeys = HotkeyManager()
        self._hotkeys.register(hk.toggle_pause, self._toggle_pause)
        self._hotkeys.register(hk.toggle_music, self._toggle_music)
        self._hotkeys.register(hk.show_settings, self._open_settings)
        self._hotkeys.register(hk.toggle_click_through, self._toggle_click_through)
        self._hotkeys.start()

    def _needs_setup(self) -> bool:
        """Check if audio source is configured and ready."""
        c = self._config.audio
        if c.source_type == AudioSourceType.PROCESS and c.process_pid is None:
            return True
        return False

    def _start_pipeline(self) -> None:
        """Start the pipeline. Called from the main thread after UI is ready."""
        if self._needs_setup():
            logger.info("Audio source not configured, opening settings...")
            if self._overlay:
                self._overlay.show_status("Please configure audio source in Settings")
            self._open_settings()
            self._pipeline_ready()
            return

        def _start():
            try:
                if self._pipeline_mgr:
                    self._pipeline_mgr.start()
            except Exception as e:
                logger.exception("Failed to start pipeline")
                if self._overlay:
                    self._overlay.show_status(f"Error: {e}")
                if self._tray:
                    self._tray.set_state("error")
            self._on_ui(self._pipeline_ready)

        threading.Thread(target=_start, daemon=True).start()

    def _toggle_overlay(self) -> None:
        if self._overlay is None:
            return
        self._overlay_visible = not self._overlay_visible
        self._overlay.set_visible(self._overlay_visible)

    def _toggle_pause(self) -> None:
        if self._pipeline:
            self._pipeline.toggle_pause()

    def _toggle_music(self) -> None:
        if self._pipeline:
            self._pipeline.toggle_music_mode()

    def _toggle_click_through(self) -> None:
        if self._config is None or self._overlay is None or self._root is None:
            return
        import platform
        if platform.system() != "Windows":
            return
        new_val = not self._config.display.click_through
        self._config.display.click_through = new_val
        self._overlay.set_click_through(new_val)
        status = "Click-through ON (Ctrl+Shift+X to disable)" if new_val else "Click-through OFF"
        if self._overlay:
            self._overlay.show_status(status)
        try:
            save_config(self._config)
        except Exception:
            logger.warning("Failed to save click-through config")
        logger.info(status)

    def _poll_commands(self) -> None:
        """Carry out what the launcher asks for."""
        path = get_config_path()
        if received(path, STOP):
            self._quit()
            return
        if received(path, RELOAD):
            try:
                self._apply_config(read_config(path))
            except Exception as e:
                logger.exception("Error applying settings")
                self._overlay.show_status(f"Settings error: {e}")
        self._root.after(300, self._poll_commands)

    def _open_settings(self) -> None:
        """Settings are edited in the launcher, which sends them back here."""
        open_launcher(get_config_path())

    def _apply_config(self, new_config: AppConfig) -> None:
        old_config = self._config
        self._config = new_config
        logger.info("Configuration updated")
        self._overlay.apply_config(new_config.display)
        if new_config.hotkeys != old_config.hotkeys:
            if self._hotkeys:
                self._hotkeys.stop()
                self._hotkeys = None
            self._start_hotkeys()
        self._overlay.show_status("Settings applied")
        self._update_pipeline()

    def _update_pipeline(self) -> None:
        """Restart the pipeline if its settings differ from the current ones."""
        if self._pipeline_busy:
            return  # _pipeline_ready() comes back here
        old, new = self._pipeline_config, self._config
        audio_changed = old.audio != new.audio
        stt_changed = old.stt != new.stt
        translation_changed = old.translation != new.translation
        if old.glossary != new.glossary:
            translation_changed = True
            if new.stt.engine == STTEngineType.HAAS:
                stt_changed = True
        if not (audio_changed or stt_changed or translation_changed):
            return

        self._overlay.show_status("Restarting pipeline...")

        def _on_error(e: Exception) -> None:
            self._overlay.show_status(f"Restart error: {e}")
            self._on_ui(self._pipeline_ready)

        # In the background, to avoid blocking the UI
        if self._pipeline_mgr.restart_async(
            new,
            audio_changed=audio_changed,
            stt_changed=stt_changed,
            on_ready=lambda: self._on_ui(self._start_pipeline),
            on_error=_on_error,
        ):
            self._pipeline_config = new
            self._pipeline_busy = True
        else:  # the previous restart is just finishing
            self._root.after(300, self._update_pipeline)

    def _on_ui(self, func) -> None:
        """Run func on the UI thread; dropped if the application is quitting."""
        try:
            self._root.after(0, func)
        except (RuntimeError, tk.TclError):
            logger.debug("Quitting, dropped %s", func.__name__)

    def _pipeline_ready(self) -> None:
        """The pipeline has started, or failed to."""
        self._pipeline_busy = False
        self._update_pipeline()

    def _on_geometry_changed(self, display_config) -> None:
        """Called when the overlay is moved or resized. Persist to config."""
        if self._config:
            self._config.display = display_config
            try:
                save_config(self._config)
            except Exception:
                logger.warning("Failed to save geometry config")

    def _on_state_changed(self, state: AppState) -> None:
        if self._tray:
            self._tray.set_state(state.value)

    def _show_context_menu(self, event: tk.Event) -> None:
        menu = tk.Menu(self._root, tearoff=0)
        pause_label = "Resume" if (self._pipeline and self._pipeline.is_paused) else "Pause"
        menu.add_command(label=pause_label, command=self._toggle_pause)

        music_label = "Music Mode OFF" if (self._pipeline and self._pipeline.is_music_mode) else "Music Mode ON"
        menu.add_command(label=music_label, command=self._toggle_music)

        ct_label = "Click-Through ON" if not self._config.display.click_through else "Click-Through OFF"
        menu.add_command(label=ct_label, command=self._toggle_click_through)

        menu.add_separator()
        menu.add_command(label="Settings", command=self._open_settings)
        menu.add_separator()
        menu.add_command(label="Quit", command=self._quit)
        menu.tk_popup(event.x_root, event.y_root)

    def _quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        logger.info("Shutting down...")
        try:
            if self._pipeline_mgr:
                self._pipeline_mgr.stop()
        except Exception:
            pass
        try:
            if self._hotkeys:
                self._hotkeys.stop()
        except Exception:
            pass
        try:
            if self._tray:
                self._tray.stop()
        except Exception:
            pass
        self._bus.clear()
        try:
            if self._root:
                self._root.quit()
                self._root.destroy()
        except Exception:
            pass
        from utils.log import mark_clean_shutdown
        mark_clean_shutdown()
        os._exit(0)
