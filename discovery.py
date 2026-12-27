import sys

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

import os
import json
import re
import random
from dotenv import load_dotenv
from googleapiclient.discovery import build

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

HISTORY_FILE = os.path.join(BASE_DIR, "clipped_history.json")

# High-stakes real footage, surveillance, and tactical operations
NICHE_SEARCH_QUERIES = [
    "real bank heist documentary surveillance footage",
    "fbi tactical sting operation caught on tape",
    "audacious jewelry heist vault security breach",
    "covert special forces operation documentary",
    "high stakes armor car robbery breakdown"
]

# Globally accessible, high-stakes tactical, heist, and forensic investigative channels
CURATED_CHANNEL_IDS = [
    "UCtZrS5v9bF9u1Q3F7zG9rYQ",  # Dark5 (Worldwide, Unsolved Breaches, Black Ops)
    "UC0e3QhGSkftEGo9_c1K7d9A",  # Real Crime (Worldwide true crime & heists)
    "UC6107grRI4m032ZKaxNOYRQ"   # Undercover World / Absolute Crime
]


def _safe(value) -> str:
    return str(value).encode("ascii", "replace").decode("ascii")


def load_history():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except (json.JSONDecodeError, OSError):
            return []
    return []


def save_to_history(video_id):
    history = load_history()
    if video_id not in history:
        history.append(video_id)
        tmp_path = HISTORY_FILE + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(history, f, indent=2)
        os.replace(tmp_path, HISTORY_FILE)


def parse_iso_duration(duration_str):
    match = re.match(r'PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?', duration_str or "")
    if not match:
        return 0
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = int(match.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def get_channel_upload_ids(youtube, channel_id):
    try:
        ch_req = youtube.channels().list(part="contentDetails", id=channel_id)
        ch_res = ch_req.execute()
        items = ch_res.get("items", [])
        if not items:
            return []

        uploads_playlist_id = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        pl_req = youtube.playlistItems().list(part="contentDetails", playlistId=uploads_playlist_id, maxResults=15)
        pl_res = pl_req.execute()
        return [item["contentDetails"]["videoId"] for item in pl_res.get("items", [])]
    except Exception as e:
        print(f"[!] Error fetching uploads for channel {channel_id}: {_safe(e)}", flush=True)
        return []


def _pick_candidate(youtube, video_ids, history):
    ids = list(dict.fromkeys(video_ids))[:50]
    if not ids:
        return None

    try:
        details_response = youtube.videos().list(
            part="snippet,contentDetails,statistics",
            id=",".join(ids)
        ).execute()
    except Exception as e:
        print(f"[!] Error fetching video details: {_safe(e)}", flush=True)
        return None

    for item in details_response.get("items", []):
        vid_id = item["id"]
        category_id = item["snippet"].get("categoryId")
        duration_sec = parse_iso_duration(item["contentDetails"].get("duration", ""))

        if vid_id in history or category_id == "10":
            continue
        if duration_sec < 360 or duration_sec > 3600:
            continue

        print(f"[+] Targeted Video Locked: {_safe(item['snippet']['title'])}", flush=True)
        print(f"    Channel: {_safe(item['snippet']['channelTitle'])} | Views: {item['statistics'].get('viewCount')} | Duration: {duration_sec}s", flush=True)
        save_to_history(vid_id)
        return f"https://www.youtube.com/watch?v={vid_id}"

    return None


def get_daily_viral_video(api_key=None, region_code="US"):
    api_key = api_key or os.getenv("YOUTUBE_API_KEY")
    if not api_key:
        raise ValueError("Missing YOUTUBE_API_KEY environment variable. Check your .env file.")

    youtube = build("youtube", "v3", developerKey=api_key, cache_discovery=False)
    history = load_history()

    shuffled_channels = list(CURATED_CHANNEL_IDS)
    random.shuffle(shuffled_channels)

    for ch_id in shuffled_channels:
        print(f"[+] Checking uploads playlist for channel: {ch_id}", flush=True)
        vids = get_channel_upload_ids(youtube, ch_id)
        found = _pick_candidate(youtube, vids, history)
        if found:
            return found

    query = random.choice(NICHE_SEARCH_QUERIES)
    print(f"[+] Fallback: Searching niche query: '{query}'", flush=True)
    search_request = youtube.search().list(
        part="id", q=query, type="video", order="viewCount", regionCode=region_code, maxResults=15
    )
    search_response = search_request.execute()
    video_ids = [item["id"]["videoId"] for item in search_response.get("items", []) if "videoId" in item.get("id", {})]

    if not video_ids:
        raise RuntimeError("No candidate videos returned from YouTube API.")

    found = _pick_candidate(youtube, video_ids, history)
    if found:
        return found

    raise RuntimeError("No unclipped videos matching duration and category criteria found.")


if __name__ == "__main__":
    url = get_daily_viral_video()
    print(f"[+] Successfully retrieved target URL: {url}", flush=True)