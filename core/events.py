from __future__ import annotations

import logging
import threading
from collections import defaultdict
from enum import Enum
from typing import Any, Callable

logger = logging.getLogger(__name__)


class EventType(str, Enum):
    AUDIO_CHUNK = "audio_chunk"
    STT_PARTIAL = "stt_partial"
    STT_FINAL = "stt_final"
    PRE_TRANSLATE = "pre_translate"
    POST_TRANSLATE = "post_translate"
    DISPLAY_UPDATE = "display_update"
    CONFIG_CHANGED = "config_changed"
    STATE_CHANGED = "state_changed"
    ERROR = "error"


Callback = Callable[..., Any]


class EventBus:
    """Thread-safe publish/subscribe event bus."""

    def __init__(self) -> None:
        self._subscribers: dict[EventType, list[Callback]] = defaultdict(list)
        self._lock = threading.Lock()

    def subscribe(self, event_type: EventType, callback: Callback) -> None:
        with self._lock:
            self._subscribers[event_type].append(callback)

    def unsubscribe(self, event_type: EventType, callback: Callback) -> None:
        with self._lock:
            try:
                self._subscribers[event_type].remove(callback)
            except ValueError:
                pass

    def emit(self, event_type: EventType, *args: Any, **kwargs: Any) -> None:
        with self._lock:
            callbacks = list(self._subscribers[event_type])
        for cb in callbacks:
            try:
                cb(*args, **kwargs)
            except Exception:
                logger.exception("Error in event handler for %s", event_type)

    def clear(self) -> None:
        with self._lock:
            self._subscribers.clear()
