"""Offline tests for merged voice units: synthetic audio with real silences and made-up word times.
No voice request, no speech model, no encoder, no bucket."""
import io
import json
import logging
import wave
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
UNITS = {"long_form": True, "max_lines": 5, "max_chars": 700, "min_gap_s": 0.15, "window_s": 0.3}
NOW = datetime(2026, 12, 17, 9, tzinfo=timezone.utc)
LINES = ["Una ang lumang tulay sa ilog.", "Pangalawa ang bagong daan sa bundok.",
         "Pangatlo ang malaking palengke sa bayan.", "Sumunod ang maliit na paaralan sa nayon.",
         "Panghuli ang tahimik na plasa sa gitna.", "Dito nagtatapos ang unang bahagi ng kuwento.",
         "Mahaba pa ang lakad papunta sa dulo.", "Marami pang tanong ang walang sagot ngayon."]
KEYS = {"words", "duration", "provider", "model", "voice", "take", "letter_match", "heard"}


def tone(secs):
    n = int(round(secs * SR))
    y = 0.3 * np.sin(2 * np.pi * 220 * np.arange(n) / SR)
    fade = int(0.005 * SR)
    y[:fade] *= np.linspace(0, 1, fade)
    y[-fade:] *= np.linspace(1, 0, fade)
    return y.astype(np.float32)


def build(lines, gap=GAP):
    """(audio, [(word, start, end)], [(silence start, silence end)] between the lines). A word is a tone burst."""
    parts, words, silences, t = [], [], [], 0.0
    for n, line in enumerate(lines):
        if n:
            parts.append(np.zeros(int(round(gap * SR)), np.float32))
            silences.append((t, t + gap))
            t += gap
        for k, w in enumerate(line):
            if k:
                parts.append(np.zeros(int(round(INNER * SR)), np.float32))
                t += INNER
            parts.append(tone(WORD))
            words.append((w, round(t, 4), round(t + WORD, 4)))
            t += WORD
    return np.concatenate(parts), words, silences


def wav_bytes(y):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(y, -1, 1) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


class Voice:
    """Stands in for the voice and for the listener. Each request becomes tone bursts, one a word, with `gap`
    seconds of silence where the sent text has a blank line. `garble[n]` names the lines of request n that are
    heard wrong; `half[n]` those heard half wrong; `gaps[n]` another silence length for request n."""

    def __init__(self):
        self.calls, self.audio, self.silences = [], [], []
        self.garble, self.half, self.gaps = {}, {}, {}
        self.error_at, self.error, self.heard = None, None, []

    def call(self, text):
        n = len(self.calls)
        if self.error_at == n:
            raise self.error
        self.calls.append(text)
        lines = [line.split() for line in text.split(vu.JOIN)]
        y, words, silences = build(lines, self.gaps.get(n, GAP))
        heard, k = [], 0
        for i, line in enumerate(lines):
            for j, _ in enumerate(line):
                w, s, e = words[k]
                if i in self.garble.get(n, ()) or (i in self.half.get(n, ()) and j % 2 == 0):
                    w = "blah"
                heard.append((w, s, e))
                k += 1
        self.heard = heard
        self.audio.append(y)
        self.silences.append(silences)
        return wav_bytes(y)

    def transcribe(self, path):
        return " ".join(w for w, _, _ in self.heard), list(self.heard)


class Days:
    """The day's ledger objects, kept in memory with conditional writes."""

    def __init__(self):
        self.objects = {}

    def __call__(self, day):
        objects = self.objects

        class Object:
            def read(self):
                got = objects.get(day)
                return (None, None) if got is None else (got[0], str(got[1]))

            def write(self, body, version):
                got = objects.get(day)
                assert version == (None if got is None else str(got[1]))
                objects[day] = (body, (got[1] if got else 0) + 1)
        return Object()

    def doc(self):
        return json.loads(self.objects["2026-12-17"][0])


@pytest.fixture
def studio(tmp_path, monkeypatch):
    voice, days = Voice(), Days()
    led = vr.Ledger(QUOTA, days)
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
    return SimpleNamespace(voice=voice, days=days, led=led, cfg=cfg, out=tmp_path / "audio")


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


# ---------------------------------------------------------------- the switch and the config
def test_the_switch_is_off_in_the_real_config_and_never_on_for_a_short(monkeypatch):
    units = channel()["tts"]["gemini"]["units"]
    assert units == {"long_form": False, "max_lines": 5, "max_chars": 700, "min_gap_s": 0.15, "window_s": 0.3}
    monkeypatch.setattr(tts_gemini, "_cfg", lambda: {"units": units})
    assert (vu.on("long_form"), vu.on("vertical"), vu.on(None)) == (False, False, False)
    monkeypatch.setattr(tts_gemini, "_cfg", lambda: {"units": {**units, "long_form": True}})
    assert (vu.on("long_form"), vu.on("vertical"), vu.on("carousel"), vu.on(None)) == (True, False, False, False)
    for odd in ({}, {"units": None}, {"units": {"long_form": "true"}}, {"units": {"long_form": 1}}, {"units": {"vertical": True}}):
        monkeypatch.setattr(tts_gemini, "_cfg", lambda odd=odd: odd)
        assert vu.on("long_form") is False


@pytest.mark.parametrize("name, value", [("max_lines", 1), ("max_lines", None), ("max_lines", 2.5), ("max_chars", 0),
                                         ("max_chars", "700"), ("min_gap_s", 0), ("min_gap_s", True),
                                         ("window_s", -1), ("window_s", None)])
def test_a_wrong_unit_setting_stops_the_unit_path(name, value, studio):
    studio.cfg["units"][name] = value
    with pytest.raises(vu.UnitConfigError, match=name):
        long(studio, scenes(LINES[:3]))
    assert studio.voice.calls == [] and studio.days.objects == {}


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
    texts = ["Isang linya ito."] * 12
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
    assert vu.sent_text(lines) == (vx.spoken(lines[0]) + "\n\n" + vx.spoken(lines[1]) + ".\n\n" + vx.spoken(lines[2]))
    assert "1987" not in vu.sent_text(lines) and "25%" not in vu.sent_text(lines)
    assert vu.sent_line('Sabi niya, "Tapos na."') == vx.spoken('Sabi niya, "Tapos na."')   # an end mark inside quotes counts
    assert vu.sent_text(lines[:1]) == vx.spoken(lines[0])


def test_the_worst_case_counts_the_unit_takes_and_the_single_line_fallback(studio):
    assert [vu.cost(u, 2) for u in ([1], [1, 2], [1, 2, 3, 4, 5])] == [2, 6, 12]
    sc = scenes(LINES[:6], ["A"] * 3 + ["B"] * 3)
    assert vu.requests_needed(sc, studio.out) == 16          # two units of three lines: 2 x (1 + 3) each
    studio.out.mkdir()
    (studio.out / "002.json").write_text("{}", encoding="utf-8")
    assert vu.requests_needed(sc, studio.out) == 12          # lines 1 and 3 alone (2 + 2), then the unit of three (8)
    assert vu.requests_needed(sc + [SimpleNamespace(id=7, text="[pause]", chapter="B")], studio.out) == 12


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
    _, words, silences = build([vu.sent_line(t).split() for t in LINES[:3]])
    starts = [0.0] + [(a + b) / 2 for a, b in silences]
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
    assert [round(c.duration, 3) for c in clips] == [round(len(build([vx.spoken(t).split()])[0]) / SR, 3)
                                                     for t in LINES[:3]]
    assert spent(studio) == [("long-a", "long_form", False, 5)]
    refused = [r.getMessage() for r in caplog.records if "refused" in r.getMessage()]
    assert refused == [
        "unit 001-003: take 0 refused, no silence of 0.15 s between lines 1 and 2 (whole unit letter match 1.000)",
        "unit 001-003: take 1 refused, no silence of 0.15 s between lines 1 and 2 (whole unit letter match 1.000)"]


def test_a_silence_just_long_enough_is_used(studio):
    studio.voice.gaps = {0: 0.17}
    long(studio, scenes(LINES[:3]))
    assert len(studio.voice.calls) == 1


# ---------------------------------------------------------------- the bar and the redo
def test_every_line_must_pass_the_single_line_bar_on_its_own_span(studio):
    studio.voice.garble = {0: [1]}                           # line 2 of 5 is heard wrong: the whole unit still scores high
    long(studio, scenes(LINES[:5]))
    assert studio.voice.calls == [vu.sent_text(LINES[:5])] * 2           # a failed line costs a retake of its unit
    assert [meta(studio, i)["take"] for i in (1, 2, 3, 4, 5)] == [0, 1, 0, 0, 0]
    assert all(meta(studio, i)["letter_match"] == 1.0 for i in (1, 2, 3, 4, 5))
    assert spent(studio) == [("long-a", "long_form", False, 2)]


def test_the_bar_of_a_line_is_the_bar_of_a_single_line(studio, tmp_path):
    studio.voice.half = {0: [1]}                             # every other word of line 2 is wrong
    data = studio.voice.call(vu.sent_text(LINES[:3]))
    pick = vx.score_take(" ".join(LINES[:3]), data, tmp_path, "t")
    pieces, why = vu.split_take(LINES[:3], pick, 0.85, 0.15, 0.3)
    assert why == "" and [p["ok"] for p in pieces] == [True, False, True]
    assert pick["match"] < 0.85 or pieces[1]["match"] < pick["match"]    # the whole unit hides what the line shows
    for text, p in zip(LINES[:3], pieces):
        assert p["match"] == vx.letter_match(text, p["heard"])           # the same measure a single line gets
        assert p["ok"] is (p["match"] >= 0.85 and not vx.heard_problem(text, p["heard"]))
    low, _ = vu.split_take(LINES[:3], pick, 0.10, 0.15, 0.3)
    assert [p["ok"] for p in low] == [True, True, True]      # only the threshold decides, the one the config gives


def test_a_heard_rule_fails_a_line_as_it_fails_a_single_line(studio, tmp_path, monkeypatch):
    monkeypatch.setattr(vx, "heard_problem", lambda text, heard: "a rule" if text == LINES[2] else "")
    data = studio.voice.call(vu.sent_text(LINES[:3]))
    pieces, _ = vu.split_take(LINES[:3], vx.score_take(" ".join(LINES[:3]), data, tmp_path, "t"), 0.85, 0.15, 0.3)
    assert [(p["ok"], p["rule"]) for p in pieces] == [(True, ""), (True, ""), (False, "a rule")]


def test_a_line_that_fails_every_unit_take_is_voiced_singly_with_the_same_voice(studio, monkeypatch, caplog):
    other = []
    monkeypatch.setattr(vx, "synthesize", lambda *a, **k: other.append("voxcpm") or [])
    studio.voice.garble = {0: [1, 3], 1: [1]}                # line 4 passes on the retake, line 2 never does
    clips = long(studio, scenes(LINES[:5]))
    assert studio.voice.calls == [vu.sent_text(LINES[:5])] * 2 + [vx.spoken(LINES[1])]
    assert len(clips) == 5 and other == []
    assert [meta(studio, i)["take"] for i in (1, 2, 3, 4, 5)] == [0, 0, 0, 1, 0]
    assert round(clips[1].duration, 3) == round(len(build([vx.spoken(LINES[1]).split()])[0]) / SR, 3)    # its own take
    assert spent(studio) == [("long-a", "long_form", False, 3)]
    assert "unit 001-005: lines 2 passed in no unit take; they are voiced singly" in [
        r.getMessage() for r in caplog.records]


def test_the_single_line_fallback_keeps_its_own_takes_and_floor(studio):
    studio.voice.garble = {0: [1], 1: [1], 2: [0], 3: [0]}   # line 2 fails both unit takes and both single takes
    with pytest.raises(tts_gemini.NarrationQualityError, match="scene 2"):
        long(studio, scenes(LINES[:3]))
    assert len(studio.voice.calls) == 4                      # 2 unit takes + 2 single takes: inside the 8 reserved
    assert spent(studio) == [("long-a", "long_form", False, 4)] and studio.days.doc()["holds"] == []
    assert sorted(p.name for p in studio.out.glob("*.json")) == ["001.json", "003.json"]       # the good lines are kept


# ---------------------------------------------------------------- the ledger
def test_the_reserve_is_the_true_worst_case_and_the_rest_is_released(studio, caplog):
    caplog.set_level(logging.INFO, logger="tfs.media.voice_requests")
    clips = long(studio, scenes(LINES[:6], ["A"] * 3 + ["B"] * 3))
    assert len(clips) == 6 and len(studio.voice.calls) == 2  # one request a chapter
    assert studio.voice.calls == [vu.sent_text(LINES[:3]), vu.sent_text(LINES[3:6])]
    logged = [r.getMessage() for r in caplog.records]
    assert logged[0].startswith("voice requests: long-a (long_form) reserved 16. ")
    assert logged[-1].startswith("voice requests: long-a (long_form) made 2, released 14. ")
    assert spent(studio) == [("long-a", "long_form", False, 2)] and studio.days.doc()["holds"] == []


def test_a_sitting_is_whole_units_and_the_job_then_waits_with_its_clips(studio):
    studio.led.reserve(vr.Who("sample-x", "vertical", True), 72, NOW)
    studio.led.settle(vr.Who("sample-x", "vertical", True), 72, NOW)     # 10 are left above the Short's 18
    sc = scenes(LINES[:6], ["A"] * 3 + ["B"] * 3)                        # two units, 8 each in the worst case
    with pytest.raises(tts.VoiceQuotaWait) as e:
        long(studio, sc)
    assert isinstance(e.value, tts.VoiceRateLimited)         # the same waiting state as any waiting voice
    assert str(e.value).startswith("long-a (long_form) voiced 3 lines in 1 units in this sitting (1 requests) and "
                                   "waits for the rest: it needs 16 voice requests in the worst case; 10 are left")
    assert studio.voice.calls == [vu.sent_text(LINES[:3])]
    assert sorted(p.name for p in studio.out.glob("*.json")) == ["001.json", "002.json", "003.json"]
    assert spent(studio)[-1] == ("long-a", "long_form", False, 1) and studio.days.doc()["holds"] == []
    assert len(long(studio, sc)) == 6                        # the next run: 8 needed, 9 left
    assert studio.voice.calls == [vu.sent_text(LINES[:3]), vu.sent_text(LINES[3:6])]


def test_a_sitting_too_small_for_one_unit_makes_no_request(studio):
    studio.led.reserve(vr.Who("sample-x", "vertical", True), 77, NOW)
    studio.led.settle(vr.Who("sample-x", "vertical", True), 77, NOW)     # 5 are left: a unit of three needs 8
    with pytest.raises(tts.VoiceQuotaWait, match="voiced 0 lines in 0 units"):
        long(studio, scenes(LINES[:3]))
    assert studio.voice.calls == [] and list(studio.out.glob("*.mp3")) == []
    n = studio.led.summary(NOW)
    assert (n["used"], n["reserved"], n["set_aside"], n["left"]) == (77, 0, 18, 5)


def test_a_sample_of_a_long_form_uses_units_and_is_counted_as_a_sample(studio):
    long(studio, scenes(LINES[:3]), item="sample-long", sample=True)
    assert len(studio.voice.calls) == 1 and spent(studio) == [("sample-long", "long_form", True, 1)]


def test_a_refusal_in_the_middle_keeps_the_lines_that_already_passed(studio):
    studio.voice.garble = {0: [1]}
    studio.voice.error_at = 1
    studio.voice.error = RuntimeError("Gemini TTS HTTP 429: limit per day")
    studio.voice.error.daily_quota = True
    with pytest.raises(tts.VoiceRateLimited) as e:
        long(studio, scenes(LINES[:3]))
    assert not isinstance(e.value, tts.VoiceQuotaWait)
    assert sorted(p.name for p in studio.out.glob("*.json")) == ["001.json", "003.json"]
    doc = studio.days.doc()
    assert spent(studio) == [("long-a", "long_form", False, 2)] and doc["holds"] == []
    assert doc["exhausted"] == {"item": "long-a", "at": "2026-12-17T09:00:00+00:00"}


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
