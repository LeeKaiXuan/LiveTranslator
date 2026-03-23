from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

from core.types import AudioDevice, ProcessInfo


class AudioSource(ABC):
    """Abstract base class for audio capture sources."""

    @abstractmethod
    def start(self) -> None:
        """Start capturing audio."""

    @abstractmethod
    def read_chunk(self, num_samples: int = 4800) -> Optional[bytes]:
        """Read a chunk of PCM audio data (16kHz, 16-bit, mono).

        Returns None if no data is available.
        """

    @abstractmethod
    def stop(self) -> None:
        """Stop capturing audio."""

    @abstractmethod
    def is_active(self) -> bool:
        """Return True if the source is actively capturing."""

    def list_devices(self) -> list[AudioDevice]:
        """List available audio devices. Override if applicable."""
        return []

    def list_audio_processes(self) -> list[ProcessInfo]:
        """List processes currently producing audio. Override if applicable."""
        return []
