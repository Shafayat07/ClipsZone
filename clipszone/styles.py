"""Edit-style presets distilled from how top clipping channels edit (see RESEARCH.md).

Every preset is a recipe: framing, caption look, hook title, music bed, SFX and motion.
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field

log = logging.getLogger(__name__)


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
    # "glow": story-edit look - words build up as they're spoken, 1-2 key words per line in
    # a neon colour with a soft glow, new words pop in with a red/cyan split. "" = classic.
    fx: str = ""
    palette: tuple = ("39FF14", "FFE600", "FF2D55", "FF4FD8", "00E5FF")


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
    music_mood: str = ""           # folder in music/ ("" = no music, "auto" = by the clip's mood)
    music_default: str = ""        # "auto": mood when nothing stands out ("" = no music then)
    music_moods: tuple = ()        # "auto": moods it may pick (empty = any)
    music_db: float = -24.0        # music bed level under speech
    sfx_whoosh: bool = True        # whoosh on first frame
    sfx_boom: bool = False         # bass boom on the peak moment
    zoom_punch: bool = True        # quick punch-in on the peak moment(s)
    grade: float = 0.6             # colour grade strength 0..1 (contrast/saturation/sharpen)
    auto_exposure: bool = True     # brighten dark footage (night streams)
    vary_music: bool = True        # phonk styles alternate drift phonk / funk (generated tracks)
    vary: bool = False             # each clip of a batch gets its own caption look / sounds
    humor: bool = False            # comedy timing: SFX + short music cues on the moment (humor.py)
    look: str = ""                 # colour look (render.LOOKS) or "auto" = from the clip's mood
    grain: float = 0.0             # film grain 0..1
    push_in: float = 0.05          # slow zoom across the whole clip (0.05 = ends 5% closer)
    flash: bool = False            # white flash on the impact moment
    hook_first: bool = False       # open on the payoff, rewind to the set-up, loop the end
    hook_mode: str = "loop"        # loop: end where it opened | flash: 2 s flash-forward, full payoff
    voiceover: str = ""            # original voiceover TTS engine: "" off, kokoro, piper, auto
    vo_voice: str = ""             # TTS voice (kokoro: am_adam, af_heart...; piper: speaker id)
    vo_speed: float = 1.1          # TTS speaking speed
    vo_duck_db: float = -14.0      # clip audio + music level while the voiceover speaks
    mute_source: bool = False      # drop the clip's own audio (music-only edits)
    fps: int = 0                   # output frame rate; 0 = config.OUT_FPS (30). 60 for gameplay
    beat_edit: bool = False        # rebuild the clip on the music's beat (see beatedit.py)
    src_min: float = 20.0          # beat edit: seconds of source scene to pick from
    src_max: float = 45.0
    shake: bool = False            # camera shake on the impact moment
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
    hard_cap: float = 0.0          # absolute max clip length in seconds (0 = no cap)
    captions: bool = True          # spoken-word captions (off for text-light edits)
    watermark: str = ""            # watermark text; drawn by the watermark renderer
    facecam_required: bool = False # streamer facecam must stay visible (see reframe)
    facecam_rect: tuple = ()       # manual facecam (x, y, w, h) as 0..1 of the frame
    title_format: str = "pipe"     # pipe: "Hook | Name | Topic"; sentence; streamer
    title_emojis: tuple = ()       # emoji the title may end with (empty = by category)
    story: bool = False            # build the Short from several moments (see story.py)
    transitions: bool = False      # glitch / whip / light-leak on story and scene cuts
    vignette: bool = False         # darken the frame edges
    fade_out: float = 0.0          # fade video + audio to black over the last N seconds
    impact: bool = False           # freeze + zoom + hit on the big moment (see fx.py)
    replay: bool = False           # ...then replay it in slow motion with a REPLAY tag
    quotes: bool = False           # viewers' timestamped comments as stickers + hook

    def to_dict(self) -> dict:
        return asdict(self)


STYLES: dict[str, Style] = {}


def _add(s: Style) -> None:
    STYLES[s.key] = s


_add(Style(
    key="streamer",
    tags=("#clips", "#twitch", "#viral"),
    name="Streamer Clip",
    description="Twitch/Kick/YT-stream clips: facecam-over-gameplay split screen, a story "
                "built from the moments around the peak, glowing word-by-word captions with "
                "neon key words, chat-replay card, glitch/whip cuts, punch-in + boom on the peak.",
    layout="auto",
    caption=CaptionStyle(font="Montserrat Black", size=104, highlight="FFE600",
                         words_per_chunk=3, y=0.6, fx="glow"),
    hook=HookStyle(font="Montserrat Black", size=76, duration=3.0),
    music_mood="auto", music_db=-26, music_moods=("funny", "sad", "suspense", "hype"),
    sfx_whoosh=True, sfx_boom=True, zoom_punch=True, flash=True, shake=True,
    censor=True, emoji=True, story=True, transitions=True, vignette=True, fade_out=0.5,
    impact=True, replay=True, quotes=True, humor=True, vary=True,
    hook_first=True, hook_mode="flash",
    min_len=18, max_len=50,
))

_add(Style(
    key="story",
    tags=("#clips", "#streamer", "#viral"),
    name="Story Edit (multi-moment)",
    description="One Short told as a story from several moments of a long stream or video: "
                "set-up, the moment, the aftermath. Glowing build-up captions with neon key "
                "words, editor labels, real chat-replay card, glitch / whip / light-leak "
                "transitions, vignette, fade out. 30-55 s.",
    layout="auto",
    caption=CaptionStyle(font="Montserrat Black", size=104, highlight="FFE600",
                         words_per_chunk=4, y=0.5, fx="glow"),
    hook=HookStyle(enabled=False),
    music_mood="auto", music_db=-27, music_moods=("funny", "sad", "suspense", "hype", "epic"),
    sfx_whoosh=True, sfx_boom=True, zoom_punch=True, flash=False, shake=False,
    grade=0.9, push_in=0.04, censor=True, emoji=True, story=True, transitions=True,
    vignette=True, fade_out=0.6, fps=60, impact=True, replay=False, quotes=True, humor=True, vary=True,
    min_len=30, max_len=55, title_format="streamer",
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
    music_mood="auto", music_db=-28, music_moods=("epic", "sad", "suspense", "chill"),
    sfx_whoosh=True, sfx_boom=False, zoom_punch=True,
    min_len=25, max_len=58, jump_cuts=True, emoji=True,
))

_add(Style(
    key="movie",
    tags=("#movies", "#viral"),
    name="Movie / Series Scene",
    description="Full-screen crop that follows the actor in each shot (or the scene over a "
                "blurred background when nobody is on screen), condensed \"Part 1\"-style title, "
                "clean subtitles, a colour look and music that match the scene's mood "
                "(sad, tense, epic, funny), film grain, vignette.",
    layout="movie",
    caption=CaptionStyle(font="Poppins ExtraBold", size=92, highlight="FFE600",
                         uppercase=False, words_per_chunk=4, y=0.74, pop=False,
                         outline_px=6, shadow_px=3),
    hook=HookStyle(font="Anton", size=132, color="FFFFFF", box="", y=0.17,
                   duration=0, uppercase=True),
    music_mood="auto", music_default="sad", music_db=-22,
    music_moods=("sad", "suspense", "epic", "funny", "chill"), sfx_whoosh=False, sfx_boom=False,
    zoom_punch=False, progress_bar=True, bar_color="FFFFFF", grade=0.8, push_in=0.04,
    look="auto", grain=0.35, vignette=True, fade_out=0.4,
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
    music_mood="auto", music_default="funny", music_moods=("funny", "suspense", "hype"),
    music_db=-26, sfx_whoosh=True, sfx_boom=True, look="warm",
    zoom_punch=True, flash=True, shake=True, min_len=12, max_len=40, emoji=True,
    impact=True, replay=True, quotes=True, humor=True, vary=True,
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
    zoom_punch=True, progress_bar=True, bar_color="FF2D55", grade=0.9, flash=True, shake=True,
    look="punchy", min_len=12, max_len=35, impact=True, replay=True, quotes=True,
))


_add(Style(
    key="skslayed",
    tags=("#edit", "#movie", "#fyp"),
    name="Movie Edit (beat-synced phonk)",
    description="SKSLAYED-style movie/series edit: full-frame vertical crop, dialogue replaced "
                "by one phonk track, shots cut on the beat, slow-mo + freeze on the punchline, "
                "a sigma tail of the main character, one short hook line. 13-19 s.",
    layout="crop",
    caption=CaptionStyle(font="Anton", size=120, highlight="FFFFFF", words_per_chunk=2, y=0.70),
    hook=HookStyle(font="Anton", size=96, color="FFFFFF", box="", y=0.16, duration=2.5,
                   uppercase=True),
    music_mood="phonk", music_db=-4, sfx_whoosh=False, sfx_boom=False,
    zoom_punch=False, progress_bar=False, grade=1.0, push_in=0.0, flash=True, shake=True,
    look="cinema", grain=0.25, vignette=True, captions=False, mute_source=True, beat_edit=True, hook_first=True,
    min_len=13, max_len=19, hard_cap=20, src_min=20, src_max=45,
    title_format="sentence", title_emojis=("💀", "🔥"), title_emoji=1.0,
))


def apply_overrides(s: Style, overrides: dict | None) -> Style:
    """Set Style fields from a dict. "caption" / "hook" may be nested dicts of their fields."""
    for k, v in (overrides or {}).items():
        if v is None:
            continue
        if not hasattr(s, k):
            log.warning("Unknown style setting %r ignored", k)
            continue
        if k in ("caption", "hook") and isinstance(v, dict):
            sub = getattr(s, k)
            for kk, vv in v.items():
                if hasattr(sub, kk):
                    setattr(sub, kk, vv)
        elif isinstance(getattr(s, k), tuple) and isinstance(v, (list, tuple)):
            setattr(s, k, tuple(v))
        else:
            setattr(s, k, v)
    return s


def get_style(key: str, overrides: dict | None = None, profile=None) -> Style:
    """A copy of a preset. Layers, lowest first: the preset (already tuned from the channel
    study by apply_research_profile), then the channel profile, then per-job options
    (jump_cuts / emoji / censor / music). The profile is applied to the copy here, so the
    research tuning can never overwrite it."""
    import copy
    s = copy.deepcopy(STYLES.get(key) or STYLES["streamer"])
    if profile is not None:
        apply_overrides(s, profile.overrides)
    apply_overrides(s, overrides)
    if s.hard_cap:
        s.max_len = min(s.max_len, s.hard_cap)
        s.min_len = min(s.min_len, s.max_len)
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
            # movie clips now fill the screen with the actor: keep subtitles under the face
            if cy and 0.3 < cy < 0.85 and key != "movie":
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
            if s.music_mood == "auto":      # picked per clip; only change the fallback
                if share is not None and share < 0.25:
                    s.music_default = ""
            elif share is not None and share < 0.25:
                s.music_mood = ""
            elif bass is not None and bass >= 0.3 and not s.music_mood:
                s.music_mood, s.music_db = "phonk", -20.0
            changed.append(key)
    return changed


apply_research_profile()
