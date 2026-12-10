"""The furniture, buildings and nature that places are put together from.

Generic by design: no real building, seal, flag, emblem, brand or name, and every sign is blank. Lines are a little
lighter than on people, so the cast stays in front. Things that stand on the ground take the x of their left edge (or
their middle, where it says so) and the y they stand on.
"""
from __future__ import annotations

import numpy as np

from .ink import CREAM, GOLD, TEAL, WHITE, Ink, arc, box, darker, oval, place, poly, spline, tube

WALLS = ("#F3E3B8", "#CFE0DA", "#E9CDB8", "#D6DCE8", "#E6DDCB", "#DCE3CC")
SKIES = ("#CFE6EA", "#F6E3BE", "#DCE9D2", "#F3D3BC")
WOOD, WOOD_DARK, STONE, STEEL, GLASS, LEAF, GRASS, WATER, ROAD = (
    "#C98F56", "#8F5F33", "#DDD2BA", "#A9B4BF", "#BFE0E4", "#6E9A62", "#A9C088", "#7FC0D8", "#7B808A")
PANEL, DARK, BRASS = "#B57A45", "#4B5563", "#B79A5E"
# Streets and markets: cloth, painted concrete, metal roofs and produce. Quiet colours only, so none of them, alone or
# side by side, looks like a party's.
CLOTH = ("#8FA9AE", "#A98AA0", "#C2A98A", "#98A390", "#B3907F")
CONCRETE = ("#DDD6C8", "#CFDAD6", "#E6D9BE", "#D9CBC6", "#CBD3DC")
TIN = ("#A7ADB2", "#8F8A86", "#9CA8A6", "#A08D80")
WEAVE, BAMBOO, THATCH = "#CFA468", "#D2BC82", "#B9925A"
PRODUCE = {"tomatoes": "#B76F61", "onions": "#A97C92", "potatoes": "#B99668", "limes": "#93A873",
           "eggplants": "#6F5680", "squash": "#B9995F", "greens": "#8FAE78", "bananas": "#DCC47A"}
L = 5.6                                                 # line width for backgrounds


def spots(a: float, b: float, step: float) -> np.ndarray:
    """Evenly spaced positions between a and b, about `step` apart."""
    n = max(1, round((b - a) / step))
    return a + (b - a) * (np.arange(n) + .5) / n


class Stage:
    """A place to fill. As a card it has an inked border. As a frame it fills the picture: the walls or sky carry on
    up to the top edge, and things still hang at a normal height above the floor."""

    def __init__(self, c: Ink, frame: bool, layout: int, scheme: int):
        self.c, self.w, self.h, self.full, self.layout, self.scheme = c, c.w, c.h, frame, layout, scheme
        self.wide = c.w > c.h
        self.x0, self.x1, self.top, self.y1 = (0, c.w, 0, c.h) if frame else (40, c.w - 44, 40, c.h - 48)
        share = .70 if not frame or self.wide else .62
        self.floor = round(self.top + (self.y1 - self.top) * share)
        self.y0 = self.top if not frame or self.wide else self.floor - 800          # where hanging things start
        self.mid = (self.x0 + self.x1) / 2
        self.sky = SKIES[scheme % len(SKIES)]

    def at(self, t: float) -> float:
        """A place across the picture: 0 is the left edge, 1 the right."""
        return self.x0 + (self.x1 - self.x0) * t

    def near(self, t: float) -> float:
        """A spot on the floor: 0 at the wall, 1 at the bottom edge."""
        return self.floor + (self.y1 - self.floor) * t

    def s(self, pts, colour: str, shade=None, width: float = L) -> None:
        self.c.shape(pts, colour, shade, width)

    def rect(self, x: float, y: float, w: float, h: float, colour: str, r: float = 5, shade=None,
             width: float = L) -> None:
        """A box given by its top left corner and size."""
        self.s(box(x, y, x + w, y + h, r), colour, shade, width)

    def stroke(self, pts, width: float = 5, colour: str | None = None, smooth: bool = False) -> None:
        self.c.line(pts, width, (4, 5), smooth, colour)

    # -------------------------------------------------------- the space itself
    def back(self, colour: str) -> None:
        if self.full:
            self.c.fill(box(-30, -30, self.w + 30, self.h + 30), colour, 0, 0)
        else:
            self.c.shape(box(self.x0, self.top, self.x1, self.y1, 16), colour, width=8)

    def ground(self, y: float, colour: str) -> None:
        """Everything below y, down to the edge."""
        pad = -30 if self.full else 4
        self.c.fill(box(self.x0 + pad, y, self.x1 - pad, self.y1 - pad, 0 if self.full else 10), colour, 0, .3)
        self.c.line([(self.x0 + pad, y), (self.mid, y + 1), (self.x1 - pad, y)], L + .6, (3, 3))

    def room(self, ground: str, floor: str = "", wall: str = "") -> None:
        """A wall, a skirting board and a floor: plain, "planks", "tiles" or "rug". A tall frame also gets a ceiling
        edge and hanging lamps, so the space over people's heads is part of the room."""
        self.back(wall or WALLS[self.scheme % len(WALLS)])
        if self.full and not self.wide:
            y = self.y0 - 130
            self.c.fill(box(-30, -30, self.w + 30, y), "#F4EDDC", 0, 0)
            self.rect(-30, y, self.w + 60, 26, "#E3D8C0", 2)
            for t in (.24, .76):
                self.pendant(self.at(t), y + 20, 24)            # short, so it clears whatever hangs on the wall
        self.ground(self.floor, ground)
        self.rect(self.x0 - 30 if self.full else self.x0 + 5, self.floor - 20,
                  self.x1 - self.x0 + (60 if self.full else -10), 20, darker(ground, 1.12), 2, width=4.4)
        deep = self.y1 - self.floor
        if floor == "planks":
            for k in (.22, .50, .84):
                self.stroke([(self.x0 + 8, self.floor + deep * k), (self.x1 - 8, self.floor + deep * k)], 4)
            for k, t in ((.11, .2), (.11, .7), (.36, .42), (.36, .9), (.67, .16), (.67, .62)):
                half = deep * (.10 if k < .3 else .13 if k < .6 else .16)
                self.stroke([(self.at(t), self.floor + deep * k - half), (self.at(t), self.floor + deep * k + half)], 4)
        elif floor == "tiles":
            for k in (.26, .60):
                self.stroke([(self.x0 + 8, self.floor + deep * k), (self.x1 - 8, self.floor + deep * k)], 3.4)
            for t in np.linspace(-.5, 1.5, 13):
                x = self.at(.5 + (t - .5) * 1.0)
                a, b = (x, self.floor + 4), (self.at(.5 + (t - .5) * 1.7), self.y1 - 8)
                if self.x0 + 10 < a[0] < self.x1 - 10:
                    k = min(1.0, abs(((self.x0 + 10 if b[0] < a[0] else self.x1 - 10) - a[0]) / (b[0] - a[0] + 1e-6)))
                    self.stroke([a, (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k)], 3.4)
        elif floor == "rug":
            y = self.floor + deep * .52
            rx, ry = (self.x1 - self.x0) * .33, deep * .30
            self.s(oval(self.mid, y, rx, ry), "#D8B79A")
            self.c.outline(oval(self.mid, y, rx * .82, ry * .78), 4)

    def outside(self, ground: str, sky: str = "") -> None:
        self.back(sky or self.sky)
        if self.full and not self.wide and not sky:
            spread = (((.22, -290, 1.2), (.76, -150, 1.0)), ((.66, -300, 1.1), (.20, -170, .9), (.84, -90, .7)),
                      ((.40, -240, 1.4),), ((.82, -310, .9), (.30, -250, 1.1), (.62, -120, .8)),
                      ((.16, -120, 1.0), (.70, -220, 1.3)))
            for t, dy, k in spread[(self.layout * 2 + self.scheme) % 5]:
                self.cloud(self.at(t), self.y0 + dy, k)
        self.ground(self.floor, ground)

    def frame_edge(self) -> None:
        """On a card, trim anything that ran past it and ink its edge again."""
        if self.full:
            return
        c = self.c
        keep = np.zeros_like(c.cover)
        keep[self.top:self.y1, self.x0:self.x1] = 1
        c.cover *= keep
        c.ink *= keep
        c.paint *= keep[..., None]
        c.outline(box(self.x0, self.top, self.x1, self.y1, 16), 9)

    # -------------------------------------------------------- on the wall
    def window(self, x: float, y: float, w: float, h: float, frame: str = WHITE, view: str = "hills") -> None:
        self.rect(x, y, w, h, frame)
        self.rect(x + 14, y + 14, w - 28, h - 28, GLASS if view != "night" else "#4A587A", 4, width=4.4)
        if view in ("hills", "sea"):
            low = [(x + w - 18, y + h - 18), (x + 18, y + h - 18)]
            if view == "hills":
                self.c.dab(spline([(x + 18, y + h * .8), (x + w * .3, y + h * .55), (x + w * .6, y + h * .72),
                                   (x + w - 18, y + h * .5), *low], 8), LEAF, .75)
            else:
                self.c.dab(poly([(x + 18, y + h * .62), (x + w - 18, y + h * .62), *low]), WATER)
        elif view == "city":
            for k, (t, tall) in enumerate(((.16, .42), (.36, .6), (.58, .36), (.8, .54))):
                self.c.dab(box(x + w * t - w * .1, y + h - 18 - h * tall, x + w * t + w * .1, y + h - 18),
                           ("#9DB0B5", "#C2B8A2")[k % 2])
        self.stroke([(x + w / 2, y + 14), (x + w / 2, y + h - 14)])
        self.stroke([(x + 14, y + h * .45), (x + w - 14, y + h * .45)])
        self.rect(x - 10, y + h - 6, w + 20, 20, frame, width=4.6)

    def louvres(self, x: float, y: float, w: float, h: float) -> None:
        """A window of slatted glass, common in Philippine homes and schools."""
        self.rect(x, y, w, h, WOOD_DARK)
        for k in spots(y + 14, y + h - 14, 40):
            self.s(poly([(x + 14, k - 15), (x + w - 14, k - 15), (x + w - 14, k + 11), (x + 14, k + 11)]), GLASS,
                   (0, -6), 4)
        self.rect(x + w / 2 - 7, y + 4, 14, h - 8, WOOD_DARK, 2, width=4)

    def curtains(self, x: float, y: float, w: float, drop: float, colour: str) -> None:
        """Curtains on a rail, for a window that starts at x and is w wide."""
        for sd, mid in ((-1, x - 30), (1, x + w + 30)):
            self.s(spline([(mid - 44, y), (mid + 44, y), (mid + 38, y + drop * .5), (mid + 52, y + drop),
                           (mid - 52, y + drop), (mid - 38, y + drop * .5)], 10), colour)
            for dx in (-16, 14):
                self.stroke([(mid + dx, y + 26), (mid + dx * .9, y + drop * .5), (mid + dx * 1.3, y + drop - 18)], 4,
                            smooth=True)
        self.s(tube([(x - 100, y), (x + w + 100, y)], 16, 16), WOOD_DARK)

    def clock(self, x: float, y: float, r: float = 54) -> None:
        self.s(oval(x, y, r), WHITE, (-5, -5))
        self.c.line([(x, y), (x, y - r * .62)], 5, (2, 4), smooth=False)
        self.c.line([(x, y), (x + r * .42, y + r * .2)], 6, (2, 4), smooth=False)

    def picture(self, x: float, y: float, w: float, h: float, colour: str) -> None:
        self.rect(x, y, w, h, WOOD_DARK)
        self.rect(x + 14, y + 14, w - 28, h - 28, WHITE, 2, width=3.6)
        self.c.dab(spline([(x + 18, y + h - 18), (x + w * .4, y + h * .4), (x + w - 18, y + h - 18)], 8), colour)

    def notes(self, x: float, y: float, w: float = 290, h: float = 210) -> None:
        """A cork board with blank notes."""
        self.rect(x, y, w, h, "#CE9F68", 8)
        for k, (u, v) in enumerate(((.09, .12), (.41, .19), (.70, .11), (.14, .56), (.54, .59))):
            xx, yy = x + w * u, y + h * v
            self.rect(xx, yy, 62, 58, ("#FFF3C9", "#BFDCD6", "#F0D5C8", WHITE, "#FFF3C9")[k], 3, width=4)
            for dy, n in ((22, 40), (36, 30)):
                self.stroke([(xx + 11, yy + dy), (xx + 11 + n, yy + dy - 1)], 4, "#A99F8C")

    def board(self, x: float, y: float, w: float, h: float, colour: str = "#4F7F6A") -> None:
        """A green chalk board or a white one, with lines and a shape but no words."""
        chalk = "#DDEBDD" if colour != WHITE else "#7A96A8"
        self.rect(x, y, w, h, WOOD if colour != WHITE else STEEL, 8)
        self.rect(x + 18, y + 18, w - 36, h - 36, colour, 4, (-8, -8) if colour != WHITE else None)
        for k, n in enumerate((.42, .32, .38)):
            self.stroke([(x + 56, y + 70 + k * 52), (x + 56 + w * n, y + 68 + k * 52)], 7, chalk)
        self.c.line(arc(x + w - 120, y + h * .5, 54, 54, -60, 250), 7, colour=chalk)
        self.rect(x + w * .3, y + h - 4, w * .4, 20, WOOD_DARK if colour != WHITE else STEEL, 4, width=4.4)

    def wall_shelf(self, x: float, y: float, w: float, kind: str = "books") -> None:
        """A shelf at y with things standing on it: books, jars or files."""
        step = {"books": 34, "jars": 76, "files": 62}[kind]
        tones = ("#C8876B", "#7FB5AE", "#E3C58B", "#8FA0B8", "#A9B98A")
        for k, xx in enumerate(spots(x + 8, x + w - 8, step)):
            colour = tones[(k * 2 + self.scheme) % 5]
            if kind == "books":
                tall = (88, 104, 80, 96)[k % 4]
                self.rect(xx - 14, y - tall, 28, tall, colour, 3, width=4.4)
            elif kind == "jars":
                self.rect(xx - 27, y - 70, 54, 70, colour, 12, (-4, 0), 4.6)
                self.rect(xx - 22, y - 88, 44, 22, WOOD_DARK, 5, width=4.4)
            else:
                self.rect(xx - 27, y - 100, 54, 100, colour, 4, width=4.6)
                self.rect(xx - 14, y - 78, 28, 34, WHITE, 3, width=3.6)
        self.rect(x, y, w, 20, WOOD, 4)
        for xx in (x + 30, x + w - 44):
            self.rect(xx, y + 18, 14, 34, WOOD_DARK, 3, width=4.4)

    def pendant(self, x: float, y: float, drop: float) -> None:
        self.stroke([(x, y), (x, y + drop)], 5)
        self.s(oval(x, y + drop + 46, 17, 19), "#FFE9A8", width=4.4)
        self.s(spline([(x - 62, y + drop + 42), (x - 38, y + drop), (x, y + drop - 10), (x + 38, y + drop),
                       (x + 62, y + drop + 42), (x, y + drop + 34)], 8), "#6F8A86", (-5, 0))

    def door(self, x: float, w: float = 190, h: float = 430, colour: str = PANEL, glass: bool = False) -> None:
        y = self.floor
        self.rect(x - 16, y - h - 16, w + 32, h + 16, "#E9DDBE", 3)
        self.rect(x, y - h, w, h, colour, 3, (-8, 0))
        if glass:
            self.rect(x + 26, y - h + 30, w - 52, h * .5, GLASS, 5, width=4.6)
        else:
            for k in (0, 1):
                self.c.outline(box(x + 28, y - h + 34 + k * h * .48, x + w - 28, y - h + h * .42 + k * h * .48, 5), 4.6)
        self.s(oval(x + w - 22, y - h * .44, 9), GOLD, width=4)

    # -------------------------------------------------------- on the floor, indoors
    def desk(self, x: float, y: float, w: float, h: float, colour: str = WOOD) -> None:
        """A solid desk or counter whose top is at y."""
        self.rect(x + 10, y, w - 20, h, darker(colour, .88), 4, (-10, 0))
        self.rect(x, y - 18, w, 26, colour, 6)

    def counter(self, x: float, y: float, w: float, h: float, colour: str = PANEL) -> None:
        """A long panelled counter whose top is at y."""
        self.desk(x, y, w, h, colour)
        for xx in spots(x + 24, x + w - 24, 190):
            self.c.outline(box(xx - 74, y + 34, xx + 74, y + h - 22, 8), 4.6)

    def table(self, x: float, y: float, w: float, tall: float = 150, colour: str = WOOD) -> None:
        """A table on legs, standing on y."""
        for xx in (x + 26, x + w - 26):
            self.s(tube([(xx, y - tall), (xx, y - 6)], 20, 18), darker(colour, .8), width=4.8)
        self.rect(x, y - tall - 14, w, 34, colour, 8, (0, -6))

    def chair(self, x: float, y: float, colour: str = WOOD, k: float = 1) -> None:
        """A chair with its middle at x."""
        for dx in (-44, 44):
            self.s(tube([(x + dx * k, y - 100 * k), (x + dx * k, y - 4)], 13 * k, 13 * k), darker(colour, .75),
                   width=4.6)
        self.rect(x - 52 * k, y - 236 * k, 104 * k, 92 * k, colour, 14, (-5, -5))
        for dx in (-34, 34):
            self.s(tube([(x + dx * k, y - 150 * k), (x + dx * k, y - 110 * k)], 12 * k, 12 * k), darker(colour, .75),
                   width=4.4)
        self.rect(x - 60 * k, y - 122 * k, 120 * k, 28 * k, colour, 9)

    def computer(self, x: float, y: float, k: float = 1) -> None:
        """A screen standing on y, with its middle at x."""
        self.rect(x - 22 * k, y - 26 * k, 44 * k, 24 * k, DARK, 3, width=4.4)
        self.rect(x - 104 * k, y - 168 * k, 208 * k, 146 * k, DARK, 10)
        self.rect(x - 90 * k, y - 154 * k, 180 * k, 118 * k, GLASS, 5, width=4)

    def papers(self, x: float, y: float) -> None:
        for k in range(3):
            self.rect(x + k * 3, y - 22 - k * 20, 84 - k * 7, 20, ("#E3C58B", WHITE, "#7FB5AE")[k], 3, width=4)

    def cabinet(self, x: float, y: float, w: float = 124, rows: int = 3) -> None:
        tall = rows * 96 + 18
        self.rect(x, y - tall, w, tall, "#9DB0A6", 6, (-9, 0))
        for k in range(rows):
            self.c.outline(box(x + 14, y - tall + 14 + k * 96, x + w - 14, y - tall + 94 + k * 96, 5), 4.2)
            self.rect(x + w / 2 - 18, y - tall + 48 + k * 96, 36, 12, STEEL, 4, width=3.6)

    def bookcase(self, x: float, y: float, w: float, rows: int = 3, kind: str = "books") -> None:
        tall = rows * 134 + 24
        self.rect(x, y - tall, w, tall, WOOD_DARK, 6)
        for k in range(rows):
            top = y - tall + 14 + k * 134
            self.rect(x + 14, top, w - 28, 120, "#E9D6B4", 2, width=4.4)
            tones = ("#C8876B", "#7FB5AE", "#E3C58B", "#8FA0B8", "#A9B98A")
            for j, xx in enumerate(spots(x + 20, x + w - 20, 33 if kind == "books" else 64)):
                if (j + k * 2) % 6 == 5:
                    continue
                half, h = (13, (86, 100, 78)[(j + k) % 3]) if kind == "books" else (26, 88)
                self.rect(xx - half, top + 118 - h, half * 2, h, tones[(j + k + self.scheme) % 5], 3, width=4.2)

    def sofa(self, x: float, y: float, w: float, colour: str = "#5F968E") -> None:
        """A sofa standing on y."""
        self.rect(x + 40, y - 280, w - 80, 220, colour, 40, (-12, -8))
        self.rect(x + 60, y - 154, w - 120, 84, darker(colour, 1.16), 24)
        if w > 360:
            self.stroke([(x + w / 2, y - 148), (x + w / 2, y - 76)], L)
        for xx in (x, x + w - 92):
            self.rect(xx, y - 212, 92, 188, colour, 36, (-9, -8))
        for xx in (x + 40, x + w - 70):
            self.rect(xx, y - 28, 30, 28, WOOD_DARK, 4)
        self.s(spline([(x + 120, y - 238), (x + 208, y - 250), (x + 222, y - 160), (x + 132, y - 152)], 8), "#E3C58B",
               (-5, -5))

    def fan(self, x: float, y: float) -> None:
        self.s(tube([(x, y), (x, y - 230)], 18, 14), STEEL)
        self.s(oval(x, y - 4, 66, 18), STEEL)
        self.s(oval(x, y - 300, 92), "#E6F1F1")
        for a in (30, 150, 270):
            self.s(place(spline([(0, 0), (34, -32), (74, -8), (40, 20)], 8), x, y - 300, 1, a), "#8FC1C4", width=4)
        self.s(oval(x, y - 300, 18), TEAL, width=4.6)

    def floor_lamp(self, x: float, y: float) -> None:
        self.s(tube([(x, y), (x, y - 400)], 12, 10), WOOD_DARK, width=4.6)
        self.s(oval(x, y - 4, 54, 15), WOOD_DARK)
        self.s(poly([(x - 46, y - 500), (x + 46, y - 500), (x + 78, y - 386), (x - 78, y - 386)]), "#FBE7B2", (-6, 0))

    def television(self, x: float, y: float) -> None:
        """A screen on a low cabinet, its left edge at x."""
        self.rect(x, y - 130, 380, 116, WOOD, 6, (-8, 0))
        for k in (0, 1):
            self.c.outline(box(x + 20 + k * 180, y - 108, x + 180 + k * 180, y - 34, 5), 4.4)
        self.rect(x + 150, y - 150, 80, 24, DARK, 3, width=4.4)
        self.rect(x + 34, y - 346, 312, 200, DARK, 10)
        self.rect(x + 48, y - 332, 284, 172, GLASS, 5, width=4.4)

    def plant(self, x: float, y: float, k: float = 1, pot: str = "#B9795A") -> None:
        for a, n in ((118, 110), (62, 112), (142, 84), (38, 84), (90, 128)):
            t = np.deg2rad(a)
            tip, mid = ((x + np.cos(t) * n * r * k, y - 70 * k - np.sin(t) * n * r * k) for r in (1, .5))
            self.s(spline([(x, y - 64 * k), (mid[0] - 18 * k, mid[1]), tip, (mid[0] + 18 * k, mid[1])], 8), LEAF,
                   width=4.6)
        self.s(poly([(x - 44 * k, y - 78 * k), (x + 44 * k, y - 78 * k), (x + 32 * k, y), (x - 32 * k, y)]), pot,
               (-7, 0))

    def queue(self, x: float, y: float, posts: int = 2, gap: float = 130) -> None:
        """Queue posts with a rope between each pair."""
        for k in range(posts):
            self.s(tube([(x + k * gap, y - 190), (x + k * gap, y - 12)], 14, 14), BRASS)
            self.s(oval(x + k * gap, y - 8, 36, 12), STEEL)
            if k:
                a = x + (k - 1) * gap
                self.c.line([(a, y - 182), (a + gap / 2, y - 138), (a + gap, y - 182)], 12, (3, 3))

    def seats(self, x: float, y: float, n: int, colour: str = "#7FA9A4") -> None:
        """A row of joined waiting-room seats."""
        self.s(tube([(x + 10, y - 92), (x + n * 124 - 10, y - 92)], 14, 14), DARK, width=4.6)
        for xx in (x + 40, x + n * 124 - 40):
            self.s(tube([(xx, y - 92), (xx, y - 4)], 13, 13), DARK, width=4.6)
        for k in range(n):
            xx = x + k * 124
            self.rect(xx + 8, y - 226, 108, 106, colour, 22, (-5, -5))
            self.rect(xx + 4, y - 130, 116, 34, darker(colour, 1.1), 14)

    def glass_windows(self, x: float, w: float, top: float, low: float, step: float = 290) -> None:
        """Teller windows between top and low, each with a speaking gap and a blank sign."""
        for xx in spots(x, x + w, step):
            half = min(118, step * .4)
            self.rect(xx - half, top, half * 2, low - top, WHITE, 10)
            self.rect(xx - half + 16, top + 16, half * 2 - 32, low - top - 16, GLASS, 6, width=4.4)
            self.stroke([(xx - half * .6, top + 120), (xx - half * .1, top + 46)], 9, WHITE)
            self.rect(xx - 46, low - 50, 92, 50, "#8FB8BE", 20, width=4.4)
            self.rect(xx - 66, top - 76, 132, 58, TEAL, 12)
            self.c.fill(box(xx - 38, top - 54, xx + 38, top - 40, 6), CREAM, 0)

    def bed(self, x: float, y: float, w: float, cover: str = "#7FB5AE") -> None:
        """A hospital bed standing on y."""
        for xx in (x + 60, x + w - 80):
            self.s(tube([(xx, y - 100), (xx, y - 20)], 16, 16), STEEL)
            self.s(oval(xx, y - 14, 18), DARK, width=4.6)
        self.rect(x, y - 300, 34, 240, STEEL, 14)
        self.rect(x + w - 30, y - 230, 30, 170, STEEL, 14)
        self.rect(x + 24, y - 180, w - 44, 86, WHITE, 18, (0, -8))
        self.s(spline([(x + 46, y - 180), (x + 60, y - 246), (x + 150, y - 252), (x + 176, y - 180)], 8), WHITE,
               (-6, -6))
        self.s(spline([(x + 200, y - 184), (x + 230, y - 206), (x + w - 40, y - 200), (x + w - 18, y - 140),
                       (x + w - 30, y - 78), (x + 216, y - 84)], 8), cover, (-8, -8))

    def drip(self, x: float, y: float) -> None:
        self.s(tube([(x, y - 8), (x, y - 430)], 11, 11), STEEL, width=4.6)
        self.s(tube([(x - 40, y - 428), (x + 40, y - 428)], 11, 11), STEEL, width=4.6)
        self.c.line([(x - 44, y - 2), (x, y - 14), (x + 44, y - 2)], 10, (4, 4))
        self.rect(x - 60, y - 414, 48, 88, "#D8F0F2", 14, width=4.8)
        self.c.line([(x - 36, y - 326), (x - 40, y - 250), (x - 90, y - 210)], 4, (3, 3))

    def monitor(self, x: float, y: float) -> None:
        """A heart monitor on a wall arm, its top left corner at x, y."""
        self.s(tube([(x + 100, y + 140), (x + 100, y + 210)], 20, 20), STEEL)
        self.rect(x + 50, y + 204, 100, 22, STEEL, 8, width=4.6)
        self.rect(x, y, 200, 150, DARK, 12)
        self.rect(x + 14, y + 14, 172, 122, "#22343C", 5, width=4)
        self.stroke([(x + 24, y + 80), (x + 66, y + 80), (x + 82, y + 36), (x + 104, y + 118), (x + 120, y + 80),
                     (x + 176, y + 80)], 6, "#9FE0C8")

    def screen(self, x: float, y: float, w: float, h: float, colour: str = "#9CC9C2") -> None:
        """A bed curtain hanging from a rail at y."""
        folds = spots(x, x + w, 70)
        self.s(tube([(x - 16, y), (x + w + 16, y)], 14, 14), STEEL)
        half = w / len(folds) / 2
        for k, xx in enumerate(folds):
            self.s(spline([(xx - half, y + 8), (xx + half, y + 8), (xx + half - 3, y + h - 30), (xx, y + h),
                           (xx - half + 3, y + h - 30)], 8), colour if k % 2 else darker(colour, 1.14), width=4.6)

    def wheelchair(self, x: float, y: float) -> None:
        """An empty wheelchair seen from the side, its big wheel centred on x."""
        self.rect(x - 70, y - 268, 34, 150, "#6F8A86", 10)
        self.rect(x - 62, y - 146, 150, 34, "#6F8A86", 12)
        self.s(tube([(x + 74, y - 128), (x + 96, y - 40), (x + 132, y - 34)], 15, 13), STEEL, width=4.6)
        self.s(tube([(x - 60, y - 256), (x - 104, y - 268)], 15, 13), DARK, width=4.6)
        self.c.outline(oval(x, y - 82, 78), 11)
        self.c.outline(oval(x, y - 82, 60), 4)
        self.s(oval(x, y - 82, 13), STEEL, width=4.6)
        self.s(oval(x + 108, y - 22, 22), DARK, width=4.6)

    def fridge(self, x: float, y: float) -> None:
        self.rect(x, y - 560, 210, 552, "#DDE6E6", 22, (-12, 0))
        self.stroke([(x + 6, y - 380), (x + 204, y - 380)], L)
        for a, b in ((-510, -430), (-340, -230)):
            self.rect(x + 22, y + a, 15, b - a, STEEL, 7, width=4)

    def stove(self, x: float, y: float) -> None:
        """A gas range with a pot and a pan, not lit."""
        self.rect(x, y - 230, 270, 222, "#E9E4D8", 10, (-10, 0))
        self.rect(x + 34, y - 136, 202, 100, DARK, 10, width=4.8)
        for xx in (x + 54, x + 108, x + 162, x + 216):
            self.s(oval(xx, y - 180, 14), STEEL, width=4.2)
        self.rect(x - 6, y - 250, 282, 26, DARK, 5)
        self.rect(x + 26, y - 342, 110, 92, "#A9B4BF", 14, (-6, 0))
        self.rect(x + 16, y - 358, 130, 24, STEEL, 9, width=4.8)
        self.rect(x + 160, y - 284, 96, 34, DARK, 12, width=4.8)
        self.s(tube([(x + 250, y - 274), (x + 318, y - 290)], 14, 12), WOOD_DARK, width=4.6)

    def sink(self, x: float, y: float, w: float) -> None:
        """A kitchen counter with cupboards, a tap and a few plates."""
        self.rect(x + 6, y - 230, w - 12, 222, "#DCC7A0", 4, (-8, 0))
        for xx in spots(x + 14, x + w - 14, 160):
            self.c.outline(box(xx - 66, y - 206, xx + 66, y - 30, 8), 4.6)
            self.s(oval(xx + 44, y - 118, 7), BRASS, width=3.8)
        self.rect(x - 6, y - 252, w + 12, 28, "#EFE9DC", 5)
        self.s(tube([(x + 90, y - 252), (x + 90, y - 330), (x + 130, y - 346), (x + 152, y - 310)], 17, 15), STEEL,
               width=4.8)
        for k in range(4):
            self.s(oval(x + w - 90, y - 262 - k * 13, 58, 12), WHITE, width=4.2)

    # -------------------------------------------------------- halls
    def column(self, x: float, top: float, low: float, w: float = 44) -> None:
        self.rect(x, top, w, low - top, "#F7F0DC", 4, (-8, 0))
        self.rect(x - 8, top - 4, w + 16, 22, "#F7F0DC", 4, width=4.6)
        self.rect(x - 8, low - 16, w + 16, 20, "#F7F0DC", 4, width=4.6)

    def high_chair(self, x: float, low: float, tall: float, w: float = 170) -> None:
        """The tall back of an official's chair, its middle at x."""
        self.rect(x - w / 2, low - tall, w, tall, "#7A5540", 38, (-9, -9))
        self.rect(x - w / 2 + 26, low - tall + 30, w - 52, tall - 30, "#93694F", 26, width=4.6)

    def rail(self, a: float, b: float, y: float) -> None:
        """A wooden rail from a to b, standing on y."""
        for x in spots(a, b, 56):
            self.s(tube([(x, y - 140), (x, y - 14)], 18, 18), WOOD, width=4.6)
        self.rect(a, y - 164, b - a, 32, WOOD, 8)
        self.rect(a, y - 26, b - a, 26, WOOD, 6)

    def pew(self, x: float, y: float, w: float) -> None:
        """A long bench seen from behind."""
        self.rect(x, y - 190, w, 150, "#A8764C", 8, (-8, -8))
        for xx in spots(x + 16, x + w - 16, 170):
            self.c.outline(box(xx - 64, y - 164, xx + 64, y - 70, 5), 4.2)
        self.rect(x - 8, y - 206, w + 16, 26, WOOD, 6)
        for xx in (x + 12, x + w - 40):
            self.rect(xx, y - 42, 28, 42, WOOD_DARK, 4)

    def drapes(self, x: float, w: float, top: float, low: float, tones: tuple[str, str]) -> None:
        for k, xx in enumerate(spots(x, x + w, 92)):
            half = w / max(1, round(w / 92)) / 2
            self.rect(xx - half, top, half * 2, low - top, tones[k % 2], 4, width=4.2)

    def swags(self, x: float, w: float, y: float, colour: str) -> None:
        n = max(1, round(w / 130))
        for k in range(n):
            a, step = x + k * w / n, w / n
            self.s(spline([(a, y), (a + step, y), (a + step - 4, y + 62), (a + step / 2, y + 108), (a + 4, y + 62)], 8),
                   colour, width=4.6)

    def microphone(self, x: float, y: float, lean: float = -8) -> None:
        self.c.line([(x, y), (x + lean, y - 40)], 4.6, (2, 2))
        self.s(oval(x + lean, y - 48, 10, 13), "#3A302C", width=3.8)

    def curved_desk(self, inner: float, outer: float, y: float, bend: float) -> None:
        """One curved desk of a session hall, with microphones."""
        pts = [(inner, y), ((inner + outer) / 2, y - bend * .35), (outer, y - bend)]
        front = spline(pts, 12, False)
        self.s(poly([*front, *(front + [0, 92])[::-1]]), PANEL, (0, -10))
        self.s(tube(pts, 26, 26), WOOD)
        for q in spots(0, 1, 150 / abs(outer - inner)):
            self.microphone(*front[int(q * (len(front) - 1))] - [0, 10])

    # -------------------------------------------------------- buildings
    def light_on(self, x: float, row: int, i: int) -> bool:
        """Whether a window is lit at night. It depends on x too, so buildings in a row are not all alike."""
        return (row * 3 + i * 2 + int(x / 37) + self.scheme) % 3 > 0

    def building(self, x: float, w: float, tall: float, colour: str, roof: str, rows: int = 2, y: float = 0,
                 lit: bool = False) -> None:
        """A plain block with windows, standing on y (the floor line if y is 0)."""
        y = y or self.floor
        top = y - tall
        self.s(poly([(x, top), (x + w, top), (x + w, y), (x, y)]), colour, (-10, 0))
        self.rect(x - 8, top - 20, w + 16, 28, roof)
        n = max(1, int(w // 90))
        for r in range(rows):
            for i in range(n):
                glass = ("#FFE3A0" if self.light_on(x, r, i) else "#55617F") if lit else GLASS
                self.rect(x + w * (i + .5) / n - 22, top + 34 + r * 92, 44, 54, glass, 4, width=4.2)

    def tin_roof(self, x: float, y: float, w: float, rise: float, colour: str) -> None:
        """A sloping roof of corrugated metal over a wall that starts at x and is w wide. y is its low edge."""
        inset = min(46, w * .16)
        self.s(poly([(x - 22, y), (x + inset, y - rise), (x + w - inset, y - rise), (x + w + 22, y)]), colour, (-6, -8))
        for t in spots(0, 1, 44 / w):
            self.stroke([(x + inset + (w - 2 * inset) * t, y - rise + 7), (x - 22 + (w + 44) * t, y - 8)], 3.2)

    def home(self, x: float, w: float, kind: str, k: int, lit: bool = False) -> None:
        """A low home of painted concrete under a metal roof: "one" floor, "two" floors with boards upstairs, or a
        "store" that sells small things through a barred window. `k` picks its colours."""
        y, dim, glass = self.floor, .52 if lit else 1, "#FFE3A0" if lit else GLASS
        wall, roof, board = (darker(tones[(k + i) % len(tones)], dim) for i, tones in enumerate((CONCRETE, TIN, CLOTH)))
        low = y - 236
        if kind == "two":
            self.rect(x + 8, low - 200, w - 16, 204, board, 2, (-9, 0))
            for dy in (40, 80, 120, 160):
                self.stroke([(x + 14, low - 200 + dy), (x + w - 14, low - 199 + dy)], 3.2)
            for q in (.14, .60):
                self.rect(x + w * q, low - 152, w * .26, 96, glass, 4, width=4.6)
                self.stroke([(x + w * (q + .13), low - 150), (x + w * (q + .13), low - 58)], 4)
            self.tin_roof(x, low - 190, w, 64, roof)
        self.rect(x, low, w, y - low, wall, 2, (-10, 0))
        if kind == "store":
            left, top, wide, deep = x + w * .10, y - 166, w * .52, 100
            self.rect(left, top, wide, deep, "#E8C98A" if lit else "#6B5546", 4)
            for i, xx in enumerate(spots(left + 10, left + wide - 10, 34)):            # plain packets, hung in strips
                for j in range(2 + i % 2):
                    self.rect(xx - 10, top + 6 + j * 26, 20, 23, CLOTH[(i + j) % len(CLOTH)], 3, width=3)
            for xx in spots(left, left + wide, 26):
                self.stroke([(xx, top + 4), (xx, top + deep - 4)], 3.2)
            self.rect(left - 10, top + deep - 4, wide + 20, 20, darker(WOOD, dim), 3, width=4.6)
        else:
            self.rect(x + w * .10, y - 170, w * .40, 92, glass, 4, width=4.6)
            for yy in (y - 147, y - 124, y - 101):                                      # slatted glass
                self.stroke([(x + w * .10 + 5, yy), (x + w * .50 - 5, yy)], 3.6)
        self.rect(x + w * .70, y - 168, w * .19, 168, darker(WOOD_DARK, dim), 4)
        self.tin_roof(x, low + 14, w, 34 if kind == "two" else 78, darker(TIN[(k + 2) % len(TIN)], dim))

    def low_block(self, x: float, w: float, floors: int, k: int) -> None:
        """A small concrete building: a roll-up shutter and a door, then this many floors with windows and railings."""
        y = self.floor
        top = y - 156 - floors * 112
        self.rect(x, top, w, y - top, CONCRETE[k % len(CONCRETE)], 2, (-10, 0))
        self.rect(x - 8, top - 14, w + 16, 26, TIN[k % len(TIN)], 4)
        for r in range(floors):
            yy = top + 30 + r * 112
            for q in (.12, .56):
                self.rect(x + w * q, yy, w * .30, 64, GLASS, 4, width=4.4)
                self.stroke([(x + w * (q + .15), yy + 3), (x + w * (q + .15), yy + 61)], 3.6)
            if (r + k) % 2:
                self.stroke([(x + 8, yy + 56), (x + w - 8, yy + 57)], 5)
                for xx in spots(x + 8, x + w - 8, 24):
                    self.stroke([(xx, yy + 58), (xx, yy + 86)], 3.2)
                self.stroke([(x + 8, yy + 88), (x + w - 8, yy + 88)], 5)
        self.rect(x + w * .10, y - 132, w * .52, 132, STEEL, 3)
        for dy in (26, 52, 78, 104):
            self.stroke([(x + w * .10 + 5, y - 132 + dy), (x + w * .62 - 5, y - 132 + dy)], 3.2)
        self.rect(x + w * .72, y - 136, w * .18, 136, WOOD_DARK, 4)

    def low_wall(self, a: float, b: float, y: float, colour: str) -> None:
        """A low wall of concrete blocks, standing on y."""
        self.rect(a, y - 70, b - a, 70, colour, 2, (-6, 0))
        self.stroke([(a + 5, y - 35), (b - 5, y - 34)], 3.2)
        for i, xx in enumerate(spots(a, b, 62)[:-1]):
            self.stroke([(xx + 30, y - (66 if i % 2 else 31)), (xx + 30, y - (38 if i % 2 else 4))], 3.2)
        self.rect(a - 6, y - 82, b - a + 12, 18, darker(colour, .9), 3, width=4.6)

    def waiting_shed(self, x: float, y: float, w: float) -> None:
        """A roadside shelter: concrete posts, a long concrete bench and a metal roof."""
        self.rect(x + 22, y - 188, w - 44, 70, CONCRETE[1], 3)
        for xx in (x + 8, x + w - 34):
            self.rect(xx, y - 296, 26, 296, CONCRETE[0], 3, (-6, 0))
        for xx in (x + 62, x + w - 92):
            self.rect(xx, y - 80, 30, 78, darker(CONCRETE[0], .86), 3, width=4.6)
        self.rect(x + 44, y - 102, w - 88, 26, CONCRETE[0], 4, (0, -6))
        self.tin_roof(x - 6, y - 284, w + 12, 66, TIN[2])

    def house(self, x: float, w: float, tall: float, colour: str, roof: str, lit: bool = False) -> None:
        """A small house with a pitched roof."""
        y, glass = self.floor, "#FFE3A0" if lit else GLASS
        self.rect(x, y - tall, w, tall, colour, 2, (-10, 0))
        self.s(poly([(x - 36, y - tall + 6), (x + w * .24, y - tall - w * .34), (x + w * .76, y - tall - w * .34),
                     (x + w + 36, y - tall + 6)]), roof, (-6, -8))
        self.rect(x + w * .42, y - 176, w * .22, 176, WOOD_DARK, 4)
        for q in (.1, .74):
            self.rect(x + w * q, y - tall + 50, w * .18, 84, glass, 4, width=4.8)
            self.stroke([(x + w * (q + .09), y - tall + 52), (x + w * (q + .09), y - tall + 132)], 4)

    def lamp_post(self, x: float, y: float, h: float, lit: bool = False) -> None:
        if lit:                                                               # a soft cone of light down to the ground
            self.c.dab(poly([(x + 62, y - h + 14), (x + 122, y - h + 14), (x + 250, y), (x - 66, y)]), "#E8C98A", .16)
        self.s(tube([(x, y), (x, y - h)], 18, 14), STEEL)
        self.s(tube([(x, y - h + 4), (x + 40, y - h - 12), (x + 80, y - h - 2)], 12, 10), STEEL, width=4.6)
        self.rect(x + 60, y - h - 6, 64, 22, "#FFE9A8", 8, width=4.6)

    def power_line(self, ts: tuple[float, ...], y: float, h: float, lit: bool = False) -> None:
        """Power poles at these places across the picture, standing on y. Every wire is tied to a pole at both ends.
        The outer ones carry on to poles past the edges of the picture."""
        step = (self.x1 - self.x0) * .6
        xs = [min(self.at(ts[0]) - step, self.x0 - 120), *map(self.at, ts), max(self.at(ts[-1]) + step, self.x1 + 120)]
        for dy in (34, 66, 98):
            for a, b in zip(xs, xs[1:]):
                high = y - h + dy
                self.c.line([(a, high), ((a + b) / 2, high + min((b - a) * .05, 46)), (b, high)], 3.6, (2, 2))
        for x in xs[1:-1]:
            self.s(tube([(x, y), (x, y - h)], 24, 18), darker("#9A8B7B", .55 if lit else 1), width=4.8)
            for dy in (34, 66, 98):
                self.s(box(x - 17, y - h + dy - 8, x + 17, y - h + dy + 8, 5), darker(STEEL, .6 if lit else 1), width=4)

    def crossing(self, y: float, n: int = 6) -> None:
        """White crossing stripes on the road, from y to the bottom edge."""
        for k in range(n):
            a, b = self.mid + (k - n / 2) * 70 + 12, self.mid + (k - n / 2 + .5) * 70 + 12
            self.c.fill(poly([(a, y), (b, y), (self.mid + (b - self.mid) * 1.5, self.y1 - 14),
                              (self.mid + (a - self.mid) * 1.5, self.y1 - 14)]), "#F4F0E2", 0)

    def dashes(self, y: float) -> None:
        for x in spots(self.x0 + 20, self.x1 - 20, 190):
            self.c.fill(box(x - 48, y, x + 48, y + 16, 4), "#FFF3C9", 0)

    def tarp(self, x: float, y: float, w: float, k: int, drop: float = 110) -> None:
        """A sheet of cloth tied up to shade a table. `k` picks its colour and whether it is plain, banded or
        patched."""
        colour = CLOTH[k % len(CLOTH)]

        def across(t: float) -> np.ndarray:
            """The cloth from left to right, this far down it, with its sag."""
            return spline([(x + 14 - 36 * t, y + drop * t), (x + w / 2, y + 12 + (drop + 18) * t),
                           (x + w - 14 + 36 * t, y + drop * t)], 12, closed=False)

        self.s(np.vstack([across(0), across(1)[::-1]]), colour, (0, -8), 4.8)
        if k % 3 == 0:
            for a, b in ((.22, .40), (.62, .80)):
                self.c.dab(np.vstack([across(a), across(b)[::-1]]), darker(colour, 1.16))
        elif k % 3 == 1:
            for t in (.18, .60):
                patch = [(x + w * t, y + 34), (x + w * t + 74, y + 37), (x + w * t + 78, y + 92),
                         (x + w * t - 3, y + 88)]
                self.c.dab(poly(patch), darker(colour, 1.16))
                self.c.outline(poly(patch), 3.2)
        else:
            for t in (.22, .50, .78):
                self.stroke([(x + w * t, y + 18), (x + w * (.5 + (t - .5) * 1.12), y + drop + 8)], 3.4)

    def truss_roof(self, low: float) -> None:
        """The underside of a big metal roof, from the top of the picture down to `low`, with a truss below it."""
        wide = self.x1 - self.x0
        self.rect(self.x0 - 30, self.top - 40, wide + 60, low - self.top + 40, TIN[0], 2)
        for x in spots(self.x0, self.x1, 54):
            self.stroke([(self.mid + (x - self.mid) * .84, self.top + 2), (x, low - 4)], 3.2)
        for y in np.arange(low - 150, self.top + 60, -150):
            self.rect(self.x0 - 30, y, wide + 60, 16, TIN[2], 2, width=4.4)
        step = wide / max(4, round(wide / 190))
        for k in range(round(wide / step)):
            a = self.x0 + k * step
            self.stroke([(a, low + 20), (a + step / 2, low + 64), (a + step, low + 20)], 7)
        self.rect(self.x0 - 30, low - 6, wide + 60, 26, STEEL, 2)
        self.rect(self.x0 - 30, low + 60, wide + 60, 16, STEEL, 2, width=4.6)

    def tiled_stall(self, x: float, y: float, w: float, h: float, k: int) -> None:
        """A low market stall of tiles with a cement top, standing on y. `k` picks the colour of some tiles."""
        self.rect(x, y - h, w, h, "#E4E9E3", 3, (-9, 0))
        xs, ys = np.linspace(x, x + w, max(5, round(w / 46))), np.linspace(y - h + 14, y, 4)
        for r, (top, low) in enumerate(zip(ys, ys[1:])):
            for i, (a, b) in enumerate(zip(xs, xs[1:])):
                if (i + r) % 2 == 0:
                    self.c.dab(box(a, top, b, low), CLOTH[k % len(CLOTH)], .75)
        for xx in xs[1:-1]:
            self.stroke([(xx, y - h + 16), (xx, y - 5)], 2.8)
        for yy in ys[1:-1]:
            self.stroke([(x + 5, yy), (x + w - 5, yy)], 2.8)
        self.rect(x - 10, y - h - 14, w + 20, 30, "#C6C8C2", 5, (0, -6))

    def scale(self, x: float, top: float, low: float) -> None:
        """A hanging market scale that hangs from `top`, with its pan at `low`. The dial is blank but for a needle."""
        dial = low - 138
        self.stroke([(x, top), (x, dial - 38)], 5)
        self.s(oval(x, dial, 42), STEEL, (-5, -5))
        self.s(oval(x, dial, 30), WHITE, width=4)
        self.stroke([(x, dial + 4), (x + 13, dial - 17)], 4.6)
        for dx in (-60, 0, 60):
            self.stroke([(x, dial + 42), (x + dx, low)], 3.6)
        self.s(spline([(x - 70, low - 2), (x, low - 6), (x + 70, low - 2), (x + 44, low + 22), (x - 44, low + 22)], 8),
               "#D8DEE4", (0, -5), 4.8)

    def produce(self, x: float, y: float, kind: str, k: float = 1) -> None:
        """A heap of one kind of PRODUCE standing on y, its middle at x."""
        colour = PRODUCE[kind]

        def at(pts):
            return place(pts, x, y, k)

        if kind == "eggplants":
            for dx in (-56, -28, 28, 56, 0):
                self.s(tube(at([(dx, -20), (dx * .9 + 4, -52), (dx * .8 + 10, -88)]), 36 * k, 22 * k), colour, (-4, 0),
                       4.2)
                self.s(oval(*at([(dx * .8 + 10, -94)])[0], 12 * k, 10 * k), LEAF, width=3.8)
        elif kind == "squash":
            for dx, dy in ((0, -86), (-50, -36), (50, -36)):
                self.s(oval(*at([(dx, dy)])[0], 52 * k, 38 * k), colour, (-5, -5), 4.4)
                for q in (-20, 0, 20):
                    self.stroke(at([(dx + q * .6, dy - 32), (dx + q * 1.3, dy), (dx + q * .6, dy + 32)]), 3, None, True)
                self.s(oval(*at([(dx, dy - 38)])[0], 8 * k, 7 * k), WOOD_DARK, width=3.4)
        elif kind == "greens":
            for dx in (-60, 60, -30, 30, 0):
                self.s(at(spline([(dx * .5, -8), (dx - 28, -62), (dx * 1.1, -116), (dx + 28, -62)], 8)), colour,
                       (-4, 0), 4.2)
                self.stroke(at([(dx * .5, -14), (dx * 1.05, -98)]), 4.6 * k, "#EEF0DC")
            self.s(at(poly([(-38, -34), (38, -34), (26, 0), (-26, 0)])), "#EEF0DC", (-4, 0), 4.2)
        elif kind == "bananas":
            for row in (0, 1):
                for dx in (-62, 62, -32, 32, 0):
                    self.s(tube(at([(dx * .35, -84 + row * 34), (dx * .9, -62 + row * 34), (dx, -30 + row * 18)]),
                                24 * k,
                                14 * k), colour, (-4, 0), 4)
            self.s(tube(at([(0, -104), (0, -72)]), 20 * k, 18 * k), WOOD_DARK, width=4)
        else:
            for dx, dy in ((0, -86), (-24, -55), (24, -55), (-48, -24), (48, -24), (0, -24)):
                self.s(oval(*at([(dx, dy)])[0], 27 * k, 25 * k), colour, (-4, -4), 4.2)

    def tray(self, x: float, y: float, kind: str, k: float = 1) -> None:
        """A flat woven tray with produce on it, its middle at x."""
        self.s(oval(x, y - 18 * k, 108 * k, 18 * k), WEAVE, (0, -4), 4.6)
        self.produce(x, y - 16 * k, kind, k)
        self.s(tube(arc(x, y - 18 * k, 108 * k, 18 * k, 4, 176), 13 * k, 13 * k, False), darker(WEAVE, .9), width=4)

    def cart(self, x: float, y: float, kinds: tuple[str, ...], k: float = 1) -> None:
        """A wooden pushcart with produce in it, its middle at x."""
        def at(pts):
            return place(pts, x, y, k)

        for kind, dx in zip(kinds, spots(-160, 140, 300 / len(kinds))):
            self.produce(*at([(dx, -178)])[0], kind, k * .9)
        self.s(tube(at([(120, -150), (238, -196)]), 15 * k, 13 * k), WOOD_DARK, width=4.8)
        self.s(at(box(-170, -192, 150, -92, 5)), WOOD, (-8, -6))
        for dy in (-158, -125):
            self.stroke(at([(-164, dy), (144, dy + 1)]), 3.6)
        for dx in (-104, 88):
            self.s(oval(*at([(dx, -52)])[0], 54 * k), WOOD_DARK, (-5, -5))
            self.s(oval(*at([(dx, -52)])[0], 38 * k), "#D9C49A", width=4.4)
            for t in (0, 60, 120):
                q = np.array([np.cos(np.deg2rad(t)), np.sin(np.deg2rad(t))]) * 34
                self.stroke(at([(dx - q[0], -52 - q[1]), (dx + q[0], -52 + q[1])]), 4)
            self.s(oval(*at([(dx, -52)])[0], 9 * k), STEEL, width=4)

    def fruit_stand(self, x: float, y: float, w: float, kinds: tuple[str, ...]) -> None:
        """A roadside stand of bamboo with a thatched roof, standing on y."""
        for xx in (x + 22, x + w - 22):
            self.s(tube([(xx, y), (xx, y - 430)], 22, 20), BAMBOO, (-4, 0), 4.8)
            for dy in (90, 200, 310):
                self.stroke([(xx - 10, y - dy), (xx + 10, y - dy)], 4)
        self.s(tube([(x + 10, y - 372), (x + w - 10, y - 372)], 16, 16), BAMBOO, width=4.6)
        for xx in spots(x + 50, x + w - 50, 170):
            self.stroke([(xx, y - 368), (xx, y - 338)], 4.6)
            self.produce(xx, y - 244, "bananas", .95)
        for xx in spots(x + 14, x + w - 14, 32):
            self.s(tube([(xx, y - 134), (xx, y - 16)], 17, 17), BAMBOO, (-3, 0), 4)
        self.s(tube([(x + 8, y - 60), (x + w - 8, y - 60)], 16, 16), darker(BAMBOO, .92), width=4.4)
        self.rect(x - 4, y - 156, w + 8, 28, BAMBOO, 8, (0, -6))
        for kind, xx in zip(kinds, spots(x + 20, x + w - 20, (w - 40) / len(kinds))):
            self.produce(xx, y - 154, kind, .62)
        low, peak = y - 404, y - 548
        self.s(poly([(x - 50, low), (x + w * .20, peak), (x + w * .80, peak), (x + w + 50, low)]), THATCH, (-8, -8))
        for i, t in enumerate(spots(0, 1, 40 / w)):
            a, b = (x + w * (.20 + .60 * t), peak + 12), (x - 50 + (w + 100) * t, low - 4)
            self.stroke([(a[0] + (b[0] - a[0]) * (.34 * (i % 2)), a[1] + (b[1] - a[1]) * (.34 * (i % 2))), b], 3.8)

    def crate(self, x: float, y: float, w: float, fruit: str) -> None:
        self.c.merge([oval(x + w * t, y - 74 - (10 if i % 2 else 0), w * .12)
                      for i, t in enumerate((.14, .32, .5, .68, .86))], fruit, (-4, -4), 4.6)
        self.rect(x, y - 76, w, 76, WOOD, 4, (0, -8))
        self.stroke([(x + 6, y - 38), (x + w - 6, y - 37)], 4.2)

    def basket(self, x: float, y: float, fruit: str, k: float = 1) -> None:
        """A woven basket full of fruit, its middle at x."""
        self.c.merge([oval(x + dx * k, y - (96 + up) * k, 30 * k) for dx, up in
                      ((-62, 0), (-22, 14), (22, 14), (62, 0), (0, 34))], fruit, (-4, -4), 4.6)
        self.s(poly([(x - 100 * k, y - 96 * k), (x + 100 * k, y - 96 * k), (x + 74 * k, y), (x - 74 * k, y)]),
               "#CFA468",
               (-8, 0))
        for dy in (64, 34):
            self.stroke([(x - 88 * k, y - dy * k), (x + 88 * k, y - dy * k)], 4)

    # -------------------------------------------------------- nature and vehicles
    def cloud(self, x: float, y: float, k: float = 1) -> None:
        self.c.merge([oval(x + dx * k, y + dy * k, r * k, r * k * .8) for dx, dy, r in
                      ((-64, 8, 38), (-20, -14, 48), (34, -8, 44), (76, 12, 32))]
                     + [box(x - 90 * k, y + 2 * k, x + 98 * k, y + 38 * k, 17 * k)], WHITE, None, 4.4)

    def hills(self, spans, tones=("#8FB39A", "#9DBFA6"), y: float = 0) -> None:
        """Hills behind everything, each (middle, width, height) with the first two as shares of the picture."""
        y = y or self.floor
        for k, (cx, w, h) in enumerate(spans):
            a, b, m = self.at(cx - w / 2), self.at(cx + w / 2), self.at(cx)
            d = max(40, (b - a) * .07)                      # any closer together, and the curve loops at the top
            self.s(spline([(a - 80, y + 30), (a, y - h * .34), (m - d, y - h), (m + d, y - h), (b, y - h * .34),
                           (b + 80, y + 30)], 10), tones[k % 2])

    def tree(self, x: float, y: float, k: float = 1, colour: str = LEAF) -> None:
        self.s(tube([(x, y), (x + 2, y - 120 * k)], 28 * k, 20 * k), WOOD_DARK)
        self.c.merge([oval(x + dx * k, y + dy * k, r * k) for dx, dy, r in
                      ((-58, -150, 56), (54, -156, 58), (0, -216, 66), (0, -140, 50))], colour, (-9, -9), L)

    def bush(self, x: float, y: float, k: float = 1) -> None:
        self.c.merge([oval(x + dx * k, y + dy * k, r * k) for dx, dy,
                      r in ((-50, -32, 38), (0, -52, 48), (52, -32, 38))]
                     + [box(x - 86 * k, y - 40 * k, x + 88 * k, y, 18 * k)], LEAF, (-7, -7), L)

    def palm(self, x: float, y: float, k: float = 1) -> None:
        top = (x + 46 * k, y - 330 * k)
        self.s(tube([(x, y), (x + 6 * k, y - 160 * k), top], 30 * k, 18 * k), WOOD_DARK)
        for a, length in ((200, 170), (160, 150), (236, 130), (-20, 170), (20, 150), (-58, 130), (90, 60)):
            t = np.deg2rad(a)
            tip = (top[0] + np.cos(t) * length * k, top[1] - np.sin(t) * length * k * .7 + 46 * k)
            bend = ((top[0] + tip[0]) / 2, (top[1] + tip[1]) / 2 - 46 * k)
            self.s(spline([top, bend, tip, (bend[0], bend[1] + 34 * k)], 10), LEAF, width=4.6)
        for dx in (-13, 13):
            self.s(oval(top[0] + dx * k, top[1] + 12 * k, 13 * k), "#9A6A3C", width=4)

    def tufts(self, spans) -> None:
        for t, dy in spans:
            x = self.at(t)
            for dx in (-16, -5, 6, 17):
                self.c.line([(x + dx * .5, self.floor + dy), (x + dx, self.floor + dy - 44)], 5, (2, 8), False,
                            "#4F7F4A")

    def ripples(self, spans) -> None:
        for t, dy in spans:
            x = self.at(t)
            self.c.line([(x - 40, self.floor + dy), (x, self.floor + dy - 8), (x + 44, self.floor + dy)], 5.5,
                        colour=WHITE)

    def hut(self, x: float, y: float) -> None:
        """A small thatched hut on posts."""
        for dx in (26, 110, 194):
            self.rect(x + dx, y - 86, 16, 86, WOOD_DARK, 3, width=4.6)
        self.rect(x + 16, y - 206, 204, 124, "#DDBB84", 4, (-8, 0))
        self.rect(x + 92, y - 176, 54, 92, WOOD_DARK, 3, width=4.6)
        self.s(poly([(x - 26, y - 192), (x + 60, y - 316), (x + 176, y - 316), (x + 262, y - 192)]), "#B9925A",
               (-8, -8))
        for q in (30, 80, 130, 180):
            self.stroke([(x + 30 + q * .8, y - 300), (x + q * 1.1, y - 208)], 4)

    def boat(self, x: float, y: float, k: float = 1, colour: str = "#B9795A") -> None:
        """A small outrigger boat with its middle at x."""
        def at(pts):
            return place(pts, x, y, k)

        self.s(tube(at([(-150, 44), (170, 44)]), 13 * k, 13 * k), WOOD, width=4.6)
        for dx in (-80, 90):
            self.s(tube(at([(dx, -6), (dx * 1.1, 44)]), 10 * k, 10 * k), WOOD, width=4.2)
        self.s(at(spline([(-200, -46), (-140, -20), (0, -14), (150, -20), (216, -50), (160, 22), (0, 34), (-146, 22)],
                         10)), colour, (-6, -8))
        self.c.line(at([(-160, -4), (0, 8), (170, -6)]), 5, (12, 14), colour=CREAM)

    def ship(self, x: float, y: float, k: float = 1) -> None:
        """A cargo ship with its left end at x, floating on y."""
        def at(pts):
            return place(pts, x, y, k)

        def deck(x0, y0, w, h, colour, r=3):
            self.s(at(box(x0, y0, x0 + w, y0 + h, r)), colour, (-5, 0), 4.8)

        deck(300, -300, 130, 190, WHITE, 6)
        for dy in (-276, -216):
            for dx in (318, 372):
                deck(dx, dy, 36, 34, GLASS, 5)
        for n, (dx, dy) in enumerate(((30, 186), (116, 186), (202, 186), (74, 252), (160, 252))):
            deck(dx, -dy, 82, 64, ("#C8876B", "#8FA876", "#E3C58B", "#7FB5AE", "#8FA0B8")[n])
        self.s(at(spline([(0, -134), (60, -122), (400, -122), (500, -140), (450, -10), (380, 14), (90, 14), (30, -20)],
                         10)), "#5D7387", (-8, -12))
        self.c.line(at([(30, -66), (240, -60), (462, -70)]), 5, (10, 14), colour=CREAM)

    def crane(self, x: float, y: float) -> None:
        """A harbour crane with its left leg at x."""
        tone = "#D9935A"
        for dx in (0, 170):
            self.s(tube([(x + dx, y), (x + dx, y - 480)], 24, 24), tone)
        for k in range(3):
            self.c.line([(x + 8, y - 40 - k * 150), (x + 162, y - 170 - k * 150)], 9, (2, 2), smooth=False)
        self.rect(x - 330, y - 520, 560, 42, tone, 5, (0, -8))
        self.rect(x + 60, y - 478, 70, 66, DARK, 8)
        self.stroke([(x - 230, y - 480), (x - 230, y - 384)])
        self.rect(x - 290, y - 386, 120, 70, "#C8876B", 4, (-5, -5))

    def containers(self, x: float, y: float, rows: tuple[int, ...]) -> None:
        """A pile of containers: how many are in each row, from the ground up."""
        n = 0
        for r, count in enumerate(rows):
            for k in range(count):
                xx, yy = x + k * 152 + r * 60, y - 84 * (r + 1)
                tones = ("#7FB5AE", "#E3C58B", "#C8876B", "#8FA876", "#8FA0B8")
                self.rect(xx, yy, 148, 84, tones[(n + self.scheme) % 5], 3, (-5, -4))
                for q in (37, 74, 111):
                    self.stroke([(xx + q, yy + 14), (xx + q, yy + 70)], 4)
                n += 1

    def truck(self, x: float, y: float, load: str = "#8FA0B8", flip: bool = False) -> None:
        """A plain delivery truck, 470 wide, its left end at x."""
        def at(pts):
            P = np.asarray(pts, np.float32)
            return P * [-1 if flip else 1, 1] + [x + (470 if flip else 0), y]

        self.s(at(box(0, -270, 300, -60, 8)), load, (-10, -8))
        for q in (75, 150, 225):
            self.stroke(at([(q, -250), (q, -80)]), 4)
        self.s(at(spline([(306, -60), (306, -210), (330, -226), (398, -224), (424, -150), (464, -134), (468, -60)], 8)),
               "#EFE4C8", (-8, 0))
        self.s(at(poly([(334, -200), (388, -200), (408, -146), (334, -146)])), GLASS, width=4.6)
        for q in (80, 380):
            self.s(at(oval(q, -52, 50)), "#3A3636", width=6)
            self.s(at(oval(q, -52, 24)), STEEL, width=4.6)

    def excavator(self, x: float, y: float) -> None:
        tone = "#DDB052"
        self.s(tube([(x + 150, y - 200), (x + 300, y - 410), (x + 360, y - 400)], 46, 36, False), tone, (-5, -5))
        self.s(tube([(x + 352, y - 406), (x + 420, y - 220)], 34, 28), tone, (-5, 0))
        self.s(spline([(x + 392, y - 240), (x + 450, y - 230), (x + 462, y - 140), (x + 400, y - 120),
                       (x + 352, y - 154),
                       (x + 400, y - 170)], 8), STEEL, (-5, -5))
        self.rect(x - 40, y - 250, 250, 160, tone, 18, (-10, -8))
        self.rect(x + 60, y - 370, 130, 150, tone, 14, (-6, -6))
        self.rect(x + 80, y - 352, 92, 100, GLASS, 8, width=4.8)
        self.rect(x - 60, y - 100, 290, 100, DARK, 48, (-8, -8))
        for xx in (x - 8, x + 56, x + 120, x + 184):
            self.s(oval(xx, y - 50, 26), STEEL, width=4.6)

    def roller(self, x: float, y: float) -> None:
        """A road roller, 470 wide: a tyre at the back, its left end at x, and a wide steel drum in a yoke in front."""
        tone = "#DDB052"
        for xx in (x + 60, x + 216):
            self.s(tube([(xx, y - 390), (xx, y - 200)], 14, 14), DARK, width=4.8)
        self.rect(x + 34, y - 412, 208, 28, tone, 8)
        self.rect(x + 20, y - 226, 250, 120, tone, 20, (-10, -8))
        self.rect(x + 104, y - 300, 72, 84, DARK, 12, width=4.8)
        self.s(oval(x + 96, y - 78, 78), "#3A3636", (-8, -8), 6.5)
        self.s(oval(x + 96, y - 78, 36), STEEL, width=4.8)
        self.rect(x + 250, y - 124, 220, 176 - 52, STEEL, 34, (-10, -12))                  # the drum, seen side on
        for dy in (96, 62, 30):
            self.stroke([(x + 268, y - dy), (x + 452, y - dy)], 4)
        self.s(spline([(x + 244, y - 208), (x + 330, y - 214), (x + 392, y - 190), (x + 392, y - 70), (x + 336, y - 70),
                       (x + 334, y - 160), (x + 246, y - 160)], 6), tone, (-5, 0))
        self.s(oval(x + 364, y - 72, 15), DARK, width=4.6)

    def cone(self, x: float, y: float) -> None:
        self.s(poly([(x - 20, y - 124), (x + 20, y - 124), (x + 48, y - 12), (x - 48, y - 12)]), "#E9703C", (-6, 0))
        self.s(poly([(x - 30, y - 84), (x + 30, y - 84), (x + 39, y - 48), (x - 39, y - 48)]), WHITE, width=4.4)
        self.rect(x - 66, y - 18, 132, 20, "#E9703C")

    def barrier(self, x: float, y: float, w: float) -> None:
        for xx in (x + 30, x + w - 30):
            self.s(tube([(xx, y - 170), (xx, y)], 16, 16), STEEL)
        self.rect(x, y - 140, w, 56, WHITE)
        for xx in np.arange(x + 12, x + w - 40, 76):
            self.c.dab(poly([(xx + 22, y - 135), (xx + 56, y - 135), (xx + 34, y - 89), (xx, y - 89)]), "#D9603C")

    def mound(self, x: float, y: float, w: float, h: float, colour: str = "#A58D6B") -> None:
        """A pile of sand or soil with its left end at x."""
        self.s(spline([(x, y), (x + w * .24, y - h * .62), (x + w * .5, y - h), (x + w * .78, y - h * .55), (x + w, y)],
                      10), colour, (-8, -10))

    def pipes(self, x: float, y: float) -> None:
        """Big concrete pipes, seen from the end."""
        for dx, dy in ((0, 0), (170, 0), (85, 146)):
            self.s(oval(x + 85 + dx, y - 84 - dy, 84), "#BFB8AA", (-9, -9))
            self.s(oval(x + 85 + dx, y - 84 - dy, 54), "#5B5A5C", width=5)

    def park_bench(self, x: float, y: float) -> None:
        for xx in (x + 30, x + 240):
            self.s(tube([(xx, y - 180), (xx, y)], 15, 15), DARK, width=4.6)
        for yy in (y - 190, y - 144):
            self.rect(x, yy, 270, 32, WOOD)
        self.rect(x - 10, y - 92, 290, 28, WOOD)

    def steps(self, mid: float, y: float, half: float, n: int = 3, rise: float = 28, colour: str = "#E9DFC6") -> None:
        """Steps that widen towards the viewer, the top one starting at y."""
        for i in range(n):
            self.rect(mid - half - i * 30, y + i * rise, (half + i * 30) * 2, rise + 4, colour, 3, (0, -6))

    def burst(self, x: float, y: float, r: float, colour: str) -> None:
        """A distant firework high in the sky."""
        for a in range(0, 360, 30):
            t = np.deg2rad(a + (15 if int(r) % 2 else 0))
            q = r if a % 60 else r * .74
            self.c.line([(x + np.cos(t) * r * .28, y + np.sin(t) * r * .28), (x + np.cos(t) * q, y + np.sin(t) * q)], 7,
                        (12, 4), False, colour)
            self.c.dab(oval(x + np.cos(t) * q * 1.1, y + np.sin(t) * q * 1.1, 6), "#FFF6D8")
