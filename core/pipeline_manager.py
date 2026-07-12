from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional

from audio.base import AudioSource
from core.config import AppConfig
from core.events import EventBus
from core.pipeline import Pipeline
from display.base import Display
from stt.base import STTEngine

logger = logging.getLogger(__name__)

# A restart that takes longer than this is assumed dead (e.g. native crash
# skipped the finally block) and its lock is forcibly replaced.
RESTART_DEADLINE_S = 60.0
# How long to wait for the old pipeline to stop before abandoning it.
STOP_TIMEOUT_S = 15.0


class PipelineManager:
    """Owns the pipeline lifecycle: create, start, stop, and settings-driven
    restarts.

    Restarts are hardened against native CUDA crashes: the old pipeline is
    stopped in an isolated daemon thread with a timeout, and deadline-based
    lock recovery replaces the restart lock if a previous restart never
    finished.
    """

    def __init__(self, event_bus: EventBus, display: Display) -> None:
        self._bus = event_bus
        self._display = display
        self._pipeline: Optional[Pipeline] = None
        # Components detached from the old pipeline, consumed by the next start()
        self._reused_audio_source: Optional[AudioSource] = None
        self._reused_stt_engine: Optional[STTEngine] = None
        self._restart_lock = threading.Lock()
        self._restart_deadline: float = 0.0

    @property
    def pipeline(self) -> Optional[Pipeline]:
        return self._pipeline

    def create(self, config: AppConfig) -> None:
        """Create the initial pipeline (does not start it)."""
        self._pipeline = Pipeline(config=config, event_bus=self._bus, display=self._display)

    def start(self) -> None:
        """Start the current pipeline, consuming any reused components."""
        if self._pipeline is None:
            return
        reused_source = self._reused_audio_source
        self._reused_audio_source = None
        reused_stt = self._reused_stt_engine
        self._reused_stt_engine = None
        self._pipeline.start(audio_source=reused_source, stt_engine=reused_stt)

    def stop(self) -> None:
        if self._pipeline:
            self._pipeline.stop()

    def restart_async(
        self,
        new_config: AppConfig,
        audio_changed: bool,
        stt_changed: bool,
        on_ready: Callable[[], None],
        on_error: Callable[[Exception], None],
    ) -> bool:
        """Replace the pipeline in a background thread.

        Components whose config did not change are detached from the old
        pipeline and handed to the next start() (keeps the Chrome tab
        WebSocket alive, avoids CUDA model reload).

        Returns False if a restart is already in progress (call is ignored).
        Both callbacks are invoked from the worker thread: on_ready once the
        new pipeline exists (caller schedules start, e.g. via tk after);
        on_error on failure.
        """
        now = time.monotonic()
        if not self._restart_lock.acquire(blocking=False):
            if now < self._restart_deadline:
                logger.warning("Pipeline restart already in progress, skipping")
                return False
            # Previous restart exceeded its deadline (possible native crash
            # that skipped the finally block). Replace the stale lock.
            logger.warning("Previous restart exceeded deadline, forcing lock recovery")
            self._restart_lock = threading.Lock()
            self._restart_lock.acquire()
        self._restart_deadline = now + RESTART_DEADLINE_S

        def _restart() -> None:
            try:
                old_pipeline = self._pipeline
                reused_source: Optional[AudioSource] = None
                reused_stt: Optional[STTEngine] = None

                # If audio config unchanged, keep the audio source alive
                # (preserves Chrome tab WebSocket connection, etc.)
                if not audio_changed and old_pipeline:
                    reused_source = old_pipeline.detach_audio_source()
                    if reused_source:
                        logger.info("Audio config unchanged, reusing audio source")

                # If STT config unchanged, keep the STT engine alive
                # (avoids expensive CUDA model reload and potential segfaults)
                if not stt_changed and old_pipeline:
                    reused_stt = old_pipeline.detach_stt_engine()
                    if reused_stt:
                        logger.info("STT config unchanged, reusing STT engine")

                if old_pipeline:
                    self._stop_isolated(old_pipeline)

                self._pipeline = Pipeline(
                    config=new_config,
                    event_bus=self._bus,
                    display=self._display,
                )
                self._reused_audio_source = reused_source
                self._reused_stt_engine = reused_stt
                on_ready()
            except Exception as e:
                logger.exception("Failed to restart pipeline after settings change")
                self._pipeline = None
                self._reused_audio_source = None
                self._reused_stt_engine = None
                on_error(e)
            finally:
                self._restart_lock.release()

        threading.Thread(target=_restart, daemon=True).start()
        return True

    @staticmethod
    def _stop_isolated(pipeline: Pipeline) -> None:
        """Stop a pipeline in an isolated daemon thread so a native crash
        (e.g. CUDA segfault) doesn't kill the calling thread."""
        pipeline.request_stop()
        # Flush logs so diagnostic context is on disk before entering the
        # potentially dangerous native destructor path
        for handler in logging.getLogger().handlers:
            handler.flush()

        def _do_stop() -> None:
            try:
                pipeline.stop()
            except Exception:
                logger.warning("Error stopping old pipeline")

        stop_thread = threading.Thread(target=_do_stop, daemon=True)
        stop_thread.start()
        stop_thread.join(timeout=STOP_TIMEOUT_S)
        if stop_thread.is_alive():
            logger.warning("Old pipeline stop timed out, continuing with new pipeline")
