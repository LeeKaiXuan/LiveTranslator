from __future__ import annotations

import logging
import tkinter as tk
from tkinter import ttk
from typing import Any

from audio.device_manager import list_audio_devices, list_audio_processes
from core.config import AppConfig
from core.types import AudioSourceType, STTEngineType, TranslationBackend
from stt import get_supported_languages, get_available_models
from stt.base import ALL_LANGUAGES
from ui.tooltip import tip

logger = logging.getLogger(__name__)


def _differences(old: dict, new: dict) -> dict:
    """The parts of new that differ from old, keeping the nesting."""
    result = {}
    for key, value in new.items():
        if isinstance(value, dict):
            if nested := _differences(old[key], value):
                result[key] = nested
        elif value != old[key]:
            result[key] = value
    return result


def merge(config: AppConfig, changes: dict) -> AppConfig:
    """A copy of config with changes (as given by SettingsPanel.changes)."""
    data = config.model_dump()
    for section, value in changes.items():
        if isinstance(value, dict):
            data[section].update(value)
        else:
            data[section] = value
    return AppConfig(**data)


class SettingsPanel(ttk.Frame):
    """Tabbed form for editing a config. Saving it is up to the owner."""

    def __init__(self, parent: tk.Misc, config: AppConfig) -> None:
        super().__init__(parent)
        self._config = config
        self._build()
        self._unchanged = self._collect()

    @property
    def config(self) -> AppConfig:
        """The config without the user's unapplied edits."""
        return self._config

    def changes(self) -> dict[str, Any]:
        """What the user has edited since the last mark_applied().

        Raises ValueError if a number field can't be read."""
        try:
            return _differences(self._unchanged, self._collect())
        except tk.TclError as e:
            raise ValueError(f"A number field is empty or invalid ({e})") from None

    def mark_applied(self, config: AppConfig) -> None:
        """The edits are now part of config."""
        self._config = config
        self._unchanged = self._collect()

    @property
    def tab(self) -> int:
        return self._notebook.index("current")

    @tab.setter
    def tab(self, index: int) -> None:
        self._notebook.select(index)

    def _build(self) -> None:
        notebook = self._notebook = ttk.Notebook(self)
        notebook.pack(fill=tk.BOTH, expand=True)

        # Audio tab
        audio_frame = ttk.Frame(notebook, padding=10)
        notebook.add(audio_frame, text="Audio")
        self._build_audio_tab(audio_frame)

        # STT tab
        stt_frame = ttk.Frame(notebook, padding=10)
        notebook.add(stt_frame, text="STT")
        self._build_stt_tab(stt_frame)

        # Translation tab (scrollable only when content overflows)
        trans_outer = ttk.Frame(notebook)
        notebook.add(trans_outer, text="Translation")
        self._trans_canvas = tk.Canvas(trans_outer, highlightthickness=0)
        trans_scrollbar = ttk.Scrollbar(trans_outer, orient=tk.VERTICAL, command=self._trans_canvas.yview)
        trans_frame = ttk.Frame(self._trans_canvas, padding=10)
        trans_frame.bind("<Configure>", lambda e: self._trans_canvas.configure(
            scrollregion=self._trans_canvas.bbox("all")))
        self._trans_canvas.create_window((0, 0), window=trans_frame, anchor=tk.NW)
        self._trans_canvas.configure(yscrollcommand=trans_scrollbar.set)
        self._trans_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        trans_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        # Mouse wheel: only scroll when content exceeds visible area
        def _on_trans_mousewheel(event):
            bbox = self._trans_canvas.bbox("all")
            if bbox and bbox[3] > self._trans_canvas.winfo_height():
                self._trans_canvas.yview_scroll(-1 * (event.delta // 120), "units")
        self._trans_canvas.bind("<MouseWheel>", _on_trans_mousewheel)
        trans_frame.bind("<MouseWheel>", _on_trans_mousewheel)
        # Bind children recursively after build
        def _bind_scroll_children(widget):
            widget.bind("<MouseWheel>", _on_trans_mousewheel)
            for child in widget.winfo_children():
                _bind_scroll_children(child)
        self._bind_trans_scroll = _bind_scroll_children
        self._build_translation_tab(trans_frame)
        trans_frame.after(100, lambda: _bind_scroll_children(trans_frame))

        # Vocabulary tab
        vocabulary_frame = ttk.Frame(notebook, padding=10)
        notebook.add(vocabulary_frame, text="Vocabulary")
        self._build_vocabulary_tab(vocabulary_frame)

        # Display tab
        display_frame = ttk.Frame(notebook, padding=10)
        notebook.add(display_frame, text="Display")
        self._build_display_tab(display_frame)

        # Hotkeys tab
        hotkey_frame = ttk.Frame(notebook, padding=10)
        notebook.add(hotkey_frame, text="Hotkeys")
        self._build_hotkey_tab(hotkey_frame)

    def _build_audio_tab(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Audio Source:").grid(row=0, column=0, sticky=tk.W, pady=5)
        self._audio_source_var = tk.StringVar(value=self._config.audio.source_type.value)
        source_combo = ttk.Combobox(
            frame,
            textvariable=self._audio_source_var,
            values=[t.value for t in AudioSourceType if t != AudioSourceType.STREAM_EXTRACT],
            state="readonly",
            width=30,
        )
        source_combo.grid(row=0, column=1, sticky=tk.W, pady=5, padx=5)
        source_combo.bind("<<ComboboxSelected>>", self._on_audio_source_changed)
        tip(source_combo, "process = capture one app only\nwasapi_loopback = capture all system audio\nstereo_mix = legacy mode (needs Stereo Mix device)\nchrome_tab = capture a single browser tab via extension")

        # Process selection with window titles
        self._capture_label = ttk.Label(frame, text="Capture from:")
        self._capture_label.grid(row=1, column=0, sticky=tk.NW, pady=5)

        self._process_frame = ttk.Frame(frame)
        self._process_frame.grid(row=1, column=1, sticky=tk.EW, pady=5, padx=5)

        self._process_var = tk.StringVar()
        self._process_listbox = tk.Listbox(
            self._process_frame,
            height=8,
            width=60,
            selectmode=tk.SINGLE,
            exportselection=False,  # keep the choice when text is selected elsewhere
            font=("Consolas", 9),
        )
        scrollbar = ttk.Scrollbar(self._process_frame, orient=tk.VERTICAL, command=self._process_listbox.yview)
        self._process_listbox.configure(yscrollcommand=scrollbar.set)
        self._process_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self._process_btn_frame = ttk.Frame(frame)
        self._process_btn_frame.grid(row=2, column=1, sticky=tk.W, pady=5, padx=5)
        ttk.Button(self._process_btn_frame, text="Refresh", command=self._refresh_processes).pack(side=tk.LEFT)

        # Chrome Tab capture panel (shown when source = chrome_tab)
        self._chrome_tab_frame = ttk.LabelFrame(frame, text="Chrome Tab Capture", padding=8)
        self._chrome_tab_frame.grid(row=4, column=0, columnspan=2, sticky=tk.EW, pady=5, padx=5)

        ttk.Label(self._chrome_tab_frame, text="WebSocket Port:").grid(row=0, column=0, sticky=tk.W, pady=2)
        self._ws_port_var = tk.IntVar(value=self._config.audio.ws_port)
        ws_port_spin = ttk.Spinbox(
            self._chrome_tab_frame, textvariable=self._ws_port_var,
            from_=1024, to=65535, width=8,
        )
        ws_port_spin.grid(row=0, column=1, sticky=tk.W, pady=2, padx=5)
        tip(ws_port_spin, "Port for the WebSocket server that receives\naudio from the Chrome extension.")

        ttk.Label(
            self._chrome_tab_frame,
            text="Install the Chrome extension:\n"
            "1. Open chrome://extensions\n"
            "2. Enable Developer Mode\n"
            "3. Click 'Load unpacked' → select chrome_extension/ folder\n"
            "4. Click the extension icon → select a tab → Start Capture",
            font=("Segoe UI", 8), foreground="gray",
            justify=tk.LEFT,
        ).grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=(5, 0))

        ttk.Label(
            frame, text="Per-process: captures only the selected app's audio.\n"
            "WASAPI Loopback: captures all system audio.\n"
            "Stereo Mix: legacy mode (requires Stereo Mix device).\n"
            "Chrome Tab: capture a single browser tab via extension.",
            font=("Segoe UI", 8), foreground="gray",
        ).grid(row=5, column=0, columnspan=2, sticky=tk.W, pady=(10, 0), padx=5)

        self._processes = None  # listed when first shown
        self._update_process_list_state()

    def _build_stt_tab(self, frame: ttk.Frame) -> None:
        # Engine selector
        ttk.Label(frame, text="STT Engine:").grid(row=0, column=0, sticky=tk.W, pady=5)
        self._stt_engine_var = tk.StringVar(value=self._config.stt.engine.value)
        self._stt_engine_combo = ttk.Combobox(
            frame,
            textvariable=self._stt_engine_var,
            values=[e.value for e in STTEngineType],
            state="readonly",
            width=30,
        )
        self._stt_engine_combo.grid(row=0, column=1, sticky=tk.W, pady=5, padx=5)
        self._stt_engine_combo.bind("<<ComboboxSelected>>", self._on_stt_engine_changed)
        tip(self._stt_engine_combo, "haas: Japanese only, local, fast, ~0.7 GB VRAM, uses the Vocabulary tab\nfaster_whisper: Many languages, local, ~4 GB VRAM for large-v3\ngoogle: Cloud-based, simple but has rate limits\nvosk: Lightweight offline (not yet implemented)")

        # Model size (dynamic based on engine)
        ttk.Label(frame, text="Model:").grid(row=1, column=0, sticky=tk.W, pady=5)
        self._model_size_var = tk.StringVar(value=self._config.stt.model_size)
        self._model_size_combo = ttk.Combobox(
            frame,
            textvariable=self._model_size_var,
            state="readonly",
            width=30,
        )
        self._model_size_combo.grid(row=1, column=1, sticky=tk.W, pady=5, padx=5)
        tip(self._model_size_combo, "Larger models are more accurate but slower.\ntiny/base: Fast, lower accuracy\nsmall/medium: Balanced\nlarge-v3: Best accuracy (needs GPU)")

        # Language (dynamic based on engine, shown as "ja - Japanese")
        ttk.Label(frame, text="Language:").grid(row=2, column=0, sticky=tk.W, pady=5)
        self._language_display_var = tk.StringVar()
        self._language_combo = ttk.Combobox(
            frame,
            textvariable=self._language_display_var,
            state="readonly",
            width=30,
        )
        self._language_combo.grid(row=2, column=1, sticky=tk.W, pady=5, padx=5)
        tip(self._language_combo, "Language of the audio to recognize.\nOnly languages supported by the selected engine are shown.")

        # Populate model/language lists for current engine
        self._refresh_stt_options()

        # -- Advanced STT settings --
        adv_frame = ttk.LabelFrame(frame, text="Advanced", padding=8)
        adv_frame.grid(row=3, column=0, columnspan=2, sticky=tk.EW, pady=(10, 0), padx=5)

        sc = self._config.stt

        ttk.Label(adv_frame, text="Max Sentence (s):").grid(row=0, column=0, sticky=tk.W, pady=2)
        self._max_speech_var = tk.DoubleVar(value=sc.max_speech_s)
        w = ttk.Spinbox(adv_frame, textvariable=self._max_speech_var, from_=3.0, to=28.0,
                     increment=1.0, width=8)
        w.grid(row=0, column=1, sticky=tk.W, pady=2, padx=5)
        tip(w, "Audio is recognized at each pause in speech.\nWithout a pause, it is cut after this many seconds.\nSmaller = less delay for non-stop talkers.\nLarger = fewer sentences cut in half.")

        ttk.Label(adv_frame, text="Beam Size:").grid(row=0, column=2, sticky=tk.W, pady=2, padx=(15, 0))
        self._beam_size_var = tk.IntVar(value=sc.beam_size)
        w = ttk.Spinbox(adv_frame, textvariable=self._beam_size_var, from_=1, to=10, width=5)
        w.grid(row=0, column=3, sticky=tk.W, pady=2, padx=5)
        tip(w, "Whisper only. Number of candidate transcriptions explored.\nHigher = more accurate but slower.\n1 = fastest, 5 = default, 10 = most thorough.")

        ttk.Label(adv_frame, text="VAD Sensitivity:").grid(row=1, column=0, sticky=tk.W, pady=2)
        self._vad_threshold_var = tk.DoubleVar(value=sc.vad_threshold)
        vad_scale = ttk.Scale(adv_frame, variable=self._vad_threshold_var, from_=0.05, to=0.95,
                              orient=tk.HORIZONTAL, length=120)
        vad_scale.grid(row=1, column=1, sticky=tk.W, pady=2, padx=5)
        tip(vad_scale, "Voice Activity Detection threshold.\nLower = more sensitive, catches quieter speech but may pick up noise.\nHigher = stricter, ignores quiet audio.\nDefault: 0.3")

        ttk.Label(adv_frame, text="Min Speech (ms):").grid(row=2, column=0, sticky=tk.W, pady=2)
        self._vad_min_speech_var = tk.IntVar(value=sc.vad_min_speech_ms)
        w = ttk.Spinbox(adv_frame, textvariable=self._vad_min_speech_var, from_=50, to=1000,
                     increment=50, width=8)
        w.grid(row=2, column=1, sticky=tk.W, pady=2, padx=5)
        tip(w, "Minimum speech duration to keep (milliseconds).\nSegments shorter than this are discarded.\nHelps filter out clicks and pops.")

        ttk.Label(adv_frame, text="Min Silence (ms):").grid(row=2, column=2, sticky=tk.W, pady=2, padx=(15, 0))
        self._vad_min_silence_var = tk.IntVar(value=sc.vad_min_silence_ms)
        w = ttk.Spinbox(adv_frame, textvariable=self._vad_min_silence_var, from_=100, to=2000,
                     increment=50, width=8)
        w.grid(row=2, column=3, sticky=tk.W, pady=2, padx=5)
        tip(w, "Pause that ends a sentence and sends it off (ms).\nLower = subtitles appear sooner, but sentences split more often.\nHigher = more complete sentences, but later.")

        ttk.Label(adv_frame, text="Speech Pad (ms):").grid(row=3, column=0, sticky=tk.W, pady=2)
        self._vad_speech_pad_var = tk.IntVar(value=sc.vad_speech_pad_ms)
        w = ttk.Spinbox(adv_frame, textvariable=self._vad_speech_pad_var, from_=50, to=1000,
                     increment=50, width=8)
        w.grid(row=3, column=1, sticky=tk.W, pady=2, padx=5)
        tip(w, "Extra audio kept before and after detected speech (ms).\nPrevents cutting off the start/end of words.\nIncrease if words are getting clipped.")

        ttk.Label(adv_frame, text="No-Speech Filter:").grid(row=3, column=2, sticky=tk.W, pady=2, padx=(15, 0))
        self._no_speech_var = tk.DoubleVar(value=sc.no_speech_threshold)
        w = ttk.Spinbox(adv_frame, textvariable=self._no_speech_var, from_=0.1, to=1.0,
                     increment=0.05, width=8, format="%.2f")
        w.grid(row=3, column=3, sticky=tk.W, pady=2, padx=5)
        tip(w, "Whisper only. Drops text when Whisper suspects there was no\nspeech and is also unsure of the words.\nLower = stricter filtering.\nHigher = keeps more, but may include hallucinations.")

    def _on_audio_source_changed(self, _event=None) -> None:
        self._update_process_list_state()

    def _update_process_list_state(self) -> None:
        """Show/hide panels based on audio source type."""
        source = self._audio_source_var.get()
        is_process = source == AudioSourceType.PROCESS.value
        is_chrome = source == AudioSourceType.CHROME_TAB.value

        # Process list visibility
        state = tk.NORMAL if is_process else tk.DISABLED
        self._process_listbox.config(state=state)
        fg = "" if is_process else "gray"
        self._capture_label.config(foreground=fg)
        if is_process:
            self._process_frame.grid()
            self._process_btn_frame.grid()
            self._capture_label.grid()
            if self._processes is None:
                self._refresh_processes()
        else:
            self._process_frame.grid_remove()
            self._process_btn_frame.grid_remove()
            self._capture_label.grid_remove()

        # Chrome tab panel visibility
        if is_chrome:
            self._chrome_tab_frame.grid()
        else:
            self._chrome_tab_frame.grid_remove()

    def _on_stt_engine_changed(self, _event=None) -> None:
        self._refresh_stt_options()

    def _refresh_stt_options(self) -> None:
        """Update model and language lists based on the selected STT engine."""
        try:
            engine_type = STTEngineType(self._stt_engine_var.get())
        except ValueError:
            return

        # Update model list
        models = get_available_models(engine_type)
        self._model_size_combo["values"] = models
        if self._model_size_var.get() not in models and models:
            saved = self._config.stt.model_size
            self._model_size_var.set(saved if saved in models else models[0])

        # Update language list
        supported_codes = get_supported_languages(engine_type)
        lang_options = [f"{code} - {ALL_LANGUAGES.get(code, code)}" for code in supported_codes]
        self._language_combo["values"] = lang_options
        self._lang_code_map = {f"{c} - {ALL_LANGUAGES.get(c, c)}": c for c in supported_codes}

        # Set current selection
        current_lang = self._config.stt.language
        current_display = f"{current_lang} - {ALL_LANGUAGES.get(current_lang, current_lang)}"
        if current_display in lang_options:
            self._language_display_var.set(current_display)
        elif lang_options:
            self._language_display_var.set(lang_options[0])

    def _build_translation_tab(self, frame: ttk.Frame) -> None:
        # -- Common settings --
        common = ttk.LabelFrame(frame, text="Common", padding=8)
        common.pack(fill=tk.X, pady=(0, 5))

        row = 0
        ttk.Label(common, text="Backend:").grid(row=row, column=0, sticky=tk.W, pady=3)
        self._trans_backend_var = tk.StringVar(value=self._config.translation.backend.value)
        backend_combo = ttk.Combobox(
            common, textvariable=self._trans_backend_var,
            values=[b.value for b in TranslationBackend], state="readonly", width=28,
        )
        backend_combo.grid(row=row, column=1, sticky=tk.W, pady=3, padx=5)
        backend_combo.bind("<<ComboboxSelected>>", self._on_backend_changed)
        tip(backend_combo, "ollama: Free local translation (requires Ollama running)\ngemini: Google cloud API (fast, needs API key)\nopenai: OpenAI cloud API (needs API key)")

        row += 1
        ttk.Label(common, text="Prompt Template:").grid(row=row, column=0, sticky=tk.W, pady=3)
        self._prompt_template_var = tk.StringVar(value=self._config.translation.prompt_template)
        w = ttk.Combobox(
            common, textvariable=self._prompt_template_var,
            values=["vtuber", "casual", "general", "technical", "formal"], width=28,
        )
        w.grid(row=row, column=1, sticky=tk.W, pady=3, padx=5)
        w.bind("<<ComboboxSelected>>", self._on_template_changed)
        tip(w, "Select a preset or type a custom name.\nvtuber: VTuber stream translator\ncasual: Conversational tone\ngeneral: Neutral style\ntechnical: Preserves technical terms\nformal: News/presentations")

        row += 1
        ttk.Label(common, text="Prompt:").grid(row=row, column=0, sticky=tk.NW, pady=3)
        prompt_frame = ttk.Frame(common)
        prompt_frame.grid(row=row, column=1, sticky=tk.EW, pady=3, padx=5)
        self._prompt_text = tk.Text(prompt_frame, height=4, width=45, font=("Consolas", 9), wrap=tk.WORD)
        prompt_scroll = ttk.Scrollbar(prompt_frame, orient=tk.VERTICAL, command=self._prompt_text.yview)
        self._prompt_text.configure(yscrollcommand=prompt_scroll.set)
        self._prompt_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        prompt_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        tip(self._prompt_text, "The system prompt sent to the translation model.\nSelect a template to load a preset, or edit freely.\nEdits override the selected template.\nNot used by Hy-MT models, which have a fixed prompt.")
        self._load_prompt_text()

        row += 1
        timeout_ctx_row = ttk.Frame(common)
        timeout_ctx_row.grid(row=row, column=0, columnspan=2, sticky=tk.W, pady=3)

        ttk.Label(timeout_ctx_row, text="Timeout (s):").pack(side=tk.LEFT)
        self._trans_timeout_var = tk.DoubleVar(value=self._config.translation.timeout)
        w = ttk.Spinbox(timeout_ctx_row, textvariable=self._trans_timeout_var,
                         from_=1.0, to=30.0, increment=0.5, width=6)
        w.pack(side=tk.LEFT, padx=(5, 15))
        tip(w, "Maximum seconds to wait for a translation.\nIf exceeded, the text is skipped.")

        ttk.Label(timeout_ctx_row, text="Context Window:").pack(side=tk.LEFT)
        self._context_window_var = tk.IntVar(value=self._config.translation.context_window)
        w = ttk.Spinbox(timeout_ctx_row, textvariable=self._context_window_var,
                         from_=0, to=10, width=4)
        w.pack(side=tk.LEFT, padx=5)
        tip(w, "Previous translations sent as context.\n0 = each line translated independently.\nNot used by Hy-MT models.")

        # -- Backend-specific sections --
        self._backend_frames = {}

        # Ollama
        ollama_frame = ttk.LabelFrame(frame, text="Ollama (Local)", padding=6)
        ollama_frame.pack(fill=tk.X, pady=2)
        self._backend_frames["ollama"] = ollama_frame

        ttk.Label(ollama_frame, text="URL:").grid(row=0, column=0, sticky=tk.W, pady=2)
        self._ollama_url_var = tk.StringVar(value=self._config.translation.ollama_url)
        ttk.Entry(ollama_frame, textvariable=self._ollama_url_var, width=32).grid(
            row=0, column=1, sticky=tk.W, pady=2, padx=5)

        ttk.Label(ollama_frame, text="Model:").grid(row=0, column=2, sticky=tk.W, pady=2, padx=(10, 0))
        self._ollama_model_var = tk.StringVar(value=self._config.translation.ollama_model)
        ttk.Entry(ollama_frame, textvariable=self._ollama_model_var, width=18).grid(
            row=0, column=3, sticky=tk.W, pady=2, padx=5)

        # Gemini
        gemini_frame = ttk.LabelFrame(frame, text="Gemini (Cloud)", padding=6)
        gemini_frame.pack(fill=tk.X, pady=2)
        self._backend_frames["gemini"] = gemini_frame

        ttk.Label(gemini_frame, text="API Key:").grid(row=0, column=0, sticky=tk.W, pady=2)
        self._gemini_key_var = tk.StringVar(value=self._config.translation.gemini_api_key)
        gemini_key_entry = ttk.Entry(gemini_frame, textvariable=self._gemini_key_var, width=40, show="*")
        gemini_key_entry.grid(row=0, column=1, columnspan=3, sticky=tk.W, pady=2, padx=5)
        tip(gemini_key_entry, "Paste one or more API keys separated by commas.\nMultiple keys spread rate limits across quotas,\nreducing 503 errors.")

        ttk.Label(gemini_frame, text="Model:").grid(row=1, column=0, sticky=tk.W, pady=2)
        gemini_model_row = ttk.Frame(gemini_frame)
        gemini_model_row.grid(row=1, column=1, columnspan=3, sticky=tk.W, pady=2, padx=5)
        self._gemini_model_var = tk.StringVar(value=self._config.translation.gemini_model)
        self._gemini_model_combo = ttk.Combobox(
            gemini_model_row, textvariable=self._gemini_model_var, width=28)
        self._gemini_model_combo.pack(side=tk.LEFT)
        self._gemini_refresh_btn = ttk.Button(
            gemini_model_row, text="Fetch", width=6, command=self._fetch_gemini_models)
        self._gemini_refresh_btn.pack(side=tk.LEFT, padx=(5, 0))
        self._gemini_status_label = ttk.Label(gemini_model_row, text="", foreground="gray")
        self._gemini_status_label.pack(side=tk.LEFT, padx=(5, 0))

        # OpenAI
        openai_frame = ttk.LabelFrame(frame, text="OpenAI (Cloud)", padding=6)
        openai_frame.pack(fill=tk.X, pady=2)
        self._backend_frames["openai"] = openai_frame

        ttk.Label(openai_frame, text="API Key:").grid(row=0, column=0, sticky=tk.W, pady=2)
        self._openai_key_var = tk.StringVar(value=self._config.translation.openai_api_key)
        ttk.Entry(openai_frame, textvariable=self._openai_key_var, width=40, show="*").grid(
            row=0, column=1, columnspan=3, sticky=tk.W, pady=2, padx=5)

        ttk.Label(openai_frame, text="Model:").grid(row=1, column=0, sticky=tk.W, pady=2)
        self._openai_model_var = tk.StringVar(value=self._config.translation.openai_model)
        ttk.Entry(openai_frame, textvariable=self._openai_model_var, width=25).grid(
            row=1, column=1, sticky=tk.W, pady=2, padx=5)

        # Highlight active backend
        self._highlight_active_backend()

    def _on_template_changed(self, _event=None) -> None:
        """Load the selected template's prompt text into the editor."""
        self._load_prompt_text()

    def _load_prompt_text(self) -> None:
        """Populate the prompt text box from current template or custom prompt."""
        from translation.prompt_templates import TEMPLATES
        name = self._prompt_template_var.get()
        # If there's a saved custom prompt, show it; otherwise show the template
        custom = self._config.translation.custom_prompt
        if custom and custom.strip():
            text = custom
        else:
            text = TEMPLATES.get(name, TEMPLATES.get("general", ""))
        self._prompt_text.delete("1.0", tk.END)
        self._prompt_text.insert("1.0", text)

    def _on_backend_changed(self, _event=None) -> None:
        self._highlight_active_backend()

    def _highlight_active_backend(self) -> None:
        """Visually highlight the active backend section."""
        active = self._trans_backend_var.get()
        for name, lf in self._backend_frames.items():
            if name == active:
                lf.config(text=f"{lf.cget('text').split(' ')[0]} {'(Local)' if name == 'ollama' else '(Cloud)'} [ACTIVE]")
            else:
                labels = {"ollama": "Ollama (Local)", "gemini": "Gemini (Cloud)", "openai": "OpenAI (Cloud)"}
                lf.config(text=labels.get(name, name))

    def _build_vocabulary_tab(self, frame: ttk.Frame) -> None:
        ttk.Label(
            frame,
            text="Names and terms, one per line:   source | readings | translation\n"
            "Example:   シマジロウ | しまじろう | 巧虎\n\n"
            "Readings are how the name sounds, in kana, separated by commas. Leave them\n"
            "empty to derive them; add them for unusual kanji. The haas engine uses them to\n"
            "recognize the name. The translation is used by every translation backend.\n"
            "Keep the list short (about 20): each entry can also be misheard as another word.",
            justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(0, 8))
        self._glossary_text = tk.Text(frame, font=("Microsoft JhengHei", 11), wrap=tk.NONE)
        self._glossary_text.pack(fill=tk.BOTH, expand=True)
        self._glossary_text.insert("1.0", self._config.glossary)

    def _build_display_tab(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Background Opacity (0.1-1.0):").grid(row=0, column=0, sticky=tk.W, pady=5)
        self._opacity_var = tk.DoubleVar(value=self._config.display.opacity)
        w = ttk.Scale(frame, variable=self._opacity_var, from_=0.1, to=1.0, orient=tk.HORIZONTAL)
        w.grid(row=0, column=1, sticky=tk.EW, pady=5, padx=5)
        tip(w, "How solid the background is. The text always stays opaque.\n0.1 = nearly invisible\n0.85 = default\n1.0 = fully opaque")

        ttk.Label(frame, text="Font Size (Translation):").grid(row=1, column=0, sticky=tk.W, pady=5)
        self._font_size_var = tk.IntVar(value=self._config.display.font_size_translation)
        w = ttk.Spinbox(frame, textvariable=self._font_size_var, from_=10, to=40, width=5)
        w.grid(row=1, column=1, sticky=tk.W, pady=5, padx=5)
        tip(w, "Font size for the main Chinese translation text (pt).")

        ttk.Label(frame, text="History Count:").grid(row=2, column=0, sticky=tk.W, pady=5)
        self._history_var = tk.IntVar(value=self._config.display.history_count)
        w = ttk.Spinbox(frame, textvariable=self._history_var, from_=0, to=20, width=5)
        w.grid(row=2, column=1, sticky=tk.W, pady=5, padx=5)
        tip(w, "Base number of previous translations shown.\nAutomatically increases when you make the window taller.")

        self._click_through_var = tk.BooleanVar(value=self._config.display.click_through)
        w = ttk.Checkbutton(frame, text="Click-through mode", variable=self._click_through_var)
        w.grid(row=3, column=0, columnspan=2, sticky=tk.W, pady=5)
        tip(w, "Mouse clicks pass through the overlay window.\nUse Ctrl+Shift+X or system tray to toggle back.")

    def _build_hotkey_tab(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Toggle Pause:").grid(row=0, column=0, sticky=tk.W, pady=5)
        self._hk_pause_var = tk.StringVar(value=self._config.hotkeys.toggle_pause)
        ttk.Entry(frame, textvariable=self._hk_pause_var, width=20).grid(
            row=0, column=1, sticky=tk.W, pady=5, padx=5
        )

        ttk.Label(frame, text="Toggle Music:").grid(row=1, column=0, sticky=tk.W, pady=5)
        self._hk_music_var = tk.StringVar(value=self._config.hotkeys.toggle_music)
        ttk.Entry(frame, textvariable=self._hk_music_var, width=20).grid(
            row=1, column=1, sticky=tk.W, pady=5, padx=5
        )

        ttk.Label(frame, text="Show Settings:").grid(row=2, column=0, sticky=tk.W, pady=5)
        self._hk_settings_var = tk.StringVar(value=self._config.hotkeys.show_settings)
        ttk.Entry(frame, textvariable=self._hk_settings_var, width=20).grid(
            row=2, column=1, sticky=tk.W, pady=5, padx=5
        )

        ttk.Label(frame, text="Click-Through:").grid(row=3, column=0, sticky=tk.W, pady=5)
        self._hk_click_through_var = tk.StringVar(value=self._config.hotkeys.toggle_click_through)
        w = ttk.Entry(frame, textvariable=self._hk_click_through_var, width=20)
        w.grid(row=3, column=1, sticky=tk.W, pady=5, padx=5)
        tip(w, "Toggle click-through mode on the overlay.\nEssential for disabling click-through\nwhen mouse events pass through the window.")

        self._hk_enabled_var = tk.BooleanVar(value=self._config.hotkeys.enabled)
        w = ttk.Checkbutton(frame, text="Enable global hotkeys", variable=self._hk_enabled_var)
        w.grid(row=4, column=0, columnspan=2, sticky=tk.W, pady=5)
        tip(w, "Hotkeys work system-wide, so turn them on in only one of the\nconfigs you run together.")

    def _fetch_gemini_models(self) -> None:
        """Fetch available Gemini models using the API key."""
        api_key = self._gemini_key_var.get().strip()
        if not api_key:
            self._gemini_status_label.config(text="Enter API key first", foreground="red")
            return

        self._gemini_status_label.config(text="Fetching...", foreground="gray")
        self._gemini_refresh_btn.config(state="disabled")

        import threading

        def _fetch():
            try:
                from google import genai
                client = genai.Client(api_key=api_key)
                models = []
                for m in client.models.list():
                    name = m.name
                    # Only show generateContent-capable models
                    methods = getattr(m, "supported_actions", None) or \
                              getattr(m, "supported_generation_methods", None) or []
                    # Filter to text-generation gemini models
                    skip = ("embedding", "image", "audio", "tts", "robotics", "computer-use")
                    if "gemini" in name and not any(s in name for s in skip):
                        display_name = name.replace("models/", "")
                        models.append(display_name)

                # Sort: prefer flash-lite, then flash, then pro
                def sort_key(n):
                    if "flash-lite" in n:
                        return (0, n)
                    if "flash" in n:
                        return (1, n)
                    return (2, n)
                models.sort(key=sort_key)

                self._show_gemini_models(models, "")
            except Exception as e:
                self._show_gemini_models([], str(e)[:50])

        threading.Thread(target=_fetch, daemon=True).start()

    def _show_gemini_models(self, models: list, error: str) -> None:
        """Called from the fetching thread; the panel may be gone by now."""
        try:
            self.after(0, self._update_gemini_models, models, error)
        except (RuntimeError, tk.TclError):
            pass

    def _update_gemini_models(self, models: list, error: str) -> None:
        self._gemini_refresh_btn.config(state="normal")
        if error:
            self._gemini_status_label.config(text=error, foreground="red")
            return
        if not models:
            self._gemini_status_label.config(text="No models found", foreground="orange")
            return
        self._gemini_model_combo["values"] = models
        self._gemini_status_label.config(text=f"{len(models)} models", foreground="green")
        # Keep current selection if still valid
        current = self._gemini_model_var.get()
        if current not in models and models:
            self._gemini_model_var.set(models[0])

    def _refresh_processes(self) -> None:
        self._process_listbox.delete(0, tk.END)
        try:
            self._processes = list_audio_processes()
            for p in self._processes:
                display = f"[{p.name}]  {p.title}"
                self._process_listbox.insert(tk.END, display)
            # Auto-select if current PID matches
            if self._config.audio.process_pid:
                for i, p in enumerate(self._processes):
                    if p.pid == self._config.audio.process_pid:
                        self._process_listbox.selection_set(i)
                        self._process_listbox.see(i)
                        break
        except Exception:
            self._process_listbox.insert(tk.END, "(Failed to list processes)")
            self._processes = []

    def _collect(self) -> dict[str, Any]:
        """The config with the values now in the form."""
        c = self._config.model_copy(deep=True)

        # Audio
        c.audio.source_type = AudioSourceType(self._audio_source_var.get())
        selection = self._process_listbox.curselection()
        if c.audio.source_type == AudioSourceType.PROCESS and selection and self._processes:
            idx = selection[0]
            if 0 <= idx < len(self._processes):
                c.audio.process_pid = self._processes[idx].pid
        c.audio.ws_port = self._ws_port_var.get()

        # STT
        c.stt.engine = STTEngineType(self._stt_engine_var.get())
        if c.stt.engine == STTEngineType.FASTER_WHISPER:
            c.stt.model_size = self._model_size_var.get()
        lang_display = self._language_display_var.get()
        c.stt.language = self._lang_code_map.get(lang_display, lang_display.split(" - ")[0] if " - " in lang_display else lang_display)
        c.stt.max_speech_s = self._max_speech_var.get()
        c.stt.beam_size = self._beam_size_var.get()
        c.stt.vad_threshold = round(self._vad_threshold_var.get(), 2)
        c.stt.vad_min_speech_ms = self._vad_min_speech_var.get()
        c.stt.vad_min_silence_ms = self._vad_min_silence_var.get()
        c.stt.vad_speech_pad_ms = self._vad_speech_pad_var.get()
        c.stt.no_speech_threshold = round(self._no_speech_var.get(), 2)

        # Translation
        c.translation.backend = TranslationBackend(self._trans_backend_var.get())
        c.translation.prompt_template = self._prompt_template_var.get()
        # Save custom prompt if user edited it
        from translation.prompt_templates import TEMPLATES
        edited_prompt = self._prompt_text.get("1.0", tk.END).strip()
        template_default = TEMPLATES.get(c.translation.prompt_template, "")
        if edited_prompt != template_default:
            c.translation.custom_prompt = edited_prompt
        else:
            c.translation.custom_prompt = ""  # Using preset, no custom override
        c.translation.timeout = self._trans_timeout_var.get()
        c.translation.context_window = self._context_window_var.get()
        c.translation.ollama_url = self._ollama_url_var.get()
        c.translation.ollama_model = self._ollama_model_var.get()
        c.translation.gemini_api_key = self._gemini_key_var.get()
        c.translation.gemini_model = self._gemini_model_var.get()
        c.translation.openai_api_key = self._openai_key_var.get()
        c.translation.openai_model = self._openai_model_var.get()

        # Vocabulary
        c.glossary = self._glossary_text.get("1.0", tk.END).strip()

        # Display
        c.display.opacity = self._opacity_var.get()
        c.display.font_size_translation = self._font_size_var.get()
        c.display.history_count = self._history_var.get()
        c.display.click_through = self._click_through_var.get()

        # Hotkeys
        c.hotkeys.enabled = self._hk_enabled_var.get()
        c.hotkeys.toggle_pause = self._hk_pause_var.get()
        c.hotkeys.toggle_music = self._hk_music_var.get()
        c.hotkeys.show_settings = self._hk_settings_var.get()
        c.hotkeys.toggle_click_through = self._hk_click_through_var.get()

        return c.model_dump()
