from __future__ import annotations

from core.types import STTEngineType


def get_engine_class(engine_type: STTEngineType):
    """Return the STT engine class for the given type."""
    if engine_type == STTEngineType.FASTER_WHISPER:
        from stt.faster_whisper_stt import FasterWhisperSTT
        return FasterWhisperSTT
    elif engine_type == STTEngineType.HAAS:
        from stt.haas_stt import HaasSTT
        return HaasSTT
    elif engine_type == STTEngineType.GOOGLE:
        from stt.google_stt import GoogleSTT
        return GoogleSTT
    raise ValueError(f"Unknown STT engine: {engine_type}")


def get_supported_languages(engine_type: STTEngineType) -> list[str]:
    return get_engine_class(engine_type).supported_languages()


def get_available_models(engine_type: STTEngineType) -> list[str]:
    return get_engine_class(engine_type).available_models()
