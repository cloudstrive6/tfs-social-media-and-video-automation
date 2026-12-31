"""Offline tests for the Gemini TTS narrator. The API, Whisper and ffmpeg are mocked."""
from __future__ import annotations

import base64
import io
import json
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from tfs.media import tts_gemini as g
from tfs.media import tts_voxcpm as vx


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TFS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    yield tmp_path


def wav_bytes(secs=1.0, sr=24000):
    y = (0.2 * np.sin(2 * np.pi * 220 * np.arange(int(secs * sr)) / sr)).astype(np.float32)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((y * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def test_payload_keeps_style_out_of_text():
    body = g._payload("Saan napunta ang pera?")
    text = body["input"][0]["content"][0]["text"]
    ann = body["input"][0]["content"][0]["annotations"][0]
    assert text == "Saan napunta ang pera?"
    assert "vocal smile" not in text.lower()
    assert ann["type"] == "speech_metadata"
    assert "Manila" in ann["style"]
    assert body["generation_config"]["speech_config"][0]["voice"] == "Charon"
    assert "top_k" not in body["generation_config"]


def test_audio_from_response_reads_output_audio():
    raw = b"RIFF" + b"\0" * 12
    body = {"output_audio": {"data": base64.b64encode(raw).decode()}}
    assert g._audio_from_response(body) == raw


def test_synthesize_caches_mp3_and_meta(tmp_path, monkeypatch):
    calls = []

    def fake_call(text):
        calls.append(text)
        return wav_bytes(0.4)

    monkeypatch.setattr(g, "_call", fake_call)
    monkeypatch.setattr(vx, "score_take", lambda text, data, tmp, tag: {
        "path": tmp / f"{tag}.wav",
        "dur": 0.4,
        "heard": text,
        "words": [(w, 0.0, 0.1) for w in text.split()],
        "match": 0.95,
        "edge_cut": [0.0, 0.0],
    })
    monkeypatch.setattr(vx, "_encode", lambda wav, mp3: (mp3.write_bytes(b"ID3"), 0.4)[1])
    monkeypatch.setattr(vx, "heard_problem", lambda *a, **k: None)
    monkeypatch.setattr(vx, "map_words", lambda script, heard, dur: [[w, 0.0, 0.1] for w in script.split()])
    monkeypatch.setattr(vx, "write_wav", lambda *a, **k: None)
    monkeypatch.setattr(vx, "norm", lambda t: bool(t and t.strip()))

    scenes = [SimpleNamespace(id=1, text="Binayaran ang flood control. [S1]")]
    clips = g.synthesize(scenes, tmp_path / "audio")
    assert len(clips) == 1
    assert clips[0].path.name == "001.mp3"
    meta = json.loads((tmp_path / "audio" / "001.json").read_text(encoding="utf-8"))
    assert meta["provider"] == "gemini"
    assert meta["voice"] == "Charon"
    assert meta["letter_match"] == 0.95
    assert calls and "[S1]" not in calls[0]
    # second call hits the cache
    clips2 = g.synthesize(scenes, tmp_path / "audio")
    assert len(calls) == 1
    assert clips2[0].path == clips[0].path


def test_tts_dispatch_uses_gemini(monkeypatch):
    from tfs.media import tts as tts_mod

    monkeypatch.setattr(tts_mod, "channel", lambda: {"tts": {"provider": "gemini"}})
    seen = {}

    def fake_synth(scenes, out_dir, item=None, deadline=None):
        seen["ok"] = True
        return []

    monkeypatch.setattr("tfs.media.tts_gemini.synthesize", fake_synth)
    assert tts_mod.synthesize([], Path(".")) == []
    assert seen["ok"] is True


def test_tts_gemini_429_waits_and_never_uses_voxcpm(tmp_path, monkeypatch):
    from tfs.media import tts as tts_mod

    monkeypatch.setattr(tts_mod, "channel", lambda: {"tts": {"provider": "gemini"}})
    audio = tmp_path / "audio"
    audio.mkdir()
    (audio / "001.mp3").write_bytes(b"partial")
    (audio / "001.json").write_text("{}", encoding="utf-8")

    def boom(scenes, out_dir, item=None, deadline=None):
        raise RuntimeError("Gemini TTS HTTP 429: Rate limit exceeded for Free Tier")

    seen = {}
    monkeypatch.setattr("tfs.media.tts_gemini.synthesize", boom)
    monkeypatch.setattr("tfs.media.tts_voxcpm.synthesize", lambda *a, **k: seen.setdefault("vox", True))
    with pytest.raises(tts_mod.VoiceRateLimited):
        tts_mod.synthesize([], audio)
    assert seen == {} and (audio / "001.mp3").exists()        # the clips already made are kept for the next run


def test_missing_key_raises(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        g._key()


def test_a_busy_service_is_asked_again_and_a_limit_is_not(monkeypatch):
    class Reply:
        def __init__(self, code, text="busy"):
            self.status_code, self.text = code, text

        def json(self):
            return {"output_audio": {"data": "AAAA"}}

    asked, slept = [], []
    monkeypatch.setattr(g, "_key", lambda: "k")
    monkeypatch.setattr(g.time, "sleep", slept.append)

    def answers(*codes):
        left = list(codes)
        asked.clear(), slept.clear()
        monkeypatch.setattr(g.requests, "post", lambda *a, **k: (asked.append(1), Reply(left.pop(0)))[1])

    answers(503, 503, 200)
    assert g._call("x") and len(asked) == 3 and slept == list(g.BUSY_WAITS[:2])
    answers(*[503] * 9)
    with pytest.raises(RuntimeError, match="503"):
        g._call("x")
    assert len(asked) == len(g.BUSY_WAITS) + 1
    for code in (429, 400):
        answers(code)
        with pytest.raises(Exception):
            g._call("x")
        assert len(asked) == 1 and not slept


def test_continuous_voice_is_one_read_with_unspoken_direction(monkeypatch):
    sent = []
    monkeypatch.setattr(g, "_call", lambda line, **kw: sent.append(g._payload(line, **kw)) or b"wav")
    assert g.continuous_take(["First.", "Second."], delivery="Firm closing.") == b"wav"
    assert len(sent) == 1
    content = sent[0]["input"][0]["content"][0]
    assert content["text"] == "First.\n\nSecond."
    assert "Firm closing." in content["annotations"][0]["style"]
    assert "Firm closing." not in str(g._payload("Other."))
    with pytest.raises(ValueError):
        g.continuous_take(["", "Second."])
