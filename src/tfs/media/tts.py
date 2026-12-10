"""Narrator: one clip per scene with word timings.

Providers (config/channel.yaml `tts.provider`):
- gemini: Gemini 3.8 Flash TTS (Charon), owner-approved 2026-12-10
- voxcpm: VoxCPM2 narrator (local GPU worker first, Modal after the deadline)

On Gemini rate-limit / free-tier 429, clear partial clips and fall back to voxcpm so a Claude-limit
relay sample can still finish (2026-12-10 sample 10).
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


def synthesize(scenes: list, out_dir: Path, item: str | None = None, deadline=None) -> list[Clip]:
    """One clip per scene, cached on disk. `item` and `deadline` let the local GPU worker narrate first (voxcpm)."""
    provider = (channel().get("tts", {}) or {}).get("provider", "voxcpm")
    if provider == "gemini":
        from ..llm import UsageLimitError
        from . import tts_gemini
        try:
            return tts_gemini.synthesize(scenes, out_dir, item=item, deadline=deadline)
        except (RuntimeError, UsageLimitError) as exc:
            if not _gemini_rate_limited(exc):
                raise
            log.warning("gemini TTS rate-limited; clearing partial clips and falling back to voxcpm (%s)",
                        str(exc)[:180])
            out_dir.mkdir(parents=True, exist_ok=True)
            for p in out_dir.glob("*.mp3"):
                p.unlink(missing_ok=True)
            for p in out_dir.glob("*.json"):
                p.unlink(missing_ok=True)
    from . import tts_voxcpm
    return tts_voxcpm.synthesize(scenes, out_dir, item=item, deadline=deadline)
