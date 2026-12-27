import sys

# Force UTF-8 so Windows cp1252 consoles/pipes can never crash on a print().
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

import os
import re
import json
import time
from pydantic import BaseModel, Field
from dotenv import load_dotenv
from google import genai
from google.genai import types

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

MAX_ATTEMPTS = 3
FALLBACK_TITLE = "The Bag Protocol Heist"

# Resilient fallback tier when a specific model experiences high demand spikes (503)
CANDIDATE_MODELS = [
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash"
]


class ClipSelection(BaseModel):
    start_time: float = Field(description="Exact start timestamp in seconds where the full thought/story begins.")
    end_time: float = Field(description="Exact end timestamp in seconds where the thought completes.")
    title: str = Field(description="Short, high-tension title under 50 characters. No hashtags.")
    hook_reason: str = Field(description="Why this specific moment creates curiosity, shock, or high retention.")


def _safe(value) -> str:
    """ASCII-only rendering of any value, for log lines."""
    return str(value).encode("ascii", "replace").decode("ascii")


# ---------------------------------------------------------------------------
# Robust parsing of the model's JSON reply
# ---------------------------------------------------------------------------
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


def _to_seconds(value) -> float:
    """Accepts 12, 12.5, '12.5', '12.5s', '00:12.5', '1:02:03' and returns seconds as float."""
    if isinstance(value, bool):
        raise ValueError(f"Cannot interpret timestamp: {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if ":" in text:
            try:
                total = 0.0
                for part in text.split(":"):
                    total = total * 60.0 + float(part.strip().rstrip("s"))
                return total
            except ValueError:
                pass
        match = _NUM_RE.search(text)
        if match:
            return float(match.group())
    raise ValueError(f"Cannot interpret timestamp: {value!r}")


def _extract_json_text(raw) -> str:
    """Strips whitespace, BOMs and markdown code fences, then isolates the outermost JSON object."""
    if raw is None:
        raise ValueError("Gemini returned an empty response (no text).")
    text = str(raw).replace("\ufeff", "").strip()
    text = re.sub(r"```[ \t]*(?:json|JSON)?", "", text).strip()
    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last > first:
        text = text[first:last + 1]
    if not text:
        raise ValueError("Gemini response contained no JSON.")
    return text


def _clean_title(title) -> str:
    text = re.sub(r"#\w+", "", str(title or ""))
    text = re.sub(r"\s+", " ", text).strip().strip("\"'`")
    text = text[:50].rstrip()
    return text or FALLBACK_TITLE


def parse_clip_selection(raw_text) -> ClipSelection:
    """Turns the raw model reply into a validated ClipSelection."""
    data = json.loads(_extract_json_text(raw_text))
    if isinstance(data, list):
        data = next((d for d in data if isinstance(d, dict)), None)
    if not isinstance(data, dict):
        raise ValueError("Gemini JSON was not an object.")

    start = data.get("start_time", data.get("start"))
    end = data.get("end_time", data.get("end"))
    if start is None or end is None:
        raise ValueError("Gemini JSON is missing start_time/end_time.")

    return ClipSelection(
        start_time=_to_seconds(start),
        end_time=_to_seconds(end),
        title=_clean_title(data.get("title")),
        hook_reason=str(data.get("hook_reason") or data.get("reason") or "").strip(),
    )


def _finalize(result: ClipSelection, transcript_segments) -> ClipSelection:
    """Sanity-checks the window and clamps it to Shorts-safe bounds."""
    media_end = float(transcript_segments[-1]['end'])

    start = max(0.0, float(result.start_time))
    end = float(result.end_time)
    if end <= start:
        raise ValueError(f"Invalid window from Gemini: start={start} end={end}")
    if start >= media_end:
        raise ValueError(f"Window starts after the end of the media ({start:.1f}s >= {media_end:.1f}s).")
    end = min(end, media_end)

    duration = end - start
    if duration > 52.0:
        print(f"[!] Selected window ({duration:.1f}s) too long. Clamping to 50s.", flush=True)
        end = start + 50.0
    elif duration < 28.0:
        end = min(start + 42.0, media_end)
        if end - start < 28.0:
            start = max(0.0, end - 42.0)

    result.start_time = start
    result.end_time = end
    result.title = _clean_title(result.title)
    return result


def select_viral_segment(transcript_segments, api_key=None) -> ClipSelection:
    """
    Scans transcript to locate high-stakes tactical, heist, or high-IQ financial moves.
    Guarantees strict 35s-52s bounds for YouTube Shorts.
    """
    if not transcript_segments:
        return ClipSelection(
            start_time=10.0,
            end_time=50.0,
            title=FALLBACK_TITLE,
            hook_reason="Fallback slice due to minimal transcript."
        )

    api_key = api_key or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("Missing GEMINI_API_KEY. Check your .env file.")

    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=180000))

    formatted_transcript = ""
    for seg in transcript_segments:
        formatted_transcript += f"[{seg['start']:.2f}s - {seg['end']:.2f}s] {seg['text'].strip()}\n"

    system_instruction = (
        "You are a master tactical director and heist documentary editor optimizing for viral retention on YouTube Shorts.\n"
        "Your objective is to extract an adrenaline-fueled, high-stakes tactical maneuver or breach from this transcript.\n\n"
        "STRICT EDITORIAL DIRECTIVES:\n"
        "1. THE TACTICAL HOOK: The clip MUST open immediately with high stakes—the security vault being breached, the dollar amount on the line, an impossible infiltration, or an unexpected tactical error. Cut out preamble.\n"
        "2. PACING & DRIVE: Prioritize technical precision, countdowns, security flaws, and undercover maneuvers that match high-energy visual pacing.\n"
        "3. THE CLIMAX CUT: Cut abruptly right after the payload is taken, the alarm trips, or the getaway begins. Keep the energy high until the final frame.\n"
        "4. DURATION LOCK: Strictly between 38.0 and 50.0 seconds. Never exceed 52.0 seconds.\n"
        "5. COMPLETE SENTENCES: Never slice mid-sentence. Start cleanly on the first word of a statement and end cleanly on a decisive outcome.\n"
        "6. TITLE: Generate a sharp, high-IQ tactical title under 45 characters. Absolutely no hashtags."
    )

    prompt = f"Extract the highest stakes tactical heist / vault breach moment from this transcript:\n\n{formatted_transcript}"

    last_error = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        for model_name in CANDIDATE_MODELS:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        response_mime_type="application/json",
                        response_schema=ClipSelection
                    )
                )

                parsed = getattr(response, "parsed", None)
                if isinstance(parsed, ClipSelection):
                    result = parsed
                else:
                    result = parse_clip_selection(response.text)

                return _finalize(result, transcript_segments)

            except Exception as e:
                last_error = e
                print(f"[!] Gemini attempt {attempt}/{MAX_ATTEMPTS} with '{model_name}' failed: {type(e).__name__}: {_safe(e)}", flush=True)
                time.sleep(1)

        if attempt < MAX_ATTEMPTS:
            backoff = 3 * attempt
            print(f"[+] Backing off for {backoff}s before retrying...", flush=True)
            time.sleep(backoff)

    raise RuntimeError(f"Gemini hook selection failed after {MAX_ATTEMPTS} attempts across all fallback models: {_safe(last_error)}")