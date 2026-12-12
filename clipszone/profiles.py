"""Per-channel profiles: one named set of settings per channel you post to.

A profile picks a base preset and overrides any of its fields (clip length, hard cap,
title format, watermark, censor, fonts, facecam...). Profiles live as JSON files in
`profiles/` (one file per channel), so a channel is set up once and reused:

    {
      "name": "Shafayat",
      "description": "...",
      "style": "edit",
      "overrides": {"min_len": 13, "max_len": 19, "hard_cap": 20,
                    "caption": {"font": "Anton"}}
    }

Use with `python -m clipszone.cli SOURCE --profile shafayat`, or `profile` in the web API.
Profile overrides are applied on top of the research-tuned presets (see styles.get_style),
and per-job options (--censor, --music, ...) go on top of the profile.
"""
from __future__ import annotations

import json
import logging
import pathlib
from dataclasses import dataclass, field

from . import config

log = logging.getLogger(__name__)


@dataclass
class Profile:
    key: str
    name: str
    style: str = "auto"                 # base preset, or "auto" to detect per video
    description: str = ""
    overrides: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"key": self.key, "name": self.name, "style": self.style,
                "description": self.description, "overrides": self.overrides}


def _dirs() -> list[pathlib.Path]:
    return [config.PROFILES_DIR]


def load_all() -> dict[str, Profile]:
    out: dict[str, Profile] = {}
    for d in _dirs():
        if not d.exists():
            continue
        for f in sorted(d.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except Exception as e:  # noqa: BLE001
                log.warning("Skipping profile %s: %s", f.name, e)
                continue
            key = f.stem.lower()
            out[key] = Profile(key=key, name=data.get("name", f.stem),
                               style=data.get("style", "auto"),
                               description=data.get("description", ""),
                               overrides=data.get("overrides") or {})
    return out


def get(key: str | None) -> Profile | None:
    if not key:
        return None
    prof = load_all().get(key.lower())
    if prof is None:
        raise ValueError(f"Unknown profile '{key}'. Available: {', '.join(load_all()) or 'none'}")
    return prof


def save(prof: Profile) -> pathlib.Path:
    """Write a profile back to profiles/<key>.json (used to store e.g. a facecam rectangle)."""
    config.PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    path = config.PROFILES_DIR / f"{prof.key}.json"
    data = prof.to_dict()
    data.pop("key")
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path
