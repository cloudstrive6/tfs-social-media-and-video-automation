"""Mixed format: the plan models, the timing and every plan check, each with a case that fails and one that passes.

Everything here is invented and says so on screen ("TEST", "SAMPLE"). None of it is a claim about anything. The demo
plans cover every kind in both shapes; tests/test_mixed_page.py builds them.
"""
from __future__ import annotations

import copy
import json
import tempfile
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from tfs.config import ROOT
from tfs.media import atlas_plan
from tfs.media.mixed import base
from tfs.media.mixed import layout as L
from tfs.media.mixed import library
from tfs.media.mixed import plan as P
from tfs.models import Scene, Script

VERTICAL, WIDE = (1080, 1920), (1920, 1080)
CATALOGUE = library.catalogue()
HOOK = "ONLY A TEST?"
ITEM = "test-item"


@lru_cache(maxsize=1)
def _folder() -> tempfile.TemporaryDirectory:
    return tempfile.TemporaryDirectory(prefix="tfs-mixed-pieces-", ignore_cleanup_errors=True)


def pieces() -> Path:
    """One folder of real drawings for the whole run, so each is drawn only once."""
    return Path(_folder().name)


@lru_cache(maxsize=1)
def artist() -> L.Artist:
    return L.library_artist(pieces())


DOSSIER = ('SAMPLE DOSSIER, MADE UP FOR TESTS. The sample rule says "This sample rule is made up for a layout test, '
           'and it is not a real rule." Sample figures: A 120, B 60, C 30. Sample years: 2001 was 10, 2002 was 25, '
           '2003 was 15, 2004 was 40.')


def timed(lines: list[tuple[str, str]], kind: str, pace: float = 0.36):
    """(script, words, starts, total, cards) for made-up narration, through the pipeline's own timing code."""
    script = Script(scenes=[Scene(id=i, chapter=c, speaker="NARRATOR", text=t, visual="")
                            for i, (c, t) in enumerate(lines, 1)], sources=[])
    clips = []
    for sc in script.scenes:
        toks = sc.text.split()
        clips.append(SimpleNamespace(path=str(sc.id), duration=len(toks) * pace, words=[
            (w, round(i * pace, 3), round((i + 0.9) * pace, 3)) for i, w in enumerate(toks)]))
    silent = {str(c.path): np.zeros(int(c.duration * atlas_plan.SR), np.float32) for c in clips}
    _, starts, total, cards = atlas_plan.assemble(clips, script.scenes, kind, read=lambda p: silent[Path(p).name])
    return script, atlas_plan.caption_words(clips, starts), starts, total, cards


def who(name: str, work: str, *moods: str | tuple[str, str], **more) -> P.Person:
    return P.Person(who=name, look=[P.Param(key="work", value=work)], moods=[
        P.MoodAt(mood=m) if isinstance(m, str) else P.MoodAt(mood=m[0], at_word=m[1]) for m in moods], **more)


def box(colour: str = "") -> P.Art:
    """Something plain to look at. `colour` picks between two drawings, so a scene can have both."""
    return P.Art(name="prop.lightbulb" if colour else "prop.box")


I, S = P.Item, P.MixedScene
QUOTE = "This sample rule is made up for a layout test, and it is not a real rule."
SOURCE = "SAMPLE SOURCE, MADE UP"

PAGES: dict[str, tuple[str, P.MixedScene]] = {
    "headline": ("Pagsubok lang po ito ng disenyo, kaya walang tunay na balita rito.", S(
        scene=0, kind="headline", bg="cream", text="ONLY A TEST?", cast=[
            who("the vendor", "vendor", "deadpan", ("shock", "walang"), ("kind", "rito"))])),
    "skit": ("May sample na kahon dito, at biglang may lumabas na tanong para sa test.", S(
        scene=0, kind="skit", bg="kraft", place=P.Art(name="place.office"), text="A SAMPLE SCENE", cast=[
            who("the vendor", "vendor", "deadpan", ("shock", "biglang")),
            who("the nurse", "nurse", "kind", ("thinking", "tanong"), says="Is this a sample?", says_word="tanong")],
        items=[I(text="BOX", art=box(), at_word="kahon", act="jump", act_word="biglang")])),
    "document": ("Ito ang sample rule na gawa lang para sa layout test, at hindi ito tunay na rule.", S(
        scene=0, kind="document", bg="sage", text="SAMPLE RULE", quote=QUOTE, source=SOURCE, marks=[
            P.Mark(text="made up for a layout test", at_word="layout"), P.Mark(text="not a real rule",
                                                                              at_word="hindi")])),
    "compare": ("Ang sample na kaliwa ay may pulang kahon, at ang sample na kanan ay may susi.", S(
        scene=0, kind="compare", bg="cream", text="TWO SAMPLES", items=[
            I(text="LEFT SAMPLE", note="Only for a test", art=box(), at_word="kaliwa"),
            I(text="RIGHT SAMPLE", note="Only for a test", art=P.Art(name="prop.key"), at_word="kanan")])),
    "checklist": ("Tingnan ang unang sample na hilera, ang pangalawa, at ang huling hilera ng test.", S(
        scene=0, kind="checklist", bg="sky", text="SAMPLE CHECKLIST", cast=[
            who("the student", "student", "thinking", ("hope", "huling"))], items=[
            I(text="First sample", mark="tick", at_word="unang"), I(text="Second sample", mark="warn",
                                                                  at_word="pangalawa"),
            I(text="Last sample", mark="x", at_word="huling")])),
    "number": ("Kunwari may 42 sample na papel sa mesa para sa test ng malaking numero.", S(
        scene=0, kind="number", bg="mint", text="SAMPLE PAPERS", big="42", big_word="42", source=SOURCE, cast=[
            who("the nurse", "nurse", "thinking", ("shock", "papel"))])),
    "bars": ("Sa sample na tsart, una ang pinakamataas, kasunod ang gitna, at huli ang maliit.", S(
        scene=0, kind="bars", bg="cream", text="SAMPLE CHART", source=SOURCE, items=[
            I(text="Sample A", value="120", at_word="una"), I(text="Sample B", value="60", at_word="gitna"),
            I(text="Sample C", value="30", at_word="huli")])),
    "line": ("Tumaas ang sample noong una, bumaba nang kaunti, at tumaas muli sa dulo ng test.", S(
        scene=0, kind="line", bg="kraft", text="SAMPLE LINE", source=SOURCE, items=[
            I(text="2001", value="10"), I(text="2002", value="25", at_word="una"),
            I(text="2003", value="15", at_word="bumaba"), I(text="2004", value="40", at_word="dulo")])),
    "waffle": ("Kung hatiin ang sample sa parisukat, 28 percent nito ang may kulay sa test na ito.", S(
        scene=0, kind="waffle", bg="mint", text="OF THE SAMPLE IS COLORED", big="28%", big_word="28")),
    "timeline": ("Una ang sample na simula noong 2001, sunod ang gitna noong 2002, at wakas noong 2004.", S(
        scene=0, kind="timeline", bg="navy", text="SAMPLE DATES", items=[
            I(text="The sample starts", value="2001", at_word="simula"),
            I(text="Halfway through", value="2002", at_word="gitna"),
            I(text="The sample ends", value="2004", at_word="wakas")])),
    "steps": ("Buksan ang sample na kahon, ilagay ang susi sa loob, at isara na ang kahon.", S(
        scene=0, kind="steps", bg="rose", text="SAMPLE STEPS", items=[
            I(text="Open the box", art=box("teal"), at_word="sample"),
            I(text="Put the key in", art=P.Art(name="prop.key"), at_word="ilagay"),
            I(text="Close the box", art=box(), at_word="isara")])),
    "metaphor": ("Isipin ang kahon na parang lalagyan ng sample, may susi at may label para sa test.", S(
        scene=0, kind="metaphor", bg="cream", text="LIKE A BOX", items=[
            I(text="SAMPLE", art=box("teal"), act="tilt", act_word="lalagyan"),
            I(text="KEY", art=P.Art(name="prop.key"), at_word="susi"), I(text="A test label",
                                                                       at_word="label")])),
    "peak": ("Pagkatapos ng lahat ng sample, gumana nang maayos ang buong disenyo ng test.", S(
        scene=0, kind="peak", bg="teal", text="THE TEST WORKS", text_word="gumana", cast=[
            who("the vendor", "vendor", "thinking", ("shock", "gumana"), ("hope", "buong"))])),
    "close": ("Tapos na ang sample, kaya alin pa ang dapat suriin sa susunod na test?", S(
        scene=0, kind="close", bg="kraft", text="WHAT SHOULD WE TEST NEXT?", text_word="alin", cast=[
            who("the vendor", "vendor", "kind", ("thinking", "dapat")), who("the nurse", "nurse", "hope",
                                                                         ("kind", "susunod"))]))}
ALL = list(PAGES)
LONG = ["headline", "bars", "compare", "line", "waffle", "steps", "timeline", "peak", "close"]


def bare(names: list[str], vertical: bool):
    """(plan, script, words, starts, total, cards): one page per script scene, in this order, with no layouts yet."""
    chapter = lambda i: ("Cold open" if i < 2 else "Chapter 1: A sample chapter")  # noqa: E731
    script, words, starts, total, cards = timed([(chapter(i), PAGES[n][0]) for i, n in enumerate(names)],
                                                "vertical" if vertical else "long_form")
    scenes = [PAGES[n][1].model_copy(deep=True, update={"scene": i}) for i, n in enumerate(names, 1)]
    if not vertical:
        scenes.insert(2, S(scene=3, kind="chapter", bg="sky", items=[I(art=P.Art(name="prop.key"))]))
    return P.MixedPlan(scenes=scenes), script, words, starts, total, cards


@lru_cache(maxsize=None)
def _directed(names: tuple[str, ...], vertical: bool, item: str) -> str:
    plan, script, words, starts, total, cards = bare(list(names), vertical)
    made, found = L.direct(plan, script, words, starts, total, VERTICAL if vertical else WIDE, item, artist(), cards)
    assert not found
    return made.model_dump_json()


def demo(names: list[str], vertical: bool, item: str = ITEM):
    """The same, with its layouts chosen, as every check and the build need it."""
    _, *rest = bare(names, vertical)
    return P.MixedPlan.model_validate_json(_directed(tuple(names), vertical, item)), *rest


def check(plan, script, words, starts, total, cards=(), size=VERTICAL, dossier=DOSSIER, recent=(), hook=HOOK, **more):
    return P.problems(plan, script, words, starts, total, size, ITEM, dossier, CATALOGUE, pieces(), hook, recent,
                      cards, **more)


def said(found: dict[int, list[str]]) -> str:
    return " | ".join(m for ms in found.values() for m in ms)


@pytest.fixture()
def short():
    return demo(ALL, True)


def page(plan: P.MixedPlan, kind: str) -> P.MixedScene:
    return next(s for s in plan.scenes if s.kind == kind)


# ---------------------------------------------------------------- good plans
def test_the_vertical_demo_has_every_kind_and_no_problems(short):
    plan, *rest = short
    assert {s.kind for s in plan.scenes} == set(P.RULES) - {"chapter"}
    assert check(plan, *rest[:4]) == {}


def test_the_long_form_demo_has_a_chapter_card_and_no_problems():
    plan, script, words, starts, total, cards = demo(LONG, False)
    assert len(cards) == 1 and 50 < total < 70
    assert check(plan, script, words, starts, total, cards, WIDE) == {}
    pages, found = P.timeline(plan, script, words, starts, total, cards)
    chapter = next(p for p in pages if p.card)
    assert not found and chapter.kind == "chapter" and abs(chapter.t0 - cards[0]["t0"]) < 1 / P.FPS
    assert abs(chapter.t1 - starts[2]) <= P.EARLY + 1 / P.FPS


def test_a_chapter_turn_never_falls_on_a_review_frame():
    lines = [("a", "salita " * 12), ("a", "salita " * 7), ("Chapter 1: b", "isa dalawa tatlo " * 4)]
    moved = 0
    for pace in np.arange(0.30, 0.44, 0.01):
        script, words, starts, total, cards = timed(lines, "long_form", float(pace))
        plan = P.MixedPlan(scenes=[S(scene=n, kind="skit") for n in (1, 2, 3)])
        pages, _ = P.timeline(plan, script, words, starts, total, cards)
        chapter = next(p for p in pages if p.card)
        assert all(abs(chapter.t0 - m) >= P.TURN / 2 for m in P.review_times(starts, total))
        assert -1 / P.FPS < chapter.t0 - cards[0]["t0"] < 0.7 and chapter.t1 - chapter.t0 > P.MIN_SHOT
        moved += chapter.t0 > cards[0]["t0"] + 1 / P.FPS
    assert moved                                              # the case really happens


def test_plan_models_round_trip_and_reject_unknown_kinds(short):
    plan = short[0]
    assert P.MixedPlan.model_validate_json(plan.model_dump_json()) == plan
    with pytest.raises(ValueError):
        P.MixedScene(scene=1, kind="map")
    text = json.dumps(P.MixedPlan.model_json_schema())
    # no free-form dicts, and no field that does not exist
    assert text.count('"additionalProperties": false') == text.count('"additionalProperties"') == 8


# ---------------------------------------------------------------- cues
def test_a_cue_that_is_not_spoken_in_its_scene(short):
    plan, *rest = short
    page(plan, "compare").items[1].at_word = "balita"         # spoken, but in another script scene
    assert "'balita' is not spoken in this script scene" in said(check(plan, *rest[:4]))


def test_cues_out_of_order(short):
    plan, *rest = short
    items = page(plan, "bars").items
    items[0].at_word, items[1].at_word = items[1].at_word, items[0].at_word
    found = check(plan, *rest[:4])
    assert list(found) == [page(plan, "bars").scene] and "out of order" in said(found)


def test_a_phrase_must_match_word_for_word_and_a_repeat_takes_the_next_one():
    words = [(w, i * 1.0, i + 0.5) for i, w in enumerate("may susi at may kahon".split())]
    assert P._cue(words, "may kahon", -1, 9) == 3.0
    assert P._cue(words, "may", 0.5, 9) == 3.0
    assert P._cue(words, "may papel", -1, 9) is None
    assert P._cue(words, "kahon po", -1, 9) is None


def test_pages_must_follow_the_script_and_cover_it(short):
    plan, *rest = short
    lost = plan.scenes.pop(3)
    assert "no page is planned" in said(check(plan, *rest[:4]))
    plan.scenes.append(lost)
    assert "not in script order" in said(check(plan, *rest[:4]))
    plan.scenes.append(S(scene=99, kind="skit"))
    assert "script scene 99, which does not exist" in said(check(plan, *rest[:4]))


def test_a_second_page_starts_on_its_word_and_needs_time():
    lines = [("a", "Una ang sample na simula rito at saka lalabas ang sample na wakas ng test na ito")]
    script, words, starts, total, _ = timed(lines, "vertical", 0.4)
    first, second = S(scene=1, kind="skit"), S(scene=1, kind="close", at_word="saka")
    pages, found = P.timeline(P.MixedPlan(scenes=[first, second]), script, words, starts, total)
    assert not found and pages[1].t0 == pytest.approx(starts[0] + 7 * 0.4, abs=1 / P.FPS)
    second.at_word = "ito"
    assert "is up for only" in P.timeline(P.MixedPlan(scenes=[first, second]), script, words, starts, total)[1][0][1]


def test_wrong_number_of_starts_is_an_error(short):
    plan, script, words, starts, total, _ = short
    with pytest.raises(ValueError, match="start times"):
        P.timeline(plan, script, words, starts[:-1], total)


# ---------------------------------------------------------------- what each page holds
@pytest.mark.parametrize("kind, change, problem", [
    ("document", lambda s: setattr(s, "source", ""), "source is missing"),
    ("document", lambda s: setattr(s, "quote", ""), "quote is missing"),
    ("number", lambda s: setattr(s, "big_word", ""), "big_word is missing"),
    ("compare", lambda s: s.items.pop(), "1 items; it takes exactly 2"),
    ("skit", lambda s: s.cast.clear(), "0 cast; it takes 1 to 2"),
    ("checklist", lambda s: setattr(s.items[0], "mark", ""), "item 1 has no mark"),
    ("steps", lambda s: setattr(s.items[1], "at_word", ""), "item 2 has no cue word"),
    ("metaphor", lambda s: setattr(s.items[0], "art", P.Art()), "needs art"),
    ("skit", lambda s: setattr(s.items[0], "outside", True), "has no credit"),
    ("skit", lambda s: setattr(s.cast[1], "who", "the vendor"), "in the scene twice"),
    ("close", lambda s: s.cast[0].look.clear(), "drawn differently"),
    ("close", lambda s: setattr(s.cast[0].moods[0], "at_word", "alin"), "needs an opening face"),
])
def test_page_rules(short, kind, change, problem):
    plan, *rest = short
    change(page(plan, kind))
    found = check(plan, *rest[:4])
    assert problem in said(found) and page(plan, kind).scene in found


@pytest.mark.parametrize("kind, change, lost", [
    ("line", lambda s: setattr(s.items[0], "credit", "Sample credit"), "the credit 'Sample credit'"),
    ("checklist", lambda s: s.cast[0].__setattr__("says", "What is it?") or setattr(s.cast[0], "says_word", "unang"),
     "nowhere to show ask"),
    ("skit", lambda s: setattr(s.cast[0], "says", "ANO ITO?") or setattr(s.cast[0], "says_word", "kahon"),
     "the question"),
    ("bars", lambda s: setattr(s.items[0], "art", box()), "item 1's drawing"),
    ("bars", lambda s: setattr(s.items[0], "note", "Sample note"), "the item note"),
    ("compare", lambda s: setattr(s, "place", P.Art(name="place.office")), "the place"),
    ("skit", lambda s: setattr(s, "source", SOURCE), "the source"),
    ("steps", lambda s: setattr(s.items[0], "mark", "tick"), "a tick or cross"),
])
def test_anything_a_page_cannot_show_is_a_problem_and_never_left_out(short, kind, change, lost):
    plan, *rest = short
    change(page(plan, kind))
    found = check(plan, *rest[:4])
    assert "nowhere to show" in said(found) and lost in said(found) and page(plan, kind).scene in found


def test_a_credited_outside_item_passes(short):
    plan, *rest = short
    item = page(plan, "compare").items[0]
    item.outside, item.credit = True, "MADE UP"
    page(plan, "compare").layout = ""                         # what the page shows has changed, so direct it again
    plan, found = L.direct(plan, *rest[:4], VERTICAL, ITEM, artist())
    assert not found and check(plan, *rest[:4]) == {}


def test_chapter_pages_are_long_form_only_and_need_a_pause(short):
    plan, *rest = short
    plan.scenes.insert(1, S(scene=2, kind="chapter"))
    found = said(check(plan, *rest[:4]))
    assert "long-form only" in found and "needs a chapter pause" in found


def test_pages_places_and_items_must_be_the_right_sort_of_art(short):
    plan, *rest = short
    page(plan, "bars").bg = "plaid"
    page(plan, "skit").place = box()
    page(plan, "metaphor").items[1].art = P.Art(name="place.office")
    found = said(check(plan, *rest[:4]))
    assert "no 'plaid' page" in found and "'prop.box' is not a place" in found
    assert "'place.office' cannot be an item" in found


def test_unknown_art_settings_and_values(short):
    plan, *rest = short
    s = page(plan, "steps")
    s.items[0].art = P.Art(name="prop.rocket")
    s.items[1].art = P.Art(name="prop.box", params=[P.Param(key="size", value="3")])
    s.items[2].art = P.Art(name="prop.phone", params=[P.Param(key="colour", value="plaid")])
    page(plan, "peak").cast[0].moods[1].mood = "furious"
    found = said(check(plan, *rest[:4]))
    for problem in ("no drawing called 'prop.rocket'", "no setting 'size'", "cannot be 'plaid'",
                    "cannot be 'furious'"):
        assert problem in found


def test_text_settings_become_the_type_the_catalogue_asks_for():
    art = P.Art(name="prop.box", params=[P.Param(key="colour", value="Red"), P.Param(key="count", value="3"),
                                         P.Param(key="open", value="true")])
    book = {"prop.box": {"params": {"colour": ["red", "teal"], "open": [True, False],
                                    "count": {"type": "int", "min": 1, "max": 5}}}}
    assert P.convert(art, book) == {"colour": "red", "count": 3, "open": True}
    for bad in ("three", "9", "1.5"):
        art.params[1].value = bad
        with pytest.raises(ValueError, match="whole number from 1 to 5"):
            P.convert(art, book)
    with pytest.raises(ValueError, match="1 to 32 characters"):
        P.convert(P.Art(name="letters", params=[P.Param(key="text", value="A" * 33)]), CATALOGUE)


# ---------------------------------------------------------------- words on screen
@pytest.mark.parametrize("dash", [chr(8212), chr(8211)])
def test_dashes(short, dash):
    plan, *rest = short
    page(plan, "steps").items[0].text = f"Buksan {dash} kahon"
    assert "em or en dash" in said(check(plan, *rest[:4]))


def test_a_quote_must_be_word_for_word(short):
    plan, *rest = short
    page(plan, "document").quote = QUOTE.replace("made up", "invented")
    found = said(check(plan, *rest[:4]))
    assert "not word for word in the dossier" in found and "highlight 'made up for a layout test'" in found


def test_quote_marks_elsewhere_are_checked_too(short):
    plan, *rest = short
    page(plan, "steps").items[0].text = 'Ang "ibang rule"'
    assert "not word for word in the dossier: 'ibang rule'" in said(check(plan, *rest[:4]))


def test_curly_quotes_and_line_breaks_still_match_the_dossier(short):
    plan, *rest = short
    page(plan, "document").quote = f"“{QUOTE}”"
    assert check(plan, *rest[:4], dossier=DOSSIER.replace("layout test,", "layout\n  test,")) == {}


def test_no_dossier_means_no_quote_can_pass(short):
    plan, *rest = short
    assert "not word for word" in said(check(plan, *rest[:4], dossier=""))


@pytest.mark.parametrize("size, names", [(VERTICAL, ALL), (WIDE, LONG)])
def test_text_that_cannot_fit_names_its_scene(size, names):
    plan, script, words, starts, total, cards = demo(names, size == VERTICAL)
    s = page(plan, "steps")
    s.items[1].text = "Napakahabang sample na hindi kailanman magkakasya sa papel " * 5
    found = check(plan, script, words, starts, total, cards, size)
    assert list(found) == [s.scene] and "does not fit" in said(found) and "smallest readable size" in said(found)


def test_a_page_that_fits_no_layout_says_how_to_fix_it_and_never_by_changing_a_source(short, monkeypatch):
    plan, script, words, starts, total, *_ = short
    tried = []

    def refuse(page_, size, item_id, key, layout, artist_):
        tried.append(layout)
        if len(layout) % 3 == 0:
            raise L.Fit(f"the layout {layout!r} {L.OTHER_NUMBER} of people or things")
        raise L.Fit("the rare reason" if layout == sorted(L._layouts(page_.kind, True))[0] else "the usual reason")

    monkeypatch.setattr(L, "_built", refuse)
    for kind, sourced in (("document", True), ("skit", False)):
        said_, orders = set(), set()
        for n in range(6):
            fresh = plan.model_copy(deep=True)
            page(fresh, kind).layout = ""
            assert P.sourced(page(fresh, kind)) == sourced
            tried.clear()
            _, found = L.direct(fresh, script, words, starts, total, VERTICAL, f"item-{n}", artist())
            said_ |= {m for sid, m in found if sid == page(fresh, kind).scene}
            orders.add(tuple(tried))
        assert len(orders) > 1 and len(said_) == 1            # tried in different orders, with the same answer
        message = said_.pop()
        assert message.startswith(f"{kind}: the usual reason. ")
        assert ("Keep every source, its label and its rule exactly as they are" in message) == sourced
        assert ("give each source a page of its own" in message) == sourced
        assert ("split this into two pages" in message) == (not sourced)
    assert "no layout is for this many people and things. Use fewer" in L.too_full(
        P.Page(page(plan, "skit"), 0.0, 1.0, end=1.0), [f"x {L.OTHER_NUMBER} y"])


def test_a_long_headline_and_a_missing_character_are_problems(short):
    plan, *rest = short
    page(plan, "headline").text = "SOBRANG HABA NG ULONG ITO PARA SA MGA GINUPIT NA TITIK NG TEST NA SAMPLE " * 2
    page(plan, "steps").text = "SAMPLE 文"
    found = said(check(plan, *rest[:4]))
    assert "letters at least 84 px tall" in found and "font has no" in found


# ---------------------------------------------------------------- numbers and charts
@pytest.mark.parametrize("text, want", [
    ("₱42.3B", [4.23e10]), ("42.3 bilyon", [4.23e10]), ("28%", [28.0]), ("1,250", [1250.0]), ("tatlong papel", [3.0]),
    ("7-araw", [7.0]), ("walang bilang", []),
    ("A 120, B 60", [120.0, 60.0]), ("10 T-shirt", [10.0]), ("₱5M", [5e6]), ("3 milyon", [3e6])])
def test_figures(text, want):
    assert P.figures(text) == pytest.approx(want)


def test_a_figure_that_differs_from_the_narration(short):
    plan, *rest = short
    s = page(plan, "number")
    s.big = "43"
    found = check(plan, *rest[:4])
    assert list(found) == [s.scene] and "big shows '43'" in said(found)


def test_a_chart_value_must_be_spoken_or_in_the_dossier(short):
    plan, *rest = short
    page(plan, "bars").items[2].value = "31"
    assert "shows '31'" in said(check(plan, *rest[:4]))
    page(plan, "compare").items[0].value = "120"          # a dossier figure, but this is not a chart
    assert "compare: item value shows '120'" in said(check(plan, *rest[:4]))


@pytest.mark.parametrize("kind, values, problem", [
    ("bars", ["120", "marami", "30"], "must be one printed figure"), ("bars", ["120", "60%", "30"], "mix units"),
    ("bars", ["0", "0", "0"], "not all zero"), ("line", ["10", "25 to 30", "15", "40"], "one printed figure")])
def test_charts_that_cannot_be_drawn(short, kind, values, problem):
    plan, *rest = short
    for it, v in zip(page(plan, kind).items, values):
        it.value = v
    assert problem in said(check(plan, *rest[:4]))


def test_line_years_must_be_in_order(short):
    plan, *rest = short
    items = page(plan, "line").items
    items[1].text, items[2].text = items[2].text, items[1].text
    assert "years are not in order" in said(check(plan, *rest[:4]))


@pytest.mark.parametrize("text, want", [("28%", .28), ("3/10", .3), ("3 in 10", .3), ("3 SA 10", .3), ("42", None),
                                        ("3/0", None)])
def test_share(text, want):
    assert P.share(text) == want


def test_a_waffle_needs_a_share_of_a_whole(short):
    plan, *rest = short
    page(plan, "waffle").big = "28"
    assert "not a part of a whole" in said(check(plan, *rest[:4]))


def test_units_ignore_the_size_of_the_number():
    assert P.unit("₱42.3B") == P.unit("₱900M") == "₱" and P.unit("12%") == "%"


# ---------------------------------------------------------------- pace
def test_four_seconds_without_a_change_fails_a_vertical_but_not_a_long_form(short):
    plan, script, words, starts, total, _ = short
    pages, _ = P.timeline(plan, script, words, starts, total)
    assert P.still_problems(pages, total, True) == []
    s = page(plan, "skit")
    s.items.clear()
    s.cast = [who("tindera", "vendor", "deadpan")]
    pages, _ = P.timeline(plan, script, words, starts, total)
    assert [sid for sid, _ in P.still_problems(pages, total, True)] == [s.scene]
    assert P.still_problems(pages, total, False) == []


def test_two_things_must_not_land_together():
    spec = S(scene=1, kind="compare")
    assert P.pace_problems([P.Page(spec, 0, 9, {"item0": 2.0, "item1": 2.2})])
    assert P.pace_problems([P.Page(spec, 0, 9, {"item0": 2.0, "item1": 2.4, "mood0.1": 2.45})]) == []


def test_a_peak_needs_a_build_up_and_must_not_tear_in_the_review_frame():
    script = Script(scenes=[Scene(id=1, chapter="", speaker="", text="", visual="")], sources=[])
    peak = P.Page(PAGES["peak"][1], 2.0, 10.0, {"text": 2.5})
    assert "at least 0.9 s" in P.pace_problems([peak])[0][1]
    peak.cues["text"] = 3.0
    assert P.pace_problems([peak]) == []
    peak.t0, peak.cues["text"] = 0.0, 4.8                    # the reviewers look at 5.0 s
    assert "the cover tears at 4.80 s" in P.review_problems([peak], script, [0.0], 10.0)[0][1]
    peak.cues["text"] = 4.5
    assert P.review_problems([peak], script, [0.0], 10.0) == []


def test_a_page_turn_or_bare_paper_in_the_review_frame():
    script = Script(scenes=[Scene(id=1, chapter="", speaker="", text="", visual="")], sources=[])
    late = S(scene=1, kind="compare", text="SAMPLE", text_word="x", items=[I(text="a", at_word="y")] * 2)
    two = [P.Page(S(scene=1, kind="skit", cast=[who("a", "vendor", "kind")]), 0, 5), P.Page(late, 5.1, 10)]
    assert "just as the reviewers look" in P.review_problems(two, script, [0.0], 10.0)[0][1]
    two[1].t0 = 6.0
    assert P.review_problems(two, script, [0.0], 10.0) == []
    bare = [P.Page(late, 0, 10, {"text": 7.0, "item0": 8.0, "item1": 9.0})]
    assert "nothing but paper" in P.review_problems(bare, script, [0.0], 10.0)[0][1]


# ---------------------------------------------------------------- variety
def test_the_same_kind_twice_in_a_row_except_one_document(short):
    plan, *_ = short
    doc = page(plan, "document")
    plan.scenes.insert(plan.scenes.index(doc), doc.model_copy())
    assert P.variety_problems(plan, True) == []
    plan.scenes[plan.scenes.index(doc)] = doc.model_copy(update={"source": "ANOTHER SAMPLE"})
    assert "document comes twice in a row" in P.variety_problems(plan, True)[0][1]


def test_the_same_place_twice_in_a_row():
    here = P.Art(name="place.office")
    two = P.MixedPlan(scenes=[S(scene=1, kind="skit", place=here), S(scene=2, kind="peak", place=here)])
    assert "place.office comes twice in a row" in P.variety_problems(two, False)[0][1]
    two.scenes[1].place = P.Art(name="place.market")
    assert P.variety_problems(two, False) == []


def test_a_vertical_needs_four_kinds():
    three = P.MixedPlan(scenes=[S(scene=i, kind=k) for i, k in enumerate(["skit", "bars", "skit", "close"])])
    assert "only 3 kinds" in P.variety_problems(three, True)[0][1]
    assert P.variety_problems(three, False) == []
    three.scenes[2].kind = "line"
    assert P.variety_problems(three, True) == []


def test_a_sequence_from_the_last_five_videos_fails(short):
    plan, *rest = short
    mine, other = P.signature(plan), {"kinds": ["skit"], "cast": [], "bgs": ["cream"]}
    found = said(check(plan, *rest[:4], recent=[mine, other]))
    for name in ("order of scene kinds", "cast", "order of backgrounds", "order of places"):
        assert f"the {name} is the same" in found
    assert check(plan, *rest[:4], recent=[mine, *[other] * 5]) == {}          # six videos ago is fine
    page(plan, "peak").cast[0].look.append(P.Param(key="pose", value="hold"))
    assert P.signature(plan) == mine                                          # a pose does not make a new person


# ---------------------------------------------------------------- staging
def test_people_only_ask_and_never_tell_a_story_in_the_first_person(short):
    plan, *rest = short
    page(plan, "skit").cast[1].says = "Nangyari ito sa akin."
    found = said(check(plan, *rest[:4]))
    assert "may only ask a question" in found and "first person" in found


def test_words_that_stage_a_win(short):
    plan, *rest = short
    page(plan, "peak").text = "PANALO ANG SAMPLE"
    assert "reads as beating someone" in said(check(plan, *rest[:4]))


def test_a_gloating_face_beside_an_unhappy_one_or_a_failing_thing(short):
    plan, *rest = short
    cast = page(plan, "close").cast
    cast[0].moods[1].mood, cast[1].moods[1].mood = "glee", "worried"
    assert "looks like a win" in said(check(plan, *rest[:4]))
    cast[0].moods[1].mood, cast[1].moods[1].mood = "hope", "worried"
    assert check(plan, *rest[:4]) == {}
    page(plan, "skit").cast[0].moods[1].mood = "smirk"
    page(plan, "skit").cast[1].moods = [P.MoodAt(mood="kind")]
    page(plan, "skit").items[0].act = "sink"
    assert "something failing looks like a win" in said(check(plan, *rest[:4]))


# ---------------------------------------------------------------- layouts


# ---------------------------------------------------------------- layouts, on the real drawings
COMMON = ("skit", "headline", "document", "number", "compare", "checklist", "peak", "close")
OPENING = 5.0                                 # an ordinary page: not the opening one, which has its own size rules


def filled(kind: str, people: int = 0, items: int = 0, source: bool = False, asks: bool = False,
           title: bool = True) -> P.Page:
    """A page of this kind with this much on it, all in short sample words."""
    chapter = S(scene=0, kind="chapter", items=[I(art=box())])
    s = (chapter if kind == "chapter" else PAGES[kind][1]).model_copy(deep=True)
    proto = (s.items or [I(art=box())])[0]
    names = [f"{n} sample" for n in ("First", "Second", "Third", "Fourth", "Fifth", "Sixth")]
    s.cast = [who(n, "vendor", "kind") for n in ("a", "b")][:people]
    if asks:
        s.cast[0].says, s.cast[0].says_word = "Is this a sample?", "x"
    s.source, s.marks, s.place = SOURCE if source or kind == "document" else "", [], P.Art()
    s.text = s.text if title or "text" in P.RULES[kind].need else ""
    s.items = [proto.model_copy(deep=True, update={"at_word": "x", "act": "", "text": names[i]}) for i in range(items)]
    for i, it in enumerate(s.items):
        if kind in ("bars", "line", "timeline"):
            it.value = str(2001 + i if kind == "timeline" else 120 - 12 * i)
        if kind == "line":
            it.text = str(2001 + i)
        if kind in ("skit", "headline", "number", "peak", "close", "document", "chapter"):
            it.text = "BOX" if kind == "skit" else ""
    return P.Page(s, OPENING, OPENING + 9, end=OPENING + 9)


def each(kind: str):
    """Every mix of people, things, source, question and title that the rules allow."""
    rule = P.RULES[kind]
    for people in range(rule.cast[0], rule.cast[1] + 1):
        for items in range(rule.items[0], rule.items[1] + 1):
            if kind == "headline" and not people + items or kind == "document" and people and items:
                continue
            no_label = ("skit", "headline", "document", "peak", "chapter")
            for source in (False,) if kind in no_label else (False, True):
                for asks in (False, True) if people and not source and kind in ("skit", "close") else (False,):
                    for title in (True, False) if "text" not in P.RULES[kind].need else (True,):
                        yield people, items, source, asks, title


def build(page: P.Page, size, layout: str) -> tuple[L.Composer, list[dict]]:
    shot, flip = L._layouts(page.kind, size == VERTICAL)[layout]
    maker = L.Composer(page, size, ITEM, "k", shot, flip, artist())
    return maker, maker.build()


def fitting(page: P.Page, size) -> set[str]:
    out = set()
    for layout in L._layouts(page.kind, size == VERTICAL):
        try:
            L._built(page, size, ITEM, "k", layout, artist())
            out.add(layout.split(",")[0])             # a mirrored layout is not another layout
        except (L.Fit, L.Refused):
            pass
    return out


@pytest.mark.parametrize("size", [VERTICAL, WIDE])
@pytest.mark.parametrize("kind", list(P.RULES))
def test_there_are_enough_real_layouts(kind, size, record_property):
    if kind == "chapter" and size == VERTICAL:
        return
    found: set[str] = set()
    for mix in each(kind):
        page = filled(kind, *mix)
        page.card = {"num": "1", "kicker": "CHAPTER", "text": "A sample chapter"} if kind == "chapter" else None
        found |= fitting(page, size)
    record_property("layouts", sorted(found))
    print(f"LAYOUTS {'vertical' if size == VERTICAL else 'wide'} {kind}: {len(found)}: {', '.join(sorted(found))}")
    assert len(found) >= (4 if kind in COMMON else 3), found


# The fullest pages, which are refused with a clear problem: a person, every item and a source at once
TOO_FULL = {("compare", VERTICAL): [(1, 2, True, False, True)], ("checklist", VERTICAL): [(1, 5, True, False, True)]}


@pytest.mark.parametrize("size", [VERTICAL, WIDE])
@pytest.mark.parametrize("kind", [k for k in P.RULES if k != "chapter"])
def test_every_mix_of_optional_parts_has_a_layout_and_none_crashes(kind, size):
    """Each optional part missing, and all of them at once. A crash in the layout code would be a LayoutError."""
    missing = [mix for mix in each(kind) if not fitting(filled(kind, *mix), size)]
    assert missing == TOO_FULL.get((kind, size), [])


def test_a_layout_crash_is_never_the_plans_fault(short, monkeypatch):
    def broken(self, box):
        return 1 / 0

    monkeypatch.setattr(L.Composer, "main_document", broken)
    plan, *rest = short
    with pytest.raises(L.LayoutError, match="document page of script scene 3: ZeroDivisionError"):
        check(plan, *rest[:4])


def test_a_page_needs_a_saved_layout_that_exists(short):
    plan, *rest = short
    page(plan, "compare").layout = ""
    page(plan, "bars").layout = "upside down"
    found = said(check(plan, *rest[:4]))
    assert "run layout.direct first" in found and "no bars layout called 'upside down'" in found


@pytest.mark.parametrize("names, size", [(ALL, VERTICAL), (LONG, WIDE)])
def test_direct_changes_only_layouts_and_keeps_the_ones_it_is_given(names, size):
    plan, script, words, starts, total, cards = bare(names, size == VERTICAL)
    before = plan.model_dump()
    made, found = L.direct(plan, script, words, starts, total, size, ITEM, artist(), cards)
    assert not found and plan.model_dump() == before                  # the plan it was given is left alone
    assert all(s.layout for s in made.scenes)
    stripped = [{**s, "layout": ""} for s in made.model_dump()["scenes"]]
    assert stripped == before["scenes"]
    again, _ = L.direct(made, script, words, starts, total, size, ITEM, artist(), cards)
    assert again == made
    fixed = made.model_copy(deep=True)
    fixed.scenes[4].layout = ""
    got, _ = L.direct(fixed, script, words, starts, total, size, ITEM, artist(), cards)
    assert [s.layout for i, s in enumerate(got.scenes) if i != 4] == [s.layout for i, s in enumerate(made.scenes)
                                                                      if i != 4]


def test_direct_adds_a_page_for_a_chapter_pause_that_has_none():
    plan, script, words, starts, total, cards = bare(LONG, False)
    plan.scenes = [s for s in plan.scenes if s.kind != "chapter"]
    made, found = L.direct(plan, script, words, starts, total, WIDE, ITEM, artist(), cards)
    chapters = [s for s in made.scenes if s.kind == "chapter"]
    assert not found and len(chapters) == len(cards) == 1 and chapters[0].layout
    pages, timing = P.timeline(made, script, words, starts, total, cards)
    assert not timing and next(p for p in pages if p.card).spec is chapters[0]


def test_two_pages_framed_alike_or_a_weak_opening_are_problems():
    sheet = lambda kind, layout, nodes=(), src=False: {  # noqa: E731
        "scene": 1, "kind": kind, "layout": layout, "nodes": list(nodes), "sourced": src}
    head = lambda w, x: {"role": "person", "box": [x, 0, w, w], "parts": [{"t": "face", "x": 0, "w": w}]}  # noqa: E731
    close, other = sheet("skit", "a", [head(380, 100)]), sheet("peak", "b", [head(360, 110)])
    assert L.framing(close, VERTICAL) == ("close", 0)
    assert "framed like the one before" in L.shot_problems([close, other], VERTICAL)[0][1]
    assert not L.shot_problems([close, sheet("peak", "b", [head(360, 560)])], VERTICAL)
    assert "the first frame needs a close-up" in L.shot_problems([sheet("skit", "a", [head(120, 9)])], VERTICAL)[0][1]
    same = [close, sheet("document", "x", src=True), sheet("skit", "a", [head(380, 600)]),
            sheet("document", "x", src=True)]
    assert "every page with source text has the same layout" in L.shot_problems(same, VERTICAL)[0][1]


def test_an_unknown_size_is_an_error():
    with pytest.raises(ValueError, match="not .720, 1280."):
        L.frame((720, 1280))


def test_words_stay_inside_their_paper_and_never_go_below_the_smallest_size():
    f = L.frame(VERTICAL)
    for role, (big, small) in f.sizes.items():
        block = L.fit("SAMPLE TEXT", role, 700, 300, f)
        assert small <= block.size <= big and block.w <= 700 and block.h <= 300
        assert L.fit("SAMPLE TEXT", role, 700, 300, f, small).size == small
        with pytest.raises(L.Fit, match=f"at {small} px"):
            L.fit("SAMPLE TEXT " * 30, role, 300, 100, f)


# ---------------------------------------------------------------- people
PEOPLE = {"long hair": {"gender": "woman", "hair": "long"}, "ponytail": {"gender": "woman", "hair": "ponytail"},
          "hijab": {"hijab": "teal"}, "thinking": {"pose": "think"}, "hat": {"work": "farmer"},
          "child": {"age": "child"}, "leaning": {"lean": "left"}}


@pytest.mark.parametrize("size", [VERTICAL, WIDE])
@pytest.mark.parametrize("look", list(PEOPLE))
def test_only_the_head_sets_a_persons_size_and_every_box_stays_clear(look, size):
    p = filled("skit", 1, 1, asks=True)
    p.spec.cast[0].look = [P.Param(key=k, value=v) for k, v in PEOPLE[look].items()]
    p.spec.cast[0].moods = [P.MoodAt(mood="kind"), P.MoodAt(mood="shock", at_word="x")]
    made = 0
    for layout in L._layouts("skit", size == VERTICAL):
        try:
            maker, nodes = build(p, size, layout)
        except L.Fit:
            continue
        made += 1
        person = next(n for n in nodes if n["role"] == "person")
        pic, *faces = person["parts"]
        real = [maker.artist.draw("person", a["params"], L.number(ITEM, "a")) for a in pic["art"]]
        assert all((r.w, r.h) == (real[0].w, real[0].h) for r in real)
        k = pic["w"] / (pic["crop"][2] - pic["crop"][0])
        left, top = person["box"][0] - pic["crop"][0] * k, person["box"][1] - pic["crop"][1] * k
        head = faces[0]
        want = [min(r.faces[0][0] for r in real), min(r.faces[0][1] for r in real),
                max(r.faces[0][2] for r in real), max(r.faces[0][3] for r in real)]
        got = [person["box"][0] + head["x"], person["box"][1] + head["y"]]
        got += [got[0] + head["w"], got[1] + head["h"]]
        assert got == pytest.approx([left + want[0] * k, top + want[1] * k, left + want[2] * k, top + want[3] * k],
                                    abs=1)
        assert len(faces) >= max(len(r.faces) for r in real)      # every box is kept, not only the head
        assert pic["w"] <= pic["crop"][2] - pic["crop"][0] + 1     # never enlarged
        f = L.frame(size)
        for box_ in faces:
            spot = (person["box"][0] + box_["x"], person["box"][1] + box_["y"], box_["w"], box_["h"])
            assert spot[1] + spot[3] < f.ground and not L.overlap(spot, f.caps)
            for n in nodes:
                if n["role"] in ("item", "paper", "bubble"):
                    assert not L.overlap(spot, L.turned(tuple(n["box"]), n["rot"])), (layout, n["id"])
    assert made >= 2
    if look in ("long hair", "hijab", "thinking"):
        assert len(faces) > 1                                     # these really do have more than a head box


def test_anything_over_any_box_of_a_person_is_refused():
    p = filled("skit", 1, 0)
    p.spec.cast[0].look = [P.Param(key="gender", value="woman"), P.Param(key="hair", value="long")]
    layout = next(iter(n for n in L._layouts("skit", True) if n in fitting_names(p)))
    maker, nodes = build(p, VERTICAL, layout)
    person = next(n for n in nodes if n["role"] == "person")
    faces = [q for q in person["parts"] if q["t"] == "face"]
    assert len(faces) > 1
    for face in faces:
        x, y = person["box"][0] + face["x"] + 5, person["box"][1] + face["y"] + 5
        maker.node("item", (x, y, 20, 20), [])
        with pytest.raises(L.Fit, match="would be covered by item"):
            maker.check()
        maker.nodes.pop()
    maker.check()


def fitting_names(page: P.Page) -> set[str]:
    out = set()
    for layout in L._layouts(page.kind, True):
        try:
            build(page, VERTICAL, layout)
            out.add(layout)
        except L.Fit:
            pass
    return out


def test_bodies_never_end_in_mid_air(short):
    seen = {"desk": 0, "full": 0}
    for names, size in ((ALL, VERTICAL), (LONG, WIDE)):
        plan, script, words, starts, total, cards = demo(names, size == VERTICAL)
        pages, _ = P.timeline(plan, script, words, starts, total, cards, size == VERTICAL)
        for p, key in zip(pages, L.keys(pages)):
            nodes = L.compose(p, size, ITEM, key, artist())["nodes"]
            for n in (n for n in nodes if n["role"] == "person"):
                body = n["parts"][0]["art"][0]["params"]["body"]
                seen[body] += 1
                low, ground = n["box"][1] + n["box"][3], L.frame(size).ground
                front = [g for g in nodes if g["role"] == "ground" and g["parts"][0]["t"] == "img"]
                assert low < ground if body == "full" else low > ground + 20 and front[0]["z"] > n["z"]
    assert seen["desk"]


# ---------------------------------------------------------------- places, pages and furniture
@pytest.mark.parametrize("size, shape", [(VERTICAL, "tall"), (WIDE, "wide")])
@pytest.mark.parametrize("style", ["frame", "card"])
def test_a_place_is_drawn_for_this_shape_and_never_stretched_or_enlarged(size, shape, style):
    p = filled("skit", 1, 0)
    p.spec.place = P.Art(name="place.office", params=[P.Param(key="style", value=style)])
    layout = next(n for n in L._layouts("skit", size == VERTICAL) if can(p, size, n))
    _, nodes = build(p, size, layout)
    n = next(n for n in nodes if n["role"] == "place")
    part, f = n["parts"][0], L.frame(size)
    assert part["art"][0]["params"]["style"] == style and part["art"][0]["params"]["shape"] == shape
    kx, ky = part["w"] / (part["crop"][2] - part["crop"][0]), part["h"] / (part["crop"][3] - part["crop"][1])
    assert kx == pytest.approx(ky, abs=0.002) and kx <= 1.0001
    if style == "frame":
        assert kx == 1
        x, y, w, h = n["box"]
        # even at the top of its jump, before the camera has pushed in at all, no edge shows
        assert x < 0 and y + L.SHAKE < 0 and x + w > f.w and y + h - L.SHAKE > f.h


def can(page: P.Page, size, layout: str) -> bool:
    try:
        build(page, size, layout)
        return True
    except L.Fit:
        return False


def test_a_place_that_would_show_its_edge_stops_the_build(monkeypatch):
    p = filled("skit", 1, 0)
    p.spec.place = P.Art(name="place.office", params=[P.Param(key="style", value="frame")])
    layout = next(n for n in L._layouts("skit", True) if can(p, VERTICAL, n))
    monkeypatch.setattr("tfs.media.mixed.world.SHAKE", 12)
    with pytest.raises(ValueError, match="would show its edge"):
        build(p, VERTICAL, layout)


def test_a_setting_the_plan_gives_is_never_changed():
    maker, _ = build(filled("bars", 0, 2), VERTICAL, "standing")
    assert maker.pick("place.office", {"layout": "c", "style": "card"}) == {"layout": "c", "style": "card",
                                                                          "shape": "tall"}
    with pytest.raises(ValueError, match="this film's shape is 'tall', not 'wide'"):
        maker.pick("place.office", {"shape": "wide"})


def test_settings_the_layout_decides_must_be_left_out(short):
    plan, *rest = short
    page(plan, "skit").place.params.append(P.Param(key="shape", value="tall"))
    page(plan, "peak").cast[0].look.append(P.Param(key="body", value="full"))
    found = said(check(plan, *rest[:4]))
    assert "leave 'shape' out of place.office" in found and "leave 'body' out of the vendor" in found


def test_refused_art_is_found_before_anything_is_drawn(short, monkeypatch):
    plan, *rest = short
    s = page(plan, "checklist")
    s.cast[0].look = [P.Param(key="gender", value="man"), P.Param(key="hijab", value="teal")]
    drawn = []
    real = artist()
    spy = L.Artist(lambda name, params, seed: drawn.append((name, params)) or real.draw(name, params, seed),
                   real.catalogue, real.ink)
    monkeypatch.setattr(L, "library_artist", lambda work: spy)
    found = check(plan, *rest[:4])
    assert "cannot have" in said(found) and "a hijab is worn by women" in said(found) and s.scene in found
    assert drawn and not any(p.get("hijab") == "teal" for _, p in drawn)


# ---------------------------------------------------------------- marks
PLAIN = {"params": {"a": ["x", "y"]}, "defaults": {"a": "x"}}


@pytest.mark.parametrize("marks, want", [
    ([], set()), ([{"when": {}, "marks": ["money"]}, {"when": {"a": ["x"]}, "marks": ["id_tag"]}], {"money", "id_tag"}),
    ([{"when": {"a": ["y"]}, "marks": ["money"]}], set()), ([{"when": {}, "marks": ["source_card"]}], {"source_card"}),
    (None, None), ("money", None), ({"money": 1}, None), ([None], None), (["money"], None), ([{"when": {}}], None),
    ([{"marks": ["money"]}], None), ([{"when": None, "marks": []}], None), ([{"when": {}, "marks": None}], None),
    ([{"when": {}, "marks": "money"}], None), ([{"when": {}, "marks": ["gold"]}], None),
    ([{"when": {}, "marks": [3]}], None), ([{"when": {"b": ["x"]}, "marks": []}], None),
    ([{"when": {"a": "x"}, "marks": []}], None), ([{"when": {"a": []}, "marks": []}], None),
    ([{"when": {}, "marks": ["money", "money"]}], None), ([{"when": {}, "marks": ["source_card", "money"]}], None),
    ([{"when": {}, "marks": ["source_card"]}, {"when": {}, "marks": ["decoration"]}], None),
    ([{"when": {"a": ["y"]}, "marks": ["gold"]}], None)])            # a broken rule counts even when it does not apply
def test_missing_or_broken_marks_are_unknown(marks, want):
    assert P.marked("thing", {}, {"thing": {**PLAIN, "marks": marks}}) == want
    assert P.marked("thing", {}, {"thing": PLAIN}) is None and P.marked("other", {}, {"thing": PLAIN}) is None
    assert P.marked("thing", {}, {"thing": None}) is None


@pytest.mark.parametrize("key, value, ok", [
    ("a", "x", True), ("a", "z", False), ("a", 1, False), ("n", 3, True), ("n", 9, False), ("n", True, False),
    ("t", "word", True), ("t", "", False), ("t", "w" * 9, False), ("e", "red", True), ("e", "red blue", True),
    ("e", "red green", False), ("e", "", False), ("gone", "x", False), ("broken", "x", False)])
def test_a_setting_must_be_in_the_catalogue_with_a_value_it_allows(key, value, ok):
    entry = {"params": {"a": ["x", "y"], "n": {"type": "int", "min": 1, "max": 5}, "t": {"type": "text", "max": 8},
                        "broken": None},
             "picks": {"e": {"values": {"type": "each", "values": ["red", "blue"]}, "plan": False}}}
    assert P.allows(entry, key, value) is ok


@pytest.mark.parametrize("pairs, asked, wrong", [
    ((("a", "x"), ("b", False), ("c", "p")), {"a": "x", "b": False}, []),
    ((("a", "x"), ("b", None), ("c", "p")), {"a": "x"}, []),                    # it has no use for b
    ((("a", "x"), ("b", None), ("c", "p")), {"b": False}, ["b"]),               # but b was asked for
    ((("a", "x"), ("b", 0), ("c", "p")), {"b": False}, ["b"]), ((("a", "x"), ("b", 0), ("c", "p")), {}, ["b"]),
    ((("a", "x"), ("b", "False"), ("c", "p")), {"b": False}, ["b"]),
    ((("a", "y"), ("b", False), ("c", "p")), {"a": "x"}, ["a"]),
    ((("a", "z"), ("b", False), ("c", "p")), {}, ["a"]), ((("a", "x"), ("b", False), ("c", "q")), {}, ["c"]),
    ((("a", "x"), ("b", False)), {}, ["c"]), ((("a", "x"), ("b", False), ("c", "p"), ("d", 1)), {}, ["d"]),
    ((("b", False), ("a", "x"), ("c", "p")), {}, ["their order"]),
    (None, {}, None), ({"a": "x"}, {}, None), ((("a",),), {}, None), ([("a", "x")], {}, None)])
def test_a_finished_pieces_settings_must_be_exactly_right(pairs, asked, wrong):
    entry = {"params": {"a": ["x", "y"], "b": [False, True]}, "picks": {"c": {"values": ["p"], "plan": False},
                                                                      "a": {"values": ["x", "y"], "plan": True}}}
    assert base.wrong_settings(pairs, asked, entry) == wrong


def test_a_finished_piece_that_differs_from_the_catalogue_stops_everything(monkeypatch, tmp_path):
    real, made = library.make, {}

    def make(req, folder):
        piece = SimpleNamespace(**vars(real(req, folder)))
        piece.marks, piece.settings = made["marks"], made.get("settings", piece.settings)
        return piece

    monkeypatch.setattr(library, "make", make)
    for bad in (None, (), ("gold",), ["decoration", "decoration"]):
        made["marks"] = bad
        with pytest.raises(L.Unmarked, match="before anything is rendered"):
            L.library_artist(pieces()).draw("paper.tape", {}, 1)
    made["marks"] = ("decoration",)
    good = L.library_artist(pieces()).draw("paper.tape", {"colour": "teal"}, 1).settings
    assert dict(good)["colour"] == "teal"
    for bad in (None, {}, (("colour", "red"),), (("colour", "teal"), ("glow", "on")),
                (("colour", "teal"), ("w", 99999))):
        made["settings"] = bad
        with pytest.raises(L.Unmarked, match="does not have the settings"):
            L.library_artist(pieces()).draw("paper.tape", {"colour": "teal"}, 1)


def test_money_and_name_tags_need_permission_and_unknown_art_needs_both(short):
    plan, *rest = short
    s = page(plan, "compare")
    s.items[0].art = P.Art(name="prop.coins")
    assert "prop.coins shows money" in said({0: [m for _, m in P.art_problems(plan, CATALOGUE)]})
    s.allow = ["id_tag"]
    assert "prop.coins shows money" in said({0: [m for _, m in P.art_problems(plan, CATALOGUE)]})
    s.allow = ["money"]
    assert not P.art_problems(plan, CATALOGUE)
    blind = {**CATALOGUE, "prop.coins": {k: v for k, v in CATALOGUE["prop.coins"].items() if k != "marks"}}
    assert "may show id_tag" in said({0: [m for _, m in P.art_problems(plan, blind)]})


# ---------------------------------------------------------------- source text: one planted fault for each rule
def sources(text: str = "The sample rule says one thing.", more: str = "The other sample rule.") -> P.Page:
    """Two sources side by side: one says much more than the other."""
    s = S(scene=1, kind="compare", bg="sky", text="TWO SAMPLE RULES", items=[
        I(text=text, source="SAMPLE RULE A", at_word="x"), I(text=more, source="SAMPLE RULE B", at_word="y")])
    return P.Page(s, OPENING, OPENING + 12, end=OPENING + 12)


SOURCED = {"document": lambda: filled("document"), "document and person": lambda: filled("document", 1),
           "number": lambda: filled("number", 0, 0, True), "bars": lambda: filled("bars", 0, 3, True),
           "compared": sources}


@pytest.mark.parametrize("size", [VERTICAL, WIDE])
@pytest.mark.parametrize("what", list(SOURCED))
def test_source_text_is_on_plain_marked_cards_with_everything_clear_of_it(what, size):
    made = 0
    for layout in L._layouts(SOURCED[what]().kind, size == VERTICAL):
        p = SOURCED[what]()
        if not can(p, size, layout):
            continue
        maker, nodes = build(p, size, layout)
        made += 1
        cards = [n for n in nodes if n.get("src")]
        assert cards and all(n["rot"] == 0 for n in cards)
        for n in nodes:
            for part in n["parts"]:
                if part["t"] == "img":
                    assert "decoration" not in part["marks"][0], (layout, part["art"])
                if part["t"] == "ln" and P.source_field(part["of"]):
                    assert n in cards and part["c"] == library.SOURCE_INK
                    assert part["s"] >= 40
        for card in cards:
            paper = next(q for q in card["parts"] if q["t"] == "img")
            size_ = CATALOGUE[paper["art"][0]["name"]]["sizes"][paper["art"][0]["params"]["size"]]
            assert ("vertical" if size == VERTICAL else "wide") in size_["suits"]
            assert paper["w"] == paper["crop"][2] - paper["crop"][0]              # never stretched or enlarged
            x0, y0, x1, y1 = size_["paper"]
            assert [round(v) for v in card["box"][2:]] == [x1 - x0, y1 - y0]
        ask = next(n for n in nodes if n["role"] == "page")["parts"][0]["art"][0]["params"]
        assert ask["news"] is False
    assert made >= 2, what


def fault(maker: L.Composer, change, says: str) -> None:
    saved = copy.deepcopy(maker.nodes)
    change(maker)
    with pytest.raises(L.Fit, match=says):
        maker.check()
        maker.check_world()
    maker.nodes[:] = saved
    maker.check()
    maker.check_world()


def card_of(maker: L.Composer) -> dict:
    return next(n for n in maker.nodes if n.get("src"))


def near(maker: L.Composer, gap: float, role: str = "news", **more) -> None:
    x, y, w, h = card_of(maker)["box"]
    maker.node(role, (x, y - gap - 10, w, 10), more.pop("parts", []), **more)


@pytest.mark.parametrize("size", [VERTICAL, WIDE])
def test_planted_source_faults_in_a_page_are_caught(size):
    p = filled("document")
    layout = next(n for n in L._layouts("document", size == VERTICAL) if can(p, size, n))
    maker, _ = build(p, size, layout)
    line = lambda m: next(q for q in card_of(m)["parts"] if q["t"] == "ln")  # noqa: E731
    paper = lambda m: next(q for q in card_of(m)["parts"] if q["t"] == "img")  # noqa: E731
    back = lambda m: next(n for n in m.nodes if n["role"] == "page")["parts"][0]  # noqa: E731
    # 1. plain paper, and nothing near it
    for role in ("news", "place", "ghost", "string"):
        fault(maker, lambda m, role=role: near(m, 20, role), "too close to source text")
    fault(maker, lambda m: paper(m).update(marks=[["decoration"]]), "not on paper marked as safe")
    fault(maker, lambda m: paper(m).update(marks=[None]), "not on paper marked as safe")
    fault(maker, lambda m: paper(m).update(marks=[[]]), "not on paper marked as safe")
    fault(maker, lambda m: back(m).update(marks=[["decoration"]]), "not known to be plain")
    fault(maker, lambda m: back(m).update(marks=[None]), "not known to be plain")
    fault(maker, lambda m: card_of(m).pop("src"), "is source text but is not on a source card")
    # 4. its own label stays on it, and it stands straight
    fault(maker, lambda m: card_of(m).update(parts=[q for q in card_of(m)["parts"] if q.get("of") != "source"]),
          "apart from its label")
    fault(maker, lambda m: card_of(m).update(rot=1.5), "never turned")
    fault(maker, lambda m: [q.update(s=34) for q in card_of(m)["parts"] if q.get("of") == "source"], "needs 40")
    # 6. the library's own ink
    fault(maker, lambda m: line(m).update(c="#C8202F"), "own ink")
    # 7. people, questions and their tails keep further away
    fault(maker, lambda m: near(m, 40, "bubble"), "too close to source text")
    fault(maker, lambda m: near(m, 70, "bubble", parts=[{"t": "tail", "x": 0, "y": 0, "w": 1, "h": 1}]),
          "too close to source text")


@pytest.mark.parametrize("size", [VERTICAL, WIDE])
def test_planted_faults_in_a_comparison_are_caught(size):
    p = sources()
    for layout in (n for n in L._layouts("compare", size == VERTICAL) if can(p, size, n)):
        maker, nodes = build(p, size, layout)
        pair = [n for n in nodes if n.get("pair")]
        assert len(pair) == 2 and pair[0]["sizes"] == pair[1]["sizes"] and pair[0]["card"] == pair[1]["card"]
        assert pair[0]["box"][2:] == pair[1]["box"][2:]
        pick = lambda m: [n for n in m.nodes if n.get("pair")][1]  # noqa: E731
        axis = 1 if maker.shot.how == "side" else 0
        fault(maker, lambda m: pick(m)["box"].__setitem__(axis, pick(m)["box"][axis] + 6), "matching cards|touch|safe")
        fault(maker, lambda m: pick(m)["sizes"].update(body=99), "matching cards")
        fault(maker, lambda m: pick(m).update(card="source.card 800x300 other"), "matching cards")
        fault(maker, lambda m: [a["params"].update(texture="other") for q in pick(m)["parts"] if q["t"] == "img"
                                for a in q["art"]], "matching cards")
        fault(maker, lambda m: pick(m).pop("pair"), "matching cards")


def test_compared_cards_match_even_when_one_says_far_more():
    long = sources("The first sample rule says a good deal more than the other one does, all made up.", "Short.")
    both = [n for n in L._layouts("compare", True) if can(long, VERTICAL, n)]
    assert both
    _, nodes = build(long, VERTICAL, both[0])
    a, b = (n for n in nodes if n.get("pair"))
    assert a["sizes"] == b["sizes"] and a["box"][2:] == b["box"][2:]
    too_long = sources("Sample words that go on. " * 40)
    assert not [n for n in L._layouts("compare", True) if can(too_long, VERTICAL, n)]      # never shrunk or cut


def found_in(plan: P.MixedPlan, short) -> str:
    _, script, words, starts, total, _ = short
    pages, _ = P.timeline(plan, script, words, starts, total, (), True)
    return said({0: [m for _, m in P.source_problems(plan, pages, DOSSIER, CATALOGUE)]})


def test_planted_source_faults_in_a_plan_are_caught(short):
    def plan_with(kind: str, **change):
        plan = short[0].model_copy(deep=True)
        for k, v in change.items():
            setattr(page(plan, kind), k, v)
        return plan

    person = who("a", "none", "kind")
    point = person.model_copy(update={"look": [P.Param(key="pose", value="point")]})
    ask = person.model_copy(update={"says": "Is it?", "says_word": "x"})
    two = [I(text="One", source="A", at_word="x"), I(text="Two", at_word="y")]
    for plan, says in (
            (plan_with("headline", text="42 SAMPLES?"), "never show a figure"),
            (plan_with("headline", text="This sample rule is made up"), "never show a source's own words"),
            (plan_with("number", text_word="papel"), "always appear together"),
            (plan_with("bars", items=[I(text="A", value="1", source="X")]), "only a comparison's items"),
            (plan_with("compare", items=two), "needs its own label"),
            (plan_with("compare", items=[I(text="One", source="A", act="grow"), I(text="Two", source="B")]),
             "neither looks like the winner"),
            (plan_with("compare", source="X", items=[I(text="One", source="A"), I(text="Two", source="B")]),
             "one label on each card"),
            (plan_with("peak", source="X"), "cannot show source text"),
            (plan_with("document", place=P.Art(name="place.office")), "cannot have a place"),
            (plan_with("document", cast=[point]), "could seem to point at"),
            (plan_with("document", cast=[ask]), "could seem to come from the source"),
            (plan_with("document", marks=[P.Mark(text="ade up for", at_word="gawa")]), "whole words"),
            (plan_with("document", marks=[P.Mark(text="made up ", at_word="gawa")]), "whole words"),
            (plan_with("document", quote=QUOTE * 4), "it needs"),
            (plan_with("document", bg="unknown"), "not known to be plain")):
        assert says in found_in(plan, short), says
    assert found_in(short[0], short) == ""


def test_any_plain_page_colour_may_be_behind_a_card():
    colours = CATALOGUE["paper.page"]["params"]["colour"]
    plain = [c for c in colours if P.plain_page(P.marked("paper.page", {"colour": c, "news": False}, CATALOGUE))]
    assert "cream" in plain and len(plain) > 3
    assert not any(P.plain_page(P.marked("paper.page", {"colour": c, "news": True}, CATALOGUE)) for c in colours)
    assert not P.plain_page(None) and P.plain_page(set()) and P.plain_page({"source_page"})
    assert not P.plain_page({"decoration"}) and not P.plain_page({"money"})


def test_highlights_cover_exactly_their_words_line_by_line():
    p = filled("document")
    p.spec.marks = [P.Mark(text="made up for a layout test", at_word="x"), P.Mark(text="not a real rule", at_word="y")]
    count = 0
    for size in (VERTICAL, WIDE):
        for layout in (n for n in L._layouts("document", size == VERTICAL) if can(p, size, n)):
            _, nodes = build(p, size, layout)
            n = next(n for n in nodes if n.get("marks"))
            assert n["tan"] == library.SOURCE_HIGHLIGHT
            got: dict[int, list[str]] = {}
            order = []
            for q in (q for q in n["parts"] if q["t"] == "ln"):
                for a, b, i, m in q.get("hl", []):
                    piece = q["text"][a:b]
                    assert piece == piece.strip() and piece              # no space before or after the words
                    assert (a == 0 or not q["text"][a - 1].isalnum()) and (
                        b == len(q["text"]) or not q["text"][b].isalnum())                    # whole words
                    got.setdefault(m, []).append(piece)
                    order.append(i)
            assert {m: " ".join(x) for m, x in got.items()} == {0: p.spec.marks[0].text, 1: p.spec.marks[1].text}
            assert order == list(range(len(order)))
            count += 1
    assert count > 4


# ---------------------------------------------------------------- the hook, English, faces
@pytest.mark.parametrize("change, hook, says", [
    (lambda s: None, "ONLY A TEST", "word for word"), (lambda s: setattr(s, "text", "Only a test?"), HOOK, "word for"),
    (lambda s: None, "", "no approved hook"), (lambda s: setattr(s, "text_word", "lang"), HOOK, "leave text_word"),
    (lambda s: setattr(s, "cast", []), HOOK, "needs a person or a drawing"),
    (lambda s: setattr(s, "source", "X"), HOOK, "cannot show source text"),
    (lambda s: setattr(s, "kind", "bars"), HOOK, "must be a headline")])
def test_the_opening_page_is_the_approved_hook(short, change, hook, says):
    plan, script, words, starts, total, _ = short
    change(plan.scenes[0])
    pages, _ = P.timeline(plan, script, words, starts, total, (), True)
    assert says in said({0: [m for _, m in P.hook_problems(plan, pages, hook)]})


def test_a_hook_must_be_left_alone_and_large(short):
    plan, script, words, starts, total, _ = short
    pages, _ = P.timeline(plan, script, words, starts, total, (), True)
    assert not P.hook_problems(plan, pages, HOOK)
    pages[0].t1 = 1.4
    assert "would reach the hook" in P.hook_problems(plan, pages, HOOK)[0][1]
    maker, _ = build(P.Page(plan.scenes[0], 0.0, 5.0, end=5.0), VERTICAL, plan.scenes[0].layout)
    for n in maker.nodes:
        if n.get("letter") is not None:
            n["tall"] = 40
    with pytest.raises(L.Fit, match="opening hook would be 40"):
        maker.check()


@pytest.mark.parametrize("text, terms, ok", [
    ("WHAT SHOULD WE TEST NEXT?", [], True), ("MAY TEST AT NO COST TO ONE", [], True),
    ("ALIN ANG TAMA?", [], False), ("NAG-TEST WE DID", [], False), ("I-CHECK THIS", [], False),
    ("TWELVE BUWAN", [], False), ("SAMPLE NG BAYAN ACT", [], False),
    ("SAMPLE NG BAYAN ACT", ["Sample ng Bayan Act"], True),
    ("SAMPLE NG BAYAN ACT AND WALANG IBA", ["Sample ng Bayan Act"], False), ('"WALANG SAMPLE"', [], True),
    ("CO-PAY AND RE-CHECK", [], True)])
def test_words_on_screen_are_in_english(short, text, terms, ok):
    plan = short[0]
    s = page(plan, "close")
    s.text, s.terms = text, terms
    book = DOSSIER + " The Sample ng Bayan Act."
    found = P.language_problems(plan, book)
    assert (not found) == ok, found
    if not ok:
        assert found[0][0] == s.scene


def test_terms_must_be_in_the_dossier_and_quotes_are_left_alone(short):
    plan = short[0]
    page(plan, "close").terms = ["Batas ng Wala"]
    assert "is not in the dossier" in P.language_problems(plan, DOSSIER)[0][1]
    page(plan, "close").terms = []
    page(plan, "document").quote = "Walang tunay na rule."
    assert not P.language_problems(plan, DOSSIER)


@pytest.mark.parametrize("hook", ["TEST LANG PO", '"TEST LANG PO"', "\u201cTEST LANG PO\u201d", "BAKIT A TEST?"])
def test_the_opening_hook_is_always_english_even_in_quote_marks(short, hook):
    plan, *rest = short
    assert not P.language_problems(plan, DOSSIER)
    plan.scenes[0].text = hook
    found = P.language_problems(plan, DOSSIER + f" It says {hook}.")
    assert [sid for sid, _ in found] == [plan.scenes[0].scene] and "is not all in English" in found[0][1]
    assert "is not all in English" in said(check(plan, *rest[:4], hook=hook))


def test_no_setting_can_allow_a_taglish_hook(short):
    plan, *rest = short
    with pytest.raises(TypeError, match="taglish_hook"):
        check(plan, *rest[:4], taglish_hook=True)
    old = plan.model_dump()
    assert P.MixedPlan.model_validate(old) == plan              # the same plan without the old field still loads
    for where in (old, old["scenes"][0], old["scenes"][0]["cast"][0], old["scenes"][1]["items"][0]):
        for value in (True, False, None):
            where["taglish_hook"] = value
            for load in (lambda: P.MixedPlan.model_validate(old),
                         lambda: P.MixedPlan.model_validate_json(json.dumps(old))):
                with pytest.raises(ValueError, match="(?s)taglish_hook.*not permitted"):
                    load()
        del where["taglish_hook"]
    assert P.MixedPlan.model_validate(old) == plan
    assert not [f for f in sorted((ROOT / "src/tfs/media/mixed").glob("*.py"))
                if "taglish_hook" in f.read_text(encoding="utf-8")]


def test_a_mocking_face_needs_clearance_for_that_exact_page(short):
    plan, script = short[0], short[1]
    s = page(plan, "checklist")
    s.cast[0].moods[0].mood = "sideeye"
    found = P.face_problems(plan, script, ())
    mark = P.fingerprint(s, next(sc.text for sc in script.scenes if sc.id == s.scene))
    assert found[0][0] == s.scene and mark in found[0][1]
    assert not P.face_problems(plan, script, [mark])
    s.items[0].text = "Another sample"                        # any change needs a new clearance
    assert P.face_problems(plan, script, [mark])
    s.cast[0].moods[0].mood = "kind"
    page(plan, "compare").items[0].art = P.Art(name="prop.phone", params=[P.Param(key="face", value="smug")])
    assert "smug" in P.face_problems(plan, script, [mark])[0][1]


def test_what_only_a_person_can_judge_is_listed_and_never_passed(short):
    plan = short[0]
    page(plan, "compare").items[0].art = P.Art(name="prop.coins")
    asked = P.human_checks(plan, CATALOGUE)
    text = said(asked)
    for part in ("seem to speak for", "seem to overrule", "money or an amount used as decoration",
                 "shown only by a lanyard", "tell a story or make a claim"):
        assert part in text, part


# ---------------------------------------------------------------- the shared list of what is on each page
@pytest.mark.parametrize("names, size", [(ALL, VERTICAL), (LONG, WIDE)])
def test_the_list_has_every_word_and_drawing_from_the_pages_themselves(names, size):
    plan, script, words, starts, total, cards = demo(names, size == VERTICAL)
    pages, _ = P.timeline(plan, script, words, starts, total, cards, size == VERTICAL)
    listed = L.finished(pages, size, ITEM, artist())
    assert [(x["scene"], x["kind"]) for x in listed] == [(p.spec.scene, p.kind) for p in pages]
    sheets, turns = L.whole(pages, size, ITEM, artist())
    for i, (made, p, sheet) in enumerate(zip(listed, pages, sheets)):
        assert set(made) == {"scene", "kind", "texts", "art"}
        # The incoming turn belongs to this page. The vertical loop also reprises the opener.
        windows = [sheet["show"]]
        nodes = list(sheet["nodes"])
        if i or size == VERTICAL:
            turn = turns[i - 1]
            windows.append((turn["t"] - turn["d"] / 2, turn["t"] + turn["d"] / 2))
            nodes.extend(turn["nodes"])
        if i == 0 and size == VERTICAL:
            windows.append(sheets[-1]["show"])
            nodes.extend(sheets[-1]["nodes"])
        for x in [*made["texts"], *made["art"]]:
            assert isinstance(x["start"], int) and isinstance(x["end"], int)
            assert any(L.first_frame(a) <= x["start"] < x["end"] <= L.first_frame(b)
                       for a, b in windows), (p.kind, x)
        assert all(set(x) == {"where", "text", "from", "start", "end"} and x["from"] for x in made["texts"])
        for x in made["art"]:
            assert set(x) == {"name", "params", "words", "marks", "start", "end"}
            entry = CATALOGUE[x["name"]]
            assert type(x["params"]) is tuple
            assert [k for k, _ in x["params"]] == sorted({*entry["params"], *entry["picks"]})
            used = {k: v for k, v in x["params"] if v is not None}
            assert set(x["marks"]) == P.marked(x["name"], used, CATALOGUE)
        said_ = [x["text"].upper() for x in made["texts"]]
        for name, text in P.shown(p.spec):
            assert name == "text" or any(text.upper() in x for x in said_), (p.kind, name, text)
        drawn = {a["name"] for n in nodes for q in n["parts"] if q["t"] == "img" for a in q["art"]}
        assert {x["name"] for x in made["art"]} == drawn
    faces = [x for p, m in zip(pages, listed) for x in m["art"] if x["name"] == "person" and p.kind == "headline"]
    if size == VERTICAL:
        assert dict(faces[-1]["params"])["mood"] == "deadpan"
        assert faces[-1]["start"] == L.first_frame(sheets[-1]["t0"])
        faces = faces[:-1]
    assert [dict(x["params"])["mood"] for x in faces] == ["deadpan", "shock", "kind"]
    assert all(a["end"] == b["start"] for a, b in zip(faces, faces[1:]))


@pytest.mark.parametrize("change, says", [
    (lambda n: n["parts"][0]["words"].__setitem__(0, None), "are unknown"),
    (lambda n: n["parts"][0]["marks"].__setitem__(0, None), "are unknown"),
    (lambda n: n["parts"][0]["art"][0].update(settings=None), "are unknown"),
    (lambda n: n["parts"][0]["art"][0].update(settings={}), "has the wrong settings: unreadable"),
    (lambda n: n["parts"][0]["art"][0].update(settings=n["parts"][0]["art"][0]["settings"][1:]),
     "has the wrong settings: .'shape'"),
    (lambda n: n["parts"][0]["art"][0]["params"].update(texture="other"), "has the wrong settings: .'texture'"),
    (lambda n: n["parts"][0]["marks"].__setitem__(0, ["money"]), "not marked as the catalogue says"),
    (lambda n: [q.update(of="") for q in n["parts"] if q["t"] == "ln"], "nobody knows where"),
    (lambda n: [q.update(text="SOMETHING ELSE") for q in n["parts"] if q["t"] == "ln"], "is not on the page")])
def test_anything_missing_unknown_or_different_makes_the_list_fail(short, monkeypatch, change, says):
    plan, script, words, starts, total, _ = short
    pages, _ = P.timeline(plan, script, words, starts, total, (), True)
    made = copy.deepcopy(L.sheets(pages, VERTICAL, ITEM, artist()))
    change(next(n for n in made[2]["nodes"] if n.get("src")))
    monkeypatch.setattr(L, "sheets", lambda *a: made)
    with pytest.raises(L.Incomplete, match=says):
        L.finished(pages, VERTICAL, ITEM, artist())
