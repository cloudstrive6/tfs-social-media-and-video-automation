"""Merged voice units for the Gemini narrator: several script lines in one request, cut back into one clip a line.

Off unless `tts.gemini.units.long_form` is true, and never used for a Short. With it on, a long-form's lines are
voiced like this:

1. Unit: consecutive lines of one chapter that still need a voice, at most `max_lines` lines and `max_chars`
   characters of sent text. A unit never crosses a chapter, a cached line or a silent line. A line alone is voiced
   by the single-line path as before.
2. Text: every per-line text rule (cleaning, respellings, numbers to words) is applied to each line on its own, then
   the lines are joined with a blank line between them, so the voice pauses there. A line that ends in a letter or
   a digit gets a full stop for the join; nothing else is added. The style prompt is sent as for a single line.
3. Take: the whole unit is transcribed and scored once (`score_take`) and the script's words get their times
   (`map_words`). A take is cut into its lines only when all of this holds, and is refused whole otherwise:
   a. the word on either side of every line boundary was really heard (a word the listener missed gets a guessed
      time, and a guess is no place to cut by), and there is a silence of at least `min_gap_s` BETWEEN the end of the last word of one
      line and the start of the first word of the next (`drift_s` of slack on either side for word times that are
      a little off). A pause anywhere else, however long, is never a place to cut. The cut is the middle of it.
   b. every script word of a line has its time wholly inside that line's own piece, and no word has zero length.
   A mark with nothing to say (a lone "..." or dash) is not a word here: the edge of a line is its last or first
   word with something to say.
   c. each cut piece, listened to again on its own, begins with its line's first word and ends with its line's
      last word (compared as spoken, by letter match on that word with EDGE_MATCH, so a number read out or a
      slightly different spelling still counts). A cut inside a line leaves the wrong word at an edge.
   The pieces are an exact partition of the take: nothing is dropped and nothing is doubled.
4. Bar: each line is then judged twice with the letter-match threshold and heard rule a single line must pass: on
   its share of the unit's transcript, and on a transcript of its own cut piece, listened to again on its own.
   Both must pass. A line that passes is written at once, in exactly the files the single-line path writes
   (<id:03d>.mp3 and <id:03d>.json with words, duration, take, letter_match, heard), so nothing downstream changes
   and a later re-voice of one line is a single-line request.
5. Redo: lines that failed cost a retake of the unit, up to `takes`. Lines that still failed are then voiced one by
   one by the single-line path (the same voice, never another engine), with its own takes and its own floor.

Every request is counted in the day's ledger and none is made without a reserve: `takes` for every unit up front
(a sitting is granted whole units), and before the single-line fallback as many more as its lines can cost. When
those do not fit in the day, the lines wait like the rest of a sitting, with everything that passed cached.
"""
from __future__ import annotations

import json
import logging
import tempfile
from pathlib import Path

import numpy as np

from . import tts_voxcpm as vx
from .tts import Clip, VoiceQuotaWait, clean

log = logging.getLogger(__name__)

JOIN = "\n\n"                 # a blank line between lines: the voice reads it as a paragraph pause
GAP_DB = 35.0                 # a frame this far under the take's loudest frame counts as silence
FRAME_S, HOP_S = 0.02, 0.005  # the level is read in 20 ms frames, 5 ms apart
EDGE_MATCH = 0.7              # letter match a piece's first and last heard word must reach against the line's own
# what may follow the last real character of a line: closing quotes (straight and curly), asterisks, brackets
_CLOSERS = "\"')]}*\u2019\u201d\u00bb "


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
    for name, kind, low in (("max_lines", int, 2), ("max_chars", int, 1), ("min_gap_s", (int, float), None),
                            ("drift_s", (int, float), 0)):
        v = raw.get(name)
        if isinstance(v, bool) or not isinstance(v, kind) or (v <= 0 if low is None else v < low):
            raise UnitConfigError(f"tts.gemini.units.{name} is missing or not a valid number")
        out[name] = v
    if out["drift_s"] >= out["min_gap_s"]:      # else a pause inside a line could count as the boundary's
        raise UnitConfigError("tts.gemini.units.drift_s must be smaller than min_gap_s")
    return out


# ---------------------------------------------------------------- units and their text
def sent_line(text: str) -> str:
    """One line as it is sent inside a unit: the single-line text, with a full stop added only when its last real
    character (closing quotes, asterisks and brackets aside) is a letter or a digit. A line that already ends in
    any punctuation is sent as it is."""
    line = vx.spoken(text).strip()
    core = line.rstrip(_CLOSERS)
    return line + "." if core and core[-1].isalnum() else line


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


def _job(scenes: list, out_dir: Path) -> tuple[list[str], list[int], list[list[int]], int, dict]:
    from . import tts_gemini
    cfg = settings()
    texts, ids = [clean(s.text, False) for s in scenes], [s.id for s in scenes]
    chapters = [getattr(s, "chapter", "") or "" for s in scenes]
    takes = max(1, int(tts_gemini._cfg().get("takes", tts_gemini.TAKES)))
    units = plan(tts_gemini._unvoiced(texts, out_dir, ids), texts, chapters, cfg["max_lines"], cfg["max_chars"])
    return texts, ids, units, takes, cfg


def requests_needed(scenes: list, out_dir: Path) -> int:
    """What is reserved before the first request: `takes` for every unit not voiced yet. The single-line fallback
    of a unit's failed lines is reserved on top only when it is needed (`takes` a failed line)."""
    _, _, units, takes, _ = _job(scenes, out_dir)
    return len(units) * takes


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
    """The middle sample of the longest silence inside [t0, t1] (only the part of a silence that lies inside
    counts), or None when that is shorter than `min_gap` seconds. Of two equally long, the first."""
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


def _heard_at(word: tuple, heard: list) -> bool:
    """True when this script word's time comes from words the listener really heard, not from a guess between its
    neighbours: some heard word shares a spoken token with it and lies inside its time."""
    w, s, e = word
    mine = set(vx.norm(w))
    return any(s - 0.002 <= hs and he <= e + 0.002 and mine & set(vx.norm(hw)) for hw, hs, he in heard)


def _edge(word: str, heard: list[str], end: bool) -> bool:
    """True when the piece's transcript begins (or, with `end`, ends) with this script word. The word is compared
    as it is spoken, against the first (last) one to n heard words, n being its spoken tokens: a number is heard
    as one word or as several, and a word may be spelled a little differently. Never more than n: one word too
    many is the very thing a cut inside a line leaves behind."""
    n = len(vx.norm(word))
    return any(vx.letter_match(word, " ".join(heard[-m:] if end else heard[:m])) >= EDGE_MATCH
               for m in range(1, min(n, len(heard)) + 1))


def split_take(texts: list[str], pick: dict, threshold: float, min_gap: float, drift: float, tmp: Path,
               tag: str = "unit", skip: tuple | set = ()):
    """Cuts one scored unit take into its lines and judges each. Returns (pieces, "") or (None, why the take is
    refused). Each piece: audio, sr, dur, words (script words with times from the piece's own start), heard and
    match (of the piece's own transcript), unit_heard and unit_match (its share of the unit's transcript), rule, ok.
    Positions in `skip` are cut but not listened to again (ok is False for them)."""
    y, sr = vx.read_wav(Path(pick["path"]).read_bytes())
    dur = len(y) / sr
    words = vx.map_words(" ".join(texts), pick["words"], dur)
    ends = [int(n) for n in np.cumsum([len(t.split()) for t in texts])]
    quiet, frame, hop = _quiet(y, sr)
    said = [bool(vx.norm(w)) for w, _, _ in words]           # a lone mark has nothing to say and no time of its own
    cuts = [0]
    for n in range(len(texts) - 1):
        last = max(i for i in range(ends[n - 1] if n else 0, ends[n]) if said[i])
        first = min(i for i in range(ends[n], ends[n + 1]) if said[i])
        for word, which, line in ((words[last], "last", n + 1), (words[first], "first", n + 2)):
            if not _heard_at(word, pick["words"]):
                return None, f"the {which} word of line {line} ({word[0]!r}) was not heard, so its time is a guess"
        t0, t1 = words[last][2], words[first][1]               # the end of this line, the start of the next
        c = _cut(quiet, frame, hop, sr, t0 - drift, t1 + drift, min_gap)
        if c is None or c <= cuts[-1]:
            return None, f"no silence of {min_gap} s between the last word of line {n + 1} and the first of line {n + 2}"
        cuts.append(c)
    cuts.append(len(y))
    start = 0
    for i in range(len(texts)):                                # every word inside its own piece, none of zero length
        a, b = cuts[i] / sr, cuts[i + 1] / sr
        for k, (w, s, e) in enumerate(words[start:ends[i]], start):
            if said[k] and not (a <= s < e <= b):
                return None, (f"the time of {w!r} in line {i + 1} ({s:.2f} to {e:.2f} s) is not inside the line's "
                              f"own piece ({a:.2f} to {b:.2f} s)")
        start = ends[i]
    pieces, start = [], 0
    for i, text in enumerate(texts):
        a, b = cuts[i], cuts[i + 1]
        t0, d = a / sr, (b - a) / sr
        own = []
        for k, (w, s, e) in enumerate(words[start:ends[i]], start):
            if not said[k]:                                    # only a mark is fitted in; a word was checked above
                s = min(max(s, t0), t0 + d)
                e = min(max(e, s), t0 + d)
            own.append((w, round(s - t0, 3), round(e - t0, 3)))
        piece = {"audio": y[a:b], "sr": sr, "dur": d, "words": own,
                 "heard": "", "match": 0.0, "rule": "", "ok": False,
                 "unit_heard": " ".join(w for w, s, e in pick["words"] if a <= (s + e) / 2 * sr < b)}
        piece["unit_match"] = vx.letter_match(text, piece["unit_heard"])
        if i not in skip:
            wav = tmp / f"{tag}_line{i}.wav"
            vx.write_wav(wav, piece["audio"], sr)
            piece["heard"] = vx._transcribe(wav)[0]            # the cut piece, listened to on its own
            mine = [w for k, (w, _, _) in enumerate(words[start:ends[i]], start) if said[k]]
            heard = [w for w in piece["heard"].split() if vx.norm(w)]
            for word, end, verb in ((mine[0], False, "begins"), (mine[-1], True, "ends")):
                if not _edge(word, heard, end):
                    got = repr(heard[-1 if end else 0]) if heard else "nothing"
                    return None, f"the piece cut for line {i + 1} {verb} with {got} where the line {verb} with {word!r}"
            piece["match"] = vx.letter_match(text, piece["heard"])
            piece["rule"] = vx.heard_problem(text, piece["unit_heard"]) or vx.heard_problem(text, piece["heard"])
            piece["ok"] = min(piece["unit_match"], piece["match"]) >= threshold and not piece["rule"]
        start = ends[i]
        pieces.append(piece)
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
        pieces, why = split_take(mine, pick, threshold, cfg["min_gap_s"], cfg["drift_s"], tmp, f"unit_{name}_t{k}",
                                 skip=set(done))
        if pieces is None:
            log.warning("unit %s: take %s refused, %s (whole unit letter match %.3f)", name, k, why, pick["match"])
            continue
        for j, piece in enumerate(pieces):
            if piece["ok"] and j not in done:
                _write(piece, k, ids[unit[j]], out_dir, tmp)
                done.add(j)
        log.info("unit %s: take %s whole letter match %.3f; lines (in the unit, on its own) %s", name, k,
                 pick["match"], ", ".join(
                     f"{ids[unit[j]]} {p['unit_match']:.3f} {p['match']:.3f}{'' if j in done else ' FAILED'}"
                     for j, p in enumerate(pieces)))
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
    in the day's requests voices the whole units that do, keeps them, and waits (VoiceQuotaWait) for the rest. With
    room for not even one unit it makes no request and writes nothing to the ledger."""
    from . import tts_gemini, voice_requests
    texts, ids, units, takes, cfg = _job(scenes, out_dir)
    who = voice_requests.who(item, kind, sample)
    out_dir.mkdir(parents=True, exist_ok=True)
    with voice_requests.Lease(voice_requests.from_config(), who, len(units) * takes, unit=takes) as lease:
        fit = len(units) if lease.lines is None else lease.lines             # one "line" of the lease is one unit
        wait = {i for u in units[fit:] for i in u}
        failed: list[int] = []
        with tempfile.TemporaryDirectory() as td:
            for u in units[:fit]:
                if len(u) > 1:
                    failed += voice_unit(u, texts, ids, out_dir, Path(td), takes, cfg, before_call=lease.spend)
        if failed:
            # what the unit takes left of the reserve, less what the lines that are alone still need
            spare = lease.granted - lease.made - takes * sum(1 for u in units[:fit] if len(u) == 1)
            ok = len(failed) if lease.more(len(failed) * takes - spare) else max(0, spare) // takes
            if ok < len(failed):
                log.warning("%s: lines %s failed their unit and wait: no room today for their single takes",
                            who.item, ", ".join(str(ids[i]) for i in failed[ok:]))
            wait |= set(failed[ok:])
        now = [i for i in range(len(texts)) if i not in wait]        # cached, voiced, alone, or failed with a reserve
        clips = tts_gemini.synthesize_scenes([texts[i] for i in now], out_dir, ids=[ids[i] for i in now],
                                             before_call=lease.spend)
        if not wait:
            return clips
    voiced = sum(len(u) for u in units[:fit]) - len(wait & {i for u in units[:fit] for i in u})
    raise VoiceQuotaWait(f"{who.item} ({who.group}) voiced {voiced} lines in this sitting ({lease.made} requests) "
                         f"and waits for {len(wait)} more: it {lease.why or 'has no room today'}")
