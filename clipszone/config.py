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
MUSIC_DIR = pathlib.Path(os.environ.get("CLIPSZONE_MUSIC", ROOT / "music"))
WEB_DIR = ROOT / "web"
STYLE_PROFILE = ROOT / "research" / "style_profile.json"

# Speech-to-text (faster-whisper). "small" is a good speed/quality balance on CPU;
# use "medium"/"large-v3" on a GPU. Set to "off" to disable.
WHISPER_MODEL = os.environ.get("CLIPSZONE_WHISPER_MODEL", "small")
WHISPER_DEVICE = os.environ.get("CLIPSZONE_WHISPER_DEVICE", "auto")

# Optional AI re-ranking + titles with Claude (needs ANTHROPIC_API_KEY or `ant auth login`).
CLAUDE_MODEL = os.environ.get("CLIPSZONE_CLAUDE_MODEL", "claude-opus-5-5")
USE_LLM = os.environ.get("CLIPSZONE_USE_LLM", "auto")  # auto | on | off

# yt-dlp cookies (e.g. CLIPSZONE_COOKIES_FROM_BROWSER=chrome) for age/bot-gated videos
COOKIES_FROM_BROWSER = os.environ.get("CLIPSZONE_COOKIES_FROM_BROWSER", "")
COOKIES_FILE = os.environ.get("CLIPSZONE_COOKIES_FILE", "")

# Output
OUT_W, OUT_H, OUT_FPS = 1080, 1920, 30
MAX_SOURCE_HEIGHT = int(os.environ.get("CLIPSZONE_MAX_HEIGHT", "1080"))

for d in (JOBS_DIR, SFX_DIR):
    d.mkdir(parents=True, exist_ok=True)
