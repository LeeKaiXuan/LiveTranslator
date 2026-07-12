from __future__ import annotations

import itertools
import logging
import random
import time
from typing import Callable, Optional

from google import genai
from google.genai import errors as genai_errors

from core.types import TranslationResult
from translation.base import Translator
from translation.prompt_templates import get_template
from utils.json_parse import extract_json
from utils.romaji import to_romaji

logger = logging.getLogger(__name__)

FALLBACK_MODELS = [
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-2.0-flash-lite",
]

MAX_RETRIES = 3
BACKOFF_BASE = 1.0  # seconds; exponential: base * 2**attempt + jitter
BACKOFF_CAP = 8.0
RETRYABLE_STATUSES = (429, 503, 504)


def _get_status(err: Exception) -> int:
    # google-genai exposes the HTTP code as `code` (not status_code)
    return getattr(err, "code", 0) or 0


def _backoff_sleep(attempt: int) -> float:
    delay = min(BACKOFF_CAP, BACKOFF_BASE * (2 ** attempt))
    return delay * (0.5 + random.random() * 0.5)  # 50–100% jitter


class GeminiTranslator(Translator):
    """Translation via Google Gemini API (new google-genai SDK).

    Supports multiple API keys (comma-separated) with round-robin rotation
    to distribute load and reduce 503 errors. The configured model is always
    tried first; fallback models are only used transiently when it errors.
    """

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-2.5-flash-lite",
        template: str = "vtuber",
        custom_prompt: str = "",
    ) -> None:
        self._template = template
        self._custom_prompt = custom_prompt
        self._primary_model = model

        # Support multiple API keys (comma or semicolon separated)
        raw_keys = [k.strip() for k in api_key.replace(";", ",").split(",") if k.strip()]
        if not raw_keys:
            raw_keys = [api_key]  # fallback to original even if empty
        self._api_keys = raw_keys
        self._clients = [
            genai.Client(api_key=k, http_options={"timeout": 30_000})
            for k in self._api_keys
        ]
        # Round-robin iterator over clients
        self._client_cycle = itertools.cycle(range(len(self._clients)))
        logger.info("GeminiTranslator initialized with %d API key(s)", len(self._api_keys))

    def translate(
        self,
        text: str,
        source_lang: str = "ja",
        target_lang: str = "zh-TW",
        context: list[str] | None = None,
        is_stale: Optional[Callable[[], bool]] = None,
    ) -> TranslationResult:
        romaji = to_romaji(text) if source_lang == "ja" else ""

        # Early exit: skip if a newer STT result has already arrived
        if is_stale and is_stale():
            return TranslationResult(
                source=text, romaji=romaji, translation="",
                source_lang=source_lang, target_lang=target_lang,
            )

        system_prompt = get_template(self._template, self._custom_prompt)

        prompt_parts = [system_prompt]
        if context:
            prompt_parts.append(f"Previous translations for context: {'; '.join(context[-3:])}")
        prompt_parts.append(f"Translate: {text}")
        contents = "\n".join(prompt_parts)

        # Always start from the configured model; fall back only on error.
        models_to_try = [self._primary_model]
        for fb in FALLBACK_MODELS:
            if fb != self._primary_model:
                models_to_try.append(fb)

        last_error = None
        for model in models_to_try:
            for attempt in range(MAX_RETRIES + 1):
                # Check staleness before each attempt
                if is_stale and is_stale():
                    return TranslationResult(
                        source=text, romaji=romaji, translation="",
                        source_lang=source_lang, target_lang=target_lang,
                    )
                try:
                    # Round-robin across API keys/clients
                    client_idx = next(self._client_cycle)
                    client = self._clients[client_idx]
                    response = client.models.generate_content(
                        model=model,
                        contents=contents,
                    )
                    content = response.text or ""
                    parsed = extract_json(content)

                    # Note transient fallback use, but don't persist it:
                    # the next call starts from the configured model again.
                    if model != self._primary_model:
                        logger.info("Used fallback model this call: %s", model)

                    if parsed:
                        zh = parsed.get("zh", content)
                        # LLMs sometimes return a list instead of a string
                        if isinstance(zh, list):
                            zh = "; ".join(str(x) for x in zh)
                        return TranslationResult(
                            source=parsed.get("ja", text),
                            romaji=parsed.get("romaji", romaji),
                            translation=str(zh),
                            source_lang=source_lang,
                            target_lang=target_lang,
                        )
                    return TranslationResult(
                        source=text,
                        romaji=romaji,
                        translation=content,
                        source_lang=source_lang,
                        target_lang=target_lang,
                    )

                except (genai_errors.ServerError, genai_errors.ClientError) as e:
                    last_error = e
                    status = _get_status(e)
                    # 429 is a ClientError; 503/504 are ServerError. All are retryable.
                    if status in RETRYABLE_STATUSES and attempt < MAX_RETRIES:
                        delay = _backoff_sleep(attempt)
                        logger.warning(
                            "Gemini %s returned %d, retry %d/%d in %.2fs...",
                            model, status, attempt + 1, MAX_RETRIES, delay,
                        )
                        time.sleep(delay)
                        continue
                    # 4xx other than 429 (400/401/403/404) → don't retry, try next model
                    logger.warning(
                        "Gemini model %s failed (%s), trying next model...", model, status or e,
                    )
                    break

                except Exception as e:
                    last_error = e
                    # httpx.TimeoutException and transient network errors → retry with backoff
                    is_timeout = "Timeout" in type(e).__name__ or "timeout" in str(e).lower()
                    if is_timeout and attempt < MAX_RETRIES:
                        delay = _backoff_sleep(attempt)
                        logger.warning(
                            "Gemini %s timed out, retry %d/%d in %.2fs...",
                            model, attempt + 1, MAX_RETRIES, delay,
                        )
                        time.sleep(delay)
                        continue
                    logger.error("Gemini error: %s", e)
                    break

        # All models failed
        err_msg = str(last_error) if last_error else "Unknown error"
        # Keep it short for the overlay
        if "high demand" in err_msg or "503" in err_msg:
            short_msg = "[Gemini overloaded, try again shortly]"
        else:
            short_msg = f"[Gemini error: {err_msg[:80]}]"

        return TranslationResult(
            source=text,
            romaji=romaji,
            translation=short_msg,
            source_lang=source_lang,
            target_lang=target_lang,
        )

    def is_available(self) -> bool:
        import time
        for attempt in range(3):
            try:
                # Use first client for availability check
                list(self._clients[0].models.list(config={"page_size": 1}))
                return True
            except Exception as e:
                logger.warning("Gemini availability check failed (attempt %d/3): %s", attempt + 1, e)
                if attempt < 2:
                    time.sleep(1)
        return False
