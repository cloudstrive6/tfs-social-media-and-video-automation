"""A rate-limited narrator voice makes the item wait: no other voice stands in (owner, 2026-12-16)."""
import pytest

from tfs import pipeline
from tfs.media import tts, tts_gemini, tts_voxcpm

LIMIT = 'Gemini TTS HTTP 429: {"error":{"message":"Rate limit exceeded for model (limit: 100 requests per day)"}}'


def gemini(monkeypatch, error):
    used = []
    monkeypatch.setattr(tts, "channel", lambda: {"tts": {"provider": "gemini"}})
    monkeypatch.setattr(tts_voxcpm, "synthesize", lambda *a, **k: used.append("voxcpm") or [])

    def fail(*a, **k):
        raise error
    monkeypatch.setattr(tts_gemini, "synthesize", fail)
    return used


def test_a_rate_limit_waits_and_keeps_the_clips_already_made(tmp_path, monkeypatch):
    used = gemini(monkeypatch, RuntimeError(LIMIT))
    (tmp_path / "scene_01.mp3").write_bytes(b"x")
    (tmp_path / "scene_01.json").write_text("{}", encoding="utf-8")
    with pytest.raises(tts.VoiceRateLimited):
        tts.synthesize([], tmp_path, item="vertical-1")
    assert used == [] and sorted(p.name for p in tmp_path.iterdir()) == ["scene_01.json", "scene_01.mp3"]
    assert issubclass(tts.VoiceRateLimited, tts_voxcpm.VoiceDeferred)       # the pipeline retries it next run


def test_another_fault_of_the_voice_is_not_hidden(tmp_path, monkeypatch):
    used = gemini(monkeypatch, RuntimeError("the audio could not be decoded"))
    with pytest.raises(RuntimeError) as e:
        tts.synthesize([], tmp_path)
    assert used == [] and not isinstance(e.value, tts.VoiceRateLimited)


def test_the_item_stays_as_it_is_and_the_owner_is_told_once(monkeypatch):
    it = {"id": "vertical-2026-12-17", "kind": "vertical", "status": "planned", "data": {}}
    told, saved = [], []
    monkeypatch.setattr(pipeline, "paused_kinds", lambda: set())
    monkeypatch.setattr(pipeline.db, "get_item", lambda i: it)
    monkeypatch.setattr(pipeline.db, "set_status", lambda *a, **k: saved.append(a))
    monkeypatch.setattr(pipeline, "cached_text", lambda *a: "dossier")
    monkeypatch.setattr(pipeline, "_alert_once", lambda key, text, **k: told.append(key))

    def wait(*a):
        raise tts.VoiceRateLimited("rate-limited")
    monkeypatch.setattr(pipeline, "_produce_video", wait)
    assert pipeline.produce(it["id"]) is False
    assert saved == [] and told == ["voice_limit"]
