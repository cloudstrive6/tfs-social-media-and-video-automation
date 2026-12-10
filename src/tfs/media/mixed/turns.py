"""Mixed format: how the pages turn.

Most turns cover the whole frame with paper, and the page changes under it at the middle frame. The others ("reveals")
open the next page straight from this one: it slides over, shows through a torn hole, or lies under a folding corner.
Every piece is solid, and the middle frame always shows print, shapes, an edge or a fold, never one flat colour. Red is
only ever in small shapes.

Turns come from two groups in turn, so no turn is used twice in a row and a fix changes only the turns beside it. If
either page has source text, the turn is plain: the library's own safe page with straight edges, its shadow and a
curl. Source cards leave before any turn starts and come back, whole, on the first frame after it (motion.py). So no
part of a source is ever beside a turn, and two pages with source text are never on screen together.
"""
from __future__ import annotations

import math
import random

from . import plan as P
from .base import PAPER, Artist, Box, Frame, LayoutError, Unmarked, marks, number, torn

REVEALS = ("slide", "hole", "fold")
GROUPS = ((("sheet", "slide", "hole"), ("plain sheet",)), (("doors", "strips", "fold"), ("plain doors",)))
COLOURS = ("teal", "mint", "kraft", "navy", "sky", "gold")
SMALL = ("red", "gold", "navy", "white", "teal")
HOLD = 2 / P.FPS                  # seconds the cover lies still on each side of the middle frame
SPARE = 90.0                      # px a cover reaches past each side of the frame


def choose(pages: list[P.Page], item_id: str, keys: list[str], vertical: bool) -> list[str]:
    """The turn onto each page after the first, then, on a vertical, the turn back to the first page."""
    out = []
    rounds = [*zip(pages, pages[1:], keys[1:]), *([(pages[-1], pages[0], "loop")] if vertical and pages else [])]
    for n, (old, new, key) in enumerate(rounds):
        free, plain = GROUPS[n % 2]
        names = plain if P.sourced(old.spec) or P.sourced(new.spec) else \
            tuple(k for k in free if key != "loop" or k not in REVEALS)       # the loop ends on a still first page
        out.append(names[number(item_id, key, "turn") % len(names)])
    return out


def _picture(artist: Artist, name: str, params: dict, seed: int, place) -> dict:
    """A drawing as one picture. `place(piece)` gives its box and what part of it to show (None for all of it)."""
    piece = artist.draw(name, params, seed)
    box, crop = place(piece)
    said, known = getattr(piece, "words", None), marks(piece)
    return {"t": "img", "x": round(box[0], 1), "y": round(box[1], 1), "w": round(box[2], 1), "h": round(box[3], 1),
            "files": [list(piece.files)], "crop": crop or [0, 0, piece.w, piece.h],
            "words": [None if said is None else list(said)], "marks": [None if known is None else sorted(known)],
            "art": [{"name": name, "params": dict(params), "settings": getattr(piece, "settings", None)}]}


def _dress(artist: Artist, rng: random.Random, w: float, h: float, count: int) -> list[dict]:
    """Print, dots and cut shapes spread over a sheet, with something across its middle."""
    out, shapes = [], []
    for n in range(count):
        nw, nh = rng.randrange(300, 520), rng.randrange(260, 460)
        x = w / 2 - nw / 2 + (rng.uniform(-60, 60) if n == 0 else rng.uniform(-0.42, 0.42) * w)
        y = h / 2 - nh / 2 + (rng.uniform(-60, 60) if n == 0 else (n / count - 0.45) * h)
        out.append(_picture(artist, "paper.news", {"w": nw, "h": nh}, rng.randrange(20),
                            lambda q, x=x, y=y, nw=nw: ((x, y, nw, q.h * nw / q.w), None)))
    for n in range(count + 1):
        cx, cy = rng.uniform(0.12, 0.88) * w, (n + 0.5) / (count + 1) * h + rng.uniform(-50, 50)
        fill = PAPER[SMALL[(n + rng.randrange(2)) % len(SMALL)]]
        if n % 2:                                         # printed dots that get smaller, like a newspaper picture
            for i in range(6):
                for j in range(5):
                    r = 3 + 1.7 * i
                    x, y = cx + i * 26, cy + j * 26
                    shapes.append([f"M{x - r:.1f} {y:.1f}a{r:.1f} {r:.1f} 0 1 0 {2 * r:.1f} 0a{r:.1f} {r:.1f} 0 1 0 "
                                   f"{-2 * r:.1f} 0Z", "#1F1C1A", 0])
        else:                                             # a cut shape with a few straight sides
            sides, size, turn = rng.choice((3, 4, 5, 12)), rng.uniform(55, 95), rng.uniform(0, 6)
            pts = [(cx + size * (0.55 if sides == 12 and k % 2 else 1) * math.cos(turn + k * 2 * math.pi / sides),
                    cy + size * (0.55 if sides == 12 and k % 2 else 1) * math.sin(turn + k * 2 * math.pi / sides))
                   for k in range(sides)]
            shapes.append(["M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in pts) + "Z", fill, 6])
    return [*out, {"t": "ink", "x": 0, "y": 0, "w": round(w), "h": round(h), "shapes": shapes}]


def _node(key: str, n: int, box: Box, parts: list[dict], come: tuple, go: tuple, late: float = 0.0) -> dict:
    return {"id": f"{key}.turn{n}", "role": "turn", "z": 60 + n, "rot": 0, "box": [round(a, 1) for a in box],
            "parts": parts, "come": [round(a, 1) for a in come], "go": [round(a, 1) for a in go], "late": late}


def _cut(box: Box, colour: str, rng: random.Random, edges: str) -> dict:
    outer, face = torn(box[2], box[3], rng, edges, 16)
    return {"t": "cut", "x": 0, "y": 0, "w": round(box[2], 1), "h": round(box[3], 1), "c": PAPER[colour],
            "outer": outer, "face": face, "hole": False}


def _halves(f: Frame, upright: bool, lap: float) -> list[tuple[Box, tuple, tuple]]:
    """Two sheets that meet over the middle: each one's box, where it comes from, and where it leaves to."""
    w, h, s = f.w, f.h, SPARE
    if upright:                                           # one from the top, one from the bottom
        return [((-s, -s, w + 2 * s, h / 2 + s + lap), (0, -h), (-w - 3 * s, 0)),
                ((-s, h / 2 - lap, w + 2 * s, h / 2 + s + lap), (0, h), (w + 3 * s, 0))]
    return [((-s, -s, w / 2 + s + lap, h + 2 * s), (-w, 0), (0, -h - 3 * s)),
            ((w / 2 - lap, -s, w / 2 + s + lap, h + 2 * s), (w, 0), (0, h + 3 * s))]


def build(kind: str, t: float, old: dict, new: dict, f: Frame, item_id: str, artist: Artist, loop: bool) -> dict:
    """One page turn on the film's clock. At `t` the page changes."""
    key = new["key"]
    rng = random.Random(f"{item_id}:{key}:{kind}")
    d = P.LOOP_TURN if loop else P.TURN
    turn = {"t": t, "d": d, "kind": kind, "scene": new["scene"], "key": key, "reveal": kind in REVEALS, "hold": HOLD,
            "nodes": []}
    w, h, s = f.w, f.h, SPARE
    side = rng.choice((-1, 1))
    colours = [c for c in COLOURS if c not in (old["bg"], new["bg"])]
    rng.shuffle(colours)
    if kind == "sheet":
        base = _picture(artist, "paper.turn", {"shape": "vertical" if f.vertical else "wide", "colour": colours[0]},
                        rng.randrange(3), lambda q: ((0, 0, q.w, q.h), None))
        pw, ph = base["w"], base["h"]
        if pw < w + 160 or ph < h + 160:
            raise LayoutError("the page-turn sheet is too small to cover the frame")
        box, far = ((w - pw) / 2, (h - ph) / 2, pw, ph), (0, ph + s) if f.vertical else (pw + s, 0)
        turn["nodes"] = [_node(key, 0, box, [base, *_dress(artist, rng, pw, ph, 5)],
                               tuple(-side * a for a in far), tuple(side * a for a in far))]
    elif kind == "doors":
        upright = rng.random() < 0.5
        for n, (box, come, go) in enumerate(_halves(f, upright, 70)):
            edges = ("b", "t")[n] if upright else ("r", "l")[n]
            turn["nodes"].append(_node(key, n, box, [_cut(box, colours[n], rng, edges),
                                                     *_dress(artist, rng, box[2], box[3], 3)], come, go))
    elif kind == "strips":
        count, lap = 5, 26.0
        for n in range(count):
            first, more = s * (n == 0), s * (n in (0, count - 1))      # the outer strips reach past the frame
            if f.vertical:
                box = (-s, n * h / count - lap - first, w + 2 * s, h / count + 2 * lap + more)
                come = ((-1) ** n * side * (w + 2 * s), 0)
            else:
                box = (n * w / count - lap - first, -s, w / count + 2 * lap + more, h + 2 * s)
                come = (0, (-1) ** n * side * (h + 2 * s))
            turn["nodes"].append(_node(key, n, box, [
                _cut(box, colours[n % 3], rng, "tb" if f.vertical else "lr"),
                *_dress(artist, rng, box[2], box[3], 1)], come, tuple(-a for a in come), round(n * 0.012, 4)))
    elif kind in ("plain sheet", "plain doors"):
        turn["nodes"] = _plain(kind, f, artist, rng, key, side)
    elif kind == "slide":
        turn["way"] = rng.choice(((1, 0), (-1, 0), (0, 1)) if f.vertical else ((1, 0), (-1, 0), (0, -1)))
        turn["edge"] = [round(rng.uniform(-14, 14), 1) for _ in range(48)]
    elif kind == "hole":
        turn["at"] = [round(w * rng.uniform(0.35, 0.65), 1), round(h * rng.uniform(0.35, 0.55), 1)]
        turn["edge"] = [round(rng.uniform(0.84, 1.16), 3) for _ in range(44)]
    elif kind == "fold":
        turn["corner"] = [int(side > 0), int(rng.random() < 0.6)]
        turn["back"] = PAPER[colours[0]]
    else:
        raise LayoutError(f"there is no page turn called {kind!r}")
    return turn


def _plain(kind: str, f: Frame, artist: Artist, rng: random.Random, key: str, side: int) -> list[dict]:
    """A turn beside source text: sheets of the library's own safe page, straight, with a shadow and a curled edge."""
    ask = {"shape": "vertical" if f.vertical else "wide", "colour": "cream", "news": False}
    safe = [c for c in artist.catalogue["paper.page"]["params"]["colour"]
            if "source_page" in (P.marked("paper.page", {**ask, "colour": c}, artist.catalogue) or ())]
    if not safe:
        raise Unmarked("the art library has no page marked source_page, so there is no plain page turn")
    ask["colour"] = safe[0]
    seed = rng.randrange(12)

    def part(box: Box) -> dict:
        def place(q):
            x, y = round((q.w - box[2]) / 2), round((q.h - box[3]) / 2)
            if x < 0 or y < 0:
                raise LayoutError("the plain page is too small for this page turn")
            return (0, 0, box[2], box[3]), [x, y, x + round(box[2]), y + round(box[3])]

        made = _picture(artist, "paper.page", ask, seed, place)
        if made["marks"] != [["source_page"]]:
            raise Unmarked("the finished page for a plain page turn is not marked source_page")
        return made

    w, h, s = f.w, f.h, 30.0                              # the page is only a little larger than the frame
    if kind == "plain doors":
        upright, out = rng.random() < 0.5, []
        lap = 80.0
        boxes = [((-s, -s, w + 2 * s, h / 2 + s + lap), (0, -h), (0, -h)),
                 ((-s, h / 2 - lap / 2, w + 2 * s, h / 2 + s + lap / 2), (0, h), (0, h))] if upright else [
            ((-s, -s, w / 2 + s + lap, h + 2 * s), (-w, 0), (-w, 0)),
            ((w / 2 - lap / 2, -s, w / 2 + s + lap / 2, h + 2 * s), (w, 0), (w, 0))]
        for n, (box, come, go) in enumerate(boxes):
            curl = ("bottom", "top")[n] if upright else ("right", "left")[n]
            out.append(_node(key, n, box, [part(box), {"t": "curl", "x": 0, "y": 0, "w": round(box[2]),
                                                       "h": round(box[3]), "side": curl}], come, go))
        return out
    full = (-s, -s, w + 2 * s, h + 2 * s)
    far = (0, side * (h + 2 * s)) if f.vertical else (side * (w + 2 * s), 0)
    # a second sheet lies across part of the first, so its edge, shadow and curl are there at the middle frame
    cover = (-s, h * 0.44, w + 2 * s, h * 0.56 + s) if f.vertical else (w * 0.46, -s, w * 0.54 + s, h + 2 * s)
    curl = "top" if f.vertical else "left"
    back = (0, h) if f.vertical else (w, 0)
    return [_node(key, 0, full, [part(full), {"t": "curl", "x": 0, "y": 0, "w": round(full[2]), "h": round(full[3]),
                                              "side": "bottom" if far[1] < 0 else "top" if far[1] else
                                              "right" if far[0] < 0 else "left"}],
                  tuple(-a for a in far), far),
            _node(key, 1, cover, [part(cover), {"t": "curl", "x": 0, "y": 0, "w": round(cover[2]),
                                                "h": round(cover[3]), "side": curl}], back, back, 0.03)]
