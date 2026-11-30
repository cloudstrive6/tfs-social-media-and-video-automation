"""Offline tests for the VoxCPM2 narrator provider: Modal, Whisper and ffmpeg are all mocked."""
import io
import json
import wave

import numpy as np
import pytest

from tfs.media import tts_voxcpm as vx


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TFS_DATA_DIR", str(tmp_path))
    yield tmp_path


def wav_bytes(secs=1.0, sr=48000, lead=0.3, tail=0.4, marker=0.5):
    """Silence, a tone, silence. The tone's amplitude doubles as a marker the fake Whisper reads."""
    y = np.zeros(int((lead + secs + tail) * sr), np.float32)
    t = np.arange(int(secs * sr)) / sr
    y[int(lead * sr): int(lead * sr) + len(t)] = marker * np.sin(2 * np.pi * 220 * t)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((y * 32767).astype("<i2").tobytes())
    return buf.getvalue()


# ---------------------------------------------------------------- numbers and scoring
def test_spoken_numbers():
    assert vx.spoken("ng 1987 Constitution") == "ng nineteen eighty-seven Constitution"
    assert vx.spoken("January 20, 2001") == "January twenty, two thousand one"
    assert vx.spoken("October 14, 2023") == "October fourteen, twenty twenty-three"
    assert vx.spoken("Noong 2000 hanggang 2020") == "Noong two thousand hanggang twenty twenty"
    assert vx.spoken("65 sa 120 na seats") == "sixty-five sa one hundred twenty na seats"
    assert vx.spoken("1,500 tao, 3.5% at ₱5 billion") == "one thousand five hundred tao, three point five percent at five billion pesos"
    assert vx.spoken("ang 21st century at 1905") == "ang twenty-first century at nineteen oh five"
    assert vx.cardinal(1_000_001) == "one million one"


def test_letter_match_digits_equal_words():
    script = "Nasa Article Seven, Section Four ng 1987 Constitution iyan."
    heard = "Nasa Article 7, Section 4 ng nineteen eighty seven Constitution iyan"
    assert vx.letter_match(script, heard) == pytest.approx(1.0)
    assert vx.letter_match("Anim na taon.", "Anim na taon") == pytest.approx(1.0)
    assert vx.letter_match("Anim na taon, isang termino lang.", "pitong taon") < 0.85
    assert vx.letter_match("Pilipinas", "Pílipinas") == pytest.approx(1.0)       # accents dropped


def test_trim_keeps_pilot_padding():
    y, sr = vx.read_wav(wav_bytes(secs=1.0, lead=0.5, tail=0.6))
    seg = vx.trim(y, sr)
    assert 1.1 <= len(seg) / sr <= 1.3            # 1.0 s tone + 0.05 s before + 0.12 s after (+ frame slack)
    assert len(vx.trim(np.zeros(4800, np.float32), sr)) == 0


def _voice(secs, sr=48000, f0=120.0):
    """A buzzy harmonic tone: periodic like a voiced vowel."""
    t = np.arange(int(secs * sr)) / sr
    return 0.4 * sum(np.sin(2 * np.pi * f0 * k * t) / k for k in range(1, 8)).astype(np.float32)


def _breath(secs, sr=48000, seed=0):
    """Low, unvoiced noise bursts like the VoxCPM2 onset artifact (no harmonics, nothing above 4 kHz)."""
    n = np.random.default_rng(seed).standard_normal(int(secs * sr))
    y = np.convolve(n, np.ones(24) / 24, "same")
    gate = (np.sin(2 * np.pi * 6 * np.arange(len(y)) / sr) > -0.3)
    return (0.25 * y / np.abs(y).max() * gate).astype(np.float32)


def _hiss(secs, sr=48000, seed=1):
    """An /s/: noise above 4 kHz."""
    n = np.random.default_rng(seed).standard_normal(int(secs * sr))
    return (0.2 * (n - np.convolve(n, np.ones(6) / 6, "same"))).astype(np.float32)


def test_clean_take_is_left_alone():
    sr = 48000
    y = np.concatenate([_hiss(0.1), _voice(1.0), np.zeros(int(0.1 * sr), np.float32)])
    out, head, tail = vx.clean_edges(y, sr)
    assert (head, tail) == (0.0, 0.0) and len(out) == len(y)


def test_breathy_onset_is_cut_and_the_word_kept():
    sr = 48000
    y = np.concatenate([_breath(0.7), _hiss(0.1), _voice(1.0)])      # like line 1 of the national budget dry run
    noise = vx.edge_noise(y, sr)
    assert noise and noise[0] > vx.EDGE_HEAD
    out, head, tail = vx.clean_edges(y, sr)
    assert 0.5 <= head <= 0.7 and tail == 0.0
    left = vx.edge_noise(out, sr)
    assert left[0] <= vx.EDGE_HEAD                                     # nothing left to cut
    assert len(out) / sr >= 1.1 - 0.02                                 # the /s/ and the whole vowel stay


def test_garbled_tail_is_cut():
    sr = 48000
    y = np.concatenate([_voice(1.0), _breath(1.3, seed=3)])
    out, head, tail = vx.clean_edges(y, sr)
    assert head == 0.0 and 0.8 <= tail <= 1.3
    assert len(out) / sr >= 1.0


def test_score_take_hears_the_cleaned_take(tmp_path, monkeypatch):
    sr = 48000
    y = np.concatenate([np.zeros(int(0.2 * sr), np.float32), _breath(0.7), _voice(1.0)])
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((y * 32767).astype("<i2").tobytes())
    heard_len = {}

    def transcribe(path):
        a, s = vx.read_wav(path.read_bytes())
        heard_len["secs"] = len(a) / s
        return "Sino", [("Sino", 0.05, 0.6)]

    monkeypatch.setattr(vx, "_transcribe", transcribe)
    r = vx.score_take("Sino", buf.getvalue(), tmp_path, "001_r0_t0")
    a, s = vx.read_wav(r["path"].read_bytes())                    # the file Whisper scored is the cut one
    assert r["edge_cut"][0] >= 0.5 and len(a) / s == pytest.approx(r["dur"]) and r["dur"] < 1.35


def test_silent_or_tiny_take_is_left_alone():
    sr = 48000
    for y in (np.zeros(0, np.float32), np.zeros(100, np.float32), vx.trim(np.zeros(sr, np.float32), sr)):
        out, head, tail = vx.clean_edges(y, sr)
        assert (head, tail) == (0.0, 0.0) and len(out) == len(y)


def test_cut_that_loses_a_quiet_word_is_undone(tmp_path, monkeypatch):
    sr = 48000
    y = np.concatenate([0.1 * _voice(0.5, f0=200.0), np.zeros(int(0.05 * sr), np.float32), _voice(1.5)])
    assert vx.clean_edges(y, sr)[1] > 0                              # the level test alone would cut "ang"
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((y * 32767).astype("<i2").tobytes())

    def transcribe(path):
        a, s = vx.read_wav(path.read_bytes())
        if len(a) / s > 1.9:
            return "ang presyo", [("ang", 0.05, 0.5), ("presyo", 0.6, 2.0)]
        return "presyo", [("presyo", 0.1, 1.5)]

    monkeypatch.setattr(vx, "_transcribe", transcribe)
    r = vx.score_take("ang presyo", buf.getvalue(), tmp_path, "001_r0_t0")
    assert r["edge_cut"] == [0.0, 0.0] and r["heard"] == "ang presyo" and r["dur"] > 1.9
    a, s = vx.read_wav(r["path"].read_bytes())
    assert len(a) / s == pytest.approx(r["dur"])


# ---------------------------------------------------------------- word times
def test_map_words_keeps_script_spelling():
    script = "Noong 2001, na-impeach si Estrada."
    heard = [("Noong", 0.0, 0.3), ("2001,", 0.3, 1.1), ("na", 1.1, 1.3), ("impeach", 1.3, 1.7),
             ("si", 1.7, 1.8), ("Estrada.", 1.8, 2.3)]
    words = vx.map_words(script, heard, 2.5)
    assert [w for w, _, _ in words] == script.split()
    assert words[1] == ("2001,", 0.3, 1.1)
    assert words[2] == ("na-impeach", 1.1, 1.7)   # two heard words joined onto one script word
    assert words[-1] == ("Estrada.", 1.8, 2.3)


def test_map_words_interpolates_missed_and_reads_spelled_numbers():
    script = "Sa 1987 Constitution, Section Four."
    heard = [("Sa", 0.0, 0.2), ("nineteen", 0.2, 0.5), ("eighty-seven", 0.5, 0.9), ("Section", 1.6, 1.9),
             ("4.", 1.9, 2.1)]
    words = vx.map_words(script, heard, 2.4)
    assert words[1] == ("1987", 0.2, 0.9)
    w, s, e = words[2]                            # "Constitution," was not heard: placed in the gap
    assert w == "Constitution," and 0.9 <= s < e <= 1.6
    assert words[4] == ("Four.", 1.9, 2.1)
    assert all(a <= b for _, a, b in words)


# ---------------------------------------------------------------- the provider end to end (mocked)
class FakeFunction:
    def __init__(self, plan):
        self.plan, self.calls = plan, []

    def _one(self, lines, seed, takes):
        self.calls.append((list(lines), seed, takes))
        return [[wav_bytes(marker=self.plan(line, seed, k)) for k in range(takes)] for line in lines]

    def remote(self, lines, seed=19, takes=2):
        return self._one(lines, seed, takes)

    def map(self, chunks, kwargs):
        for c in chunks:
            yield self._one(c, kwargs["seed"], kwargs["takes"])


def install(monkeypatch, plan, heard_for):
    """plan(line, seed, take) -> marker amplitude; heard_for(marker, line) -> what Whisper 'hears'."""
    fn = FakeFunction(plan)
    sent = {}

    def transcribe(path):
        y, _ = vx.read_wav(path.read_bytes())
        marker = round(float(np.abs(y).max()), 2)
        text = heard_for(marker, sent[path.name.split("_")[0]])
        n = len(text.split()) or 1
        return text, [(w, k * 0.2, k * 0.2 + 0.18) for k, w in enumerate(text.split())][:n]

    real_score = vx.score_take

    def score(text, data, tmp, tag):
        sent[tag.split("_")[0]] = text
        return real_score(text, data, tmp, tag)

    def encode(wav, mp3):
        mp3.write_bytes(wav.read_bytes())
        y, sr = vx.read_wav(wav.read_bytes())
        return len(y) / sr

    monkeypatch.setattr(vx, "_function", lambda: fn)
    monkeypatch.setattr(vx, "_transcribe", transcribe)
    monkeypatch.setattr(vx, "score_take", score)
    monkeypatch.setattr(vx, "_encode", encode)
    return fn


def test_picks_best_take_and_caches(tmp_path, monkeypatch):
    texts = ["Anim na taon ang termino.", "Nasa 1987 Constitution iyan."]
    fn = install(monkeypatch, plan=lambda line, seed, k: 0.3 if k == 0 else 0.6,
                 heard_for=lambda m, line: line if m == 0.6 else "Anim na taon ang terminong ito")
    clips = vx.synthesize_scenes(texts, tmp_path / "audio", ids=[1, 2])
    assert fn.calls == [(["Anim na taon ang termino.", "Nasa nineteen eighty-seven Constitution iyan."], 19, 2)]
    meta = json.loads((tmp_path / "audio" / "002.json").read_text(encoding="utf-8"))
    assert meta["take"] == 1 and meta["letter_match"] == 1.0
    assert [w for w, _, _ in clips[1].words] == ["Nasa", "1987", "Constitution", "iyan."]
    assert clips[0].path.name == "001.mp3" and 1.1 <= clips[0].duration <= 1.3
    vx.synthesize_scenes(texts, tmp_path / "audio", ids=[1, 2])
    assert len(fn.calls) == 1                     # second run is served from the cache


def test_retry_then_fail_below_threshold(tmp_path, monkeypatch):
    fn = install(monkeypatch, plan=lambda line, seed, k: 0.5, heard_for=lambda m, line: "walang kinalaman")
    with pytest.raises(vx.NarrationQualityError, match="scene 7 best"):
        vx.synthesize_scenes(["Isang impeachment lang kada taon."], tmp_path / "audio", ids=[7])
    assert [c[1] for c in fn.calls] == [19, 19 + vx.RETRY_SEED_STEP]
    assert not (tmp_path / "audio" / "007.json").exists()


def test_borderline_line_is_kept_and_flagged(tmp_path, monkeypatch):
    # long-form dry run 2026-11-24: one borderline line stopped a 73-scene episode; now kept and flagged
    line = "Isang impeachment lang kada taon laban sa iisang opisyal."
    install(monkeypatch, plan=lambda l, seed, k: 0.5, heard_for=lambda m, l: "Isang impeachment lang kada taon laban sa")
    clips = vx.synthesize_scenes([line], tmp_path / "audio", ids=[7])
    meta = json.loads((tmp_path / "audio" / "007.json").read_text(encoding="utf-8"))
    assert vx.FLOOR <= meta["letter_match"] < vx.THRESHOLD and meta["below_threshold"] is True and len(clips) == 1


def test_split_numbers_from_whisper_match():
    s = "Hindi tamad ang Pilipino. 2022, 82.98% ang turnout, 56 na milyong botante."
    assert vx.letter_match(s, "Hindi tamad ang Pilipino. 2022, 82 .98 % ang turnout, 56 na milyong botante.") == 1.0


def test_retry_round_rescues_a_line(tmp_path, monkeypatch):
    fn = install(monkeypatch, plan=lambda line, seed, k: 0.5 if seed == 19 else 0.7,
                 heard_for=lambda m, line: line if m == 0.7 else "mali")
    clips = vx.synthesize_scenes(["Sa Pilipinas.", "Sa New Zealand."], tmp_path / "audio")
    assert len(fn.calls) == 2 and fn.calls[1][1] == 19 + vx.RETRY_SEED_STEP
    assert json.loads((tmp_path / "audio" / "000.json").read_text())["seed"] == 19 + vx.RETRY_SEED_STEP
    assert len(clips) == 2


def test_chunks_go_through_map(tmp_path, monkeypatch):
    monkeypatch.setattr(vx, "CHUNK", 2)
    fn = install(monkeypatch, plan=lambda line, seed, k: 0.6, heard_for=lambda m, line: line)
    texts = [f"Linya bilang {n}." for n in range(5)]
    clips = vx.synthesize_scenes(texts, tmp_path / "audio")
    assert [len(c[0]) for c in fn.calls] == [2, 2, 1]
    assert [c.words[-1][0] for c in clips] == [f"{n}." for n in range(5)]


def test_modal_limit_becomes_usage_limit(tmp_path, monkeypatch):
    from tfs.llm import UsageLimitError

    class Boom:
        def remote(self, *a, **k):
            raise RuntimeError("Workspace spend limit reached for this billing cycle")

    monkeypatch.setattr(vx, "_function", lambda: Boom())
    with pytest.raises(UsageLimitError):
        vx.synthesize_scenes(["Sa Pilipinas."], tmp_path / "audio")


def test_synthesize_takes_scene_objects(tmp_path, monkeypatch):
    class Scene:
        def __init__(self, id, text):
            self.id, self.text = id, text

    fn = install(monkeypatch, plan=lambda line, seed, k: 0.6, heard_for=lambda m, line: line)
    clips = vx.synthesize([Scene(3, "Sa *Pilipinas*, anim na taon. [S1]")], tmp_path / "audio")
    assert fn.calls[0][0] == ["Sa Pilipinas, anim na taon."]
    assert clips[0].path.name == "003.mp3"


# ---------------------------------------------------------------- spoken-layer heard rule (SM Nuvali, 2026-11-30)
def test_heard_rule_for_sm_nuvali():
    assert vx.heard_problem("Nagbukas ang SM Nuvali.", "Nagbukas ang SM Novali.") == ""
    assert "Isem" in vx.heard_problem("Nagbukas ang SM Nuvali.", "Nagbukas ang Isem Novali.")
    assert "rejected" in vx.heard_problem("Nagbukas ang SM Nuvali.", "Nagbukas ang SM Newvalie.")
    assert vx.heard_problem("Bago pa magbukas ang mall sa Nuvali.", "Isem") == ""      # rule only on its phrase
    assert vx.listen_points("Nagbukas ang SM Nuvali noong 2009.") == ["SM Nuvali"]


def test_take_that_breaks_the_heard_rule_is_retaken(tmp_path, monkeypatch):
    install(monkeypatch, lambda line, seed, k: 0.5 if seed == vx.SEED else 0.6,
            lambda marker, line: "Nagbukas ang Isem Novali" if marker == 0.5 else "Nagbukas ang SM Novali")
    vx.synthesize_scenes(["Nagbukas ang SM Nuvali"], tmp_path, takes=1)
    meta = json.loads((tmp_path / "000.json").read_text(encoding="utf-8"))
    assert meta["heard"] == "Nagbukas ang SM Novali" and "heard_rule" not in meta


def test_rule_never_met_keeps_the_best_take_flagged(tmp_path, monkeypatch):
    install(monkeypatch, lambda line, seed, k: 0.5, lambda marker, line: "Nagbukas ang Isem Novali")
    vx.synthesize_scenes(["Nagbukas ang SM Nuvali"], tmp_path, takes=1)
    meta = json.loads((tmp_path / "000.json").read_text(encoding="utf-8"))
    assert meta["below_threshold"] and "Isem" in meta["heard_rule"]


def test_law_numbers_are_read_in_pairs():
    """The owner, 2026-11-30: Republic Act 7160 is cited "seventy one sixty", not "seven thousand one hundred sixty"."""
    from tfs.media.tts_voxcpm import letter_match, spoken
    assert spoken("Ayon sa Republic Act 7160, ang Local Government Code") == \
        "Ayon sa Republic Act seventy-one sixty, ang Local Government Code"
    assert spoken("RA 9184") == "RA ninety-one eighty-four"
    assert spoken("R-A 7160") == "R-A seventy-one sixty"                 # narration editor hyphenates acronyms
    assert spoken("Presidential Decree No. 1177") == "Presidential Decree No. eleven seventy-seven"
    assert spoken("R.A. 9003.") == "R.A. ninety oh three."
    assert spoken("Batas Pambansa Blg. 881") == "Batas Pambansa Blg. eight eighty-one"
    assert spoken("Republic Act No. 11032") == "Republic Act No. eleven oh thirty-two"
    assert spoken("EO 1700") == "EO seventeen hundred"
    # everything else keeps its reading
    assert spoken("₱7,160 ang bayad") == "seven thousand one hundred sixty pesos ang bayad"
    assert spoken("7160 na pamilya") == "seven thousand one hundred sixty na pamilya"
    assert spoken("Republic Act 7160 noong 1991") == "Republic Act seventy-one sixty noong nineteen ninety-one"
    assert spoken("Section 7 ng Article 11") == "Section seven ng Article eleven"
    # Whisper writes the heard pairs back as digits after the same prefix, so the letter match holds
    assert letter_match("Ayon sa Republic Act 7160", "Ayon sa Republic Act 7160") == 1.0
    assert letter_match("Ayon sa Republic Act 7160", "Ayon sa Republic Act seventy one sixty") > 0.97
