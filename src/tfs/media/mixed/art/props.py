"""Objects and visual metaphors. Generic by design: no real ID layout, banknote, seal, logo or name.

Each drawing is a function that takes a `Board`; `@prop` gives it a name, a size and one line about what it shows.
The small flat things a person can hold take (ink, left, top, width) instead, so a hand and a prop share one drawing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from .ink import CREAM, GOLD, INK, KRAFT, NAVY, RED, TEAL, WHITE, Ink, arc, box, darker, oval, place, poly, spline, tube

# An open colour is always picked from QUIET. The bright ones are only for a scene that asks for them. Objects that
# could carry political meaning (POLITICAL) only ever come in NEUTRAL colours, even when another colour is asked for.
NEUTRAL = {"kraft": "#C4A57D", "stone": "#BDB5A6", "grey": "#8C8D8F", "charcoal": "#5C5D61"}
QUIET = {"teal": TEAL, "plum": "#8A5A83", "clay": "#A9765C", "slate": "#66788C", "sage": "#8FA876", "sand": "#CDB089"}
BRIGHT = {"red": RED, "navy": "#3B5787", "gold": GOLD, "green": "#4F8A5B", "orange": "#E08A4A"}
COLOURS = NEUTRAL | QUIET | BRIGHT
POLITICAL = ("ballot_box", "megaphone", "stamp", "scales", "id", "form", "envelope", "bridge")
BRASS, DARK, DIAL = "#B79A5E", "#4B5563", "#B9655A"
# Objects that are about money, or that stand for an ID. They only appear when a scene asks for them by name.
MARKS = {**dict.fromkeys(("coin", "coins", "cash", "piggy", "wallet", "bank_card"), ("money",)), "id": ("id_tag",)}
FACES = ("none", "smug", "panic", "beaten", "calm", "happy")
PAPER, PAPER_DARK, GREY, WOOD, WOOD_DARK, STEEL = "#FFFEFA", "#DDD8CB", "#A99F8C", "#B9814A", "#8F5F33", "#9AA5B1"


@dataclass
class Board:
    c: Ink
    accent: str
    design: str = ""
    anchors: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Prop:
    draw: Callable[[Board], None]
    w: int
    h: int
    what: str
    tinted: bool                                    # takes a colour
    face: tuple[float, float, float] | None         # where a face can go: x, y, size
    text: tuple[int, int, int, int] | None          # where the page may put words
    designs: tuple[str, ...] = ()


PROPS: dict[str, Prop] = {}
FACE_DESIGN = {"clock": "alarm"}                    # the design that has room for a face


def prop(name: str, w: int, h: int, what: str, tinted: bool = False, face=None, text=None, designs=()):
    def add(fn):
        PROPS[name] = Prop(fn, w, h, what, tinted, face, text, designs)
        return fn
    return add


def colours(name: str) -> tuple[list[str], list[str]]:
    """The colours a prop may be asked for, and the ones an open colour is picked from."""
    if not PROPS[name].tinted:
        return [], []
    return (list(NEUTRAL), list(NEUTRAL)) if name in POLITICAL else ([*QUIET, *BRIGHT, *NEUTRAL], list(QUIET))


def bars(c: Ink, x: float, y: float, widths, step: float, thick: float = 18, colour: str = GREY) -> None:
    """Grey lines that stand for writing. Never real words."""
    for i, w in enumerate(widths):
        c.fill(box(x, y + i * step, x + w, y + i * step + thick, thick * .45), colour, 1, .4)


def object_face(c: Ink, x: float, y: float, k: float, mood: str) -> None:
    """A heavy-lidded reaction on an object."""
    dark = c.paint[round(y + 140 * k), round(x)].mean() < .5

    def at(pts):
        return place(pts, x, y, k)

    def mark(pts, width: float) -> None:
        """An ink line, with pale paint round it on a dark object so it still shows."""
        if dark:
            c.line(at(pts), (width + 16) * k, (4, 4), colour="#F3EAD3")
        c.line(at(pts), width * k, (10, 14))

    px, py = {"smug": (26, 22), "beaten": (0, 34), "calm": (8, 4)}.get(mood, (0, 0))
    r = {"panic": 12}.get(mood, 22)
    for i, sx in enumerate((-1, 1)):
        ex = sx * 112
        if mood == "happy":
            mark([(ex - 58, 22), (ex - 30, -22), (ex, -34), (ex + 30, -22), (ex + 58, 22)], 14)
        else:
            eye = at(oval(ex, 0, 78, 66))
            c.fill(eye, "#FFFFFF")
            c.fill(at(oval(ex + px, py, r, r * 1.08)), INK, 0, 0)
            c.dab(at(oval(ex + px - 7, py - 8, 6, 6)), WHITE)
            c.outline(eye, 8 * k, .3)
        if mood in ("smug", "beaten"):
            cut = -2 if mood == "smug" else 14
            t = sx * (8 if mood == "smug" else -16)
            lid = at(spline([(ex - 84, cut + t), (ex - 58, -54), (ex, -74), (ex + 58, -54), (ex + 84, cut - t)], 8))
            c.fill(lid, "#D9C693", 0)
            c.outline(lid, 5 * k, .1)
            c.line(at([(ex - 90, cut + t), (ex, cut + 2), (ex + 90, cut - t)]), 13 * k, (6, 12))
        lift = {"smug": (-14, 6)[i], "panic": 14, "beaten": -10, "happy": 14}.get(mood, 4)
        slant = {"smug": 10, "panic": 18, "beaten": 24}.get(mood, 0) * sx
        mark([(ex - 70, -88 - lift - slant), (ex, -100 - lift), (ex + 70, -88 - lift + slant)], 17)
    if mood == "smug":
        m = at(spline([(-100, 114), (-2, 132), (108, 90), (140, 74), (122, 138), (28, 176), (-66, 158)], 8))
        c.fill(m, WHITE)
        c.outline(m, 9 * k, .2)
        for i in (-40, 10, 60):
            c.line(at([(i, 126 - (i + 40) * .14), (i + 2, 166 - (i + 40) * .12)]), 4 * k, (2, 3))
    elif mood in ("panic", "happy"):
        pts = [(-64, 114), (0, 90), (64, 114), (68, 174), (0, 194), (-68, 172)] if mood == "panic" else \
            [(-86, 96), (0, 112), (88, 94), (62, 158), (0, 182), (-60, 160)]
        m = at(spline(pts, 8))
        c.fill(m, "#5B1D1C")
        c.outline(m, 9 * k, .2)
    else:
        mark([(-66, 124), (0, 150), (68, 122)] if mood == "calm" else
             [(-80, 164), (-22, 132), (28, 134), (88, 168)], 13)


# ------------------------------------------------------------ flat things, also used in a hand
def sample_id(c: Ink, x: float, y: float, w: float, accent: str = TEAL) -> None:
    """A made-up card: a plain portrait shape, grey lines and the word SAMPLE. No flag, seal, code or number."""
    k = w / 560
    c.shape(box(x, y, x + w, y + 347 * k, 26 * k), "#FFF9EA", (-9, -9), 8 * max(k, .75), "#E5DAC0")
    c.fill(box(x + 8 * k, y + 8 * k, x + w - 8 * k, y + 78 * k, 18 * k), accent, 1)
    bars(c, x + 190 * k, y + 34 * k, (180 * k,), 0, 20 * k, "#FFF9EA")
    c.shape(box(x + 34 * k, y + 104 * k, x + 196 * k, y + 314 * k, 12 * k), "#BFDCD6", width=5 * max(k, .75))
    c.fill(spline([(x + 42 * k, y + 310 * k), (x + 58 * k, y + 256 * k), (x + 115 * k, y + 234 * k),
                   (x + 172 * k, y + 256 * k),
                   (x + 188 * k, y + 310 * k)]), "#8F98A3", 0)
    c.fill(oval(x + 115 * k, y + 184 * k, 40 * k, 48 * k), "#8F98A3", 0)
    bars(c, x + 226 * k, y + 110 * k, (290 * k, 220 * k), 44 * k, 18 * k)
    c.lettering("SAMPLE", x + 376 * k, y + 226 * k, 60 * k, RED, bold=1.6 * k)


def phone_body(c: Ink, x: float, y: float, w: float, accent: str = NAVY) -> None:
    k = w / 400
    c.shape(box(x, y, x + w, y + 740 * k, 54 * k), accent if accent != GOLD else "#B9861F", (-12 * k, -10 * k),
            9 * max(k, .8))
    c.shape(box(x + 26 * k, y + 64 * k, x + w - 26 * k, y + 668 * k, 20 * k), "#DDF0EC", width=6 * max(k, .75))
    c.fill(box(x + 150 * k, y + 28 * k, x + 250 * k, y + 40 * k, 6 * k), "#8FA0B8", 0)
    c.fill(box(x + 142 * k, y + 698 * k, x + 258 * k, y + 712 * k, 7 * k), "#8FA0B8", 0)


def _phone_held(c: Ink, x: float, y: float, w: float) -> None:
    phone_body(c, x, y, w)
    k = w / 400
    c.shape(box(x + 60 * k, y + 110 * k, x + 340 * k, y + 250 * k, 18 * k), WHITE, width=5)
    bars(c, x + 88 * k, y + 146 * k, (220 * k, 160 * k), 46 * k, 20 * k)
    bars(c, x + 70 * k, y + 310 * k, (250 * k, 190 * k, 230 * k), 60 * k, 24 * k, "#9DB8B4")


def form_sheet(c: Ink, x: float, y: float, w: float, accent: str = TEAL) -> None:
    k = w / 420
    c.shape(poly([(x + 6 * k, y + 8 * k), (x + 414 * k, y), (x + w, y + 370 * k), (x + 410 * k, y + 530 * k),
                  (x + 10 * k, y + 536 * k), (x, y + 250 * k)]), PAPER, (-11, -11), 8 * max(k, .85), PAPER_DARK)
    c.fill(box(x + 40 * k, y + 44 * k, x + 376 * k, y + 94 * k, 10 * k), accent, 1)
    for i, length in enumerate((120, 160, 104, 140)):
        yy = y + (130 + i * 96) * k
        bars(c, x + 44 * k, yy, (length * k,), 0, 17 * k)
        c.outline(box(x + 44 * k, yy + 29 * k, x + 374 * k, yy + 67 * k, 8 * k), 4.5 * max(k, .8), .1)


def envelope(c: Ink, x: float, y: float, w: float, accent: str = KRAFT) -> None:
    k = w / 600
    colour = "#EBD3A4" if accent == KRAFT else accent
    c.shape(box(x, y, x + w, y + 384 * k, 18 * k), colour, (-12 * k, -12 * k), 8.5 * max(k, .8))
    c.line([(x + 14 * k, y + 372 * k), (x + 230 * k, y + 196 * k)], 5.5 * max(k, .8), (4, 14), smooth=False)
    c.line([(x + 586 * k, y + 372 * k), (x + 370 * k, y + 196 * k)], 5.5 * max(k, .8), (4, 14), smooth=False)
    c.shape(poly([(x + 8 * k, y + 8 * k), (x + 592 * k, y + 8 * k), (x + 318 * k, y + 232 * k),
                  (x + 282 * k, y + 232 * k)]),
            darker(colour, 1.06), (0, -10 * k), 7.5 * max(k, .8))


def cash_bundle(c: Ink, x: float, y: float, w: float) -> None:
    """A banded bundle of paper slips with one peso sign. Not a real note: no number, portrait or colour of one."""
    k = w / 560
    for i in range(4):
        dy = (3 - i) * 22 * k
        c.shape(box(x + i * 3 * k, y + dy + 20 * k, x + w - (3 - i) * 3 * k, y + dy + 250 * k, 12 * k),
                "#A8C9A0" if i % 2 else "#C2DAB8",
                width=6.5 * max(k, .8))
    c.outline(box(x + 34 * k, y + 46 * k, x + w - 30 * k, y + 226 * k, 10 * k), 4.5 * max(k, .75), .1)
    c.shape(box(x + 210 * k, y + 14 * k, x + 350 * k, y + 256 * k, 4), "#F6E7BE", (-6, 0), 6.5 * max(k, .8))
    c.lettering("₱", x + 280 * k, y + 136 * k, 120 * k, INK, "montserrat")


def folder(c: Ink, x: float, y: float, w: float, accent: str = GOLD) -> None:
    k = w / 560
    colour = "#E9B95C" if accent == GOLD else accent
    c.shape(poly([(x, y + 12 * k), (x + 16 * k, y), (x + 190 * k, y), (x + 226 * k, y + 46 * k),
                  (x + w - 6 * k, y + 46 * k),
                  (x + w - 6 * k, y + 380 * k), (x, y + 380 * k)]), darker(colour, .86), width=8 * max(k, .8))
    c.shape(poly([(x + 34 * k, y + 28 * k), (x + 520 * k, y + 22 * k), (x + 524 * k, y + 300 * k),
                  (x + 34 * k, y + 300 * k)]), PAPER,
            width=6 * max(k, .75))
    c.shape(poly([(x, y + 96 * k), (x + w, y + 84 * k), (x + w - 6 * k, y + 392 * k), (x + 4 * k, y + 392 * k)]),
            colour,
            (-12 * k, -12 * k), 8 * max(k, .8))


HELD = {"id": (sample_id, .62), "phone": (_phone_held, 1.85), "form": (form_sheet, 1.276), "envelope": (envelope, .64),
        "cash": (cash_bundle, .56), "folder": (folder, .70)}


@prop("id", 660, 450, "sample ID card: a plain portrait shape, grey lines and the word SAMPLE, no real layout", True)
def _id(b: Board) -> None:
    sample_id(b.c, 50, 48, 560, b.accent)


@prop("phone", 500, 840, "smartphone with a blank screen for words", True, (250, 250, .74), (96, 420, 404, 690))
def _phone(b: Board) -> None:
    phone_body(b.c, 50, 46, 400, b.accent)


@prop("form", 520, 640, "paper form with empty boxes to fill in", True)
def _form(b: Board) -> None:
    form_sheet(b.c, 50, 46, 420, b.accent)


@prop("envelope", 700, 490, "closed paper envelope", True)
def _envelope(b: Board) -> None:
    envelope(b.c, 50, 48, 600, b.accent)


@prop("cash", 660, 420, "bundle of plain paper slips with a band and a peso sign, not a real banknote")
def _cash(b: Board) -> None:
    cash_bundle(b.c, 50, 46, 560)


@prop("folders", 760, 700, "stuffed paper folders with tabs, one behind another, for paperwork and backlog")
def _folders(b: Board) -> None:
    c = b.c
    for i, (tab, colour) in enumerate(((.60, "#8FA0B8"), (.10, "#C8A98C"), (.36, "#8DB5A9"), (.06, "#E6C78C"))):
        x, y, w, h = 156 - i * 34, 60 + i * 92, 500, 318
        t = x + w * tab
        c.shape(poly([(x, y + 40), (t, y + 40), (t + 18, y), (t + 150, y), (t + 168, y + 40), (x + w, y + 40),
                      (x + w, y + h), (x, y + h)]), darker(colour, .88), width=8)
        c.shape(box(t + 42, y + 14, t + 126, y + 34, 4), PAPER, width=4)
        for dx, dy, lean in ((26, 34, -6), (60, 46, 5)):                          # loose papers sticking out of the top
            c.shape(poly([(x + dx, y + dy + lean + 14), (x + w - 70 + dx, y + dy - lean + 14),
                          (x + w - 66 + dx, y + h - 20), (x + dx, y + h - 20)]), PAPER, width=6)
        c.shape(poly([(x - 8, y + 88), (x + w + 8, y + 80), (x + w, y + h + 6), (x, y + h + 6)]), colour, (-12, -12),
                8.5)


@prop("checklist", 720, 940, "clipboard with a sheet; the bottom half is free for words", False, (366, 340, .96),
      (150, 540, 570, 780))
def _checklist(b: Board) -> None:
    c = b.c
    c.shape(poly([(70, 110), (640, 90), (652, 500), (634, 806), (586, 852), (530, 820), (330, 842), (88, 820),
                  (62, 500)]),
            "#FFF6DC", (-14, -13), 9, "#E6D6AC")
    c.shape(poly([(634, 806), (586, 852), (530, 820), (578, 792)]), "#D9C693", width=6.5)
    c.shape(box(246, 62, 462, 132, 18), STEEL, (-6, -8), 8)
    c.shape(oval(354, 66, 32, 25), CREAM, width=7)


@prop("todo", 640, 800, "checklist sheet with three boxes ticked and one left open", True)
def _todo(b: Board) -> None:
    c = b.c
    c.shape(poly([(60, 60), (576, 50), (586, 430), (574, 742), (66, 750), (52, 400)]), PAPER, (-13, -12), 9, PAPER_DARK)
    c.fill(box(104, 104, 536, 168, 12), b.accent, 1)
    for i, width in enumerate((300, 240, 280, 210)):
        y = 224 + i * 128
        c.shape(box(106, y, 182, y + 76, 12), WHITE, width=7.5)
        bars(c, 214, y + 28, (width,), 0, 22)
        if i < 3:
            c.line([(116, y + 34), (140, y + 62), (206, y - 24)], 17, (6, 12), smooth=False)


@prop("receipt", 480, 780, "long paper receipt with a torn edge", False, (240, 250, .7), (110, 400, 370, 640))
def _receipt(b: Board) -> None:
    zig = [(60 + i * 30, 730 if i % 2 else 704) for i in range(13)][::-1]
    b.c.shape(poly([(64, 52), (416, 46), (424, 400), *zig, (56, 400)]), PAPER, (-11, -10), 8, PAPER_DARK)
    b.c.line([(104, 112), (240, 108), (378, 112)], 5, (4, 4))
    bars(b.c, 104, 662, (120,), 0, 16)
    bars(b.c, 300, 662, (76,), 0, 16)


# ------------------------------------------------------------ public life
@prop("ballot_box", 660, 720, "ballot box with a folded ballot going in, no marks on it", True, (330, 500, .78))
def _ballot(b: Board) -> None:
    c = b.c
    c.shape(poly([(64, 340), (596, 340), (596, 660), (64, 660)]), b.accent, (-18, -14), 9)
    c.shape(poly([(44, 340), (120, 262), (540, 262), (616, 340)]), darker(b.accent, 1.14), width=8.5)
    c.shape(box(226, 292, 434, 314, 10), INK, width=4)
    c.shape(poly([(250, 70), (430, 60), (424, 300), (236, 300)]), PAPER, (-9, 0), 8, PAPER_DARK)
    c.line([(252, 178), (340, 172), (426, 176)], 4, (6, 8))
    for y in (104, 206):
        c.shape(box(282, y, 312, y + 30, 5), WHITE, width=5)
        bars(c, 328, y + 8, (70,), 0, 14)
    c.line([(286, 218), (296, 230), (322, 196)], 9, (4, 8), smooth=False)
    c.shape(poly([(212, 300), (448, 300), (456, 322), (204, 322)]), darker(b.accent, .9), width=6)


@prop("gavel", 760, 600, "wooden gavel striking its block, for courts and rulings")
def _gavel(b: Board) -> None:
    c = b.c
    c.shape(spline([(120, 480), (330, 456), (540, 480), (552, 530), (330, 556), (108, 530)]), WOOD_DARK, (0, -14), 9)
    c.shape(oval(330, 482, 196, 30), WOOD, width=7)
    c.shape(tube([(360, 262), (540, 206), (700, 150)], 34, 46), WOOD, (-4, -10), 8.5)

    def head(pts):
        return place(pts, 300, 280, 1, 18)

    c.shape(head(box(-96, -118, 96, 118, 18)), "#A86D3A", (-16, -8), 9)
    for x in (-122, 122):
        c.shape(head(box(x - 34, -134, x + 34, 134, 22)), WOOD, (-10, -8), 8.5)
    for x in (-52, 52):
        c.shape(head(box(x - 9, -120, x + 9, 120, 6)), BRASS, width=5)
    for a, d in ((-152, 40), (-182, 52), (2, 46), (30, 44)):
        t = np.deg2rad(a)
        p = (330 + np.cos(t) * 236, 452 + np.sin(t) * 66)
        c.line([p, (p[0] + np.cos(t) * d, p[1] + np.sin(t) * d - 8)], 8, (4, 12))


@prop("scales", 760, 760, "balance scales in level, for fairness and comparing two sides", True)
def _scales(b: Board) -> None:
    c = b.c
    c.shape(spline([(250, 700), (290, 640), (380, 620), (470, 640), (510, 700), (380, 712)]), b.accent, (0, -10), 8.5)
    c.shape(tube([(380, 150), (380, 400), (380, 640)], 24, 34), BRASS, (-6, 0), 8)
    c.shape(tube([(130, 176), (250, 166), (380, 150), (510, 166), (630, 176)], 22, 22), BRASS, (0, -6), 8)
    c.shape(oval(380, 132, 40), BRASS, (-6, -6), 8)
    for x in (146, 614):
        for dx in (-94, 94):
            c.line([(x, 186), (x + dx, 400)], 5.5, (3, 3), smooth=False)
        c.shape(oval(x, 184, 14), b.accent, width=6)
        c.shape(spline([(x - 108, 398), (x, 392), (x + 108, 398), (x + 76, 456), (x, 476), (x - 76, 456)]), b.accent,
                (-8, -10), 8)
    b.anchors |= {"left": (146, 392), "right": (614, 392)}


@prop("stamp", 560, 620, "rubber stamp with a wooden handle and a plain face, no seal", True)
def _stamp(b: Board) -> None:
    c = b.c
    c.shape(box(92, 500, 468, 560, 12), b.accent, (-6, -10), 8)
    c.shape(poly([(110, 400), (450, 400), (476, 506), (84, 506)]), WOOD, (-14, -8), 8.5)
    c.shape(spline([(236, 404), (244, 300), (224, 220), (204, 130), (280, 62), (356, 130), (336, 220), (316, 300),
                    (324, 404)]),
            "#A86D3A", (-14, -6), 8.5)
    c.line([(246, 112), (262, 92), (286, 84)], 8, (6, 10), colour="#E3B57E")


@prop("megaphone", 720, 560, "megaphone with sound lines, for announcements", True)
def _megaphone(b: Board) -> None:
    c = b.c
    c.shape(tube([(232, 320), (252, 420), (262, 486)], 58, 52), STEEL, (-8, 0), 8)
    c.shape(box(84, 190, 180, 346, 26), STEEL, (-8, -8), 8)
    c.shape(poly([(168, 190), (478, 74), (478, 452), (168, 346)]), b.accent, (-6, -20), 9)
    c.shape(oval(480, 263, 44, 194), darker(b.accent, 1.16), width=8.5)
    c.shape(oval(484, 263, 24, 136), darker(b.accent, .62), width=6)
    for y0, y1 in ((150, 108), (262, 262), (376, 418)):
        c.line([(556, y0), (606, (y0 + y1) / 2), (656, y1)], 11, (6, 12))


@prop("magnifier", 560, 616, "magnifying glass, for checking and looking closer")
def _magnifier(b: Board) -> None:
    c = b.c
    c.shape(tube([(350, 360), (420, 450), (482, 532)], 56, 66), "#8B4A2B", (-8, 0), 8.5)
    c.shape(oval(236, 230, 176), STEEL, (-9, -10), 9)
    c.shape(oval(236, 230, 134), "#D9EEF0", width=7)
    c.dab(spline([(130, 262), (150, 160), (236, 112), (200, 170), (176, 250)]), "#F4FBFB")
    c.line([(152, 206), (170, 164), (206, 134)], 12, colour=WHITE)
    b.anchors["lens"] = (236, 230)


# ------------------------------------------------------------ money
def coin(c: Ink, x: float, y: float, r: float) -> None:
    c.shape(oval(x, y, r), GOLD, (-r * .09, -r * .09), max(5.5, r * .09), "#D08F1C")
    c.outline(oval(x, y, r * .76), max(3.4, r * .05), .1)
    c.lettering("₱", x, y, r * 1.0, "#7A4A0E", "montserrat")


@prop("coin", 420, 420, "one large coin with a peso sign")
def _coin(b: Board) -> None:
    coin(b.c, 206, 202, 156)
    b.c.line([(88, 190), (108, 130), (160, 92)], 10, colour="#FFE9A8")


@prop("coins", 700, 560, "three growing stacks of peso coins, for saving or rising cost")
def _coins(b: Board) -> None:
    c = b.c
    for x, n in ((150, 3), (350, 6), (550, 9)):
        for i in range(n):
            y = 480 - i * 38
            dx = (0, 7, -5, 4, -8)[(i + n) % 5]
            side = np.vstack([arc(x + dx, y, 88, 26, 0, 180), arc(x + dx, y - 32, 88, 26, 180, 360)])
            c.shape(poly(side), GOLD, (-12, 0), 7, "#D08F1C")
            for q in (-60, -36, -10, 18, 44, 66):
                h = 26 * np.sqrt(max(0, 1 - (q / 88) ** 2))
                c.line([(x + dx + q, y + h - 8), (x + dx + q, y + h - 24)], 3, (2, 2), smooth=False)
            if i == n - 1:
                c.shape(oval(x + dx, y - 32, 88, 26), "#FFD265", width=7)
                c.outline(oval(x + dx, y - 32, 62, 16), 3.6, .1)


@prop("piggy", 700, 580, "piggy bank with a coin dropping in, for savings")
def _piggy(b: Board) -> None:
    c = b.c
    body = "#E8A39A"
    for x in (214, 452):
        c.shape(box(x, 410, x + 78, 520, 18), darker(body, .88), width=8)
    c.shape(tube([(120, 306), (74, 296), (52, 262), (78, 240), (96, 264)], 20, 15), body, (-3, -3), 6.5)
    c.shape(spline([(92, 320), (130, 200), (270, 150), (430, 160), (540, 222), (580, 320), (530, 420), (400, 470),
                    (240, 468),
                    (128, 424)]), body, (-18, -16), 9.5)
    c.shape(spline([(416, 176), (440, 108), (508, 152), (506, 214), (456, 218)]), body, (-6, -6), 8)
    c.line([(448, 148), (470, 178), (466, 204)], 5)
    c.shape(box(556, 272, 634, 372, 34), darker(body, 1.1), (-5, -6), 8)
    for y in (306, 336):
        c.fill(oval(596, y, 8, 10), INK, 0, 0)
    c.fill(oval(500, 266, 11, 13), INK, 0, 0)
    c.dab(oval(496, 261, 4, 4), WHITE)
    c.line([(500, 390), (530, 396), (552, 380)], 7, (6, 8))
    c.shape(box(252, 152, 358, 170, 8), INK, width=4)
    coin(c, 304, 98, 54)
    c.shape(poly([(246, 150), (364, 150), (366, 168), (244, 168)]), darker(body, .9), width=5.5)


@prop("wallet", 640, 500, "wallet with one peso slip left in it", False, (270, 320, .6))
def _wallet(b: Board) -> None:
    c = b.c
    c.shape(poly([(180, 70), (470, 58), (480, 250), (188, 260)]), "#C2DAB8", (-8, 0), 7.5)
    c.lettering("₱", 326, 130, 92, INK, "montserrat")
    c.shape(box(56, 172, 570, 448, 34), "#8B4A2B", (-16, -14), 9.5)
    c.line([(84, 214), (300, 206), (544, 214)], 4.5, (8, 8), colour="#C98A5C")
    c.shape(box(452, 270, 590, 352, 26), "#A65F38", (-5, -6), 8)
    c.shape(oval(492, 311, 15), GOLD, width=5.5)


# ------------------------------------------------------------ flow, loss and building
@prop("bucket", 620, 740, "leaking bucket with water running out, for money or supply lost", True, (268, 340, .54))
def _bucket(b: Board) -> None:
    c = b.c
    c.line([(120, 190), (150, 70), (300, 36), (452, 70), (482, 190)], 12, (4, 4))
    c.shape(spline([(250, 650), (340, 622), (470, 616), (560, 640), (548, 676), (440, 692), (300, 686)]), "#6FB7D6",
            (-6, -6), 7.5)
    c.shape(poly([(96, 190), (506, 190), (450, 590), (152, 590)]), b.accent, (-20, 0), 9.5)
    c.shape(oval(301, 190, 206, 44), darker(b.accent, .72), width=8.5)
    c.shape(oval(301, 200, 170, 28), "#6FB7D6", width=6)
    c.line([(176, 202), (230, 212), (290, 208)], 6, colour="#CDEBF5")
    c.shape(spline([(374, 448), (414, 434), (436, 462), (420, 498), (380, 492)]), INK, width=5)
    c.shape(spline([(394, 466), (424, 462), (468, 494), (496, 560), (500, 652), (452, 656), (450, 570), (430, 514),
                    (396, 492)]),
            "#6FB7D6", width=6.5)
    c.line([(430, 480), (464, 530), (474, 620)], 5, colour="#CDEBF5")


@prop("pipe", 800, 584, "big straight water pipe with bolted joints: water flows out of its open end, or it leaks from "
      "a crack", True, designs=("flow", "leak"))
def _pipe(b: Board) -> None:
    c, blue, pale, leak = b.c, "#6FB7D6", "#CDEBF5", b.design == "leak"
    end = 742 if leak else 600
    if leak:
        c.shape(spline([(190, 494), (330, 470), (520, 472), (620, 496), (590, 522), (400, 530), (220, 522)]), blue,
                (-6, -5), 7.5)
    else:
        c.shape(spline([(584, 150), (660, 170), (712, 260), (726, 400), (748, 506), (600, 514), (606, 400), (596, 290),
                        (560, 250)]), blue, (-9, 0), 8)
        for x in (650, 684):
            c.line([(x - 22, 230), (x, 350), (x + 10, 480)], 6, colour=pale)
    c.shape(box(62, 120, end, 284, 10), b.accent, (0, -26), 9.5)
    c.line([(150, 150), (200, 146), (262, 148)], 9, colour=WHITE)
    for x in (58, 336, *((686,) if leak else ())):                                # bolted joints
        c.shape(box(x, 98, x + 34, 306, 8), STEEL, (-5, -8), 8)
        c.shape(box(x + 34, 98, x + 68, 306, 8), darker(STEEL, .86), (-5, -8), 8)
        for y in (134, 202, 270):
            c.shape(oval(x + 34, y, 13), darker(STEEL, 1.2), width=5)
    if leak:
        c.shape(poly([(500, 226), (524, 196), (540, 220), (570, 200), (560, 236), (592, 250), (548, 258), (530, 284),
                      (520, 252)]), INK, width=4)
        for pts in ([(546, 250), (566, 330), (574, 478)], [(530, 254), (488, 330), (452, 478)],
                    [(538, 250), (522, 360), (520, 480)]):
            c.shape(tube(pts, 22, 30), blue, width=6.5)
            c.line([(x - 2, y + 22) for x, y in pts[:2]] + [(pts[2][0] - 2, pts[2][1] - 40)], 5, colour=pale)
    else:
        c.shape(oval(end, 202, 34, 84), darker(b.accent, .74), width=8.5)
        c.fill(oval(end + 5, 226, 22, 50), blue, 0)


@prop("bridge", 1024, 560, "bridge over water, for public works and for closing a gap", True)
def _bridge(b: Board) -> None:
    c = b.c
    c.shape(spline([(60, 430), (240, 416), (500, 424), (760, 414), (940, 430), (930, 500), (500, 512), (70, 500)]),
            "#6FB7D6",
            (0, -16), 8)
    for x, y in ((150, 468), (420, 474), (640, 462), (830, 474)):
        c.line([(x - 34, y), (x, y - 8), (x + 38, y)], 5.5, colour="#CDEBF5")
    for x in (306, 694):
        c.shape(poly([(x - 30, 250), (x + 30, 250), (x + 40, 452), (x - 40, 452)]), "#CFC6B2", (-10, 0), 8.5)
    for x0, x1 in ((90, 306), (306, 694), (694, 910)):
        mid, span = (x0 + x1) / 2, x1 - x0
        c.line(arc(mid, 252, span / 2, 150 if span > 300 else 84, 180, 360), 17, (3, 3))
        for t in np.linspace(.2, .8, 5 if span > 300 else 3):
            x = x0 + span * t
            c.line([(x, 250), (x, 252 - (150 if span > 300 else 84) * np.sqrt(1 - (2 * t - 1) ** 2))], 5.5, (2, 2),
                   smooth=False)
    c.shape(poly([(44, 238), (956, 238), (950, 290), (50, 290)]), b.accent, (0, -14), 9)
    c.line([(90, 256), (400, 254), (900, 256)], 5, (12, 20), colour=CREAM)
    for x in (44, 956):
        sx = 1 if x < 500 else -1
        c.shape(spline([(x - sx * 2, 286), (x + sx * 70, 286), (x + sx * 84, 380), (x + sx * 110, 460),
                        (x - sx * 2, 470)]),
                "#8FA876", (-6, -10), 8)


@prop("road", 800, 640, "road running into the distance, for roads, plans and progress")
def _road(b: Board) -> None:
    c = b.c
    c.shape(spline([(50, 560), (60, 330), (240, 262), (380, 250), (520, 262), (700, 330), (712, 560), (380, 576)]),
            "#A6BD86",
            (0, -14), 9)
    c.shape(poly([(336, 226), (424, 226), (648, 572), (112, 572)]), "#6B6F78", (-18, 0), 9)
    for y, w, h in ((258, 7, 34), (322, 11, 48), (404, 17, 62), (502, 24, 60)):
        c.fill(poly([(380 - w * .8, y), (380 + w * .8, y), (380 + w * 1.2, y + h), (380 - w * 1.2, y + h)]), "#FFF3C9",
               1)
    for pts in ([(340, 240), (250, 382), (146, 560)], [(420, 240), (510, 382), (614, 560)]):
        c.line(pts, 6, (6, 6), smooth=False, colour=CREAM)
    for x, y, k in ((196, 258, .8), (576, 252, 1.0)):
        c.shape(box(x - 9 * k, y - 30 * k, x + 9 * k, y + 46 * k, 4), WOOD_DARK, width=6)
        c.shape(spline(place([(-66, 0), (-58, -62), (0, -108), (60, -60), (68, 0), (0, 22)], x, y - 28 * k, k)),
                "#5F8F5A",
                (-10, -10), 8)


@prop("ship", 900, 620, "cargo ship at sea, for trade, imports and seafarers", True)
def _ship(b: Board) -> None:
    c = b.c
    c.shape(box(590, 150, 780, 372, 12), WHITE, (-12, 0), 8.5, "#D8D2BE")
    for y in (186, 250):
        for x in (614, 668, 722):
            c.shape(box(x, y, x + 36, y + 34, 8), "#A9D3DC", width=5)
    c.shape(box(650, 76, 722, 156, 10), RED if b.accent != RED else NAVY, (-8, 0), 8)
    for row, (y, xs) in enumerate(((290, (150, 258, 366, 474)), (214, (204, 312, 420)), (138, (258, 366)))):
        for i, x in enumerate(xs):
            c.shape(box(x, y, x + 106, y + 76, 5), ("#D98A6C", "#8FA876", "#E9B95C", "#7FB5AE")[(i + row) % 4], (-6, 0),
                    7)
            for q in (26, 52, 78):
                c.line([(x + q, y + 14), (x + q, y + 62)], 3.6, (3, 3), smooth=False)
    c.shape(spline([(70, 350), (120, 366), (480, 368), (800, 364), (850, 344), (800, 470), (740, 520), (460, 530),
                    (170, 520),
                    (110, 450)]), b.accent, (-10, -16), 9.5)
    c.line([(130, 410), (460, 420), (810, 404)], 6, (14, 20), colour=CREAM)
    wave = [(60, 498)]
    for i in range(8):
        wave += [(95 + i * 100, 470), (144 + i * 100, 498)]
    c.shape(spline([*wave[:-1], (838, 498), (836, 562), (450, 574), (64, 562)], 8), "#6FB7D6", (0, -12), 8.5)


@prop("rice_sack", 560, 676, "open sack full of rice, no brand, for food and prices", False, (280, 430, .7))
def _sack(b: Board) -> None:
    c = b.c
    c.shape(spline([(150, 190), (190, 110), (280, 70), (372, 110), (412, 190), (280, 220)]), WHITE, (-10, -8), 8,
            "#DDD6C4")
    rng = np.random.default_rng(5)
    for x, y in zip(rng.uniform(190, 372, 20), rng.uniform(112, 180, 20)):
        c.line([(x, y), (x + 9, y - 5)], 4, (2, 3), colour="#BDB49E")
    c.shape(spline([(120, 220), (86, 400), (92, 570), (150, 614), (280, 622), (412, 614), (470, 570), (476, 400),
                    (442, 220)]),
            "#DDBB84", (-20, -14), 9.5)
    c.shape(spline([(104, 190), (190, 164), (280, 200), (372, 164), (458, 190), (462, 244), (372, 258), (280, 250),
                    (188, 258),
                    (100, 244)]), "#E9CE9F", (-6, -8), 8.5)
    for pts in ([(140, 292), (128, 400), (136, 520)], [(424, 300), (434, 420), (424, 530)],
                [(180, 560), (280, 576), (380, 562)]):
        c.line(pts, 4.5, (20, 30))


@prop("fish", 760, 470, "whole fish, for fishers, markets and food", True)
def _fish(b: Board) -> None:
    c = b.c
    c.shape(spline([(560, 226), (640, 130), (710, 90), (690, 226), (712, 372), (640, 330)]), darker(b.accent, .9),
            (-6, -8), 8.5)
    c.shape(spline([(290, 110), (360, 50), (470, 60), (520, 140)]), darker(b.accent, .9), width=8)
    c.shape(spline([(330, 356), (380, 410), (450, 400), (460, 340)]), darker(b.accent, .9), width=8)
    body = [(52, 236), (130, 148), (290, 100), (450, 130), (600, 222), (600, 246), (450, 340), (290, 372), (130, 326)]
    c.shape(spline(body), b.accent, (0, 0), 9.5)
    c.dab(spline([(80, 266), (200, 300), (400, 296), (570, 250), (440, 330), (290, 364), (150, 326)]), "#E9EEE9", .8)
    c.line([(214, 140), (246, 226), (212, 330)], 8, (8, 10))
    for x, y in ((300, 176), (370, 176), (440, 190), (334, 232), (404, 232), (474, 232), (300, 288), (370, 290),
                 (440, 280)):
        c.line(arc(x, y, 18, 22, -70, 70), 4.6, (4, 6))
    c.shape(oval(142, 210, 30), WHITE, width=7)
    c.fill(oval(140, 211, 14), INK, 0, 0)
    c.dab(oval(135, 205, 5), WHITE)
    c.line([(60, 252), (92, 258), (112, 250)], 6.5, (4, 8))


# ------------------------------------------------------------ ideas and time
@prop("lightbulb", 520, 720, "glowing lightbulb, for an idea, or for electricity", False, (258, 250, .62))
def _bulb(b: Board) -> None:
    c = b.c
    for a in (200, 235, 270, 305, 340):
        t = np.deg2rad(a)
        c.line([(258 + np.cos(t) * 190, 262 + np.sin(t) * 190), (258 + np.cos(t) * 226, 262 + np.sin(t) * 226)], 12,
               (6, 10))
    c.shape(spline([(258, 100), (366, 140), (410, 250), (372, 350), (326, 420), (318, 480), (198, 480), (190, 420),
                    (144, 350),
                    (106, 250), (150, 140)]), "#FFD75E", (-14, -12), 9.5, "#EDB432")
    c.line([(164, 250), (176, 190), (216, 152)], 13, colour="#FFF6CF")
    c.line([(214, 470), (204, 400), (232, 366), (258, 400), (286, 366), (312, 400), (302, 470)], 6.5, (6, 6))
    for i, y in enumerate((478, 524, 570)):
        c.shape(box(190 + i * 8, y, 326 - i * 8, y + 48, 20), STEEL, (-6, -6), 8)
    c.shape(spline([(222, 618), (294, 618), (282, 654), (234, 654)]), "#4B5563", width=7)


@prop("clock", 620, 760, "clock, for deadlines and waiting: a round wall clock, or an alarm clock with room for a face "
      "under its dial", True, (310, 548, .62), designs=("wall", "alarm"))
def _clock(b: Board) -> None:
    c = b.c
    alarm = b.design == "alarm"
    x, y, r = (310, 246, 150) if alarm else (310, 380, 250)
    if alarm:
        for sx in (-1, 1):
            c.shape(tube([(x + sx * 130, 640), (x + sx * 176, 712)], 34, 28), STEEL, width=8)
            c.shape(spline([(x + sx * 70, 106), (x + sx * 110, 40), (x + sx * 190, 70), (x + sx * 188, 150)]), STEEL,
                    (-6, -6), 8)
        c.shape(box(66, 84, 554, 690, 120), b.accent, (-16, -14), 10)
    else:
        c.shape(oval(x, y, r), b.accent, (-14, -14), 10)
    k = r / 250 if not alarm else r / 200
    c.shape(oval(x, y, 200 * k), WHITE, (8 * k, 8 * k), 7.5, "#E5DAC0")
    for i in range(12):
        t = np.deg2rad(i * 30)
        r0 = (150 if i % 3 == 0 else 166) * k
        c.line([(x + np.cos(t) * r0, y + np.sin(t) * r0), (x + np.cos(t) * 184 * k, y + np.sin(t) * 184 * k)],
               (12 if i % 3 == 0 else 7) * max(k, .8), (2, 3), smooth=False)
    c.line([(x, y), (x, y - 128 * k)], 13 * max(k, .8), (3, 8), smooth=False)
    c.line([(x, y), (x + 86 * k, y + 44 * k)], 16 * max(k, .8), (3, 8), smooth=False)
    c.shape(oval(x, y, 17 * max(k, .8)), DIAL, width=6)


@prop("calendar", 560, 600, "tear-off calendar page, blank, with room for a date", True, None, (90, 220, 470, 466))
def _calendar(b: Board) -> None:
    c = b.c
    c.shape(box(50, 96, 510, 548, 24), "#E5DAC0", width=8)
    c.shape(poly([(56, 100), (506, 100), (506, 530), (460, 534), (56, 530)]), PAPER, (-10, -10), 8.5, PAPER_DARK)
    c.shape(box(50, 84, 510, 196, 22), b.accent, (-8, -8), 8.5)
    for x in (160, 400):
        c.shape(box(x - 17, 46, x + 17, 136, 17), STEEL, (-5, 0), 7)
    c.shape(poly([(506, 452), (506, 530), (430, 530)]), "#D9CFB8", width=6)


@prop("question", 460, 620, "big question mark", True)
def _question(b: Board) -> None:
    c = b.c
    hook = spline([(84, 214), (110, 112), (230, 56), (356, 110), (382, 214), (336, 290), (286, 336), (280, 414),
                   (182, 414), (180, 330), (226, 268), (276, 222), (264, 170), (228, 156), (190, 176), (176, 226)])
    c.sign("?", (hook, b.accent, (-12, -12), 10), (oval(231, 506, 58), b.accent, (-9, -9), 10))
    c.line([(120, 190), (144, 130), (196, 98)], 10, colour=WHITE)


@prop("arrow", 720, 420, "fat arrow pointing right", True)
def _arrow_right(b: Board) -> None:
    b.c.shape(poly([(50, 136), (400, 128), (392, 50), (664, 210), (404, 372), (404, 290), (58, 286)]), b.accent,
              (-12, -14), 10)


@prop("arrow_up", 460, 640, "fat arrow pointing up, for something rising", True)
def _arrow_up(b: Board) -> None:
    b.c.shape(poly([(230, 50), (410, 270), (310, 264), (318, 586), (142, 590), (148, 264), (50, 272)]), b.accent,
              (-12, -12), 10)


@prop("arrow_down", 460, 640, "fat arrow pointing down, for something falling", True)
def _arrow_down(b: Board) -> None:
    b.c.shape(poly([(230, 590), (410, 370), (312, 376), (318, 50), (142, 54), (150, 376), (50, 368)]), b.accent,
              (-12, -12), 10)


@prop("bubble", 780, 500, "empty speech bubble with room for words", False, None, (130, 100, 650, 310))
def _bubble(b: Board) -> None:
    b.c.shape(spline([(60, 200), (90, 92), (230, 54), (420, 46), (630, 66), (718, 160), (704, 290), (590, 346),
                      (390, 358),
                      (284, 354), (200, 444), (194, 344), (94, 300)], 14), "#FFFDF6", (-10, -10), 9, "#E5DAC0")
    b.anchors["tail"] = (202, 440)


# ------------------------------------------------------------ ways in, out and up
@prop("door", 560, 852, "door standing ajar, for access and opportunity", True)
def _door(b: Board) -> None:
    c = b.c
    c.shape(box(60, 50, 490, 770, 6), "#E9DDBE", (-10, 0), 9)
    c.shape(poly([(104, 94), (446, 94), (446, 768), (104, 768)]), "#FFE9A8", width=7)
    c.shape(poly([(104, 94), (368, 130), (368, 792), (104, 768)]), b.accent, (-14, 0), 9)
    for y0, y1 in ((176, 400), (470, 700)):
        c.shape(poly([(148, y0), (324, y0 + 20), (324, y1 + 12), (148, y1)]), darker(b.accent, 1.14), width=6.5)
    c.shape(oval(336, 452, 17), GOLD, width=6)


@prop("gate", 860, 700, "closed metal gate between two posts, for a barrier or a limit", True)
def _gate(b: Board) -> None:
    c = b.c
    for y in (236, 580):
        c.shape(box(140, y, 720, y + 30, 6), b.accent, width=7.5)
    for x in range(182, 690, 62):
        top = 170 - 46 * np.cos((x - 430) / 270 * np.pi / 2)
        c.shape(tube([(x, top + 14), (x, 400), (x, 618)], 21, 21), b.accent, (-4, 0), 7)
        c.shape(spline([(x - 16, top + 22), (x, top - 30), (x + 16, top + 22), (x, top + 32)]), GOLD, width=6)
    c.shape(box(398, 372, 462, 462, 12), GOLD, (-6, -6), 7.5, "#C68F1E")
    c.fill(oval(430, 408, 10), INK, 0, 0)
    c.line([(430, 408), (430, 438)], 9, (2, 3), smooth=False)
    for x in (60, 700):
        c.shape(box(x, 150, x + 104, 650, 8), "#CFC6B2", (-14, 0), 9)
        c.shape(box(x - 12, 112, x + 116, 164, 10), "#E5DCC6", (-8, -8), 8.5)
        c.shape(oval(x + 52, 84, 34), GOLD, (-6, -6), 8, "#C68F1E")


@prop("ladder", 480, 860, "ladder, for climbing step by step", True)
def _ladder(b: Board) -> None:
    c = b.c
    for i in range(6):
        y, inset = 130 + i * 122, 34 - i * 5
        c.shape(tube([(90 + inset, y), (240, y + 4), (390 - inset, y)], 30, 30), GOLD, (0, -7), 8, "#C68F1E")
    for x0, x1 in ((120, 74), (360, 406)):
        c.shape(tube([(x0, 64), ((x0 + x1) / 2, 420), (x1, 800)], 38, 42), b.accent, (-9, 0), 9)
    b.anchors["top"] = (240, 130)


@prop("steps", 820, 640, "four rising steps with a flat top, for stages and progress", True)
def _steps(b: Board) -> None:
    c = b.c
    for i in range(4):
        x, top = 56 + i * 176, 466 - i * 118
        c.shape(poly([(x, top), (x + 180, top), (x + 180, 590), (x, 590)]), darker(b.accent, .88 + .09 * i), (-14, 0),
                9)
        c.shape(poly([(x - 6, top - 22), (x + 190, top - 22), (x + 190, top + 18), (x - 6, top + 18)]), CREAM, (0, -8),
                8)
        b.anchors[f"step{i + 1}"] = (x + 90, top - 22)


@prop("key", 680, 400, "large key, for access or a solution", False)
def _key(b: Board) -> None:
    c, gold, dark = b.c, GOLD, "#C68F1E"
    c.merge([oval(176, 190, 128), tube([(270, 190), (440, 190), (620, 190)], 52, 52), box(490, 190, 536, 300, 8),
             box(572, 190, 618, 328, 8)], gold, (-10, -12), 9.5, dark)
    c.shape(oval(160, 190, 58), CREAM, width=8)
    c.line([(92, 164), (116, 118), (166, 94)], 10, colour="#FFE9A8")
    c.line([(320, 176), (440, 174), (560, 176)], 6, colour="#FFE9A8")


@prop("lock", 520, 640, "closed padlock, for security, privacy or something blocked", True, (258, 400, .66))
def _lock(b: Board) -> None:
    c = b.c
    c.shape(tube([(146, 320), (146, 190), (180, 100), (258, 70), (336, 100), (370, 190), (370, 320)], 54, 54), STEEL,
            (-8, -6), 9.5)
    c.shape(box(66, 268, 450, 586, 48), b.accent, (-18, -16), 10)
    c.line([(98, 420), (98, 340), (130, 304)], 9, colour=WHITE)


@prop("keyhole_lock", 520, 640, "closed padlock with a keyhole", True)
def _keyhole(b: Board) -> None:
    _lock(b)
    b.c.fill(oval(258, 400, 38), INK, 0, 0)
    b.c.fill(poly([(240, 410), (276, 410), (292, 506), (224, 506)]), INK, 0, 0)


@prop("box", 660, 600, "cardboard box with tape, for goods, relief packs and parcels", False, (330, 418, .52))
def _box(b: Board) -> None:
    c = b.c
    c.shape(poly([(70, 250), (590, 250), (578, 546), (82, 546)]), "#CE9F68", (-20, -14), 9.5)
    c.shape(poly([(70, 250), (160, 120), (500, 120), (590, 250)]), "#E0B782", (0, -10), 9)
    c.shape(poly([(286, 120), (374, 120), (382, 250), (278, 250)]), "#F0DDB4", width=6.5)
    c.shape(poly([(278, 250), (382, 250), (380, 320), (364, 306), (346, 322), (328, 306), (310, 322), (294, 306),
                  (280, 320)]),
            "#F0DDB4", width=6.5)


# ------------------------------------------------------------ daily life
@prop("house", 720, 680, "small family home, for housing and families", True)
def _house(b: Board) -> None:
    c = b.c
    c.shape(poly([(120, 300), (600, 300), (600, 630), (120, 630)]), "#F3E3B8", (-16, 0), 9)
    c.shape(poly([(50, 312), (220, 96), (500, 96), (670, 312)]), b.accent, (-8, -14), 9.5)
    for y, inset in ((160, 46), (226, 4)):
        c.line([(172 + inset, y), (360, y + 5), (548 - inset, y)], 5, (14, 18))
    c.shape(box(316, 400, 432, 630, 8), "#8B4A2B", (-10, 0), 8)
    c.shape(oval(408, 520, 9), GOLD, width=4.5)
    for x in (160, 474):
        c.shape(box(x, 394, x + 94, 496, 6), "#A9D3DC", width=7.5)
        c.line([(x + 47, 396), (x + 47, 494)], 5, (2, 2), smooth=False)
        c.shape(box(x - 8, 494, x + 102, 522, 6), "#8FA876", width=6.5)


AQUA, VIOLET, COPPER, PEACH, CHROME = "#7CCFC6", "#A678C4", "#C77B4A", "#F0B88A", "#D8DEE4"


@prop("jeepney", 1060, 620, "traditional jeepney: long bonnet, open side windows, and the open back entrance with its "
      "step; no name, route or fare", True)
def _jeepney(b: Board) -> None:
    c = b.c
    inside, seat = "#54392C", "#A86D3A"
    # the rack on the roof
    c.line([(176, 88), (400, 72), (640, 80)], 8, (4, 4))
    for x in (190, 300, 410, 520, 626):
        c.line([(x, 82), (x, 116)], 7, (2, 2), smooth=False)
    # inside, seen through the open side: the two long benches face each other
    c.shape(box(150, 140, 640, 300, 4), inside, width=7)
    c.shape(box(160, 214, 566, 244, 8), seat, width=5)
    c.shape(box(152, 262, 600, 300, 6), seat, width=5.5)
    for x in (262, 374, 486):
        c.line([(x, 148), (x, 200)], 4.5, (2, 2), smooth=False, colour=CHROME)
    c.line([(160, 164), (560, 164)], 6, (2, 2), smooth=False, colour=CHROME)       # the rail to hold on to
    for x in (150, 258, 366, 474, 566):
        c.shape(box(x, 136, x + 16, 302, 2), CHROME, width=5.5)
    # windscreen and the driver's open doorway
    c.shape(poly([(626, 138), (658, 138), (690, 296), (650, 296)]), "#CDE7EA", width=7.5)
    # the back, turned a little towards us: an open doorway with no door
    c.shape(poly([(44, 152), (156, 140), (156, 446), (44, 424)]), CHROME, (-8, 0), 8.5)
    c.shape(poly([(64, 170), (138, 162), (138, 434), (64, 420)]), inside, width=7)
    c.shape(poly([(64, 296), (84, 298), (84, 354), (64, 350)]), seat, width=4.6)
    c.shape(poly([(118, 300), (138, 300), (138, 362), (118, 358)]), seat, width=4.6)
    c.shape(poly([(64, 402), (138, 414), (138, 434), (64, 420)]), STEEL, width=4.6)
    for x, top in ((56, 196), (146, 190)):
        c.shape(box(x - 8, top, x + 8, top + 136, 7), WHITE, (-5, 0), 5)          # a rail to hold on to
    for x in (66, 130):
        c.line([(x, 424), (x, 476)], 8, (2, 2), smooth=False)
    c.shape(poly([(40, 466), (148, 474), (156, 496), (30, 486)]), CHROME, (0, -5), 7)             # the step
    c.line([(52, 477), (140, 484)], 4, (4, 4))
    # the low roof, with a fringe over the windows
    c.shape(spline([(30, 148), (56, 118), (340, 100), (640, 108), (716, 132), (712, 152), (380, 148), (156, 150),
                    (60, 160)], 14), darker(b.accent, .86), (0, -8), 8.5)
    for i, x in enumerate(range(166, 556, 26)):
        c.shape(poly([(x, 150), (x + 26, 150), (x + 13, 172)]), (AQUA, CREAM, VIOLET, PEACH)[i % 4], width=3.6)
    # the long flat bonnet and the upright grille
    c.shape(poly([(676, 288), (700, 268), (930, 276), (962, 296), (966, 432), (680, 436)]), CHROME, (-10, -12), 9)
    c.shape(poly([(688, 292), (706, 278), (926, 285), (950, 300), (950, 318), (688, 316)]), b.accent, width=6)
    for x in (722, 750, 778):
        c.line([(x, 334), (x + 3, 384)], 7, (4, 6), smooth=False)
    c.shape(box(944, 304, 974, 420, 6), "#B4BDC7", width=7)
    for y in (326, 350, 374, 398):
        c.line([(950, y), (968, y)], 4.5, (2, 2), smooth=False)
    for x in (820, 872):                                                        # a pair of horns on the bonnet
        c.shape(poly([(x, 262), (x + 34, 250), (x + 34, 276), (x, 268)]), CHROME, width=5)
    # the side: shiny steel with painted bands
    c.shape(poly([(150, 296), (688, 296), (700, 446), (150, 446)]), CHROME, (-12, -12), 9.5)
    c.shape(poly([(152, 314), (690, 314), (694, 366), (152, 366)]), b.accent, width=6.5)
    for i, x in enumerate(range(184, 680, 56)):
        c.fill(spline(place([(0, -19), (21, 0), (0, 19), (-21, 0)], x, 340, 1)), (CREAM, PEACH)[i % 2], 0)
        c.fill(spline(place([(0, -9), (10, 0), (0, 9), (-10, 0)], x, 340, 1)), (VIOLET, COPPER)[i % 2], 0)
    for i, x in enumerate(range(170, 690, 40)):
        c.fill(poly([(x - 18, 372), (x + 18, 372), (x, 392)]), (AQUA, VIOLET, COPPER)[i % 3], 0)
    c.line([(156, 402), (690, 402)], 4.5, (4, 4))
    c.shape(box(622, 306, 684, 432, 8), b.accent, (-5, 0), 6.5)                  # the driver's low door
    c.line([(636, 350), (656, 350)], 6, (2, 2), smooth=False)
    # lamp, bumper, wings and wheels
    c.shape(oval(930, 338, 31), "#FFF3C9", (-4, -4), 8)
    c.outline(oval(930, 338, 19), 3.6, .1)
    c.shape(box(916, 424, 1012, 456, 12), CHROME, (0, -6), 7.5)
    for x, w in ((296, 116), (846, 124)):
        c.shape(poly([*arc(x, 470, w, 112, 180, 360), *arc(x, 470, w - 24, 88, 180, 360)[::-1]]), b.accent, (-4, -4), 7)
        c.shape(oval(x, 480, 84), "#3A302C", (-8, -8), 9)
        c.shape(oval(x, 480, 46), CHROME, (-5, -5), 7)
        c.shape(oval(x, 480, 15), STEEL, width=5)
    c.shape(box(404, 440, 720, 462, 8), STEEL, (0, -5), 6.5)


@prop("medicine", 720, 640, "medicine bottle and two pills, no brand, for health", True, None, (130, 318, 388, 470))
def _medicine(b: Board) -> None:
    c = b.c
    c.shape(box(150, 50, 366, 150, 18), WHITE, (-10, 0), 8.5, "#D8D2BE")
    for x in range(176, 350, 30):
        c.line([(x, 70), (x, 130)], 4.4, (3, 3), smooth=False)
    c.shape(spline([(170, 152), (346, 152), (350, 196), (412, 240), (416, 400), (412, 560), (376, 586), (140, 586),
                    (104, 560),
                    (100, 400), (104, 240), (166, 196)]), b.accent, (-18, -10), 9.5)
    c.shape(box(106, 296, 410, 494, 4), PAPER, width=7)
    for x, y, rot, col in ((496, 558, 10, RED), (618, 560, -14, GOLD)):
        pill = place(box(-50, -23, 50, 23, 22), x, y, 1, rot)
        c.shape(pill, WHITE, width=7)
        half = place(box(-50, -23, 2, 23, 22), x, y, 1, rot)
        c.shape(half, col, width=5.5)


@prop("stethoscope", 620, 720, "stethoscope, for health care", True)
def _stethoscope(b: Board) -> None:
    c = b.c
    for sx in (-1, 1):
        c.shape(tube([(300 + sx * 96, 76), (300 + sx * 112, 170), (300 + sx * 20, 320)], 17, 19), STEEL, (-4, 0), 7)
        c.shape(tube([(300 + sx * 96, 92), (300 + sx * 74, 64)], 28, 24), DARK, width=7)
    under = tube([(300, 300), (296, 400), (230, 500), (150, 552), (106, 520), (112, 466)], 27, 27)
    over = tube([(106, 520), (112, 466), (186, 424), (300, 440), (420, 500), (466, 560)], 27, 27)       # in front
    c.shape(under, b.accent, width=8)
    c.merge([over], b.accent, width=8, join=([under], oval(108, 500, 44)))
    c.shape(tube([(300, 296), (300, 346)], 42, 38), DARK, width=7.5)
    c.shape(oval(474, 586, 84), STEEL, (-9, -9), 9)
    c.shape(oval(474, 586, 58), "#E6EDF0", (6, 6), 7, "#C9D2D8")
    c.line([(440, 572), (452, 552), (474, 544)], 8, colour=WHITE)


@prop("ambulance", 980, 600, "plain ambulance with a cross and a light on top, no name", False)
def _ambulance(b: Board) -> None:
    c, stripe = b.c, "#6F9A95"
    c.shape(box(300, 60, 420, 112, 18), "#E3B95C", (-5, -5), 8)
    c.shape(box(70, 104, 650, 470, 26), "#FBF8EE", (-14, -14), 9.5, "#DDD8CB")
    c.shape(spline([(640, 180), (760, 176), (820, 296), (910, 326), (926, 380), (922, 470), (640, 470)], 10), "#FBF8EE",
            (-10, -10), 9.5, "#DDD8CB")
    c.shape(poly([(680, 208), (748, 206), (796, 300), (680, 300)]), "#CDE7EA", width=7.5)
    c.shape(poly([(74, 336), (918, 344), (922, 390), (74, 384)]), stripe, width=7)
    c.shape(box(440, 150, 600, 270, 14), "#CDE7EA", width=7.5)
    x, y, r = 252, 226, 80
    k = r * .34
    c.shape(poly([(x - k, y - r), (x + k, y - r), (x + k, y - k), (x + r, y - k), (x + r, y + k), (x + k, y + k),
                  (x + k, y + r), (x - k, y + r), (x - k, y + k), (x - r, y + k), (x - r, y - k), (x - k, y - k)]),
            stripe, (-6, -6), 8)
    c.line([(652, 300), (652, 380), (650, 462)], 5.5, (4, 4))
    c.shape(box(672, 318, 712, 332, 6), STEEL, width=5)
    c.shape(oval(892, 414, 20), "#FBE7B2", width=6.5)
    c.shape(box(44, 430, 100, 462, 8), STEEL, width=7)
    c.shape(box(880, 440, 946, 472, 12), STEEL, width=7)
    for x in (220, 764):
        c.shape(oval(x, 468, 86), "#3A3636", (-8, -8), 9)
        c.shape(oval(x, 468, 46), STEEL, (-5, -5), 7.5)
        c.shape(oval(x, 468, 14), DARK, width=5.5)


@prop("payslip", 560, 720, "payslip with grey lines for words and an empty box for one amount, no real layout", True,
      None,
      (266, 540, 466, 620))
def _payslip(b: Board) -> None:
    c = b.c
    c.shape(poly([(52, 60), (506, 48), (512, 400), (500, 664), (58, 670), (46, 360)]), PAPER, (-12, -12), 9, PAPER_DARK)
    c.fill(box(88, 92, 470, 148, 10), b.accent, 1)
    bars(c, 116, 112, (150,), 0, 16, PAPER)
    for i, (left, right) in enumerate(((150, 78), (190, 92), (130, 64), (170, 84), (140, 70))):
        y = 192 + i * 60
        bars(c, 92, y, (left,), 0, 20)
        bars(c, 466 - right, y, (right,), 0, 20)
    c.line([(90, 506), (280, 510), (468, 504)], 5, (6, 6))
    bars(c, 92, 568, (124,), 0, 24, darker(b.accent, .9))
    c.shape(box(250, 526, 482, 634, 12), "#FFF8E2", width=6)


@prop("bank_card", 680, 470, "made-up bank card with a chip and blank lines: no brand, name or number", True)
def _bank_card(b: Board) -> None:
    c = b.c
    c.shape(box(50, 50, 626, 412, 36), b.accent, (-14, -14), 9.5)
    c.dab(spline([(64, 330), (220, 250), (400, 300), (612, 170), (612, 390), (560, 400), (110, 400), (66, 380)]),
          darker(b.accent, 1.14), .9)
    c.shape(box(104, 152, 214, 238, 16), "#E3C98C", (-5, -5), 7)
    c.line([(160, 156), (160, 234)], 4.4, (2, 2), False)
    for y in (180, 208):
        c.line([(108, y), (212, y)], 4.4, (2, 2), False)
    for r in (26, 48, 70):
        c.line(arc(250, 196, r, r, -42, 42), 7, colour="#F7F0DC")
    for x in (104, 216, 328, 440):
        c.fill(box(x, 284, x + 88, 308, 10), "#F7F0DC", 0)
    c.fill(box(104, 346, 300, 364, 8), "#F7F0DC", 0)


@prop("chat", 560, 900, "phone with empty chat bubbles; the biggest one has room for words", True, None,
      (150, 296, 386, 430))
def _chat(b: Board) -> None:
    c = b.c
    c.shape(box(50, 46, 506, 850, 58), darker(b.accent, .8), (-12, -10), 9.5)
    c.shape(box(78, 112, 478, 776, 22), "#F3EFE4", width=6.5)
    c.fill(box(230, 74, 326, 86, 6), "#D8DEE0", 0)
    c.fill(box(222, 806, 334, 820, 7), "#D8DEE0", 0)
    c.shape(oval(126, 162, 28), "#C9BBA5", width=5.5)
    bars(c, 172, 152, (150,), 0, 20)
    c.line([(84, 208), (280, 210), (472, 207)], 4, (6, 6))

    def bubble(x0: float, y0: float, x1: float, y1: float, right: bool, colour: str) -> None:
        tip, root = (x1 + 18, x1 - 34) if right else (x0 - 18, x0 + 34)
        c.merge([box(x0, y0, x1, y1, 30), poly([(tip, y1 + 12), (root, y1 - 40), ((tip + root) / 2 - (tip - root) * .34,
                                                                                   y1 - 4)])], colour, (-5, -5), 6.5)

    bubble(120, 270, 416, 456, False, PAPER)
    bubble(250, 500, 440, 570, True, darker(b.accent, 1.3))
    bubble(120, 612, 300, 678, False, PAPER)
    for x in (172, 210, 248):
        c.fill(oval(x, 645, 10), GREY, 0)


@prop("gift_box", 620, 640, "wrapped gift box with a ribbon and bow", True)
def _gift(b: Board) -> None:
    c, ribbon = b.c, "#F3E3C0"
    c.shape(box(90, 290, 524, 586, 14), b.accent, (-18, -14), 9.5)
    c.shape(box(268, 290, 346, 586, 2), ribbon, (-6, 0), 7.5)
    c.shape(box(60, 204, 554, 304, 16), darker(b.accent, 1.12), (-12, -10), 9.5)
    c.shape(box(264, 204, 350, 304, 2), ribbon, (-6, 0), 7.5)
    for sx in (-1, 1):
        c.shape(spline([(307, 200), (307 + sx * 60, 96), (307 + sx * 168, 56), (307 + sx * 196, 130),
                        (307 + sx * 120, 196)]), ribbon, (-7, -6), 8)
        c.shape(spline([(307 + sx * 40, 186), (307 + sx * 84, 136), (307 + sx * 136, 110), (307 + sx * 140, 142),
                        (307 + sx * 92, 178)]), darker(ribbon, .82), width=5.5)
    c.shape(oval(307, 182, 42, 36), ribbon, (-5, -5), 8)


@prop("warning", 640, 600, "warning triangle with an exclamation mark")
def _warning(b: Board) -> None:
    c = b.c

    def corner(r: float) -> np.ndarray:
        pts = np.vstack([arc(x, y, r, r, a, a + 120) for x, y,
                         a in ((316, 134, -150), (520, 478, -30), (112, 478, 90))])
        return poly(pts)

    c.shape(corner(64), INK, width=6)
    c.shape(corner(44), "#E9B84A", (-10, -12), 7)
    bar = spline([(284, 226), (316, 208), (348, 226), (338, 320), (330, 394), (302, 394), (294, 320)])
    c.sign("!", (bar, INK, None, 5), (oval(316, 448, 27), INK, None, 5))


@prop("kwitis", 900, 420,
      "unlit stick rocket (kwitis) lying still, for firecracker safety; it never shows how to use one")
def _kwitis(b: Board) -> None:
    c = b.c

    def at(pts) -> np.ndarray:
        return place(pts, 450, 196, 1, -84)

    c.shape(at(box(20, -170, 42, 380, 8)), "#D9B27C", (-5, 0), 7.5)
    c.shape(at(box(-58, -260, 28, 40, 10)), "#B9655A", (-12, 0), 9)
    c.shape(at(poly([(-70, -254), (40, -254), (-15, -380)])), "#6F9A95", (-10, -6), 9)
    for y in (-214, -20):
        c.shape(at(box(-62, y, 32, y + 30, 4)), "#F3E3C0", width=6.5)
    for y in (-150, -96):
        c.fill(at(poly([(-52, y + 34), (22, y), (22, y + 22), (-52, y + 56)])), "#F3E3C0", 0)
    for y in (-120, 6):
        c.shape(at(box(-64, y, 48, y + 15, 6)), "#EFE4C8", width=5)                # the tape that holds the stick


@prop("fireworks", 720, 720, "distant fireworks over dark rooftops, with nobody near them")
def _fireworks(b: Board) -> None:
    c = b.c
    c.shape(oval(352, 350, 300), "#33405E", (14, 14), 10, "#4A5878")
    rng = np.random.default_rng(4)
    for a, r in zip(rng.uniform(0, 2 * np.pi, 18), rng.uniform(40, 270, 18)):
        c.dab(oval(352 + np.cos(a) * r, 320 + np.sin(a) * r * .9, 4.5), "#F4ECCB")
    for x, y, r, colour in ((290, 242, 132, "#F3CF7A"), (488, 298, 92, "#F0A58F"), (216, 408, 66, "#A9D5CF")):
        for i in range(12):
            t, q = np.deg2rad(i * 30 + r % 17), r * (1 if i % 2 else .76)
            c.line([(x + np.cos(t) * r * .26, y + np.sin(t) * r * .26), (x + np.cos(t) * q, y + np.sin(t) * q)], 9,
                   (14, 4), False, colour)
            c.dab(oval(x + np.cos(t) * q * 1.1, y + np.sin(t) * q * 1.1, 7.5), "#FFF6D8")
    roofs = [(104, 516), (160, 470), (216, 516), (216, 498), (300, 498), (300, 540), (352, 492), (404, 540), (404, 510),
             (486, 510), (486, 528), (540, 480), (596, 524)]
    c.shape(poly([*roofs, *[(352 + 296 * np.cos(t), 350 + 296 * np.sin(t)) for t in np.linspace(.62, 2.52, 18)]]),
            "#1F2636", width=6)
    for x, y in ((150, 532), (246, 530), (438, 548), (526, 552)):
        c.fill(box(x, y, x + 26, y + 28, 3), "#FFE3A0", 0)


@prop("book", 700, 520, "open book, for schools, laws and learning", True)
def _book(b: Board) -> None:
    c = b.c
    c.shape(poly([(44, 130), (656, 130), (664, 450), (36, 450)]), b.accent, width=9)
    for sd in (-1, 1):
        x = 350
        c.shape(spline([(x, 140), (x + sd * 60, 100), (x + sd * 180, 84), (x + sd * 282, 104), (x + sd * 284, 250),
                        (x + sd * 282, 400),
                        (x + sd * 180, 384), (x + sd * 60, 398), (x, 432)], 10), PAPER, (-8, -8), 8, PAPER_DARK)
        for i in range(4):
            y = 168 + i * 52
            c.line([(x + sd * 60, y + 8), (x + sd * 140, y - 6), (x + sd * (236 - 30 * (i == 3)), y)], 11, (4, 6),
                   colour=GREY)
    c.line([(350, 142), (352, 290), (350, 432)], 7, (4, 4))
