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

Users should create their own local `keys.env` or environment variable.


For standalone downloads, visit the release section.
