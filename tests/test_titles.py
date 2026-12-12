"""Profile title formats: sentence + exactly one emoji, streamer formula + creator hashtag."""
from clipszone import judge, profiles, styles
from clipszone.emoji import EMOJI_RE
from clipszone.scoring import Candidate

WORDS = [{"w": w, "s": 10 + i * .4, "e": 10.3 + i * .4}
         for i, w in enumerate("bro what are you doing no way he actually did that haha".split())]


def _titles(profile, info, video_title, n=5, preset_title=""):
    p = profiles.get(profile)
    s = styles.get_style(p.style, {}, p)
    used, out = set(), []
    for k in range(n):
        c = Candidate(start=k * 20.0, end=k * 20.0 + 15, peak=k * 20.0 + 8, score=.8, reasons={},
                      title=preset_title)
        judge.write_text(c, WORDS, info, video_title, "u", used, s)
        out.append(c)
    return out


def _emoji_count(t):
    return len(EMOJI_RE.findall(t))


def test_sentence_titles():
    clips = _titles("shafayat", {"channel": "Movieclips"}, "Breaking Bad (4K) - Season 5 Scene | Walter")
    titles = [c.title for c in clips]
    assert len(set(titles)) == len(titles)                     # every clip different
    for t in titles:
        assert "|" not in t and t[0].isupper()
        assert _emoji_count(t) == 1 and t.split()[-1] in ("💀", "🔥")
        assert "movieclips" not in t.lower()                   # no source channel name
    assert all("#movieclips" not in c.hashtags for c in clips)


def test_streamer_formula():
    clips = _titles("gtaplay", {"channel": "IShowSpeed"}, "SPEED PLAYS GTA 6")
    for c in clips:
        assert c.title.startswith("IShowSpeed") or "IShowSpeed" in c.title
        assert c.title.endswith("#ishowspeed") and _emoji_count(c.title) == 1
        assert "#ishowspeed" in c.hashtags


def test_judge_written_title_gets_exactly_one_emoji():
    c = _titles("shafayat", {}, "", n=1, preset_title="He came back for revenge 😭😭🔥")[0]
    assert c.title.startswith("He came back for revenge") and _emoji_count(c.title) == 1


def test_clean_topic():
    assert judge.clean_topic("Breaking Bad (4K) - Season 5 Scene | Walter") == "Breaking Bad"
    assert judge.clean_topic("A" * 60) == ""
