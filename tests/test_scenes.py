"""Scene templates: the plan check, the page builder, and the rule that nothing renders until the page built itself."""
import copy
import json
import re

import pytest

from tfs.media import atlas
from tfs.media.scenes import geo, page, spec


def plan() -> dict:
    """A made-up plan that uses every template once, apart from the map and the graph (see charted)."""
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


def charted() -> dict:
    """The same plan with a map and a graph before the sources card, so every template is used once."""
    sp = plan()
    for s in sp["scenes"][5:]:
        s.update(t0=s["t0"] + 8, t1=s["t1"] + 8)
    sp["scenes"][5]["follow_t"] += 8
    sp["scenes"][5:5] = [
        {"kind": "map", "t0": 24, "t1": 28, "heading": "WHERE IT APPLIES", "label": "Memo No. 2, 2 May 2024",
         "places": [{"name": "CEBU", "note": "FROM 1 MAY 2025", "in_t": 25.0}, {"name": "METRO MANILA", "in_t": 26.0},
                    {"name": "DAVAO CITY", "in_t": 27.0}]},
        {"kind": "graph", "t0": 28, "t1": 32, "title": "FORMS FILED", "unit": "FORMS A YEAR",
         "label": "Manual, Sec. 3", "points": [{"x": "2023", "value": "1,200", "in_t": 29.0},
                                               {"x": "2024", "value": "4,800", "in_t": 30.0},
                                               {"x": "2025", "value": "9,600", "in_t": 31.0}]}]
    sp["duration"] = 38.0
    return sp


def broken(change, base=plan) -> list[str]:
    sp = base()
    change(sp)
    return spec.check(sp)


def test_a_plan_that_uses_every_template_passes():
    assert spec.check(plan()) == []
    assert spec.check(charted()) == []
    assert {s["kind"] for s in charted()["scenes"]} == set(spec.KINDS)


def points(*values, x="20{n}") -> list[dict]:
    return [{"x": x.format(n=20 + n), "value": v} for n, v in enumerate(values)]


@pytest.mark.parametrize("change, said", [
    (lambda p: p["scenes"][5]["places"][0].update(name="ATLANTIS"), "is not a place the map can draw"),
    (lambda p: p["scenes"][5]["places"][0].update(name="MAGUINDANAO"), "is not a place the map can draw"),
    (lambda p: p["scenes"][5]["places"][2].update(name="NCR"), "is on this map twice"),
    (lambda p: p["scenes"][5]["places"].append({"name": "BOHOL"}), "must hold 1 to 3 places"),
    (lambda p: p["scenes"][5].update(places=[]), "must hold 1 to 3 places"),
    (lambda p: p["scenes"][5].update(heading="W" * 29), "at most 28 fit"),
    (lambda p: p["scenes"][5]["places"][0].update(note="N" * 45), "at most 44 fit"),
    (lambda p: p["scenes"][5].pop("label"), "note needs the label of its source"),
    (lambda p: p["scenes"][5]["places"][1].update(in_t=27.8), "at least 0.4 s before its end"),
    (lambda p: p["scenes"][5].update(t1=26.5) or p["scenes"][6].update(t0=26.5), "(map) lasts"),
    (lambda p: p["scenes"][5]["places"][0].update(name="Cebu"), "must be written as the map writes it, 'CEBU'"),
    (lambda p: p["scenes"][5]["places"][0].update(name="TAWI TAWI"), "as the map writes it, 'TAWI-TAWI'"),
    (lambda p: p["scenes"][5]["places"][0].update(name="CEBU?!"), "is not a place the map can draw"),
    (lambda p: p["scenes"][5]["places"][0].update(name="CEBU " + chr(0x39d) + chr(0x39f)), "is not a place the map"),
    (lambda p: p["scenes"][5]["places"][0].update(name="BANGSAMORO"), "is not a place the map can draw"),
    (lambda p: p["scenes"][5]["places"][0].update(name="COTABATO"), "is not a place the map can draw"),
    (lambda p: p["scenes"][6].update(points=points("1,200")), "must hold 3 to 6 points"),
    (lambda p: p["scenes"][6].update(points=points("1,200", "4,800")), "must hold 3 to 6 points"),
    (lambda p: p["scenes"][6].update(points=points(*["5"] * 7)), "must hold 3 to 6 points"),
    (lambda p: p["scenes"][6]["points"][1].update(x="2023"), "is on this graph twice"),
    (lambda p: p["scenes"][6]["points"][1].update(value="48%"), "mix units"),
    (lambda p: p["scenes"][6]["points"][1].update(value="\u20b14,800"), "mix units"),
    (lambda p: p["scenes"][6]["points"][1].update(value="about 5"), "is not a plain number"),
    (lambda p: p["scenes"][6]["points"][1].update(value="4.8 million"), "is not a plain number"),
    (lambda p: p["scenes"][6]["points"][1].update(value="4 800"), "is not a plain number"),
    (lambda p: p["scenes"][6].pop("unit"), "unit is missing"),
    (lambda p: p["scenes"][6].pop("label"), "label is missing"),
    (lambda p: p["scenes"][6].update(title="T" * 31), "at most 30 fit"),
    (lambda p: p["scenes"][6]["points"][0].update(value="1,234,567.8"), "at most 9 fit"),
    (lambda p: p["scenes"][6]["points"][0].update(x="1 SEPTEMBER 2023"), "at most 14 fit"),
    (lambda p: p["scenes"][6].update(points=points(*["12,345.6"] * 5)), "at most 7 fit"),
    (lambda p: p["scenes"][6].update(points=points(*["5"] * 5, x="JAN 20{n}X")), "at most 8 fit"),
    (lambda p: p["scenes"][6]["points"][2].update(in_t=33.0), "must be inside its scene"),
])
def test_each_fault_in_a_map_or_a_graph_is_named(change, said):
    assert any(said in problem for problem in broken(change, charted)), broken(change, charted)


def test_a_graph_of_signed_values_needs_no_unit_line():
    def signed(p):
        p["scenes"][6].pop("unit")
        p["scenes"][6]["points"] = points("6.0%", "-0.4%", "3.2%")
    assert broken(signed, charted) == []
    assert spec.amount("\u20b11,250.5") == ("\u20b1", 1250.5) and spec.amount("-0.4%") == ("%", -0.4)
    assert spec.amount("1,25") is None and spec.amount("5 %") is None and spec.amount(5) is None


def test_the_map_knows_provinces_regions_and_a_few_cities_and_nothing_else():
    assert "fill" in geo.place("Cebu") and "at" in geo.place("cebu city") and "at" in geo.place("MANILA")
    assert geo.place("Oriental Mindoro") == geo.place("Mindoro Oriental")
    assert geo.place("Metro Manila") == geo.place("NCR") and len(geo.place("NCR")["fill"]) == 16
    for unknown in ("Atlantis", "Davao", "Cebu Island", "Makati", "", None, 5, "Davao del Sur"):
        assert geo.place(unknown) is None
    rows, grouped = geo._file(), geo.regions()
    names = lambda region: {rows[n]["name"] for n in grouped[region]}      # noqa: E731
    assert "Sulu" in names(geo.IX) and "Sulu" not in names(geo.ARMM)
    assert names(geo.NIR) == {"Negros Occidental", "Negros Oriental", "Siquijor", "Bacolod"}
    assert geo.place("Negros Island Region")["fill"] == grouped[geo.NIR]
    assert not names("Western Visayas (Region VI)") & names(geo.NIR)
    # every row of the file is in exactly one region, so no province is drawn in two regions or in none
    for n, row in enumerate(rows):
        assert len([own for own, held in grouped.items() if n in held]) == 1, row["name"]
    # every province a plan may name is one whole row, and that row is in one region a plan could be drawn from
    for key, found in geo.places().items():
        if "fill" in found and len(found["fill"]) == 1:
            assert rows[found["fill"][0]]["type"] == "Province", key
    # a region whose drawn shape is known to be wrong cannot be named, and neither can a province with a stale border
    for unsure in ("Bangsamoro", "BARMM", "Zamboanga Peninsula", "Region IX", "Soccsksargen", "Region XII",
                   "Cotabato", "North Cotabato", "Maguindanao"):
        assert geo.place(unsure) is None, unsure
    # the long forms the material may write
    assert geo.place("General Santos City") == geo.place("General Santos") == {"at": (125.17, 6.12)}
    assert geo.place("Cagayan de Oro City") == geo.place("Cagayan de Oro")
    for region in ("Mimaropa", "Bicol", "Caraga", "Calabarzon", "Cordillera", "Central Luzon"):
        assert geo.place(region + " Region") == geo.place(region), region
    assert geo.place("Metro Manila Region") is None


def test_a_name_is_shown_in_the_maps_own_spelling_or_not_at_all():
    assert geo.label("tawi tawi") == geo.label("TAWI-TAWI") == "Tawi-Tawi"
    assert geo.label("cebu city") == "Cebu City" and geo.label("ncr") == "NCR"
    assert geo.label("oriental mindoro") == "Oriental Mindoro" and geo.label("region iv-a") == "Region IV-A"
    for odd in ("Cebu!?", "Cebu " + chr(0x39d) + chr(0x39f), "Cebu  City", " Cebu", "Cebu ", "Cebu\n", "Cebu.",
                "Davao City?!", "", None, 5, "Atlantis"):
        assert geo.label(odd) is None and geo.place(odd) is None, odd


def _inside(x: float, y: float, ring: list) -> bool:
    hit = False
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
            hit = not hit
    return hit


def test_a_label_points_at_its_own_shape_and_a_pin_stands_in_its_own_city():
    rows = geo._file()
    filled = sorted({" ".join(key) for key, found in geo.places().items() if "fill" in found})
    drawn = geo.drawing(filled)["places"]
    assert {"aurora", "quezon", "calabarzon", "sorsogon", "southern leyte", "zamboanga sibugay",
            "pangasinan"} <= set(filled)                       # the bent shapes whose middle lies outside them
    for name in filled:
        rings = [[geo._xy(*p) for p in ring] for n in geo.place(name)["fill"] for ring in rows[n]["polys"]]
        assert any(_inside(drawn[name]["x"], drawn[name]["y"], ring) for ring in rings), name
    cities = {"General Santos": "General Santos", "Manila": "Manila", "Cebu City": "Cebu", "Davao City": "Davao",
              "Zamboanga City": "Zamboanga", "Cagayan de Oro": "Cagayan de Oro", "Iloilo City": "Iloilo",
              "Bacolod": "Bacolod", "Baguio": "Baguio", "Quezon City": "Quezon City"}
    for city, row in cities.items():
        rings = [ring for r in rows if r["name"] == row and r["type"] != "Province" for ring in r["polys"]]
        assert any(_inside(*geo.CITIES[city], [tuple(p) for p in ring]) for ring in rings), city


def test_a_maps_shapes_come_from_code_and_only_when_a_map_is_shown(tmp_path, monkeypatch):
    fake_files(tmp_path, monkeypatch)
    plain = page.build_project(plan(), tmp_path / "plain").read_text(encoding="utf-8")
    assert '"map":' not in plain and len(plain) < 60_000
    sp = charted()
    sp["map"] = {"land": "M0 0L9 9Z", "places": {}}            # a plan can never bring its own shapes
    text = page.build_project(sp, tmp_path / "out").read_text(encoding="utf-8")
    drawn = json.loads(text[text.index("window.SPEC = ") + 14:text.index(";</script>")])["map"]
    assert set(drawn["places"]) == {"CEBU", "METRO MANILA", "DAVAO CITY"} and len(drawn["land"]) > 20_000
    assert "d" in drawn["places"]["CEBU"] and drawn["places"]["CEBU"]["pin"] is False
    assert drawn["places"]["METRO MANILA"]["pin"] is True and "d" not in drawn["places"]["DAVAO CITY"]
    assert all(0 <= p["x"] <= drawn["w"] and 0 <= p["y"] <= drawn["h"] for p in drawn["places"].values())
    assert len(text) < 250_000                                 # the whole country, and still a small page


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


def test_a_scene_may_not_stand_with_nothing_landing_on_it():
    assert spec.hold(plan()) <= spec.HOLD and spec.hold(charted()) <= spec.HOLD

    def stretch(p):                                            # the recap now stands 6 s after its follow line
        p["scenes"][5]["items"][0]["in_t"] = 24.5
        p["scenes"][5].update(t1=31.0)
        p["scenes"][6].update(t0=31.0, t1=33.0)
        p["duration"] = 33.0
    said = broken(stretch)
    assert len(said) == 1 and "scene 6 (sources) stands for 6.0 s from 25.0 s" in said[0]
    long = plan()
    stretch(long)
    assert spec.hold(long) == 6.0
    long["scenes"][5]["items"][0]["in_t"] = 28.0               # a row that lands in the middle halves the wait
    assert spec.hold(long) == 3.0 and spec.check(long) == []
    long["scenes"][5]["items"][0]["in_t"] = 24.5
    long["scenes"][5].update(mark_t=25.5, mark_end_t=28.5)     # a highlight still being drawn is not a hold
    assert spec._hold(long["scenes"][5])[0] == 2.5 and spec.check(long) == []


def test_the_town_and_untimed_rows_are_not_judged_as_holds():
    sp = plan()
    sp["scenes"][0].pop("prop_t")                              # four seconds of hook: the town moves all the while
    assert spec.check(sp) == [] and spec.hold(sp) <= spec.HOLD
    sp = charted()
    for point in sp["scenes"][6]["points"]:                    # the page spreads what a plan leaves untimed
        del point["in_t"]
    assert spec.check(sp) == []
    assert spec.hold({"scenes": "x"}) == 0.0 and spec.hold({}) == 0.0


def test_recap_rows_land_in_the_order_listed():
    def swap(p):
        p["scenes"][5]["items"] = [{"rule": "A RULE", "label": "Memo No. 1", "in_t": 26.0},
                                   {"rule": "B RULE", "label": "Memo No. 2", "in_t": 25.5}]
    assert any("must land in the order they are listed" in problem for problem in broken(swap))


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


def test_no_scene_is_a_still_frame_and_no_card_waits_empty():
    script = (page.RUNTIME / "scenes.js").read_text(encoding="utf-8")
    css = (page.RUNTIME / "scenes.css").read_text(encoding="utf-8")
    assert "tl.fromTo(s.drift," in script and ".dr{" in css    # every scene drifts, on the timeline
    assert "animation:" not in css and "@keyframes" not in css  # nothing the renderer cannot seek
    assert 'box(card, "line"' not in script and ".line{" not in css   # the grey bars that stood in for words are gone
    assert "shown + 0.25" in script                            # a card's first words come with it
    assert "text-stroke" not in css                            # captions sit on a plate, with no outline
    assert "const CREDIT = 38;" in script                      # a source's name: capitals 22 px high at least


def worst() -> dict:
    """Every template with every text as long as the plan check allows, in words of ordinary length."""
    def long(n: int) -> str:
        text = ("MEMORANDUM CIRCULAR NUMBER TWENTY OF THE DEPARTMENT " * 9)[:n].rstrip()
        return text + "X" * (n - len(text))
    sp = charted()
    sc = sp["scenes"]
    sc[0].update(big=long(14), small=long(40), prop={"title": long(18)})
    sc[1]["docs"] = [long(60)] * 3
    sc[2].update(label=long(60), to=long(70), quote=long(220), mark=long(40))
    sc[3]["cards"][0].update(label=long(70), rules=[long(110)], mark=long(30))
    sc[3]["cards"][1].update(label=long(70), rules=[long(60), long(60)])
    sc[4].update(lead=long(10), lines=[long(14)] * 3, lines_t=[21, 22, 23])
    sc[5].update(heading=long(28), label=long(60))
    for place in sc[5]["places"]:
        place["note"] = long(44)
    sc[6].update(title=long(30), unit=long(30), label=long(60))
    sc[7].update(head=long(44), mark=long(18), items=[{"rule": long(72), "label": long(60)} for _ in range(3)])
    sc[8].update(bubble=long(16) + "\n" + long(16), bar=long(18))
    sp["captions"] = [{"text": "Section 3 ng 1987 Constitution, at", "on": 0.1, "off": 1.4}]
    return sp


def test_the_longest_texts_the_check_allows_are_still_a_plan():
    assert spec.check(worst()) == []


def test_a_recap_of_three_rows_takes_shorter_rules_than_one_of_two():
    def rows(n: int, length: int):
        def change(sp):
            sp["scenes"][5]["items"] = [{"rule": "R" * length, "label": "Memo No. 1, 1 May 2025"} for _ in range(n)]
        return change
    assert broken(rows(2, 90)) == [] and broken(rows(3, 72)) == []
    assert broken(rows(3, 73)) == ["scene 6.items[0].rule is 73 characters, and at most 72 fit",
                                   "scene 6.items[1].rule is 73 characters, and at most 72 fit",
                                   "scene 6.items[2].rule is 73 characters, and at most 72 fit"]
    assert len(broken(rows(2, 91))) == 2


def _safe_width(form: str = "vertical") -> dict:
    script = (page.RUNTIME / "scenes.js").read_text(encoding="utf-8")
    line = re.search(rf"^  {form}: {{ X0: (\d+), WIDE: (\d+), EDGE: (\d+), REACH: (\d+),", script, re.M)
    grow = re.search(r"^const .*GROW = ([\d.]+),", script, re.M)
    assert line and grow, "scenes.js no longer names its safe width in one line"
    return dict(zip(("x0", "wide", "edge", "reach", "grow"), map(float, line.groups() + grow.groups())))


def test_no_box_with_words_is_laid_out_past_the_button_column():
    """The sums behind the layout, from the numbers in scenes.js itself: a box at its largest (swollen on a beat,
    in a scene drifted to 1.03 about the middle of the frame) stays inside page.SAFE."""
    w, (left, right) = _safe_width(), page.SAFE
    drift = lambda x: 540 + (x - 540) * 1.03                 # noqa: E731
    mid = w["x0"] + w["wide"] / 2
    assert drift(mid - w["wide"] / 2 * w["grow"]) >= left and drift(mid + w["wide"] / 2 * w["grow"]) <= right
    assert drift(w["edge"]) >= left and drift(w["edge"] + w["reach"]) <= right
    script = (page.RUNTIME / "scenes.js").read_text(encoding="utf-8")
    css = (page.RUNTIME / "scenes.css").read_text(encoding="utf-8")
    assert "scale: 1 + Math.min(0.03, 0.004 * long)" in script       # the drift these sums assume
    assert f".label{{position:absolute;box-sizing:border-box;max-width:{w['reach']:.0f}px" in css
    # the map's name chips end where the safe width ends, whatever their own width is
    assert "CX = EDGE + REACH - CHIP," in script and 'box(s.inner, "chip", { left: CX, top: 0, width: CHIP });' in script
    assert re.search(r"swell = \(node, t, to = GROW\)", script)
    # every other placement is measured on the real page (test_on_the_real_page_no_box_passes...): a list of
    # numbers that may not appear here would pass a layout it did not think of


def test_a_card_that_waits_for_its_words_shows_faint_bars_and_no_cue_moves():
    script = (page.RUNTIME / "scenes.js").read_text(encoding="utf-8")
    cards = script[script.index("  cards(s) {"):script.index("  question(s) {")]
    assert cards.count("waits(card, ") == 2 and 'background: "#D8CBAA"' in cards     # written-in words, and a late rule
    assert "tl.to(bar, { autoAlpha: 0, duration: 0.12 }, run.t - 0.06);" in cards     # gone as the words arrive
    assert "times[0] = Math.min(times[0], shown + 0.25);" in cards and "rise(rule, times[k]);" in cards
    assert "landWide(b.card, t, { y: -50, rotation: 2 });" in cards                       # cues are where they were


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
    ('{"ok": true}\nERROR: The process "4" not found.', None),        # what Windows may print after closing the browser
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
    page.build_project(charted(), tmp_path / "good")
    page.confirm(tmp_path / "good")
    page.build_project(worst(), tmp_path / "worst")            # every text at its limit still fits its box
    page.confirm(tmp_path / "worst")
    tall = worst()                                             # one or two recap rows hold the longer rules
    tall["scenes"][7]["items"] = [dict(i, rule=i["rule"] + "X" * 18) for i in tall["scenes"][7]["items"][:2]]
    assert spec.check(tall) == []
    page.build_project(tall, tmp_path / "tall")
    page.confirm(tmp_path / "tall")
    wide = plan()
    wide["captions"][0]["text"] = "W" * 34                     # passes the length check, but is too wide to fit
    page.build_project(wide, tmp_path / "wide")
    with pytest.raises(page.PlanError, match="text does not fit its box: WWWW"):
        page.confirm(tmp_path / "wide")


def test_the_real_page_builds_late_beats_and_a_quote_written_in_by_stages(tmp_path):
    """What code adds to a long part: `beats_t` on every template that can stand, and a quote's `build_t`."""
    sp = charted()
    for s in sp["scenes"]:
        if s["kind"] not in spec.MOVING:
            s["beats_t"] = [round(s["t1"] - 1.2, 3), round(s["t1"] - 0.6, 3)]
        if s["kind"] == "quote":
            s["build_t"] = [round(s["t0"] + 1.0, 3), round(s["t0"] + 1.4, 3)]
    assert spec.check(sp) == []
    page.build_project(sp, tmp_path / "beats")
    page.confirm(tmp_path / "beats")
    script = (page.RUNTIME / "scenes.js").read_text(encoding="utf-8")
    assert "s.beats_t" in script and "immediateRender: false" in script


def widest() -> dict:
    """The longest-text plan with the widest letters this face has (W and M) in every single line at its budget, in
    words of ordinary length and in two words as long as the budget allows."""
    def wide(n: int, word: int = 8) -> str:
        text = " ".join(("W" if k % 2 == 0 else "M") * word for k in range(n))[:n]
        return text[:-1] + "W" if text.endswith(" ") else text
    sp = worst()
    sc = sp["scenes"]
    sc[0].update(big=wide(14), small=wide(40), prop={"title": wide(18)})
    sc[4].update(lead=wide(10, 4), lines=[wide(14)] * 3)
    sc[5]["heading"] = wide(28)
    sc[6].update(title=wide(30), unit=wide(30))
    sc[7].update(head=wide(44), mark=None)
    sc[8].update(bubble=wide(16) + "\n" + wide(16), bar=wide(18))
    return sp


@pytest.mark.skipif(bool(_real_browser()), reason=_real_browser() or "ready")
def test_the_real_page_fits_every_single_line_at_its_budget_in_the_widest_letters(tmp_path):
    """What the plan check lets through, the page must be able to draw. A recap heading that built before the boxes
    were narrowed (`MINIMUM WAGE COMMONWEALTH HOMEOWNERS MAXIMUM`) and the widest ones the budget allows."""
    left, right = page.SAFE
    plans = {"widest": widest()}
    for name, head in (("was", "MINIMUM WAGE COMMONWEALTH HOMEOWNERS MAXIMUM"), ("two", "W" * 21 + " " + "M" * 22)):
        plans[name] = worst()
        plans[name]["scenes"][7].update(head=head, mark=head.split()[-1])
        plans[name]["scenes"][4]["lead"] = "WWWW MMMMM"
    for name, sp in plans.items():
        assert spec.check(sp) == [], name
        page.build_project(sp, tmp_path / name)
        said = page.confirm(tmp_path / name, edges=True)
        assert left <= said["left"] and said["right"] <= right, (name, said)
    script = (page.RUNTIME / "scenes.js").read_text(encoding="utf-8")
    assert "if (lead) fitLine(inLine(lead, s.lead), 120, 60, WIDE - 40);" in script     # the lead is one fitted line


def _beaten(sp: dict) -> dict:
    """The plan with a beat or two on every scene that can stand, so every box is measured at its largest."""
    for s in sp["scenes"]:
        if s["kind"] not in spec.MOVING:
            s["beats_t"] = sorted({round(s["t0"] + 2.6, 3), round(s["t1"] - 1.2, 3), round(s["t1"] - 0.6, 3)})
    assert spec.check(sp) == []
    return sp


@pytest.mark.skipif(bool(_real_browser()), reason=_real_browser() or "ready")
def test_on_the_real_page_no_box_passes_the_button_column_at_any_time(tmp_path):
    """Plays the real page through and measures every box that is at least half shown, twenty times a second, so
    a box that slides or swings in is measured on its way: the plan of every template, the plan of the longest
    texts, and the plan with the blank sheets. Then the same page with its boxes made as wide as they used to be,
    and one with the map's name chips back where they were: both must be caught."""
    left, right = page.SAFE
    for name, sp in (("good", _beaten(charted())), ("worst", _beaten(worst())), ("shells", shelled())):
        page.build_project(sp, tmp_path / name)
        said = page.confirm(tmp_path / name, edges=True)
        assert left <= said["left"] and said["right"] <= right, (name, said)
    made = page.build_project(charted(), tmp_path / "old")
    text = made.read_text(encoding="utf-8")
    assert text.count("X0: 90, WIDE: 800,") == 1
    made.write_text(text.replace("X0: 90, WIDE: 800,", "X0: 70, WIDE: 940,"), encoding="utf-8")
    said = page.confirm(tmp_path / "old", edges=True)
    assert said["right"] > right and said["widest"], said
    caption = "capText.forEach((text) => fitLine(text, 56, 30, PLATE));"    # a caption is a box with words too
    assert text.count(caption) == 1 and text.count("#caps{position:absolute;left:0;top:1452px;width:980px;") == 1
    long_caption = worst()
    made = page.build_project(long_caption, tmp_path / "caption")
    said = page.confirm(tmp_path / "caption", edges=True)
    assert left <= said["left"] and said["right"] <= right, said
    wide = made.read_text(encoding="utf-8").replace(caption, caption.replace("PLATE", "1000"))
    made.write_text(wide.replace("top:1452px;width:980px;", "top:1452px;width:1080px;")
                    .replace(".cap{position:absolute;left:0;width:980px;", ".cap{position:absolute;left:0;width:1080px;"),
                    encoding="utf-8")
    said = page.confirm(tmp_path / "caption", edges=True)
    assert said["right"] > right and "Constitution" in said["widest"], said
    made = page.build_project(charted(), tmp_path / "old")
    chips = "CHIP = M.chip, CX = EDGE + REACH - CHIP,"
    assert text.count(chips) == 1 and text.count("map: { chip: 376,") == 1
    made.write_text(text.replace(chips, "CHIP = M.chip, CX = 612,").replace("map: { chip: 376,", "map: { chip: 428,"),
                    encoding="utf-8")
    said = page.confirm(tmp_path / "old", edges=True)
    assert said["right"] > right, said


def shelled() -> dict:
    """The plan with what code adds before a late cue: blank sheets on a doc_list and an empty bubble on a question."""
    sp = plan()
    sp["scenes"][1].update(docs_t=6.0, shells_t=[4.15, 5.0], beats_t=[5.5])
    sp["scenes"][4].pop("lead")
    sp["scenes"][4].update(shell_t=20.3, bubble_t=23.0, lines_t=[23.0, 23.5], beats_t=[21.6])
    sp["scenes"][5]["beats_t"] = [24.9]                         # a beat before the first row: the heading swells
    return sp


def test_a_wait_for_a_late_cue_is_drawn_with_blank_sheets_and_an_empty_bubble():
    assert spec.check(shelled()) == []
    assert spec.hold(shelled()) <= spec.HOLD
    script = (page.RUNTIME / "scenes.js").read_text(encoding="utf-8")
    assert "s.shells_t" in script and "s.shell_t" in script   # the page draws what the plan times
    assert ": at >= s.t0 + 0.6 ? bar : null" in script        # a recap with no row yet swells its heading
    doc = script[script.index("  doc_list(s) {"):script.index("  quote(s) {")]
    ask = script[script.index("  question(s) {"):script.index("  map(s) {")]
    for layout in (doc, ask):                                  # every step is on the one timeline, so a frame at any
        assert "setTimeout" not in layout and "requestAnimationFrame" not in layout    # time is the same each render
        assert "Math.random" not in layout and "Date." not in layout


@pytest.mark.skipif(bool(_real_browser()), reason=_real_browser() or "ready")
def test_the_real_page_builds_the_blank_sheets_and_the_empty_bubble(tmp_path):
    page.build_project(shelled(), tmp_path / "shells")
    page.confirm(tmp_path / "shells")


def _has_glyph(path, code: int) -> bool:
    """True when a TrueType file maps this character (read from its format 4 table, with no font library)."""
    import struct
    data = path.read_bytes()
    tables = {data[12 + 16 * i:16 + 16 * i]: struct.unpack(">I", data[20 + 16 * i:24 + 16 * i])[0]
              for i in range(struct.unpack(">H", data[4:6])[0])}
    cmap = tables[b"cmap"]
    for i in range(struct.unpack(">H", data[cmap + 2:cmap + 4])[0]):
        at = cmap + struct.unpack(">I", data[cmap + 8 + 8 * i:cmap + 12 + 8 * i])[0]
        if struct.unpack(">H", data[at:at + 2])[0] != 4:
            continue
        twice = struct.unpack(">H", data[at + 6:at + 8])[0]
        ends = struct.unpack(f">{twice // 2}H", data[at + 14:at + 14 + twice])
        first = struct.unpack(f">{twice // 2}H", data[at + 16 + twice:at + 16 + 2 * twice])
        delta = struct.unpack(f">{twice // 2}h", data[at + 16 + 2 * twice:at + 16 + 3 * twice])
        offs = at + 16 + 3 * twice
        for k, (lo, hi) in enumerate(zip(first, ends)):
            if lo <= code <= hi:
                rng = struct.unpack(">H", data[offs + 2 * k:offs + 2 * k + 2])[0]
                if not rng:
                    return bool((code + delta[k]) & 0xffff)
                spot = offs + 2 * k + rng + 2 * (code - lo)
                return bool(struct.unpack(">H", data[spot:spot + 2])[0])
    return False


def test_the_typewriter_lines_take_their_peso_sign_from_a_face_that_has_one():
    css = (page.RUNTIME / "scenes.css").read_text(encoding="utf-8")
    script = (page.RUNTIME / "scenes.js").read_text(encoding="utf-8")
    peso = 0x20b1
    assert not _has_glyph(page.FILES["CourierPrime-Bold.ttf"], peso)     # if it ever gains one, drop the fallback
    assert _has_glyph(page.FILES["Montserrat-ExtraBold.ttf"], peso)
    assert "@font-face{font-family:Peso;font-weight:700;src:url(Montserrat-ExtraBold.ttf);unicode-range:U+20B1}" in css
    copied = [line for line in css.splitlines() if "Cour" in line and "@font-face" not in line and "#fol" not in line]
    assert len(copied) == 3 and all("Cour,Peso" in line for line in copied)
    assert '"700 20px Peso", "\\u20b1"' in script                # the page waits for it like any other face


def wide(sp: dict) -> dict:
    """The same plan laid out for a 1920 x 1080 landscape video."""
    return {**sp, "format": "wide"}


def test_a_plan_names_its_format_and_one_that_names_none_is_vertical():
    for base in (plan, charted, worst, shelled, widest):
        assert spec.check(wide(base())) == [], base.__name__
        assert spec.check({**base(), "format": "vertical"}) == [], base.__name__
    assert spec.format_of(plan()) == "vertical" and spec.format_of(wide(plan())) == "wide"
    for odd in ("square", "Wide", "", None, 16, ["wide"]):
        assert any("format must be one of vertical, wide" in p for p in spec.check({**plan(), "format": odd})), odd
    assert set(page.FORMATS) == set(spec.FORMATS) and page.SIZE == (1080, 1920) and page.SAFE == (60, 918)
    assert page.FORMATS["wide"]["size"] == (1920, 1080)


def test_a_wide_page_is_marked_wide_and_a_format_the_plan_contradicts_is_refused(tmp_path, monkeypatch):
    fake_files(tmp_path, monkeypatch)
    text = page.build_project(wide(plan()), tmp_path / "wide").read_text(encoding="utf-8")
    assert text.startswith('<!doctype html><html class="wide"><head>') and 'data-width="1920" data-height="1080"' in text
    written = json.loads(text[text.index("window.SPEC = ") + 14:text.index(";</script>")])
    assert written["format"] == "wide" and (written["width"], written["height"]) == (1920, 1080)
    text = page.build_project(plan(), tmp_path / "asked", fmt="wide").read_text(encoding="utf-8")
    assert '<html class="wide">' in text and '"format": "wide"' in text
    text = page.build_project(plan(), tmp_path / "plain").read_text(encoding="utf-8")
    assert text.startswith("<!doctype html><html><head>") and '"format"' not in text and 'data-width="1080"' in text
    with pytest.raises(page.PlanError, match="laid out as 'wide', and 'vertical' was asked for"):
        page.build_project(wide(plan()), tmp_path / "clash", fmt="vertical")
    with pytest.raises(page.PlanError, match="is not a format"):
        page.build_project(plan(), tmp_path / "odd", fmt="square")
    with pytest.raises(page.PlanError, match="format must be one of"):
        page.build_project({**plan(), "format": "square"}, tmp_path / "bad")
    assert not (tmp_path / "clash").exists() and not (tmp_path / "bad").exists()


def test_a_wide_page_is_rendered_at_its_own_size(tmp_path, monkeypatch):
    fake_files(tmp_path, monkeypatch)
    calls = []
    monkeypatch.setattr(page, "confirm", lambda project, limit=180: {"ok": True})
    monkeypatch.setattr(atlas, "_hyperframes", lambda *a, **k: None)
    monkeypatch.setattr(atlas, "edge_bars", lambda out: [])
    monkeypatch.setattr(page.subprocess, "run", lambda args, **k: calls.append(args))
    page.render(wide(plan()), tmp_path / "work", tmp_path / "out.mp4")
    text = (tmp_path / "work" / "scenes" / "index.html").read_text(encoding="utf-8")
    assert 'data-width="1920" data-height="1088"' in text                 # 1080 is captured as 1088, then cropped
    assert any("h264_metadata=crop_right=0:crop_bottom=8" in a for a in calls[-1])


def test_no_box_with_words_is_laid_out_outside_the_wide_safe_area():
    """The same sums for the wide frame: a box at its largest, in a scene drifted to 1.03 about (960, 475) and moved
    18 px, stays inside the wide safe area, and every box the layout table places stays clear of the caption band."""
    w, (left, right) = _safe_width("wide"), page.FORMATS["wide"]["safe"]
    drift = lambda x: 960 + (x - 960) * 1.03                 # noqa: E731
    mid = w["x0"] + w["wide"] / 2
    assert mid == 960
    assert drift(mid - w["wide"] / 2 * w["grow"]) >= left and drift(mid + w["wide"] / 2 * w["grow"]) <= right
    assert drift(w["edge"]) >= left and drift(w["edge"] + w["reach"]) <= right
    band = page.FORMATS["wide"]["band"]
    low = lambda y: 475.2 + (y - 475.2) * 1.03 + 18          # noqa: E731
    script = (page.RUNTIME / "scenes.js").read_text(encoding="utf-8")
    row = script[script.index("  wide: {"):script.index("};", script.index("  wide: {"))]
    for name in ("quote", "map", "graph"):                   # the feet of the layouts that reach furthest down
        foot = float(re.search(rf"{name}: {{[^}}]*foot: (\d+)", row).group(1))
        assert low(foot + 20) < band[0], name                # 20: a sheet that swells grows down from its top
    css = (page.RUNTIME / "scenes.css").read_text(encoding="utf-8")
    assert ".wide #caps{top:924px;width:1920px}" in css and "PLATE: 1400," in row


@pytest.mark.skipif(bool(_real_browser()), reason=_real_browser() or "ready")
def test_on_the_real_wide_page_every_box_stays_in_the_safe_area_and_clear_of_the_captions(tmp_path):
    """Plays the real wide page through and measures every box at least half shown, twenty times a second: every
    template, the longest texts, the widest letters, the blank sheets, and beats on every scene. Every box with words
    stays inside x 96 to 1824 and y 54 to 1026, no box of a template reaches the caption band, and the captions stand
    in that band, one line, centred, on a plate no wider than PLATE."""
    (left, right), (top, bottom), (band_top, band_bottom) = (page.FORMATS["wide"][k] for k in ("safe", "rows", "band"))
    for name, sp in (("good", _beaten(charted())), ("worst", _beaten(worst())), ("widest", widest()),
                     ("shells", shelled())):
        page.build_project(wide(sp), tmp_path / name)
        said = page.confirm(tmp_path / name, edges=True, fmt="wide")
        assert said["format"] == "wide"
        assert left <= said["left"] and said["right"] <= right, (name, said)
        assert top <= said["top"] and said["bottom"] <= bottom, (name, said)
        assert said["boxes_bottom"] < band_top, (name, said)
        assert band_top <= said["caps_top"] and said["caps_bottom"] <= band_bottom, (name, said)
        assert said["caps_right"] - said["caps_left"] <= 1400, (name, said)
        assert abs(said["caps_left"] + said["caps_right"] - 1920) <= 2, (name, said)     # centred on the frame
    with pytest.raises(page.PlanError, match="laid out as 'wide', and 'vertical' was asked for"):
        page.confirm(tmp_path / "good", fmt="vertical")


@pytest.mark.skipif(bool(_real_browser()), reason=_real_browser() or "ready")
def test_the_real_wide_page_catches_a_box_made_too_wide_or_too_low(tmp_path):
    """The measures can fail: the wide page with its boxes made wider than the safe width, with the quote sheet run
    down into the caption band, and with the caption plate made narrower than the longest caption."""
    (_, right), (band_top, _) = page.FORMATS["wide"]["safe"], page.FORMATS["wide"]["band"]
    made = page.build_project(wide(charted()), tmp_path / "w")
    text = made.read_text(encoding="utf-8")
    assert text.count("X0: 160, WIDE: 1600,") == 1
    made.write_text(text.replace("X0: 160, WIDE: 1600,", "X0: 100, WIDE: 1720,"), encoding="utf-8")
    said = page.confirm(tmp_path / "w", edges=True)
    assert said["right"] > right and said["widest"], said
    low = "quote: { top: 196, least: 330, foot: 846,"
    assert text.count(low) == 1
    made.write_text(text.replace(low, low.replace("846", "960")), encoding="utf-8")
    said = page.confirm(tmp_path / "w", edges=True)
    assert said["boxes_bottom"] > band_top and "one form is enough" in said["boxes_lowest"], said
    made = page.build_project(wide(worst()), tmp_path / "caption")      # its caption is as long as the check allows
    text = made.read_text(encoding="utf-8")
    assert text.count("PLATE: 1400,") == 1
    made.write_text(text.replace("PLATE: 1400,", "PLATE: 500,"), encoding="utf-8")
    with pytest.raises(page.PlanError, match="text does not fit its box: Section 3"):
        page.confirm(tmp_path / "caption")
