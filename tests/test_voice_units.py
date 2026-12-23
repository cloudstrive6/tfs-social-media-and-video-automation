"""Offline tests for merged voice units: synthetic audio with real silences and made-up word times.
No voice request, no speech model, no encoder, no bucket.

The stand-in voice says every word as a tone burst of that word's own pitch, and the stand-in listener reads the
words back from the pitches in the file it is given. So a piece that was cut in the wrong place is heard with the
wrong words, as a real listener would hear it."""
import io
import json
import logging
import random
import re
import wave
from collections import Counter
from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pytest

from tfs.config import channel
from tfs.media import tts, tts_gemini
from tfs.media import tts_voxcpm as vx
from tfs.media import voice_requests as vr
from tfs.media import voice_units as vu

SR = 24000
WORD, INNER, GAP = 0.20, 0.04, 0.50          # seconds: one word, the pause inside a line, the pause between lines
QUOTA = {"daily_requests": 100, "reset_hour_utc": 8, "short_reserve": 18, "reserve_hours": 2}
UNITS = {"long_form": True, "max_lines": 5, "max_chars": 700, "min_gap_s": 0.15, "drift_s": 0.05}
NOW = datetime(2026, 12, 17, 9, tzinfo=timezone.utc)
LINES = ["Una ang lumang tulay sa ilog.", "Pangalawa ang bagong daan sa bundok.",
         "Ikatlo ang malaking palengke sa bayan.", "Sumunod ang maliit na paaralan sa nayon.",
         "Panghuli ang tahimik na plasa sa gitna.", "Dito nagtatapos ang unang bahagi ng kuwento.",
         "Mahaba pa ang lakad papunta sa dulo.", "Marami pang tanong ang walang sagot ngayon."]
KEYS = {"words", "duration", "provider", "model", "voice", "take", "letter_match", "heard"}
SAMPLE_X = vr.Who("sample-x", "vertical", True)


def tone(secs, hz=220.0):
    n = int(round(secs * SR))
    y = 0.3 * np.sin(2 * np.pi * hz * np.arange(n) / SR)
    fade = min(int(0.005 * SR), n // 4)
    y[:fade] *= np.linspace(0, 1, fade)
    y[n - fade:] *= np.linspace(1, 0, fade)
    return y.astype(np.float32)


def wav_bytes(y):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(y, -1, 1) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def reading(lines, gap=GAP):
    """The usual reading of some lines: [(word or None for silence, seconds)]."""
    seq = []
    for n, line in enumerate(lines):
        if n:
            seq.append((None, gap))
        for k, w in enumerate(line):
            if k:
                seq.append((None, INNER))
            seq.append((w, WORD))
    return seq


class Voice:
    """Stands in for the voice and for the listener. `garble[n]` names the lines of request n that are said wrong
    from the first word to the last, `slur[n]` those said wrong between a right first and last word, `gaps[n]`
    another pause between the lines of request n, `takes[n]` a whole reading for request n.
    `mishear(path, words)` changes what the listener reports for one file."""

    def __init__(self):
        self.calls, self.audio, self.silences, self.listened = [], [], [], []
        self.garble, self.slur, self.gaps, self.takes = {}, {}, {}, {}
        self.error_at, self.error, self.mishear = None, None, None
        self.pitch = {}

    def hz(self, word):
        return self.pitch.setdefault(word, 300.0 + 40.0 * len(self.pitch))

    def say(self, seq):
        """(audio, [(word, start, end)], [(silence start, silence end)])."""
        parts, words, silences, t = [], [], [], 0.0
        for w, secs in seq:
            if w is None:
                parts.append(np.zeros(int(round(secs * SR)), np.float32))
                silences.append((round(t, 4), round(t + secs, 4)))
            else:
                parts.append(tone(secs, self.hz(w)))
                words.append((w, round(t, 4), round(t + secs, 4)))
            t += secs
        return np.concatenate(parts), words, silences

    def call(self, text):
        n = len(self.calls)
        if self.error_at == n:
            raise self.error
        self.calls.append(text)
        lines = [[w for w in line.split() if vx.norm(w)] for line in text.split(vu.JOIN)]     # a lone mark is not said
        for i, line in enumerate(lines):
            for j in range(len(line)):
                if i in self.garble.get(n, ()) or (i in self.slur.get(n, ()) and 0 < j < len(line) - 1):
                    line[j] = "blah"
        y, _, silences = self.say(self.takes.get(n) or reading(lines, self.gaps.get(n, GAP)))
        self.audio.append(y)
        self.silences.append([s for s in silences if s[1] - s[0] > INNER + 1e-6])    # those between the lines
        return wav_bytes(y)

    def listen(self, y):
        """The words in this audio, each named by the pitch of its burst, with the burst's own times."""
        block = 60                                           # 2.5 ms
        loud = np.abs(y[:len(y) // block * block]).reshape(-1, block).max(axis=1) > 0.01
        words, start = [], None
        for i in range(len(loud) + 1):
            if i < len(loud) and loud[i]:
                start = i if start is None else start
            elif start is not None:
                hz = int(np.argmax(np.abs(np.fft.rfft(y[start * block:i * block], SR))))
                words.append((min(self.pitch, key=lambda w: abs(self.pitch[w] - hz)), start * block / SR, i * block / SR))
                start = None
        return words

    def transcribe(self, path):
        self.listened.append(path.name)
        words = self.listen(vx.read_wav(path.read_bytes())[0])
        if self.mishear:
            words = self.mishear(path, words)
        return " ".join(w for w, _, _ in words), list(words)


class Days:
    """The day's ledger objects, kept in memory with conditional writes."""

    def __init__(self):
        self.objects, self.writes = {}, 0

    def __call__(self, day):
        days = self

        class Object:
            def read(self):
                got = days.objects.get(day)
                return (None, None) if got is None else (got[0], str(got[1]))

            def write(self, body, version):
                got = days.objects.get(day)
                assert version == (None if got is None else str(got[1]))
                days.objects[day] = (body, (got[1] if got else 0) + 1)
                days.writes += 1
        return Object()

    def doc(self):
        return json.loads(self.objects["2026-12-17"][0])


@pytest.fixture
def studio(tmp_path, monkeypatch):
    voice, days = Voice(), Days()
    led = vr.Ledger(QUOTA, days)
    count = led.spend

    def spend(w, n, now):                                    # the rule of every test here: no request without a reserve
        held = sum(h["n"] for h in days.doc()["holds"] if h["item"] == w.item)
        assert held >= n, f"{w.item} makes a request with {held} reserved"
        return count(w, n, now)
    led.spend = spend
    cfg = {"takes": 2, "threshold": 0.85, "units": dict(UNITS)}
    init = vr.Lease.__init__
    monkeypatch.setattr(vr.Lease, "__init__",
                        lambda self, ledger, w, need, clock=None, unit=1: init(self, ledger, w, need, lambda: NOW, unit))
    monkeypatch.setattr(tts_gemini, "_call", voice.call)
    monkeypatch.setattr(tts_gemini, "_cfg", lambda: cfg)
    monkeypatch.setattr(vx, "_transcribe", voice.transcribe)
    monkeypatch.setattr(vx, "_encode", lambda wav, mp3: (mp3.write_bytes(wav.read_bytes()), read(mp3)[1])[1])
    monkeypatch.setattr(vr, "from_config", lambda: led)
    monkeypatch.setattr(tts, "channel", lambda: {"tts": {"provider": "gemini"}})
    return SimpleNamespace(voice=voice, days=days, led=led, cfg=cfg, out=tmp_path / "audio", tmp=tmp_path)


def read(path):
    """(samples, seconds) of a clip. The fake encoder keeps the WAV bytes, so the cut audio can be compared."""
    y, sr = vx.read_wav(path.read_bytes())
    return y, len(y) / sr


def scenes(lines, chapters=None):
    chapters = chapters or ["Chapter 1"] * len(lines)
    return [SimpleNamespace(id=i + 1, text=t, chapter=c) for i, (t, c) in enumerate(zip(lines, chapters))]


def long(studio, sc, **who):
    return tts.synthesize(sc, studio.out, item=who.pop("item", "long-a"), kind="long_form", **who)


def meta(studio, sid):
    return json.loads((studio.out / f"{sid:03d}.json").read_text(encoding="utf-8"))


def spent(studio):
    return [(e["item"], e["kind"], e["sample"], e["n"]) for e in studio.days.doc()["spent"]]


def used_before(studio, n):
    """Somebody else used `n` of the day's 100 before this job; 18 stay set aside for the Short."""
    studio.led.reserve(SAMPLE_X, n, NOW)
    studio.led.settle(SAMPLE_X, n, NOW)


def voiced(studio):
    return sorted(p.name for p in studio.out.glob("[0-9]*.json"))


# ---------------------------------------------------------------- the switch and the config
def test_the_switch_is_on_for_long_videos_only_and_never_on_for_a_short(monkeypatch):
    units = channel()["tts"]["gemini"]["units"]
    assert units == {"long_form": True, "max_lines": 5, "max_chars": 700, "min_gap_s": 0.15, "drift_s": 0.05}
    monkeypatch.setattr(tts_gemini, "_cfg", lambda: {"units": units})
    assert (vu.on("long_form"), vu.on("vertical"), vu.on(None)) == (True, False, False)
    monkeypatch.setattr(tts_gemini, "_cfg", lambda: {"units": {**units, "long_form": False}})
    assert (vu.on("long_form"), vu.on("vertical"), vu.on(None)) == (False, False, False)
    assert vu.settings() == {"max_lines": 5, "max_chars": 700, "min_gap_s": 0.15, "drift_s": 0.05}
    monkeypatch.setattr(tts_gemini, "_cfg", lambda: {"units": {**units, "long_form": True}})
    assert (vu.on("long_form"), vu.on("vertical"), vu.on("carousel"), vu.on(None)) == (True, False, False, False)
    for odd in ({}, {"units": None}, {"units": {"long_form": "true"}}, {"units": {"long_form": 1}}, {"units": {"vertical": True}}):
        monkeypatch.setattr(tts_gemini, "_cfg", lambda odd=odd: odd)
        assert vu.on("long_form") is False


@pytest.mark.parametrize("name, value", [("max_lines", 1), ("max_lines", None), ("max_lines", 2.5), ("max_chars", 0),
                                         ("max_chars", "700"), ("min_gap_s", 0), ("min_gap_s", True),
                                         ("drift_s", -0.01), ("drift_s", None), ("drift_s", 0.15), ("drift_s", 0.3)])
def test_a_wrong_unit_setting_stops_the_unit_path(name, value, studio):
    studio.cfg["units"][name] = value
    with pytest.raises(vu.UnitConfigError, match=name):
        long(studio, scenes(LINES[:3]))
    assert studio.voice.calls == [] and studio.days.objects == {}


def test_no_drift_at_all_is_a_valid_setting(studio):
    studio.cfg["units"]["drift_s"] = 0
    assert len(long(studio, scenes(LINES[:3]))) == 3 and len(studio.voice.calls) == 1


def off_run(studio, kind, lines):
    """With the unit path made unreachable, what the narrator sends and writes for these lines."""
    return tts.synthesize(scenes(lines), studio.out, item="piece-a", kind=kind)


@pytest.mark.parametrize("kind, units", [("long_form", {**UNITS, "long_form": False}), ("long_form", None),
                                         ("vertical", {**UNITS, "long_form": False}), ("vertical", dict(UNITS)),
                                         ("vertical", {**UNITS, "vertical": True})])
def test_with_the_switch_off_or_for_a_short_nothing_changes(kind, units, studio, monkeypatch):
    def never(*a, **k):
        raise AssertionError("the unit path must not run")
    for name in ("synthesize", "voice_unit", "split_take", "plan", "settings"):
        monkeypatch.setattr(vu, name, never)
    if units is None:
        studio.cfg.pop("units")
    else:
        studio.cfg["units"] = units
    clips = off_run(studio, kind, LINES[:4])
    assert studio.voice.calls == [vx.spoken(t) for t in LINES[:4]]       # one request a line, the single-line text
    assert [c.path.name for c in clips] == ["001.mp3", "002.mp3", "003.mp3", "004.mp3"]
    assert spent(studio) == [("piece-a", kind, False, 4)]
    files = {p.name: p.read_bytes() for p in sorted(studio.out.iterdir())}
    assert sorted(files) == [f"00{i}.{ext}" for i in (1, 2, 3, 4) for ext in ("json", "mp3")]
    # byte for byte what the single-line function writes on its own, with no unit code in the way
    alone = studio.out.parent / "alone"
    tts_gemini.synthesize_scenes([tts.clean(t) for t in LINES[:4]], alone, ids=[1, 2, 3, 4])
    assert files == {p.name: p.read_bytes() for p in sorted(alone.iterdir())}


# ---------------------------------------------------------------- units and their text
def test_units_are_neighbours_of_one_chapter_within_both_limits():
    texts = [f"{a} {b}." for a, b in zip(                    # no word or phrase in common: nothing here clashes
        "Bata Puno Ilog Daan Lupa Isda Ulan Bato Yelo Kape Mesa Susi".split(),
        "gubat bahay dagat bukid kalye tulay parke nayon burol hardin silid kahon".replace("hardin", "pader").split())]
    assert len({len(t) for t in texts}) == 1 and not any(vu.clash(a, b) for a, b in zip(texts, texts[1:]))
    ch = ["A"] * 5 + ["B"] * 7
    assert vu.plan(list(range(12)), texts, ch, 5, 700) == [[0, 1, 2, 3, 4], [5, 6, 7, 8, 9], [10, 11]]
    assert vu.plan(list(range(12)), texts, ch, 3, 700) == [[0, 1, 2], [3, 4], [5, 6, 7], [8, 9, 10], [11]]
    assert vu.plan(list(range(12)), texts, ["A", "B"] * 6, 5, 700) == [[i] for i in range(12)]
    assert vu.plan([0, 1, 3, 4, 5, 9], texts, ["A"] * 12, 5, 700) == [[0, 1], [3, 4, 5], [9]]         # a gap ends a unit
    assert vu.plan([], texts, ch, 5, 700) == []
    n, j = len(vu.sent_line(texts[0])), len(vu.JOIN)
    assert vu.plan(list(range(5)), texts, ["A"] * 5, 5, 2 * n + j) == [[0, 1], [2, 3], [4]]           # exactly two fit
    assert vu.plan(list(range(5)), texts, ["A"] * 5, 5, 2 * n + j - 1) == [[0], [1], [2], [3], [4]]
    assert vu.plan([0, 1], ["Maikli ito.", "x" * 900], ["A", "A"], 5, 700) == [[0], [1]]              # too long: alone
    for unit in vu.plan(list(range(12)), texts, ch, 5, 700):
        assert len(vu.sent_text([texts[i] for i in unit])) <= 700 and len({ch[i] for i in unit}) == 1


def test_each_line_keeps_its_own_text_rules_before_the_lines_are_joined():
    lines = ["Noong 1987 nagbago ang batas.", "Umabot sa 25% ang bawas", "Bakit kaya?"]
    assert vu.sent_text(lines) == (vx.spoken(lines[0]) + vu.JOIN + vx.spoken(lines[1]) + "." + vu.JOIN + vx.spoken(lines[2]))
    assert vu.JOIN == "\n\n<short pause>\n\n"
    assert "1987" not in vu.sent_text(lines) and "25%" not in vu.sent_text(lines)
    assert vu.sent_text(lines[:1]) == vx.spoken(lines[0])


ENDINGS = [("Oo", "Oo."), ("Tapos na ang 12", vx.spoken("Tapos na ang 12") + "."), ("Totoo ba?", "Totoo ba?"),
           ("Tapos na!", "Tapos na!"), ("Tapos na.", "Tapos na."), ("Teka...", "Teka..."), ("Teka\u2026", "Teka\u2026"),
           ("Ito ang listahan:", "Ito ang listahan:"), ("Una,", "Una,"), ("Una;", "Una;"), ("Teka -", "Teka -"),
           ('Sabi niya, "Oo."', 'Sabi niya, "Oo."'), ("Sabi niya, \u201cOo.\u201d", "Sabi niya, \u201cOo.\u201d"),
           ("Sabi niya, \u2018Oo!\u2019", "Sabi niya, \u2018Oo!\u2019"), ('Sabi niya, "Oo"', 'Sabi niya, "Oo".'),
           ("Sabi niya, \u201cOo\u201d", "Sabi niya, \u201cOo\u201d."), ("*Sobra*", "*Sobra*."), ("*Sobra!*", "*Sobra!*"),
           ("(tingnan sa ibaba)", "(tingnan sa ibaba)."), ("(tingnan sa ibaba.)", "(tingnan sa ibaba.)"),
           ("[sa ibaba]", "[sa ibaba]."), ("Opo  ", "Opo."), ("...", "..."), ("", "")]


@pytest.mark.parametrize("line, sent", ENDINGS)
def test_a_full_stop_is_added_only_after_a_letter_or_a_digit(line, sent):
    assert vu.sent_line(line) == sent
    assert sent in (vx.spoken(line).strip(), vx.spoken(line).strip() + ".")    # nothing else is ever changed


def test_a_line_alone_is_sent_exactly_as_the_single_line_path_sends_it(studio):
    lines = [e[0] for e in ENDINGS if e[0] not in ("", "...", "[sa ibaba]")]
    long(studio, scenes(lines, [f"Chapter {i}" for i in range(len(lines))]))             # every line is alone
    assert studio.voice.calls == [vx.spoken(tts.clean(t)) for t in lines]                # no full stop, no join
    assert any(vu.sent_line(tts.clean(t)) != vx.spoken(tts.clean(t)) for t in lines)     # a unit would add some


def test_the_first_reserve_is_the_takes_of_every_unit(studio):
    sc = scenes(LINES[:6], ["A"] * 3 + ["B"] * 3)
    assert vu.requests_needed(sc, studio.out) == 4           # two units of three lines, two takes each
    studio.out.mkdir()
    (studio.out / "002.json").write_text("{}", encoding="utf-8")
    assert vu.requests_needed(sc, studio.out) == 6           # lines 1 and 3 alone, then the unit of three
    assert vu.requests_needed(sc + [SimpleNamespace(id=7, text="[pause]", chapter="B")], studio.out) == 6
    studio.cfg["takes"] = 3
    assert vu.requests_needed(sc, studio.out) == 9


# ---------------------------------------------------------------- cutting a take
def test_the_cut_is_the_middle_of_the_longest_silence_in_the_window():
    y = np.concatenate([tone(0.5), np.zeros(int(0.1 * SR), np.float32), tone(0.3), np.zeros(int(0.4 * SR), np.float32),
                        tone(0.5)])
    quiet, frame, hop = vu._quiet(y, SR)
    cut = vu._cut(quiet, frame, hop, SR, 0.4, 1.4, 0.15)
    assert abs(cut / SR - 1.1) <= 0.01                       # the 0.4 s silence runs from 0.9 to 1.3
    assert abs(vu._cut(quiet, frame, hop, SR, 0.4, 0.8, 0.05) / SR - 0.55) <= 0.01      # only the short one is in reach
    assert vu._cut(quiet, frame, hop, SR, 0.4, 0.8, 0.15) is None        # and it is shorter than the least gap
    assert vu._cut(quiet, frame, hop, SR, 0.0, 0.45, 0.01) is None       # no silence there at all
    assert vu._cut(quiet, frame, hop, SR, 0.9, 1.0, 0.15) is None        # the window holds only 0.1 s of it
    assert vu._cut(quiet, frame, hop, SR, 5.0, 6.0, 0.01) is None and vu._cut(quiet, frame, hop, SR, 1.0, 0.5, 0.01) is None


def test_a_unit_is_cut_inside_the_silences_and_nothing_is_lost_or_doubled(studio):
    clips = long(studio, scenes(LINES[:3]))
    assert studio.voice.calls == [vu.sent_text(LINES[:3])]   # one request for the three lines
    whole = studio.voice.audio[0]
    pieces = [read(c.path)[0] for c in clips]
    assert sum(len(p) for p in pieces) == len(whole)         # to the sample
    assert float(np.max(np.abs(np.concatenate(pieces) - whole))) < 2e-3  # the same sound in the same order
    at = np.cumsum([len(p) for p in pieces])[:-1] / SR
    for cut, (a, b) in zip(at, studio.voice.silences[0]):
        assert a < cut < b and abs(cut - (a + b) / 2) <= 0.01            # the middle of the 0.5 s silence
    assert [round(c.duration, 3) for c in clips] == [round(len(p) / SR, 3) for p in pieces]
    assert abs(sum(c.duration for c in clips) - len(whole) / SR) < 0.003


def test_word_times_are_counted_from_each_lines_own_start(studio):
    clips = long(studio, scenes(LINES[:3]))
    _, words, silences = Voice().say(reading([vu.sent_line(t).split() for t in LINES[:3]]))
    starts = [0.0] + [(a + b) / 2 for a, b in silences if b - a > INNER + 1e-6]
    k = 0
    for clip, start, text in zip(clips, starts, LINES[:3]):
        assert [w for w, _, _ in clip.words] == text.split()             # the script's own words
        for (w, s, e), (_, s0, e0) in zip(clip.words, words[k:k + len(clip.words)]):
            assert abs(s - (s0 - start)) <= 0.011 and abs(e - (e0 - start)) <= 0.011
            assert 0.0 <= s < e <= clip.duration + 1e-6
        k += len(clip.words)
    assert abs(clips[0].words[0][1]) <= 0.011                # the first line starts at once
    assert abs(clips[1].words[0][1] - GAP / 2) <= 0.011      # the others after their half of the silence
    assert abs(clips[2].words[0][1] - GAP / 2) <= 0.011


def test_a_line_from_a_unit_is_written_in_the_single_line_shape(studio):
    long(studio, scenes(LINES[:3]))
    alone = studio.out.parent / "alone"
    tts_gemini.synthesize_scenes([tts.clean(LINES[0])], alone, ids=[1])
    single = json.loads((alone / "001.json").read_text(encoding="utf-8"))
    assert set(single) == KEYS
    for sid in (1, 2, 3):
        m = meta(studio, sid)
        assert set(m) == KEYS and {k: type(v) for k, v in m.items()} == {k: type(v) for k, v in single.items()}
        assert (m["provider"], m["model"], m["voice"], m["take"]) == ("gemini", single["model"], single["voice"], 0)
        assert m["letter_match"] == 1.0 and m["heard"] == vu.sent_line(LINES[sid - 1])
        assert all(len(w) == 3 for w in m["words"])
    assert sorted(p.name for p in studio.out.iterdir()) == [f"00{i}.{e}" for i in (1, 2, 3) for e in ("json", "mp3")]


def test_a_take_with_no_usable_silence_is_refused_and_the_lines_are_voiced_singly(studio, caplog):
    studio.voice.gaps = {0: 0.10, 1: 0.14}                   # both unit takes pause less than the 0.15 s needed
    clips = long(studio, scenes(LINES[:3]))
    assert studio.voice.calls == [vu.sent_text(LINES[:3])] * 2 + [vx.spoken(t) for t in LINES[:3]]
    assert len(clips) == 3 and [meta(studio, i)["take"] for i in (1, 2, 3)] == [0, 0, 0]
    assert [round(c.duration, 3) for c in clips] == [round(len(Voice().say(reading([vx.spoken(t).split()]))[0]) / SR, 3)
                                                     for t in LINES[:3]]
    assert spent(studio) == [("long-a", "long_form", False, 5)]
    refused = [r.getMessage() for r in caplog.records if "refused" in r.getMessage()]
    why = "no silence of 0.15 s between the last word of line 1 and the first of line 2"
    assert refused == [f"unit 001-003: take 0 refused, {why} (whole unit letter match 1.000)",
                       f"unit 001-003: take 1 refused, {why} (whole unit letter match 1.000)"]


def test_a_silence_just_long_enough_is_used(studio):
    studio.voice.gaps = {0: 0.17}
    long(studio, scenes(LINES[:3]))
    assert len(studio.voice.calls) == 1


# ---------------------------------------------------------------- a pause inside a line is never the boundary
L1 = "Ang batas ay malinaw sa lahat ng mamamayan dito"
L1T = "Ang batas ay malinaw sa lahat ng mamamayan di ba"
L2 = "So ang tanong ay sino ang dapat managot ngayon"
SAID = 0.25


def said(words):
    """Words read 0.25 s each with 0.03 s between them."""
    seq = []
    for w in words:
        seq += [(w, SAID), (None, 0.03)]
    return seq[:-1]


CASES = {
    # line 2 opens "So," and the comma pause after it is longer than the pause between the lines
    "so_comma": ([L1, L2], said(L1.split()) + [(None, 0.16), ("So", 0.10), (None, 0.30)] + said(L2.split()[1:])),
    "so_comma_long": ([L1, L2], said(L1.split()) + [(None, 0.22), ("So", 0.10), (None, 0.35)] + said(L2.split()[1:])),
    # line 1 ends ", di ba" after a pause longer than the pause between the lines
    "di_ba": ([L1T, L2], said(L1T.split()[:-2]) + [(None, 0.30), ("di", 0.06), (None, 0.02), ("ba", 0.06), (None, 0.18)]
              + said(L2.split())),
    # two equal silences: one before the last word of line 1, one between the lines
    "equal": ([L1, L2], said(L1.split()[:-1]) + [(None, 0.20), ("dito", 0.08), (None, 0.20)] + said(L2.split())),
    "normal": ([L1, L2], said(L1.split()) + [(None, 0.50)] + said(L2.split())),
    "short_pause": ([L1, L2], said(L1.split()) + [(None, 0.10)] + said(L2.split())),
}
LAST, FIRST = len(L1.split()) - 1, len(L1.split())           # the words on either side of the boundary
DRIFTS = {
    "exact": {}, "last_late": {LAST: 0.1}, "last_early": {LAST: -0.1}, "first_late": {FIRST: 0.1},
    "first_early": {FIRST: -0.1}, "both_late": {LAST: 0.1, FIRST: 0.1}, "both_early": {LAST: -0.1, FIRST: -0.1},
    "apart": {LAST: -0.1, FIRST: 0.1}, "together": {LAST: 0.1, FIRST: -0.1},
    "all_late": {i: 0.1 for i in range(40)}, "all_early": {i: -0.1 for i in range(40)},
}
# what each case must give: C the cut is in the silence between the lines, R the take is refused
EXPECT = {
    "so_comma":      "C C C C C C C C C C C",          # a word timed over the 0.16 s still lets it be proposed
    "so_comma_long": "C C C C C C C C C C C",
    "di_ba":         "C C C R C R C R R R C",          # "ba" timed 0.1 s late starts after its own end: 0.14 s left
    "equal":         "C C C C C C C C C C C",
    "normal":        "C C C C C C C C C C C",
    "short_pause":   "R R R R R R R R R R R",
}


def respell(words, rules):
    """The heard words with some runs of them replaced: {(heard, ...): (written as, ...)} sharing the run's time."""
    out, k = [], 0
    while k < len(words):
        for src, dst in rules.items():
            if tuple(w for w, _, _ in words[k:k + len(src)]) == src:
                s, e = words[k][1], words[k + len(src) - 1][2]
                step = (e - s) / len(dst)
                out += [(d, s + q * step, s + (q + 1) * step) for q, d in enumerate(dst)]
                k += len(src)
                break
        else:
            out.append(words[k])
            k += 1
    return out


def cut_case(studio, texts, seq, shift=None, drop=(), extra=None, drift=0.05, rules=None):
    """Cuts one made-up take. Returns ("R", why) or ("C", [the words each piece really holds], pieces)."""
    y, true, _ = studio.voice.say(seq)
    path = studio.tmp / "take.wav"
    vx.write_wav(path, y, SR)
    heard = [(w, s + (shift or {}).get(i, 0), e + (shift or {}).get(i, 0)) for i, (w, s, e) in enumerate(true)
             if i not in drop]
    if extra:
        heard = sorted(heard + [extra], key=lambda w: w[1])
    if rules:                                                # the listener spells the same way in every file
        heard = respell(heard, rules)
        studio.voice.mishear = lambda path, words: respell(words, rules)
    pieces, why = vu.split_take(texts, {"path": path, "words": heard}, 0.85, 0.15, drift, studio.tmp)
    if pieces is None:
        return "R", why, None
    holds = [" ".join(w for w, s, e in true if p["at"] <= (s + e) / 2 < p["at"] + p["dur"]) for p in pieces]
    return "C", holds, pieces


@pytest.mark.parametrize("case", list(CASES))
@pytest.mark.parametrize("n, drift", list(enumerate(DRIFTS)))
def test_a_take_is_cut_between_the_lines_or_refused_whatever_pauses_are_inside_them(case, n, drift, studio):
    texts, seq = CASES[case]
    got, holds, pieces = cut_case(studio, texts, seq, shift=DRIFTS[drift])
    assert got == EXPECT[case].split()[n], holds
    if got == "C":
        assert holds == texts                                # each piece holds exactly its own line
        assert [p["heard"] for p in pieces] == texts and [p["ok"] for p in pieces] == [True, True]
        assert [p["match"] for p in pieces] == [1.0, 1.0]
    else:
        assert holds in ("no silence of 0.15 s between the last word of line 1 and the first of line 2",
                         "more was heard between line 1 and line 2 than the script has there ('de')")


def test_the_cut_of_a_line_that_opens_with_a_short_word_is_before_that_word(studio):
    texts, seq = CASES["so_comma"]
    _, true, silences = studio.voice.say(seq)
    got, holds, pieces = cut_case(studio, texts, seq)
    boundary = silences[len(L1.split()) - 1]                 # the 0.16 s between the lines, not the 0.30 s after "So"
    assert round(boundary[1] - boundary[0], 2) == 0.16
    assert boundary[0] < pieces[0]["dur"] < boundary[1]
    assert pieces[1]["words"][0][0] == "So" and 0.07 <= pieces[1]["words"][0][1] <= 0.09      # half of the 0.16 s


@pytest.mark.parametrize("name, kw, expect", [
    # the unit's listener missed them; the pieces, listened to on their own, prove the cut
    ("the last word of line 1 is not heard", {"drop": (LAST,)}, "C"),
    ("the first word of line 2 is not heard", {"drop": (FIRST,)}, "C"),
    ("the words on both sides are not heard", {"drop": (LAST, FIRST)}, "C"),
    # with nothing heard of a line at all there is no place to propose
    ("line 2 is not heard at all", {"drop": tuple(range(FIRST, 40))},
     "the first word of line 2 ('So') was not heard, so its time is a guess"),
    ("a word inside a line is not heard", {"drop": (3,)}, "C"),
    # it may as well have been said and missed later on: refused, and the lines are voiced again
    ("a word that is not in the script is heard in the silence", {"extra": ("salamat", 2.60, 2.80)},
     "more was heard beside the boundary after line 1 than the script has ('salamat')"),
])
def test_words_the_listener_drops_or_adds_never_move_a_cut_into_a_line(name, kw, expect, studio):
    texts, seq = CASES["normal"]
    studio.voice.hz("salamat")
    got, holds, pieces = cut_case(studio, texts, seq, **kw)
    if expect == "C":
        assert got == "C" and holds == texts and [p["heard"] for p in pieces] == texts, name   # the pieces are whole
    else:
        assert (got, holds) == ("R", expect), name           # a guessed time is never a place to cut by


def test_a_boundary_word_timed_on_the_far_side_of_a_pause_inside_its_line_is_cut_at_the_next_place(studio, monkeypatch):
    """The first place proposed is the longer pause inside the line. The piece cut there ends with the wrong word,
    so the next place is tried, and that one is the boundary. With one try only, the take is refused."""
    whys = {"so_comma": "the piece cut for line 1 ends with 'So' where the line ends with 'dito'",
            "di_ba": "the piece cut for line 1 ends with 'mamamayan' where the line ends with 'ba'"}
    for case, shift in (("so_comma", {FIRST: 0.45}), ("di_ba", {LAST: -0.40, LAST + 1: -0.40})):
        texts, seq = CASES[case]
        got, holds, _ = cut_case(studio, texts, seq, shift=shift)
        assert (got, holds) == ("C", texts)
        with monkeypatch.context() as once:
            once.setattr(vu, "TRY_MOST", 1)
            assert cut_case(studio, texts, seq, shift=shift)[:2] == ("R", whys[case])


@pytest.mark.parametrize("spelled, expect", [
    ({"dito": "ditto", "So": "Soo"}, "C"), ({"dito": "Dito,", "So": "so"}, "C"), ({"ngayon": "ngayun", "Ang": "Aang"}, "C"),
    ({"dito": "rito"}, "C"), ({"So": "Sa"}, "the piece cut for line 2 begins with 'Sa' where the line begins with 'So'"),  # so short that a
    # cut one word late would read nearly the same: not proven, so refused
    ({"dito": "kita"}, "C"),
    ({"dito": "kita", "mamamayan": "mama", "ng": "po"},      # three wrong in a row: nothing left to place it by
     "the piece cut for line 1 ends with 'kita' where the line ends with 'dito'"),
])
def test_an_edge_word_the_listener_spells_a_little_differently_still_passes(spelled, expect, studio):
    texts, seq = CASES["normal"]
    studio.voice.mishear = lambda path, words: [(spelled.get(w, w), s, e) for w, s, e in words]
    got, holds, pieces = cut_case(studio, texts, seq)
    if expect == "C":
        assert got == "C" and holds == texts and [p["ok"] for p in pieces] == [True, True]
        assert [p["heard"] for p in pieces] == [" ".join(spelled.get(w, w) for w in t.split()) for t in texts]
    else:
        assert (got, holds) == ("R", expect)


KASI = "Kasi ang tanong ay sino ang dapat managot"
MGA = "Mga tanong ito para sa lahat ng tao"
DPWH = "D-P-W-H ang may hawak ng pondo para rito"
YUN = "Ganito talaga ang nangyari sa atin yun"


@pytest.mark.parametrize("texts, rules, expect", [
    ([L1T, L2], {("di", "ba"): ("diba",)}, "C"),                         # two words heard run together
    ([L1, KASI], {("Kasi",): ("ka", "si")}, "C"),                        # one word heard split
    ([L1, MGA], {("Mga",): ("manga",)}, "C"),                            # another spelling, alike enough
    ([L1, DPWH], {("D-P-W-H",): ("DPWH",)}, "C"),                        # letters heard as one word
    ([L1, L2], {("dito",): ("rito",)}, "C"),
    ([L1, L2], {("malinaw",): ("malinao",), ("tanong",): ("ta", "nong")}, "C"),      # inside a line: no edge at all
    ([YUN, L2], {("yun",): ("yon",)}, "C"),                              # one sound, two spellings (real takes,
    ([YUN, L2], {("yun",): ("iyon",)}, "C"),                             # 2026-12-17): u is read as o, i as e
    ([L1, L2], {("dito",): ("kita",)}, "C"),                             # refused until 2026-12-23: 9 of the 21
    ([L1, KASI], {("Kasi",): ("Basta",)}, "C"),                                 # takes a full-length sample lost were
    ([L1, L2], {("dito",): ("ditto",), ("So",): ("Soo",)}, "C"),         # an edge word written differently
])
def test_an_edge_word_heard_in_another_spelling_is_placed_by_what_was_heard_there(texts, rules, expect, studio):
    seq = said(texts[0].split()) + [(None, 0.5)] + said(texts[1].split())
    _, true, silences = studio.voice.say(seq)
    got, holds, pieces = cut_case(studio, texts, seq, rules=rules)
    if expect != "C":
        assert (got, holds) == ("R", expect)
        return
    assert got == "C" and holds == texts and [p["ok"] for p in pieces] == [True, True]
    boundary = next(s for s in silences if round(s[1] - s[0], 2) == 0.5)
    assert abs(pieces[0]["dur"] - sum(boundary) / 2) <= 0.01             # the middle of the silence between the lines
    assert abs(pieces[1]["at"] - pieces[0]["dur"]) <= 0.001              # 0.25 s a side: none of it is over EDGE_KEEP
    n = len(texts[0].split())
    for piece, text, own, t0 in ((pieces[0], texts[0], true[:n], 0.0), (pieces[1], texts[1], true[n:], pieces[0]["dur"])):
        assert [w for w, _, _ in piece["words"]] == text.split()         # the script's spelling, whatever was heard
        for (w, s, e), (_, s0, e0) in zip(piece["words"], own):
            assert 0 <= s < e <= piece["dur"]
            if not any(w in src for src in rules):           # on its own burst; a respelled word sits between its
                assert s0 - t0 - 0.13 <= s and e <= e0 - t0 + 0.13       # neighbours, as in a line voiced alone


def test_reading_by_ear_never_lets_lines_share_a_unit_that_were_kept_apart_as_written():
    assert vu.clash("The score was nine", "None were left after that")
    assert vu.clash("Ang bilang ay 9", "None of them came back")
    assert vu.clash("Ganito ang nangyari sa atin yon", "Yun ang sabi nila kahapon")    # alike only to the ear


def test_a_respelled_edge_word_never_readmits_a_cut_inside_a_line(studio):
    wrong = []
    for case, (texts, seq) in CASES.items():
        for rules in ({("dito",): ("rito",)}, {("So",): ("Soo",)}, {("di", "ba"): ("diba",)}, {("ba",): ("pa",)},
                      {("So", "ang"): ("Sang",)}, {("mamamayan",): ("mama", "mayan")}):
            for drift in DRIFTS.values():
                got, holds, pieces = cut_case(studio, texts, seq, shift=drift, rules=rules)
                if got == "C" and holds != texts and all(p["ok"] for p in pieces):
                    wrong.append((case, rules, drift, holds))
    assert wrong == []                                       # 6 cases x 6 spellings x 11 drifts = 396 takes


def test_an_edge_number_is_compared_as_it_is_spoken(studio):
    texts = ["1987 ang taon ng batas", "Umabot ito sa 25"]
    seq = said("nineteen eighty seven ang taon ng batas".split()) + [(None, 0.5)] + said("Umabot ito sa twenty five".split())
    y, true, _ = studio.voice.say(seq)
    path = studio.tmp / "take.wav"
    vx.write_wav(path, y, SR)
    pieces, why = vu.split_take(texts, {"path": path, "words": true}, 0.85, 0.15, 0.05, studio.tmp)
    assert why == "" and [p["ok"] for p in pieces] == [True, True]
    assert [p["heard"] for p in pieces] == ["nineteen eighty seven ang taon ng batas", "Umabot ito sa twenty five"]


def test_a_mark_with_nothing_to_say_at_the_edge_of_a_line_is_not_the_edge_word(studio):
    lines = ["Una ang lumang tulay sa ilog [pause]", "... Pangalawa ang bagong daan sa bundok.", LINES[2]]
    clips = long(studio, scenes(lines))
    assert studio.voice.calls == [vu.JOIN.join(["Una ang lumang tulay sa ilog ...",
                                                "... Pangalawa ang bagong daan sa bundok.", LINES[2]])]
    assert [[w for w, _, _ in c.words] for c in clips] == [
        "Una ang lumang tulay sa ilog ...".split(), "... Pangalawa ang bagong daan sa bundok.".split(), LINES[2].split()]
    for clip in clips:
        assert all(0.0 <= s <= e <= clip.duration + 1e-6 for _, s, e in clip.words)
        assert all(s < e for w, s, e in clip.words if w != "...")
    whole = studio.voice.audio[0]
    at = np.cumsum([len(read(c.path)[0]) for c in clips])[:-1] / SR
    for cut, (a, b) in zip(at, studio.voice.silences[0]):
        assert a < cut < b and abs(cut - (a + b) / 2) <= 0.01            # still the middle of the silence
    assert sum(len(read(c.path)[0]) for c in clips) == len(whole)


def test_a_word_the_unit_listener_timed_in_the_wrong_line_moves_no_cut_and_no_caption(studio):
    """A stray time in the unit's transcript only proposes places. The cut is proven by the pieces, and the word's
    time in the clip comes from the piece's own transcript."""
    texts, seq = CASES["normal"]
    for shift in ({FIRST + 3: -2.0}, {3: 2.5}):              # "ay" of line 2 timed in line 1; "malinaw" in line 2
        got, holds, pieces = cut_case(studio, texts, seq, shift=shift)
        assert (got, holds) == ("C", texts)
        for piece, text in zip(pieces, texts):
            true = studio.voice.listen(piece["audio"])
            assert [w for w, _, _ in piece["words"]] == text.split() == [w for w, _, _ in true]
            assert all(abs(s - s0) <= 0.011 and abs(e - e0) <= 0.011
                       for (_, s, e), (_, s0, e0) in zip(piece["words"], true))


def test_a_word_of_zero_length_in_the_unit_transcript_moves_no_cut(studio):
    texts, seq = CASES["normal"]
    y, true, _ = studio.voice.say(seq)
    path = studio.tmp / "take.wav"
    vx.write_wav(path, y, SR)
    heard = [(w, s, s if i == 2 else e) for i, (w, s, e) in enumerate(true)]
    pieces, why = vu.split_take(texts, {"path": path, "words": heard}, 0.85, 0.15, 0.05, studio.tmp)
    assert why == "" and [p["heard"] for p in pieces] == texts and all(s < e for p in pieces for _, s, e in p["words"])


def test_only_the_silence_over_the_keep_is_left_out_of_the_clips(studio):
    """A pause of 1.2 s between two lines: each clip keeps EDGE_KEEP of it, and every word is whole."""
    texts = [L1, L2]
    seq = said(L1.split()) + [(None, 1.2)] + said(L2.split())
    y, true, silences = studio.voice.say(seq)
    got, holds, pieces = cut_case(studio, texts, seq)
    a, b = next(x for x in silences if x[1] - x[0] > 1)
    assert (got, holds) == ("C", texts)
    assert abs(pieces[0]["dur"] - (a + vu.EDGE_KEEP)) <= 0.02 and abs(pieces[1]["at"] - (b - vu.EDGE_KEEP)) <= 0.02
    assert pieces[0]["at"] == 0 and abs(pieces[1]["at"] + pieces[1]["dur"] - len(y) / SR) <= 0.001


@pytest.mark.parametrize("stray", [["short", "pause"], ["pause"], ["So"], ["dito"], ["salamat"]])
@pytest.mark.parametrize("near", [1, 2])
def test_a_tag_or_stray_word_said_between_two_lines_refuses_the_take_when_either_listening_hears_it(stray, near, studio):
    """`near`: the line the stray words run on from (1) or into (2). The listener of the pieces never reports them,
    so the piece alone looks right; then the listener of the unit misses them and the pieces' one does not."""
    gaps = (0.05, 0.4) if near == 1 else (0.4, 0.05)
    seq = said(L1.split()) + [(None, gaps[0])] + said(stray) + [(None, gaps[1])] + said(L2.split())
    n = len(L1.split())
    real = studio.voice.listen
    studio.voice.mishear = lambda path, words: [w for i, w in enumerate(words) if not (
        (near == 1 and i >= n) or (near == 2 and i < len(words) - len(L2.split())))]
    got, why, _ = cut_case(studio, [L1, L2], seq)
    assert got == "R", stray
    studio.voice.mishear = None
    if (stray, near) in ((["dito"], 1), (["So"], 2)):
        return                    # the line's own edge word twice, and the unit heard it once: the line's bar judges it
    got, why, _ = cut_case(studio, [L1, L2], seq, drop=tuple(range(n, n + len(stray))))
    assert got == "R" and "the piece cut for line " in why, stray
    assert studio.voice.listen == real


def test_a_word_beside_a_boundary_is_found_by_the_wording_of_the_unit_alone():
    def why(texts, heard):
        return vu._extra(texts, [(w, 0.0, 0.0) for w in heard.split()])
    a, b = "Ganito ang nangyayari araw-araw.", "Pera ang kailangan ng pamilya."
    assert why([a, b], "Ganito ang nangyayari araw araw Pera ang kailangan ng pamilya") == ""
    assert "'araw'" in why([a, b], "Ganito ang nangyayari araw araw araw Pera ang kailangan ng pamilya")
    assert "'ang'" in why([a, b], "Ganito ang nangyayari araw araw ang Pera ang kailangan ng pamilya")
    # the first word of line 2 missed or shortened hides the letters of the tag, never the tag
    for first in ("", "Per", "Pera"):
        for tag in ("pause", "short pause", "Pause,"):
            assert "pause tag was read out" in why([a, b], f"Ganito ang nangyayari araw araw {tag} {first} ang kailangan ng pamilya")
    # a stray word beside a word written differently; a word only written differently, or heard split, is no stray
    for stray in ("ito", "to", "eh", "so"):
        assert "beside the boundary" in why(["Ito ang batas natin ito.", "Pangalawa mas mahaba ang pila."],
                                            f"Ito ang batas natin ito {stray} Pangalwa mas mahaba ang pila"), stray
    assert why(["Ito ang pila sa NAIA.", b], "Ito ang pila sa na iya Pera ang kailangan ng pamilya") == ""
    # the edge word missed and the word across the boundary said twice: one word for one word, and still a stray
    edge = ["Maraming tao sa bayan natin ito.", "Kasi mas mahaba ang pila."]
    assert "heard twice ('kase')" in why(edge, "Maraming tao sa bayan natin Kasi Kasi mas mahaba ang pila")
    assert "heard twice ('eto')" in why(edge, "Maraming tao sa bayan natin ito ito mas mahaba ang pila")
    assert why(edge, "Maraming tao sa bayan natin dito Kasi mas mahaba ang pila") == ""
    # another spelling, a missed word, and a word added deep inside a line are not the boundary's business
    assert why([a, b], "Ganito ang nangyayari araw araw Pira ang kailangan ng pamilya") == ""
    assert why([a, b], "Ganito ang nangyayari araw araw ang kailangan ng pamilya") == ""
    assert why([a, b], "Ganito po ang nangyayari araw araw Pera ang kailangan ng pamilya") == ""
    assert why(["May pause ang batas ngayon.", b], "May pause ang batas ngayon Pera ang kailangan ng pamilya") == ""


@pytest.mark.parametrize("tag", [["pause"], ["short", "pause"]])
def test_a_pause_tag_read_out_after_a_number_is_refused_when_only_the_piece_hears_it(tag, studio):
    one = "Ang edad ng mga bagong botante sa bayan ay 22."
    first = said(vx.norm(one))
    seq = first + [(None, 0.05)] + said(tag) + [(None, 0.5)] + said(L2.split())
    got, why, _ = cut_case(studio, [one, L2], seq, drop=tuple(range(len(first), len(first) + len(tag))))
    assert got == "R", why


def soften(y, true, k, db):
    """The take with word k that many dB under its loudest word."""
    y = y.copy()
    a, b = int(true[k][1] * SR), int(true[k][2] * SR)
    y[a:b] *= 10 ** (-db / 20)
    return y


@pytest.mark.parametrize("db", [30, 36, 45])
@pytest.mark.parametrize("where", ["first", "last", "at the cut"])
def test_a_quiet_word_is_never_left_out_of_a_clip_as_if_it_were_silence(where, db, studio):
    """A quiet word a pause away from its line, at the take's own ends or beside a cut. The clip holds all of it or
    the take is refused."""
    a, b = L1.split(), L2.split()
    pause = [(None, 0.45)]
    seq = {"first": said(a[:1]) + pause + said(a[1:]) + [(None, 0.6)] + said(b),
           "last": said(a) + [(None, 0.6)] + said(b[:-1]) + pause + said(b[-1:]),
           "at the cut": said(a[:-1]) + [(None, 0.10)] + said(a[-1:]) + [(None, 0.9)] + said(b)}[where]
    k = {"first": 0, "last": len(a) + len(b) - 1, "at the cut": len(a) - 1}[where]
    y, true, _ = studio.voice.say(seq)
    path = studio.tmp / "take.wav"
    vx.write_wav(path, soften(y, true, k, db), SR)
    pieces, why = vu.split_take([L1, L2], {"path": path, "words": true}, 0.85, 0.15, 0.05, studio.tmp)
    for piece in pieces or []:
        for w, s, e in true:
            if piece["at"] < (s + e) / 2 < piece["at"] + piece["dur"]:
                assert piece["at"] <= s + 0.001 and e <= piece["at"] + piece["dur"] + 0.001, (w, where, db)
    if pieces:
        assert sum(p["at"] < (s + e) / 2 < p["at"] + p["dur"] for p in pieces for _, s, e in true) == len(true)
    if where != "at the cut":
        assert pieces, why


def test_a_unit_whose_line_opens_with_a_short_word_is_voiced_whole(studio):
    texts, seq = CASES["so_comma"]
    said_as = [t + "." for t in texts]                      # the two lines as they are sent, a full stop each
    studio.voice.takes = {0: [({"dito": "dito.", "ngayon": "ngayon."}.get(w, w), d) for w, d in seq]}
    clips = long(studio, scenes(texts))
    assert studio.voice.calls == [vu.JOIN.join(said_as)]
    assert [meta(studio, i)["heard"] for i in (1, 2)] == said_as         # "So" is in line 2's clip, not line 1's
    assert [w for w, _, _ in clips[1].words][:2] == ["So", "ang"] and [w for w, _, _ in clips[0].words][-1] == "dito"
    assert studio.voice.listen(read(clips[0].path)[0])[-1][0] == "dito."
    assert studio.voice.listen(read(clips[1].path)[0])[0][0] == "So"


# ---------------------------------------------------------------- alike edge words never share a unit
R1, R2 = "Ito ang simula ng bagong batas", "batas batas ito para sa lahat ng batas"
OUTER = ("Mahaba pa ang lakad papunta roon.", "Sumunod ang maliit na paaralan sa nayon.")
T1, T2 = "Mahirap ang buhay ngayon talaga, talaga", "Talaga namang walang pera ang mga tao"


@pytest.mark.parametrize("before, after, split", [
    (R1, R2, True),                                                      # X | X, X ...
    (T1, T2, True),                                                      # ... X, X | X
    (R1, "Batas ito para sa lahat ng tao", True),                        # a plain repeat, no doubling
    ("Ang sagot ng korte dito ay hindi", "Hindi, hindi ito biro para sa ating lahat", True),
    ("Ganyan talaga ang nangyari sa kanila na", "Nga, na ang totoo sa lahat ng ito", True),      # the second word
    ("Mahirap ang buhay, talaga naman", "Talaga bang walang pera", True),                        # the word before last
    ("Noong taong iyon ay 1987", "1987 din natapos ang lahat", True),    # numbers as they are spoken
    ("Marami ang pumunta sa bayan rito", "Dito sa bayan lang sila", True),                       # alike, not the same
    ("Malaki ang kita ng bayan", "Ang tanong ay saan napunta", True),    # "ng" and "Ang" are alike at 0.8
    ("Sabi niya ay oo ...", "... Oo raw talaga", True),                  # marks with nothing to say are skipped
    (L1, L2, False), (LINES[0], LINES[1], False), (LINES[4], LINES[5], False),
    ("Tapos na ang lahat.", "Bukas ulit tayo.", False), ("Tapos na ...", "... Bukas ulit.", False),
    # a phrase of two or more words near the end of one line that comes again near the start of the next
    ("Hiniling nila ang tulong para sa bayan ngayong taon", "Dumating ito para sa bayan lamang kahapon", True),
    ("Marami ang pumila sa loob ng plasa kaninang umaga", "Kahit sa loob ng plasa ay mainit pa rin", True),
    ("Hiniling nila ang tulong para sa bayang ito ngayon", "Dumating ito para sa bayan lamang kahapon", True),   # alike
    ("Hiniling nila ang tulong para sa bayan ngayong taon", "Dumating ito kahapon sa bayan namin", True),
    ("Hiniling nila ang tulong mula sa bayan ngayong taon", "Dumating ito kahapon para lamang sa lahat", False),  # one word
    ("Para sa bayan ang tulong na ito na hiniling nila noong isang taon pa lamang", "Dumating ito para sa bayan",
     False),                                                             # further back than the last eight words
    ("Dumating ito kahapon", "Hiniling nila ang tulong na ito noong isang taon pa lamang dito para sa kahapon ito",
     False),                                                             # further on than the first eight words
])
def test_lines_with_alike_words_where_they_meet_are_never_joined(before, after, split):
    assert vu.clash(before, after) is split
    assert vu.plan([0, 1], [before, after], ["A", "A"], 5, 700) == ([[0], [1]] if split else [[0, 1]])
    assert vu.plan([0, 1, 2, 3], [OUTER[0], before, after, OUTER[1]], ["A"] * 4, 5, 700) == (
        [[0, 1], [2, 3]] if split else [[0, 1, 2, 3]])       # a new unit starts there; the others still join


def test_the_phrase_rule_is_on_top_of_the_edge_rule_and_reads_whole_tokens():
    a, b = "Hiniling nila ang tulong para sa bayan ngayong taon", "Dumating ito para sa bayan lamang kahapon"
    ends, starts = vx.norm(a), vx.norm(b)
    assert not any(vx.letter_match("".join(ends[-i:]), "".join(starts[:j])) >= vu.EDGE_MATCH
                   for i in (1, 2, 3) for j in (1, 2, 3))                # the words that meet are not alike at all
    assert vu.clash(a, b) and vu.PHRASE_SPAN == 8
    # run together, these would look alike ("angtanong" and "langang" share most letters); token by token they do not
    assert vx.letter_match("angtanong", "langang") >= vu.EDGE_MATCH
    assert vu.clash("Iyan ang tanong ng lahat", "Simple lang ang sagot dito") is False


REVIEW_PAIRS = [
    ("Ganito ang buhay natin dito araw-araw", "Araw araw na lang ganito ang nangyayari sa atin"),
    ("Ganito ang buhay natin dito araw araw", "Araw-araw na lang ganito ang nangyayari sa atin"),
    ("Binilang nila ang mga ito nang isa-isa", "Isa isa lang ang natira sa kanilang lahat"),
    ("Dahan-dahan silang lumapit sa amin unti-unti", "Unti unti ring nawala ang takot namin"),
    ("Sama-sama tayong lahat dito ngayon halo-halo", "Halo halo ang paborito ng lahat ng tao"),
    ("Iyan ang sabi nila sa atin di ba diba", "Di ba totoo naman ang lahat ng ito"),
    ("Iyan ang sabi nila sa ating lahat diba", "Di ba totoo naman ang lahat ng ito"),
    ("Ganito ang buhay natin dito araw-araw", "Araw-araw na lang ganito ang nangyayari sa atin"),
    ("Ganito ang buhay natin dito gabi araw-araw", "Araw gabi na lang ganito ang nangyayari"),
    ("Ang bilang ng mga dumalo ay 22", "Two two ang sabi ng iba sa kanila"),                 # numbers as spoken
    ("Ang bilang ng mga dumalo ay twenty-two", "22 din ang bilang sa kabilang bayan"),
    ("Ang batas ay malinaw sa lahat ng tao a", "O a ang sagot nila sa ating lahat"),
    ("Ang batas ay malinaw sa lahat ng tao at", "Ay at ang sagot nila sa ating lahat"),
]
# thirty neighbouring pairs of one made-up explainer, in the channel's register
STORY = [
    "Maraming pamilya ang nagtatanong tungkol sa bagong patakaran.", "Ano ba talaga ang nagbago ngayong taon?",
    "Una, tumaas ang bayad sa mga permit.", "Pangalawa, mas mahaba na ang pila sa opisina.",
    "Kaya maraming nagrereklamo sa social media.", "Pero may dahilan ang lokal na pamahalaan.",
    "Ayon sa kanila, kulang ang pondo para sa serbisyo.", "So kailangan nilang maghanap ng ibang mapagkukunan.",
    "Hindi ito madaling desisyon para sa konseho.", "May mga negosyanteng tumutol agad.",
    "Sabi nila, malulugi ang maliliit na tindahan.", "Tingnan natin ang mga numero.",
    "Noong nakaraang taon, 350 ang bagong permit.", "Ngayon, 210 na lang ang naitala.",
    "Malaki ang ibinaba, di ba?", "Pero hindi lang bayad ang dahilan niyan.",
    "Bumagal din ang ekonomiya sa buong rehiyon.", "Actually, ganito rin ang nangyari sa ibang bayan.",
    "Ang tanong, sino ang dapat managot?", "Para sa mga residente, simple lang ang sagot.",
    "Gusto nila ng malinaw na paliwanag.", "At gusto nila itong marinig nang maaga.",
    "May public hearing sa susunod na buwan.", "Doon puwedeng magsalita ang kahit sino.",
    "Kung pupunta ka, magdala ng valid ID.", "Libre ang pagpasok at bukas ito sa lahat.",
    "Ano ang puwede mong gawin habang naghihintay?", "Basahin ang buong ordinansa sa website ng munisipyo.",
    "Itanong sa barangay kung may tulong para sa iyo.", "At ibahagi ang video na ito sa mga kapitbahay mo.",
    "Iyan ang kuwento sa likod ng bagong patakaran.",
]
# three of the thirty: "...sa ibang bayan." | "Ang tanong, ...", "Gusto nila ng ..." | "At gusto nila ...",
# "... magsalita ang kahit sino." | "... magdala ng valid ID."
STORY_SPLITS = [17, 20, 23]
STORY_UNITS = [5, 5, 5, 3, 3, 3, 5, 2]
MATRIX = {"apart": 108, "right": 174}          # 18 pairs are never joined; every other take is cut in the right place


@pytest.mark.parametrize("before, after", REVIEW_PAIRS)
def test_a_word_meeting_itself_in_another_spelling_is_never_joined(before, after):
    assert vu.clash(before, after) is True
    assert vu.plan([0, 1], [before, after], ["A", "A"], 5, 700) == [[0], [1]]


def test_clash_reads_the_tokens_the_cut_checks_read():
    assert vu.clash("dito araw-araw", "Araw araw na") and vx.norm("araw-araw") == vx.norm("Araw araw")
    for a, b in REVIEW_PAIRS:
        ends, starts = vx.norm(a), vx.norm(b)
        assert any(vx.letter_match("".join(ends[-i:]), "".join(starts[:j])) >= vu.EDGE_MATCH
                   for i in (1, 2, 3) for j in (1, 2, 3)) or vx.letter_match(ends[-1], starts[1]) >= vu.EDGE_MATCH
    assert vu.clash("", "Bukas ulit") is False and vu.clash("...", "Bukas ulit") is False


def test_ordinary_neighbouring_lines_still_join():
    split = [i for i, (a, b) in enumerate(zip(STORY, STORY[1:])) if vu.clash(a, b)]
    assert len(STORY) == 31 and split == STORY_SPLITS
    units = vu.plan(list(range(31)), STORY, ["A"] * 31, 5, 700)
    assert all(not vu.clash(STORY[a], STORY[b]) for u in units for a, b in zip(u, u[1:]))
    assert [len(u) for u in units] == STORY_UNITS


def said_tokens(text):
    """What the voice says for a line: one burst a spoken token, so a hyphen word is two."""
    return [t for w in text.split() for t in re.split(r"-+", re.sub(r"[^\w\s-]", "", w)) if t]


def attack(studio, a_text, b_text, way, pause=0.2, comma=0.45, k=1, planned=True):
    """Moves k words across the boundary the way a wrong cut does: the lines are read with a long pause k words
    from the boundary, and the listener gives those k words no time of their own (they and the k words beyond
    the pause share those words' bursts, two a burst). `planned` False cuts the pair even when planning would
    keep it apart."""
    if planned and len(vu.plan([0, 1], [a_text, b_text], ["A", "A"], 5, 700)) == 2:
        return "apart"
    a, b, seq = said_tokens(a_text), said_tokens(b_text), []
    for i, w in enumerate(a):
        seq += [(w, 0.22), (None, comma if way == "back" and i == len(a) - k - 1 else 0.03)]
    seq[-1] = (None, pause)
    for i, w in enumerate(b):
        seq += [(w, 0.22), (None, comma if way == "fwd" and i == k - 1 else 0.03)]
    y, true, _ = studio.voice.say(seq[:-1])
    words, lo = list(true), len(a) if way == "fwd" else len(a) - 2 * k
    hosts = words[lo + k:lo + 2 * k] if way == "fwd" else words[lo:lo + k]
    names, shared = [w for w, _, _ in words[lo:lo + 2 * k]], []
    for q, (_, s, e) in enumerate(hosts):
        shared += [(names[2 * q], s, (s + e) / 2), (names[2 * q + 1], (s + e) / 2, e)]
    words[lo:lo + 2 * k] = shared
    path = studio.tmp / "attack.wav"
    vx.write_wav(path, y, SR)
    pieces, why = vu.split_take([a_text, b_text], {"path": path, "words": words}, 0.85, 0.15, 0.05, studio.tmp)
    if pieces is None:
        return "shifted" if "reads no more like its line" in why else "refused"
    right = sum((s + e) / 2 < pieces[0]["at"] + pieces[0]["dur"] for _, s, e in true) == len(a)
    if not all(p["ok"] for p in pieces):
        return "lines failed"
    return "right" if right else "WRONG"


def test_no_pair_that_planning_joins_can_be_cut_one_word_off(studio):
    pairs = REVIEW_PAIRS + [(R1, R2), (T1, T2), (L1, L2), (L1T, L2)] + list(zip(STORY, STORY[1:]))
    got = Counter()
    for a, b in pairs:
        for way in ("fwd", "back"):
            for pause, comma in ((0.2, 0.45), (0.15, 0.3), (0.3, 0.6)):
                got[attack(studio, a, b, way, pause, comma)] += 1
    assert got["WRONG"] == 0 and dict(got) == MATRIX       # 47 pairs x 2 ways x 3 timings = 282 takes


def test_a_doubled_word_across_two_lines_is_voiced_in_two_requests(studio):
    for n, (a, b) in enumerate(((R1, R2), (T1, T2))):
        studio.voice.calls.clear()
        clips = tts.synthesize(scenes([LINES[0], a, b, LINES[3]]), studio.tmp / f"audio{n}", item=f"long-{n}",
                               kind="long_form")
        assert studio.voice.calls == [vu.sent_text([LINES[0], a]), vu.sent_text([b, LINES[3]])]
        assert [[w for w, _, _ in c.words] for c in clips] == [t.split() for t in (LINES[0], a, b, LINES[3])]
        assert [studio.voice.listen(read(c.path)[0])[0][0] for c in clips[1:3]] == [a.split()[0], b.split()[0]]


def test_a_doubled_word_cut_one_word_late_is_refused_by_the_cutter_itself(studio, monkeypatch):
    """With "batas" | "batas, batas ..." and the listener timing the middle one 0.4 s late, a cut one word late
    leaves two pieces that both begin and end with the right word, and both pass the bar. Only the shifted
    readings tell: the first piece reads exactly like its line with one word more."""
    seq = said(R1.split()) + [(None, 0.2), ("batas", 0.10), (None, 0.5)] + said(R2.split()[1:])
    got, why, _ = cut_case(studio, [R1, R2], seq, shift={len(R1.split()): 0.4})
    own = vx.letter_match(R1, R1 + " batas")
    assert (got, why) == ("C", [R1, R2])                                 # the next place is the right one
    monkeypatch.setattr(vu, "TRY_MOST", 1)
    got, why, _ = cut_case(studio, [R1, R2], seq, shift={len(R1.split()): 0.4})
    assert 0.85 < own < 1 and (got, why) == ("R", f"the piece cut for line 1 reads no more like its line ({own:.3f}) "
                                             "than like the line with 1 more at its end (1.000)")
    assert vu.plan([0, 1], [R1, R2], ["A", "A"], 5, 700) == [[0], [1]]   # and planning never makes such a unit
    monkeypatch.setattr(vu, "SHIFT_MARGIN", -1.0)                        # without the check the wrong cut passes
    got, holds, pieces = cut_case(studio, [R1, R2], seq, shift={len(R1.split()): 0.4})
    assert got == "C" and holds == [R1 + " batas", R2.split(" ", 1)[1]] and [p["ok"] for p in pieces] == [True, True]


# ---------------------------------------------------------------- shifted readings: the general check on a cut
def test_the_shifted_readings_are_every_cut_up_to_six_tokens_off_at_either_end():
    before, line, after = "a b c d e f g h".split(), "k l m".split(), "s t".split()
    got = {" ".join(t): what for t, what in vu._shifted(before, line, after)}
    assert vu.SHIFT_MOST == 6 and vu.SHIFT_MARGIN == 0.0
    assert got["k l m s"] == "1 more at its end" and got["k l m s t"] == "2 more at its end"       # no third: bounded
    assert got["h k l m"] == "1 more at its start" and got["c d e f g h k l m"] == "6 more at its start"
    assert got["l m"] == "its first 1 gone" and got["m"] == "its first 2 gone"
    assert got["k l"] == "its last 1 gone" and got["k"] == "its last 2 gone"
    assert got["h k l"] == "1 more at its start and its last 1 gone" and got["l m s t"] == "its first 1 gone and 2 more at its end"
    assert got["l"] == "its first 1 gone and its last 1 gone"
    assert "k l m" not in got and "" not in got and "b c d e f g h k l m" not in got
    assert len(got) == (1 + 6 + 2) * (1 + 2 + 2) - 1 - 3                 # every pairing, less the line itself and
    assert list(vu._shifted([], ["oo"], [])) == []                       # the three that would leave nothing
    # a reading that comes out as the line itself is not another reading
    assert ["x", "x"] not in [t for t, _ in vu._shifted(["x"], ["x", "x"], ["y"])]


def test_a_piece_reads_most_like_its_own_line_only_when_it_is_cut_at_its_own_edges():
    """Every line of the story, read right, beats each shifted reading; with k words of a neighbour added or k of
    its own missing, at either end, a shifted reading is the perfect one."""
    gaps = []
    for before, line, after in zip(STORY, STORY[1:], STORY[2:]):
        b, t, a = vx.norm(before), vx.norm(line), vx.norm(after)
        own, best, _ = vu.nearest_shift(before, line, after, line)
        assert own == vx.letter_match(line, line) == 1.0 and 0 < best < 1
        gaps.append(own - best)
        for k in range(1, vu.SHIFT_MOST + 1):
            for what, heard in ((f"{k} more at its end", t + a[:k]), (f"its last {k} gone", t[:len(t) - k]),
                                (f"{k} more at its start", b[-k:] + t), (f"its first {k} gone", t[k:])):
                if k >= len(t) or k > min(len(a), len(b)):
                    continue
                own, best, moved = vu.nearest_shift(before, line, after, " ".join(heard))
                assert own == vx.letter_match(line, " ".join(heard)) < 1.0 == best and moved == what
    assert round(min(gaps), 3) == 0.03 and round(max(gaps), 3) == 0.097


@pytest.mark.parametrize("own, shifted, cut", [(0.9, 0.9, False), (0.9, 0.91, False), (0.9, 0.8999, True),
                                               (1.0, -1.0, True)])
def test_a_tie_with_a_shifted_reading_refuses_the_take(own, shifted, cut, studio, monkeypatch):
    monkeypatch.setattr(vu, "nearest_shift", lambda before, line, after, heard: (
        (own, shifted, "2 more at its end") if line == L2 else (1.0, 0.5, "")))
    texts, seq = CASES["normal"]
    got, why, _ = cut_case(studio, texts, seq)
    assert got == ("C" if cut else "R")
    if not cut:
        assert why == (f"the piece cut for line 2 reads no more like its line ({own:.3f}) than like the line with "
                       f"2 more at its end ({shifted:.3f})")


def test_each_piece_is_read_against_its_own_neighbours(studio, monkeypatch):
    seen, real = [], vu.nearest_shift
    monkeypatch.setattr(vu, "nearest_shift", lambda *a: seen.append(a) or real(*a))
    pieces, why = vu.split_take(LINES[:3], unit_take(studio, LINES[:3]), 0.85, 0.15, 0.05, studio.tmp, skip={1})
    assert why == "" and seen == [("", LINES[0], LINES[1], LINES[0]), (LINES[0], LINES[1], LINES[2], LINES[1]),
                                  (LINES[1], LINES[2], "", LINES[2])]
    assert [p["ok"] for p in pieces] == [True, False, True]  # the line already voiced is checked, never written
    assert [p["heard"] for p in pieces] == LINES[:3] and pieces[1]["match"] == 1.0


# a phrase said twice beside the boundary: k words move across and both pieces still begin and end with the right word
PHRASES = [
    ("Ito ang sabi ng lahat ng guro tungkol sa mga aklat",
     "Ang bagong aklat ang bagong aklat na ito ay para sa lahat ng bata sa ating bayan", "fwd", 3),
    ("Ito ang sabi ng lahat ng guro tungkol sa mga aklat",
     "Bagong aklat bagong aklat na ito ay para sa lahat ng bata sa ating bayan", "fwd", 2),
    ("Malinaw ang sabi ng guro tungkol sa aralin para sa ating bayan para sa ating bayan",
     "Para ito sa matagal nang naghihintay ng bagong paaralan sa gitna ng nayon", "back", 4),
    ("Ganito ang nangyari sa lahat ng mga tao sa loob ng plasa kahapon ng umaga pera",
     "Walang sapat na pera walang sapat na tulong ang ibinigay sa kanila ng konseho noong nakaraang taon", "fwd", 4),
    (R1, R2, "fwd", 1), (T1, T2, "back", 1),
]


@pytest.mark.parametrize("a, b, way, k", PHRASES)
def test_a_repeated_phrase_cut_k_words_off_is_refused_by_the_cutter_alone(a, b, way, k, studio, monkeypatch):
    assert attack(studio, a, b, way, k=k, planned=False) == "right"      # refused there, cut at the next place
    monkeypatch.setattr(vu, "TRY_MOST", 1)
    assert attack(studio, a, b, way, k=k, planned=False) == "shifted"
    monkeypatch.setattr(vu, "SHIFT_MARGIN", -1.0)                        # without the check: cut wrong, and passed
    assert attack(studio, a, b, way, k=k, planned=False) == "WRONG"


def test_a_line_heard_as_nothing_like_itself_refuses_the_take_and_is_voiced_all_the_same(studio, caplog):
    """The price of the check: a piece that reads like no reading at all can score a little higher on a shorter
    one. The take is refused whole, never cut on a doubt, and the lines are still voiced."""
    heard = "Sumunod blah blah blah blah blah nayon"
    own, best, moved = vu.nearest_shift(LINES[2], LINES[3], LINES[4], heard)
    assert own < best < 0.85 and moved == "its last 3 gone"
    studio.voice.slur = {0: [3]}
    clips = long(studio, scenes(LINES[:5]))
    assert len(clips) == 5 and studio.voice.calls == [vu.sent_text(LINES[:5])] * 2
    assert [meta(studio, i)["take"] for i in (1, 2, 3, 4, 5)] == [1] * 5
    assert [r.getMessage().split(" (whole")[0] for r in caplog.records if "refused" in r.getMessage()] == [
        f"unit 001-005: take 0 refused, the piece cut for line 4 reads no more like its line ({own:.3f}) than like "
        f"the line with its last 3 gone ({best:.3f})"]


WORDS = "ang batas bago na sa tao lahat pera ito para walang tulong".split()
HEARD_AS = {"batas": "battas", "pera": "perra", "walang": "wala", "tulong": "tolong", "lahat": "lahad"}


def random_take(rng):
    """(lines as tokens, their reading): two to four lines out of five words, half of them opening with what the
    line before ended with, said once or twice, so that words and phrases meet themselves at the boundaries on
    purpose. Pauses of 0.15 to 0.6 s between the lines and, one place in three, inside them."""
    words, lines, seq = rng.sample(WORDS, 5), [], []
    for _ in range(rng.randint(2, 4)):
        line = [rng.choice(words) for _ in range(rng.randint(2, 7))]
        if lines and rng.random() < 0.5:
            line = lines[-1][-rng.randint(1, 3):] * rng.randint(1, 2) + line
        lines.append(line)
    for n, line in enumerate(lines):
        for k, w in enumerate(line):
            if n or k:
                pause = k == 0 or rng.random() < 1 / 3
                seq.append((None, round(rng.uniform(0.15, 0.6), 3) if pause else 0.03))
            seq.append((w, round(rng.uniform(0.12, 0.25), 3)))
    return lines, seq


def mistime(rng, words, bounds):
    """One to three neighbouring words timed on the bursts after them (or before them): each of those bursts is
    then shared by two words. Seven times in ten it is done beside a line boundary."""
    words, m = list(words), rng.randint(1, 3)
    at = rng.choice(bounds) if rng.random() < 0.7 else rng.randrange(len(words))
    lo = at - rng.randint(0, 2 * m)
    later = rng.random() < 0.5
    if lo < 0 or lo + 2 * m > len(words):
        return words
    names, shared = [w for w, _, _ in words[lo:lo + 2 * m]], []
    for q, (_, s, e) in enumerate(words[lo + m:lo + 2 * m] if later else words[lo:lo + m]):
        shared += [(names[2 * q], s, (s + e) / 2), (names[2 * q + 1], (s + e) / 2, e)]
    words[lo:lo + 2 * m] = shared
    return words


def one_take(studio, rng, planned, noisy):
    """One random take through plan-then-cut: (lines, true words, heard words, texts), or None when planning
    keeps any two of its lines apart. With `noisy`, the listener of the unit and of the pieces spells some words
    its own way and, one take in three, misses the middle word of every piece."""
    lines, seq = random_take(rng)
    texts = [" ".join(line) for line in lines]
    if planned and len(vu.plan(list(range(len(texts))), texts, ["A"] * len(texts), 5, 700)) > 1:
        return None
    y, true, _ = studio.voice.say(seq)
    vx.write_wav(studio.tmp / "search.wav", y, SR)
    heard = studio.voice.listen(y)                           # the listener hears what is in the audio
    assert [w for w, _, _ in heard] == [w for w, _, _ in true]
    for _ in range(rng.choice((0, 1, 1, 2))):
        heard = mistime(rng, heard, [int(n) for n in np.cumsum([len(line) for line in lines])[:-1]])
    studio.voice.mishear = None
    if noisy:
        rules = {(w,): (HEARD_AS[w],) for w in sorted(set(sum(lines, [])) & set(HEARD_AS)) if rng.random() < 0.5}
        miss = rng.random() < 1 / 3
        heard = respell(heard, rules)
        studio.voice.mishear = lambda path, words: respell(
            [w for i, w in enumerate(words) if not (miss and len(words) > 2 and i == len(words) // 2)], rules)
    return lines, true, heard, texts


def judge(lines, true, pieces):
    """"right" when every piece holds exactly its own line's words; else "WRONG" when a piece that does not would
    be written (it passed the bar), else "wrong, failed"."""
    out = "right"
    for line, p in zip(lines, pieces):
        holds = [w for w, s, e in true if p["at"] <= (s + e) / 2 < p["at"] + p["dur"]]
        if holds != line:
            out = "WRONG" if p["ok"] or out == "WRONG" else "wrong, failed"
    return out


def search(studio, seed, takes, planned=True, noisy=False):
    rng, got = random.Random(seed), Counter()
    while got["takes"] < takes:
        take = one_take(studio, rng, planned, noisy)
        if take is None:
            got["apart"] += 1
            continue
        lines, true, heard, texts = take
        got["takes"] += 1
        pieces, why = vu.split_take(texts, {"path": studio.tmp / "search.wav", "words": heard}, 0.85, 0.15, 0.05,
                                    studio.tmp, "search")
        if pieces is None:
            got["shifted" if "reads no more like its line" in why else "refused"] += 1
        else:
            got[judge(lines, true, pieces)] += 1
    studio.voice.mishear = None
    return dict(got)


SEARCH = {
    # planned, noisy: what 2,000 seeded takes give. "shifted" is a take only the shifted readings refused.
    (True, False): {"apart": 7956, "takes": 500, "right": 336, "refused": 163, "shifted": 1},
    (False, False): {"takes": 500, "right": 308, "refused": 185, "shifted": 7},
    (True, True): {"apart": 7571, "takes": 500, "right": 303, "refused": 152, "shifted": 45},
    (False, True): {"takes": 500, "right": 238, "refused": 195, "shifted": 67},
}


@pytest.mark.parametrize("planned, noisy", list(SEARCH))
def test_no_random_take_of_repeated_words_is_ever_cut_wrong_and_passed(planned, noisy, studio):
    """2,000 seeded takes in all, 500 each way, of lines made to be ambiguous: few words, phrases said again
    across the boundaries, pauses anywhere, word times moved onto neighbouring bursts. Whatever the cutter
    returns, no piece holds a word of another line or lacks one of its own, written or not."""
    got = search(studio, 20261217, 500, planned, noisy)
    assert got.get("WRONG", 0) == 0 and got.get("wrong, failed", 0) == 0
    assert got == SEARCH[(planned, noisy)] and sum(len(v) > 0 for v in SEARCH.values()) * 500 == 2000


def test_the_search_does_find_wrong_cuts_without_the_shifted_readings(studio, monkeypatch):
    monkeypatch.setattr(vu, "SHIFT_MARGIN", -1.0)
    got = search(studio, 20261217, 300, planned=False)
    assert got["WRONG"] == 5                                    # the search is sharp enough to find them


def skip_search(studio, seed, takes, edge):
    """The search again as a later take: some lines are already voiced (a random `skip`), and the listener of a
    cut piece drops that piece's first or last word half the time, the way a stray word at a clip's edge is
    missed. A piece that would be written must hold exactly its own line."""
    rng, luck, got = random.Random(seed), random.Random(seed + 1), Counter()
    while got["takes"] < takes:
        take = one_take(studio, rng, False, False)
        lines, true, heard, texts = take
        got["takes"] += 1
        skip = {i for i in range(len(texts)) if luck.random() < 0.5} or {0}
        if len(skip) == len(texts):
            skip.discard(luck.randrange(len(texts)))
        studio.voice.mishear = lambda path, words: (
            words if len(words) < 3 or luck.random() < 0.5 else words[1:] if edge == "first" else words[:-1])
        pieces, why = vu.split_take(texts, {"path": studio.tmp / "search.wav", "words": heard}, 0.85, 0.15, 0.05,
                                    studio.tmp, "search", skip=skip)
        studio.voice.mishear = None
        if pieces is None:
            got["refused"] += 1
            continue
        assert not any(pieces[i]["ok"] for i in skip)
        got[judge(lines, true, pieces)] += 1
    return dict(got)


SKIP_SEARCH = {"first": {"takes": 500, "right": 116, "refused": 384},
               "last": {"takes": 500, "right": 123, "refused": 377}}


@pytest.mark.parametrize("edge", list(SKIP_SEARCH))
def test_no_later_take_writes_a_wrong_piece_when_the_line_that_lost_words_is_already_voiced(edge, studio):
    """A wrong cut leaves one piece short of words, and that piece is what shows it. When that line was voiced by
    an earlier take it must be listened to all the same, or the other piece, heard without its stray edge word,
    is written with a neighbour's word in it."""
    got = skip_search(studio, 20261217, 500, edge)
    assert got.get("WRONG", 0) == 0 and got.get("wrong, failed", 0) == 0
    assert got == SKIP_SEARCH[edge]


def test_a_last_word_timed_past_the_end_of_the_take_changes_nothing(studio):
    texts, seq = CASES["normal"]
    last = len(" ".join(texts).split()) - 1
    for late in (0.02, 5.0):
        got, holds, pieces = cut_case(studio, texts, seq, shift={last: late})
        assert (got, holds) == ("C", texts) and pieces[1]["words"][-1][2] <= pieces[1]["dur"]


def test_a_word_missed_at_the_takes_own_end_is_judged_by_the_bar_and_one_missed_at_a_cut_refuses(studio):
    texts, seq = CASES["normal"]
    for drop, expect in (("Ang", "C"), ("ngayon", "C"), ("dito", "R"), ("So", "R")):
        studio.voice.mishear = lambda path, words: [w for w in words if w[0] != drop]
        got, _, pieces = cut_case(studio, texts, seq)
        assert got == expect, drop
        if got == "C":                                       # nothing was cut there: the line's own bar decides
            assert all(p["ok"] == (min(p["match"], p["unit_match"]) >= 0.85) for p in pieces)


# ---------------------------------------------------------------- the bar and the redo
def test_every_line_must_pass_the_single_line_bar_on_its_own_span(studio):
    studio.voice.slur = {0: [1]}                             # line 2 of 5 is said wrong: the whole unit still scores high
    long(studio, scenes(LINES[:5]))
    assert studio.voice.calls == [vu.sent_text(LINES[:5])] * 2           # a failed line costs a retake of its unit
    assert [meta(studio, i)["take"] for i in (1, 2, 3, 4, 5)] == [0, 1, 0, 0, 0]
    assert all(meta(studio, i)["letter_match"] == 1.0 for i in (1, 2, 3, 4, 5))
    assert spent(studio) == [("long-a", "long_form", False, 2)]


def inner(words, wrong="blah"):
    """The same words with everything between the first and the last heard wrong."""
    return [(w if i in (0, len(words) - 1) else wrong, s, e) for i, (w, s, e) in enumerate(words)]


def unit_take(studio, lines):
    data = studio.voice.call(vu.sent_text(lines))
    return vx.score_take(" ".join(lines), data, studio.tmp, "t")


def test_the_bar_of_a_line_is_the_bar_of_a_single_line(studio):
    studio.voice.slur = {0: [1]}                             # the words inside line 2 are wrong
    pick = unit_take(studio, LINES[:3])
    pieces, why = vu.split_take(LINES[:3], pick, 0.85, 0.15, 0.05, studio.tmp)
    assert why == "" and [p["ok"] for p in pieces] == [True, False, True]
    assert pick["match"] < 0.85 or pieces[1]["match"] < pick["match"]    # the whole unit hides what the line shows
    for text, p in zip(LINES[:3], pieces):
        assert p["match"] == vx.letter_match(text, p["heard"])           # the same measure a single line gets
        assert p["unit_match"] == vx.letter_match(text, p["unit_heard"]) == p["match"]
        assert p["ok"] is (p["match"] >= 0.85 and not vx.heard_problem(text, p["heard"]))
    low, _ = vu.split_take(LINES[:3], pick, 0.10, 0.15, 0.05, studio.tmp)
    assert [p["ok"] for p in low] == [True, True, True]      # only the threshold decides, the one the config gives


def test_a_heard_rule_fails_a_line_as_it_fails_a_single_line(studio, monkeypatch):
    monkeypatch.setattr(vx, "heard_problem", lambda text, heard: "a rule" if text == LINES[2] else "")
    pieces, _ = vu.split_take(LINES[:3], unit_take(studio, LINES[:3]), 0.85, 0.15, 0.05, studio.tmp)
    assert [(p["ok"], p["rule"]) for p in pieces] == [(True, ""), (True, ""), (False, "a rule")]


def test_a_heard_rule_is_asked_of_both_transcripts(studio, monkeypatch):
    studio.voice.mishear = lambda path, words: (inner(words, "Isem") if "_line1" in path.name else words)
    monkeypatch.setattr(vx, "heard_problem", lambda text, heard: "a rule" if "Isem" in heard else "")
    monkeypatch.setattr(vx, "letter_match", lambda text, heard: 1.0)
    pieces, _ = vu.split_take(LINES[:3], unit_take(studio, LINES[:3]), 0.85, 0.15, 0.05, studio.tmp, "u")
    assert [(p["ok"], p["rule"]) for p in pieces] == [(True, ""), (False, "a rule"), (True, "")]


def test_the_cut_piece_is_listened_to_on_its_own_and_must_pass_too(studio):
    pick = unit_take(studio, LINES[:3])                      # the unit's transcript is perfect for all three lines
    studio.voice.listened.clear()
    studio.voice.mishear = lambda path, words: (inner(words) if "_line1" in path.name else words)
    pieces, why = vu.split_take(LINES[:3], pick, 0.85, 0.15, 0.05, studio.tmp, "u")
    assert studio.voice.listened == ["u_line0.wav", "u_line1.wav", "u_line2.wav"]
    assert why == "" and [p["unit_match"] for p in pieces] == [1.0, 1.0, 1.0]
    assert [p["ok"] for p in pieces] == [True, False, True] and pieces[1]["match"] < 0.85
    assert pieces[1]["heard"] == "Pangalawa blah blah blah blah bundok."  # what is written is what the piece holds
    for i, p in enumerate(pieces):                           # the file listened to is the piece, to the sample
        y = vx.read_wav((studio.tmp / f"u_line{i}.wav").read_bytes())[0]
        assert len(y) == len(p["audio"]) and float(np.max(np.abs(y - p["audio"]))) < 2e-3


def test_a_line_the_unit_transcript_got_wrong_fails_even_when_its_own_piece_is_fine(studio):
    n = len(LINES[0].split())
    studio.voice.mishear = lambda path, words: (
        [("blah", s, e) if n < i < 2 * n - 1 else (w, s, e) for i, (w, s, e) in enumerate(words)]
        if path.name == "t.wav" else words)
    pieces, why = vu.split_take(LINES[:3], unit_take(studio, LINES[:3]), 0.85, 0.15, 0.05, studio.tmp)
    assert why == "" and [p["match"] for p in pieces] == [1.0, 1.0, 1.0]
    assert pieces[1]["unit_match"] < 0.85 and [p["ok"] for p in pieces] == [True, False, True]


def test_a_piece_that_fails_on_its_own_costs_a_retake_and_every_piece_of_it_is_listened_to_again(studio):
    studio.voice.mishear = lambda path, words: (inner(words) if path.name.endswith("_t0_line1.wav") else words)
    long(studio, scenes(LINES[:3]))
    assert studio.voice.calls == [vu.sent_text(LINES[:3])] * 2
    assert [meta(studio, i)["take"] for i in (1, 2, 3)] == [0, 1, 0]     # the passed lines keep their first take
    assert studio.voice.listened == [f"unit_001-003_t{k}{part}.wav" for k in (0, 1)
                                     for part in ("", "_line0", "_line1", "_line2")]


def test_a_line_said_wrong_from_its_first_word_refuses_the_take_for_its_neighbours_too(studio, caplog):
    studio.voice.garble = {0: [1], 1: [1]}                   # nothing of line 2 is heard: its edges cannot be placed
    clips = long(studio, scenes(LINES[:3]))
    assert studio.voice.calls == [vu.sent_text(LINES[:3])] * 2 + [vx.spoken(t) for t in LINES[:3]]
    assert len(clips) == 3 and spent(studio) == [("long-a", "long_form", False, 5)]
    assert [r.getMessage() for r in caplog.records if "refused" in r.getMessage()] == [
        f"unit 001-003: take {k} refused, the first word of line 2 ('Pangalawa') was not heard, so its time is a "
        f"guess (whole unit letter match {vx.letter_match(' '.join(LINES[:3]), ' '.join([LINES[0]] + ['blah'] * 6 + [LINES[2]])):.3f})"
        for k in (0, 1)]


def test_a_line_that_fails_every_unit_take_is_voiced_singly_with_the_same_voice(studio, monkeypatch, caplog):
    other = []
    monkeypatch.setattr(vx, "synthesize", lambda *a, **k: other.append("voxcpm") or [])
    studio.voice.slur = {0: [1, 4], 1: [1]}                  # line 5 passes on the retake, line 2 never does
    clips = long(studio, scenes(LINES[:5]))
    assert studio.voice.calls == [vu.sent_text(LINES[:5])] * 2 + [vx.spoken(LINES[1])]
    assert len(clips) == 5 and other == []
    assert [meta(studio, i)["take"] for i in (1, 2, 3, 4, 5)] == [0, 0, 0, 0, 1]
    assert round(clips[1].duration, 3) == round(len(Voice().say(reading([vx.spoken(LINES[1]).split()]))[0]) / SR, 3)
    assert spent(studio) == [("long-a", "long_form", False, 3)]
    assert "unit 001-005: lines 2 passed in no unit take; they are voiced singly" in [
        r.getMessage() for r in caplog.records]


def test_the_single_line_fallback_keeps_its_own_takes_and_floor(studio):
    studio.voice.slur = {0: [1], 1: [1]}                     # line 2 fails both unit takes
    studio.voice.garble = {2: [0], 3: [0]}                   # and both of its single takes
    with pytest.raises(tts_gemini.NarrationQualityError, match="scene 2"):
        long(studio, scenes(LINES[:3]))
    assert len(studio.voice.calls) == 4                      # 2 unit takes, then 2 single takes reserved on top
    assert spent(studio) == [("long-a", "long_form", False, 4)] and studio.days.doc()["holds"] == []
    assert voiced(studio) == ["001.json", "003.json"]        # the good lines are kept


# ---------------------------------------------------------------- the ledger
def test_the_first_reserve_is_the_unit_takes_and_the_rest_is_released(studio, caplog):
    caplog.set_level(logging.INFO, logger="tfs.media.voice_requests")
    clips = long(studio, scenes(LINES[:6], ["A"] * 3 + ["B"] * 3))
    assert len(clips) == 6 and len(studio.voice.calls) == 2  # one request a chapter
    assert studio.voice.calls == [vu.sent_text(LINES[:3]), vu.sent_text(LINES[3:6])]
    logged = [r.getMessage() for r in caplog.records]
    assert logged[0].startswith("voice requests: long-a (long_form) reserved 4. ")
    assert logged[-1].startswith("voice requests: long-a (long_form) made 2, released 2. ") and len(logged) == 2
    assert spent(studio) == [("long-a", "long_form", False, 2)] and studio.days.doc()["holds"] == []


def ledger_log(caplog):
    return [r.getMessage().split(". voice requests")[0] for r in caplog.records if r.name == "tfs.media.voice_requests"]


def test_the_fallback_reserves_its_takes_on_top_before_its_first_request(studio, caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger="tfs.media.voice_requests")
    studio.voice.slur = {0: [1, 2], 1: [1, 2]}               # lines 2 and 3 fail both unit takes
    held = []
    monkeypatch.setattr(tts_gemini, "_call", lambda text: held.append(
        sum(h["n"] for h in studio.days.doc()["holds"])) or studio.voice.call(text))
    assert len(long(studio, scenes(LINES[:3]))) == 3
    assert studio.voice.calls == [vu.sent_text(LINES[:3])] * 2 + [vx.spoken(LINES[1]), vx.spoken(LINES[2])]
    assert held == [1, 0, 3, 2]                              # after each count: 2 reserved, then 4 more for two lines
    assert ledger_log(caplog) == [
        "voice requests: long-a (long_form) reserved 2", "voice requests: long-a (long_form) reserved 4 more (6 in all)",
        "voice requests: long-a (long_form) made 4, released 2"]
    assert spent(studio) == [("long-a", "long_form", False, 4)] and studio.days.doc()["holds"] == []


def test_what_the_unit_takes_left_over_counts_toward_the_fallback(studio, caplog):
    caplog.set_level(logging.INFO, logger="tfs.media.voice_requests")
    studio.voice.slur = {0: [1], 1: [1]}                     # chapter A: line 2 fails twice; chapter B passes at once
    assert len(long(studio, scenes(LINES[:6], ["A"] * 3 + ["B"] * 3))) == 6
    assert studio.voice.calls == [vu.sent_text(LINES[:3])] * 2 + [vu.sent_text(LINES[3:6]), vx.spoken(LINES[1])]
    assert ledger_log(caplog) == [
        "voice requests: long-a (long_form) reserved 4", "voice requests: long-a (long_form) reserved 1 more (5 in all)",
        "voice requests: long-a (long_form) made 4, released 1"]


def test_a_fallback_that_does_not_fit_waits_with_everything_else_cached(studio):
    used_before(studio, 80)                                  # 2 are left above the Short's 18: the unit's own takes
    studio.voice.slur = {0: [1], 1: [1]}
    writes = studio.days.writes
    with pytest.raises(tts.VoiceQuotaWait) as e:
        long(studio, scenes(LINES[:3]))
    assert str(e.value) == (
        "long-a (long_form) voiced 2 lines in this sitting (2 requests) and waits for 1 more: it needs 2 more voice "
        "requests in the worst case; 0 are left for it today (used 82 of 100, reserved 0, set aside for the Short 18); "
        "the day ends 2026-12-18T08:00:00+00:00")
    assert studio.voice.calls == [vu.sent_text(LINES[:3])] * 2 and voiced(studio) == ["001.json", "003.json"]
    assert spent(studio)[-1] == ("long-a", "long_form", False, 2) and studio.days.doc()["holds"] == []
    assert studio.days.writes == writes + 3                  # the reserve and two counts; the refused top-up wrote nothing
    studio.days.objects.clear()                              # the next quota day
    studio.voice.slur = {}
    assert len(long(studio, scenes(LINES[:3]))) == 3
    assert studio.voice.calls[2:] == [vx.spoken(LINES[1])]   # the line alone: a single-line request
    assert spent(studio) == [("long-a", "long_form", False, 1)]


def test_a_fallback_that_fits_in_part_voices_whole_lines_and_the_others_wait(studio):
    used_before(studio, 76)                                  # 6 are left: the unit's 2 takes and two lines' single takes
    studio.voice.slur = {0: [0, 1, 2], 1: [0, 1, 2]}         # all three lines fail both unit takes
    with pytest.raises(tts.VoiceQuotaWait) as e:
        long(studio, scenes(LINES[:3]))
    assert str(e.value) == (
        "long-a (long_form) voiced 2 lines in this sitting (4 requests) and waits for 1 more: it needs 6 more voice "
        "requests in the worst case; 4 are left for it today (used 78 of 100, reserved 0, set aside for the Short 18); "
        "the day ends 2026-12-18T08:00:00+00:00")
    assert studio.voice.calls == [vu.sent_text(LINES[:3])] * 2 + [vx.spoken(LINES[0]), vx.spoken(LINES[1])]
    assert voiced(studio) == ["001.json", "002.json"]
    assert spent(studio)[-1] == ("long-a", "long_form", False, 4) and studio.days.doc()["holds"] == []
    n = studio.led.summary(NOW)
    assert (n["used"], n["reserved"], n["left"]) == (80, 0, 2)           # the two it could not use are free again


def test_a_unit_whose_every_take_was_refused_is_remembered_and_never_tried_as_a_unit_again(studio):
    used_before(studio, 80)                                  # 2 are left: the unit's takes and nothing for a fallback
    studio.voice.gaps = {0: 0.10, 1: 0.10}                   # neither take has a silence to cut at
    sc = scenes(LINES[:5], ["A", "A", "A", "B", "B"])
    with pytest.raises(tts.VoiceQuotaWait, match="voiced 0 lines in this sitting .2 requests. and waits for 5 more"):
        long(studio, sc)
    assert studio.voice.calls == [vu.sent_text(LINES[:3])] * 2 and voiced(studio) == []
    memo = json.loads((studio.out / vu.MEMO).read_text(encoding="utf-8"))
    assert memo == {vu._key(LINES[:3]): {"takes": 2, "lines": [vu._key([t]) for t in LINES[:3]]}}
    assert (studio.out / vu.MEMO).read_bytes().count(b"\r") == 0
    assert vu.requests_needed(sc, studio.out) == 8           # three lines singly and the other chapter's unit
    studio.days.objects.clear()                              # the next quota day
    studio.voice.gaps = {}
    assert len(long(studio, sc)) == 5
    assert studio.voice.calls[2:] == [vu.sent_text(LINES[3:5])] + [vx.spoken(t) for t in LINES[:3]]
    assert spent(studio) == [("long-a", "long_form", False, 4)]
    assert json.loads((studio.out / vu.MEMO).read_text(encoding="utf-8")) == memo


def test_a_memo_that_cannot_be_written_does_not_stop_the_single_line_fallback(studio, monkeypatch, caplog):
    studio.voice.gaps = {0: 0.10, 1: 0.10}
    real = open

    def no_memo(path, *a, **k):
        if str(path).endswith(vu.MEMO) and a and "w" in a[0]:
            raise PermissionError("read-only folder")
        return real(path, *a, **k)
    monkeypatch.setattr("builtins.open", no_memo)
    assert len(long(studio, scenes(LINES[:3]))) == 3
    assert studio.voice.calls == [vu.sent_text(LINES[:3])] * 2 + [vx.spoken(t) for t in LINES[:3]]
    assert not (studio.out / vu.MEMO).exists()
    assert [r.getMessage() for r in caplog.records if "noted" in r.getMessage()] == [
        "the refused unit could not be noted in units_refused.json (PermissionError); a later sitting may try it again"]


def test_a_remembered_unit_also_keeps_its_lines_apart_when_some_are_already_voiced(studio):
    studio.voice.gaps = {0: 0.10, 1: 0.10}
    assert len(long(studio, scenes(LINES[:3]))) == 3         # refused twice, then voiced singly
    (studio.out / "002.json").unlink()
    (studio.out / "003.json").unlink()                       # the review sends two neighbours back
    studio.voice.calls.clear()
    long(studio, scenes(LINES[:3]))
    assert studio.voice.calls == [vx.spoken(LINES[1]), vx.spoken(LINES[2])]          # not a unit of two


def test_a_unit_that_cut_but_failed_its_lines_is_not_remembered_and_a_bad_memo_is_ignored(studio):
    studio.voice.slur = {0: [1], 1: [1]}
    long(studio, scenes(LINES[:3]))
    assert not (studio.out / vu.MEMO).exists()
    for bad in ("not json", "[1, 2]", '{"x": 5}', '{"x": {"lines": null}}', '{"x": {"lines": [{"a": 1}]}}',
                '{"x": {"lines": {"a": 1}}}', '{"x": {"lines": [1]}}', '{"x": {"lines": ["a"]}, "y": []}', "null"):
        (studio.out / vu.MEMO).write_text(bad, encoding="utf-8")
        later = [SimpleNamespace(id=i, text=t, chapter="B") for i, t in zip((4, 5, 6), LINES[3:6])]
        assert vu.requests_needed(later, studio.out) == 2    # still one unit


def test_a_refused_fallback_never_takes_the_takes_of_a_line_that_is_alone(studio):
    used_before(studio, 78)                                  # 4 are left: the unit's 2 and the lone line's 2
    studio.voice.slur = {0: [1], 1: [1]}
    with pytest.raises(tts.VoiceQuotaWait, match="voiced 3 lines in this sitting .3 requests. and waits for 1 more"):
        long(studio, scenes(LINES[:4], ["A", "A", "A", "B"]))
    assert studio.voice.calls == [vu.sent_text(LINES[:3])] * 2 + [vx.spoken(LINES[3])]
    assert voiced(studio) == ["001.json", "003.json", "004.json"]
    assert spent(studio)[-1] == ("long-a", "long_form", False, 3) and studio.days.doc()["holds"] == []


def test_a_sitting_is_whole_units_and_the_job_then_waits_with_its_clips(studio):
    used_before(studio, 79)                                  # 3 are left above the Short's 18
    sc = scenes(LINES[:6], ["A"] * 3 + ["B"] * 3)            # two units, 2 takes each
    with pytest.raises(tts.VoiceQuotaWait) as e:
        long(studio, sc)
    assert isinstance(e.value, tts.VoiceRateLimited)         # the same waiting state as any waiting voice
    assert str(e.value).startswith("long-a (long_form) voiced 3 lines in this sitting (1 requests) and waits for 3 "
                                   "more: it needs 4 voice requests in the worst case; 3 are left")
    assert studio.voice.calls == [vu.sent_text(LINES[:3])]
    assert voiced(studio) == ["001.json", "002.json", "003.json"]
    assert spent(studio)[-1] == ("long-a", "long_form", False, 1) and studio.days.doc()["holds"] == []
    assert len(long(studio, sc)) == 6                        # the next run: 2 needed, 2 left
    assert studio.voice.calls == [vu.sent_text(LINES[:3]), vu.sent_text(LINES[3:6])]


@pytest.mark.parametrize("used", [81, 82])
def test_a_sitting_too_small_for_one_unit_makes_no_request_and_writes_nothing(used, studio):
    used_before(studio, used)                                # 1 or 0 are left: a unit needs its 2 takes
    before = (studio.days.writes, dict(studio.days.objects))
    with pytest.raises(tts.VoiceQuotaWait) as e:
        long(studio, scenes(LINES[:6], ["A"] * 3 + ["B"] * 3))
    assert str(e.value).startswith(f"long-a (long_form) waits for the voice: needs 4 voice requests in the worst case; "
                                   f"{100 - 18 - used} are left for it today")
    assert studio.voice.calls == [] and not studio.out.exists() or list(studio.out.iterdir()) == []
    assert (studio.days.writes, studio.days.objects) == before           # not one write to the ledger
    n = studio.led.summary(NOW)
    assert (n["used"], n["reserved"], n["set_aside"], n["left"]) == (used, 0, 18, 100 - 18 - used)


def test_a_sample_of_a_long_form_uses_units_and_is_counted_as_a_sample(studio):
    long(studio, scenes(LINES[:3]), item="sample-long", sample=True)
    assert len(studio.voice.calls) == 1 and spent(studio) == [("sample-long", "long_form", True, 1)]


def test_a_refusal_in_the_middle_keeps_the_lines_that_already_passed(studio):
    studio.voice.slur = {0: [1]}
    studio.voice.error_at = 1
    studio.voice.error = RuntimeError("Gemini TTS HTTP 429: limit per day")
    studio.voice.error.daily_quota = True
    studio.voice.error.http_status = 429
    with pytest.raises(tts.VoiceRateLimited) as e:
        long(studio, scenes(LINES[:3]))
    assert not isinstance(e.value, tts.VoiceQuotaWait)
    assert voiced(studio) == ["001.json", "003.json"]
    doc = studio.days.doc()
    assert spent(studio) == [("long-a", "long_form", False, 2)] and doc["holds"] == []
    assert doc["exhausted"] == {"item": "long-a", "at": "2026-12-17T09:00:00+00:00"}


def test_a_request_turned_away_for_the_minute_is_taken_back_off_a_units_count(studio):
    studio.voice.error_at = 0
    studio.voice.error = RuntimeError("Gemini TTS HTTP 429: slow down")
    studio.voice.error.daily_quota = False
    studio.voice.error.http_status = 429
    with pytest.raises(tts.VoiceRateLimited):
        long(studio, scenes(LINES[:3]))
    doc = studio.days.doc()
    assert spent(studio) == [("long-a", "long_form", False, 0)] and doc["holds"] == [] and doc["exhausted"] is None


# ---------------------------------------------------------------- the cache
def test_a_later_revoice_of_one_line_is_a_single_request_and_leaves_its_neighbours(studio):
    long(studio, scenes(LINES[:5]))
    before = {p.name: p.read_bytes() for p in studio.out.iterdir()}
    (studio.out / "003.json").unlink()                       # the review sends line 3 back
    clips = long(studio, scenes(LINES[:5]))
    assert studio.voice.calls == [vu.sent_text(LINES[:5]), vx.spoken(LINES[2])]
    after = {p.name: p.read_bytes() for p in studio.out.iterdir()}
    assert {k: v for k, v in after.items() if not k.startswith("003")} == {
        k: v for k, v in before.items() if not k.startswith("003")}
    assert len(clips) == 5 and spent(studio) == [("long-a", "long_form", False, 2)]


def test_a_voiced_piece_makes_no_request_and_returns_the_same_clips(studio):
    first = long(studio, scenes(LINES[:5]))
    again = long(studio, scenes(LINES[:5]))
    assert len(studio.voice.calls) == 1 and [(c.path, c.duration, c.words) for c in again] == [
        (c.path, c.duration, c.words) for c in first]


def test_a_silent_line_or_a_cached_line_ends_a_unit(studio):
    lines = LINES[:2] + ["[pause]"] + LINES[3:6]
    clips = long(studio, scenes(lines))
    assert studio.voice.calls == [vu.sent_text(LINES[:2]), vu.sent_text(LINES[3:6])]
    assert len(clips) == 6 and clips[2].words == [] and meta(studio, 3) == {"words": [], "duration": clips[2].duration,
                                                                             "provider": "gemini"}


def test_a_chapter_is_never_crossed(studio):
    ch = ["Cold open", "Cold open", "Chapter 1", "Chapter 1", "Chapter 1", "Chapter 2", "Chapter 2", "Chapter 3"]
    clips = long(studio, scenes(LINES, ch))
    assert studio.voice.calls == [vu.sent_text(LINES[:2]), vu.sent_text(LINES[2:5]), vu.sent_text(LINES[5:7]),
                                  vx.spoken(LINES[7])]       # the last chapter has one line: the single-line path
    assert len(clips) == 8 and spent(studio) == [("long-a", "long_form", False, 4)]


def test_the_limits_split_a_long_chapter(studio):
    studio.cfg["units"]["max_lines"] = 3
    long(studio, scenes(LINES))
    assert studio.voice.calls == [vu.sent_text(LINES[:3]), vu.sent_text(LINES[3:6]), vu.sent_text(LINES[6:8])]
    studio.cfg["units"]["max_chars"] = len(vu.sent_text(LINES[:2]))
    studio.voice.calls.clear()
    tts.synthesize(scenes(LINES[:4]), studio.out.parent / "b", item="long-b", kind="long_form")
    assert all(len(c) <= len(vu.sent_text(LINES[:2])) for c in studio.voice.calls)
    assert studio.voice.calls[0] == vu.sent_text(LINES[:2])
