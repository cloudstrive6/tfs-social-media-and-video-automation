"""Scene templates: the plan check, the page builder, and the rule that nothing renders until the page built itself."""
import copy
import json
import re

import pytest

from tfs.media import atlas
from tfs.media.scenes import page, spec


def plan() -> dict:
    """A made-up plan that uses every template once."""
    return {"id": "t", "duration": 30.0, "handle": "@channel",
            "captions": [{"text": "Una,", "on": 0.1, "off": 0.6}, {"text": "sabi sa memo", "on": 0.6, "off": 1.4}],
            "scenes": [
                {"kind": "hook", "t0": 0, "t1": 4, "big": "2 FORMS?", "small": "EXAMPLE", "prop": {"title": "FORM A"},
                 "prop_t": 2.0},
                {"kind": "doc_list", "t0": 4, "t1": 7, "docs": ["Memo No. 1, 1 May 2025", "Memo No. 2, 2 May 2024"],
                 "docs_t": 4.2},
                {"kind": "quote", "t0": 7, "t1": 13, "label": "Memo No. 1, 1 May 2025", "quote": "one form is enough",
                 "mark": "one form", "mark_t": 9.0, "mark_end_t": 11.0},
                {"kind": "cards", "t0": 13, "t1": 20, "cards": [
                    {"label": "Memo No. 2, 2 May 2024", "rules": ["SUBJECT TO A CHECK"], "mark": "A CHECK", "mark_t": 15},
                    {"label": "Manual, Sec. 3", "rules": ["STRICTER CHECKS:", "MORE DOCUMENTS"], "in_t": 16,
                     "rules_t": [18, 17]}]},
                {"kind": "question", "t0": 20, "t1": 24, "lead": "ASK:", "lines": ["WHAT IS", "IT FOR?"],
                 "lines_t": [22, 23]},
                {"kind": "sources", "t0": 24, "t1": 28, "head": "ASK: WHAT IS IT FOR?", "mark": "IT FOR?",
                 "follow_t": 25, "items": [{"rule": "ONE FORM IS ENOUGH", "label": "Memo No. 1, 1 May 2025"}]},
                {"kind": "end", "t0": 28, "t1": 30, "bubble": "WHAT IS\nIT FOR?", "bar": "ASK FIRST"}]}


def broken(change) -> list[str]:
    sp = plan()
    change(sp)
    return spec.check(sp)


def test_a_plan_that_uses_every_template_passes():
    assert spec.check(plan()) == []
    assert {s["kind"] for s in plan()["scenes"]} == set(spec.KINDS)


@pytest.mark.parametrize("change, said", [
    (lambda p: p["scenes"][1].update(kind="collage"), "is not a scene template"),
    (lambda p: p["scenes"][1].update(t0=4.5), "the scene before it ends at"),
    (lambda p: p.update(duration=31.0), "the last scene ends at"),
    (lambda p: p["scenes"].pop(0), "the first scene must be a hook"),
    (lambda p: p["scenes"].__delitem__(slice(5, 7)), "the last scene must be an ending or a sources card"),
    (lambda p: p["scenes"][2].update(mark="two forms"), "not an exact part of the text"),
    (lambda p: p["scenes"][3]["cards"][0].update(mark="a check"), "not an exact part of the text"),
    (lambda p: p["scenes"][0].update(big="A" * 15), "at most 14 fit"),
    (lambda p: p["scenes"][2].update(quote=""), "quote is missing"),
    (lambda p: p["scenes"][2].update(mark_end_t=14.0), "must be inside its scene"),
    (lambda p: p["scenes"][2].update(mark_end_t=12.8), "at least 0.4 s before its end"),
    (lambda p: p["scenes"][2].update(sheet_t=9.5, open_t=8.0), "must be in that order"),
    (lambda p: p["scenes"][2].update(mark_t=float("nan")), "must be inside its scene"),
    (lambda p: p["scenes"][0].update(prop="x"), "prop.title is missing"),
    (lambda p: p["scenes"][0].update(prop_t=0.1), "at least 0.2 s after the scene starts"),
    (lambda p: p["scenes"][0].update(big="2\u202eFORMS"), "a hidden character"),
    (lambda p: p["scenes"][3]["cards"][1].pop("in_t"), "in_t must be a time at least 0.5 s after"),
    (lambda p: p["scenes"][3]["cards"][1].update(in_t=13.2), "in_t must be a time at least 0.5 s after"),
    (lambda p: p["scenes"][3]["cards"][1].update(in_t=19.8), "at least 0.4 s before its end"),
    (lambda p: p["scenes"][3]["cards"][0].update(in_t=14), "in_t is not used"),
    (lambda p: p["scenes"][3]["cards"][1].update(rules=5), "one time for each rule"),
    (lambda p: p["scenes"][5].update(follow_t=27.6), "at least 0.5 s before the scene ends"),
    (lambda p: p.update(id='t" onload="x'), "id must be 1 to 64 letters"),
    (lambda p: p.update(handle="@" + "a" * 31), "the handle must be @"),
    (lambda p: p.update(handle={"a": 1}), "the handle must be @"),
    (lambda p: p["scenes"][1].update(t0=float("nan")), "has no start or end time"),
    (lambda p: p["scenes"][1].update(t1=10 ** 400), "has no start or end time"),
    (lambda p: p["captions"][0].update(on=-0.001), "overlaps the one before"),
    (lambda p: p["captions"][0].update(text="Una,\nsabi"), "a hidden character"),
    (lambda p: p["scenes"][3]["cards"][1].update(rules_t=[18]), "one time for each rule"),
    (lambda p: p["scenes"][3]["cards"][1].update(rules_t=[18, 99]), "must be inside its scene"),
    (lambda p: p["scenes"][4].update(lines=["A", "B", "C", "D"]), "must hold 1 to 3 texts"),
    (lambda p: p["scenes"][6].update(bubble="A\nB\nC"), "one or two lines"),
    (lambda p: p.pop("handle"), "a follow line needs the channel's handle"),
    (lambda p: p["captions"][0].update(text="x" * 35), "at most 34 fit"),
    (lambda p: p["captions"][1].update(on=0.3), "overlaps the one before"),
    (lambda p: p.update(captions=None), "no caption list"),
])
def test_each_fault_in_a_plan_is_named(change, said):
    assert any(said in problem for problem in broken(change)), broken(change)


def test_a_sources_card_must_stay_long_enough_to_read():
    def shorten(p):
        p["scenes"][5].update(t1=26.0, follow_t=25)
        p["scenes"][6].update(t0=26.0)
    assert any("needs 3.0 s" in problem for problem in broken(shorten))


def test_a_plan_with_no_scenes_or_length_is_refused_outright():
    assert spec.check({"id": "t", "duration": 0, "scenes": []}) == ["the plan has no length"]
    assert spec.check({"id": "t", "duration": float("inf"), "scenes": []}) == ["the plan has no length"]
    assert spec.check({"id": "t", "duration": True, "scenes": []}) == ["the plan has no length"]
    assert spec.check({"id": "t", "duration": 5, "scenes": []}) == ["the plan has no scenes"]


def test_every_template_is_drawn_by_the_page_script():
    script = (page.RUNTIME / "scenes.js").read_text(encoding="utf-8")
    backgrounds = re.search(r"const BG = \{([^}]*)\}", script).group(1)
    for kind in spec.KINDS:
        assert re.search(rf"^  {kind}\(s\) \{{", script, re.M), f"{kind} has no layout in scenes.js"
        assert re.search(rf"\b{kind}:", backgrounds), f"{kind} has no background in scenes.js"
    assert set(spec.FIELDS) == set(spec.KINDS)


def test_the_page_reports_its_own_build_and_asks_for_each_font_by_name():
    script = (page.RUNTIME / "scenes.js").read_text(encoding="utf-8")
    assert 'dataset.scenes = "ok"' in script and "dataset.scenesError" in script
    assert "text does not fit its box" in script
    assert script.index("document.fonts.load") < script.index("scenes.forEach((s) => build[s.kind](s))")


def test_the_3d_library_is_pinned_to_one_exact_version():
    wanted = json.loads((atlas.ENGINE / "package.json").read_text(encoding="utf-8"))["dependencies"]["three"]
    locked = json.loads((atlas.ENGINE / "package-lock.json").read_text(encoding="utf-8"))["packages"]["node_modules/three"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", wanted) and locked["version"] == wanted and locked["license"] == "MIT"


def fake_files(tmp_path, monkeypatch):
    files = {}
    for name in page.FILES:
        files[name] = tmp_path / "from" / name
        files[name].parent.mkdir(parents=True, exist_ok=True)
        files[name].write_bytes(b"x")
    monkeypatch.setattr(page, "FILES", files)


def test_the_page_holds_the_plan_and_every_file_it_loads(tmp_path, monkeypatch):
    fake_files(tmp_path, monkeypatch)
    sp = plan()
    sp["scenes"][2]["quote"] = "one form is enough </script><!--<script"
    made = page.build_project(sp, tmp_path / "out", capture=(1088, 1920))
    text = made.read_text(encoding="utf-8")
    assert sorted(f.name for f in (tmp_path / "out").iterdir()) == sorted([*page.FILES, "index.html"])
    assert 'data-width="1088"' in text and 'data-duration="30.0"' in text and 'data-composition-id="t"' in text
    assert '{"imports":{"three":"./three.module.js"}}' in text
    written = text[text.index("window.SPEC"):text.index('<script type="importmap">')]
    assert written.count("<") == 1 and written.endswith("</script>")   # a plan can never end or open a script
    assert "one form is enough \\u003c/script>\\u003c!--\\u003cscript" in written
    assert text.index("window.SPEC") < text.index('type="module"')


def test_a_faulty_plan_is_refused_before_any_file_is_written(tmp_path, monkeypatch):
    fake_files(tmp_path, monkeypatch)
    sp = plan()
    sp["scenes"][0]["big"] = ""
    with pytest.raises(page.PlanError, match="big is missing"):
        page.build_project(sp, tmp_path / "out")
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("printed, error", [
    ('{"ok": true}', None),
    ('noise\n{"ok": false, "error": "text does not fit its box: X"}', "text does not fit its box: X"),
    ('{"ok": "yes"}', "could not be built"),
    ("", "could not be checked"),
    ("[1]", "could not be built"),
    ("not json", "could not be checked"),
])
def test_only_a_page_that_says_it_was_built_passes(tmp_path, monkeypatch, printed, error):
    monkeypatch.setattr(page.tools, "chrome", lambda: tmp_path / "browser")
    monkeypatch.setattr(page.subprocess, "run", lambda *a, **k: k["stdout"].write(printed.encode()))
    if error is None:
        page.confirm(tmp_path)
    else:
        with pytest.raises(page.PlanError, match=re.escape(error)):
            page.confirm(tmp_path)


@pytest.mark.parametrize("draw", [page.render, page.stills])
def test_nothing_is_drawn_from_a_page_that_did_not_build(tmp_path, monkeypatch, draw):
    fake_files(tmp_path, monkeypatch)
    started = []
    monkeypatch.setattr(atlas, "_hyperframes", lambda *a, **k: started.append(a))

    def failed(project, limit=180):
        raise page.PlanError("the page could not be built: gsap is not defined")
    monkeypatch.setattr(page, "confirm", failed)
    args = (tmp_path / "work", tmp_path / "out.mp4") if draw is page.render else (tmp_path / "work", [0.0], tmp_path / "s")
    with pytest.raises(page.PlanError, match="gsap is not defined"):
        draw(copy.deepcopy(plan()), *args)
    assert started == []


def test_the_checks_use_one_time_limit_and_a_slow_check_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(page.tools, "chrome", lambda: tmp_path / "browser")

    def slow(*a, **k):
        raise page.subprocess.TimeoutExpired(a[0], k["timeout"])
    monkeypatch.setattr(page.subprocess, "run", slow)
    with pytest.raises(page.PlanError, match="could not be checked within 5 s"):
        page.confirm(tmp_path, limit=5)


def _real_browser():
    try:
        page.tools.chrome()
    except Exception as e:                                # not installed here: the test is skipped, not passed
        return f"the engine's browser is not installed: {e}"
    missing = [name for name, source in page.FILES.items() if not source.is_file()]
    return f"the engine's files are not installed: {missing}" if missing else ""


@pytest.mark.skipif(bool(_real_browser()), reason=_real_browser() or "ready")
def test_the_real_page_builds_every_template_and_names_a_text_that_cannot_fit(tmp_path):
    """Runs scenes.js itself in the engine's browser: once with every template, once with a line too wide to fit."""
    page.build_project(plan(), tmp_path / "good")
    page.confirm(tmp_path / "good")
    wide = plan()
    wide["captions"][0]["text"] = "W" * 34                     # passes the length check, but is too wide to fit
    page.build_project(wide, tmp_path / "wide")
    with pytest.raises(page.PlanError, match="text does not fit its box: WWWW"):
        page.confirm(tmp_path / "wide")
