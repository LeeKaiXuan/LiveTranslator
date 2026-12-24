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
from translation.hy_mt import is_hy_mt
from ui import theme
from ui.theme import px
from ui.widgets import FieldBox, ScrollPage, SectionTabs, SubtitlePreview, wrap
from utils.glossary import parse_glossary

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


# (title, description) of each choice
AUDIO_SOURCES = {
    AudioSourceType.CHROME_TAB.value: (
        "Chrome tab", "One browser tab, through the Chrome extension"),
    AudioSourceType.PROCESS.value: ("One program", "Only the program you choose"),
    AudioSourceType.WASAPI_LOOPBACK.value: ("All system audio", "Everything this PC plays"),
    AudioSourceType.STEREO_MIX.value: ("Stereo Mix", "Older method, needs a Stereo Mix device"),
}
ENGINES = {
    STTEngineType.HAAS.value: (
        "Haas", "Japanese only. Runs on this PC, fast, about 0.7 GB of VRAM"),
    STTEngineType.FASTER_WHISPER.value: (
        "Whisper", "Many languages. Runs on this PC, about 4 GB of VRAM for large-v3"),
    STTEngineType.GOOGLE.value: ("Google", "Cloud service with rate limits"),
    STTEngineType.VOSK.value: ("Vosk", "Not available yet"),
}
BACKENDS = {
    TranslationBackend.OLLAMA.value: ("Ollama", "Free, runs on this PC"),
    TranslationBackend.GEMINI.value: ("Gemini", "Google's cloud service, needs an API key"),
    TranslationBackend.OPENAI.value: ("OpenAI", "Cloud service, needs an API key"),
}


def describe_audio(source: str, port: Any) -> str:
    title = AUDIO_SOURCES.get(source, (source,))[0]
    return f"{title} :{port}" if source == AudioSourceType.CHROME_TAB.value else title


class SettingsPanel(ttk.Frame):
    """Form for editing a config, in tabs. Saving it is up to the owner."""

    def __init__(self, parent: tk.Misc, config: AppConfig) -> None:
        super().__init__(parent)
        self._config = config
        self._build()
        self._unchanged = self._collect()
        self.show_values()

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
        return self._tabs.current

    @tab.setter
    def tab(self, index: int) -> None:
        self._tabs.select(index)

    def show_values(self) -> None:
        """Update what the tabs say about the values in the form."""
        self._tabs.set_values([
            self._describe_source(),
            self._describe_recognition(),
            {
                TranslationBackend.OLLAMA.value: self._ollama_model_var,
                TranslationBackend.GEMINI.value: self._gemini_model_var,
                TranslationBackend.OPENAI.value: self._openai_model_var,
            }[self._trans_backend_var.get()].get(),
            self._describe_vocabulary(),
            f"{self._read(self._font_size_var)} pt, {self._opacity_var.get():.0%}",
            "On" if self._hk_enabled_var.get() else "Off",
        ])

    @staticmethod
    def _read(var: tk.Variable) -> Any:
        try:
            return var.get()
        except tk.TclError:  # a number field being edited
            return "?"

    def _describe_source(self) -> str:
        source = self._audio_source_var.get()
        if source == AudioSourceType.PROCESS.value:
            selection = self._process_listbox.curselection()
            if selection and self._processes:
                return self._processes[selection[0]].name
        return describe_audio(source, self._read(self._ws_port_var))

    def _describe_recognition(self) -> str:
        engine = self._stt_engine_var.get()
        return f"{ENGINES[engine][0]}, {self._language_display_var.get().split(' - ')[-1]}"

    def _describe_vocabulary(self) -> str:
        count = len(parse_glossary(self._glossary_text.get("1.0", tk.END)))
        return "Empty" if not count else "1 term" if count == 1 else f"{count} terms"

    # -- layout ---------------------------------------------------------------

    def _build(self) -> None:
        sections = {
            "Audio": self._build_audio_tab,
            "Recognition": self._build_stt_tab,
            "Translation": self._build_translation_tab,
            "Vocabulary": self._build_vocabulary_tab,
            "Subtitles": self._build_display_tab,
            "Hotkeys": self._build_hotkey_tab,
        }
        self._pages: list[ttk.Frame] = []
        self._tabs = SectionTabs(self, list(sections), self._show_page)
        self._tabs.pack(fill=tk.X, padx=(0, px(16)))
        area = ttk.Frame(self)
        area.pack(fill=tk.BOTH, expand=True, pady=(px(4), 0))
        area.columnconfigure(0, weight=1)
        area.rowconfigure(0, weight=1)
        for title, build in sections.items():
            if title == "Vocabulary":  # its text box fills the page and scrolls itself
                page = ttk.Frame(area, padding=(0, 0, px(16), 0))
                build(page)
            else:
                page = ScrollPage(area)
                page.body.columnconfigure(0, weight=1)
                build(page.body)
                page.bind_wheel()
            self._pages.append(page)
        self._show_page(0)

    def _show_page(self, index: int) -> None:
        # The others are not laid out until they are shown, which takes a while
        for page in self._pages:
            page.grid_forget()
        self._pages[index].grid(row=0, column=0, sticky=tk.NSEW)

    @staticmethod
    def _section(frame: ttk.Frame, title: str, note: str = "") -> ttk.Frame:
        """A titled group of settings, below the ones already in frame."""
        section = ttk.Frame(frame)
        section.grid(column=0, sticky=tk.EW, pady=(px(18), 0))
        section.columnconfigure(0, weight=1)
        section.columnconfigure(1, minsize=px(290))
        ttk.Label(section, text=title, style="Section.TLabel").grid(
            row=0, column=0, columnspan=2, sticky=tk.W, pady=(0, px(4)))
        if note:
            label = ttk.Label(section, text=note, style="Muted.TLabel", justify=tk.LEFT)
            label.grid(row=1, column=0, columnspan=2, sticky=tk.EW, pady=(0, px(6)))
            wrap(label)
        return section

    @staticmethod
    def _choices(section: ttk.Frame, var: tk.StringVar, choices: dict, command) -> None:
        """One line per choice, with what it means."""
        frame = ttk.Frame(section)
        frame.grid(column=0, columnspan=2, sticky=tk.EW)
        frame.columnconfigure(0, minsize=px(170))
        for row, (value, (title, description)) in enumerate(choices.items()):
            button = ttk.Radiobutton(frame, text="  " + title, value=value, variable=var,
                                     command=command)
            button.grid(row=row, column=0, sticky=tk.W)
            label = ttk.Label(frame, text=description, style="Muted.TLabel")
            label.grid(row=row, column=1, sticky=tk.W)
            if value == STTEngineType.VOSK.value:
                button.state(["disabled"])
            else:
                label.bind("<Button-1>", lambda _e, b=button: b.invoke())

    @staticmethod
    def _row(section: ttk.Frame, title: str, hint: str = "") -> ttk.Frame:
        """A setting. Its control goes in the returned frame."""
        row = section.grid_size()[1]
        text = ttk.Frame(section)
        text.grid(row=row, column=0, sticky=tk.EW, padx=(0, px(24)), pady=px(6))
        ttk.Label(text, text=title).pack(anchor=tk.W)
        if hint:
            label = ttk.Label(text, text=hint, style="Muted.TLabel", justify=tk.LEFT,
                              wraplength=px(320))
            label.pack(fill=tk.X)
            wrap(label)
        control = ttk.Frame(section)
        control.grid(row=row, column=1, sticky=tk.EW, pady=px(6))
        control.title = text
        return control

    @staticmethod
    def _show_row(control: ttk.Frame, visible: bool) -> None:
        for widget in (control, control.title):
            if visible:
                widget.grid()
            else:
                widget.grid_remove()

    def _number(self, section: ttk.Frame, title: str, hint: str, var: tk.Variable,
                low: float, high: float, step: float = 1, **options) -> ttk.Frame:
        control = self._row(section, title, hint)
        ttk.Spinbox(control, textvariable=var, from_=low, to=high, increment=step, width=8,
                    **options).pack(anchor=tk.W)
        return control

    def _slider(self, section: ttk.Frame, title: str, hint: str, var: tk.DoubleVar,
                low: float, high: float, show: str) -> None:
        control = self._row(section, title, hint)
        value = ttk.Label(control, width=5, anchor=tk.E)
        value.pack(side=tk.RIGHT)
        ttk.Scale(control, variable=var, from_=low, to=high).pack(fill=tk.X, expand=True)

        def update(*_args) -> None:
            value.configure(text=show.format(var.get()))
        var.trace_add("write", update)
        update()

    def _entry(self, section: ttk.Frame, title: str, hint: str, var: tk.StringVar,
               **options) -> ttk.Entry:
        entry = ttk.Entry(self._row(section, title, hint), textvariable=var, **options)
        entry.pack(fill=tk.X)
        return entry

    def _switch(self, section: ttk.Frame, title: str, hint: str, var: tk.BooleanVar) -> None:
        ttk.Checkbutton(self._row(section, title, hint), variable=var).pack(anchor=tk.W)

    # -- tabs -------------------------------------------------------------------

    def _build_audio_tab(self, frame: ttk.Frame) -> None:
        self._audio_source_var = tk.StringVar(value=self._config.audio.source_type.value)
        self._choices(self._section(frame, "Listen to"), self._audio_source_var, AUDIO_SOURCES,
                      self._update_process_list_state)

        # Shown when the source is a program
        self._process_frame = self._section(frame, "Program")
        ttk.Button(self._process_frame, text="Refresh list", command=self._refresh_processes).grid(
            row=0, column=1, sticky=tk.E)
        box = FieldBox(self._process_frame)
        box.grid(column=0, columnspan=2, sticky=tk.EW, pady=(px(6), 0))
        self._process_listbox = tk.Listbox(
            box,
            height=9,
            selectmode=tk.SINGLE,
            exportselection=False,  # keep the choice when text is selected elsewhere
            activestyle=tk.NONE,
            font=theme.FONT,
            **theme.text_options(),
        )
        box.hold(self._process_listbox)

        # Shown when the source is a Chrome tab
        self._chrome_tab_frame = self._section(frame, "Chrome extension")
        self._ws_port_var = tk.IntVar(value=self._config.audio.ws_port)
        self._number(self._chrome_tab_frame, "Port",
                     "Enter the same port in the extension. Each config needs its own",
                     self._ws_port_var, 1024, 65535)
        ttk.Label(
            self._chrome_tab_frame,
            text="First time: open chrome://extensions, turn on Developer mode, click Load unpacked\n"
            "and choose the chrome_extension folder.\n"
            "Every time: click the extension's icon, choose a tab, then Start Capture.",
            style="Muted.TLabel", justify=tk.LEFT,
        ).grid(column=0, columnspan=2, sticky=tk.W, pady=(px(6), 0))

        self._processes = None  # listed when first shown
        self._update_process_list_state()

    def _update_process_list_state(self) -> None:
        """Show what belongs to the chosen audio source."""
        source = self._audio_source_var.get()
        if source == AudioSourceType.PROCESS.value:
            self._process_frame.grid()
            if self._processes is None:
                self._refresh_processes()
        else:
            self._process_frame.grid_remove()
        if source == AudioSourceType.CHROME_TAB.value:
            self._chrome_tab_frame.grid()
        else:
            self._chrome_tab_frame.grid_remove()

    def _build_stt_tab(self, frame: ttk.Frame) -> None:
        sc = self._config.stt
        self._stt_engine_var = tk.StringVar(value=sc.engine.value)
        section = self._section(frame, "Recognize speech with")
        self._choices(section, self._stt_engine_var, ENGINES, self._refresh_stt_options)

        section = self._section(frame, "Speech")
        self._language_display_var = tk.StringVar()
        self._language_combo = ttk.Combobox(
            self._row(section, "Language", "What is spoken in the audio"),
            textvariable=self._language_display_var, state="readonly")
        self._language_combo.pack(fill=tk.X)
        self._model_size_var = tk.StringVar(value=sc.model_size)
        self._model_row = self._row(
            section, "Model", "Larger is more accurate, but slower and needs more VRAM")
        self._model_size_combo = ttk.Combobox(
            self._model_row, textvariable=self._model_size_var, state="readonly")
        self._model_size_combo.pack(fill=tk.X)

        section = self._section(frame, "Splitting into sentences")
        self._vad_min_silence_var = tk.IntVar(value=sc.vad_min_silence_ms)
        self._number(section, "Pause that ends a sentence (ms)",
                     "Shorter shows subtitles sooner, but splits sentences more often",
                     self._vad_min_silence_var, 100, 2000, 50)
        self._max_speech_var = tk.DoubleVar(value=sc.max_speech_s)
        self._number(section, "Longest sentence (s)",
                     "Speech without a pause is cut after this long",
                     self._max_speech_var, 3.0, 28.0, 1.0)

        section = self._section(frame, "Voice detection")
        self._vad_threshold_var = tk.DoubleVar(value=sc.vad_threshold)
        self._slider(section, "Threshold", "Lower catches quieter speech, but also more noise",
                     self._vad_threshold_var, 0.05, 0.95, "{:.2f}")
        self._vad_min_speech_var = tk.IntVar(value=sc.vad_min_speech_ms)
        self._number(section, "Shortest speech (ms)",
                     "Anything shorter is ignored, such as clicks and pops",
                     self._vad_min_speech_var, 50, 1000, 50)
        self._vad_speech_pad_var = tk.IntVar(value=sc.vad_speech_pad_ms)
        self._number(section, "Padding (ms)",
                     "Audio kept before and after speech. Raise it if words get clipped",
                     self._vad_speech_pad_var, 50, 1000, 50)

        self._whisper_frame = section = self._section(frame, "Whisper")
        self._beam_size_var = tk.IntVar(value=sc.beam_size)
        self._number(section, "Beam size", "Higher is more accurate but slower. The default is 5",
                     self._beam_size_var, 1, 10)
        self._no_speech_var = tk.DoubleVar(value=sc.no_speech_threshold)
        self._number(section, "No-speech filter",
                     "Lower drops more text that Whisper may have made up",
                     self._no_speech_var, 0.1, 1.0, 0.05, format="%.2f")

        self._refresh_stt_options()

    def _refresh_stt_options(self) -> None:
        """Offer the models and languages of the selected engine."""
        engine_type = STTEngineType(self._stt_engine_var.get())
        if engine_type == STTEngineType.FASTER_WHISPER:
            self._whisper_frame.grid()
        else:
            self._whisper_frame.grid_remove()

        # Update model list
        models = get_available_models(engine_type)
        self._show_row(self._model_row, len(models) > 1)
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
        tc = self._config.translation
        self._trans_backend_var = tk.StringVar(value=tc.backend.value)
        self._choices(self._section(frame, "Translate with"), self._trans_backend_var, BACKENDS,
                      self._show_backend)

        # Only the section of the chosen backend is shown
        ollama = self._section(frame, "Ollama")
        self._ollama_model_var = tk.StringVar(value=tc.ollama_model)
        self._entry(ollama, "Model", "As listed by “ollama list”", self._ollama_model_var)
        self._ollama_url_var = tk.StringVar(value=tc.ollama_url)
        self._entry(ollama, "Address", "", self._ollama_url_var)

        gemini = self._section(frame, "Gemini")
        self._gemini_key_var = tk.StringVar(value=tc.gemini_api_key)
        self._entry(gemini, "API key",
                    "Separate several keys with commas to share the rate limits between them",
                    self._gemini_key_var, show="•")
        self._gemini_model_var = tk.StringVar(value=tc.gemini_model)
        control = self._row(gemini, "Model")
        self._gemini_refresh_btn = ttk.Button(
            control, text="Get list", command=self._fetch_gemini_models)
        self._gemini_refresh_btn.pack(side=tk.RIGHT, padx=(px(8), 0))
        self._gemini_model_combo = ttk.Combobox(
            control, textvariable=self._gemini_model_var, width=10)
        self._gemini_model_combo.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._gemini_status_label = ttk.Label(control.title, style="Muted.TLabel")
        self._gemini_status_label.pack(anchor=tk.W)

        openai = self._section(frame, "OpenAI")
        self._openai_key_var = tk.StringVar(value=tc.openai_api_key)
        self._entry(openai, "API key", "", self._openai_key_var, show="•")
        self._openai_model_var = tk.StringVar(value=tc.openai_model)
        self._entry(openai, "Model", "", self._openai_model_var)
        self._backend_frames = {"ollama": ollama, "gemini": gemini, "openai": openai}

        section = self._section(frame, "Prompt")
        self._fixed_prompt_note = ttk.Label(
            section, foreground=theme.YELLOW, style="Muted.TLabel",
            text="Hy-MT models have a fixed prompt. The prompt and context lines are not used.")
        self._fixed_prompt_note.grid(row=1, column=0, columnspan=2, sticky=tk.W)
        self._prompt_template_var = tk.StringVar(value=tc.prompt_template)
        templates = ttk.Combobox(
            self._row(section, "Template", "Choosing one replaces the text below"),
            textvariable=self._prompt_template_var,
            values=["vtuber", "casual", "general", "technical", "formal"])
        templates.pack(fill=tk.X)
        templates.bind("<<ComboboxSelected>>", self._on_template_changed)
        box = FieldBox(section)
        box.grid(column=0, columnspan=2, sticky=tk.EW, pady=px(6))
        self._prompt_text = tk.Text(box, height=5, width=20, font=theme.FONT, wrap=tk.WORD,
                                    padx=px(8), pady=px(6), **theme.text_options())
        box.hold(self._prompt_text)
        self._load_prompt_text(tc.custom_prompt)
        self._context_window_var = tk.IntVar(value=tc.context_window)
        self._number(section, "Context lines",
                     "Earlier lines sent along. 0 translates each line on its own",
                     self._context_window_var, 0, 10)

        section = self._section(frame, "Speed")
        self._trans_timeout_var = tk.DoubleVar(value=tc.timeout)
        self._number(section, "Timeout (s)", "A line that takes longer is shown untranslated",
                     self._trans_timeout_var, 1.0, 30.0, 0.5)

        self._ollama_model_var.trace_add("write", lambda *_: self._show_backend())
        self._show_backend()

    def _on_template_changed(self, _event=None) -> None:
        self._load_prompt_text()

    def _load_prompt_text(self, custom: str = "") -> None:
        """Fill the prompt box with the custom prompt, or else the template."""
        from translation.prompt_templates import TEMPLATES
        text = custom
        if not text.strip():
            text = TEMPLATES.get(self._prompt_template_var.get(), TEMPLATES.get("general", ""))
        self._prompt_text.delete("1.0", tk.END)
        self._prompt_text.insert("1.0", text)

    def _show_backend(self) -> None:
        active = self._trans_backend_var.get()
        for name, section in self._backend_frames.items():
            if name == active:
                section.grid()
            else:
                section.grid_remove()
        if active == TranslationBackend.OLLAMA.value and is_hy_mt(self._ollama_model_var.get()):
            self._fixed_prompt_note.grid()
        else:
            self._fixed_prompt_note.grid_remove()

    def _build_vocabulary_tab(self, frame: ttk.Frame) -> None:
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        self._section(
            frame, "Names and terms",
            "One per line:  source | readings | translation\n"
            "For example:  シマジロウ | しまじろう | 巧虎\n\n"
            "Readings are how the name sounds, in kana, separated by commas. Haas uses them to "
            "recognize the name. Leave them empty to derive them, and add them for unusual kanji. "
            "Keep the list to about 20: each entry can also be misheard as another word.",
        )
        box = FieldBox(frame)
        box.grid(row=1, column=0, sticky=tk.NSEW, pady=(px(6), 0))
        self._glossary_text = tk.Text(
            box, font=("Microsoft JhengHei", 11), wrap=tk.NONE, width=20, height=4,
            padx=px(10), pady=px(8), spacing3=px(3), undo=True, **theme.text_options())
        box.hold(self._glossary_text)
        self._glossary_text.insert("1.0", self._config.glossary)
        self._glossary_text.edit_reset()  # undo must not empty it

    def _build_display_tab(self, frame: ttk.Frame) -> None:
        dc = self._config.display
        self._opacity_var = tk.DoubleVar(value=dc.opacity)
        self._font_size_var = tk.IntVar(value=dc.font_size_translation)
        preview = SubtitlePreview(self._section(frame, "Preview"), dc)
        preview.grid(column=0, columnspan=2, sticky=tk.EW)

        def update(*_args) -> None:
            size = self._read(self._font_size_var)
            if isinstance(size, int):
                preview.show(self._opacity_var.get(), size)
        for var in (self._opacity_var, self._font_size_var):
            var.trace_add("write", update)
        update()

        section = self._section(frame, "Look")
        self._slider(section, "Background opacity", "The text itself always stays solid",
                     self._opacity_var, 0.1, 1.0, "{:.0%}")
        self._number(section, "Text size (pt)", "Of the translation", self._font_size_var, 10, 40)
        self._history_var = tk.IntVar(value=dc.history_count)
        self._number(section, "Earlier lines",
                     "How many to keep on screen. A taller subtitle window shows more",
                     self._history_var, 0, 20)

        self._click_through_var = tk.BooleanVar(value=dc.click_through)
        self._switch(self._section(frame, "Mouse"), "Click through",
                     "Clicks reach the window behind the subtitles. Turn it off again here, with "
                     "its hotkey or from the tray icon", self._click_through_var)

    def _build_hotkey_tab(self, frame: ttk.Frame) -> None:
        hk = self._config.hotkeys
        section = self._section(frame, "Global hotkeys")
        self._hk_enabled_var = tk.BooleanVar(value=hk.enabled)
        self._switch(section, "Use hotkeys",
                     "They work in every program, so turn them on in only one of the configs you "
                     "run together", self._hk_enabled_var)
        section = self._section(frame, "Keys")
        self._hk_pause_var = tk.StringVar(value=hk.toggle_pause)
        self._entry(section, "Pause or resume", "", self._hk_pause_var)
        self._hk_music_var = tk.StringVar(value=hk.toggle_music)
        self._entry(section, "Music mode", "Shows the original text without translating it",
                    self._hk_music_var)
        self._hk_click_through_var = tk.StringVar(value=hk.toggle_click_through)
        self._entry(section, "Click through", "", self._hk_click_through_var)
        self._hk_settings_var = tk.StringVar(value=hk.show_settings)
        self._entry(section, "Open this window", "", self._hk_settings_var)

    def _fetch_gemini_models(self) -> None:
        """Fetch available Gemini models using the API key."""
        api_key = self._gemini_key_var.get().strip()
        if not api_key:
            self._gemini_status_label.config(text="Enter an API key first", foreground=theme.RED)
            return

        self._gemini_status_label.config(text="Getting the list...", foreground=theme.MUTED)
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
            self._gemini_status_label.config(text=error, foreground=theme.RED)
            return
        if not models:
            self._gemini_status_label.config(text="No models found", foreground=theme.YELLOW)
            return
        self._gemini_model_combo["values"] = models
        self._gemini_status_label.config(text=f"{len(models)} models", foreground=theme.GREEN)
        # Keep current selection if still valid
        current = self._gemini_model_var.get()
        if current not in models and models:
            self._gemini_model_var.set(models[0])

    def _refresh_processes(self) -> None:
        self._process_listbox.delete(0, tk.END)
        try:
            self._processes = list_audio_processes()
            for p in self._processes:
                display = f" {p.name}    {p.title}"
                self._process_listbox.insert(tk.END, display)
            # Auto-select if current PID matches
            if self._config.audio.process_pid:
                for i, p in enumerate(self._processes):
                    if p.pid == self._config.audio.process_pid:
                        self._process_listbox.selection_set(i)
                        self._process_listbox.see(i)
                        break
        except Exception:
            self._process_listbox.insert(tk.END, " Could not list the programs")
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
