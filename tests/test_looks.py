"""Whole-video looks and full-screen photos (owner, 2026-11-30: "different styles/designs of the video as whole" and
"use full vertical/full screen b-rolls as well often too")."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tfs.media import atlas, atlas_plan, looks
from tfs.media.broll_library import Library
from tfs.media.broll_pick import Picker

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "engine" / "runtime"


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TFS_DATA_DIR", str(tmp_path))
    yield tmp_path


# ---------------------------------------------------------------- looks
def test_every_look_is_drawn_by_the_runtime_and_ships_its_fonts():
    js = (RUNTIME / "atlas_looks.js").read_text(encoding="utf-8")
    for name, lk in looks.LOOKS.items():
        assert f"    {name}: " in js, name
        for _, f in lk.fonts:
            assert (ROOT / "assets" / "fonts" / f).exists(), f
    for f in (ROOT / "assets" / "fonts").glob("*.[to]tf"):            # every shipped font has its licence beside it
        assert any(f.stem.split("-")[0].lower().replace(" ", "") in g.name.lower().replace("-", "")
                   for g in (ROOT / "assets" / "fonts").glob("OFL-*.txt")), f.name


def test_pick_fits_the_topic_and_never_repeats_the_last_look():
    assert looks.pick("421 ghost projects: COA audit of flood control", []) == "case"
    assert looks.pick("Bakit traffic sa EDSA: the road budget", []) == "blueprint"
    assert looks.pick("OFW remittances in 2026", []) == "film"
    # the newest look is never repeated, even when it fits best
    assert looks.pick("COA audit of ghost projects", ["case", "paper"]) != "case"
    # with no fit, the look used least recently wins
    assert looks.pick("zzz", ["paper", "case", "blueprint", "night"]) == "film"
    assert looks.pick("zzz", ["film"], allowed=["paper", "film"]) == "paper"
    assert looks.pick("anything", ["paper"], allowed=["paper"]) == "paper"      # a one-look list still works


def test_a_piece_keeps_its_look_through_fix_rounds(tmp_path):
    first = looks.cached(tmp_path, "COA ghost projects audit", ["paper"])
    assert first == "case"
    assert looks.cached(tmp_path, "something else entirely", ["case"]) == "case"


def test_paper_spec_and_page_are_unchanged_and_other_looks_load_their_fonts(tmp_path):
    sp = atlas.spec("x", (1080, 1920), [], [], 5.0)
    assert "look" not in sp and "fullMedia" not in sp
    assert atlas._css("paper") == atlas._css()
    sp2 = atlas.spec("x", (1080, 1920), [], [], 5.0, look="case", full_media=True)
    assert sp2["look"] == "case" and sp2["fullMedia"] is True
    page = atlas.build_project(sp2, tmp_path / "p")
    html = page.read_text(encoding="utf-8")
    assert "CourierPrime-Bold.ttf" in html and (tmp_path / "p" / "CourierPrime-Bold.ttf").exists()
    assert html.index("TFS_LOOK =") < html.index("window.TFS_BLOCKS =") < html.index("const LK =")


def test_runtime_look_files_have_no_dashes():
    for f in ("atlas_looks.js",):
        t = (RUNTIME / f).read_text(encoding="utf-8")
        assert chr(0x2014) not in t and chr(0x2013) not in t


# ---------------------------------------------------------------- full-screen photos
def _shot(k, t0, t1, **kw):
    return {"k": k, "t0": t0, "t1": t1, **kw}


def test_photo_gaps_count_broll_and_media_photos_from_the_start_to_the_end():
    shots = [_shot("bigtext", 0, 3), _shot("cards", 3, 9), _shot("broll", 9, 12, src="a.jpg"),
             _shot("doc", 12, 25), _shot("media", 25, 28, src="b.jpg"), _shot("cards", 28, 45)]
    assert atlas_plan.photo_gaps(shots, 45, 10) == [(12.0, 25.0), (28.0, 45.0)]
    assert atlas_plan.photo_share(shots, 45) == round(6 / 45, 3)
    # a media card without a photo is no full-screen photo
    assert atlas_plan.photo_gaps([_shot("media", 0, 30, icon="person")], 30, 10) == [(0.0, 30.0)]


def test_plan_qc_asks_the_scene_in_the_gap_for_a_photo():
    class Sc:
        def __init__(self, i):
            self.id = i
    shots = [_shot("cards", 0, 12), _shot("broll", 12, 15, src="a.jpg"), _shot("doc", 15, 30)]
    probs = atlas_plan.plan_problems(shots, [], [0, 10, 20], [Sc(1), Sc(2), Sc(3)], total=30, photo_every=10)
    assert any("full-screen photo" in p for p in probs.get(1, []))
    assert any("full-screen photo" in p for p in probs.get(3, []))
    assert atlas_plan.plan_problems(shots, [], [0, 10, 20], [Sc(1), Sc(2), Sc(3)]) == {}   # off by default


def test_fill_swaps_pictograms_then_plain_maps_and_shows_the_library_label():
    shots = [_shot("map", 0, 0, instant=True), _shot("bigtext", 0, 2.6, hook=True, instant=True),
             _shot("map", 2.6, 5.3), _shot("barchart", 5.3, 11.6),
             _shot("media", 11.6, 15.6, icon="building", name="PAYMENT LEAVES FIRST"),
             _shot("map", 15.6, 19.6, label="BULACAN"), _shot("cards", 19.6, 30)]
    calls = []

    def find(s):
        calls.append(s["k"])
        return {"kind": "photo", "src": f"assets/lib-{len(calls)}.jpg", "credit": "Photo: X, CC BY 4.0",
                "label": "A FLOODED STREET IN MANILA (FILE)", "focusPos": "40% 50%"}

    out = atlas_plan.fill_photos(shots, 30, find, 10)
    m = out[4]
    assert m["k"] == "media" and m["src"] == "assets/lib-1.jpg" and m["name"] == "A FLOODED STREET IN MANILA (FILE)"
    assert "icon" not in m and (m["t0"], m["t1"]) == (11.6, 15.6)
    assert out[5]["k"] == "map" and not out[5].get("src")          # a labelled map is never swapped
    assert out[2]["k"] == "broll" and out[2]["word"] == "A FLOODED STREET IN MANILA (FILE)"
    assert out[0]["k"] == "map" and out[1].get("hook")             # the opener and the hook card stay
    assert calls[0] == "media"                                      # pictograms go before maps


def test_fill_leaves_the_plan_alone_when_the_library_has_nothing():
    shots = [_shot("map", 0, 6), _shot("media", 6, 30, icon="person")]
    assert atlas_plan.fill_photos(shots, 30, lambda s: None, 10) == shots


def _library(tmp_path):
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "flood01.jpg").write_bytes(b"jpg")
    (tmp_path / "lib" / "edsa01.jpg").write_bytes(b"jpg")
    rows = [{"id": "flood01", "label": "A FLOODED STREET IN MANILA (FILE)", "tags": ["flood", "baha", "flooded"],
             "file": "flood01.jpg", "title": "Flood.jpg", "licence": "CC BY 4.0",
             "licence_url": "https://creativecommons.org/licenses/by/4.0", "author": "A", "credit": "Photo: A, CC BY 4.0",
             "page": "https://commons.wikimedia.org/wiki/File:Flood.jpg"},
            {"id": "edsa01", "label": "EDSA, METRO MANILA (FILE)", "tags": ["edsa", "traffic"], "file": "edsa01.jpg",
             "title": "E.jpg", "licence": "CC0", "licence_url": "", "author": "B", "credit": "Photo: B, CC0",
             "page": "https://commons.wikimedia.org/wiki/File:E.jpg"}]
    return Library.from_manifest(rows, local=tmp_path / "lib")


def test_library_matches_subject_phrases_only_and_each_photo_once(tmp_path):
    lib = _library(tmp_path)
    assert lib.match("Binayaran ang flood control projects").id == "flood01"
    assert lib.match("Court of Appeals, Manila") is None              # nothing it honestly shows
    assert lib.match("Traffic on EDSA at rush hour").id == "edsa01"
    assert lib.match("flood", {"flood01"}) is None
    assert lib.match("trafficking") is None                           # whole words, not prefixes


def test_picker_logs_a_library_photo_with_its_licence(tmp_path):
    p = Picker(tmp_path, "vid", library=_library(tmp_path))
    got = p.library_photo("baha sa Maynila", 3.0, 7.0)
    assert got["label"] == "A FLOODED STREET IN MANILA (FILE)" and got["src"] in p.assets
    row = json.loads((tmp_path / "licences.json").read_text(encoding="utf-8"))[0]
    assert row["licence"] == "CC BY 4.0" and row["used_at"][0]["video"] == "vid"
    assert p.library_photo("baha ulit", 8.0, 9.0) is None                # used once per video
    assert p.problems() == []


def test_a_missing_library_is_empty(monkeypatch, tmp_path):
    monkeypatch.setenv("TFS_BROLL_LIBRARY", str(tmp_path / "nope"))
    assert Library.load().entries == []


def test_specific_photos_never_appear_in_a_piece_about_wrongdoing_and_generic_ones_are_capped(tmp_path):
    (tmp_path / "l").mkdir()
    rows = [{"id": "bridge", "label": "BRIDGE WIDENING, PANGASINAN (FILE)", "tags": ["bridge"], "file": "b.jpg",
             "specific": True},
            {"id": "sky1", "label": "MAKATI SKYLINE (FILE)", "tags": ["makati"], "file": "s1.jpg", "generic": True},
            {"id": "sky2", "label": "MANILA BAY (FILE)", "tags": ["manila bay"], "file": "s2.jpg", "generic": True},
            {"id": "sky3", "label": "BGC (FILE)", "tags": ["bgc"], "file": "s3.jpg", "generic": True}]
    for r in rows:
        (tmp_path / "l" / r["file"]).write_bytes(b"x")
    lib = Library.from_manifest(rows, local=tmp_path / "l")
    assert lib.match("a new bridge in the province").id == "bridge"
    assert lib.match("ghost projects: a bridge that was paid for") is None        # never implies the bridge
    assert lib.match("nothing here") is None
    assert lib.match("nothing here", generic=True).id == "sky1"
    p = Picker(tmp_path / "item", "vid", library=lib)
    (tmp_path / "item").mkdir()
    got = [p.library_photo("walang tugma", i, i + 2) for i in range(4)]
    assert [g["library"] if g else None for g in got] == ["sky1", "sky2", None, None]   # at most two per video


def test_the_designer_is_told_the_look_and_its_grammar():
    from tfs.agents.packaging import _look_brief
    assert "Case File" in _look_brief("case") and "doc" in _look_brief("case")
    assert "photo-led" in _look_brief("film")
    assert _look_brief("") == ""
    assert all(lk.grammar for lk in looks.LOOKS.values())


@pytest.mark.parametrize("item_id, data, status, made", [
    ("sample-vertical-1", {"sample": True}, "planned", True),
    ("sample-vertical-1", {}, "planned", False),                       # the id alone: _schedule would book it
    ("2026-12-02-vert0", {"sample": True}, "planned", False),          # the marker alone
    ("sample-vertical-1", {"sample": "true"}, "planned", False),       # a marker that is not exactly True
    ("sample-vertical-1", {"sample": 1}, "planned", False),
    ("2026-12-02-vert0", {}, "planned", False),
    ("2026-12-02-vert0", {}, "approved", False),
])
def test_while_a_kind_is_paused_only_a_real_sample_is_made_and_it_is_never_booked(
        item_id, data, status, made, data_dir, monkeypatch):
    from tfs import db, pipeline
    db.upsert_item(item_id, "vertical", "2026-12-02T07:30:00+08:00", status, data)
    built = []
    monkeypatch.setattr(pipeline, "paused_kinds", lambda: {"vertical"})
    monkeypatch.setattr(pipeline.writers, "research", lambda item: "dossier")

    def finish(item, d, dossier):                    # the real _schedule decides what happens to a finished piece
        built.append(item["id"])
        pipeline._schedule(item, video="video.mp4")

    monkeypatch.setattr(pipeline, "_produce_video", finish)
    assert pipeline.produce(item_id) is made
    assert built == ([item_id] if made else [])
    assert db.posts_for_item(item_id) == []
    assert db.get_item(item_id)["status"] == ("sample" if made else status)


def test_post_now_stays_refused_while_its_kind_is_paused(data_dir, monkeypatch):
    from tfs import post_now
    monkeypatch.setattr(post_now, "paused_kinds", lambda: {"vertical"})
    monkeypatch.setattr(post_now.notify, "send", lambda *a, **k: None)
    planned = []
    monkeypatch.setattr(post_now.editor, "plan", lambda *a, **k: planned.append(a))
    assert "paused" in post_now.make("vertical", "a topic", "") and planned == []


def test_a_lost_look_file_keeps_the_saved_look_and_an_unknown_one_is_picked_again(tmp_path):
    from tfs.media import looks
    text, recent = "presyo ng bigas", ["paper"]
    for name in looks.LOOKS:
        d = tmp_path / name
        d.mkdir()
        assert looks.cached(d, text, recent, saved=name) == name
        assert looks.cached(d, text, [name]) == name                   # and it is written back for the next resume
    d = tmp_path / "mixed"
    d.mkdir()
    assert looks.cached(d, text, recent, saved="mixed") == looks.pick(text, recent)


def test_a_finished_sample_is_never_queued(monkeypatch):
    from tfs import pipeline
    queued, status = [], []
    monkeypatch.setattr(pipeline.db, "queue_post", lambda *a, **k: queued.append(a))
    monkeypatch.setattr(pipeline.db, "set_status", lambda i, s, *a, **k: status.append(s))
    pipeline._schedule({"id": "sample-vertical-1", "kind": "vertical", "data": {"sample": True}}, video="x.mp4")
    assert queued == [] and status == ["sample"]


def test_the_picker_reports_how_many_library_photos_loaded(tmp_path, monkeypatch):
    from tfs.media import broll_library, broll_pick
    monkeypatch.setattr(broll_library.Library, "load", classmethod(lambda cls: cls([])))
    assert broll_pick.Picker(tmp_path, "v").library_size() == 0
    one = broll_library.Entry(id="a", label="A", tags=["a"], file="a.jpg")
    assert broll_pick.Picker(tmp_path, "v", library=broll_library.Library([one])).library_size() == 1


def test_the_sample_workflow_offers_exactly_the_real_looks():
    import yaml
    from tfs.config import ROOT
    from tfs.media import looks
    wf = ROOT / ".github" / "workflows"
    on = yaml.safe_load((wf / "sample.yml").read_text(encoding="utf-8"))[True]      # YAML reads the key `on` as true
    assert set(on["workflow_dispatch"]["inputs"]["look"]["options"]) == {"", *looks.LOOKS}
    assert "TFS_SAMPLE_LOOK: ${{ inputs.look }}" in (wf / "_run.yml").read_text(encoding="utf-8")


# ---------------------------------------------------------------- photos cut into other shots (first cloud trial)
def _trial_shots():
    """The shape of the first cloud trial: no full-screen photo for 14 s, then 20 s."""
    return [
        {"k": "bigtext", "text": "HOOK", "hook": True, "t0": 0.0, "t1": 2.6},
        {"k": "dates", "t0": 2.6, "t1": 7.95, "items": [{"big": "4", "at": 2.8}, {"big": "18", "at": 2.82}]},
        {"k": "doc", "t0": 7.95, "t1": 14.0, "lines": ["x"]},
        {"k": "media", "src": "assets/a.jpg", "t0": 14.0, "t1": 16.6},
        {"k": "checklist", "t0": 16.6, "t1": 24.0, "items": [{"text": "a", "at": 17.0}, {"text": "b", "at": 18.0}]},
        {"k": "barchart", "t0": 24.0, "t1": 28.0, "items": [{"num": 16, "at": 26.2}, {"num": 14, "at": 26.6}]},
        {"k": "bigtext", "text": "END", "t0": 28.0, "t1": 32.0},
    ]


def _finder(log):
    def find(s):
        log.append((s["k"], s["t0"], s["t1"]))
        return {"kind": "photo", "src": f"assets/lib-{len(log)}.jpg", "label": f"PHOTO {len(log)} (FILE)", "credit": "c",
                "library": f"p{len(log)}"}
    return find


def test_a_photo_is_cut_in_where_nothing_can_be_swapped_and_the_timeline_stays_whole():
    shots, log = _trial_shots(), []
    assert atlas_plan.photo_gaps(shots, 32.0) == [(0.0, 14.0), (16.6, 32.0)]
    assert atlas_plan.fill_photos(shots, 32.0, _finder([])) == shots            # nothing to swap
    out = atlas_plan.insert_photos(shots, 32.0, _finder(log))
    assert atlas_plan.photo_gaps(out, 32.0) == [] and log and all(k == "insert" for k, _, _ in log)
    for x, y in zip(out, out[1:]):                                             # no hole, no overlap
        assert x["t1"] == pytest.approx(y["t0"], abs=0.002) and x["t1"] > x["t0"]
    assert out[0]["t0"] == 0.0 and out[-1]["t1"] == 32.0
    new = [s for s in out if str(s.get("library", "")).startswith("p")]
    assert new and all(s["k"] == "broll" and s["word"].endswith("(FILE)") and s["t1"] - s["t0"] >= atlas_plan.MIN_SHOT - 0.001
                       for s in new)


def test_a_photo_never_covers_a_time_tied_to_a_word_or_a_card_that_is_still_building():
    for s in _trial_shots():
        for a, b in atlas_plan.photo_slots(s):
            assert not [t for t in atlas_plan._anchors(s) if a <= t < b]
            if b == s["t1"]:
                assert atlas_plan.ready_at(dict(s, t1=a)) + atlas_plan.READ <= a + 0.01
    late = {"k": "checklist", "t0": 0.0, "t1": 6.0, "items": [{"text": "a", "at": 1.0}, {"text": "b", "at": 4.6}]}
    assert atlas_plan.photo_slots(late) == []
    stamped = {"k": "doc", "t0": 0.0, "t1": 7.0, "stamp": {"text": "X", "at": 6.0}}
    assert atlas_plan.photo_slots(stamped) == []
    for fixed in ({"k": "bigtext", "t0": 0, "t1": 9}, {"k": "doc", "t0": 0, "t1": 9, "instant": True},
                  {"k": "doc", "t0": 0, "t1": 9, "hook": True}, {"k": "broll", "src": "a.jpg", "t0": 0, "t1": 9}):
        assert atlas_plan.photo_slots(fixed) == []


@pytest.mark.parametrize("says", [
    {"stamp": {"text": "CONTESTED", "at": 5.0}},                     # would call the building contested
    {"rows": [{"text": "Decides what counts as an answer", "at": 5.0}]},   # would say the building decides
    {"role": "THE SENATE PRESIDENT PRESIDES"},                       # who presides would be lost
    {"chips": [{"text": "NOT A FINDING OF GUILT"}]},                 # the honesty note would be lost
])
def test_a_card_that_makes_a_point_is_never_swapped_for_a_photo(says):
    plain = {"k": "media", "icon": "building", "name": "2/3 OF ALL MEMBERS", "t0": 4.0, "t1": 8.0}
    shots, log = [{**plain, **says}], []
    assert atlas_plan.fill_photos(shots, 16.0, _finder(log)) == shots
    assert atlas_plan.swap_icons(shots, _finder(log)) == shots and log == []
    swapped = atlas_plan.fill_photos([plain], 16.0, _finder(log))[0]
    assert swapped["src"] and swapped["name"].endswith("(FILE)") and "stamp" not in swapped


def test_an_icon_card_becomes_a_photo_of_its_own_line_even_without_a_gap():
    shots = [{"k": "broll", "src": "a.jpg", "t0": 0.0, "t1": 4.0},
             {"k": "media", "icon": "building", "name": "SENATE", "t0": 4.0, "t1": 8.0},
             {"k": "media", "icon": "coins", "name": "VOTES", "stamp": {"text": "CONTESTED", "at": 9.0}, "t0": 8.0, "t1": 11.0}]
    log = []
    out = atlas_plan.swap_icons(shots, _finder(log))
    assert log == [("media", 4.0, 8.0)]                          # asked as a media card: the caller refuses generic photos
    assert out[1]["src"] and out[1]["name"].endswith("(FILE)")
    assert (out[1]["t0"], out[1]["t1"]) == (4.0, 8.0) and out[0] == shots[0] and out[2] == shots[2]
    assert atlas_plan.swap_icons(shots, lambda s: None) == shots
    assert atlas_plan.swap_icons(shots, _finder([]), ok=lambda x: False) == shots


def test_a_gap_that_is_barely_too_long_is_closed_by_starting_its_photo_sooner():
    shots = [{"k": "broll", "src": "a.jpg", "t0": 0.0, "t1": 2.0},
             {"k": "map", "t0": 2.0, "t1": 7.0, "stamp": {"text": "X", "at": 6.9}},
             {"k": "doc", "t0": 7.0, "t1": 12.3}, {"k": "broll", "src": "b.jpg", "t0": 12.3, "t1": 14.0}]
    none = lambda s: None  # noqa: E731
    out = atlas_plan.insert_photos(shots, 14.0, none)
    assert out[2]["t1"] == out[3]["t0"] == 12.0 and out[3]["t1"] == 14.0 and atlas_plan.photo_gaps(out, 14.0) == []
    late = [*shots[:2], dict(shots[2], stamp={"text": "Y", "at": 11.8}), shots[3]]
    assert atlas_plan.insert_photos(late, 14.0, none) == late                  # the stamp needs that time
    far = [*shots[:2], dict(shots[2], t1=12.9), dict(shots[3], t0=12.9)]
    assert atlas_plan.insert_photos(far, 14.0, none) == far                    # more than NUDGE too long
    assert atlas_plan.insert_photos(shots, 14.0, none, ok=lambda x: False) == shots


def test_on_safe_verticals_a_photo_label_and_its_credit_share_one_stack():
    js = (RUNTIME / "atlas.js").read_text(encoding="utf-8")
    assert "flex-direction:column" in js and "${word}${credit}</div>` : word + credit" in js
    assert "top:64%;max-width:74%" not in js                                    # the old fixed place under the label


def test_a_refused_cut_uses_up_no_photo_and_changes_nothing():
    shots, log = _trial_shots(), []
    assert atlas_plan.insert_photos(shots, 32.0, _finder(log), ok=lambda x: False) == shots and log == []
    assert atlas_plan.insert_photos(shots, 32.0, lambda s: None) == shots       # no honest photo: nothing is cut in


def test_a_chart_that_starts_empty_gets_its_photo_before_the_first_bar():
    chart = {"k": "barchart", "t0": 25.1, "t1": 30.0, "items": [{"num": 16, "at": 27.25}, {"num": 14, "at": 28.0}]}
    assert atlas_plan.photo_slots(chart)[0] == (25.1, 26.9)
    chart["items"][1].pop("at")                       # an unanchored bar would move if the chart started later
    assert (25.1, 26.9) not in atlas_plan.photo_slots(chart)


def test_an_empty_start_is_covered_even_without_a_photo_gap_but_never_by_a_generic_photo():
    chart = {"k": "barchart", "t0": 4.0, "t1": 8.5, "items": [{"num": 16, "at": 6.2}, {"num": 14, "at": 7.0}]}
    shots, log = [{"k": "broll", "src": "a.jpg", "t0": 0.0, "t1": 4.0}, chart], []
    assert atlas_plan.photo_gaps(shots, 8.5) == []
    out = atlas_plan.cover_heads(shots, _finder(log))
    assert log == [("head", 4.0, 5.8)]                           # asked as a head: the caller refuses generic photos
    assert [(s["k"], s["t0"], s["t1"]) for s in out] == [("broll", 0.0, 4.0), ("broll", 4.0, 5.8), ("barchart", 5.8, 8.5)]
    assert out[2]["items"] == chart["items"]                     # the bars stay on their words
    assert atlas_plan.cover_heads(shots, lambda s: None) == shots
    log.clear()
    assert atlas_plan.cover_heads(shots, _finder(log), ok=lambda x: False) == shots and log == []


def test_the_last_bar_borrows_time_only_from_the_same_scene_and_only_when_it_can_be_spared():
    chart = {"k": "barchart", "t0": 25.1, "t1": 28.9, "items": [{"num": 16, "at": 27.2}, {"num": 14, "at": 28.0}]}
    nxt = {"k": "media", "icon": "building", "t0": 28.9, "t1": 32.1, "stamp": {"text": "CONTESTED", "at": 29.97}}
    out = atlas_plan.hold_last([chart, nxt], [0.0])
    assert out[0]["t1"] == out[1]["t0"] == pytest.approx(29.4) and out[1]["t1"] == 32.1
    same = [chart, nxt]
    assert atlas_plan.hold_last(same, [0.0, 28.9]) == same                      # the next shot is another scene
    assert atlas_plan.hold_last(same, [0.0], ok=lambda x: False) == same
    early = dict(nxt, stamp={"text": "CONTESTED", "at": 29.5})
    assert atlas_plan.hold_last([chart, early], [0.0]) == [chart, early]        # its stamp would land too soon
    short = dict(nxt, t1=31.0)
    assert atlas_plan.hold_last([chart, short], [0.0]) == [chart, short]


def test_the_wrongdoing_check_reads_the_whole_piece_but_a_match_needs_the_line():
    from tfs.media.broll_library import Entry
    lib = Library([Entry(id="hall", label="A NAMED HALL", tags=["hall"], file="a.jpg", specific=True),
                   Entry(id="sc", label="SUPREME COURT", tags=["supreme court"], file="b.jpg")])
    assert lib.match("the hall").id == "hall"
    assert lib.match("the hall", context="a ghost project audit") is None
    assert lib.match("nothing here", context="supreme court") is None


@pytest.mark.parametrize("answers, dropped", [
    ([(1, True), (2, True)], set()),
    ([(1, True), (2, False)], {"b.jpg"}),
    ([(1, True)], {"b.jpg"}),                                  # left out: unchecked, so not shown
    ([(1, True), (1, False), (2, True)], {"a.jpg"}),           # two answers that disagree
    (None, {"a.jpg", "b.jpg"}),                                # the check failed
])
def test_an_unchecked_photo_is_never_shown(answers, dropped, tmp_path, monkeypatch):
    from types import SimpleNamespace as NS

    from tfs import llm, pipeline

    def check(*a, **k):
        if answers is None:
            raise RuntimeError("model unavailable")
        return NS(photos=[NS(index=i, matches=m) for i, m in answers], model_dump_json=lambda indent=1: "{}")

    monkeypatch.setattr(llm, "structured_with_images", check)
    shots = [{"k": "broll", "src": "a.jpg", "word": "A"}, {"k": "media", "src": "b.jpg", "name": "B"}]
    assets = {"a.jpg": tmp_path / "a.jpg", "b.jpg": tmp_path / "b.jpg"}
    assert pipeline._photo_check({"id": "x", "topic": "t"}, tmp_path, None, shots, assets) == dropped


def test_the_reviewed_library_covers_the_institutions_tfs_explains():
    import yaml
    rows = yaml.safe_load((ROOT / "config" / "broll_library.yaml").read_text(encoding="utf-8"))["photos"]
    assert len({r["id"] for r in rows}) == len(rows) and all(r["label"] and r["source"] for r in rows)
    entries = [r for r in rows if "senate" in r["tags"]]
    assert len(entries) >= 4 and any("supreme court" in r["tags"] for r in rows)
    assert not [r["id"] for r in rows if "rizal" in r["tags"]]                  # Rizal province is not the monument

