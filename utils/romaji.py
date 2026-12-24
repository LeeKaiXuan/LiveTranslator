from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

_kakasi = None


def _get_kakasi():
    global _kakasi
    if _kakasi is None:
        try:
            import pykakasi

            _kakasi = pykakasi.kakasi()
        except ImportError:
            logger.warning("pykakasi not installed, romaji conversion disabled")
            return None
    return _kakasi


def to_romaji(text: str) -> str:
    """Convert Japanese text to romaji using pykakasi."""
    kakasi = _get_kakasi()
    if kakasi is None:
        return ""
    try:
        result = kakasi.convert(text)
        return " ".join(item["hepburn"] for item in result)
    except Exception:
        logger.exception("Romaji conversion failed")
        return ""


def to_hiragana(text: str) -> str:
    """Convert Japanese text to hiragana using pykakasi."""
    kakasi = _get_kakasi()
    if kakasi is None:
        return ""
    return "".join(item["hira"] for item in kakasi.convert(text))
