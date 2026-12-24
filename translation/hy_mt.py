"""Translation with Tencent's Hy-MT models through a local Ollama server.

These are dedicated translation models: they follow their own fixed prompt
format and reply with the bare translation, so the general prompt templates
and JSON output don't apply to them.
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

import httpx

from core.types import TranslationResult
from translation.base import Translator
from utils.glossary import GlossaryEntry, matching_terms
from utils.romaji import to_romaji

logger = logging.getLogger(__name__)

# Language names as the model's Chinese instructions expect them
_LANGUAGES = {
    "zh-TW": "繁体中文",
    "zh-CN": "简体中文",
    "zh": "简体中文",
    "en": "英语",
    "ja": "日语",
    "ko": "韩语",
    "fr": "法语",
    "de": "德语",
    "es": "西班牙语",
}
# Keep the model loaded through pauses; reloading takes several seconds
_KEEP_ALIVE = "10m"


def is_hy_mt(model: str) -> bool:
    return "hy-mt" in model.lower()


class HyMTTranslator(Translator):
    def __init__(
        self,
        model: str,
        base_url: str,
        glossary: Optional[list[GlossaryEntry]] = None,
    ) -> None:
        self._model = model
        self._glossary = glossary or []
        # Uses Ollama's own API: the OpenAI-compatible one has no keep_alive
        self._client = httpx.Client(
            base_url=base_url.rstrip("/").removesuffix("/v1"),
            timeout=60.0,  # the first request may have to load the model
            trust_env=False,
        )

    def build_prompt(self, text: str, target_lang: str) -> str:
        language = _LANGUAGES.get(target_lang, target_lang)
        terms = matching_terms(self._glossary, text)
        reference = ""
        if terms:
            reference = "参考下面的翻译：\n" + "".join(
                f"{t.source} 翻译成 {t.target}\n" for t in terms
            )
        return (
            f"{reference}将以下文本翻译为 {language}，"
            f"注意**只需要输出翻译后的结果，不要额外解释**：\n\n{text}"
        )

    def translate(
        self,
        text: str,
        source_lang: str = "ja",
        target_lang: str = "zh-TW",
        context: list[str] | None = None,
        is_stale: Optional[Callable[[], bool]] = None,
    ) -> TranslationResult:
        # context is deliberately unused: given earlier lines, the model
        # sometimes translates those instead of the requested one.
        translation = ""
        if not (is_stale and is_stale()):
            try:
                translation = self._generate(self.build_prompt(text, target_lang))
            except Exception as e:
                logger.error("Hy-MT translation error: %s", e)
                translation = f"[Translation error: {e}]"
        return TranslationResult(
            source=text,
            romaji=to_romaji(text) if source_lang == "ja" else "",
            translation=translation,
            source_lang=source_lang,
            target_lang=target_lang,
        )

    def _generate(self, prompt: str) -> str:
        response = self._client.post(
            "/api/generate",
            json={
                "model": self._model,
                "prompt": prompt,
                "stream": False,
                "keep_alive": _KEEP_ALIVE,
                "options": {"temperature": 0, "num_predict": 256},
            },
        )
        if response.is_error:
            raise RuntimeError(f"Ollama {response.status_code}: {response.text[:200]}")
        return response.json()["response"].strip()

    def is_available(self) -> bool:
        try:
            response = self._client.post("/api/show", json={"model": self._model}, timeout=5.0)
        except httpx.HTTPError:
            return False
        if response.is_error:
            logger.error("Ollama has no model '%s'", self._model)
            return False
        # An empty prompt just loads the model. Wait for it, so the first
        # lines don't time out while it loads.
        try:
            self._generate("")
        except Exception as e:
            logger.warning("Could not load %s: %s", self._model, e)
            return False
        logger.info("%s loaded", self._model)
        return True
