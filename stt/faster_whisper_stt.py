from __future__ import annotations

import importlib.util
import io
import logging
import os
import struct
import threading
import time
import wave
from collections import deque
from typing import Callable, Optional

from stt.base import STTEngine
from core.types import STTResult

logger = logging.getLogger(__name__)

# Add NVIDIA cuBLAS DLLs to PATH so ctranslate2 can find them
_cublas_spec = importlib.util.find_spec("nvidia.cublas")
if _cublas_spec and _cublas_spec.submodule_search_locations:
    for _loc in _cublas_spec.submodule_search_locations:
        _bin = os.path.join(_loc, "bin")
        if os.path.isdir(_bin) and _bin not in os.environ.get("PATH", ""):
            os.environ["PATH"] = _bin + os.pathsep + os.environ.get("PATH", "")
            logger.debug("Added to PATH: %s", _bin)

SAMPLE_RATE = 16000
CHUNK_DURATION = 5.0  # seconds per chunk sent to whisper
CHUNK_BYTES = int(SAMPLE_RATE * 2 * CHUNK_DURATION)  # 16-bit mono

# Known Whisper hallucinations — these appear when audio is silent or unclear
HALLUCINATIONS = {
    "ご視聴ありがとうございました",
    "ご視聴ありがとうございます",
    "チャンネル登録お願いします",
    "チャンネル登録よろしくお願いします",
    "チャンネル登録をお願いします",
    "チャンネル登録と高評価お願いします",
    "おやすみなさい",
    "お疲れ様でした",
    "お疲れ様です",
    "ではまた",
    "またね",
    "ありがとうございました",
    "ありがとうございます",
    "よろしくお願いします",
    "お願いします",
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
# Also filter segments where the same word repeats (e.g. "んんんんん")
MIN_UNIQUE_CHARS = 2

# Prevent native CUDA segfaults by keeping old model references alive.
# CTranslate2's destructor can segfault when freeing CUDA memory after
# prolonged GPU usage.  Orphaning the reference here avoids calling __del__;
# the OS reclaims all GPU memory at process exit regardless.
_orphaned_models: list = []


def _normalize(text: str) -> str:
    """Strip whitespace and common punctuation for hallucination matching."""
    import re
    return re.sub(r'[\s。、！？!?,.\-…・「」『』\u3000]+', '', text)


# Pre-compute normalized hallucination set
_HALLUCINATIONS_NORMALIZED = {_normalize(h) for h in HALLUCINATIONS}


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


class FasterWhisperSTT(STTEngine):
    """Speech-to-text using faster-whisper with VAD-based segmentation."""

    def __init__(
        self,
        model_size: str = "large-v3",
        language: str = "ja",
        chunk_duration: float = 5.0,
        beam_size: int = 5,
        vad_threshold: float = 0.3,
        vad_min_speech_ms: int = 100,
        vad_min_silence_ms: int = 500,
        vad_speech_pad_ms: int = 300,
        no_speech_threshold: float = 0.7,
    ) -> None:
        self._model_size = model_size
        self._language = language
        self._chunk_duration = chunk_duration
        self._chunk_bytes = int(SAMPLE_RATE * 2 * chunk_duration)
        self._beam_size = beam_size
        self._vad_threshold = vad_threshold
        self._vad_min_speech_ms = vad_min_speech_ms
        self._vad_min_silence_ms = vad_min_silence_ms
        self._vad_speech_pad_ms = vad_speech_pad_ms
        self._no_speech_threshold = no_speech_threshold
        self._model = None
        self._on_result: Optional[Callable[[STTResult], None]] = None
        self._active = False
        self._audio_buffer: deque[bytes] = deque()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None

    def start(self, on_result: Callable[[STTResult], None]) -> None:
        # Always update callback (needed when reusing engine across pipelines)
        self._on_result = on_result
        if self._active:
            return
        self._active = True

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

        self._thread = threading.Thread(target=self._process_loop, daemon=True)
        self._thread.start()

    def feed_audio(self, chunk: bytes) -> None:
        with self._lock:
            self._audio_buffer.append(chunk)

    def stop(self) -> None:
        self._active = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=10.0)
        # Only release the native model when the processing thread has fully
        # exited.  If the thread is still alive (join timed out), the model may
        # be in use by model.transcribe() — deleting it would cause a segfault.
        model = self._model
        self._model = None
        if model is not None:
            # Never explicitly delete CUDA models — CTranslate2's native
            # destructor can segfault after prolonged GPU usage.  Orphan
            # the reference so Python never calls __del__ on it.
            _orphaned_models.append(model)
            logger.info("CUDA model orphaned (total orphaned: %d)", len(_orphaned_models))
        self._thread = None
        logger.info("FasterWhisperSTT stopped")

    @staticmethod
    def supported_languages() -> list[str]:
        return ["ja", "en", "zh", "ko", "fr", "de", "es"]

    @staticmethod
    def available_models() -> list[str]:
        return ["tiny", "base", "small", "medium", "large-v3"]

    def _process_loop(self) -> None:
        """Accumulate audio in fixed-size chunks and send to whisper.

        No manual energy-based VAD — faster-whisper's built-in Silero VAD
        handles speech detection. This avoids filtering out quiet audio
        from system capture.
        """
        buf = bytearray()

        while self._active:
            chunk = None
            with self._lock:
                if self._audio_buffer:
                    chunk = self._audio_buffer.popleft()

            if chunk is None:
                time.sleep(0.01)
                continue

            buf.extend(chunk)

            if len(buf) >= self._chunk_bytes:
                self._transcribe(bytes(buf))
                buf.clear()

    def _transcribe(self, audio_data: bytes) -> None:
        if not self._active or self._model is None or self._on_result is None:
            return

        try:
            import numpy as np

            # Convert PCM bytes to float32 numpy array
            samples = np.frombuffer(audio_data, dtype=np.int16).astype(np.float32) / 32768.0

            segments_iter, info = self._model.transcribe(
                samples,
                language=self._language,
                beam_size=self._beam_size,
                vad_filter=True,
                vad_parameters=dict(
                    threshold=self._vad_threshold,
                    min_speech_duration_ms=self._vad_min_speech_ms,
                    min_silence_duration_ms=self._vad_min_silence_ms,
                    speech_pad_ms=self._vad_speech_pad_ms,
                ),
            )
            # Materialize immediately — the iterator lazily reads from the native
            # model, so we must not hold it across a potential model deletion.
            segments = list(segments_iter)

            text_parts = []
            for segment in segments:
                text = segment.text.strip()
                if not text:
                    continue
                # Filter known hallucinations (normalized matching)
                if _is_hallucination(text):
                    logger.debug("Filtered hallucination: %s", text)
                    continue
                # Filter repetitive gibberish (e.g. "んんんんん")
                if len(set(text.replace(" ", ""))) < MIN_UNIQUE_CHARS:
                    logger.debug("Filtered repetitive: %s", text)
                    continue
                # Filter low-confidence segments
                if hasattr(segment, "no_speech_prob") and segment.no_speech_prob > self._no_speech_threshold:
                    logger.debug("Filtered low-confidence (no_speech=%.2f): %s", segment.no_speech_prob, text)
                    continue
                text_parts.append(text)

            full_text = " ".join(text_parts).strip()
            if full_text:
                logger.info("STT: %s", full_text)
                self._on_result(
                    STTResult(
                        text=full_text,
                        language=self._language,
                        confidence=getattr(info, "language_probability", 0.0),
                    )
                )
        except Exception:
            logger.exception("Transcription error")
