"""Long videos in the scene look: the script is cut into pieces, each designed and checked as a Short is, drawn on its
own and joined. No network, no model, no real voice: the designer, the plan checker, the voice and the renderer are
fakes. The pipeline test needs ffmpeg (skipped without it)."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path
from threading import Barrier, Event, Lock

import numpy as np
import pytest

from tfs import pipeline
from tfs.agents import scene_designer as sd
from tfs.llm import UsageLimitError
from tfs.media import atlas_plan, tts
from tfs.media.scenes import spec
from tfs.models import HookReview, Scene, Script, ThumbConcept, ThumbnailPlan

from test_scene_designer import DOSSIER, LINES, SOURCES, good, passes

HANDLE = "@TheFilipinoStandard"
CHAPTERS = ["Cold open", "Chapter 1: Ang memo", "Chapter 2: Ang manual", "Chapter 3: Ang tanong"]
TAGGED = [LINES[0], LINES[1], LINES[2] + " [S1]", LINES[3] + " [S2][S3]", LINES[4], LINES[5]]
UNTAGGED = LINES


def long_script(chapters=CHAPTERS, lines=TAGGED) -> Script:
    return Script(scenes=[Scene(id=k * len(lines) + i + 1, chapter=ch, speaker="NARRATOR", text=t, visual="")
                          for k, ch in enumerate(chapters) for i, t in enumerate(lines)], sources=SOURCES)


def clips_of(script: Script, longer: dict[int, float] | None = None) -> list:
    """One clip per scene: each spoken word 0.3 s (source tags and marks are not spoken), and `longer` seconds of
    quiet after the words of the scenes it names, as a line voiced again more slowly would have."""
    out = []
    for sc in script.scenes:
        said = sd.NOT_SAID.sub(" ", sc.text).split()
        out.append(tts.Clip(Path(f"{sc.id:03d}.wav"), round(0.3 * len(said) + (longer or {}).get(sc.id, 0.0), 3),
                            [(w, round(0.3 * j, 3), round(0.3 * j + 0.28, 3)) for j, w in enumerate(said)]))
    return out


def film(script: Script, longer: dict[int, float] | None = None) -> dict:
    """The voice track as the pipeline makes it for a long video, with its chapter pauses."""
    clips = clips_of(script, longer)
    length = {c.path.name: c.duration for c in clips}
    def read(path: Path) -> np.ndarray:
        return np.zeros(int(round(length[path.name] * atlas_plan.SR)), np.float32)

    voice, starts, voiced, cards = atlas_plan.assemble(clips, script.scenes, "long_form", read=read)
    words = sd.in_order(atlas_plan.caption_words(clips, starts))
    return {"clips": clips, "voice": voice, "starts": starts, "voiced": voiced, "cards": cards, "words": words,
            "total": round(voiced + sd.tail(starts, voiced), 3)}


def cut(script: Script, f: dict) -> list[dict]:
    return sd.slices(script, f["words"], f["starts"], f["total"], sd.pauses(script, f["cards"]))


def piece_design(ids: list[int], which: str) -> sd.Design:
    """good(), laid over six scenes that read like LINES: a piece after the first opens on cards, not a hook."""
    d = good().model_copy(deep=True)
    for p, sid in zip(d.parts, ids):
        p.script_scenes = [sid]
    if which in ("middle", "last"):
        d.parts[0] = sd.Part(kind="cards", script_scenes=[ids[0]], cards=[
            sd.Card(source="S2", rules=["SUBJECT TO AUTHENTICATION"], mark="AUTHENTICATION")])
    return d


def asked(user: str) -> tuple[list[int], str]:
    body = json.loads(user)
    return [s["id"] for s in body["script"]], (body.get("piece") or {}).get("which", "")


class Calls:
    """A designer and a plan checker that count their calls. `refuse` names pieces whose every design is refused
    (a label that is not on its source's line), `limit` a piece at which the usage limit is hit."""

    def __init__(self, refuse=(), limit=None):
        self.design, self.check, self.refuse, self.limit, self.seen = 0, 0, set(refuse), limit, []

    def call(self, user: str) -> sd.Design:
        self.design += 1
        ids, which = asked(user)
        self.seen.append((ids[0], which))
        if self.limit is not None and ids[0] == self.limit:
            raise UsageLimitError("subscription limit reached")
        made = piece_design(ids, which)
        if ids[0] in self.refuse:
            made.labels[0].label = "Bangko Sentral Circular 2025-012"
        return made

    def checker(self, user: str) -> sd.PlanCheck:
        self.check += 1
        return passes(user)


def long_item(iid: str = "2026-12-20-long1") -> dict:
    return {"id": iid, "kind": "long_form", "status": "planned", "data": {}}


def run_long(script: Script, f: dict, calls: Calls, folder: Path | None = None, item: dict | None = None,
             at_once: int = 1):
    return sd.design_long(item or long_item(), script, DOSSIER, f["words"], f["starts"], f["total"], f["cards"],
                          "2 IDs?", HANDLE, folder=folder, call=calls.call, check=calls.checker, voiced=f["voiced"],
                          at_once=at_once)


# ---------------------------------------------------------------- slicing
def test_pieces_keep_to_chapters_are_balanced_and_cover_the_film_on_whole_frames():
    chapters = [("Cold open", 3), ("Chapter 1", 9), ("Chapter 2", 17), ("Chapter 3", 8)]
    lines = [f"Ito ang linya bilang {n} ng script." for n in range(sum(k for _, k in chapters))]
    script = Script(scenes=[Scene(id=i + 1, chapter=ch, speaker="NARRATOR", text=lines[i], visual="")
                            for i, ch in enumerate(c for c, k in chapters for _ in range(k))], sources=SOURCES)
    f = film(script)
    pieces = cut(script, f)
    sizes = [len(p["scenes"]) for p in pieces]
    assert sizes == [3, 5, 4, 6, 6, 5, 8]                       # 9 is 5 + 4 and 17 is 6 + 6 + 5, never 8 + 1
    assert [i for p in pieces for i in p["scenes"]] == list(range(len(script.scenes)))     # each once, in order
    for p in pieces:
        assert len({script.scenes[i].chapter for i in p["scenes"]}) == 1                   # no piece spans two
    assert pieces[0]["t0"] == 0.0 and pieces[-1]["t1"] == f["total"]
    assert all(a["t1"] == b["t0"] for a, b in zip(pieces, pieces[1:]))                     # no gap, no overlap
    for p in pieces[1:]:
        assert abs(p["t0"] * 60 - round(p["t0"] * 60)) < 1e-6                              # a whole frame at 60 fps
        assert abs(p["t0"] * 1000 - round(p["t0"] * 1000)) < 1e-6                          # and a whole millisecond
    assert [p["piece"] for p in pieces] == ["first"] + ["middle"] * 5 + ["last"]
    # the first piece of a chapter starts where the chapter pause starts, so the pause is drawn, not black
    opens = {c["t0"] for c in f["cards"]}
    assert len(f["cards"]) == 3
    for p in pieces[1:]:
        first = p["scenes"][0]
        if script.scenes[first].chapter != script.scenes[first - 1].chapter:
            assert any(abs(p["t0"] - t) <= sd.GRID / 2 + 1e-9 for t in opens), p
            assert p["t0"] < f["starts"][first] - atlas_plan.CHAPTER_PAD + 0.03
        else:                                                  # else EARLY before its first word
            said = min(w["t0"] for w in f["words"] if w["t0"] >= f["starts"][first] - 0.05)
            assert abs(p["t0"] - (said - sd.EARLY)) <= sd.GRID / 2 + 1e-9


def test_a_short_script_is_one_piece_with_no_piece_name():
    script = long_script(chapters=[""])
    f = film(script)
    pieces = cut(script, f)
    assert len(pieces) == 1 and pieces[0]["piece"] == "" and (pieces[0]["t0"], pieces[0]["t1"]) == (0.0, f["total"])


def test_piece_inputs_count_from_the_piece_start_and_keep_the_sources():
    script = long_script()
    f = film(script)
    pieces = cut(script, f)
    sub, words, starts, length, voiced = sd.piece_inputs(pieces[1], script, f["words"], f["starts"], f["total"],
                                                         f["voiced"])
    assert [sc.id for sc in sub.scenes] == [7, 8, 9, 10, 11, 12] and sub.sources == SOURCES
    assert starts[0] == round(f["starts"][6] - pieces[1]["t0"], 3) and starts[0] > atlas_plan.CHAPTER_PAD - 0.05
    assert words[0]["t0"] == starts[0] and all(0 <= w["t0"] < length for w in words)
    assert length == round(pieces[1]["t1"] - pieces[1]["t0"], 3) and voiced is None      # only the last ends on voice
    last = sd.piece_inputs(pieces[-1], script, f["words"], f["starts"], f["total"], f["voiced"])
    assert last[4] == round(f["voiced"] - pieces[-1]["t0"], 3)


# ---------------------------------------------------------------- one piece
def inputs(n: int):
    script = long_script()
    f = film(script)
    pieces = cut(script, f)
    return pieces[n], sd.piece_inputs(pieces[n], script, f["words"], f["starts"], f["total"], f["voiced"])


def test_a_middle_piece_has_no_ending_and_its_last_part_runs_to_its_end():
    sl, (sub, words, starts, length, voiced) = inputs(1)
    plan, problems = sd.make_plan(piece_design([sc.id for sc in sub.scenes], "middle"), sub, words, starts, length,
                                  "x-p02", HANDLE, voiced, "middle", "wide")
    assert problems == [] and spec.check(plan) == []
    assert plan["piece"] == "middle" and "end" not in [s["kind"] for s in plan["scenes"]]
    assert plan["scenes"][0]["kind"] == "cards" and plan["scenes"][-1]["kind"] == "sources"
    assert plan["scenes"][-1]["t1"] == plan["duration"] == length
    assert sd.fact_problems(piece_design([sc.id for sc in sub.scenes], "middle"), sub, DOSSIER, "2 IDs?") == []


def test_a_middle_piece_may_not_open_on_a_hook():
    sl, (sub, words, starts, length, voiced) = inputs(1)
    hooked = piece_design([sc.id for sc in sub.scenes], "first")
    _, problems = sd.make_plan(hooked, sub, words, starts, length, "x-p02", HANDLE, voiced, "middle", "wide")
    assert any("only the first piece opens on a hook" in p for p in problems), problems
    told = sd.fact_problems(hooked, sub, DOSSIER, "2 IDs?", kinds_off=("hook",))
    assert any("the `hook` template is switched off" in p for p in told), told


def test_a_first_piece_opens_on_the_hook_and_drops_any_ending(tmp_path):
    sl, (sub, words, starts, length, voiced) = inputs(0)
    calls = Calls()
    plan, made = sd.design(long_item(), sub, DOSSIER, words, starts, length, "2 IDs?", HANDLE,
                           saved=tmp_path / "scenes_design_01.json", call=calls.call, check=calls.checker,
                           piece="first", form="wide")
    assert plan["piece"] == "first" and plan["scenes"][0]["kind"] == "hook"
    assert [s["kind"] for s in plan["scenes"]][-1] == "sources" and made.end_bubble == [] and made.end_bar == ""
    assert json.loads((tmp_path / "scenes_design_01.json").read_text(encoding="utf-8"))["design"]["end_bubble"] == []
    assert plan["scenes"][-1]["t1"] == length


def test_a_last_piece_has_the_ending_and_the_designer_is_told_which_piece_it_is():
    sl, (sub, words, starts, length, voiced) = inputs(3)
    calls, told = Calls(), []
    plan, _ = sd.design(long_item(), sub, DOSSIER, words, starts, length, "2 IDs?", HANDLE,
                        call=lambda u: told.append(json.loads(u)) or calls.call(u), check=calls.checker,
                        kinds_off=("hook",), voiced=voiced, piece="last", form="wide")
    assert plan["scenes"][-1]["kind"] == "end" and plan["piece"] == "last"
    assert told[0]["piece"] == {"which": "last", "opens_on_hook": False, "has_ending": True,
                                "seconds": round(length, 2)}
    assert "hook" in told[0]["kinds_off"] and "hook" not in told[0]["shortest_seconds"]


def test_a_bad_piece_name_is_refused():
    sl, (sub, words, starts, length, voiced) = inputs(1)
    with pytest.raises(ValueError, match="piece must be one of"):
        sd.design(long_item(), sub, DOSSIER, words, starts, length, piece="centre", call=Calls().call,
                  check=passes)


def test_a_plan_naming_a_piece_skips_only_the_open_and_close_rules():
    sl, (sub, words, starts, length, voiced) = inputs(1)
    plan, _ = sd.make_plan(piece_design([sc.id for sc in sub.scenes], "middle"), sub, words, starts, length, "x",
                           HANDLE, None, "middle", "wide")
    whole = {k: v for k, v in plan.items() if k != "piece"}
    said = spec.check(whole)
    assert "the first scene must be a hook, so the first frame has words on it" in said
    assert "the last scene must be an ending or a sources card, so the last frame is not empty" not in said
    assert any("must be one of first, middle, last, not 'end'" in p for p in spec.check({**plan, "piece": "end"}))
    cut_short = {**plan, "scenes": plan["scenes"][:-1], "duration": plan["scenes"][-2]["t1"]}
    cut_short["captions"] = [c for c in plan["captions"] if c["off"] <= cut_short["duration"]]
    assert "the last scene must be an ending or a sources card, so the last frame is not empty" not in spec.check(
        cut_short)                                              # a middle piece may stop on any template
    assert "the last scene must be an ending or a sources card, so the last frame is not empty" in spec.check(
        {**cut_short, "piece": "last"})


def test_a_film_of_one_piece_is_planned_exactly_as_today():
    script = long_script(chapters=[""])
    f = film(script)
    calls = Calls()
    pieces = sd.design_long(long_item(), script, DOSSIER, f["words"], f["starts"], f["total"], f["cards"], "2 IDs?",
                            HANDLE, call=calls.call, check=calls.checker, voiced=f["voiced"], form="")
    plan, problems = sd.make_plan(good(), script, sorted(f["words"], key=lambda w: w["t0"]), f["starts"], f["total"],
                                  "2026-12-20-long1", HANDLE, f["voiced"])
    assert problems == [] and len(pieces) == 1 and pieces[0]["piece"] == "whole"
    assert pieces[0]["plan"] == plan and "piece" not in plan and "format" not in plan
    wide = run_long(script, f, Calls())                         # the same, drawn wide as a long video is
    assert wide[0]["plan"] == {**plan, "format": "wide"}
    assert calls.seen == [(1, "")]                              # asked as a Short is: no piece field


# ---------------------------------------------------------------- relative times
def test_a_line_voiced_longer_in_one_piece_leaves_the_later_pieces_as_they_were(tmp_path):
    script = long_script()
    before, calls = film(script), Calls()
    first = run_long(script, before, calls, tmp_path)
    assert calls.design == 4 and calls.check == 4
    after = film(script, longer={3: 0.5})                       # scene 3, in the first piece, is half a second longer
    assert after["starts"][3] == round(before["starts"][3] + 0.5, 3)
    again = Calls()
    second = run_long(script, after, again, tmp_path)
    assert [p["t0"] for p in second[1:]] == [round(p["t0"] + 0.5, 3) for p in first[1:]]
    assert [p["plan"] for p in second[1:]] == [p["plan"] for p in first[1:]]          # the very same plans
    for n in (2, 3, 4):                                          # and the same saved design keys
        assert json.loads((tmp_path / f"scenes_design_{n:02d}.json").read_text(encoding="utf-8"))["key"]
    assert again.design == 0 and again.check == 1               # only the first piece, now longer, is read again


def test_design_keys_of_later_pieces_do_not_move_with_the_film(tmp_path):
    script = long_script()
    keys = []
    for longer in (None, {2: 0.5}):
        f = film(script, longer)
        folder = tmp_path / str(len(keys))
        folder.mkdir()
        run_long(script, f, Calls(), folder)
        keys.append([json.loads((folder / f"scenes_design_{n:02d}.json").read_text(encoding="utf-8"))["key"]
                     for n in (1, 2, 3, 4)])
    assert keys[0][1:] == keys[1][1:] and keys[0][0] != keys[1][0]


# ---------------------------------------------------------------- fallback
def test_a_refused_middle_piece_gets_a_coded_plan_that_passes_the_checks(tmp_path):
    script = long_script()
    f = film(script)
    calls = Calls(refuse={7})
    pieces = run_long(script, f, calls, tmp_path)
    assert [p["fallback"] for p in pieces] == [False, True, False, False]
    plan = pieces[1]["plan"]
    assert [s["kind"] for s in plan["scenes"]] == ["doc_list"] and plan["piece"] == "middle"
    assert plan["scenes"][0]["docs"] == ["Memorandum No. 2025-012", "Memorandum No. 2024-026",
                                         "Manual of Regulations Section 921"]
    report = json.loads((tmp_path / "scenes_pieces.json").read_text(encoding="utf-8"))
    assert report["fallbacks"] == [2] and report["pieces"][1]["kind"] == "doc_list"
    assert any("is not a run of words" in why for why in report["pieces"][1]["refused"])
    assert (tmp_path / "scenes_tries_02.json").exists()
    assert json.loads((tmp_path / "scenes_design_02.json").read_text(encoding="utf-8"))["fallback"] is True
    # the same coded checks pass it
    sl = sd.slices(script, f["words"], f["starts"], f["total"], sd.pauses(script, f["cards"]))[1]
    sub, words, starts, length, _ = sd.piece_inputs(sl, script, f["words"], f["starts"], f["total"], f["voiced"])
    plan2, made, problems = sd.fallback(long_item("2026-12-20-long1-p02"), sub, DOSSIER, words, starts, length,
                                        "2 IDs?", HANDLE, ("hook",), True, "middle")
    assert problems == [] and plan2 == plan
    assert sd._judge(made, sub, DOSSIER, words, starts, length, "2 IDs?", "2026-12-20-long1-p02", HANDLE,
                     ("hook",), None, True, "middle", "wide")[1] == []


def test_a_piece_that_cites_no_source_falls_back_to_the_narrators_own_words():
    script = long_script(lines=UNTAGGED)
    f = film(script)
    sl = cut(script, f)[2]
    sub, words, starts, length, _ = sd.piece_inputs(sl, script, f["words"], f["starts"], f["total"], f["voiced"])
    plan, made, problems = sd.fallback(long_item(), sub, DOSSIER, words, starts, length, "2 IDs?", HANDLE,
                                       ("hook",), True, "middle")
    assert problems == [] and made.parts[0].kind == "question"
    assert made.parts[0].lines == ["DALAWANG ID", "DAW."]    # a whole sentence: the first one is too long whole
    assert all(len(x) <= 14 for x in made.parts[0].lines) and spec.check(plan) == []


def test_too_many_fallbacks_fail_the_film(tmp_path):
    script = long_script()
    with pytest.raises(sd.DesignError, match=r"2 of 4 pieces \(pieces \[2, 3\]\) got only the plan made by code, "
                                             r"and at most 25% of them may"):
        run_long(script, film(script), Calls(refuse={7, 13}), tmp_path)
    report = json.loads((tmp_path / "scenes_pieces.json").read_text(encoding="utf-8"))
    assert report["fallbacks"] == [2, 3]


@pytest.mark.parametrize("first,which,n", [(1, "first", 1), (19, "last", 4)])
def test_the_first_or_last_piece_never_falls_back(tmp_path, first, which, n):
    script = long_script()
    with pytest.raises(sd.DesignError, match=rf"piece {n} of 4 \({which}\) got no scene plan, and only a middle "
                                             "piece may fall back"):
        run_long(script, film(script), Calls(refuse={first}), tmp_path)


def test_a_refused_fallback_fails_the_film(tmp_path, monkeypatch):
    script = long_script()
    monkeypatch.setattr(sd, "_question_lines", lambda s: [])
    monkeypatch.setattr(sd, "_label_from", lambda line: "")
    with pytest.raises(sd.DesignError,
                       match="the plan made by code for it was refused too: code cannot show this piece"):
        run_long(script, film(script), Calls(refuse={7}), tmp_path)


def test_a_usage_limit_is_never_taken_for_a_refusal(tmp_path):
    script = long_script()
    calls = Calls(limit=13)
    with pytest.raises(UsageLimitError):
        run_long(script, film(script), calls, tmp_path)
    assert calls.seen[-1] == (13, "middle")
    assert (tmp_path / "scenes_design_02.json").exists() and not (tmp_path / "scenes_design_03.json").exists()
    resumed = Calls()
    run_long(script, film(script), resumed, tmp_path)           # the run resumes: only what is missing is designed
    assert resumed.design == 2 and [s for s, _ in resumed.seen] == [13, 19]


def test_the_designers_brief_explains_pieces():
    brief = (Path(sd.__file__).parents[3] / "prompts" / "v2" / "scene_designer.md").read_text(encoding="utf-8")
    assert "`piece`" in brief and "`opens_on_hook`" in brief and "`has_ending`" in brief


# ---------------------------------------------------------------- the switch
def item(iid: str = "2026-12-20-long1", kind: str = "long_form") -> dict:
    return {"id": iid, "kind": kind, "status": "planned", "data": {}}


def test_long_videos_stay_off_by_default(tmp_path, monkeypatch):
    from tfs.config import channel
    assert channel()["video"]["scenes_long_form"] is False
    monkeypatch.setattr(pipeline.db, "set_status", lambda *a, **k: None)
    monkeypatch.delenv("TFS_SAMPLE_FORMAT", raising=False)
    assert pipeline._use_scenes(item(), tmp_path / "a") is False
    monkeypatch.setenv("TFS_SAMPLE_FORMAT", "scenes")           # the override is for samples only
    assert pipeline._use_scenes(item(), tmp_path / "b") is False and not (tmp_path / "b" / "format.json").exists()


def test_the_switch_turns_long_videos_on_and_locks_the_choice(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline.db, "set_status", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "channel", lambda: {"video": {"scenes_long_form": True, "scenes_vertical": False}})
    d = tmp_path / "item"
    assert pipeline._use_scenes(item(), d) is True
    assert json.loads((d / "format.json").read_text(encoding="utf-8")) == {"format": "scenes"}
    assert pipeline._use_scenes(item("vertical-2026-12-20", "vertical"), tmp_path / "v") is False   # Shorts: own key
    monkeypatch.setattr(pipeline, "channel", lambda: {"video": {"scenes_long_form": "true"}})       # only a real true
    assert pipeline._use_scenes(item(), tmp_path / "c") is False


def test_a_sample_can_force_long_videos_in_the_scene_look(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline.db, "set_status", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "channel", lambda: {"video": {"scenes_long_form": False}})
    monkeypatch.setenv("TFS_SAMPLE_FORMAT", "scenes")
    assert pipeline._use_scenes(item("sample-long_form-20261220"), tmp_path / "a") is True


@pytest.mark.parametrize("begun", ["atlas.json", "mixed.json", "video.mp4"])
def test_a_long_video_begun_in_another_look_keeps_it(tmp_path, monkeypatch, begun):
    monkeypatch.setattr(pipeline, "channel", lambda: {"video": {"scenes_long_form": True}})
    d = tmp_path / "item"
    d.mkdir()
    (d / begun).write_text("{}", encoding="utf-8")
    assert pipeline._use_scenes(item(), d) is False and not (d / "format.json").exists()
    (d / "format.json").write_text(json.dumps({"format": "mixed"}), encoding="utf-8")
    assert pipeline._use_scenes(item(), d) is False


def test_scenes_only_is_still_for_shorts_alone(monkeypatch):
    monkeypatch.setattr(pipeline, "channel", lambda: {"video": {"scenes_vertical": True, "scenes_long_form": True}})
    assert pipeline._scenes_only(item()) is False
    assert pipeline._scenes_only(item("vertical-2026-12-20", "vertical")) is True


# ---------------------------------------------------------------- the pipeline
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
                                  reason="needs ffmpeg")


def fake_render(drawn: list):
    def render(sp, work, out, fmt=None):
        drawn.append(sp["id"])
        assert sp["format"] == "wide"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        f"color=c=black:s=64x36:d={sp['duration']}:r=60", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        str(out)], check=True)
        return out
    return render


def wire(tmp_path, monkeypatch, script: Script):
    from tfs.media import sfx_v2
    from tfs.media.scenes import page as scenes_page

    d = tmp_path / "item"
    d.mkdir(exist_ok=True)
    (d / "dossier.md").write_text(DOSSIER, encoding="utf-8")

    def fake_tts(scenes, out_dir, item=None, deadline=None, **who):
        out_dir.mkdir(parents=True, exist_ok=True)
        clips = clips_of(Script(scenes=scenes, sources=SOURCES))
        for c in clips:
            c.path = sfx_v2.write_wav(out_dir / c.path.name, np.zeros(int(round(c.duration * 48000)), np.float32))
        return clips

    calls, drawn, mixed = Calls(), [], []
    real_mix = sfx_v2.mix

    def structured(agent, user, schema):
        return calls.call(user) if agent == sd.AGENT else calls.checker(user)

    monkeypatch.setattr(pipeline.tts, "synthesize", fake_tts)
    monkeypatch.setattr(pipeline, "_check_names", lambda *a: None)
    monkeypatch.setattr("tfs.llm.structured", structured)
    monkeypatch.setattr(scenes_page, "render", fake_render(drawn))
    monkeypatch.setattr(sfx_v2, "mix", lambda voice, cues, total, **k: mixed.append((cues, total)) or real_mix(
        voice, cues, total, **k))
    return d, calls, drawn, mixed


@needs_ffmpeg
def test_a_long_video_is_drawn_piece_by_piece_and_joined(tmp_path, monkeypatch):
    script = long_script()
    d, calls, drawn, mixed = wire(tmp_path, monkeypatch, script)
    it = {**long_item("sample-long_form-20261220"), "anchor_at": "2026-12-20T19:00:00+08:00"}
    starts = pipeline._scenes_long_video(it, d, script, "2 IDs?")
    assert calls.design == 4 and drawn == [f"sample-long_form-20261220-p{n:02d}" for n in (1, 2, 3, 4)]
    saved = json.loads((d / "scenes.json").read_text(encoding="utf-8"))
    pieces = saved["pieces"]
    assert [p["plan"]["piece"] for p in pieces] == ["first", "middle", "middle", "last"]
    assert all(p["plan"]["format"] == "wide" for p in pieces)
    assert saved["duration"] == round(pieces[-1]["t0"] + pieces[-1]["plan"]["duration"], 3)
    assert abs(pipeline._seconds(d / "work" / "picture.mp4") - saved["duration"]) <= 1 / 60 + 1e-3
    for n in (1, 2, 3, 4):
        assert (d / "work" / f"piece_{n:02d}.mp4").exists() and (d / "work" / f"piece_{n:02d}.sha").exists()
        assert (d / f"scenes_design_{n:02d}.json").exists()
    assert json.loads((d / "scenes_pieces.json").read_text(encoding="utf-8"))["fallbacks"] == []
    # the sound cues are each piece's own, moved to film time, with a swish where a piece takes over
    cues, total = mixed[0]
    assert total == saved["duration"]
    second = pieces[1]
    own = [{**c, "t0": round(c["t0"] + second["t0"], 3), "t1": round(c["t1"] + second["t0"], 3)}
           for c in sd.cues(second["plan"])]
    assert all(c in cues for c in own)
    assert {"k": "split", "t0": round(second["t0"] - 0.1, 3), "t1": round(second["t0"] + 0.2, 3)} in cues
    assert cues == sorted(cues, key=lambda c: c["t0"])
    # what the review team reads, the captions, the sound report and the film itself
    shots = json.loads((d / "shots.json").read_text(encoding="utf-8"))["shots"]
    assert [s["scene_id"] for s in shots] == [sc.id for sc in script.scenes]
    assert shots[0]["card_title"] == "hook template" and shots[6]["card_title"] == "cards template"
    assert starts == json.loads(json.dumps(starts)) and len(starts) == 24
    assert json.loads((d / "sound_report.json").read_text(encoding="utf-8"))["format"] == "scenes"
    assert (d / "captions.srt").exists() and (d / "work" / "video.mp4").exists()

    # a second run designs nothing and draws only a piece that is missing or whose plan changed
    drawn.clear()
    (d / "work" / "piece_02.mp4").unlink()
    (d / "work" / "piece_03.sha").write_text("an older plan", encoding="utf-8")
    pipeline._scenes_long_video(it, d, script, "2 IDs?")
    assert calls.design == 4 and drawn == ["sample-long_form-20261220-p02", "sample-long_form-20261220-p03"]


@needs_ffmpeg
def test_the_long_video_gets_a_thumbnail_from_its_hook_card(tmp_path, monkeypatch):
    script = long_script()
    d, calls, drawn, mixed = wire(tmp_path, monkeypatch, script)
    it = {**long_item("sample-long_form-20261220"), "anchor_at": "2026-12-20T19:00:00+08:00"}
    concept = ThumbConcept(moment="hook", composition="", colors="", image_prompt="", overlay_text="2 IDs?",
                           ctr_rationale="")
    monkeypatch.setattr(pipeline.packaging, "thumbnails", lambda i, s: ThumbnailPlan(concepts=[concept]))
    made = []
    monkeypatch.setattr(pipeline.compose, "thumbnail", lambda art, text, out: made.append((art, text, out)) or out)
    hook = HookReview(script=script, hook_score=9, retention_score=9, on_screen_hook_text="2 IDs?", fixes=[])
    video, starts, thumb, moment = pipeline._build_scenes(it, d, script, hook)
    assert video == d / "video.mp4" and thumb == d / "thumbnail.jpg" and moment == "hook"
    assert made == [(d / "thumb_art.png", "2 IDs?", d / "thumbnail.jpg")] and (d / "thumb_art.png").exists()
    hook_scene = json.loads((d / "scenes.json").read_text(encoding="utf-8"))["pieces"][0]["plan"]["scenes"][0]
    t = pipeline._hook_moment(json.loads((d / "scenes.json").read_text(encoding="utf-8")))
    assert hook_scene["kind"] == "hook" and hook_scene["prop_t"] + 0.4 <= t <= hook_scene["t1"] - 0.1 + 1e-9


def test_a_short_is_still_built_by_the_short_path(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(pipeline, "_scenes_video", lambda *a: called.append("short") or [0.4])
    monkeypatch.setattr(pipeline, "_scenes_long_video", lambda *a: called.append("long") or [0.4])
    hook = HookReview(script=long_script(), hook_score=9, retention_score=9, on_screen_hook_text="2 IDs?", fixes=[])
    d = tmp_path / "v"
    d.mkdir()
    got = pipeline._build_scenes({"id": "vertical-1", "kind": "vertical"}, d, hook.script, hook)
    assert called == ["short"] and got == (d / "video.mp4", [0.4], None, "(no custom thumbnail)")


def test_the_piece_notes_are_the_pieces_own():
    sub = Script(scenes=[Scene(id=i, chapter="", speaker="NARRATOR", text="x", visual="") for i in (7, 8)], sources=[])
    notes = pipeline._piece_notes({"7": "too fast", "12": "wrong card", "thumbnail": "brighter", "look": "darker"}, sub)
    assert notes == "\n- 7: too fast\n- look: darker"


# ---------------------------------------------------------------- review round (2026-12-18)
CUT_WRONG = ["Claims that the law bans jeepneys are false.",
             "The national ID is accepted everywhere except banks.",
             "Sinasabi nilang ligtas ang pondo pero hindi ito totoo."]


def one_scene(text: str) -> Script:
    return Script(scenes=[Scene(id=1, chapter="", speaker="NARRATOR", text=text, visual="")], sources=SOURCES)


@pytest.mark.parametrize("text", CUT_WRONG)
def test_the_question_fallback_never_shows_a_sentence_cut(text):
    # each of these fits three lines only when cut, and cut it says the opposite or drops its condition
    assert sd._question_lines(one_scene(text)) == []
    plan, made, problems = sd.fallback(long_item(), one_scene(text), DOSSIER, [{"w": "x", "t0": 0.2, "t1": 0.4}],
                                       [0.1], 6.0, "2 IDs?", HANDLE, ("hook",), True, "middle")
    assert plan == {} and made is None
    assert problems == ["code cannot show this piece: its script cites fewer than two sources that can be named, and "
                        "none of its sentences fits the question template whole (3 lines of 14 characters at most); "
                        "a sentence is never shown cut"]


def test_the_question_fallback_shows_a_short_sentence_whole():
    told = one_scene("Para saan ang ID? Claims that the law bans jeepneys are false. Hindi [S9] ito; bawal.")
    assert sd._question_lines(told) == [["PARA SAAN ANG", "ID?"], ["HINDI ITO;", "BAWAL."]]   # `;` ends no sentence
    assert sd._question_lines(one_scene("Hindi pwede; bawal ang mag-park sa kanto ng kalye.")) == []
    assert sd._question_lines(one_scene("Hindi na kailangan [S1].")) == [["HINDI NA", "KAILANGAN."]]


def test_a_piece_plan_must_be_wide():
    sl, (sub, words, starts, length, voiced) = inputs(1)
    plan, problems = sd.make_plan(piece_design([sc.id for sc in sub.scenes], "middle"), sub, words, starts, length,
                                  "x-p02", HANDLE, None, "middle")
    assert "a piece of a long video must be laid out wide, not 'vertical'" in problems
    assert "a piece of a long video must be laid out wide, not 'vertical'" in spec.check({**plan, "format": "vertical"})
    assert spec.check({**plan, "format": "wide"}) == []
    with pytest.raises(ValueError, match="a piece of a long video is laid out wide, not 'vertical'"):
        sd.design(long_item(), sub, DOSSIER, words, starts, length, piece="middle", call=Calls().call, check=passes)


def test_an_off_grid_shift_re_keys_later_pieces_and_the_checker_reads_them_again(tmp_path):
    script = long_script()
    before = film(script)
    run_long(script, before, Calls(), tmp_path)
    keys = [json.loads((tmp_path / f"scenes_design_{n:02d}.json").read_text(encoding="utf-8"))["key"]
            for n in (1, 2, 3, 4)]
    after = film(script, longer={3: 0.37})                      # not a whole number of GRID steps
    again = Calls()
    second = run_long(script, after, again, tmp_path)
    moved = [json.loads((tmp_path / f"scenes_design_{n:02d}.json").read_text(encoding="utf-8"))["key"]
             for n in (1, 2, 3, 4)]
    assert all(a != b for a, b in zip(keys, moved))             # every piece is keyed again
    assert again.design == 0 and again.check == 4               # each saved design is read once, none designed again
    assert [p["t0"] for p in second[1:]] != [round(p["t0"] + 0.37, 3) for p in run_long(script, before, Calls())[1:]]


def test_a_fallback_is_saved_and_a_resumed_run_spends_no_call_on_it(tmp_path):
    script = long_script()
    f = film(script)
    run_long(script, f, Calls(refuse={7}), tmp_path)
    again = Calls(refuse={7})
    pieces = run_long(script, f, again, tmp_path)
    assert again.design == 0 and again.check == 0
    assert [p["fallback"] for p in pieces] == [False, True, False, False] and pieces[1].get("reused") is True
    assert json.loads((tmp_path / "scenes_pieces.json").read_text(encoding="utf-8"))["fallbacks"] == [2]
    # a changed script line in that piece still has it designed again (here it is refused again, and falls back)
    changed = script.model_copy(deep=True)
    changed.scenes[7].text = LINES[1] + " Tingnan natin."
    third = Calls(refuse={7})
    run_long(changed, film(changed), third, tmp_path)
    assert (7, "middle") in third.seen


def test_piece_lengths_must_match_their_windows():
    good_pieces = [{"n": 1, "t0": 0.0, "t1": 5.05, "plan": {"duration": 5.05}},
                   {"n": 2, "t0": 5.05, "t1": 9.1, "plan": {"duration": 4.05}},
                   {"n": 3, "t0": 9.1, "t1": 12.0, "plan": {"duration": 2.917}}]
    assert pipeline._pieces_fit(good_pieces) == 12.017
    bad = [dict(p) for p in good_pieces]
    bad[1] = {**bad[1], "plan": {"duration": 4.04}}
    with pytest.raises(RuntimeError, match=r"piece 2 lasts 4.04 s, and its window from 5.05 to 9.1 is 4.05 s"):
        pipeline._pieces_fit(bad)


def test_a_renderer_change_changes_what_a_piece_was_drawn_from(tmp_path, monkeypatch):
    files = [tmp_path / name for name in ("scenes.js", "scenes.css", "page.py")]
    for f in files:
        f.write_text("v1", encoding="utf-8")
    monkeypatch.setattr(pipeline, "_renderer", lambda: files)
    plan = {"id": "x", "duration": 2.0}
    first = pipeline._drawn_from(plan)
    assert pipeline._drawn_from(plan) == first
    files[1].write_text("v2", encoding="utf-8")
    assert pipeline._drawn_from(plan) != first


def test_the_real_renderer_files_exist():
    real = pipeline._renderer()
    assert [f.name for f in real] == ["scenes.js", "scenes.css", "page.py"] and all(f.exists() for f in real)


def test_a_sample_exports_the_piece_records(tmp_path):
    from tfs import sample

    for name in ("scenes_design_01.json", "scenes_design_02.json", "scenes_tries_02.json", "scenes_pieces.json",
                 "scenes_design.json", "scenes_design_x.json"):
        (tmp_path / name).write_text("{}", encoding="utf-8")
    assert [p.name for p in sample.piece_files(tmp_path)] == ["scenes_design_01.json", "scenes_design_02.json",
                                                              "scenes_tries_02.json", "scenes_pieces.json"]
    assert sample.piece_files(tmp_path / "none") == []


@needs_ffmpeg
def test_a_piece_that_does_not_fill_its_window_is_never_drawn(tmp_path, monkeypatch):
    script = long_script()
    d, calls, drawn, mixed = wire(tmp_path, monkeypatch, script)
    real = sd.design_long

    def short_second(*a, **k):
        pieces = real(*a, **k)
        pieces[1]["plan"] = {**pieces[1]["plan"], "duration": round(pieces[1]["plan"]["duration"] - 0.05, 3)}
        return pieces

    monkeypatch.setattr(sd, "design_long", short_second)
    it = {**long_item("sample-long_form-20261220"), "anchor_at": "2026-12-20T19:00:00+08:00"}
    with pytest.raises(RuntimeError, match="piece 2 lasts .* the pieces after it would drift"):
        pipeline._scenes_long_video(it, d, script, "2 IDs?")
    assert drawn == []


@needs_ffmpeg
def test_a_renderer_change_draws_every_piece_again(tmp_path, monkeypatch):
    script = long_script()
    d, calls, drawn, mixed = wire(tmp_path, monkeypatch, script)
    it = {**long_item("sample-long_form-20261220"), "anchor_at": "2026-12-20T19:00:00+08:00"}
    pipeline._scenes_long_video(it, d, script, "2 IDs?")
    assert len(drawn) == 4
    drawn.clear()
    pipeline._scenes_long_video(it, d, script, "2 IDs?")
    assert drawn == []                                          # nothing changed: nothing drawn
    copy = tmp_path / "scenes.css"
    copy.write_bytes(pipeline._renderer()[1].read_bytes() + b"\n/* a layout fix */\n")
    real = pipeline._renderer()
    monkeypatch.setattr(pipeline, "_renderer", lambda: [real[0], copy, real[2]])
    pipeline._scenes_long_video(it, d, script, "2 IDs?")
    assert len(drawn) == 4


# ---------------------------------------------------------------- whole sentences, and both checks on every try
LAW = """### The rule

- **No.** The clerk may tax boats. [S1]
- **No truth to this claim.** The clerk may tax carts. [S1]
- **Drivers pay a fee of 500.** Except for new drivers, who pay 200. [S1]
- **Article 4, Section 2 [S1]:** "Whenever the clerk's seat is empty, the mayor shall name a clerk from the council." [S1] So the clerk will lose his seat.
- The seat became empty on March 17, 2031, when the clerk resigned. [S1]
- In case of death, permanent illness, removal, or resignation of the clerk, the deputy shall serve. [S1]
- The oath is set for 11:00 a.m. on March 24, 2031, before the town judge. [S1]
- Section 2 fixes no period for the mayor to name a clerk. [S1]
- **False.** The clerk was put back in the seat. [S1]
- **Not yet in force.** The clerk may fine drivers. [S1]
- **The town never agreed.** The clerk may close roads. [S1]
"""


@pytest.mark.parametrize("rule", [
    "THE SEAT BECAME EMPTY ON MARCH 17, 2031", "THE SEAT BECAME EMPTY ON MARCH 17, 2031, WHEN THE CLERK RESIGNED",
    "IN CASE OF DEATH, PERMANENT ILLNESS, REMOVAL, OR RESIGNATION OF THE CLERK, THE DEPUTY SHALL SERVE",
    "THE OATH IS SET FOR 11:00 A.M. ON MARCH 24, 2031, BEFORE THE TOWN JUDGE",
    "SECTION 2 FIXES NO PERIOD FOR THE MAYOR TO NAME A CLERK",
    "WHENEVER THE CLERK'S SEAT IS EMPTY, THE MAYOR SHALL NAME A CLERK FROM THE COUNCIL",
])
def test_a_sentence_can_be_shown_as_it_stands_with_its_own_commas(rule):
    assert sd._copied(rule, sd.entries(LAW, "S1")) == ""


@pytest.mark.parametrize("rule", [
    "THE SEAT BECAME EMPTY ON MARCH, 17 2031", "THE SEAT BECAME EMPTY ON MARCH 17 2031",     # marks the source has not
    "IN CASE OF DEATH: PERMANENT ILLNESS, REMOVAL, OR RESIGNATION OF THE CLERK",               # a colon for a comma
    "THE SEAT BECAME EMPTY, 2031", "DEATH, REMOVAL, OR RESIGNATION OF THE CLERK",             # an item left out
    "THE OATH IS SET FOR 11, 00 A.M. ON MARCH 24", "THE OATH IS SET FOR 11 00 A.M.",
    "THE CLERK WAS PUT BACK IN THE SEAT", "THE CLERK MAY FINE DRIVERS", "THE CLERK MAY CLOSE ROADS",
    "THE CLERK MAY TAX BOATS", "THE CLERK MAY TAX CARTS", "DRIVERS PAY A FEE OF 500",         # denied, or with a condition
    "THE CLERK WILL LOSE HIS SEAT",                                                           # the researcher's own words
    "THE OATH IS SET, MARCH 17, 2031", "THE CLERK RESIGNED, MARCH 24, 2031",                  # a date of something else
    "THE SEAT BECAME EMPTY, 11:00 A.M. ON MARCH 24, 2031", "17, 2031", "THE OATH IS SET FOR 11:00",
    "THE CLERK WAS PUT BACK", "THE OATH IS SET FOR 11", "00 A.M. ON MARCH 24", "PERIOD FOR THE MAYOR TO NAME A CLERK",
])
def test_nothing_changed_dropped_or_turned_round_passes_with_the_commas(rule):
    assert sd._copied(rule, sd.entries(LAW, "S1")) != ""


@pytest.mark.parametrize("said", [
    'Section 5 [S1]: "The clerk may fine drivers."', 'Section 5 [S1]: "The clerk may fine drivers" unless the council objects.',
    'Section 5 [S1]: "The clerk may fine drivers," except on holidays.', 'A viral post [S1]: "The clerk may fine drivers."',
    'The court hasn\'t said [S1]: "The clerk may fine drivers."', 'In short [S1]: the clerk may fine drivers.',
    'Section 5 [S1]:\n\n> "The clerk may fine drivers"\n> unless the council objects.\n\nThe mayor spoke. [S2]',
    '### What the post claims [S1]: "The clerk may fine drivers."', '## Sources\n[S1]: The clerk may fine drivers, Town Paper',
])
def test_words_after_a_tag_are_credited_to_no_source(said):
    for sid in ("S1", "S2"):
        assert not any("fine drivers" in e for e in sd.entries(said, sid))


def test_a_quoted_block_still_belongs_to_the_paragraph_that_names_its_source_below_it():
    text = 'The mayor spoke [S2]:\n\n> "He spoke."\n\nThe vote was held. [S3]\n\n> "The council shall vote."\n\nSection 9 of the charter. [S1]'
    assert '> "The council shall vote."' in sd.entries(text, "S1") and sd.entries(text, "S3") == ["The vote was held."]


def test_a_map_note_is_never_joined_over_its_commas():
    book = ["Cebu has 5 schools, 12 clinics in Bohol."]
    assert sd._copied("CEBU HAS 5 SCHOOLS, 12 CLINICS", book) == ""
    # `Cebu` is near enough to the whole stretch, and not to the clinics alone
    near = lambda s, a, b: "Cebu" in s[a:b] or b <= s.index(",")      # noqa: E731
    assert "12 CLINICS" in sd._copied("CEBU HAS 5 SCHOOLS, 12 CLINICS", book, tie=near)


def test_v_and_am_do_not_end_a_sentence_and_a_new_sentence_after_am_does():
    assert sd.parts("In Cruz v. Reyes the court sat at 10 a.m. on Monday.") == [
        "In Cruz v. Reyes the court sat at 10 a.m. on Monday."]
    assert len(sd.parts("He resigned under Article V. The mayor named a judge.")) == 2
    assert len(sd.parts("It shuts at 5 p.m. 3 guards stay.")) == 2 and len(sd.parts("Cruz vs. Reyes was heard.")) == 1
    assert sd.parts("It opens at 10 a.m. The clerk waits.") == ["It opens at 10 a.m.", "The clerk waits."]


def test_a_refused_try_of_a_piece_hears_code_and_checker_together_with_the_source_beside_it():
    d = sd.Design(labels=[sd.Label(source="S2", label="Memorandum No. 2024-026, 9 August 2024")],
                  parts=[sd.Part(kind="cards", script_scenes=[1], cards=[
                      sd.Card(source="S2", rules=["SUBJECT TO AUTHENTICATION"]),
                      sd.Card(source="S2", rules=["BANKS FACE PENALTIES"])])], end_bubble=[])
    code = [p for p in sd.fact_problems(d, long_script(), DOSSIER) if "BANKS FACE" in p]
    assert len(code) == 1
    def check():
        return sd.PlanCheck(verdicts=[sd.Verdict(where=ln["where"], ok=False, why="no") for ln in sd.shown(d)])
    told = sd._heard_in_full(d, code, check, DOSSIER)
    assert told[0] == code[0] and len(told) == 2                      # the line code refused is not refused twice
    assert "SUBJECT TO AUTHENTICATION" in told[1] and "the plan checker refused it: no" in told[1]
    assert sd.COPY_FROM in told[1] and "acceptance is subject to authentication" in told[1]
    again = sd._heard_in_full(d, [sd.brief(told[1])], lambda: pytest.fail("the checker has spoken"), DOSSIER)
    assert again == [told[1]]


@pytest.mark.parametrize("error", [None, RuntimeError("no structured_output"), UsageLimitError("limit")])
def test_the_designer_of_a_piece_is_told_what_the_checker_thinks_of_a_plan_code_refused(error):
    script = long_script()
    f = film(script)
    asked_of, seen = [], []

    class Refused(Calls):
        def call(self, user):
            made = super().call(user)
            asked_of.append(user)
            if len(asked_of) == 1:
                made.labels[0].label = "Bangko Sentral Circular 2025-012"          # refused by code
            return made

        def checker(self, user):
            seen.append(user)
            if len(seen) == 1 and error:
                raise error
            got = super().checker(user)
            if len(seen) == 1:
                for v in got.verdicts:
                    v.ok, v.why = False, "it drops a condition"
            return got

    calls = Refused()
    if isinstance(error, UsageLimitError):
        with pytest.raises(UsageLimitError):
            run_long(script, f, calls)
        return
    assert len(run_long(script, f, calls)) == len(cut(script, f))                  # a failed adviser stops nothing
    assert ("it drops a condition" in asked_of[1]) == (error is None)


def test_the_narration_of_a_sample_is_kept_for_the_ear_when_planning_fails(tmp_path, monkeypatch):
    from tfs import sample

    script = long_script()
    wire(tmp_path, monkeypatch, script)

    def fails(*a, **k):
        raise sd.DesignError("no plan")

    monkeypatch.setattr(sd, "design_long", fails)
    for iid, kept in (("sample-long_form-1", True), ("2026-12-20-long1", False)):
        d = tmp_path / iid
        d.mkdir()
        (d / "dossier.md").write_text(DOSSIER, encoding="utf-8")
        with pytest.raises(sd.DesignError):
            pipeline._scenes_long_video({**long_item(iid), "data": {"sample": kept}, "anchor_at": "2026-12-20T12:00:00+00:00"}, d, script)
        assert (d / "narration.wav").exists() == kept
    assert '"narration.wav"' in Path(sample.__file__).read_text(encoding="utf-8")


def test_pieces_designed_side_by_side_give_the_same_film_and_stop_together(tmp_path):
    script = long_script()
    f = film(script)
    one, three = tmp_path / "one", tmp_path / "three"
    one.mkdir(), three.mkdir()
    alone = run_long(script, f, Calls(), one)
    assert run_long(script, f, Calls(), three, at_once=3) == alone
    assert (one / "scenes_pieces.json").read_text() == (three / "scenes_pieces.json").read_text()

    gate, begun, lock = Barrier(3, timeout=20), [], Lock()

    def together(user):
        with lock:
            begun.append(asked(user)[0][0])
            first = len(begun) <= 3
        if first:
            gate.wait()                                            # breaks unless three pieces are under way at once
        return Calls().call(user)

    calls = Calls()
    calls.call = together
    assert run_long(script, f, calls, at_once=3) == alone


def test_no_piece_starts_after_one_met_the_usage_limit():
    script = long_script()
    f = film(script)
    ids = [p["scenes"][0] for p in run_long(script, f, Calls())]      # and what comes out is the limit itself
    begun, limited = [], Event()

    def call(user):
        first = asked(user)[0][0]
        begun.append(first)
        if first == ids[1]:
            limited.set()
            raise UsageLimitError("limit")
        limited.wait(20)
        time.sleep(0.3)
        return Calls().call(user)

    calls = Calls()
    calls.call = call
    with pytest.raises(UsageLimitError):
        run_long(script, f, calls, at_once=2)
    assert len(ids) > 2 and set(begun) == set(ids[:2])             # the one under way ends, and no other begins


def test_a_piece_held_up_at_its_start_still_reports_the_usage_limit_and_not_a_failure(monkeypatch):
    """Piece 1's thread is held back until piece 2 has met the limit: the film must wait, and is not marked failed."""
    script = long_script()
    f = film(script)
    ids = [p["scenes"][0] for p in run_long(script, f, Calls())]
    limited = Event()

    class Slow(sd.ThreadPoolExecutor):
        def submit(self, fn, make):
            n = self.n = getattr(self, "n", 0) + 1

            def go():
                if n == 1:
                    limited.wait(20)
                    time.sleep(0.3)
                return fn(make)
            return super().submit(go)

    def call(user):
        assert asked(user)[0][0] != ids[0]                         # piece 1 never begins
        limited.set()
        raise UsageLimitError("limit")

    monkeypatch.setattr(sd, "ThreadPoolExecutor", Slow)
    calls = Calls()
    calls.call = call
    with pytest.raises(UsageLimitError):
        run_long(script, f, calls, at_once=2)
