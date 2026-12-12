# Music beds

**You don't need to add anything.** When a mood folder is empty, ClipsZone writes its own
original track for that mood (4 variations each of phonk, Brazilian funk, hype, sad, funny,
epic, chill and suspense). They are synthesised on your PC from scratch, so they are copyright-free and
won't get Content ID claims. The upload `.txt` credits them as ClipsZone's own music. Turn
this off with `CLIPSZONE_GENERATE_MUSIC=0`.

Most styles pick the mood **per clip** ("auto"): a sad moment gets the sad bed, a funny
one the funny bed, a scary one suspense, a hype one the trap bed. Streamer and podcast clips
only get music when the moment clearly has a mood. Force one with `--music <mood>`.

Your own tracks always win over the generated ones:

Drop audio files (`.mp3 .wav .m4a .ogg .flac`) into a mood folder. A style picks a track
from its folder, sets it well under the voice, and ducks it whenever someone talks.

The pick is not random: the same video and clip number always get the same track, and the
clips of one video rotate through the folder. Each clip records which track it used (in the
job and in the clip's upload `.txt`). If a style wants music and its folder is empty, the job
warns loudly and renders without music.

**Credits:** put a `LICENSES.txt` in the mood folder, one line per track, for example
`monkeys_spinning.mp3: "Monkeys Spinning Monkeys" Kevin MacLeod (incompetech.com) CC BY 4.0`.
The credit line is added to the clip's upload description automatically.

| Folder   | Used by style        | What clipping channels typically use                    |
|----------|----------------------|---------------------------------------------------------|
| `phonk/` | Hype Edit            | drift phonk / "aggressive phonk" for clutch plays, sports |
| `sad/`   | Movie / Series       | slowed + reverb, piano, emotional ambient               |
| `funny/` | Funny / Meme         | goofy ukulele / pizzicato tracks (Kevin MacLeod style)   |
| `epic/`  | auto: motivational, heroic | orchestral trailer hits                     |
| `hype/`  | auto: hype moments   | trap: fast hats, 808, claps                             |
| `suspense/` | auto: scary, tense | dark drones, heartbeat, ticking                       |
| `chill/` | auto: calm, cooking, travel | lo-fi beats                                  |

**Use only tracks you're licensed to use.** Some safe sources:
- YouTube Audio Library (free, cleared for YouTube): studio.youtube.com → Audio library
- Kevin MacLeod / incompetech: free under CC-BY, so credit him in the description
- Paid libraries with a Content ID whitelist, e.g. Epidemic Sound, Uppbeat or Artlist
- To use a **popular copyrighted song** the way big channels do, export the clip without
  music and add the song from the YouTube Shorts editor's licensed sound library when you
  upload. Burned-in copyrighted music gets Content ID claims (revenue goes to the label, or
  the Short is blocked).
