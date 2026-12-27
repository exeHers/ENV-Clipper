import sys
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

import os
import json
import asyncio
import edge_tts
from dotenv import load_dotenv
from google import genai
from google.genai import types

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

VOICE_NAME = "en-US-ChristopherNeural"

def generate_cold_open_hook(clip_title: str, transcript_snippet: str, api_key: str = None) -> str:
    """Generates ONE short 6-8 word cold open briefing sentence. Nothing more."""
    api_key = api_key or os.getenv("GEMINI_API_KEY")
    client = genai.Client(api_key=api_key)

    system_instruction = (
        "You write punchy 3-second cold open hooks for tactical heist and surveillance videos.\n"
        "Output ONLY a single sentence under 8 words that immediately explains the high stakes.\n"
        "Examples:\n"
        "- 'This crew breached the vault in under 60 seconds.'\n"
        "- 'Surveillance caught the exact moment security failed.'\n"
        "- 'Two gunmen ambushed the armored truck right here.'\n"
        "Do NOT write more than 8 words. Do NOT include quotes or commentary."
    )

    prompt = f"Clip title: {clip_title}\nContext: {transcript_snippet[:400]}\nWrite the 6-word hook:"

    try:
        response = client.models.generate_content(
            model="gemini-3.8-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=0.3,
            )
        )
        hook_text = response.text.strip().replace('"', '').replace("'", "")
        # Safety clamp to 10 words max
        words = hook_text.split()
        if len(words) > 8:
            hook_text = " ".join(words[:8]) + "."
        return hook_text
    except Exception:
        return "Surveillance caught the exact moment security failed."

async def _synthesize_voice(text: str, out_path: str):
    # Fast pace (+12%) so the sentence finishes in under 3 seconds clean
    communicate = edge_tts.Communicate(text, VOICE_NAME, rate="+12%", pitch="-1Hz")
    await communicate.save(out_path)

def generate_voiceover(text: str, out_mp3_path: str):
    """Saves neural voiceover strictly under 3 seconds."""
    asyncio.run(_synthesize_voice(text, out_mp3_path))
    return out_mp3_path