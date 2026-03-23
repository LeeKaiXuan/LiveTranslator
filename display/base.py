from __future__ import annotations

from abc import ABC, abstractmethod

from core.types import TranslationResult


class Display(ABC):
    """Abstract base class for subtitle display outputs."""

    @abstractmethod
    def show_translation(self, result: TranslationResult) -> None:
        """Display a new translation result."""

    @abstractmethod
    def show_status(self, message: str) -> None:
        """Display a status message."""

    @abstractmethod
    def clear(self) -> None:
        """Clear the display."""
