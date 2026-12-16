"""Merged voice units for the Gemini narrator: several script lines in one request, cut back into one clip a line.

Off unless `tts.gemini.units.long_form` is true, and never used for a Short. With it on, a long-form's lines are
voiced like this:

1. Unit: consecutive lines of one chapter that still need a voice, at most `max_lines` lines and `max_chars`
   characters of sent text. A unit never crosses a chapter, a cached line or a silent line. A line alone is voiced
   by the single-line path as before.
2. Text: every per-line text rule (cleaning, respellings, numbers to words) is applied to each line on its own, then
   the lines are joined with a blank line between them, so the voice pauses there. The style prompt is sent as for
   a single line.
3. Take: the whole unit is transcribed and scored once (`score_take`), the script's words get their times
   (`map_words`), and each line boundary is cut in the middle of the silence found between the last word of one line
   and the first word of the next. A take with no silence of at least `min_gap_s` at a boundary is refused whole.
   The pieces are an exact partition of the take: nothing is dropped and nothing is doubled.
4. Bar: each line is then judged on its own span with the same letter-match threshold and heard rule a single line
   must pass. A line that passes is written at once, in exactly the files the single-line path writes
   (<id:03d>.mp3 and <id:03d>.json with words, duration, take, letter_match, heard), so nothing downstream changes
   and a later re-voice of one line is a single-line request.
5. Redo: lines that failed cost a retake of the unit, up to `takes`. Lines that still failed are then voiced one by
   one by the single-line path (the same voice, never another engine), with its own takes and its own floor.

Every request is counted in the day's ledger. The worst case reserved for a unit of n lines is
takes x (1 + n): every unit take, then every line singly. A sitting is granted whole units.
"""
from __future__ import annotations

import json
import logging
import re
import tempfile
from pathlib import Path

import numpy as np

from . import tts_voxcpm as vx
from .tts import Clip, VoiceQuotaWait, clean

log = logging.getLogger(__name__)

JOIN = "\n\n"                 # a blank line between lines: the voice reads it as a paragraph pause
GAP_DB = 35.0                 # a frame this far under the take's loudest frame counts as silence
FRAME_S, HOP_S = 0.02, 0.005  # the level is read in 20 ms frames, 5 ms apart
_ENDS = re.compile(r"[.!?][\"')\]]*$")


class UnitConfigError(RuntimeError):
    """tts.gemini.units is switched on but a value is missing or wrong."""


def _raw() -> dict:
    from . import tts_gemini
    units = tts_gemini._cfg().get("units")
    return units if isinstance(units, dict) else {}


def on(kind: str | None) -> bool:
    """True only for a long-form (or a sample of one) with the switch on. A Short never uses units."""
    return kind == "long_form" and _raw().get("long_form") is True


def settings() -> dict:
    """The validated numbers of tts.gemini.units. Nothing is defaulted here: the config carries each value once."""
    raw, out = _raw(), {}
    for name, kind, low in (("max_lines", int, 2), ("max_chars", int, 1), ("min_gap_s", (int, float), 0),
                            ("window_s", (int, float), 0)):
        v = raw.get(name)
        if isinstance(v, bool) or not isinstance(v, kind) or v < low or (low == 0 and v <= 0):
            raise UnitConfigError(f"tts.gemini.units.{name} is missing or not a valid number")
        out[name] = v
    return out


# ---------------------------------------------------------------- units and their text
def sent_line(text: str) -> str:
    """One line as it is sent inside a unit: the single-line text, closed with a full stop if it has no end mark."""
    line = vx.spoken(text).strip()
    return line if _ENDS.search(line) else line + "."


def sent_text(texts: list[str]) -> str:
    return JOIN.join(sent_line(t) for t in texts)


def plan(todo: list[int], texts: list[str], chapters: list[str], max_lines: int, max_chars: int) -> list[list[int]]:
    """Positions still to voice, grouped into units: neighbours in the script, one chapter, within both limits."""
    units: list[list[int]] = []
    size = 0
    for i in todo:
        n = len(sent_line(texts[i]))
        cur = units[-1] if units else None
        if (cur and i == cur[-1] + 1 and chapters[i] == chapters[cur[-1]] and len(cur) < max_lines
                and size + len(JOIN) + n <= max_chars):
            cur.append(i)
            size += len(JOIN) + n
        else:
            units.append([i])
            size = n
    return units


def cost(unit: list[int], takes: int) -> int:
    """The most requests one unit can cost: every unit take, then every line of it singly."""
    return takes if len(unit) == 1 else takes * (1 + len(unit))


def _job(scenes: list, out_dir: Path) -> tuple[list[str], list[int], list[list[int]], int, dict]:
    from . import tts_gemini
    cfg = settings()
    texts, ids = [clean(s.text, False) for s in scenes], [s.id for s in scenes]
    chapters = [getattr(s, "chapter", "") or "" for s in scenes]
    takes = max(1, int(tts_gemini._cfg().get("takes", tts_gemini.TAKES)))
    units = plan(tts_gemini._unvoiced(texts, out_dir, ids), texts, chapters, cfg["max_lines"], cfg["max_chars"])
    return texts, ids, units, takes, cfg


def requests_needed(scenes: list, out_dir: Path) -> int:
    """The true worst case for what is not voiced yet: the unit takes plus the single-line fallback."""
    _, _, units, takes, _ = _job(scenes, out_dir)
    return sum(cost(u, takes) for u in units)


# ---------------------------------------------------------------- cutting one take
def _quiet(y: np.ndarray, sr: int) -> tuple[np.ndarray, int, int]:
    """(silent frames, frame, hop). Frame i covers samples [i * hop, i * hop + frame)."""
    frame, hop = max(1, int(FRAME_S * sr)), max(1, int(HOP_S * sr))
    if len(y) < frame:
        return np.zeros(0, bool), frame, hop
    frames = np.lib.stride_tricks.sliding_window_view(y, frame)[::hop]
    rms = np.sqrt(np.mean(np.square(frames, dtype=np.float64), axis=1))
    return rms <= rms.max() * 10 ** (-GAP_DB / 20), frame, hop


def _cut(quiet: np.ndarray, frame: int, hop: int, sr: int, t0: float, t1: float, min_gap: float) -> int | None:
    """The middle sample of the longest silence that lies wholly inside [t0, t1], or None when that silence is
    shorter than `min_gap` seconds."""
    first = max(0, int(np.ceil(t0 * sr / hop)))
    last = min(len(quiet) - 1, int((t1 * sr - frame) // hop))
    best, run = None, None
    for i in range(first, last + 2):
        if i <= last and quiet[i]:
            run = i if run is None else run
            continue
        if run is not None:
            a, b = run * hop, (i - 1) * hop + frame
            if best is None or b - a > best[1] - best[0]:
                best = (a, b)
            run = None
    if best is None or (best[1] - best[0]) / sr < min_gap:
        return None
    return (best[0] + best[1]) // 2


def split_take(texts: list[str], pick: dict, threshold: float, min_gap: float, window: float):
    """Cuts one scored unit take into its lines. Returns (pieces, "") or (None, why the take is refused).
    Each piece: audio, sr, dur, words (script words with times from the piece's own start), heard, match, rule, ok."""
    y, sr = vx.read_wav(Path(pick["path"]).read_bytes())
    dur = len(y) / sr
    words = vx.map_words(" ".join(texts), pick["words"], dur)
    ends = np.cumsum([len(t.split()) for t in texts])
    quiet, frame, hop = _quiet(y, sr)
    cuts = [0]
    for n in range(len(texts) - 1):
        last, first = words[ends[n] - 1], words[ends[n]]
        lo, hi = min(last[2], first[1]), max(last[2], first[1])
        c = _cut(quiet, frame, hop, sr, lo - window, hi + window, min_gap)
        if c is None or c <= cuts[-1]:
            return None, f"no silence of {min_gap} s between lines {n + 1} and {n + 2}"
        cuts.append(c)
    cuts.append(len(y))
    pieces, start = [], 0
    for i, text in enumerate(texts):
        a, b = cuts[i], cuts[i + 1]
        t0, d = a / sr, (b - a) / sr
        heard = " ".join(w for w, s, e in pick["words"] if a <= (s + e) / 2 * sr < b)
        match, rule = vx.letter_match(text, heard), vx.heard_problem(text, heard)
        own = []
        for w, s, e in words[start:ends[i]]:
            s = min(max(0.0, s - t0), d)
            own.append((w, round(s, 3), round(min(max(s, e - t0), d), 3)))
        start = ends[i]
        pieces.append({"audio": y[a:b], "sr": sr, "dur": d, "words": own, "heard": heard, "match": match,
                       "rule": rule, "ok": match >= threshold and not rule})
    return pieces, ""


# ---------------------------------------------------------------- voicing
def _write(piece: dict, take: int, sid: int, out_dir: Path, tmp: Path) -> None:
    """One line's clip and word times, in the single-line path's own shape. The .json is written last: it is what
    marks the line as voiced."""
    from . import tts_gemini
    cfg = tts_gemini._cfg()
    wav = tmp / f"{sid:03d}_line.wav"
    vx.write_wav(wav, piece["audio"], piece["sr"])
    d = vx._encode(wav, out_dir / f"{sid:03d}.mp3")
    payload = {"words": piece["words"], "duration": d, "provider": "gemini",
               "model": cfg.get("model", tts_gemini.MODEL), "voice": cfg.get("voice", tts_gemini.VOICE),
               "take": take, "letter_match": round(piece["match"], 3), "heard": piece["heard"]}
    (out_dir / f"{sid:03d}.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def voice_unit(unit: list[int], texts: list[str], ids: list[int], out_dir: Path, tmp: Path, takes: int, cfg: dict,
               before_call=None) -> list[int]:
    """Voices one unit of two or more lines. Returns the positions that passed in no take; the caller voices those
    singly. A line is written the first time it passes, so a later fault never loses it."""
    from . import tts_gemini
    mine = [texts[i] for i in unit]
    threshold = float(tts_gemini._cfg().get("threshold", tts_gemini.THRESHOLD))
    name = f"{ids[unit[0]]:03d}-{ids[unit[-1]]:03d}"
    done: set[int] = set()
    for k in range(takes):
        if before_call:
            before_call()
        data = tts_gemini._call(sent_text(mine))
        pick = vx.score_take(" ".join(mine), data, tmp, f"unit_{name}_t{k}")
        pieces, why = split_take(mine, pick, threshold, cfg["min_gap_s"], cfg["window_s"])
        if pieces is None:
            log.warning("unit %s: take %s refused, %s (whole unit letter match %.3f)", name, k, why, pick["match"])
            continue
        for j, piece in enumerate(pieces):
            if piece["ok"] and j not in done:
                _write(piece, k, ids[unit[j]], out_dir, tmp)
                done.add(j)
        log.info("unit %s: take %s whole letter match %.3f; lines %s", name, k, pick["match"], ", ".join(
            f"{ids[unit[j]]} {p['match']:.3f}{'' if p['ok'] else ' FAILED'}" for j, p in enumerate(pieces)))
        if len(done) == len(unit):
            break
    failed = [unit[j] for j in range(len(unit)) if j not in done]
    if failed:
        log.warning("unit %s: lines %s passed in no unit take; they are voiced singly", name,
                    ", ".join(str(ids[i]) for i in failed))
    return failed


def synthesize(scenes: list, out_dir: Path, item: str | None = None, kind: str | None = None,
               sample: bool = False) -> list[Clip]:
    """The unit path of tts_gemini.synthesize: the same arguments, cache files and result. A job that does not fit
    in the day's requests voices the whole units that do, keeps them, and waits (VoiceQuotaWait) for the rest."""
    from . import tts_gemini, voice_requests
    texts, ids, units, takes, cfg = _job(scenes, out_dir)
    costs = [cost(u, takes) for u in units]
    who = voice_requests.who(item, kind, sample)
    out_dir.mkdir(parents=True, exist_ok=True)
    with voice_requests.Lease(voice_requests.from_config(), who, sum(costs)) as lease:
        fit, spent = 0, 0
        while fit < len(units) and spent + costs[fit] <= lease.granted:
            spent, fit = spent + costs[fit], fit + 1
        later = {i for u in units[fit:] for i in u}
        with tempfile.TemporaryDirectory() as td:
            for u in units[:fit]:
                if len(u) > 1:
                    voice_unit(u, texts, ids, out_dir, Path(td), takes, cfg, before_call=lease.spend)
        now = [i for i in range(len(texts)) if i not in later]       # what is left of these is voiced singly
        clips = tts_gemini.synthesize_scenes([texts[i] for i in now], out_dir, ids=[ids[i] for i in now],
                                             before_call=lease.spend)
        if not later:
            return clips
    lines = sum(len(u) for u in units[:fit])
    raise VoiceQuotaWait(f"{who.item} ({who.group}) voiced {lines} lines in {fit} units in this sitting "
                         f"({lease.made} requests) and waits for the rest: it {lease.why or 'has no room today'}")
