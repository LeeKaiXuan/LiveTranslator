# LiveTranslator V2

Real-time audio translation subtitle overlay for Windows.

Captures audio from any application (browser, media player, video call, game), a single browser tab, or system-wide, transcribes speech using faster-whisper, translates to Traditional Chinese via Ollama/Gemini/OpenAI, and displays floating subtitles on your screen. Works with any audio source — live streams, recorded videos, meetings, podcasts, and more.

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
python main.py
```

### What happens on first run:

1. The app creates a default `config.yaml`
2. The subtitle overlay window appears (black, semi-transparent, always on top)
3. The system tray icon appears (green = running)
4. faster-whisper downloads the model (first time only, ~1.5GB)

### Basic workflow:

1. **Play audio** in any application (browser, media player, etc.)
2. **Right-click** the subtitle overlay → **Settings**
3. In the **Audio** tab:
   - Set Source Type to `process` (per-app), `chrome_tab` (single browser tab), or `wasapi_loopback` (all audio)
   - For `process`: Click **Refresh Processes** and select your app (e.g. `chrome.exe`)
   - For `chrome_tab`: Install the Chrome extension from `chrome_extension/` folder (see [Chrome Tab Capture](#chrome-tab-capture-single-browser-tab))
4. In the **Translation** tab:
   - Select your backend (ollama / gemini / openai)
   - Enter API keys if using cloud backends
5. Click **Save** — the app restarts with new settings
6. Japanese speech is transcribed and translated in real-time!

---

## Usage

### Subtitle Overlay

- **Drag** anywhere to move the overlay
- **Right-click** for context menu:
  - Pause / Resume translation
  - Toggle Music Mode (shows original text without translation)
  - Open Settings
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

Hotkeys are customizable in Settings → Hotkeys tab.

---

## Settings

All settings are saved to `config.yaml` and can be edited via the Settings GUI or by editing the file directly.

### Audio Tab
| Setting | Description |
|---------|-------------|
| Source Type | `process` (per-app), `wasapi_loopback` (all system audio), or `chrome_tab` (single browser tab) |
| Process | Which application to capture audio from (process mode) |
| WebSocket Port | Port for Chrome extension communication (chrome_tab mode, default: 8765) |

### STT Tab
| Setting | Description |
|---------|-------------|
| Engine | `faster_whisper` (recommended) |
| Model Size | `tiny`, `base`, `small`, `medium`, `large-v3` |
| Language | `ja` (Japanese) |

> Larger models = better accuracy but slower. `large-v3` is recommended if you have a GPU.

### Translation Tab
| Setting | Description |
|---------|-------------|
| Backend | `ollama` (local), `gemini` (cloud), `openai` (cloud) |
| Model | Model name (e.g. `qwen2.5:7b`, `gemini-2.5-flash-lite`, `gpt-4o-mini`) |
| Prompt Template | `casual` (conversational), `general`, `technical`, `formal` |

### Display Tab
| Setting | Description |
|---------|-------------|
| Opacity | Window transparency (0.1 to 1.0) |
| Font Size | Translation text size |
| History Count | Number of previous translations shown |
| Click-through | Allow clicking through the overlay |

---

## Audio Capture Modes

### Per-Process Capture (Recommended)

Captures audio from a **single application** using Windows WASAPI per-process loopback. Perfect when you have multiple audio sources (e.g. game + browser + voice chat) and only want to translate one.

### System-Wide (WASAPI Loopback)

Captures **all system audio**. Simpler setup but captures everything including game sounds, notifications, etc.

### Chrome Tab Capture (Single Browser Tab)

Captures audio from a **single browser tab** using a Chrome extension. Perfect when you have multiple tabs playing audio (e.g. two YouTube streams) and only want to translate one.

> **Note:** Per-process capture (`process` mode) cannot distinguish between browser tabs because all tabs share the same process. Chrome Tab mode solves this by using the Chrome `tabCapture` API to isolate a single tab's audio.

#### Setup

1. Open Chrome and go to `chrome://extensions`
2. Enable **Developer mode** (toggle in the top-right corner)
3. Click **Load unpacked** and select the `chrome_extension/` folder inside the LiveTranslator project directory
4. The **LiveTranslator Tab Capture** extension icon appears in your toolbar

#### Usage

1. In LiveTranslator Settings → Audio tab, set Source Type to `chrome_tab` and click **Save**
2. Click the **LiveTranslator Tab Capture** extension icon in Chrome's toolbar
3. Select the tab you want to capture from the list
4. Click **Start Capture**
5. The popup shows "Capturing audio" — you can **close the popup safely**, capture continues in the background
6. Audio from only the selected tab is transcribed and translated
7. To stop, click the extension icon again and click **Stop Capture**

> **Tips:**
> - You can still hear the tab's audio normally while capturing
> - The WebSocket port in Settings must match the port shown in the extension popup (default: 8765)
> - If connection fails, make sure LiveTranslator is running with `chrome_tab` source selected before clicking Start Capture in the extension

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
- **Ollama**: Make sure Ollama is running (`ollama serve`)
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
├── main.py              # Entry point
├── config.yaml          # User settings (auto-generated)
├── requirements.txt     # Python dependencies
├── README.md            # This file
│
├── core/                # Application core
│   ├── app.py           # App lifecycle
│   ├── config.py        # Config models
│   ├── events.py        # Event bus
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
│   └── faster_whisper_stt.py
│
├── translation/         # Translation engines
│   ├── ollama.py
│   ├── gemini.py
│   ├── openai_translator.py
│   └── prompt_templates.py
│
├── display/             # Subtitle display
│   └── overlay.py       # Tkinter overlay
│
├── ui/                  # User interface
│   ├── settings_window.py
│   ├── tray.py          # System tray
│   └── hotkeys.py       # Global hotkeys
│
├── plugins/             # Plugin system
│   ├── loader.py
│   └── hooks.py
│
└── utils/               # Utilities
    ├── romaji.py
    ├── json_parse.py
    └── log.py
```

