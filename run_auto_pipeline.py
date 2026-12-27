import sys

# Force UTF-8 so Windows cp1252 consoles/pipes can never crash on a print().
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

import os

# Dynamically locate and register CUDA 12 pip packages (cublas64_12.dll & cudnn)
if os.name == "nt":
    import site
    packages_paths = site.getsitepackages()
    for base in packages_paths:
        nvidia_base = os.path.join(base, "nvidia")
        if os.path.exists(nvidia_base):
            for sub in os.listdir(nvidia_base):
                bin_dir = os.path.join(nvidia_base, sub, "bin")
                if os.path.isdir(bin_dir):
                    try:
                        os.add_dll_directory(bin_dir)
                    except Exception:
                        pass
                    if bin_dir not in os.environ.get("PATH", ""):
                        os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")

os.environ.setdefault("PYTHONUTF8", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")

import glob
import queue
import random
import shutil
import subprocess
import threading
import time
import traceback
from collections import deque

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))
ASSETS_DIR = os.getenv("CLIPPER_ASSETS_DIR", os.path.join(BASE_DIR, "assets"))

from faster_whisper import WhisperModel
from subtitles import generate_kinetic_ass
from hook_picker import select_viral_segment
from discovery import get_daily_viral_video
from uploader import upload_short, CLIENT_SECRET_PATH, TOKEN_PATH
from narrator import generate_cold_open_hook, generate_voiceover

TEMP_PATTERNS = [
    "temp_source*",
    "render_*.mp4",
    "final_short.mp4",
    "current_subtitles.ass",
    "intro_narration.mp3"
]

DOWNLOAD_TIMEOUT_SEC = 45 * 60
AUDIO_TIMEOUT_SEC = 15 * 60
RENDER_TIMEOUT_SEC = 30 * 60


def ascii_safe(value) -> str:
    """Replaces anything non-ASCII with '?' so log lines survive any Windows codepage."""
    return str(value).encode("ascii", "replace").decode("ascii")


def log(message) -> None:
    print(message, flush=True)


def cleanup_temp_files(reason="", keep_renders=False) -> None:
    """Deletes stale temp media/subtitle/render files from this folder."""
    removed = 0
    patterns = ["temp_source*", "current_subtitles.ass", "intro_narration.mp3"] if keep_renders else TEMP_PATTERNS
    for pattern in patterns:
        for path in glob.glob(os.path.join(glob.escape(BASE_DIR), pattern)):
            if not os.path.isfile(path):
                continue
            for attempt in range(4):
                try:
                    os.remove(path)
                    removed += 1
                    break
                except FileNotFoundError:
                    break
                except OSError as e:
                    if attempt == 3:
                        log(f"[!] Could not delete {ascii_safe(os.path.basename(path))}: {ascii_safe(e)}")
                    else:
                        time.sleep(0.5)
    label = f" ({reason})" if reason else ""
    log(f"[+] Temp cleanup{label}: removed {removed} file(s).")


def preflight_checks() -> None:
    """Fail fast, before downloading gigabytes, if something obvious is missing."""
    problems = []
    for tool in ("yt-dlp", "ffmpeg"):
        if shutil.which(tool) is None:
            problems.append(f"'{tool}' was not found on PATH.")
    if not os.getenv("YOUTUBE_API_KEY"):
        problems.append("YOUTUBE_API_KEY is missing from .env")
    if not os.getenv("GEMINI_API_KEY"):
        problems.append("GEMINI_API_KEY is missing from .env")
    if not os.path.exists(TOKEN_PATH) and not os.path.exists(CLIENT_SECRET_PATH):
        problems.append(f"Neither token.json nor client_secret.json found in {ascii_safe(BASE_DIR)}")
    if problems:
        for p in problems:
            log(f"[!] Preflight: {p}")
        raise RuntimeError("Preflight checks failed.")
    log("[+] Preflight checks passed.")


def _kill_process_tree(proc) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _is_progress_line(text: str) -> bool:
    return (
        (text.startswith("[download]") and "%" in text)
        or text.startswith("frame=")
        or ("time=" in text and "speed=" in text)
    )


def run_cmd(cmd, label, timeout_sec, heartbeat_sec=30, progress_every_sec=5):
    log(f"[+] {label}...")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    popen_kwargs = {}
    if os.name == "nt":
        popen_kwargs["creationflags"] = 0x08000000

    proc = subprocess.Popen(
        cmd,
        cwd=BASE_DIR,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        **popen_kwargs
    )

    lines = queue.Queue()

    def _reader():
        try:
            for raw in proc.stdout:
                lines.put(raw)
        except Exception:
            pass
        finally:
            lines.put(None)

    threading.Thread(target=_reader, daemon=True).start()

    started = time.time()
    last_printed = started
    last_progress = 0.0
    tail = deque(maxlen=20)

    while True:
        now = time.time()
        if now - started > timeout_sec:
            _kill_process_tree(proc)
            raise RuntimeError(f"{label} timed out after {int(now - started)}s and was killed.")

        try:
            raw = lines.get(timeout=1.0)
        except queue.Empty:
            now = time.time()
            if now - last_printed >= heartbeat_sec:
                log(f"[+] {label} still running ({int(now - started)}s elapsed)...")
                last_printed = now
            continue

        if raw is None:
            break

        text = ascii_safe(raw).strip()
        if not text:
            continue
        tail.append(text)

        now = time.time()
        if _is_progress_line(text):
            if now - last_progress < progress_every_sec:
                continue
            last_progress = now
        log(f"    {text[:300]}")
        last_printed = now

    return_code = proc.wait()
    if return_code != 0:
        log(f"[!] {label} failed (exit code {return_code}). Last output:")
        for t in tail:
            log(f"    {t[:300]}")
        raise RuntimeError(f"{label} failed with exit code {return_code}.")


def download_video(url, output_prefix="temp_source"):
    video_out = os.path.join(BASE_DIR, f"{output_prefix}.mp4")
    audio_out = os.path.join(BASE_DIR, f"{output_prefix}.wav")

    cmd_video = [
        "yt-dlp",
        "-f", "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
        "--merge-output-format", "mp4",
        "--no-playlist",
        "--newline",
        "--retries", "5",
        "--socket-timeout", "30",
        "-o", video_out,
        "--force-overwrites",
        url
    ]
    run_cmd(cmd_video, f"Downloading high-res source for {ascii_safe(url)}", DOWNLOAD_TIMEOUT_SEC)
    if not os.path.exists(video_out):
        raise RuntimeError(f"Download finished but {os.path.basename(video_out)} was not created.")

    cmd_audio = [
        "ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-i", video_out,
        "-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1",
        audio_out
    ]
    run_cmd(cmd_audio, "Extracting clean 16kHz WAV for Whisper", AUDIO_TIMEOUT_SEC)
    if not os.path.exists(audio_out):
        raise RuntimeError(f"Audio extraction finished but {os.path.basename(audio_out)} was not created.")
    return video_out, audio_out


def _transcribe_on(audio_path, device, compute_type):
    model = WhisperModel("small.en", device=device, compute_type=compute_type)
    segments, _ = model.transcribe(audio_path, word_timestamps=True)

    all_words = []
    full_transcript = []
    for seg in segments:
        full_transcript.append({
            "start": seg.start,
            "end": seg.end,
            "text": seg.text
        })
        for w in (seg.words or []):
            all_words.append({
                "word": w.word,
                "start": w.start,
                "end": w.end
            })
    return full_transcript, all_words


def transcribe_media(audio_path):
    log("[+] Transcribing dialogue with faster-whisper (CUDA)...")
    for compute in ("float32", "int8_float32"):
        try:
            return _transcribe_on(audio_path, "cuda", compute)
        except Exception as e:
            log(f"[!] CUDA {compute} failed ({type(e).__name__}: {ascii_safe(e)[:150]})")

    log("[!] CUDA fallback: Using CPU int8...")
    return _transcribe_on(audio_path, "cpu", "int8")


def render_short(input_video, start_time, end_time, ass_path, intro_voice_path=None, output_mp4="final_short.mp4"):
    duration = min(end_time - start_time, 52.0)
    if duration <= 0:
        raise RuntimeError(f"Invalid clip window: {start_time} -> {end_time}")
    log(f"[+] Rendering HD 1080x1920 Short ({start_time:.2f}s -> {start_time + duration:.2f}s | Duration: {duration:.1f}s)...")

    ass_name = os.path.basename(ass_path)
    music_track = os.path.join(ASSETS_DIR, "music", "acc2_phonk.mp3")
    has_music = os.path.exists(music_track)
    has_voice = intro_voice_path and os.path.exists(intro_voice_path)

    cmd = [
        "ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "warning", "-stats",
        "-ss", str(start_time),
        "-t", str(duration),
        "-i", input_video
    ]

    extra_inputs = 1
    music_idx = None
    voice_idx = None

    if has_music:
        cmd.extend(["-stream_loop", "-1", "-i", music_track])
        music_idx = extra_inputs
        extra_inputs += 1

    if has_voice:
        cmd.extend(["-i", intro_voice_path])
        voice_idx = extra_inputs
        extra_inputs += 1

    # Base dark stage canvas explicitly clamped to duration
    v_base = (
        f"color=c=0x0a0b0e:s=1080x1920:d={duration}[stage];"
        f"[0:v]scale=1080:1280:force_original_aspect_ratio=increase,crop=1080:1280,eq=contrast=1.06:saturation=1.06[main_v];"
        f"[stage][main_v]overlay=0:100[staged];"
        f"[staged]drawbox=x=0:y=0:w=1080:h=100:color=0x050608@1:t=fill,"
        f"drawbox=x=0:y=96:w=1080:h=4:color=0xd4af37@1:t=fill,"
        f"drawbox=x=0:y=1376:w=1080:h=4:color=0xd4af37@0.6:t=fill[framed];"
        f"[framed]ass='{ass_name}',trim=duration={duration},setpts=PTS-STARTPTS[v]"
    )

    # Dynamic Audio: 3-Second Cold Open -> Raw Dialogue Restored -> Phonk Bed
    if has_voice and music_idx:
        # Original clip audio stays at 20% for first 3.2s, then jumps to 100% for the rest of the clip
        a_base = (
            f";[0:a]atempo=1.03,volume='if(lt(t,3.2),0.20,1.0)':eval=frame[dialogue];"
            f"[{voice_idx}:a]volume=1.5,atrim=duration=3.5,asetpts=PTS-STARTPTS[narrator];"
            f"[{music_idx}:a]volume=0.065[phonk];"
            f"[dialogue][narrator]amix=inputs=2:duration=first:dropout_transition=1[vocal_mix];"
            f"[vocal_mix][phonk]amix=inputs=2:duration=first:dropout_transition=2,atrim=duration={duration},asetpts=PTS-STARTPTS[a]"
        )
    elif music_idx:
        a_base = (
            f";[0:a]atempo=1.03[dialogue];"
            f"[{music_idx}:a]volume=0.07[phonk];"
            f"[dialogue][phonk]amix=inputs=2:duration=first:dropout_transition=2,atrim=duration={duration},asetpts=PTS-STARTPTS[a]"
        )
    else:
        a_base = f";[0:a]atempo=1.03,atrim=duration={duration},asetpts=PTS-STARTPTS[a]"

    filter_complex = f"{v_base}{a_base}"

    cmd.extend([
        "-filter_complex", filter_complex,
        "-map", "[v]",
        "-map", "[a]",
        "-t", str(duration),
        "-c:v", "libx264",
        "-preset", "slow",
        "-crf", "17",
        "-pix_fmt", "yuv420p",
        "-b:v", "9M",
        "-maxrate", "14M",
        "-bufsize", "18M",
        "-c:a", "aac",
        "-b:a", "192k",
        output_mp4
    ])

    run_cmd(cmd, "Encoding Short with ffmpeg", RENDER_TIMEOUT_SEC)
    if not os.path.exists(output_mp4):
        raise RuntimeError("ffmpeg finished but the rendered clip was not created.")
    log(f"[+] HD Render complete: {ascii_safe(os.path.basename(output_mp4))}")


def generate_short_preview(source_url_override=None):
    """Renders the Short and keeps it for preview. Returns (video_path, title)."""
    cleanup_temp_files("before run")
    preflight_checks()

    video_file = None
    audio_file = None
    source_url = None

    if source_url_override:
        source_url = source_url_override
        log(f"[+] On-demand clipping target locked: {source_url}")
        video_file, audio_file = download_video(source_url)
    else:
        for attempt in range(1, 4):
            try:
                source_url = get_daily_viral_video(region_code="US")
                log(f"[+] Attempt {attempt}: Downloading {source_url}...")
                video_file, audio_file = download_video(source_url)
                break
            except Exception as e:
                log(f"[!] Video candidate failed to download ({ascii_safe(e)[:100]}). Trying next candidate...")
                cleanup_temp_files("failed download attempt")
                time.sleep(2)

    if not video_file or not os.path.exists(video_file):
        raise RuntimeError("Failed to acquire a downloadable video candidate after 3 attempts.")

    transcript, words = transcribe_media(audio_file)

    log("[+] Selecting peak retention hook via Gemini...")
    clip_choice = select_viral_segment(transcript)
    clip_start = clip_choice.start_time
    clip_end = clip_choice.end_time
    log(f"[+] Target segment: '{ascii_safe(clip_choice.title)}' ({clip_start:.1f}s to {clip_end:.1f}s)")

    # Generate 3-Second AI Cold Open Hook
    intro_voice_path = os.path.join(BASE_DIR, "intro_narration.mp3")
    try:
        from narrator import generate_cold_open_hook, generate_voiceover
        log("[+] Synthesizing 3-second cold open briefing...")
        full_clip_text = " ".join([w['word'] for w in words if clip_start <= w['start'] < clip_end])
        hook_sentence = generate_cold_open_hook(clip_choice.title, full_clip_text)
        log(f"[+] Cold Open Hook: '{ascii_safe(hook_sentence)}'")
        generate_voiceover(hook_sentence, intro_voice_path)
    except Exception as e:
        log(f"[!] Voiceover skip: {ascii_safe(e)[:100]}")
        intro_voice_path = None

    clip_words = []
    for w in words:
        if clip_start <= w['start'] < clip_end:
            clip_words.append({
                "word": w['word'],
                "start": max(0.0, w['start'] - clip_start),
                "end": min(clip_end - clip_start, w['end'] - clip_start)
            })

    ass_file = os.path.join(BASE_DIR, "current_subtitles.ass")
    generate_kinetic_ass(clip_words, ass_file)

    final_render_name = os.path.join(BASE_DIR, f"render_{int(clip_start)}_{int(clip_end)}.mp4")
    render_short(video_file, clip_start, clip_end, ass_file, intro_voice_path, final_render_name)

    cleanup_temp_files("intermediate cleanup", keep_renders=True)
    return final_render_name, clip_choice.title


def publish_rendered_short(video_path: str, title: str):
    """Uploads the previously rendered Short file and cleans up afterwards."""
    try:
        log(f"[+] Uploading Short: '{ascii_safe(title)}'...")
        upload_short(video_path, title=title)
        log("[+] Pipeline execution finished cleanly.")
    finally:
        cleanup_temp_files("after upload")


def run_daily_job():
    """Runs end-to-end: renders and uploads immediately."""
    cleanup_temp_files("before run")
    try:
        video_path, title = generate_short_preview()
        publish_rendered_short(video_path, title)
    finally:
        cleanup_temp_files("after run")


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "--preview-only":
            url_target = sys.argv[2] if len(sys.argv) > 2 else None
            rendered_file, title = generate_short_preview(source_url_override=url_target)
            log(f"[+] PREVIEW_READY: {rendered_file} | TITLE: {title}")
        elif len(sys.argv) > 3 and sys.argv[1] == "--publish":
            publish_rendered_short(sys.argv[2], sys.argv[3])
        else:
            run_daily_job()
    except KeyboardInterrupt:
        log("[!] Interrupted by user.")
        sys.exit(130)
    except Exception as e:
        log(f"[!] Pipeline failed: {type(e).__name__}: {ascii_safe(e)}")
        traceback.print_exc(file=sys.stdout)
        sys.stdout.flush()
        sys.exit(1)
    sys.exit(0)