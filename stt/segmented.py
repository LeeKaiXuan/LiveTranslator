"""Base for engines that recognize one utterance at a time."""

from __future__ import annotations

import logging
import queue
import threading
import time
from abc import abstractmethod
from typing import Callable, Optional

import numpy as np

from core.types import STTResult
from stt.base import STTEngine
from stt.segmenter import SAMPLE_RATE, SpeechSegmenter

logger = logging.getLogger(__name__)

# Some sources deliver nothing at all while the system is silent, so the
# segmenter never sees the pause. End the utterance after this long instead.
IDLE_FLUSH_S = 0.8
BACKLOG_WARN_S = 10.0


class SegmentedSTT(STTEngine):
    """Cuts incoming audio into utterances and recognizes each one.

    Subclasses implement _load, _recognize and _unload; the first two run
    before and on the worker thread respectively.
    """

    def __init__(self, language: str, segmenter_options: dict) -> None:
        self._language = language
        self._segmenter_options = segmenter_options
        self._segmenter: Optional[SpeechSegmenter] = None
        self._on_result: Optional[Callable[[STTResult], None]] = None
        self._active = False
        self._audio: queue.Queue[bytes] = queue.Queue()
        self._thread: Optional[threading.Thread] = None

    @abstractmethod
    def _load(self) -> None:
        """Load the model. Raises RuntimeError with a user-facing message."""

    @abstractmethod
    def _recognize(self, audio: np.ndarray) -> str:
        """Return the text of one utterance (int16, 16 kHz mono)."""

    @abstractmethod
    def _unload(self) -> None:
        """Release the model. The worker may still be running if it hung."""

    def start(self, on_result: Callable[[STTResult], None]) -> None:
        # Always update callback (needed when reusing engine across pipelines)
        self._on_result = on_result
        if self._active:
            return
        self._segmenter = SpeechSegmenter(**self._segmenter_options)
        self._load()
        self._active = True
        self._thread = threading.Thread(target=self._process_loop, daemon=True)
        self._thread.start()

    def feed_audio(self, chunk: bytes) -> None:
        self._audio.put(chunk)

    def stop(self) -> None:
        self._active = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=10.0)
        self._unload()
        self._thread = None
        logger.info("%s stopped", type(self).__name__)

    def _process_loop(self) -> None:
        last_audio = time.monotonic()
        last_warning = 0.0
        while self._active:
            try:
                chunk = self._audio.get(timeout=0.1)
            except queue.Empty:
                if (
                    self._segmenter.is_speaking
                    and time.monotonic() - last_audio > IDLE_FLUSH_S
                ):
                    self._handle(self._segmenter.flush())
                continue
            last_audio = time.monotonic()
            for utterance in self._segmenter.feed(chunk):
                self._handle(utterance)

            backlog = self._audio.qsize() * len(chunk) / (2 * SAMPLE_RATE)
            if backlog > BACKLOG_WARN_S and last_audio - last_warning > 30:
                last_warning = last_audio
                logger.warning(
                    "Recognition is %.0f s behind; use a faster model", backlog
                )

    def _handle(self, utterance: Optional[np.ndarray]) -> None:
        if utterance is None or not self._active:
            return
        started = time.monotonic()
        try:
            text = self._recognize(utterance).strip()
        except Exception:
            logger.exception("Transcription error")
            return
        logger.debug(
            "Utterance %.1f s recognized in %.2f s",
            len(utterance) / SAMPLE_RATE, time.monotonic() - started,
        )
        if text and self._active and self._on_result:
            self._on_result(STTResult(text=text, language=self._language))
