"""Mixed format: the ground every layout stands on: the two frames, real text measurement, boxes and the art library.

Words are measured with the real font files, then their paper is cut around them, so text cannot leave its paper.
Anything that cannot fit at a readable size raises Fit.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
import zlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable

from PIL import ImageFont

from ...config import ROOT
from . import plan as P

Box = tuple[float, float, float, float]           # x, y, w, h
Color = str

# file, CSS family, distance between lines
FONTS: dict[str, tuple[Path, str, float]] = {
    "anton": (ROOT / "assets/fonts/Anton-Regular.ttf", "Anton", 1.1),
    "mont": (ROOT / "assets/fonts/Montserrat-ExtraBold.ttf", "Montserrat", 1.2),
    "courier": (ROOT / "assets/mixed/fonts/CourierPrime-Bold.ttf", "Courier Prime", 1.24)}
ROLE_FONT = {"head": "anton", "title": "anton", "big": "anton", "value": "anton", "body": "mont", "small": "mont",
             "label": "mont", "quote": "courier"}
INK, WHITE = "#1F1C1A", "#FBF6E9"
PAPER: dict[str, Color] = {"cream": "#EFE4C8", "kraft": "#C9A173", "teal": "#2B8A8A", "mint": "#7FB5AE",
                           "sage": "#A9B98A", "rose": "#D9A79A", "sky": "#A9C6D6", "red": "#C8202F",
                           "navy": "#1B2A49", "gold": "#F2B632", "white": WHITE}
DARK = {"teal", "red", "navy"}
# smallest and largest size the library cuts each paper, and how far in from its edges words may start
SIZES = {"paper.strip": (160, 60, 1800, 400), "paper.block": (24, 24, 1800, 1800), "doc.sheet": (240, 200, 1800, 1800)}
# Furniture that suits a place, and some that suits any. Only hints: a name the catalogue does not have is skipped.
FRONTS = {"place.market": "front.stall", "place.court": "front.bench", "place.session_hall": "front.bench",
          "place.home": "front.table", "place.bank": "front.counter"}
ANYWHERE = ("front.counter", "front.office", "front.table")
WITH_PLACE = ("skit", "headline", "metaphor", "peak", "close")
ACCENTS = ("red", "navy", "teal", "gold")
GAP, CAMERA = 30, 1.014                           # px between boxes, and the largest camera push
SHAKE = 9                                         # px, the furthest the page jumps when something heavy lands
SPILL_X, SPILL_Y = 12, 10                         # px a turned piece may reach past the zone
HIDDEN = 26                                       # px inside a torn sheet that nothing behind it can show through
# Source text: what the viewer reads as a source's own words or name. Its card and its ink are always the library's.
CLEAR = 32                                        # px kept empty around source text, so nothing can seem part of it
APART = 56                                        # px between source text and any person or speech bubble


@dataclass(frozen=True)
class Frame:
    """One shape of film. `sizes` holds the largest and smallest text size in px for each kind of text."""
    w: int
    h: int
    zone: Box                     # everything that matters stays in here, camera push included
    ground: float                 # top of the torn paper that people stand behind
    caps: Box                     # captions only: no face, label or text
    mark: Box | None              # the watermark
    cap_font: int
    cap_chars: int
    sizes: dict[str, tuple[int, int]]

    @property
    def vertical(self) -> bool:
        return self.h > self.w


# Vertical: atlas.js keeps content from 6% to 86% of the width (64.8 to 928.8 px, clear of the app buttons), hangs
# pages from 18% (345.6 px, under the handle) and starts captions at 72% (1382.4 px). Long-form captions start at 86%
# and there is no watermark. Each zone keeps inside those lines even with a turned piece and the largest camera push.
FRAMES: dict[tuple[int, int], Frame] = {
    (1080, 1920): Frame(1080, 1920, (88, 360, 816, 980), 1346, (0, 1366, 1080, 92), (64.8, 240, 500, 64), 43, 26, {
        "head": (168, 64), "title": (92, 50), "big": (360, 120), "value": (96, 48), "body": (54, 36),
        "small": (36, 34), "label": (46, 40), "quote": (78, 44)}),
    (1920, 1080): Frame(1920, 1080, (104, 60, 1712, 818), 884, (0, 914, 1920, 96), None, 51, 44, {
        "head": (190, 72), "title": (104, 54), "big": (440, 150), "value": (110, 52), "body": (58, 38),
        "small": (38, 36), "label": (46, 40), "quote": (78, 44)})}


class Unmarked(RuntimeError):
    """The art library does not say what a drawing is, or says two different things. No plan change can fix that."""


class Refused(ValueError):
    """The art library will not draw something as the plan asks for it."""


class LayoutError(RuntimeError):
    """The layout code itself failed. That is never a problem with the plan, so the designer is never asked to fix it
    and it uses up none of their tries."""


class Fit(ValueError):
    """Something on the page cannot fit. The message says what to change."""


def frame(size: tuple[int, int]) -> Frame:
    if tuple(size) not in FRAMES:
        raise ValueError(f"the mixed format draws {sorted(FRAMES)}, not {size}")
    return FRAMES[tuple(size)]


def number(*parts) -> int:
    """A stable whole number for these parts: the same on every machine and every run."""
    return zlib.crc32(":".join(map(str, parts)).encode())


def number_hash(data) -> str:
    """A SHA-256 of plain data: the same for the same data, whatever order its keys are in."""
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def code_version() -> str:
    """Changes with this package's own code and the runtime. library.ART_VERSION covers the drawings."""
    here = Path(__file__).parent
    files = [*sorted(p for p in here.glob("*.py") if p.name != "library.py"),
             *sorted((ROOT / "engine/runtime").glob("mixed.*"))]
    return number_hash([[p.name, hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()]
                        for p in files])[:12]


# ---------------------------------------------------------------- text, measured with the real fonts
@lru_cache(maxsize=None)
def _font(name: str) -> tuple[ImageFont.FreeTypeFont, float, float, float]:
    """The font at 1000 px, with its ascent, descent and capital height in em."""
    f = ImageFont.truetype(str(FONTS[name][0]), 1000, layout_engine=ImageFont.Layout.BASIC)
    asc, desc = f.getmetrics()
    return f, asc / 1000, desc / 1000, (f.getbbox("H")[3] - f.getbbox("H")[1]) / 1000


@lru_cache(maxsize=None)
def _char(name: str, ch: str) -> float:
    f = _font(name)[0]
    if ch.strip() and bytes(f.getmask(ch)) == bytes(f.getmask("￿")):
        raise Fit(f"the {FONTS[name][1]} font has no {ch!r}")
    return f.getlength(ch) / 1000


def width(text: str, name: str, size: float) -> float:
    """Width in px, letter by letter. The page turns kerning off, so this is the width the browser draws."""
    return sum(_char(name, c) for c in text) * size


def _wrap(text: str, name: str, size: float, w: float) -> list[str] | None:
    lines: list[str] = []
    for part in text.split("\n"):
        line = ""
        for word in part.split():
            if width(word, name, size) > w:
                return None
            trial = f"{line} {word}".strip()
            if line and width(trial, name, size) > w:
                lines.append(line)
                line = word
            else:
                line = trial
        lines.append(line)
    return lines


@dataclass(frozen=True)
class Block:
    """Words broken into lines at one size. `h` runs from the top of the first capital to under the last line, and
    `drop` is how much of that is below the last line's baseline, for letters such as g and p."""
    role: str
    size: int
    lines: tuple[str, ...]
    w: float
    h: float
    drop: float


def fit(text: str, role: str, w: float, h: float, frame: Frame, most: int = 9999) -> Block:
    """The largest size, up to `most`, at which the words fit w by h, with the lines about equally long. Raises Fit
    rather than go below the smallest readable size."""
    name = ROLE_FONT[role]
    text = " \n ".join(" ".join(x.split()) for x in text.split("\n")).replace(" \n ", "\n")
    text = text.upper() if name == "anton" else text
    big, small = frame.sizes[role]
    _, _, desc, cap = _font(name)
    for size in range(min(big, most), small - 1, -2):
        lines = _wrap(text, name, size, w)
        if not lines:
            continue
        # wrapping again below may move a letter that hangs down into the last line, so room is kept for any of them
        drop = desc * 0.9 if name != "anton" and re.search(r"[gjpqy,;()Q]", text) else 0.04
        tall = ((len(lines) - 1) * FONTS[name][2] + cap + drop) * size
        if tall > h:
            continue
        lo, hi = w / 2, w                                 # the narrowest box with the same number of lines
        for _ in range(8):
            mid = (lo + hi) / 2
            tight = _wrap(text, name, size, mid)
            lo, hi = (lo, mid) if tight and len(tight) == len(lines) else (mid, hi)
        lines = _wrap(text, name, size, hi) or lines
        return Block(role, size, tuple(lines), max(width(x, name, size) for x in lines), tall, drop * size)
    raise Fit(f"{text!r} does not fit {w:.0f} x {h:.0f} px at {small} px, the smallest readable size here; "
              f"shorten it")


# ---------------------------------------------------------------- boxes
def rows(b: Box, *parts: float, gap: float = GAP) -> list[Box]:
    """Cut a box into rows by weight. A weight of 0 gives an empty row and no gap."""
    x, y, w, h = b
    each = (h - gap * (sum(p > 0 for p in parts) - 1)) / sum(parts)
    out = []
    for p in parts:
        out.append((x, y, w, p * each))
        y += p * each + gap * (p > 0)
    return out


def cols(b: Box, *parts: float, gap: float = GAP) -> list[Box]:
    return [(y, x, h, w) for x, y, w, h in rows((b[1], b[0], b[3], b[2]), *parts, gap=gap)]


def inset(b: Box, dx: float, dy: float | None = None) -> Box:
    dy = dx if dy is None else dy
    return b[0] + dx, b[1] + dy, b[2] - 2 * dx, b[3] - 2 * dy


def margins(kind: str, w: float, h: float) -> tuple[float, float]:
    """Room between a paper's edge and its words: a little more than the library's own safe area. The real piece is
    checked again when it is drawn."""
    if kind == "doc.sheet":
        return 53, 53
    if kind == "paper.strip":
        return 41, max(10, h * 0.13)
    m = max(8.0, min(w, h) * 0.11)
    return m, m


def room(kind: str, b: Box) -> Box:
    return inset(b, *margins(kind, b[2], b[3]))


def around(kind: str, w: float, h: float) -> tuple[float, float]:
    """The smallest paper whose safe area holds words of this size."""
    pw, ph = w, h
    for _ in range(12):
        mx, my = margins(kind, pw, ph)
        pw, ph = max(w + 2 * mx, SIZES[kind][0]), max(h + 2 * my, SIZES[kind][1])
    return pw, ph


def overlap(a: Box, b: Box, slack: float = 0.5) -> bool:
    return (a[0] + slack < b[0] + b[2] and b[0] + slack < a[0] + a[2]
            and a[1] + slack < b[1] + b[3] and b[1] + slack < a[1] + a[3])


def turned(b: Box, deg: float) -> Box:
    """The upright box around a box turned about its middle."""
    c, s = abs(math.cos(math.radians(deg))), abs(math.sin(math.radians(deg)))
    w, h = b[2] * c + b[3] * s, b[2] * s + b[3] * c
    return b[0] + (b[2] - w) / 2, b[1] + (b[3] - h) / 2, w, h


def torn(w: float, h: float, rng: random.Random, edges: str, deep: float = 7) -> tuple[str, str]:
    """Two CSS polygons for a piece of paper: its outline, and its coloured face, which stops short of every torn
    edge so the white fibre shows. `edges` lists the torn sides (l, t, r, b); the others are cut straight."""
    outer, face = [], []
    sides = [("t", 0, 0, 1, 0, w), ("r", w, 0, 0, 1, h), ("b", w, h, -1, 0, w), ("l", 0, h, 0, -1, h)]
    for name, x, y, dx, dy, length in sides:
        rough, n = name in edges, max(2, round(length / (17 if name in edges else 190)))
        drift = 0.0
        for i in range(n):
            at = length * i / n
            drift = 0.6 * drift + rng.uniform(-deep, deep) * 0.5
            cut = min(deep, max(0.0, deep / 2 + drift)) if rough else rng.uniform(0, 1.6)
            fibre = cut + (rng.uniform(2.5, 8.5) if rough else 0)
            for pts, d in ((outer, cut), (face, fibre)):
                if i == 0:                                # a corner moves in on both of its sides
                    pts.append((min(w - d, max(d, x)), min(h - d, max(d, y))))
                else:
                    pts.append((x + dx * at - dy * d, y + dy * at + dx * d))
    css = lambda pts: "polygon(" + ",".join(f"{a:.1f}px {b:.1f}px" for a, b in pts) + ")"  # noqa: E731
    return css(outer), css(face)


# ---------------------------------------------------------------- one page
Draw = Callable[[str, dict, int], object]         # (catalogue name, params, seed) -> library.Piece


@dataclass(frozen=True)
class Card:
    """A card for source text in one of the catalogue's fixed sizes. It is never stretched. `paper` and `text` (where
    words may go) are boxes on the finished drawing: x0, y0, x1, y1. Outside the paper is only its shadow."""
    name: str
    size: str
    paper: tuple[float, float, float, float]
    text: tuple[float, float, float, float]
    suits: tuple[str, ...]        # "vertical" or "wide" videos
    highlight: Color              # the only colour that may go behind exact words on it

    @property
    def w(self) -> float:
        return self.paper[2] - self.paper[0]

    @property
    def h(self) -> float:
        return self.paper[3] - self.paper[1]


@dataclass(frozen=True)
class Artist:
    """Where the drawings come from, and what the catalogue says each one accepts. Sizes always come from the real
    pieces: a person's canvas depends on their pose, lean, build and age, so no typical size is safe to check with."""
    draw: Draw
    catalogue: dict[str, dict]
    ink: Color                    # the one colour for source text

    def params(self, art: P.Art) -> dict:
        return P.convert(art, self.catalogue)

    def cards(self, use: str) -> list[Card]:
        """Every plain card the catalogue marks for this use ("source_card" or "source_label"), in its fixed sizes."""
        out = []
        for name, entry in sorted(self.catalogue.items()):
            for size, spec in entry.get("sizes", {}).items():
                if use in (P.marked(name, {"size": size}, self.catalogue) or ()):
                    out.append(Card(name, size, tuple(spec["paper"]), tuple(spec["text"]), tuple(spec["suits"]),
                                    entry["highlight"]))
        return out


def library_artist(work: Path) -> Artist:
    """The real art library. Pieces are kept in work/pieces, so a plan check and the build draw each one only once.
    Every finished piece must be marked exactly as the catalogue says. If a mark is missing or different, nothing may
    be rendered. A piece that has passed is remembered, so trying many layouts does not read it again each time."""
    from . import library

    catalogue, passed = library.catalogue(), {}

    def draw(name: str, params: dict, seed: int):
        key = json.dumps([name, params, seed], sort_keys=True)
        if key not in passed:
            passed[key] = check(name, params, seed)
        return passed[key]

    def check(name: str, params: dict, seed: int):
        try:
            piece = library.make(library.Req(name, params, seed), Path(work) / "pieces")
        except ValueError as e:
            raise Refused(str(e)) from e
        wrong = wrong_settings(getattr(piece, "settings", None), params, catalogue.get(name, {}))
        if wrong is None or wrong:
            raise Unmarked(f"the finished {name} does not have the settings it was asked for, or has one the catalogue "
                           f"does not allow: {', '.join(wrong) if wrong else 'its settings are unknown'}")
        used = {k: v for k, v in piece.settings if v is not None}
        got, want = marks(piece), P.marked(name, used, catalogue)
        if got is None or want is None or got != want:
            raise Unmarked(f"the finished {name} is marked {sorted(got) if got is not None else 'nothing'}, but the "
                           f"catalogue says {sorted(want) if want is not None else 'nothing'}; the art library needs "
                           f"fixing before anything is rendered")
        return piece

    return Artist(draw, catalogue, library.SOURCE_INK)


Z = {"page": 0, "news": 1, "place": 2, "ghost": 3, "person": 6, "item": 8, "paper": 10, "string": 12, "cover": 14,
     "ground": 20}


def marks(piece) -> frozenset[str] | None:
    """What the art library says about this exact piece. None means unknown, which is never safe."""
    got = P.clean_marks(getattr(piece, "marks", None))
    return None if got is None else frozenset(got)


def wrong_settings(pairs, asked: dict, entry: dict) -> list[str] | None:
    """Which of a finished piece's settings are wrong. `pairs` is Piece.settings: every name in the catalogue's
    `params` and `picks`, once, in order. Each setting that was asked for must have exactly that value, of the same
    type (False is not 0). Any other must be allowed, or None when this piece has no use for it. None means the pairs
    cannot be read."""
    if not isinstance(pairs, tuple) or not all(
            isinstance(q, tuple) and len(q) == 2 and isinstance(q[0], str) for q in pairs):
        return None
    used, names = dict(pairs), {*(entry.get("params") or {}), *(entry.get("picks") or {})}
    if [k for k, _ in pairs] != sorted(names):
        return sorted(names ^ {k for k, _ in pairs}) or ["their order"]
    wrong = {k for k, v in asked.items() if k not in used or type(used[k]) is not type(v) or used[k] != v}
    return sorted(wrong | {k for k, v in used.items() if v is not None and not P.allows(entry, k, v)})


def _room(piece) -> list[int]:
    x0, y0, x1, y1 = piece.ink
    return [max(0, x0 - 8), max(0, y0 - 8), min(piece.w, x1 + 8), min(piece.h, y1 + 8)]
