# LiveTranslator V2

Real-time audio translation subtitle overlay for Windows.

Captures audio from any application (browser, media player, video call, game), a single browser tab, or system-wide, transcribes speech using Haas (Japanese) or faster-whisper, translates to Traditional Chinese via a local model (Hy-MT3/Ollama), Gemini or OpenAI, and displays floating subtitles on your screen. Works with any audio source — live streams, recorded videos, meetings, podcasts, and more.

---

## Prerequisites

- **Windows 11**
- **Python 3.10+** — [Download](https://www.python.org/downloads/)
- **(Recommended)** NVIDIA GPU with CUDA drivers for faster-whisper acceleration
- **(Optional)** [Ollama](https://ollama.com/) installed for free local translation

---

## Installation

### Step 1: Clone / Download

```bash
git clone <repo-url>
cd LiveTranslator
```

### Step 2: Install Dependencies

```bash
pip install -r requirements.txt
```

> **Note:** On first run, faster-whisper will download the Whisper model (~1.5GB for `large-v3`). This only happens once.

### Step 3: Setup a Translation Backend

Choose **one** of the following:

#### Option A: Ollama (Local, Free) — Recommended for beginners

1. Install [Ollama](https://ollama.com/)
2. Pull a translation model:
   ```bash
   ollama pull qwen2.5:7b
   ```
3. Start Ollama (it runs in the background automatically after installation)

#### Option B: Google Gemini (Cloud, Fast)

1. Go to [Google AI Studio](https://aistudio.google.com/apikey) and create an API key
2. Enter it in Settings → Translation → Gemini → API Key

#### Option C: OpenAI (Cloud)

1. Get an API key from [OpenAI Platform](https://platform.openai.com/api-keys)
2. Enter it in Settings → Translation → OpenAI → API Key

> **Security Notice:** API keys are stored in plain text in `config.yaml`.
> - **Do NOT** share `config.yaml` with others or commit it to public repositories
> - **Do NOT** upload `config.yaml` to GitHub, forums, or issue trackers
> - Add `config.yaml` to your `.gitignore` if using version control
> - If you accidentally leak a key, revoke it immediately from the provider's dashboard and generate a new one

### Local models: Haas + Hy-MT3 (recommended for Japanese)

Recognition and translation both run on your GPU, free and offline, in about 3.4 GB of VRAM. Everything goes in the `models/` folder. In PowerShell, from the project folder:

```powershell
mkdir models
curl.exe -L -o models/speech.zip https://github.com/nyosegawa/speech.cpp/releases/download/v0.20.0/speech-0.20.0-windows-x64-vulkan.zip
Expand-Archive models/speech.zip models/speechcpp
curl.exe -L -o models/Haas-629M-ja-v1.5-Q8_0.gguf https://huggingface.co/sakasegawa/Haas-ja-v1.5-GGUF/resolve/main/Haas-629M-ja-v1.5-Q8_0.gguf
curl.exe -L -o models/Hy-MT3-1.8B-Q8_0.gguf https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/resolve/main/Hy-MT3-1.8B-Q8_0.gguf
ollama create hy-mt3:1.8b -f ollama/Hy-MT3-1.8B.Modelfile
```

`ollama create` copies the Hy-MT3 file, so `models/Hy-MT3-1.8B-Q8_0.gguf` and `models/speech.zip` can be deleted afterwards.

Then in Settings, choose STT engine `haas` and translation backend `ollama` with model `hy-mt3:1.8b`. Any Ollama model with `hy-mt` in its name is prompted the way these models expect; the prompt template and context window are not used for them.

### Step 4 (Optional): Install Chrome Tab Capture Extension

If you want to capture audio from a **single browser tab** (e.g. one specific YouTube tab), install the included Chrome extension:

1. Open Chrome and navigate to `chrome://extensions`
2. Enable **Developer mode** by toggling the switch in the top-right corner
3. Click the **Load unpacked** button
4. Browse to the `chrome_extension/` folder inside the LiveTranslator project directory and select it
5. The **LiveTranslator Tab Capture** extension icon (a cat face) will appear in your Chrome toolbar
6. (Optional) Click the puzzle piece icon in Chrome's toolbar and **pin** the extension for easy access

> **Note:** This step is only needed if you want per-tab audio capture. For per-application or system-wide capture, skip this step.

---

## Quick Start

```bash
python launcher.py
```

Everything is in this one window. On the left is every `config*.yaml` in the project folder, on the right the settings of the selected one:

- **Start** runs the selected config, with its own subtitle window. Start as many as you like; closing the launcher leaves them running.
- **Stop** closes the selected config.
- **Apply** saves your edits. If the config is running, they take effect right away, so you can try settings out while it translates. Changes to audio, STT, translation or vocabulary interrupt it for a few seconds.
- **Revert** drops the edits you have not applied.
- **New config** copies the selected config under a new name, on a free port.

To skip the launcher, run `python main.py`, which opens `config.yaml` directly.

To open the launcher from the Windows Start menu (no console window), run this once:

```bash
python scripts/create_start_menu_shortcut.py
```

Then search for **LiveTranslator** in Start; right-click it to pin it. Run the script again if you move the project folder or change your Python install.

### What happens on first run:

1. The app creates a default `config.yaml`
2. The subtitle overlay window appears (black, semi-transparent, always on top)
3. The system tray icon appears (green = running)
4. faster-whisper downloads the model (first time only, ~1.5GB)

### Basic workflow:

1. **Play audio** in any application (browser, media player, etc.)
2. Open the launcher and select a config
3. In the **Audio** tab:
   - Set Source Type to `process` (per-app), `chrome_tab` (single browser tab), or `wasapi_loopback` (all audio)
   - For `process`: Click **Refresh Processes** and select your app (e.g. `chrome.exe`)
   - For `chrome_tab`: Install the Chrome extension from `chrome_extension/` folder (see [Chrome Tab Capture](#chrome-tab-capture-single-browser-tab))
4. In the **Translation** tab:
   - Select your backend (ollama / gemini / openai)
   - Enter API keys if using cloud backends
5. Click **Start** (or **Apply**, if it is already running)
6. Japanese speech is transcribed and translated in real-time!

---

## Usage

### Subtitle Overlay

- **Drag** anywhere to move the overlay
- **Right-click** for context menu:
  - Pause / Resume translation
  - Toggle Music Mode (shows original text without translation)
  - Open Settings (in the launcher)
  - Quit

### System Tray

The tray icon color indicates status:
- 🟢 **Green** — Running normally
- 🟡 **Yellow** — Paused
- 🔴 **Red** — Error

Right-click the tray icon for the same menu options.

### Global Hotkeys

| Shortcut | Action |
|----------|--------|
| `Ctrl+Shift+T` | Toggle translation on/off |
| `Ctrl+Shift+M` | Toggle music mode |
| `Ctrl+Shift+S` | Open settings |

Hotkeys are customizable in Settings → Hotkeys tab. They work system-wide, so enable them in only one of the configs you run together; configs made with **New config** start with them off.

---

## Settings

Each config file has its own settings. Edit them in the [launcher](#quick-start) and click **Apply**.

### Audio Tab
| Setting | Description |
|---------|-------------|
| Source Type | `process` (per-app), `wasapi_loopback` (all system audio), or `chrome_tab` (single browser tab) |
| Process | Which application to capture audio from (process mode) |
| WebSocket Port | Port for Chrome extension communication (chrome_tab mode, default: 8765) |

### STT Tab
| Setting | Description |
|---------|-------------|
| Engine | `haas` (Japanese only, fast, ~0.7 GB VRAM) or `faster_whisper` (many languages, ~4 GB for `large-v3`) |
| Model Size | faster_whisper: `tiny`, `base`, `small`, `medium`, `large-v3`, `large-v3-turbo` |
| Language | Language of the audio |
| Max Sentence | Audio is recognized at each pause in speech; without one, it is cut after this many seconds |
| Min Silence | How long a pause must be to end a sentence. Lower = sooner, higher = more complete sentences |

> With `faster_whisper`, larger models = better accuracy but slower. `large-v3` is recommended if you have a GPU.

### Vocabulary Tab

Names and terms, one per line: `source | readings | translation`, e.g. `シマジロウ | しまじろう | 巧虎`.

- **Readings** (kana, separated by commas) let the `haas` engine recognize the name. Leave them empty to derive them automatically; add them for unusual kanji.
- **Translation** is used by every translation backend.
- Keep the list short (about 20): each entry can also be misheard as another word.

### Translation Tab
| Setting | Description |
|---------|-------------|
| Backend | `ollama` (local), `gemini` (cloud), `openai` (cloud) |
| Model | Model name (e.g. `qwen2.5:7b`, `gemini-2.5-flash-lite`, `gpt-4o-mini`) |
| Prompt Template | `casual` (conversational), `general`, `technical`, `formal` |

### Display Tab
| Setting | Description |
|---------|-------------|
| Background Opacity | How solid the background is (0.1 to 1.0). The text always stays opaque |
| Font Size | Translation text size |
| History Count | Number of previous translations shown |
| Click-through | Allow clicking through the overlay |

---

## Audio Capture Modes

### Per-Process Capture (Recommended)

Captures audio from a **single application** using Windows WASAPI per-process loopback. Perfect when you have multiple audio sources (e.g. game + browser + voice chat) and only want to translate one.

### System-Wide (WASAPI Loopback)

Captures **all system audio**. Simpler setup but captures everything including game sounds, notifications, etc.

### Chrome Tab Capture (Browser Tabs)

Captures audio from **individual browser tabs** using a Chrome extension. Perfect when you have multiple tabs playing audio (e.g. two YouTube streams) and want to translate a specific one — or several at once (see [Dual-Stream](#dual-stream-translate-two-tabs-at-once-experimental) below).

> **Note:** Per-process capture (`process` mode) cannot distinguish between browser tabs because all tabs share the same process. Chrome Tab mode solves this by using the Chrome `tabCapture` API to isolate each tab's audio.

#### Setup

1. Open Chrome and go to `chrome://extensions`
2. Enable **Developer mode** (toggle in the top-right corner)
3. Click **Load unpacked** and select the `chrome_extension/` folder inside the LiveTranslator project directory
4. The **LiveTranslator Tab Capture** extension icon appears in your toolbar

#### Usage

1. In LiveTranslator Settings → Audio tab, set Source Type to `chrome_tab` and click **Apply**
2. Click the **LiveTranslator Tab Capture** extension icon in Chrome's toolbar
3. Select the tab you want to capture from the list
4. Click **Start Capture**
5. Tabs being captured show a green `● :port` badge — you can **close the popup safely**, capture continues in the background
6. Audio from only the selected tab is transcribed and translated
7. To stop, click the extension icon, select the capturing tab, and click **Stop Capture**

> **Tips:**
> - You can still hear the tab's audio normally while capturing
> - Each capture streams to its own port — one LiveTranslator instance per port. The port field suggests the next free port automatically (default: 8765)
> - If connection fails, make sure LiveTranslator is running with `chrome_tab` source selected before clicking Start Capture in the extension

---

## Dual-Stream: Translate Two Tabs at Once (experimental)

Run two LiveTranslator instances, each with its own config file, overlay window, and WebSocket port. The easiest way is the [launcher](#quick-start): create a second config under **New config**, then start both. From the command line:

```bash
python main.py                          # instance 1: config.yaml  (port 8765)
python main.py --config config2.yaml    # instance 2: config2.yaml (port 8766)
```

Then in the extension popup, start a capture on the first tab with port `8765` and on the second tab with port `8766`.

The second config file should differ from the first in the settings below. **New config** takes care of the first three:

| Setting | Why |
|---|---|
| `audio.ws_port: 8766` | Each capture needs its own port |
| `hotkeys.enabled: false` | Global hotkeys are system-wide; only one instance may own them |
| `display.position_x/y` | So the two overlays don't stack |
| `stt.engine: haas` | Best set in **both** instances: two `large-v3` models don't fit in 8 GB VRAM. For other languages, use `large-v3-turbo` in both |

Each instance writes its own log file (`logs/app-<config-name>.log`).

---

## Troubleshooting

### No audio detected
- Check that the correct process is selected in Settings → Audio
- Try switching to `wasapi_loopback` mode to test with all system audio
- Make sure the target application is actually playing audio
- **Chrome Tab mode:** Make sure the extension shows "Capturing audio" and the WebSocket port matches Settings

### Chrome Tab capture not connecting
- Make sure LiveTranslator is running with `chrome_tab` source selected **before** clicking Start Capture in the extension
- Check that the WebSocket port matches (default: 8765) in both Settings and the extension popup
- If the port is in use, change it in both Settings and the extension popup
- Reload the extension in `chrome://extensions` if it stops working

### STT not working / very slow
- Ensure faster-whisper model has been downloaded (check console output)
- If you have no GPU, use a smaller model: `base` or `small`
- Check GPU/CUDA drivers are installed correctly

### Translation errors
- **Ollama**: Started automatically if it is installed on this computer. Check that the model exists (`ollama list`)
- **"(translation timed out)"**: The line took longer than Settings → Translation → Timeout; the original text is still shown
- **Gemini 402**: The API key's project uses prepaid billing and its credits are used up
- **Gemini/OpenAI**: Verify your API key is correct in Settings
- Check the console output for detailed error messages

### Overlay not visible
- It may be off-screen — delete `config.yaml` to reset position
- Use `Ctrl+Shift+T` to toggle visibility
- Check if click-through mode is enabled (disables mouse interaction)

### Application crashes
When the app crashes, it automatically generates log files in the `logs/` folder:
- `logs/app.log` — full debug log of the current session
- `logs/crash_YYYYMMDD_HHMMSS.log` — detailed crash report with traceback, system info, and recent log context

See the **Reporting a Bug** section below for how to submit a crash report.

---

## Reporting a Bug

If LiveTranslator crashes or behaves unexpectedly, please help us fix it by opening a GitHub issue.

### Step 1: Collect the crash logs

Navigate to the `logs/` folder inside the project directory:
```
LiveTranslator/
└── logs/
    ├── app.log                    ← full session log
    └── crash_20260324_011746.log  ← crash report (if app crashed)
```

### Step 2: Open a GitHub issue

Go to: **https://github.com/LeeKaiXuan/LiveTranslator/issues/new**

Use this template:

```
**Description**
A brief description of what happened (e.g. "App crashes when I click Save in Settings")

**Steps to reproduce**
1. Open the app
2. Go to Settings → Translation
3. Change backend to Gemini
4. Click Save
5. App closes unexpectedly

**Expected behavior**
The app should restart the pipeline with the new settings.

**Crash log**
(Paste the contents of logs/crash_*.log here, or attach the file)

**Session log**
(Attach logs/app.log, or paste the last ~50 lines)

**Environment**
- OS: Windows 11
- Python version: (run `python --version`)
- GPU: (e.g. NVIDIA RTX 3060)
- STT engine: faster_whisper / google
- Translation backend: ollama / gemini / openai
```

### Step 3: Sanitize your logs before sharing

> **Important:** Before posting logs, check them for sensitive information:
> - `config.yaml` paths may appear in logs — these are safe
> - **API keys** should NOT appear in logs, but double-check before posting
> - Remove any personal file paths or usernames if you prefer privacy

### What helps us most

- The **crash log** (`crash_*.log`) — contains the exact error and traceback
- The **last 50 lines** of `app.log` — shows what happened leading up to the crash
- **Steps to reproduce** — so we can recreate the issue
- Your **config** (without API keys): run `python -c "import yaml; c=yaml.safe_load(open('config.yaml')); c['translation']['gemini_api_key']='***'; c['translation']['openai_api_key']='***'; print(yaml.dump(c))"` to print a safe version

---

## Project Structure

```
LiveTranslator/
├── launcher.py          # Launcher window: create, edit, start and stop configs
├── main.py              # Entry point (one config)
├── config.yaml          # User settings (auto-generated)
├── requirements.txt     # Python dependencies
├── README.md            # This file
│
├── core/                # Application core
│   ├── app.py           # App lifecycle
│   ├── config.py        # Config models
│   ├── events.py        # Event bus
│   ├── instance.py      # Config files, and talking to running instances
│   ├── pipeline.py      # Audio→STT→Translate→Display
│   └── types.py         # Shared types
│
├── audio/               # Audio capture
│   ├── process_capture.py     # Per-process (ProcTap)
│   ├── wasapi_loopback.py     # System-wide (WASAPI)
│   ├── chrome_tab_capture.py  # Chrome tab (WebSocket)
│   └── device_manager.py      # Device/process listing
│
├── chrome_extension/    # Chrome extension for tab capture
│   ├── manifest.json
│   ├── popup.html / popup.js  # Extension popup UI
│   ├── background.js          # Service worker
│   ├── offscreen.html / .js   # Persistent audio capture
│   └── processor.js           # AudioWorklet PCM processor
│
├── stt/                 # Speech-to-text
│   ├── segmenter.py     # Cuts audio into sentences at pauses
│   ├── haas_stt.py      # Haas via a local speech.cpp process
│   └── faster_whisper_stt.py
│
├── translation/         # Translation engines
│   ├── hy_mt.py         # Hy-MT models via Ollama
│   ├── ollama.py
│   ├── gemini.py
│   ├── openai_translator.py
│   └── prompt_templates.py
│
├── display/             # Subtitle display
│   └── overlay.py       # Tkinter overlay
│
├── ui/                  # User interface
│   ├── settings_panel.py  # Settings form, shown in the launcher
│   ├── tray.py          # System tray
│   └── hotkeys.py       # Global hotkeys
│
├── plugins/             # Plugin system
│   ├── loader.py
│   └── hooks.py
│
└── utils/               # Utilities
    ├── glossary.py      # Shared vocabulary
    ├── romaji.py
    ├── json_parse.py
    └── log.py
```

