"""Narrator: one clip per scene with word timings.

Providers (config/channel.yaml `tts.provider`):
- gemini: Gemini 3.8 Flash TTS (Charon), owner-approved 2026-12-10
- voxcpm: VoxCPM2 narrator (local GPU worker first, Modal after the deadline)

On a Gemini rate limit the item waits for that voice (owner, 2026-12-16): the clips already made are kept, the
next run goes on from them, and no other voice stands in.
"""
from __future__ import annotations

import logging
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ..config import channel

log = logging.getLogger(__name__)


@dataclass
class Clip:
    path: Path
    duration: float
    words: list[tuple[str, float, float]]   # (word, start, end) relative to the clip


def clean(text: str, keep_audio_tags: bool = False) -> str:
    """Strip writer markup the narrator must not read out loud (source tags, [pause], *emphasis*, card cues, delivery tags).
    `keep_audio_tags` is accepted for old callers and ignored: the narrator reads no audio tags."""
    text = re.sub(r"\[S\d+[a-z]?(?:\s*[,;]\s*S\d+[a-z]?)*\]", "", text)  # source tags ([S3], [S14a], [S1, S2b])
    text = re.sub(r"\[pause\]", " ... ", text, flags=re.I)
    text = re.sub(r"\*([^*]+)\*", r"\1", text)                        # *emphasis*
    text = re.sub(r"\[CARD:[^\]]*\]", "", text, flags=re.I)            # on-screen card cues
    text = re.sub(r"\[[a-zA-Z ]+\]", "", text)                         # delivery tags; "[1998]" is still read
    return re.sub(r"\s+", " ", text).strip()


def duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                          str(path)], capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def _gemini_rate_limited(exc: BaseException) -> bool:
    msg = str(exc)
    return bool(re.search(r"\b429\b|Rate limit|Free Tier|RESOURCE_EXHAUSTED", msg, re.I))


class VoiceDeferred(RuntimeError):
    """The narration is not ready yet; the item waits (status unchanged) and is retried on the next run."""


class VoiceRateLimited(VoiceDeferred):
    """The chosen voice is rate-limited. The item waits for it and is retried on the next run."""


class VoiceQuotaWait(VoiceRateLimited):
    """The day's voice requests do not cover this job (media/voice_requests.py). No request is made; the item waits."""


def synthesize(scenes: list, out_dir: Path, item: str | None = None, deadline=None, kind: str | None = None,
               sample: bool = False) -> list[Clip]:
    """One clip per scene, cached on disk. `item` and `deadline` let the local GPU worker narrate first (voxcpm).
    `item`, `kind` and `sample` say who spends the Gemini voice requests of the day."""
    provider = (channel().get("tts", {}) or {}).get("provider", "voxcpm")
    if provider == "gemini":
        from ..llm import UsageLimitError
        from . import tts_gemini
        try:
            return tts_gemini.synthesize(scenes, out_dir, item=item, deadline=deadline, kind=kind, sample=sample)
        except VoiceDeferred:
            raise
        except (RuntimeError, UsageLimitError) as exc:
            if not _gemini_rate_limited(exc):
                raise
            log.warning("gemini TTS rate-limited; %s waits for it (%s)", item or "the item", str(exc)[:180])
            raise VoiceRateLimited(f"the Gemini voice is rate-limited; waiting for it ({str(exc)[:200]})") from exc
    from . import tts_voxcpm
    return tts_voxcpm.synthesize(scenes, out_dir, item=item, deadline=deadline)
