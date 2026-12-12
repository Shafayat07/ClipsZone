"""Paths and runtime settings (override with environment variables)."""
from __future__ import annotations

import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA_DIR = pathlib.Path(os.environ.get("CLIPSZONE_DATA", ROOT / "data"))
JOBS_DIR = DATA_DIR / "jobs"
ASSETS_DIR = ROOT / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"
SFX_DIR = ASSETS_DIR / "sfx"
# Your own sound effects (vine boom, bruh, rewind...): sfx/boom.mp3, sfx/whoosh.wav, sfx/rewind.mp3,
# sfx/pop.wav replace the built-in synthesised ones.
USER_SFX_DIR = pathlib.Path(os.environ.get("CLIPSZONE_SFX", ROOT / "sfx"))
MUSIC_DIR = pathlib.Path(os.environ.get("CLIPSZONE_MUSIC", ROOT / "music"))
WEB_DIR = ROOT / "web"
STYLE_PROFILE = ROOT / "research" / "style_profile.json"
PROFILES_DIR = pathlib.Path(os.environ.get("CLIPSZONE_PROFILES", ROOT / "profiles"))
# Face detector for reframing: "yunet" (OpenCV DNN, finds side/down-looking and small faces)
# or "haar" (older, faster, misses a lot). Falls back to haar if the model file is missing.
FACE_DETECTOR = os.environ.get("CLIPSZONE_FACE_DETECTOR", "yunet")
YUNET_MODEL = ASSETS_DIR / "models" / "face_detection_yunet_2023mar.onnx"
# Beat edits match tail close-ups to the main character with SFace (10 MB, fetched once).
FACE_MATCH_DOWNLOAD = os.environ.get("CLIPSZONE_FACE_MATCH_DOWNLOAD", "1") != "0"

# Speech-to-text (faster-whisper). "small" is a good speed/quality balance on CPU;
# use "medium"/"large-v3" on a GPU. Set to "off" to disable.
WHISPER_MODEL = os.environ.get("CLIPSZONE_WHISPER_MODEL", "small")
WHISPER_DEVICE = os.environ.get("CLIPSZONE_WHISPER_DEVICE", "auto")
# Cheaper model used to screen candidate moments; WHISPER_MODEL only re-transcribes the
# clips that are actually rendered (for accurate captions). Set it equal to WHISPER_MODEL
# (or empty) to use one model for everything.
WHISPER_SCREEN_MODEL = os.environ.get("CLIPSZONE_WHISPER_SCREEN_MODEL", "base") or WHISPER_MODEL
# Transcripts are cached per video here, so re-runs and resumed jobs don't re-transcribe.
CACHE_DIR = pathlib.Path(os.environ.get("CLIPSZONE_CACHE", DATA_DIR / "cache"))

# Who judges the candidate moments and writes hooks/titles:
#   local  - built-in rules, free, offline (always available)
#   ollama - free local AI through Ollama, if it is running (no API, no tokens)
#   claude - Claude API (paid per use; only used when you choose it)
#   auto   - ollama if it is running, otherwise local. Never the paid API.
JUDGE = os.environ.get("CLIPSZONE_JUDGE", "auto")
OLLAMA_URL = os.environ.get("CLIPSZONE_OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.environ.get("CLIPSZONE_OLLAMA_MODEL", "qwen2.5:7b")
CLAUDE_MODEL = os.environ.get("CLIPSZONE_CLAUDE_MODEL", "claude-opus-5-5")
USE_LLM = os.environ.get("CLIPSZONE_USE_LLM", "auto")  # used by the claude judge only

# yt-dlp cookies (e.g. CLIPSZONE_COOKIES_FROM_BROWSER=chrome) for age/bot-gated videos
COOKIES_FROM_BROWSER = os.environ.get("CLIPSZONE_COOKIES_FROM_BROWSER", "")
COOKIES_FILE = os.environ.get("CLIPSZONE_COOKIES_FILE", "")
# yt-dlp: retry transient failures ("confirm you're not a bot", 429, timeouts) this many
# times in total, waiting YT_RETRY_WAIT, 2x, 4x... seconds (plus jitter) in between.
YT_RETRIES = int(os.environ.get("CLIPSZONE_YT_RETRIES", "3"))
YT_RETRY_WAIT = float(os.environ.get("CLIPSZONE_YT_RETRY_WAIT", "6"))

# Output
OUT_W, OUT_H, OUT_FPS = 1080, 1920, 30
MAX_SOURCE_HEIGHT = int(os.environ.get("CLIPSZONE_MAX_HEIGHT", "1080"))

for d in (JOBS_DIR, SFX_DIR):
    d.mkdir(parents=True, exist_ok=True)

# Use ClipsZone's own generated, copyright-free music when a mood folder has no tracks.
GENERATE_MUSIC = os.environ.get("CLIPSZONE_GENERATE_MUSIC", "1").lower() not in ("0", "off", "false", "no")
