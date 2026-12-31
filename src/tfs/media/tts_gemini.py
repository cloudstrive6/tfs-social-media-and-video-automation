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
import time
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


def _payload(text: str, *, direction: str = "") -> dict:
    return {
        "model": _cfg().get("model", MODEL),
        "input": [{
            "type": "user_input",
            "content": [{
                "type": "text",
                "text": text,
                "annotations": [{
                    "type": "speech_metadata",
                    "style": direction or _cfg().get("style", STYLE),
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


BUSY = (500, 502, 503, 504)
BUSY_WAITS = (15, 45, 120, 240)          # seconds; four more tries, about 7 minutes at most for one line


def _call(text: str, *, direction: str = "") -> bytes:
    """One request. A busy service is asked again a few times; a limit, a bad key or any other refusal is not."""
    for wait in (*BUSY_WAITS, None):
        try:
            return _ask(text, direction=direction) if direction else _ask(text)
        except _Busy as e:
            if wait is None:
                raise RuntimeError(str(e)) from None
            log.warning("%s; asking again in %s s", str(e)[:120], wait)
            time.sleep(wait)
    raise AssertionError("unreachable")


class _Busy(Exception):
    pass


def _ask(text: str, *, direction: str = "") -> bytes:
    key = _key()
    try:
        r = requests.post(
            API_URL,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": key,
            },
            json=_payload(text, direction=direction),
            timeout=120,
        )
    except requests.RequestException as e:
        msg = str(e).replace(key, "***")
        raise RuntimeError(f"Gemini TTS request failed: {msg[:200]}") from e
    if r.status_code >= 400:
        err = (r.text or "")[:400].replace(key, "***")
        if r.status_code in (401, 403) or _LIMIT.search(err):
            raise UsageLimitError(f"Gemini TTS billing or key problem ({r.status_code}): {err[:200]}")
        raise (_Busy if r.status_code in BUSY else RuntimeError)(f"Gemini TTS HTTP {r.status_code}: {err[:200]}")
    try:
        body = r.json()
    except ValueError as e:
        raise RuntimeError("Gemini TTS returned non-JSON") from e
    return _audio_from_response(body)


def synthesize_scenes(texts: list[str], out_dir: Path, ids: list[int] | None = None) -> list[Clip]:
    """One mp3 per scene from cleaned texts, cached as <id:03d>.mp3 + .json."""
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


def synthesize(scenes: list, out_dir: Path, item: str | None = None, deadline=None) -> list[Clip]:
    """Drop-in for tts.synthesize. `item` and `deadline` are accepted for call compatibility and unused."""
    del item, deadline
    texts, ids = [clean(s.text, False) for s in scenes], [s.id for s in scenes]
    return synthesize_scenes(texts, out_dir, ids=ids)


def continuous_take(texts: list[str], *, delivery: str = "") -> bytes:
    """One read for an opt-in local sample. The caller owns its take budget and review."""
    if not texts or any(not t.strip() for t in texts):
        raise ValueError("continuous narration needs nonempty scene lines")
    direction = (
        STYLE + ", one continuous documentary read in the same centered, calm mid-low register and at "
        "steady mic distance. No new announcer voice for English or legal references. Keep each citation "
        "light with small breaths between rule numbers. Articulate every syllable. "
        "Pause briefly after each question. Keep a clear falling cadence on the final statement."
        + (" " + delivery if delivery else "")
    )
    return _call("\n\n".join(vx.spoken(t) for t in texts), direction=direction)
