from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable, Optional

from core.types import TranslationResult


class Translator(ABC):
    """Abstract base class for translation engines."""

    @abstractmethod
    def translate(
        self,
        text: str,
        source_lang: str = "ja",
        target_lang: str = "zh-TW",
        context: list[str] | None = None,
        is_stale: Optional[Callable[[], bool]] = None,
    ) -> TranslationResult:
        """Translate text and return a TranslationResult.

        Args:
            is_stale: Optional callback; returns True when a newer STT result
                has superseded this request. Backends should check it before
                expensive work (and between retries) and return an empty
                translation to signal the result should be discarded.
        """

    @abstractmethod
    def is_available(self) -> bool:
        """Check if the translation backend is reachable."""
