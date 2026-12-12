# ClipsZone

**Paste a YouTube channel and get ready-to-post Shorts.** ClipsZone finds the moments people
actually rewatch in a channel's videos and livestreams, then edits them the way top
clipping channels do. Output is 9:16 with animated captions, a hook title, punch-in zooms,
SFX, a music bed and −14 LUFS loudness.

![styles](docs/styles.png)

**It's free to run.** Everything runs on your own computer: downloading, speech-to-text,
moment finding, judging, editing. No API key and no tokens are needed. A paid Claude judge
is available, but only if you choose it.

## What it does

1. **Channel → videos.** Lists a channel's videos and past streams, ranked by clip
   potential (views, length, livestreams first). Pick some, take the top 3, or clip a whole
   channel from the command line.
2. **Finds the best moments** by combining the signals human clippers use:
   - YouTube's **Most-replayed heatmap**
   - **Live-chat replay** spikes (LUL / KEKW / 💀 / "clip it"), corrected for chat delay
   - **Timestamps quoted in comments**, weighted by likes
   - **Audio hype**: screams, laughter, sudden loudness
   - **Transcript** reaction words and speech rate (Whisper, or YouTube captions), in
     English plus common Spanish, Portuguese, Hindi/Urdu and Bengali reactions
3. **Judges the moments like a head editor.** It is free and works offline:
   - **Built-in judge (default).** Scores each moment on hook strength, payoff timing,
     intensity, whether it makes sense on its own, speech pace, dead air and laughter. It
     trims filler openings ("and so, um…"), ends on a full sentence, sorts the moment into
     funny / rage / shock / clutch / story / hot take / wholesome, and writes the hook,
     title, description and hashtags.
   - **Local AI (optional, free).** If [Ollama](https://ollama.com) is running, a local
     model reviews the moments too. Nothing leaves your PC and there are no tokens.
   - **Claude (optional, paid).** Only used if you pick it.
4. **Edits like a pro clipper.** Pick a preset, or let **Auto** choose per video:

| Preset | Look |
|---|---|
| **Auto** | reads the video (live chat, faces, talking, scene cuts, title) and picks one of the presets below |
| **Streamer Clip** | auto-detected facecam on top, gameplay below; yellow-highlight caps captions; whoosh + boom; punch-in on the peak |
| **Podcast (Hormozi)** | face-tracked crop, or both people stacked for a two-person shot; 1–2 huge words with a green highlight; colour emoji; **jump cuts** remove the pauses |
| **Movie / Series** | scene over a blurred background; "Part 1"-style condensed title; clean subtitles; sad/phonk bed; progress bar |
| **Funny / Meme** | comic font (Komika-style), colour emoji, boom on the punchline, goofy music |
| **Hype Edit** | crop that follows the action, condensed caps, phonk bed, punch-ins, progress bar |

   Extra switches you can set for any preset: jump cuts, colour emoji, **censor swears**
   (masked in the captions and bleeped in the audio, which helps monetization), and the
   music mood.

5. **Review and tweak** in the browser: watch each clip with its score and why it was
   picked, edit the hook or title, switch style, re-render, and download the video, the
   `.srt` subtitles and a ready-to-paste title/description/hashtags file.

## Every situation it handles

| Situation | What ClipsZone does |
|---|---|
| 10-hour livestream | Downloads **audio only** to analyse (about 60 MB/hour), then downloads only the minutes it clips. Audio is analysed in chunks, so RAM stays low. Whisper only transcribes the candidate moments. |
| Past stream with chat replay | Chat speed and emotes become the strongest signal after the heatmap |
| Popular video | YouTube's most-replayed heatmap leads the ranking |
| Facecam + gameplay | Detects the facecam corner and builds a split screen |
| Two-person podcast / interview | Detects both faces and stacks them top and bottom |
| One person talking, vlog, IRL | Face-tracked crop, re-centred on every shot change |
| Sports / gameplay without a face | Crop follows the motion (Hype Edit), or blurred letterbox |
| Movie / series / anime scene | Blurred letterbox with a full-clip title |
| Already-vertical video | Fills the frame without cropping faces off |
| No talking (music, action) | No captions; the hook title and music carry it |
| Long pauses in speech | Jump cuts (default for podcasts); pauses with laughter or action are kept |
| Swearing | Optional censor: masked captions + bleep |
| Not English | Whisper detects the language (or set it); captions and hooks use what was said |
| No Whisper / slow PC | Falls back to YouTube's own captions for word timings |
| Bot check / age-gated | `CLIPSZONE_COOKIES_FROM_BROWSER=chrome` uses your logged-in browser |
| Your own file | Upload in the browser or pass a file to the command line |

## Quick start

Requires Python 3.10+ and **ffmpeg** (with libass, which standard builds include).

```bash
python -m venv .venv
```

Activate it. On Windows: `.venv\Scripts\activate`; on Mac/Linux:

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

The first transcription downloads the Whisper model (about 500 MB for `small`) once from
Hugging Face. After that it works offline.

### Command line (no browser)

```bash
python -m clipszone.cli https://www.youtube.com/@channel --videos 3 --clips 5
```

```bash
python -m clipszone.cli "https://www.youtube.com/watch?v=VIDEO_ID" --style streamer --censor
```

```bash
python -m clipszone.cli my_video.mp4 --style podcast
```

Shorts, `.srt` subtitles and upload text are saved to `clips/<video title>/`. Run
`python -m clipszone.cli --help` for every option.

### Channel profiles

A profile holds one channel's settings, so each channel's look is set up once. Profiles
are JSON files in `profiles/`; two come with the repo:

| Profile | Base style | What it sets |
|---|---|---|
| `shafayat` | edit | 13–19 s clips, hard 20 s cap, phonk, no spoken captions (one hook line), sentence title with one 💀/🔥, `Shafa` watermark |
| `gtaplay` | streamer | facecam must stay visible, Anton hook font, swears bleeped, streamer title formula |

```bash
python -m clipszone.cli https://www.youtube.com/@channel --profile shafayat
```

In the web app, pick it under **Channel profile**. A profile sits on top of the preset,
including the tuning from the channel study, and flags like `--censor` or `--music` still
override the profile. To add a channel, copy a file in `profiles/` and edit its `overrides`
(any style setting, with `caption` and `hook` as nested settings).

### Optional: free local AI judge (Ollama)

1. Install Ollama from https://ollama.com
2. Download a model once (about 5 GB):

```bash
ollama pull qwen2.5:7b
```

3. Keep Ollama running. ClipsZone detects it automatically (the top bar shows
   "Local AI ready"). Use `CLIPSZONE_OLLAMA_MODEL` to pick another model, such as
   `llama3.1:8b`, or `qwen2.5:3b` for slower PCs.

### Optional: paid Claude judge

Choose **Judge → Claude API (paid)** in the app or use `--judge claude`. Sign in once with
`ant auth login` (a Claude Console account), or set `ANTHROPIC_API_KEY`. It costs a few
cents per video.

### Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `CLIPSZONE_WHISPER_MODEL` | `small` | `tiny` / `base` / `small` / `medium` / `large-v3` / `off` |
| `CLIPSZONE_WHISPER_DEVICE` | `auto` | `cpu` / `cuda` |
| `CLIPSZONE_JUDGE` | `auto` | `auto` (Ollama if running, else built-in) / `local` / `ollama` / `claude` |
| `CLIPSZONE_OLLAMA_MODEL` | `qwen2.5:7b` | local AI model for the Ollama judge |
| `CLIPSZONE_OLLAMA_URL` | `http://127.0.0.1:11434` | where Ollama runs |
| `CLIPSZONE_CLAUDE_MODEL` | `claude-opus-5-5` | model for the paid Claude judge |
| `CLIPSZONE_MAX_HEIGHT` | `1080` | max source resolution to download |
| `CLIPSZONE_COOKIES_FROM_BROWSER` | – | e.g. `chrome`, for age- or bot-gated videos |
| `CLIPSZONE_DATA` | `./data` | where jobs and clips are stored |
| `CLIPSZONE_MUSIC` | `./music` | music library root |
| `CLIPSZONE_PROFILES` | `./profiles` | channel profiles folder |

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
second, LUFS, layout (split / blurred letterbox / crop), caption height, background music,
and title and hashtag patterns. YouTube doesn't show the song credit on most Shorts, so the
music is detected from the audio itself: whether there is music at all, whether it has a beat
or is ambient/score, its tempo, and whether it is bass-heavy (phonk/trap style). Song names
are also read from descriptions ("Music: ...", "🎵 ..."). Output goes to `research/report.md`
and `research/style_profile.json`. **ClipsZone reads `style_profile.json` at startup** and
tunes each preset's clip length, caption position and music to match what the top channels do.

Official channels (Netflix, NBA, Movieclips, the streamers' own channels and so on) are
skipped because they aren't clippers; add `--include-official` to keep them. Each channel's
top Shorts titles are also checked, and channels that post their own music, kids' videos or
promos are skipped. `--rebuild` re-checks an earlier run's `channels.json` without
downloading anything. A niche only retunes the presets once it has at least 20 Shorts from
5 different channels. Use
`--seed channels.txt` to analyse your own list of channels instead.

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
| `clipszone/judge.py` | free built-in judge, hook/title writer, auto style |
| `clipszone/local_llm.py` | optional free local AI judge (Ollama) |
| `clipszone/llm.py` | optional paid Claude judge |
| `clipszone/textkit.py`, `clipszone/emoji.py` | word lists, censoring, colour emoji |
| `clipszone/cli.py` | command-line batch clipping |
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

The 20 tests cover signal parsing, clip selection, captions, emoji, censoring, jump cuts,
chunked audio analysis, auto style, the built-in and Ollama judges, the command line, and
full end-to-end renders.

## Use it responsibly

Clip channels you own, have permission for (many streamers run clipping programs), or
otherwise have the rights to use. Movie and series clips and copyrighted music are
frequently claimed through Content ID.
