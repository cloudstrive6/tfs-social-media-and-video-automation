"""Night City Diorama, on trial: the plan is timed by code, unbacked words are refused, built items are read before they run,
and the look can only be used by a sample."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest
from test_scene_designer import DOSSIER, LINES, script, timing

from tfs import pipeline
from tfs.agents import city_builder as cb
from tfs.agents import city_designer as cd
from tfs.agents import scene_designer as sd
from tfs.media.city import library, page

HOOK = "Kulang daw ang national ID mo?"
REAL_OPEN_FOR = cd.OPEN_FOR


@pytest.fixture(autouse=True)
def _slow_sample_script(monkeypatch):
    """The sample script's first sentences are long and have no early cut: only the tests of the opening use the real limit."""
    monkeypatch.setattr(cd, "OPEN_FOR", 9.0)
CONE = ("(k, o) => { const g = new k.T.Group(), m = k.mat('#e0662c'); g.add(k.box(4.6, .5, 4.6, m, [0, .25, 0], undefined, .2), "
        "k.cyl(.35, 1.7, 5.4, m, [0, 3.1, 0], undefined, 40)); return g; }")
KIOSK = ("(k, o) => { const g = new k.T.Group(); g.add(k.box(16, 9, 8, k.mat(k.C.cream), [0, 4.5, 0], undefined, .3), "
         "k.hip(18, 10, 6, 3, 4, k.mat(k.C.red), 9), k.box(4, 6, .4, k.mat(k.C.wood), [0, 3, 4.1], undefined, .1)); return g; }")


def good() -> cd.CityDesign:
    T, S = cd.Thing, cd.CityShot
    return cd.CityDesign(labels=[sd.Label(source="S1", label="Memorandum No. 2025-012, 6 April 2025"), sd.Label(source="S2", label="Memorandum No. 2024-026"),
                                 sd.Label(source="S3", label="Manual of Regulations Section 921")],
                         shots=[S(script_scene=1, role="money", place="office", camera="crash", source="S1", things=[T(kind="id_card", text="NATIONAL ID"), T(kind="person")]),
                                S(script_scene=2, role="gap", place="desk", camera="whip", source="S1", things=[T(kind="document", text="MEMO")]),
                                S(script_scene=3, role="stakes", place="bank", camera="drop", source="S1", things=[T(kind="document", text="MEMO", lines="valid and sufficient proof of identity"), T(kind="person")]),
                                S(script_scene=3, cue="proof of identity", place="home", camera="push", source="S1", move=[-20, 20, 10, 14, 1.2, 1.0],
                                  things=[T(kind="id_card", text="NATIONAL ID")]),
                                S(script_scene=4, place="office", camera="slide", source="S2", things=[T(kind="padlock", action="close")]),
                                S(script_scene=4, cue="Pangatlo", place="rooftop", camera="push", source="S3", things=[T(kind="receipt", text="ID")]),
                                S(script_scene=5, place="street", camera="push", source="S1", things=[T(kind="person"), T(kind="id_card", text="NATIONAL ID")]),
                                S(script_scene=6, place="home", camera="orbit", source="S1", things=[T(kind="phone", text="ID")]),
                                S(script_scene=6, cue="dapat mong malaman", place="street", camera="wide", source="S1")], keys=["valid"])


def _plan(d=None, extra=None):
    words, starts, total = timing()
    return cd.make_plan(d or good(), script(), words, starts, total, "sample-city", HOOK, extra or {})


def test_the_fixture_plan_passes_every_code_check():
    assert cd.shape_problems(good(), script(), {}) == []
    assert cd.fact_problems(good(), script(), DOSSIER, HOOK) == []
    plan, problems = _plan()
    assert problems == [], problems
    shots = plan["shots"]
    assert shots[0]["t0"] == 0 and shots[-1]["t1"] == plan["duration"]
    assert all(a["t1"] == b["t0"] for a, b in zip(shots, shots[1:]))
    assert all(s["t0"] <= o["in_t"] <= o["act_t"] < s["t1"] for s in shots for o in s["objects"])
    assert all(s["source"] for s in shots)


def test_captions_hold_every_spoken_word_once_and_never_overlap():
    plan, _ = _plan()
    shown = [w["w"] for c in plan["captions"] for ln in c["lines"] for w in ln]
    assert shown == " ".join(LINES).split()
    assert all(a["off"] == b["on"] and len(a["lines"]) <= 2 for a, b in zip(plan["captions"], plan["captions"][1:]))


@pytest.mark.parametrize("change, said", [
    (lambda d: setattr(d.shots[1], "place", "volcano"), "not a place in the library"),
    (lambda d: setattr(d.shots[1], "source", "S9"), "has no label"),
    (lambda d: setattr(d.shots[1].things[0], "label", "FREE FOR 90 DAYS"), "90"),
    (lambda d: setattr(d.shots[2].things[0], "lines", "valid proof of identity in all"), "copied"),
    (lambda d: setattr(d.shots[1].things[0], "kind", "volcano"), "not an object in the library"),
    (lambda d: setattr(d.shots[3], "move", [90, 0, 10, 10, 1, 1]), "six numbers"),
    (lambda d: (setattr(d.shots[1], "place", "office"), setattr(d.shots[1], "camera", "crash")), "same place and camera"),
    (lambda d: setattr(d.shots[8], "script_scene", 5) or setattr(d.shots[7], "script_scene", 5), "cover every script scene"),
])
def test_a_plan_that_breaks_a_rule_is_refused(change, said):
    d = good()
    change(d)
    assert any(said in p for p in [*cd.shape_problems(d, script(), {}), *cd.fact_problems(d, script(), DOSSIER, HOOK)])


def test_a_cue_the_narrator_does_not_say_is_refused():
    d = good()
    d.shots[3].cue = "hindi ito sinabi"
    assert any("does not say" in p for p in _plan(d)[1])


@pytest.mark.parametrize("bad", ["fetch('x')", "window.x = 1", "k['constructor']", "new k.T.TextureLoader()", "while (1) {}", "Math.random()", "g.add(k.plate(2, 1, 'VOTE'))",
                                 "for (let i = 0; i < 100000; i++) {}", "import('x')", "document.title", "k.T.Object3D.constructor", "`x`.length; // hi"])
def test_code_that_could_leave_the_page_or_write_words_is_never_run(bad):
    assert cb.code_problems(CONE, "object") == [] and cb.code_problems(KIOSK, "place") == []
    assert cb.code_problems(CONE.replace("return g;", bad + "; return g;"), "object")


def _new(kind="object"):
    return cd.NewItem(name="road_cone", type=kind, about="a traffic cone", brief="orange", stand_in="signpost" if kind == "object" else "bank")


def test_a_new_item_has_three_tries_and_only_a_passed_one_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "data_dir", lambda: tmp_path / "data")
    drawn = lambda plan, project, times, out: ([tmp_path / "a.jpg"], [])    # noqa: E731
    asked = []

    def call(user):
        asked.append(json.loads(user))
        return cb.Built(code=CONE)

    assert cb.build(_new(), tmp_path / "x", call, lambda u, i: cb.Verdict(ok=False, problems=["looks like a tent"]), drawn) is None
    assert len(asked) == cb.TRIES == 3 and asked[1]["problems"] == ["looks like a tent"] and "road_cone" not in library.built()
    got = cb.build(_new(), tmp_path / "x", call, lambda u, i: cb.Verdict(ok=True), drawn)
    assert got["passed"] and library.built()["road_cone"]["code"] == CONE and "road_cone" in library.catalogue()["objects"]


def test_an_item_that_cannot_be_built_gives_way_to_its_stand_in(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "data_dir", lambda: tmp_path / "data")
    d = good()
    d.shots[1].things = [cd.Thing(kind="road_cone")]
    d.new = [_new()]
    ok = lambda user: sd.PlanCheck(verdicts=[sd.Verdict(where=ln["where"], ok=True, why="") for ln in json.loads(user)["lines"]])    # noqa: E731
    monkeypatch.setattr(cd, "look", lambda *a: [])
    words, starts, total = timing()
    for made, kind in ((None, "signpost"), ({"name": "road_cone", "type": "object", "about": "x", "code": CONE}, "road_cone")):
        plan, _ = cd.design({"id": "sample-city"}, script(), DOSSIER, words, starts, total, HOOK, tmp_path, call=lambda u: copy.deepcopy(d), check=ok,
                            judge=None, build=lambda new, work, made=made: made)
        assert plan["shots"][1]["objects"][0]["kind"] == kind and [m["name"] for m in plan["made"]] == ([] if made is None else ["road_cone"])


def test_a_thing_right_in_all_but_its_words_is_kept_with_a_label(tmp_path, monkeypatch):
    from tfs.agents import city_builder as cb
    monkeypatch.setattr(library, "data_dir", lambda: tmp_path / "data")
    small = [{"t": 1, "found": ["the words on road_cone are 9 pixels tall and need 34: a larger plate, fewer letters or fewer objects"]}]
    seen = []
    def call(u):
        seen.append(json.loads(u))
        return cb.Built(code=CONE if not seen[-1]["has_text"] else CONE.replace("return g;", "g.add(k.plate(5, 2, o.text)); return g;"))
    got = cb.build(_new().model_copy(update={"has_text": True}), tmp_path / "w", call=call, judge=lambda u, p: cb.Verdict(ok=True),
                   draw=lambda plan, work, times, out: ([out / "a.jpg"], small if "o.text" in plan["made"][0]["code"] else []))
    assert got and got["has_text"] is False and [x["has_text"] for x in seen] == [True, True, False]
    d = good()
    d.shots[1].things = [cd.Thing(kind="square_meter_mark", label="ONE SQUARE METER")]
    assert cd.without_new(d, {"square_meter_mark": "house"}).shots[1].things[0].label == ""


def test_a_person_feels_more_than_one_thing_in_a_short():
    d = good()
    for s in d.shots:
        s.things = [cd.Thing(kind="person", action="worry")]
    said = lambda: [p for p in cd.shape_problems(d, script(), {}) if "nearly the same thing" in p]    # noqa: E731
    assert len(d.shots) > 4 and said()
    for s, a in zip(d.shots, ("walk", "look_down", "worry", "stunned", "slump")):
        s.things[0].action = a
    assert not said()
    held = {"plot": {"name": "plot", "type": "object", "about": "x", "code": "(k, o) => { const p = k.person('staff'); return p; }"}}
    assert "stunned" in library.catalogue(held)["objects"]["plot"]["own_actions"]


def test_the_same_person_never_stands_in_a_picture_twice():
    d, plot = good(), {"square_plot": {"name": "square_plot", "type": "object", "about": "x", "code": "(k, o) => { const g = new k.T.Group(); g.add(k.person('staff')); return g; }"}}
    d.shots[1].things = [cd.Thing(kind="square_plot"), cd.Thing(kind="person", action="worry")]
    assert any("a second time" in p for p in cd.shape_problems(d, script(), plot))
    d.shots[1].things.pop()
    assert cd.has_person("square_plot", plot) and not cd.has_person("square_plot", {}) and cd.has_person("family", None)
    assert not any("a second time" in p for p in cd.shape_problems(d, script(), plot))
    assert "lies flat and is seen from its edge" in (Path(cd.__file__).parents[3] / "engine/runtime/city/city.js").read_text(encoding="utf-8")


def test_more_than_four_new_items_are_refused():
    d = good()
    d.new = [_new().model_copy(update={"name": n * 3}) for n in "abcde"]
    assert any("at most 4" in p for p in cd.shape_problems(d, script(), {}))
    d.new = d.new[:4]
    assert not any("at most 4" in p for p in cd.shape_problems(d, script(), {}))


def test_four_new_items_is_the_limit_of_the_whole_video_and_a_failed_one_is_not_asked_again(tmp_path, monkeypatch):
    import threading
    import time
    monkeypatch.setattr(library, "data_dir", lambda: tmp_path / "data")
    looks, asked, left, busy, most, gate = iter([["shot 1: seen on its picture: wrong"], []]), [], [], [], [], threading.Lock()
    monkeypatch.setattr(cd, "look", lambda *a: next(looks, []))
    ok = lambda user: sd.PlanCheck(verdicts=[sd.Verdict(where=ln["where"], ok=True, why="") for ln in json.loads(user)["lines"]])    # noqa: E731

    def call(user):
        left.append(json.loads(user)["most_new_items"])
        d = good()
        if len(left) < 3:
            names = ["aaa", "bbb", "ccc"] if len(left) == 1 else ["aaa", "ddd", "eee"]
            d.new = [_new().model_copy(update={"name": n}) for n in names]
            for s, n in zip((1, 4, 7), names):
                d.shots[s].things = [cd.Thing(kind=n)]
        return d

    def build(new, work):
        with gate:
            asked.append(new.name)
            busy.append(1)
            most.append(len(busy))
        time.sleep(0.05)
        with gate:
            busy.pop()
        return None
    words, starts, total = timing()
    seen = []
    monkeypatch.setattr(cd.log, "warning", lambda *a: seen.append(a[0] % a[1:]))
    cd.design({"id": "sample-city"}, script(), DOSSIER, words, starts, total, HOOK, tmp_path, call=call, check=ok, judge=None, build=build)
    assert sorted(asked) == ["aaa", "bbb", "ccc"] and left == [4, 1, 1] and max(most) == 2
    assert any("only 1 more" in x and "could not be built" in x for x in seen)


def test_only_the_shots_that_changed_are_drawn_again():
    a, b = _plan()[0], _plan()[0]
    b["shots"][4]["camera"] = "orbit"
    changed = [i for i, (x, y) in enumerate(zip(page._keys(a), page._keys(b))) if x["key"] != y["key"]]
    assert changed == [4]


def test_the_look_is_for_samples_only(tmp_path, monkeypatch):
    monkeypatch.setenv("TFS_SAMPLE_FORMAT", "city")
    assert not pipeline._use_city({"id": "v-1", "kind": "vertical"}, tmp_path)
    assert not pipeline._use_city({"id": "sample-1", "kind": "long_form"}, tmp_path)
    assert "city" not in getattr(pipeline, "SHORT_LOOKS", ())


def test_words_refused_again_and_again_come_off_the_screen_and_the_rest_is_checked_again(tmp_path, monkeypatch):
    monkeypatch.setattr(cd, "look", lambda *a: [])
    words, starts, total = timing()
    asked, seen = [], []

    def check(user):
        body = json.loads(user)
        seen.append(body)
        return sd.PlanCheck(verdicts=[sd.Verdict(where=ln["where"], ok="lines" not in ln["where"], why="it drops the condition") for ln in body["lines"]])

    def call(user):
        asked.append(json.loads(user))
        return copy.deepcopy(good())

    plan, made = cd.design({"id": "sample-city"}, script(), DOSSIER, words, starts, total, HOOK, tmp_path, call=call, check=check, judge=None, build=None)
    assert len(asked) == cd.DROP + 1 and len(seen) == cd.DROP + 2                # the plan that is left was checked once more
    assert seen[-1]["removed"] == ["shot 3 object 1 (document) lines"] and "removed" not in seen[0]
    assert made.shots[2].things[0].lines == "" and made.shots[2].things[0].text == "MEMO" and plan["shots"][2]["objects"][0]["lines"] == []
    assert len([p for p in asked[2]["problems_with_your_last_plan"] if p.startswith("try 1")]) == 1    # earlier refusals are remembered


def test_nothing_but_a_line_a_label_or_a_stamp_is_ever_taken_off():
    d = good()
    d.shots[4].things[0] = cd.Thing(kind="padlock", action="stamp", stamp="VALID", label="ID")
    made, gone = cd.without_refused(d, ["shot 5 object 1 (padlock) stamp ('VALID'): no", "shot 5 object 1 (padlock) label ('ID'): no"])
    assert (made.shots[4].things[0].stamp, made.shots[4].things[0].action, made.shots[4].things[0].label) == ("", "land", "") and len(gone) == 2
    for other in ("shot 3 ('the picture'): it misleads", "shot 3 object 1 (document) text ('MEMO'): no", "shot 3 lasts 9 s", "label for S1 ('x'): no"):
        assert cd.without_refused(d, ["shot 5 object 1 (padlock) label ('ID'): no", other]) is None


def test_small_slips_are_put_right_without_a_new_plan():
    d = good()
    d.labels[0].label = "Memorandum No. 2025-012, s. 1999, 6 April 2025"
    d.shots[7].things[0].action = "walk"                                        # a phone cannot walk
    made = cd.tidy(d, script(), DOSSIER, {})
    assert made.labels[0].label == "Memorandum No. 2025-012, 6 April 2025" and made.shots[7].things[0].action == "land"
    assert cd.shape_problems(made, script(), {}) == [] and cd.fact_problems(made, script(), DOSSIER, HOOK) == []


def test_a_busy_computer_does_not_cost_the_builder_a_try(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "data_dir", lambda: tmp_path / "data")
    asked, drawn = [], []

    def draw(plan, project, times, out):
        drawn.append(1)
        if len(drawn) == 1:
            raise page.PageSlow("not in time")
        return [tmp_path / "a.jpg"], []

    assert cb.build(_new(), tmp_path / "x", lambda u: asked.append(u) or cb.Built(code=CONE), lambda u, i: cb.Verdict(ok=True), draw)
    assert len(asked) == 1 and len(drawn) == 2


def test_a_list_of_colours_is_fine_and_a_property_read_by_name_is_not():
    code = "(k, o) => { const g = new k.T.Group(), c = ['#fff', '#000']; g.add(k.box(1, 1, 1, k.mat(c[0]))); return g; }"
    assert cb.code_problems(code, "object") == []
    assert cb.code_problems(code.replace("k.mat(", "k['ma' + 't']("), "object") and cb.code_problems(code.replace("k.mat(", "k [ 'mat' ]("), "object")


def test_the_page_may_not_run_text_as_code_or_reach_the_network():
    said = (page.RUNTIME / "page.html").read_text(encoding="utf-8")
    assert "connect-src 'none'" in said and "unsafe-eval" not in said


def test_a_clock_shows_the_hour_it_was_given_whatever_else_the_plan_says():
    for end in (1, 5, 12):
        d = good()
        d.shots[7].things[0] = d.shots[7].things[0].model_copy(update={"kind": "clock", "action": "land", "start": 5, "end": end, "text": ""})
        plan, _ = _plan(d)
        assert plan["shots"][7]["objects"][0]["text"] == "5:00"


def test_the_film_review_sees_every_shot_once_its_marks_have_landed(tmp_path):
    from tfs import qa
    thing = {"kind": "gate", "in_t": 2.0, "act_t": 4.6, "action": "cross", "label": "", "text": "SCHOOL"}
    shots = [{"place": "school", "t0": 0.0, "t1": 2.0, "script_scene": 1, "objects": []},
             {"place": "school", "t0": 2.0, "t1": 5.0, "script_scene": 1, "objects": [thing]}]
    (tmp_path / "city.json").write_text(json.dumps({"shots": shots}), encoding="utf-8")
    seen = qa.city_frames(tmp_path)
    assert [(a, b) for a, b, _, _ in seen] == [(1, 1), (1, 2)]
    assert seen[1][2] == (3.0, 4.85) and "gate (cross), SCHOOL" in seen[1][3]["meant_to_show"]
    assert qa.city_frames(tmp_path / "none") == []


def _shot(kind="signpost", **k):
    d = good()
    d.shots[4].things = [cd.Thing(kind=kind, **k)]
    return d


def test_a_thing_the_narrator_says_is_absent_is_crossed_as_the_word_is_said():
    said = [{"w": w, "t0": 10 + i * 0.4} for i, w in enumerate("Pero baha lang at walang signal, hindi automatic yon.".split())]
    board = cd.Thing(kind="signpost", text="SIGNAL", action="cross", action_cue="hindi automatic")
    assert cd.absent_at(board, said, 10, 14) == said[4]["t0"]
    assert cd.absent_at(cd.Thing(kind="gate", text="SCHOOL"), said, 10, 14) is None
    assert cd.absent_at(board, said, 12.3, 14) is None                          # said in another shot


def test_an_absent_thing_is_crossed_out_at_once(monkeypatch):
    seen = {}
    monkeypatch.setattr(cd, "absent_at", lambda o, words, t0, t1: t0 + 0.1 if o.kind == "signpost" else None)
    plan, problems = _plan(_shot(text="ID"))                 # never refused eight times over: the code crosses it out itself
    assert not any("not there" in p for p in problems) and plan["shots"][4]["objects"][0]["action"] == "cross"
    assert _plan(_shot(text="NO ID"))[0]["shots"][4]["objects"][0]["action"] != "cross"
    plan, problems = _plan(_shot(text="ID", action="cross"))
    seen = plan["shots"][4]["objects"][0]
    assert not any("not there" in p for p in problems) and seen["act_t"] - plan["shots"][4]["t0"] <= 0.1


def test_spelled_out_letters_are_joined_in_the_captions():
    words = [{"w": w, "t0": i * 0.3} for i, w in enumerate("Tanungin mo ang L-G-U mo.".split())]
    shown = [w["w"] for c in cd.captions(words, [], 3) for ln in c["lines"] for w in ln]
    assert shown == ["Tanungin", "mo", "ang", "LGU", "mo."]


def test_a_board_has_rows_that_are_checked_like_any_other_words():
    d = _shot("board", text="ID", rows=["ID: 90 DAYS FREE", "MEMO: ID"])
    assert cd.shape_problems(d, script(), {}) == []
    assert any("90" in p for p in cd.fact_problems(d, script(), DOSSIER, HOOK))
    for bad in ({"rows": []}, {"rows": ["ONE"]}, {"rows": ["A: B: C", "D"]}, {"rows": ["X" * 40, "D"]}):
        assert cd.shape_problems(_shot("board", text="ID", **bad), script(), {})
    assert cd.shape_problems(_shot("signpost", text="ID", rows=["A", "B"]), script(), {})


def test_another_town_is_drawn_as_another_place_and_only_where_that_makes_sense():
    d = good()
    d.shots[2].elsewhere = True                                                 # a bank
    assert cd.shape_problems(d, script(), {}) == [] and _plan(d)[0]["shots"][2]["elsewhere"] is True
    d.shots[1].elsewhere = True                                                 # a desk
    assert any("elsewhere" in p for p in cd.shape_problems(d, script(), {}))


def test_a_rule_said_incompletely_is_mended_checked_again_and_never_voiced_if_it_stays(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS

    from tfs.agents import writers
    from tfs.models import HookReview
    hook = HookReview.model_construct(on_screen_hook_text="OLD")
    fixed = script().model_copy(deep=True)
    fixed.scenes[0].text = "Mended."
    told, status = [], []
    monkeypatch.setattr(writers, "fact_check", lambda s, d, k, h, rules, f=None, *, city: told.append(rules) or NS(script=fixed, on_screen_hook_text="NEW", verdict="pass"))
    monkeypatch.setattr(writers, "narration_edit", lambda s: s)
    monkeypatch.setattr(pipeline, "_gate", lambda item, fc: True)
    monkeypatch.setattr(pipeline.db, "set_status", lambda *a, **k: status.append(a))
    monkeypatch.setattr(pipeline.notify, "send", lambda *a, **k: None)
    monkeypatch.setattr(writers, "rule_problems", lambda s, d, h, before, f=None: [] if s.scenes[0].text == "Mended." else ["leaves out rain warnings"])
    monkeypatch.setattr(writers, "story_problems", lambda s, d="", f=None: [])
    item = {"id": "sample-1", "kind": "vertical", "data": {}}
    got, h = pipeline._whole_rules(item, tmp_path, DOSSIER, script(), hook)
    assert got.scenes[0].text == "Mended." and h.on_screen_hook_text == "NEW" and told == [["round 1: leaves out rain warnings"]]
    monkeypatch.setattr(writers, "rule_problems", lambda *a: pytest.fail("a script that passed is not checked twice"))
    assert pipeline._whole_rules(item, tmp_path, DOSSIER, script(), hook)[0].scenes[0].text == "Mended."
    (tmp_path / "b").mkdir()
    monkeypatch.setattr(writers, "rule_problems", lambda *a: ["still wrong"])
    assert pipeline._whole_rules(item, tmp_path / "b", DOSSIER, script(), hook) is None and status[-1][1] == "skipped"
    assert "last mend" in told[-1][-1] and not any("last mend" in r for r in told[-2])


def test_a_second_reading_is_told_what_was_mended(monkeypatch):
    from tfs.agents import writers
    from tfs.models import RuleCheck, RuleClaim
    asked = []
    monkeypatch.setattr(writers.llm, "structured", lambda a, user, s: asked.append(user) or RuleCheck(rules=[RuleClaim(line="x", claim="x", dossier_cases="x", ok=True)]))
    assert writers.rule_problems(script(), DOSSIER) == [] and writers.rule_problems(script(), DOSSIER, "", ["round 1: leaves out rain"]) == []
    assert "Earlier findings" not in asked[0] and "- round 1: leaves out rain" in asked[1]


@pytest.mark.parametrize("said, current", [("All hold, https://x.ph\nVERDICT: CURRENT", True), ("**EO 130** is newer, https://x.ph\nVERDICT: OUTDATED", False),
                                           ("VERDICT: CURRENT", False), ("", False), ("https://x.ph It holds.", False)])
def test_a_rule_counts_as_current_only_with_a_verdict_and_a_page(monkeypatch, said, current):
    from tfs.agents import writers
    monkeypatch.setattr(writers.llm, "research", lambda *a, **k: said)
    assert writers.still_current({"kind": "vertical", "data": {}}, DOSSIER)[0] is current


def test_research_on_an_old_rule_is_done_again_once_and_else_never_written(tmp_path, monkeypatch):
    from tfs.agents import writers
    status, asked = [], []
    monkeypatch.setattr(pipeline.db, "set_status", lambda *a, **k: status.append(a))
    monkeypatch.setattr(pipeline.notify, "send", lambda *a, **k: None)
    monkeypatch.setattr(writers, "research", lambda item, newer="": asked.append(newer) or "NEW DOSSIER")
    monkeypatch.setattr(writers, "still_current", lambda item, dossier: (dossier == "NEW DOSSIER", "EO 130 is newer"))
    item = {"id": "sample-1", "kind": "vertical", "data": {}}
    assert pipeline._current_rules(item, tmp_path, "OLD") == "NEW DOSSIER" == (tmp_path / "dossier.md").read_text(encoding="utf-8") and asked == ["EO 130 is newer"]
    monkeypatch.setattr(writers, "still_current", lambda *a: pytest.fail("a dossier that passed is not checked twice"))
    assert pipeline._current_rules(item, tmp_path, "NEW DOSSIER") == "NEW DOSSIER"
    (tmp_path / "b").mkdir()
    monkeypatch.setattr(writers, "still_current", lambda *a: (False, "still old"))
    assert pipeline._current_rules(item, tmp_path / "b", "OLD") is None and status[-1][1] == "skipped" and len(asked) == 2


def test_a_rule_check_that_lists_nothing_does_not_pass(monkeypatch):
    from tfs.agents import writers
    from tfs.models import RuleCheck
    monkeypatch.setattr(writers.llm, "structured", lambda *a: RuleCheck(rules=[]))
    assert writers.rule_problems(script(), DOSSIER)


def test_every_board_row_can_be_passed():
    d = _shot("board", text="ID", rows=["ID: 90 DAYS FREE", "MEMO: ID"])
    dark, names = cd.shadow(d)
    lines = [cd._named(ln["where"], names) for ln in cd.sd.shown(dark)]
    assert len(lines) == len(set(lines))
    verdicts = [cd.sd.Verdict(where=w, ok=True, why="") for w in lines]
    assert cd._checked(d, cd.sd.PlanCheck(verdicts=verdicts)) == []


SAID = "Sa Signal No. 1, preschool ang suspendido, sa No. 2 pati elementary at high school, at sa No. 3 pataas, pati college."
LADDER = ["SIGNAL NO. 1: PRESCHOOL", "NO. 2: ELEMENTARY, HIGH SCHOOL", "NO. 3 AND HIGHER: COLLEGE"]


def _said(text=SAID, start=10.0):
    return [{"w": w, "t0": start + i * 0.4} for i, w in enumerate(text.split())]


def test_the_number_of_a_law_does_not_say_that_the_law_is_not_there():
    law = cd.Thing(kind="document", text="EXECUTIVE ORDER NO. 130")
    said = _said("Ayon sa Executive Order No. 130, automatic ang suspension.")
    assert cd.absent_at(law, said, 10, 14) is None
    assert cd.absent_at(cd.Thing(kind="document", text="PERMIT"), _said("There is no permit here."), 10, 14) is not None


def test_a_row_of_a_board_lights_when_it_is_said_and_never_before():
    said = _said()
    at = {w["w"]: w["t0"] for w in said}
    board = cd.Thing(kind="board", text="WIND SIGNAL", rows=LADDER)
    assert cd.row_times(board, said, 10, 20) == [at["1,"], at["2"], at["3"]]
    assert cd.row_times(board, said, 10, at["3"])[2] is None                    # the shot is cut before the third level is said
    board.row_cues = ["preschool ang", "elementary at", "hindi sinabi"]
    assert cd.row_times(board, said, 10, 20) == [at["preschool"], at["elementary"], None]


def test_a_board_with_a_row_nobody_says_is_refused():
    assert any("row 1" in p and "nothing of it is said" in p for p in _plan(_shot("board", text="ID", rows=["VOLCANO: ASH", "MEMO: ID"]))[1])


def test_false_words_are_crossed_almost_at_once():
    shot = _plan(_shot("document", text="MEMO", action="cross"))[0]["shots"][4]["objects"][0]
    assert shot["act_t"] - shot["in_t"] <= cd.CROSS_WITHIN
    d = _shot("document", text="MEMO", action="cross")
    d.shots[2].things = [cd.Thing(kind="document", text="MEMO", action="cross", action_cue="valid at sapat")]
    late = _plan(d)[0]["shots"][2]["objects"][0]
    assert late["act_t"] - late["in_t"] <= cd.CROSS_WITHIN + 1e-6
    d.shots[2].things[0].action = "land"
    free = _plan(d)[0]["shots"][2]["objects"][0]
    assert free["act_t"] - free["in_t"] > cd.CROSS_WITHIN                        # the cue alone would have come too late


def test_a_thing_with_levels_must_be_told_where_to_stop(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "data_dir", lambda: tmp_path / "data")
    gauge = {"rain_gauge": {"type": "object", "about": "x", "moves": True, "levels": 3, "code": CONE}}
    for k, fine in (({"action": "count", "end": 2}, True), ({"action": "count", "end": 4}, False), ({"action": "land"}, False)):
        assert (not any("level" in p for p in cd.shape_problems(_shot("rain_gauge", **k), script(), gauge))) is fine
    assert cb.code_problems(CONE.replace("return g;", "g.position.x = o.to; return g;"), "object", False, 3)       # it never moves
    assert cb.code_problems(CONE, "object", False, 3) and not cb.code_problems(CONE.replace("return g;", "g.act = q => g.position.x = q * o.to; return g;"), "object", False, 3)
    plan, _ = cb._spec({"name": "rain_gauge", "type": "object", "indoors": False, "has_text": False, "levels": 3, "code": CONE})
    assert [o["to"] for s in plan["shots"] for o in s["objects"] if o["kind"] == "rain_gauge"] == [1, 2, 3]


def test_an_item_from_before_levels_were_known_is_built_again(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "data_dir", lambda: tmp_path / "data")
    card = {"name": "rain_gauge", "type": "object", "about": "x", "passed": True, "code": CONE}
    library.keep(card)
    assert "rain_gauge" not in library.built()
    library.keep(card | {"levels": 3})
    assert library.catalogue()["objects"]["rain_gauge"]["levels"] == 3


def test_the_judge_sees_the_start_the_middle_and_the_end_of_every_shot(tmp_path, monkeypatch):
    from PIL import Image
    plan, _ = _plan()
    asked = {}

    def stills(plan, project, times, out):
        asked["times"] = times
        out.mkdir(parents=True, exist_ok=True)
        pictures = [out / f"still-{i:03d}.jpg" for i in range(len(times))]
        for p in pictures:
            Image.new("RGB", (108, 192), (0, 0, 60 + 80 * (pictures.index(p) % 3))).save(p)
        return pictures, [{"t": times[3], "found": ["cut off"]}]

    def judge(user, images):
        asked.update(json.loads(user), images=images)
        return cd.Look(shots=[cd.Seen(shot=n + 1, ok=True) for n in range(len(plan["shots"]))])

    monkeypatch.setattr(page, "stills", stills)
    words, _, _ = timing()
    plan["made"] = [{"name": plan["shots"][4]["objects"][0]["kind"], "levels": 3}]
    plan["shots"][4]["objects"][0]["to"] = 2
    assert cd.look(plan, script(), words, tmp_path, judge) == ["shot 2: cut off"]
    assert len(asked["images"]) == len(plan["shots"]) and Image.open(asked["images"][0]).size == (1644, 960)
    assert [asked["times"][3 * n + 1] for n in range(len(plan["shots"]))] == [round((x["t0"] + x["t1"]) / 2, 3) for x in plan["shots"]]
    first, seen = asked["shots"][0], Image.open(asked["images"][0])
    assert " ".join(first["said_up_to_each_moment"]).split() == first["said"].split()
    assert [round(seen.getpixel((x, 480))[2] / 20) for x in (270, 822, 1374)] == [3, 7, 11] and asked["shots"][4]["objects"][0]["level"] == 2


def test_a_board_stays_for_the_whole_ladder_and_its_rows_wait_for_their_words(monkeypatch):
    d = good()
    d.shots[2:4] = [cd.CityShot(script_scene=3, place="bank", camera="low", source="S1", things=[cd.Thing(kind="board", text="LIST", rows=["ID: A", "MEMO: B"])])]
    words, starts, total = timing()
    a, b = starts[2], starts[3]
    assert cd.LONG < b - a <= cd.LONG_BOARD
    monkeypatch.setattr(cd, "row_times", lambda o, w, t0, t1: [t0 + 1, t0 + 3])
    plan, problems = _plan(d)
    assert problems == [] and [round(x - plan["shots"][2]["t0"], 2) for x in plan["shots"][2]["objects"][0]["rows_t"]] == [0.95, 2.95]
    monkeypatch.setattr(cd, "row_times", lambda o, w, t0, t1: [t0 + 1, t1 - 0.2])
    assert any("before the cut" in p for p in _plan(d)[1])
    d.shots[2].things = [cd.Thing(kind="gavel")]
    assert any("may pass before a cut" in p for p in _plan(d)[1])


def test_rows_wait_for_the_row_above_and_small_words_name_no_level():
    said = _said("May 3 level ito. " + SAID)
    at = {w["w"]: w["t0"] for w in said[4:]}
    assert cd.row_times(cd.Thing(kind="board", text="WIND", rows=LADDER), said, 10, 30) == [at["1,"], at["2"], at["3"]]
    said = _said("Sa yellow, handa. Sa orange, bantay. Sa red, lumikas sa evacuation.")
    rows = ["YELLOW: HANDA", "ORANGE: BANTAY", "RED: LUMIKAS SA EVACUATION"]
    assert cd.row_times(cd.Thing(kind="board", text="RAIN", rows=rows), said, 10, 30) == [said[1]["t0"], said[4]["t0"], said[7]["t0"]]


def test_a_missing_thing_that_starts_with_a_number_is_still_missing():
    assert cd.absent_at(cd.Thing(kind="document", text="13TH MONTH PAY"), _said("Walang 13th month pay dito."), 10, 14) == 10.0


def test_a_thing_with_levels_always_counts_as_moving(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "data_dir", lambda: tmp_path / "data")
    code = CONE.replace("return g;", "g.act = q => { g.position.x = q * o.to; }; return g;")
    got = cb.build(_new().model_copy(update={"levels": 3}), tmp_path / "x", lambda u: cb.Built(code=code, moves=False), lambda u, i: cb.Verdict(ok=True),
                   lambda *a: ([tmp_path / "a.jpg"] * 5, []))
    assert got["moves"] is True and library.catalogue()["objects"]["road_cone"]["own_actions"] == ["count"]


def test_every_picture_carries_the_channels_own_logo_and_handle(tmp_path):
    from tfs.media.mixed import page as paper
    text = page.build(_plan()[0], tmp_path).read_text(encoding="utf-8")
    assert paper.HANDLE in text and 'src="tfs_logo.png"' in text and page.LOGO == paper.LOGO
    assert (tmp_path / "tfs_logo.png").read_bytes() == paper.LOGO.read_bytes()


def test_the_same_picture_twice_is_refused_but_the_end_may_go_back_to_the_start():
    d = good()
    d.shots[4] = d.shots[1].model_copy(update={"script_scene": d.shots[4].script_scene, "cue": d.shots[4].cue, "camera": "orbit"})
    assert any("the same picture as shot 2" in p for p in cd.shape_problems(d, script(), {}))
    d = good()
    first = d.shots[0].things[0]
    d.shots[-1] = d.shots[-1].model_copy(update={"place": d.shots[0].place, "camera": d.shots[0].camera, "things": [first.model_copy()]})
    assert not any("the same picture" in p for p in cd.shape_problems(d, script(), {}))


def test_a_family_that_opens_the_story_comes_back_and_sleeps_in_a_bedroom():
    d = good()
    d.shots[0].things = [cd.Thing(kind="family", action="sleep")]
    d.shots[0].place, d.shots[0].camera = "home", "close"
    said = " ".join(cd.shape_problems(d, script(), {}))
    assert "then forgotten" in said and "use the place `bedroom`" in said
    d.shots[0].place = "bedroom"
    d.shots[4].things = [cd.Thing(kind="family", action="turn_back")]
    d.shots[-1].things = [cd.Thing(kind="family", action="relief")]
    said = " ".join(cd.shape_problems(d, script(), {}))
    assert "forgotten" not in said and "bedroom" not in said


def test_the_bedroom_in_the_library_passes_the_checks_of_a_new_item():
    card = library.built()["bedroom"]
    assert cb.code_problems(card["code"], "place", True) == [] and card["indoors"] is True and "bedroom" in library.catalogue()["places"]


# ---------------------------------------------------------------- the fifth cloud run's lessons (2026-12-28)
def _script(*lines):
    made = script().model_copy(deep=True)
    made.scenes = [made.scenes[0].model_copy(update={"id": n + 1, "text": t}) for n, t in enumerate(lines)]
    return made


def test_a_papers_number_is_taken_out_of_the_voice_by_code():
    from tfs.agents import writers
    said = [s.text for s in writers.unnumbered(_script("Sa Executive Order No. 130, series of 2026, awtomatiko ito. [S4]", "Ayon sa bagong Joint Memorandum Circular No. 01 ng 2026, oo.", "Republic Act No. 9262 ito.")).scenes]
    assert said == ["Sa bagong executive order, awtomatiko ito. [S4]", "Ayon sa bagong joint memorandum circular, oo.", "Republic Act No. 9262 ito."]


def test_a_papers_number_read_aloud_and_a_story_that_asks_nothing_are_sent_back():
    from tfs.agents import writers
    dull = _script("Huwag mo munang gisingin ang anak mo. Bakit?", "Ayon sa Executive Order No. 130, series of 2026, awtomatiko ito. [S1]", "Tingnan mo ang signal.")
    said = " ".join(writers.story_problems(dull))
    assert "scene 2 reads a paper's number" in said and "never asked anything" in said
    good_one = _script("Huwag mo munang gisingin ang anak mo.", "Ayon sa bagong executive order, awtomatiko ito sa lugar ninyo sa Signal No. 1. [S1]",
                       "Signal No. 1, Grade 3 ang anak mo: may pasok ba? Hindi pa awtomatikong suspendido. LGU pa ang magpapasya, hanggang 4:30 ng umaga.", "Tulog lang, anak.")
    assert writers.story_problems(good_one) == []
    law = "shall automatically take effect, without need of further declaration"
    assert "biggest surprise" in " ".join(writers.story_problems(good_one, law))
    good_one.scenes[1].text += " Hindi na kailangan ng anunsyo."
    assert writers.story_problems(good_one, law) == []
    kept, good_one.scenes[2].text = good_one.scenes[2].text, "Signal No. 1, Grade 3 ang anak mo: may pasok ba? Hindi pa awtomatikong suspendido."
    assert "not told what to do" in " ".join(writers.story_problems(good_one))      # a no, and then no decision (2026-12-29)
    good_one.scenes[2].text = kept + " Ayon din ito sa circular ng DepEd."
    assert "told of 2 papers" in " ".join(writers.story_problems(good_one))
    good_one.scenes[2].text = kept + " Kung wala, may pasok."
    assert "cannot tell what is missing" in " ".join(writers.story_problems(good_one))
    good_one.scenes[2].text = kept
    good_one.scenes[1].text = "Awtomatiko ito sa Signal No. 1, hanggang ALS. [S1]"
    assert "only officials use" in " ".join(writers.story_problems(good_one)) and "sa lugar ninyo" in " ".join(writers.story_problems(good_one))
    good_one.scenes[1].text = "Ayon sa bagong executive order, awtomatiko ito sa lugar ninyo sa Signal No. 1. [S1]"
    good_one.scenes[3].text = "Tingnan mo ang signal. Matutulog pa siya."
    assert writers.story_problems(good_one) == []
    good_one.scenes[3].text = "Tingnan ang signal."
    assert "leaves out the person" in " ".join(writers.story_problems(good_one))
    assert "shows no person" in " ".join(writers.story_problems(_script("Wala nang anunsyo.", "May tatlong paraan.", *[s.text for s in good_one.scenes[1:]])))
    good_one.scenes[2].text, good_one.scenes[3].text = "Sakop ang kindergarten.", "May pasok ba ang anak mo?"      # asked at the very end, and never answered
    assert len(writers.story_problems(good_one)) == 1
    assert writers.story_problems(_script("Nanay ka.", "Republic Act No. 9262 ito. Bakit? Kasi ganito.", "Ayos na, nanay.")) == []      # a law people call by its number


def test_how_it_is_told_is_mended_but_never_stops_or_spoils_a_true_script(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS

    from tfs.agents import writers
    from tfs.models import HookReview
    hook, told = HookReview.model_construct(on_screen_hook_text="OLD"), []
    worse = script().model_copy(deep=True)
    worse.scenes[0].text = "Mended and now untrue."
    monkeypatch.setattr(writers, "story_problems", lambda s, d="", f=None: ["asks nothing"])
    monkeypatch.setattr(writers, "fact_check", lambda s, d, k, h, rules, f=None, *, city: told.append(rules) or NS(script=worse, on_screen_hook_text="NEW", verdict="pass"))
    monkeypatch.setattr(writers, "narration_edit", lambda s: s)
    monkeypatch.setattr(pipeline, "_gate", lambda item, fc: True)
    monkeypatch.setattr(writers, "rule_problems", lambda s, d, h, before, f=None: ["untrue"] if "untrue" in s.scenes[0].text else [])
    item = {"id": "sample-1", "kind": "vertical", "data": {}}
    got, h = pipeline._whole_rules(item, tmp_path, DOSSIER, script(), hook)
    assert got.scenes[0].text == script().scenes[0].text and h.on_screen_hook_text == "OLD"
    assert told == [["asks nothing"], ["round 2: untrue", "asks nothing"]]      # one try to put the mend right before the true script stands
    second = script().model_copy(deep=True)
    second.scenes[0].text = "Mended and true."
    monkeypatch.setattr(writers, "fact_check", lambda s, d, k, h, rules, f=None, *, city: told.append(rules) or NS(script=second if "untrue" in s.scenes[0].text else worse, on_screen_hook_text="NEW", verdict="pass"))
    (tmp_path / "c").mkdir()
    assert pipeline._whole_rules(item, tmp_path / "c", DOSSIER, script(), hook)[0].scenes[0].text == "Mended and true."
    told.clear()
    (tmp_path / "b").mkdir()
    monkeypatch.setattr(writers, "rule_problems", lambda *a: [])
    assert pipeline._whole_rules(item, tmp_path / "b", DOSSIER, script(), hook)[1].on_screen_hook_text == "NEW" and len(told) == pipeline.STYLE_FIXES


def test_a_good_draft_is_kept_when_one_more_does_not_tell_it_better(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS

    from tfs.agents import writers
    asked, scores = [], iter([(9, 9), (1, 1), (1, 1)])
    monkeypatch.setattr(pipeline, "_use_city", lambda item, d: True)
    monkeypatch.setattr(writers, "focus", lambda i, d: focus())
    monkeypatch.setattr(pipeline, "cached", lambda f, m, make: make())
    monkeypatch.setattr(pipeline.db, "count_before", lambda *a: 0)
    monkeypatch.setattr(pipeline.relative_day, "begin", lambda d: None)
    monkeypatch.setattr(pipeline.relative_day, "judged", lambda d: False)
    monkeypatch.setattr(writers, "spoken_words", lambda s: 60)
    monkeypatch.setattr(writers, "max_words", lambda k: 90)
    monkeypatch.setattr(writers, "min_words", lambda k: 0)
    monkeypatch.setattr(writers, "story_problems", lambda s, d="", f=None: ["asks nothing"])
    monkeypatch.setattr(writers, "write_script", lambda item, d, i, feedback: asked.append(feedback) or script())

    def hooked(item, draft):
        a, b = next(scores)
        return NS(script=f"draft {len(asked)}", hook_score=a, retention_score=b, fixes=[], on_screen_hook_text="X")

    monkeypatch.setattr(writers, "hook_pass", hooked)
    got = pipeline._script({"id": "sample-1", "kind": "vertical", "data": {}}, tmp_path, DOSSIER)
    assert got[0] == "draft 1" and "asks nothing" in asked[1]


def test_a_sign_keeps_the_limit_the_narrator_says():
    on = _said("sa Signal No. 1, kindergarten pababa lang ang suspendido. Sa Signal No. 3 pataas, pati college. Mayor ang magpapasya.")
    assert cd.limits_missing("KINDERGARTEN", on) == ["pababa", "lang"]
    assert cd.limits_missing("KINDERGARTEN AND BELOW", on) == ["lang"] and cd.limits_missing("KINDERGARTEN AND BELOW ONLY", on) == []
    assert cd.limits_missing("SIGNAL 3: COLLEGE TOO", on) == ["pataas"] and cd.limits_missing("SIGNAL 3 AND UP: COLLEGE TOO", on) == []
    assert cd.limits_missing("SIGNAL 1", on) == [] and cd.limits_missing("MAYOR", on) == []
    words, starts, total = timing()
    i = next(i for i, w in enumerate(words) if w["t0"] >= starts[3] + 0.2)
    words = [dict(w) for w in words]
    words[i]["w"], words[i + 1]["w"] = "memo", "lang"
    assert any("leaves out the limit" in p for p in cd.make_plan(_shot("document", text="MEMO"), script(), words, starts, total, "x", HOOK, {})[1])


def test_the_words_of_a_whole_sign_are_backed_when_the_narrator_says_the_limit():
    lines = [s.text for s in script().scenes]
    d = _shot("signpost", text="MEMO AND BELOW ONLY")
    assert cd.fact_problems(d, script(), DOSSIER, HOOK) != []
    lines[4] = "Memo pababa lang. " + lines[4]
    assert cd.fact_problems(d, _script(*lines), DOSSIER, HOOK) == []
    d.shots[4].things[0].text = "MEMO AND UP"
    assert cd.fact_problems(d, _script(*lines), DOSSIER, HOOK) != []            # the other limit is still made up


def test_a_board_holds_every_level_already_named_and_earlier_ones_are_lit_from_the_start():
    said = _said("Sa Signal No. 1, kindergarten ang suspendido. Sa Signal No. 2, pati elementary. Sa Signal No. 3 pataas, pati college.")
    two, t0 = [w["t0"] for w in said if w["w"] == "Signal"][1], None
    board = cd.Thing(kind="board", text="WIND SIGNAL", rows=["SIGNAL 1: KINDERGARTEN", "SIGNAL 2: ELEMENTARY TOO", "SIGNAL 3 AND UP: COLLEGE TOO"])
    t0 = two - 0.45
    got = cd.row_times(board, said, t0, 60)
    assert got[0] == t0 and got[1] > t0 and got[2] > got[1]
    assert cd.row_times(board.model_copy(update={"rows": ["SIGNAL 1: SENIOR HIGH", *board.rows[1:]]}), said, t0, 60)[0] is None      # its number was said, its own words never
    everything = " ".join(w["w"] for w in said)
    assert cd.levels_left_out(board, everything) == []
    board.rows = board.rows[1:]
    assert cd.levels_left_out(board, everything) == ["SIGNAL 1"]
    board.rows = ["ORANGE: ELEMENTARY", "RED: COLLEGE"]
    assert cd.levels_left_out(board, everything) == []


def test_no_word_is_left_alone_in_a_caption():
    text = "Kaya, tingnan mo muna bukas ang babala ng PAGASA. Huwag mo munang gisingin nang maaga ang bunso mong anak bukas mo. Oo."
    got = [" ".join(w["w"] for ln in c["lines"] for w in ln) for c in cd.captions(_said(text), [], 60)]
    assert " ".join(got) == text and got[-1] == "Oo." and all(len(c.split()) > 1 for c in got[:-1])
    assert all(len(" ".join(w["w"] for w in ln)) <= cd.CAPTION for c in cd.captions(_said(text), [], 60) for ln in c["lines"])


def test_a_family_ends_relieved_and_the_camera_does_not_always_push():
    d = good()
    d.shots[0].things, d.shots[0].place, d.shots[2].things = [cd.Thing(kind="family", action="sleep")], "bedroom", [cd.Thing(kind="family", action="ask")]
    d.shots[-1] = d.shots[-1].model_copy(update={"camera": "close", "things": [cd.Thing(kind="family", action="worry")]})
    assert any("shows them relieved" in p for p in cd.shape_problems(d, script(), {}))
    kept, d.shots[-1].things = d.shots[-1].things, []
    assert any("a stranger" in p for p in cd.shape_problems(d, script(), {}))
    d.shots[-1].things = kept
    d.shots[-1].things[0].action = "relief"
    assert not any("relieved" in p or "push in" in p for p in cd.shape_problems(d, script(), {}))
    for s in d.shots:
        s.camera, s.move = "push", []
    assert any("push in" in p for p in cd.shape_problems(d, script(), {}))


def test_a_cut_is_silent_and_a_sound_is_heard_only_when_something_moves():
    import numpy as np

    from tfs.media import sfx_v2
    from tfs.media.city import sound
    d = good()
    d.shots[0].things.pop(), d.shots[2].things.pop()
    plan, _ = _plan(d)
    heard = cd.cues(plan)
    assert [c["sound"] for c in heard] == ["lock", "land", "buzz"]              # nine shots, eight cuts, and three things that move
    lock = next(s for s in plan["shots"] if any(o["kind"] == "padlock" for o in s["objects"]))
    assert lock["t0"] < heard[0]["t0"] < lock["t1"]
    cues, track, reveals = sfx_v2.build_cues(heard, plan["duration"])
    assert [c[1] for c in cues] == ["lock", "land", "buzz"] and not reveals and not track[: int((heard[0]["t0"] - 0.01) * sfx_v2.SR)].any()
    assert set(sound.MAKE) == set(sound.UNDER)
    for name, under in sound.UNDER.items():                                     # heard under a voice, and never over it
        x = sound.make(name, 1.2)
        loud = max(np.sqrt((x[i:i + 2400] ** 2).mean()) for i in range(0, max(1, len(x) - 2400), 240))
        far = sound.VOICE - 20 * np.log10(loud * sfx_v2.SFX_BUS * (1 - sfx_v2.SFX_DUCK))
        assert np.isfinite(x).all() and np.abs(x).max() <= 0.351 and abs(far - under) < 4, name
    t = np.arange(4 * sfx_v2.SR) / sfx_v2.SR
    loud, soft = (np.concatenate([a * np.sin(2 * np.pi * 200 * t), np.zeros(sfx_v2.SR)]) for a in (0.5, 0.05))
    assert abs(sound.to_voice(loud) / sound.to_voice(soft) - 10) < 0.1 and sound.to_voice(np.zeros(9)) == 1.0


def test_every_action_the_planner_may_name_is_drawn_by_the_page():
    source = (library.ROOT / "engine/runtime/city/props.js").read_text(encoding="utf-8")
    for kind, (_, own) in library.OBJECTS.items():
        assert re.search(rf"\b{kind}\b", source[source.index("export const PROPS"):]), kind
        assert all(f"{a}:" in source + (library.ROOT / "engine/runtime/city/kit.js").read_text(encoding="utf-8") for a in own if a != "count"), kind


def test_letters_a_little_too_small_are_enlarged_by_code_and_cost_no_try(tmp_path, monkeypatch):
    from types import SimpleNamespace as N
    from tfs.agents import city_builder as cb
    monkeypatch.setattr(cb.library, "keep", lambda item: None)
    monkeypatch.setattr(cb, "code_problems", lambda *a: [])
    code, calls, drawn = "const p = k.plate(3.6, 1.4, o.text);", [], []

    def draw(plan, w, times, out):
        drawn.append(w)
        wide = float(cb.PLATE.search(plan["made"][0]["code"])[2])
        return [tmp_path / "a.png"], [{"t": 0, "found": [] if wide > 4.6 else ["the words on mast are 30 pixels tall and need 34: a larger plate"]}]
    new = N(name="mast", type="object", indoors=False, about="", has_text=True, levels=0, brief="")
    got = cb.build(new, tmp_path / "w", call=lambda u: calls.append(u) or N(code=code, moves=False), judge=lambda u, p: N(ok=True, problems=[]), draw=draw)
    assert got and len(calls) == 1 and len(drawn) == 3 and "k.plate(5.8" in got["code"]
    assert cb.larger_plate(code, ["the words on mast are 30 pixels tall and need 34", "it stands in the ground"]) == ""      # another fault too: back to the builder
    assert cb.larger_plate(code, ["the words on mast are 12 pixels tall and need 34"]) == ""


def test_a_warning_that_is_named_fills_its_gauge_and_a_board_does_not_say_no_twice():
    def first(**k):
        return next(o for s in _plan(_shot(**k))[0]["shots"] for o in s["objects"] if o["kind"] == k["kind"])
    assert first(kind="gauge", text="ORANGE")["action"] == "pass_line"                  # a stand-in lands, and would stand there empty
    assert first(kind="gauge", text="RAINFALL")["action"] == "land"
    assert first(kind="gauge", text="RED", action="stop_below")["action"] == "stop_below"
    assert first(kind="board", text="SIGNAL NO.", rows=["1: ID", "NO. 2: MEMO"])["rows"] == ["1: ID", "2: MEMO"]
    assert first(kind="board", text="ID", rows=["ID: ONE", "NO. 2: MEMO"])["rows"] == ["ID: ONE", "NO. 2: MEMO"]


def test_two_towns_need_two_different_signs():
    assert not [p for p in cd.shape_problems(_shot("two_towns", text="ID / MEMO", action="differ"), script(), {}) if "two_towns" in p]
    assert not any("characters" in p for p in cd.shape_problems(_shot("two_towns", text="CLASSES SUSPENDED / NOT SUSPENDED"), script(), {}))
    for bad in ("ID", "ID / ID", "ID / ", "A / B / C", "X" * 21 + " / ID"):
        assert any("two different signs" in p for p in cd.shape_problems(_shot("two_towns", text=bad), script(), {})), bad


def test_rain_is_heard_where_it_is_seen_and_nowhere_else():
    from tfs.media.city import sound
    o = {"in_t": 0, "act_t": .5, "action": "worry", "text": "", "kind": "family"}
    shot = lambda place, *things: {"place": place, "t0": 0.0, "t1": 3.0, "objects": list(things)}
    heard = lambda *shots: [c["why"] for c in sound.cues({"shots": list(shots)}) if c["sound"].startswith("rain")]
    assert heard(shot("street", o)) == []                                       # no storm in this story, so no rain is drawn
    assert len(heard(shot("street", o), shot("street", o | {"kind": "storm", "action": "land"}))) >= 1
    assert heard(shot("street", o | {"kind": "gauge", "text": "RED RAINFALL", "action": "pass_line"})) == ["rain falls behind the gauge"]


def test_a_caption_keeps_a_number_with_its_word_and_its_lines_even():
    def said(text):
        return [[" ".join(w["w"] for w in ln) for ln in c["lines"]] for c in cd.captions([{"w": w, "t0": i * .3, "t1": i * .3 + .2} for i, w in enumerate(text.split())], [], 99)]
    assert said("Hindi pa awtomatikong suspendido ang Grade 3.")[-1][-1].endswith("Grade 3.")
    assert said("Hindi pa awtomatikong suspendido ang Grade 3.") == [["Hindi pa awtomatikong", "suspendido ang Grade 3."]]      # the "not" stays on the screen
    assert said("Matutulog pa ang bata.") == [["Matutulog pa", "ang bata."]]
    assert not any(ln[0].isdigit() for c in said("Kapag umabot na sa Signal No. 2 ang bagyo at Grade 3 ang bata mo.") for ln in c)


def _captions(text: str, step: float = 0.3) -> list[str]:
    words = [{"w": w, "t0": i * step, "t1": i * step + .2} for i, w in enumerate(text.split())]
    return [" ".join(w["w"] for ln in c["lines"] for w in ln) for c in cd.captions(words, [], 99)]


def test_a_caption_never_parts_an_if_from_its_clause():
    said = _captions("Signal at warning ang tingnan mo: kapag sakop kayo, suspendido na kahit walang post.")
    assert not any(c.split()[-1] in ("kapag", "kung") for c in said) and any("kapag sakop kayo, suspendido" in c for c in said), said
    assert any(c.startswith("Paano kung Signal No. 1") for c in _captions("Paano kung Signal No. 1 pero Grade 9 siya?"))


def test_a_rainfall_warning_fills_its_gauge_and_its_rain_is_heard():
    from tfs.media.city import sound
    d = _shot(kind="gauge", text="RAINFALL WARNING")
    s = next(s for s in _plan(d)[0]["shots"] if any(o["kind"] == "gauge" for o in s["objects"]))
    assert next(o for o in s["objects"] if o["kind"] == "gauge")["action"] == "pass_line"
    assert "rain falls behind the gauge" in [c["why"] for c in sound.cues({"shots": [s]})]


def test_so_many_levels_are_shown_as_so_many_steps():
    three = _shot(kind="levels", action="count", start=1, end=3)
    assert any("does not say that number" in p for p in _plan(three)[1])                # nobody says three in that line
    assert any("2 to 5" in p for p in cd.shape_problems(_shot(kind="levels", action="count", end=9), script(), {}))
    words = [{"w": w, "t0": i * .4, "t1": i * .4 + .3} for i, w in enumerate("Tatlong antas lang yon.".split())]
    one = script().model_copy(update={"scenes": [script().scenes[0].model_copy(update={"text": "Tatlong antas lang yon."})]})
    d = cd.CityDesign(labels=[], keys=[], shots=[cd.CityShot(script_scene=one.scenes[0].id, place="rooftop", camera="low", source="S1", things=[cd.Thing(kind="levels", action="count", end=3)])])
    assert not any("levels" in p for p in cd.make_plan(d, one, words, [0.0], 2.0, "sample-x", "", {})[1])


def _line(said: str, place: str, **thing) -> list[str]:
    words = [{"w": w, "t0": i * .4, "t1": i * .4 + .3} for i, w in enumerate(said.split())]
    one = script().model_copy(update={"scenes": [script().scenes[0].model_copy(update={"text": said})]})
    d = cd.CityDesign(labels=[], keys=[], shots=[cd.CityShot(script_scene=one.scenes[0].id, place=place, camera="low", source="S1", things=[cd.Thing(**thing)])])
    return cd.make_plan(d, one, words, [0.0], len(words) * .4 + .2, "sample-x", "", {})[1]


def test_what_the_narrator_names_is_in_the_picture():
    assert any("not in the picture" in p for p in _line("baka sarado yung gate.", "home", kind="person"))
    assert not any("not in the picture" in p for p in _line("baka sarado yung gate.", "school", kind="gate", action="close"))
    assert any("not in the picture" in p for p in _line("Si mayor o governor ang mag-a-announce.", "street", kind="family"))
    assert not any("not in the picture" in p for p in _line("Si mayor o governor ang mag-a-announce.", "city_hall", kind="person", label="MAYOR OR GOVERNOR"))


def test_the_opening_moves_on_from_its_hook_and_family_shots_do_not_repeat():
    d = good()
    d.shots[1].things = [cd.Thing(kind="phone", text="NATIONAL ID MO?")]
    assert any("repeats the hook" in p for p in _plan(d)[1])
    d = good()
    for n in (3, 5):
        d.shots[n].place, d.shots[n].things = "school", [cd.Thing(kind="family", action="turn_back")]
    assert any("doing the same thing" in p for p in cd.shape_problems(d, script(), {}))
    for n in (2, 3, 5):
        d.shots[n].things = [cd.Thing(kind="phone", text=f"MESSAGE {n}")]
    assert any("show a phone, and at most 2" in p for p in cd.shape_problems(d, script(), {}))


def test_a_refused_row_goes_and_a_mayor_without_his_label_is_still_shown():
    d, rows = good(), ["NO. 1: KINDER", "NO. 2: HIGH SCHOOL", "NO. 3: ALL LEVELS", "NO SIGNAL: MAYOR"]
    d.shots[6].things = [cd.Thing(kind="board", text="WHO IS OFF", rows=list(rows))]
    bad = "shot 7 object 1 (board) row 4 ('NO SIGNAL: MAYOR'): the plan checker refused it: it leaves out the governor"
    made, gone = cd.without_refused(d, [bad])
    assert made.shots[6].things[0].rows == rows[:3] and len(gone) == 1 and cd.without_refused(made, [bad.replace("NO SIGNAL: MAYOR", rows[2])]) is None
    assert not any("not in the picture" in p for p in _line("Si mayor o governor ang mag-a-announce.", "city_hall", kind="turn_sign", text="NO CLASS", action="turn", look="barong"))


def test_a_danger_happens_to_somebody_and_a_sign_is_shown_once():
    one, d = script(), good()
    for n, a in ((0, "sleep"), (3, "ask"), (8, "relief")):
        d.shots[n].place, d.shots[n].things = "bedroom" if a == "sleep" else "school", [cd.Thing(kind="family", action=a)]
    d.shots[6].place, d.shots[6].camera, d.shots[6].things = "street", "wide", []
    next(s for s in one.scenes if s.id == d.shots[6].script_scene).text = "Pero pag baha lang, hindi automatic."
    made = cd.tidy(d, one, DOSSIER, {}).shots[6]
    assert [o.kind for o in made.things] == ["family"] and made.camera != "wide"
    d = good()
    for n, place in ((3, "school"), (6, "rooftop")):
        d.shots[n].place, d.shots[n].things = place, [cd.Thing(kind="signpost", text="SIGNAL NO. 1")]
    assert any("again, as shot 4 did" in p for p in cd.shape_problems(d, script(), {}))


def test_no_signal_or_warning_is_one_sign():
    one, d = script(), _shot("gauge", text="ORANGE RAINFALL", action="stop_below")
    next(s for s in one.scenes if s.id == d.shots[4].script_scene).text = "Pero pag baha lang, walang signal o warning, hindi automatic."
    o = cd.tidy(d, one, DOSSIER, {}).shots[4].things[0]
    assert o.text == "SIGNAL OR" and cd.none_up(o) and cd.tidy(cd.tidy(d, one, DOSSIER, {}), one, DOSSIER, {}).shots[4].things[0].text == "SIGNAL OR"


def test_a_list_to_save_is_lit_whole_at_once():
    said = "Mas malaki na yung anak mo? I-screenshot mo itong listahan."
    words = [{"w": w, "t0": i * .4, "t1": i * .4 + .3} for i, w in enumerate(said.split())]
    one = script().model_copy(update={"scenes": [script().scenes[0].model_copy(update={"text": said})]})
    board = cd.Thing(kind="board", text="WHO IS OFF", rows=["NO. 1: KINDER", "NO. 2: HIGH SCHOOL", "NO. 3: ALL LEVELS"])
    d = cd.CityDesign(labels=[], keys=[], shots=[cd.CityShot(script_scene=one.scenes[0].id, place="rooftop", camera="low", source="S1", things=[board])])
    plan, bad = cd.make_plan(d, one, words, [0.0], 4.2, "sample-x", "", {})
    assert max(plan["shots"][0]["objects"][0]["rows_t"]) < 1 and not any("row" in p for p in bad), bad


def test_two_warnings_that_are_not_up_are_both_on_the_sign_and_the_mayor_has_his_own_clothes():
    one, d = script(), _shot("gauge", text="ORANGE OR RED RAINFALL", action="stop_below")
    next(s for s in one.scenes if s.id == d.shots[4].script_scene).text = "Walang signal, wala ring warning sa ulan o storm surge."
    o = cd.tidy(d, one, DOSSIER, {}).shots[4].things[0]
    assert o.text == "RAINFALL OR STORM SURGE" and cd.none_up(o)
    assert cd.tidy(_shot("turn_sign", text="NO CLASS", action="turn", label="MAYOR"), script(), DOSSIER, {}).shots[4].things[0].look == "barong"


def test_a_place_belongs_to_the_people_of_its_line():
    said = "Signal No. 2, pati elementary at high school."
    assert any("belong to" in p for p in _line(said, "market", kind="person"))
    assert not any("belong to" in p for p in _line(said, "classroom", kind="person") + _line("Sa palengke bukas pa.", "market", kind="person"))


def test_a_bare_paper_is_not_held():
    said = "Ayon sa executive order ng pangulo, awtomatiko ang suspension."                 # 3.4 seconds
    assert any("only a heading" in p for p in _line(said, "desk", kind="document", text="EXECUTIVE ORDER"))
    assert not any("only a heading" in p for p in _line("Ayon sa executive order,", "desk", kind="document", text="EXECUTIVE ORDER"))
    assert not any("only a heading" in p for p in _line(said, "desk", kind="document", text="EXECUTIVE ORDER", words_taken_off=True))
    d = _shot(kind="document", text="MEMO", words_taken_off=True)
    assert not any(o.words_taken_off for s in cd.tidy(d, script(), DOSSIER, {}).shots for o in s.things)      # only code may say so


def test_the_child_is_as_old_as_the_one_asked_about():
    def of(text):
        return cd.child_size(script().model_copy(update={"scenes": [script().scenes[0].model_copy(update={"text": text})]}))
    assert of("Signal No. 2, pati high school. Paano kung Signal No. 1 pero Grade 9 siya? Hindi pa.") == 1
    assert of("Signal No. 1 lang, Grade 3 ang anak mo: may pasok ba?") == 0 and of("Signal No. 2, pati high school.") == 0


def test_the_last_line_speaks_to_the_parent():
    from tfs.agents import writers
    def last(text):
        s = script()
        return writers.story_problems(s.model_copy(update={"scenes": [*s.scenes[:-1], s.scenes[-1].model_copy(update={"text": text})]}))
    assert any("Patulugin mo muna siya." in p for p in last("Matulog muna siya."))
    assert not any("Patulugin" in p for p in last("Patulugin mo muna siya."))


def test_the_storm_signal_in_the_library_passes_the_checks_of_a_new_item():
    item = library.built()["signal_mast"]
    assert item["levels"] == 5 and item["has_text"] and cb.code_problems(item["code"], "object", True, 5) == []


def test_weather_never_stands_in_a_room():
    d = _shot(kind="storm")
    for place, wrong in (("classroom", True), ("bedroom", True), ("street", False)):
        d.shots[4].place = place
        assert any("never inside a room" in p for p in cd.shape_problems(d, script(), library.built())) is wrong, place


def test_a_line_is_called_garbled_only_when_no_ear_hears_it(monkeypatch):
    import types

    import numpy as np

    from tfs import qa
    s = _script("Huwag mo munang gisingin ang anak mo.", "Signal number three, pati college.")
    hears = {"a": "Huwag mo munang gisingin ang anak mo.", "b": "wala"}
    asked = []

    def ear(model=""):
        def go(*a, **k):
            asked.append(model)
            return [types.SimpleNamespace(text=hears[model])], None
        return types.SimpleNamespace(transcribe=go)
    monkeypatch.setattr(qa, "_whisper", ear)
    monkeypatch.setattr(qa, "audio16k", lambda m: np.zeros(64000, dtype=np.float32))
    monkeypatch.setattr(qa, "duration", lambda m: 4.0)
    monkeypatch.setattr(qa, "transcribe_scenes", lambda *a: ["o gomo na", "sinal pati"])
    sent = []
    monkeypatch.setattr(qa.llm, "structured", lambda role, user, model: sent.append(user) or model(scenes=[], summary="ok"))
    qa.proofread(s, [0.0, 2.0], "v.wav", ["a", "b"])
    assert asked == ["a", "a", "b"] and "gisingin" not in sent[0] and "college" in sent[0]      # the first line is cleared, the second still goes to the judge
    asked.clear()
    qa.proofread(s, [0.0, 2.0], "v.wav")
    assert asked == [] and "gisingin" in sent[1]                                                # every other look is reviewed as before


# ---------------------------------------------------------------- the rehearsal that refused its own plan (2026-12-29)
def test_a_level_follows_the_number_on_its_own_plate():
    d = _shot(kind="signal_mast", text="SIGNAL NO. 2")
    o = cd.tidy(d, script(), DOSSIER, library.built()).shots[4].things[0]
    assert (o.action, o.end) == ("count", 2)
    assert cd.tidy(_shot(kind="signal_mast", text="SIGNAL"), script(), DOSSIER, library.built()).shots[4].things[0].action == "land"      # no number, no guess


def test_words_too_small_bring_the_camera_nearer_and_ask_no_new_plan():
    d = good()
    d.shots[1].camera, d.shots[1].move = "top", [0, 0, 10, 10, 1, 1]
    near = cd.nearer(d, ["shot 2: the words on document are 17 pixels tall and need 34: a larger plate"])
    assert near.shots[1].camera == "close" and near.shots[1].move == [] and d.shots[1].camera == "top"
    assert cd.nearer(d, ["shot 2: seen on its picture: wrong"]) is None


def test_words_a_little_too_small_on_a_near_camera_bring_it_one_step_nearer():
    d = good()
    d.shots[1].camera, d.shots[1].move = "close", []
    low = "shot 2: the words on document are 33 pixels tall and need 34: a larger plate"
    near = cd.nearer(d, [low])
    assert near.shots[1].move == cd.TIGHT and not any("`move`" in p for p in cd.shape_problems(near, script(), {}))
    assert cd.nearer(near, [low]) is None                                                    # and never nearer than that


def test_an_hour_with_a_limit_says_which_classes():
    one = script()
    d = good()
    scene = next(s for s in one.scenes if s.id == d.shots[4].script_scene)
    scene.text = "Si mayor ang mag-a-announce, hanggang four thirty AM kung umaga yung pasok."
    d.shots[4].card_big, d.shots[4].card_small = "4:30 AM", "NOT LATER THAN, SAME DAY WHOLE DAY"
    assert cd.tidy(d, one, DOSSIER, {}).shots[4].card_small == "DEADLINE FOR MORNING CLASSES"
    scene.text = "Four thirty AM na."
    assert cd.tidy(d, one, DOSSIER, {}).shots[4].card_small == "NOT LATER THAN, SAME DAY WHOLE DAY"      # no limit said, nothing written


def test_the_same_child_is_in_the_whole_story():
    d = good()
    for n in (1, 2, 3):
        d.shots[n].things = [cd.Thing(kind="family", action="worry")]
    d.shots[4].things = [cd.Thing(kind="pupils", action="leave", label="KINDER IS OFF", start=1, end=1)]
    o = cd.tidy(d, script(), DOSSIER, {}).shots[4].things[0]
    assert (o.kind, o.action, o.label) == ("family", "turn_back", "KINDER IS OFF")
    d.shots[4].things = [cd.Thing(kind="pupils", action="count", start=1, end=3)]
    assert cd.tidy(d, script(), DOSSIER, {}).shots[4].things[0].kind == "pupils"              # the ladder of ages stays


def test_a_closed_gate_is_never_first_seen_open():
    plan, _ = _plan(_shot("gate", action="close"))
    gate = plan["shots"][4]["objects"][0]
    assert gate["act_t"] == gate["in_t"]


def test_a_sign_refused_in_the_last_plans_leaves_and_the_rest_stays():
    d = good()
    said = "shot 7 object 2 (id_card) text ('NATIONAL ID'): the plan checker refused it: no"
    assert cd.without_refused(d, [said]) is None                                            # earlier, the planner mends it
    made, gone = cd.without_refused(d, [said], True, HOOK)
    assert [o.kind for o in made.shots[6].things] == ["person"] and gone == ["shot 7 object 2 (id_card) text"]
    alone, _ = cd.without_refused(d, ["shot 2 object 1 (document) text ('MEMO'): refused"], True, HOOK)
    assert alone.shots[1].things == [] and alone.shots[1].camera == "wide"
    d.shots[4].things = [cd.Thing(kind="board", text="ALL RULES", rows=["A: B", "C: D"])]
    b = ["shot 5 object 1 (board) text ('ALL RULES'): refused"]
    made, _ = cd.without_refused(d, b, True, "NO CLASS? SIGNAL OR WARNING")
    assert made.shots[4].things[0].text == "NO CLASS?" and cd.without_refused(made, b, True, "NO CLASS? SIGNAL OR WARNING") is None


def test_one_refused_card_never_costs_the_whole_plan():
    d = good()
    d.shots[4].card_big, d.shots[4].card_small = "4:30", "AM DEADLINE"
    said = "shot 5 card ('4:30 AM DEADLINE'): the plan checker refused it: it drops the morning"
    assert cd.without_refused(d, [said]) is None                                            # earlier, the planner mends it
    made, gone = cd.without_refused(d, [said], True, HOOK)
    assert (made.shots[4].card_big, made.shots[4].card_small, gone) == ("", "", ["shot 5 card"]) and made.shots[4].things
    d.shots[4].things = []
    assert cd.without_refused(d, [said], True, HOOK) is None                                 # nothing else would be on the picture


def test_a_part_of_the_day_said_in_tagalog_may_be_written_in_english():
    s = script()
    s.scenes[0].text = "Kung pang-umaga siya, hanggang four thirty AM pwedeng mag-anunsyo ang mayor."
    assert "for morning classes." in cd.limits_said(s) and "afternoon" not in cd.limits_said(s)
    s.scenes[0].text = "Kung panghapon siya, iba ang oras."
    assert "for afternoon classes." in cd.limits_said(s)


def test_no_caption_begins_with_a_word_that_leans_on_the_one_before():
    said = _captions("kapag sakop kayo, suspendido na kahit walang post.")
    assert said[0].endswith("suspendido na") and said[1] == "kahit walang post.", said


def test_steps_carry_no_number_card():
    d = _shot(kind="levels", action="count", end=3)
    d.shots[4].card_big, d.shots[4].card_small = "3", "MECHANISMS"
    assert any("leave the card out" in p for p in cd.shape_problems(d, script(), {}))
    assert cd.tidy(d, script(), DOSSIER, {}).shots[4].card_big == ""                        # and no try is spent on it


# ---------------------------------------------------------------- the blind reviewer's notes (2026-12-29)
def test_a_graver_warning_stands_higher():
    js = (library.ROOT / "engine/runtime/city/props.js").read_text(encoding="utf-8")
    y, o, r = (float(x) for x in re.search(r"YELLOW: ([\d.]+), ORANGE: ([\d.]+), RED: ([\d.]+)\}\[named", js).groups())
    assert y < o < r and "over = line + .5" in js


def test_people_are_never_away_for_long():
    d = good()
    for s in d.shots[2:7]:
        s.place, s.things = "street", [cd.Thing(kind="signpost", text="ID")]
    assert any("shots 2 to 6 show nobody" in p for p in cd.shape_problems(d, script(), {}))
    d.shots[4].things = [cd.Thing(kind="pupils", action="count", end=2)]
    assert not any("show nobody" in p for p in cd.shape_problems(d, script(), {}))


def test_a_sign_says_what_is_added_or_how_far_it_goes():
    assert any("never both" in p for p in cd.shape_problems(_shot(kind="signpost", label="PLUS HIGH SCHOOL AND BELOW"), script(), {}))
    assert not any("never both" in p for p in cd.shape_problems(_shot(kind="signpost", label="HIGH SCHOOL AND BELOW"), script(), {}))


def test_a_failed_item_leaves_time_for_a_new_plan(tmp_path, monkeypatch):
    """The jeepney rehearsal (2026-12-29): the items failed on the last plans, and one plan was left to do without them."""
    ok = lambda user: sd.PlanCheck(verdicts=[sd.Verdict(where=ln["where"], ok=True, why="") for ln in json.loads(user)["lines"]])    # noqa: E731
    monkeypatch.setattr(cd, "look", lambda *a: [])
    words, starts, total = timing()
    asked = []

    def call(user):
        asked.append(1)
        d = good()
        if len(asked) == cd.ATTEMPTS:                            # the first plan that passes needs an item, and it cannot be built
            d.new = [cd.NewItem(name="road_cone", type="object", about="a road cone", brief="a road cone", stand_in="no_such_thing")]
            d.shots[1].things = [cd.Thing(kind="road_cone")]
        elif len(asked) < cd.ATTEMPTS + 2:
            d.shots[1].things = [cd.Thing(kind="no_such_thing")]
        return d

    real = cd.shape_problems
    monkeypatch.setattr(cd, "shape_problems", lambda d, *a: [p for p in real(d, *a) if "stand_in" not in p])
    cd.design({"id": "sample-city"}, script(), DOSSIER, words, starts, total, HOOK, tmp_path, call=call, check=ok, judge=None, build=lambda new, work: None)
    assert len(asked) == cd.ATTEMPTS + 2 <= cd.ATTEMPTS + cd.AFTER


def test_two_failed_items_with_one_stand_in_stand_there_once():
    d = good()
    d.shots[1].things = [cd.Thing(kind="school_van", text="SCHOOL SERVICE"), cd.Thing(kind="tour_bus", text="TOURIST BUS")]
    s = cd.without_new(d, {"school_van": "jeepney", "tour_bus": "jeepney"}).shots[1]
    assert [(o.kind, o.text, o.label) for o in s.things] == [("jeepney", "", "SCHOOL SERVICE")]


def test_an_empty_room_is_no_picture_of_a_line():
    d = good()
    d.shots[7].things, d.shots[7].camera = [], "wide"
    assert any("empty home" in p for p in _plan(d)[1])


def test_words_too_small_on_a_phone_come_off():
    made = cd.without_small_words(good(), ["shot 8: the words on phone are 21 pixels tall and need 34: a larger plate"])
    assert made.shots[7].things[0].text == "" and _plan(made)[1] == [] and cd.shape_problems(made, script(), {}) == []


def test_a_rainfall_warning_is_named_with_its_colour():
    assert any("its colour" in p for p in cd.shape_problems(_shot(kind="phone", text="RAINFALL WARNING"), script(), {}))
    assert not any("its colour" in p for p in cd.shape_problems(_shot(kind="phone", text="RED RAINFALL WARNING"), script(), {}))


def test_the_local_government_is_shown_only_when_it_is_named():
    assert any("(lgu)" in p for p in _plan(_shot(kind="lgu", action="decide"))[1])


def test_the_map_marks_only_places_the_narrator_names():
    d = good()
    d.shots[6].place, d.shots[6].things, d.shots[6].map_places = "map", [], ["Cebu City"]
    assert any("marks Cebu City" in p for p in cd.shape_problems(d, script(), {}))
    said = script()
    said.scenes[4].text += " Sa Cebu ito."
    assert not any("marks Cebu City" in p for p in cd.shape_problems(d, said, {}))


def test_the_first_three_shots_are_the_picture_the_question_and_the_person_who_loses(monkeypatch):
    """The owner's course (2026-12-29): Money Shot, Curiosity Gap, Stakes, with fast camera moves."""
    assert cd.opening_problems(good()) == []
    for change, said in (
            (lambda d: setattr(d.shots[0], "things", [cd.Thing(kind="document", text="MEMO")]), "most striking picture"),
            (lambda d: setattr(d.shots[0], "things", []), "most striking picture"),
            (lambda d: d.shots[2].things.pop(), "the person who loses"),
            (lambda d: setattr(d.shots[1].things[0], "action", "stamp"), "gives the answer"),
            (lambda d: setattr(d.shots[2].things[1], "action", "relief"), "gives the answer"),
            (lambda d: setattr(d.shots[1], "role", ""), "in that order"),
            (lambda d: setattr(d.shots[5], "role", "gap"), "only the first three")):
        d = good()
        change(d)
        assert any(said in p for p in cd.shape_problems(d, script(), {})), said
    monkeypatch.setattr(cd, "OPEN_FOR", REAL_OPEN_FOR)
    assert REAL_OPEN_FOR <= 2.6 and any("shot 1 opens the video and lasts" in p for p in _plan()[1])


def test_code_sets_the_opening_cameras_and_never_the_same_move_twice_running():
    d = good()
    d.shots[0].camera, d.shots[1].camera, d.shots[2].camera, d.shots[1].move = "push", "drop", "drop", [0, 0, 10, 10, 1, 1]
    for s in d.shots[3:8]:
        s.camera = "crash"
    made = cd.tidy(d, script(), DOSSIER, {})
    cams = [s.camera for s in made.shots]
    assert set(cams[:3]) <= set(cd.FAST) and len(set(cams[:3])) == 3 and not made.shots[1].move
    assert not set(cams[3:]) & set(cd.FAST) and all(a != b for a, b in zip(cams, cams[1:]))
    d = good()
    d.shots[5].camera = "whip"
    assert any("first three shots only" in p for p in cd.shape_problems(d, script(), {}))


def test_an_opening_move_is_over_within_a_second_and_a_half():
    text = (page.RUNTIME / "city.js").read_text(encoding="utf-8")
    assert float(re.search(r"OPEN = ([\d.]+)", text)[1]) <= 1.5
    assert set(re.findall(r"'(\w+)'", re.search(r"FAST = \[(.*?)\]", text)[1])) == set(cd.FAST) <= set(library.CAMERAS)
    assert all(re.search(rf"\b{c}: \[", text) for c in library.CAMERAS)


def test_the_hook_stays_long_enough_to_read_when_the_first_shot_is_short():
    cut = lambda *t: [{"t0": a, "t1": b} for a, b in zip((0, *t), t)]
    assert cd.hook_until(cut(1.2, 2.4, 4.0)) == 2.4 and cd.hook_until(cut(2.0, 3.5, 5)) == 2.0
    assert cd.hook_until(cut(4.0, 6.0)) == cd.HOOK_FOR
    held = cut(1.2, 2.4)
    held[1]["card"] = {"big": "5 A.M."}
    assert cd.hook_until(held) == 1.2                              # never over a number card


def test_a_gauge_stands_alone_and_a_ladder_of_levels_is_shown_whole():
    d = good()
    d.shots[4].things = [cd.Thing(kind="gauge", text="LIMIT", action="pass_line"), cd.Thing(kind="person")]
    assert any("stands alone" in p for p in cd.shape_problems(d, script(), {}))
    told = script().model_copy(deep=True)
    told.scenes[3].text = "Signal No. 1, kindergarten. Signal No. 2, high school. Signal No. 3, college."
    assert any("ladder of 3 levels" in p for p in cd.shape_problems(good(), told, {}))
    d = good()
    d.shots[4].things = [cd.Thing(kind="board", text="NO CLASS AT SIGNAL", rows=["NO. 1: KINDERGARTEN", "NO. 2: HIGH SCHOOL", "NO. 3: COLLEGE"])]
    assert not any("ladder of" in p for p in cd.shape_problems(d, told, {}))


def test_a_child_asleep_is_not_up_a_moment_later_and_signs_do_not_crowd_people():
    d = good()
    d.shots[0].things, d.shots[0].place = [cd.Thing(kind="family", action="sleep")], "bedroom"
    d.shots[2].things = [cd.Thing(kind="family", action="worry")]
    assert any("child up and about" in p for p in cd.opening_problems(d))
    d.shots[2].things = [cd.Thing(kind="person", action="worry")]
    assert cd.opening_problems(d) == [] and cd.tidy(d, script(), DOSSIER, {}).shots[2].things[0].look == "terno"      # the same parent
    d = good()
    d.shots[6].things = [cd.Thing(kind="family", action="ask"), cd.Thing(kind="signpost", text="NOT AUTOMATIC")]
    made = cd.tidy(d, script(), DOSSIER, {})
    assert [(o.kind, o.label) for o in made.shots[6].things] == [("family", "NOT AUTOMATIC")]


def test_a_source_label_stays_on_one_line_and_keeps_its_end(monkeypatch):
    d = good()
    short = d.labels[0].label
    assert len(short) <= cd.ONE_LINE and cd.tidy(d, script(), DOSSIER, {}).labels[0].label == short
    monkeypatch.setattr(cd, "ONE_LINE", 20)
    assert cd.tidy(d, script(), DOSSIER, {}).labels[0].label == "Memorandum No. 2025-012"      # the paper's own name stays, its date goes


def test_a_date_keeps_its_year_and_a_report_comes_only_when_it_is_spoken_of():
    d = good()
    d.labels[0].label = "Memorandum No. 2025-012, issued by the whole of the office, April 6, 2025"
    lab = cd.tidy(d, script(), DOSSIER, {}).labels[0].label
    assert not lab.endswith("April 6")
    d.shots[6].things = [cd.Thing(kind="lgu", action="decide")]
    assert cd.tidy(d, script(), DOSSIER, {}).shots[6].things[0].action == "land"


def test_a_warning_that_is_not_up_reads_no_and_pupils_without_class_go_home():
    d = good()
    d.shots[6].things = [cd.Thing(kind="gauge", action="stop_below", text="NO ORANGE RAINFALL")]
    d.shots[5].things, d.shots[5].card_big = [cd.Thing(kind="phone", action="land", text="UNTIL 4:30 AM")], "4:30 AM"
    d.shots[4].things = [cd.Thing(kind="pupils", action="count", start=1, end=1)]
    sc = script()
    next(c for c in sc.scenes if c.id == d.shots[4].script_scene).text += " Suspendido ang kindergarten."
    got = cd.tidy(d, sc, DOSSIER, {})
    assert got.shots[6].things[0].text == "ORANGE RAINFALL"
    assert "NO ORANGE RAINFALL" in cd._checker_ask(got, sc, DOSSIER, "HOOK")
    assert (got.shots[5].things[0].kind, got.shots[5].things[0].text) == ("clock", "4:30")
    assert got.shots[4].things[0].action == "leave"
    assert not any("clock" in p for p in cd.shape_problems(got, sc, {}))
    got.shots[6].things = [cd.Thing(kind="clock", action="land", text="UNTIL FOUR")]
    bad = " ".join(cd.shape_problems(got, sc, {}))
    assert "only the hour" in bad and "2 shots show a clock" in bad


def test_a_source_label_is_never_only_a_date():
    for text in ("signed October 28, 2026", "6 April 2025", "2026"):
        d = good()
        d.labels[0].label = text
        assert any("only a date" in p for p in cd.fact_problems(d, script(), DOSSIER, HOOK)), text
    assert not any("only a date" in p for p in cd.fact_problems(good(), script(), DOSSIER, HOOK))


def test_the_small_town_hall_leaves_the_large_one_and_up_to_is_a_limit():
    d = good()
    d.shots[6].place, d.shots[6].things = "city_hall", [cd.Thing(kind="lgu")]
    assert cd.tidy(d, script(), DOSSIER, {}).shots[6].place == "rooftop"
    on = [{"w": w} for w in "kindergarten lang ang awtomatiko".split()]
    assert cd.limits_missing("NO. 1: UP TO KINDERGARTEN", on) == [] and cd.limits_missing("NO. 1: KINDERGARTEN", on) == ["lang"]


def test_nothing_a_viewer_reads_is_blank_and_the_storm_stands_alone():
    def said(*things):
        d = good()
        d.shots[6].things = list(things)
        return " ".join(cd.shape_problems(d, script(), {}))
    T = cd.Thing
    assert "is blank" in said(T(kind="phone")) and "is blank" in said(T(kind="signpost"))
    assert "is blank" not in said(T(kind="phone", text="ID")) + said(T(kind="phone", words_taken_off=True))
    assert "stands alone, filling" in said(T(kind="storm"), T(kind="lgu")) and "stands alone, filling" not in said(T(kind="storm"))
    assert "measures something real" in said(T(kind="gauge", text="AUTOMATIC SUSPENSION", action="stop_below"))
    assert "runs its case" in said(T(kind="family", label="GRADE 3 NO. 1 NOT AUTOMATIC")) and "runs its case" not in said(T(kind="family", label="GRADE 3 AT NO. 1: NOT YET")) + said(T(kind="family", label="GRADE 3 AT NO. 1?"))


def test_people_stand_on_the_floor_and_never_on_a_table():
    d = good()
    d.shots[6].place, d.shots[6].things = "desk", [cd.Thing(kind="person", action="worry")]
    assert cd.tidy(d, script(), DOSSIER, {}).shots[6].place == "office"
    src = (Path(cd.__file__).parents[3] / "engine/runtime/city/places.js").read_text(encoding="utf-8")
    for place in ("home", "chamber"):                        # their `at` is the top of a table or a lectern
        body = src.split(f"function {place}()")[1].split("\nfunction ")[0]
        assert "floor: [" in body, place


def focus():
    from tfs.models import Focus
    return Focus(person="a parent about to wake a Grade 3 child", person_words="Grade 3", question="Grade 3 ang anak mo: may pasok ba?", answer="Kapag Signal No. 2 sa lugar ninyo, wala nang pasok.",
                 surprise="Hindi na kailangan ng anunsyo.", turn="Kung Signal No. 1 lang, hindi pa.", do_next="Tingnan ang signal.", opening="Huwag mo munang gisingin ang anak mo.", last_line="Signal No. 2 na? Patulugin mo muna siya.", cost="Baka sarado ang gate.", rule_from="new guidelines", source="S4",
                 board_title="NO CLASSES, BY SIGNAL", board_rows=["NO. 1: KINDERGARTEN", "NO. 2: PLUS GRADE 1 TO 12", "NO. 3 AND UP: PLUS COLLEGE"], never_said=["kindergarten", "college"])


def test_a_short_that_answers_one_question_stays_with_its_person_and_leaves_the_list_to_the_board():
    from tfs.agents import writers
    from tfs.models import Script
    f = focus()
    assert writers.focus_problems(f) == []
    assert "never_said" in " ".join(writers.focus_problems(f.model_copy(update={"never_said": ["Signal No. 1"]})))
    assert "34 characters" in " ".join(writers.focus_problems(f.model_copy(update={"board_rows": ["KINDERGARTEN"]})))
    assert "only officials" in " ".join(writers.focus_problems(f.model_copy(update={"board_rows": ["NO. 1: CDC", "NO. 2: HIGH SCHOOL"]})))
    base = script()
    texts = ["Huwag mo munang gisingin ang anak mo.", "Grade 3 siya, may bagyo: may pasok ba?", "Wala. Hindi na kailangan ng anunsyo. Signal No. 2 sa lugar ninyo? Walang pasok ang Grade 3. Mamaya, may listahan.",
             "Pero kung Signal No. 1 lang, hindi pa.", "Ibang level? I-screenshot mo ito.", "Patulugin mo muna siya."]
    one = Script(**{**base.model_dump(), "scenes": [{**base.scenes[0].model_dump(), "id": i + 1, "text": x} for i, x in enumerate(texts)]})
    assert writers.off_focus(one, f) == []
    kept = [s.text for s in one.scenes]
    one.scenes[1].text = "Nagtaas na ng Signal No. 2 ang PAGASA. Grade 3 siya: may pasok ba?"
    assert "news of today" in " ".join(writers.off_focus(one, f))
    one.scenes[1].text = "Pag nagtaas na ng Signal No. 2 ang PAGASA, may pasok ba ang Grade 3?"
    assert "news of today" not in " ".join(writers.off_focus(one, f))
    one.scenes[1].text = kept[1]
    one.scenes[2].text += " Pag may signal na, wala na agad pasok ang Grade 3. Nakasulat yon sa circular ng DepEd at limang ahensya pa. Kaya huwag nang maghintay."
    one.scenes[3].text = "Paano kung baha lang?"
    assert "between the question and the turn" in " ".join(writers.off_focus(one, f))
    one.scenes[2].text, one.scenes[3].text = kept[2], kept[3]
    one.scenes[3].text = "Pero pag bumaha at walang signal, walang orange o red na rainfall o storm surge warning, si mayor o governor pa ang magdedesisyon."
    assert "one hearing holds" in " ".join(writers.off_focus(one, f))
    one.scenes[3].text = "Pero kung Signal No. 1 lang, si mayor ang mag-a-announce, pwedeng four thirty AM pa."
    assert "earliest or the latest" in " ".join(writers.off_focus(one, f))
    one.scenes[3].text = "Pero kung Signal No. 1 lang, dapat mag-announce si mayor bago mag-four thirty AM."
    assert "earliest or the latest" not in " ".join(writers.off_focus(one, f))
    one.scenes[3].text = kept[3]
    one.scenes[3].text += " Sa kindergarten, suspendido na."
    one.scenes[2].text = "Pero minsan, suspendido na ang Grade 3 sa lugar ninyo."
    one.scenes[4].text = "I-screenshot mo ito."
    said = " ".join(writers.off_focus(one, f))
    assert "not answered at once" in said and "who the board is for" in said and "minsan" in said
    one.scenes[4].text = "Tapos na."
    one.scenes[5].text = "Gisingin mo na siya."
    said = " ".join(writers.off_focus(one, f))
    assert "last line" in said
    assert "never read aloud" in said and "points to the board" in said
    note = cd.board_note(f)
    assert "NO. 1: KINDERGARTEN" in note and f.board_title in note


def test_a_first_listener_rewords_a_stiff_line_and_a_wording_that_breaks_a_rule_is_never_kept(monkeypatch, tmp_path):
    from types import SimpleNamespace as NS

    from tfs import pipeline
    from tfs.agents import writers
    from tfs.models import Heard, Script
    base, f = script(), focus()
    s = Script(**{**base.model_dump(), "scenes": [{**base.scenes[0].model_dump(), "id": i, "text": x} for i, x in ((1, "Epektibo ang suspensyon. [S4]"), (2, "Grade 3 siya? Patulugin mo muna siya."))]})
    answers = iter([Heard(natural=3, clear=3, lines=[{"id": 1, "text": "Laging walang pasok."}, {"id": 2, "text": "Gisingin mo na."}]),
                    Heard(natural=3, clear=3, lines=[{"id": 1, "text": "Wala nang pasok."}]), Heard(natural=4, clear=4)])
    asked = []
    monkeypatch.setattr(writers, "heard", lambda s, f, refused=(): asked.append(list(refused)) or next(answers))
    monkeypatch.setattr(writers, "story_problems", lambda s, d="", f=None: [])
    monkeypatch.setattr(writers, "rule_problems", lambda s, d, h, before, f=None: ["not always"] if "Laging" in s.scenes[0].text else [])
    done = pipeline._by_ear({"id": "x"}, tmp_path, "", s, NS(on_screen_hook_text=""), f)
    assert [x.text for x in done.scenes] == ["Wala nang pasok. [S4]", "Grade 3 siya? Patulugin mo muna siya."]
    assert asked[0] == [] and "not always" in asked[1] and asked[2] == []


def test_a_story_about_a_price_is_answered_with_the_amount_and_a_rule_is_not():
    from tfs.agents import writers
    from tfs.models import Focus, Script
    f = Focus(about="price", person="a minimum wage worker on the way home", person_words="minimum wage", question="Ilang taong sahod mo ang isang metro kuwadrado?", answer="Mahigit dalawang taon.",
              surprise="Hindi kasya ang isang kama.", turn="Pero ang buong lote, halos three thousand years.", do_next="Hanapin ang sahod mo.", opening="Minimum wage ka?", last_line="Bukas, papasok ka ulit.",
              cost="Baka wala nang matira.", rule_from="", source="S1", board_title="YEARS OF PAY, 1 SQ METER", board_rows=["P755 A DAY: 2.3 YEARS", "P1,000 A DAY: 1.8 YEARS"])
    assert writers.focus_problems(f) == [] and "Kind of story: price" in writers.focus_text(f)
    assert writers.focus_problems(f.model_copy(update={"about": "gossip"}))
    base = script()
    texts = ["Minimum wage ka? Tingnan mo ang lupang ito.", "Ilang taong sahod mo ang isang metro kuwadrado?", "Mahigit dalawang taon, kahit wala kang gastusin.", "Mamaya, hanapin mo ang sahod mo.",
             "Pero ang buong lote? Halos three thousand years.", "Hindi minimum wage? I-screenshot mo itong listahan.", "Bukas, papasok ka ulit."]
    one = Script(**{**base.model_dump(), "scenes": [{**base.scenes[0].model_dump(), "id": i + 1, "text": x} for i, x in enumerate(texts)]})
    asked = lambda g: [x for x in writers.off_focus(one, g) if "not answered at once" in x]
    one.scenes[0].text = "Minimum wage ka, at pauwi na."
    assert asked(f) == [] and asked(f.model_copy(update={"about": "rule"}))
    one.scenes[2].text = "Isipin mo muna ito."
    assert asked(f)
    one.scenes[2].text = texts[2]                            # a truth pass took the turn and the promise out, and nothing objected (2026-12-29)
    gone = lambda n, x: " ".join(writers.off_focus(Script(**{**one.model_dump(), "scenes": [{**s.model_dump(), "text": x if i == n else s.text} for i, s in enumerate(one.scenes)]}), f))
    assert "the turn is gone" not in gone(9, "") and "lost its amount" not in gone(9, "") and "the list is coming" not in gone(9, "")
    assert "the turn is gone" in gone(4, "Walang nagbebenta ng isang metro.") and "lost its amount" in gone(4, "Pero walang nagbebenta ng isang metro.") and "the list is coming" in gone(3, "Maliit lang ito.")


def test_the_bright_ring_is_gone_while_a_number_card_is_up():
    from tfs.agents import city_designer as cd
    city = Path(cd.__file__).parents[3] / "engine/runtime/city"      # it ran through the words under 4:30 AM like a line that strikes them out
    assert "ring.visible = !s.card" in (city / "city.js").read_text(encoding="utf-8") and ", ring};" in (city / "places.js").read_text(encoding="utf-8")


@pytest.mark.parametrize("count", [14, 105, 250, 600])
def test_city_accepts_a_complete_story_at_any_total_word_count(tmp_path, monkeypatch, count):
    from types import SimpleNamespace as NS
    from tfs.agents import writers
    item = {"id": "sample-duration", "kind": "vertical", "data": {}}
    sample = script()
    for scene in sample.scenes:
        scene.text = ""
    sample.scenes[0].text = " ".join(["example"] * count)
    assert writers.spoken_words(sample) == count
    assert not any("spoken words" in p for p in writers.off_focus(sample, focus()))
    monkeypatch.setattr(pipeline, "_use_city", lambda i, d: True)
    monkeypatch.setattr(pipeline, "_focus", lambda *a: focus())
    monkeypatch.setattr(pipeline, "cached", lambda f, m, make: make())
    monkeypatch.setattr(pipeline.db, "count_before", lambda *a: 0)
    monkeypatch.setattr(pipeline.relative_day, "begin", lambda d: None)
    monkeypatch.setattr(pipeline.relative_day, "judged", lambda d: False)
    monkeypatch.setattr(writers, "story_problems", lambda *a: [])
    prompts = {}

    def ask(agent, prompt, schema):
        assert agent not in prompts
        prompts[agent] = prompt
        if agent == "scriptwriter":
            return sample
        return NS(script=sample, hook_score=10, retention_score=10, fixes=[], on_screen_hook_text="TAX")

    monkeypatch.setattr(writers.llm, "structured", ask)
    result, hook = pipeline._script(item, tmp_path, DOSSIER)
    assert result is sample
    writers.fact_check(result, DOSSIER, "vertical", "TAX", ["check evidence"], focus() if count > 105 else None, city=True)
    assert set(prompts) == {"scriptwriter", "hook_master", "fact_checker"}
    for prompt in prompts.values():
        assert "no target runtime or total word count" in prompt
        assert "HARD LIMIT" not in prompt and "105 spoken words" not in prompt
    assert "HARD LIMIT" in writers._length("vertical")
    assert "both limits are hard" in writers._length("long_form")
    assert "_city_story" not in item


def test_city_does_not_restore_a_runtime_in_the_focus_or_listener_briefs():
    from tfs.agents import writers
    for name in ("city_focus", "city_script_notes", "city_ear"):
        message = writers.load_prompt(name)
        assert all(old not in message for old in ("40-second", "35 to 40 seconds", "105 spoken words"))


def test_reviewer_uses_exact_rendered_frames():
    from tfs.agents import city_designer as cd
    assert cd.frame_counts([29.15, 30.05, 30.05 + 53/60]) == [54, 53]
    assert round(cd.SHORT * cd.page.FPS) == 54
    assert cd.review_clock(None, "unchanged") == "unchanged"


@pytest.mark.parametrize("frames,too_short", [(53, True), (54, False)])
def test_reviewer_and_planner_same_minimum(frames, too_short, monkeypatch):
    design = good()
    words, starts, total = timing()
    base = cd._cut_times

    def boundary(*args):
        cuts, problems = base(*args)
        cuts[1] = frames / page.FPS
        return cuts, problems

    monkeypatch.setattr(cd, "_cut_times", boundary)
    token = cd._review_clock.set((script(), words, starts, total))
    try:
        header, body = cd.review_clock(design, "Review\n{}").splitlines()
        assert body == "{}"
        measured = json.loads(header[header.index("{"):])
        assert measured["shot_frames_in_order"][0] == frames
        assert measured["minimum_frames_inclusive"] == 54
        plan, issues = _plan(design)
        assert any("shot 1 lasts" in p and "needs 0.9" in p for p in issues) == too_short
    finally:
        cd._review_clock.reset(token)
    assert cd.review_clock(design, "no prompt change") == "no prompt change"


@pytest.mark.parametrize("frames,too_long", [(276, False), (277, True)])
def test_maximum_is_inclusive_at_fractional_start(frames, too_long, monkeypatch):
    base = cd._cut_times

    def boundary(*args):
        cuts, errors = base(*args)
        cuts[1:3] = [2.3, (138 + frames) / 60]
        return cuts, errors

    monkeypatch.setattr(cd, "_cut_times", boundary)
    _, problems = _plan()
    assert any("shot 2 lasts" in p and "at most 4.6" in p for p in problems) == too_long


def test_reviewer_sees_evidence_without_superseded_shots():
    user = json.dumps({"script": ["line"], "dossier": "evidence", "your_last_plan": ["STALE"],
                       "problems_with_your_last_plan": ["STALE"]})
    review = cd.reviewer_brief("system " + user + " schema", user)
    assert review.startswith("system ") and review.endswith(" schema")
    assert "STALE" not in review and "evidence" in review and "line" in review


def test_city_section_labels_stay_with_their_source():
    design = good()
    shot = design.shots[0]
    title = next(x.label for x in design.labels if x.source == shot.source)
    shot.source_label = title
    assert not any("section label" in x for x in cd.fact_problems(design, script(), DOSSIER, HOOK))
    assert json.loads(cd._checker_ask(design, script(), DOSSIER, HOOK))["section_labels"] == {"1": title}
    assert _plan(design)[0]["shots"][0]["source"] == title
    shot.source_label = "Invented subsection 488888"
    assert any("section label" in x for x in cd.fact_problems(design, script(), DOSSIER, HOOK))


def test_section_consistent_for_document_heading_and_quote():
    design = good()
    shot = design.shots[2]
    shot.source_label = "Section name"
    lines = json.loads(cd._checker_ask(design, script(), DOSSIER, HOOK))["lines"]
    rows = [ln for ln in lines if ln["where"].startswith("shot 3 object 1 ")]
    assert {ln["kind"] for ln in rows} == {"free line", "rule"}
    assert all(ln["shown_under"] == shot.source_label for ln in rows)


def test_legal_sections_are_not_numbered_warning_levels():
    told = script().model_copy(deep=True)
    told.scenes[0].text = "Rule 110, Section 4. Rule 120, Section 1. Rule 120, Section 7."
    assert not any("ladder" in p for p in cd.shape_problems(good(), told, {}))
    told.scenes[1].text = "Signal No. 1, Signal No. 2, Signal No. 3."
    assert any("ladder of 3 levels" in p for p in cd.shape_problems(good(), told, {}))


def test_wrapped_sentence_is_reviewed_and_lit_together():
    design = good()
    obj = cd.Thing(kind="board", text="STATUS", rows=["FIRST HALF", "SECOND HALF"], wrapped_statement=True)
    design.shots[4].things = [obj]
    rows = json.loads(cd._checker_ask(design, script(), DOSSIER, HOOK))["lines"]
    assert [r["text"] for r in rows if "board) row" in r["where"]] == ["FIRST HALF SECOND HALF"]
    plan, _ = _plan(design)
    a, b = plan["shots"][4]["objects"][0]["rows_t"]
    assert a == b
    obj.row_cues = ["first", "last"]
    assert any("two plain lines" in p for p in cd.shape_problems(design, script(), {}))


def test_two_line_label_does_not_relax_line_length():
    design = good()
    thing = cd.Thing(kind="document", text="ID", label="A" * 27 + "\n" + "B" * 27)
    design.shots[4].things = [thing]
    assert not any("label" in p for p in cd.shape_problems(design, script(), {}))
    thing.label += "B"
    assert any("two-line label" in p for p in cd.shape_problems(design, script(), {}))
