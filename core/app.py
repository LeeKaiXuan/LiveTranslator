from __future__ import annotations

import logging
import os
import threading
import tkinter as tk
from typing import Optional

from core.config import AppConfig, get_config_path, load_config, save_config
from core.events import EventBus, EventType
from core.pipeline import Pipeline
from core.pipeline_manager import PipelineManager
from core.types import AppState, AudioSourceType, STTEngineType
from display.overlay import SubtitleOverlay
from plugins.loader import load_plugins
from ui.hotkeys import HotkeyManager
from ui.settings_window import SettingsWindow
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
        self._settings_window: Optional[SettingsWindow] = None
        self._overlay_visible = True
        self._config_before_edit: Optional[AppConfig] = None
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

        # Setup hotkeys (disabled in secondary instances — they're global,
        # so two instances would both react to every press)
        if self._config.hotkeys.enabled:
            self._hotkeys = HotkeyManager()
            self._hotkeys.register(self._config.hotkeys.toggle_pause, self._toggle_pause)
            self._hotkeys.register(self._config.hotkeys.toggle_music, self._toggle_music)
            self._hotkeys.register(self._config.hotkeys.show_settings, self._open_settings)
            self._hotkeys.register(self._config.hotkeys.toggle_click_through, self._toggle_click_through)
            self._hotkeys.start()
        else:
            logger.info("Global hotkeys disabled by config")

        # Listen for state changes
        self._bus.subscribe(EventType.STATE_CHANGED, self._on_state_changed)

        # Start pipeline in a thread (to not block UI)
        self._root.after(100, self._start_pipeline)

        # Handle window close
        self._root.protocol("WM_DELETE_WINDOW", self._quit)

        # Run tkinter main loop
        try:
            self._root.mainloop()
        except KeyboardInterrupt:
            self._quit()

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
            self._root.after(500, self._open_settings)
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

    def _open_settings(self) -> None:
        if self._config is None:
            return
        # Snapshot config BEFORE the settings window mutates it in-place.
        # _save() modifies the same object, so we need a deep copy for diffing.
        self._config_before_edit = self._config.model_copy(deep=True)
        self._settings_window = SettingsWindow(
            config=self._config,
            on_save=self._on_settings_saved,
        )
        self._settings_window.show(self._root)

    def _on_settings_saved(self, new_config: AppConfig) -> None:
        try:
            old_config = self._config_before_edit or new_config
            self._config = new_config
            logger.info("Configuration updated")

            # Apply display changes immediately (opacity, fonts, colors)
            if self._overlay:
                self._overlay.apply_config(new_config.display)

            # Check which sections actually changed
            audio_changed = old_config.audio != new_config.audio
            stt_changed = old_config.stt != new_config.stt
            translation_changed = old_config.translation != new_config.translation
            if old_config.glossary != new_config.glossary:
                translation_changed = True
                if new_config.stt.engine == STTEngineType.HAAS:
                    stt_changed = True

            # Only restart pipeline if audio/STT/translation config changed
            if not (audio_changed or stt_changed or translation_changed):
                logger.info("Only display/hotkey settings changed, no pipeline restart needed")
                if self._overlay:
                    self._overlay.show_status("Settings applied")
                return

            if self._overlay:
                self._overlay.show_status("Restarting pipeline...")

            def _on_ready() -> None:
                # Schedule start on main thread
                if self._root:
                    self._root.after(300, self._start_pipeline)

            def _on_error(e: Exception) -> None:
                if self._overlay:
                    self._overlay.show_status(f"Restart error: {e}")

            # Restart pipeline in background to avoid blocking the UI
            if self._pipeline_mgr:
                self._pipeline_mgr.restart_async(
                    new_config,
                    audio_changed=audio_changed,
                    stt_changed=stt_changed,
                    on_ready=_on_ready,
                    on_error=_on_error,
                )

        except Exception:
            logger.exception("Error applying settings")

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
