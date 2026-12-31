"""Mixed format: captions, motion, page turns, the project folder, capture, sound cues, flashes and the browser checks.

The drawings are the real ones. The browser tests need HyperFrames and Chrome, so they run only with
TFS_RENDER_TESTS=1 (one browser at a time). Nothing here ever tries an outside address.
"""
from __future__ import annotations

import ast
import copy
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from tfs.config import ROOT
from tfs.media import atlas, sfx_v2
from tfs.media.mixed import flash
from tfs.media.mixed import layout as L
from tfs.media.mixed import library as real_library
from tfs.media.mixed import motion as M
from tfs.media.mixed import page as G
from tfs.media.mixed import job as job_py
from tfs.media.mixed import plan as P
from tfs.media.mixed import qc as Q
from tfs.media.mixed import tools as T
from tfs.media.mixed import turns as TU
from tfs.models import ShotList

from test_mixed_plan import ALL, HOOK, ITEM, LONG, VERTICAL, WIDE, artist, bare, demo, page, pieces

render_test = pytest.mark.skipif(os.environ.get("TFS_RENDER_TESTS") != "1",
                                 reason="browser test: set TFS_RENDER_TESTS=1")
FILES = [ROOT / p for p in (
    *(f"src/tfs/media/mixed/{n}.py" for n in (
        "__init__", "base", "flash", "job", "kinds", "layout", "motion", "page", "parts", "plan", "qc", "shots",
        "tools", "turns", "world")),
    "engine/runtime/mixed.js", "engine/runtime/mixed.css", "tests/test_mixed_plan.py", "tests/test_mixed_page.py")]


def made(names=ALL, size=VERTICAL, item=ITEM, change=None):
    """(plan, script, words, starts, total, cards), directed, with a change made before it was."""
    if change is None:
        return demo(names, size == VERTICAL, item)
    plan, script, words, starts, total, cards = bare(names, size == VERTICAL)
    change(plan)
    plan, found = L.direct(plan, script, words, starts, total, size, item, artist(), cards)
    assert not found, found
    return plan, script, words, starts, total, cards


@lru_cache(maxsize=None)
def _film(names: tuple[str, ...], size, item: str) -> str:
    plan, script, words, starts, total, cards = made(list(names), size, item)
    return json.dumps(G.film(plan, script, words, starts, total, size, item, pieces(), HOOK, cards))


def film(names=ALL, size=VERTICAL, item=ITEM, change=None) -> dict:
    if change is None:
        return json.loads(_film(tuple(names), size, item))
    plan, script, words, starts, total, cards = made(names, size, item, change)
    return G.film(plan, script, words, starts, total, size, item, pieces(), HOOK, cards)


def real_build(work: Path, names=ALL, size=VERTICAL, item=ITEM, change=None) -> Path:
    """The whole way: the same pieces folder, a kept approval, and page.build."""
    plan, script, words, starts, total, cards = made(names, size, item, change)
    work.mkdir(parents=True, exist_ok=True)
    if not (work / "pieces").exists():
        shutil.copytree(pieces() / "pieces", work / "pieces")
    return G.build(plan, script, words, starts, total, size, item, work, HOOK,
                   L.approval(plan, script, size, item, HOOK), cards)


@lru_cache(maxsize=None)
def _built(names: tuple[str, ...], size) -> tempfile.TemporaryDirectory:
    folder = tempfile.TemporaryDirectory(prefix="tfs-mixed-project-", ignore_cleanup_errors=True)
    spec = film(list(names), size)
    G._write(spec, G.spans(spec), Path(folder.name) / "mixed", size)
    return folder


def build(work: Path, names=ALL, size=VERTICAL) -> Path:
    """A copy of one finished project, so each test can change its own."""
    work.mkdir(parents=True, exist_ok=True)
    return Path(shutil.copytree(Path(_built(tuple(names), size).name) / "mixed", work / "mixed"))


def spec(project: Path, n: int = 0) -> dict:
    html = (project / f"span{n:03d}/index.html").read_text(encoding="utf-8")
    return json.loads(re.search(r"window\.SPEC=(.*?);</script>", html, re.S).group(1).replace("<\\/", "</"))


def resign(project: Path, n: int = 0) -> None:
    """Signs a span again after a planted change, so only the check under test can find it."""
    path = project / "manifest.json"
    manifest = json.loads(path.read_text())
    folder = project / manifest["spans"][n]["dir"]
    manifest["spans"][n]["files"] = {q.relative_to(folder).as_posix(): T.sha(q.read_bytes())
                                     for q in sorted(folder.rglob("*")) if q.is_file()}
    manifest["records"] = {name: T.sha((project / name).read_bytes()) for name in manifest["records"]}
    path.write_text(json.dumps(manifest))


def replace(path: Path, old: str, new: str) -> None:
    """Plants a fault. If the text to change is not there exactly once, the test has checked nothing and fails."""
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, (text.count(old), old)
    path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


# ---------------------------------------------------------------- captions, as Atlas draws them
def word(text: str, a: float, b: float, **more) -> dict:
    return {"w": text, "t0": a, "t1": b, "brk": False, **more}


@pytest.mark.parametrize("size", [VERTICAL, WIDE])
def test_captions_never_overlap_even_when_word_times_do(size):
    f = L.frame(size)
    words = [word(w, a, b) for w, a, b in (
        ("Isang", 0, 1), ("mahabang", 0.2, 1.4), ("sample", 0.2, 2), ("na", 0.1, 0.4), ("pangungusap", 1, 4),
        ("para", 1.2, 1.3), ("sa", 1.2, 5), ("pagsubok", 1.5, 3), ("ng", 1.4, 1.6), ("mga", 2, 2.1),
        ("caption", 2.1, 6), ("dito", 2.15, 2.2))]
    got = G.captions(words, f, 7.0)
    assert len(got) > 1 and " ".join(w["w"] for c in got for w in c["words"]) == " ".join(w["w"] for w in words)
    for a, b in zip(got, got[1:]):
        assert a["a"] < a["b"] <= b["a"]
    lit = [(w["a"], w["b"]) for c in got for w in c["words"]]
    assert all(a[1] <= b[0] + 1e-6 and a[0] < b[0] for a, b in zip(lit, lit[1:]))       # one word lit at a time


def test_captions_match_atlas_line_lengths_and_hold():
    f = L.frame(VERTICAL)
    got = G.captions([word("Una", 1, 1.2, brk=True), word("Ikalawa", 4, 4.5, key=True)], f, 9.0)
    assert [(c["a"], c["b"]) for c in got] == [(1, 1.8), (4, 5.1)]        # 0.6 s after the last word, as in atlas.js
    assert got[1]["words"][0]["key"] is True
    assert (f.cap_chars, L.frame(WIDE).cap_chars) == (26, 44)
    js = (ROOT / "engine/runtime/atlas.js").read_text(encoding="utf-8")
    assert "V ? 26 : 44" in js and "V ? 72 : 86" in js and "+ 0.6" in js      # Atlas still does the same
    assert f.cap_font == int(34 * 1.25 + 0.5) and L.frame(WIDE).cap_font == int(38 * 1.35 + 0.5)   # Math.round


def test_caption_faults_stop_the_build():
    f = L.frame(VERTICAL)
    with pytest.raises(G.BuildError, match="wider than the screen"):
        G.captions([word("W" * 40, 0, 1)], f, 3.0)
    with pytest.raises(G.BuildError, match="dash"):
        G.captions([word(f"a{chr(8212)}b", 0, 1)], f, 3.0)


# ---------------------------------------------------------------- motion
@pytest.mark.parametrize("look", [4.5, 4.75, 4.9, 4.99, 5.0, 5.01, 5.1, 5.2, 5.33])
def test_nothing_moves_in_a_review_frame_and_landings_stay_on_their_word(look):
    t, lead, settle = M.dodge(5.0, 0.32, 0.34, [look])
    assert abs(t - 5.0) <= 0.1
    assert not t - lead < look < t + settle
    assert M.dodge(5.0, 0.32, 0.34, [9.0]) == (5.0, 0.32, 0.34)


@pytest.mark.parametrize("names, size", [(ALL, VERTICAL), (LONG, WIDE)])
def test_every_reveal_lands_on_its_word_and_no_review_frame_is_moving(names, size):
    plan, script, words, starts, total, cards = demo(names, size == VERTICAL)
    built = film(names, size)
    pages, _ = P.timeline(plan, script, words, starts, total, cards, size == VERTICAL)
    landed = 0
    for sheet, p in zip(built["pages"], pages):
        cues = list(p.cues.values())
        for n in sheet["nodes"]:
            moves = [n["in"]["t"]] if "in" in n else []
            moves += [m[0] for m in n.get("moods", [])] + ([n["acts"]["t"]] if "acts" in n else [])
            for t in moves:
                assert min(abs(t - c) for c in cues) <= 0.1 + 1e-6, (sheet["kind"], n["id"], t)
                landed += 1
            if "in" in n and not (n.get("src") and n["in"]["t"] < M.ready(p) + 0.3):
                a, b = n["in"]["t"] - n["in"]["lead"], n["in"]["t"] + n["in"]["settle"]
                assert not any(a < look < b for look in P.review_times(starts, total))
                assert a >= sheet["t0"] - 1e-6
    assert landed > 20


def test_moving_paper_never_crosses_a_face_or_the_captions():
    for n in range(3):
        built = film(item=f"item-{n}")
        for sheet in built["pages"]:
            faces = [(q["box"][0] + p["x"], q["box"][1] + p["y"], p["w"], p["h"]) for q in sheet["nodes"]
                     for p in q["parts"] if p["t"] == "face"]
            for q in (q for q in sheet["nodes"] if q.get("in", {}).get("how") == "slide"):
                x, y, w, h = q["box"]
                dx, dy = q["in"]["dx"], q["in"]["dy"]
                path = (min(x, x + dx), min(y, y + dy), w + abs(dx), h + abs(dy))
                assert not any(L.overlap(path, f) for f in [*faces, L.frame(VERTICAL).caps])


@pytest.mark.parametrize("names, size", [(ALL, VERTICAL), (LONG, WIDE)])
def test_a_torn_cover_never_flies_over_a_face_or_the_captions(names, size):
    for n in range(3):
        sheet = next(s for s in film(names, size, f"item-{n}")["pages"] if s["kind"] == "peak")
        faces = [(q["box"][0] + p["x"], q["box"][1] + p["y"], p["w"], p["h"]) for q in sheet["nodes"]
                 for p in q["parts"] if p["t"] == "face"]
        halves = [q for q in sheet["nodes"] if "half" in q]
        assert faces and len(halves) == 2
        for q in halves:
            for k in range(11):                           # the whole flight, turning as it goes
                x, y, w, h = L.turned(tuple(q["box"]), q["in"]["turn"] * k / 10)
                at = (x + q["in"]["dx"] * k / 10, y + q["in"]["dy"] * k / 10, w, h)
                assert not any(L.overlap(at, face) for face in [*faces, L.frame(size).caps]), (n, k)


def test_pages_change_on_a_whole_frame_and_a_vertical_loops():
    built = film()
    for u in built["turns"]:
        assert u["t"] * G.FPS == pytest.approx(round(u["t"] * G.FPS), abs=1e-6)
    first, last = built["pages"][0], built["pages"][-1]
    assert last["still"] and last["t1"] == built["total"] and len(last["nodes"]) <= len(first["nodes"])
    assert all("in" not in n for n in last["nodes"] if n["role"] != "cover")
    assert built["caps"][-1]["b"] <= last["t0"]
    assert not any(s.get("still") for s in film(LONG, WIDE)["pages"])


def test_letters_and_everything_on_one_word_land_together():
    # the headline is the opening hook, which is always there, so this one is asked for on a later page
    names = ["skit", "headline", "compare", "bars", "timeline", "steps", "metaphor", "close"]

    def late(plan):
        page(plan, "skit").text, page(plan, "skit").text_word = HOOK, ""
        page(plan, "headline").text_word = "tunay"

    built = film(names, change=late)
    plan, script, words, starts, total, _ = made(names, change=late)
    pages, _ = P.timeline(plan, script, words, starts, total, (), True)
    letters = [n["in"]["t"] for n in built["pages"][1]["nodes"] if "letter" in n]
    word = pages[1].cues["text"]
    assert len(letters) == len("ONLYATEST?") and len(set(letters)) > 5
    assert all(abs(t - word) <= 0.1 + 1e-6 for t in letters)
    bars = next(s for s in built["pages"] if s["kind"] == "bars")
    for i in range(3):                                        # a bar and its figure
        assert len({n["in"]["t"] for n in bars["nodes"] if n.get("item") == i}) == 1
    cues, _ = G.shots(plan, script, words, starts, total)
    heard = {i["at"] for c in cues if c["k"] == "dates" for i in c["items"]}
    for s, kind in ((s, s["kind"]) for s in built["pages"]):
        if kind in ("compare", "timeline", "steps", "metaphor"):
            assert {round(n["in"]["t"], 3) for n in s["nodes"] if "in" in n and "item" in n} <= {
                round(t, 3) for t in heard}, kind


def test_layouts_and_entrances_vary_with_the_item_id():
    looks = set()
    for n in range(4):
        built = film(item=f"item-{n}")
        looks.add(json.dumps([[s["layout"], [q["in"]["how"] for q in s["nodes"] if "in" in q]]
                              for s in built["pages"]]))
    assert len(looks) == 4


# ---------------------------------------------------------------- captions and page turns
def test_a_caption_never_goes_over_to_the_next_page_and_its_highlights_do_not_change():
    f = L.frame(VERTICAL)
    words = [word("Una", 1.0, 1.3), word("dalawa", 1.4, 1.9), word("tatlo", 2.0, 2.4), word("apat", 2.5, 2.8)]
    plain = G.captions(words, f, 9.0)
    assert len(plain) == 1
    turn = (2.0, P.TURN)                                      # the page changes as "tatlo" is spoken
    cut = G.captions(words, f, 9.0, [turn])
    assert [[w["w"] for w in c["words"]] for c in cut] == [["Una", "dalawa"], ["tatlo", "apat"]]
    lights = lambda caps: [(w["a"], w["b"]) for c in caps for w in c["words"]]  # noqa: E731
    assert lights(cut) == lights(plain)
    assert cut[0]["b"] <= 2.0 <= cut[1]["a"]


@pytest.mark.parametrize("last_word_ends, gone", [
    (3.0, 3.6),                     # held for 0.6 s, as in Atlas: the turn has not started by then
    (3.5, 5.0 - P.TURN / 2),        # would be held into the turn, so it goes when the turn starts
    (4.9, 4.92),                    # spoken during the turn, so it stays until its light goes out
    (5.4, 5.0)])                    # never past the moment the page changes
def test_when_a_caption_before_a_page_turn_goes(last_word_ends, gone):
    start = min(last_word_ends - 0.4, 4.7)
    hold = 4.2 if last_word_ends == 3.5 else start
    words = [word("salita", hold if last_word_ends == 3.5 else start, 4.3 if last_word_ends == 3.5 else last_word_ends)]
    caps = G.captions(words, L.frame(VERTICAL), 9.0, [(5.0, P.TURN)])
    assert caps[0]["b"] == pytest.approx(gone, abs=0.001)


def test_no_caption_is_on_screen_when_a_turn_covers_the_frame():
    for names, size in ((ALL, VERTICAL), (LONG, WIDE)):
        f = film(names, size)
        for u in f["turns"]:
            assert not any(c["a"] < u["t"] < c["b"] for c in f["caps"]), u["t"]
            ended = [c for c in f["caps"] if u["t"] - u["d"] / 2 < c["b"] <= u["t"]]
            for c in ended:                                   # only a word still being lit keeps a line into a turn
                assert c["words"][-1]["b"] >= c["b"] - 0.002 or c["b"] <= u["t"] - u["d"] / 2 + 0.002 or \
                    c["b"] == pytest.approx(u["t"], abs=0.002)


@pytest.mark.parametrize("vertical", [True, False])
def test_turns_never_repeat_and_are_plain_beside_source_text(vertical):
    kinds = set()
    for n in range(30):
        plan, script, words, starts, total, cards = bare(ALL if vertical else LONG, vertical)
        pages, _ = P.timeline(plan, script, words, starts, total, cards, vertical)
        got = TU.choose(pages, f"item-{n}", L.keys(pages), vertical)
        kinds |= set(got)
        assert len(got) == len(pages) - (0 if vertical else 1)
        assert all(a != b for a, b in zip(got, got[1:]))
        for old, new, kind in zip(pages, [*pages[1:], pages[0]], got):
            assert kind.startswith("plain") == (P.sourced(old.spec) or P.sourced(new.spec))
    assert len({k for k in kinds if not k.startswith("plain")}) == 6 and {"plain sheet", "plain doors"} <= kinds


def every_turn(size, art=None) -> list[dict]:
    """One of each turn, in the form the film uses."""
    f, names = L.frame(size), sorted({k for a, b in TU.GROUPS for k in (*a, *b)})
    old = {"key": "s1-0", "bg": "cream", "scene": 1}
    return [TU.build(k, 5.0, old, {"key": f"s2-{n}", "bg": "sky", "scene": 2}, f, ITEM, art or artist(), False)
            for n, k in enumerate(names)]


@pytest.mark.parametrize("size", [VERTICAL, WIDE])
def test_every_cover_hides_the_whole_frame_in_the_middle_and_none_of_it_at_the_ends(size):
    f, covers = L.frame(size), 0
    for u in (u for u in every_turn(size) if not u["reveal"]):
        covers += 1
        assert Q._covered([{"box": n["box"], "cover": True} for n in u["nodes"]], f), u["kind"]
        for n in u["nodes"]:
            x, y, w, h = n["box"]
            for dx, dy in (n["come"], n["go"]):
                assert not L.overlap((x + dx, y + dy, w, h), (0, 0, f.w, f.h), 0), (u["kind"], n["id"], dx, dy)
            assert n["late"] < u["d"] / 2 - u["hold"] - 0.1
    assert covers == 5


def test_a_cover_that_leaves_a_gap_is_found():
    for u in (u for u in every_turn(VERTICAL) if not u["reveal"]):
        boxes = [{"box": list(n["box"]), "cover": True} for n in u["nodes"]]
        assert Q._covered(boxes, L.frame(VERTICAL))
        boxes[0]["box"][0] += 1200                            # the planted fault: one piece is not where it should be
        assert not Q._covered(boxes, L.frame(VERTICAL)), u["kind"]


@pytest.mark.parametrize("size", [VERTICAL, WIDE])
def test_plain_turns_use_only_the_librarys_safe_page_and_others_always_have_detail(size):
    for u in every_turn(size):
        pics = [p for n in u["nodes"] for p in n["parts"] if p["t"] == "img"]
        if u["kind"].startswith("plain"):
            assert pics and all(p["marks"] == [["source_page"]] and p["words"] == [[]] for p in pics)
            assert all(p["t"] in ("img", "curl") for n in u["nodes"] for p in n["parts"])
        elif not u["reveal"]:
            assert any("decoration" in p["marks"][0] for p in pics)
            assert all(any(p["t"] == "ink" for p in n["parts"]) for n in u["nodes"]), u["kind"]
        for n in u["nodes"]:                                  # red is only ever in small shapes
            assert not any(p.get("c") == L.PAPER["red"] for p in n["parts"])
        assert all(p["art"][0]["settings"] is not None for p in pics)


def test_a_plain_turn_stops_if_its_page_is_not_marked_safe():
    good = artist()
    unmarked = {**good.catalogue, "paper.page": {**good.catalogue["paper.page"], "marks": []}}
    with pytest.raises(L.Unmarked, match="no page marked source_page"):
        TU.build("plain sheet", 5.0, {"key": "a", "bg": "sky"}, {"key": "b", "bg": "sky", "scene": 1},
                 L.frame(VERTICAL), ITEM, L.Artist(good.draw, unmarked, good.ink), False)

    def other(name, params, seed):
        return good.draw(name, {**params, "colour": "sky"} if name == "paper.page" else params, seed)

    with pytest.raises(L.Unmarked, match="finished page for a plain page turn is not marked"):
        TU.build("plain doors", 5.0, {"key": "a", "bg": "sky"}, {"key": "b", "bg": "sky", "scene": 1},
                 L.frame(WIDE), ITEM, L.Artist(other, good.catalogue, good.ink), False)


@pytest.mark.parametrize("names, size", [(ALL, VERTICAL), (LONG, WIDE)])
def test_source_cards_leave_before_every_turn_and_come_back_whole_after_it(names, size):
    f, cards = film(names, size), 0
    for sheet in f["pages"]:
        for n in (n for n in sheet["nodes"] if n.get("src")):
            cards += 1
            a = sheet["t0"] if n["on"] is None else n["on"]
            b = sheet["t1"] if n["off"] is None else n["off"]
            for u in f["turns"]:
                assert b <= u["t"] - u["d"] / 2 + 1e-4 or a >= u["t"] + u["d"] / 2 - 1e-4, (sheet["key"], u["t"])
            if "in" not in n and sheet["t0"] > 0:             # the first frame after the turn, with no entrance
                assert round(n["on"] * G.FPS, 3) == round((sheet["t0"] + P.TURN / 2) * G.FPS, 3)
            assert "wave" not in n and n.get("in", {}).get("how", "flip") == "flip"
    assert cards >= 2


# ---------------------------------------------------------------- the project folder
def test_the_same_input_gives_exactly_the_same_project(tmp_path):
    a, b = real_build(tmp_path / "a", ALL[:4]), real_build(tmp_path / "b", ALL[:4])
    read = lambda p: {q.relative_to(p).as_posix(): q.read_bytes() for q in p.rglob("*") if q.is_file()}  # noqa: E731
    one, two = read(a), read(b)
    assert one == two and any(k.endswith("index.html") for k in one)
    assert str(tmp_path) not in "".join(v.decode("utf-8", "ignore") for k, v in one.items() if not k.endswith(
        (".png", ".jpg", ".ttf")))


def test_new_art_changes_every_key_and_is_recorded(tmp_path, monkeypatch):
    before = film()
    after = copy.deepcopy(before)
    folder = tmp_path / "pieces"
    shutil.copytree(before["pieces"], folder)
    for sheet in after["pages"]:                              # the library names its files after its art version
        for q in (q for n in sheet["nodes"] for q in n["parts"] if q["t"] == "img"):
            for group in q["files"]:
                for i, name in enumerate(group):
                    (folder / f"v2{name}").write_bytes((folder / name).read_bytes())
                    group[i] = f"v2{name}"
    after["pieces"] = str(folder)
    read = lambda p: json.loads((p / "manifest.json").read_text())  # noqa: E731
    one = read(G._write(before, G.spans(before), tmp_path / "a", VERTICAL))
    monkeypatch.setattr(real_library, "ART_VERSION", "newer-art")
    two = read(G._write(after, G.spans(after), tmp_path / "b", VERTICAL))
    assert one["art_version"] != two["art_version"] == "newer-art"
    assert one["code_version"] == two["code_version"] == L.code_version()
    assert not {s["key"] for s in one["spans"]} & {s["key"] for s in two["spans"]}


def test_a_new_item_id_or_new_word_times_change_the_keys(tmp_path):
    def keys(work: Path, item=ITEM, early=0.0) -> list[str]:
        plan, script, words, starts, total, cards = made(item=item)
        words[0] = {**words[0], "t1": words[0]["t1"] - early}
        f = G.film(plan, script, words, starts, total, VERTICAL, item, pieces(), HOOK, cards)
        return [s["key"] for s in json.loads((G._write(f, G.spans(f), work, VERTICAL) / "manifest.json").read_text()
                                             )["spans"]]

    first = keys(tmp_path / "a")
    assert keys(tmp_path / "b", "another-item") != first and keys(tmp_path / "c", early=0.1)[0] != first[0]


def test_a_fix_to_one_scene_changes_only_its_spans(tmp_path):
    def keys(work: Path, fix: bool) -> list[tuple[int, str]]:
        plan, script, words, starts, total, cards = made(LONG, WIDE)
        if fix:                                               # as a fix does it: one new page, directed again
            last = page(plan, "close")
            last.text, last.layout = "WHAT ELSE SHOULD WE TEST?", ""
            plan, found = L.direct(plan, script, words, starts, total, WIDE, ITEM, artist(), cards)
            assert not found
        f = G.film(plan, script, words, starts, total, WIDE, ITEM, pieces(), HOOK, cards)
        return [(s["frame0"], s["key"]) for s in json.loads((G._write(
            f, G.spans(f), work, WIDE) / "manifest.json").read_text())["spans"]]

    a, b = keys(tmp_path / "a", False), keys(tmp_path / "b", True)
    assert [x[0] for x in a] == [x[0] for x in b] and len(a) >= 2
    assert a[-1] != b[-1] and a[:-1] == b[:-1]


def test_spans_cover_every_frame_once_and_hold_all_they_show():
    for names, size in ((ALL, VERTICAL), (LONG, WIDE)):
        built = film(names, size)
        ranges = G.spans(built)
        assert (len(ranges) == 1) == (size == VERTICAL) and ranges[0][0] == 0 and ranges[-1][1] == built["all"]
        assert all(a[1] == b[0] for a, b in zip(ranges, ranges[1:]))
        for a, b in ranges:
            part = G.part_of(built, a, b)
            for frame in range(a, b, 7):
                t = frame / G.FPS
                for kind in ("pages", "caps"):
                    when = (lambda x: x["show"]) if kind == "pages" else (lambda x: (x["a"], x["b"]))
                    want = [x for x in built[kind] if when(x)[0] <= t < when(x)[1]]
                    assert all(x in part[kind] for x in want)
                assert all(u in part["turns"] for u in built["turns"] if abs(u["t"] - t) <= u["d"] / 2)
            # a join never falls inside a page turn, so a changed scene touches as few spans as it can
            assert a == 0 or not any(abs(u["t"] - a / G.FPS) < u["d"] / 2 - 1e-6 for u in built["turns"])


def test_a_heavy_film_is_cut_into_more_and_lighter_spans(monkeypatch):
    built = film(LONG, WIDE)
    few = len(G.spans(built))
    monkeypatch.setattr(G, "SPAN_MB", 60.0)
    cut = G.spans(built)
    assert len(cut) > few and cut[0][0] == 0 and cut[-1][1] == built["all"]
    alone = [G._megabytes(*s["nodes"]) for s in built["pages"]]
    for a, b in cut:
        part = G.part_of(built, a, b)
        size = G._megabytes(*(n for s in part["pages"] for n in s["nodes"]),
                            *(n for u in part["turns"] for n in u["nodes"]))
        assert size <= 60 or len(part["pages"]) <= 2          # two pages meet at a turn, so they cannot be split
    assert all(alone)


def test_the_logo_must_be_the_channel_logo(tmp_path, monkeypatch):
    short, wide = film(), film(LONG, WIDE)
    fake = tmp_path / "logo.png"
    Image.new("RGB", (256, 256), "red").save(fake)
    monkeypatch.setattr(G, "LOGO", fake)
    with pytest.raises(G.BuildError, match="not the channel logo"):
        G._write(short, [(0, 6)], tmp_path / "w", VERTICAL)
    assert G._write(wide, [(0, 6)], tmp_path / "l", WIDE)     # long-form has no watermark, as in Atlas
    monkeypatch.setattr(G, "LOGO", tmp_path / "none.png")
    with pytest.raises(G.BuildError, match="missing or is not"):
        G._write(film(), [(0, 6)], tmp_path / "x", VERTICAL)


def test_a_vertical_uses_the_exact_live_logo(tmp_path):
    copy = build(tmp_path) / "span000/tfs_logo.png"
    assert hashlib.sha256(copy.read_bytes()).hexdigest() == G.LOGO_SHA


def test_a_missing_font_stops_the_build(tmp_path, monkeypatch):
    f = film()
    monkeypatch.setitem(L.FONTS, "spare", (tmp_path / "Nothing.ttf", "Nothing", 1.0))
    with pytest.raises(G.BuildError, match="Nothing.ttf"):
        G._write(f, [(0, 6)], tmp_path / "x", VERTICAL)


@pytest.mark.parametrize("damage", ["lost", "broken"])
def test_a_missing_or_broken_drawing_stops_the_build(tmp_path, damage):
    f = film()
    folder = tmp_path / "pieces"
    shutil.copytree(f["pieces"], folder)
    person = next(n for n in f["pages"][0]["nodes"] if n["role"] == "person")
    path = folder / person["parts"][0]["files"][0][0]
    path.unlink() if damage == "lost" else path.write_bytes(b"not a picture")
    f["pieces"] = str(folder)
    with pytest.raises(G.BuildError, match="missing or cannot be read"):
        G._write(f, [(0, 6)], tmp_path / "x", VERTICAL)


def test_a_file_changed_or_lost_after_the_build_stops_the_render(tmp_path):
    project = build(tmp_path)
    picture = next((project / "span000/a").glob("*.png"))
    picture.write_bytes(picture.read_bytes() + b"x")
    with pytest.raises(G.BuildError, match="missing or was changed"):
        G.render(project, tmp_path / "out.mp4")
    picture.unlink()
    with pytest.raises(G.BuildError, match="missing or was changed"):
        G.snapshot(project, [1.0], tmp_path / "s")


def test_a_plan_that_cannot_be_timed_or_no_longer_fits_stops_the_build():
    plan, script, words, starts, total, cards = made()
    lost, long, bare_ = (plan.model_copy(deep=True) for _ in range(3))
    page(lost, "bars").items[0].at_word = "wala"
    page(long, "steps").items[1].text = "SAMPLE " * 60
    page(bare_, "steps").layout = ""
    for wrong, says in ((lost, "scene 7: item 1's cue word 'wala'"), (long, "no longer fits its saved layout"),
                        (bare_, "scene 11: has no layout; run layout.direct first")):
        with pytest.raises(G.BuildError, match=says):
            G.film(wrong, script, words, starts, total, VERTICAL, ITEM, pieces(), HOOK, cards)
    with pytest.raises(G.BuildError, match="must show the hook word for word"):
        G.film(plan, script, words, starts, total, VERTICAL, ITEM, pieces(), "ANOTHER HOOK", cards)


def test_moods_that_do_not_line_up_are_our_fault_and_not_the_plans(short_pages, monkeypatch):
    real = artist()

    class Uneven:
        def __init__(self, piece):
            self.__dict__.update({k: getattr(piece, k) for k in piece.__dataclass_fields__}, w=piece.w + 4)

    def draw(name, params, seed):
        piece = real.draw(name, params, seed)
        return Uneven(piece) if params.get("mood") == "shock" else piece

    page_, key = short_pages[0]
    L.compose(page_, VERTICAL, ITEM, key, real)
    with pytest.raises(L.LayoutError, match="different sizes"):
        L.compose(page_, VERTICAL, ITEM, key, L.Artist(draw, real.catalogue, real.ink))


@pytest.fixture()
def short_pages():
    plan, script, words, starts, total, cards = made()
    pages, _ = P.timeline(plan, script, words, starts, total, cards, True)
    return list(zip(pages, L.keys(pages)))


def test_a_credit_is_part_of_its_item():
    def credit(plan):
        item = page(plan, "compare").items[0]
        item.outside, item.credit = True, "MADE UP"

    sheet = next(s for s in film(change=credit)["pages"] if s["kind"] == "compare")
    node = next(n for n in sheet["nodes"] if any(q.get("text") == "MADE UP" for q in n["parts"]))
    assert node["role"] == "item" and node["item"] == 0 and node["src"]    # it comes and goes with the item


# ---------------------------------------------------------------- flashes
def clip_of(*levels, frames: int = 120) -> np.ndarray:
    """(frames, 48, 27, 3) of grey, where `levels` repeat one after another."""
    out = np.zeros((frames, 48, 27, 3), np.float32)
    for n in range(frames):
        out[n] = levels[n % len(levels)]
    return out


def test_flashes_are_counted_by_the_second():
    still = clip_of(0.5)
    assert flash.measure(still) == flash.Flashes(0, 0, 0, 0)
    every = lambda gap, frames=180: clip_of(*[0.1] * gap, *[0.9] * gap, frames=frames)  # noqa: E731
    assert flash.measure(every(15)).general == 2 and flash.measure(every(15)).safe           # two flashes a second
    assert flash.measure(every(10)).general == 3 and flash.measure(every(10)).safe           # three: still allowed
    assert flash.measure(every(7)).general == 4 and not flash.measure(every(7)).safe         # four: too many
    assert flash.measure(clip_of(0.1, 0.9)).general == 30
    once = clip_of(0.5)
    once[40:44] = 1.0
    assert flash.measure(once).general == 1


def test_small_faint_or_slow_changes_are_not_flashes_but_a_quarter_of_the_frame_is():
    for rows, count in ((11, 0), (13, 10)):                   # of 48: just under, and just over, a quarter
        part = clip_of(0.1)
        for n in range(0, 120, 6):
            part[n:n + 3, :rows] = 0.9
        assert (flash.measure(part).general >= count) if count else (flash.measure(part).general == 0)
    assert flash.measure(clip_of(0.55, 0.6)).general == 0     # under 10% of full brightness
    assert flash.measure(clip_of(0.93, 1.0)).general == 0     # both sides over 80% bright
    fade = clip_of(0.1)
    for n in range(120):
        fade[n] = 0.1 + 0.8 * n / 119
    assert flash.measure(fade).general == 0


def test_red_is_counted_by_itself():
    red, dark = np.array([0.95, 0.05, 0.05], np.float32), np.array([0.3, 0.02, 0.02], np.float32)
    frames = np.zeros((120, 48, 27, 3), np.float32)
    frames[:] = dark
    for n in range(0, 120, 10):
        frames[n:n + 5] = red
    got = flash.measure(frames)
    assert got.red == 6 and not got.safe
    grey = np.zeros_like(frames)
    grey[:] = 0.3
    assert flash.measure(grey).red == 0


def test_a_video_that_flashes_too_often_is_refused(tmp_path):
    def video(name: str, gap: int) -> Path:
        path = tmp_path / f"{name}.mp4"
        expr = f"if(lt(mod(N\\,{2 * gap})\\,{gap})\\,20\\,235)"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=s=108x192:r=60:d=2", "-vf",
                        f"geq=lum='{expr}':cb=128:cr=128", "-pix_fmt", "yuv420p", str(path)], check=True)
        return path

    assert flash.check(video("slow", 15), (108, 192)).general == 2
    with pytest.raises(G.BuildError, match="flashes too often: [0-9]+ in the second from frame"):
        flash.check(video("fast", 4), (108, 192))
    (tmp_path / "broken.mp4").write_bytes(b"not a video")
    with pytest.raises(G.BuildError, match="could not be read to measure flashes"):
        flash.check(tmp_path / "broken.mp4", (108, 192))


# ---------------------------------------------------------------- the plan that was reviewed is the one that is built
def test_only_the_exact_reviewed_result_is_built(monkeypatch):
    plan, script, words, starts, total, cards = made()
    mark = L.approval(plan, script, VERTICAL, ITEM, HOOK)

    def changed(**more):
        args = {"plan": plan, "script": script, "item": ITEM, "hook": HOOK, **more}
        return G.build(args["plan"], args["script"], words, starts, total, VERTICAL, args["item"], Path("never-made"),
                       args["hook"], mark, cards)

    other_layout, other_text = plan.model_copy(deep=True), plan.model_copy(deep=True)
    other_layout.scenes[3].layout = "one over the other"
    other_text.scenes[3].items[0].note = "Another note"
    fewer = plan.model_copy(deep=True)
    fewer.scenes.pop()
    told = script.model_copy(deep=True)
    told.scenes[2].text += " pa"
    monkeypatch.setattr(G, "film", lambda *a: pytest.fail("a film was started"))
    for more in ({"plan": other_layout}, {"plan": other_text}, {"plan": fewer}, {"script": told},
                 {"item": "another"}, {"hook": "ANOTHER TEST?"}):
        with pytest.raises(G.BuildError, match="not the exact result that was checked"):
            changed(**more)
    for name in ("code_version", "FINISHED"):
        with monkeypatch.context() as m:
            m.setattr(L, name, (lambda: "newer") if name == "code_version" else 99)
            with pytest.raises(G.BuildError, match="not the exact result that was checked"):
                changed()
    with monkeypatch.context() as m:
        m.setattr(real_library, "ART_VERSION", "newer")
        with pytest.raises(G.BuildError, match="not the exact result that was checked"):
            changed()
    with monkeypatch.context() as m:                          # and the exact result does get through
        m.setattr(G, "film", lambda *a: (_ for _ in ()).throw(LookupError("reached")))
        with pytest.raises(LookupError, match="reached"):
            changed()


def test_a_long_forms_chapter_page_is_part_of_what_was_reviewed():
    plan, script, *_ = made(LONG, WIDE)
    mark = L.approval(plan, script, WIDE, ITEM, HOOK)
    lost = plan.model_copy(deep=True)
    lost.scenes = [s for s in lost.scenes if s.kind != "chapter"]
    assert len(lost.scenes) < len(plan.scenes) and L.approval(lost, script, WIDE, ITEM, HOOK) != mark


def test_the_list_has_the_art_on_every_turn_and_the_page_a_vertical_loops_back_to():
    for names, size in ((ALL, VERTICAL), (LONG, WIDE)):
        plan, script, words, starts, total, cards = made(names, size)
        pages, _ = P.timeline(plan, script, words, starts, total, cards, size == VERTICAL)
        listed = L.finished(pages, size, ITEM, artist())
        sheets, turns = L.whole(pages, size, ITEM, artist())
        want = sorted((a["name"], round((u["t"] - u["d"] / 2) * 60), round((u["t"] + u["d"] / 2) * 60))
                      for u in turns for n in u["nodes"] for p in n["parts"] if p["t"] == "img" for a in p["art"])
        have = sorted((a["name"], a["start"], a["end"]) for x in listed for a in x["art"])
        assert want and all(have.count(w) >= want.count(w) for w in set(want))
        end = round(pages[-1].t1 * 60)
        back = [a for a in listed[0]["art"] if a["end"] == end and a["name"] != "paper.turn"]
        assert bool(back) == (size == VERTICAL)
        if size == VERTICAL:
            assert sheets[-1]["still"] and "person" in {a["name"] for a in back}
            assert any(x["text"] == HOOK and x["end"] == end for x in listed[0]["texts"])
        saved = L.listing(listed, size, ITEM)
        assert {k: saved[k] for k in ("format", "size", "item")} == {"format": L.FINISHED, "size": list(size),
                                                                   "item": ITEM}
        assert saved["code_version"] == L.code_version() and saved["art_version"] == real_library.ART_VERSION


# ---------------------------------------------------------------- render: retry, joins and keeping spans
def small_project(tmp_path: Path, counts=(30, 45)) -> Path:
    project = tmp_path / "project"
    spans, at = [], 0
    for n, frames in enumerate(counts):
        (project / f"span{n:03d}").mkdir(parents=True)
        spans.append({"dir": f"span{n:03d}", "frame0": at, "frames": frames, "files": {}, "key": f"{n:020x}"})
        at += frames
    (project / "manifest.json").write_text(json.dumps(
        {"film": "tfs-test", "size": [320, 180], "frames": at, "spans": spans, "records": {}}))
    return project


def fake_capture(frames: dict[str, int], calls: list[str], fail: int = 0, fault: str = "Target closed"):
    """Stands in for HyperFrames: real H.264 with B-frames, on the padded page."""
    def run(args, cwd, files, limit, log_to):
        calls.append(cwd.name)
        assert 300 < limit < 400                              # minutes for a short span, never hours
        log_to.write_text(fault if len(calls) <= fail else "fine")
        if len(calls) <= fail:
            raise G.BuildError(fault)
        n = int(cwd.name[-3:])
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=320x192:r=60,hue=h={n * 90}",
                        "-frames:v", str(frames[cwd.name]), "-c:v", "libx264", "-bf", "3", "-pix_fmt", "yuv420p",
                        args[args.index("-o") + 1]], check=True)
        return []
    return run


def stand_in(monkeypatch) -> None:
    """The stand-in prints no launch line, and these tests of the saved parts use two of them. Real films in parts are
    refused, as the next test shows."""
    monkeypatch.setattr(G, "_used", lambda log_file: {})
    monkeypatch.setattr(G, "_one_part", lambda manifest: None)


def test_a_film_in_parts_is_refused_before_anything_is_captured(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "hyperframes", lambda *a, **k: pytest.fail("a capture started"))
    for n, counts in enumerate(((30, 45), (10, 10, 10))):
        with pytest.raises(G.BuildError, match=f"in {len(counts)} parts. Parts may not be joined"):
            G.render(small_project(tmp_path / str(n), counts), tmp_path / "out.mp4")
    assert not list(tmp_path.rglob("*.mp4"))


def test_a_short_is_captured_whole_by_one_worker_with_the_normal_settings(tmp_path, monkeypatch):
    """However long or heavy it is, and whatever the shared settings say."""
    monkeypatch.setattr(G, "SPAN_SECONDS", 1.0)
    monkeypatch.setattr(G, "SPAN_MB", 1.0)
    built = film()
    assert G.spans(built) == [(0, built["all"])] and len(G.spans(film(LONG, WIDE))) > 1
    asked = []

    def capture(args, source, files, limit, log_to):
        asked.append(args)
        raise G.BuildError("no space left")

    monkeypatch.setattr(T, "hyperframes", capture)
    with pytest.raises(G.BuildError, match="no space left"):
        G.render(small_project(tmp_path, (30,)), tmp_path / "out.mp4")
    assert len(asked) == 1 and asked[0][:-1] == [
        "render", "--fps", "60", "--quality", "standard", "--workers", "1", "--no-best-effort", "--no-browser-gpu",
        "--player-ready-timeout", "120000", "-o"] and asked[0][-1].endswith(".mp4")


@pytest.mark.parametrize("line", [
    "[WARN] [Render] Transient browser failure during capture; retrying once with a fresh session.",
    "[WARN] [Render] Browser initialization timed out; retrying once with fresh sessions.",
    "[WARN] [Render] Retrying missing captured frames with fewer workers.",
    "[WARN] [Render] Parallel capture timed out; retrying missing frames.",
    "[Render] segment 2: browser target lost; retrying once on a fresh session",
    "[Render] Segment encoder spawn failed; falling back to single-encoder streaming.",
    "captured into work/capture-attempt-1/frames"])
def test_a_capture_that_recovered_from_a_fault_is_never_used_or_tried_again(tmp_path, line):
    """These are lines from HyperFrames 0.8.81's own code. Not finding one doesn't prove there was no fault."""
    good = (f"[BrowserManager] Browser launched (HeadlessChrome/{T.CHROME}, screenshot, gl=--use-gl=angle, "
            "headlessShell=true)\n  Parallel drawElement capture stays off for this install (a previous render had to "
            "fall back).\n")
    said = tmp_path / "x.log"
    said.write_text(good, encoding="utf-8")
    assert G._used(said)["launched"].endswith(T.CHROME)
    said.write_text(good + line + "\n", encoding="utf-8")
    with pytest.raises(G.BuildError, match="HyperFrames recovered") as found:
        G._used(said)
    assert not found.value.temporary and line.strip()[:60] in str(found.value)


def frame_hashes(video: Path) -> list[str]:
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-map", "0:v", "-f", "framemd5", "-"],
                         capture_output=True, text=True, check=True).stdout
    return [x.split(",")[-1].strip() for x in out.splitlines() if not x.startswith("#")]


def test_spans_join_frame_for_frame_without_encoding_again(tmp_path, monkeypatch):
    stand_in(monkeypatch)
    project, calls = small_project(tmp_path), []
    monkeypatch.setattr(T, "hyperframes", fake_capture({"span000": 30, "span001": 45}, calls))
    out = G.render(project, tmp_path / "out.mp4", tmp_path / "keep")
    parts = [h for n in range(2) for h in frame_hashes(tmp_path / f"keep/{n:020x}.mp4")]
    assert frame_hashes(out) == parts and len(parts) == 75
    G.render(project, out, tmp_path / "keep")
    assert calls == ["span000", "span001"]                    # the second render reused both spans
    (tmp_path / f"keep/{1:020x}.mp4").unlink()
    G.render(project, out, tmp_path / "keep")
    assert calls[2:] == ["span001"]
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_file()) == ["out.mp4"]


def test_a_capture_is_tried_again_only_once_and_never_leaves_a_part(tmp_path, monkeypatch):
    stand_in(monkeypatch)
    for fail, works in ((1, True), (2, False)):
        root = tmp_path / str(fail)
        project, calls = small_project(root), []
        monkeypatch.setattr(T, "hyperframes", fake_capture({"span000": 30, "span001": 45}, calls, fail))
        if works:
            assert G.render(project, root / "out.mp4").exists() and len(calls) == 3
            assert not list(root.rglob("*.log"))
        else:
            with pytest.raises(G.BuildError, match="could not capture span000"):
                G.render(project, root / "out.mp4")
            assert len(calls) == 2 and not list(root.rglob("*.mp4"))
            assert (project / f"video/{0:020x}.log").read_text() == "Target closed"


@pytest.mark.parametrize("fault, again", [
    ("npx was stopped after 360 s. It last said: waiting", True), ("Protocol error: Target closed", True),
    ("The browser has disconnected", True), ("reported zero duration, this is permanent", False),
    ("npx was stopped after 360 s. It last said: reported zero duration", False),
    ("picture did not load: a/x.png", False), ("RenderQualityError: timeline", False), ("no space left", False)])
def test_only_a_temporary_fault_is_tried_again(tmp_path, monkeypatch, fault, again):
    stand_in(monkeypatch)
    project, calls = small_project(tmp_path), []
    monkeypatch.setattr(T, "hyperframes", fake_capture({"span000": 30, "span001": 45}, calls, 9, fault))
    with pytest.raises(G.BuildError, match="could not capture span000"):
        G.render(project, tmp_path / "out.mp4")
    assert len(calls) == (2 if again else 1) and not list(tmp_path.rglob("*.mp4"))


def test_a_span_with_missing_frames_is_never_used(tmp_path, monkeypatch):
    stand_in(monkeypatch)
    project, calls = small_project(tmp_path), []
    monkeypatch.setattr(T, "hyperframes", fake_capture({"span000": 30, "span001": 44}, calls))
    with pytest.raises(G.BuildError, match="44 frames"):
        G.render(project, tmp_path / "out.mp4")
    assert not (tmp_path / "out.mp4").exists()


def test_faults_from_elsewhere_come_through_unchanged(tmp_path, monkeypatch):
    class Outside(Exception):
        pass

    def stop(*a, **k):
        raise Outside

    monkeypatch.setattr(T, "hyperframes", stop)
    stand_in(monkeypatch)
    with pytest.raises(Outside):
        G.render(small_project(tmp_path), tmp_path / "out.mp4")


def test_a_tool_gets_its_input_and_a_failure_says_why():
    echo = [sys.executable, "-I", "-c", "import sys; print(sys.stdin.read().upper())"]
    assert T.run(echo, 30, feed="sample").strip() == "SAMPLE"
    with pytest.raises(G.BuildError, match="(?s)failed: .*broken"):
        T.run([sys.executable, "-I", "-c", "import sys; sys.exit('broken')"], 30)


class MadeUpWindows:
    """Windows calls in memory: it can't start, open or stop anything. `fail` is the step that goes wrong, `waits`
    answers each wait for the tool, and `active` is how many processes the job has each time it is asked. `ends` is used
    only for checks of the tool's handle that don't wait, and its last answer stays. An error as an answer is raised.
    Checks and waits only go on for 20 s, so a mistake can't leave a test waiting for ever."""

    def __init__(self, fail="", waits=(True,), active=(0,), can_end=True, resumed=1, ends=(True,)):
        self.fail, self.waits, self.active, self.calls = fail, list(waits), list(active), []
        self.can_end, self.resumed, self.ends, self.asked = can_end, resumed, list(ends), []
        self.until = time.monotonic() + 20

    def _say(self, name, *a):
        self.calls.append((name, *a))
        return self.fail != name

    def new_job(self):
        return 100 if self._say("new_job") else 0

    def limit(self, job):
        return self._say("limit", job)

    def start(self, args, cwd, env, files):
        if not self._say("start"):
            raise OSError("made up")
        return 200, 300

    def put_in(self, job, process):
        return self._say("put_in", job, process)

    def resume(self, thread):
        """The real check, on a made-up answer from ResumeThread."""
        self._say("resume", thread)
        return job_py.Windows.resume(SimpleNamespace(k=SimpleNamespace(ResumeThread=lambda t: self.resumed)), thread)

    def end_suspended(self, process):
        self.calls.append(("end_suspended", process))
        return self.can_end

    def wait(self, process, seconds):
        assert time.monotonic() < self.until, "a made-up wait went on for too long"
        self.asked.append((process, seconds))
        got = self.waits.pop(0) if seconds else self.ends.pop(0) if len(self.ends) > 1 else self.ends[0]
        if isinstance(got, Exception):
            raise got
        return got

    def code(self, process):
        return 5

    def counts(self, job):
        assert time.monotonic() < self.until, "made-up counts went on for too long"
        if not self._say("counts", job):
            raise job_py.NotEnded("made up: it cannot be read")
        return (self.active.pop(0) if len(self.active) > 1 else self.active[0]), 9

    def stop(self, job):
        return self._say("stop", job)

    def close(self, handle):
        self.calls.append(("close", handle))

    def names(self):
        return [c[0] for c in self.calls]


@pytest.mark.parametrize("fail, calls", [
    ("new_job", ["new_job"]), ("limit", ["new_job", "limit", "close"]),
    ("start", ["new_job", "limit", "start", "close"]),
    ("put_in", ["new_job", "limit", "start", "put_in", "end_suspended", "close", "close", "close"])])
def test_a_tool_never_runs_if_any_step_before_it_is_resumed_fails(fail, calls):
    """It is only resumed once it is in the job. If that can't be done, only that suspended process is ended, through
    the handle it was started with."""
    w = MadeUpWindows(fail)
    with pytest.raises(job_py.JobError) as found:
        job_py.run(["tool"], 5, windows=w)
    assert type(found.value) is job_py.JobError               # nothing is left, so this is the ordinary error
    assert w.names() == calls and "stop" not in w.names()
    assert ("end_suspended" not in calls) or ("end_suspended", 200) in w.calls


def test_a_suspended_tool_that_windows_cannot_end_is_reported():
    """Its handles stay open, and nothing else is tried."""
    w = MadeUpWindows("put_in", can_end=False)
    with pytest.raises(job_py.NotEnded, match="never ran, but Windows could not end it"):
        job_py.run(["tool"], 5, windows=w)
    assert w.names() == ["new_job", "limit", "start", "put_in", "end_suspended"] and w.calls[-1][1] == 200


@pytest.mark.parametrize("resumed", [0, 2, 0xFFFFFFFF])
def test_a_tool_that_may_have_run_is_only_stopped_through_its_job(monkeypatch, resumed):
    """Anything but exactly 1 from ResumeThread. It is in the job, so the whole job is stopped until it is empty, and
    nobody says that it never ran."""
    monkeypatch.setattr(job_py, "STOP", 0.0)
    w = MadeUpWindows(resumed=resumed)
    with pytest.raises(job_py.JobError, match="so its job was stopped") as found:
        job_py.run(["tool"], 5, windows=w)
    assert type(found.value) is job_py.JobError and "never ran" not in str(found.value)
    assert w.calls[2:] == [("start",), ("put_in", 100, 200), ("resume", 300), ("stop", 100), ("counts", 100),
                           ("close", 300), ("close", 200), ("close", 100)]


@pytest.mark.parametrize("resumed", [0, 2, 0xFFFFFFFF])
@pytest.mark.parametrize("fail, active, says", [
    ("stop", 0, "could not stop the job"), ("", 1, "has not confirmed"), ("counts", 0, "cannot be read")])
def test_a_tool_that_may_have_run_and_cannot_be_shown_to_have_ended_keeps_every_handle(monkeypatch, resumed, fail,
                                                                                       active, says):
    monkeypatch.setattr(job_py, "STOP", 0.0)
    w = MadeUpWindows(fail, active=[active], resumed=resumed)
    with pytest.raises(job_py.NotEnded, match=says) as found:
        job_py.run(["tool"], 5, windows=w)
    assert "never ran" not in str(found.value) and w.names().count("stop") == 1
    assert "end_suspended" not in w.names() and "close" not in w.names()


def made_up_calls(**calls) -> job_py.Windows:
    """The real methods of job_py.Windows on made-up Windows functions. Anything that isn't given can't be called."""
    w = object.__new__(job_py.Windows)
    w.k = w.api = SimpleNamespace(**calls)
    return w


@pytest.mark.parametrize("assigned, asked, inside, want", [
    (0, 1, 1, False), (1, 0, 1, False), (1, 1, 0, False), (1, 0, 0, False), (1, 1, 1, True)])
def test_a_tool_is_resumed_only_if_windows_assigned_it_and_says_it_is_in_this_job(assigned, asked, inside, want):
    def is_in(process, job, answer):
        seen.append((process, job))
        answer._obj.value = inside
        return asked

    def assign(job, process):
        seen.append((job, process))
        return assigned

    seen: list[tuple] = []
    real = made_up_calls(AssignProcessToJobObject=assign, IsProcessInJob=is_in)
    assert real.put_in(100, 200) == want and seen == [(100, 200), (200, 100)][:1 + assigned]
    w = MadeUpWindows()
    w.put_in = lambda job, process: w.calls.append(("put_in",)) or real.put_in(job, process)
    if want:
        assert job_py.run(["tool"], 5, windows=w) == 5 and "resume" in w.names()
        return
    with pytest.raises(job_py.JobError, match="so it never ran"):
        job_py.run(["tool"], 5, windows=w)
    assert "resume" not in w.names() and w.names().count("end_suspended") == 1 and "stop" not in w.names()


def test_a_suspended_tool_has_ended_only_if_windows_ends_it_and_then_says_so():
    """Through the one handle that `start` gave. Every other answer, and an error, confirms nothing."""
    def wait(process, milliseconds):
        seen.append(("wait", process))
        if isinstance(answer, Exception):
            raise answer
        return answer

    for ended, answer, want in ((1, 0, True), (0, 0, False), (1, 258, False), (1, OSError("made up"), False)):
        seen: list[tuple] = []
        w = made_up_calls(TerminateProcess=lambda process, code: seen.append(("end", process)) or ended,
                          WaitForSingleObject=wait, WAIT_OBJECT_0=0)
        assert w.end_suspended(200) == want, (ended, answer)
        assert seen == [("end", 200), ("wait", 200)][:1 + ended]


def test_a_job_whose_processes_cannot_be_counted_is_not_confirmed():
    with pytest.raises(job_py.NotEnded, match="cannot say whether the job has stopped"):
        made_up_calls(QueryInformationJobObject=lambda *a: 0).counts(100)


def test_a_tool_that_ends_leaves_nothing_and_one_that_is_late_is_stopped(monkeypatch):
    for name in ("GRACE", "STOP"):
        monkeypatch.setattr(job_py, name, 0.0)
    w = MadeUpWindows()
    assert job_py.run(["tool"], 5, windows=w) == 5 and "stop" not in w.names()
    assert w.calls[-2:] == [("close", 200), ("close", 100)]
    w = MadeUpWindows(waits=[False])
    assert job_py.run(["tool"], 5, windows=w) is None
    assert w.names()[-4:] == ["stop", "counts", "close", "close"] and ("stop", 100) in w.calls
    w = MadeUpWindows(active=[1, 0])                          # the tool has ended, but something it started has not
    with pytest.raises(job_py.JobError, match="left something running"):
        job_py.run(["tool"], 5, windows=w)
    assert ("stop", 100) in w.calls and w.calls[-1] == ("close", 100)


@pytest.mark.parametrize("fail, active, says", [
    ("stop", [0], "could not stop the job"), ("", [1], "has not confirmed"), ("counts", [0], "cannot be read")])
@pytest.mark.parametrize("ended", [True, False])
def test_a_job_that_cannot_be_shown_to_have_stopped_keeps_its_handle(monkeypatch, fail, active, says, ended):
    """It is asked to stop once, and nothing else is tried, whether or not the tool itself has ended."""
    for name in ("GRACE", "STOP"):
        monkeypatch.setattr(job_py, name, 0.0)
    if ended and fail == "stop":
        active = [1]
    w = MadeUpWindows(fail, waits=[ended], active=active)
    with pytest.raises(job_py.NotEnded, match=says):
        job_py.run(["tool"], 5, windows=w)
    assert ("close", 100) not in w.calls and ("close", 200) not in w.calls and w.names().count("stop") == 1


def made_up_job(**k) -> tuple[job_py.Job, MadeUpWindows]:
    """A job whose tool has started, on made-up Windows functions."""
    w = MadeUpWindows(**k)
    job = job_py.Job(w)
    job.start(["tool"])
    return job, w


def closed(w: MadeUpWindows) -> list[int]:
    """The handles that were closed. 300 is the thread's, which is closed after a good start."""
    return [c[1] for c in w.calls if c[0] == "close"]


def test_a_count_of_0_is_not_the_end_until_the_tools_own_handle_says_so():
    """Both are checked each time. This is what a real run showed: a count of 0, and a tool that had not ended yet."""
    job, w = made_up_job(ends=(False, False, True))
    assert job.empty(5)
    assert w.asked == [(200, 0)] * 3 and w.names().count("counts") == 3


def test_a_tool_whose_handle_never_says_it_ended_is_never_confirmed(monkeypatch):
    monkeypatch.setattr(job_py, "STOP", 0.1)
    job, w = made_up_job(ends=(False,))
    assert job.empty(0.1) is False
    with pytest.raises(job_py.NotEnded, match="has not confirmed"):
        job.stop()
    assert w.names().count("stop") == 1 and closed(w) == [300]


@pytest.mark.parametrize("waits, active", [([True], [0]), ([False], [0]), ([True], [1, 0])])
def test_however_a_tool_ends_its_own_handle_has_to_say_so(monkeypatch, waits, active):
    """It ends by itself, or it is late, or it leaves something running that then ends."""
    for name in ("GRACE", "STOP"):
        monkeypatch.setattr(job_py, name, 0.0)
    w = MadeUpWindows(waits=waits, active=active, ends=(False,))
    with pytest.raises(job_py.NotEnded, match="has not confirmed"):
        job_py.run(["tool"], 5, windows=w)
    assert w.names().count("stop") == 1 and closed(w) == [300]


def test_a_wait_that_fails_says_so_and_never_looks_temporary():
    """Windows' own text could look like a fault that a second try may clear."""
    job, w = made_up_job(waits=[OSError("made up: it was stopped after a crash")])
    with pytest.raises(job_py.NotEnded, match="^Windows cannot say whether the tool has ended$") as found:
        job.wait(5)
    assert not T.BuildError(str(found.value)).temporary and closed(w) == [300]


@pytest.mark.parametrize("active", [0, 1])
def test_a_handle_that_cannot_be_checked_is_never_an_end(active):
    job, w = made_up_job(active=[active], ends=(OSError("made up"),))
    for check in (lambda: job.empty(0.1), job.stop):
        with pytest.raises(job_py.NotEnded, match="cannot say whether the tool has ended"):
            check()
    assert w.names().count("stop") == 1 and closed(w) == [300]


@pytest.mark.parametrize("waits", [[OSError("made up")], [True], [False]])
def test_a_run_whose_tool_cannot_be_checked_is_stopped_once_and_keeps_its_handles(monkeypatch, waits):
    """While it runs, after it ends by itself, and after it is late."""
    for name in ("GRACE", "STOP"):
        monkeypatch.setattr(job_py, name, 0.0)
    w = MadeUpWindows(waits=waits, ends=(OSError("made up"),))
    with pytest.raises(job_py.NotEnded, match="cannot say whether the tool has ended"):
        job_py.run(["tool"], 5, windows=w)
    assert w.names().count("stop") == 1 and closed(w) == [300]


def test_a_count_that_stays_above_0_is_never_the_end_even_after_the_tool_ends(monkeypatch):
    """This was already so. It is not proof of the check of the tool's own handle."""
    monkeypatch.setattr(job_py, "STOP", 0.1)
    job, w = made_up_job(active=[1], ends=(True,))
    assert job.empty(0.1) is False
    with pytest.raises(job_py.NotEnded, match="has not confirmed"):
        job.stop()
    assert w.names().count("stop") == 1 and closed(w) == [300]


@pytest.mark.parametrize("resumed", [0, 2, 0xFFFFFFFF])
@pytest.mark.parametrize("ends, says", [
    ((False,), "has not confirmed"), ((OSError("made up"),), "cannot say whether the tool has ended")])
def test_a_failed_resume_needs_the_tools_own_handle_too(monkeypatch, resumed, ends, says):
    """The count is 0, but the tool may have run and has not been shown to have ended, so every handle stays open."""
    monkeypatch.setattr(job_py, "STOP", 0.0)
    w = MadeUpWindows(resumed=resumed, ends=ends)
    with pytest.raises(job_py.NotEnded, match=says):
        job_py.run(["tool"], 5, windows=w)
    assert w.names().count("stop") == 1 and closed(w) == [] and "end_suspended" not in w.names()


def test_a_job_with_no_started_tool_never_counts_as_ended(monkeypatch):
    """There is no handle to check, so Windows isn't asked about one."""
    monkeypatch.setattr(job_py, "STOP", 0.0)
    w = MadeUpWindows()
    job = job_py.Job(w)
    assert job.empty(0) is False
    with pytest.raises(job_py.NotEnded, match="has not confirmed"):
        job.stop()
    assert w.asked == [] and closed(w) == []


@pytest.mark.parametrize("waits, want", [([True], 5), ([False], None)])
def test_a_thread_handle_that_will_not_close_never_stops_the_tool_being_watched(waits, want):
    """The tool is already running by then. It ends by itself, or it is late and is stopped once."""
    class StuckThread(MadeUpWindows):
        def close(self, handle):
            super().close(handle)
            if handle == 300:
                raise OSError("made up: it won't close")

    w = StuckThread(waits=waits)
    assert job_py.run(["tool"], 5, windows=w) == want
    assert w.asked[0] == (200, 5) and w.names().count("stop") == (want is None) and closed(w) == [300, 200, 100]


@pytest.mark.parametrize("error, first", [
    (job_py.NotEnded("made up"), G.BuildError), (OSError("made up"), OSError), (MemoryError("made up"), MemoryError)])
def test_no_other_tool_starts_after_one_that_may_not_have_ended(monkeypatch, tmp_path, error, first):
    """Not even for a caller that catches the error and tries again. No refusal looks like one to try again, and the
    first tool's log is kept."""
    def run(args, limit, cwd, env, files):
        ran.append(args)
        files[1].write(b"what it said")
        raise error

    ran, caught = [], []
    monkeypatch.setattr(T, "UNSURE", threading.Event())
    monkeypatch.setattr(job_py, "run", run)
    for _ in range(3):
        try:
            T.run(["tool"], 5, log_to=tmp_path / "tool.log")
        except (G.BuildError, OSError, MemoryError) as e:
            caught.append(e)
    assert len(ran) == 1 and [type(e) for e in caught] == [first, G.BuildError, G.BuildError]
    assert all("an earlier tool may still be running" in str(e) for e in caught[1:]) and T.UNSURE.is_set()
    assert not any(e.temporary for e in caught if isinstance(e, G.BuildError))
    assert (tmp_path / "tool.log").read_bytes() == b"what it said"


def test_another_tool_may_start_after_one_whose_end_is_known(monkeypatch):
    """A normal end, a failure, one that was late and was stopped, and an ordinary JobError."""
    def run(*a):
        got = answers.pop(0)
        if isinstance(got, Exception):
            raise got
        return got

    answers = [0, 5, None, job_py.JobError("made up: it never ran"), 0]
    monkeypatch.setattr(T, "UNSURE", threading.Event())
    monkeypatch.setattr(job_py, "run", run)
    assert T.run(["tool"], 5) == ""
    for says in ("tool failed", "tool was stopped after 5 s", "it never ran"):
        with pytest.raises(G.BuildError, match=says):
            T.run(["tool"], 5)
    assert T.run(["tool"], 5) == "" and answers == [] and not T.UNSURE.is_set()


def test_only_an_error_that_shows_the_end_lets_another_tool_start(monkeypatch):
    """Every ordinary JobError that job.py can raise once it has Windows. Only Python's own code says that a failed
    CreateProcess started nothing, and that code hasn't been checked. So that one doesn't count."""
    for name in ("GRACE", "STOP"):
        monkeypatch.setattr(job_py, name, 0.0)
    real = job_py.run
    for w, known in ((MadeUpWindows("new_job"), True), (MadeUpWindows("limit"), True), (MadeUpWindows("start"), False),
                     (MadeUpWindows("put_in"), True), (MadeUpWindows(resumed=0), True),
                     (MadeUpWindows(active=[1, 0]), True)):
        monkeypatch.setattr(T, "UNSURE", threading.Event())
        monkeypatch.setattr(job_py, "run", lambda *a, w=w: real(*a, windows=w))
        with pytest.raises(G.BuildError):
            T.run(["tool"], 5)
        assert T.UNSURE.is_set() != known, w.calls


def test_only_the_job_can_stop_a_process():
    code = {p.name: p.read_text(encoding="utf-8") for p in (ROOT / "src/tfs/media/mixed").glob("*.py")}
    # The Linux job can stop only its own newly created group. Keep all other process stops forbidden.
    group = "os.killpg(process.pid, signal.SIGKILL)"
    assert code["job.py"].count(group) == 1 and "start_new_session=True" in code["job.py"]
    code["job.py"] = code["job.py"].replace(group, "")
    for word in ("taskkill", "psutil", "os.kill", ".kill(", ".terminate(", "killpg", "Stop-Process", "OpenProcess",
                 "Toolhelp", "pidfd", "shell=True"):
        assert [n for n, text in code.items() if word in text] == [], word
    assert [n for n, text in code.items() if "k.Terminate" in text] == ["job.py"]
    text = code["job.py"]
    for call in ("self.k.TerminateJobObject(job, 1)", "self.k.TerminateProcess(process, 1)"):
        assert text.count(call) == 1, call
    assert "BREAKAWAY" not in text and text.count("flags=KILL_ON_CLOSE") == 1 and "CreateJobObjectW(None, None)" in text


# ---- real jobs. Each test starts only its own short Python processes. They write only in its folder, connect to
# nothing, and end by themselves within a few seconds. Nothing here can stop a process that the test did not start.
SECONDS = 6.0
NEST = """
import importlib.util, os, pathlib, sys
spec = importlib.util.spec_from_file_location("job", sys.argv[1])
job = importlib.util.module_from_spec(spec)
spec.loader.exec_module(job)
folder, code = pathlib.Path(sys.argv[2]), sys.argv[3]
with open(os.devnull, "r+b") as nothing:
    job.run([sys.executable, "-I", "-S", "-c", code, str(folder), "1", code], 20, folder, None, (nothing,) * 3)
(folder / "finished0").write_text("x")
"""
TREE = """
import pathlib, subprocess, sys, time
folder, level, code = pathlib.Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
(folder / f"started{level}").write_text("x")
if level < 3:
    subprocess.Popen([sys.executable, "-I", "-S", "-c", code, str(folder), str(level + 1), code])
time.sleep(0 if level == 1 and (folder / "leave").exists() else %f)
(folder / f"finished{level}").write_text("x")
""" % SECONDS
windows_only = pytest.mark.skipif(os.name != "nt", reason="job.py works only on Windows so far")


@windows_only
@pytest.mark.parametrize("name, version", [
    ("cpython", (3, 13, 0)), ("cpython", (3, 13, 2)), ("cpython", (3, 12, 1)), ("cpython", (3, 14, 1)),
    ("cpython", (4, 13, 1)), ("another", (3, 13, 1))])
def test_another_python_starts_nothing_and_makes_no_job(monkeypatch, name, version):
    """These versions are made up, and no real Windows function may even be looked up."""
    monkeypatch.setattr(job_py, "sys", SimpleNamespace(implementation=SimpleNamespace(name=name),
                                                       version_info=(*version, "final", 0)))
    monkeypatch.setattr(job_py.ctypes, "WinDLL", lambda *a, **k: pytest.fail("Windows was used"))
    for make in (job_py.Windows, job_py.Job, lambda: job_py.run(["tool"], 5)):
        with pytest.raises(job_py.JobError, match="only be started by CPython 3.13.1, so nothing was started"):
            make()


@windows_only
@pytest.mark.parametrize("stuck", [(), (12,), (11, 12, 13)])
def test_a_copied_handle_that_will_not_close_never_hides_what_start_did(stuck):
    """After a good start, the new process's handles always come back. After a failed one, its own error does. Either
    way, every copied handle is tried."""
    def close(handle):
        closed.append(handle)
        if handle in stuck:
            raise OSError("made up: it won't close")

    def create(*a):
        asked.append(a)
        if isinstance(answer, Exception):
            raise answer
        return answer

    files = [SimpleNamespace(fileno=lambda n=n: n) for n in (1, 2, 3)]
    for answer in ((200, 300, 4, 5), OSError("made up: no such tool")):
        closed, asked = [], []
        w = made_up_calls(GetCurrentProcess=lambda: -1, CloseHandle=close, CreateProcess=create,
                          DUPLICATE_SAME_ACCESS=2, DuplicateHandle=lambda me, handle, *a: handle)
        w.msvcrt = SimpleNamespace(get_osfhandle=lambda n: n + 10)
        if isinstance(answer, Exception):
            with pytest.raises(OSError, match="no such tool") as found:
                w.start(["tool", "a b"], None, None, files)
            assert found.value is answer
        else:
            assert w.start(["tool", "a b"], None, None, files) == (200, 300)
        assert closed == [11, 12, 13] and len(asked) == 1
        assert asked[0][:8] == (None, 'tool "a b"', None, None, True, 0x4, None, None)         # it starts suspended
        assert asked[0][8].lpAttributeList == {"handle_list": [11, 12, 13]}


def plain_python() -> str:
    """The real Python program. The one in a virtual environment starts a second process of its own."""
    return str(Path(sys.base_prefix) / "python.exe")


def tree(folder: Path) -> list[str]:
    return [plain_python(), "-I", "-S", "-c", TREE, str(folder), "1", TREE]


def wait_for(path: Path) -> None:
    until = time.monotonic() + 5
    while not path.exists():
        assert time.monotonic() < until, f"{path.name} never appeared"
        time.sleep(0.05)


def none_finished(folder: Path) -> None:
    """Waits until every process in the tree would have finished by itself, and checks that none did."""
    time.sleep(SECONDS + 2)
    assert sorted(p.name for p in folder.glob("finished*")) == []


@windows_only
def test_a_job_holds_a_tool_its_child_and_its_grandchild_and_stops_only_them(tmp_path):
    folder, beside = tmp_path / "in", tmp_path / "beside"
    folder.mkdir()
    beside.mkdir()
    outside = subprocess.Popen([plain_python(), "-I", "-S", "-c", "import pathlib, sys, time; time.sleep(5); "
                                "pathlib.Path(sys.argv[1]).write_text('x')", str(beside / "finished")])
    with open(os.devnull, "r+b") as nothing:
        job = job_py.Job()
        job.start(tree(folder), tmp_path, None, (nothing, nothing, nothing))
        try:
            wait_for(folder / "started3")
            counts = job.w.counts(job.job)
        finally:
            job.stop()
    assert counts == (3, 3) and job.w.counts(job.job) == (0, 3) and job.w.peak(job.job) > 1_000_000
    assert job.wait(0) and job.code() == 1
    job.close()
    assert outside.poll() is None                             # the one beside it was not touched
    assert outside.wait(timeout=30) == 0 and (beside / "finished").exists()
    none_finished(folder)


@windows_only
def test_a_tool_that_runs_out_of_time_is_stopped_with_everything_it_started(tmp_path):
    with open(os.devnull, "r+b") as nothing:
        assert job_py.run(tree(tmp_path), 2, tmp_path, None, (nothing, nothing, nothing)) is None
    assert sorted(p.name for p in tmp_path.glob("started*")) == ["started1", "started2", "started3"]
    none_finished(tmp_path)


@windows_only
def test_a_tool_that_ends_first_does_not_mean_its_children_have(tmp_path, monkeypatch):
    monkeypatch.setattr(job_py, "GRACE", 1.0)
    (tmp_path / "leave").write_text("x")
    with open(os.devnull, "r+b") as nothing, pytest.raises(job_py.JobError, match="left something running"):
        job_py.run(tree(tmp_path), 20, tmp_path, None, (nothing, nothing, nothing))
    time.sleep(SECONDS + 2)
    assert sorted(p.name for p in tmp_path.glob("finished*")) == ["finished1"]


@windows_only
def test_nothing_in_a_job_can_leave_it(tmp_path):
    leave = ("import pathlib, subprocess, sys\nfolder = pathlib.Path(sys.argv[1])\ntry:\n"
             "    subprocess.Popen([sys.executable, '-I', '-S', '-c', 'pass'], "
             "creationflags=subprocess.CREATE_BREAKAWAY_FROM_JOB).wait(5)\n    (folder / 'left').write_text('x')\n"
             "except PermissionError:\n    (folder / 'refused').write_text('x')\n")
    with open(os.devnull, "r+b") as nothing:
        assert job_py.run([plain_python(), "-I", "-S", "-c", leave, str(tmp_path)], 10, tmp_path, None,
                          (nothing, nothing, nothing)) == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == ["refused"]


@windows_only
def test_a_tool_in_a_nested_job_is_counted_and_stopped_by_the_outer_job(tmp_path):
    """The outer job runs a small program. That runs the tree in a job of its own, as a launched job does with a tool.
    Every process here also ends by itself within a few seconds. A tool that is still suspended isn't tried."""
    with open(os.devnull, "r+b") as nothing:
        outer = job_py.Job()
        outer.start([plain_python(), "-I", "-S", "-B", "-c", NEST, job_py.__file__, str(tmp_path), TREE], tmp_path,
                    None, (nothing, nothing, nothing))
        try:
            wait_for(tmp_path / "started3")
            counts = outer.w.counts(outer.job)
        finally:
            outer.stop()
    assert counts == (4, 4) and outer.w.counts(outer.job) == (0, 4)          # the small program and the tree of three
    outer.close()
    none_finished(tmp_path)


@windows_only
def test_a_tool_that_windows_refuses_to_put_in_the_job_never_runs(tmp_path):
    """A real refusal: Windows is given no job. The tool is still suspended, so it can't have written its file."""
    class NoJob(job_py.Windows):
        def put_in(self, job, process):
            return super().put_in(0, process)

    with open(os.devnull, "r+b") as nothing, pytest.raises(job_py.JobError, match="so it never ran$"):
        job_py.run(tree(tmp_path), 10, tmp_path, None, (nothing, nothing, nothing), NoJob())
    time.sleep(1)
    assert list(tmp_path.iterdir()) == []


@windows_only
def test_a_job_ends_when_the_program_that_made_it_crashes(tmp_path):
    crash = ("import importlib.util, os, pathlib, sys, time\n"
             "spec = importlib.util.spec_from_file_location('job', sys.argv[1])\n"
             "job = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(job)\n"
             "folder = pathlib.Path(sys.argv[2])\nnothing = open(os.devnull, 'r+b')\nmade = job.Job()\n"
             "made.start([sys.executable, '-I', '-S', '-c', sys.argv[3], str(folder), '1', sys.argv[3]], folder, None, "
             "(nothing, nothing, nothing))\nuntil = time.monotonic() + 5\n"
             "while not (folder / 'started3').exists() and time.monotonic() < until:\n    time.sleep(0.05)\n"
             "os._exit(3)\n")
    done = subprocess.run([plain_python(), "-I", "-S", "-B", "-c", crash, job_py.__file__, str(tmp_path), TREE],
                          timeout=30)
    assert done.returncode == 3 and (tmp_path / "started3").exists()
    none_finished(tmp_path)


def test_a_stuck_tool_is_stopped_with_everything_it_started(tmp_path):
    """Ends only the two processes it starts itself. The child would write its file after 6 s if it were left."""
    mark = tmp_path / "child-was-left-running"
    child = f"import time, pathlib; time.sleep(6); pathlib.Path({str(mark)!r}).write_text('x')"
    parent = (f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-I', '-c', {child!r}]); "
              "print('waiting for the browser', flush=True); time.sleep(60)")
    began = time.monotonic()
    log = tmp_path / "tool.log"
    with pytest.raises(G.BuildError, match="(?s)was stopped after 2 s.*waiting for the browser"):
        T.run([sys.executable, "-I", "-c", parent], 2, log_to=log)
    assert "waiting for the browser" in log.read_text()       # what it said is kept
    assert time.monotonic() - began < 40
    time.sleep(7)
    assert not mark.exists()


# ---------------------------------------------------------------- old spans
def test_only_this_films_old_spans_are_deleted_and_only_by_its_own_list(tmp_path):
    key = lambda n: f"{n:020x}"  # noqa: E731
    for n in range(6):
        (tmp_path / f"{key(n)}.mp4").write_bytes(b"x" * (n + 1))
    (tmp_path / "keep-me.mp4").write_bytes(b"mine")
    (tmp_path / "tfs-other.spans.json").write_text(json.dumps([key(1), key(4)]))
    assert G._tidy(tmp_path, "tfs-a", [key(0), key(1), key(2)]) == (0, 0)             # nothing of its own was old yet
    assert G._tidy(tmp_path, "tfs-a", [key(0), key(3)]) == (1, 3)                     # 2 goes; 1 is also the other's
    left = {p.name for p in tmp_path.glob("*.mp4")}
    assert left == {"keep-me.mp4", *(f"{key(n)}.mp4" for n in (0, 1, 3, 4, 5))}
    for broken in ("{", '"x"', '["../../elsewhere"]', "[3]"):
        (tmp_path / "tfs-other.spans.json").write_text(broken)
        assert G._tidy(tmp_path, "tfs-a", [key(5)]) == (0, 0)          # if one list is unreadable, nothing
        assert {p.name for p in tmp_path.glob("*.mp4")} == left


def test_old_spans_stay_when_the_new_film_fails_its_checks(tmp_path, monkeypatch):
    project, calls = small_project(tmp_path), []
    monkeypatch.setattr(T, "hyperframes", fake_capture({"span000": 30, "span001": 45}, calls))
    stand_in(monkeypatch)
    keep = tmp_path / "keep"
    G.render(project, tmp_path / "out.mp4", keep)
    (keep / f"{'f' * 20}.mp4").write_bytes(b"an old span")
    notes = keep / "tfs-test.spans.json"
    notes.write_text(json.dumps([*json.loads(notes.read_text()), "f" * 20]))

    def fails(video, size):
        raise G.BuildError("flashes too often")

    with monkeypatch.context() as m:
        m.setattr(flash, "check", fails)
        with pytest.raises(G.BuildError, match="flashes too often"):
            G.render(project, tmp_path / "new.mp4", keep)
    assert (keep / f"{'f' * 20}.mp4").exists() and not (tmp_path / "new.mp4").exists()
    G.render(project, tmp_path / "new.mp4", keep)
    assert not (keep / f"{'f' * 20}.mp4").exists() and (tmp_path / "new.mp4").exists()


# ---------------------------------------------------------------- one HyperFrames and one browser


# a stand-in HyperFrames: writes down that it ran, and with what
STAND_IN = """import { writeFileSync } from "node:fs";
writeFileSync(process.env.TEMP_PROOF || new URL("./ran.json", import.meta.url), JSON.stringify(
  { args: process.argv.slice(2), env: process.env, options: process.execArgv, cwd: process.cwd() }));
"""


@pytest.fixture()
def pinned(tmp_path, monkeypatch):
    """A stand-in engine and browser in the right places. `ran()` is what the stand-in HyperFrames was given."""
    package = tmp_path / "engine/node_modules/hyperframes"
    (package / "bin").mkdir(parents=True)
    (package / "bin/hyperframes.mjs").write_text(STAND_IN, encoding="utf-8")
    (package / "package.json").write_text(json.dumps({"version": T.HYPERFRAMES, "type": "module", "bin": {
        "hyperframes": "./bin/hyperframes.mjs"}}), encoding="utf-8")
    (tmp_path / "engine/package-lock.json").write_text(json.dumps({"packages": {"node_modules/hyperframes": {
        "version": T.HYPERFRAMES}}}), encoding="utf-8")
    monkeypatch.setattr(atlas, "ENGINE", tmp_path / "engine")
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: home)
    folder, inside = T._browser_folder()
    browser = folder / inside
    browser.parent.mkdir(parents=True)
    browser.write_bytes(b"a stand-in browser")
    browser.chmod(0o755)
    real = T.run
    asked = []

    def run(args, *a, **k):
        if Path(args[0]) == browser:
            asked.append(args)
            return f"Google Chrome for Testing {T.CHROME}\n"
        return real(args, *a, **k)

    monkeypatch.setattr(T, "run", run)
    T._identity.cache_clear()
    work = tmp_path / "work"
    work.mkdir()

    class Pinned:
        pass

    p = Pinned()
    p.package, p.engine, p.browser, p.asked, p.work = package, tmp_path / "engine", browser, asked, work
    (work / "a").mkdir()
    for name in ("index.html", "a/one.png"):
        (work / name).write_bytes(name.encode())
    p.files = {name: T.sha(name.encode()) for name in ("index.html", "a/one.png")}
    p.ran = lambda: json.loads((package / "bin/ran.json").read_text()) if (package / "bin/ran.json").exists() else None
    yield p
    T._identity.cache_clear()


def test_a_render_gets_only_the_settings_it_needs(pinned, monkeypatch):
    for name in ("HYPERFRAMES_BROWSER_PATH", "PRODUCER_HEADLESS_SHELL_PATH", "PRODUCER_BROWSER_GPU_MODE", "GH_TOKEN",
                 "PUPPETEER_EXECUTABLE_PATH", "NODE_OPTIONS", "NODE_PATH", "npm_config_registry", "SOME_SECRET"):
        monkeypatch.setenv(name, "planted")
    for name in T.OFF:
        monkeypatch.setenv(name, "0")                     # the caller cannot turn them back on
    assert T.hyperframes(["render", "--fps", "60"], pinned.work, pinned.files, 30) == []
    got = pinned.ran()
    assert got["args"] == ["render", "--fps", "60"] and got["options"] == []
    assert "tfs-capture-" in got["cwd"] and not Path(got["cwd"]).exists()     # a new folder, and gone afterwards
    assert {k: got["env"].get(k) for k in T.OFF} == {k: "1" for k in T.OFF} and len(T.OFF) == 3
    # Node or Windows may add names of their own, but nothing of the caller's outside the list may arrive
    assert "planted" not in json.dumps(got["env"]) and {k.upper() for k in T.settings()} <= T.KEEP | set(T.OFF)


def wrong_version(p, where):
    path = p.engine / "package-lock.json" if where == "lock" else p.package / "package.json"
    path.write_text(path.read_text().replace(T.HYPERFRAMES, "0.9.107"))


@pytest.mark.parametrize("fault, says", [
    (lambda p: wrong_version(p, "lock"), "must be exactly"),
    (lambda p: wrong_version(p, "package"), "must be exactly"),
    (lambda p: (p.package / "package.json").unlink(), "missing or broken"),
    (lambda p: (p.engine / "package-lock.json").unlink(), "missing or broken"),
    (lambda p: (p.package / "package.json").write_text("{"), "missing or broken"),
    (lambda p: (p.package / "bin/hyperframes.mjs").unlink(), "no command-line file"),
    (lambda p: (p.package / "package.json").write_text(json.dumps({"version": T.HYPERFRAMES, "bin": {
        "hyperframes": "../../../elsewhere.mjs"}})) and (p.engine / "elsewhere.mjs").write_text(STAND_IN),
     "no command-line file"),
    (lambda p: p.browser.unlink(), "not installed here"),
    (lambda p: p.browser.write_bytes(b""), "not installed here"),
    (lambda p: p.browser.unlink() or p.browser.mkdir(), "not installed here"),
    (lambda p: p.files.update({"index.html": "0" * 64}), "not the ones that were built: index.html"),
    (lambda p: (p.work / "a/one.png").write_bytes(b"changed"), "not the ones that were built: a/one.png"),
    (lambda p: (p.work / "a/one.png").unlink(), "a/one.png is missing"),
    (lambda p: p.files.update({"../outside.txt": "0" * 64}), "../outside.txt is missing, or is not"),
    (lambda p: p.files.update({".env": T.sha(b"x")}) or (p.work / ".env").write_bytes(b"x"), "hidden file"),
])
def test_nothing_starts_when_the_package_the_browser_or_the_folder_is_wrong(pinned, fault, says):
    fault(pinned)
    with pytest.raises(T.BuildError, match=re.escape(says)):
        T.hyperframes(["render"], pinned.work, pinned.files, 30)
    assert pinned.ran() is None


def test_another_installed_browser_is_never_used_instead(pinned, monkeypatch):
    puppeteer = Path.home() / ".cache/puppeteer/chrome-headless-shell/win64-146.0.7680.153"
    newer = pinned.browser.parents[2] / "win64-153.0.1.1/chrome-headless-shell-win64"
    for folder in (puppeteer, newer):
        folder.mkdir(parents=True)
        (folder / pinned.browser.name).write_bytes(b"another browser")
    monkeypatch.setenv("HYPERFRAMES_BROWSER_PATH", str(newer / pinned.browser.name))
    assert T.chrome() == pinned.browser
    pinned.browser.unlink()
    with pytest.raises(T.BuildError, match="not installed here"):
        T.chrome()


def test_a_browser_that_says_another_version_never_renders(pinned, monkeypatch):
    for said in ("Google Chrome for Testing 146.0.7680.153", "", f"Chrome 1{T.CHROME}", f"Chrome {T.CHROME}.9"):
        T._identity.cache_clear()
        monkeypatch.setattr(T, "run", lambda args, *a, said=said, **k: said)
        with pytest.raises(T.BuildError, match="not " + re.escape(T.CHROME)):
            T.hyperframes(["render"], pinned.work, pinned.files, 30)
    assert pinned.ran() is None


def test_the_browser_is_hashed_once_a_job_and_again_if_it_changes(pinned):
    first = T.browser_record()
    assert T.browser_record() == first and len(pinned.asked) == 1
    assert pinned.asked[0][1] == "--version" and pinned.asked[0][2].startswith("--user-data-dir=")
    assert set(first) == {"hyperframes", "browser", "browser_sha256", "gpu", "system"}
    pinned.browser.write_bytes(b"a changed stand-in browser")
    changed = T.browser_record()
    assert len(pinned.asked) == 2 and changed["browser_sha256"] != first["browser_sha256"]
    T.same_browser([first, first])
    for bad in ([first, changed], [first, {**first, "gpu": "hardware"}], [first, {**first, "browser": "1"}], [],
                [first, {}]):
        with pytest.raises(T.BuildError, match="one browser"):
            T.same_browser(bad)


@pytest.mark.parametrize("args", [["browser", "path"], ["browser", "ensure"], ["upgrade"], ["snapshot"], ["init"], []])
def test_render_is_the_only_hyperframes_command(pinned, args):
    with pytest.raises(T.BuildError, match="only a HyperFrames render"):
        T.hyperframes(args, pinned.work, pinned.files, 30)
    assert pinned.ran() is None


def test_every_hyperframes_call_goes_through_the_one_function():
    """Reads the code: only tools.hyperframes may name a HyperFrames command, and nothing may use npx or a setting
    that picks a browser."""
    here = ROOT / "src/tfs/media/mixed"
    for path in sorted(here.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        words = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        assert not {w for w in words if re.fullmatch(r"npx(\.cmd)?", w)}, path.name
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
        names = {getattr(c.func, "attr", getattr(c.func, "id", "")) for c in calls}
        assert "_hyperframes" not in names, path.name     # the Atlas one uses npx and passes every setting on
        if path.name != "tools.py":
            assert "hyperframes" not in {c.args[0].value for c in calls if c.args and isinstance(
                c.args[0], ast.Constant)}, path.name
        if path.name != "job.py":
            assert "Popen" not in names, path.name
    source = (here / "tools.py").read_text(encoding="utf-8")
    runner = (here / "job.py").read_text(encoding="utf-8")
    assert source.count("str(cli())") == source.count("job.run(") == runner.count("subprocess.Popen(") == 1
    assert "env = settings()" in source and "job.run(args, limit, cwd, env," in source
    assert "subprocess.Popen(args, cwd=cwd, env=env," in runner and "start_new_session=True" in runner
    assert {"HYPERFRAMES_NO_UPDATE_CHECK", "HYPERFRAMES_NO_AUTO_INSTALL",
                                           "HYPERFRAMES_NO_TELEMETRY"} == set(T.OFF)


def installed() -> Path:
    path = atlas.ENGINE / "node_modules/hyperframes/dist/cli.js"
    if not path.exists():
        pytest.skip("HyperFrames is not installed here")
    return path


def test_the_pinned_browser_is_the_one_this_hyperframes_renders_with():
    text = installed().read_text(encoding="utf-8")
    assert re.findall(r'\n    CHROME_VERSION = "([\d.]+)";', text) == [T.CHROME]
    assert T.cli().name == "hyperframes.mjs"
    # HyperFrames still turns itself off the way tools.py says it does
    for piece in ('return process.env["HYPERFRAMES_NO_UPDATE_CHECK"] === "1";',
                  'return updateCheckDisabled() || process.env["HYPERFRAMES_NO_AUTO_INSTALL"] === "1";',
                  "if (!force && updateCheckDisabled()) return fallbackResult(config.latestVersion);",
                  "if (isAutoInstallDisabled()) return false;",
                  "ensureBrowser2({ preferManagedChrome: true, signal })"):
        assert piece in text, piece


@pytest.mark.parametrize("name", [".env", ".hidden/file.txt", "extra.txt", "a/extra.png"])
def test_a_capture_folder_holds_exactly_what_was_built(pinned, name):
    T.check_folder(pinned.work, pinned.files)
    path = pinned.work / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"not part of the build")
    with pytest.raises(T.BuildError, match="hidden file" if name.startswith(".") else "exactly what was built"):
        T.check_folder(pinned.work, pinned.files)


def test_a_file_that_is_not_part_of_the_build_never_reaches_hyperframes(pinned):
    """A .env beside the built files is left behind: the folder HyperFrames starts in holds only checked copies."""
    (pinned.work / ".env").write_text("HYPERFRAMES_BROWSER_PATH=planted")
    seen = pinned.package / "bin/seen.json"
    (pinned.package / "bin/hyperframes.mjs").write_text(
        f"""import {{ readdirSync, writeFileSync }} from "node:fs";
writeFileSync({json.dumps(str(seen))}, JSON.stringify(readdirSync(".", {{ recursive: true }})));
writeFileSync("added.txt", "x");
""", encoding="utf-8")
    assert T.hyperframes(["render"], pinned.work, pinned.files, 30) == ["added.txt"]
    assert sorted(x.replace("\\", "/") for x in json.loads(seen.read_text())) == ["a", "a/one.png", "index.html"]


@pytest.mark.parametrize("does", ['writeFileSync("index.html", "changed")', 'unlinkSync("a/one.png")'])
def test_a_render_that_changes_what_it_was_given_fails(pinned, does):
    (pinned.package / "bin/hyperframes.mjs").write_text(
        f'import {{ unlinkSync, writeFileSync }} from "node:fs";\n{does};\n', encoding="utf-8")
    with pytest.raises(T.BuildError, match="changed or removed files it was only meant to read"):
        T.hyperframes(["render"], pinned.work, pinned.files, 30)


@pytest.mark.parametrize("said, ok", [
    ("[BrowserManager] Browser launched (HeadlessChrome/VERSION, screenshot, gl=x, headlessShell=true)", 1),
    ("[BrowserManager] Browser launched (HeadlessChrome/146.0.7680.153, screenshot, gl=x, headlessShell=true)", 0),
    ("[BrowserManager] Browser launched (HeadlessChrome/VERSION, screenshot, gl=x, headlessShell=false)", 0),
    ("nothing about a browser", 0), ("", 0)])
def test_a_capture_must_say_which_browser_it_used(tmp_path, said, ok):
    log_file = tmp_path / "x.log"
    log_file.write_text(said.replace("VERSION", T.CHROME), encoding="utf-8")
    if ok:
        assert G._used(log_file)["launched"].endswith(T.CHROME)
    else:
        with pytest.raises(G.BuildError, match="did not say it used its own browser"):
            G._used(log_file)


# ---------------------------------------------------------------- sound cues and the review list
def test_reveals_get_sounds_on_their_landings():
    plan, script, words, starts, total, cards = demo(ALL, True)
    cues, listed = G.shots(plan, script, words, starts, total)
    made, track, reveals = sfx_v2.build_cues(cues, total)
    times = {name: [t for t, n, _ in made if n == name] for _, name, _ in made}
    assert {"paper swish", "card slap", "ui tick", "bar ticks", "stamp hit", "tab pop"} <= set(times)
    pages, _ = P.timeline(plan, script, words, starts, total, (), True)
    compare = next(p for p in pages if p.kind == "compare")
    for key in ("item0", "item1"):
        assert min(abs(t - compare.cues[key]) for t in times["card slap"]) <= 0.11
    assert abs(track).max() > 0 and reveals == []
    assert isinstance(listed, ShotList) and [s.scene_id for s in listed.shots] == [s.id for s in script.scenes]
    assert all(s.card_title.startswith("in the middle of the scene") and len(s.card_title) <= 330 for s in listed.shots)


def test_a_zero_is_the_reveal_and_falls_on_its_landing():
    plan, script, words, starts, total, cards = demo(ALL, True)
    page(plan, "number").big = "0"
    cues, _ = G.shots(plan, script, words, starts, total)
    pages, _ = P.timeline(plan, script, words, starts, total, (), True)
    _, _, reveals = sfx_v2.build_cues(cues, total)
    assert reveals == [pytest.approx(next(p for p in pages if p.kind == "number").cues["big"], abs=0.1)]


def test_chapter_cards_reach_the_sound_mix_at_their_own_time():
    plan, script, words, starts, total, cards = demo(LONG, False)
    cues, listed = G.shots(plan, script, words, starts, total, cards)
    assert sfx_v2.chapter_starts(cues) == [pytest.approx(cards[0]["t0"], abs=1 / G.FPS)]
    made, _, _ = sfx_v2.build_cues(cues, total)
    assert any(n == "card slap (heavy)" and abs(t - cards[0]["t0"]) < 0.1 for t, n, _ in made)
    assert len(listed.shots) == len(script.scenes)
    assert "chapter card" in listed.shots[1].card_title        # the pause before scene 3 counts as scene 2's time


def test_every_cue_uses_a_kind_the_mix_knows():
    known = {"title", "split", "dates", "checklist", "barchart", "map"}
    for names, vertical in ((ALL, True), (LONG, False)):
        plan, script, words, starts, total, cards = demo(names, vertical)
        cues, _ = G.shots(plan, script, words, starts, total, cards)
        assert {c["k"] for c in cues} <= known
        assert all(c["t0"] < c["t1"] and all(c["t0"] <= i["at"] < c["t1"] for i in c.get("items", [])) for c in cues)


# ---------------------------------------------------------------- thumbnail art
def thumb(tmp_path, monkeypatch, **more) -> tuple[str, dict]:
    def shot(project, times, out_dir):
        out_dir.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", WIDE, "red").save(out_dir / "still.png")
        return [out_dir / "still.png"]

    monkeypatch.setattr(G, "snapshot", shot)
    plan = demo(LONG, False)[0]
    page(plan, "steps").items[0].art = P.Art(name="prop.id")          # it says SAMPLE
    assert artist().draw("prop.id", {}, 1).words
    out = tmp_path / "art/thumb.png"
    text = G.thumb_art(plan, ITEM, pieces(), out, **more)
    assert Image.open(out).size == WIDE
    return text, spec(pieces() / "mixed_thumb")


def test_thumbnail_art_has_no_words_captions_or_watermark(tmp_path, monkeypatch):
    text, data = thumb(tmp_path, monkeypatch)
    parts = [p for s in data["pages"] for n in s["nodes"] for p in n["parts"]]
    assert not data["caps"] and not data["turns"] and data["mark"] is False
    assert parts and not any(p["t"] == "ln" for p in parts)
    assert any(p["t"] == "face" for p in parts)
    assert all(w == [] for p in parts if p["t"] == "img" for w in p["words"])
    assert "a cut-paper cartoon of the vendor (face: " in text and "prop" not in text and "drawing (id)" not in text


def test_a_thumbnail_note_or_scene_gives_another_picture(tmp_path, monkeypatch):
    plain, first = thumb(tmp_path / "a", monkeypatch)
    again, second = thumb(tmp_path / "b", monkeypatch)
    noted, third = thumb(tmp_path / "c", monkeypatch, note="the face is too small")
    _, fourth = thumb(tmp_path / "d", monkeypatch, scene=1)
    assert (plain, first["pages"]) == (again, second["pages"])
    assert third["pages"] != first["pages"] and fourth["pages"][0]["scene"] == 1


def test_a_thumbnail_says_when_something_with_words_leaves_a_persons_hands(tmp_path, monkeypatch):
    real = G.L.library_artist

    def holds_words(work):
        good = real(work)

        def draw(name, params, seed):
            piece = good.draw(name, params, seed)
            if name != "person" or params.get("pose") != "hold":
                return piece
            said = copy.copy(piece)
            object.__setattr__(said, "words", ("SAMPLE",))
            return said

        return L.Artist(draw, good.catalogue, good.ink)

    monkeypatch.setattr(G.L, "library_artist", holds_words)

    def shot(project, times, out_dir):
        out_dir.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", WIDE, "red").save(out_dir / "still.png")
        return [out_dir / "still.png"]

    monkeypatch.setattr(G, "snapshot", shot)
    plan = demo(LONG, False)[0]
    for s in plan.scenes:
        for who in s.cast:
            who.look = [*(x for x in who.look if x.key != "pose"), P.Param(key="pose", value="hold")]
    text = G.thumb_art(plan, ITEM, pieces(), tmp_path / "t.png")
    assert "hands left empty" in text


def test_thumbnail_art_needs_a_person_or_a_wordless_drawing(tmp_path):
    plan = P.MixedPlan(scenes=[P.MixedScene(scene=1, kind="waffle")])
    with pytest.raises(G.BuildError, match="no person or wordless drawing"):
        G.thumb_art(plan, "x", pieces(), tmp_path / "t.png")


# ---------------------------------------------------------------- the browser check's own rules
def look(built: dict, t: float, **change) -> dict:
    """What the browser would say about a perfect page at this time."""
    frame = round(t * G.FPS)
    t, f = frame / G.FPS, L.frame((built["w"], built["h"]))
    last = built["total"] - 1e-5
    pages = [s for s in built["pages"] if s["show"][0] <= t + 1e-5
             and (t < s["show"][1] - 1e-5 or s["show"][1] >= last)]
    nodes = []
    for s in pages:
        for n in s["nodes"]:
            if (n["on"] is not None and t < n["on"] - 1e-5) or (n["off"] is not None and t >= n["off"] - 1e-5):
                continue
            x, y, w, h = n["box"]
            (px, py), lines = Q.centre(n), [p for p in n["parts"] if p["t"] == "ln"]
            marks = [(p, a, b) for p in lines for a, b, *_ in p.get("hl", [])]
            nodes.append({
                "id": n["id"], "role": n["role"], "page": s["key"], "src": bool(n.get("src")), "z": n["z"],
                "box": [px - w / 2, py - h / 2, w, h], "faint": False, "letters": n.get("ch", ""),
                "faces": [[x + p["x"], y + p["y"], p["w"], p["h"]] for p in n["parts"] if p["t"] == "face"],
                "text": [{"text": p["text"], "of": p["of"], "fits": True,
                          "box": [x + p["x"], y + p["y"], min(p["w"], 40), 8]} for p in lines],
                "marks": [{"text": p["text"][a:b], "words": [x + p["x"] + a * 20, y + p["y"], (b - a) * 20, 40],
                           "bar": [x + p["x"] + a * 20 - 2, y + p["y"] + 3, (b - a) * 20 + 4, 36]}
                          for p, a, b in marks]})
    turn = next((u for u in built["turns"] if u["t"] - u["d"] / 2 - 1e-5 <= t < u["t"] + u["d"] / 2 - 1e-5), None)
    caps = [{"text": "a caption", "box": [f.w / 2 - 150, f.caps[1] + 16, 300, 60]} for c in built["caps"]
            if c["a"] <= t < c["b"]]
    g = built["ledge"]
    return {"frame": frame, "pages": [s["key"] for s in pages], "nodes": nodes, "caps": caps, "broken": [],
            "cams": {s["key"]: [0, 0, f.w, f.h] for s in pages},
            "mark": [list(f.mark)] if built["mark"] else [], "ledge": [[g["x"], g["y"], g["w"], g["h"]]],
            "turns": [{"box": list(n["box"]), "faint": False, "cover": True} for n in turn["nodes"]] if turn else [],
            **change}


def calm(built: dict, kind: str) -> tuple[dict, float]:
    """A page of this kind, and a time when everything on it is there and still."""
    sheet = next(s for s in built["pages"] if s["kind"] == kind)
    t = round((sheet["t1"] - P.TURN / 2 - P.LEAVE) * G.FPS - 4) / G.FPS
    return sheet, t


@pytest.mark.parametrize("names, size", [(ALL, VERTICAL), (LONG, WIDE)])
def test_perfect_pages_pass_on_every_frame_that_is_checked(names, size):
    built = film(names, size)
    frames = Q.moments(built)
    found = Q.judge(built, [look(built, x / G.FPS) for x in frames], size)
    # the stand-in answers have no real moves, so only what depends on one may differ from a real page
    said = {m.split(" (first")[0].split(": ", 1)[-1] for ms in found.values() for m in ms}
    assert said <= {"most of the frame is empty"}


def wrong(built: dict, seen: dict, scene: int, says: str) -> None:
    """A planted fault: this answer must be a problem for this script scene, and for no other."""
    found = Q.judge(built, [seen], (built["w"], built["h"]))
    assert list(found) == [scene] and says in " ".join(found[scene]), (says, found)


def test_each_planted_fault_on_a_page_is_found_in_its_own_scene():
    built = film()
    skit, t = calm(built, "skit")
    scene = skit["scene"]
    assert Q.judge(built, [look(built, t)], VERTICAL) == {}
    face = next(n for n in look(built, t)["nodes"] if n["faces"])["faces"][0]
    item = {"id": "x", "role": "item", "page": skit["key"], "src": False, "z": 99, "text": [], "faces": [],
            "marks": [], "letters": "", "faint": False}
    line = lambda box, fits=True: {"text": "SAMPLE", "of": "text", "box": box, "fits": fits}  # noqa: E731
    caption = {"text": "a", "box": [300, 1384, 200, 60]}
    for extra, says in (
            (item | {"box": face}, "covers a face"),
            (item | {"box": [100, 400, 5, 5], "text": [line([100, 1390, 90, 40])]}, "in the caption area"),
            (item | {"box": [100, 400, 5, 5], "text": [line([100, 400, 90, 40], False)]}, "outside its paper"),
            (item | {"box": [900, 500, 60, 50]}, "past the right of the safe area by 31 px"),
            (item | {"box": [100, 400, 5, 5], "faint": True}, "see-through")):
        seen = look(built, t)
        seen["nodes"].append(extra)
        wrong(built, seen, scene, says)
    two = look(built, t)
    two["nodes"] += [item | {"id": i, "box": [100, 400, 5, 5], "text": [line([100, 400, 90, 40])]} for i in "ab"]
    wrong(built, two, scene, "overlap")
    for more, says in (({"caps": [caption, caption]}, "captions overlap"),
                       ({"caps": [caption | {"box": [10, 1384, 200, 60]}]}, "leaves its place"),
                       ({"caps": [caption], "ledge": []}, "is not on its ledge"), ({"mark": []}, "watermark"),
                       ({"broken": ["a/x.png"]}, "did not load"), ({"pages": []}, "wrong page"),
                       ({"pages": [skit["key"], "another"]}, "wrong page")):
        wrong(built, look(built, t, **more), scene, says)


@pytest.mark.parametrize("names, size", [(ALL, VERTICAL), (LONG, WIDE)])
def test_anything_still_that_has_moved_is_found(names, size):
    """Each kind of piece, a caption, the ledge and the watermark. A move of 1 px is fine, and one of 4 px never is."""
    built, f = film(names, size), L.frame(size)
    done = set()
    for s in built["pages"]:
        if s.get("still"):
            continue
        t = round((s["t1"] - P.TURN / 2 - P.LEAVE) * G.FPS - 4) / G.FPS
        if any(a - 1e-5 <= t <= b + 1e-5 for a, b in Q._moves(s)):
            continue
        for n, (role, sourced) in enumerate((x["role"], x["src"]) for x in look(built, t)["nodes"]):
            if role not in Q.REAL or (s["kind"], role, sourced) in done:
                continue
            done.add((s["kind"], role, sourced))
            for dx, dy in ((4, 0), (-4, 0), (0, 4), (0, -4)):
                for k, want in ((0.25, False), (1, True)):
                    seen = look(built, t)
                    seen["nodes"][n]["box"][0] += dx * k
                    seen["nodes"][n]["box"][1] += dy * k
                    said = " ".join(m for ms in Q.judge(built, [seen], size).values() for m in ms)
                    assert ("from its planned place" in said) == want, (s["kind"], role, dx * k, dy * k, said)
    assert {"item", "person"} <= {role for _, role, _ in done} and any(sourced for *_, sourced in done)
    c = built["caps"][0]
    t = round((c["a"] + c["b"]) / 2 * G.FPS) / G.FPS
    for key, says in (("caps", "px from the middle"), ("ledge", "ledge is missing or out of place"),
                      ("mark", "watermark is missing or out of place")):
        if key == "mark" and not f.mark:
            continue
        for k, want in ((1, False), (4, True)):
            seen = look(built, t)
            assert seen[key], key
            if key == "caps":
                seen[key][0]["box"][0] += k
            else:
                seen[key][0] = [seen[key][0][0] + k, *seen[key][0][1:]]
            said = " ".join(m for ms in Q.judge(built, [seen], size).values() for m in ms)
            assert (says in said) == want, (key, k, said)


def test_a_piece_turns_about_the_point_that_the_runtime_uses():
    """The real page is checked against this in the browser tests. Here: no turn means its own middle, and a small
    turn about the top or the base moves its middle sideways, in opposite ways."""
    n = {"box": [100, 200, 60, 80], "rot": 0}
    assert Q.centre(n) == Q.centre({**n, "in": {"how": "unfold"}}) == (130, 240)
    n["rot"] = 90
    for how, want in (("slide", (130, 240)), ("flip", (130, 240)), ("unfold", (90, 200)), ("stand", (170, 280))):
        assert Q.centre({**n, "in": {"how": how}}) == pytest.approx(want), how
    js = (ROOT / "engine/runtime/mixed.js").read_text(encoding="utf-8")
    assert 'd.style.transformOrigin = how === "flip" ? "50% 50%" : "50% 0";' in js
    assert js.count('d.style.transformOrigin = "50% 100%";') == 1


def test_a_missing_or_vanished_piece_and_an_empty_frame_are_found():
    built = film()
    skit, t = calm(built, "skit")
    assert "most of the frame is empty" in str(Q.judge(built, [look(built, t, nodes=[])], VERTICAL))
    later = look(built, t)
    gone = next(n for n in later["nodes"] if n["role"] == "item")
    later["nodes"].remove(gone)
    found = str(Q.judge(built, [look(built, t - 0.1), later], VERTICAL))
    assert f"{gone['id']} vanished" in found and f"{gone['id']} should be on screen and is not" in found


@pytest.mark.parametrize("names, size", [(ALL, VERTICAL), (LONG, WIDE)])
def test_a_turn_that_leaves_part_of_the_frame_open_is_found(names, size):
    """A full-frame page turn in both formats: the fault is one piece that is 90 px short."""
    built, covers = film(names, size), 0
    for u, new in zip(built["turns"], built["pages"][1:]):
        if u["reveal"]:
            continue
        covers += 1
        assert "does not cover" not in str(Q.judge(built, [look(built, u["t"])], size))
        seen = look(built, u["t"])
        x, y, w, h = seen["turns"][0]["box"]
        seen["turns"][0]["box"] = [x, y, w, h - h / 2 - 90] if w > h else [x, y, w - w / 2 - 90, h]
        seen["turns"][1:] = [q for q in seen["turns"][1:] if len(seen["turns"]) > 2]
        assert "does not cover the whole frame" in str(Q.judge(built, [seen], size)), u["kind"]
        seen = look(built, u["t"])
        seen["turns"][0]["faint"] = True
        assert "see-through" in str(Q.judge(built, [seen], size))
    assert covers >= 4


@pytest.mark.parametrize("names, size, kind", [(ALL, VERTICAL, "document"), (ALL, VERTICAL, "number"),
                                               (LONG, WIDE, "bars"), (LONG, WIDE, "line")])
def test_each_planted_source_fault_on_the_real_page_is_found(names, size, kind):
    built = film(names, size)
    sheet, t = calm(built, kind)
    scene = sheet["scene"]
    planned = next(n for n in sheet["nodes"] if n.get("src"))

    def fault(at: float, change, says: str) -> None:
        assert says not in str(Q.judge(built, [look(built, at)], size)), ("already wrong", says)
        seen = look(built, at)
        card = next(n for n in seen["nodes"] if n["id"] == planned["id"])
        change(seen, card)
        assert says in str(Q.judge(built, [seen], size).get(scene)), says

    # its label, its size and its place
    fault(t, lambda s, c: c["text"].pop(), "part of a source card is missing")
    fault(t, lambda s, c: c["box"].__setitem__(2, c["box"][2] * 0.9), "not at its full size")
    fault(t, lambda s, c: c["box"].__setitem__(0, -20), "not whole in the frame")
    fault(t, lambda s, c: c["box"].__setitem__(1, L.frame(size).caps[1] - 30), "not whole in the frame")

    # anything close to it, however it got there
    def beside(s, c):
        x, y, w, h = c["box"]
        s["nodes"].append({**c, "id": "x", "role": "news", "src": False, "text": [], "marks": [],
                           "box": [x - 60, y, 50, h]})

    fault(t, beside, "is too close to source text")

    # any sign of it while a turn is on screen, at every frame of the turn before it and the turn after it
    frames = Q.moments(built)
    for u in [u for u in built["turns"] if abs(u["t"] - sheet["t0"]) < 1e-6 or abs(u["t"] - sheet["t1"]) < 1e-6]:
        for frame in range(round((u["t"] - u["d"] / 2) * 60), round((u["t"] + u["d"] / 2) * 60)):
            assert frame in frames                            # every one of them is looked at
            clean = look(built, frame / 60)
            assert not any(n["src"] for n in clean["nodes"])
            assert "during a page turn" not in str(Q.judge(built, [clean], size))
            seen = copy.deepcopy(clean)
            seen["nodes"].append({**next(n for n in look(built, t)["nodes"] if n["id"] == planned["id"])})
            assert "source text is on screen during a page turn" in str(Q.judge(built, [seen], size)), frame


def test_each_planted_highlight_fault_is_found():
    built = film()
    sheet, t = calm(built, "document")
    assert Q.judge(built, [look(built, t)], VERTICAL) == {}

    def fault(change, says: str) -> None:
        seen = look(built, t)
        marks = next(n for n in seen["nodes"] if n["marks"])["marks"]
        change(marks)
        wrong(built, seen, sheet["scene"], says)

    def resized(marks):                                       # the words grew after the bar was measured
        for k in (2, 3):
            marks[0]["words"][k] *= 1.3

    exactly = "does not cover exactly"
    fault(lambda m: m[0]["bar"].__setitem__(2, m[0]["bar"][2] - 12), exactly)         # stops in the middle of a letter
    fault(lambda m: m[0]["bar"].__setitem__(2, m[0]["bar"][2] + 24), exactly)         # reaches into the next word
    fault(lambda m: m[0]["bar"].__setitem__(0, m[0]["bar"][0] - 20), exactly)         # starts too early
    fault(lambda m: m[0]["bar"].__setitem__(1, m[0]["bar"][1] + 60), exactly)         # is on the next line
    fault(resized, exactly)
    fault(lambda m: m[0].update(text="another word"), "on the wrong words")
    fault(lambda m: m.pop(), "a highlight is missing")


def test_the_opening_must_show_the_approved_hook_on_the_real_page():
    built = film()
    scene = built["pages"][0]["scene"]
    for t in (0.0, 0.4, P.COVER - 1 / G.FPS):
        assert "hook" not in str(Q.judge(built, [look(built, t)], VERTICAL))
        seen = look(built, t)
        next(n for n in seen["nodes"] if n["letters"])["letters"] = "X"
        assert "not the approved hook" in str(Q.judge(built, [seen], VERTICAL)[scene])
        seen = look(built, t)
        seen["nodes"] = [n for n in seen["nodes"] if n["role"] not in ("person", "item")]
        assert "no person or thing" in str(Q.judge(built, [seen], VERTICAL)[scene])
    words = [{"text": x, "box": b} for x, b in (("KEY", [300, 100, 200, 90]), ("A", [100, 120, 60, 40]),
                                                ("WORD", [100, 220, 200, 50]))]
    assert Q._reading(words) == "A KEY WORD"


def test_every_scene_caption_turn_and_landing_is_looked_at():
    built = film(LONG, WIDE)
    frames = set(Q.moments(built))
    near = lambda t: frames & {round(t * G.FPS) + k for k in (-1, 0, 1)}  # noqa: E731
    assert all(near(t) for _, t in built["looks"]) and len(built["looks"]) == len(LONG)
    assert all(near(c["a"]) and near(c["b"]) for c in built["caps"] if c["b"] < built["total"] - 0.02)
    assert all(round(u["t"] * G.FPS) in frames for u in built["turns"])
    assert {0, 24, 48, round(P.COVER * 60) - 1} <= frames
    for s in built["pages"]:
        assert all(near(n["in"]["t"] + max(n["in"]["settle"], 0.5)) for n in s["nodes"] if "in" in n)
    assert max(frames) < built["all"]


@pytest.mark.parametrize("answer, checked, still", [
    (G.BuildError("no browser"), "check failed: no browser", "check failed: no browser"),
    ("nonsense", "gave no result", "gave no result"), ("[]", "checked 0 of 2 frames", "gave no still: .0, 30."),
    (FileNotFoundError("node"), "check failed", "check failed")])
def test_a_browser_failure_is_an_error_and_never_a_pass_or_an_old_picture(tmp_path, monkeypatch, answer, checked,
                                                                          still):
    project, asked = build(tmp_path), []
    (tmp_path / "s").mkdir()
    (tmp_path / "s/still-000000.png").write_bytes(b"an old picture")

    def open_pages(*args):
        asked.append(args)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(G, "open_pages", open_pages)
    for job in (lambda: Q.probe(project, [0, 30]), lambda: Q.screen_text(project), lambda: Q.caption_contrast(project)):
        with pytest.raises(G.BuildError):
            job()
    with pytest.raises(G.BuildError, match=checked):
        Q.probe(project, [0, 30])
    with pytest.raises(G.BuildError, match=still):
        G.snapshot(project, [0.0, 0.5], tmp_path / "s")
    assert not (tmp_path / "s/still-000000.png").exists() and len(asked) == 5


def test_the_browser_gets_one_exact_browser_and_a_closed_port(monkeypatch):
    given = {}

    def run(args, limit, feed=""):
        given.update(json.loads(feed), args=args)
        return "[]"

    monkeypatch.setattr(T, "run", run)
    monkeypatch.setattr(T, "browser_record", lambda: {})
    monkeypatch.setattr(T, "chrome", lambda: Path("the-one-browser"))
    G.open_pages([{"page": "x", "frame0": 0, "frames": [1], "stills": []}], VERTICAL)
    assert given["chrome"] == "the-one-browser" and given["version"] == T.CHROME
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", given["closed"]), timeout=1).close()
    for flag in ("setBypassServiceWorker(true)", "setRequestInterception(true)", "return r.abort();"):
        assert flag in G.BROWSER, flag


# ---------------------------------------------------------------- the files themselves
def test_the_runtime_has_no_random_numbers_clock_or_network():
    for name in ("mixed.js", "mixed.css"):
        text = (ROOT / "engine/runtime" / name).read_text(encoding="utf-8")
        for bad in (r"Math\.random", r"Date\b", r"performance\.", r"setTimeout", r"setInterval",
                    r"requestAnimationFrame", r"https?://", r"\bfetch\(", "XMLHttpRequest", "WebSocket"):
            assert not re.search(bad, text), f"{name}: {bad}"
    assert not re.search(r"opacity\s*:", (ROOT / "engine/runtime/mixed.js").read_text(encoding="utf-8"))     # no fades


def test_no_local_paths_names_or_dashes_in_these_files():
    for path in FILES:
        text = path.read_text(encoding="utf-8")
        for bad in (r"\b[A-Z]:[\\/]", r"/(?:home|Users)/", r"[\w.]+@[\w-]+\.\w{2,}", chr(8212), chr(8211)):
            assert not re.search(bad, text.replace("@thefilipinostandard", "")), f"{path.name}: {bad}"
        assert all(ord(c) >= 32 or c in "\r\n" for c in text), path.name
        assert path.suffix != ".py" or all(len(line) <= 120 for line in text.splitlines()), path.name


def test_the_page_uses_the_engines_own_gsap_and_only_local_files(tmp_path):
    html = (build(tmp_path) / "span000/index.html").read_text(encoding="utf-8")
    assert not re.search(r"""(?:src|href)=["']?(?:https?:)?//""", html) and "url(http" not in html
    assert 'src="gsap.min.js"' in html and 'data-fps="60"' in html
    assert 'data-width="1088" data-height="1920"' in html and "width:1080px;height:1920px" in html
    frames = json.loads((tmp_path / "mixed/manifest.json").read_text())["spans"][0]["frames"]
    assert float(re.search(r'data-duration="([^"]+)"', html).group(1)) * G.FPS == pytest.approx(frames, abs=1e-9)
    assert all(x in html for x in ("default-src 'none'", "worker-src 'none'", "connect-src 'self'"))
    css = (ROOT / "engine/runtime/mixed.css").read_text(encoding="utf-8")
    assert ".film{position:absolute;left:0;top:0}" in css and "--cap-left:75.6px" in html
    js = (ROOT / "engine/runtime/mixed.js").read_text(encoding="utf-8")
    assert "Promise.all" not in js                            # pictures are decoded one at a time
    assert "stage.remove" not in js and '"--no-best-effort"' in Path(G.__file__).read_text(encoding="utf-8")


# ---------------------------------------------------------------- in a real browser
@render_test
@pytest.mark.parametrize("names, size", [(ALL, VERTICAL), (LONG, WIDE)])
def test_the_built_pages_pass_the_browser_check(tmp_path, names, size):
    assert Q.problems(build(tmp_path, names, size)) == {}


@render_test
def test_the_browser_check_finds_a_caption_overlap_and_a_fade_in_the_real_page(tmp_path):
    project = build(tmp_path)
    html = project / "span000/index.html"
    replace(html, 'film.set(line, { visibility: "hidden" }, c.b);', "")
    replace(html, "film.base(d, { rotation: n.rot });", "film.base(d, { rotation: n.rot }); d.style.opacity = 0.5;")
    resign(project)
    found = str(Q.problems(project))
    assert "captions overlap" in found and "see-through" in found


@render_test
@pytest.mark.parametrize("what", ["picture", "font"])
def test_a_picture_or_font_that_fails_in_the_browser_never_renders_blank(tmp_path, what):
    """HyperFrames draws every frame before a strict render fails, so this film is only 12 frames long."""
    project = G._write(film(), [(0, 12)], tmp_path / "mixed", VERTICAL)
    folder = project / "span000"
    lost = folder / "Anton-Regular.ttf" if what == "font" else next((folder / "a").glob("*.png"))
    lost.write_bytes(b"broken")
    resign(project)                                           # past the file check
    with pytest.raises(G.BuildError, match="did not load|font|FontFace|network"):
        Q.probe(project, [0])
    with pytest.raises(G.BuildError):
        T.hyperframes(["render", "--fps", "60", "--workers", "1", "--no-best-effort", "--no-browser-gpu",
                       "--player-ready-timeout", "8000", "-o", str(tmp_path / "x.mp4")], folder,
                      G.load(project)["spans"][0]["files"], 170)
    assert not (tmp_path / "x.mp4").exists()


@render_test
def test_every_still_shows_its_own_moment_even_on_a_large_page(tmp_path):
    """A whole film on one page once failed to load, because it decoded every picture at the same moment. Nothing
    said so: `hyperframes snapshot` returned its first frame for every time."""
    built = film()
    project = G._write(built, [(0, built["all"])], tmp_path / "whole", VERTICAL)
    times = [0.0] + [s["t1"] - 0.5 for s in built["pages"][:6]]
    stills = [Image.open(p).convert("RGB") for p in G.snapshot(project, times, tmp_path / "s")]
    assert all(im.size == VERTICAL for im in stills)
    assert len({im.resize((54, 96)).tobytes() for im in stills}) == len(times)


@render_test
def test_snapshots_either_side_of_a_join_come_from_the_same_film(tmp_path):
    """The frames either side of a join, drawn by their spans and by one page for the whole film, are the same
    pictures. Each page is opened fresh for each frame: Chrome reuses some of what it drew for the frame before, which
    can move a few pixels by a level or so, inside any render."""
    built, again = film(LONG, WIDE), film(LONG, WIDE)
    cut = G.spans(built)[0][1]
    split = G._write(built, G.spans(built), tmp_path / "split", WIDE)
    whole = G._write(again, [(0, again["all"])], tmp_path / "whole", WIDE)
    for k in (-1, 0):
        one, two = (Image.open(G.snapshot(p, [(cut + k) / G.FPS], tmp_path / f"{p.name}{k}")[0]).convert("RGB")
                    for p in (split, whole))
        assert one.tobytes() == two.tobytes(), f"frame {cut + k}"


# ---------------------------------------------------------------- the saved lists against the real page
@pytest.mark.parametrize("name", ["film.json", "pages.json", "overlay.json"])
def test_a_lost_or_changed_list_is_never_used(tmp_path, name):
    project = build(tmp_path)
    path = project / name
    good = path.read_bytes()
    path.write_bytes(good + b" ")
    with pytest.raises(G.BuildError, match=f"{name} is missing or was changed"):
        G.load(project)
    path.unlink()
    with pytest.raises(G.BuildError, match=f"{name} is missing or was changed"):
        G.load(project)
    path.write_bytes(good)
    manifest = G.load(project)
    del manifest["records"][name]
    (project / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(G.BuildError, match=f"saved without {name}"):
        Q.compare_lists(project)


@pytest.mark.parametrize("name", ["pages", "overlay"])
@pytest.mark.parametrize("key", ["format", "code_version", "art_version", "size", "item"])
def test_a_list_for_anything_else_is_refused_before_a_browser_opens(tmp_path, monkeypatch, name, key):
    monkeypatch.setattr(Q, "browse", lambda *a, **k: pytest.fail("a browser opened"))
    project = build(tmp_path)
    path = project / f"{name}.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved[key] = "another"
    path.write_text(json.dumps(saved), encoding="utf-8")
    resign(project)
    found = Q.compare_lists(project)
    assert len(found) == 1 and found[0].startswith(f"{name}.json is for another {key}")


def test_every_kind_of_thing_is_in_the_two_lists():
    for names, size in ((ALL, VERTICAL), (LONG, WIDE)):
        built = film(names, size)
        over = G.overlay(built)
        assert [c["text"] for c in over["captions"]] == [" ".join(w["w"] for w in c["words"]) for c in built["caps"]]
        assert [m["text"] for m in over["watermark"]] == (["TFS", G.HANDLE] if size == VERTICAL else [])
        assert G.HANDLE in (ROOT / "engine/runtime/mixed.js").read_text(encoding="utf-8")
        drawn = {p["t"] for s in built["pages"] for n in s["nodes"] for p in n["parts"]}
        assert drawn <= {"img", "ln", "face", *G.SHAPES}      # a new kind of part has to join a list
        shapes = {x["what"] for x in over["shapes"]}
        assert shapes >= {"ledge", "cut"}
        assert ("highlight" in shapes) == ("document" in names)
        assert drawn & set(G.SHAPES) <= shapes
        for x in [*over["captions"], *over["watermark"], *over["shapes"]]:
            assert 0 <= x["start"] < x["end"] <= over["frames"] == built["all"], x
            assert all(x["start"] <= w["start"] < w["end"] <= x["end"] for w in x.get("lit", []))


def test_burst_and_scrap_times_match_the_runtime():
    js = (ROOT / "engine/runtime/mixed.js").read_text(encoding="utf-8")
    assert f"t + {G.BURST})" in js and f"n.in.t + {G.SCRAPS})" in js


@render_test
@pytest.mark.parametrize("names, size", [(ALL, VERTICAL), (LONG, WIDE)])
def test_the_lists_have_exactly_what_every_frame_of_the_real_film_shows(tmp_path, names, size):
    assert Q.compare_lists(build(tmp_path, names, size)) == []


def first_items(project: Path) -> dict[str, dict]:
    """One thing of each kind from the saved lists that appears after the start and goes before frame 400."""
    pages, over = (json.loads((project / f"{n}.json").read_text(encoding="utf-8")) for n in ("pages", "overlay"))
    inside = lambda xs: next(x for x in xs if 30 < x["start"] and x["end"] < 380)  # noqa: E731
    texts = [x for p in pages["pages"] for x in p["texts"] if x["from"] != "drawn"]
    art = [x for p in pages["pages"] for x in p["art"]]
    return {"text": inside(texts), "art": inside(art), "caption": inside(over["captions"]),
            "shape": inside([x for x in over["shapes"] if x["what"] != "highlight"])}


LIST_FAULTS = ("missing", "extra", "early", "late")


@render_test
@pytest.mark.parametrize("kind", ["text", "art", "caption", "shape"])
def test_each_planted_list_fault_is_found_as_itself(tmp_path, kind):
    """The real page is read once, without a fault. Then one listed thing at a time is lost, listed twice, or given the
    wrong start or end by one frame. Each must be the only thing found, from exactly the frame that is wrong."""
    project = build(tmp_path)
    film_ = json.loads((project / "film.json").read_text(encoding="utf-8"))
    pages, over = (json.loads((project / f"{n}.json").read_text(encoding="utf-8")) for n in ("pages", "overlay"))
    shown = Q._shown(G.browse(project, list(range(400)), look=Q.SEEN), film_)
    item = first_items(project)[kind]
    for fault in LIST_FAULTS:
        p, o = copy.deepcopy(pages), copy.deepcopy(over)
        where = next(xs for xs in [*(x["texts"] for x in p["pages"]), *(x["art"] for x in p["pages"]),
                                   o["captions"], o["shapes"]] if item in xs)
        at = where.index(item)
        if fault == "missing":
            del where[at]
        elif fault == "extra":
            where.append(dict(item))
        else:
            where[at] = {**item, "start": item["start"] + (-1 if fault == "early" else 1)}
        found = Q.differences(Q._listed(p, o), shown, 400)
        first = item["start"] - (fault == "early")
        assert len(found) == 1 and f"from frame {first}," in found[0], (fault, found)


# Each changes the real page, and never a list: what it must be found as, and what else it may change with it.
PAGE_FAULTS = {
    "missing caption": ("S.caps.splice(1, 1);", "('caption'", ("('lit word'",)),
    "late caption": ("S.caps[1].a += 2 / 60;", "('caption'", ("('lit word'",)),
    "missing watermark": ("S.mark = false;", "('watermark'", ()),
    "missing ledge": ("S.ledge = null;", "('shape', 'ledge', 'ledge')", ()),
    "late piece": ("S.pages[1].nodes.find((n) => n.on !== null && n.parts.some((p) => p.t === 'ln')).on += 3 / 60;",
                   "('text'", ("('shape'", "('art'")),
    "another drawing": ("{ const p = S.pages[0].nodes.flatMap((n) => n.parts).filter((q) => q.t === 'img'); "
                        "p[0].files = p[1].files; }", "a drawing that is not planned", ("('art'", "('text'")),
}


@render_test
@pytest.mark.parametrize("fault", list(PAGE_FAULTS))
def test_each_planted_page_fault_is_found_by_the_lists(tmp_path, fault):
    project = build(tmp_path)
    code, says, more = PAGE_FAULTS[fault]
    replace(project / "span000/index.html", ";</script><script>",
            f";{{const S = window.SPEC; {code}}}</script><script>")
    resign(project)
    found = Q.compare_lists(project, 600)
    assert any(says in x for x in found) and all(x.startswith((says, *more)) or says in x for x in found), found


@render_test
@pytest.mark.parametrize("extra, says", [
    ("<div class=x style='position:absolute;width:9px;height:9px;background:red'></div>", 'class="x"'),
    ("<img src=tfs_logo.png>", "<img> tfs_logo.png"), ("<canvas></canvas>", "<canvas>"), ("<p>EXTRA</p>", "<p "),
    ("<svg><path d='M0 0L9 9'/></svg>", "<svg ")])
def test_anything_that_does_not_say_what_it_is_is_found(tmp_path, extra, says):
    project = build(tmp_path)
    replace(project / "span000/index.html", "</body>", extra + "</body>")
    resign(project)
    assert any(says in x and "nobody knows" in x for x in Q.compare_lists(project, 30))


# ---------------------------------------------------------------- a frame never depends on how it was reached
@render_test
@pytest.mark.parametrize("names, size", [(ALL, VERTICAL), (LONG, WIDE)])
def test_every_frame_of_a_whole_film_is_the_same_in_any_order(tmp_path, names, size):
    project = build(tmp_path, names, size)
    found = Q.same_in_any_order(project)
    assert found["different"] == [] and found["frames"] == json.loads(
        (project / "manifest.json").read_text())["frames"]
    assert found["orders"] == ["forwards", "backwards", "shuffled"] and found["parts"] > 100 * found["frames"]


ROWS = [(VERTICAL, ("slide", "fold"), 0), (VERTICAL, ("slide", "fold"), 12), (VERTICAL, ("hole", "fold"), 0),
        (VERTICAL, ("fold", "slide", "hole"), 0), (VERTICAL, ("slide", "hole", "fold"), 0),
        (VERTICAL, ("hole", "slide", "fold"), 12), (WIDE, ("slide", "hole", "fold"), 0),
        (WIDE, ("hole", "fold", "slide"), 12)]
ROW_IDS = [f"{size[0]}-{'-'.join(kinds)}-gap{gap}" for size, kinds, gap in ROWS]
HALF = round(P.TURN / 2 * 60)                                 # frames each side of a page change


def reveals_in_a_row(size: tuple[int, int], kinds: tuple[str, ...], gap: int) -> tuple[dict, list[dict]]:
    """The demo with its first turns changed to reveals, `gap` frames apart. Each page between two of them is then in
    both. A whole film has reveals this close only by chance."""
    built = film(ALL if size == VERTICAL else LONG, size)
    f, pages = L.frame(size), built["pages"]
    first = round(pages[1]["t0"] * 60)
    for n, kind in enumerate(kinds):
        old, new, at = pages[n], pages[n + 1], (first + n * (2 * HALF + gap)) / 60
        new["t0"] = old["t1"] = at
        old["show"][1], new["show"][0] = round(at + HALF / 60, 6), round(at - HALF / 60, 6)
        built["turns"][n] = TU.build(kind, at, old, new, f, ITEM, artist(), False)
    turns = built["turns"][:len(kinds)]
    assert all(u["reveal"] and round(u["d"] * 60) == 2 * HALF for u in turns)
    assert [round((v["t"] - u["t"]) * 60) - 2 * HALF for u, v in zip(turns, turns[1:])] == [gap] * (len(kinds) - 1)
    return built, turns


def row_project(tmp_path: Path, size, kinds: tuple[str, ...], gap: int, change: dict | None = None) -> tuple:
    """(the project, its turns, the page each turn must cut, the frame after the last turn, every page's key).
    `change` sets the first turn's direction."""
    built, turns = reveals_in_a_row(size, kinds, gap)
    turns[0].update(change or {})
    cut = [built["pages"][n + (kind != "fold")]["key"] for n, kind in enumerate(kinds)]     # fold: the old page
    end = round(turns[-1]["t"] * 60) + HALF
    return (G._write(built, [(0, end + 20)], tmp_path / "mixed", size), turns, cut, end,
            [s["key"] for s in built["pages"]])


CLIPS = r"""([frames, frame0, fps]) => {
  const film = Object.values(window.__timelines)[0];
  return frames.map((frame) => {
    film.time((frame - frame0) / fps, false);
    return { frame, clipped: [...document.querySelectorAll(".page")].filter((e) => e.style.clipPath).map(
      (e) => e.dataset.key) };
  });
}"""
# How it was before: each turn cleared its own two pages just before it was drawn, so a turn later in the list undid the
# one that shared a page with it
RESET_AT = "      if (!(t >= a - 1e-6 && t < b - 1e-6)) continue;\n      const s = turnShapes(u,"
OLD_RESET = (RESET_AT, "      for (const e of [now.page, old.page])\n        Object.assign(e.style, "
                       '{ clipPath: "", transform: "", zIndex: "" });\n' + RESET_AT)


def cut_pages(project: Path, turns: list[dict]) -> list[list[list[str]]]:
    """For each turn, which pages are cut on every one of its frames except its first."""
    out = []
    for u in turns:
        frames = list(range(round(u["t"] * 60) - HALF + 1, round(u["t"] * 60) + HALF))
        out.append([x["clipped"] for x in G.browse(project, frames, look=CLIPS)])
    return out


def steady(project: Path, turns: list[dict], end: int, every: list[int] | None = None) -> None:
    """From before the first turn to after the last: the same contents on every frame in every order, and exactly the
    same pixels forwards and backwards. Around the edges of each turn, fresh pages must match too."""
    frames = list(range(round(turns[0]["t"] * 60) - HALF - 3, end + 3))
    found = Q.same_in_any_order(project, frames)
    assert found["different"] == [] and found["frames"] == len(frames)
    edges = sorted({round(u["t"] * 60) + k for u in turns for k in (-HALF - 1, -HALF, -HALF + 1, 0, HALF - 3, HALF - 2,
                                                                    HALF - 1, HALF)})
    found = Q.same_pixels(project, frames, edges)
    assert found["different"] == [] and (found["frames"], found["fresh"]) == (len(frames), len(edges))


@render_test
@pytest.mark.parametrize("size, kinds, gap", ROWS, ids=ROW_IDS)
def test_reveals_in_a_row_never_undo_each_other(tmp_path, size, kinds, gap):
    """Every turn cuts only its own page on every frame, and every frame is the same however it is reached."""
    project, turns, cut, end, _ = row_project(tmp_path, size, kinds, gap)
    for got, key, kind in zip(cut_pages(project, turns), cut, kinds):
        assert got == [[key]] * (2 * HALF - 1), kind
    steady(project, turns, end)


DIRECTIONS = [("slide", {"way": way}) for way in ([1, 0], [-1, 0], [0, 1], [0, -1])] + [
    ("fold", {"corner": [right, bottom]}) for right in (0, 1) for bottom in (0, 1)] + [
    ("hole", {"at": at}) for at in ("low", "high")]


def directed(size: tuple[int, int], change: dict) -> dict:
    """The furthest places that a hole may open from, in this shape."""
    at = {"low": (0.35, 0.35), "high": (0.65, 0.55)}.get(change.get("at") if isinstance(change.get("at"), str) else "")
    return {"at": [round(size[0] * at[0], 1), round(size[1] * at[1], 1)]} if at else change


@render_test
@pytest.mark.parametrize("size", [VERTICAL, WIDE])
@pytest.mark.parametrize("kind, change", DIRECTIONS, ids=[f"{k}-{list(c.values())[0]}" for k, c in DIRECTIONS])
def test_every_direction_of_every_reveal_is_steady(tmp_path, size, kind, change):
    project, turns, cut, end, _ = row_project(tmp_path, size, (kind,), 0, directed(size, change))
    assert cut_pages(project, turns) == [[[cut[0]]] * (2 * HALF - 1)]
    steady(project, turns, end)


def picture(project: Path, frame: int, folder: Path, name: str, *hidden: str) -> np.ndarray:
    """One frame, without some pages and with no paper edge or folded part, so only what the pages show is compared."""
    path = (folder / f"{name}-{frame}.png").resolve()
    hide = ",".join([".reveal", *(f'.page[data-key="{key}"]' for key in hidden)])
    assert G.browse(project, [frame], stills={frame: path}, hide=hide) == [frame]
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"))


@render_test
@pytest.mark.parametrize("size, kinds, gap", ROWS, ids=ROW_IDS)
def test_the_old_reset_fails_because_the_whole_next_page_appears(tmp_path, size, kinds, gap):
    """The old code is put back. A turn is undone only if it cuts the page it shares with the next turn, and exactly
    those turns lose their cut on every frame. The real pixels show why that is wrong: halfway through, the next page
    covers the whole frame, as if the page before it were not there. With the new code it does not."""
    project, turns, cut, _, keys = row_project(tmp_path, size, kinds, gap)
    undone = [n for n, kind in enumerate(kinds[:-1]) if kind != "fold"]
    middle = {n: round(turns[n]["t"] * 60) - 4 for n in undone}
    good = {n: picture(project, f, tmp_path, "good") for n, f in middle.items()}
    replace(project / "span000/index.html", *OLD_RESET)
    resign(project)
    for n, got in enumerate(cut_pages(project, turns)):
        assert got == [[] if n in undone else [cut[n]]] * (2 * HALF - 1), (n, kinds[n])
    assert undone
    for n, f in middle.items():
        whole = picture(project, f, tmp_path, "whole", keys[n])
        assert Q.pixel_change(picture(project, f, tmp_path, "old"), whole) is None
        assert Q.pixel_change(good[n], whole)[0] > 0.1 * size[0] * size[1]


@render_test
@pytest.mark.parametrize("size", [VERTICAL, WIDE])
@pytest.mark.parametrize("corner", [[0, 0], [0, 1], [1, 0], [1, 1]])
def test_a_fold_never_brings_the_old_page_back_at_its_end(tmp_path, size, corner):
    """Once the whole page is folded away, only the new page shows. The old code left out the cut on exactly those
    frames, and its real pixels show the whole old page again."""
    project, turns, cut, _, keys = row_project(tmp_path, size, ("fold",), 0, {"corner": corner})
    assert cut_pages(project, turns) == [[[cut[0]]] * (2 * HALF - 1)]
    steps = range(1 - HALF, HALF)
    gone = [n for n in steps if (v := (n + HALF) / (2 * HALF)) ** 2 * (3 - 2 * v) * 1.02 > 1]
    assert gone and gone[-1] == HALF - 1
    frames = [round(turns[0]["t"] * 60) + n for n in gone]
    for f in frames:
        assert Q.pixel_change(picture(project, f, tmp_path, "good"),
                              picture(project, f, tmp_path, "new", keys[0])) is None
    replace(project / "span000/index.html", '(pts.length < 3 ? "inset(50%)"', '(false ? "inset(50%)"')
    replace(project / "span000/index.html", "    if (!e.style.clipPath) throw", "    if (false) throw")
    resign(project)
    got = cut_pages(project, turns)[0]
    assert [n for n, clipped in zip(steps, got, strict=True) if not clipped] == gone
    for f in frames:
        old = picture(project, f, tmp_path, "old")
        assert Q.pixel_change(old, picture(project, f, tmp_path, "whole", keys[1])) is None
        assert Q.pixel_change(old, picture(project, f, tmp_path, "next", keys[0]))[0] > 0.1 * size[0] * size[1]


@render_test
def test_a_shape_the_browser_would_ignore_stops_the_film_before_any_frame(tmp_path):
    project, *_ = row_project(tmp_path, VERTICAL, ("fold",), 0)
    replace(project / "span000/index.html", '(pts.length < 3 ? "inset(50%)"', '(false ? "inset(50%)"')
    resign(project)
    with pytest.raises(G.BuildError, match="did not accept a page turn's shape: polygon\\(\\)"):
        Q.probe(project, [0])


# ---- the real shape code, run on its own, with no browser
def shapes(jobs: list[list]) -> list[dict]:
    """turnShapes for each [turn, progress, width, height]: its answer, or {"error"}. Only for numbers that are not
    finite, a value may be given as "NaN", "Infinity" or "-Infinity"."""
    js = (ROOT / "engine/runtime/mixed.js").read_text(encoding="utf-8")
    code = js[js.index("  /* -- shapes of a page turn"):js.index("  /* -- end of shapes */")]
    ask = r"""
const odd = { NaN: NaN, Infinity: Infinity, "-Infinity": -Infinity };
const real = (v) => (Array.isArray(v) ? v.map(real) : v && typeof v === "object"
  ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, k === "kind" ? x : real(x)])) : v in odd ? odd[v] : v);
const jobs = JSON.parse(require("fs").readFileSync(0, "utf8"));
console.log(JSON.stringify(jobs.map(([u, x, w, h]) => {
  try { return turnShapes(real(u), real(x), real(w), real(h)); } catch (e) { return { error: e.message }; }
})));"""
    done = subprocess.run([T.node(), "-e", code + ask], input=json.dumps(jobs), capture_output=True, text=True,
                          timeout=60)
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout)


POINT = r"-?\d{1,7}\.\d\dpx -?\d{1,7}\.\d\dpx"
VALID = re.compile(rf"inset\(50%\)|polygon\({POINT}(?:,{POINT}){{2,}}\)")
SIZES = [VERTICAL, WIDE, (1081, 1919), (1919, 1081), (1088, 1920), (1920, 1088), (333, 777), (2, 3), (1, 1)]


def every_reveal(w: int, h: int) -> list[dict]:
    return [{"kind": "slide", "way": way, "edge": [(-1) ** n * 14 for n in range(48)]}
            for way in ([1, 0], [-1, 0], [0, 1], [0, -1])] + [
        {"kind": "fold", "corner": [a, b]} for a in (0, 1) for b in (0, 1)] + [
        {"kind": "hole", "at": [w * a, h * b], "edge": [0.84 + 0.32 * (n % 2) for n in range(44)]}
        for a, b in ((0.35, 0.35), (0.65, 0.55), (0.0, 0.0), (1.0, 1.0))]


def test_every_shape_is_valid_at_every_frame_and_every_edge():
    """Every frame of a normal and a looping turn, both ends and just inside and outside them, very small steps, and
    the moment a fold finishes, at real and odd sizes."""
    tiny = [1e-300, 1e-16, 1e-12, 1e-9, 1e-6, 1e-3]
    full = next(x / 1e6 for x in range(800_000, 1_000_000) if (x / 1e6) ** 2 * (3 - 2 * x / 1e6) * 1.02 > 1)
    steps = sorted({n / d for d in (2 * HALF, round(P.LOOP_TURN * 60)) for n in range(d + 1)} | {
        -1, -1e-9, 0, 1, 1 + 1e-9, 2, *tiny, *(1 - x for x in tiny), *(full + k * 1e-6 for k in range(-3, 4))})
    jobs, about = [], []
    for w, h in SIZES:
        for turn in every_reveal(w, h):
            for x in steps:
                jobs.append([turn, x, w, h])
                about.append((w, h, turn["kind"], min(1, max(0, x))))
    for (w, h, kind, x), got in zip(about, shapes(jobs), strict=True):
        assert "error" not in got, (w, h, kind, x, got)
        for name in ("page", "rim", "flap"):
            assert got[name] == "" or VALID.fullmatch(got[name]), (w, h, kind, x, name, got[name])
        assert got["page"] and bool(got["rim"]) == (kind != "fold") and bool(got["flap"]) == (kind == "fold")
        if kind == "fold":                                    # the old page is gone exactly when the fold is finished
            k = x * x * (3 - 2 * x) * 1.02
            if abs(k - 1) > 1e-9:
                assert (got["page"] == "inset(50%)") == (k > 1), (w, h, x, got["page"])
        else:
            assert got["page"] != "inset(50%)", (w, h, kind, x)
    assert len(jobs) > 8000


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity", 1e9])
def test_a_number_that_is_wrong_is_an_error_and_never_a_shape(bad):
    jobs = []
    for turn in every_reveal(*VERTICAL):
        jobs += [[turn, 0.5, bad, 1920], [turn, 0.5, 1080, bad], [turn, bad, 1080, 1920]]
        for key in ("way", "corner", "at", "edge"):
            if key in turn:
                jobs.append([{**turn, key: [bad, *turn[key][1:]]}, 0.5, 1080, 1920])
    for job, got in zip(jobs, shapes(jobs), strict=True):
        assert "a page turn has a wrong number" in got.get("error", ""), (job, got)
    assert "there is no reveal called spin" in shapes([[{"kind": "spin"}, 0.5, 1080, 1920]])[0]["error"]


def test_a_number_that_is_not_finite_never_gets_into_a_page_or_a_list(tmp_path):
    built = film()
    built["turns"][0]["t"] = float("nan")
    with pytest.raises(ValueError, match="Out of range float values are not JSON compliant"):
        G._write(built, [(0, 60)], tmp_path / "mixed", VERTICAL)


def test_one_pixel_that_changes_by_one_is_found(tmp_path, monkeypatch):
    one = np.zeros((40, 30, 3), np.uint8)
    two = one.copy()
    assert Q.pixel_change(one, two) is None
    two[33, 7, 2] = 1
    assert Q.pixel_change(one, two) == Q.pixel_change(two, one) == (1, 1, [7, 33, 7, 33])
    with pytest.raises(G.BuildError, match="different sizes"):
        Q.pixel_change(one, two[:-1])

    def browse(project, frames, stills, backwards=False):
        for frame, path in stills.items():
            wrong = frame == 5 and (backwards if fault == "backwards" else len(frames) == 1 and fault == "fresh")
            Image.fromarray(two if wrong else one).save(path)
        return frames

    monkeypatch.setattr(Q, "browse", browse)
    for fault in ("backwards", "fresh"):
        found = Q.same_pixels(tmp_path, [4, 5, 6], [5, 6])
        assert found == {"frames": 3, "fresh": 2, "different": [(5, fault, 1, 1, [7, 33, 7, 33])]}
    fault = ""
    assert Q.same_pixels(tmp_path, [4, 5, 6])["different"] == []
    for frames, fresh in (([], None), ([4], [5])):
        with pytest.raises(G.BuildError, match="nothing to compare"):
            Q.same_pixels(tmp_path, frames, fresh)


# Each fault only touches frames 120 to 179. `{BODY}` goes into the function that draws every frame.
ONLY = "if (frame >= 120 && frame < 180) {{ {} }}\n    reveal(t);"
FAULTS = {
    "left over from the frame before": ONLY.format(
        "window.left = (window.left || 0) + 1; live[0].cam.parentElement.style.marginLeft = `${window.left % 5}px`;")
    .replace("    reveal(t);", "else live[0].cam.parentElement.style.marginLeft = '';\n    reveal(t);"),
    "random value": ONLY.format("live[0].cam.parentElement.style.marginLeft = `${Math.random() * 9}px`;").replace(
        "    reveal(t);", "else live[0].cam.parentElement.style.marginLeft = '';\n    reveal(t);"),
    "time-based movement": ONLY.format(
        "live[0].cam.parentElement.style.marginLeft = `${performance.now() % 50}px`;").replace(
        "    reveal(t);", "else live[0].cam.parentElement.style.marginLeft = '';\n    reveal(t);"),
    "hidden-page content": ONLY.format(
        "live[1].page.style.opacity = frame < window.before ? 1 : 0.99;"
        "live[1].page.style.visibility = frame < window.before ? 'visible' : 'hidden';").replace(
        "    reveal(t);", "window.before = frame;\n    reveal(t);"),
    "overlapping moves": ONLY.format("""
      if (!window.two) {
        window.mover = live[0].cam.parentElement;
        window.two = gsap.timeline({ paused: true });
        window.two.to(window.mover, { marginLeft: 40, duration: 0.6, ease: 'none' }, 2.1)
          .to(window.mover, { marginLeft: -40, duration: 0.6, ease: 'none' }, 2.3);
      }
      window.two.time(t);""").replace(
        "    reveal(t);", "else live[0].cam.parentElement.style.marginLeft = '';\n    reveal(t);")}


@render_test
@pytest.mark.parametrize("fault", list(FAULTS))
def test_each_planted_order_fault_is_found_only_in_its_own_frames(tmp_path, fault):
    project = build(tmp_path)
    frames = list(range(100, 200))
    assert Q.same_in_any_order(project, frames)["different"] == []        # the same frames pass before the fault
    replace(project / "span000/index.html", "    reveal(t);", FAULTS[fault])
    resign(project)
    found = Q.same_in_any_order(project, frames)["different"]
    assert found and {x["frame"] for x in found} <= set(range(120, 180)), (fault, found[:3])
    assert all(x["order"] in ("backwards", "shuffled") for x in found)


@render_test
@pytest.mark.parametrize("late", ["picture", "font"])
def test_a_picture_or_font_that_arrives_after_the_page_says_it_is_ready_is_found(tmp_path, late):
    project = build(tmp_path)
    assert Q.same_in_any_order(project, [0, 1, 2])["different"] == []
    swap = ("const i = document.querySelector('.page img'); const s = i.src; i.removeAttribute('src');"
            "setTimeout(() => { i.src = s; }, 400);") if late == "picture" else (
        "const st = document.createElement('style'); st.textContent = '.ln,.cap{font-family:monospace!important}';"
        "document.head.append(st); setTimeout(() => st.remove(), 400);")
    replace(project / "span000/index.html", "    window.MIXED.ready = true;\n",
            f"    {swap}\n    window.MIXED.ready = true;\n")
    resign(project)
    with pytest.raises(G.BuildError, match="not ready|is still loading|changed after"):
        Q.same_in_any_order(project, [0, 1, 2])


@render_test
def test_stills_from_a_fresh_page_match_the_same_frames_reached_from_both_sides(tmp_path):
    """Full-size pixels around every page turn and every join, on a page that goes straight to each frame."""
    project = build(tmp_path)
    data = json.loads((project / "film.json").read_text(encoding="utf-8"))
    spans = json.loads((project / "manifest.json").read_text())["spans"]
    frames = sorted({min(data["all"] - 1, max(0, x)) for u in data["turns"] for k in (-0.5, 0, 0.5)
                     for x in (round((u["t"] + u["d"] * k) * 60) - 1, round((u["t"] + u["d"] * k) * 60))}
                    | {x for s in spans[1:] for x in (s["frame0"] - 1, s["frame0"])})
    assert len(frames) > 40
    found = Q.same_pixels(project, frames)
    assert found["frames"] == len(frames) and found["different"] == []


# ---------------------------------------------------------------- which requests can reach this computer
# The only address here is 127.0.0.1, with each test's own listener port, and no name is ever looked up. Nothing here
# tests preconnect, name lookups, WebRTC, service workers, other kinds of request, HyperFrames' own browser, or
# requests that Chrome makes itself.
KINDS = {                                                     # (where it goes in the page, what it is)
    "style": ("head", '<link rel="stylesheet" href="%s">'),
    "script": ("head", '<script src="%s"></script>'),
    "image": ("body", '<img src="%s">'),
    "frame": ("body", '<iframe src="%s"></iframe>'),
    "fetch": ("code", 'fetch("%s", { mode: "no-cors" }).catch(() => {});'),
    "socket": ("code", 'new WebSocket("%s");'),
    "events": ("code", 'new EventSource("%s");'),
    "beacon": ("code", 'navigator.sendBeacon("%s", "x");')}
PROBE = """<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="%(rules)s">%(head)s</head><body>%(body)s<script>
window.MIXED = { ready: false, error: "" };
setTimeout(() => { window.MIXED.ready = true; }, 1500);
try { %(code)s } catch (e) {}
</script></body></html>"""
# What each protection must stop, written before any of these tests first ran. The request check is not meant to stop
# WebSockets: Puppeteer does not pass them to it, so that pair is not covered.
MUST_STOP = {"page-rules": tuple(KINDS), "browser-settings": tuple(KINDS),
             "request-check": tuple(k for k in KINDS if k != "socket"), "all-three": tuple(KINDS)}
REPLY = b"HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n"
AFTER = 2.0                                                   # seconds to keep listening after each browser has closed


class Listener:
    """Notes every connection to one port of 127.0.0.1, even one that sends nothing. Any error in it fails the test."""

    def __init__(self):
        self.socket = socket.create_server(("127.0.0.1", 0))
        self.port, self.seen, self.errors = self.socket.getsockname()[1], [], []
        self.open, self.lock, self.threads = True, threading.Lock(), []
        self.socket.settimeout(0.2)
        self.main = threading.Thread(target=self._listen, daemon=True)
        self.main.start()

    def _listen(self):
        while self.open:
            try:
                connection, _ = self.socket.accept()
            except TimeoutError:
                continue
            except OSError as e:
                self.errors.append(f"accept: {e!r}")
                return
            with self.lock:
                slot = len(self.seen)
                self.seen.append("")
            self.threads.append(threading.Thread(target=self._answer, args=(connection, slot), daemon=True))
            self.threads[-1].start()

    def _answer(self, connection, slot):
        try:
            with connection:
                connection.settimeout(1.5)
                try:
                    self.seen[slot] = connection.recv(4096).decode("latin-1").split("\r\n")[0]
                except TimeoutError:
                    return                                    # it connected and sent nothing, which still counts
                connection.sendall(REPLY)
        except OSError as e:
            self.errors.append(f"connection {slot}: {e!r}")

    def check(self) -> None:
        """An ordinary connection, to show that it is listening and counting. It is not left in `seen`."""
        before, path = len(self.seen), f"/check-{secrets.token_hex(8)}"
        with socket.create_connection(("127.0.0.1", self.port), timeout=2) as s:
            s.sendall(f"GET {path} HTTP/1.1\r\n\r\n".encode())
            assert s.recv(4096) == REPLY
        self.threads[-1].join(3)
        assert self.seen[before:] == [f"GET {path} HTTP/1.1"], self.seen[before:]
        del self.seen[before:]

    def close(self) -> None:
        self.open = False
        for thread in (self.main, *self.threads):
            thread.join(5)
            if thread.is_alive():
                self.errors.append("a thread did not end")
        self.socket.close()


# ---- what every page, script and setting may hold, checked as text before any browser opens
BUILT = re.compile(r"""location|\bopen\(|\bimport\b|importScripts|atob|fromCharCode|unescape|decodeURI|\beval\b|Function
    |refresh|<base|dns-prefetch|preconnect|prefetch|preload|RTC|serviceWorker|Worker\(|@import|url\(|srcset|\\x|\\u|&\#
    |\bhref\s*=\s*[^"]|\bsrc\s*=\s*[^"]|XMLHttpRequest|<form|<object|<embed|<meta(?![^>]*(?:charset|Security-Policy))
    """, re.X)


def unknown_addresses(text: str, allowed: tuple[str, ...], page: bool = True) -> list[str]:
    """Anything in this text that is or could be an address and is not exactly one of `allowed`. It only reads text.
    In a page, nothing may build an address, and no number may look like one. In the script, only quoted text can be a
    name, because `job.page` is code.

    It cannot find an address that code builds from ordinary-looking parts, one hidden in an encoding it does not know,
    or one that Chrome or a library makes itself. The probe pages are short and fixed, so they can be read in full."""
    rest = text
    for address in sorted(allowed, key=len, reverse=True):
        rest = re.sub(re.escape(address) + r"(?![\w.:/@%?#\\-])", " ", rest)
    out = re.findall(r"[a-zA-Z][a-zA-Z0-9+.-]*:(?:\\?/){2}[^\s\"'<>`]*", rest)        # a full address
    out += re.findall(r"(?<![:\w])(?:\\?/){2}[\w\[$%][^\s\"'<>`]*", rest)              # one that starts with //
    out += re.findall(r"(?i)\blocalhost\b|::1|\[[0-9a-f:]*:[0-9a-f:.]*\]", rest)
    out += re.findall(r"(?i)\b(?:0x[0-9a-f]{6,}|\d{8,})\b", rest)                      # one whole number, or hex
    out += re.findall(r"(?<![\w.])(?:0[0-7x][0-9a-f]*|\d{1,3})(?:\.(?:0x[0-9a-f]+|\d+)){2,3}(?![\w.])", rest)
    out += re.findall(r"(?<![\w.])0?1(?:27|77)\.\d+(?![\w.])", rest)                   # a short form, such as 127.1
    before = "\"'=(@" if page else "\"'`"
    out += re.findall(rf"""(?i)[{before}]\s*((?:[a-z0-9-]+\.)+[a-z]{{2,}}(?::\d+)?)(?=[/"'`):?#\s])""", rest)  # a name
    if page:
        out += [m.group(0) for m in BUILT.finditer(rest)] + re.findall(r":\d{2,5}\b", rest)
    return out


# The only other addresses the script may hold: the closed port, and the two whole settings that let only the listener
# through
IN_SCRIPT = ("http://127.0.0.1:${job.closed}", '"<-loopback>;127.0.0.1"', '"MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"')


def page_text(kind: str, address: str, rules: str) -> str:
    where, what = KINDS[kind]
    return PROBE % {"rules": rules, "head": "", "body": "", "code": "", where: what % address}


def open_rules(rules: str, port: int) -> str:
    """The page's own rules, with only this listener let through as well."""
    here = f"http://127.0.0.1:{port}"
    for name in ("script-src", "style-src", "img-src"):
        rules = rules.replace(f"{name} 'self'", f"{name} {here} 'self'")
    return rules.replace("connect-src 'self'", f"connect-src {here} ws://127.0.0.1:{port} 'self'").replace(
        "frame-src 'none'", f"frame-src {here}")


# The one line of the script that each protection is. `open` lets only the listener through. Outside this computer's
# own 127.0.0.1, every name stays blocked and every other address still goes to the closed port, in every case.
LINES = {"request-check": (r"    const allowed = \(url\) => .*;\n",
                           '    const allowed = (url) => url.startsWith(home) || url.startsWith("data:") || '
                           'url.startsWith("%s");\n'),
         "browser-settings": (r"const LOCAL = \{ bypass: .*\n",
                              'const LOCAL = { bypass: "<-loopback>;127.0.0.1", '
                              'names: "MAP * ~NOTFOUND, EXCLUDE 127.0.0.1" };\n')}


def script_for(keep: set[str], address: str) -> str:
    """The real script, with every protection that is not in `keep` letting only the listener through. The two other
    changes wait for the whole page, and save the settings the browser really started with."""
    script = PRODUCT
    for name, (line, opened) in LINES.items():
        assert len(re.findall(line, script)) == 1, name
        if name not in keep:
            new = opened % address if "%s" in opened else opened
            script = re.sub(line, lambda _: new, script)
    for old, new in (("&& !state && !errors.length; n++)", "&& !state; n++)"),
                     ("const out = [];\n", "const out = [];\nwriteFileSync(job.look, JSON.stringify([...given]));\n"
                                           'job.look = "";\n'),
                     ('import { readFileSync } from "node:fs";',
                      'import { readFileSync, writeFileSync } from "node:fs";')):
        assert script.count(old) == 1, old
        script = script.replace(old, new)
    return script


LOCAL = {("<-loopback>", "MAP * ~NOTFOUND"): "blocked",
         ("<-loopback>;127.0.0.1", "MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"): "open"}


def outside_protected(given: dict[str, str]) -> str:
    """Checks every setting that keeps a browser away from anything but this computer. They are the same in every case.
    Returns whether 127.0.0.1 itself is "blocked" or "open", which is the only difference there may be."""
    local = LOCAL.get((given["--proxy-bypass-list"], given["--host-resolver-rules"]))
    assert local, given
    assert re.fullmatch(r"http://127\.0\.0\.1:\d+", given["--proxy-server"])
    for key in ("--dns-prefetch-disable", "--disable-quic", "--no-pings", "--no-first-run", "--disable-sync",
                "--disable-background-networking", "--disable-component-update", "--disable-domain-reliability",
                "--disable-default-apps", "--disable-extensions", "--metrics-recording-only"):
        assert given[key] == "", key
    assert given["--force-webrtc-ip-handling-policy"] == "disable_non_proxied_udp"
    assert not {"--proxy-pac-url", "--proxy-auto-detect", "--no-proxy-server", "--host-rules"} & set(given)
    return local


PRODUCT = G.BROWSER


def open_one(tmp_path, monkeypatch, listener: Listener, step: str, kind: str, keep: set[str]) -> dict:
    """Opens one page in a browser of its own, with a fresh profile. Returns every connection it made to the listener,
    what the script said, its path, and the settings that were planned and that Chrome really started with."""
    path = f"/{kind}-{step}-{secrets.token_hex(8)}"
    address = f"{'ws' if kind == 'socket' else 'http'}://127.0.0.1:{listener.port}{path}"
    here = (f"http://127.0.0.1:{listener.port}", f"ws://127.0.0.1:{listener.port}")
    text = page_text(kind, address, G.RULES if "page-rules" in keep else open_rules(G.RULES, listener.port))
    page_, record = tmp_path / step / "index.html", tmp_path / f"{step}.json"
    script = script_for(keep, address)
    assert unknown_addresses(text, (address, *here)) == []
    assert unknown_addresses(script, (address, *IN_SCRIPT), page=False) == []
    assert b"location" not in REPLY.lower()
    planned = planned_settings(script)                        # no browser opens for this
    assert planned.returncode == 0, planned.stderr[-800:]
    local = outside_protected(dict(json.loads(planned.stdout)))
    page_.parent.mkdir()
    page_.write_text(text, encoding="utf-8")
    monkeypatch.setattr(G, "BROWSER", script)
    spans = [{"page": str(page_.resolve()), "frame0": 0, "frames": [], "stills": []}]
    said = ""
    try:
        G.open_pages(spans, (320, 240), look=str(record))
    except G.BuildError as e:
        said = str(e)
    time.sleep(AFTER)
    seen = list(listener.seen)
    listener.seen.clear()
    given = dict(json.loads(record.read_text(encoding="utf-8")))
    got = {"step": step, "kind": kind, "kept": sorted(keep), "path": path, "connections": seen, "said": said[-300:],
           "127.0.0.1": local, "settings": given}
    print(json.dumps(got))
    assert outside_protected(given) == local
    return got


def control(tmp_path, monkeypatch, listener: Listener, step: str, kind: str) -> None:
    """With only the listener let through, it must get this request once, and nothing else."""
    got = open_one(tmp_path, monkeypatch, listener, step, kind, set())
    verb = "POST" if kind == "beacon" else "GET"
    assert got["connections"] == [f"{verb} {got['path']} HTTP/1.1"], (step, got["connections"])
    assert got["said"] == "" and got["127.0.0.1"] == "open", got


SAYS = {"page-rules": r"Content Security Policy", "browser-settings": "",
        "request-check": r"outside its folder: (?:http|ws)://127\.0\.0\.1:%(port)s%(path)s",
        "all-three": r"Content Security Policy|outside its folder"}


@render_test
@pytest.mark.parametrize("protection, kind", [(p, k) for p, kinds in MUST_STOP.items() for k in kinds])
def test_each_protection_keeps_each_kind_of_request_from_a_listener(tmp_path, monkeypatch, protection, kind):
    """A control, the protected page, then another control, all on one listener. In each control the listener must get
    this request once and nothing else. With the protection on, it must get no connection at all.

    "browser-settings" works because `--proxy-bypass-list=<-loopback>` sends even 127.0.0.1 to the closed proxy port."""
    keep = {"page-rules", "browser-settings", "request-check"} if protection == "all-three" else {protection}
    listener = Listener()
    try:
        listener.check()
        control(tmp_path, monkeypatch, listener, "before", kind)
        got = open_one(tmp_path, monkeypatch, listener, "protected", kind, keep)
        assert got["connections"] == [], f"{kind} reached the listener with {protection} on: {got['connections']}"
        says = SAYS[protection] % {"port": listener.port, "path": got["path"]}
        assert bool(got["said"]) == bool(says) and re.search(says, got["said"]), got["said"]
        assert got["127.0.0.1"] == ("blocked" if "browser-settings" in keep else "open")
        control(tmp_path, monkeypatch, listener, "after", kind)
        listener.check()
    finally:
        listener.close()
        assert listener.errors == []


ONE = "http://127.0.0.1:50123/image-x"


@pytest.mark.parametrize("bad", [                             # only ever read as text, never opened or looked up
    "http://127.0.0.1:50124/image-x", "http://127.0.0.1:50123/image-xy", "http://127.0.0.1/image-x",
    "http://127.0.0.1:50123/image-x" + "@outside.test", "https://127.0.0.1:50123/image-x",
    "ws://127.0.0.1:50123/image-x",
    "http://127.0.0.2:50123/image-x", "http://localhost:50123/", "http://[::1]:50123/", "http:\\/\\/outside.test/",
    "//outside.test/x", "//127.0.0.1:50123/x", "\\/\\/outside.test", "ftp://outside.test", "wss://outside.test",
    "http://2130706433/", "2130706433", "0x7f000001", "http://0x7f.1/", "127.1", "127.0.1", "0177.0.0.1", "10.0.0.1",
    '"outside.test"', '"outside.test:80/x"', "=outside.test/x", "[::1]", "localhost", "127.0.0.1:50123",
    "127.0.0.1", ":50123", "location.href", "window.open(x)", "import('x')", "atob('x')", "String.fromCharCode(1)",
    '<meta http-equiv="refresh" content="0">', "<base target=x>", '<link rel="preconnect">', "new RTCPeerConnection()",
    "navigator.serviceWorker", "@import 'x'", "background:url(x)", "&#104;ttp", "\\x68ttp", "new Worker('x')",
    "new XMLHttpRequest()", "<img src=x>", "<form>", "eval('x')"])
def test_an_unknown_or_hidden_address_is_found_before_anything_opens(bad):
    rules = open_rules(G.RULES, 50123)
    here = (ONE, "http://127.0.0.1:50123", "ws://127.0.0.1:50123")
    good = page_text("image", ONE, rules)
    assert unknown_addresses(good, here) == []
    assert unknown_addresses(good.replace("</body>", f" {bad} </body>"), here), bad


def test_every_probe_page_and_script_has_only_the_listeners_own_address():
    for kind in KINDS:
        address = f"{'ws' if kind == 'socket' else 'http'}://127.0.0.1:50123/{kind}-x"
        for rules in (G.RULES, open_rules(G.RULES, 50123)):
            text = page_text(kind, address, rules)
            assert text.count(address) == 1
            assert unknown_addresses(text, (address, "http://127.0.0.1:50123", "ws://127.0.0.1:50123")) == []
            assert unknown_addresses(text, ()) != []
    script = script_for(set(), ONE)
    allowed = (ONE, *IN_SCRIPT)
    assert unknown_addresses(script, allowed, page=False) == []
    for one in allowed:                                       # each of these is needed, so each is really checked
        assert unknown_addresses(script, tuple(x for x in allowed if x != one), page=False), one
    for old, new in (('"<-loopback>;127.0.0.1"', '"<-loopback>;127.0.0.1;10.0.0.1"'),
                     ('"<-loopback>;127.0.0.1"', '"<-loopback>;127.0.0.1,outside.test"'),
                     ("EXCLUDE 127.0.0.1", "EXCLUDE 127.0.0.2"), ("const out = [];", 'const out = ["outside.test"];'),
                     ("const out = [];", "const out = [`outside.test`];"),
                     ("const out = [];", "const out = ['http://outside.test'];")):
        assert script.count(old) == 1 and unknown_addresses(script.replace(old, new), allowed, page=False), new


def test_only_the_listener_is_let_through_when_a_protection_is_open():
    opened = open_rules(G.RULES, 50123)
    was, now = ({d.split()[0]: d.split()[1:] for d in r.split(";")} for r in (G.RULES, opened))
    here = {"http://127.0.0.1:50123", "ws://127.0.0.1:50123"}
    for name in was:
        new = set(now[name]) - set(was[name])
        assert new <= here and bool(new) == (name in ("script-src", "style-src", "img-src", "connect-src",
                                                      "frame-src")), name
    assert was.keys() == now.keys() and now["frame-src"] == ["http://127.0.0.1:50123"]
    for name, (line, text) in LINES.items():
        assert len(re.findall(line, PRODUCT)) == 1, name
    assert LINES["browser-settings"][1].count("127.0.0.1") == 2 and "MAP * ~NOTFOUND" in LINES["browser-settings"][1]


def test_the_built_page_has_exactly_these_rules():
    html = G._html({"id": "x", "frame0": 0, "frames": 60}, L.frame(VERTICAL))
    assert html.count("Content-Security-Policy") == 1
    assert f'<meta http-equiv="Content-Security-Policy" content="{G.RULES}">' in html
    assert html.index("Content-Security-Policy") < min(html.index("<script"), html.index("<style"))


def planned_settings(script: str) -> subprocess.CompletedProcess:
    """Runs only the part of the script before the browser would open. It ends there, with the planned settings."""
    head, rest = script.split("// launch\n")
    assert "puppeteer.launch(" not in head and "puppeteer.launch(" in rest
    job = {"engine": str(atlas.ENGINE), "closed": 50999}
    return subprocess.run([T.node(), "--input-type=module", "-e",
                           head + "process.stdout.write(JSON.stringify([...planned]));"],
                          input=json.dumps(job), capture_output=True, text=True, timeout=60)


def test_the_final_browser_settings_have_no_conflict():
    """No browser opens here: this is what Puppeteer adds to our settings, before it starts one."""
    for script, opened in ((PRODUCT, False), (script_for(set(), ONE), True)):
        done = planned_settings(script)
        assert done.returncode == 0, done.stderr[-800:]
        assert outside_protected(dict(json.loads(done.stdout))) == ("open" if opened else "blocked")


@pytest.mark.parametrize("key, value", [
    ("--proxy-server", "direct:"), ("--proxy-server", "http://127.0.0.2:80"), ("--proxy-bypass-list", ""),
    ("--proxy-bypass-list", "127.0.0.1"), ("--proxy-bypass-list", "<-loopback>;127.0.0.1;127.0.0.2"),
    ("--host-resolver-rules", "MAP * ~NOTFOUND, EXCLUDE *"), ("--host-resolver-rules", ""), ("--no-pings", None),
    ("--dns-prefetch-disable", None), ("--disable-background-networking", None), ("--no-proxy-server", ""),
    ("--proxy-pac-url", "x"), ("--force-webrtc-ip-handling-policy", "default")])
def test_weaker_outside_protection_is_refused_before_a_browser_opens(key, value):
    """The two allowed forms of the settings for 127.0.0.1 must also go together."""
    done = planned_settings(PRODUCT)
    given = dict(json.loads(done.stdout))
    assert outside_protected(given) == "blocked"
    changed = {**given, key: value} if value is not None else {k: v for k, v in given.items() if k != key}
    with pytest.raises((AssertionError, KeyError)):
        outside_protected(changed)
    with pytest.raises(AssertionError):
        outside_protected({**given, "--proxy-bypass-list": "<-loopback>;127.0.0.1"})


@pytest.mark.parametrize("more, says", [
    ('"--proxy-bypass-list=*"', "--proxy-bypass-list is both"), ('"--proxy-server=direct:"', "--proxy-server is both"),
    ('"--host-resolver-rules=MAP x y"', "--host-resolver-rules is both"),
    ('"--force-webrtc-ip-handling-policy=default"', "--force-webrtc-ip-handling-policy is both")])
def test_a_setting_that_would_replace_another_stops_before_a_browser_opens(more, says):
    for old, new in (('const ARGS = ["--no-sandbox",', f'const ARGS = [{more}, "--no-sandbox",'),
                     ("disable_non_proxied_udp\"];", f"disable_non_proxied_udp\", {more}];")):
        assert PRODUCT.count(old) == 1
        done = planned_settings(PRODUCT.replace(old, new))
        assert done.returncode != 0 and says in done.stderr, done.stderr[-400:]


@render_test
def test_a_good_page_loads_with_its_own_rules_on(tmp_path):
    assert Q.probe(build(tmp_path), [0])[0]["broken"] == []
