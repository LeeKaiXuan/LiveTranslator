from __future__ import annotations

import importlib.util
import logging
import os
import re

import numpy as np

from stt.segmented import SegmentedSTT

logger = logging.getLogger(__name__)

# Add NVIDIA cuBLAS DLLs to PATH so ctranslate2 can find them
_cublas_spec = importlib.util.find_spec("nvidia.cublas")
if _cublas_spec and _cublas_spec.submodule_search_locations:
    for _loc in _cublas_spec.submodule_search_locations:
        _bin = os.path.join(_loc, "bin")
        if os.path.isdir(_bin) and _bin not in os.environ.get("PATH", ""):
            os.environ["PATH"] = _bin + os.pathsep + os.environ.get("PATH", "")
            logger.debug("Added to PATH: %s", _bin)

# Known Whisper hallucinations — these appear when audio is silent or unclear
HALLUCINATIONS = {
    "ご視聴ありがとうございました",
    "ご視聴ありがとうございます",
    "チャンネル登録お願いします",
    "チャンネル登録よろしくお願いします",
    "チャンネル登録をお願いします",
    "チャンネル登録と高評価お願いします",
    "字幕",
    "字幕視聴",
    "字幕は自動生成されています",
    "最後まで見てくれてありがとう",
    "次の動画でお会いしましょう",
    "それではまた次の動画で",
    "MBSニュース",
    "Thanks for watching",
    "Thank you for watching",
    "Please subscribe",
    "Subtitles by",
    "Subscribe to my channel",
    "Like and subscribe",
}
# Whisper invents these too, but people also really say them: only drop them
# when Whisper itself suspects there was no speech.
AMBIGUOUS_PHRASES = {
    "おやすみなさい",
    "お疲れ様でした",
    "お疲れ様です",
    "ではまた",
    "またね",
    "ありがとうございました",
    "ありがとうございます",
    "よろしくお願いします",
    "お願いします",
}
# avg_logprob below this means Whisper is unsure of the words themselves
# (the same limit Whisper's own no-speech rule uses)
LOW_CONFIDENCE_LOGPROB = -1.0
# Also filter segments where the same word repeats (e.g. "んんんんん")
MIN_UNIQUE_CHARS = 2

# Prevent native CUDA segfaults by keeping old model references alive.
# CTranslate2's destructor can segfault when freeing CUDA memory after
# prolonged GPU usage.  Orphaning the reference here avoids calling __del__;
# the OS reclaims all GPU memory at process exit regardless.
_orphaned_models: list = []


def _normalize(text: str) -> str:
    """Strip whitespace and common punctuation for hallucination matching."""
    return re.sub(r'[\s。、！？!?,.\-…・「」『』\u3000]+', '', text)


# Pre-compute normalized hallucination set
_HALLUCINATIONS_NORMALIZED = {_normalize(h) for h in HALLUCINATIONS}
_AMBIGUOUS_NORMALIZED = {_normalize(h) for h in AMBIGUOUS_PHRASES}


def _is_hallucination(text: str) -> bool:
    """Check if text matches a known hallucination (normalized, ignoring punctuation/spaces)."""
    norm = _normalize(text)
    if not norm:
        return True
    # Exact normalized match
    if norm in _HALLUCINATIONS_NORMALIZED:
        return True
    # Check if the entire text is just a hallucination with minor additions
    for h in _HALLUCINATIONS_NORMALIZED:
        if h and len(h) > 3 and h in norm and len(norm) < len(h) + 5:
            return True
    return False


def rejection_reason(
    text: str, no_speech_prob: float, avg_logprob: float, no_speech_threshold: float
) -> str:
    """Why a segment should be dropped, or "" to keep it."""
    if _is_hallucination(text):
        return "hallucination"
    # Repetitive gibberish (e.g. "んんんんん")
    if len(set(text.replace(" ", ""))) < MIN_UNIQUE_CHARS:
        return "repetitive"
    if no_speech_prob > no_speech_threshold:
        # no_speech_prob alone is not evidence: large-v3 often gives clear
        # speech 0.7-0.9 while being confident of every word.
        if avg_logprob < LOW_CONFIDENCE_LOGPROB:
            return "low-confidence"
        if _normalize(text) in _AMBIGUOUS_NORMALIZED:
            return "ambiguous phrase, probably no speech"
    return ""


class FasterWhisperSTT(SegmentedSTT):
    """Speech-to-text using faster-whisper."""

    def __init__(
        self,
        model_size: str,
        language: str,
        segmenter_options: dict,
        beam_size: int = 5,
        no_speech_threshold: float = 0.7,
    ) -> None:
        super().__init__(language, segmenter_options)
        self._model_size = model_size
        self._beam_size = beam_size
        self._no_speech_threshold = no_speech_threshold
        self._model = None

    @staticmethod
    def supported_languages() -> list[str]:
        return ["ja", "en", "zh", "ko", "fr", "de", "es"]

    @staticmethod
    def available_models() -> list[str]:
        # large-v3-turbo needs about half the VRAM of large-v3 and is faster,
        # but makes more mistakes in Japanese, above all in emotional speech
        return ["tiny", "base", "small", "medium", "large-v3", "large-v3-turbo"]

    def _load(self) -> None:
        logger.info("Loading faster-whisper model '%s'...", self._model_size)
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            raise RuntimeError(
                "faster-whisper is not installed. Install with: pip install faster-whisper"
            )

        # Try GPU first, fall back to CPU if CUDA libraries are missing
        try:
            self._model = WhisperModel(
                self._model_size,
                device="cuda",
                compute_type="float16",
            )
            logger.info("faster-whisper model loaded on GPU (CUDA)")
        except RuntimeError as e:
            logger.warning("CUDA failed (%s), falling back to CPU", e)
            self._model = WhisperModel(
                self._model_size,
                device="cpu",
                compute_type="int8",
            )
            logger.info("faster-whisper model loaded on CPU (int8)")

    def _unload(self) -> None:
        # Never explicitly delete CUDA models — CTranslate2's native
        # destructor can segfault after prolonged GPU usage, or if the worker
        # is still inside transcribe().  Orphan the reference so Python never
        # calls __del__ on it.
        if self._model is not None:
            _orphaned_models.append(self._model)
            self._model = None
            logger.info("CUDA model orphaned (total orphaned: %d)", len(_orphaned_models))

    def _recognize(self, audio: np.ndarray) -> str:
        model = self._model
        if model is None:
            return ""
        # The segmenter already found the speech, so Whisper's own VAD is off
        segments, _info = model.transcribe(
            audio.astype(np.float32) / 32768.0,
            language=self._language,
            beam_size=self._beam_size,
        )
        kept = []
        for segment in segments:
            text = segment.text.strip()
            if not text:
                continue
            reason = rejection_reason(
                text, segment.no_speech_prob, segment.avg_logprob, self._no_speech_threshold
            )
            if reason:
                logger.debug(
                    "Filtered %s (no_speech=%.2f, logprob=%.2f): %s",
                    reason, segment.no_speech_prob, segment.avg_logprob, text,
                )
                continue
            kept.append(text)
        return " ".join(kept)
