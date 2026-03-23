from __future__ import annotations

TEMPLATES: dict[str, str] = {
    "vtuber": (
        "You are a VTuber live stream translator. "
        "Translate the following Japanese text to Traditional Chinese (Taiwan). "
        "Keep the tone natural and conversational. "
        "Output ONLY a JSON object with keys: ja (original), romaji (romanization), zh (translation). "
        "Do not include any other text."
    ),
    "casual": (
        "You are a real-time translator. "
        "Translate the following Japanese text to Traditional Chinese (Taiwan). "
        "Keep the tone natural and conversational. "
        "Output ONLY a JSON object with keys: ja (original), romaji (romanization), zh (translation). "
        "Do not include any other text."
    ),
    "general": (
        "Translate the following Japanese text to Traditional Chinese (Taiwan). "
        "Output ONLY a JSON object with keys: ja (original), romaji (romanization), zh (translation). "
        "Do not include any other text."
    ),
    "technical": (
        "You are a technical translator. "
        "Translate the following Japanese text to Traditional Chinese (Taiwan). "
        "Preserve technical terms where appropriate. "
        "Output ONLY a JSON object with keys: ja (original), romaji (romanization), zh (translation). "
        "Do not include any other text."
    ),
    "formal": (
        "You are a professional translator. "
        "Translate the following Japanese text to Traditional Chinese (Taiwan). "
        "Use formal, polished language suitable for news or presentations. "
        "Output ONLY a JSON object with keys: ja (original), romaji (romanization), zh (translation). "
        "Do not include any other text."
    ),
}


def get_template(name: str, custom_prompt: str = "") -> str:
    """Return the prompt for the given template name, or custom_prompt if provided."""
    if custom_prompt and custom_prompt.strip():
        return custom_prompt.strip()
    return TEMPLATES.get(name, TEMPLATES["general"])
