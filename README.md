# ClipsZone

**Paste a YouTube channel and get ready-to-post Shorts.** ClipsZone finds the moments people
actually rewatch in a channel's videos and livestreams, then edits them the way top
clipping channels do. Output is 9:16 with animated captions, a hook title, punch-in zooms,
SFX, a music bed and −14 LUFS loudness.

![styles](docs/styles.png)

## What it does

1. **Channel → videos.** Lists a channel's videos and past streams, ranked by clip
   potential (views, length, livestreams first). Pick some, or take the top 3.
2. **Finds the best moments** by combining the signals human clippers use:
   - YouTube's **Most-replayed heatmap**
   - **Live-chat replay** spikes (LUL / KEKW / 💀 / "clip it"), corrected for chat delay
   - **Timestamps quoted in comments**, weighted by likes
   - **Audio hype**: screams, laughter, sudden loudness
   - **Transcript** reaction words and speech rate (Whisper, or YouTube captions)
   - Optional **Claude** pass that judges each candidate like a head editor, trims it to
     the hook and payoff, and writes the hook text, title and hashtags
3. **Edits like a pro clipper.** Five presets from [RESEARCH.md](RESEARCH.md):

| Preset | Look |
|---|---|
| **Streamer Clip** | auto-detected facecam on top, gameplay below; yellow-highlight caps captions; whoosh + boom; punch-in on the peak |
| **Podcast (Hormozi)** | face-tracked crop re-centred per shot; 1–2 huge words with a green highlight and pop animation |
| **Movie / Series** | scene over a blurred background; "Part 1"-style condensed title; clean subtitles; sad/phonk bed; progress bar |
| **Funny / Meme** | comic font (Komika-style), colour pops, boom on the punchline, goofy music |
| **Hype Edit** | condensed caps, phonk bed, punch-ins, progress bar |

4. **Review and tweak** in the browser: watch each clip with its viral score and why it
   was picked, edit the hook or title, switch style, re-render, download.

## Quick start

Requires Python 3.10+ and **ffmpeg** (with libass, which standard builds include).

```bash
python -m venv .venv
```

```bash
source .venv/bin/activate
```

```bash
pip install -r requirements.txt
```

```bash
python -m clipszone
```

Then open http://127.0.0.1:8000.

The first transcription downloads the Whisper model (about 500 MB for `small`) from
Hugging Face.

### Optional: AI judge (Claude)

ClipsZone works without AI. With Claude it ranks moments better and writes much better
hooks and titles. Sign in once with the Anthropic CLI (a Claude Console account):

```bash
ant auth login
```

Or set `ANTHROPIC_API_KEY` instead. The AI judge uses `claude-opus-5-5` with server-side
refusal fallbacks enabled (`fallbacks="default"`), so a declined request falls back to
another model instead of failing. Without credentials, ClipsZone uses heuristic hooks
and titles.

### Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `CLIPSZONE_WHISPER_MODEL` | `small` | `tiny` / `base` / `small` / `medium` / `large-v3` / `off` |
| `CLIPSZONE_WHISPER_DEVICE` | `auto` | `cpu` / `cuda` |
| `CLIPSZONE_USE_LLM` | `auto` | `on` / `off` |
| `CLIPSZONE_CLAUDE_MODEL` | `claude-opus-5-5` | model used for the AI judge |
| `CLIPSZONE_MAX_HEIGHT` | `1080` | max source resolution to download |
| `CLIPSZONE_COOKIES_FROM_BROWSER` | – | e.g. `chrome`, for age- or bot-gated videos |
| `CLIPSZONE_DATA` | `./data` | where jobs and clips are stored |
| `CLIPSZONE_MUSIC` | `./music` | music library root |

### Music

No copyrighted music is bundled. Drop licensed tracks into `music/<mood>/` (see
[music/README.md](music/README.md)), or add a trending sound in the YouTube Shorts editor
when you upload.

## The research tool: analyse ~100 top clipping channels

```bash
python tools/analyze_channels.py --channels 100 --shorts 5
```

It searches YouTube for the biggest Shorts clipping channels per niche (streamer, movie and
series, podcast, anime, sports) and measures their top Shorts. It records length, cuts per
second, LUFS, layout (split / blurred letterbox / crop), caption height, music attribution,
and title and hashtag patterns. Output goes to `research/report.md` and
`research/style_profile.json`. **ClipsZone reads `style_profile.json` at startup** and
tunes each preset's clip length and caption position to match what the top channels do.
Use `--seed channels.txt` to analyse your own list of channels instead.

## How it works

```
YouTube URL / channel / upload
        │  yt-dlp: video, heatmap, comments, live chat, auto-captions
        ▼
signals (1-s grid): heatmap · chat · comments · audio · language
        │  weighted fusion → engagement curve
        ▼
candidate windows around peaks (set-up before, payoff after, sentence-snapped, no overlap)
        │  Whisper on just those windows → word timings
        │  optional Claude re-rank + trim + hook/title/hashtags
        ▼
reframe (face detection → split / crop / blur-fit) → ASS karaoke captions
        → ffmpeg: zoom punches, SFX, ducked music, −14 LUFS, 1080×1920 H.264
```

| File | Role |
|---|---|
| `clipszone/youtube.py` | yt-dlp: channel listing, downloads, chat, captions |
| `clipszone/signals/` | heatmap, chat, comments, audio, transcript, scenes |
| `clipszone/scoring.py` | signal fusion and clip-window selection |
| `clipszone/llm.py` | Claude judge (structured JSON output) |
| `clipszone/reframe.py` | facecam / face detection → layout plan |
| `clipszone/captions.py` | animated word-by-word ASS captions + hook |
| `clipszone/render.py` | the ffmpeg render graph |
| `clipszone/styles.py` | the five edit presets + research-profile tuning |
| `clipszone/pipeline.py` | job orchestration, re-render |
| `clipszone/server.py`, `web/` | FastAPI backend + single-page UI |
| `tools/analyze_channels.py` | the 100-channel style study |

## Tests

```bash
python -m pytest
```

The tests cover signal parsing, clip selection, captions, windowed transcription,
research-profile tuning, and a full end-to-end render of a synthetic video.

## Use it responsibly

Clip channels you own, have permission for (many streamers run clipping programs), or
otherwise have the rights to use. Movie and series clips and copyrighted music are
frequently claimed through Content ID.
