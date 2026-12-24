from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Optional

import yaml
from pydantic import BaseModel, Field, field_validator

from core.types import AudioSourceType, STTEngineType, TranslationBackend

logger = logging.getLogger(__name__)

CONFIG_FILE = Path("config.yaml")

# API keys are kept out of the config files, in one file beside them whose name
# says what it holds. It has a section per config: config.yaml: {gemini_api_key: ...}
API_KEYS_FILE = "api_keys.secret.yaml"
_API_KEYS = ("gemini_api_key", "openai_api_key")  # fields of TranslationConfig

# Active config path — overridable via --config so multiple instances can
# run with separate settings (e.g. dual-stream translation).
_config_path: Path = CONFIG_FILE


def set_config_path(path: str | Path) -> None:
    """Override the config file location. Call before load/save_config."""
    global _config_path
    _config_path = Path(path)
    logger.info("Config path set to %s", _config_path)


def get_config_path() -> Path:
    return _config_path


class AudioConfig(BaseModel):
    source_type: AudioSourceType = AudioSourceType.WASAPI_LOOPBACK
    device_id: Optional[int] = None
    process_pid: Optional[int] = None
    sample_rate: int = 16000
    ws_port: int = 8765


class STTConfig(BaseModel):
    engine: STTEngineType = STTEngineType.FASTER_WHISPER
    language: str = "ja"
    model_size: str = "large-v3"
    # Whisper parameters
    beam_size: int = 5
    # Haas parameters (paths are relative to the project folder)
    haas_executable: str = "models/speechcpp/speech.exe"
    haas_model: str = "models/Haas-629M-ja-v1.5-Q8_0.gguf"
    # Segmentation: audio is cut into utterances at pauses
    max_speech_s: float = 12.0  # longer utterances are cut at a quiet moment
    vad_threshold: float = 0.3  # lower = more sensitive (0.0-1.0)
    vad_min_speech_ms: int = 100  # minimum speech duration to keep
    vad_min_silence_ms: int = 400  # pause that ends an utterance
    vad_speech_pad_ms: int = 300  # padding around detected speech
    # Whisper hallucination filter: above this no_speech_prob, segments are
    # dropped if Whisper is also unsure of the words
    no_speech_threshold: float = 0.7

    @field_validator("engine", mode="before")
    @classmethod
    def _replace_removed_engine(cls, engine: Any) -> Any:
        # Vosk was offered up to 2.0.0, but always ran Whisper
        return STTEngineType.FASTER_WHISPER if engine == "vosk" else engine


class TranslationConfig(BaseModel):
    backend: TranslationBackend = TranslationBackend.OLLAMA
    ollama_model: str = "qwen2.5:7b"
    gemini_model: str = "gemini-2.5-flash-lite"
    openai_model: str = "gpt-4o-mini"
    target_lang: str = "zh-TW"
    prompt_template: str = "vtuber"
    custom_prompt: str = ""  # If non-empty, overrides prompt_template
    context_window: int = 3
    timeout: float = 5.0
    ollama_url: str = "http://127.0.0.1:11434/v1"
    # Stored in API_KEYS_FILE
    gemini_api_key: str = ""
    openai_api_key: str = ""

    @property
    def active_model(self) -> str:
        """Return the model name for the currently selected backend."""
        if self.backend == TranslationBackend.OLLAMA:
            return self.ollama_model
        elif self.backend == TranslationBackend.GEMINI:
            return self.gemini_model
        elif self.backend == TranslationBackend.OPENAI:
            return self.openai_model
        return self.ollama_model


class DisplayConfig(BaseModel):
    width: int = 800
    height: int = 450
    opacity: float = 0.85
    font_family: str = "Microsoft JhengHei"
    font_size_translation: int = 18
    font_size_source: int = 14
    font_size_romaji: int = 10
    color_translation: str = "#00ff00"
    color_source: str = "#ffffff"
    color_romaji: str = "#d8d8d8"
    color_background: str = "#000000"
    history_count: int = 4
    click_through: bool = False
    position_x: Optional[int] = None
    position_y: Optional[int] = None


class HotkeyConfig(BaseModel):
    # Disable in secondary instances — global hotkeys are system-wide, so
    # two instances would both react to every press.
    enabled: bool = True
    toggle_pause: str = "ctrl+shift+t"
    toggle_music: str = "ctrl+shift+m"
    show_settings: str = "ctrl+shift+s"
    toggle_click_through: str = "ctrl+shift+x"


class AppConfig(BaseModel):
    audio: AudioConfig = Field(default_factory=AudioConfig)
    stt: STTConfig = Field(default_factory=STTConfig)
    translation: TranslationConfig = Field(default_factory=TranslationConfig)
    display: DisplayConfig = Field(default_factory=DisplayConfig)
    hotkeys: HotkeyConfig = Field(default_factory=HotkeyConfig)
    music_mode: bool = False
    # Names and terms, one per line: source | readings | translation
    glossary: str = ""


def _read_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _read_all_keys(config_path: Path) -> dict[str, dict[str, str]]:
    path = config_path.parent / API_KEYS_FILE
    if not path.exists():
        return {}
    try:
        return _read_yaml(path)
    except yaml.YAMLError:
        # The original error quotes the file, and would put keys in the logs
        raise ValueError(f"{path.name} is not valid YAML") from None


def _save_keys(keys: dict[str, str], config_path: Path) -> None:
    sections = _read_all_keys(config_path)
    if sections.get(config_path.name, {}) == keys:
        return
    if keys:
        sections[config_path.name] = keys
    else:
        del sections[config_path.name]
    path = config_path.parent / API_KEYS_FILE
    # Replaced in one step, so other processes never read half a file
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        "# SECRET: the API keys of LiveTranslator. Do not open, share or commit this file.\n"
        + yaml.dump(sections, allow_unicode=True),
        encoding="utf-8",
    )
    os.replace(temporary, path)


def read_config(path: Path) -> AppConfig:
    """Like load_config, but raises on a broken file instead of using defaults,
    so that saving afterwards can't wipe the user's settings."""
    config = AppConfig(**_read_yaml(path))
    for name, key in _read_all_keys(path).get(path.name, {}).items():
        # A key in the config file itself is from an older version, or was
        # just entered by hand; move_api_keys() will move it
        if name in _API_KEYS and not getattr(config.translation, name):
            setattr(config.translation, name, key)
    return config


def move_api_keys(path: Path) -> None:
    """Move API keys out of a config file, where older versions kept them."""
    if not path.exists():
        return
    try:
        translation = _read_yaml(path).get("translation") or {}
        if any(name in translation for name in _API_KEYS):
            save_config(read_config(path), path)
    except Exception:  # a broken file is reported when it is used
        logger.exception("Failed to move the API keys out of %s", path)


def load_config(path: Optional[Path] = None) -> AppConfig:
    path = path or _config_path
    if path.exists():
        try:
            return read_config(path)
        except Exception:
            logger.exception("Failed to load config from %s, using defaults", path)
    return AppConfig()


def save_config(config: AppConfig, path: Optional[Path] = None) -> None:
    path = path or _config_path
    try:
        data = config.model_dump(mode="json")
        keys = {name: data["translation"].pop(name) for name in _API_KEYS}
        # Before the config, so that moved keys are never in neither file
        _save_keys({name: key for name, key in keys.items() if key}, path)
        path.write_text(yaml.dump(data, default_flow_style=False, allow_unicode=True), encoding="utf-8")
        logger.info("Config saved to %s", path)
    except Exception:
        logger.exception("Failed to save config to %s", path)
        raise
