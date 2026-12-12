"""Edit-style presets distilled from how top clipping channels edit (see RESEARCH.md).

Every preset is a recipe: framing, caption look, hook title, music bed, SFX and motion.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class CaptionStyle:
    font: str = "Montserrat Black"
    size: int = 88                 # px at 1080x1920
    color: str = "FFFFFF"          # RGB hex, normal words
    highlight: str = "FFE600"      # RGB hex, the word being spoken
    outline: str = "000000"
    outline_px: int = 7
    shadow_px: int = 3
    uppercase: bool = True
    words_per_chunk: int = 3       # 1-2 = punchy Hormozi style, 3-5 = subtitle style
    y: float = 0.68                # vertical position (0 top .. 1 bottom), centre of text
    pop: bool = True               # scale-in "pop" on each chunk
    highlight_box: bool = False    # coloured box behind active word (TikTok style)


@dataclass
class HookStyle:
    enabled: bool = True
    font: str = "Montserrat Black"
    size: int = 70
    color: str = "000000"
    box: str = "FFFFFF"            # background box colour ("" for none)
    y: float = 0.13
    duration: float = 3.0          # seconds on screen; 0 = whole clip (movie "Part 1" style)
    uppercase: bool = True


@dataclass
class Style:
    key: str
    name: str
    description: str
    layout: str                    # blur_fit | crop | split | auto
    caption: CaptionStyle = field(default_factory=CaptionStyle)
    hook: HookStyle = field(default_factory=HookStyle)
    music_mood: str = ""           # folder in music/ ("" = no music)
    music_db: float = -24.0        # music bed level under speech
    sfx_whoosh: bool = True        # whoosh on first frame
    sfx_boom: bool = False         # bass boom on the peak moment
    zoom_punch: bool = True        # quick punch-in on the peak moment(s)
    progress_bar: bool = False
    bar_color: str = "FF0050"
    min_len: float = 20.0
    max_len: float = 55.0
    jump_cuts: bool = False        # remove silent pauses (> 0.6 s) inside the clip
    emoji: bool = False            # auto emoji next to key words in captions
    censor: bool = False           # mask swear words in captions + bleep the audio
    title_emoji: float = 0.4       # share of clips whose upload title ends with an emoji
    title_max: int = 60            # upload title length cap (characters)
    tags: tuple = ("#viral",)      # niche hashtags added after the clip's own

    def to_dict(self) -> dict:
        return asdict(self)


STYLES: dict[str, Style] = {}


def _add(s: Style) -> None:
    STYLES[s.key] = s


_add(Style(
    key="streamer",
    tags=("#clips", "#twitch", "#viral"),
    name="Streamer Clip",
    description="Twitch/Kick/YT-stream clips: facecam-over-gameplay split screen, "
                "bold yellow-highlight captions, whoosh + boom, punch-in on the peak.",
    layout="auto",
    caption=CaptionStyle(font="Montserrat Black", size=112, highlight="FFE600",
                         words_per_chunk=3, y=0.62),
    hook=HookStyle(font="Montserrat Black", size=76, duration=3.0),
    music_mood="", sfx_whoosh=True, sfx_boom=True, zoom_punch=True,
    min_len=18, max_len=50,
))

_add(Style(
    key="podcast",
    tags=("#podcast", "#viral"),
    name="Podcast / Talking Head (Hormozi style)",
    description="Face-tracked crop (two people get stacked top/bottom), 1-2 huge words with "
                "green highlight, colour emoji, jump cuts remove pauses. The classic podcast look.",
    layout="crop",
    caption=CaptionStyle(font="Montserrat Black", size=128, highlight="2BFF5F",
                         words_per_chunk=2, y=0.66, outline_px=8),
    hook=HookStyle(font="Montserrat Black", size=74, duration=2.5),
    music_mood="", sfx_whoosh=True, sfx_boom=False, zoom_punch=True,
    min_len=25, max_len=58, jump_cuts=True, emoji=True,
))

_add(Style(
    key="movie",
    tags=("#movies", "#viral"),
    name="Movie / Series Scene",
    description="Letterboxed scene on a blurred background, condensed title "
                "(\"Part 1\" style) for the whole clip, clean bottom subtitles, "
                "dark phonk / sad music bed.",
    layout="blur_fit",
    caption=CaptionStyle(font="Poppins ExtraBold", size=78, highlight="FFFFFF",
                         uppercase=False, words_per_chunk=6, y=0.74, pop=False,
                         outline_px=4, shadow_px=2),
    hook=HookStyle(font="Anton", size=132, color="FFFFFF", box="", y=0.17,
                   duration=0, uppercase=True),
    music_mood="sad", music_db=-22, sfx_whoosh=False, sfx_boom=False,
    zoom_punch=False, progress_bar=True, bar_color="FFFFFF",
    min_len=30, max_len=60,
))

_add(Style(
    key="meme",
    tags=("#funny", "#viral"),
    name="Funny / Meme",
    description="Cartoon font (Komika-style), colourful word highlights, "
                "boom on the punchline, punch-in zooms, goofy music bed.",
    layout="auto",
    caption=CaptionStyle(font="Luckiest Guy", size=118, highlight="00E5FF",
                         words_per_chunk=2, y=0.64, outline_px=8),
    hook=HookStyle(font="Luckiest Guy", size=82, color="FFFFFF", box="FF2D55",
                   duration=3.0),
    music_mood="funny", music_db=-26, sfx_whoosh=True, sfx_boom=True,
    zoom_punch=True, min_len=12, max_len=40, emoji=True,
))

_add(Style(
    key="edit",
    tags=("#edit", "#fyp"),
    name="Hype Edit (phonk)",
    description="Crop that follows the action, condensed captions, phonk bed, progress bar, "
                "punch-ins - for clutch plays, sports and action scenes.",
    layout="crop",
    caption=CaptionStyle(font="Bebas Neue", size=136, highlight="FF2D55",
                         words_per_chunk=2, y=0.70, outline_px=5),
    hook=HookStyle(font="Bebas Neue", size=120, color="FFFFFF", box="", y=0.14,
                   duration=3.0),
    music_mood="phonk", music_db=-18, sfx_whoosh=True, sfx_boom=True,
    zoom_punch=True, progress_bar=True, bar_color="FF2D55",
    min_len=12, max_len=35,
))


def get_style(key: str, overrides: dict | None = None) -> Style:
    """A copy of a preset, with per-job option overrides (jump_cuts / emoji / censor / music)."""
    import copy
    s = copy.deepcopy(STYLES.get(key) or STYLES["streamer"])
    for k, v in (overrides or {}).items():
        if v is not None and hasattr(s, k):
            setattr(s, k, v)
    return s


# Which measured niche (tools/analyze_channels.py) tunes which preset.
# Which measured niche tunes which preset. Anime edits are the closest match to the
# fast, phonk-driven "edit" preset (0.6 cuts/s, half of them bass-heavy).
PROFILE_NICHE = {"streamer": "streamer", "meme": "streamer", "podcast": "podcast",
                 "movie": "movie", "edit": "anime"}


MIN_SHORTS, MIN_CHANNELS = 20, 5


def apply_research_profile(path=None) -> list[str]:
    """Tune clip lengths, caption height and music from research/style_profile.json, if present."""
    import json
    import pathlib

    from . import config
    p = pathlib.Path(path or config.STYLE_PROFILE)
    if not p.exists():
        return []
    try:
        niches = json.loads(p.read_text(encoding="utf-8")).get("niches", {})
    except Exception:
        return []
    changed = []
    for key, niche in PROFILE_NICHE.items():
        prof = niches.get(niche) or {}
        d = prof.get("duration") or {}
        # Only trust a niche measured on enough Shorts from enough different channels.
        if (prof.get("n", 0) >= MIN_SHORTS and prof.get("channels", MIN_CHANNELS) >= MIN_CHANNELS
                and d.get("p25") and d.get("p75")):
            s = STYLES[key]
            s.min_len = float(max(10, min(d["p25"], 50)))
            s.max_len = float(max(s.min_len + 8, min(d["p75"], 90)))
            cy = prof.get("caption_y_median")
            if cy and 0.3 < cy < 0.85:
                s.caption.y = float(cy)
            t = prof.get("title") or {}
            if t.get("emoji_share") is not None:
                s.title_emoji = float(t["emoji_share"])
            if t.get("avg_len"):
                s.title_max = int(max(40, min(80, round(t["avg_len"] * 1.25))))
            # Music: drop the bed where most top clips run without one, add phonk where they use it.
            share, bass = prof.get("music_share"), prof.get("music_bass_heavy_share")
            if key == "meme":          # meme borrows the streamer numbers; keep its own music
                share = bass = None
            if share is not None and share < 0.25:
                s.music_mood = ""
            elif bass is not None and bass >= 0.3 and not s.music_mood:
                s.music_mood, s.music_db = "phonk", -20.0
            changed.append(key)
    return changed


apply_research_profile()
