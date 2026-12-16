"""Narrator on Gemini 3.8 Flash TTS (paid API), Charon + Manila Taglish style.

Owner approved by ear 2026-12-07 (blind winner) and 2026-12-10 (full Short API sample).
Uses the Interactions endpoint; style lives only in speech_metadata so it is not read aloud.
Spoken numbers and Whisper letter-match gates reuse tts_voxcpm helpers. Output cache matches
tts.py: <id:03d>.mp3 plus <id:03d>.json with word times.

Key: GEMINI_API_KEY (repo secret / local .env). Cap planned about US$15 a month for TFS.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import tempfile
from pathlib import Path

import numpy as np
import requests

from ..config import channel
from ..llm import UsageLimitError
from .tts import Clip, clean
from . import tts_voxcpm as vx

log = logging.getLogger(__name__)

MODEL = "gemini-3.8-flash-tts"
VOICE = "Charon"
STYLE = (
    "native Filipino man from Manila speaking natural Taglish, warm and conversational "
    "like a sharp YouTube explainer host, vocal smile, engaged and curious, quick pace "
    "with short natural pauses between sentences, English words pronounced the Filipino way"
)
API_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
THRESHOLD = 0.85
FLOOR = 0.70
TAKES = 2
TEMPERATURE = 1.0
TOP_P = 0.95

_LIMIT = vx._LIMIT


class NarrationQualityError(vx.NarrationQualityError):
    """A scene's best take stayed below the letter-match threshold."""


def _cfg() -> dict:
    return channel().get("tts", {}).get("gemini", {}) or {}


def _key() -> str:
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set (needed for tts.provider=gemini)")
    return key


def _payload(text: str) -> dict:
    return {
        "model": _cfg().get("model", MODEL),
        "input": [{
            "type": "user_input",
            "content": [{
                "type": "text",
                "text": text,
                "annotations": [{
                    "type": "speech_metadata",
                    "style": _cfg().get("style", STYLE),
                }],
            }],
        }],
        "response_format": {"type": "audio"},
        "generation_config": {
            "temperature": float(_cfg().get("temperature", TEMPERATURE)),
            "top_p": float(_cfg().get("top_p", TOP_P)),
            "speech_config": [
                {"voice": _cfg().get("voice", VOICE)},
            ],
        },
    }


def _audio_from_response(body: dict) -> bytes:
    """Pull base64 WAV bytes from an Interactions response without logging payloads."""
    out = body.get("output_audio") or {}
    data = out.get("data") if isinstance(out, dict) else None
    if not data:
        for step in body.get("steps") or []:
            for block in step.get("content") or []:
                if isinstance(block, dict) and block.get("data"):
                    data = block["data"]
                    break
            if data:
                break
    if not data:
        raise RuntimeError("Gemini TTS response had no audio data")
    return base64.b64decode(data) if isinstance(data, str) else bytes(data)


def _call(text: str) -> bytes:
    key = _key()
    try:
        r = requests.post(
            API_URL,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": key,
            },
            json=_payload(text),
            timeout=120,
        )
    except requests.RequestException as e:
        msg = str(e).replace(key, "***")
        raise RuntimeError(f"Gemini TTS request failed: {msg[:200]}") from e
    if r.status_code >= 400:
        from . import voice_requests
        # the quota id sits far into the body, so the per-day question is asked before the text is cut
        daily = r.status_code == 429 and voice_requests.names_daily_quota(r.text or "")
        err = (r.text or "")[:400].replace(key, "***")
        if r.status_code in (401, 403) or _LIMIT.search(err):
            exc = UsageLimitError(f"Gemini TTS billing or key problem ({r.status_code}): {err[:200]}")
        else:
            exc = RuntimeError(f"Gemini TTS HTTP {r.status_code}: {err[:200]}")
        exc.daily_quota = daily
        exc.http_status = r.status_code                    # the ledger reads these two marks, never the message
        raise exc
    try:
        body = r.json()
    except ValueError as e:
        raise RuntimeError("Gemini TTS returned non-JSON") from e
    return _audio_from_response(body)


def requests_needed(texts: list[str], out_dir: Path, ids: list[int] | None = None) -> int:
    """The most requests synthesize_scenes can make now: every line not voiced yet, times the takes."""
    return len(_unvoiced(texts, out_dir, ids)) * max(1, int(_cfg().get("takes", TAKES)))


def _unvoiced(texts: list[str], out_dir: Path, ids: list[int] | None = None) -> list[int]:
    """Positions of the lines that still need a request: not cached, and with something to say."""
    ids = list(range(len(texts))) if ids is None else list(ids)
    return [i for i, (t, sid) in enumerate(zip(texts, ids))
            if not (out_dir / f"{sid:03d}.json").exists() and vx.norm(t)]


def synthesize_scenes(texts: list[str], out_dir: Path, ids: list[int] | None = None, before_call=None) -> list[Clip]:
    """One mp3 per scene from cleaned texts, cached as <id:03d>.mp3 + .json. `before_call()` runs just before each
    real request (the request ledger counts there); if it raises, that request is not made."""
    ids = list(range(len(texts))) if ids is None else list(ids)
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = {i: out_dir / f"{sid:03d}.json" for i, sid in zip(range(len(texts)), ids)}
    mp3 = {i: out_dir / f"{sid:03d}.mp3" for i, sid in zip(range(len(texts)), ids)}
    todo = [i for i in range(len(texts)) if not meta[i].exists()]
    takes = int(_cfg().get("takes", TAKES))
    threshold = float(_cfg().get("threshold", THRESHOLD))

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for i in [i for i in todo if not vx.norm(texts[i])]:
            vx.write_wav(tmp / "silence.wav", np.zeros(int(0.25 * 48000), np.float32), 48000)
            d = vx._encode(tmp / "silence.wav", mp3[i])
            meta[i].write_text(json.dumps({"words": [], "duration": d, "provider": "gemini"}), encoding="utf-8")
        todo = [i for i in todo if vx.norm(texts[i])]

        for i in list(todo):
            line = vx.spoken(texts[i])
            cands = []
            for k in range(max(1, takes)):
                if before_call:
                    before_call()
                data = _call(line)
                pick = vx.score_take(texts[i], data, tmp, f"{ids[i]:03d}_t{k}")
                pick["take"] = k
                pick["rule"] = vx.heard_problem(texts[i], pick["heard"])
                cands.append(pick)
                log.info("scene %s: gemini take %s letter match %.3f", ids[i], k, pick["match"])
                if pick["match"] >= threshold and not pick["rule"]:
                    break
            usable = [c for c in cands if not c["rule"]] or cands
            pick = vx._pick(usable)
            if pick["match"] < threshold or pick.get("rule"):
                if pick["match"] < FLOOR:
                    raise NarrationQualityError(
                        f"narration below {FLOOR} letter match for scene {ids[i]}: "
                        f"best {pick['match']:.3f} heard {pick['heard'][:80]!r}"
                    )
                log.warning(
                    "scene %s: best gemini take %.3f%s; kept for the audio review",
                    ids[i], pick["match"],
                    f" ({pick['rule']})" if pick.get("rule") else f" is under {threshold:.2f}",
                )
            d = vx._encode(pick["path"], mp3[i])
            payload = {
                "words": vx.map_words(texts[i], pick["words"], pick["dur"]),
                "duration": d,
                "provider": "gemini",
                "model": _cfg().get("model", MODEL),
                "voice": _cfg().get("voice", VOICE),
                "take": pick["take"],
                "letter_match": round(pick["match"], 3),
                "heard": pick["heard"],
            }
            if pick["match"] < threshold:
                payload["below_threshold"] = True
            if pick.get("rule"):
                payload["heard_rule"] = pick["rule"]
            meta[i].write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    clips = []
    for i in range(len(texts)):
        m = json.loads(meta[i].read_text(encoding="utf-8"))
        d = m.get("duration") or vx.duration(mp3[i])
        clips.append(Clip(mp3[i], d, [tuple(w) for w in m["words"]]))
    return clips


def synthesize(scenes: list, out_dir: Path, item: str | None = None, deadline=None, kind: str | None = None,
               sample: bool = False) -> list[Clip]:
    """Drop-in for tts.synthesize. `deadline` is accepted for call compatibility and unused. Every request goes
    through the day's request ledger: the worst case is reserved first, and a job that does not fit makes none.
    A long-form that does not fit voices the whole lines that do, keeps them in the cache, and then waits
    (VoiceQuotaWait) like any other waiting job; the next run goes on from the cache."""
    del deadline
    from . import voice_requests, voice_units
    if voice_units.on(kind):                               # merged units: a long-form only, and only when switched on
        return voice_units.synthesize(scenes, out_dir, item=item, kind=kind, sample=sample)
    texts, ids = [clean(s.text, False) for s in scenes], [s.id for s in scenes]
    takes = max(1, int(_cfg().get("takes", TAKES)))
    todo = _unvoiced(texts, out_dir, ids)
    who = voice_requests.who(item, kind, sample)
    with voice_requests.Lease(voice_requests.from_config(), who, len(todo) * takes, unit=takes) as lease:
        if lease.lines is None:
            return synthesize_scenes(texts, out_dir, ids=ids, before_call=lease.spend)
        later = set(todo[lease.lines:])
        now = [i for i in range(len(texts)) if i not in later]
        synthesize_scenes([texts[i] for i in now], out_dir, ids=[ids[i] for i in now], before_call=lease.spend)
    raise lease.rest()
