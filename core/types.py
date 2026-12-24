from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class AudioSourceType(str, Enum):
    PROCESS = "process"
    WASAPI_LOOPBACK = "wasapi_loopback"
    STEREO_MIX = "stereo_mix"
    STREAM_EXTRACT = "stream_extract"
    CHROME_TAB = "chrome_tab"


class STTEngineType(str, Enum):
    FASTER_WHISPER = "faster_whisper"
    HAAS = "haas"
    GOOGLE = "google"
    VOSK = "vosk"


class TranslationBackend(str, Enum):
    OLLAMA = "ollama"
    GEMINI = "gemini"
    OPENAI = "openai"


class AppState(str, Enum):
    STARTING = "starting"
    RUNNING = "running"
    PAUSED = "paused"
    ERROR = "error"
    STOPPED = "stopped"


@dataclass
class AudioDevice:
    index: int
    name: str
    channels: int
    sample_rate: int
    is_loopback: bool = False


@dataclass
class ProcessInfo:
    pid: int
    name: str
    title: str = ""


@dataclass
class STTResult:
    text: str
    language: str = "ja"
    confidence: float = 0.0
    is_partial: bool = False


@dataclass
class TranslationResult:
    source: str
    romaji: str
    translation: str
    source_lang: str = "ja"
    target_lang: str = "zh-TW"
    timestamp: float = field(default_factory=time.time)

    def is_empty(self) -> bool:
        return not self.translation.strip()


@dataclass
class SubtitleEntry:
    result: TranslationResult
    timestamp: float = 0.0
