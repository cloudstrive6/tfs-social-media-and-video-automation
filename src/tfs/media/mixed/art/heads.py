"""Heads for the cast: face shapes, hair, hats, hijab and the eleven moods. All original, none based on a real person.

Every head is drawn in its own units (the face is about 290 wide and 320 tall round 0, 0) and scaled by `s`. A mood
only ever changes marks inside `Head.box`, so the pictures of one person in two moods match everywhere else.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .ink import GOLD, INK, WHITE, Ink, arc, oval, place, spline

MOODS = ("deadpan", "sideeye", "shock", "smirk", "hope", "done", "glee", "kind", "worried", "angry", "thinking")
SKINS = {"fair": ("#EBC39B", "#CFA077"), "light": ("#E2AE7F", "#C48A5A"), "tan": ("#D79A68", "#B97A4C"),
         "brown": ("#B97C50", "#975F39"), "deep": ("#8F5D3D", "#70452B")}
# On the two darkest skins, black lines sit on a thin lighter edge, so a face or hand still reads on a phone. The
# skin tone itself stays the same.
GLOW = {"brown": "#D9A57C", "deep": "#BC8A66"}
HAIR_COLOURS = {"black": ("#2A211F", "#1A1413", "#6B5750"), "brown": ("#4A3128", "#33201A", "#8A6A58"),
                "grey": ("#8D8782", "#6E6864", "#C9C4BE"), "white": ("#D9D4CB", "#B5AFA6", "#FFFDF6")}
HAIR_F = ("ponytail", "bob", "long", "bun", "curly", "pixie")
HAIR_M = ("short", "crew", "wavy", "sidepart", "curly", "receding")
FACES = {  # the lower half of the face, from the right cheek round to the left; the top half never changes
    "oval": [(124, 84), (64, 148), (4, 160), (-66, 144), (-122, 82)],
    "round": [(134, 84), (84, 142), (4, 156), (-84, 140), (-132, 82)],
    "square": [(136, 72), (102, 138), (4, 158), (-100, 136), (-134, 70)],
    "long": [(122, 92), (60, 158), (4, 174), (-62, 156), (-120, 90)],
    "heart": [(120, 80), (52, 144), (4, 164), (-54, 142), (-118, 78)]}
TOP = [(-142, -34), (-128, -122), (-40, -158), (66, -152), (136, -104), (144, -10)]
BALD_TOP = [(-142, -34), (-138, -118), (-70, -180), (70, -180), (142, -112), (144, -10)]

# per mood: eye half-width, half-height, lid (0 open to 1 shut), lid tilt, pupil size, pupil x, pupil y
EYES = {"deadpan": (37, 37, .17, 0, 14, 0, 1), "sideeye": (40, 33, .42, 5, 12, 22, 4),
        "shock": (45, 53, 0, 0, 14, 0, 0),
        "smirk": (39, 33, .46, 5, 12, 14, 6), "hope": (40, 45, 0, 0, 18, 0, -3), "done": (40, 32, .62, 0, 10, 0, 11),
        "glee": (40, 40, 0, 0, 0, 0, 0), "kind": (33, 35, 0, 0, 15, 3, 0), "worried": (39, 43, 0, 0, 13, 0, 0),
        "angry": (40, 34, .40, 13, 13, 0, 5), "thinking": (38, 41, 0, 0, 14, 12, -14)}
# brow heights (outer, middle, inner) for the left eye, then (inner, middle, outer) for the right
BROWS = {"deadpan": ((-12, -18, -14), (-14, -20, -12)), "sideeye": ((-4, 4, -8), (-34, -46, -36)),
         "shock": ((-42, -66, -50), (-50, -66, -42)), "smirk": ((-2, 0, -6), (-30, -42, -34)),
         "hope": ((-24, -40, -46), (-46, -40, -24)), "done": ((-2, -14, -26), (-26, -14, -2)),
         "glee": ((-28, -44, -34), (-34, -44, -28)), "kind": ((-22, -32, -24), (-24, -32, -22)),
         "worried": ((2, -24, -44), (-44, -24, 2)), "angry": ((-34, -10, 20), (20, -10, -34)),
         "thinking": ((-2, -4, -2), (-40, -52, -36))}


@dataclass(frozen=True)
class Face:
    """One person's head. The same Face with another mood is the same person."""
    skin: str
    hair: str
    hair_colour: str
    shape: str
    nose: int
    lashes: bool
    age: str
    glasses: str
    hijab: str | None       # its colour
    mole: int
    hat: str | None
    hat_colour: tuple[str, str, str] | None = None


def reach(f: Face, side: int, low: bool = False) -> int:
    """How far the hair, hat or scarf goes on one side of the head (-1 left, 1 right), in the head's own units. `low`
    only counts what is beside the cheek and the chin, where a raised hand is."""
    if f.hijab:
        return 178 if low else 226
    if f.hair == "bun" and f.hat and side > 0:                              # a hat moves the bun to this side
        return 214
    if low:
        return 240 if f.hair == "ponytail" and side > 0 else 188 if f.hair == "bob" else 165
    hair = 240 if f.hair == "ponytail" and side > 0 else {"long": 208, "curly": 208, "bob": 188}.get(f.hair, 178)
    return max(hair, {"straw": 240, "bucket": 210, "peaked": 212, "hardhat": 192}.get(f.hat, 0))


class Head:
    def __init__(self, c: Ink, x: float, y: float, s: float, f: Face, rot: float = 0):
        self.c, self.x, self.y, self.s, self.f, self.rot = c, x, y, s, f, rot
        self.skin, self.skin_dark = SKINS[f.skin]
        self.glow = GLOW.get(f.skin)
        self.hair, self.hair_dark, self.hair_light = HAIR_COLOURS[f.hair_colour]
        self.chin = FACES[f.shape][2][1] * (.95 if f.hijab else 1)
        self.box: tuple[int, int, int, int] = (0, 0, 0, 0)

    def measure(self, who: int) -> None:
        """Set the main box: the face, the hair, hat or scarf round it, and every mark a mood can make. It is measured
        before any mark outside the head, so it is the same in every mood."""
        low = round(self.y + 190 * self.s)
        head = self.c.owner[:low] == who
        rows, cols = (np.flatnonzero(head.any(axis)) for axis in (1, 0))
        drawn = np.flatnonzero(self.c.cover.max(0) > .35)
        reach = 214 * self.s
        self.box = (round(min(cols[0] - 10, max(self.x - reach, drawn[0] - 8))), max(0, int(rows[0]) - 10),
                    round(max(cols[-1] + 10, min(self.x + reach, drawn[-1] + 8))), low)

    def at(self, pts) -> np.ndarray:
        return place(pts, self.x, self.y, self.s, self.rot)

    def mark(self, pts, width: float, taper=(6, 10)) -> None:
        """A line that carries the expression: on dark skin it gets a thin lighter edge."""
        if self.glow:
            self.line(pts, width + 8, (3, 3), self.glow)
        self.line(pts, width, taper)

    def ell(self, x: float, y: float, rx: float, ry: float, rot: float = 0) -> np.ndarray:
        return self.at(oval(x, y, rx, ry, rot))

    def line(self, pts, width: float, taper=(6, 10), colour: str | None = None) -> None:
        self.c.line(self.at(pts), width * self.s, taper, colour=colour)

    def tress(self, pts, width: float = 7.2, shade=(-9, -9)) -> None:
        self.c.shape(self.at(spline(pts)), self.hair, shade, width * self.s, self.hair_dark)

    # -------------------------------------------------------- behind the body
    def back(self) -> None:
        """Hair that hangs behind the shoulders."""
        f, c = self.f, self.c
        c.part("hair back")
        if f.hijab:
            return
        if f.hair == "ponytail":
            self.tress([(118, -70), (196, -74), (236, 0), (228, 96), (194, 166), (176, 100), (150, 26)])
            c.shape(self.at(spline([(120, -92), (150, -104), (160, -70), (134, -56)])), "#C8202F", width=5 * self.s)
        back = {"ponytail": [(-158, -30), (-140, -138), (-40, -196), (70, -190), (150, -118), (162, 6), (140, 80),
                             (-140, 84)],
                "bob": [(-164, -30), (-150, -140), (-50, -200), (70, -196), (158, -128), (174, 0), (184, 112),
                        (126, 148),
                        (-124, 148), (-184, 112), (-174, 0)],
                "long": [(-164, -30), (-150, -140), (-50, -200), (70, -196), (158, -128), (178, 10), (196, 160),
                         (206, 300),
                         (0, 320), (-206, 300), (-196, 160), (-176, 10)],
                "pixie": [(-156, -30), (-140, -138), (-40, -196), (70, -192), (150, -118), (156, 0), (136, 60),
                          (-134, 62)],
                }.get(f.hair)
        if back:
            self.tress(back)
        if f.hair == "bun":
            x, y = (150, 40) if f.hat else (0, -202)
            c.shape(self.ell(x, y, 60, 50), self.hair, (-9, -9), 7 * self.s, self.hair_dark)
            if not f.hat:
                self.line([(-34, -206), (0, -230), (36, -210)], 3.6)
        if f.hair == "curly":
            ring = 1.0 if not f.hat else .94
            lobes = [self.ell(np.cos(a) * 138 * ring, -44 + np.sin(a) * 118 * ring, 58, 56)
                     for a in np.deg2rad(np.arange(146, 396, 25))]
            c.merge([*lobes, self.ell(0, -50, 150, 130)], self.hair, (-8, -8), 7 * self.s, self.hair_dark)

    # -------------------------------------------------------- the face
    def front(self, mood: str) -> None:
        f, c, s = self.f, self.c, self.s
        c.part("face")
        k = .88 if f.hijab else 1.0                                   # a hijab frames a slightly smaller face
        if not f.hijab:
            for sx in (-1, 1):
                c.shape(self.ell(sx * 142, 24, 22, 32), self.skin, (-9, -10), 5.5 * s, self.skin_dark)
                self.mark([(sx * 136, 12), (sx * 149, 18), (sx * 143, 34)], 3.2, (3, 4))
                if f.lashes and f.age != "child":
                    c.shape(self.ell(sx * 147, 62, 6, 8), GOLD, width=3.5 * s)
        top = BALD_TOP if f.hair == "receding" and not f.hijab else TOP
        outline = spline([*top, *FACES[f.shape]]) * [k, 1 if k == 1 else .95]
        c.shape(self.at(outline), self.skin, (-9, -9), 8 * s, self.skin_dark, weight=.5)
        self._age_lines()
        c.part("mood " + mood)
        self._eyes(mood)
        self._mouth(mood)
        c.part("nose")
        self._nose()
        if f.mole:
            c.fill(self.ell(*((62, 78) if f.mole == 1 else (-70, 58)), 4.6, 4.6), "#4A2A20", 0, 0)
        if f.glasses != "none":
            self._glasses()
        c.part("hair front")
        if f.hijab:
            self._hijab_band()
        else:
            self._hair_front()
        if f.hat:
            HATS[f.hat](self)
        self.measure(c.who)
        c.part("effect " + mood)
        self._effects(mood)

    def _age_lines(self) -> None:
        if self.f.age != "elder":
            return
        for pts in ([(-44, -98), (0, -104), (46, -97)], [(-96, 62), (-86, 88), (-92, 108)],
                    [(98, 62), (90, 88), (95, 108)],
                    [(-114, 8), (-126, 2)], [(-112, 18), (-126, 20)], [(122, 8), (134, 2)], [(120, 18), (134, 20)]):
            self.mark(pts, 3.2, (4, 8))

    def brow(self, y: float) -> float:
        """Where a brow goes. Under a fringe, hat or scarf, a high brow is squeezed down so it still shows."""
        limit = -74 if self.f.hat or self.f.hijab else -88
        return y if y > -58 else -58 + (y + 58) / (112 - 58) * (-58 - limit)

    def _eyes(self, mood: str) -> None:
        f, c, s = self.f, self.c, self.s
        rx, ry, lid, tilt, pr, px, py = EYES[mood]
        size = {"child": 1.08, "elder": .9}.get(f.age, 1.0)
        rx, ry, pr = rx * size, ry * size, pr * size
        if f.glasses != "none":
            rx, ry = min(rx, 43), min(ry, 42)                        # wide eyes stay inside the frames
        lid_colour = self.glow or self.skin_dark
        for k, sx in enumerate((-1, 1)):
            ex, ey = sx * 56 + 4, 2 + 4 * k
            if mood == "glee":
                self.mark([(ex - 34, ey + 12), (ex - 18, ey - 14), (ex, ey - 22), (ex + 18, ey - 14),
                           (ex + 34, ey + 12)], 9)
                self._brow(mood, k)
                if f.lashes:
                    self.line([(ex + sx * 34, ey + 10), (ex + sx * 47, ey + 2)], 5.5, (2, 7))
                continue
            white = self.ell(ex, ey, rx, ry)
            c.fill(white, WHITE, .6)
            c.fill(self.ell(ex + px, ey + py, pr, pr * 1.06), INK, 0, 0)
            if pr > 10:
                c.dab(self.ell(ex + px - pr * .32, ey + py - pr * .4, pr * .3, pr * .32), WHITE)
            c.outline(white, 6 * s, .3)
            if lid:
                cut, t = ey - ry + 2 * ry * lid, sx * tilt
                arch = 12 if mood == "deadpan" else 0            # a flat lid looks annoyed, and this face is neutral
                shut = self.at(spline([(ex - rx - 4, cut + t), (ex - rx * .78, ey - ry * .74), (ex, ey - ry - 5),
                                       (ex + rx * .78, ey - ry * .74),
                                       (ex + rx + 4, cut - t), (ex, cut + 1 - arch)], 8))
                c.fill(shut, lid_colour, 0, .1)
                c.outline(shut, 4.2 * s, .1)
                self.line([(ex - rx - 7, cut + t), (ex, cut + 2 - arch), (ex + rx + 8, cut - t)], 7 if arch else 10)
                if f.lashes:
                    end = cut - t if sx > 0 else cut + t
                    self.line([(ex + sx * (rx + 4), end - 1), (ex + sx * (rx + 17), end - 12)], 6, (2, 8))
            elif f.lashes and f.glasses == "none":
                for dx in (-12, 4, 19):
                    self.line([(ex + sx * (rx * .5 + dx * .6), ey - ry + abs(dx) * .35),
                               (ex + sx * (rx * .6 + dx), ey - ry - 15)], 4.5, (2, 8))
            if mood == "done":
                self.mark([(ex - 24, ey + ry + 10), (ex, ey + ry + 19), (ex + 25, ey + ry + 9)], 4)
                self.mark([(ex - 14, ey + ry + 22), (ex + 4, ey + ry + 28), (ex + 18, ey + ry + 21)], 3)
            self._brow(mood, k)

    def _brow(self, mood: str, k: int) -> None:
        f, (a, m, b) = self.f, BROWS[mood][k]
        x, thick = (-54, 62)[k], (10 if f.age == "child" else 11 if f.lashes else 14)
        pts = [(x - 40, self.brow(-46 + a)), (x, self.brow(-50 + m)), (x + 40, self.brow(-46 + b))]
        if f.hair_colour in ("black", "brown"):
            self.mark(pts, thick, (14, 18))
        else:
            self.line(pts, thick, (14, 18), "#D8D3CB" if self.glow else "#77716B")

    def _nose(self) -> None:
        for pts in {0: [[(2, 24), (15, 56), (-2, 63)]], 1: [[(-12, 54), (-2, 66), (16, 64), (22, 52)]],
                    2: [[(6, 22), (12, 46)], [(-17, 56), (-8, 66), (4, 62), (16, 67), (24, 55)]],
                    3: [[(0, 30), (-10, 58), (10, 64)]]}[self.f.nose]:
            self.mark(pts, 5.5, (6, 7))

    def _mouth(self, mood: str) -> None:
        c, s = self.c, self.s

        def lips(pts, inside: str, *, teeth=()) -> None:
            edge = self.at(spline(pts, 8))
            if self.glow:
                middle = edge.mean(0)
                c.fill((edge - middle) * [1.16, 1.24] + middle, self.glow)
            c.fill(edge, inside)
            for t in teeth:
                c.dab(self.at(spline(t, 8)), WHITE)
            c.outline(edge, 7 * s, .2)

        if mood in ("deadpan", "sideeye", "done", "thinking", "worried"):
            self.mark({"deadpan": [(-34, 103), (2, 104), (38, 103)], "sideeye": [(-30, 110), (2, 102), (40, 96)],
                       "done": [(-36, 112), (-8, 101), (10, 104), (38, 114)],
                       "thinking": [(-6, 106), (18, 104), (44, 103)],
                       "worried": [(-30, 112), (2, 101), (34, 112)]}[mood], 8,
                      (6, 12))
            if mood in ("sideeye", "done"):                  # under a level mouth, this line would make it a frown
                self.mark([(-12, 124), (8, 126)], 4)
        elif mood == "kind":
            self.mark([(-38, 94), (0, 114), (42, 92)], 8, (8, 10))
        elif mood == "smirk":
            lips([(-36, 102), (0, 106), (46, 84), (62, 74), (52, 106), (14, 124), (-20, 118)], WHITE)
            for x in (-10, 12, 32):
                self.line([(x, 104 - max(0, x) * .42), (x + 2, 119 - max(0, x) * .12)], 3, (2, 3))
            self.line([(58, 66), (70, 72), (70, 86)], 4.5)
        elif mood == "angry":
            lips([(-44, 118), (-26, 100), (4, 94), (36, 100), (54, 120), (30, 124), (4, 121), (-22, 124)], WHITE)
            self.line([(-34, 112), (4, 108), (44, 113)], 3, (3, 4))
            for x in (-20, 4, 28):
                self.line([(x, 99), (x, 120)], 3, (2, 3))
        elif mood == "shock":
            lips([(-25, 98), (1, 86), (27, 98), (29, 122), (1, 136), (-27, 122)], "#5B1D1C")
        else:
            lips([(-46, 84), (0, 94), (48, 82), (36, 122), (2, 136), (-34, 122)], "#5B1D1C",
                 teeth=[[(-41, 87), (0, 96), (43, 85), (37, 99), (0, 106), (-35, 100)]])

    def _glasses(self) -> None:
        c, s = self.c, self.s
        for sx in (-1, 1):
            x = sx * 56 + 4
            frame = self.ell(x, 6, 61, 57) if self.f.glasses == "round" else \
                self.at(spline([(x - 60, -44), (x, -51), (x + 60, -44), (x + 57, 46), (x, 60), (x - 57, 46)]))
            if self.glow:
                c.outline(frame, 13 * s, .1, self.glow)
            c.outline(frame, 7 * s, .1)
            self.line([(sx * 116 + 4, -2), (sx * 145, -12)], 6.2, (3, 3))
        self.line([(-2, -6), (4, -12), (11, -6)], 7, (3, 3))

    def _effects(self, mood: str) -> None:
        if mood == "shock" and not self.f.hat and self.f.hair != "curly":
            x0, y0, x1, _ = self.box
            for pts in ([(-146, -148), (-166, -170)], [(-162, -116), (-184, -124)], [(148, -150), (168, -172)]):
                ends = self.at(pts)
                if ends[:, 0].min() > x0 + 16 and ends[:, 0].max() < x1 - 16 and ends[:, 1].min() > y0 + 16:
                    self.line(pts, 7, (4, 10))

    # -------------------------------------------------------- hair over the forehead
    def _hair_front(self) -> None:
        f = self.f
        if f.hair in ("curly",):
            lobes = [self.ell(x, y, r, r * .9) for x, y,
                     r in ((-136, -102, 42), (-88, -142, 48), (-28, -160, 50), (34, -160, 50), (92, -142, 48),
                           (138, -100, 42))]
            self.c.merge(lobes, self.hair, (-8, -8), 7 * self.s, self.hair_dark)
            for x, y in ((-92, -142), (-26, -164), (44, -162), (96, -134)):
                self.line(arc(x, y, 18, 16, 200, 380), 4, (4, 8))
            self.line([(-60, -176), (-30, -190), (4, -192)], 6, (6, 12), self.hair_light)
            return
        if f.hair == "receding":
            for sx in (-1, 1):
                self.tress([(sx * 150, 10), (sx * 160, -60), (sx * 146, -112), (sx * 122, -128), (sx * 128, -84),
                            (sx * 132, -30)])
            self.line([(-56, -142), (-26, -156), (14, -158)], 7, (6, 10), SKINS["fair"][0])
            return
        front = {
            "ponytail": [(-150, -20), (-156, -108), (-70, -188), (50, -192), (140, -128), (146, -48), (110, -104),
                         (40, -128),
                         (-30, -116), (-96, -78), (-126, -30)],
            "bob": [(-160, 24), (-164, -108), (-74, -194), (54, -198), (152, -130), (162, 26), (140, -20), (126, -84),
                    (70, -96), (0, -100), (-70, -96), (-118, -82), (-136, -20)],
            "long": [(-164, 60), (-162, -108), (-74, -192), (54, -196), (152, -128), (166, 62), (136, 0), (112, -76),
                     (34, -122), (-16, -146), (-58, -112), (-112, -66), (-138, 2)],
            "bun": [(-150, -10), (-156, -108), (-74, -186), (54, -190), (144, -126), (152, -14), (128, -74), (80, -116),
                    (6, -128), (-74, -114), (-126, -68)],
            "pixie": [(-154, 30), (-160, -100), (-84, -190), (40, -202), (148, -140), (152, 4), (132, -62), (100, -92),
                      (20, -112), (-44, -100), (-104, -92), (-132, -34)],
            "short": [(-148, -6), (-158, -96), (-116, -168), (-20, -204), (90, -188), (150, -128), (150, -22),
                      (128, -78),
                      (92, -108), (10, -98), (-60, -124), (-112, -84)],
            "crew": [(-147, -14), (-152, -96), (-108, -158), (-20, -182), (88, -172), (144, -118), (148, -22),
                     (130, -82),
                     (88, -116), (4, -122), (-76, -118), (-126, -80)],
            "wavy": [(-148, -4), (-164, -92), (-138, -176), (-60, -196), (-10, -238), (84, -228), (156, -160),
                     (152, -22),
                     (130, -76), (110, -112), (44, -106), (-4, -128), (-58, -104), (-108, -108), (-126, -62)],
            "sidepart": [(-148, -8), (-158, -100), (-112, -166), (-62, -178), (10, -206), (104, -186), (154, -120),
                         (150, -18),
                         (130, -72), (112, -114), (20, -122), (-62, -150), (-100, -112), (-126, -70)]}[f.hair]
        self.tress(front, 7.5)
        strands = {"ponytail": [[(-98, -126), (-30, -160), (40, -164)]],
                   "bob": [[(-60, -102), (-64, -134)], [(4, -103), (4, -142)], [(66, -100), (70, -134)]],
                   "long": [[(-20, -148), (-22, -176), (-14, -192)], [(40, -124), (94, -100), (128, -40)]],
                   "bun": [[(-104, -100), (-70, -146), (-10, -178)], [(110, -104), (74, -148), (20, -180)]],
                   "pixie": [[(-44, -102), (20, -140), (100, -154)], [(20, -114), (70, -134), (122, -134)]],
                   "wavy": [[(-58, -108), (-30, -150), (20, -170)], [(44, -110), (62, -160), (110, -176)],
                            [(-96, -132), (-70, -162)]],
                   "sidepart": [[(-62, -152), (-54, -164), (-62, -177)], [(-50, -156), (30, -158), (110, -136)]],
                   }.get(f.hair, [])
        for pts in strands:
            self.line(pts, 4, (8, 14))
        if f.hair == "crew":
            rng = np.random.default_rng(7)
            for x, y in rng.uniform((-100, -166), (100, -126), (16, 2)):
                self.line([(x, y), (x + 4, y - 7)], 3, (2, 3), self.hair_light)
        else:
            self.line([(-66, -150), (-28, -168), (14, -171)], 6, (8, 14), self.hair_light)

    def locks(self) -> None:
        """Long hair that falls in front of the shoulders."""
        if self.f.hair != "long" or self.f.hijab:
            return
        self.c.part("locks")
        for sx in (-1, 1):
            self.tress([(sx * 146, 40), (sx * 168, 70), (sx * 170, 160), (sx * 154, 262), (sx * 118, 296),
                        (sx * 112, 220), (sx * 128, 130)])
            self.line([(sx * 152, 110), (sx * 150, 190), (sx * 134, 262)], 4, (10, 20))

    # -------------------------------------------------------- hijab
    def hijab_wrap(self) -> None:
        """The scarf round the head and over the chest, drawn after the clothes and before the face."""
        f = self.f
        if not f.hijab:
            return
        self.c.part("hijab")
        wrap = spline([(-150, -40), (-138, -136), (-60, -196), (40, -202), (136, -146), (156, -36), (154, 70),
                       (178, 150),
                       (226, 214), (150, 284), (24, 330), (-96, 306), (-220, 226), (-180, 150), (-152, 70)])
        self.c.shape(self.at(wrap), f.hijab, (-12, -10), 8 * self.s)
        for pts in ([(-110, 150), (-30, 232), (110, 252)], [(128, 132), (60, 214), (-60, 268)],
                    [(-150, 200), (-90, 250), (-20, 286)],
                    [(-128, 108), (-60, 176), (40, 196)]):
            self.line(pts, 5, (14, 26))

    def _hijab_band(self) -> None:
        """The front edge, over the hairline and down both cheeks."""
        band = spline([(-150, -40), (-138, -136), (-60, -196), (40, -202), (136, -146), (156, -36), (150, 60),
                       (112, 118),
                       (126, 40), (128, -36), (104, -98), (10, -120), (-90, -102), (-126, -40), (-122, 40),
                       (-108, 116), (-146, 60)])
        self.c.shape(self.at(band), self.f.hijab, (-8, -8), 7 * self.s)
        self.line([(-128, -70), (-70, -140), (10, -160)], 4, (14, 24))
        self.line([(40, -172), (104, -136), (132, -70)], 4, (14, 24))


# ------------------------------------------------------------ hats: plain, with no badge, logo or name
def _straw(h: Head) -> None:
    c, s = h.c, h.s
    c.shape(h.at(spline([(-238, -96), (-120, -134), (0, -142), (124, -134), (238, -96), (140, -84), (0, -90),
                         (-140, -84)])),
            "#D9B36A", (-6, -10), 7 * s)
    c.shape(h.at(spline([(-116, -118), (-92, -200), (-30, -246), (34, -246), (96, -200), (118, -118), (0, -130)])),
            "#E8C885",
            (-12, -8), 7 * s)
    c.shape(h.at(spline([(-114, -122), (0, -134), (116, -122), (112, -148), (0, -160), (-110, -148)])), "#8B4A2B",
            width=5 * s)
    for x in (-60, -20, 22, 62):
        h.line([(x, -164), (x * .7, -204), (x * .4, -238)], 3, (4, 8))
    for x in (-190, -150, 152, 192):
        h.line([(x, -100), (x * .86, -116)], 3, (3, 6))


def _hardhat(h: Head) -> None:
    c, s = h.c, h.s
    c.shape(h.at(spline([(-160, -86), (-156, -164), (-100, -232), (0, -252), (102, -232), (160, -164), (164, -86),
                         (0, -112)])),
            "#FBF4E2", (-14, -8), 7.5 * s, "#D8CCB0")
    c.shape(h.at(spline([(-30, -244), (0, -254), (32, -244), (34, -118), (0, -122), (-32, -118)])), "#FBF4E2",
            width=5 * s)
    c.shape(h.at(spline([(-186, -80), (-100, -108), (0, -116), (104, -108), (190, -80), (110, -78), (0, -88),
                         (-106, -78)])),
            "#EFE4C8", (0, -6), 7 * s)


def _bucket(h: Head) -> None:
    c, s = h.c, h.s
    c.shape(h.at(spline([(-206, -64), (-150, -128), (0, -146), (152, -128), (208, -64), (110, -88), (0, -96),
                         (-108, -88)])),
            "#7C8F6B", (-6, -8), 7 * s)
    c.shape(h.at(spline([(-138, -122), (-120, -218), (0, -240), (122, -218), (142, -122), (0, -140)])), "#8FA27C",
            (-12, -8), 7 * s)
    h.line([(-128, -146), (0, -164), (130, -146)], 4, (10, 12))


def _cap(h: Head) -> None:
    c, s = h.c, h.s
    c.shape(h.at(spline([(-154, -98), (-152, -170), (-98, -232), (4, -248), (106, -230), (156, -168), (158, -98),
                         (0, -122)])),
            "#35546B", (-12, -8), 7.5 * s)
    for x in (-70, 78):
        h.line([(x * 1.05, -124), (x, -182), (6, -246)], 4, (8, 12))
    c.shape(h.ell(4, -248, 14, 8), "#35546B", width=5 * s)
    c.shape(h.at(spline([(-156, -104), (-80, -134), (0, -140), (84, -134), (162, -104), (124, -80), (4, -92),
                         (-118, -80)])),
            "#27404F", (0, -6), 7.5 * s)


def _peaked(h: Head) -> None:
    c, s = h.c, h.s
    top, band, peak = h.f.hat_colour
    c.shape(h.at(spline([(-150, -126), (-206, -184), (-150, -232), (0, -250), (154, -232), (210, -184), (156, -126),
                         (0, -146)])), top, (-8, -10), 7.5 * s)
    c.shape(h.at(spline([(-150, -112), (-152, -158), (0, -180), (156, -158), (156, -112), (0, -134)])), band,
            width=6 * s)
    c.shape(h.at(spline([(-142, -112), (0, -136), (148, -112), (108, -82), (4, -92), (-102, -82)])), peak,
            width=7 * s)
    h.line([(-84, -100), (-30, -112), (16, -113)], 6, (8, 12), "#8E8C88")


HATS = {"straw": _straw, "hardhat": _hardhat, "bucket": _bucket, "cap": _cap, "peaked": _peaked}
