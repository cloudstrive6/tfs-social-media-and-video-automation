"""Night City Diorama, on trial: the plan is timed by code, unbacked words are refused, built items are read before they run,
and the look can only be used by a sample."""
from __future__ import annotations

import copy
import json

import pytest
from test_scene_designer import DOSSIER, LINES, script, timing

from tfs import pipeline
from tfs.agents import city_builder as cb
from tfs.agents import city_designer as cd
from tfs.agents import scene_designer as sd
from tfs.media.city import library, page

HOOK = "Kulang daw ang national ID mo?"
CONE = ("(k, o) => { const g = new k.T.Group(), m = k.mat('#e0662c'); g.add(k.box(4.6, .5, 4.6, m, [0, .25, 0], undefined, .2), "
        "k.cyl(.35, 1.7, 5.4, m, [0, 3.1, 0], undefined, 40)); return g; }")
KIOSK = ("(k, o) => { const g = new k.T.Group(); g.add(k.box(16, 9, 8, k.mat(k.C.cream), [0, 4.5, 0], undefined, .3), "
         "k.hip(18, 10, 6, 3, 4, k.mat(k.C.red), 9), k.box(4, 6, .4, k.mat(k.C.wood), [0, 3, 4.1], undefined, .1)); return g; }")


def good() -> cd.CityDesign:
    T, S = cd.Thing, cd.CityShot
    return cd.CityDesign(labels=[sd.Label(source="S1", label="Memorandum No. 2025-012, 6 April 2025"), sd.Label(source="S2", label="Memorandum No. 2024-026"),
                                 sd.Label(source="S3", label="Manual of Regulations Section 921")],
                         shots=[S(script_scene=1, place="office", camera="push", source="S1", things=[T(kind="id_card", text="NATIONAL ID")]),
                                S(script_scene=2, place="desk", camera="orbit", source="S1", things=[T(kind="document", text="MEMO")]),
                                S(script_scene=3, place="bank", camera="low", source="S1", things=[T(kind="document", text="MEMO", lines="valid and sufficient proof of identity")]),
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
    (lambda d: (setattr(d.shots[1], "place", "office"), setattr(d.shots[1], "camera", "push")), "same place and camera"),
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


def test_more_than_two_new_items_are_refused():
    d = good()
    d.new = [_new(), _new().model_copy(update={"name": "b_b_b"}), _new().model_copy(update={"name": "c_c_c"})]
    assert any("at most 2" in p for p in cd.shape_problems(d, script(), {}))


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
