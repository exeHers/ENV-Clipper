import sys

# Force UTF-8 so Windows cp1252 consoles/pipes can never crash on a print().
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

import os
import requests
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 1. Load environment variables (always from this script's own folder)
load_dotenv(os.path.join(BASE_DIR, ".env"))
API_KEY = os.getenv("YOUTUBE_API_KEY")

if not API_KEY:
    print("[!] Error: Could not read YOUTUBE_API_KEY from your .env file!", flush=True)
    print("Make sure your file is named exactly '.env' and is in the same folder as app.py", flush=True)
    sys.exit(1)

# 2. Test channel lookup (Explore With Us channel ID)
TEST_CHANNEL_ID = "UCYwVxWpjeKFWwu8TML-Te9A"

# 3. Correct YouTube Data API v3 endpoint
url = "https://www.googleapis.com/youtube/v3/channels"
params = {
    "part": "snippet,statistics",
    "id": TEST_CHANNEL_ID,
    "key": API_KEY
}

# 4. Execute request
try:
    response = requests.get(url, params=params, timeout=20)
    print(f"Status Code: {response.status_code}", flush=True)

    if response.status_code == 200:
        json_data = response.json()
        if "items" in json_data and len(json_data["items"]) > 0:
            channel_name = json_data["items"][0]["snippet"]["title"]
            subscribers = json_data["items"][0]["statistics"].get("subscriberCount", "Hidden")
            print("[+] Success! Connected to YouTube API.", flush=True)
            print(f"    Target Channel: {channel_name} | Subscribers: {subscribers}", flush=True)
        else:
            print("[!] API responded, but channel ID returned no items.", flush=True)
            sys.exit(1)
    else:
        print(f"[!] YouTube API error: {response.text}", flush=True)
        sys.exit(1)

except Exception as e:
    print(f"[!] An unexpected error occurred: {e}", flush=True)
    sys.exit(1)
