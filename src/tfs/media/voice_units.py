"""Merged voice units for the Gemini narrator: several script lines in one request, cut back into one clip a line.

Off unless `tts.gemini.units.long_form` is true, and never used for a Short. With it on, a long-form's lines are
voiced like this:

1. Unit: consecutive lines of one chapter that still need a voice, at most `max_lines` lines and `max_chars`
   characters of sent text. A unit never crosses a chapter, a cached line or a silent line. A line alone is voiced
   by the single-line path as before. Two lines are never joined when the words at their meeting edges are alike
   (`clash`): if one line ends with the word the next begins with, a cut one word off leaves both pieces looking
   right. Nor when a phrase of two or more words near the end of one line comes again near the start of the
   next: a repeated phrase beside a boundary is where a cut is easiest to get wrong. And a unit whose every take
   was refused is remembered beside the clips (MEMO): later sittings send its lines singly and spend no unit take
   on it again.
2. Text: every per-line text rule (cleaning, respellings, numbers to words) is applied to each line on its own, then
   the lines are joined with a blank line and the voice's own pause tag between them (JOIN), so it pauses there: a
   blank line alone was read straight through at 5 of 19 refused boundaries of a full-length sample (2026-12-21).
   A line that ends in a letter or a digit gets a full stop for the join; nothing else is added to a line. The style
   prompt is sent as for a single line. A tag (or any stray word) said aloud between two lines refuses the take when
   either listening hears it: the unit's (more was heard there than the script has) or the piece's (a wrong edge).
3. Take: the whole unit is transcribed and scored once (`score_take`) and the script's words get their times
   (`map_words`). Those times only PROPOSE where to cut; what a cut piece says when it is listened to again on its
   own is what proves it. Line by line, in order:
   a. The proposals for the end of a line, best first, TRY_MOST at most: the silence between the end of its last
      word and the start of the next line's first word (`drift_s` of slack on either side), when both were really
      heard; then every silence between the nearest really heard words of the two lines, those words included
      (a listener often stretches a word over the pause beside it), the longest first. A silence shorter than
      `min_gap_s` is never a place to cut. The cut is the middle of it.
   b. A mark with nothing to say (a lone "..." or dash) is not a word here: the edge of a line is its last or first
      word with something to say.
   c. The cut piece, listened to again on its own, begins with its line's first word and ends with its line's
      last word (compared as spoken, by letter match on that word with EDGE_MATCH, so a number read out or a
      slightly different spelling still counts; so does a word heard split in two or two words heard as one, when
      the letters are exactly the same). When the listener wrote that word as something else, the few words at the
      edge are read together and must beat every reading a wrong cut would leave there (`_in_place`). A cut inside
      a line leaves the wrong word at an edge. The take's own two ends were not cut and are left to d. and the bar.
   d. The cut piece reads more like its own line than like any SHIFTED reading of it: the line with up to
      SHIFT_MOST words of a neighbour added at either end, or with up to that many of its own missing there. A
      piece cut some words off reads exactly like one of those, whatever its edges look like, so this needs no
      rule about which words meet. A tie is refused as well.
   The first proposal whose piece passes c. and d. is the cut. When none does, the take is refused whole, and so is
   a take whose last piece does not pass. Every piece of every take goes through this, the lines voiced by an
   earlier take too: a take whose cut is not proven on every piece writes nothing.
   Nothing said is dropped or doubled: the pieces share the take out between them, less the dead silence (STILL_DB)
   at a cut beyond EDGE_KEEP seconds on either side of it, and never less a word the unit's listener heard. Each word's time comes from the piece's own transcript, exactly as the
   single-line path times a line.
4. Bar: each line is then judged twice with the letter-match threshold and heard rule a single line must pass: on
   its share of the unit's transcript, and on a transcript of its own cut piece, listened to again on its own.
   Both must pass. A line that passes is written at once, in exactly the files the single-line path writes
   (<id:03d>.mp3 and <id:03d>.json with words, duration, take, letter_match, heard), so nothing downstream changes
   and a later re-voice of one line is a single-line request.
5. Redo: lines that failed cost a retake of the unit, up to `takes`. Lines that still failed are then voiced one by
   one by the single-line path (the same voice, never another engine), with its own takes and its own floor.

Every request is counted in the day's ledger and none is made without a reserve: `takes` for every unit up front
(a sitting is granted whole units), and before the single-line fallback as many more as its lines can cost. When
those do not all fit in the day, as many whole lines as fit are voiced and the others wait like the rest of a
sitting, with everything that passed cached.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import logging
import tempfile
from pathlib import Path

import numpy as np

from . import tts_voxcpm as vx
from .tts import Clip, VoiceQuotaWait, clean

log = logging.getLogger(__name__)

JOIN = "\n\n<short pause>\n\n"   # between lines: a paragraph break and the voice's documented inline pause tag
STILL_DB = 55.0               # only a frame this far under it is ever left out of a clip: a quiet word is not silence
EXTRA_LETTERS = 3             # letters more than the script has, between two lines, that a respelling may explain
TAG_WORDS = ("pause", "short")   # the words of the pause tag: heard and not in the script, the voice read it out
EXTRA_NEAR = 2                # tokens either side of a boundary where a word the script does not have refuses the take
GAP_DB = 35.0                 # a frame this far under the take's loudest frame counts as silence
FRAME_S, HOP_S = 0.02, 0.005  # the level is read in 20 ms frames, 5 ms apart
EDGE_MATCH = 0.7              # letter match a piece's first and last heard word must reach against the line's own
EDGE_WORDS = 3                # words read together at a cut edge when the edge word itself was written differently
EDGE_LEAD = 0.1               # by how much they must beat every reading a wrong cut would leave at that edge
SHIFT_MOST = 6                # a piece is read against every cut up to this many spoken tokens off, at either end
TRY_MOST = 4                  # places tried for one boundary before the take is refused; each costs one listening
EDGE_KEEP = 0.25              # silence kept on either side of a cut; a longer pause would slow the narration down
SHIFT_MARGIN = 0.0            # by how much its own line must beat each of those readings; an equal score is refused
PHRASE_SPAN = 8               # the tokens at the end of one line and the start of the next searched for a phrase
MEMO = "units_refused.json"   # beside the clips: the units whose every take was refused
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


def _sayable(text: str) -> list[str]:
    return [w for w in text.split() if vx.norm(w)]


EAR = str.maketrans("ui", "oe")   # Tagalog writes one sound two ways: yon and yun, noong and nung, lalaki and lalake


def _ear(text: str) -> list[str]:
    """The spoken tokens of a text as the ear takes them: `norm`, with u read as o and i as e. The listener writes
    a Tagalog word in whichever of its spellings it likes (found on real takes, 2026-12-17: every merged take was
    refused because `yon` came back as `yun`). Only the checks that ask whether two edge words are the same word
    read this way (_alike, _flat). Whether a word was heard where it was timed (_heard_at) and the score of a line
    against its neighbours' words (nearest_shift) read the words as written."""
    return [token.translate(EAR) for token in vx.norm(text)]


def _alike(a: str, b: str) -> bool:
    """Alike as written or alike to the ear. Either is enough, so reading by ear can only add to what is alike:
    lines kept out of one unit as written (clash) are never let in by it."""
    return (vx.letter_match(a, b) >= EDGE_MATCH
            or difflib.SequenceMatcher(None, " ".join(_ear(a)), " ".join(_ear(b)), autojunk=False).ratio() >= EDGE_MATCH)


def clash(before: str, after: str) -> bool:
    """True when two neighbouring lines must not share a unit. It reads both lines as the spoken tokens the cut
    checks read (`norm`: a hyphen word is two tokens, a number is its words), never as written words, and splits
    the unit when the last one, two or three tokens of the first line, run together, are alike (EDGE_MATCH; the
    same letters count too) the first one, two or three of the second, run together. So "araw-araw" | "Araw araw",
    "diba" | "Di ba" and "22" | "Two two" are all the same word meeting itself. The token next to the edge is
    compared as well: the last against the second of the next line, the first against the one before last.
    Any alike edge splits the unit, doubled or not: it is the simplest rule that is safe.
    A repeated phrase splits it too: two or more neighbouring tokens among the last PHRASE_SPAN of the first
    line that come again, each alike its own counterpart, among the first PHRASE_SPAN of the second ("para sa
    bayan" | "Sa bayan na ito"). Token by token, not run together: run together, the place where one word ends
    is lost and unlike phrases look alike. The cutter's own check on shifted readings is what refuses a wrong
    cut; this only keeps the takes most likely to be refused from being asked for."""
    a, b = vx.norm(before), vx.norm(after)
    if not a or not b:
        return False
    ends = ["".join(a[-n:]) for n in range(1, min(3, len(a)) + 1)]
    starts = ["".join(b[:n]) for n in range(1, min(3, len(b)) + 1)]
    if (any(_alike(x, y) for x in ends for y in starts) or (len(b) > 1 and _alike(a[-1], b[1]))
            or (len(a) > 1 and _alike(b[0], a[-2]))):
        return True
    tail, head = a[-PHRASE_SPAN:], b[:PHRASE_SPAN]
    return any(_alike(tail[i], head[j]) and _alike(tail[i + 1], head[j + 1])
               for i in range(len(tail) - 1) for j in range(len(head) - 1))


def _key(lines: list[str]) -> str:
    return hashlib.sha256(JOIN.join(lines).encode("utf-8")).hexdigest()[:16]


def refused_before(out_dir: Path) -> dict:
    """{unit key: {"takes": refused takes, "lines": [line keys]}} of the units that did not cut in this folder."""
    try:
        memo = json.loads((out_dir / MEMO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    good = isinstance(memo, dict) and all(
        isinstance(unit, dict) and isinstance(unit.get("lines"), list) and all(isinstance(k, str) for k in unit["lines"])
        for unit in memo.values())
    return memo if good else {}                # any other shape reads as no memo: the units are simply tried


def _remember(out_dir: Path, lines: list[str], takes: int) -> None:
    memo = refused_before(out_dir)
    memo[_key(lines)] = {"takes": takes, "lines": [_key([t]) for t in lines]}
    try:
        with open(out_dir / MEMO, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(memo, sort_keys=True) + "\n")
    except OSError as e:                       # the lines are still voiced singly now; only the memory is lost
        log.warning("the refused unit could not be noted in %s (%s); a later sitting may try it again", MEMO,
                    type(e).__name__)


def plan(todo: list[int], texts: list[str], chapters: list[str], max_lines: int, max_chars: int,
         alone: tuple | set = ()) -> list[list[int]]:
    """Positions still to voice, grouped into units: neighbours in the script, one chapter, within both limits,
    with no alike words at the edges where two lines meet. A position in `alone` is never joined to another."""
    units: list[list[int]] = []
    size = 0
    for i in todo:
        n = len(sent_line(texts[i]))
        cur = units[-1] if units else None
        if (cur and i == cur[-1] + 1 and chapters[i] == chapters[cur[-1]] and len(cur) < max_lines
                and size + len(JOIN) + n <= max_chars and i not in alone and cur[-1] not in alone
                and not clash(texts[cur[-1]], texts[i])):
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
    known = {k for unit in refused_before(out_dir).values() for k in unit["lines"]}
    todo = tts_gemini._unvoiced(texts, out_dir, ids)
    units = plan(todo, texts, chapters, cfg["max_lines"], cfg["max_chars"],
                 alone={i for i in todo if _key([texts[i]]) in known})
    return texts, ids, units, takes, cfg


def requests_needed(scenes: list, out_dir: Path) -> int:
    """What is reserved before the first request: `takes` for every unit not voiced yet. The single-line fallback
    of a unit's failed lines is reserved on top only when it is needed (`takes` a failed line)."""
    _, _, units, takes, _ = _job(scenes, out_dir)
    return len(units) * takes


# ---------------------------------------------------------------- cutting one take
def _quiet(y: np.ndarray, sr: int, under: float = GAP_DB) -> tuple[np.ndarray, int, int]:
    """(silent frames, frame, hop). Frame i covers samples [i * hop, i * hop + frame)."""
    frame, hop = max(1, int(FRAME_S * sr)), max(1, int(HOP_S * sr))
    if len(y) < frame:
        return np.zeros(0, bool), frame, hop
    frames = np.lib.stride_tricks.sliding_window_view(y, frame)[::hop]
    rms = np.sqrt(np.mean(np.square(frames, dtype=np.float64), axis=1))
    return rms <= rms.max() * 10 ** (-under / 20), frame, hop


def _silences(quiet: np.ndarray, frame: int, hop: int, sr: int, t0: float, t1: float,
              min_gap: float) -> list[tuple[int, int]]:
    """The silences inside [t0, t1] in samples, the longest first and of two equally long the earlier. Only the part
    of a silence that lies inside counts, and none is shorter than `min_gap` seconds."""
    first = max(0, int(np.ceil(t0 * sr / hop)))
    last = min(len(quiet) - 1, int((t1 * sr - frame) // hop))
    found, run = [], None
    for i in range(first, last + 2):
        if i <= last and quiet[i]:
            run = i if run is None else run
            continue
        if run is not None:
            a, b = run * hop, (i - 1) * hop + frame
            if (b - a) / sr >= min_gap:
                found.append((a, b))
            run = None
    return sorted(found, key=lambda ab: (ab[0] - ab[1], ab[0]))


def _cut(quiet: np.ndarray, frame: int, hop: int, sr: int, t0: float, t1: float, min_gap: float) -> int | None:
    """The middle sample of the longest silence inside [t0, t1], or None when none is `min_gap` seconds long."""
    found = _silences(quiet, frame, hop, sr, t0, t1, min_gap)
    return (found[0][0] + found[0][1]) // 2 if found else None


def _heard_at(word: tuple, heard: list) -> bool:
    """True when this script word's time comes from words the listener really heard, not from a guess between its
    neighbours: some heard word shares a spoken token with it and lies inside its time."""
    w, s, e = word
    mine = set(vx.norm(w))                   # as written: a word heard in another spelling has only a guessed time,
    return any(s - 0.002 <= hs and he <= e + 0.002 and mine & set(vx.norm(hw)) for hw, hs, he in heard)   # and _edges re-times it


def _flat(words: list[str]) -> str:
    return "".join(_ear(" ".join(words)))


def _respelled(script: list[str], heard: list[str]) -> bool:
    """True when these heard words are these script words in another spelling: alike by letter match with no more
    heard words than the script has spoken tokens, or letter for letter the same once run together ("di ba"
    heard as "diba", "Kasi" as "ka si")."""
    if not script or not heard:
        return False
    tokens = sum(len(vx.norm(w)) for w in script)
    return _flat(script) == _flat(heard) or (len(heard) <= tokens and _alike(" ".join(script), " ".join(heard)))


def _edge(mine: list[str], heard: list[str], end: bool) -> bool:
    """True when the piece's transcript begins (or, with `end`, ends) with the line's first (last) word; `mine`
    is the line's words that have something to say. The word is compared as it is spoken, against the first
    (last) one to n heard words, n being its spoken tokens: a number is heard as one word or as several, and a
    word may be spelled a little differently. Never more than n: one word too many is the very thing a cut inside
    a line leaves behind. Beyond that only letter-for-letter sameness counts: the word heard split in two or
    three, or the line's two or three edge words heard as one."""
    def side(words, m):
        return words[-m:] if end else words[:m]
    if not heard:
        return False
    word = side(mine, 1)[0]
    if any(_alike(word, " ".join(side(heard, m))) for m in range(1, min(len(vx.norm(word)), len(heard)) + 1)):
        return True
    return (any(_flat([word]) == _flat(side(heard, m)) for m in range(2, min(3, len(heard)) + 1))
            or any(_flat(side(mine, k)) == _flat(side(heard, 1)) for k in range(2, min(3, len(mine)) + 1)))


def _in_place(mine: list[str], other: list[str], heard: list[str], end: bool) -> bool:
    """True when a piece's edge holds the line's edge word although the listener wrote it as something else ("Sana
    iya" for "Sa NAIA"). The line's last (first) EDGE_WORDS words, by ear and run together, are matched against as
    many letters at that end of what was heard, and so is every reading a wrong cut would leave there: one to
    EDGE_WORDS of those words gone, or one to EDGE_WORDS of the neighbour's (`other`) added. The line's own reading
    must reach EDGE_MATCH and beat each of them by EDGE_LEAD, or the edge is not proven."""
    def score(ws):
        text = _flat(ws)
        if not text:
            return 0.0
        got = said[-len(text):] if end else said[:len(text)]
        return difflib.SequenceMatcher(None, text, got, autojunk=False).ratio()
    said = _flat(heard)
    if not said:
        return False
    near = mine[-2 * EDGE_WORDS:] if end else mine[:2 * EDGE_WORDS]
    wrong = []
    for k in range(1, EDGE_WORDS + 1):
        if k < len(near):
            wrong.append((near[:-k] if end else near[k:])[-EDGE_WORDS if end else 0:None if end else EDGE_WORDS])
        if k <= len(other):
            wrong.append(near[-EDGE_WORDS:] + other[:k] if end else other[-k:] + near[:EDGE_WORDS])
    own = score(near[-EDGE_WORDS:] if end else near[:EDGE_WORDS])
    return own >= EDGE_MATCH and all(own - score(w) >= EDGE_LEAD for w in wrong)


def _edges(n: int, words: list, said: list, known: list, ends: list, heard: list):
    """The words on either side of the boundary after line n: (last word of line n, first word of line n + 1) as
    positions, or (None, why). A side whose edge word was not heard as written is taken from what WAS heard
    between the nearest heard words of the two lines, if that is the missing words in another spelling; those
    words then get their time from it. Both sides missing, or nothing like them heard: no boundary."""
    lo, mid, hi = (ends[n - 1] if n else 0), ends[n], ends[n + 1]
    last = max(k for k in range(lo, mid) if said[k])
    first = min(k for k in range(mid, hi) if said[k])
    a = max((k for k in range(lo, mid) if known[k]), default=None)
    b = min((k for k in range(mid, hi) if known[k]), default=None)
    tail = [k for k in range(lo if a is None else a + 1, mid) if said[k]]
    head = [k for k in range(mid, hi if b is None else b) if said[k]]
    if a is None or tail:
        why = f"the last word of line {n + 1} ({words[last][0]!r}) was not heard, so its time is a guess"
    else:
        why = f"the first word of line {n + 2} ({words[first][0]!r}) was not heard, so its time is a guess"
    if a is None or b is None or (tail and head):
        return None, why
    side = tail or head
    if side:
        between = [h for h in heard if words[a][2] - 0.002 <= h[1] and h[2] <= words[b][1] + 0.002]
        if not _respelled([words[k][0] for k in side], [h[0] for h in between]):
            return None, why
        s, e = between[0][1], between[-1][2]
        step = (e - s) / len(side)
        for q, k in enumerate(side):
            words[k] = (words[k][0], round(s + q * step, 3), round(s + (q + 1) * step, 3))
    return (last, first), ""


def _shifted(before: list[str], line: list[str], after: list[str]):
    """Every other way a piece could read if its cuts were up to SHIFT_MOST tokens off: (tokens, what moved). At
    its start the piece may hold the last k tokens of the line before or lack its own first k; at its end it may
    hold the first k of the line after or lack its own last k; both ends in every pairing. An end with no neighbour is
    the take's own: nothing was cut there, so it has no other reading (a word the listener missed there is the bar's
    business, as it is for a line voiced alone). A reading that comes
    out as the line itself is not another reading and is left out."""
    starts, stops = [(0, [], "")], [(0, [], "")]
    for k in range(1, SHIFT_MOST + 1):
        if k <= len(before):
            starts.append((0, before[-k:], f"{k} more at its start"))
        if k <= len(after):
            stops.append((0, after[:k], f"{k} more at its end"))
        if before and k < len(line):
            starts.append((k, [], f"its first {k} gone"))
        if after and k < len(line):
            stops.append((k, [], f"its last {k} gone"))
    for a, pre, at_start in starts:
        for b, post, at_end in stops:
            tokens = pre + line[a:len(line) - b] + post
            if a + b < len(line) and tokens != line:
                yield tokens, " and ".join(x for x in (at_start, at_end) if x)


def nearest_shift(before: str, line: str, after: str, heard: str) -> tuple[float, float, str]:
    """(letter match of a piece's transcript against its own line, the best match against a shifted reading, what
    that reading moved). The lines are read as spoken tokens (`norm`), as everywhere here. With no shifted reading
    at all (a line alone, of one token) the second is -1. The measure is `letter_match`'s own, on the same
    tokens; a reading is only measured in full when it can still be the best."""
    mine = vx.norm(line)
    sm = difflib.SequenceMatcher(None, "", " ".join(vx.norm(heard)), autojunk=False)
    sm.set_seq1(" ".join(mine))
    own, best, what = sm.ratio(), -1.0, ""
    for tokens, moved in _shifted(vx.norm(before), mine, vx.norm(after)):
        sm.set_seq1(" ".join(tokens))
        if sm.real_quick_ratio() > best and sm.quick_ratio() > best:
            m = sm.ratio()
            if m > best:
                best, what = m, moved
    return own, best, what


def _tag_said(script: list[str], said: list[str]) -> str:
    """Why these heard tokens hold a word of the pause tag that the script tokens do not, or ""."""
    for tag in TAG_WORDS:
        if any(_alike(tag, w) for w in said) and not any(_alike(tag, w) for w in script):
            return f"the pause tag was read out ({tag!r})"
    return ""


def _one_too_many(script: list[str], said: list[str]) -> bool:
    """True when more tokens were heard than these script tokens and they read more like the script with one or more
    dropped from an end: a word was added beside one written differently. A word heard split in two ("na iya" for
    "NAIA") reads best whole."""
    def match(ws):
        return difflib.SequenceMatcher(None, "".join(script), "".join(ws), autojunk=False).ratio()
    whole = match(said)
    return any(max(match(said[k:]), match(said[:-k])) > whole for k in range(1, len(said) - len(script) + 1))


def _extra(texts: list[str], heard: list) -> str:
    """Why the unit's transcript shows words said at a boundary that the script does not have, or "". It reads the
    wording alone, with no word times: a word of the pause tag anywhere, or tokens added within EXTRA_NEAR tokens of
    a boundary, on their own or beside a word written in another spelling. Another spelling alone adds nothing."""
    script, said = _ear(" ".join(texts)), _ear(" ".join(h[0] for h in heard))
    tag = _tag_said(script, said)
    if tag:
        return tag
    joins = [int(j) for j in np.cumsum([len(_ear(t)) for t in texts])[:-1]]
    for op, i, k, a, b in difflib.SequenceMatcher(None, script, said, autojunk=False).get_opcodes():
        for n, j in enumerate(joins):
            # an edge word missed, and the word across the boundary heard twice in its place
            across = script[j] if op == "replace" and k == j else script[j - 1] if op == "replace" and i == j else ""
            if (across and b - a <= k - i and any(_alike(across, w) for w in said[a:b])
                    and not any(_alike(across, w) for w in script[i:k])):
                return f"a word from across the boundary after line {n + 1} was heard twice ({across!r})"
        if op != "insert" and not (op == "replace" and _one_too_many(script[i:k], said[a:b])):
            continue
        for n, j in enumerate(joins):
            if i - EXTRA_NEAR <= j <= k + EXTRA_NEAR:
                return f"more was heard beside the boundary after line {n + 1} than the script has ({' '.join(said[a:b])!r})"
    return ""


def _proposals(n: int, words: list, said: list, known: list, ends: list, heard: list, sound: tuple,
               min_gap: float, drift: float) -> tuple[list[int], str]:
    """Where the boundary after line n may be, best first (samples), and what to say when none of them is right."""
    quiet, frame, hop, sr = sound
    lo, mid, hi = (ends[n - 1] if n else 0), ends[n], ends[n + 1]
    a = max((k for k in range(lo, mid) if known[k]), default=None)     # before _edges, which re-times words
    b = min((k for k in range(mid, hi) if known[k]), default=None)
    wide = None if a is None or b is None else (words[a][1], words[b][2])
    if wide:
        between = _flat([h[0] for h in heard if words[a][2] - 0.002 <= h[1] and h[2] <= words[b][1] + 0.002])
        missing = _flat([words[k][0] for k in range(a + 1, b) if said[k]])
        if len(between) > len(missing) + (EXTRA_LETTERS if missing else 0):
            return [], f"more was heard between line {n + 1} and line {n + 2} than the script has there ({between!r})"
    edge, why = _edges(n, words, said, known, ends, heard)
    out = []
    if edge is not None:
        why = f"no silence of {min_gap} s between the last word of line {n + 1} and the first of line {n + 2}"
        c = _cut(quiet, frame, hop, sr, words[edge[0]][2] - drift, words[edge[1]][1] + drift, min_gap)
        out += [] if c is None else [c]
    if wide:
        found = _silences(quiet, frame, hop, sr, *wide, min_gap)
        # the same silence seen through the narrower window has another middle: it is one place, not two
        out += [(s + e) // 2 for s, e in found if not any(s <= c <= e for c in out)]
    return out[:TRY_MOST], why


def _spare(still: np.ndarray, frame: int, hop: int, a: int, b: int, keep: int, inside: list[tuple[int, int]],
           first: bool, last: bool) -> tuple[int, int]:
    """[a, b) less the dead silence (STILL_DB) beyond `keep` samples at an end that was cut. The take's own ends
    (`first`, `last`) were cleaned with the take and are left alone, and no time of a word the unit's listener
    heard in the piece (`inside`) is ever left out."""
    base = int(np.ceil(a / hop))
    loud = np.flatnonzero(~still[base:max(0, (b - frame) // hop + 1)])
    if not len(loud):
        return a, b
    p = a if first else max(a, min([(base + int(loud[0])) * hop - keep] + [s for s, _ in inside]))
    q = b if last else min(b, max([(base + int(loud[-1])) * hop + frame + keep] + [e for _, e in inside]))
    return p, q


def split_take(texts: list[str], pick: dict, threshold: float, min_gap: float, drift: float, tmp: Path,
               tag: str = "unit", skip: tuple | set = ()):
    """Cuts one scored unit take into its lines and judges each. Returns (pieces, "") or (None, why the take is
    refused). Each piece: audio, sr, at (where it starts in the take), dur, words (script words with times from the piece's own start), heard and
    match (of the piece's own transcript), unit_heard and unit_match (its share of the unit's transcript), rule, ok.
    Every piece is listened to and must pass every check on the cut, in every take: `skip` (the lines already
    voiced) only says which pieces are not to be written again, and ok is False for them. A line that is not
    listened to could have lost words to its neighbour with nothing to show it."""
    y, sr = vx.read_wav(Path(pick["path"]).read_bytes())
    words = vx.map_words(" ".join(texts), pick["words"], len(y) / sr)
    ends = [int(n) for n in np.cumsum([len(t.split()) for t in texts])]
    quiet, frame, hop = _quiet(y, sr)
    still = _quiet(y, sr, STILL_DB)[0]
    said = [bool(vx.norm(w)) for w, _, _ in words]           # a lone mark has nothing to say and no time of its own
    heard = [h for h in pick["words"] if vx.norm(h[0])]
    known = [said[k] and _heard_at(words[k], heard) for k in range(len(words))]
    extra = _extra(texts, heard)
    if extra:
        return None, extra

    def listen(i: int, a: int, b: int):
        """(piece, "") when [a, b) is proven to be line i, else (None, why not)."""
        text = texts[i]
        inside = [(int(s * sr), int(e * sr)) for _, s, e in heard if a <= (s + e) / 2 * sr < b]
        p, q = _spare(still, frame, hop, a, b, int(EDGE_KEEP * sr), inside, i == 0, i + 1 == len(texts))
        piece = {"audio": y[p:q], "sr": sr, "at": p / sr, "dur": (q - p) / sr, "rule": "", "ok": False,
                 "unit_heard": " ".join(w for w, s, e in pick["words"] if a <= (s + e) / 2 * sr < b)}
        wav = tmp / f"{tag}_line{i}.wav"
        vx.write_wav(wav, piece["audio"], sr)
        piece["heard"], own = vx._transcribe(wav)              # the cut piece, listened to on its own
        aloud = _tag_said(_ear(text), _ear(piece["heard"]))
        if aloud:
            return None, f"in the piece cut for line {i + 1}, {aloud}"
        mine = [w for w in text.split() if vx.norm(w)]
        own_heard = [w for w in piece["heard"].split() if vx.norm(w)]
        for word, end, verb in ((mine[0], False, "begins"), (mine[-1], True, "ends")):
            j = i + 1 if end else i - 1
            if not 0 <= j < len(texts):                        # the take's own end: nothing was cut there
                continue
            if not _edge(mine, own_heard, end) and not _in_place(mine, _sayable(texts[j]), own_heard, end):
                got = repr(own_heard[-1 if end else 0]) if own_heard else "nothing"
                return None, f"the piece cut for line {i + 1} {verb} with {got} where the line {verb} with {word!r}"
        own_match, shifted, moved = nearest_shift(texts[i - 1] if i else "", text,
                                                  texts[i + 1] if i + 1 < len(texts) else "", piece["heard"])
        if own_match - shifted <= SHIFT_MARGIN:
            return None, (f"the piece cut for line {i + 1} reads no more like its line ({own_match:.3f}) than "
                          f"like the line with {moved} ({shifted:.3f})")
        piece["words"] = vx.map_words(text, own, piece["dur"])
        piece["unit_match"] = vx.letter_match(text, piece["unit_heard"])
        piece["match"] = vx.letter_match(text, piece["heard"])
        if i not in skip:                                      # the bar is asked only of a line still to be written
            piece["rule"] = vx.heard_problem(text, piece["unit_heard"]) or vx.heard_problem(text, piece["heard"])
            piece["ok"] = min(piece["unit_match"], piece["match"]) >= threshold and not piece["rule"]
        return piece, ""

    pieces, start = [], 0
    for i in range(len(texts)):
        places, why = [len(y)], ""
        if i + 1 < len(texts):
            places, why = _proposals(i, words, said, known, ends, heard, (quiet, frame, hop, sr), min_gap, drift)
        first_why = ""
        for c in places:
            if c <= start:
                continue
            piece, no = listen(i, start, c)
            if piece:
                break
            first_why = first_why or no
        else:
            return None, first_why or why
        pieces.append(piece)
        start = c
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
               before_call=None) -> tuple[list[int], bool]:
    """Voices one unit of two or more lines. Returns (the positions that passed in no take, True when every take
    was refused whole); the caller voices those positions singly. A line is written the first time it passes, so
    a later fault never loses it."""
    from . import tts_gemini
    mine = [texts[i] for i in unit]
    threshold = float(tts_gemini._cfg().get("threshold", tts_gemini.THRESHOLD))
    name = f"{ids[unit[0]]:03d}-{ids[unit[-1]]:03d}"
    done: set[int] = set()
    cut = False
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
        cut = True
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
    return failed, not cut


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
                    bad, uncut = voice_unit(u, texts, ids, out_dir, Path(td), takes, cfg, before_call=lease.spend)
                    failed += bad
                    if uncut:                          # known not to cut: no later sitting tries it as a unit again
                        _remember(out_dir, [texts[i] for i in u], takes)
        if failed:
            # what the unit takes left of the reserve, less what the lines that are alone still need
            spare = lease.granted - lease.made - takes * sum(1 for u in units[:fit] if len(u) == 1)
            ok = (max(0, spare) + lease.more(len(failed) * takes - spare, step=takes)) // takes     # whole lines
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
