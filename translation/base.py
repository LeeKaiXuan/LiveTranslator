from __future__ import annotations

from abc import ABC, abstractmethod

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
    ) -> TranslationResult:
        """Translate text and return a TranslationResult."""

    @abstractmethod
    def is_available(self) -> bool:
        """Check if the translation backend is reachable."""
