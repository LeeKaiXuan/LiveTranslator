from __future__ import annotations

import logging
import struct
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

from stt.base import STTEngine
from core.types import STTResult

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
SILENCE_THRESHOLD = 500
MIN_SPEECH_DURATION = 0.5
MAX_SPEECH_DURATION = 10.0
SILENCE_DURATION = 0.6


class GoogleSTT(STTEngine):
    """Speech-to-text using Google Web Speech API via SpeechRecognition library."""

    def __init__(self, language: str = "ja-JP") -> None:
        self._language = language
        self._on_result: Optional[Callable[[STTResult], None]] = None
        self._active = False
        self._audio_buffer: deque[bytes] = deque()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._executor = ThreadPoolExecutor(max_workers=3)

    def start(self, on_result: Callable[[STTResult], None]) -> None:
        # Always update callback (needed when reusing engine across pipelines)
        self._on_result = on_result
        if self._active:
            return
        try:
            import speech_recognition  # noqa: F401
        except ImportError:
            raise RuntimeError(
                "SpeechRecognition is not installed. Install with: pip install SpeechRecognition"
            )
        self._active = True
        self._thread = threading.Thread(target=self._process_loop, daemon=True)
        self._thread.start()
        logger.info("GoogleSTT started (language=%s)", self._language)

    def feed_audio(self, chunk: bytes) -> None:
        with self._lock:
            self._audio_buffer.append(chunk)

    def stop(self) -> None:
        self._active = False
        self._executor.shutdown(wait=False)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5.0)
        logger.info("GoogleSTT stopped")

    @staticmethod
    def supported_languages() -> list[str]:
        return ["ja", "en", "zh", "ko", "fr", "de", "es"]

    @staticmethod
    def available_models() -> list[str]:
        return ["default"]

    def _process_loop(self) -> None:
        """Accumulate audio, detect speech boundaries, send to Google STT."""
        speech_buffer = bytearray()
        silence_samples = 0
        is_speaking = False

        while self._active:
            chunk = None
            with self._lock:
                if self._audio_buffer:
                    chunk = self._audio_buffer.popleft()

            if chunk is None:
                time.sleep(0.01)
                continue

            samples = struct.unpack(f"<{len(chunk) // 2}h", chunk)
            rms = (sum(s * s for s in samples) / len(samples)) ** 0.5 if samples else 0

            if rms > SILENCE_THRESHOLD:
                is_speaking = True
                silence_samples = 0
                speech_buffer.extend(chunk)
            elif is_speaking:
                silence_samples += len(chunk) // 2
                speech_buffer.extend(chunk)

                if silence_samples / SAMPLE_RATE >= SILENCE_DURATION:
                    duration = len(speech_buffer) / (SAMPLE_RATE * 2)
                    if duration >= MIN_SPEECH_DURATION:
                        audio_data = bytes(speech_buffer)
                        self._executor.submit(self._recognize, audio_data)
                    speech_buffer.clear()
                    silence_samples = 0
                    is_speaking = False

            if len(speech_buffer) / (SAMPLE_RATE * 2) >= MAX_SPEECH_DURATION:
                audio_data = bytes(speech_buffer)
                self._executor.submit(self._recognize, audio_data)
                speech_buffer.clear()
                silence_samples = 0
                is_speaking = False

    def _recognize(self, audio_data: bytes) -> None:
        if not self._on_result:
            return
        try:
            import speech_recognition as sr
            import io
            import wave

            # Convert raw PCM to WAV for SpeechRecognition
            wav_buffer = io.BytesIO()
            with wave.open(wav_buffer, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(SAMPLE_RATE)
                wf.writeframes(audio_data)
            wav_buffer.seek(0)

            recognizer = sr.Recognizer()
            with sr.AudioFile(wav_buffer) as source:
                audio = recognizer.record(source)

            text = recognizer.recognize_google(audio, language=self._language)
            if text and text.strip():
                logger.info("GoogleSTT: %s", text)
                self._on_result(STTResult(
                    text=text.strip(),
                    language=self._language.split("-")[0],
                ))
        except Exception as e:
            if "recognition" not in str(type(e).__name__).lower():
                logger.exception("Google STT recognition error")
