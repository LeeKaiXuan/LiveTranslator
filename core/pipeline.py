from __future__ import annotations

import logging
import queue
import threading
import time
from collections import deque
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from typing import Optional

from audio.base import AudioSource
from audio.device_manager import create_audio_source
from core.config import AppConfig
from core.events import EventBus, EventType
from core.types import AppState, STTResult, TranslationBackend, TranslationResult
from display.base import Display
from stt.base import STTEngine
from translation.base import Translator
from utils.glossary import parse_glossary, prompt_suffix, recognizer_keywords

logger = logging.getLogger(__name__)


def _segmenter_options(config: AppConfig) -> dict:
    sc = config.stt
    return dict(
        threshold=sc.vad_threshold,
        min_speech_ms=sc.vad_min_speech_ms,
        min_silence_ms=sc.vad_min_silence_ms,
        speech_pad_ms=sc.vad_speech_pad_ms,
        max_speech_s=sc.max_speech_s,
    )


def _create_faster_whisper(config: AppConfig) -> STTEngine:
    from stt.faster_whisper_stt import FasterWhisperSTT
    sc = config.stt
    return FasterWhisperSTT(
        model_size=sc.model_size,
        language=sc.language,
        segmenter_options=_segmenter_options(config),
        beam_size=sc.beam_size,
        no_speech_threshold=sc.no_speech_threshold,
    )


def create_stt_engine(config: AppConfig) -> STTEngine:
    """Factory: create STT engine based on config."""
    from core.types import STTEngineType

    if config.stt.engine == STTEngineType.FASTER_WHISPER:
        return _create_faster_whisper(config)
    elif config.stt.engine == STTEngineType.HAAS:
        from stt.haas_stt import HaasSTT
        return HaasSTT(
            executable=config.stt.haas_executable,
            model_path=config.stt.haas_model,
            segmenter_options=_segmenter_options(config),
            keywords=recognizer_keywords(parse_glossary(config.glossary)),
        )
    elif config.stt.engine == STTEngineType.GOOGLE:
        from stt.google_stt import GoogleSTT
        lang = config.stt.language
        if "-" not in lang:
            lang = {"ja": "ja-JP", "en": "en-US", "zh": "zh-TW", "ko": "ko-KR"}.get(lang, lang)
        return GoogleSTT(language=lang)
    elif config.stt.engine == STTEngineType.VOSK:
        logger.warning("VOSK not yet implemented, falling back to faster-whisper")
        return _create_faster_whisper(config)
    else:
        raise ValueError(f"Unknown STT engine: {config.stt.engine}")


def _ollama_url(config: AppConfig) -> str:
    # Windows tries IPv6 first for "localhost", which Ollama doesn't listen
    # on; every new connection then takes 2 s longer
    return config.translation.ollama_url.replace("//localhost", "//127.0.0.1")


def create_translator(config: AppConfig) -> Translator:
    """Factory: create translator based on config."""
    tc = config.translation
    glossary = parse_glossary(config.glossary)
    ollama_url = _ollama_url(config)

    if tc.backend == TranslationBackend.OLLAMA:
        from translation.hy_mt import HyMTTranslator, is_hy_mt
        if is_hy_mt(tc.active_model):
            return HyMTTranslator(
                model=tc.active_model, base_url=ollama_url, glossary=glossary,
            )

    # The other backends are general LLMs that take the glossary as part of
    # their system prompt
    custom_prompt = tc.custom_prompt
    if suffix := prompt_suffix(glossary):
        from translation.prompt_templates import get_template
        custom_prompt = get_template(tc.prompt_template, custom_prompt) + suffix

    if tc.backend == TranslationBackend.OLLAMA:
        from translation.ollama import OllamaTranslator
        return OllamaTranslator(
            model=tc.active_model,
            base_url=ollama_url,
            template=tc.prompt_template,
            custom_prompt=custom_prompt,
        )
    elif tc.backend == TranslationBackend.GEMINI:
        from translation.gemini import GeminiTranslator
        return GeminiTranslator(
            api_key=tc.gemini_api_key,
            model=tc.active_model,
            template=tc.prompt_template,
            custom_prompt=custom_prompt,
        )
    elif tc.backend == TranslationBackend.OPENAI:
        from translation.openai_translator import OpenAITranslator
        return OpenAITranslator(
            api_key=tc.openai_api_key,
            model=tc.active_model,
            template=tc.prompt_template,
            custom_prompt=custom_prompt,
        )
    else:
        raise ValueError(f"Unknown translation backend: {tc.backend}")


class Pipeline:
    """Orchestrates audio → STT → translation → display."""

    def __init__(
        self,
        config: AppConfig,
        event_bus: EventBus,
        display: Display,
    ) -> None:
        self._config = config
        self._bus = event_bus
        self._display = display
        self._audio_source: Optional[AudioSource] = None
        self._stt_engine: Optional[STTEngine] = None
        self._translator: Optional[Translator] = None
        self._active = False
        self._paused = False
        self._music_mode = config.music_mode
        self._context: deque[str] = deque(maxlen=config.translation.context_window)
        self._audio_thread: Optional[threading.Thread] = None
        self._translation_executor: Optional[ThreadPoolExecutor] = None
        # Translations in the order they were spoken, with their deadlines
        self._pending: queue.Queue[tuple[str, Future, float]] = queue.Queue()
        self._display_thread: Optional[threading.Thread] = None

    @property
    def is_paused(self) -> bool:
        return self._paused

    @property
    def is_music_mode(self) -> bool:
        return self._music_mode

    def detach_audio_source(self) -> Optional[AudioSource]:
        """Remove and return the audio source without stopping it.

        Use this to hand off a running audio source to a new pipeline,
        so persistent connections (e.g. Chrome tab WebSocket) survive restarts.
        """
        source = self._audio_source
        self._audio_source = None
        return source

    def detach_stt_engine(self) -> Optional[STTEngine]:
        """Remove and return the STT engine without stopping it.

        Use this to hand off a running STT engine to a new pipeline,
        avoiding expensive CUDA model reload and potential segfaults.
        """
        engine = self._stt_engine
        self._stt_engine = None
        return engine

    def start(
        self,
        audio_source: Optional[AudioSource] = None,
        stt_engine: Optional[STTEngine] = None,
    ) -> None:
        """Initialize and start all pipeline components.

        Args:
            audio_source: If provided, reuse this already-running audio source
                instead of creating a new one.
            stt_engine: If provided, reuse this already-loaded STT engine
                instead of loading a new model.
        """
        logger.info("Starting pipeline...")
        self._display.show_status("Initializing...")

        # Create components
        if audio_source is not None:
            self._audio_source = audio_source
            logger.info("Reusing existing audio source")
        else:
            self._audio_source = create_audio_source(self._config.audio)
        if stt_engine is not None:
            self._stt_engine = stt_engine
            logger.info("Reusing existing STT engine")
        else:
            self._stt_engine = create_stt_engine(self._config)
        self._translator = create_translator(self._config)

        # Verify translation backend is reachable
        backend_name = self._config.translation.backend.value
        self._display.show_status(f"Checking {backend_name} connection...")
        if self._config.translation.backend == TranslationBackend.OLLAMA:
            from translation.ollama_server import ensure_running
            self._display.show_status("Waiting for Ollama (up to a minute after a reboot)...")
            ensure_running(_ollama_url(self._config))
        if not self._translator.is_available():
            msg = {
                "ollama": "Ollama not running or model missing. Will retry on first translation.",
                "gemini": "Gemini API check failed. Will retry on first translation.",
                "openai": "OpenAI API check failed. Will retry on first translation.",
            }.get(backend_name, f"{backend_name} check failed.")
            logger.warning(msg)
            self._display.show_status(msg)
            # Don't return — continue starting the pipeline, let translation attempts show errors

        # Determine translation concurrency
        max_workers = 1 if self._config.translation.backend == TranslationBackend.OLLAMA else 5
        self._translation_executor = ThreadPoolExecutor(max_workers=max_workers)

        # Start STT with callback
        self._stt_engine.start(on_result=self._on_stt_result)

        # Start audio capture (skip if reusing an already-running source)
        if audio_source is None:
            self._audio_source.start()

        self._active = True

        # Show translations in spoken order, whichever finishes first
        self._display_thread = threading.Thread(target=self._display_loop, daemon=True)
        self._display_thread.start()

        # Audio feed thread
        self._audio_thread = threading.Thread(target=self._audio_feed_loop, daemon=True)
        self._audio_thread.start()

        self._bus.emit(EventType.STATE_CHANGED, AppState.RUNNING)
        self._display.show_status("Listening...")
        logger.info("Pipeline started")

    def request_stop(self) -> None:
        """Signal all loops to stop without blocking. A full stop() may follow.

        Safe to call from any thread; used to force-stop a pipeline whose
        stop() will run in an isolated thread (native-crash containment).
        """
        self._active = False

    def stop(self) -> None:
        """Stop all pipeline components. Never hangs — all joins have timeouts."""
        logger.info("Stopping pipeline...")
        self._active = False

        # Stop each component in its own try/except so one failure doesn't block others
        try:
            if self._stt_engine:
                self._stt_engine.stop()
        except Exception:
            logger.warning("Error stopping STT engine")

        try:
            if self._audio_source:
                self._audio_source.stop()
        except Exception:
            logger.warning("Error stopping audio source")

        try:
            if self._audio_thread and self._audio_thread.is_alive():
                self._audio_thread.join(timeout=2.0)
        except Exception:
            pass

        try:
            if self._translation_executor:
                executor = self._translation_executor
                # Shut down in a helper thread so we don't block indefinitely
                def _shutdown():
                    try:
                        executor.shutdown(wait=True, cancel_futures=True)
                    except TypeError:
                        executor.shutdown(wait=True)
                    except Exception:
                        pass
                t = threading.Thread(target=_shutdown, daemon=True)
                t.start()
                t.join(timeout=5.0)
        except Exception:
            pass

        self._stt_engine = None
        self._audio_source = None
        self._audio_thread = None
        self._translation_executor = None

        try:
            self._bus.emit(EventType.STATE_CHANGED, AppState.STOPPED)
        except Exception:
            pass
        logger.info("Pipeline stopped")

    def toggle_pause(self) -> None:
        self._paused = not self._paused
        state = AppState.PAUSED if self._paused else AppState.RUNNING
        self._bus.emit(EventType.STATE_CHANGED, state)
        status = "Paused" if self._paused else "Listening..."
        self._display.show_status(status)
        logger.info("Pipeline %s", status.lower())

    def toggle_music_mode(self) -> None:
        self._music_mode = not self._music_mode
        status = "Music mode ON" if self._music_mode else "Music mode OFF"
        self._display.show_status(status)
        logger.info(status)

    def _audio_feed_loop(self) -> None:
        """Continuously read audio and feed to STT."""
        while self._active:
            if self._paused or self._audio_source is None or self._stt_engine is None:
                time.sleep(0.05)
                continue

            chunk = self._audio_source.read_chunk()
            if chunk:
                self._stt_engine.feed_audio(chunk)
                self._bus.emit(EventType.AUDIO_CHUNK, chunk)
            else:
                time.sleep(0.01)

    def _on_stt_result(self, result: STTResult) -> None:
        """Handle STT result: dispatch translation and return immediately.

        Called from the STT processing thread — must not block, or
        transcription stalls and audio latency drifts.
        """
        if not self._active or self._paused:
            return

        self._bus.emit(EventType.STT_FINAL, result)
        text = result.text.strip()
        if not text:
            return

        logger.info("STT: %s", text)
        self._display.show_status("Translating...")
        self._bus.emit(EventType.PRE_TRANSLATE, text)

        # Music mode: show text without translation
        if self._music_mode:
            from utils.romaji import to_romaji
            tr = TranslationResult(
                source=text,
                romaji=to_romaji(text),
                translation=f"\U0001f3b5 {text}",
            )
            self._display.show_translation(tr)
            self._bus.emit(EventType.POST_TRANSLATE, tr)
            return

        if self._translation_executor is None or self._translator is None:
            return

        # A line is only given up once it is too old to be useful, not merely
        # because someone kept talking
        deadline = time.monotonic() + self._config.translation.timeout

        try:
            future = self._translation_executor.submit(
                self._translator.translate,
                text,
                self._config.stt.language,
                self._config.translation.target_lang,
                list(self._context),
                is_stale=lambda: not self._active or time.monotonic() > deadline,
            )
        except RuntimeError:
            return  # Executor shut down during pipeline stop
        self._pending.put((text, future, deadline))

    def _display_loop(self) -> None:
        while self._active:
            try:
                text, future, deadline = self._pending.get(timeout=0.2)
            except queue.Empty:
                continue
            self._display_when_ready(text, future, deadline)

    def _display_when_ready(self, text: str, future: Future, deadline: float) -> None:
        try:
            tr = future.result(timeout=max(0.0, deadline - time.monotonic()))
        except (FutureTimeoutError, CancelledError):
            tr = None
        except Exception:
            logger.exception("Translation failed")
            if self._active:
                self._display.show_status("Translation error")
            return

        if not self._active:
            return
        if tr is None or not tr.translation:
            # Still show what was said rather than losing the line
            logger.warning("Translation timed out for: %s", text[:50])
            self._display.show_translation(
                TranslationResult(source=text, romaji="", translation="(translation timed out)")
            )
            return
        self._context.append(tr.translation)
        self._display.show_translation(tr)
        self._bus.emit(EventType.POST_TRANSLATE, tr)
