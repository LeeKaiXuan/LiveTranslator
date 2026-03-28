from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

logger = logging.getLogger(__name__)


def _fix_trailing_commas(s: str) -> str:
    """Remove trailing commas before } or ] (common LLM mistake)."""
    return re.sub(r",\s*([}\]])", r"\1", s)


def extract_json(text: str) -> Optional[dict[str, Any]]:
    """Extract a JSON object from LLM output, handling markdown code blocks and extra text."""
    # Try direct parse first
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        pass

    # Retry with trailing comma fix
    try:
        return json.loads(_fix_trailing_commas(text))
    except (json.JSONDecodeError, TypeError):
        pass

    # Try extracting from markdown code block
    match = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass
        try:
            return json.loads(_fix_trailing_commas(match.group(1)))
        except json.JSONDecodeError:
            pass

    # Try finding first { ... } block
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass
        try:
            return json.loads(_fix_trailing_commas(match.group(0)))
        except json.JSONDecodeError:
            pass

    logger.warning("Failed to extract JSON from: %s", text[:200])
    return None
