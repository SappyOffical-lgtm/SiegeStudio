import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path
from typing import Optional, Tuple

from SeigeClipper import (
    find_ffmpeg,
    get_video_dimensions,
    get_video_duration,
    select_encoder,
)


FONT_PATH = r"C:\Windows\Fonts\arial.ttf"


def load_env_file() -> Optional[Path]:
    search_dirs = (
        Path(__file__).resolve().parent,
        Path.cwd(),
        Path.home(),
    )
    for directory in search_dirs:
        for name in ("keys.env", ".env"):
            env_path = directory / name
            if not env_path.is_file():
                continue
            try:
                lines = [
                    line.strip()
                    for line in env_path.read_text(
                        encoding="utf-8",
                        errors="replace",
                    ).splitlines()
                ]
                meaningful_lines = [
                    line
                    for line in lines
                    if line and not line.startswith("#")
                ]
                assignment_lines = [
                    line
                    for line in meaningful_lines
                    if "=" in line
                ]

                if len(meaningful_lines) == 1 and not assignment_lines:
                    os.environ.setdefault(
                        "GEMINI_API_KEY",
                        meaningful_lines[0].strip("\"").strip("'"),
                    )

                for line in meaningful_lines:
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, value = line.split("=", 1)
                    key = key.strip()
                    value = value.strip().strip("\"").strip("'")
                    if key and key not in os.environ:
                        os.environ[key] = value
            except OSError:
                continue
            return env_path
    return None


def find_ffprobe(ffmpeg_path: str) -> str:
    env_path = os.environ.get("FFPROBE_PATH")
    if env_path and Path(env_path).is_file():
        return env_path

    which_path = shutil.which("ffprobe")
    if which_path:
        return which_path

    sibling = Path(ffmpeg_path).with_name("ffprobe.exe")
    if sibling.is_file():
        return str(sibling)

    raise FileNotFoundError("Could not find ffprobe.exe.")


def probe_media(ffprobe_path: str, path: Path) -> dict:
    proc = subprocess.run(
        [
            ffprobe_path,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            "-i",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "ffprobe failed")
    return json.loads(proc.stdout)


def has_audio(probe: dict) -> bool:
    return any(stream.get("codec_type") == "audio" for stream in probe.get("streams", []))


def escape_drawtext(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "")
        .replace("%", "\\%")
        .replace("\r\n", "\\n")
        .replace("\r", "\\n")
        .replace("\n", "\\n")
    )


def wrap_title(title: str, max_line_chars: int = 22) -> Tuple[str, Optional[str]]:
    words = title.split()
    if not words:
        return "", None
    normalized = " ".join(words).upper()
    if len(normalized) <= max_line_chars:
        return normalized, None

    split = 0
    first_line = ""
    for index, word in enumerate(words, start=1):
        candidate = " ".join(words[:index])
        if len(candidate) > max_line_chars:
            break
        split = index
        first_line = candidate

    if split == 0:
        split = 1
        first_line = words[0]

    second_line = " ".join(words[split:])
    return first_line.upper(), second_line.upper() if second_line else None


def escape_subtitle_path(path: Path) -> str:
    normalized = str(path.resolve()).replace("\\", "/")
    return normalized.replace(":", "\\:")


def read_subtitle_context(path: Optional[Path], limit: int = 4000) -> str:
    if not path or not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""

    clean_lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if "-->" in stripped or re.fullmatch(r"\d+", stripped):
            continue
        clean_lines.append(stripped)
    return " ".join(clean_lines)[:limit]


def format_timestamp(seconds: float) -> str:
    millis = int(round(seconds * 1000))
    hours, remainder = divmod(millis, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, milliseconds = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{milliseconds:03d}"


def generate_whisper_srt(input_path: Path, output_path: Path, model_name: str) -> Path:
    if importlib.util.find_spec("whisper") is None:
        raise RuntimeError(
            "Automatic transcription requires openai-whisper. "
            "Install it with: pip install openai-whisper"
        )

    import whisper

    model = whisper.load_model(model_name)
    result = model.transcribe(str(input_path), fp16=False)
    segments = result.get("segments", [])
    if not segments:
        raise RuntimeError("Whisper did not produce any transcription segments.")

    lines = []
    for index, segment in enumerate(segments, start=1):
        start = float(segment["start"])
        end = float(segment["end"])
        text = str(segment["text"]).strip()
        lines.extend(
            [
                str(index),
                f"{format_timestamp(start)} --> {format_timestamp(end)}",
                text,
                "",
            ]
        )

    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path


def generate_gemini_title(
    input_path: Path,
    duration: float,
    subtitle_path: Optional[Path],
    model: str,
    api_key_env: str,
) -> str:
    api_key = os.environ.get(api_key_env)
    if not api_key:
        raise RuntimeError(
            f"Set the {api_key_env} environment variable to use Gemini."
        )

    transcript = read_subtitle_context(subtitle_path)
    context = transcript or f"The clip filename is '{input_path.name}'."
    prompt = (
        "Create one short, specific YouTube Shorts title hook. "
        "Return only JSON with this shape: "
        '{"title":"..."} '
        "Use a maximum of 8 words. Make it curiosity-based and accurate.\n\n"
        f"Clip duration: {duration:.1f} seconds\n"
        f"Clip context: {context}"
    )
    payload = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.8,
                "maxOutputTokens": 80,
                "responseMimeType": "application/json",
            },
        }
    ).encode("utf-8")

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent"
    )
    request = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                data = json.loads(response.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", errors="replace")
            except Exception:
                detail = ""
            message = detail[:1000] if detail else exc.reason
            if exc.code in (429, 503) and attempt < 2:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(
                f"Gemini API request failed with HTTP {exc.code}: {message}"
            ) from exc
        except urllib.error.URLError as exc:
            if attempt < 2:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(f"Gemini API request failed: {exc}") from exc

    try:
        result = data["candidates"][0]["content"]["parts"][0]["text"]
        title = json.loads(result)["title"]
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Gemini returned an unexpected title response.") from exc

    title = re.sub(r"[\r\n]+", " ", str(title)).strip().strip("\"'")
    words = title.split()
    if len(words) > 10:
        title = " ".join(words[:10])
    if not title:
        raise RuntimeError("Gemini generated an empty title.")
    return title


def generate_gemini_title_ideas(
    input_path: Path,
    duration: float,
    subtitle_path: Optional[Path],
    model: str,
    api_key_env: str,
    count: int = 5,
) -> list:
    api_key = os.environ.get(api_key_env)
    if not api_key:
        raise RuntimeError(
            f"Set the {api_key_env} environment variable to use Gemini."
        )

    transcript = read_subtitle_context(subtitle_path)
    context = transcript or f"The clip filename is '{input_path.name}'."
    prompt = (
        "Create engaging YouTube Shorts title hooks for this clip. "
        f"Return only a JSON object shaped as {{\"titles\": [\"...\"]}} "
        f"with exactly {count} unique titles. "
        "Use a maximum of 8 words each. Be specific, curiosity-based, and accurate "
        "to the clip. Do not use labels, explanations, or markdown.\n\n"
        f"Clip duration: {duration:.1f} seconds\n"
        f"Clip context: {context}"
    )
    payload = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.9,
                "maxOutputTokens": 300,
                "responseMimeType": "application/json",
            },
        }
    ).encode("utf-8")
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent"
    )
    request = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                data = json.loads(response.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 503) and attempt < 2:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(
                f"Gemini API request failed with HTTP {exc.code}"
            ) from exc
        except urllib.error.URLError as exc:
            if attempt < 2:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(f"Gemini API request failed: {exc}") from exc

    try:
        result = data["candidates"][0]["content"]["parts"][0]["text"]
        titles = json.loads(result)["titles"]
        titles = [str(title).strip().strip("\"'") for title in titles]
        titles = [title for title in titles if title][:count]
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Gemini returned an unexpected title-ideas response.") from exc

    if not titles:
        raise RuntimeError("Gemini returned no title ideas.")
    return titles


def gemini_virality_analysis(
    input_path: Path,
    duration: float,
    width: int,
    height: int,
    source_audio: bool,
    subtitle_path: Optional[Path],
    model: str,
    api_key_env: str,
    title: Optional[str],
    caption_text: Optional[str],
    music_path: Optional[Path],
    phase: str,
) -> dict:
    api_key = os.environ.get(api_key_env)
    if not api_key:
        raise RuntimeError(
            f"Set the {api_key_env} environment variable to use Gemini."
        )

    transcript = read_subtitle_context(subtitle_path)
    edits = {
        "title": title or "",
        "full_clip_caption": caption_text or "",
        "burned_subtitles": bool(subtitle_path),
        "background_music": bool(music_path),
        "source_audio": source_audio,
    }
    prompt = (
        "Estimate how suitable this clip is for a YouTube Shorts-style audience. "
        "Be critical and do not assume hidden information. "
        "Use only the supplied metadata, transcript, and edit plan. "
        "Return only JSON with exactly these fields: "
        '{"score": 0, "strengths": [], "weaknesses": [], "recommendations": []}. '
        "Score must be an integer from 0 to 100. "
        "The score represents a Gemini edit-readiness estimate, not a real-world "
        "prediction of views or virality.\n\n"
        f"Phase: {phase}\n"
        f"Filename: {input_path.name}\n"
        f"Duration seconds: {duration:.1f}\n"
        f"Resolution: {width}x{height}\n"
        f"Edits: {json.dumps(edits)}\n"
        f"Transcript/context: {transcript or 'No transcript available'}"
    )
    payload = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": 300,
                "responseMimeType": "application/json",
            },
        }
    ).encode("utf-8")
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent"
    )
    request = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                data = json.loads(response.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", errors="replace")
            except Exception:
                detail = ""
            message = detail[:1000] if detail else exc.reason
            if exc.code in (429, 503) and attempt < 2:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(
                f"Gemini API request failed with HTTP {exc.code}: {message}"
            ) from exc
        except urllib.error.URLError as exc:
            if attempt < 2:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(f"Gemini API request failed: {exc}") from exc

    try:
        result = data["candidates"][0]["content"]["parts"][0]["text"]
        analysis = json.loads(result)
        score = int(analysis["score"])
        if not 0 <= score <= 100:
            raise ValueError
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError("Gemini returned an unexpected virality response.") from exc

    return {
        "score": score,
        "strengths": analysis.get("strengths", []),
        "weaknesses": analysis.get("weaknesses", []),
        "recommendations": analysis.get("recommendations", []),
    }


def build_post_filter(
    title: Optional[str],
    caption_text: Optional[str],
    subtitle_path: Optional[Path],
    width: int,
    height: int,
) -> str:
    filters = ["[0:v]format=yuv420p[vbase]"]
    video_label = "vbase"

    if subtitle_path:
        escaped = escape_subtitle_path(subtitle_path)
        filters.append(
            f"[{video_label}]subtitles=filename='{escaped}':"
            "force_style='FontName=Arial,FontSize=18,Bold=1,"
            "PrimaryColour=&HFFFFFF&,OutlineColour=&H111111&,"
            "BorderStyle=1,Outline=2,Shadow=1,"
            "Alignment=2,MarginV=120'[vcaption]"
        )
        video_label = "vcaption"

    if title:
        title_line_1, title_line_2 = wrap_title(title)
        title_font = r"C\:/Windows/Fonts/impact.ttf"
        font_size = max(58, min(82, int(min(width, height) * 0.065)))
        escaped_line_1 = escape_drawtext(title_line_1)
        filters.append(
            f"[{video_label}]drawtext=fontfile='{title_font}':"
            f"text='{escaped_line_1}':"
            "x=(w-text_w)/2:y=h*0.26:"
            f"fontsize={font_size}:fontcolor=white:"
            "borderw=4:bordercolor=0x111111:"
            "shadowx=3:shadowy=3"
            "[vtitle1]"
        )
        video_label = "vtitle1"

        if title_line_2:
            escaped_line_2 = escape_drawtext(title_line_2)
            second_y = int(height * 0.26) + font_size
            filters.append(
                f"[{video_label}]drawtext=fontfile='{title_font}':"
                f"text='{escaped_line_2}':"
                f"x=(w-text_w)/2:y={second_y}:"
                f"fontsize={font_size}:fontcolor=white:"
                "borderw=4:bordercolor=0x111111:"
                "shadowx=3:shadowy=3"
                "[vtitle]"
            )
            video_label = "vtitle"

    if caption_text:
        escaped_caption = escape_drawtext(caption_text)
        font_clause = f"fontfile='{escape_drawtext(FONT_PATH)}'"
        filters.append(
            f"[{video_label}]drawtext={font_clause}:"
            f"text='{escaped_caption}':"
            "x=(w-text_w)/2:y=h-300:"
            "fontsize=42:fontcolor=white:"
            "borderw=4:bordercolor=0x111111:"
            "box=1:boxcolor=0x111111@0.62:"
            "boxborderw=16:"
            "[vcaptiontext]"
        )
        video_label = "vcaptiontext"

    filters.append(f"[{video_label}]null[vout]")
    return ";".join(filters)


def prompt_existing_file(prompt: str) -> Optional[Path]:
    raw = input(prompt).strip().strip('"').strip("'")
    if not raw:
        return None
    path = Path(raw)
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    return path


def prompt_yes_no(prompt: str, default: bool = False) -> bool:
    suffix = "[Y/n]" if default else "[y/N]"
    answer = input(f"{prompt} {suffix}: ").strip().lower()
    if not answer:
        return default
    return answer.startswith("y")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Post-production enhancements for an already-created clip."
    )
    parser.add_argument("input", nargs="?", help="Existing clip MP4")
    parser.add_argument("-o", "--output", help="Output MP4 path")
    parser.add_argument("-m", "--music", help="Background music/audio file")
    parser.add_argument("--music-volume", type=float, default=0.12)
    parser.add_argument("--original-volume", type=float, default=1.0)
    parser.add_argument("--title", help="Manual title-tag/hook text")
    gemini_title_group = parser.add_mutually_exclusive_group()
    gemini_title_group.add_argument(
        "--gemini-title",
        dest="gemini_title",
        action="store_true",
        help="Generate a title hook through the Gemini API",
    )
    gemini_title_group.add_argument(
        "--no-gemini-title",
        dest="gemini_title",
        action="store_false",
        help="Do not generate a Gemini title hook",
    )
    parser.set_defaults(gemini_title=True)
    parser.add_argument("--gemini-model", default="gemini-3.5-flash-lite")
    parser.add_argument("--gemini-api-key-env", default="GEMINI_API_KEY")
    parser.add_argument("--caption-text", help="Background caption for the full clip")
    parser.add_argument("--captions", help="SRT or ASS subtitle file")
    parser.add_argument(
        "--auto-captions",
        action="store_true",
        help="Generate an SRT with Whisper",
    )
    parser.add_argument("--whisper-model", default="base")
    parser.add_argument("--analyze-only", action="store_true")
    parser.add_argument("--cpu", action="store_true")
    parser.add_argument("--interactive", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    env_file = load_env_file()
    if env_file:
        print(f"Loaded environment values from: {env_file}")

    if args.input:
        input_path = Path(args.input.strip().strip('"').strip("'")).expanduser()
    else:
        input_path = Path(input("Drag and drop your existing clip here: ").strip().strip('"').strip("'"))

    if not input_path.is_file():
        raise FileNotFoundError(f"Clip file not found: {input_path}")

    ffmpeg_path = find_ffmpeg()
    ffprobe_path = find_ffprobe(ffmpeg_path)
    probe = probe_media(ffprobe_path, input_path)
    duration = get_video_duration(ffmpeg_path, input_path)
    width, height = get_video_dimensions(ffmpeg_path, input_path)
    source_audio = has_audio(probe)

    title = args.title
    music_path = Path(args.music).expanduser() if args.music else None
    subtitle_path = Path(args.captions).expanduser() if args.captions else None
    caption_text = args.caption_text

    if args.auto_captions:
        subtitle_path = input_path.parent / f"{input_path.stem}_captions.srt"
        subtitle_path = generate_whisper_srt(
            input_path,
            subtitle_path,
            args.whisper_model,
        )

    if args.interactive:
        if prompt_yes_no("Add a title-tag/hook?", default=bool(title)):
            if not title:
                title = input("Title text: ").strip() or None
        else:
            title = None

        if prompt_yes_no("Add background music?", default=bool(music_path)):
            music_path = music_path or prompt_existing_file(
                "Music file (drag/drop full path): "
            )

        if subtitle_path is None and prompt_yes_no(
            "Burn a subtitle/caption file?",
            False,
        ):
            subtitle_path = prompt_existing_file(
                "SRT/ASS file (drag/drop full path): "
            )

    if not title and args.gemini_title:
        try:
            title = generate_gemini_title(
                input_path,
                duration,
                subtitle_path,
                args.gemini_model,
                args.gemini_api_key_env,
            )
            print(f"Gemini title hook ({args.gemini_model}): {title}")
        except RuntimeError as exc:
            print(f"Gemini title skipped: {exc}")

    if music_path and not music_path.is_file():
        raise FileNotFoundError(f"Music file not found: {music_path}")
    if subtitle_path and not subtitle_path.is_file():
        raise FileNotFoundError(f"Caption file not found: {subtitle_path}")

    print(f"Input: {input_path}")
    print(f"Duration: {duration:.1f}s | Resolution: {width}x{height}")
    print(f"Source audio: {'yes' if source_audio else 'no'}")
    before_analysis = None
    if args.gemini_title or args.title or subtitle_path or caption_text or music_path:
        try:
            before_analysis = gemini_virality_analysis(
                input_path,
                duration,
                width,
                height,
                source_audio,
                None,
                args.gemini_model,
                args.gemini_api_key_env,
                None,
                None,
                None,
                "before editing",
            )
            print(f"Gemini virality score before editing: {before_analysis['score']}/100")
            for item in before_analysis["strengths"]:
                print(f"  Strength: {item}")
            for item in before_analysis["weaknesses"]:
                print(f"  Weakness: {item}")
        except RuntimeError as exc:
            print(f"Gemini before-edit analysis skipped: {exc}")
    else:
        try:
            before_analysis = gemini_virality_analysis(
                input_path,
                duration,
                width,
                height,
                source_audio,
                subtitle_path,
                args.gemini_model,
                args.gemini_api_key_env,
                None,
                None,
                None,
                "before editing",
            )
            print(f"Gemini virality score before editing: {before_analysis['score']}/100")
        except RuntimeError as exc:
            print(f"Gemini before-edit analysis skipped: {exc}")

    if args.analyze_only:
        return

    output_path = (
        Path(args.output).expanduser()
        if args.output
        else input_path.parent / "edited" / f"{input_path.stem}_edited.mp4"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if args.cpu:
        encoder_args, encoder_name = (
            ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22"],
            "CPU libx264",
        )
    else:
        use_nvenc, encoder_reason = select_encoder(ffmpeg_path)
        if use_nvenc:
            encoder_args = [
                "-c:v",
                "h264_nvenc",
                "-preset",
                "p4",
                "-cq",
                "23",
            ]
            encoder_name = "NVIDIA NVENC"
        else:
            encoder_args = [
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "22",
            ]
            encoder_name = f"CPU libx264 ({encoder_reason})"

    filters = [
        build_post_filter(title, caption_text, subtitle_path, width, height),
    ]

    if music_path:
        if source_audio:
            filters.append(
                f"[0:a]aformat=sample_fmts=fltp:channel_layouts=stereo,"
                f"volume={args.original_volume}[orig]"
            )
            filters.append(
                f"[1:a]aformat=sample_fmts=fltp:channel_layouts=stereo,"
                f"volume={args.music_volume},aloop=loop=-1:size=2e+09,"
                f"atrim=duration={duration:.3f}[music]"
            )
            filters.append(
                "[orig][music]amix=inputs=2:duration=first:"
                "dropout_transition=2:normalize=0[aout]"
            )
        else:
            filters.append(
                f"[1:a]aformat=sample_fmts=fltp:channel_layouts=stereo,"
                f"volume={args.music_volume},aloop=loop=-1:size=2e+09,"
                f"atrim=duration={duration:.3f}[aout]"
            )
    elif source_audio:
        filters.append(
            f"[0:a]aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"volume={args.original_volume}[aout]"
        )

    cmd = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(input_path),
    ]
    if music_path:
        cmd.extend(["-i", str(music_path)])

    cmd.extend(
        [
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[vout]",
        ]
    )
    if music_path or source_audio:
        cmd.extend(["-map", "[aout]"])

    cmd.extend(
        [
            *encoder_args,
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-r",
            "30",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )

    print(f"Encoder: {encoder_name}")
    print(f"Rendering -> {output_path}")
    subprocess.run(cmd, check=True)

    try:
        after_probe = probe_media(ffprobe_path, output_path)
        after_duration = get_video_duration(ffmpeg_path, output_path)
        after_width, after_height = get_video_dimensions(ffmpeg_path, output_path)
        after_audio = has_audio(after_probe)
        after_analysis = gemini_virality_analysis(
            output_path,
            after_duration,
            after_width,
            after_height,
            after_audio,
            subtitle_path,
            args.gemini_model,
            args.gemini_api_key_env,
            title,
            caption_text,
            music_path,
            "after editing",
        )
        print(
            f"Gemini virality score after editing: "
            f"{after_analysis['score']}/100"
        )
        for item in after_analysis["strengths"]:
            print(f"  Strength: {item}")
        for item in after_analysis["weaknesses"]:
            print(f"  Weakness: {item}")
        for item in after_analysis["recommendations"]:
            print(f"  Recommendation: {item}")
    except (FileNotFoundError, RuntimeError) as exc:
        print(f"Gemini after-edit analysis skipped: {exc}")

    print("Done.")


if __name__ == "__main__":
    try:
        main()
    except (FileNotFoundError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1)
