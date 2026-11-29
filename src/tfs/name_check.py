"""Same name, same sound: a name read twice in one piece must sound the same (2026-11-29).

The owner heard "Nuvali" read two ways in one Short: right after "sa", wrong after the English letters "SM". Whisper
heard both as "Nuvali", so the letter match passed. This module finds every name that appears more than once in a
piece, cuts each reading out of its line's audio by the word times, and compares them:
- distance: MFCC frames (cepstral mean removed) aligned by DTW, mean cost per step. Same word, same voice, same
  reading: small; a different vowel or stress: larger.
- per syllable (split at energy valleys): duration, loudness, pitch, and the first two formants (LPC), so a report
  can say which syllable carries the stress and whether a vowel moved (English "a" in "VAL" sits near F2 1700 Hz,
  Tagalog "a" near 1200 Hz for this voice).
Pure numpy plus ffmpeg, no extra packages.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

SR = 16000
MAX_DISTANCE = 0.0          # set from measurements (see the module test); 0 = report only
_STOP = {"ang", "ng", "sa", "mga", "na", "at", "ay", "si", "ni", "kay", "the", "a", "an", "of", "and", "in", "to",
         "pero", "kung", "para", "hindi", "ito", "iyan", "yan", "yung", "kasi", "dahil", "noong", "nang", "may",
         "meron", "wala", "lang", "din", "rin", "pa", "ba", "po", "kaya", "so", "this", "that"}


@dataclass
class Reading:
    name: str
    scene: int
    word_index: int
    start: float
    end: float
    before: str                         # the word read just before (context)
    audio: np.ndarray = field(repr=False, default=None)
    syllables: list[dict] = field(default_factory=list)


def _norm(w: str) -> str:
    import unicodedata
    w = "".join(c for c in unicodedata.normalize("NFKD", w) if not unicodedata.combining(c))
    return re.sub(r"[^\w]", "", w, flags=re.UNICODE).lower()


def repeated_names(scenes: list[tuple[int, list[tuple[str, float, float]]]]) -> dict[str, list[tuple[int, int]]]:
    """Names (a word written with a capital letter somewhere other than the start of a sentence, or an acronym) that
    appear two or more times, with (scene id, word index) of each reading."""
    proper: set[str] = set()
    seen: dict[str, list[tuple[int, int]]] = {}
    for sid, words in scenes:
        for i, (w, _, _) in enumerate(words):
            n = _norm(w)
            if len(n) < 2 or n in _STOP or n.isdigit():
                continue
            raw = re.sub(r"[^\w]", "", w, flags=re.UNICODE)
            starts_sentence = i == 0 or words[i - 1][0].rstrip().endswith((".", "?", "!", ":"))
            if raw[:1].isupper() and (not starts_sentence or raw.isupper()):
                proper.add(n)
            seen.setdefault(n, []).append((sid, i))
    return {n: v for n, v in seen.items() if n in proper and len(v) >= 2}


def load(path: Path, start: float = 0.0, dur: float | None = None) -> np.ndarray:
    cmd = ["ffmpeg", "-loglevel", "error", "-ss", f"{max(0.0, start):.3f}", "-i", str(path)]
    cmd += (["-t", f"{dur:.3f}"] if dur else []) + ["-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0


# ---------------------------------------------------------------- features
def _mel_bank(n_fft: int, n_mels: int = 26) -> np.ndarray:
    mel = lambda f: 2595 * np.log10(1 + f / 700)
    imel = lambda m: 700 * (10 ** (m / 2595) - 1)
    pts = imel(np.linspace(mel(60), mel(7600), n_mels + 2))
    bins = np.floor((n_fft + 1) * pts / SR).astype(int)
    fb = np.zeros((n_mels, n_fft // 2 + 1))
    for m in range(1, n_mels + 1):
        a, b, c = bins[m - 1], bins[m], bins[m + 1]
        fb[m - 1, a:b] = (np.arange(a, b) - a) / max(1, b - a)
        fb[m - 1, b:c] = (c - np.arange(b, c)) / max(1, c - b)
    return fb


def mfcc(y: np.ndarray, n: int = 13) -> np.ndarray:
    win, hop, n_fft = int(0.025 * SR), int(0.01 * SR), 512
    if len(y) < win:
        return np.zeros((0, n))
    fr = np.lib.stride_tricks.sliding_window_view(y.astype(np.float64), win)[::hop] * np.hamming(win)
    power = np.abs(np.fft.rfft(fr, n=n_fft, axis=1)) ** 2 / n_fft
    logmel = np.log(power @ _mel_bank(n_fft).T + 1e-10)
    k = np.arange(logmel.shape[1])
    dct = np.cos(np.pi / logmel.shape[1] * (k + 0.5)[None, :] * np.arange(n)[:, None])
    c = logmel @ dct.T
    c = c[:, 1:]                                       # drop c0 (loudness)
    return c - c.mean(axis=0)                          # cepstral mean removal: same voice, any line level


def dtw_distance(a: np.ndarray, b: np.ndarray) -> float:
    """Mean Euclidean step cost along the best DTW path (lower = more alike)."""
    if not len(a) or not len(b):
        return float("inf")
    cost = np.sqrt(((a[:, None, :] - b[None, :, :]) ** 2).sum(axis=2))
    acc = np.full((len(a) + 1, len(b) + 1), np.inf)
    steps = np.zeros_like(acc)
    acc[0, 0] = 0.0
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            prev = min((acc[i - 1, j - 1], steps[i - 1, j - 1]), (acc[i - 1, j], steps[i - 1, j]),
                       (acc[i, j - 1], steps[i, j - 1]))
            acc[i, j] = prev[0] + cost[i - 1, j - 1]
            steps[i, j] = prev[1] + 1
    return float(acc[-1, -1] / steps[-1, -1])


def _pitch(f: np.ndarray) -> float:
    f = f - f.mean()
    ac = np.correlate(f, f, "full")[len(f) - 1:]
    lo, hi = SR // 300, SR // 70
    if ac[0] <= 0 or hi >= len(ac):
        return 0.0
    k = lo + int(np.argmax(ac[lo:hi]))
    return SR / k if ac[k] / ac[0] > 0.4 else 0.0


def _formants(f: np.ndarray, order: int = 12) -> tuple[float, float]:
    """F1, F2 from LPC roots (autocorrelation method), on a pre-emphasised Hamming frame."""
    x = np.append(f[0], f[1:] - 0.63 * f[:-1]) * np.hamming(len(f))
    r = np.correlate(x, x, "full")[len(x) - 1: len(x) + order]
    if r[0] <= 0:
        return 0.0, 0.0
    a, e = np.zeros(order + 1), r[0]
    a[0] = 1.0
    for i in range(1, order + 1):                       # Levinson-Durbin
        k = -(r[i] + a[1:i] @ r[i - 1:0:-1]) / e
        a[1:i + 1] = a[1:i + 1] + k * np.append(a[1:i][::-1], 1.0)
        e *= 1 - k * k
        if e <= 0:
            return 0.0, 0.0
    roots = [z for z in np.roots(a) if z.imag > 0]
    freqs = sorted(np.angle(z) * SR / (2 * np.pi) for z in roots
                   if -SR / np.pi * np.log(abs(z)) < 400)          # bandwidth under 400 Hz
    freqs = [f for f in freqs if f > 200]
    return (float(freqs[0]) if freqs else 0.0, float(freqs[1]) if len(freqs) > 1 else 0.0)


def syllables(y: np.ndarray) -> list[dict]:
    """Split a word at energy valleys into vowel nuclei; per nucleus: start, duration, level, pitch, F1, F2."""
    hop, win = int(0.01 * SR), int(0.03 * SR)
    if len(y) < win * 2:
        return []
    fr = np.lib.stride_tricks.sliding_window_view(y.astype(np.float64), win)[::hop]
    e = 10 * np.log10(np.mean(fr ** 2, axis=1) + 1e-10)
    e = np.convolve(e, np.ones(5) / 5, "same")
    loud = e > e.max() - 12
    out, i = [], 0
    while i < len(e):
        if not loud[i]:
            i += 1
            continue
        j = i
        while j < len(e) and loud[j] and not (j > i + 4 and e[j] < e[j - 1] - 0.0 and e[j] < e[min(len(e) - 1, j + 3)]
                                              and e[i:j].max() - e[j] > 3):
            j += 1
        seg = slice(i, max(j, i + 1))
        peak = i + int(np.argmax(e[seg]))
        mid = y[peak * hop: peak * hop + win]
        f1, f2 = _formants(mid) if len(mid) == win else (0.0, 0.0)
        out.append({"start": round(i * hop / SR, 3), "dur": round((j - i) * hop / SR, 3),
                    "level_db": round(float(e[seg].max() - e.max()), 1), "pitch_hz": round(_pitch(mid), 1),
                    "f1": round(f1), "f2": round(f2)})
        i = j + 1
    return out


def stressed(syl: list[dict]) -> int:
    """Index of the syllable a listener hears as stressed: the loudest, longest, highest nucleus (rank sum)."""
    if not syl:
        return -1
    score = np.zeros(len(syl))
    for key in ("dur", "level_db", "pitch_hz"):
        score += np.argsort(np.argsort([s[key] for s in syl]))
    return int(np.argmax(score))


# ---------------------------------------------------------------- the check
def check(scenes: list[tuple[int, Path, list[tuple[str, float, float]]]], pad: float = 0.03,
          max_distance: float | None = None) -> list[dict]:
    """scenes: (scene id, line audio, script words with times). Returns one row per repeated name with every
    reading's syllables and the pairwise distances; `flag` is set when a pair is further apart than max_distance."""
    limit = MAX_DISTANCE if max_distance is None else max_distance
    words = {sid: w for sid, _, w in scenes}
    audio = {sid: p for sid, p, _ in scenes}
    rows = []
    for name, where in repeated_names([(sid, w) for sid, _, w in scenes]).items():
        reads = []
        for sid, i in where:
            w, s, e = words[sid][i]
            y = load(audio[sid], s - pad, (e - s) + 2 * pad)
            r = Reading(name, sid, i, s, e, words[sid][i - 1][0] if i else "", y)
            r.syllables = syllables(y)
            reads.append(r)
        feats = [mfcc(r.audio) for r in reads]
        pairs = [{"a": a, "b": b, "distance": round(dtw_distance(feats[a], feats[b]), 3)}
                 for a in range(len(reads)) for b in range(a + 1, len(reads))]
        worst = max((p["distance"] for p in pairs), default=0.0)
        rows.append({"name": name, "flag": bool(limit and worst > limit), "worst": worst, "pairs": pairs,
                     "readings": [{"scene": r.scene, "word": r.word_index, "before": r.before,
                                   "start": r.start, "end": r.end, "dur": round(r.end - r.start, 3),
                                   "stressed_syllable": stressed(r.syllables) + 1, "syllables": r.syllables}
                                  for r in reads], "_audio": [r.audio for r in reads]})
    return rows
