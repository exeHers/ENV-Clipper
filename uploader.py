import sys

# Force UTF-8 so Windows cp1252 consoles/pipes can never crash on a print().
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

import os
import time
import random
import httplib2
from dotenv import load_dotenv
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

# Account isolation: credentials ALWAYS live next to this script, never in whatever the
# current working directory happens to be. Each account folder keeps its own token.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CLIENT_SECRET_PATH = os.path.join(BASE_DIR, "client_secret.json")
TOKEN_PATH = os.path.join(BASE_DIR, "token.json")

load_dotenv(os.path.join(BASE_DIR, ".env"))

SCOPES = ['https://www.googleapis.com/auth/youtube.upload']

MAX_UPLOAD_RETRIES = 6
RETRIABLE_STATUS_CODES = (500, 502, 503, 504)


def _safe(value) -> str:
    """ASCII-only rendering of any value, for log lines."""
    return str(value).encode("ascii", "replace").decode("ascii")


def _save_token(creds):
    with open(TOKEN_PATH, 'w', encoding='utf-8') as token:
        token.write(creds.to_json())


def authenticate_youtube():
    creds = None
    if os.path.exists(TOKEN_PATH):
        try:
            creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
        except Exception as e:
            print(f"[!] Could not read token.json ({type(e).__name__}). Re-authenticating.", flush=True)
            creds = None

    if creds and not creds.valid and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            _save_token(creds)
        except Exception as e:
            print(f"[!] Token refresh failed ({type(e).__name__}). Re-authenticating.", flush=True)
            creds = None

    if not creds or not creds.valid:
        if not os.path.exists(CLIENT_SECRET_PATH):
            raise FileNotFoundError(f"Missing client_secret.json. Expected at: {CLIENT_SECRET_PATH}")
        print("[!] No valid token.json - opening browser for Google sign-in. Complete it to continue.", flush=True)
        flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET_PATH, SCOPES)
        creds = flow.run_local_server(port=0)
        _save_token(creds)

    return build('youtube', 'v3', credentials=creds, cache_discovery=False)


def _resumable_upload(request):
    """Drives a resumable upload to completion, retrying transient network/server errors."""
    response = None
    retries = 0
    last_percent = -1
    while response is None:
        try:
            status, response = request.next_chunk()
            if status:
                percent = int(status.progress() * 100)
                if percent != last_percent:
                    print(f"    Upload progress: {percent}%", flush=True)
                    last_percent = percent
        except HttpError as e:
            if e.resp.status in RETRIABLE_STATUS_CODES:
                error = f"HTTP {e.resp.status}"
            else:
                raise
            retries += 1
            if retries > MAX_UPLOAD_RETRIES:
                raise RuntimeError(f"Upload failed after {MAX_UPLOAD_RETRIES} retries ({error}).")
            wait = random.random() * (2 ** retries)
            print(f"[!] Transient upload error ({error}); retry {retries}/{MAX_UPLOAD_RETRIES} in {wait:.1f}s", flush=True)
            time.sleep(wait)
        except (httplib2.HttpLib2Error, IOError) as e:
            retries += 1
            if retries > MAX_UPLOAD_RETRIES:
                raise RuntimeError(f"Upload failed after {MAX_UPLOAD_RETRIES} retries ({type(e).__name__}).")
            wait = random.random() * (2 ** retries)
            print(f"[!] Network error ({type(e).__name__}); retry {retries}/{MAX_UPLOAD_RETRIES} in {wait:.1f}s", flush=True)
            time.sleep(wait)
    return response


def upload_short(video_path, title, description=""):
    if not os.path.exists(video_path):
        raise FileNotFoundError(f"Rendered video not found: {video_path}")

    print(f"[+] Uploading {_safe(os.path.basename(video_path))} to YouTube Shorts...", flush=True)
    youtube = authenticate_youtube()

    # Clean title to keep it punchy and trigger the Shorts shelf (YouTube hard limit: 100 chars,
    # no angle brackets). The title is trimmed BEFORE the suffix so '#shorts' is never cut off.
    suffix = " #shorts"
    base_title = title.strip().replace("<", "").replace(">", "") or "Untitled"
    clean_title = base_title[:100 - len(suffix)].rstrip() + suffix

    # Niche-specific metadata to signal the algorithm
    niche_description = (
        f"{title.strip()}\n\n"
        "Mastermind heists, impossible prison breaks, and tactical operations.\n\n"
        f"{description}\n\n"
        "#shorts #heist #escape #prisonbreak #tactical #operation #history"
    )

    body = {
        'snippet': {
            'title': clean_title,
            'description': niche_description,
            'tags': ['shorts', 'heist', 'escape', 'prisonbreak', 'tactical', 'robbery', 'caper', 'history'],
            'categoryId': '24'  # Entertainment
        },
        'status': {
            'privacyStatus': 'public',
            'selfDeclaredMadeForKids': False
        }
    }

    media = MediaFileUpload(video_path, chunksize=8 * 1024 * 1024, resumable=True, mimetype='video/mp4')
    request = youtube.videos().insert(part=','.join(body.keys()), body=body, media_body=media)

    response = _resumable_upload(request)
    video_id = response.get('id') if isinstance(response, dict) else None
    if not video_id:
        raise RuntimeError(f"Upload finished but YouTube returned no video id: {_safe(response)}")

    print(f"[+] Upload Success: https://www.youtube.com/shorts/{video_id}", flush=True)
    return video_id


if __name__ == "__main__":
    # Run `python uploader.py` once inside an account folder to create/refresh that account's token.json.
    authenticate_youtube()
    print(f"[+] Authentication OK. Credentials stored in: {_safe(TOKEN_PATH)}", flush=True)
