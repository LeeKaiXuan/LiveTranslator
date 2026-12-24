# LiveTranslator V2

Live subtitles in Traditional Chinese for anything your Windows PC plays: streams, videos, meetings, games.

![Subtitles appearing on top of a video](docs/images/subtitles.gif)

- Listens to one Chrome tab, one program, or everything
- Runs free and offline on your GPU, or with Gemini or OpenAI
- Translates several streams at once, each with its own subtitles

## Install

You need Windows 11 and [Python 3.10+](https://www.python.org/downloads/). An NVIDIA GPU is recommended for Whisper.

```bash
git clone https://github.com/LeeKaiXuan/LiveTranslator.git
cd LiveTranslator
pip install -r requirements.txt
```

Then choose a translator:

| | Setup |
|---|---|
| **Ollama** (free, local) | Install [Ollama](https://ollama.com/), then run `ollama pull qwen2.5:7b` |
| **Gemini** (cloud) | Create a key in [Google AI Studio](https://aistudio.google.com/apikey) |
| **OpenAI** (cloud) | Create a key on the [OpenAI Platform](https://platform.openai.com/api-keys) |

> API keys are stored as plain text in the `config*.yaml` files. Don't share those files.

<details>
<summary><b>Best for Japanese: Haas + Hy-MT3</b> (free, local, about 3.4 GB of VRAM)</summary>

With Ollama installed, run this in PowerShell from the project folder:

```powershell
mkdir models
curl.exe -L -o models/speech.zip https://github.com/nyosegawa/speech.cpp/releases/download/v0.20.0/speech-0.20.0-windows-x64-vulkan.zip
Expand-Archive models/speech.zip models/speechcpp
curl.exe -L -o models/Haas-629M-ja-v1.5-Q8_0.gguf https://huggingface.co/sakasegawa/Haas-ja-v1.5-GGUF/resolve/main/Haas-629M-ja-v1.5-Q8_0.gguf
curl.exe -L -o models/Hy-MT3-1.8B-Q8_0.gguf https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/resolve/main/Hy-MT3-1.8B-Q8_0.gguf
ollama create hy-mt3:1.8b -f ollama/Hy-MT3-1.8B.Modelfile
```

Then choose **Haas** under Recognition, and **Ollama** with the model `hy-mt3:1.8b` under Translation. Afterwards you can delete `models/speech.zip` and `models/Hy-MT3-1.8B-Q8_0.gguf`.

</details>

## Quick start

```bash
python launcher.py
```

![Choosing the audio source, recognizer and translator, then clicking Start](docs/images/quick-start.gif)

The first start with Whisper downloads its model, about 1.5 GB for `large-v3`.

To open the launcher from the Start menu instead, run `python scripts/create_start_menu_shortcut.py` once.

## Capture one Chrome tab

Install the extension once: open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked** and choose the `chrome_extension` folder.

Start a config that listens to **Chrome tab**. Then click the extension's icon, choose the tab, and click **Start Capture**:

<img src="docs/images/chrome-extension.gif" width="384" alt="Choosing a tab in the extension and clicking Start Capture">

## Adjust the subtitles

Drag the subtitles to move them, or drag an edge to resize them. Right-click them for the menu. Change their look in the launcher:

![Changing the opacity and text size, with a live preview](docs/images/subtitle-settings.gif)

**Apply** also updates subtitles that are already running, so you can try settings while you watch.

| Hotkey | |
|---|---|
| `Ctrl+Shift+T` | Pause or resume |
| `Ctrl+Shift+M` | Music mode: show the original text without translating it |
| `Ctrl+Shift+X` | Let clicks pass through the subtitles |
| `Ctrl+Shift+S` | Open the launcher |

## Teach it names

List names and terms under Vocabulary, so that they are recognized and translated correctly:

![The Vocabulary tab with three names](docs/images/vocabulary.png)

## Translate two streams at once

Click **New config** to copy the selected config. The copy gets its own port. Start both, then capture each tab on the port shown under its config:

![Two configs running, on ports 8765 and 8766](docs/images/two-streams.png)

Two Whisper `large-v3` models don't fit in 8 GB of VRAM. Use Haas in both, or `large-v3-turbo` for other languages.

Closing the launcher leaves the subtitles running. To start a config without it, run `python main.py --config config2.yaml`.

## Troubleshooting

| Problem | Try |
|---|---|
| No subtitles | Choose **All system audio** to check that sound is captured at all |
| Chrome tab does not connect | Start the config before the capture, and use the same port in both. If it still fails, reload the extension in `chrome://extensions` |
| Recognition is slow | Choose a smaller Whisper model, such as `small`, or Haas for Japanese |
| Ollama fails | Check that `ollama list` shows the model you entered |
| "(translation timed out)" | Raise **Timeout** under Translation |
| Gemini error 402 | The prepaid credits of the key's project are used up |
| Clicks go through the subtitles | Press `Ctrl+Shift+X` |

Still stuck? [Open an issue](https://github.com/LeeKaiXuan/LiveTranslator/issues/new) with the steps to reproduce it and the newest files from the `logs` folder. Remove anything private from them first.

## Versions

`main` always holds the [latest release](https://github.com/LeeKaiXuan/LiveTranslator/releases/latest). To update, run `git pull` and then `pip install -r requirements.txt`. `python main.py --version` shows which one you have.

To change the code, see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
