# How YouTube clipping works: what ClipsZone copies from the top channels

This is the playbook ClipsZone is built on. It has two layers:

1. **Compiled findings.** This file collects public creator and tool documentation with
   the conventions you can see on the big clipping channels. Sources are at the bottom.
2. **Measured findings.** `tools/analyze_channels.py` finds about 100 of the biggest
   clipping channels (streamer, movie and series, podcast, anime, sports). It downloads
   their most-viewed Shorts and *measures* length, editing pace, loudness, layout,
   caption position, title patterns and background music (detected from the audio: beat,
   tempo, bass-heavy or ambient; plus songs credited in descriptions). It
   writes `research/report.md` and `research/style_profile.json`, and ClipsZone then
   tunes its presets from those numbers automatically.

> **Measured study (December 2026): 48 clipping channels, 213 Shorts.** The second run,
> with the improved search, found 62 channels. 14 of them, checked by hand, turned out to
> post their own content and are listed in `research/exclude.txt`. Full numbers are in
> `research/report.md`.
>
> | | Streamer | Podcast | Movie/TV | Anime edits | Sports |
> |---|---|---|---|---|---|
> | Channels / Shorts | 19 / 87 | 9 / 41 | 7 / 32 | 8 / 28 | 5 / 25 |
> | Typical length (middle half) | 25–56 s | 23–40 s | 17–31 s | 11–38 s | 20–35 s |
> | Cuts per second | 0.02 | 0.19 | 0.22 | 0.6 | 0.09 |
> | Split / crop / blurred letterbox | 33 / 31 / 36% | 12 / 71 / 17% | 9 / 50 / 41% | 11 / 50 / 39% | 20 / 76 / 4% |
> | Caption height (0 = top) | 0.49 | 0.61 | 0.56 | 0.56 | 0.49 |
> | Background music | 33% | 7% | 41% | 57% | 36% |
> | Bass-heavy (phonk/trap) | 14% | 0% | 19% | 50% | 16% |
> | Emoji in title | 44% | 24% | 62% | 21% | 44% |
>
> - **Streamer clips are barely edited:** one continuous moment, with captions and sometimes
>   a facecam split, and no music in two out of three.
> - **Podcast clips** are short (about 30 s), full-screen on the speaker, with captions a
>   little below the middle and almost never music.
> - **Anime edits** are the opposite: fast cuts (one every 1.7 s), and half of them use
>   bass-heavy phonk.
> - **Captions** sit around the middle of the screen in every niche, not at the bottom.
> - **Titles** run about 50 characters. They often end in a reaction emoji (😭 💀 🥶 🔥 👀) and
>   rarely use "Part N". The most common hashtags besides #shorts are #twitch, #kick,
>   #clips, #viral, #fyp and #edit.
> - **Music** could not be named: only 1% of Shorts credit a song. The numbers above come
>   from listening to the audio.
>
> ClipsZone's presets take their length, caption height, music, title length, title-emoji
> rate and hashtags from these numbers (`research/style_profile.json`).

---

## 1. How the clipping business works

- **Streamer clipping.** Big streamers (Kick, Twitch, YouTube Live) stream 4–10 hours a
  day. Clippers cut the 15–60 s moments that work on their own and post them as Shorts,
  TikToks or Reels. Many streamers run clipping programs and pay per view, because clips
  are their main discovery channel. A Kotaku analysis of Twitch's top clips found that
  the game played barely matters; **the personality and the moment** do.
- **Movie / series clipping.** Channels post 30–90 s scenes, often numbered as
  "Part 1, Part 2…", over a blurred copy of the frame with a big title on top. Content ID
  claims are common, so the revenue often goes to the studio. You need rights or a
  licence for this niche.
- **Podcast / talking-head clipping.** Single hot takes or stories, face-tracked to 9:16,
  with huge word-by-word captions (the "Hormozi" look).

## 2. How clippers find the moment (and how ClipsZone automates it)

| What humans look at | ClipsZone signal | Weight |
|---|---|---|
| YouTube "Most replayed" graph above the seek bar | `heatmap` from yt-dlp | 0.34 |
| Chat exploding ("KEKW", "LMAO", 💀, "CLIP IT") | live-chat replay rate vs. the local baseline, emote/keyword boosts, shifted back ~6 s for chat delay | 0.24 |
| Comments quoting a timestamp ("4:32 bro 💀") | timestamp parser, weighted by likes | 0.08 |
| Screaming, laughing, hype | loudness above the rolling 60 s median, burstiness, spectral flux | 0.18 |
| What is said ("no way", "bro", laughter, "here's why") | transcript keyword and speech-rate curve | 0.16 |
| Editor's judgement | optional **Claude** pass: scores every candidate, trims it, writes the hook, title and hashtags | blended 70/30 |

The weights are renormalised over the signals that exist. A local file only has audio
and transcript; a past livestream usually has all five.

**Cut rules** (from clipper practice and the retention advice in the sources):
- Start **a few seconds before** the moment so there is set-up. Chat reacts *after* the
  event, so tools backdate the cut (Opus Clip uses about 30 s). ClipsZone puts the peak
  50–80% of the way into the clip and never in the first 3 s.
- End **right after the payoff**. A tight ending gets rewatches, and rewatches count as
  retention.
- Snap cuts to sentence boundaries (from word timings) so nobody is cut off mid-word.
- Keep one idea per Short. vidIQ's advice is "one idea, one payoff, under 60 s" with a
  fresh hook. Opus's advice is to drop slow intros and start in the middle.
- **Length**: Shorts can run up to 3 minutes since Oct 2024, but most guides land on
  **15–35 s for reactions and memes and 30–60 s for stories and scenes**. Piktochart
  reports an average Short length of about 33 s. Guides also stress that completion
  rate beats length: a 30 s Short with 85% retention beats a 60 s one with 50%.

## 3. Edit pattern, niche by niche

| | Streamer clip | Podcast / talking head | Movie / series | Meme / funny | Hype edit |
|---|---|---|---|---|---|
| Framing | facecam on top (~40%), gameplay below; or face-tracked crop | face-tracked 9:16 crop, re-centred per shot | 16:9 scene letterboxed over a **blurred, darkened copy** | crop or blur | centre crop |
| Captions | 2–3 words, ALL CAPS, white with thick black outline, **yellow** active word | **1–2 huge words**, white plus **green/yellow** active word, pop-in scale animation | small clean subtitles, sentence case, lower third | cartoon font, colour pops | condensed caps, few words |
| Hook text | white box with black text for 2–3 s ("HE ACTUALLY DID IT") | short question / claim for 2–3 s | big condensed title for the **whole clip** ("Part 1") | coloured box | big condensed title |
| Motion | punch-in zoom on the peak | punch-in on emphasis words | none (scene speaks) | zoom + boom | punch-ins on beats |
| SFX | whoosh in, **bass boom / vine-boom** on the punchline | whoosh | none | boom, record scratch | whoosh, hits |
| Music | usually none (stream audio) or a low bed | none | **slowed/sad or dark phonk** bed | goofy ukulele/pizzicato | **drift phonk** |
| Loudness | about −14 LUFS (YouTube's normalisation target) | ← | ← | ← | ← |

Each column is a preset in `clipszone/styles.py`.

## 4. Fonts

What creators and caption tools say is in use:

| Look | Font actually used | ClipsZone bundles (free licence) |
|---|---|---|
| Podcast / "Hormozi" captions | **Montserrat ExtraBold/Black**, the default in most caption tools | Montserrat Black + ExtraBold |
| MrBeast-style / meme captions | **Komika Axis** (freeware, restrictive licence) | Luckiest Guy, Bangers (similar comic-bold look) |
| Movie titles, "Part 1" | Anton, Bebas Neue, Impact-style condensed | Anton, Bebas Neue |
| Clean subtitles | Poppins / Inter / Arial Black | Poppins ExtraBold/Black |
| "The Bold Font" | one 2024 font list names it; no evidence it is common in clipping | not bundled |

The shared traits are heavy weight (800–900), a **thick black outline** (6–8 px at
1080p), a slight drop shadow, ALL CAPS for hype content, one highlighted word, and a
position at **60–75% of frame height**. That keeps captions clear of the title at the top
and YouTube's UI at the bottom.

## 5. Music: what's used, and what's safe

| Niche | Typical music | Copyright reality |
|---|---|---|
| Edits, sports, clutch plays | **Drift phonk** (artists such as Kordhell, Ghostface Playa, KUTE) | Most phonk is copyrighted and Content-ID registered. Use the licensed Shorts sound library or a stock licence (Epidemic, Uppbeat, Artlist) |
| Funny / memes | goofy library music; **"Monkeys Spinning Monkeys" (Kevin MacLeod)** is one of the most-used tracks on short-form video | MacLeod's catalogue is **CC-BY**: free with credit. Re-uploaded copies can still trigger false Content ID matches |
| Movie / series | slowed + reverb versions of sad pop songs, piano, dark ambient | usually copyrighted: claims are likely |
| Streams | the stream's own audio | the streamer's own music may be claimed |

ClipsZone **does not ship copyrighted music**. Put licensed tracks in `music/<mood>/`. To
use a trending copyrighted sound like the big channels do, add it in the YouTube Shorts
editor at upload: those sounds are licensed for Shorts. The whoosh and boom effects are
synthesised from scratch (`clipszone/sfx.py`), so they are copyright-free.

## 6. Titles and packaging

The measured study fills this in with title length, emoji use, CAPS share, "Part N" use,
top words and hashtags. Common conventions:
- Lead with the reaction or the claim, not the context ("He Really Said This On Stream 💀").
- Put the creator's name in the title or as the first hashtag. People search for the
  streamer, not the clipper.
- Use 2–5 hashtags: `#shorts`, the creator's name, the niche, and the show or game.

---

### Sources
- [Best Caption Fonts for YouTube Shorts (2026)](https://blitzcutai.com/blog/best-caption-fonts-youtube-shorts-2026)
- [Best Font For YouTube Shorts In 2026 – ZapCap](https://zapcap.ai/blog/best-font-for-youtube-shorts-in-year)
- [How to make captions like MrBeast – Submagic](https://www.submagic.co/blog/how-to-make-captions-like-mrbeast)
- [YouTube Shorts caption & subtitle best practices – Opus](https://www.opus.pro/blog/youtube-shorts-caption-subtitle-best-practices)
- [18 Best YouTube Shorts Fonts – Virlo](https://virlo.ai/blog/youtube-shorts-fonts)
- [Twitch's most watched clips have almost nothing to do with games – Kotaku](https://kotaku.com/twitchs-most-watched-clips-have-almost-nothing-to-do-wi-1842038158)
- [Charting Twitch chat velocity – DEV](https://dev.to/devil_scrapes/charting-twitch-chat-velocity-hype-curve-analysis-for-esports-vods-5fbc)
- [Clip the moments your live chat exploded – Opus](https://www.opus.pro/mcp/inspiration/clip-the-moments-your-live-chat-exploded)
- [Using chat emotes as signals for content themes – Twitch](https://medium.com/twitch-news/using-chat-emotes-as-signals-for-content-themes-13c31d4a0f74)
- [How the YouTube Shorts algorithm works in 2026 – vidIQ](https://vidiq.com/blog/post/youtube-shorts-algorithm/)
- [How to get more views on YouTube Shorts – vidIQ](https://vidiq.com/blog/post/get-more-views-youtube-shorts/)
- [Ideal YouTube Shorts length & format for retention – Opus](https://www.opus.pro/blog/ideal-youtube-shorts-length-format-retention)
- [How long should YouTube Shorts be? – Piktochart](https://piktochart.com/blog/how-long-youtube-shorts/)
- [Hook engineering: the first 3 seconds – DEV](https://dev.to/bulkdl/hook-engineering-the-science-of-the-first-3-seconds-in-short-form-video-2026-2jp9)
- [YouTube Content ID and royalty-free music – incompetech](https://incompetech.com/music/royalty-free/youtube-contentid.html)
- [How a catchy tune became the soundtrack to TikTok's silliest videos – NPR/OPB](https://www.opb.org/article/2024/09/25/how-a-catchy-tune-became-the-soundtrack-to-tiktok-s-silliest-videos/)
- [What is phonk music? – Uppbeat](https://uppbeat.io/blog/music/what-is-phonk-music)
- [Content ID music guide 2026 – Foxi Music](https://www.foximusic.com/blog/de/content-id-musikleitfaden-monetarisierung/)
