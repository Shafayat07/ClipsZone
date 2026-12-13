"""Clips focus on the moment and explain it: unreliable speech is caught, the moment kind
comes from the audience, the clip centres on what chat reacted to, labels and a circle
show what's going on."""
import numpy as np

from clipszone import annotate, humor
from clipszone.pipeline import focus_on_event, kind_hook, moment_labels
from clipszone.reframe import Plan
from clipszone.scoring import Candidate
from clipszone.signals import transcript as tr


def _w(text, t0=0.0, p=0.95):
    return [{"w": w, "s": t0 + i * 0.3, "e": t0 + i * 0.3 + 0.25, "p": p}
            for i, w in enumerate(text.split())]


def test_fragments_from_foreign_speech_are_not_trusted():
    garbage = _w("YO NE N CO IC TU O KA NI SA", p=0.7)
    assert tr.speech_quality(garbage)["junk"] > 0.5
    assert not tr.reliable(garbage)
    assert not tr.reliable(_w("bro what are you doing right now", p=0.35))   # unsure
    assert tr.reliable(_w("bro what are you doing right now"))
    assert tr.reliable(_w("no way he did it", p=0.9))
    # old transcripts without probabilities still count as speech
    assert tr.reliable([{k: v for k, v in w.items() if k != "p"} for w in _w("this is so good man")])


def test_word_probability_survives_merging():
    words = tr.merge_tokens([(" un", 1.0, 1.1, 0.9), ("believ", 1.1, 1.2, 0.4),
                             ("able", 1.2, 1.3, 0.8), (" yes", 1.4, 1.6, 0.99)])
    assert [w["w"] for w in words] == ["unbelievable", "yes"]
    assert words[0]["p"] == 0.4 and words[1]["p"] == 0.99


def test_laughing_at_a_fail_is_a_fail():
    chat = ["noooo", "AURA LOSS", "L", "bad luck forever", "LOOL", "LMAO", "💀"]
    assert humor.classify("", chat, []) == "fail"
    assert humor.classify("", ["LMAO", "😂😂", "bro what", "hahaha"], []) == "funny"


def test_moment_hooks_name_the_streamer_and_vary():
    a = humor.hook_for("fail", "Speed", 0)
    b = humor.hook_for("fail", "Speed", 1)
    assert a != b and "Speed" in a
    assert humor.hook_for("fail", "Speed", 0, used={a.lower()}) != a
    assert "{name}" not in humor.hook_for("hype", "", 0)
    assert humor.hook_for("", "Speed", 0) == ""


def test_template_hook_is_replaced_but_comment_hook_stays():
    job = {"id": "x", "video": {"channel": "IShowSpeed", "id": "abc"}, "clips": []}
    c = Candidate(0, 20, 10, 1.0, hook="THE ENDING THOUGH 💀", hook_src="template")
    kind_hook(job, c, "fail", 0)
    assert c.hook_src == "moment"
    assert c.hook in [h.format(name="IShowSpeed") for h in humor.KIND_HOOKS["fail"]]
    c2 = Candidate(0, 20, 10, 1.0, hook="bro really thought", hook_src="comment")
    kind_hook(job, c2, "fail", 0)
    assert c2.hook == "bro really thought"


def test_clip_is_centred_on_what_chat_reacted_to():
    curve = np.zeros(400)
    curve[200] = 1.0                                       # the loud moment
    chat = [(150 + i * 3.0, "a", "hi") for i in range(20)]
    chat += [(206 + i * 0.1, f"u{i}", "AURA LOSS") for i in range(40)]   # explosion 6 s later
    c = Candidate(170, 205, 185, 1.0)                      # event at the very end of the clip
    assert focus_on_event(c, chat, curve, 400, 18, 40, [])
    assert c.peak == 200
    assert c.start == 190 and 207 <= c.end <= 230          # set-up, the event, the reaction
    assert c.chat and "AURA" in c.chat["label"].upper()
    # a second clip on the same event isn't moved onto it
    d = Candidate(175, 210, 190, 1.0)
    assert not focus_on_event(d, chat, curve, 400, 18, 40, [c.peak])


def test_labels_explain_the_cut():
    c = Candidate(100, 125, 110, 1.0, teaser=[109.7, 111.7])
    extra = {"impact": 14.5, "labels": [], "chat": None}
    labels = moment_labels(c, extra, [], 2.0, 26.0, True)
    texts = [lb["text"] for lb in labels]
    assert "10 seconds earlier..." in texts and "Wait for it" in texts
    wait = labels[texts.index("Wait for it")]
    assert wait["end"] <= 14.5 and wait["start"] >= 2.0 + 1.8


def test_action_spot_is_found_only_when_it_is_in_one_place():
    rng = np.random.default_rng(1)
    base = rng.integers(60, 90, (48, 160)).astype(np.uint8)
    frames = np.stack([base.copy() for _ in range(6)])
    for i in range(6):                                     # something moving on the right
        frames[i, 30:40, 120 + i * 3:130 + i * 3] = 250
    spot = annotate.hot_spot(frames)
    assert spot and 0.7 < spot[0] < 0.95 and 0.55 < spot[1] < 0.9
    noisy = rng.integers(0, 255, (6, 48, 160)).astype(np.uint8)   # everything changes
    assert annotate.hot_spot(noisy) is None
    assert annotate.hot_spot(frames[:1]) is None


def test_source_points_map_into_the_vertical_frame():
    crop = Plan("crop", 1920, 1080, crop_segments=[(0, 5, 600), (5, 1e9, 900)])
    crop_w = int(1080 * 1080 / 1920) // 2 * 2
    assert annotate.to_output(crop, 600 + crop_w / 2, 540, 1.0) == (540, 960)
    assert annotate.to_output(crop, 100, 540, 1.0) is None            # cropped out
    assert annotate.to_output(crop, 900 + crop_w / 2, 540, 6.0) == (540, 960)
    fit = Plan("blur_fit", 1920, 1080)
    assert annotate.to_output(fit, 960, 540, 0) == (540, 960)
    assert annotate.to_output(Plan("split", 1920, 1080), 960, 540, 0) is None


def test_mark_overlay_is_a_transparent_png():
    import cv2
    ov = annotate.mark_overlay((540, 900), 3.0, 4.2, radius=100)
    img = cv2.imread(ov["png"], cv2.IMREAD_UNCHANGED)
    assert img.shape == (400, 400, 4)
    assert img[0, 0, 3] == 0 and img[:, :, 3].max() == 255     # see-through + drawn parts
    assert ov["x"] == 340 and ov["y"] == 700 and ov["size"] == 400


def test_context_label_says_who_and_what():
    from clipszone import judge
    from clipszone.pipeline import stream_context
    assert judge.short_topic("irl stream in China 🇨🇳 Gaodang Thousand Year Buyi Village") == "irl stream in China"
    assert judge.short_topic("🔴PLAYING GTA 6 EARLY ACCESS GAMEPLAY GET IN HERE!") == "PLAYING GTA 6 EARLY ACCESS"
    job = {"video": {"title": "irl stream in China 🇨🇳 Gaodang", "channel": "IShowSpeed"}}
    assert stream_context(job) == "IShowSpeed : irl stream in China"
    c = Candidate(100, 125, 112, 1.0)
    labels = moment_labels(c, {"impact": 12.5, "labels": [], "chat": None}, [], 0.0, 26.0, False,
                           "IShowSpeed : irl stream in China")
    ctx = [lb for lb in labels if lb["text"].startswith("IShowSpeed")]
    assert ctx and ctx[0]["end"] <= 12.5 - 2.3          # gone before "WAIT FOR IT"
