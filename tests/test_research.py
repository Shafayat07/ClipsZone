"""Channel-study helpers: music detection, clipper filter, song credits, report."""
import json
import pathlib
import sys

import numpy as np

from clipszone.signals import music

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools"))
import analyze_channels as ac  # noqa: E402

SR = music.SR
T = np.arange(20 * SR) / SR


def _beat(bpm=128):
    y = np.zeros_like(T)
    for b in np.arange(0, 20, 60 / bpm):
        i = int(b * SR)
        tt = np.arange(min(int(.25 * SR), len(T) - i)) / SR
        y[i:i + len(tt)] += np.sin(2 * np.pi * (55 + 60 * np.exp(-tt * 30)) * tt) * np.exp(-tt * 12)
    return y + 0.4 * np.sin(2 * np.pi * 41 * T)


def _speech(seed=0):
    rng = np.random.default_rng(seed)
    y, pos = np.zeros_like(T), 0.0
    while pos < 20:
        if rng.random() < 0.15:
            pos += rng.uniform(.3, .9)
            continue
        d = rng.uniform(.08, .3)
        i0, i1 = int(pos * SR), min(int((pos + d) * SR), len(T))
        tt = T[i0:i1] - pos
        f0 = rng.uniform(95, 210)
        y[i0:i1] += np.sin(np.pi * tt / d) * sum(np.sin(2 * np.pi * f0 * k * tt) / k for k in range(1, 10))
        pos += d + rng.uniform(0, .12)
    return y / np.abs(y).max()


def test_music_detection():
    m = music.analyse(_beat(128))
    assert m["music"] and m["beat"] and abs(m["bpm"] - 128) <= 3 and m["bass_heavy"]
    for seed in range(3):
        assert not music.analyse(_speech(seed))["music"]
    assert music.analyse(_speech() + 0.3 * _beat(140) / 3)["music"]       # quiet beat under speech
    chord = sum(np.sin(2 * np.pi * f * T) for f in (220, 277, 330)) * 0.3
    m = music.analyse(_speech() + 0.5 * chord)
    assert m["music"] and not m["beat"]                                    # beatless score/pad
    assert not music.analyse(np.random.default_rng(1).standard_normal(len(T)) * .3)["music"]


def test_official_filter():
    for n in ["Netflix", "Netflix Jr.", "NBA", "Movieclips", "IShowSpeed", "Kai Cenat Live", "Drake - Topic"]:
        assert ac.is_official(n), n
    for n in ["xQc Clips", "Kai Cenat Clips", "Chaz NBA", "Speedy Boykins", "The Office Fan Clips"]:
        assert not ac.is_official(n), n


def test_song_credits():
    d = "lol\n🎵 Music: Montagem Rugada\nsound: original audio\nSong - Sigma Boy https://x.y\n#shorts"
    assert ac.song_credits(d) == ["Montagem Rugada", "Sigma Boy"]


def test_report_music(tmp_path):
    def short(i, **kw):
        return {"id": str(i), "title": f"he did WHAT 😭 part {i}", "duration": 30 + i, "cuts_per_sec": .3,
                "lufs": -14, "caption_y": .7, "layout": "split", "hashtags": ["#shorts"], "track": None,
                "credited_songs": [], **kw}
    shorts = [short(1, music=True, music_beat=True, music_bpm=140, music_bass_heavy=True,
                    credited_songs=["Montagem Rugada"]),
              short(2, music=True, music_beat=False), short(3, music=False), short(4, music=False)]
    prof = ac.write_report([{"name": "x", "url": "u", "niche": "streamer", "shorts": shorts}], tmp_path)
    o = prof["overall"]
    assert o["music_share"] == .5 and o["music_beat_share"] == .25 and o["music_bass_heavy_share"] == .25
    assert o["music_bpm"]["median"] == 140 and o["top_music"][0][0] == "Montagem Rugada"
    rep = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "Background music (detected from audio): in 50%" in rep and "Montagem Rugada" in rep
    json.loads((tmp_path / "style_profile.json").read_text(encoding="utf-8"))
    assert ac.music_label(shorts[0]) == "bass-heavy 140bpm" and ac.music_label(shorts[1]) == "ambient/score"


def test_clipper_check():
    ok = [("xQc Clips", ["xQc hits a crazy shot", "xQc gets got"]),
          ("Viral Central TV", ["IShowspeed Punches RizzBot", "Kai Cenat Blaze fail Minecraft #shorts"]),
          ("Chaz NBA", ["LeBron is hilarious 😂", "Kuminga says he'll slap fan", "Rudy Gobert handles"])]
    bad = [("Vanilla Ice", ["Vanilla Ice Was a Jet Ski Racer?!", "Vanilla Ice LIVE at Winterfest"]),
           ("Lalafun - Nursery Rhymes", ["Baby with Five Little Ducks | Nursery Rhymes", "Kids song"]),
           ("Skrillex", ["Our track TAKA is live", "BADDERS out now", "Gracias EDC", "Pepper"]),
           ("T-Series", ["Aake Mil | Latest Punjabi Song"]), ("Some Channel", [])]
    for name, titles in ok:
        assert ac.check_channel(name, titles, "streamer")[0], name
    for name, titles in bad:
        assert not ac.check_channel(name, titles, "streamer")[0], name
    assert ac.check_channel("Chaz NBA", ok[2][1], "streamer")[1] == "sports"    # niche from titles


def test_rebuild_and_profile_gate(tmp_path):
    def ch(name, titles, niche="streamer"):
        return {"name": name, "url": "u", "niche": niche,
                "shorts": [{"id": t, "title": t, "duration": 40, "hashtags": [], "credited_songs": []} for t in titles]}
    data = [ch("xQc Clips", ["xQc rages", "xQc chat"]), ch("Vanilla Ice", ["Vanilla Ice live", "Vanilla Ice race"])]
    (tmp_path / "channels.json").write_text(json.dumps(data), encoding="utf-8")
    ac.rebuild(tmp_path)
    kept = json.loads((tmp_path / "channels.json").read_text(encoding="utf-8"))
    assert [c["name"] for c in kept] == ["xQc Clips"]
    assert (tmp_path / "channels_all.json").exists()
    assert "Vanilla Ice" in (tmp_path / "report.md").read_text(encoding="utf-8")
    # a niche from too few channels must not retune the presets
    from clipszone import styles
    prof = json.loads((tmp_path / "style_profile.json").read_text(encoding="utf-8"))
    assert prof["niches"]["streamer"]["channels"] == 1
    assert "streamer" not in styles.apply_research_profile(tmp_path / "style_profile.json")


def test_titles_follow_study():
    from clipszone import judge, styles
    from clipszone.scoring import Candidate
    words = [{"w": w, "s": 10 + i * .4, "e": 10.3 + i * .4}
             for i, w in enumerate("bro what are you doing no way he actually did that haha".split())]
    s = styles.get_style("streamer")
    for share, want in ((0.0, False), (1.0, True)):
        s.title_emoji = share
        used = set()
        for start in (0., 20., 40.):
            c = Candidate(start=start, end=start + 30, peak=start + 10, score=.8, reasons={})
            judge.write_text(c, words, {"channel": "xQc Clips"}, "xQc plays Elden Ring for the first time",
                             "u", used, s)
            assert any(ord(ch) > 0x1F000 for ch in c.title) == want, c.title
            assert len(c.title) <= s.title_max + 3 and c.title.lower().count("xqc") == 1
            assert "#twitch" in c.hashtags and c.hashtags[0] == "#shorts"
