"""
ClipForge core pipeline.
Takes a YouTube URL -> downloads audio+video -> transcribes with Whisper
-> scores segments for "highlight-worthiness" -> cuts top N clips,
crops to vertical (9:16), and burns in captions.
"""

import os
import re
import json
import shutil
import subprocess
import whisper
import yt_dlp

# ---------- Config ----------
WORK_DIR = "work"
CLIPS_DIR = "clips"
WHISPER_MODEL_SIZE = "base"   # tiny/base/small - base is a good speed/accuracy tradeoff for a demo
NUM_HIGHLIGHTS = 3
CLIP_MIN_SECONDS = 15
CLIP_MAX_SECONDS = 45

# ---------- FFmpeg path resolution ----------
# Some Windows setups don't pick up PATH changes in already-open terminals
# (or PATH propagation is otherwise flaky). To avoid depending on PATH at all,
# we resolve the ffmpeg binary in this order:
#   1. FFMPEG_PATH environment variable, if set (most explicit / reliable)
#   2. "ffmpeg" found via PATH (shutil.which)
#   3. A hardcoded fallback path (edit FFMPEG_FALLBACK below if needed)
FFMPEG_FALLBACK = (
    r"C:\Users\hp\AppData\Local\Microsoft\WinGet\Packages\\"
    r"Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\\"
    r"ffmpeg-8.1.1-full_build\bin\ffmpeg.exe"
)


def resolve_ffmpeg() -> str:
    env_path = os.environ.get("FFMPEG_PATH")
    if env_path and os.path.isfile(env_path):
        return env_path

    which_path = shutil.which("ffmpeg")
    if which_path:
        return which_path

    if os.path.isfile(FFMPEG_FALLBACK):
        return FFMPEG_FALLBACK

    raise FileNotFoundError(
        "Could not find ffmpeg. Set the FFMPEG_PATH environment variable to "
        "the full path of ffmpeg.exe, or edit FFMPEG_FALLBACK in pipeline.py."
    )


FFMPEG_BIN = resolve_ffmpeg()
print(f"[ClipForge] Using ffmpeg at: {FFMPEG_BIN}")

# Simple "engagement" keyword list - words that tend to signal a quotable / hooky moment.
# This is the lightweight stand-in for the "sentiment + keyword scoring" described in the pitch.
HOOK_WORDS = [
    "amazing", "incredible", "secret", "never", "always", "biggest", "best",
    "worst", "mistake", "huge", "crazy", "shocking", "important", "key",
    "honestly", "literally", "game changer", "wow", "insane", "love", "hate",
    "warning", "problem", "solution", "truth", "actually", "surprising",
    "must", "need to", "stop", "start", "free", "easy", "fast", "proven",
]

os.makedirs(WORK_DIR, exist_ok=True)
os.makedirs(CLIPS_DIR, exist_ok=True)


def sanitize_filename(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name)[:50]


def download_video(youtube_url: str, job_id: str) -> str:
    """Downloads the video (with audio) and returns the local file path."""
    out_path = os.path.join(WORK_DIR, f"{job_id}.mp4")
    ydl_opts = {
        "format": "bestvideo[ext=mp4][height<=1080]+bestaudio[ext=m4a]/mp4",
        "outtmpl": out_path,
        "merge_output_format": "mp4",
        "quiet": True,
        "no_warnings": True,
        # yt-dlp needs ffmpeg to merge separate video+audio streams. It only
        # looks in system PATH by default, so point it at the same binary
        # directory we resolved for our own ffmpeg calls.
        "ffmpeg_location": os.path.dirname(FFMPEG_BIN),
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([youtube_url])
    return out_path


def transcribe(video_path: str, job_id: str) -> dict:
    """Runs Whisper on the video file, returns the transcription result
    (includes word/segment-level timestamps)."""
    print(f"[{job_id}] Loading Whisper model ({WHISPER_MODEL_SIZE})...")
    model = whisper.load_model(WHISPER_MODEL_SIZE)
    print(f"[{job_id}] Transcribing...")
    result = model.transcribe(video_path, word_timestamps=False, verbose=False)

    # Cache transcript to disk for debugging / reuse
    with open(os.path.join(WORK_DIR, f"{job_id}_transcript.json"), "w") as f:
        json.dump(result, f, indent=2)

    return result


def score_segment(text: str) -> float:
    """Very lightweight 'highlight score' - counts hook words + rewards
    medium-length, punchy segments. This stands in for a real sentiment model."""
    text_lower = text.lower()
    score = 0.0
    for word in HOOK_WORDS:
        if word in text_lower:
            score += 1.0
    # Exclamation / question marks often signal energy
    score += text.count("!") * 0.5
    score += text.count("?") * 0.3
    # Mild preference for segments that aren't too short or too long
    word_count = len(text.split())
    if 8 <= word_count <= 40:
        score += 0.5
    return score


def find_highlights(segments: list, num_highlights: int = NUM_HIGHLIGHTS) -> list:
    """Groups Whisper segments into candidate clip windows, scores them,
    and returns the top N non-overlapping windows as (start, end, text, score)."""
    if not segments:
        return []

    total_duration = segments[-1]["end"] - segments[0]["start"]

    # Adapt the minimum clip length to short videos so we don't end up with
    # zero candidates just because the whole video is shorter than CLIP_MIN_SECONDS.
    min_seconds = CLIP_MIN_SECONDS
    if total_duration < CLIP_MIN_SECONDS:
        min_seconds = max(3, total_duration * 0.6)

    candidates = []
    window = []
    window_start = None

    for seg in segments:
        if window_start is None:
            window_start = seg["start"]
        window.append(seg)
        window_duration = seg["end"] - window_start

        if window_duration >= min_seconds:
            text = " ".join(s["text"].strip() for s in window)
            score = score_segment(text)
            candidates.append({
                "start": window_start,
                "end": seg["end"],
                "text": text.strip(),
                "score": score,
            })
            # Slide the window forward (overlap allowed at candidate stage,
            # we de-duplicate by picking non-overlapping winners below)
            window = []
            window_start = None

        if window_duration >= CLIP_MAX_SECONDS:
            window = []
            window_start = None

    # Fallback: if no window ever closed (e.g. a very short or single-segment
    # video), just use the entire transcribed range as one candidate clip.
    if not candidates:
        full_text = " ".join(s["text"].strip() for s in segments)
        candidates.append({
            "start": segments[0]["start"],
            "end": segments[-1]["end"],
            "text": full_text.strip(),
            "score": score_segment(full_text),
        })

    # Sort by score, then greedily select non-overlapping top clips
    candidates.sort(key=lambda c: c["score"], reverse=True)
    chosen = []
    for c in candidates:
        overlaps = any(not (c["end"] <= ch["start"] or c["start"] >= ch["end"]) for ch in chosen)
        if not overlaps:
            chosen.append(c)
        if len(chosen) >= num_highlights:
            break

    chosen.sort(key=lambda c: c["start"])
    return chosen


def write_srt(segments: list, clip_start: float, clip_end: float, srt_path: str):
    """Writes an SRT caption file for the portion of segments inside [clip_start, clip_end],
    with timestamps re-based to the clip's own 0:00 start."""

    def fmt(t):
        h = int(t // 3600)
        m = int((t % 3600) // 60)
        s = int(t % 60)
        ms = int((t - int(t)) * 1000)
        return f"{h:02}:{m:02}:{s:02},{ms:03}"

    lines = []
    idx = 1
    for seg in segments:
        if seg["end"] <= clip_start or seg["start"] >= clip_end:
            continue
        start = max(seg["start"], clip_start) - clip_start
        end = min(seg["end"], clip_end) - clip_start
        if end <= start:
            continue
        lines.append(str(idx))
        lines.append(f"{fmt(start)} --> {fmt(end)}")
        lines.append(seg["text"].strip())
        lines.append("")
        idx += 1

    with open(srt_path, "w") as f:
        f.write("\n".join(lines))


def cut_clip(video_path: str, start: float, end: float, srt_path: str, out_path: str):
    """Uses FFmpeg to cut the segment, crop/pad to vertical 9:16,
    and burn in the SRT captions."""
    duration = end - start

    # FFmpeg's filter syntax treats ":" and "\" specially, which collides with
    # Windows paths like "C:\foo\bar.srt". Escape backslashes and the drive-letter
    # colon so the subtitles filter parses the path correctly on Windows.
    srt_path_abs = os.path.abspath(srt_path)
    srt_filter_path = srt_path_abs.replace("\\", "\\\\").replace(":", "\\:")

    # Crop to vertical: center-crop width to match a 9:16 aspect ratio of the height.
    # crop=ih*9/16:ih -> width = height * 9/16, keep full height, centered horizontally.
    vf = (
        f"crop=ih*9/16:ih,scale=1080:1920,"
        f"subtitles='{srt_filter_path}':force_style='FontName=Arial,FontSize=22,"
        f"PrimaryColour=&HFFFFFF&,OutlineColour=&H000000&,BorderStyle=3,Outline=2'"
    )

    cmd = [
        FFMPEG_BIN, "-y",
        "-ss", str(start),
        "-i", video_path,
        "-t", str(duration),
        "-vf", vf,
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-c:a", "aac", "-b:a", "128k",
        out_path,
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def run_pipeline(youtube_url: str, job_id: str, progress_cb=None) -> list:
    """Full pipeline. progress_cb(stage: str) is called to report status,
    useful for streaming updates to a UI."""

    def report(stage):
        print(f"[{job_id}] {stage}")
        if progress_cb:
            progress_cb(stage)

    report("Downloading video...")
    video_path = download_video(youtube_url, job_id)

    report("Transcribing with Whisper...")
    transcript = transcribe(video_path, job_id)
    segments = transcript["segments"]

    report("Scoring highlights...")
    highlights = find_highlights(segments, NUM_HIGHLIGHTS)

    results = []
    for i, h in enumerate(highlights, start=1):
        report(f"Cutting clip {i}/{len(highlights)}...")
        srt_path = os.path.join(WORK_DIR, f"{job_id}_clip{i}.srt")
        write_srt(segments, h["start"], h["end"], srt_path)

        out_name = f"{job_id}_clip{i}.mp4"
        out_path = os.path.join(CLIPS_DIR, out_name)
        cut_clip(video_path, h["start"], h["end"], srt_path, out_path)

        results.append({
            "clip_number": i,
            "start": round(h["start"], 1),
            "end": round(h["end"], 1),
            "duration": round(h["end"] - h["start"], 1),
            "preview_text": h["text"][:140],
            "score": round(h["score"], 2),
            "file": out_name,
        })

    report("Done!")
    return results
