from __future__ import annotations

import logging
from typing import Optional

from audio.base import AudioSource
from audio.process_capture import ProcessCaptureSource
from audio.wasapi_loopback import WasapiLoopbackSource
from core.config import AudioConfig, save_config
from core.types import AudioDevice, AudioSourceType, ProcessInfo

logger = logging.getLogger(__name__)


def _has_stereo_mix() -> bool:
    """Check if a stereo mix device is available."""
    source = WasapiLoopbackSource()
    devices = source.list_devices()
    keywords = ["stereo mix", "立體聲混音", "cable output", "what u hear"]
    for dev in devices:
        if any(kw in dev.name.lower() for kw in keywords):
            return True
    return False


def create_audio_source(config: AudioConfig) -> AudioSource:
    """Factory: create the appropriate AudioSource based on config.

    Falls back to WASAPI loopback if stereo mix is unavailable,
    and updates config accordingly.
    """
    if config.source_type == AudioSourceType.CHROME_TAB:
        from audio.chrome_tab_capture import ChromeTabCaptureSource
        return ChromeTabCaptureSource(port=config.ws_port)

    if config.source_type == AudioSourceType.PROCESS:
        if config.process_pid is None:
            raise ValueError("process_pid must be set for per-process capture")
        return ProcessCaptureSource(pid=config.process_pid)

    if config.source_type == AudioSourceType.STEREO_MIX:
        if not _has_stereo_mix():
            logger.warning("Stereo Mix not found, falling back to WASAPI Loopback")
            config.source_type = AudioSourceType.WASAPI_LOOPBACK
            config.device_id = None
            try:
                from core.config import AppConfig, CONFIG_FILE
                # Save the fallback so it persists
                if CONFIG_FILE.exists():
                    import yaml
                    data = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8")) or {}
                    data.setdefault("audio", {})["source_type"] = "wasapi_loopback"
                    data["audio"]["device_id"] = None
                    CONFIG_FILE.write_text(
                        yaml.dump(data, default_flow_style=False, allow_unicode=True),
                        encoding="utf-8",
                    )
                    logger.info("Config updated: audio source changed to wasapi_loopback")
            except Exception:
                logger.warning("Could not save fallback config")

    if config.source_type in (AudioSourceType.WASAPI_LOOPBACK, AudioSourceType.STEREO_MIX):
        return WasapiLoopbackSource(device_id=config.device_id)

    raise ValueError(f"Unsupported audio source type: {config.source_type}")


def list_audio_devices() -> list[AudioDevice]:
    """List all available audio input devices."""
    source = WasapiLoopbackSource()
    return source.list_devices()


def list_audio_processes() -> list[ProcessInfo]:
    """List visible window processes (with titles) for user selection."""
    from audio.process_capture import list_window_processes
    return list_window_processes()
