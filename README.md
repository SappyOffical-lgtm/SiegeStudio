# Siege Studio

Siege Studio is a Windows desktop application for detecting highlights in Rainbow Six Siege recordings, converting clips to short-form vertical layouts, and adding titles, captions, music, and Gemini-based editing analysis.

The project is intentionally split into three separate scripts:

- `SeigeClipper.py` finds visual/audio moments and creates short clips.
- `SeigeEditor.py` edits existing clips with overlays, captions, music, and Gemini features.
- `SeigeStudio.py` provides the graphical interface that coordinates both scripts.

## Features

- Drag-and-drop video input
- Audio and visual highlight detection
- Blur-stack or crop vertical layouts
- Pre-roll and post-roll controls
- NVIDIA NVENC support with CPU fallback
- Gemini-generated title hooks and title ideas
- Gemini before-and-after edit analysis
- Manual title and caption controls
- SRT/ASS subtitles
- Optional Whisper auto-captions
- Local music library and direct audio URL downloads
- Real-time progress and output console

## Windows Installation

Python 3.11 or newer is recommended.

```powershell
winget install -e --id Python.Python.3.12
python -m pip install -r requirements.txt
```

FFmpeg must be available in `PATH`, or set `FFMPEG_PATH` to the full `ffmpeg.exe` path:

```powershell
$env:FFMPEG_PATH = "C:\path\to\ffmpeg.exe"
```

Tesseract OCR is optional. If available, Tesseract improves visual detection:

```powershell
winget install -e --id UB-Mannheim.TesseractOCR
```

## Gemini API Setup

Create a Gemini API key in Google AI Studio. Do not commit the key.

Create `keys.env` in the project folder:

```text
GEMINI_API_KEY=your_api_key_here
```

The raw key format is also supported:

```text
your_api_key_here
```

For a one-terminal setup, instead use:

```powershell
$env:GEMINI_API_KEY = "your_api_key_here"
```

## Run From Source

```powershell
python SeigeStudio.py
```

## Build a Windows Executable

```powershell
python -m pip install pyinstaller
pyinstaller --noconsole --name SiegeStudio --contents-directory . --add-data "SeigeClipper.py;." --add-data "SeigeEditor.py;." --add-data "GUI_background.jpg;." --collect-all customtkinter --collect-all tkinterdnd2 SeigeStudio.py
```

The executable is generated under:

```text
dist\SiegeStudio\SiegeStudio.exe
```

When distributing the executable, distribute the complete `dist\SiegeStudio` folder, not only `SiegeStudio.exe`.

Do not package `keys.env` into the executable. Users should create their own local `keys.env` or environment variable.

## GitHub Deployment

Commit source code and project assets, but do not commit:

- `keys.env`, `.env`, or any API key
- `dist/` or `build/`
- PyInstaller `.spec` files
- `.exe` files
- `clips/`, `edited/`, `failed attempts/`, or source recordings
- `music_library/` or downloaded music
- `__pycache__/` or `*.pyc`
- User-specific local paths

You may commit:

- `SeigeStudio.py`
- `SeigeClipper.py`
- `SeigeEditor.py`
- `GUI_background.jpg`
- `requirements.txt`
- `README.md`
- `.gitignore`

For standalone downloads, publish the built `dist\SiegeStudio` folder as a ZIP file through GitHub Releases instead of storing the large package in Git.

## License and Media

Only distribute music, images, fonts, and recordings for which you have the required rights. The GUI background image is an application asset and should be replaced if you do not have permission to distribute it.
