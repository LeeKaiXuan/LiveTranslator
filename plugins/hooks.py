from __future__ import annotations

from enum import Enum


class HookPoint(str, Enum):
    AUDIO_CAPTURED = "audio_captured"
    STT_PARTIAL = "stt_partial"
    STT_FINAL = "stt_final"
    PRE_TRANSLATE = "pre_translate"
    POST_TRANSLATE = "post_translate"
    DISPLAY_UPDATE = "display_update"
