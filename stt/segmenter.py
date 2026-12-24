"""Streaming speech segmentation: cut audio at pauses, not at fixed times."""

from __future__ import annotations

from typing import Callable, Optional

import numpy as np

SAMPLE_RATE = 16000
FRAME = 512  # samples per Silero VAD step (32 ms)
_CONTEXT = 64  # samples of the previous frame Silero expects before each frame


class SileroProbability:
    """Speech probability of consecutive frames, using the Silero VAD model
    bundled with faster-whisper. Keeps the model state between calls."""

    def __init__(self) -> None:
        from faster_whisper.vad import get_vad_model
        self._session = get_vad_model().session
        self.reset()

    def reset(self) -> None:
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._context = np.zeros(_CONTEXT, dtype=np.float32)

    def __call__(self, frame: np.ndarray) -> float:
        x = frame.astype(np.float32) / 32768.0
        out, self._h, self._c = self._session.run(
            None,
            {
                "input": np.concatenate([self._context, x])[None, :],
                "h": self._h,
                "c": self._c,
            },
        )
        self._context = x[-_CONTEXT:]
        return float(np.asarray(out).reshape(-1)[0])


class SpeechSegmenter:
    """Turns a PCM stream into utterances.

    An utterance ends after min_silence_ms without speech. One that reaches
    max_speech_s is cut at its quietest recent moment, and the remainder
    starts the next utterance, so no audio is lost or heard twice.
    """

    def __init__(
        self,
        threshold: float = 0.3,
        min_speech_ms: int = 100,
        min_silence_ms: int = 400,
        speech_pad_ms: int = 200,
        max_speech_s: float = 12.0,
        probability: Optional[Callable[[np.ndarray], float]] = None,
    ) -> None:
        def frames(ms: float) -> int:
            return max(1, round(ms * SAMPLE_RATE / 1000 / FRAME))

        self._threshold = threshold
        # Hysteresis, so a dip inside a word doesn't count as a pause. Scaled
        # for low thresholds: subtracting a constant would leave an exit level
        # near zero that background music never drops below.
        self._exit_threshold = max(threshold - 0.15, threshold * 0.6)
        self._min_speech = frames(min_speech_ms)
        self._min_silence = frames(min_silence_ms)
        self._pad = frames(speech_pad_ms)
        self._max = max(frames(max_speech_s * 1000), self._min_silence + self._pad + 1)
        self._probability = probability or SileroProbability()
        self._partial = np.zeros(0, dtype=np.int16)
        self._reset()

    def _reset(self) -> None:
        self._frames: list[np.ndarray] = []
        self._probs: list[float] = []
        self._speaking = False
        self._speech_frames = 0
        self._silence_run = 0

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    def feed(self, pcm: bytes) -> list[np.ndarray]:
        """Add 16 kHz mono int16 PCM; return the utterances that ended."""
        data = np.concatenate([self._partial, np.frombuffer(pcm, dtype=np.int16)])
        usable = len(data) - len(data) % FRAME
        self._partial = data[usable:]
        done = []
        for i in range(0, usable, FRAME):
            utterance = self._step(data[i : i + FRAME])
            if utterance is not None:
                done.append(utterance)
        return done

    def flush(self) -> Optional[np.ndarray]:
        """End the current utterance now, e.g. because the audio stopped."""
        if self._speaking and len(self._partial):
            self._frames.append(self._partial)
            self._probs.append(0.0)
        self._partial = np.zeros(0, dtype=np.int16)
        utterance = self._take(len(self._frames)) if self._speaking else None
        self._reset()
        if hasattr(self._probability, "reset"):
            self._probability.reset()
        return utterance

    def _step(self, frame: np.ndarray) -> Optional[np.ndarray]:
        p = self._probability(frame)
        self._frames.append(frame)
        self._probs.append(p)

        if not self._speaking:
            if p < self._threshold:
                # Remember just enough audio to pad the start of the next one
                del self._frames[: -self._pad], self._probs[: -self._pad]
                return None
            self._speaking = True

        if p >= self._threshold:
            self._speech_frames += 1
        self._silence_run = self._silence_run + 1 if p < self._exit_threshold else 0

        if self._silence_run >= self._min_silence:
            tail = max(0, self._silence_run - self._pad)
            utterance = self._take(len(self._frames) - tail)
            keep_f, keep_p = self._frames[-self._pad :], self._probs[-self._pad :]
            self._reset()
            self._frames, self._probs = keep_f, keep_p
            return utterance

        if len(self._frames) >= self._max:
            return self._cut_long()
        return None

    def _cut_long(self) -> Optional[np.ndarray]:
        # Quietest moment (3-frame average) in the later half of the utterance
        start = len(self._probs) // 2
        smooth = np.convolve(self._probs[start:], np.ones(3) / 3, mode="valid")
        cut = start + int(np.argmin(smooth)) + 2
        utterance = self._take(cut)
        rest_f, rest_p = self._frames[cut:], self._probs[cut:]
        self._reset()
        self._frames, self._probs, self._speaking = rest_f, rest_p, True
        self._speech_frames = sum(p >= self._threshold for p in rest_p)
        for p in reversed(rest_p):
            if p >= self._exit_threshold:
                break
            self._silence_run += 1
        return utterance

    def _take(self, end: int) -> Optional[np.ndarray]:
        if self._speech_frames < self._min_speech or end <= 0:
            return None
        return np.concatenate(self._frames[:end])
