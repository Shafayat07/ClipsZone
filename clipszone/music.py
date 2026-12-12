"""Music bed selection and tracking.

Tracks live in music/<mood>/. Selection is deterministic: the same video and clip number
always get the same track (so a re-render sounds the same), and the clips of one video
rotate through the folder instead of repeating one song. The track's credit line comes from
the mood folder's LICENSES.txt, so it can go in the upload description.

LICENSES.txt formats understood (file names are matched with or without extension):

    monkeys_spinning.mp3: "Monkeys Spinning Monkeys" Kevin MacLeod (incompetech.com) CC BY 4.0
    monkeys_spinning.mp3 | Kevin MacLeod - CC BY 4.0

or blocks, a file name on its own line followed by its credit lines, ended by a blank line:

    monkeys_spinning.mp3
    "Monkeys Spinning Monkeys" Kevin MacLeod (incompetech.com)
    Licensed under Creative Commons: By Attribution 4.0
"""
from __future__ import annotations

import hashlib
import pathlib
import re
from dataclasses import asdict, dataclass

from . import config

AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"}
LICENSE_FILES = ("LICENSES.txt", "LICENSE.txt", "CREDITS.txt", "LICENSES.md")


@dataclass
class Track:
    path: pathlib.Path
    mood: str
    name: str
    credit: str | None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["file"] = self.path.name
        d.pop("path")
        return d


def folder(mood: str) -> pathlib.Path:
    return config.MUSIC_DIR / mood


def tracks(mood: str) -> list[pathlib.Path]:
    d = folder(mood)
    if not mood or not d.is_dir():
        return []
    return sorted((p for p in d.iterdir() if p.suffix.lower() in AUDIO_EXT), key=lambda p: p.name.lower())


def missing_warning(mood: str) -> str | None:
    """A loud message when a style wants music but its folder has none, else None."""
    if not mood or tracks(mood):
        return None
    d = folder(mood)
    where = d if d.is_dir() else f"{d} (folder doesn't exist)"
    return (f"NO MUSIC: the '{mood}' style wants a music bed but {where} has no audio files. "
            f"Clips are rendered WITHOUT music. Add licensed tracks there (see music/README.md), "
            f"or pick another mood with --music.")


def _credits(mood: str) -> dict[str, str]:
    """{track stem (lower case): credit} from the mood folder's licence file."""
    lic = next((folder(mood) / n for n in LICENSE_FILES if (folder(mood) / n).exists()), None)
    if lic is None:
        return {}
    known = {p.stem.lower() for p in tracks(mood)}

    def track_of(name: str) -> str | None:
        name = name.strip().strip("[]\"'`").lower()
        stem = pathlib.Path(name).stem if pathlib.Path(name).suffix.lower() in AUDIO_EXT else name
        return stem if stem in known else None

    out: dict[str, str] = {}
    current, block = None, []
    for raw in lic.read_text(encoding="utf-8", errors="replace").splitlines() + [""]:
        line = raw.strip().lstrip("#-* ").strip()
        m = re.match(r"(.+?)\s*(?:[:|=]|\s-\s)\s*(.+)$", line)
        if m and track_of(m.group(1)):
            out[track_of(m.group(1))] = m.group(2).strip()
            current, block = None, []
            continue
        if line and track_of(line):
            current, block = track_of(line), []
            continue
        if not line:
            if current and block:
                out[current] = " ".join(block)
            current, block = None, []
        elif current:
            block.append(line)
    return out


def credit_for(path: pathlib.Path) -> str | None:
    creds = _credits(path.parent.name) if path.parent.parent == config.MUSIC_DIR else {}
    return creds.get(path.stem.lower())


def display_name(path: pathlib.Path) -> str:
    return re.sub(r"\s{2,}", " ", re.sub(r"[_]+", " ", path.stem)).strip()


def pick(mood: str, seed: str = "", index: int = 0) -> Track | None:
    """Deterministic choice: hash(seed) picks the starting track, clip `index` rotates."""
    ts = tracks(mood)
    if not ts:
        return None
    base = int(hashlib.md5(seed.encode("utf-8")).hexdigest(), 16)
    p = ts[(base + index) % len(ts)]
    return Track(path=p, mood=mood, name=display_name(p), credit=credit_for(p))
