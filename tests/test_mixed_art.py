"""The mixed format's drawing library: same request, same pixels, and measurements the layout can trust.

The checks over the whole catalogue are slow, so they only run with TFS_RENDER_TESTS=1:

    TFS_RENDER_TESTS=1 python -m pytest -q tests/test_mixed_art.py
"""
from __future__ import annotations

import ast
import colorsys
import dataclasses
import itertools
import json
import os
import re
import subprocess
import sys
import zlib
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw
from scipy import ndimage

from tfs.media.mixed import library
from tfs.media.mixed.art import heads, ink, paper, people, places, props, source, stage
from tfs.media.mixed.library import VISIBLE, Piece, Req, catalogue, make, piece_id

ROOT = Path(__file__).resolve().parents[1]
MIXED = ROOT / "src" / "tfs" / "media" / "mixed"
slow = pytest.mark.skipif(os.environ.get("TFS_RENDER_TESTS") != "1", reason="slow art test: set TFS_RENDER_TESTS=1")
CHARACTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789₱Ññ.,!?'\"‘’“”:;-()%&/+#"
LADY = {"gender": "woman", "hair": "ponytail", "age": "adult", "build": "average", "clothes": "blouse", "body": "desk"}


@pytest.fixture(scope="module")
def out(tmp_path_factory) -> Path:
    """One folder for the whole module, so a piece is drawn once and shared between tests."""
    return tmp_path_factory.mktemp("pieces")


def pixels(out: Path, piece: Piece, k: int = 0) -> np.ndarray:
    return np.asarray(Image.open(out / piece.files[k]))


def outline(out: Path, piece: Piece, k: int = 0) -> np.ndarray:
    px = pixels(out, piece, k)
    return px[..., 3] if px.shape[2] == 4 else np.full(px.shape[:2], 255, np.uint8)


# What a person reads on each piece. Written down by looking at the drawings, never taken from the code. A piece that
# is not listed here has no words.
WORDS = {"prop.id": ("SAMPLE",), "prop.cash": ("₱",), "prop.coin": ("₱",), "prop.piggy": ("₱",),
         "prop.wallet": ("₱",), "prop.question": ("?",), "prop.warning": ("!",)}
SHAPED = ("prop.question", "prop.warning")                                  # signs drawn as shapes, not set in type
HELD_WORDS = {"id": ("SAMPLE",), "cash": ("₱",)}


def words_for(name: str, params: dict) -> tuple[str, ...]:
    if name == "letters":
        return tuple(params["text"].split())
    if name == "person":
        return HELD_WORDS.get(params.get("item"), ()) if params.get("pose") == "hold" else ()
    return WORDS.get(name, ())


@contextmanager
def typing():
    """Everything set in type while this is open, seen inside Pillow, so no drawing code can go round it."""
    typed: list[str] = []

    def spy(real):
        def call(self, xy, text, *args, **kwargs):
            typed.append(str(text))
            return real(self, xy, text, *args, **kwargs)
        return call

    with pytest.MonkeyPatch.context() as m:
        for name in ("text", "multiline_text"):
            m.setattr(ImageDraw.ImageDraw, name, spy(getattr(ImageDraw.ImageDraw, name)))
        yield typed


def check_listed(typed: list[str], words: tuple[str, ...]) -> None:
    """Every character that was set in type is on the list, and the list has no others."""
    assert Counter("".join("".join(typed).split())) == Counter("".join(words)), (typed, words)


def marks_for(name: str, full: dict) -> tuple[str, ...]:
    """The marks each piece should have, written down apart from the code. `full` is its settings, defaults
    included. Anything that is not here has none."""
    if name == "paper.page":
        return ("decoration",) if full["news"] else ("source_page",) if full["colour"] == "cream" else ()
    if name == "person":
        held = full.get("item") if full["pose"] == "hold" else None
        return (("money",) if held == "cash" else ()) + (("id_tag",) if held == "id" or full["tag"] != "none" else ())
    return {"source.card": ("source_card",), "source.label": ("source_label",), "prop.id": ("id_tag",),
            **dict.fromkeys(("letters", "paper.turn", "paper.news", "paper.strip", "paper.tape", "paper.pin",
                             "doc.sheet"), ("decoration",)),
            **dict.fromkeys((f"prop.{p}" for p in "coin coins cash piggy wallet bank_card".split()), ("money",))
            }.get(name, ())


def listed_marks(entry: dict, params: dict) -> tuple[str, ...]:
    """The marks of a request, worked out from nothing but the catalogue, as the layout and the checks will."""
    full = entry["defaults"] | params
    found = {m for rule in entry["marks"] if all(k in full and full[k] in v for k, v in rule["when"].items())
             for m in rule["marks"]}
    return tuple(m for m in library.MARKS if m in found)


def check_marks(name: str, params: dict, piece: Piece) -> None:
    entry = catalogue()[name]
    assert piece.marks == listed_marks(entry, params) == marks_for(name, entry["defaults"] | params), (name, params)


def fits(spec, value) -> bool:
    """Whether a value is allowed, by the catalogue's own description."""
    if isinstance(spec, list):
        return any(value == v and type(value) is type(v) for v in spec)
    if spec["type"] == "int":
        return type(value) is int and spec["min"] <= value <= spec["max"]
    return isinstance(value, str) and (spec["type"] != "each" or all(v in spec["values"] for v in value.split()))


def check_settings(name: str, params: dict, settings: tuple) -> None:
    """Every setting is there, nothing that was asked for has changed, and every value is one the catalogue allows."""
    entry, found = catalogue()[name], dict(settings)
    assert [k for k, _ in settings] == sorted({*entry["params"], *entry["picks"]}), name
    for key, value in (entry["defaults"] | params).items():
        assert found[key] == value and type(found[key]) is type(value), (name, key)
    for key, value in found.items():
        if key in params or key in entry["defaults"]:
            assert fits(entry["params"][key], value), (name, key, value)
        elif key in entry["picks"]:
            assert fits(entry["picks"][key]["values"], value), (name, key, value)
        else:                       # only what a person holds is neither a default nor picked: a form, or nothing
            assert (name, key) == ("person", "item") and value == ("form" if found["pose"] == "hold" else None)
    if name == "letters":
        n = len(found["text"].replace(" ", ""))
        assert len(found["papers"].split()) == len(found["faces"].split()) == n


def check_words(name: str, params: dict, folder: Path, seed: int = 11) -> Piece:
    """Draw a piece from scratch and check its marks, its settings and its words, against what it should say and
    against the type set in it."""
    with typing() as typed:
        piece = make(Req(name, params, seed), folder)
    assert piece.words == words_for(name, params), (name, params)
    check_listed(typed, () if name in SHAPED else piece.words)
    check_marks(name, params, piece)
    check_settings(name, params, piece.settings)
    return piece


def check_piece(out: Path, piece: Piece, bleeds: str = "") -> None:
    """What must hold for every piece: its size, its ink box, its boxes and points, and no edge cut off by the
    picture, except the ones that are meant to run off the frame (`bleeds`: t, r, b, l)."""
    alpha = outline(out, piece)
    for side, line in {"t": alpha[0], "r": alpha[:, -1], "b": alpha[-1], "l": alpha[:, 0]}.items():
        assert side in bleeds or line.max() < 16, f"the picture cuts off the {side} edge"
    for k in range(len(piece.files)):
        alpha = outline(out, piece, k)
        assert alpha.shape == (piece.h, piece.w)
        rows, cols = (np.flatnonzero((alpha >= VISIBLE).any(axis)) for axis in (1, 0))
        assert piece.ink == (cols[0], rows[0], cols[-1] + 1, rows[-1] + 1)
    for x0, y0, x1, y1 in (*piece.faces, *((piece.text,) if piece.text else ())):
        assert piece.ink[0] <= x0 < x1 <= piece.ink[2] and piece.ink[1] <= y0 < y1 <= piece.ink[3]
    if piece.text:
        x0, y0, x1, y1 = piece.text
        assert alpha[y0:y1, x0:x1].min() == 255, "a text area must be paper all over"
        grey = np.asarray(Image.open(out / piece.files[0]).convert("L"), np.float32)[y0:y1, x0:x1]
        assert np.abs(grey - np.median(grey)).max() < 70, "a text area must have nothing drawn in it"
    assert {"top", "base"} <= set(piece.anchors)
    assert all(0 <= x <= piece.w and 0 <= y <= piece.h for x, y in piece.anchors.values())


def check_solid(alpha: np.ndarray, edge: int = 6) -> None:
    """No see-through part: only the rim and its shadow may be soft, and there are no holes."""
    body = alpha > 200
    assert not (ndimage.binary_fill_holes(body) & ~body).any()
    inside = ndimage.binary_erosion(body, iterations=edge, border_value=1)
    assert alpha[inside].min() == 255


# ------------------------------------------------------------ the same request gives the same pixels
@pytest.mark.parametrize("name, params", [("person", LADY), ("prop.coin", {}), ("doc.sheet", {"w": 260, "h": 220}),
                                          ("paper.news", {"w": 260, "h": 240}),
                                          ("letters", {"text": "Ok?", "size": 60})])
def test_same_request_same_bytes_and_another_seed_differs(out, tmp_path, name, params):
    a, b = make(Req(name, params, 7), out), make(Req(name, dict(reversed(params.items())), 7), tmp_path)
    assert a == b
    assert [(out / f).read_bytes() for f in a.files] == [(tmp_path / f).read_bytes() for f in b.files]
    other = make(Req(name, params, 8), tmp_path)
    assert other.id != a.id
    assert (tmp_path / other.files[0]).read_bytes() != (out / a.files[0]).read_bytes()


def test_a_fresh_process_draws_the_same_pixels(out, tmp_path):
    here = make(Req("prop.coin", {}, 7), out)
    code = ("import sys; from pathlib import Path; from tfs.media.mixed.library import Req, make;"
            "print(make(Req('prop.coin', {}, 7), Path(sys.argv[1])).files[0])")
    env = os.environ | {"PYTHONPATH": str(ROOT / "src"), "PYTHONHASHSEED": "123"}
    name = subprocess.run([sys.executable, "-c", code, str(tmp_path)], env=env, capture_output=True, text=True,
                          check=True).stdout.strip()
    assert (tmp_path / name).read_bytes() == (out / here.files[0]).read_bytes()


def test_hand_drawn_pieces_have_three_different_drawings_on_one_cut_out(out):
    piece = make(Req("prop.coin", {}, 7), out)
    assert len(piece.files) == 3
    a, b, c = (pixels(out, piece, k) for k in range(3))
    assert (a != b).any() and (b != c).any() and (a != c).any()
    assert (a[..., 3] == b[..., 3]).all() and (b[..., 3] == c[..., 3]).all()
    assert len(make(Req("doc.sheet", {"w": 260, "h": 220}, 7), out).files) == 1


# ------------------------------------------------------------ people
def check_moods(out: Path, who: dict, moods, seed: int) -> None:
    first, *rest = [make(Req("person", who | {"mood": m}, seed), out) for m in moods]
    x0, y0, x1, y1 = first.faces[0]                        # the head: any other boxes are hair, a scarf or a hand
    for other in rest:
        assert (other.w, other.h, other.anchors, other.faces) == (first.w, first.h, first.anchors, first.faces)
        for k in range(3):
            same = (pixels(out, first, k) == pixels(out, other, k)).all(axis=2)
            assert not same[y0:y1, x0:x1].all(), "the face must change"
            same[y0:y1, x0:x1] = True
            assert same.all(), "nothing outside the head may change"


def test_moods_only_change_the_head(out):
    check_moods(out, LADY, ("deadpan", "shock", "done"), 7)


@slow
@pytest.mark.parametrize("who", [LADY, {"age": "child", "build": "slim", "gender": "man", "pose": "hold",
                                        "item": "envelope"},
                                 {"work": "farmer", "pose": "think", "side": "left"},
                                 {"hijab": "teal", "pose": "raise"},
                                 {"age": "elder", "hair": "receding", "gender": "man", "pose": "point"}])
def test_every_mood_lines_up(out, who):
    check_moods(out, who, people.MOODS, 3)


ARMS = [(pose, arm) for pose, arm in itertools.product(people.POSES, people.PARAMS["arm"])
        if pose in ("hold", "point") or arm == "mid"]


def arm_request(i: int, pose: str, arm: str, clothes: str) -> dict:
    """One pose and one kind of sleeve, with the body, side and lean changing from one request to the next."""
    p = {"pose": pose, "clothes": clothes, "build": list(people.BUILDS)[i % 3], "side": ("left", "right")[i % 2],
         "lean": people.PARAMS["lean"][i % 3], "body": ("full", "desk")[i // 2 % 2],
         "age": "adult" if clothes in ("scrubs", "robe", "barong", "uniform") else list(people.AGES)[i % 4]}
    return p | ({"arm": arm} if pose in ("hold", "point") else {})


def arm_fault(owner: np.ndarray, joints: np.ndarray, thick: float) -> str | None:
    """What is wrong with an arm, if anything. `owner` says which part is on top at each pixel, so the rim, the shadow
    and the body's own outline cannot hide a gap. From shoulder to elbow to wrist to hand, the arm must be the thing
    you see, as one band at least `thick` px wide, and the elbow must bend enough to tell its two halves apart."""
    arm = np.isin(owner, (people.ARM, people.HAND))
    shoulder, elbow, wrist = joints
    a, b = shoulder - elbow, wrist - elbow
    bend = np.degrees(np.arccos(a @ b / np.hypot(*a) / np.hypot(*b)))
    if bend < 14:
        return f"the elbow only bends {bend:.0f} degrees, so the forearm hides the upper arm"
    for name, p, q, start in (("upper arm", shoulder, elbow, .12), ("forearm", elbow, wrist, 0)):
        for t in np.linspace(start, 1, 40):
            x, y = np.round(p + (q - p) * t).astype(int)
            if not arm[y, x]:
                return f"the {name} is hidden or broken {t:.0%} of the way along"
    band, _ = ndimage.label(ndimage.distance_transform_edt(arm) > thick / 2)
    ends = [band[int(y), int(x)] for x, y in (shoulder + (elbow - shoulder) * .3, elbow, wrist)]
    return None if ends[0] and len(set(ends)) == 1 else "the arm is not one unbroken band from shoulder to hand"


def check_arm(i: int, params: dict) -> people.Figure:
    fig = people.figure(params, i)
    fig.draw("kind")
    owner, k = fig.c.owner, fig.who.half / 280
    if params["pose"] == "rest":                                          # both arms hang from the shoulder
        for part, side in ((people.ARM, fig.sd), (people.OTHER_ARM, -fig.sd)):
            low = 470 if params["body"] == "full" else 600
            for y in range(170, low, 20):
                x, yy = fig.b([(side * .835, y)])[0].round().astype(int)
                assert owner[yy, x] == part, (params, side, y)
        return fig
    assert (fault := arm_fault(owner, fig.arm, 26 * k)) is None, (params, fault)
    hx, hy = ((fig.arm[2] + [0, -10]).round().astype(int) if params["pose"] == "hold" else fig.hand)
    assert owner[hy, hx] in (people.ARM, people.HAND), (params, "the hand is covered")
    mouth = fig.head.at([(x, 106) for x in (-44, 0, 50)] + [(x, 4) for x in (-96, -52, 60, 104)])
    for x, y in mouth.round().astype(int):
        assert owner[y, x] == people.HEAD, (params, "something covers the mouth or the eyes")
    return fig


@pytest.mark.parametrize("pose, arm", ARMS)
@pytest.mark.parametrize("clothes", ["tee", "shirt"])
def test_the_whole_arm_shows_from_shoulder_to_hand(pose, arm, clothes):
    i = ARMS.index((pose, arm)) * 2 + (clothes == "shirt")
    check_arm(i, arm_request(i, pose, arm, clothes))


@slow
@pytest.mark.parametrize("clothes", people.CLOTHES)
def test_the_whole_arm_shows_in_all_clothes_and_bodies(clothes):
    for i, (pose, arm) in enumerate(ARMS):
        n = i + people.CLOTHES.index(clothes)
        check_arm(n, arm_request(n, pose, arm, clothes))
    for n, (build, age, side) in enumerate(itertools.product(people.BUILDS, people.AGES, ("left", "right"))):
        params = {"pose": "think", "clothes": clothes, "build": build, "age": age, "side": side, "body": "full"}
        if not people.blocked(people.DEFAULTS | params):
            check_arm(n, params)


@pytest.mark.parametrize("joint, t", [(0, .5), (0, .9), (1, .4), (1, .8)])
def test_the_arm_check_catches_a_broken_arm(joint, t):
    """Cut the arm in four places, as a wrongly layered body would, and check that each cut is noticed."""
    params = {"pose": "think", "clothes": "tee", "build": "average", "age": "adult"}
    fig = people.figure(params, 3)
    fig.draw("kind")
    assert arm_fault(fig.c.owner, fig.arm, 26) is None
    x, y = fig.along(joint, joint + 1, t).round().astype(int)
    cut = fig.c.owner[y - 5:y + 6, x - 80:x + 81]
    assert np.isin(cut, (people.ARM, people.HAND)).any(), "the cut must go through the arm"
    cut[:] = people.BODY
    assert re.search("hidden or broken|not one unbroken band", arm_fault(fig.c.owner, fig.arm, 26) or "")
    straight = np.array([fig.arm[0], fig.arm[1], fig.arm[0] + [1, 1]])
    assert "bends" in arm_fault(np.full_like(fig.c.owner, people.ARM), straight, 26)


def check_face_boxes(params: dict, seed: int) -> None:
    """Hair, hats, scarves and a hand at the chin are all inside the boxes that nothing may cover."""
    c, meta = people.draw(params, seed)
    open_to_cover = np.isin(c.owner, (people.HEAD, people.HAND))
    for x0, y0, x1, y1 in meta["faces"]:
        assert 0 <= x0 < x1 <= c.w and 0 <= y0 < y1 <= c.h
        open_to_cover[y0:y1, x0:x1] = False
    left = ndimage.binary_opening(open_to_cover, iterations=2)
    assert not left.any(), (params, "something that must stay clear is outside the face boxes")


@pytest.mark.parametrize("params", [{"hair": "ponytail", "gender": "woman", "lean": "right"},
                                    {"hair": "long", "gender": "woman"},
                                    {"hijab": "teal", "lean": "left"}, {"work": "farmer", "pose": "think"}])
def test_face_boxes_hold_everything_that_must_stay_clear(params):
    check_face_boxes(params, 5)


SCARF_POSES = [("rest", None), ("raise", None), ("think", None),
               *itertools.product(("hold", "point"), people.PARAMS["arm"])]


def check_scarf(params: dict, seed: int) -> None:
    """Nothing but the forearm and fist of someone thinking may be in front of a scarf once it is drawn."""
    seen, real = [], heads.Head.hijab_wrap
    with pytest.MonkeyPatch.context() as m:
        m.setattr(heads.Head, "hijab_wrap", lambda self: (real(self), seen.append(self.c.owner == people.HEAD))[0])
        fig = people.figure(params, seed)
        fig.draw("kind")
    assert len(seen) == 1 and fig.who.face.hijab
    scarf = ndimage.binary_erosion(seen[0], iterations=4)
    scarf[:fig.head.box[3]] = False
    assert scarf.sum() > 2000, "the part of the scarf below the face must be found"
    y, x = np.nonzero(scarf & (fig.c.owner == people.ARM))
    if params["pose"] != "think":
        assert not len(x), (params, "an arm is drawn over the scarf")
        return
    (ex, ey), (wx, wy) = fig.arm[1], fig.arm[2]
    t = np.clip(((x - ex) * (wx - ex) + (y - ey) * (wy - ey)) / ((wx - ex) ** 2 + (wy - ey) ** 2), 0, 1)
    far = np.hypot(x - ex - t * (wx - ex), y - ey - t * (wy - ey))
    assert far.max(initial=0) < 72 * fig.who.half / 280, (params, "the upper arm is drawn over the scarf")


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("lean", ["none", "left", "right"])
def test_a_scarf_falls_over_the_upper_arm(side, lean):
    check_scarf({"hijab": "rose", "pose": "think", "side": side, "lean": lean, "age": "adult", "clothes": "shirt"}, 4)


@slow
@pytest.mark.parametrize("shape", list(heads.FACES))
def test_a_scarf_falls_over_the_arm_for_every_head_side_arm_and_lean(shape):
    for i, ((pose, arm), side, lean) in enumerate(itertools.product(SCARF_POSES, ("left", "right"),
                                                                    people.PARAMS["lean"])):
        params = {"hijab": list(people.HIJAB)[i % 5], "pose": pose, "side": side, "lean": lean, "face_shape": shape,
                  "age": list(people.AGES)[i % 4], "build": list(people.BUILDS)[i // 4 % 3],
                  "clothes": ("shirt", "tee", "hoodie", "cardigan")[i // 2 % 4]} | ({"arm": arm} if arm else {})
        assert people.choose(params, i)["face_shape"] == shape
        check_scarf(params, i)


def elbow_edges(clothes: str, skin: str) -> int:
    """How many lighter edges are drawn near the elbow of someone thinking."""
    drawn, real = [], ink.Ink.line

    def line(self, pts, width=6.0, taper=(8, 14), smooth=True, colour=None):
        if self.who == people.ARM and colour in heads.GLOW.values():
            drawn.append(np.asarray(pts).mean(0))
        return real(self, pts, width, taper, smooth, colour)

    fig = people.figure({"pose": "think", "skin": skin, "clothes": clothes, "age": "adult"}, 4)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(ink.Ink, "line", line)
        fig.draw("kind")
    return sum(np.hypot(*(q - fig.arm[1])) < 120 * fig.who.half / 280 for q in drawn)


def check_elbow(clothes: str, skin: str) -> None:
    """Only a crease on dark skin has the lighter edge. On a sleeve, it would be a mark the colour of skin."""
    expected = int(clothes in people.SHORT_SLEEVES and skin in heads.GLOW)
    assert elbow_edges(clothes, skin) == expected, (clothes, skin)


@pytest.mark.parametrize("clothes, skin", [("shirt", "deep"), ("shirt", "brown"), ("tee", "deep"), ("tee", "tan")])
def test_only_lines_on_skin_have_the_lighter_edge(clothes, skin):
    check_elbow(clothes, skin)


@slow
@pytest.mark.parametrize("clothes", people.CLOTHES)
def test_only_lines_on_skin_have_the_lighter_edge_for_every_sleeve_and_skin(clothes):
    for skin in heads.SKINS:
        check_elbow(clothes, skin)


def sample_shown(params: dict, seed: int) -> float:
    """How much of the word SAMPLE can still be seen on an ID that someone holds, from 0 to 1."""
    marked, real = [], ink.Ink._mark
    with pytest.MonkeyPatch.context() as m:
        m.setattr(ink.Ink, "_mark", lambda self, one, sl, mask: (marked.append((one.text, int((mask > .2).sum()))),
                                                               real(self, one, sl, mask))[1])
        fig = people.figure({"pose": "hold", "item": "id"} | params, seed)
        fig.draw("kind")
    assert [text for text, _ in marked] == ["SAMPLE"]
    return int((fig.c.label == 1).sum()) / marked[0][1]


def check_sample(params: dict, seed: int) -> None:
    shown = sample_shown(params, seed)
    assert shown > .97, (params, f"only {shown:.0%} of SAMPLE shows")


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("arm", people.PARAMS["arm"])
def test_the_word_sample_shows_on_a_held_id(arm, side):
    check_sample({"arm": arm, "side": side, "age": "adult", "build": "average"}, 5)


@slow
def test_the_word_sample_shows_on_every_held_id():
    for i, (arm, side, build, age) in enumerate(itertools.product(people.PARAMS["arm"], ("left", "right"),
                                                                  people.BUILDS, people.AGES)):
        check_sample({"arm": arm, "side": side, "build": build, "age": age, "lean": people.PARAMS["lean"][i % 3],
                      "clothes": ("tee", "hoodie")[i // 3 % 2]}, i)


def test_hiding_part_of_the_word_sample_is_caught_and_hiding_the_card_beside_it_is_not(monkeypatch):
    """The same size of patch is drawn twice: over part of the word, where it must fail, and over the portrait beside
    it, where the word still shows in full and it must pass."""
    params, real, covered = {"arm": "mid", "side": "right", "age": "adult",
                             "build": "average"}, people.Figure._clothes, []
    check_sample(params, 5)

    def cover(shift: float):
        def clothes(self):
            real(self)
            y, x = np.nonzero(self.c.label == 1)
            wide = x.max() - x.min()
            left, right = x.min() - wide * shift, x.min() - wide * shift + wide * .3
            before = self.c.paint.copy()
            self.c.fill(ink.box(left, y.min() - 4, right, y.max() + 4), "#8899AA", 0, 0)
            covered.append(int((self.c.paint != before).any(axis=2).sum()))
        return clothes

    monkeypatch.setattr(people.Figure, "_clothes", cover(.75))                     # beside the word
    check_sample(params, 5)
    assert len(covered) == 1 and covered[0] > 300, "the harmless patch must really be there"
    monkeypatch.setattr(people.Figure, "_clothes", cover(0))                       # over its first letters
    with pytest.raises(AssertionError, match=r"only \d+% of SAMPLE shows"):
        check_sample(params, 5)
    assert len(covered) == 2 and covered[1] > 300


def paper_gap(c: ink.Ink) -> int:
    """The biggest closed area of a cut-out with no colour and no ink, in pixels. Only plain paper shows there."""
    solid = (1 - (1 - c.cover) * (1 - c.ink)) > .35
    cut = np.clip((ink.blur(solid.astype(np.float32), 13 * .62) - .045) * 26, 0, 1) > .5
    bare = ndimage.binary_opening(ndimage.binary_fill_holes(cut) & ~solid, iterations=9)        # wider than the rim
    found, n = ndimage.label(bare)
    return int(max(ndimage.sum_labels(np.ones(bare.shape), found, range(1, n + 1)), default=0))


def check_gap(params: dict, seed: int) -> None:
    fig = people.figure(params, seed)
    fig.draw("kind")
    size, most = paper_gap(fig.c), 12000 if params["pose"] == "hold" else 8000
    assert size < most, (params, seed, f"{size} px of plain paper between the head, the arm and the item, limit {most}")


@pytest.mark.parametrize("params", [
    {"hair": "curly", "gender": "woman", "item": "cash", "side": "left"}, {"hair": "bun", "item": "folder"},
    {"hair": "ponytail", "gender": "woman", "item": "folder"}, {"hijab": "teal", "item": "folder"},
    {"work": "engineer", "gender": "woman", "hair": "bun", "build": "slim", "item": "id", "lean": "none"}])
def test_paper_never_fills_the_space_beside_the_head(params):
    check_gap({"pose": "hold", "arm": "high", "age": "adult", "build": "average"} | params, 7)


@pytest.mark.parametrize("params", [
    {"pose": "raise", "hair": "ponytail", "gender": "woman", "side": "right"},
    {"pose": "raise", "hair": "bun", "gender": "woman", "work": "engineer", "side": "right", "build": "slim"},
    {"pose": "raise", "hair": "bob", "gender": "woman", "side": "left", "build": "slim"},
    {"pose": "raise", "hair": "ponytail", "gender": "woman", "side": "left", "age": "child", "lean": "left"},
    {"pose": "point", "arm": "high", "hair": "ponytail", "gender": "woman", "side": "right", "age": "child",
     "build": "slim"}])
def test_paper_never_fills_the_space_beside_a_raised_hand(params):
    check_gap({"age": "adult", "build": "average", "lean": "none"} | params, 7)


@slow
def test_paper_never_fills_the_space_beside_any_raised_hand():
    looks = [*({"hair": h} for h in people.PARAMS["hair"]), {"hijab": "rose"}, *({"work": w} for w in people.HATTED),
             {"work": "engineer", "hair": "bun", "gender": "woman"},
             {"work": "farmer", "hair": "ponytail", "gender": "woman"}]
    poses = ({"pose": "raise"}, {"pose": "point", "arm": "mid"}, {"pose": "point", "arm": "high"})
    for i, (look, pose, side) in enumerate(itertools.product(looks, poses, ("left", "right"))):
        for j, age in enumerate(("adult", "child", "young")):
            params = look | pose | {"side": side, "build": list(people.BUILDS)[(i + j) % 3],
                                    "age": "elder" if look.get("hair") == "receding" else age,
                                    "lean": people.PARAMS["lean"][(i // 2 + j) % 3]}
            if not people.blocked(people.DEFAULTS | params):
                check_gap(params, i)


@slow
def test_paper_never_fills_the_space_beside_any_head():
    looks = [*({"hair": h} for h in people.PARAMS["hair"]), {"hijab": "rose"}, *({"work": w} for w in people.HATTED)]
    for i, (look, arm, side) in enumerate(itertools.product(looks, ("mid", "high"), ("left", "right"))):
        for item in (people.ITEMS[i % 6], people.ITEMS[(i + 3) % 6]):
            params = look | {"pose": "hold", "arm": arm, "side": side, "item": item,
                             "lean": people.PARAMS["lean"][i % 3],
                             "build": list(people.BUILDS)[i // 3 % 3]}
            params["age"] = "elder" if look.get("hair") == "receding" else \
                ("adult", "young", "elder")[i % 3] if "work" in look else list(people.AGES)[i % 4]
            if not people.blocked(people.DEFAULTS | params):
                check_gap(params, i)


def test_a_filled_space_beside_the_head_is_caught(monkeypatch):
    params = {"pose": "hold", "arm": "high", "age": "adult", "build": "average", "hair": "curly", "gender": "woman",
              "item": "cash", "side": "left", "lean": "none"}
    check_gap(params, 7)
    before = people.figure(params, 7).slide
    with monkeypatch.context() as m:
        m.setattr(people, "BESIDE_HEAD", 0)
        assert people.figure(params, 7).slide < before - 20, "the item must really be closer"
        with pytest.raises(AssertionError, match=r"\d+ px of plain paper between the head"):
            check_gap(params, 7)
    # the raised hand: the request and seed that had the gap before the fix
    wave = {"pose": "raise", "hair": "ponytail", "side": "right", "age": "adult", "build": "average", "lean": "none"}
    check_gap(wave, 1)
    good = people.figure(wave, 1)
    good.draw("kind")
    with monkeypatch.context() as m:
        m.setattr(people, "BESIDE_HAND", -200)
        bad = people.figure(wave, 1)
        elbow, wrist, _ = people.ARMS["raise", "mid"]
        assert good.push > 20 and bad.push == 0
        assert np.allclose(bad.arm[1:], bad.b([elbow, wrist])), "the arm must be exactly where it was before the fix"
        assert np.allclose(good.arm[2] - bad.arm[2], [good.push, 0], atol=.01)
        bad.draw("kind")
        wide = min(good.c.w, bad.c.w)
        assert good.c.h == bad.c.h and good.cx == bad.cx
        limb = [np.isin(f.c.owner[:, :wide], (people.ARM, people.HAND)) for f in (good, bad)]
        assert (limb[0] ^ limb[1]).sum() > 5000, "the arm must really have moved in the drawing"
        with pytest.raises(AssertionError, match=r"\d+ px of plain paper .*, limit 8000") as caught:
            check_gap(wave, 1)
        assert int(re.search(r"(\d+) px of plain paper", str(caught.value))[1]) >= 8000


# ------------------------------------------------------------ streets and markets
def test_streets_markets_and_the_stall_front_only_have_quiet_colours():
    tones = (*stage.CLOTH, *stage.CONCRETE, *stage.TIN, *stage.PRODUCE.values(), stage.WEAVE, stage.BAMBOO,
             stage.THATCH, *places.STRIPES["stall"], *places.FRONTS["stall"][1])
    assert len(tones) > 25 and not [c for c in tones if party_like(c)]
    assert catalogue()["front.stall"]["picks"]["stripe_colour"]["values"] == list(places.STRIPES["stall"])


def check_quiet(name: str, layout: str, shape: str, scheme: int) -> None:
    c, _ = places.draw_place(name, "card", shape, layout, 3, scheme)
    share = party_share(c.frames()[0])
    assert share < .02, (name, layout, shape, scheme, f"{share:.1%} looks like a party's colour")


@slow
@pytest.mark.parametrize("name", ["market", "street"])
@pytest.mark.parametrize("layout", places.LAYOUTS)
def test_no_street_or_market_is_drawn_in_party_colours(name, layout):
    for scheme in (0, 1, 2, 3, 4, 13, 27, 59):
        check_quiet(name, layout, ("tall", "wide")[scheme % 2], scheme)


@slow
def test_the_stall_front_is_never_drawn_in_party_colours():
    for design, body, stripe in itertools.product(places.LAYOUTS, places.FRONTS["stall"][1], places.STRIPES["stall"]):
        c, _ = places.draw_front("stall", "wide", design, 3, {"body_colour": body, "stripe_colour": stripe})
        assert party_share(c.frames(rim=0)[0]) < .02, (design, body, stripe)


def test_party_colours_on_a_market_would_be_caught(monkeypatch):
    check_quiet("market", "a", "tall", 0)
    used, real = [], stage.Stage.tarp
    monkeypatch.setattr(stage.Stage, "tarp", lambda self, *args, **kw: (used.append(stage.CLOTH[0]), real(self, *args,
                                                                                                       **kw))[1])
    monkeypatch.setattr(stage, "CLOTH", ("#C8202F",) * 5)
    with pytest.raises(AssertionError, match="looks like a party's colour"):
        check_quiet("market", "a", "tall", 0)
    assert set(used) == {"#C8202F"}


def wire_fault(ts: tuple[float, ...], style: str, shape: str) -> str | None:
    """What is wrong with the wires, if anything. Each end must be on a pole, or past the edge of the picture."""
    c = ink.Ink(*places.SIZES[style, shape], 1)
    st = stage.Stage(c, style == "frame", 0, 0)
    wires, poles = [], []
    with pytest.MonkeyPatch.context() as m:
        m.setattr(ink.Ink, "line", lambda self, pts, *args, **kw: wires.append(np.asarray(pts)))
        m.setattr(stage.Stage, "s", lambda self, pts, *args, **kw: poles.append(np.asarray(pts)))
        st.power_line(ts, st.floor + 60, 500)
    tall = [p for p in poles if np.ptp(p[:, 1]) > 300]
    if len(tall) != len(ts) or len(wires) != 3 * (len(ts) + 1):
        return f"{len(tall)} poles and {len(wires)} wires"
    for wire in wires:
        for x, y in (wire[0], wire[-1]):
            on_pole = any(p[:, 0].min() <= x <= p[:, 0].max() and p[:, 1].min() <= y <= p[:, 1].max() for p in tall)
            if not on_pole and st.x0 - 20 < x < st.x1 + 20:
                return f"a wire ends in mid-air at {x:.0f}, {y:.0f}"
    return None


@pytest.mark.parametrize("style, shape", list(places.SIZES))
def test_every_wire_is_tied_to_a_pole(monkeypatch, style, shape):
    for ts in ((.14,), (.06, .90), (.335, .70), (.36, .74)):
        assert wire_fault(ts, style, shape) is None
    moved = []
    with monkeypatch.context() as m:                             # the poles are drawn 60 px away from their wires
        m.setattr(stage, "tube", lambda pts, *args: (moved.append(1), ink.tube(np.asarray(pts) + [60, 0], *args))[1])
        assert re.fullmatch(r"a wire ends in mid-air at \d+, \d+", wire_fault((.335, .70), style, shape) or "")
    assert len(moved) == 2, "both poles must really have moved"


def test_wires_are_only_drawn_by_the_helper_that_ties_them():
    for name in ("places", "stage"):
        calls = colour_names((MIXED / "art" / f"{name}.py").read_text(encoding="utf-8"))
        assert not calls & {"wires", "awning", "shop"}, name
    assert "power_line" in colour_names((MIXED / "art/places.py").read_text(encoding="utf-8"))


def window_fault(st: stage.Stage) -> str | None:
    """Run the real code of the town at night with the pen lifted, and say what is wrong with its windows, if
    anything. Some must be lit and some dark."""
    glass = []
    with pytest.MonkeyPatch.context() as m:
        for name in ("fill", "dab", "shape", "merge", "line", "outline"):
            m.setattr(ink.Ink, name, lambda self, *args, **kw: None)
        m.setattr(stage.Stage, "rect", lambda self, x, y, w, h, colour, *args, **kw: glass.append(colour))
        places.PLACES["night_street"][0](st)
    lit, dark = glass.count("#FFE3A0"), glass.count("#55617F")
    if lit + dark < 5:
        return f"only {lit + dark} windows"
    return None if lit and dark else "every window is lit" if lit else "every window is dark"


@pytest.mark.parametrize("style, shape", list(places.SIZES))
def test_a_town_at_night_has_lit_and_dark_windows_in_every_colour_set(monkeypatch, style, shape):
    c = ink.Ink(*places.SIZES[style, shape], 1)

    def town(scheme: int) -> stage.Stage:
        return stage.Stage(c, style == "frame", places.LAYOUTS.index("c"), scheme)

    for scheme in range(places.SCHEMES):
        assert window_fault(town(scheme)) is None, scheme
    asked = []
    monkeypatch.setattr(stage.Stage, "light_on", lambda self, x, row, i: (
        asked.append(x), (row * 3 + i * 2 + self.scheme) % 3 > 0)[1])                # the old rule, without x
    assert window_fault(town(0)) == "every window is dark" and len(set(asked)) >= 5
    assert [s for s in range(places.SCHEMES) if window_fault(town(s)) == "every window is dark"] == list(
        range(0, places.SCHEMES, 3))


def strap_fault(params: dict) -> str | None:
    """What is on the shoulders of a uniform, if anything. Apart from the collar, only its two pockets are patches."""
    drawn, real = [], people.Figure.patch
    with pytest.MonkeyPatch.context() as m:
        uniform = people.Figure._uniform

        def watch(self):
            with pytest.MonkeyPatch.context() as inner:
                inner.setattr(people.Figure, "_collar", lambda self, *args: None)
                inner.setattr(people.Figure, "patch", lambda self, pts, *args, **kw: (
                    drawn.append(min(y for _, y in pts)), real(self, pts, *args, **kw))[1])
                uniform(self)

        m.setattr(people.Figure, "_uniform", watch)
        people.figure(params, 3).draw("kind")
    if high := [y for y in drawn if y < 190]:
        return f"{len(high)} patches on the shoulders"
    return None if len(drawn) == 2 else f"{len(drawn)} patches instead of 2 pockets"


@pytest.mark.parametrize("params", [{"work": "police"}, {"clothes": "uniform", "pose": "raise"},
                                    {"work": "police", "pose": "hold", "body": "desk"}])
def test_the_uniform_has_no_shoulder_straps(monkeypatch, params):
    assert strap_fault(params) is None
    added, real = [], people.Figure._uniform

    def with_straps(self):                                                           # as they were before
        real(self)
        for sd in (-1, 1):
            self.patch([(sd * .40, 14), (sd * .46, -2), (sd * .72, 36), (sd * .68, 62)],
                       ink.darker(self.who.colour, .6), width=5)
            added.append(sd)

    monkeypatch.setattr(people.Figure, "_uniform", with_straps)
    assert strap_fault(params) == "2 patches on the shoulders" and added == [-1, 1]


def test_the_students_tie_is_neutral():
    drawn, real = [], people.Figure.patch
    with pytest.MonkeyPatch.context() as m:
        m.setattr(people.Figure, "patch", lambda self, pts, colour, *args, **kw: (drawn.append((len(pts), colour)),
                                                                                  real(self, pts, colour, *args,
                                                                                       **kw))[1])
        fig = people.figure({"work": "student"}, 3)
        tie = []
        m.setattr(people.Figure, "_necktie", lambda self, real_tie=people.Figure._necktie: (
            drawn.clear(), real_tie(self), tie.extend(drawn))[0])
        fig.draw("kind")
    (_, colour), = tie
    h, sat, _ = colorsys.rgb_to_hsv(*ink.rgb(colour).tolist())
    assert sat < .1 and not party_like(colour), colour


def colour_names(source_code: str) -> set[str]:
    """Every function name, call and text in this code, in small letters."""
    tree = ast.parse(source_code)
    return {w.lower() for n in ast.walk(tree) for w in (
        getattr(n, "name", None), getattr(n, "attr", None), getattr(n, "id", None), getattr(n, "arg", None),
        n.value if isinstance(n, ast.Constant) else None) if isinstance(w, str)}


@pytest.mark.parametrize("name", ["ink", "heads", "people", "props"])
def test_no_face_has_blush_a_tongue_or_a_sweat_drop(name):
    """Read in the code, because each was drawn with its own helper or colour. Looking at the faces is still needed."""
    gone = {"blush", "tongue", "#e0675c", "#d8694f", "#9cd3e6"}
    assert colour_names("def f(c):\n    c.blush(1)\n    c.dab(p, '#E0675C')") & gone == {"blush", "#e0675c"}
    found = colour_names((MIXED / "art" / f"{name}.py").read_text(encoding="utf-8")) & gone
    assert not found, f"{name} still has {sorted(found)}"


def hill_loops(pts: np.ndarray) -> bool:
    """Whether the outline of a hill ever goes back on itself across its top."""
    top = pts[pts[:, 1] < 420]
    assert len(top) > 10
    return bool((np.diff(top[:, 0]) <= 0).any())


@pytest.mark.parametrize("wide", [300, 900, 1700])
def test_a_hill_has_no_loop_at_the_top(monkeypatch, wide):
    drawn = []
    c = ink.Ink(1964, 600, 1)
    s = stage.Stage(c, True, 0, 0)
    monkeypatch.setattr(stage.Stage, "s", lambda self, pts, *args, **kwargs: drawn.append(np.asarray(pts)))
    s.hills(((.5, wide / (s.x1 - s.x0), 200),), y=500)
    (pts,) = drawn
    assert not hill_loops(pts)
    a, b, m = s.mid - 850, s.mid + 850, s.mid                          # the old shape of the widest hill
    old = ink.spline([(a - 80, 530), (a, 432), (m - 40, 300), (m + 40, 300), (b, 432), (b + 80, 530)], 10)
    assert hill_loops(old), "the check must catch the loop it was made for"


@slow
def test_face_boxes_hold_every_hair_hat_and_scarf():
    for i, hair in enumerate(people.PARAMS["hair"]):
        check_face_boxes({"hair": hair, "pose": people.POSES[i % 5], "mood": "shock"}, i)
    for i, (work, pose) in enumerate(itertools.product(people.HATTED, ("rest", "think"))):
        check_face_boxes({"work": work, "pose": pose, "lean": people.PARAMS["lean"][i % 3]}, i)
    for i, hijab in enumerate(people.HIJAB):
        check_face_boxes({"hijab": hijab, "pose": people.POSES[i]}, i)


@slow
@pytest.mark.parametrize("who", [*({"hair": h, "gender": "woman"} for h in heads.HAIR_F),
                                 *({"work": w} for w in people.HATTED),
                                 {"hijab": "navy"}, {"skin": "deep", "glasses": "square"},
                                 {"skin": "brown", "glasses": "round"}])
def test_brows_still_show_the_mood(who):
    """Under any fringe, hat or scarf, angry and worried brows are both visible and clearly different."""
    pictures = []
    for mood in ("angry", "worried"):
        fig = people.figure(who | {"age": "adult"}, 4)
        fig.draw(mood)
        for x in (-54, 62):
            spots = fig.head.at([(x + dx, fig.head.brow(-50 + heads.BROWS[mood][int(x > 0)][1])) for dx in (-6, 0, 6)])
            assert max(fig.c.ink[y - 4:y + 5, x2].max() for x2, y in spots.round().astype(int)) > .6, (who, mood)
        (x0, y0), (x1, y1) = fig.head.at([(-104, -100), (112, -36)]).round().astype(int)
        pictures.append(fig.c.ink[min(y0, y1):max(y0, y1), x0:x1])
    assert (np.abs(pictures[0] - pictures[1]) > .5).sum() > 1500


def luminance(colour: str) -> float:
    r, g, b = (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in ink.rgb(colour).tolist())
    return .2126 * r + .7152 * g + .0722 * b


def contrast(a: str, b: str) -> float:
    light, dark = sorted((luminance(a), luminance(b)), reverse=True)
    return (light + .05) / (dark + .05)


def test_lines_on_dark_skin_have_a_lighter_edge_and_the_skin_is_unchanged():
    assert heads.SKINS["brown"][0] == "#B97C50" and heads.SKINS["deep"][0] == "#8F5D3D"
    for name, (skin, _) in heads.SKINS.items():
        black = (luminance(skin) + .05) / (luminance(ink.INK) + .05)
        assert (name in heads.GLOW) == (black < 5.5)
        if name in heads.GLOW:
            edge = luminance(heads.GLOW[name]) + .05
            assert edge / (luminance(ink.INK) + .05) > 5.5 and edge / (luminance(skin) + .05) > 1.5


def check_person(out: Path, piece: Piece, params: dict) -> None:
    assert piece.words == words_for("person", params), params
    check_marks("person", params, piece)
    check_piece(out, piece, "b" if params.get("body") == "desk" else "")
    alpha = outline(out, piece)
    check_solid(alpha)
    _, shapes = ndimage.label(alpha > 200)
    assert shapes == 1, f"{params}: arms, hands and held things must be joined to the body"
    x, y = piece.anchors["base"]
    if params.get("body") == "desk":                      # runs off the bottom, to be hidden behind furniture
        assert y == piece.h - 1 and alpha[-1, x - 60:x + 60].min() == 255
    else:
        shoes = np.flatnonzero((alpha > 200).any(axis=1))[-1]
        assert abs(shoes - y) < 30 and piece.h - shoes > 4
    assert ("hand" in piece.anchors) == (params.get("pose", "rest") != "rest")
    if "hand" in piece.anchors:
        hx, hy = piece.anchors["hand"]
        assert alpha[hy, hx] == 255


@pytest.mark.parametrize("params", [LADY | {"mood": "shock"},
                                    {"pose": "hold", "item": "id", "age": "child", "build": "slim"},
                                    {"pose": "point", "side": "left", "mood": "shock", "clothes": "tee"}])
def test_people_are_whole(out, params):
    check_person(out, make(Req("person", params, 7), out), params)


@slow
@pytest.mark.parametrize("work", people.WORK)
def test_people_in_every_job_and_pose_are_whole(out, work):
    for i, pose in enumerate(people.POSES):
        params = {"work": work, "pose": pose, "side": ("left", "right")[i % 2], "mood": "shock",
                  "body": ("full", "desk")[(i + len(work)) % 2], "lean": people.PARAMS["lean"][i % 3]}
        if pose == "hold":
            params["item"] = next(item for item in people.ITEMS[(i + len(work)) % 6:] + people.ITEMS
                                  if not people.blocked(people.DEFAULTS | params | {"item": item}))
        check_person(out, make(Req("person", params, i * 31 + len(work)), out), params)


@slow
@pytest.mark.parametrize("hair", people.PARAMS["hair"])
def test_people_with_every_hair_and_age_are_whole(out, hair):
    for i, age in enumerate(people.AGES):
        params = {"hair": hair, "age": age, "pose": people.POSES[i + 1], "mood": "shock",
                  "build": ("slim", "broad")[i % 2]}
        if not people.blocked(people.DEFAULTS | params):
            check_person(out, make(Req("person", params, i), out), params)


def test_seeds_make_different_people_and_left_out_choices_stay_put():
    cast = [people.cast({}, seed) for seed in range(60)]
    assert len(set(cast)) == 60
    for part in ("skin", "hair", "shape"):
        assert len({getattr(p.face, part) for p in cast}) >= 4
    assert people.cast({"mood": "shock"}, 5) == people.cast({"mood": "kind"}, 5)
    assert people.cast({"hijab": "teal", "clothes": "tee"}, 5).face.hijab
    assert all(people.cast({"work": w}, s).face.age != "child" for w in people.WORK for s in range(12))


# ------------------------------------------------------------ objects, places and paper
@pytest.mark.parametrize("name, params", [("prop.ladder", {}), ("prop.checklist", {"face": "smug"}),
                                          ("prop.bubble", {}),
                                          ("doc.sheet", {"w": 300, "h": 240}), ("paper.strip", {"w": 300, "h": 90}),
                                          ("paper.block", {"w": 60, "h": 60}), ("paper.dot", {}), ("paper.tape", {}),
                                          ("paper.pin", {})])
def test_pieces_are_solid_and_measured(out, name, params):
    piece = make(Req(name, params, 7), out)
    check_piece(out, piece)
    check_solid(outline(out, piece), 9 if name in ("doc.sheet", "paper.strip") else 6)


def test_a_front_is_opaque_to_its_edges(out):
    piece = make(Req("front.counter", {}, 7), out)
    check_piece(out, piece, "rbl")
    alpha, top = outline(out, piece), piece.anchors["top"][1]
    assert alpha[top + 20:].min() == 255
    assert piece.ink[0] == 0 and piece.ink[2] == piece.w and piece.ink[3] == piece.h


@slow
@pytest.mark.parametrize("name", [n for n in catalogue() if n not in ("person", "letters")])
def test_every_piece_draws_and_is_measured(tmp_path, name):
    params = catalogue()[name]["params"]
    if name.startswith("place."):
        options = [{"layout": a, "style": s, "shape": ("tall", "wide")[(i + j) % 2]}
                   for i, a in enumerate(places.LAYOUTS) for j, s in enumerate(("card", "frame"))]
    else:
        options = [{}] + [{key: value} for key in ("shape", "face", "design") for value in params.get(key, [])]
    for given in options:
        piece = check_words(name, given, tmp_path)
        whole = name == "paper.page" or given.get("style") == "frame"
        check_piece(tmp_path, piece, "trbl" if whole else "rbl" if name.startswith("front.") else "")
        if whole:
            assert outline(tmp_path, piece).min() == 255 and piece.ink == (0, 0, piece.w, piece.h)
        elif not name.startswith("front."):
            check_solid(outline(tmp_path, piece), 14 if name == "paper.turn" else 9)


@slow
@pytest.mark.parametrize("name", [n for n, e in catalogue().items()
                                  if n.startswith("prop.") and "colour" in e["params"]])
def test_every_colour_setting_changes_the_drawing(out, name):
    a, b = (pixels(out, make(Req(name, {"colour": c}, 11), out)) for c in ("teal", "red"))
    assert (np.abs(a.astype(int) - b).max(axis=2) > 60).sum() > 500


def different(a: np.ndarray, b: np.ndarray) -> float:
    """How much of the line drawing differs: the share of inked pixels that only one of the two has."""
    a, b = (ndimage.binary_dilation(v > .5, iterations=4) for v in (a, b))
    return (a ^ b).sum() / (a | b).sum()


@slow
@pytest.mark.parametrize("name", places.PLACES)
def test_the_three_layouts_of_a_place_are_really_different(name):
    for style, shape in (("card", "tall"), ("frame", "wide")):
        lines = [places.draw_place(name, style, shape, layout, 5)[0].ink for layout in places.LAYOUTS]
        for a, b in itertools.combinations(lines, 2):
            assert different(a[20:-20, 20:-20], b[20:-20, 20:-20]) > .6, (name, style, shape)


def test_every_front_has_three_designs():
    for name in ("stall", "bench"):
        lines = [places.draw_front(name, "wide", design, 5)[0].ink[140:] for design in places.LAYOUTS]
        assert all(different(a, b) > .5 for a, b in itertools.combinations(lines, 2)), name


def test_the_seed_picks_the_layout_and_the_design():
    for options, what in ((places.LAYOUTS, "layout"), (places.LAYOUTS, "design")):
        assert {library._pick(options, seed, what) for seed in range(30)} == set(options)


# ------------------------------------------------------------ colours that could look like a party's
def party_hue(h, s, v):
    """Strong red, orange, yellow, green, blue or pink (hue in degrees). Teal, purple, browns and greys are not."""
    red = ((h < 10) | (h > 340)) & (s > .5) & (v > .45)
    orange = (h >= 10) & (h < 42) & (s > .6) & (v > .8)
    yellow = (h >= 42) & (h < 70) & (s > .5) & (v > .75)
    green = (h >= 70) & (h < 165) & (s > .42) & (v > .3)
    blue = (h >= 192) & (h < 258) & (s > .42) & (v > .25)
    pink = (h >= 300) & (h <= 340) & (s > .35) & (v > .6)
    return red | orange | yellow | green | blue | pink


def party_like(colour: str) -> bool:
    h, s, v = colorsys.rgb_to_hsv(*ink.rgb(colour).tolist())
    return bool(party_hue(h * 360, s, v))


def party_share(img: Image.Image) -> float:
    """The share of a picture's pixels that are a strong party-like colour."""
    h, s, v = np.moveaxis(np.asarray(img.convert("RGB").convert("HSV"), np.float32) / 255, 2, 0)
    inside = np.asarray(img.convert("RGBA"))[..., 3] > 250
    return float((party_hue(h * 360, s, v) & inside).sum() / inside.sum())


def test_the_party_colour_rule_knows_the_colours_it_must_catch():
    assert all(map(party_like, ("#C8202F", "#1B4FA0", "#2E9E4F", "#F2C230", "#E87722", "#E85C9A",
                                *props.BRIGHT.values())))
    assert not any(map(party_like, (*props.NEUTRAL.values(), *props.QUIET.values())))
    for colour in props.BRIGHT.values():
        assert party_share(Image.new("RGB", (4, 4), colour)) == 1


def test_an_open_colour_is_never_party_like_whatever_the_seed():
    for name in props.PROPS:
        allowed, quiet = props.colours(name)
        assert not any(party_like(props.COLOURS[c]) for c in quiet)
        assert {library._pick(quiet, seed, "accent") for seed in range(200)} == set(quiet) if quiet else not allowed
    for work, seed in itertools.product(people.WORK, range(150)):
        assert not party_like(people.cast({"work": work}, seed).colour), (work, seed)
    for clothes, seed in itertools.product(people.CLOTHES, range(40)):
        assert not party_like(people.cast({"clothes": clothes}, seed).colour), (clothes, seed)
    for name in catalogue():
        if name.startswith(("paper.", "doc.")) and "colour" in catalogue()[name]["defaults"]:
            assert not party_like(paper.COLOURS.get(catalogue()[name]["defaults"]["colour"], ink.TEAL)), name
    assert not any(map(party_like, places.FRONTS["bench"][1]))


def check_refused(name: str, good: dict, bad: dict, why: str, seed=0) -> None:
    """The good request is accepted. The bad one is refused for its own reason, before anything is drawn."""
    piece_id(Req(name, good))
    with pytest.MonkeyPatch.context() as m:
        m.setattr(library, "listening", lambda: pytest.fail("it must be refused before it is drawn"))
        for ask in (piece_id, lambda req: make(req, Path("never-made"))):
            with pytest.raises(ValueError, match=why):
                ask(Req(name, bad, seed))
    assert not Path("never-made").exists()


@pytest.mark.parametrize("name", props.POLITICAL)
def test_political_props_only_come_in_neutral_colours(name):
    assert catalogue()[f"prop.{name}"]["params"]["colour"] == list(props.NEUTRAL)
    for colour in (*props.QUIET, *props.BRIGHT):
        check_refused(f"prop.{name}", {"colour": "kraft"}, {"colour": colour}, f"colour cannot be '{colour}'")


@pytest.mark.parametrize("who, allowed", [({"work": "police"}, "uniform"), ({"clothes": "uniform"}, "uniform"),
                                          ({"work": "lawmaker"}, "barong"), ({"clothes": "barong"}, "barong")])
def test_official_clothes_only_come_in_neutral_colours(who, allowed):
    for colour in people.COLOURS:
        if colour in people.NEUTRAL_CLOTHES[allowed]:
            assert not party_like(people.cast(who | {"colour": colour}, 1).colour)
        else:
            check_refused("person", who | {"colour": people.NEUTRAL_CLOTHES[allowed][0]}, who | {"colour": colour},
                          "only neutral colours")


@slow
def test_no_political_piece_is_drawn_in_party_colours():
    for name, colour in itertools.product(props.POLITICAL, props.NEUTRAL):
        spec = props.PROPS[name]
        c = ink.Ink(spec.w, spec.h, 3)
        spec.draw(props.Board(c, props.COLOURS[colour]))
        assert party_share(c.frames()[0]) < .03, (name, colour)        # the ID's red SAMPLE is the only strong colour
    for name, layout, shape in itertools.product(places.NEUTRAL, places.LAYOUTS, ("tall", "wide")):
        for seed in (1, 2):
            assert party_share(places.draw_place(name, "card", shape, layout, seed)[0].frames()[0]) < .03, (name,
                                                                                                            layout)
    for design, seed in itertools.product(places.LAYOUTS, range(4)):
        assert party_share(places.draw_front("bench", "wide", design, seed)[0].frames(rim=0)[0]) < .03


# ------------------------------------------------------------ requests that are refused, and ids
def test_every_allowed_pair_of_settings_can_be_drawn_as_asked():
    """No blocked combination is ever picked by the seed, and nothing that was asked for is ever changed."""
    for a, b in itertools.combinations(people.PARAMS, 2):
        for x, y in itertools.product(people.PARAMS[a], people.PARAMS[b]):
            asked = {a: x, b: y}
            if people.blocked(people.DEFAULTS | asked):
                continue
            settled = people.settle(asked, 3)
            assert not people.blocked(settled) and settled | asked == settled, asked
            people.cast(asked, 3)


@pytest.mark.parametrize("good, bad, why", [
    ({"age": "child"}, {"work": "police"}, "children are never shown at work"),
    ({"age": "child"}, {"work": "kasambahay"}, "children are never shown at work"),
    ({"age": "child"}, {"clothes": "uniform"}, "working adults' clothes"),
    ({"gender": "man"}, {"hijab": "teal"}, "worn by women"), ({"hijab": "teal"}, {"hair": "long"}, "covers the hair"),
    ({}, {"item": "id"}, "only works with pose hold"), ({"pose": "point"}, {"item": "id"}, "only works with pose hold"),
    ({}, {"arm": "low"}, "arm only works"), ({"pose": "think"}, {"arm": "high"}, "arm only works"),
    ({}, {"apron": True}, "kasambahay only"), ({"work": "vendor"}, {"apron": False}, "kasambahay only"),
    ({"clothes": "robe"}, {"colour": "teal"}, "robe has one colour"),
    ({"work": "judge"}, {"colour": "teal"}, "robe has one colour"),
    ({"work": "judge"}, {"clothes": "tee"}, "judge always wears robe"),
    ({"work": "lawmaker", "pose": "hold"}, {"item": "cash"}, "accuses them"),
    ({"work": "farmer"}, {"hair": "curly"}, "does not fit under the hat"),
    ({"gender": "woman"}, {"hair": "receding"}, "drawn for older men"),
    ({"work": "vendor"}, {"tag": "lanyard"}, "tag only works with"), ({}, {"tag": "name_tag"}, "tag only works with")])
def test_blocked_combinations_are_refused(good, bad, why):
    check_refused("person", good, good | bad, f"cannot be used: .*{why}")


def test_children_are_only_shown_at_home_or_at_school():
    for work in people.WORK:
        if work in ("none", "student"):
            piece_id(Req("person", {"age": "child", "work": work}))
        else:
            check_refused("person", {"age": "adult"} | ({"work": work} if work != "retiree" else {}),
                          {"age": "child", "work": work}, "children are never shown at work")


def test_the_catalogue_lists_every_blocked_combination():
    """A planner that only reads the catalogue can avoid everything the library refuses."""
    assert len(catalogue()["person"]["blocked"]) == len(people.BLOCKED)
    for name, entry in catalogue().items():
        for rule in entry["blocked"]:
            assert rule["why"] and rule["when"] and all(set(v) <= set(entry["params"][k]) for k,
                                                        v in rule["when"].items())
            values = itertools.product(*rule["when"].values())
            for combo in itertools.islice(values, 12):
                # more than one rule can apply, and the first is the one that is named
                asked = entry["defaults"] | dict(zip(rule["when"], combo))
                whys = [r["why"] for r in entry["blocked"] if all(k in asked and asked[k] in v
                                                                  for k, v in r["when"].items())]
                assert rule["why"] in whys
                check_refused(name, {}, dict(zip(rule["when"], combo)), f"cannot be used: {re.escape(whys[0])}$")
    check_refused("prop.clock", {"design": "alarm", "face": "smug"}, {"design": "wall", "face": "smug"},
                  "no room for a face")


def test_leaving_a_setting_out_is_the_same_as_passing_its_default():
    for name, entry in catalogue().items():
        base = {"text": "OK"} if name == "letters" else {}
        for key, value in entry["defaults"].items():
            assert piece_id(Req(name, base | {key: value})) == piece_id(Req(name, base)), (name, key)
        assert piece_id(Req(name, base | entry["defaults"])) == piece_id(Req(name, base)), name
    hold = {"pose": "hold"}
    assert piece_id(Req("person", hold | {"item": "form"})) == piece_id(Req("person", hold))
    assert piece_id(Req("person", hold | {"item": "id"})) != piece_id(Req("person", hold))


def test_the_version_covers_the_code_the_fonts_and_the_drawing_libraries(tmp_path):
    names = {f.name for f in library.art_files()}
    assert {"library.py", "ink.py", "stage.py", *(f.name for f in ink.FONTS.values())} <= names
    assert {f.name for f in (MIXED / "art").glob("*.py")} <= names
    assert library.ART_VERSION == library.art_version(library.art_files(), library.engines())
    assert len(library.engines()) == 4 and all(v and v != "None" for v in library.engines())
    code, face = tmp_path / "a.py", tmp_path / "f.ttf"
    code.write_bytes(b"x = 1\n")
    face.write_bytes(b"\r\nfont")
    first = library.art_version([code, face], ("1", "2"))
    assert library.art_version([code, face], ("1", "3")) != first
    code.write_bytes(b"x = 1\r\n")
    assert library.art_version([code, face], ("1", "2")) == first, "line endings in code do not matter"
    face.write_bytes(b"\nfont")
    assert library.art_version([code, face], ("1", "2")) != first, "every byte of a font does"
    face.write_bytes(b"\r\nfont")
    code.write_bytes(b"x = 2\n")
    assert library.art_version([code, face], ("1", "2")) != first


@pytest.mark.parametrize("dash", sorted(library.DASHES))
def test_letters_refuse_dashes(dash):
    check_refused("letters", {"text": "A-B"}, {"text": f"A{dash}B"}, "cannot have a dash")


def test_letters_cover_every_character(out):
    for start in range(0, len(CHARACTERS), 16):
        text = CHARACTERS[start:start + 16]
        piece = make(Req("letters", {"text": text, "size": 48}, 7), out)
        check_piece(out, piece)
        assert [f"c{i}" for i in range(len(text))] == [k for k in piece.anchors if re.fullmatch(r"c\d+", k)]
        assert all(outline(out, piece)[y, x] == 255 for k, (x, y) in piece.anchors.items() if k.startswith("c"))
    for ch in CHARACTERS:
        assert any(ink.has_glyph(f, ch) for f in paper.FACES), ch
    assert make(Req("letters", {"text": "A B", "size": 48}, 7),
                out).w > make(Req("letters", {"text": "AB", "size": 48}, 7), out).w


def test_newsprint_words_are_solid_bars_with_no_letters_in_them():
    """Any set of separate marks can be misread as words by chance. Each word must be one shape whose middle is never
    broken, at every size, and nothing in the newsprint may be set in type."""
    rng = np.random.default_rng(3)
    for unit, plain in ((6.5, False), (19.5, True)):
        for _ in range(150):
            width = rng.uniform(1.6, 7) * unit
            im = Image.new("L", (round(width * 8) + 80, round(unit * 24)), 0)
            shape = paper.word_shape(5, unit * 2, width, unit, rng, plain) * 8
            ImageDraw.Draw(im).polygon([tuple(q) for q in shape.tolist()], fill=255)
            bar = np.asarray(im) > 0
            assert ndimage.label(bar)[1] == 1 and not (ndimage.binary_fill_holes(bar) & ~bar).any()
            rows = slice(round((2 - .76) * unit * 8), round((2 - .14) * unit * 8))
            core = bar[rows, 44:round((5 + width) * 8) - 4]
            assert core.all(), "the middle of a word must be solid from end to end"
    source = (MIXED / "art" / "paper.py").read_text(encoding="utf-8")
    news = source[source.index("def word_shape"):source.index("def newsprint")]
    assert ".text(" not in news and "font(" not in news


# ------------------------------------------------------------ the list of words on each piece
@pytest.mark.parametrize("name", WORDS)
def test_props_with_text_list_exactly_that_text(tmp_path, name):
    check_words(name, {}, tmp_path)


@pytest.mark.parametrize("name, params", [("prop.clock", {"design": "wall"}), ("prop.clock", {"face": "smug"}),
                                          ("prop.calendar", {}), ("prop.payslip", {}), ("prop.bank_card", {}),
                                          ("prop.chat", {}), ("doc.sheet", {}), ("paper.news", {"w": 400, "h": 400}),
                                          ("front.counter", {}), ("place.bank", {"layout": "b"})])
def test_a_piece_with_no_text_is_checked_and_has_no_words(tmp_path, name, params):
    assert check_words(name, params, tmp_path).words == ()


@pytest.mark.parametrize("text", ["ENOUGH?", "TWO IDs?", "₱1,250.50 A KILO", "50% NIÑO  ñ!", "A-B", " OK "])
def test_letters_list_their_words_as_spelled(tmp_path, text):
    check_words("letters", {"text": text, "size": 48}, tmp_path)


@pytest.mark.parametrize("item", people.ITEMS)
def test_a_person_lists_the_words_on_what_they_hold(tmp_path, item):
    check_words("person", LADY | {"pose": "hold", "item": item}, tmp_path)


@slow
def test_held_words_are_listed_for_every_arm_and_body(tmp_path):
    for i, (item, arm, build) in enumerate(itertools.product(("id", "cash"), people.PARAMS["arm"], people.BUILDS)):
        check_words("person", {"pose": "hold", "item": item, "arm": arm, "build": build,
                               "age": list(people.AGES)[i % 4], "side": ("left", "right")[i % 2]}, tmp_path)


def test_drawing_a_piece_again_in_the_same_process_lists_the_same_words(tmp_path):
    for name, params in (("prop.id", {}), ("letters", {"text": "OK?", "size": 48})):
        assert check_words(name, params, tmp_path / "a") == check_words(name, params, tmp_path / "b")


def test_text_drawn_without_being_listed_is_caught(tmp_path, monkeypatch):
    """A drawing that sets its own type, behind the helper's back, must not pass as checked."""
    assert check_words("prop.ladder", {}, tmp_path / "before").words == ()
    def sneaky(b: props.Board) -> None:
        b.c.shape(ink.box(40, 40, 380, 200, 12), "#FFFFFF")
        im = Image.new("L", (200, 60), 0)
        ImageDraw.Draw(im).text((4, 50), "PAID", font=ink.font("anton", 40), fill=255, anchor="ls")
        b.c._put((slice(80, 140), slice(60, 260)), np.asarray(im, np.float32) / 255, ink.rgb(ink.RED))

    monkeypatch.setitem(props.PROPS, "ladder", dataclasses.replace(props.PROPS["ladder"], draw=sneaky))
    with typing() as typed:
        piece = make(Req("prop.ladder", {}, 1), tmp_path)
    assert typed == ["PAID"] and piece.words == ()
    with pytest.raises(AssertionError, match="PAID"):
        check_listed(typed, piece.words)
    with pytest.raises(AssertionError, match="PAID"):
        check_words("prop.ladder", {}, tmp_path / "again")


TYPE_CALLS = {"text", "multiline_text", "getmask", "getmask2", "_say"}


def type_calls(source: str) -> set[tuple[str, str]]:
    """(function, call) for everything in this source that can turn characters into a picture or add to the list."""
    def look(node: ast.AST, where: str):
        for n in ast.iter_child_nodes(node):
            inside = n.name if isinstance(n, ast.FunctionDef) else where
            if isinstance(n, ast.Call):
                call = getattr(n.func, "attr", getattr(n.func, "id", ""))
                if call in TYPE_CALLS:
                    yield inside, call
            yield from look(n, inside)
    return set(look(ast.parse(source), "module"))


def test_only_the_listing_helpers_can_set_type():
    assert type_calls("def f(d):\n    d.line((0, 0), 'x')") == set()
    assert type_calls("def f(d):\n    d.multiline_text((0, 0), 'x')") == {("f", "multiline_text")}
    allowed = {"ink.py": {("typeset", "text"), ("typeset", "_say"), ("sign", "_say"), ("has_glyph", "getmask")}}
    for f in [*(MIXED / "art").glob("*.py"), MIXED / "library.py"]:
        source = f.read_text(encoding="utf-8")
        assert type_calls(source) == allowed.get(f.name, set()), f.name
        for fn in (n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef)):
            if any("cache" in ast.unparse(d) for d in fn.decorator_list):
                body = ast.unparse(fn)
                assert not re.search(r"\b(typeset|lettering|sign)\(", body), f"{f.name}: {fn.name} must not be cached"


def said(*steps) -> tuple[str, ...]:
    """The words left on a white card after drawing these steps on it."""
    c = ink.Ink(400, 240, 3)
    with ink.listening() as heard:
        c.shape(ink.box(20, 20, 380, 220, 10), "#FFFFFF")
        for step in steps:
            step(c)
        c.frames()
    return ink.reading_order(heard)


def test_words_that_are_covered_or_trimmed_away_are_left_out():
    def trim(c: ink.Ink) -> None:
        for buffer in (c.cover, c.ink, c.paint):
            buffer[40:200] = 0

    def cover(x0: float):
        return lambda c: c.fill(ink.box(x0, 50, 360, 190), "#DDDDDD")

    for colour in (ink.INK, ink.RED):
        def word(c: ink.Ink, colour: str = colour) -> None:
            c.lettering("PAID", 200, 120, 60, colour, "anton")

        assert said(word) == ("PAID",)
        assert said(word, cover(200)) == ("PAID",), "if any of it shows, all of it is listed"
        assert said(word, cover(40)) == said(word, trim) == ()
        assert said(word, cover(40), word) == ("PAID",), "the one on top still shows"

    def sign(c: ink.Ink) -> None:
        c.sign("!", (ink.box(190, 60, 214, 130), ink.INK), (ink.oval(202, 160, 14), ink.INK))

    assert said(sign) == ("!",) and said(sign, cover(40)) == ()


def test_words_are_in_reading_order_whatever_order_they_are_drawn_in():
    words = said(lambda c: c.lettering("LAST LINE", 200, 188, 30, name="anton"),
                 lambda c: c.lettering("RIGHT", 290, 80, 40, name="anton"),
                 lambda c: c.lettering("LEFT", 110, 84, 40, name="anton"))
    assert words == ("LEFT", "RIGHT", "LAST", "LINE")


def test_listening_always_stops():
    with pytest.raises(RuntimeError), ink.listening():
        raise RuntimeError
    assert ink._SAID.get() is None


def test_a_piece_cannot_look_checked_by_accident():
    given = ("x", ("x.png",), 10, 10, (0, 0, 10, 10))
    for args in (given, (*given, (), None, {}, (), (), ())):          # left out, or passed by position
        with pytest.raises(TypeError):
            Piece(*args)
    checked = {"words": (), "marks": (), "settings": ()}
    for missing in checked:
        with pytest.raises(TypeError):
            Piece(*given, **{k: v for k, v in checked.items() if k != missing})
    for bad in (None, [], "SAMPLE", ("A B",), ("",), (" A",), (1,)):
        with pytest.raises(ValueError):
            Piece(*given, words=bad, marks=(), settings=())
    for bad in (None, [], {}, "ab", ("ab",), (["a", 1],), (("a",),), (("a", 1, 2),), ((1, "a"),), (("", 1),),
                (("a", (1,)),), (("a", {}),), (("b", 1), ("a", 1)), (("a", 1), ("a", 1))):
        with pytest.raises(ValueError):
            Piece(*given, words=(), marks=(), settings=bad)
    for bad in (None, [], "money", ("gold",), (1,), ("money", "money"), ("id_tag", "money"), ("source_highlight",),
                ("source_card", "decoration"), ("source_page", "money"), ("source_card", "source_label")):
        with pytest.raises(ValueError):
            Piece(*given, words=(), marks=bad, settings=())
    fine = Piece(*given, words=("₱", "5"), marks=("money", "id_tag"), settings=(("a", None), ("b", True), ("c", 1.5)))
    assert (fine.words, fine.marks) == (("₱", "5"), ("money", "id_tag"))


def check_it_loads(record: Path, made: Piece) -> dict:
    """Prove that this record is fine as it is, so a later failure can only come from the damage done to it."""
    assert library._cached(record) == made, "the record must load before it is damaged"
    return json.loads(record.read_text(encoding="utf-8"))


@pytest.mark.parametrize("name, params", [("prop.coin", {}), ("prop.ladder", {}),
                                          ("letters", {"text": "₱5 OK?", "size": 48})])
def test_words_stay_the_same_when_saved_and_loaded(tmp_path, monkeypatch, name, params):
    made = check_words(name, params, tmp_path)
    saved = json.loads((tmp_path / f"{made.id}.json").read_text(encoding="utf-8"))
    assert saved["piece"]["words"] == list(made.words)
    monkeypatch.setattr(library, "listening", lambda: pytest.fail("a finished piece was drawn again"))
    assert make(Req(name, params, 11), tmp_path) == made


@pytest.mark.parametrize("broken", ["missing", None, "₱", {}, 0, [1], [""], ["A B"], [], ["FAKE"]])
def test_a_record_with_missing_broken_or_changed_words_is_drawn_again(tmp_path, broken):
    req = Req("prop.coin", {}, 7)
    made = make(req, tmp_path)
    record = tmp_path / f"{made.id}.json"
    # a correct checksum can only hide a change that still looks like a proper list of words
    for new_seal in ((False,) if broken in ([], ["FAKE"]) else (False, True)):
        saved = check_it_loads(record, made)
        if broken == "missing":
            del saved["piece"]["words"]
        else:
            saved["piece"]["words"] = broken
        if new_seal:
            saved["seal"] = library._seal(saved["piece"], saved["bytes"])
        record.write_text(json.dumps(saved), encoding="utf-8")
        assert library._cached(record) is None
        assert make(req, tmp_path) == made and made.words == ("₱",)
        assert json.loads(record.read_text(encoding="utf-8"))["piece"]["words"] == ["₱"]


@pytest.mark.parametrize("broken", ["missing", None, "money", {}, 0, [], [1], ["gold"], ["id_tag"], ["money", "money"],
                                    ["source_card"], ["source_card", "money"]])
@pytest.mark.parametrize("new_seal", [False, True])
def test_a_record_with_missing_broken_or_changed_marks_is_drawn_again(tmp_path, monkeypatch, broken, new_seal):
    """Even with a correct checksum, marks that do not fit the request are never loaded."""
    req = Req("prop.coin", {}, 7)
    made = make(req, tmp_path)
    record = tmp_path / f"{made.id}.json"
    saved = check_it_loads(record, made)
    assert saved["piece"]["marks"] == ["money"]
    if broken == "missing":
        del saved["piece"]["marks"]
    else:
        saved["piece"]["marks"] = broken
    if new_seal:
        saved["seal"] = library._seal(saved["piece"], saved["bytes"])
    record.write_text(json.dumps(saved), encoding="utf-8")
    drawn = []
    monkeypatch.setattr(library, "reading_order", lambda said: drawn.append(1) or ink.reading_order(said))
    assert make(req, tmp_path) == made and made.marks == ("money",) and drawn
    assert json.loads(record.read_text(encoding="utf-8"))["piece"]["marks"] == ["money"]


def test_an_old_record_or_one_from_another_piece_is_drawn_again(tmp_path):
    made = make(Req("prop.coin", {}, 7), tmp_path)
    record = tmp_path / f"{made.id}.json"
    saved, whole = check_it_loads(record, made), record.read_text(encoding="utf-8")
    old = {"piece": {k: v for k, v in saved["piece"].items() if k != "words"}, "bytes": saved["bytes"]}
    record.write_text(json.dumps(old), encoding="utf-8")                # what round 1 wrote
    assert library._cached(record) is None and make(Req("prop.coin", {}, 7), tmp_path) == made
    other = tmp_path / f"{piece_id(Req('prop.ladder', {}, 7))}.json"
    other.write_text(whole, encoding="utf-8")
    assert library._cached(other) is None and make(Req("prop.ladder", {}, 7), tmp_path).words == ()


# ------------------------------------------------------------ the settings that decide what a piece shows
def settings_of(name: str, params: dict, seed: int) -> tuple:
    entry, full = library._check(Req(name, params, seed))
    return library._settings(entry, full, seed)


def requests_for(name: str):
    """The piece as it comes, and with each optional setting asked for."""
    entry, base = catalogue()[name], {"text": "Ok 5!"} if name == "letters" else {}
    yield base
    for key, spec in entry["params"].items():
        if key != "text":
            for value in spec if isinstance(spec, list) else (spec["min"], spec["max"]):
                yield base | ({"pose": "hold"} if key in ("item", "arm") else {"work": "kasambahay"} if key == "apron"
                              else {"work": "office"} if key == "tag" else {}) | {key: value}


@pytest.mark.parametrize("name", catalogue())
def test_settings_are_complete_allowed_and_keep_what_was_asked_for(name):
    drawable = 0
    for params, seed in itertools.product(requests_for(name), (0, 1, 2, 7, 99, 123456)):
        try:
            piece_id(Req(name, params, seed))
        except ValueError:
            continue
        drawable += 1
        settings = settings_of(name, params, seed)
        check_settings(name, params, settings)
        assert settings == settings_of(name, dict(reversed(params.items())), seed), "the same request, the same choices"
        assert json.dumps(settings) == json.dumps(json.loads(json.dumps(settings))), "nothing changes type when saved"
        for key in params:
            assert dict(settings)[key] == params[key]
    assert drawable >= 6


@pytest.mark.parametrize("name", [n for n in catalogue() if n.startswith(("prop.", "place.", "front."))])
def test_every_value_the_seed_can_pick_is_listed_and_can_come_up(name):
    for key, pick in catalogue()[name]["picks"].items():
        seen = {dict(settings_of(name, {}, seed))[key] for seed in range(800)}
        values = pick["values"]
        assert seen == set(values if isinstance(values, list) else range(values["min"], values["max"] + 1)), key
        assert pick["plan"] == (key in catalogue()[name]["params"])


def test_a_person_never_gets_a_value_that_is_not_listed_and_none_means_not_used():
    picks = catalogue()["person"]["picks"]
    assert {k for k, v in picks.items() if not v["plan"]} == set(people.DETAILS)
    seen = {key: set() for key in picks}
    for work, pose, body, seed in itertools.product(people.WORK, people.POSES, ("full", "desk"), range(25)):
        params = {"work": work, "pose": pose, "body": body} | ({"hijab": "teal"} if seed % 5 == 0 else {})
        found = dict(settings_of("person", params, seed))
        check_settings("person", params, tuple(found.items()))
        for key in picks:
            seen[key].add(found[key])
        assert (found["hair"] is None) == (found["hijab"] != "none")
        assert (found["arm"] is None) == (pose not in ("hold", "point"))
        assert (found["apron"] is None) == (work != "kasambahay")
        assert (found["skirt"] is None) == (found["bottom_colour"] is None) == (body == "desk" or
                                                                              found["clothes"] == "robe")
        assert found["clothes_colour"] == people.cast(params, seed).colour
        again = people.choose(found, seed + 1)
        assert again == found, "its own answer gives the same answer back, whatever the seed"
    for key in ("gender", "age", "build", "skin", "hair", "glasses", "colour", "arm", "lean", "apron", "face_shape",
                "nose", "moles", "skirt"):
        assert seen[key] == set(picks[key]["values"]), key
    assert seen["hair_colour"] == set(picks["hair_colour"]["values"])


@contextmanager
def still_pen():
    """Every drawing made while this is open has the same pen wobble, paper grain and re-inking, whatever its seed.
    The seed itself is still there, so a drawing that uses it to choose something still changes."""
    real = ink.Ink.__init__

    def init(self, w, h, seed=0):
        real(self, w, h, seed)
        self.rng = np.random.default_rng(0)

    with pytest.MonkeyPatch.context() as m:
        m.setattr(ink, "subseed", lambda seed, name: zlib.crc32(name.encode()))
        m.setattr(ink.Ink, "__init__", init)
        yield


def check_nothing_else_is_chosen(name: str, params: dict, seed: int = 11) -> None:
    """Draw the same settings with two other seeds. With the pen held still, every pixel, box and point must match.
    A choice that is missing from the settings would change with the seed."""
    entry, _ = library._check(Req(name, params, seed))
    values = {k: v for k, v in settings_of(name, params, seed) if v is not None}
    with still_pen():
        (a, meta_a), (b, meta_b) = (entry.draw(dict(values), other) for other in (1, 2))
    assert len(a) == len(b) and repr(meta_a) == repr(meta_b), (name, params)
    for one, two in zip(a, b):
        assert (np.asarray(one) == np.asarray(two)).all(), (name, params, "something else was picked by the seed")


@pytest.mark.parametrize("name, params", [("person", {}), ("person", {"work": "vendor", "pose": "hold"}),
                                          ("prop.clock", {}), ("prop.jeepney", {}), ("place.market", {}),
                                          ("front.stall", {})])
def test_nothing_else_is_chosen_by_the_seed(name, params):
    check_nothing_else_is_chosen(name, params)


@slow
@pytest.mark.parametrize("name", [n for n in catalogue() if n.startswith(("person", "prop.", "place.", "front."))])
def test_nothing_else_is_chosen_by_the_seed_anywhere(name):
    options = [{}]
    if name == "person":
        options = [{"work": w, "pose": people.POSES[i % 5], "body": ("full", "desk")[i % 2],
                    "mood": next(m for m in people.MOODS[i % 11:] + people.MOODS if not people.blocked(
                        people.DEFAULTS | {"work": w, "mood": m}))}
                   for i, w in enumerate(people.WORK)] + [{"hijab": "teal"}]
    elif name.startswith("place."):
        options = [{"layout": a, "style": s} for a, s in zip(places.LAYOUTS, ("card", "frame", "card"))]
    elif name.startswith("front."):
        options = [{"design": a} for a in places.LAYOUTS]
    elif designs := catalogue()[name]["params"].get("design"):
        options = [{"design": a} for a in designs]
    for i, params in enumerate(options):
        check_nothing_else_is_chosen(name, params, i + 3)


def test_a_choice_left_out_of_the_settings_is_caught(monkeypatch):
    """One hidden choice in each kind of drawing: a person, a prop, a place and a front."""
    spots = []

    def spot(c: ink.Ink, x: float, y: float) -> None:
        if c.seed % 2:
            c.fill(ink.oval(x, y, 4), ink.TEAL)
        spots.append(c.seed % 2)

    nose, ladder, home, front = (heads.Head._nose, props.PROPS["ladder"], places.PLACES["home"], places.draw_front)

    def sneaky_nose(self):
        nose(self)
        spot(self.c, self.x, self.y)

    def sneaky_ladder(b):
        ladder.draw(b)
        spot(b.c, b.c.w / 2, b.c.h / 2)

    def sneaky_home(s):
        home[0](s)
        spot(s.c, s.mid, s.floor)

    def sneaky_front(*args, **kwargs):
        c, meta = front(*args, **kwargs)
        spot(c, c.w / 2, c.h / 2)
        return c, meta

    for name, target, attr, value in (
            ("person", heads.Head, "_nose", sneaky_nose),
            ("prop.ladder", props.PROPS, "ladder", props.Prop(sneaky_ladder, *list(vars(ladder).values())[1:])),
            ("place.home", places.PLACES, "home", (sneaky_home, home[1])),
            ("front.table", places, "draw_front", sneaky_front)):
        check_nothing_else_is_chosen(name, {})
        with pytest.MonkeyPatch.context() as m:
            (m.setitem if isinstance(target, dict) else m.setattr)(target, attr, value)
            with pytest.raises(AssertionError, match="something else was picked"):
                check_nothing_else_is_chosen(name, {})
        assert spots == [1, 0], (name, "the hidden choice must be reached, once for each seed")
        spots.clear()


def test_letters_use_exactly_the_papers_and_typefaces_in_their_settings(monkeypatch):
    for text, seed in (("OK 50%", 3), ("₱9 Ñina", 8)):
        used = {"faces": [], "papers": []}
        real_font, real_sheet = paper.font, paper.Sheet
        monkeypatch.setattr(paper, "font", lambda name, size: used["faces"].append(name) or real_font(name, size))
        monkeypatch.setattr(paper, "Sheet", lambda w, h, colour, s: used["papers"].append(colour) or
                            real_sheet(w, h, colour, s))
        found = dict(settings_of("letters", {"text": text, "size": 60}, seed))
        used["faces"].clear()
        paper.letters(**found, seed=seed + 1)                       # another seed, with the settings of this one
        assert used["faces"] == found["faces"].split()
        assert used["papers"] == [paper.STYLES[p][0] for p in found["papers"].split()]
        monkeypatch.undo()


def seed_uses(source_code: str) -> set[tuple[str, str]]:
    """(function, what) wherever this code could turn the seed, or any randomness, into a choice."""
    def look(node: ast.AST, where: str):
        for n in ast.iter_child_nodes(node):
            inside = n.name if isinstance(n, ast.FunctionDef) else where
            if isinstance(n, ast.Name) and n.id == "subseed":
                yield inside, "subseed"
            elif isinstance(n, ast.Attribute) and n.attr in ("seed", "rng"):
                yield inside, n.attr
            elif isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "default_rng" and not (
                    n.args and isinstance(n.args[0], ast.Constant)):
                yield inside, "default_rng"
            yield from look(n, inside)
    return set(look(ast.parse(source_code), "module"))


STAR_LINE = "rng = np.random.default_rng(11 + s.layout)"
STAR_CODE = [STAR_LINE.removeprefix("rng = "), "rng.uniform(s.x0 + 30, s.x1 - 30, 34)",
             "rng.uniform(s.top + 30, f - 330, 34)"]


def random_code(source_code: str) -> list[tuple[str, str]]:
    """(function, code) for every random call, in order: anything from a module called random, and any call on a
    generator. A generator is a name that was given the result of default_rng, or any name that contains rng."""
    tree = ast.parse(source_code)
    made = {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) and "default_rng" in ast.unparse(n.value)
            for t in n.targets if isinstance(t, ast.Name)}
    found = []

    def look(node: ast.AST, where: str) -> None:
        for n in ast.iter_child_nodes(node):
            inside = n.name if isinstance(n, ast.FunctionDef) else where
            if isinstance(n, ast.Call):
                owner = ast.unparse(n.func.value) if isinstance(n.func, ast.Attribute) else ""
                last = owner.split(".")[-1]
                if last == "random" or "rng" in last or last in made or "rng" in getattr(n.func, "id", ""):
                    found.append((n.lineno, n.col_offset, inside, ast.unparse(n)))
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                names = [getattr(n, "module", "") or "", *(a.name for a in n.names)]
                if any(part in ("random", "secrets", "default_rng") for q in names for part in q.split(".")):
                    found.append((n.lineno, n.col_offset, inside, ast.unparse(n)))
            look(n, inside)

    look(tree, "module")
    return [(where, code) for _, _, where, code in sorted(found)]


def star_fault(source_code: str) -> str | None:
    """What is wrong with the one use of randomness in places.py, if anything. It only depends on the layout."""
    tree, found = ast.parse(source_code), random_code(source_code)
    if outside := [q for q in found if q[0] != "_night"]:
        return f"random code outside _night: {outside}"
    night = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_night"]
    if len(night) != 1:
        return f"{len(night)} functions are called _night"
    given = [ast.unparse(n) for n in ast.walk(night[0]) if isinstance(n, ast.Assign) and
             any(isinstance(t, ast.Name) and t.id == "rng" for t in n.targets)]
    if given != [STAR_LINE]:
        return f"rng is not made by exactly the star line: {given}"
    if [code for _, code in found] != STAR_CODE:
        return f"other random code in _night: {[code for _, code in found if code not in STAR_CODE] or found}"
    if changed := [ast.unparse(n) for n in ast.walk(tree) for t in getattr(n, "targets", [getattr(n, "target", None)])
                   if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and "layout" in ast.unparse(t)
                   and isinstance(t, ast.Attribute)]:
        return f"the layout is changed: {changed}"
    return None


def test_the_star_line_is_the_only_random_code_in_places():
    """Each kind of mistake is made in a copy of the code. It must still be valid code, and be refused for its own
    reason."""
    code = (MIXED / "art" / "places.py").read_text(encoding="utf-8")
    assert star_fault(code) is None and [c for _, c in random_code(code)] == STAR_CODE
    line = f"    {STAR_LINE}\n"
    market = "def _market(s: Stage) -> None:\n"          # any other function would do
    assert code.count(line) == code.count(market) == 1
    for what, bad, why in (
            ("the seed", code.replace("11 + s.layout", "11 + s.c.seed"), "not made by exactly the star line"),
            ("another changing value", code.replace("11 + s.layout", "11 + s.scheme"), "not made by exactly the star"),
            ("no value at all", code.replace("11 + s.layout", ""), "not made by exactly the star line"),
            ("moved", code.replace(line, "").replace(market, market + line), "outside _night: .*'_market'"),
            ("copied", code.replace(market, market + line), "outside _night: .*'_market'"),
            ("copied in the same function", code.replace(line, line * 2), "not made by exactly the star line"),
            ("another generator", code.replace(line, line + "    other = np.random.default_rng(5).random()\n"),
             "other random code in _night: .*default_rng.5"),
            ("another draw", code.replace(line, line + "    extra = rng.random()\n"),
             "other random code in _night: .*rng.random"),
            ("the old kind of random number", code.replace(line, line + "    extra = np.random.rand()\n"),
             "other random code in _night: .*np.random.rand"),
            ("a hidden import", code.replace(line, line + "    from random import random as pick\n"),
             "other random code in _night: .*from random import"),
            ("a changed layout", code.replace(line, "    s.layout = s.c.w % 3\n" + line), "the layout is changed")):
        assert bad != code, what
        compile(bad, "places.py", "exec")
        assert re.search(why, star_fault(bad) or ""), (what, star_fault(bad))


def stars(style: str, shape: str, layout: str, seed: int, scheme: int) -> list[tuple[float, float]]:
    """Where the night street puts its stars: the middle of every dab in the stars' own colour."""
    found, real = [], ink.Ink.dab
    with pytest.MonkeyPatch.context() as m:
        m.setattr(ink.Ink, "dab", lambda self, pts, colour, strength=1.0: (
            found.append(tuple(np.asarray(pts).mean(0).round(3).tolist())) if colour == "#F4ECCB" else None,
            real(self, pts, colour, strength))[1])
        places.draw_place("night_street", style, shape, layout, seed, scheme)
    return found


def test_the_stars_only_depend_on_the_layout():
    sky = {}
    for layout in places.LAYOUTS:
        first = stars("card", "tall", layout, 1, 0)
        assert len(first) >= 34 and len(set(first)) >= 34, "the stars must be found"
        assert first == stars("card", "tall", layout, 2, 0) == stars("card", "tall", layout, 987654, 7)
        sky[layout] = first
    assert len({tuple(q) for q in sky.values()}) == 3, "each layout has its own stars"


def test_only_the_functions_that_choose_can_use_the_seed():
    """The picture check above only covers the requests it draws. This reads all the drawing code. In ink.py and
    paper.py the seed is also the wobble of the pen, the grain and the tears, so those two were read by hand."""
    assert seed_uses("def f(c):\n    return c.w % 2") == set()
    assert seed_uses("def f(c):\n    return c.seed % 2") == {("f", "seed")}
    assert seed_uses("def f(c):\n    return c.rng.random()") == {("f", "rng")}
    allowed = {"people.py": {("settle", "subseed"), ("settle", "default_rng"), ("choose", "subseed"),
                             ("choose", "default_rng")},
               # _night places its stars with 11 + the layout, never with the seed. The exact line is checked below.
               "places.py": {("pick_scheme", "subseed"), ("front_colours", "subseed"), ("_night", "default_rng")},
               "source.py": {("_paper", "subseed"), ("_paper", "default_rng"), ("_plain", "subseed"),
                             ("_plain", "default_rng")}}           # seeded with 0, the size and the shape or texture
    for name in ("heads", "people", "props", "places", "stage", "source"):
        code = (MIXED / "art" / f"{name}.py").read_text(encoding="utf-8")
        assert seed_uses(code) == allowed.get(f"{name}.py", set()), name
        if name == "places":
            assert (fault := star_fault(code)) is None, fault
    assert "subseed(0, " in code and code.count("subseed(") == code.count("subseed(0, ") == 2


def test_a_choice_that_changes_or_hides_a_setting_is_refused():
    entry, full = library._check(Req("prop.clock", {"colour": "teal"}))
    good = {**full, "design": "wall"}
    for chosen, why in ((good, None), (good | {"colour": "plum"}, "must stay"), (good | {"new": 1}, "not listed"),
                        (dict(full), "not chosen"), ({"colour": "teal", "design": "wall"}, "must stay")):
        asked = []
        spoilt = dataclasses.replace(entry, choose=lambda f, seed, chosen=chosen: asked.append(seed) or chosen)
        if why is None:
            assert dict(library._settings(spoilt, full, 1)) == good
        else:
            with pytest.raises(ValueError, match=why):
                library._settings(spoilt, full, 1)
        assert asked == [1]


def test_pieces_that_look_different_have_different_settings():
    for name, params in (("person", {}), ("person", {"work": "nurse"}), ("letters", {"text": "SEED", "size": 60})):
        assert len({settings_of(name, params, seed) for seed in range(40)}) >= 38, name
    for name in ("place.home", "front.stall", "prop.clock"):
        assert len({settings_of(name, {}, seed) for seed in range(40)}) >= 6, name
    assert len({settings_of("source.card", {}, seed) for seed in range(5)}) == 1


@pytest.mark.parametrize("new_seal", [False, True])
@pytest.mark.parametrize("change", [
    lambda q: None, lambda q: [], lambda q: {}, lambda q: "ab", lambda q: [["colour"]], lambda q: ["ab"],
    lambda q: q[::-1], lambda q: q[1:], lambda q: [*q, ["zoom", 2]], lambda q: [*q, q[-1]],
    lambda q: [[k, "sage" if k == "colour" and v != "sage" else "plum" if k == "colour" else v] for k, v in q],
    lambda q: [[k, None if k == "colour" else v] for k, v in q],
    lambda q: [[k, [v]] for k, v in q], "missing"])
def test_a_record_with_missing_broken_or_changed_settings_is_drawn_again(tmp_path, monkeypatch, change, new_seal):
    """Even with a correct checksum, and even when the wrong value is one the seed could have picked."""
    req = Req("prop.clock", {}, 7)
    made = make(req, tmp_path)
    record = tmp_path / f"{made.id}.json"
    saved = check_it_loads(record, made)
    good = saved["piece"]["settings"]
    assert good == [list(q) for q in made.settings]
    if change == "missing":
        del saved["piece"]["settings"]
    else:
        saved["piece"]["settings"] = change(good)
        assert json.dumps(saved["piece"]["settings"]) != json.dumps(good), "the change must change something"
    if new_seal:
        saved["seal"] = library._seal(saved["piece"], saved["bytes"])
    record.write_text(json.dumps(saved), encoding="utf-8")
    drawn = []
    monkeypatch.setattr(library, "reading_order", lambda said: drawn.append(1) or ink.reading_order(said))
    assert make(req, tmp_path) == made and drawn
    assert json.loads(record.read_text(encoding="utf-8"))["piece"]["settings"] == good


def test_a_setting_saved_as_another_type_is_drawn_again(tmp_path, monkeypatch):
    """Python says True == 1, so this one is easy to miss."""
    req = Req("paper.page", {"news": False}, 7)
    made = make(req, tmp_path)
    record = tmp_path / f"{made.id}.json"
    saved = check_it_loads(record, made)
    assert ["news", False] in saved["piece"]["settings"]
    saved["piece"]["settings"] = [[k, 0 if k == "news" else v] for k, v in saved["piece"]["settings"]]
    saved["seal"] = library._seal(saved["piece"], saved["bytes"])
    record.write_text(json.dumps(saved), encoding="utf-8")
    assert dict(make(req, tmp_path).settings)["news"] is False
    assert json.loads(record.read_text(encoding="utf-8"))["piece"]["settings"] == [list(q) for q in made.settings]


# ------------------------------------------------------------ marks and source paper
def test_every_entry_lists_its_marks_for_every_setting_that_can_change_them():
    assert library.MARKS == ("source_card", "source_label", "source_page", "decoration", "money", "id_tag")
    seen = set()
    for name, entry in catalogue().items():
        for rule in entry["marks"]:
            assert rule["marks"] and set(rule["marks"]) <= set(library.MARKS)
            for key, values in rule["when"].items():
                assert values and all(v in entry["params"][key] for v in values), (name, rule)
        base = {"text": "OK"} if name == "letters" else {}
        # every setting with a list of values that can change the marks, alone and together
        keys = sorted({k for rule in entry["marks"] for k in rule["when"]} | (
            {"work", "tag", "pose", "item"} if name == "person" else {"news", "colour"} & set(entry["params"])))
        for values in itertools.product(*([None, *entry["params"][k]] for k in keys)):
            params = base | {k: v for k, v in zip(keys, values) if v is not None}
            try:
                spec, full = library._check(Req(name, params))
            except ValueError:
                continue
            marks = library._marks(spec, full)
            assert marks == listed_marks(entry, params) == marks_for(name, entry["defaults"] | params), (name, params)
            assert len(marks) == 1 or not set(marks) & set(library.SAFE)
            seen.add(marks)
        assert ("sizes" in entry) and bool(entry["sizes"]) == name.startswith("source.")
    assert seen == {(), ("money", "id_tag"), *((m,) for m in library.MARKS)}


def test_a_wrong_mark_is_caught(tmp_path, monkeypatch):
    assert check_words("prop.coin", {}, tmp_path / "before").marks == ("money",)
    asked = []
    monkeypatch.setattr(library, "_marks", lambda entry, full: asked.append(1) or ())
    with pytest.raises(AssertionError, match=r"\('prop\.coin', \{\}\)"):
        check_words("prop.coin", {}, tmp_path / "after")
    assert asked and make(Req("prop.coin", {}, 11), tmp_path / "after").marks == ()


@pytest.mark.parametrize("name, params", [
    ("paper.page", {"news": True}), ("paper.page", {"news": False}), ("paper.page", {"news": False, "colour": "kraft"}),
    ("person", {"work": "office", "tag": "lanyard", "pose": "hold", "item": "cash"}), ("source.label", {}),
    ("person", {"work": "teller", "tag": "name_tag"}), ("prop.bank_card", {}), ("prop.payslip", {})])
def test_marks_follow_the_settings_and_never_the_seed(tmp_path, name, params):
    assert len({check_words(name, params, tmp_path, seed).marks for seed in (1, 2)}) == 1


def test_nobody_wears_a_tag_unless_it_is_asked_for():
    for work, seed in itertools.product(people.WORK, range(40)):
        assert not {"lanyard", "name_tag"} & set(people.cast({"work": work}, seed).extras)
    for work, tag in itertools.product(people.TAGGED, ("lanyard", "name_tag")):
        assert {people.cast({"work": work, "tag": tag}, seed).extras.count(tag) for seed in range(10)} == {1}


FRAME = {"source.card": 8, "source.label": 5}


def frame_fault(inked: np.ndarray, info: dict, frame: int) -> str | None:
    """What is wrong with the ink frame of a source piece, if anything. Along each whole side, clear of the corners,
    it must be `frame` px wide to within 1 px on average, and nowhere under 0.5 or over 1.6 times `frame`. It must
    have no gap anywhere, corners included, and stay out of the text area."""
    (x0, y0, x1, y1), (px0, py0, px1, py1) = info["text"], info["paper"]
    if inked[y0 - 1:y1 + 1, x0 - 1:x1 + 1].any():
        return "it is in the text area"
    parts, _ = ndimage.label(~inked)                       # with no gap, the paper inside cannot reach the outside
    if parts[(y0 + y1) // 2, (x0 + x1) // 2] == parts[0, 0]:
        return "it has a gap"
    for side, lines in {"left": inked[y0:y1, px0:(px0 + px1) // 2], "right": inked[y0:y1, (px0 + px1) // 2:px1],
                        "top": inked[py0:(py0 + py1) // 2, x0:x1].T,
                        "bottom": inked[(py0 + py1) // 2:py1, x0:x1].T}.items():
        widths = lines.sum(axis=1)
        if abs(widths.mean() - frame) >= 1:
            return f"the {side} is {widths.mean():.1f} px wide on average, not {frame}"
        if widths.min() < frame * .5 or widths.max() > frame * 1.6:
            return f"the {side} is between {widths.min()} and {widths.max()} px wide"
    return None


def source_pixels(out: Path, piece: Piece) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Its pixels, where it is solid, and where the ink of its frame is."""
    px = pixels(out, piece).astype(int)
    solid = px[..., 3] == 255
    return px, solid, (px[..., :3].max(axis=2) < 120) & solid


def check_one_source(out: Path, name: str, params: dict, piece: Piece) -> None:
    """One card or label by itself: its sizes, its frame, its plain paper, and words and tan that show up on it."""
    entry = catalogue()[name]
    full = entry["defaults"] | params
    info = entry["sizes"][full["size"]]
    assert [piece.w, piece.h] == info["outer"] and list(piece.text) == info["text"], full
    assert len(piece.files) == 1 and piece.words == ()
    check_marks(name, params, piece)
    check_piece(out, piece)
    check_solid(outline(out, piece), 14)
    px, solid, inked = source_pixels(out, piece)
    assert (fault := frame_fault(inked, info, FRAME[name])) is None, (full, fault)
    bare = ndimage.binary_erosion(solid, iterations=4) & ~ndimage.binary_dilation(inked, iterations=3)
    r, g, blue = px[bare][:, :3].T
    assert (r >= g - 1).all() and (g >= blue - 1).all() and blue.min() > 170 and (r - blue).max() < 60
    x0, y0, x1, y1 = piece.text
    area = px[y0:y1, x0:x1, :3].reshape(-1, 3)
    spot = "#" + "".join(f"{v:02X}" for v in area[area.sum(axis=1).argmin()])          # the darkest place for words
    assert contrast(spot, library.SOURCE_INK) > 10, (full, spot)
    assert luminance(spot) > luminance(library.SOURCE_HIGHLIGHT) and contrast(spot, library.SOURCE_HIGHLIGHT) > 1.12, \
        (full, spot, "the tan must show even on the darkest spot")


def compare_sources(out: Path, a: Piece, b: Piece) -> None:
    """Two with the same settings and different seeds: only the fine grain of the paper may differ, and only a bit."""
    (one, solid, inked), (two, _, inked_two) = source_pixels(out, a), source_pixels(out, b)
    assert (a.w, a.h, a.text, a.ink, a.marks) == (b.w, b.h, b.text, b.ink, b.marks), "the boxes must not change"
    assert (one[..., 3] == two[..., 3]).all(), "the cut edge must not change"
    assert (inked == inked_two).all(), "the ink line must not change"
    assert (one[inked] == two[inked]).all(), "the ink colour must not change"
    assert np.abs(one - two)[solid].max() <= 12, "the grain must stay fine"
    assert abs(one[solid].mean() - two[solid].mean()) < .5, "the paper must be as light"


def check_source(out: Path, name: str, params: dict) -> None:
    first, *rest = [make(Req(name, params, seed), out) for seed in (1, 2, 987654)]
    for piece in (first, *rest):
        check_one_source(out, name, params, piece)
    for piece in rest:
        compare_sources(out, first, piece)


@pytest.mark.parametrize("shape", source.SHAPES)
@pytest.mark.parametrize("name, size", [("source.card", "540x460"), ("source.label", "300x84")])
def test_source_paper_matches_and_is_plain(out, name, size, shape):
    for texture in source.TEXTURES:
        check_source(out, name, {"size": size, "shape": shape, "texture": texture})


@pytest.mark.parametrize("name, size", [("source.card", "540x460"), ("source.label", "300x84")])
@pytest.mark.parametrize("shape", source.SHAPES)
def test_a_bad_frame_is_caught(out, name, size, shape):
    piece, frame = make(Req(name, {"size": size, "shape": shape}, 1), out), FRAME[name]
    info = catalogue()[name]["sizes"][size]
    px = pixels(out, piece).astype(int)
    solid = px[..., 3] == 255
    inked = (px[..., :3].max(axis=2) < 120) & solid
    assert frame_fault(inked, info, frame) is None
    middle_x, middle_y = (info["paper"][0] + info["paper"][2]) // 2, (info["paper"][1] + info["paper"][3]) // 2
    thin = ndimage.binary_erosion(inked, iterations=1)
    assert re.search("wide|gap", frame_fault(thin, info, frame) or ""), "2 px thinner all the way round"
    thick = ndimage.binary_dilation(inked, iterations=1) & solid
    assert "wide" in (frame_fault(thick, info, frame) or ""), "2 px thicker all the way round"
    gap = inked.copy()
    gap[:middle_y, middle_x:middle_x + 1] = False
    assert frame_fault(gap, info, frame) == "it has a gap", "a gap 1 px wide"
    corner = inked.copy()
    corner[:info["text"][1] - 2, :info["text"][0] - 2] = False
    assert frame_fault(corner, info, frame) == "it has a gap", "a missing corner"
    blob = inked.copy()
    blob[info["text"][1] + 4, info["text"][0] + 4] = True
    assert frame_fault(blob, info, frame) == "it is in the text area"
    fat = inked | (ndimage.binary_dilation(inked, iterations=frame) & solid &
                   (np.indices(inked.shape)[1] < info["text"][0] - 2))                    # beside the text area only
    assert fat.sum() > inked.sum()
    assert "the left" in (frame_fault(fat, info, frame) or ""), "one side much thicker"


@pytest.mark.parametrize("change, why", [
    ("frame", "ink line must not change"), ("edge", "cut edge must not change"), ("colour", "ink colour must not"),
    ("box", "boxes must not change"), ("grain", "grain must stay fine"), ("light", "paper must be as light")])
def test_matching_cards_that_differ_with_the_seed_are_caught(tmp_path, monkeypatch, change, why):
    """The second card is spoilt so slightly that it still passes every check of its own. Only comparing it with the
    first card can catch it."""
    name, params, real, spoilt = "source.card", {"size": "540x460"}, source.card, []
    first = make(Req(name, params, 1), tmp_path / "good")
    second = make(Req(name, params, 2), tmp_path / "good")
    check_one_source(tmp_path / "good", name, params, first)
    check_one_source(tmp_path / "good", name, params, second)
    compare_sources(tmp_path / "good", first, second)

    def uneven(size, shape, texture, seed):
        im, text, anchors = real(size, shape, texture, seed)
        px = np.asarray(im).copy()
        if seed != 2:
            return im, text, anchors
        before, solid = px.copy(), px[..., 3] == 255
        ink_line = (px[..., :3].max(axis=2) < 120) & solid
        paper_only = ndimage.binary_erosion(solid, iterations=8) & ~ndimage.binary_dilation(ink_line, iterations=8)
        if change == "frame":                                       # twelve more pixels of ink beside the frame
            beside = np.argwhere(ndimage.binary_dilation(ink_line) & ~ink_line & solid)[:12]
            px[beside[:, 0], beside[:, 1], :3] = 20
        elif change == "edge":                                      # one soft pixel of the edge, a shade lighter
            y, x = np.argwhere((px[..., 3] > 100) & (px[..., 3] < 250))[40]
            px[y, x, 3] -= 1
        elif change == "colour":                                    # the same line in a slightly different black
            px[ink_line & (px[..., :3].max(axis=2) < 60), 0] += 6                # only where it stays clearly ink
        elif change == "box":                                       # the shadow reaches 1 px further down
            rows = np.flatnonzero((px[..., 3] >= VISIBLE).any(axis=1))
            px[rows[-1] + 1, px.shape[1] // 2, 3] = VISIBLE
        elif change == "grain":                                     # one speck of paper, lighter than grain can be
            y, x = np.argwhere(paper_only & (px[..., 0] < 235) | paper_only & (px[..., 2] < 225))[0]
            px[y, x, :3] = np.minimum(px[y, x, :3].astype(int) + 22, 255)
        else:                                                       # all of the paper, a little darker
            px[paper_only, :3] -= 2
        spoilt.append((change, int((px != before).sum())))
        return Image.fromarray(px), text, anchors

    entries = dict(library._entries())
    entries[name] = dataclasses.replace(entries[name], draw=lambda p, seed: library._paper(uneven, p, seed))
    monkeypatch.setattr(library, "_entries", lambda: entries)
    first = make(Req(name, params, 1), tmp_path / "bad")
    assert not spoilt
    second = make(Req(name, params, 2), tmp_path / "bad")
    assert len(spoilt) == 1 and spoilt[0][0] == change and spoilt[0][1] > 0, "the fault must really be there"
    check_one_source(tmp_path / "bad", name, params, first)
    check_one_source(tmp_path / "bad", name, params, second)
    with pytest.raises(AssertionError, match=why):
        compare_sources(tmp_path / "bad", first, second)


@slow
@pytest.mark.parametrize("name", ["source.card", "source.label"])
def test_source_paper_of_every_kind_matches_and_is_plain(out, name):
    params = catalogue()[name]["params"]
    for size, shape, texture in itertools.product(params["size"], params["shape"], params["texture"]):
        check_source(out, name, {"size": size, "shape": shape, "texture": texture})


def test_source_sizes_fit_the_videos_they_suit():
    """The areas the layout keeps for what matters, beside two or three in a row or in a column."""
    areas = {"vertical": (816, 980), "wide": (1712, 818)}
    for name in ("source.card", "source.label"):
        for size, info in catalogue()[name]["sizes"].items():
            w, h = map(int, size.split("x"))
            assert info["suits"] == [v for v, (aw, ah) in areas.items() if w <= aw and h <= ah], (name, size)
    for size, n, video, down in (("800x460", 2, "vertical", 1), ("800x300", 3, "vertical", 1),
                                 ("800x620", 2, "wide", 0), ("540x620", 3, "wide", 0)):
        assert n * int(size.split("x")[down]) + (n - 1) * 30 <= areas[video][down]


def test_labels_hold_40_px_text_with_accents_and_hanging_letters():
    """As the layout sets it: Montserrat ExtraBold, lines 1.2 apart, with the capitals centred in the text area."""
    f = ink.font("montserrat", 40)
    cap = -f.getbbox("H", anchor="ls")[1]
    top, low = -f.getbbox("ÑÁÉÍÓÚÜÂÊÔlfdh", anchor="ls")[1], f.getbbox("gjpqy,;()Q", anchor="ls")[3]
    for size, info in catalogue()["source.label"]["sizes"].items():
        lines = {84: 1, 132: 2}[int(size.split("x")[1])]
        room = info["text"][3] - info["text"][1]
        first = (room - (cap + (lines - 1) * 48)) / 2 + cap                 # where the first line stands
        assert first - top >= 0 and first + (lines - 1) * 48 + low <= room, (size, first, top, low, room)


def test_the_tan_is_easy_to_read_on_and_to_see_on_both_textures():
    for name in ("source.card", "source.label"):
        assert catalogue()[name]["highlight"] == library.SOURCE_HIGHLIGHT == "#E6CB98"
    assert contrast(library.SOURCE_INK, library.SOURCE_HIGHLIGHT) > 7
    for sheet in source.TEXTURES.values():
        assert contrast(sheet, library.SOURCE_HIGHLIGHT) > 1.2 and contrast(sheet, library.SOURCE_INK) > 12


@pytest.mark.parametrize("shape", ["vertical", "wide"])
def test_a_plain_page_has_no_print_tape_or_torn_edge(out, shape):
    for seed in (1, 2, 3):
        piece = make(Req("paper.page", {"shape": shape, "colour": "cream", "news": False}, seed), out)
        px = pixels(out, piece)[..., :3].astype(int)
        assert piece.marks == ("source_page",) and outline(out, piece).min() == 255
        assert px.min() > 120 and (px[..., 0] >= px[..., 1]).all() and (px[..., 1] >= px[..., 2]).all()
        # newsprint bars, tape and torn edges all make sharp steps. Soft creases and dark corners do not.
        steps = max(np.abs(np.diff(px.sum(axis=2), axis=a)).max() for a in (0, 1))
        printed = make(Req("paper.page", {"shape": shape, "colour": "cream", "news": True}, seed), out)
        news = pixels(out, printed)[..., :3].astype(int).sum(axis=2)
        assert steps < 45 < max(np.abs(np.diff(news, axis=a)).max() for a in (0, 1))


def test_officials_and_the_ballot_box_never_have_a_teasing_face():
    for who, mood in itertools.product(({"work": "police"}, {"work": "judge"}, {"work": "lawmaker"},
                                        {"clothes": "uniform"}), ("smirk", "sideeye")):
        check_refused("person", who | {"mood": "kind"}, who | {"mood": mood}, "takes a side")
        piece_id(Req("person", {"mood": mood}))                                 # fine for someone who is not one
    check_refused("prop.ballot_box", {"face": "calm"}, {"face": "smug"}, "takes a side")


# ------------------------------------------------------------ bad requests and broken files
@pytest.mark.parametrize("name, good, bad, why", [
    ("person", {"mood": "shock"}, {"mod": "shock"}, "has no setting 'mod'"),
    ("person", {"mood": "shock"}, {"mood": "furious"}, "mood cannot be 'furious'"),
    ("person", {"mood": "shock"}, {"mood": ["shock"]}, "mood cannot be .'shock'."),
    ("paper.page", {"news": True}, {"news": 1}, "news cannot be 1"),
    ("doc.sheet", {"w": 900}, {"w": 5}, "w must be a whole number from 240 to 1800, not 5$"),
    ("doc.sheet", {"w": 900}, {"w": 900.5}, "w must be a whole number .* not 900.5"),
    ("doc.sheet", {"w": 900}, {"w": True}, "w must be a whole number .* not True"),
    ("prop.coin", {}, {"colour": "red"}, "has no setting 'colour'"),
    ("source.card", {"size": "800x460"}, {"size": "801x460"}, "size cannot be '801x460'"),
    ("source.card", {}, {"w": 800}, "has no setting 'w'"),
    ("source.label", {"shape": "bowed"}, {"shape": "torn"}, "shape cannot be 'torn'"),
    ("letters", {"text": "A"}, {}, "letters needs text"),
    ("letters", {"text": "A"}, {"text": "  "}, "must be 1 to 32 characters"),
    ("letters", {"text": "A" * 32}, {"text": "A" * 33}, "must be 1 to 32 characters"),
    ("letters", {"text": "A"}, {"text": "漢"}, "no typeface here has"),
    *(("letters", {"text": "A B"}, {"text": f"A{chr(code)}B"}, "cannot be drawn on their own")
      for code in (0x0A, 0xA0, 0xAD, 0x200B, 0x303)),
    ("place.home", {}, {"scheme": 3}, "has no setting 'scheme'"),
    ("person", {}, {"nose": 1}, "has no setting 'nose'")])
def test_bad_requests_raise(name, good, bad, why):
    check_refused(name, good, bad, why)


def test_unknown_names_and_bad_seeds_raise():
    for name in ("prop.unicorn", "source.highlight", ""):
        piece_id(Req("prop.ladder", {}))
        with pytest.raises(ValueError, match="unknown piece"):
            piece_id(Req(name, {}))
    for seed in ("7", True, 1.0, None):
        check_refused("person", {}, {}, "the seed must be a whole number", seed)


def test_pieces_are_reused_and_damaged_ones_are_drawn_again(tmp_path, monkeypatch):
    req = Req("prop.coin", {}, 7)
    piece = make(req, tmp_path)
    good = {f: (tmp_path / f).read_bytes() for f in piece.files}
    record = tmp_path / f"{piece.id}.json"
    with monkeypatch.context() as m:
        m.setattr(library, "_prop", None)
        m.setattr(ink.Ink, "frames", lambda *a, **k: pytest.fail("a finished piece was drawn again"))
        assert make(req, tmp_path) == piece
    for damage in (lambda: (tmp_path / piece.files[1]).write_bytes(good[piece.files[1]][:99]),
                   lambda: (tmp_path / piece.files[2]).unlink(),
                   lambda: record.write_text('{"piece": {"id"', encoding="utf-8"),
                   lambda: record.write_text("[]", encoding="utf-8"), record.unlink):
        check_it_loads(record, piece)
        damage()
        assert library._cached(record) is None, "the damage must be noticed"
        assert make(req, tmp_path) == piece
        assert {f: (tmp_path / f).read_bytes() for f in piece.files} == good
    assert json.loads(record.read_text(encoding="utf-8"))["piece"]["id"] == piece.id


@pytest.mark.parametrize("stop_at", [0, 1, 3])
def test_a_stopped_job_never_leaves_a_half_written_file(tmp_path, monkeypatch, stop_at):
    """The job dies part way through writing a file. Nothing half-written may sit under a real name or be reused."""
    req, calls, write, stopped = Req("prop.coin", {}, 7), [], Path.write_bytes, []

    def dies(self: Path, data: bytes) -> int:
        calls.append(self)
        if stop and len(calls) - 1 == stop_at:
            stopped.append(self)
            write(self, data[:len(data) // 2])
            raise KeyboardInterrupt
        return write(self, data)

    with monkeypatch.context() as m:
        m.setattr(Path, "write_bytes", dies)
        stop = False
        make(req, tmp_path.parent / f"{tmp_path.name}_whole")
        assert len(calls) == 4 and not stopped, "three pictures and a record are written when nothing stops it"
        calls.clear()
        stop = True
        with pytest.raises(KeyboardInterrupt):
            make(req, tmp_path)
    assert len(stopped) == 1 and stopped[0].name.startswith(".") and len(calls) == stop_at + 1
    assert {f.suffix for f in tmp_path.iterdir()} <= {".png"} and len(list(tmp_path.iterdir())) == stop_at
    for f in tmp_path.glob("*.png"):
        Image.open(f).load()
    piece = make(req, tmp_path)
    for f in piece.files:
        Image.open(tmp_path / f).load()


# ------------------------------------------------------------ coverage and the public repo rules
def test_the_catalogue_covers_the_contract():
    names, params = set(catalogue()), catalogue()["person"]["params"]
    assert {f"place.{p}" for p in ("counter office home street market classroom hospital court session_hall city_hall "
                                   "port farm road_works river bank kitchen night_street "
                                   "hospital_entrance").split()} <= names
    assert {f"prop.{p}" for p in ("phone id checklist envelope form receipt ballot_box gavel scales stamp coin coins "
                                  "cash piggy bucket pipe bridge road ship rice_sack fish lightbulb megaphone "
                                  "magnifier clock calendar door gate ladder steps key lock box folders bubble arrow "
                                  "question payslip gift_box bank_card chat warning kwitis fireworks ambulance "
                                  "stethoscope").split()} <= names
    assert {"paper.page", "paper.turn", "paper.news", "paper.strip", "paper.tape", "paper.pin", "doc.sheet",
            "letters"} <= names
    assert set(params["mood"]) == set("deadpan sideeye shock smirk hope done glee kind worried angry thinking".split())
    assert set(params["pose"]) == {"rest", "raise", "hold", "point", "think"}
    assert set(params["work"]) >= set("office teller vendor driver farmer fisher nurse teacher student engineer judge "
                                      "lawmaker police ofw kasambahay".split())
    assert "elder" in params["age"] and "none" in params["hijab"]
    assert len(catalogue()["paper.page"]["params"]["colour"]) >= 6
    json.dumps(catalogue())


def test_the_catalogue_cannot_be_changed_by_a_caller():
    catalogue()["person"]["params"]["mood"].append("furious")
    assert "furious" not in catalogue()["person"]["params"]["mood"]


def test_files_are_fit_for_a_public_repo():
    files = [*(MIXED / "art").glob("*.py"), MIXED / "library.py", Path(__file__)]
    assert len(files) >= 8
    drive, home, mail = r"\b[A-Za-z]:[\\/]{1,2}\w", r"/(?:home|Users)/\w|/mnt/\w|/[a-z]/\w+/\w+/", r"[\w.]+@[\w-]+\.\w+"
    for f in files:
        text = f.read_text(encoding="utf-8")
        for rule in (drive, home, mail):
            text = text.replace(rule, "")                      # this file holds the rules themselves
        for rule in (drive, home, mail):
            assert not re.search(rule, text), (f.name, re.search(rule, text))
        assert chr(0x2014) not in text and chr(0x2013) not in text, f.name
        if f.parent.name == "art" or f.name == "library.py":
            banned = r"^\s*(?:import|from) (?:requests|urllib|socket|http|subprocess|random|time)\b"
            assert not re.search(banned, text, re.M), f.name
            assert not re.search(r"\bglob\.glob|np\.random\.(?!default_rng|Generator)", text), f.name


def test_borrowed_code_and_fonts_carry_their_licences():
    notice = (ROOT / "assets/mixed/LICENSE-claude-drawing-skill.txt").read_text(encoding="utf-8")
    assert "MIT License" in notice and "Copyright (c) 2026 cloveric" in notice
    for f in ("ink.py", "paper.py"):
        assert "LICENSE-claude-drawing-skill.txt" in (MIXED / "art" / f).read_text(encoding="utf-8")
    for path in ink.FONTS.values():
        assert path.is_relative_to(ROOT / "assets") and path.exists()
        licence = path.parent / f"OFL-{path.stem.split('-')[0]}.txt"
        assert "SIL OPEN FONT LICENSE" in licence.read_text(encoding="utf-8").upper(), path.name
