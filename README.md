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
| **Streamer Clip** | auto-detected facecam on top, gameplay below; a **story edit** (below) when there is enough speech around the moment; glowing build-up captions with neon key words; whoosh + boom; punch-in, shake and flash on the peak; swears bleeped by default |
| **Story Edit** | one Short told from several moments of the stream (set-up → the moment → aftermath), 30–55 s: glowing word-by-word captions with 1–2 neon key words per line, red/cyan pop on new words, the stream's real **chat replay** as a card with a label of what chat spammed (`*CHAT : BUY FOR RUDI*`), glitch / whip / green light-leak transitions where the story jumps ahead, vignette, fade to black |
| **Podcast (Hormozi)** | face-tracked crop, or both people stacked for a two-person shot; 1–2 huge words with a green highlight; colour emoji; **jump cuts** remove the pauses |
| **Movie / Series** | full-screen crop that follows the actor in each shot (scene over blur when nobody's on screen); "Part 1"-style title; big subtitles; a colour look and music matched to the scene (sad = cold and faded, tense = dark teal, epic = teal-orange, funny = warm); film grain, vignette; never flashes a frame of the next shot |
| **Funny / Meme** | comic font (Komika-style), colour emoji, boom on the punchline, goofy music |
| **Hype Edit** | crop that follows the action, condensed caps, phonk bed, punch-ins, progress bar |
| **Movie Edit (skslayed)** | full-frame crop, dialogue replaced by one phonk track, shots cut on the beat, slow-mo + freeze on the punchline, black & white "sigma" tail of the main character, one hook line, 13–19 s. Never picked by Auto; choose it or use a profile |

   Every preset gets a light colour grade and a slow push-in, and punch zooms ease in and
   out. Extra switches you can set for any preset: jump cuts, colour emoji, **censor swears**
   (masked in the captions and bleeped in the audio, which helps monetization), the music
   mood, **hook first** (open on the payoff, rewind to the set-up, end where it started so
   the Short loops), an **original voiceover** (free local TTS, below) and **60 fps** for
   gameplay.

   **Story edits** (on by default for streamer clips, `--story` / `--no-story` or the
   *Story edit* menu to change it) don't post one continuous cut. ClipsZone takes the peak,
   then picks the sentences around it (up to 2½ minutes before, 1¼ after) that mention the
   same people and things or that chat and the audio reacted to, keeps them in story order
   (at most 7 moments; moments under 2.5 s apart play through), and adds a transition only
   where the story skips ahead. Colours and transitions rotate between clips, so a batch
   doesn't look copy-pasted. If there isn't enough speech around a moment, that clip is
   rendered the normal way.

   **The funny/hype layer** (Streamer, Story, Meme and Hype presets) works even when
   nobody talks, so a silent clip is still edited:
   - **Impact freeze:** the frame freezes and zooms on the big moment for half a second.
   - **Instant replay:** the moment plays again in slow motion with a rewind sound and a
     red `REPLAY` badge (not in Story edits, which already jump around).
   - **Viewer comments:** the most-liked timestamped YouTube comments about this moment
     pop up as comment stickers with their like count, and the best one can become the
     hook ("bro really thought he was LeBron 💀").
   - **Chat card:** when the stream has chat replay, the real messages appear on plain
     clips too, with what chat spammed.
   Overlays are kept off the freeze and the replay so they never cover the punchline.

   **Comedy timing** (Streamer, Story and Meme): ClipsZone reads the words around the
   moment, the chat that followed and the comments, decides what kind of moment it is
   (funny, fail, hype, shock, sad) and edits it like a human editor would. Instead of one
   music bed under everything, the talking stays clean and the sound lands on the moment:
   - **funny:** boing or record scratch, then a few seconds of goofy music, 💀/😭/😂
   - **fail:** record scratch + sad trombone, then the "sad violin" joke, 😭
   - **hype:** riser + air horn and the beat drops on the play (trap, drift phonk or
     Brazilian funk), 🔥/🥶/🐐
   - **shock:** tension music building up to it, then "dun dun dun" or a scratch, 😳/😱
   - **sad:** a slow piano bed

   **Every clip is different:** each clip of a batch gets its own recipe for its moment,
   its own caption look (neon build-up, word box, or big 2-word pop) and colours, its own
   reaction emoji and track, and the replay is skipped on some. Phonk edits alternate drift
   phonk and funk montagem tracks.

   **Focused on the moment** (Streamer): when the stream has chat replay, the clip is
   centred on the moment chat exploded: about 10 s of set-up, the moment, then the
   reaction. It opens with a 2-second flash of the moment, then shows the build-up and
   plays the moment in full. Labels explain what's going on: "9 seconds earlier...",
   who and what the stream is ("IShowSpeed : irl stream in China"), and "Wait for it"
   just before it lands. A generic hook is replaced with one that says what's coming
   ("IShowSpeed took the biggest L 😭"). When the action happens in one spot (a static
   camera or gameplay), a red circle and arrow point at it on the freeze frame.

   **Unclear speech gets no captions.** Speech in another language or crowd noise makes
   Whisper write nonsense fragments ("YO NE N CO"). ClipsZone checks how sure Whisper was
   of each word, and when a clip's speech isn't clear it leaves the captions off, skips
   the story edit, and lets the labels and chat card explain the moment instead.

   **Dark footage** (night IRL streams) is brightened automatically.

5. **Review and tweak** in the browser: watch each clip with its score and why it was
   picked, edit the hook or title, switch style, re-render, and download the video, the
   `.srt` subtitles and a ready-to-paste title/description/hashtags file.

## Every situation it handles

| Situation | What ClipsZone does |
|---|---|
| 10-hour livestream | Downloads **audio only** to analyse (about 60 MB/hour), then downloads only the minutes it clips. Audio is analysed in chunks, so RAM stays low. Whisper only transcribes the candidate moments. |
| Past stream with chat replay | Chat speed and emotes become the strongest signal after the heatmap |
| Popular video | YouTube's most-replayed heatmap leads the ranking |
| Facecam + gameplay | Detects the facecam corner (YuNet face detector) and builds a split screen. A profile can pin the facecam box once per streamer; if a profile needs the facecam and none is found, the whole frame is kept and the job warns |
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
| Bot check / age-gated | Retries 3 times with backoff; if it persists, `CLIPSZONE_COOKIES_FROM_BROWSER=chrome` uses your logged-in browser |
| Job failed half-way | `python -m clipszone.cli --resume JOB_ID` (or **Resume** in the web app) reuses the downloads, analysis, transcripts and finished clips |
| Same video again | Transcripts are cached per video, so it is never transcribed twice |
| Your own file | Upload in the browser or pass a file to the command line |

## Quick start

Requires Python 3.10+, **ffmpeg** (with libass, which standard builds include) and **Deno**
(`winget install DenoLand.Deno` / `brew install deno`). YouTube now hides its video links behind a
JavaScript puzzle; yt-dlp solves it with Deno. Without it some downloads fail with HTTP 403.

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
| `shafayat` | skslayed | beat-synced phonk movie edits, 13–19 s, hard 20 s cap, one hook line, hook first, sentence title with one 💀/🔥, `Shafa` watermark |
| `gtaplay` | streamer | facecam must stay visible, Anton hook font, swears bleeped, hook first, 60 fps, streamer title formula |

```bash
python -m clipszone.cli https://www.youtube.com/@channel --profile shafayat
```

In the web app, pick it under **Channel profile**. A profile sits on top of the preset,
including the tuning from the channel study, and flags like `--censor` or `--music` still
override the profile. To add a channel, copy a file in `profiles/` and edit its `overrides`
(any style setting, with `caption` and `hook` as nested settings).

To pin a streamer's facecam once (useful when they look away or use overlays):

```bash
python -m clipszone.facecam gtaplay path/to/one_of_their_streams.mp4
```

It finds the facecam and saves it as `facecam_rect` in the profile. Set it by hand with
`--rect x,y,w,h` (fractions of the frame, e.g. `--rect 0.72,0.04,0.26,0.3`).

### Optional: original voiceover (free, local)

`--voiceover auto` (or **Voiceover** in the web app, or `"voiceover": "kokoro"` in a
profile) adds three short spoken lines written from the clip: a hook over the opening,
context after the set-up starts, and a payoff line just before the moment. The clip's
audio ducks under the voice. It uses [Kokoro](https://github.com/thewh1teagle/kokoro-onnx)
or [Piper](https://github.com/OHF-Voice/piper1-gpl); neither is installed by default.
See `assets/voices/README.md` for the two-minute setup. Without them, clips render as
usual and the job says what is missing.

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
| `CLIPSZONE_WHISPER_MODEL` | `small` | `tiny` / `base` / `small` / `medium` / `large-v3` / `off`; used for the clips that get rendered |
| `CLIPSZONE_WHISPER_SCREEN_MODEL` | `base` | cheaper model for screening candidate moments (set to the same as above to use one model) |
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
| `CLIPSZONE_CACHE` | `./data/cache` | transcript cache |
| `CLIPSZONE_YT_RETRIES` / `CLIPSZONE_YT_RETRY_WAIT` | `3` / `6` | yt-dlp attempts and first wait (seconds, doubles each time) |
| `CLIPSZONE_FACE_DETECTOR` | `yunet` | `yunet` or the older `haar` |
| `CLIPSZONE_FACE_MATCH_DOWNLOAD` | `1` | `0` stops the one-time SFace download (skslayed tail matching) |
| `CLIPSZONE_VOICES` | `./assets/voices` | Kokoro / Piper voice models |

### Your own sound effects

ClipsZone makes its own whoosh, boom, rewind and pop sounds. To use meme sounds you have
the rights to instead, put them in the `sfx/` folder named `boom`, `whoosh`, `rewind` or
`pop` (`.wav`, `.mp3`, `.ogg`, `.m4a` or `.flac`), for example `sfx/boom.mp3`.
Set `CLIPSZONE_SFX` to use another folder.

### Music

Every clip gets music that fits it, with nothing to download: when `music/<mood>/` is
empty, ClipsZone writes its own **original, copyright-free** track for that mood (phonk,
hype, sad, funny, epic, chill, suspense; 4 variations each, made on your PC, about 1 MB
each). Most styles pick the mood **per clip** from what's said and how hyped it is, so a sad
moment gets the sad bed and a funny one the funny bed; streamer and podcast clips only get
music when the moment clearly has a mood. Your own tracks in `music/<mood>/` always win
(see [music/README.md](music/README.md)). `--music <mood>` forces one, `--music none` turns
it off, and `CLIPSZONE_GENERATE_MUSIC=0` turns the generated tracks off.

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
        │  YouTube captions, or Whisper base on windows without words (cached per video)
        │  judge (built-in / Ollama / Claude) → hook, title, hashtags
        │  Whisper small on the clips that get rendered → accurate captions
        ▼
reframe (YuNet faces → split / crop / blur-fit) → ASS karaoke captions
        → optional: hook-first re-cut, beat edit, local TTS voiceover
        → ffmpeg: grade, push-in, punch zooms, shake/flash, SFX, ducked music, −14 LUFS,
          1080×1920 H.264 (30 or 60 fps)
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
| `clipszone/styles.py` | the edit presets + research-profile tuning |
| `clipszone/profiles.py`, `profiles/` | per-channel profiles |
| `clipszone/facecam.py` | find and save a streamer's facecam box |
| `clipszone/beatedit.py` | skslayed beat-synced edits |
| `clipszone/story.py` | story edits: picks the moments, chat card + label, transitions |
| `clipszone/fx.py` | funny/hype layer: impact freeze, instant replay, viewer comment stickers |
| `clipszone/humor.py` | comedy timing: moment kind, SFX + music-cue recipes, moment hooks, per-clip variety |
| `clipszone/annotate.py` | red circle + arrow on the action |
| `clipszone/voiceover.py` | optional local TTS voiceover |
| `clipszone/music.py` | music library: deterministic picks + licence credits |
| `clipszone/musicgen.py` | ClipsZone's own copyright-free music, synthesised per mood |
| `clipszone/pipeline.py` | job orchestration, re-render |
| `clipszone/server.py`, `web/` | FastAPI backend + single-page UI |
| `tools/analyze_channels.py` | the 100-channel style study |

## Tests

```bash
python -m pytest
```

The 116 tests (one is skipped unless the Kokoro voice model is installed) cover signal
parsing, clip selection, captions, emoji, censoring, jump cuts, chunked audio analysis,
auto style, the built-in and Ollama judges, profiles and titles, music tracking, facecam
detection, the edit effects, hook-first, voiceover, beat edits, story edits, the impact/replay/comment layer, comedy timing and variety, the speech-quality check,
centring on the chat moment, labels and circles, retries, the transcript
cache, resuming, the command line, and full end-to-end renders.

## Use it responsibly

Clip channels you own, have permission for (many streamers run clipping programs), or
otherwise have the rights to use. Movie and series clips and copyrighted music are
frequently claimed through Content ID.
