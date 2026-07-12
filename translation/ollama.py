from __future__ import annotations

import logging
from typing import Callable, Optional

from openai import OpenAI

from core.types import TranslationResult
from translation.base import Translator
from translation.prompt_templates import get_template
from utils.json_parse import extract_json
from utils.romaji import to_romaji

logger = logging.getLogger(__name__)


class OllamaTranslator(Translator):
    """Translation via local Ollama server (OpenAI-compatible API)."""

    def __init__(
        self,
        model: str = "qwen2.5:7b",
        base_url: str = "http://localhost:11434/v1",
        template: str = "vtuber",
        custom_prompt: str = "",
    ) -> None:
        self._model = model
        self._template = template
        self._custom_prompt = custom_prompt
        self._client = OpenAI(base_url=base_url, api_key="ollama", timeout=10.0)

    def translate(
        self,
        text: str,
        source_lang: str = "ja",
        target_lang: str = "zh-TW",
        context: list[str] | None = None,
        is_stale: Optional[Callable[[], bool]] = None,
    ) -> TranslationResult:
        romaji = to_romaji(text) if source_lang == "ja" else ""

        # Skip if a newer STT result has already superseded this request
        if is_stale and is_stale():
            return TranslationResult(
                source=text, romaji=romaji, translation="",
                source_lang=source_lang, target_lang=target_lang,
            )

        system_prompt = get_template(self._template, self._custom_prompt)

        messages = [{"role": "system", "content": system_prompt}]
        if context:
            messages.append({
                "role": "system",
                "content": f"Previous translations for context: {'; '.join(context[-3:])}",
            })
        messages.append({"role": "user", "content": text})

        try:
            response = self._client.chat.completions.create(
                model=self._model,
                messages=messages,
                max_tokens=100,
                temperature=0.3,
                response_format={"type": "json_object"},
            )
            content = response.choices[0].message.content or ""
            parsed = extract_json(content)

            if parsed:
                zh = parsed.get("zh", content)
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
        except Exception as e:
            err_str = str(e)
            if "Connection" in type(e).__name__ or "ConnectError" in err_str:
                logger.error("Ollama not reachable: %s", err_str)
            else:
                logger.exception("Ollama translation error")
            return TranslationResult(
                source=text,
                romaji=romaji,
                translation=f"[Translation error: {e}]",
                source_lang=source_lang,
                target_lang=target_lang,
            )

    def is_available(self) -> bool:
        try:
            self._client.models.list()
            return True
        except Exception:
            return False
