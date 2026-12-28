import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image, ImageOps

try:
    import pytesseract
except ImportError:
    pytesseract = None

# ==============================================================================
# Configuration
# ==============================================================================
DETECT_MODE = "both"          # "both", "visual", or "audio"
LAYOUT = "blur_stack"         # "blur_stack" or "crop"
USE_NVENC = True
NVENC_GPU_INDEX = "auto"  # GPU index for NVENC (string)

SCAN_FPS = 1.5
MIN_GAP = 10.0
PRE_ROLL_SEC = 6.0
POST_ROLL_SEC = 18.0

AUDIO_PERCENTILE = 96.0
AUDIO_MIN_GAP = 3.0
CONFIRM_WINDOW_SEC = 8.0

# Tuned to the +100 Siege HUD popup verified in roi_tight.png
ROI_X_MIN = 0.520
ROI_X_MAX = 0.575
ROI_Y_MIN = 0.405
ROI_Y_MAX = 0.465

OCR_SCALE = 2
OCR_THRESHOLD = 185
OCR_PSM = 6
POINT_PATTERN = re.compile(r"\+?(?:1\d\d|2\d\d|300)")

TESSERACT_CANDIDATES = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
]


def format_duration(seconds: float) -> str:
    total = max(0, int(seconds))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def find_ffmpeg() -> str:
    env_path = os.environ.get("FFMPEG_PATH")
    if env_path and Path(env_path).is_file():
        return env_path

    which_path = shutil.which("ffmpeg")
    if which_path:
        return which_path

    winget_root = Path.home() / "AppData/Local/Microsoft/WinGet/Packages"
    if winget_root.exists():
        matches = sorted(winget_root.rglob("ffmpeg.exe"))
        if matches:
            return str(matches[-1])

    raise FileNotFoundError("Could not find ffmpeg.exe in PATH or WinGet packages.")


def configure_tesseract() -> Tuple[Optional[str], Optional[str]]:
    if pytesseract is None:
        return None, "pytesseract package is not installed in this Python environment"

    env_tess = os.environ.get("TESSERACT_PATH")
    if env_tess:
        if Path(env_tess).is_file():
            pytesseract.pytesseract.tesseract_cmd = env_tess
            return env_tess, None
        return None, f"TESSERACT_PATH does not exist: {env_tess}"

    which_tess = shutil.which("tesseract")
    if which_tess:
        pytesseract.pytesseract.tesseract_cmd = which_tess
        return which_tess, None

    for candidate in TESSERACT_CANDIDATES:
        if Path(candidate).is_file():
            pytesseract.pytesseract.tesseract_cmd = candidate
            return candidate, None

    return None, "tesseract.exe not found in PATH or standard Program Files locations"


def select_encoder(ffmpeg_path: str) -> Tuple[bool, str]:
    if not USE_NVENC:
        return False, "USE_NVENC is set to False in config"

    try:
        encoders = subprocess.run(
            [ffmpeg_path, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            check=False,
        )
        if encoders.returncode != 0:
            err = (encoders.stderr or "").strip().splitlines()
            detail = err[-1] if err else f"exit code {encoders.returncode}"
            return False, f"ffmpeg -encoders failed ({detail})"

        if "h264_nvenc" not in encoders.stdout:
            return False, "h264_nvenc encoder not compiled into this FFmpeg build"

        probe = subprocess.run(
            [
                ffmpeg_path,
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=128x72:r=30:d=0.2",
                "-c:v",
                "h264_nvenc",
                "-gpu",
                NVENC_GPU_INDEX,
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if probe.returncode != 0:
            err = (probe.stderr or "").strip().splitlines()
            detail = err[-1] if err else f"exit code {probe.returncode}"
            return False, f"h264_nvenc probe failed on GPU {NVENC_GPU_INDEX}: {detail}"

        return True, "probe passed"
    except OSError as exc:
        return False, f"OS error while probing NVENC: {exc}"


def get_video_duration(ffmpeg_path: str, input_path: Path) -> float:
    proc = subprocess.run(
        [ffmpeg_path, "-hide_banner", "-i", str(input_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr)
    if not match:
        return 0.0
    hours, minutes, seconds = int(match.group(1)), int(match.group(2)), float(match.group(3))
    return hours * 3600 + minutes * 60 + seconds


def get_video_dimensions(ffmpeg_path: str, input_path: Path) -> Tuple[int, int]:
    proc = subprocess.run(
        [ffmpeg_path, "-hide_banner", "-i", str(input_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    match = re.search(r"Video:.*?,\s*(\d{3,5})x(\d{3,5})", proc.stderr)
    if not match:
        return 1920, 1080
    return int(match.group(1)), int(match.group(2))


def find_audio_spikes(ffmpeg_path: str, input_path: Path, start_wall: float) -> List[float]:
    cmd = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(input_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-f",
        "s16le",
        "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    assert proc.stdout is not None

    samples_per_sec = 16000 * 2
    rms_values: List[float] = []

    while True:
        chunk = proc.stdout.read(samples_per_sec)
        if not chunk:
            break
        audio = np.frombuffer(chunk, dtype=np.int16).astype(np.float32)
        if audio.size == 0:
            continue
        rms = float(np.sqrt(np.mean(audio * audio)))
        rms_values.append(rms)

    proc.wait()
    if not rms_values:
        return []

    arr = np.array(rms_values, dtype=np.float32)
    threshold = float(np.percentile(arr, AUDIO_PERCENTILE))
    spike_times: List[float] = []
    last_spike = -1e9

    for sec, val in enumerate(arr):
        if val >= threshold and (sec - last_spike) >= AUDIO_MIN_GAP:
            spike_times.append(float(sec))
            last_spike = float(sec)

    elapsed = format_duration(time.time() - start_wall)
    print(f"Audio scan complete: {len(spike_times)} raw spikes (run {elapsed})")
    return spike_times


def ocr_roi_has_points(gray_roi: np.ndarray) -> bool:
    assert pytesseract is not None
    img = Image.fromarray(gray_roi)
    if OCR_SCALE > 1:
        img = img.resize(
            (img.width * OCR_SCALE, img.height * OCR_SCALE),
            Image.Resampling.BICUBIC,
        )
    bw = ImageOps.invert(img.point(lambda p: 255 if p > OCR_THRESHOLD else 0))
    config = f"--psm {OCR_PSM} -c tessedit_char_whitelist=+0123456789"
    text = pytesseract.image_to_string(bw, config=config)
    return bool(POINT_PATTERN.search(text))


def find_kill_moments_visual(
    ffmpeg_path: str,
    input_path: Path,
    duration: float,
    width: int,
    height: int,
    start_wall: float,
    tesseract_ready: bool,
    tesseract_fallback_reason: Optional[str],
) -> List[float]:
    x0 = max(0, min(width - 1, int(width * ROI_X_MIN)))
    x1 = max(x0 + 1, min(width, int(width * ROI_X_MAX)))
    y0 = max(0, min(height - 1, int(height * ROI_Y_MIN)))
    y1 = max(y0 + 1, min(height, int(height * ROI_Y_MAX)))

    crop_w = x1 - x0
    crop_h = y1 - y0
    frame_bytes = crop_w * crop_h

    expected_frames = max(1, int(duration * SCAN_FPS))
    if tesseract_ready:
        print(f"Visual detector: Tesseract OCR [Recommended] ({expected_frames} HUD frames)")
    else:
        print(
            f"Fallback (Brightness threshold): {tesseract_fallback_reason} "
            f"({expected_frames} HUD frames)"
        )

    vf = f"fps={SCAN_FPS},crop={crop_w}:{crop_h}:{x0}:{y0},format=gray"
    cmd = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(input_path),
        "-vf",
        vf,
        "-f",
        "rawvideo",
        "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    assert proc.stdout is not None

    hits: List[float] = []
    frame_idx = 0
    start_clock = format_duration(time.time() - start_wall)

    while True:
        raw = proc.stdout.read(frame_bytes)
        if len(raw) < frame_bytes:
            break

        timestamp = frame_idx / SCAN_FPS
        gray = np.frombuffer(raw, dtype=np.uint8).reshape((crop_h, crop_w))

        matched = False
        if tesseract_ready:
            matched = ocr_roi_has_points(gray)
        else:
            matched = float(np.percentile(gray, 97)) > 225.0

        if matched:
            hits.append(timestamp)

        frame_idx += 1
        pct = min(100.0, (frame_idx / expected_frames) * 100.0)
        run_str = format_duration(time.time() - start_wall)
        print(
            f"\r[Start {start_clock} | Run {run_str}] OCR scan: "
            f"frame {frame_idx}/{expected_frames}  {pct:4.1f}%",
            end="",
            flush=True,
        )

    proc.wait()
    print()
    return hits


def match_and_dedupe(
    audio_hits: List[float],
    visual_hits: List[float],
    start_wall: float,
) -> List[float]:
    start_clock = format_duration(time.time() - start_wall)
    run_str = format_duration(time.time() - start_wall)
    print(f"[Start {start_clock} | Run {run_str}] Matching visual hits with audio spikes...")
    print("Audio timestamps:", [round(t, 1) for t in audio_hits])
    print("Visual timestamps:", [round(t, 1) for t in visual_hits])

    if DETECT_MODE == "audio":
        candidates = sorted(audio_hits)
        confirmed_count = len(candidates)
    elif DETECT_MODE == "visual":
        candidates = sorted(visual_hits)
        confirmed_count = len(candidates)
    else:
        candidates = sorted(
            v for v in visual_hits
            if any(abs(v - a) <= CONFIRM_WINDOW_SEC for a in audio_hits)
        )
        confirmed_count = len(candidates)

    deduped: List[float] = []
    for ts in candidates:
        if not deduped or (ts - deduped[-1]) >= MIN_GAP:
            deduped.append(ts)

    print(
        f"Raw hits -> audio: {len(audio_hits)}, visual: {len(visual_hits)}, "
        f"confirmed: {confirmed_count}, after MIN_GAP ({int(MIN_GAP)}s): {len(deduped)}"
    )
    return deduped


def build_filter_complex(layout: str) -> Tuple[str, str]:
    if layout == "crop":
        print("Layout: crop")
        return (
            "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,setsar=1[vout]",
            "[vout]",
        )
    print("Layout: blur_stack [Recommended]")
    return (
        "[0:v]split=2[bg][fg];"
        "[bg]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,boxblur=24:12,setsar=1[bg_blur];"
        "[fg]scale=1080:-2:force_original_aspect_ratio=decrease,setsar=1[fg_fit];"
        "[bg_blur][fg_fit]overlay=(W-w)/2:(H-h)/2[vout]",
        "[vout]",
    )


def render_clips(
    ffmpeg_path: str,
    input_path: Path,
    moments: List[float],
    duration: float,
    use_nvenc: bool,
) -> None:
    out_dir = input_path.parent / "clips"
    out_dir.mkdir(parents=True, exist_ok=True)
    filter_complex, map_label = build_filter_complex(LAYOUT)

    for idx, moment in enumerate(moments, start=1):
        start_sec = max(0.0, moment - PRE_ROLL_SEC)
        clip_len = PRE_ROLL_SEC + POST_ROLL_SEC
        if duration > 0 and start_sec + clip_len > duration:
            clip_len = max(1.0, duration - start_sec)

        out_file = out_dir / f"{input_path.stem}_clip_{idx:02d}.mp4"
        print(f"Rendering clip {idx}/{len(moments)} -> {out_file.name}")

        encoder_args = (
            ["-c:v", "h264_nvenc", "-gpu", NVENC_GPU_INDEX, "-preset", "p4", "-cq", "23"]
            if use_nvenc
            else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22"]
        )

        cmd = [
            ffmpeg_path,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{start_sec:.2f}",
            "-t",
            f"{clip_len:.2f}",
            "-i",
            str(input_path),
            "-filter_complex",
            filter_complex,
            "-map",
            map_label,
            "-map",
            "0:a?",
            *encoder_args,
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            str(out_file),
        ]
        subprocess.run(cmd, check=True)


def prompt_video_path() -> Path:
    if len(sys.argv) > 1:
        raw = " ".join(sys.argv[1:])
    else:
        raw = input("Drag and drop your video file here: ")
    cleaned = raw.strip().strip('"').strip("'")
    path = Path(cleaned)
    if not path.is_file():
        raise FileNotFoundError(f"Video file not found: {path}")
    return path


def main() -> None:
    start_wall = time.time()
    ffmpeg_path = find_ffmpeg()
    print(f"Using FFmpeg: {ffmpeg_path}")

    use_nvenc, nvenc_reason = select_encoder(ffmpeg_path)
    if use_nvenc:
        print("Encoder: NVIDIA NVENC (h264_nvenc) [Recommended]")
    else:
        print(f"Fallback (CPU libx264 veryfast): {nvenc_reason}")

    tess_path, tess_reason = configure_tesseract()
    tesseract_ready = tess_path is not None

    input_path = prompt_video_path()
    duration = get_video_duration(ffmpeg_path, input_path)
    width, height = get_video_dimensions(ffmpeg_path, input_path)

    audio_hits: List[float] = []
    visual_hits: List[float] = []

    if DETECT_MODE in ("both", "audio"):
        audio_hits = find_audio_spikes(ffmpeg_path, input_path, start_wall)

    if DETECT_MODE in ("both", "visual"):
        visual_hits = find_kill_moments_visual(
            ffmpeg_path,
            input_path,
            duration,
            width,
            height,
            start_wall,
            tesseract_ready,
            tess_reason,
        )

    moments = match_and_dedupe(audio_hits, visual_hits, start_wall)
    if not moments:
        print("No kill moments detected.")
        return

    render_clips(ffmpeg_path, input_path, moments, duration, use_nvenc)
    print(f"Done! Saved {len(moments)} clip(s) to {input_path.parent / 'clips'}")


if __name__ == "__main__":
    main()
