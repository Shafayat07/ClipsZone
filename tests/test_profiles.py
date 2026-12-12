"""Channel profiles: loading, layering over research tuning, hard cap, CLI/API wiring."""
import json

import pytest

from clipszone import config, pipeline, profiles, styles
from clipszone.scoring import Candidate


def test_builtin_profiles_load():
    all_ = profiles.load_all()
    assert {"shafayat", "gtaplay"} <= set(all_)
    with pytest.raises(ValueError):
        profiles.get("nope")


def test_shafayat_profile_beats_research_tuning(tmp_path):
    # research tuning says edits should be 11-38 s; the profile must still win
    prof_file = tmp_path / "style_profile.json"
    prof_file.write_text(json.dumps({"niches": {"anime": {
        "n": 40, "channels": 8, "duration": {"p25": 11, "p75": 38}, "caption_y_median": 0.5}}}),
        encoding="utf-8")
    assert "edit" in styles.apply_research_profile(prof_file)
    assert styles.STYLES["edit"].max_len == 38
    p = profiles.get("shafayat")
    s = styles.get_style(p.style, {}, p)
    assert (s.min_len, s.max_len, s.hard_cap) == (13, 19, 20)
    assert s.watermark == "Shafa" and s.title_format == "sentence" and not s.captions
    assert styles.STYLES["edit"].max_len == 38           # preset itself untouched
    styles.apply_research_profile()                        # restore the repo's tuning


def test_job_options_override_profile():
    p = profiles.get("gtaplay")
    s = styles.get_style(p.style, {"censor": False}, p)
    assert s.facecam_required and s.hook.font == "Anton" and s.censor is False
    assert styles.get_style(p.style, {}, p).censor is True


def test_hard_cap():
    c = Candidate(start=100, end=140, peak=130, score=1, reasons={})
    pipeline.enforce_cap(c, 20)
    assert c.end - c.start == 20 and c.start <= c.peak <= c.end - 2
    c = Candidate(start=100, end=115, peak=110, score=1, reasons={})
    pipeline.enforce_cap(c, 20)
    assert (c.start, c.end) == (100, 115)


def test_user_profile_file(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROFILES_DIR", tmp_path)
    profiles.save(profiles.Profile("mine", "Mine", "podcast", overrides={"max_len": 33}))
    p = profiles.get("mine")
    assert styles.get_style(p.style, {}, p).max_len == 33


def test_api_lists_and_validates_profiles():
    from fastapi.testclient import TestClient
    from clipszone.server import app
    cl = TestClient(app)
    assert any(p["key"] == "shafayat" for p in cl.get("/api/profiles").json())
    r = cl.post("/api/jobs", json={"url": "https://www.youtube.com/watch?v=abcdefghijk", "profile": "nope"})
    assert r.status_code == 400
