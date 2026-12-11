"""Optional free local AI judge through Ollama (https://ollama.com), no API key or tokens.

Install Ollama, then e.g.  `ollama pull qwen2.5:7b`  (about 5 GB, runs on most PCs; faster
with a GPU). ClipsZone uses it automatically when it is running.
"""
from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request

from . import config
from .llm import SCHEMA, SYSTEM, apply_result, build_prompt
from .scoring import Candidate

log = logging.getLogger(__name__)


def _url(path: str) -> str:
    return config.OLLAMA_URL.rstrip("/") + path


def available() -> bool:
    try:
        with urllib.request.urlopen(_url("/api/tags"), timeout=1.5) as r:
            models = [m.get("name", "") for m in json.loads(r.read()).get("models", [])]
    except (urllib.error.URLError, OSError, ValueError):
        return False
    want = config.OLLAMA_MODEL.split(":")[0]
    return any(m.split(":")[0] == want for m in models)


def rerank(cands: list[Candidate], words: list[dict], video_title: str, channel: str,
           style_name: str, min_len: float) -> list[Candidate]:
    if not cands or not words:
        return cands
    body = {
        "model": config.OLLAMA_MODEL,
        "stream": False,
        "format": SCHEMA,
        "options": {"temperature": 0.3, "num_ctx": 16384},
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": build_prompt(cands, words, video_title, channel,
                                                              style_name, min_len)}],
    }
    req = urllib.request.Request(_url("/api/chat"), data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            content = json.loads(r.read())["message"]["content"]
        data = json.loads(content)
    except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
        log.warning("Ollama judge failed (%s) - keeping local ranking", e)
        return cands
    return apply_result(cands, data, min_len)
