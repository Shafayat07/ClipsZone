import json
import pathlib
import subprocess

import numpy as np
import pytest

from clipszone import captions, scoring
from clipszone.signals import audio, chat, comments, heatmap, transcript
from clipszone.styles import STYLES, apply_research_profile


def test_comment_timestamps():
    cs = [{"text": "2:13 I'm crying 💀", "like_count": 50}, {"text": "1:02:03 lol", "like_count": 0},
          {"text": "no timestamp"}]
    t, w = comments.comment_times(cs, 4000)
    assert t == [133.0, 3723.0] and w[0] > w[1]


def test_heatmap_curve():
    info = {"heatmap": [{"start_time": 0, "end_time": 50, "value": 0.2},
                        {"start_time": 50, "end_time": 100, "value": 1.0}]}
    c = heatmap.heatmap_curve(info, 100)
    assert c[75] == 1.0 and c[25] == pytest.approx(0.2)


def test_live_chat_parse_and_curve(tmp_path):
    lines = []
    for i in range(300):
        t = 100_000 if 150 <= i < 260 else i * 1000
        text = "KEKW LMAO" if 150 <= i < 260 else "hi"
        lines.append(json.dumps({"replayChatItemAction": {"videoOffsetTimeMsec": str(t), "actions": [
            {"addChatItemAction": {"item": {"liveChatTextMessageRenderer": {"message": {"runs": [{"text": text}]}}}}}]}}))
    p = tmp_path / "c.live_chat.json"
    p.write_text("\n".join(lines), encoding="utf-8")
    msgs = chat.parse_live_chat(p)
    assert len(msgs) == 300
    curve = chat.chat_curve(msgs, 400)
    assert int(np.argmax(curve)) == 100 - chat.CHAT_DELAY


def test_language_and_sentences():
    words = [{"w": w, "s": i * 0.4, "e": i * 0.4 + 0.3} for i, w in enumerate(
        "so I was walking home. no way bro! what the hell happened there haha".split())]
    assert len(transcript.sentences(words)) == 3
    curve = transcript.language_curve(words, 10)
    assert curve is not None and curve.argmax() >= 1


def test_pick_clips_finds_spike_with_setup():
    n = 600
    rng = np.random.default_rng(0)
    curve = rng.random(n) * 0.1
    curve[300:306] = 1.0
    curve[480:484] = 0.7
    fused, used = scoring.fuse({"audio": curve}, n)
    clips = scoring.pick_clips(fused, used, 2, 20, 40)
    assert len(clips) == 2
    first = clips[0]
    assert first.start + 3 <= 300 <= first.end - 2      # spike inside, with set-up before it
    assert 20 * 0.8 <= first.length <= 42
    assert clips[1].start > first.end or clips[1].end < first.start


def test_ass_captions_highlight_each_word():
    words = [{"w": w, "s": i * 0.5, "e": i * 0.5 + 0.4} for i, w in enumerate("this is so crazy".split())]
    ass, overlays = captions.build_ass(STYLES["podcast"], words, 3.0, hook_text="Watch this")
    dialogue = [l for l in ass.splitlines() if l.startswith("Dialogue")]
    assert len(dialogue) == 5                  # 4 words + hook
    assert "CRAZY" in ass and "WATCH THIS" in ass
    assert "Montserrat Black" in ass


def test_audio_features_detect_burst():
    sr = audio.SR
    x = np.random.default_rng(1).normal(0, 0.01, sr * 120).astype(np.float32)
    x[60 * sr:63 * sr] += np.sin(np.arange(3 * sr) * 2 * np.pi * 300 / sr).astype(np.float32) * 0.8
    f = audio.audio_features(x)
    assert 60 <= int(np.argmax(f["excite"])) <= 62


def test_research_profile(tmp_path):
    prof = {"niches": {"podcast": {"n": 40, "duration": {"p25": 28, "p75": 52}, "caption_y_median": 0.7}}}
    p = tmp_path / "p.json"
    p.write_text(json.dumps(prof), encoding="utf-8")
    old = (STYLES["podcast"].min_len, STYLES["podcast"].max_len, STYLES["podcast"].caption.y)
    try:
        assert apply_research_profile(p) == ["podcast"]
        assert STYLES["podcast"].min_len == 28 and STYLES["podcast"].max_len == 52
    finally:
        STYLES["podcast"].min_len, STYLES["podcast"].max_len, STYLES["podcast"].caption.y = old


@pytest.mark.slow
def test_end_to_end_render(tmp_path, monkeypatch):
    monkeypatch.setattr("clipszone.config.WHISPER_MODEL", "off")
    monkeypatch.setattr("clipszone.config.JOBS_DIR", tmp_path)
    src = tmp_path / "in.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=90",
                    "-f", "lavfi", "-i", "anoisesrc=d=90:c=pink:a=0.02", "-f", "lavfi", "-i", "sine=f=440:d=90",
                    "-filter_complex", "[2:a]volume='between(t,40,43)*0.9':eval=frame[b];[1:a][b]amix=inputs=2:normalize=0[a]",
                    "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast", "-shortest", str(src)],
                   check=True)
    from clipszone import pipeline
    job = pipeline.new_job({"type": "file", "path": str(src), "name": "t"},
                           {"style": "meme", "n_clips": 1, "judge": "local"})
    job = pipeline.run_job(job)
    assert job["status"] == "done", job["error"]
    clip = job["clips"][0]
    assert clip["start"] < 41 < clip["end"]
    out = pathlib.Path(tmp_path / job["id"] / clip["file"])
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height", "-of", "csv=p=0", str(out)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert probe.stdout.strip() == "1080,1920"


def test_transcribe_window_offsets(monkeypatch, tmp_path):
    """Whisper gets only the window's audio; word times are shifted back to source time."""
    from types import SimpleNamespace as NS
    src = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=d=30", str(src)], check=True)
    seen = {}

    class Fake:
        def transcribe(self, audio, **kw):
            seen["n"] = len(audio)
            return iter([NS(words=[NS(word=" hey", start=1.0, end=1.3)])]), None

    monkeypatch.setattr("clipszone.config.WHISPER_MODEL", "small")
    monkeypatch.setattr(transcript, "_get_model", lambda: Fake())
    words = transcript.transcribe(src, 10, 20)
    assert [{k: w[k] for k in ("w", "s", "e")} for w in words] == [{"w": "hey", "s": 11.0, "e": 11.3}]
    assert abs(seen["n"] - 16000 * 10) < 1600


def test_whisper_pieces_are_merged_into_words():
    from clipszone.signals.transcript import merge_tokens
    # what faster-whisper returns when it wrongly decodes English as Chinese
    raw = [(" O", 0.0, 0.1), ("NE", 0.1, 0.3), (" more", 0.35, 0.6), (" time", 0.6, 0.9),
           ("!", 0.9, 0.95), (" That", 1.0, 1.2), ("'s", 1.2, 1.3), (" it", 1.3, 1.4),
           ("你", 1.5, 1.6), ("好", 1.6, 1.7)]
    words = [w["w"] for w in merge_tokens(raw)]
    assert words == ["ONE", "more", "time!", "That's", "it", "你", "好"]


def test_wrong_cjk_detection_is_retried(monkeypatch, tmp_path):
    import subprocess
    from clipszone import config
    from clipszone.signals import transcript as tr
    calls = []

    class W:
        def __init__(self, word, s, e): self.word, self.start, self.end = word, s, e

    class Seg:
        def __init__(self, ws): self.words = ws

    class Info:
        def __init__(self, lang): self.language = lang

    class Model:
        def transcribe(self, audio, language=None, **kw):
            calls.append(language)
            if language is None:     # auto-detect gets it wrong: pieces + "zh"
                return [Seg([W(" O", 0, .1), W("NE", .1, .3)])], Info("zh")
            return [Seg([W(" one", 0, .3)])], Info(language)

    monkeypatch.setattr(config, "WHISPER_MODEL", "small")
    monkeypatch.setattr(tr, "_get_model", lambda: Model())
    src = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=d=1", str(src)], check=True)
    words = tr.transcribe(src, 0, 1, None, hint="en")
    assert calls == [None, "en"] and [w["w"] for w in words] == ["one"] and tr.last_language == "en"
