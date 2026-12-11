"""Study the top clipping channels and measure how they edit.

Finds ~100 of the biggest Shorts clipping channels (streamer clips, movie/series
clips, podcast clips, anime, sports), downloads a sample of their most-viewed
Shorts in low resolution and measures:

  * clip length                     * cuts per second (editing pace)
  * loudness (LUFS)                 * layout: split-screen / blurred letterbox / full crop
  * where captions sit on screen    * background music: detected from the audio (beat, tempo,
                                      bass-heavy = phonk/trap style), plus song names credited
                                      in the description or by YouTube
  * title patterns: length, CAPS, emoji, hashtags, "Part N", most common words

Writes:
  research/report.md           human-readable findings
  research/channels.json       raw per-channel / per-short measurements
  research/style_profile.json  numbers ClipsZone uses to tune its presets

Usage (run on a machine that can reach YouTube):
  python tools/analyze_channels.py                       # 100 channels x 5 shorts
  python tools/analyze_channels.py --channels 30 --shorts 3
  python tools/analyze_channels.py --seed my_channels.txt  # your own list, one URL per line
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import re
import statistics
import subprocess
import sys
import tempfile
import urllib.parse

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from clipszone.signals import music as music_detect  # noqa: E402
from clipszone.signals.scenes import detect_scenes  # noqa: E402
from clipszone.youtube import _ydl  # noqa: E402

# Search queries per niche. The "short videos" filter (sp=EgIYAQ) keeps results under 4 minutes.
NICHES = {
    "streamer": ["streamer clips", "twitch clips funny", "kick stream clips", "kai cenat clips",
                 "ishowspeed clips", "xqc clips", "adin ross clips", "streamer funny moments shorts",
                 "jynxzi clips", "caseoh clips"],
    "movie": ["movie clips shorts", "movie scenes part 1", "series clips shorts", "tv show clips",
              "best movie scenes shorts", "netflix series clips", "sitcom clips shorts"],
    "podcast": ["podcast clips", "podcast shorts", "interview clips shorts", "motivation podcast clips"],
    "anime": ["anime clips shorts", "anime edit shorts"],
    "sports": ["football edit shorts", "nba clips shorts", "boxing clips shorts"],
}
SHORTS_FILTER = "EgIYAQ%3D%3D"
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
# Channels that post their own content are not clippers: skip them unless --include-official.
OFFICIAL = re.compile(
    r"^\W*(netflix|hbo|max|disney|pixar|marvel|dc|warner|universal|paramount|sony pictures|lionsgate|a24|"
    r"prime video|amazon|hulu|peacock|apple tv|fox|nbc|cbs|abc|bbc|itv|cnn|espn|tnt|dazn|"
    r"nba|nfl|mlb|nhl|ufc|wwe|fifa|uefa|premier league|laliga|bundesliga|serie a|"
    r"movieclips|rotten tomatoes|imdb|ign|crunchyroll|funimation|toho)\b"
    r"|\b(vevo|official)\b|\s-\s*topic$", re.I)
# Studio-owned channels whose names look like clip channels.
KNOWN_OFFICIAL = {"movieclips", "movieclips trailers", "movieclips classic trailers", "fandango", "fandangomovieclips",
                  "netflix is a joke", "still watching netflix", "house of highlights", "nba on tnt", "espn fc"}
# Creators named in the search queries: their own channels are the source, not clippers.
CREATORS = re.compile(r"\b(kai cenat|ishowspeed|speed|xqc|adin ross|jynxzi|caseoh)\b", re.I)
CLIPPER = re.compile(r"clip|moment|highlight|daily|best of|fan|edit|archive|vault|unofficial|"
                     r"shorts|compilation|reacts?|tv\b", re.I)
SONG_CREDIT = re.compile(r"(?im)^[^\S\n]*(?:[🎵🎶♪♫]+\s*(?:(?:music|song|sound|track|audio|bgm)\s*[:\-–]?\s*)?|"
                         r"(?:music|song|sound|track|audio|bgm|beat)\s*(?:used|by|credit)?\s*[:\-–]\s*)(.{3,80})$")
STOP = set("the a an and or of to in on for is it i you he she they we this that my your his her with "
           "at be was are when what how why so not no just from by as me his him".split())


# ----------------------------------------------------------------- discovery
def search(query: str, n: int) -> list[dict]:
    url = ("https://www.youtube.com/results?search_query=" + urllib.parse.quote(query)
           + "&sp=" + SHORTS_FILTER)
    try:
        with _ydl(extract_flat="in_playlist", playlistend=n) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:  # noqa: BLE001
        print(f"  search failed for {query!r}: {e}")
        return []
    return [e for e in (info or {}).get("entries") or [] if e]


def is_official(name: str) -> bool:
    """Brand/studio/league channels and the streamers' own channels are not clippers."""
    if name.strip().lower() in KNOWN_OFFICIAL:
        return True
    if CLIPPER.search(name):
        return False
    return bool(OFFICIAL.search(name) or CREATORS.search(name))


def discover(n_channels: int, per_query: int, include_official: bool = False) -> list[dict]:
    chans: dict[str, dict] = {}
    for niche, queries in NICHES.items():
        for q in queries:
            print(f"search [{niche}] {q}")
            for e in search(q, per_query):
                cid = e.get("channel_id") or e.get("uploader_id")
                if not cid:
                    continue
                c = chans.setdefault(cid, {"id": cid, "name": e.get("channel") or e.get("uploader"),
                                           "url": e.get("channel_url") or f"https://www.youtube.com/channel/{cid}",
                                           "niches": collections.Counter(), "hits": 0, "views": 0})
                c["niches"][niche] += 1
                c["hits"] += 1
                c["views"] += e.get("view_count") or 0
    ranked = [c for c in chans.values() if include_official or not is_official(c["name"] or "")]
    skipped = len(chans) - len(ranked)
    if skipped:
        print(f"\nskipped {skipped} official / creator-owned channels (use --include-official to keep them)")
    ranked.sort(key=lambda c: (c["hits"] * (2 if CLIPPER.search(c["name"] or "") else 1), c["views"]),
                reverse=True)
    for c in ranked:
        c["niche"] = c["niches"].most_common(1)[0][0]
        c["niches"] = dict(c["niches"])
    # keep the niche mix balanced: round-robin across niches
    by_niche: dict[str, list] = collections.defaultdict(list)
    for c in ranked:
        by_niche[c["niche"]].append(c)
    out, i = [], 0
    while len(out) < n_channels and any(by_niche.values()):
        k = list(NICHES)[i % len(NICHES)]
        if by_niche[k]:
            out.append(by_niche[k].pop(0))
        i += 1
    return out


def channel_top_shorts(url: str, n: int) -> list[dict]:
    try:
        with _ydl(extract_flat="in_playlist", playlistend=60) as ydl:
            info = ydl.extract_info(url.rstrip("/") + "/shorts", download=False)
    except Exception as e:  # noqa: BLE001
        print(f"  cannot list shorts: {e}")
        return []
    entries = [e for e in (info or {}).get("entries") or [] if e and e.get("id")]
    entries.sort(key=lambda e: e.get("view_count") or 0, reverse=True)
    return entries[:n]


# ----------------------------------------------------------------- measuring
def loudness_lufs(path: pathlib.Path) -> float | None:
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "info", "-i", str(path), "-vn", "-af",
                        "ebur128", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    return float(m[-1]) if m else None


def frame_stats(path: pathlib.Path, dur: float) -> dict:
    """Layout + caption position heuristics from a few grayscale frames."""
    w, h = 108, 192
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-vf",
                          f"fps={min(4, 12 / max(dur, 1)):.3f},scale={w}:{h}", "-f", "rawvideo",
                          "-pix_fmt", "gray", "-"], capture_output=True).stdout
    n = len(raw) // (w * h)
    if n == 0:
        return {}
    fr = np.frombuffer(raw[: n * w * h], np.uint8).reshape(n, h, w).astype(float)
    gy = np.abs(np.diff(fr, axis=1)).mean(axis=0)          # vertical gradients
    gx = np.abs(np.diff(fr, axis=2)).mean(axis=0)
    edges = (gy[:, :-1] + gx[:-1, :])
    rows = edges.mean(axis=1)
    top, mid, bot = rows[: h // 5].mean(), rows[2 * h // 5: 3 * h // 5].mean(), rows[-h // 5:].mean()
    # Full-width horizontal seams that persist across frames (panel / letterbox edges).
    line = np.abs(np.diff(fr.mean(axis=0), axis=0)).mean(axis=1)
    strong = np.where(line > np.median(line) * 6)[0] / h
    upper = [y for y in strong if 0.15 < y < 0.45]
    lower = [y for y in strong if 0.55 < y < 0.85]
    # Blurred letterbox: soft top+bottom with a sharp middle, or two seams mirrored
    # around the centre (top and bottom edge of the 16:9 picture).
    def soft_outside(a: float, b: float) -> bool:
        ia, ib = int(a * len(rows)), int(b * len(rows))
        inside = rows[ia:ib].mean() if ib > ia else 0
        outside = np.concatenate([rows[:ia], rows[ib:]]).mean()
        return outside < inside * 0.6
    # a 16:9 picture shown full-width covers ~32% of a 9:16 frame (y 0.34-0.66)
    mirrored = any(abs((1 - a) - b) < 0.05 and a < 0.37 and soft_outside(a, b)
                   for a in upper for b in lower)
    blur_fit = (top + bot) / 2 < mid * 0.45 or mirrored
    # Split screen: one seam across the full width somewhere in 30-60% height.
    split = any(0.3 < y < 0.6 for y in strong)
    # Caption band: rows with lots of fine, high-contrast horizontal detail that persists
    # (bright text with dark outline). Report the strongest band outside the very edges.
    contrast = (fr.max(axis=0) - fr.min(axis=0)).mean(axis=1)[: len(rows)]
    text_score = rows * (contrast / (contrast.max() + 1e-6))
    lo, hi = int(h * 0.08), int(h * 0.92)
    cap_y = (int(np.argmax(text_score[lo:hi])) + lo) / h
    return {"layout": "blur_fit" if blur_fit else ("split" if split else "full_crop"),
            "caption_y": round(cap_y, 2)}


def measure_short(e: dict, tmp: pathlib.Path) -> dict | None:
    url = e.get("url") or f"https://www.youtube.com/shorts/{e['id']}"
    opts = {"format": "bv*[height<=480]+ba/b[height<=480]/worst", "merge_output_format": "mp4",
            "outtmpl": str(tmp / "%(id)s.%(ext)s")}
    try:
        with _ydl(**opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as ex:  # noqa: BLE001
        print(f"    skip {e.get('id')}: {ex}")
        return None
    files = list(tmp.glob(f"{info['id']}.*"))
    if not files:
        return None
    f = files[0]
    dur = float(info.get("duration") or 0)
    try:
        cuts = detect_scenes(f, threshold=0.3)
        res = {
            "id": info["id"], "title": info.get("title", ""), "views": info.get("view_count"),
            "likes": info.get("like_count"), "duration": dur,
            "cuts_per_sec": round(len(cuts) / dur, 3) if dur else None,
            "lufs": loudness_lufs(f),
            "track": info.get("track"), "artist": info.get("artist") or info.get("creator"),
            "credited_songs": song_credits(info.get("description") or ""),
            **{f"music_{k}" if k != "music" else k: v for k, v in music_detect.analyse_file(f).items()},
            "tags": info.get("tags") or [],
            "hashtags": re.findall(r"#\w+", (info.get("description") or "") + " " + info.get("title", "")),
            **frame_stats(f, dur),
        }
    finally:
        f.unlink(missing_ok=True)
    return res


def song_credits(description: str) -> list[str]:
    out = []
    for m in SONG_CREDIT.finditer(description):
        name = re.sub(r"https?://\S+|#\w+", "", m.group(1)).strip(" -–:|")
        if len(name) >= 3 and not re.fullmatch(r"(?i)original (audio|sound|music).*|n/?a|none", name):
            out.append(name)
    return out[:3]


def music_label(m: dict) -> str:
    if m.get("track"):
        return f"{m.get('artist') or '?'} - {m['track']}"
    if m.get("music") is None:
        return "?"
    if not m.get("music"):
        return "none"
    if not m.get("music_beat"):
        return "ambient/score"
    kind = "bass-heavy" if m.get("music_bass_heavy") else "beat"
    return f"{kind} {m.get('music_bpm')}bpm"


# ----------------------------------------------------------------- report
def pct(xs, q):
    xs = [x for x in xs if x is not None]
    return round(float(np.percentile(xs, q)), 2) if xs else None


def summarize(shorts: list[dict]) -> dict:
    if not shorts:
        return {}
    titles = [s["title"] for s in shorts]
    words = collections.Counter(w for t in titles for w in re.findall(r"[a-z']+", t.lower()) if w not in STOP and len(w) > 2)
    music = collections.Counter(f"{s['artist']} - {s['track']}" for s in shorts if s.get("track"))
    music.update(c for s in shorts if not s.get("track") for c in s.get("credited_songs", []))
    heard = [s for s in shorts if s.get("music") is not None]
    with_music = [s for s in heard if s.get("music")]
    beats = [s for s in with_music if s.get("music_beat")]
    tags = collections.Counter(h.lower() for s in shorts for h in s.get("hashtags", []))
    layouts = collections.Counter(s.get("layout") for s in shorts if s.get("layout"))
    return {
        "n": len(shorts),
        "duration": {"p25": pct([s["duration"] for s in shorts], 25), "median": pct([s["duration"] for s in shorts], 50),
                     "p75": pct([s["duration"] for s in shorts], 75)},
        "cuts_per_sec_median": pct([s.get("cuts_per_sec") for s in shorts], 50),
        "lufs_median": pct([s.get("lufs") for s in shorts], 50),
        "caption_y_median": pct([s.get("caption_y") for s in shorts], 50),
        "layouts": {k: round(v / len(shorts), 2) for k, v in layouts.items()},
        "music_attributed_share": round(sum(1 for s in shorts if s.get("track")) / len(shorts), 2),
        "music_share": round(len(with_music) / len(heard), 2) if heard else None,
        "music_beat_share": round(len(beats) / len(heard), 2) if heard else None,
        "music_ambient_share": round((len(with_music) - len(beats)) / len(heard), 2) if heard else None,
        "music_bass_heavy_share": round(sum(bool(s.get("music_bass_heavy")) for s in heard) / len(heard), 2)
        if heard else None,
        "music_bpm": {"p25": pct([s.get("music_bpm") for s in beats], 25),
                      "median": pct([s.get("music_bpm") for s in beats], 50),
                      "p75": pct([s.get("music_bpm") for s in beats], 75)},
        "music_credited_share": round(sum(bool(s.get("track") or s.get("credited_songs")) for s in shorts)
                                      / len(shorts), 2),
        "top_music": music.most_common(25),
        "title": {
            "avg_len": round(statistics.mean(len(t) for t in titles), 1),
            "emoji_share": round(sum(bool(EMOJI.search(t)) for t in titles) / len(titles), 2),
            "caps_word_share": round(statistics.mean(
                (sum(w.isupper() and len(w) > 1 for w in t.split()) / max(len(t.split()), 1)) for t in titles), 2),
            "part_n_share": round(sum(bool(re.search(r"\bpart\s*\d", t, re.I)) for t in titles) / len(titles), 2),
            "question_share": round(sum("?" in t for t in titles) / len(titles), 2),
            "top_words": words.most_common(30),
        },
        "top_hashtags": tags.most_common(20),
    }


def _p(x) -> str:
    return "?" if x is None else f"{int(round(x * 100))}%"


def music_lines(s: dict) -> list[str]:
    if s.get("music_share") is None:
        return ["- Background music: not measured"]
    bpm = s.get("music_bpm") or {}
    return [f"- Background music (detected from audio): in {_p(s['music_share'])} of shorts - "
            f"with a beat {_p(s['music_beat_share'])}, ambient/score {_p(s['music_ambient_share'])}, "
            f"bass-heavy (phonk/trap) {_p(s['music_bass_heavy_share'])}",
            f"- Music tempo: p25 {bpm.get('p25')} / median {bpm.get('median')} / p75 {bpm.get('p75')} BPM",
            f"- Song named by YouTube or in the description: {_p(s.get('music_credited_share'))}"]


def write_report(channels: list[dict], out: pathlib.Path) -> dict:
    all_shorts = [s for c in channels for s in c.get("shorts", [])]
    by_niche: dict[str, list] = collections.defaultdict(list)
    for c in channels:
        by_niche[c["niche"]].extend(c.get("shorts", []))
    profile = {"overall": summarize(all_shorts), "niches": {k: summarize(v) for k, v in by_niche.items()}}
    (out / "style_profile.json").write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")
    (out / "channels.json").write_text(json.dumps(channels, indent=2, ensure_ascii=False, default=str), encoding="utf-8")

    lines = ["# Clipping channel study (measured)", "",
             f"Channels analysed: **{len(channels)}**, Shorts measured: **{len(all_shorts)}**", ""]
    for name, s in [("All niches", profile["overall"])] + [(k, v) for k, v in profile["niches"].items()]:
        if not s:
            continue
        lines += [f"## {name} ({s['n']} shorts)", "",
                  f"- Length: p25 {s['duration']['p25']}s / median {s['duration']['median']}s / p75 {s['duration']['p75']}s",
                  f"- Editing pace: {s['cuts_per_sec_median']} cuts per second (median)",
                  f"- Loudness: {s['lufs_median']} LUFS (median)",
                  f"- Caption height: {s['caption_y_median']} of frame height (0 = top)",
                  f"- Layouts: {s['layouts']}",
                  *music_lines(s),
                  f"- Titles: avg {s['title']['avg_len']} chars, emoji in {int(s['title']['emoji_share'] * 100)}%, "
                  f"'Part N' in {int(s['title']['part_n_share'] * 100)}%, questions {int(s['title']['question_share'] * 100)}%",
                  "- Top title words: " + ", ".join(w for w, _ in s["title"]["top_words"][:15]),
                  "- Top hashtags: " + ", ".join(h for h, _ in s["top_hashtags"][:12]),
                  "- Credited songs (YouTube or description):"]
        lines += [f"  - {m} ({n})" for m, n in s["top_music"][:12]] or ["  - none found"]
        lines += [""]
    lines += ["## Channels", ""] + [f"- [{c['name']}]({c['url']}) - {c['niche']}, "
                                    f"{len(c.get('shorts', []))} shorts measured" for c in channels]
    (out / "report.md").write_text("\n".join(lines), encoding="utf-8")
    return profile


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--channels", type=int, default=100)
    ap.add_argument("--shorts", type=int, default=5, help="top shorts measured per channel")
    ap.add_argument("--per-query", type=int, default=60, help="search results per query")
    ap.add_argument("--seed", type=pathlib.Path, help="file with channel URLs (skips discovery)")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "research")
    ap.add_argument("--include-official", action="store_true",
                    help="keep studio/league/brand channels and the streamers' own channels")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)

    if a.seed:
        urls = [u.strip() for u in a.seed.read_text(encoding="utf-8").splitlines() if u.strip() and not u.startswith("#")]
        channels = [{"id": u, "name": u.rsplit("/", 1)[-1], "url": u, "niche": "custom"} for u in urls]
    else:
        channels = discover(a.channels, a.per_query, a.include_official)
    print(f"\nAnalysing {len(channels)} channels\n")
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        for i, c in enumerate(channels, 1):
            print(f"[{i}/{len(channels)}] {c['name']} ({c['niche']})")
            c["shorts"] = []
            for e in channel_top_shorts(c["url"], a.shorts):
                m = measure_short(e, tmp)
                if m:
                    c["shorts"].append(m)
                    print(f"    {m['duration']:.0f}s cuts/s={m['cuts_per_sec']} {m.get('layout')} "
                          f"music={music_label(m)}")
            write_report(channels[:i], a.out)   # save progress as we go
    print(f"\nReport: {a.out / 'report.md'}")


if __name__ == "__main__":
    main()
