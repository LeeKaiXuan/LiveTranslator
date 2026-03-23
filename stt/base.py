from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable

from core.types import STTResult

# All languages we care about, with display names
ALL_LANGUAGES = {
    "ja": "Japanese",
    "en": "English",
    "zh": "Chinese",
    "ko": "Korean",
    "fr": "French",
    "de": "German",
    "es": "Spanish",
}


class STTEngine(ABC):
    """Abstract base class for speech-to-text engines."""

    @abstractmethod
    def start(self, on_result: Callable[[STTResult], None]) -> None:
        """Start the STT engine. Call on_result when text is recognized."""

    @abstractmethod
    def feed_audio(self, chunk: bytes) -> None:
        """Feed a chunk of PCM audio (16kHz, 16-bit, mono) to the engine."""

    @abstractmethod
    def stop(self) -> None:
        """Stop the STT engine and release resources."""

    @staticmethod
    @abstractmethod
    def supported_languages() -> list[str]:
        """Return list of supported language codes."""

    @staticmethod
    @abstractmethod
    def available_models() -> list[str]:
        """Return list of available model size/name options."""
