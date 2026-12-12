import pytest


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path, monkeypatch):
    """Keep the transcript cache per test, never in the repo's data/ folder."""
    monkeypatch.setattr("clipszone.config.CACHE_DIR", tmp_path / "cache")
