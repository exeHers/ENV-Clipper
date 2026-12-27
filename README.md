# ENV Clipper

Local-first pipeline that finds a long-form YouTube video, cuts a Shorts-length hook, captions it, and uploads the result.

## Overview

ENV Clipper is a lightweight, local-first automated short-form video clipping pipeline. It is built for operators who want to turn longer documentary-style YouTube videos into vertical Shorts without a cloud editing suite.

The practical problem it solves is the repetitive work of discovery, transcription, hook selection, captioning, render, and upload. The pipeline runs on your machine: it talks to YouTube and Gemini over the network, transcribes with Whisper locally, and writes media only to the working directory.

Only clip, remix, and upload content you have the rights to use. Downloading and republishing third-party videos can violate copyright and platform terms.

## Architecture / Pipeline flow

The entry point is [`run_auto_pipeline.py`](run_auto_pipeline.py). A full daily run follows this path:

```
discovery.py  ->  download (yt-dlp + FFmpeg)
              ->  faster-whisper transcription
              ->  hook_picker.py (Gemini)
              ->  narrator.py (Gemini + Edge TTS cold open)
              ->  subtitles.py (kinetic ASS captions)
              ->  FFmpeg 1080x1920 render
              ->  uploader.py (YouTube Shorts)
```

| File | Role |
| --- | --- |
| [`run_auto_pipeline.py`](run_auto_pipeline.py) | Orchestrates preflight checks, download, transcription, render, cleanup, preview, and publish. |
| [`discovery.py`](discovery.py) | Uses the YouTube Data API to pick an unused long-form candidate from curated channels, then a niche search fallback. Records IDs in local `clipped_history.json`. |
| [`hook_picker.py`](hook_picker.py) | Sends the timestamped transcript to Gemini and returns a validated Shorts window plus title. |
| [`narrator.py`](narrator.py) | Writes a short cold-open line with Gemini and synthesizes it with Edge TTS. |
| [`subtitles.py`](subtitles.py) | Builds kinetic ASS captions with word-level karaoke highlights. |
| [`uploader.py`](uploader.py) | Runs Google OAuth (`client_secret.json` / `token.json`) and uploads the rendered MP4 as a public Short. |
| [`app.py`](app.py) | Optional YouTube Data API connectivity check. |

CLI modes:

```bash
python run_auto_pipeline.py
python run_auto_pipeline.py --preview-only
python run_auto_pipeline.py --preview-only "https://www.youtube.com/watch?v=VIDEO_ID"
python run_auto_pipeline.py --publish path/to/render.mp4 "Clip title"
python uploader.py
python app.py
```

On Windows you can also launch [`scripts/run_clipper.bat`](scripts/run_clipper.bat).

## Key Features

- Curated-channel discovery with duration and category filters, plus a search fallback
- Local faster-whisper transcription with CUDA first, CPU fallback
- Gemini hook selection with model fallbacks and Shorts-safe duration clamping
- Optional 3-second cold-open voiceover
- Kinetic word-highlight captions burned in with FFmpeg
- Vertical 1080x1920 encode, optional background music bed
- Resumable YouTube upload with OAuth tokens stored next to the scripts
- Preview-only and publish-later modes so you can inspect a render before it goes live

## Prerequisites

- Python 3.10 or newer (3.12 recommended)
- [FFmpeg](https://ffmpeg.org/) on `PATH`
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) on `PATH` (also listed in `requirements.txt`)
- A Google Cloud project with **YouTube Data API v3** enabled
- A YouTube Data API key (`YOUTUBE_API_KEY`)
- An OAuth desktop client downloaded as `client_secret.json` (YouTube upload scope)
- A [Gemini API key](https://aistudio.google.com/apikey) (`GEMINI_API_KEY`)
- Optional: NVIDIA GPU + CUDA libraries for faster transcription
- Optional: Impact font (used by the ASS caption style; common on Windows)
- Optional: a background track at `assets/music/acc2_phonk.mp3`

## Quick Start

```bash
git clone https://github.com/exeHers/<repository-name>.git
cd <repository-name>
python -m venv .venv
```

Windows:

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

macOS / Linux:

```bash
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Then:

1. Edit `.env` and set `GEMINI_API_KEY` and `YOUTUBE_API_KEY`.
2. Place your Google OAuth desktop client file at `client_secret.json` in the repository root.
3. Optionally run `python app.py` to confirm the YouTube Data API key works.
4. Optionally run `python uploader.py` once to complete browser sign-in and create `token.json`.
5. Run the pipeline:

```bash
python run_auto_pipeline.py
```

The first upload opens a browser for Google consent if `token.json` is missing.

## Configuration

| Variable | Required | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | Yes | Gemini access for hook selection (`hook_picker.py`) and cold-open copy (`narrator.py`). |
| `YOUTUBE_API_KEY` | Yes | YouTube Data API v3 key for candidate discovery (`discovery.py`) and the `app.py` connectivity check. |
| `CLIPPER_ASSETS_DIR` | No | Directory that holds optional music. Defaults to `./assets`. The renderer looks for `music/acc2_phonk.mp3` under this path. |

OAuth files are **not** environment variables:

| File | Purpose |
| --- | --- |
| `client_secret.json` | Desktop OAuth client downloaded from Google Cloud Console. Keep it local. |
| `token.json` | Created after the first successful sign-in. Keep it local. |
| `clipped_history.json` | Local list of already-clipped video IDs. Created at runtime. |

These files, `.env`, rendered media, and Python cache directories are gitignored.

## Contributing

Issues and pull requests are welcome. Please:

1. Keep secrets, tokens, personal media, and machine-specific paths out of commits.
2. Describe the change and how you tested it.
3. Match the existing script-style layout unless a larger refactor is discussed first.

By contributing, you agree that your contributions are licensed under the MIT License.

## License

This project is released under the [MIT License](LICENSE). Copyright (c) 2026 Donovan Nel.
