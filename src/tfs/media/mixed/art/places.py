"""Places to put behind the cast, and the furniture that stands in front of it.

Every place has three layouts (a, b, c) with different furniture, views and foreground, not only other colours. Each
one can be a picture card or a frame that fills the screen, upright or wide. The middle of the floor stays clear for
people. `f` is where the floor meets the wall, `y` is where hanging things start, and `s.near(t)` is a spot on the
floor: 0 at the wall, 1 at the bottom edge.

Public buildings and halls (NEUTRAL) only use neutral colours, so none of them can look like a party's.
"""
from __future__ import annotations

from typing import Callable

import numpy as np

from .ink import TEAL, WHITE, Ink, box, darker, oval, poly, spline, subseed, tube
from .stage import (BRASS, CONCRETE, DARK, GRASS, PANEL, ROAD, STEEL, STONE, WATER, WOOD, WOOD_DARK, Stage, spots)

SIZES = {("card", "tall"): (1060, 1120), ("card", "wide"): (1780, 940), ("frame", "tall"): (1104, 1964),
         ("frame", "wide"): (1964, 1106)}                # a frame covers the screen, plus 2% for a camera push
DESKS = {"tall": (1300, 640), "wide": (2100, 560)}
LAYOUTS = ("a", "b", "c")
SCHEMES = 60                                    # enough for every mix of 3, 4 and 5 colours
NEUTRAL = ("court", "session_hall", "city_hall")
PLAIN_WALL, PLAIN_SKY = "#E6DDCB", "#E4E6E1"
PLACES: dict[str, tuple[Callable[[Stage], None], str]] = {}


def scene(name: str, what: str):
    def add(fn):
        PLACES[name] = (fn, what)
        return fn
    return add


# ------------------------------------------------------------ indoors
@scene("counter", "service hall: a row of glass windows, a low desk with a waiting area, or one corner window")
def _counter(s: Stage) -> None:
    f, y = s.floor, s.y0
    if s.layout == 0:
        s.room("#D9C7A6", "tiles")
        s.glass_windows(s.x0 + 30, s.x1 - s.x0 - 60, y + 180, f - 190)
        s.counter(s.x0 + 8, f - 180, s.x1 - s.x0 - 16, 184)
        s.queue(s.at(.10), s.near(.62), 3 if s.wide else 2)
        s.plant(s.at(.91), s.near(.78), 1.1)
    elif s.layout == 1:
        s.room("#C9CFC4", "", "#E6DDCB")
        s.window(s.at(.06), y + 110, 330, 250, view="city")
        s.clock(s.at(.48), y + 140)
        s.seats(s.at(.04), f + 30, 5 if s.wide else 3)
        s.counter(s.at(.56), f - 150, s.x1 - s.at(.56) - 8, 190, "#A9B7AE")
        s.computer(s.at(.72), f - 166)
        s.papers(s.at(.86), f - 168)
        s.wall_shelf(s.at(.62), y + 230, s.x1 - s.at(.62) - 40, "files")
        if s.wide:
            s.plant(s.at(.46), f + 40, 1.2)
    else:
        s.room("#CBB795", "planks", "#CFE0DA")
        s.door(s.at(.05), 180, 400, "#8FA59C", True)
        s.notes(s.at(.32), y + 120, 260, 190)
        s.rect(s.at(.62), f - 420, s.x1 - s.at(.62) - 6, 424, "#B99A74", 4)
        s.glass_windows(s.at(.63), s.x1 - s.at(.63) - 20, f - 320, f - 130, 360)
        s.rect(s.at(.60), f - 136, s.x1 - s.at(.60) - 4, 28, WOOD)
        s.queue(s.at(.52), s.near(.5), 2, 110)
        s.plant(s.at(.28), f + 20, 1.15)
        if s.wide:
            s.seats(s.at(.31), f + 30, 2)


@scene("office", "office: a desk by the window, an archive wall, or a meeting room")
def _office(s: Stage) -> None:
    f, y = s.floor, s.y0
    if s.layout == 0:
        s.room("#CDBB9A", "planks")
        s.window(s.at(.08), y + 110, 300, 250, view="city")
        s.clock(s.at(.34 if s.wide else .5), y + 150)
        s.notes(s.at(.42 if s.wide else .62), y + 110)
        for i in range(3 if s.wide else 1):
            s.cabinet(s.at(.87) - 62 - i * 170, f + 12)
        x = s.at(.07)
        s.desk(x, f - 110, 420, 190)
        s.computer(x + 195, f - 124)
        s.papers(x + 310, f - 126)
    elif s.layout == 1:
        s.room("#B9A88C", "tiles", "#DCE3CC")
        for k in range(2 if s.wide else 1):
            s.bookcase(s.at(.04) + k * 370, f + 8, 350, 4 if not s.wide else 3, "files")
        s.window(s.at(.56 if s.wide else .62), y + 70, 300, 200)
        x = s.at(.56)
        s.desk(x, f - 80, 400 if not s.wide else 560, 170, "#B9C1B4")
        s.computer(x + 150, f - 94)
        s.papers(x + 280, f - 96)
        if s.wide:
            s.plant(s.at(.95), f + 50, 1.2)
    else:
        s.room("#C9C0B0", "rug", "#D6DCE8")
        s.board(s.at(.30), y + 80, (s.x1 - s.x0) * .44, 270, WHITE)
        s.plant(s.at(.10), f + 24, 1.3)
        s.clock(s.at(.88), y + 150)
        for t in (.16, .30, .70, .84):
            s.chair(s.at(t), f + 64, "#8FA59C", .95)
        s.table(s.at(.10), f + 120, (s.x1 - s.x0) * .80, 150, "#C9A77F")
        s.papers(s.at(.20), f - 42)
        s.papers(s.at(.72), f - 42)


@scene("home", "home: a living room with a fan, a sunny room with slatted windows, or a small room with a television")
def _home(s: Stage) -> None:
    f, y = s.floor, s.y0
    if s.layout == 0:
        s.room("#B98A5E", "planks")
        x = s.at(.32)
        s.window(x, y + 120, 320, 250, "#F7F0DC")
        s.curtains(x, y + 96, 320, 330, "#D99A6C")
        s.picture(s.at(.80 if not s.wide else .70), y + (110 if not s.wide else 130), 130, 150, "#7FB5AE")
        s.sofa(s.at(.05), f + 62, 500 if not s.wide else 640)
        s.fan(s.at(.90), f + 50)
        if s.wide:
            s.picture(s.at(.59), y + 160, 150, 110, "#E3C58B")
    elif s.layout == 1:
        s.room("#D6C3A2", "tiles", "#DCE3CC")
        for t in ((.05, .60) if not s.wide else (.04, .42, .74)):
            s.louvres(s.at(t), y + 90, 310, 240)
        s.chair(s.at(.52), f + 64)
        s.chair(s.at(.93), f + 64)
        s.table(s.at(.52), f + 76, (s.x1 - s.x0) * .41, 150)
        s.basket(s.at(.72), f - 88, "#E3B04A", .62)
        s.bookcase(s.at(.18 if not s.wide else .24), f + 10, 230, 2)
        s.plant(s.at(.09), f + 50, 1.35)
    else:
        s.room("#C9B59A", "rug", "#CFE0DA")
        s.television(s.at(.56 if not s.wide else .58), f + 20)
        s.wall_shelf(s.at(.56 if not s.wide else .58), y + 170, 380, "books")
        s.sofa(s.at(.03), f + 80, 340, "#B98F86")
        s.floor_lamp(s.at(.47 if not s.wide else .50), f + 20)
        s.picture(s.at(.08), y + 130, 220, 150, "#8FA876")
        if s.wide:
            s.window(s.at(.27), y + 90, 260, 240)
            s.plant(s.at(.90), f + 40, 1.3)


@scene("kitchen", "home kitchen: a long counter and fridge, a stove corner, or a table by an open window")
def _kitchen(s: Stage) -> None:
    f, y = s.floor, s.y0
    if s.layout == 0:
        s.room("#D9C7A6", "tiles")
        s.window(s.at(.28), y + 70, 290, 200)
        s.fridge(s.at(.97) - 210, f + 14)
        s.sink(s.at(.03), f + 12, s.at(.97) - 250 - s.at(.03))
        if s.wide:
            s.wall_shelf(s.at(.54), y + 220, 420, "jars")
            s.wall_shelf(s.at(.04), y + 220, 340, "jars")
    elif s.layout == 1:
        s.room("#B9AE9A", "planks", "#CFE0DA")
        s.wall_shelf(s.at(.05), y + 180, 400, "jars")
        s.louvres(s.at(.60), y + 90, 310, 210)
        s.sink(s.at(.05) + 290, f + 14, 350 if not s.wide else 640)
        s.stove(s.at(.05), f + 14)
        s.basket(s.at(.87 if not s.wide else .70), f + 60, "#C9564A", .8)
        if s.wide:
            s.fridge(s.at(.97) - 210, f + 14)
    else:
        s.room("#C9A77F", "tiles", "#F3E3B8")
        s.window(s.at(.60 if not s.wide else .43), y + 80, 320, 240, "#F7F0DC")
        s.bookcase(s.at(.03), f + 8, 250, 3, "files")
        for t in (.60, .92):
            s.chair(s.at(t), f + 80, "#8FA59C")
        s.table(s.at(.58), f + 92, (s.x1 - s.x0) * .36, 150, "#D9B98C")
        s.basket(s.at(.76), f - 72, "#E3B04A", .7)
        if s.wide:
            s.stove(s.at(.20), f + 14)
            s.pendant(s.at(.76), s.top + 4, 120)


@scene("classroom", "classroom: a green board and desks, a reading corner, or a science room")
def _classroom(s: Stage) -> None:
    f, y = s.floor, s.y0
    if s.layout == 0:
        s.room("#C9A77A", "planks")
        s.board(s.at(.06 if not s.wide else .27), y + 100, (s.x1 - s.x0) * (.60 if not s.wide else .46), 280)
        s.louvres(s.at(.71 if not s.wide else .79), y + 120, 250 if not s.wide else 300, 250)
        if s.wide:
            s.louvres(s.at(.04), y + 120, 300, 250)
        for i, x in enumerate(spots(s.x0 + 8, s.x1 - 8, 64)):
            s.s(poly([(x - 26, y + 22), (x + 26, y + 22), (x, y + 76)]),
                ("#D9A07A", "#8FA876", "#7FB5AE", "#C9A7B4")[i % 4], width=4)
        s.desk(s.at(.36), f - 96, (s.x1 - s.x0) * .28, 110)
        s.basket(s.at(.58), f - 112, "#C9564A", .34)
        s.papers(s.at(.39), f - 112)
        for row, (yy, k) in enumerate(((f + 90, .8), (min(f + 262, s.y1 - 26), 1.0))):
            half = 112 * k
            xs = [s.x0 + half + 18, s.x1 - half - 18]
            if s.wide:
                xs += [s.x0 + half * 3.6, s.x1 - half * 3.6]
            for i, x in enumerate(xs):
                s.chair(x, yy - 24, WOOD, k * .9)
                s.table(x - half, yy, half * 2, 104 * k, "#D9B98C")
                s.rect(x - 40 * k, yy - 138 * k, 76 * k, 22 * k, (TEAL, "#C8876B", "#8A7F9C", "#8FA876")[(i + row) % 4],
                       4, width=4.4)
    elif s.layout == 1:
        s.room("#B9C0A8", "rug", "#F3E3B8")
        for k in range(2 if s.wide else 1):
            s.bookcase(s.at(.03) + k * 340, f + 8, 320, 3)
        s.window(s.at(.66 if not s.wide else .72), y + 90, 290, 250)
        s.notes(s.at(.40 if not s.wide else .50), y + 90, 220, 170)
        s.plant(s.at(.47 if not s.wide else .55), f + 24, 1.1)
        s.chair(s.at(.92), f + 60, "#8FA59C", .8)
        s.table(s.at(.62), f + 74, (s.x1 - s.x0) * .30, 120, "#C9A77F")
        s.papers(s.at(.68), f - 58)
        for k, t in enumerate((.13, .87) if not s.wide else (.10, .24, .76, .90)):
            s.s(oval(s.at(t), f + 186, 84, 34), darker(("#C8876B", "#7FB5AE", "#8A7F9C", "#E3C58B")[k % 4], .86))
            s.s(oval(s.at(t), f + 168, 84, 30), ("#C8876B", "#7FB5AE", "#8A7F9C", "#E3C58B")[k % 4])
            s.s(oval(s.at(t), f + 168, 8, 5), WOOD_DARK, width=4)
    else:
        s.room("#CBD0CC", "tiles", "#CFE0DA")
        s.board(s.at(.31), y + 90, (s.x1 - s.x0) * .42, 260, WHITE)
        s.wall_shelf(s.at(.02), y + 260, (s.x1 - s.x0) * .25, "jars")
        s.clock(s.at(.87), y + 150)
        for a, b in ((.02, .33), (.67, .98)):
            x, w = s.at(a), s.at(b) - s.at(a)
            s.desk(x, f - 60, w, 170, "#C2B59C")
            for k, xx in enumerate(spots(x + 20, x + w - 20, 110)):
                s.s(poly([(xx - 12, f - 156), (xx + 12, f - 156), (xx + 12, f - 124), (xx + 36, f - 78),
                          (xx - 36, f - 78), (xx - 12, f - 124)]), "#E6F1F1", width=4.6)
                s.c.dab(poly([(xx - 22, f - 102), (xx + 22, f - 102), (xx + 33, f - 81), (xx - 33, f - 81)]),
                        ("#7FB5AE", "#C9A7B4", "#E3C58B")[k % 3])
            for xx in spots(x + 20, x + w - 20, 150):
                s.chair(xx, f + 214, "#8FA59C", .66)


@scene("hospital", "inside a hospital: one bed, a ward with two beds, or a waiting area")
def _hospital(s: Stage) -> None:
    f, y = s.floor, s.y0
    if s.layout == 0:
        s.room("#B9D0CC")
        s.window(s.at(.36), y + 90, 300, 220)
        s.screen(s.x0 + 34, y + 50, (s.x1 - s.x0) * .25, f - y - 190)
        s.monitor(s.at(.75), y + 110)
        w = 560 if not s.wide else 680
        s.bed(s.at(.05), f + 104, w)
        s.drip(s.at(.05) + w + 66, f + 92)
        if s.wide:
            s.seats(s.at(.74), f + 50, 2)
    elif s.layout == 1:
        s.room("#C9CFC4", "tiles", "#E6DDCB")
        s.louvres(s.mid - 140, y + 90, 280, 210)
        for side, colour in enumerate(("#A9C4D0", "#B9CBB0")):
            w = (s.x1 - s.x0) * .40
            x = s.at(.02) if not side else s.at(.98) - w
            s.screen(x + (14 if not side else w - 164), y + 50, 150, f - y - 150, colour)
            s.bed(x, f + 90, w, colour)
        s.drip(s.mid, f + 70)
    else:
        s.room("#CBD6D2", "tiles", "#D6DCE8")
        s.door(s.at(.70 if not s.wide else .78), 220, 410, "#9CC0BA", True)
        s.clock(s.at(.52), y + 130)
        s.notes(s.at(.06), y + 90, 250, 190)
        s.seats(s.at(.04), f + 34, 3 if not s.wide else 6, "#8FB5AE")
        s.wheelchair(s.at(.58 if not s.wide else .68), f + 110)
        s.plant(s.at(.95), f + 60, 1.1)
        if s.wide:
            s.window(s.at(.28), y + 80, 300, 220, view="city")


@scene("court", "courtroom: a raised bench with columns, a side view with a witness stand, or rows of benches")
def _court(s: Stage) -> None:
    f, y = s.floor, s.y0
    wall = ("#E6DDCB", "#DAD5C8", "#E0D3BE")[s.layout]
    if s.layout == 0:
        s.room("#B59B80", "", wall)
        for x in spots(s.x0, s.x1, 250 if s.wide else 300):
            s.column(x - 24, y + 30, f, 48)
        w = 620 if not s.wide else 860
        s.high_chair(s.mid, f - 230, 270, 184)
        s.counter(s.mid - w / 2 + 80, f - 250, w - 160, 260)
        s.counter(s.mid - w / 2, f - 150, w, 176, PANEL)
        for a, b in ((.015, .22), (.78, .985)):
            s.rail(s.at(a), s.at(b), f + 210)
    elif s.layout == 1:
        s.room("#A9978A", "tiles", wall)
        s.rect(s.x0 + 5, f - 330, s.x1 - s.x0 - 10, 312, "#BFA181", 2)
        for x in spots(s.x0 + 20, s.x1 - 20, 170):
            s.c.outline(box(x - 70, f - 300, x + 70, f - 50, 5), 4.4)
        s.clock(s.at(.20), y + 130)
        s.high_chair(s.at(.76), f - 220, 270)
        s.counter(s.at(.54), f - 240, s.x1 - s.at(.54) - 8, 270)
        s.microphone(s.at(.66), f - 256)
        s.counter(s.at(.06), f - 130, 270, 180, "#A8764C")
        s.microphone(s.at(.06) + 130, f - 146, 8)
        if s.wide:
            s.window(s.at(.36), y + 50, 240, 190, view="city")
            s.plant(s.at(.36), f + 30, 1.2, "#8F8A80")
    else:
        s.room("#B9A58C", "planks", wall)
        for t in (.06, .72):
            s.window(s.at(t), y + 70, (s.x1 - s.x0) * .22, 260, "#F7F0DC", "city")
        s.high_chair(s.mid, f - 170, 250, 160)
        s.counter(s.mid - 240, f - 180, 480, 190)
        for k in (0, 1):
            w = (s.x1 - s.x0) * (.25 + .04 * k)
            for x in (s.x0 + 16, s.x1 - 16 - w):
                s.pew(x, f + 150 + k * 104, w)


@scene("session_hall", "session hall: a rostrum with curved desks, a committee table, or a public gallery")
def _session(s: Stage) -> None:
    f, y = s.floor, s.y0
    tones = (("#B4AA9B", "#A29888"), ("#A9ADA8", "#979B96"), ("#C2B49E", "#B0A28C"))[s.layout]
    if s.layout == 0:
        s.room("#A99684", "", PLAIN_WALL)
        s.drapes(s.x0 + 4, s.x1 - s.x0 - 8, y + 40, f - 20, tones)
        s.swags(s.x0 + 8, s.x1 - s.x0 - 16, y + 12, "#E3D6BC")
        s.high_chair(s.mid, f - 220, 230, 160)
        s.desk(s.mid - 230, f - 250, 460, 260, PANEL)
        s.desk(s.mid - 130, f - 160, 260, 180, "#C29064")
        for dx in (-60, 60):
            s.microphone(s.mid + dx, f - 178, -dx * .3)
        for row, bend in enumerate((44, 60)):
            for sd in (-1, 1):
                s.curved_desk(s.mid + sd * (190 - row * 30), (s.x1 if sd > 0 else s.x0) - sd * 14,
                              f + 66 + row * 132, bend)
    elif s.layout == 1:
        s.room("#B9AA94", "tiles", "#E0D8C8")
        for t in (.06, .72):
            s.window(s.at(t), y + 80, (s.x1 - s.x0) * .22, 240, "#F7F0DC", "city")
        s.drapes(s.at(.36), s.at(.64) - s.at(.36), y + 50, f - 20, tones)
        n = 5 if s.wide else 3
        for k in range(n):
            s.high_chair(s.at(.5 + (k - (n - 1) / 2) * (.16 if s.wide else .26)), f - 110, 190, 130)
        s.counter(s.at(.06), f - 120, (s.x1 - s.x0) * .88, 220)
        for x in spots(s.at(.08), s.at(.92), 250):
            s.microphone(x, f - 136)
    else:
        s.room("#A8A097", "rug", "#DAD5C8")
        for x in spots(s.x0, s.x1, 310):
            s.column(x - 22, y + 20, f - 250)
        s.rect(s.x0 + 5, f - 262, s.x1 - s.x0 - 10, 262, "#BFA181", 2)
        s.rail(s.x0 + 14, s.x1 - 14, f - 250)
        s.rect(s.mid - 150, f - 190, 300, 210, PANEL, 8, (-10, -8))
        s.rect(s.mid - 180, f - 214, 360, 36, WOOD, 8)
        for dx in (-50, 50):
            s.microphone(s.mid + dx, f - 216, -dx * .3)
        for a, b in ((.02, .29), (.71, .98)):
            s.desk(s.at(a), f - 20, s.at(b) - s.at(a), 170, "#A8764C")
            s.microphone(s.at((a + b) / 2) + 30, f - 36)
            s.papers(s.at(a) + 30, f - 36)


# ------------------------------------------------------------ streets and public places
def _row(s: Stage, kinds: tuple[str, ...], lit: bool = False) -> list[float]:
    """A row of low homes and small shopfronts, from one side of the picture to the other. Says where each one ends, as
    a share of the picture, so nothing has to stand in front of a window or a door."""
    a, b = s.x0 - (10 if s.full else -6), s.x1 + (20 if s.full else -6)
    parts = np.cumsum([0, *((1.08, .90, 1.02)[i % 3] for i in range(max(3, round((b - a) / 330))))])
    edges = a + (b - a) * parts / parts[-1]
    for i, (x, end) in enumerate(zip(edges, edges[1:])):
        s.home(x, end - x, kinds[i % len(kinds)], s.scheme + i, lit)
        if kinds[i % len(kinds)] != "store" and not lit:                     # between its window and its door
            s.plant(x + (end - x) * .60, s.floor + 44, .5, CONCRETE[(i + s.scheme) % len(CONCRETE)])
    return [float((x - s.x0) / (s.x1 - s.x0)) for x in edges[1:-1]]


@scene("street", "street in a Philippine town: a row of low homes with a small shopfront, a lane of homes behind low "
       "walls, or a corner with a crossing and a waiting shed")
def _street(s: Stage) -> None:
    f, y = s.floor, s.y0
    if s.layout == 0:
        s.outside("#D3CDBF")
        s.cloud(s.at(.2), y + 90, .9)
        s.cloud(s.at(.78), y + 70, .8)
        ends = _row(s, ("two", "store", "one"))
        s.ground(f + 84, ROAD)
        s.dashes(f + 194)
        s.power_line((ends[-1],) if not s.wide else (ends[0], ends[-1]), f + 66, 540)
    elif s.layout == 1:
        s.outside("#C3C29B")
        s.hills(((.3, .6, 250), (.85, .5, 310)))
        s.cloud(s.at(.62), y + 90)
        s.palm(s.at(.38 if not s.wide else .445), f + 8, .9)
        homes = [(.03, 290, "one"), (.67, 290, "two")]
        if s.wide:
            homes = [(.02, 300, "one"), (.22, 290, "two"), (.60, 290, "one"), (.80, 300, "two")]
        for i, (t, w, kind) in enumerate(homes):
            s.home(s.at(t), w, kind, s.scheme + i * 2)
        s.bush(s.at(.60 if not s.wide else .57), f + 12, .7)
        s.s(poly([(s.mid - 70, f + 8), (s.mid + 70, f + 8), (s.mid + 310, s.y1 - 8), (s.mid - 310, s.y1 - 8)]),
            "#C4BFB3")
        for q in (.30, .64):                                                 # joints in the concrete
            half, yy = 70 + 240 * q, f + 8 + (s.y1 - f - 16) * q
            s.stroke([(s.mid - half + 6, yy), (s.mid + half - 6, yy)], 3.6)
        gap = 130 if not s.wide else 170
        s.low_wall(s.x0 - 20, s.mid - gap - 60, f + 62, CONCRETE[s.scheme % len(CONCRETE)])
        s.low_wall(s.mid + gap + 60, s.x1 + 20, f + 62, CONCRETE[(s.scheme + 2) % len(CONCRETE)])
        s.power_line((.635,) if not s.wide else (.407, .786), f + 40, 560)
        s.plant(s.at(.09), f + 190, 1.1)
        s.plant(s.at(.92), f + 190, 1.1)
    else:
        s.outside("#D6D0C2")
        s.cloud(s.at(.34), y + 90, .9)
        blocks = ((-.01, 1), (.25, 2), (.50, 1), (.75, 2)) if not s.wide else (
            (-.005, 2), (.16, 1), (.32, 2), (.50, 1), (.66, 2), (.83, 1))
        for k, (t, floors) in enumerate(blocks):
            s.low_block(s.at(t), (s.x1 - s.x0) * (.245 if not s.wide else .155), floors, k + s.scheme)
        s.waiting_shed(s.at(.04), f + 56, 350 if not s.wide else 420)
        s.ground(f + 90, ROAD)
        s.crossing(f + 104, 6)
        s.power_line((.742,) if not s.wide else (.325, .66), f + 74, 600)
        s.tree(s.at(.90), f + 70, 1.1)


@scene("night_street",
       "quiet New Year's Eve street with distant fireworks: homes, low shopfronts or a view of the town")
def _night(s: Stage) -> None:
    f, y = s.floor, s.y0
    s.outside("#6B6A70", "#33405E")
    rng = np.random.default_rng(11 + s.layout)
    for x, yy in zip(rng.uniform(s.x0 + 30, s.x1 - 30, 34), rng.uniform(s.top + 30, f - 330, 34)):
        s.c.dab(oval(x, yy, 4), "#F4ECCB")
    fire = ("#F3CF7A", "#F0A58F", "#A9D5CF", "#D8B5DE")
    high = y if s.wide or not s.full else y - 260
    for k, (t, dy, r) in enumerate((((.26, 140, 92), (.70, 120, 76)), ((.18, 150, 72), (.52, 118, 90), (.84, 170, 66)),
                                    ((.36, 130, 92), (.78, 150, 84)))[s.layout]):
        s.burst(s.at(t), high + dy, r, fire[(k + s.scheme) % 4])
    if s.layout == 0:
        homes = [(.04, 270, "#7C7266", "#4D4650"), (.68, 270, "#6B7680", "#47424F")]
        if s.wide:
            homes += [(.40, 290, "#80766F", "#50495A")]
        for t, w, wall, roof in homes:
            s.house(s.at(t), w, 220, wall, roof, True)
        s.tree(s.at(.54 if not s.wide else .31), f + 14, .85, "#46614F")
        for a, b, tone in ((-.02, .30, "#6F6A70"), (.62, 1.02, "#666C78")):          # low walls, with a way through
            s.low_wall(s.at(a), s.at(b), f + 62, tone)
        s.lamp_post(s.at(.36 if not s.wide else .62), f + 70, 400, True)
    elif s.layout == 1:
        ends = _row(s, ("one", "store"), True)
        s.ground(f + 80, "#54565F")
        s.power_line((ends[0],), f + 66, 480, True)                  # high enough to clear the roofs
        s.lamp_post(s.at(ends[-1]), f + 70, 430, True)
    else:
        s.hills(((.2, .6, 200), (.8, .7, 250)), ("#2C3A4B", "#35465A"))
        for k, x in enumerate(spots(s.x0, s.x1, 150)):
            s.building(x - 66, 132, (150, 210, 120, 180)[k % 4], ("#5E6675", "#6F6A70", "#565F6E")[k % 3], "#454B5A", 1,
                       lit=True)
        s.rail(s.x0 + 8, s.x1 - 8, f + 130)
        s.plant(s.at(.08), f + 230, 1.1, "#7C6A60")
        s.park_bench(s.at(.66), f + 236)


@scene("market", "market in the Philippines: tables shaded with plain cloth and a pushcart, a covered market with low "
       "tiled stalls and hanging scales, or a bamboo fruit stand by the road")
def _market(s: Stage) -> None:
    f, y = s.floor, s.y0
    if s.layout == 0:
        s.outside("#C8C0B0")
        s.cloud(s.at(.5), y + 60, .7)
        s.tree(s.at(.5), f - 60, 1.1)
        s.low_wall(s.x0 - 20, s.x1 + 20, f + 4, CONCRETE[s.scheme % len(CONCRETE)])
        goods = (("greens", "tomatoes"), ("eggplants", "onions"), ("squash", "limes"), ("potatoes", "greens"))
        xs = spots(s.x0 + 16, s.x1 - 16, 470)
        w = (s.x1 - s.x0 - 32) / len(xs) - 64
        for i, x in enumerate(xs):
            top = f - 430 + (0, 40)[i % 2]
            for xx in (x - w / 2 + 8, x + w / 2 - 8):
                s.s(tube([(xx, f + 46), (xx, top - 14)], 20, 18), WOOD, width=4.8)
            s.tarp(x - w / 2 - 6, top, w + 12, s.scheme + i)
            for xx in (x - w * .24, x + w * .26):
                s.crate(xx - 62, f + 48, 124, ("#93A873", "#B99668")[i % 2])
            s.table(x - w / 2 + 14, f + 50, w - 28, 140)
            for kind, xx in zip(goods[i % 4], (x - w * .24, x + w * .24)):
                s.tray(xx, f - 100, kind, .82)
        s.basket(s.at(.11), f + 220, "#A97C92", .85)
        s.cart(s.at(.72 if not s.wide else .84), min(s.near(.82), f + 270), ("bananas", "limes"), .78)
    elif s.layout == 1:
        s.room("#B9B4A8", "tiles", "#DDE0D6")
        low = y + (130 if not s.wide else 84)
        s.truss_roof(low)
        n = 2 if not s.wide else 3
        w = (s.x1 - s.x0 - 40) / n
        goods = (("eggplants", "tomatoes", "greens"), ("squash", "onions", "limes"),
                 ("potatoes", "greens", "eggplants"))
        for k in range(n):
            x = s.x0 + 20 + k * w
            s.scale(x + w * (.34 if k % 2 else .66), low + 70, f - 232)
            s.tiled_stall(x + 16, f + 66, w - 32, 150, s.scheme + k)
            for kind, xx in zip(goods[k % 3], spots(x + 24, x + w - 24, (w - 48) / 3)):
                s.produce(xx, f - 92, kind, .78 if not s.wide else .86)
        s.basket(s.at(.10), f + 210, "#B99668", .9)
        s.basket(s.at(.90), f + 210, "#93A873", .9)
    else:
        s.outside("#BFC39A")
        s.hills(((.5, .9, 200),))
        s.palm(s.at(.80 if not s.wide else .56), f + 10, 1.1)
        s.palm(s.at(.95 if not s.wide else .64), f + 22, .85)
        s.fruit_stand(s.at(.06), f + 60, 400 if not s.wide else 560,
                      ("squash", "limes", "eggplants") if not s.wide else ("squash", "limes", "eggplants", "potatoes"))
        if s.wide:
            s.fruit_stand(s.at(.75), f + 60, 360, ("limes", "squash"))
        s.ground(s.near(.70), "#C9BFA9")                                       # the edge of the road
        s.tray(s.at(.86 if not s.wide else .55), f + 130, "bananas", 1)
        s.basket(s.at(.70 if not s.wide else .67), f + 150, ("#93A873", "#B99668", "#A97C92")[s.scheme % 3], .8)


@scene("city_hall", "public building with no flag or seal: a clock tower, a modern block, or an arched hall")
def _city_hall(s: Stage) -> None:
    f, y, cream = s.floor, s.y0, "#EDE4CF"
    s.outside(("#B9BDA4", "#C9C5B8", "#BFB9A6")[s.layout], PLAIN_SKY)
    for t, dy in ((.15, 90), (.86, 70)):
        s.cloud(s.at(t), y + dy, .9)

    def path(half: float, wide: float, top: float) -> None:
        s.s(poly([(s.mid - half, f + top), (s.mid + half, f + top), (s.mid + wide, s.y1 - 8),
                  (s.mid - wide, s.y1 - 8)]), "#D9D0BB")

    if s.layout == 0:
        bw, top = (800 if not s.wide else 1180), f - 310
        x0, x1 = s.mid - bw / 2, s.mid + bw / 2
        s.rect(s.mid - 74, f - 530, 148, 240, cream, 4, (-9, 0))
        s.s(poly([(s.mid - 96, f - 522), (s.mid, f - 580), (s.mid + 96, f - 522)]), "#8F8A80", (-6, -6))
        s.clock(s.mid, f - 468, 40)
        s.rect(x0, top, bw, 310, cream, 2, (-12, 0))
        for x in [*spots(x0 + 10, s.mid - 230, 130), *spots(s.mid + 230, x1 - 10, 130)]:
            for yy in (top + 46, top + 180):
                s.rect(x - 32, yy, 64, 88, "#C9DADB", 20, width=4.6)
        s.rect(x0 - 16, top - 20, bw + 32, 32, STONE)
        s.rect(s.mid - 220, top + 40, 440, 270, "#D9D0BB", 2)
        s.rect(s.mid - 52, f - 190, 104, 190, WOOD_DARK, 8, (-7, 0))
        for dx in (-206, -110, 66, 162):
            s.column(s.mid + dx, top + 46, f)
        s.s(poly([(s.mid - 256, top + 50), (s.mid, top - 92), (s.mid + 256, top + 50)]), "#F7F0DC", (-8, -8))
        path(190, 320, 78)
        s.steps(s.mid, f - 4, 262)
        for t in ((.06, .94) if not s.wide else (.05, .13, .87, .95)):
            s.tree(s.at(t), f + 56, 1.05)
    elif s.layout == 1:
        bw = (s.x1 - s.x0) * .86
        x0 = s.mid - bw / 2
        s.rect(x0, f - 430, bw, 430, "#DAD6CB", 2, (-12, 0))
        for r in range(3):
            s.rect(x0 + 24, f - 406 + r * 92, bw - 48, 60, "#B5CACC", 3, width=4.8)
            n = max(4, round(bw / 96))
            for k in range(1, n):
                x = x0 + 24 + (bw - 48) * k / n
                s.stroke([(x, f - 404 + r * 92), (x, f - 348 + r * 92)], 4)
        s.rect(s.mid - 110, f - 112, 220, 112, "#B5CACC", 3)
        s.stroke([(s.mid, f - 110), (s.mid, f - 4)], 5)
        for dx in (-170, 152):
            s.rect(s.mid + dx, f - 112, 18, 114, "#8F8A80", 2)
        s.rect(s.mid - 190, f - 140, 380, 34, "#8F8A80", 4)
        path(150, 280, 6)
        for t in ((.12, .88) if not s.wide else (.08, .24, .76, .92)):
            s.bush(s.at(t), f + 36, 1.1)
        s.park_bench(s.at(.03), f + 220)
        s.lamp_post(s.at(.82), f + 190, 380)
    else:
        bw = (s.x1 - s.x0) * .88
        x0, n = s.mid - bw / 2, 5 if not s.wide else 9
        s.s(poly([(x0 - 24, f - 330), (x0 + 70, f - 450), (x0 + bw - 70, f - 450), (x0 + bw + 24, f - 330)]), "#A39580",
            (-8, -10))
        s.rect(x0, f - 332, bw, 332, cream, 2, (-12, 0))
        for k in range(n):
            x, w = x0 + bw * (k + .5) / n, bw / n * .62
            arch = [(x + w / 2 * np.cos(t), f - 170 + w / 2 * np.sin(t)) for t in np.linspace(np.pi, 2 * np.pi, 14)]
            s.s(poly([(x - w / 2, f), *arch, (x + w / 2, f)]), "#A99F8C" if k != n // 2 else WOOD_DARK)
        s.steps(s.mid, f - 4, 330, 2)
        s.s(oval(s.mid, f + 180, 210, 62), STONE, (0, -8))
        s.s(oval(s.mid, f + 172, 168, 42), "#B5CACC", width=4.6)
        for t in (.07, .90):
            s.palm(s.at(t) - 20, f + 70, 1.05)


@scene("bank", "bank with no name and no money in sight: a columned front, a street corner branch, or the lobby")
def _bank(s: Stage) -> None:
    f, y = s.floor, s.y0
    roof = ("#B9795A", "#6F9A95", "#6C7F92", "#8F7F8F")[s.scheme % 4]

    def emblem(x: float, yy: float, r: float) -> None:
        """A small building with columns on a plain board."""
        s.s(box(x - r * 1.1, yy - r, x + r * 1.1, yy + r, r * .2), "#F7F0DC", (-5, -5))
        s.c.fill(poly([(x - r * .8, yy - r * .22), (x, yy - r * .76), (x + r * .8, yy - r * .22)]), DARK)
        for dx in (-.56, 0, .56):
            s.c.fill(box(x + (dx - .11) * r, yy - r * .1, x + (dx + .11) * r, yy + r * .44), DARK)
        s.c.fill(box(x - r * .8, yy + r * .54, x + r * .8, yy + r * .74), DARK)

    if s.layout == 0:
        s.outside("#D9CBB0")
        for t, dy in ((.16, 90), (.88, 70)):
            s.cloud(s.at(t), y + dy, .8)
        for t in ((.0, .78) if not s.wide else (.0, .16, .70, .86)):
            s.building(s.at(t), (s.x1 - s.x0) * (.22 if not s.wide else .14), 330, "#C9D6D8", "#9FB0B5", 3)
        top = f - 370
        s.rect(s.mid - 300, top, 600, 370, "#F3E3B8", 2, (-12, 0))
        s.rect(s.mid - 64, f - 220, 128, 220, WOOD_DARK, 8, (-8, 0))
        s.rect(s.mid - 46, f - 198, 92, 108, "#BFE0E4", 6, width=4.4)
        for dx in (-270, -154, 104, 220):
            s.column(s.mid + dx, top + 20, f, 50)
        s.s(poly([(s.mid - 360, top + 24), (s.mid, top - 170), (s.mid + 360, top + 24)]), roof, (-10, -10), 6.4)
        s.s(oval(s.mid, top - 58, 36), "#BFE0E4", (-5, -5))             # a plain round window
        s.steps(s.mid, f - 4, 340, 3, 26, "#EFE4C8")
        for t in (.07, .93):
            s.plant(s.at(t), f + 110, 1.1)
    elif s.layout == 1:
        s.outside("#D0CBBE")
        s.hills(((.8, .6, 220),))
        s.cloud(s.at(.82), y + 90)
        x, w = s.at(.04), (s.x1 - s.x0) * .58
        s.building(x, w, 480, "#E6DDCB", roof, 1)
        s.rect(x + 20, f - 350, w - 40, 84, roof, 8)
        emblem(x + 84, f - 308, 32)
        s.stroke([(x + 140, f - 308), (x + w - 70, f - 309)], 12, "#F7F0DC")
        s.rect(x + 26, f - 240, w * .50, 200, "#BFE0E4", 4)
        s.stroke([(x + 60, f - 90), (x + 130, f - 200)], 9, WHITE)
        s.rect(x + w * .66, f - 250, w * .22, 250, "#8FB5BA", 4)
        s.rect(x + w + 24, f - 230, 130, 234, "#A9B4BF", 10, (-8, 0))
        s.rect(x + w + 44, f - 206, 90, 70, "#DDF0EC", 6, width=4.6)
        s.rect(x + w + 50, f - 112, 78, 14, DARK, 5, width=4)
        s.ground(f + 90, ROAD)
        s.dashes(f + 196)
        s.tree(s.at(.92), f + 64, 1.0)
    else:
        s.room("#CFC6B2", "tiles", "#DCE3CC")
        emblem(s.at(.46), y + 150, 66)
        s.glass_windows(s.at(.60), s.x1 - s.at(.60) - 14, f - 380, f - 170, 230)
        s.counter(s.at(.58), f - 160, s.x1 - s.at(.58) - 8, 176, "#A8764C")
        s.window(s.at(.05), y + 90, 270, 230, view="city")
        s.seats(s.at(.04), f + 40, 3 if not s.wide else 5, "#B59B8C")
        s.plant(s.at(.51), f + 24, 1.1)


@scene("hospital_entrance", "outside a hospital with a plain cross: an emergency bay, a clinic front, or a main door")
def _hospital_entrance(s: Stage) -> None:
    f, y = s.floor, s.y0

    def cross(x: float, yy: float, r: float, colour: str = "#5F968E") -> None:
        k = r * .34
        s.s(poly([(x - k, yy - r), (x + k, yy - r), (x + k, yy - k), (x + r, yy - k), (x + r, yy + k), (x + k, yy + k),
                  (x + k, yy + r), (x - k, yy + r), (x - k, yy + k), (x - r, yy + k), (x - r, yy - k),
                  (x - k, yy - k)]), colour)

    s.outside(("#CFCBC0", "#B9BDA4", "#C9C5B8")[s.layout])
    s.cloud(s.at(.16), y + 80, .8)
    if s.layout == 0:
        x, w = s.at(.06), (s.x1 - s.x0) * .88
        s.building(x, w, 480, "#E9EEEA", "#8FB5AE", 2)
        s.rect(s.mid - 70, f - 352, 140, 118, "#F4F1E6", 10)
        cross(s.mid, f - 293, 42)
        s.rect(x + w * .28, f - 190, w * .44, 190, "#BFE0E4", 3)
        for q in (.39, .5, .61):
            s.stroke([(x + w * q, f - 186), (x + w * q, f - 4)], 5)
        for q in (.22, .765):
            s.rect(x + w * q, f - 188, 18, 226, STEEL, 3)
        s.rect(x + w * .20, f - 226, w * .60, 42, "#8FB5AE", 6)
        s.ground(f + 76, ROAD)
        s.crossing(f + 92, 5)
    elif s.layout == 1:
        s.hills(((.7, .8, 230),))
        for t in (.10, .93):
            s.tree(s.at(t), f + 16, .95)
        w = (s.x1 - s.x0) * (.52 if not s.wide else .36)
        x = s.mid - w / 2
        s.rect(x, f - 290, w, 290, "#F3EBD8", 2, (-10, 0))
        s.s(poly([(x - 40, f - 284), (x + 90, f - 420), (x + w - 90, f - 420), (x + w + 40, f - 284)]), "#8FA59C",
            (-6, -8))
        s.rect(s.mid - 62, f - 190, 124, 190, "#9CC0BA", 4)
        cross(s.mid, f - 236, 30)
        for xx in (x + 34, x + w - 134):
            s.rect(xx, f - 210, 100, 110, "#BFE0E4", 4)
            s.stroke([(xx + 50, f - 208), (xx + 50, f - 102)], 4)
        s.steps(s.mid, f - 2, 110, 2)
        s.park_bench(s.at(.03), f + 190)
        s.wheelchair(s.at(.84), f + 200)
    else:
        for t, tall in ((.0, 430), (.60, 500)):
            s.building(s.at(t) + (6 if not s.full else -10), (s.x1 - s.x0) * .40, tall, "#DDE6E3", "#7F9AA0", 3)
        a, b = s.at(.35), s.at(.65)
        s.rect(a, f - 330, b - a, 330, "#F4F1E6", 4, (-10, 0))
        cross(s.mid, f - 268, 40, "#6C8FA0")
        s.rect(a + 40, f - 200, b - a - 80, 200, "#BFE0E4", 3)
        s.stroke([(s.mid, f - 196), (s.mid, f - 4)], 5)
        s.steps(s.mid, f - 4, (b - a) / 2)
        s.seats(s.at(.03), f + 190, 2)
        for t in (.84, .94):
            s.bush(s.at(t), f + 90, .9)


# ------------------------------------------------------------ work outdoors
@scene("port", "port: a ship with a crane, a container yard with a truck, or a small fishing harbour")
def _port(s: Stage) -> None:
    f, y = s.floor, s.y0
    if s.layout == 0:
        s.outside(WATER)
        s.cloud(s.at(.22), y + 80)
        s.ground(f - 150, WATER)
        s.ripples([(t, -120 + (k * 37) % 90) for k, t in enumerate(np.arange(.08, .98, .12))])
        s.ship(s.at(.04), f - 106)
        s.ground(f, "#C9C0AE")
        for t in ((.70,) if not s.wide else (.56, .86)):
            s.crane(s.at(t), f + 14)
        s.containers(s.at(.04), f + 210, (2, 1) if not s.wide else (3, 2))
    elif s.layout == 1:
        s.outside("#BDB7A9")
        s.cloud(s.at(.7), y + 90)
        s.lamp_post(s.at(.56), f + 4, 520)
        s.containers(s.x0 + 12, f + 8, (3, 3, 2, 1) if not s.wide else (4, 4, 3, 2))
        s.containers(s.x1 - 12 - 152 * (2 if not s.wide else 4), f + 8, (2, 2, 1) if not s.wide else (4, 3, 2))
        s.truck(s.at(.48) if not s.wide else s.at(.62), f + 210)
        for t in (.08, .20):
            s.cone(s.at(t), f + 210)
    else:
        s.outside(WATER)
        s.cloud(s.at(.5), y + 90)
        s.hills(((.25, .5, 160), (.8, .6, 220)), y=f - 160)
        s.ground(f - 160, WATER)
        s.ripples([(t, -128 + (k * 53) % 130) for k, t in enumerate(np.arange(.06, .98, .11))])
        boats = [(.24, -60, .72, "#B9795A"), (.74, -20, .9, "#6F9A95")]
        if s.wide:
            boats += [(.48, -96, .6, "#C9A86A")]
        for t, dy, k, colour in boats:
            s.boat(s.at(t), f + dy, k, colour)
        yy = f + 80
        for x in spots(s.x0 + 10, s.x1 - 10, 170):
            s.rect(x - 14, yy, 28, 150, WOOD_DARK, 4)
        wide = s.x1 - s.x0
        s.rect(s.x0 - 30 if s.full else s.x0 + 5, yy, wide + 60 if s.full else wide - 10, 70, WOOD, 4, (0, -10))
        n = round(wide / 120)
        for k in range(1, n):
            s.stroke([(s.x0 + wide * k / n, yy + 6), (s.x0 + wide * k / n, yy + 64)], 4)
        s.crate(s.at(.07), yy + 8, 130, "#9CB8C8")
        s.basket(s.at(.89), yy + 14, "#9CB8C8", .8)


@scene("farm", "farm: rice paddies and a hut, a vegetable plot, or a field with a canal and haystacks")
def _farm(s: Stage) -> None:
    f, y = s.floor, s.y0
    deep, edge = s.y1 - s.floor, -30 if s.full else 4

    def sprouts(yy: float, step: float = 78, shift: float = 0, a: float = 0, b: float = 1) -> None:
        for x in spots(s.at(a) + 24 + shift, s.at(b) - 24, step):
            for dx in (-10, 0, 10):
                s.c.line([(x, yy), (x + dx, yy - 26)], 4.2, (2, 5), False, "#5F8A4F")

    if s.layout == 0:
        s.outside("#B7CB84")
        s.s(oval(s.at(.78), y + 110, 60), "#F3D27A")
        s.cloud(s.at(.28), y + 90)
        s.hills(((.2, .34, 230), (.62, .42, 310), (.98, .3, 200)))
        cuts = [-40, deep * .18, deep * .50, deep - 8]
        for k, colour in enumerate(("#C8D893", "#A9C27A", "#BCD088")):
            a, b = f + cuts[k], f + cuts[k + 1]
            s.s(poly([(s.x0 + edge, a), (s.x1 - edge, a), (s.x1 - edge, b), (s.x0 + edge, b)]), colour, width=4.6)
            for row in range(2):
                sprouts(a + (b - a) * (.46 + .40 * row), shift=30 * row)
        s.hut(s.at(.12), f + 16)
        s.palm(s.at(.84), f + 10, 1.05)
        if s.wide:
            s.palm(s.at(.05), f + 20, .95)
            s.tree(s.at(.36), f - 10, .7)
    elif s.layout == 1:
        s.outside("#A98E6C")
        s.hills(((.5, 1.0, 150),))
        s.cloud(s.at(.72), y + 100)
        for t in ((.10, .90) if not s.wide else (.05, .20, .80, .95)):
            s.tree(s.at(t), f + 4, 1.0)
        for x in spots(s.x0 + 10, s.x1 - 10, 150):
            s.rect(x - 8, f - 110, 16, 116, WOOD_DARK, 3, width=4.6)
        for dy in (90, 50):
            s.rect(s.x0 + edge + 1, f - dy, s.x1 - s.x0 - 2 * edge - 2, 16, WOOD, 3, width=4.6)
        half = (s.x1 - s.x0) * .17
        for k in range(3):
            yy = f + 70 + k * min(88, deep * .28)
            for mid in (s.x0 + half + 14, s.x1 - half - 14):
                s.s(oval(mid, yy + 20, half, 26), "#8B6F50", (0, -8))
                for x in spots(mid - half * .86, mid + half * .86, 92):
                    s.c.merge([oval(x - 22, yy, 22, 18), oval(x + 22, yy, 22, 18), oval(x, yy - 16, 26, 22)],
                              ("#8FB06C", "#A9C27A", "#7F9F68")[(k + s.scheme) % 3], (-4, -4), 4.6)
        s.basket(s.at(.43), f + 60, "#C9564A", .6)
    else:
        s.outside("#C2BE78")
        s.hills(((.15, .5, 280), (.7, .7, 200)))
        s.cloud(s.at(.5), y + 80)
        s.s(poly([(s.at(.66), f + 4), (s.at(.71), f + 4), (s.at(.99), s.y1 - 8), (s.at(.70), s.y1 - 8)]), WATER)
        s.ripples(((.74, deep * .4), (.82, deep * .7)))
        for k, t in enumerate((.36, .60, .84)):
            sprouts(f + deep * t, 96, 20 * k, 0, .66)
        for t, w in ((.04, 210), (.24, 180)):
            s.mound(s.at(t), f + 54, w, w * .9, "#D9BC6C")
        s.palm(s.at(.50), f + 8, .9)
        s.palm(s.at(.85), f + 30, 1.05)
        if s.wide:
            s.hut(s.at(.72), f + 10)


@scene("road_works", "road works: an excavator, a road roller, or big pipes beside a trench")
def _road_works(s: Stage) -> None:
    f, y = s.floor, s.y0
    s.outside(("#C9B48C", "#B9BDA4", "#C2AE8F")[s.layout])
    s.cloud(s.at((.3, .7, .5)[s.layout]), y + 90)
    if s.layout == 0:
        for t in ((.10, .90) if not s.wide else (.06, .20, .80, .94)):
            s.tree(s.at(t), f + 6, .9)
        s.ground(f + 96, ROAD)
        s.dashes(f + 214)
        s.mound(s.at(.60), f + 96, (s.x1 - s.x0) * .34, 140)
        s.excavator(s.at(.26 if not s.wide else .34), f + 72)
        for t in ((.07, .91) if not s.wide else (.06, .14, .84, .93)):
            s.cone(s.at(t), f + 184)
        s.barrier(s.at(.16 if not s.wide else .20), f + 226, 260 if not s.wide else 420)
    elif s.layout == 1:
        for k, t in enumerate((.02, .62) if not s.wide else (.02, .22, .56, .76)):
            s.building(s.at(t), (s.x1 - s.x0) * (.34 if not s.wide else .18), (300, 380)[k % 2],
                       ("#E6DDCB", "#CFD8CB")[k % 2], "#9FA8A6", 2)
        s.lamp_post(s.at(.48), f + 14, 480)
        s.ground(f + 40, "#8E9098")
        s.s(poly([(s.x0 + 8, f + 120), (s.x1 - 8, f + 120), (s.x1 - 8, f + 220), (s.x0 + 8, f + 220)]), "#5E5F66",
            width=4.8)
        s.roller(s.at(.08), f + 150)
        for t in ((.66, .78, .90) if not s.wide else (.50, .60, .70, .80, .90)):
            s.cone(s.at(t), f + 128)
    else:
        s.hills(((.2, .6, 200), (.8, .5, 260)))
        for t in (.46, .56):
            s.bush(s.at(t), f + 8, .8)
        s.pipes(s.at(.04), f + 40)
        s.truck(s.at(.52) if not s.wide else s.at(.62), f + 50, "#C9A86A", True)
        s.mound(s.at(.36), f + 130, (s.x1 - s.x0) * .26, 70, "#8E7456")
        s.s(poly([(s.at(.08), f + 126), (s.at(.92), f + 126), (s.at(.97), f + 226), (s.at(.03), f + 226)]), "#6E5843")
        s.s(poly([(s.at(.10), f + 150), (s.at(.90), f + 150), (s.at(.95), f + 222), (s.at(.05), f + 222)]), "#54432F",
            width=4)
        w = 220 if not s.wide else 360
        for x in (s.at(.06), s.at(.94) - w):
            s.barrier(x, f + 140, w)


@scene("river", "river: a winding river with a boat, a footbridge, or homes by the water")
def _river(s: Stage) -> None:
    f, y, deep = s.floor, s.y0, s.y1 - s.floor
    if s.layout == 0:
        s.outside(GRASS)
        for t, dy in ((.22, 80), (.7, 110)):
            s.cloud(s.at(t), y + dy, .9)
        s.hills(((.3, .5, 210), (.8, .5, 270)), ("#8FB39A", "#8FB39A"), f - 40)
        s.ground(f - 60, GRASS)
        s.s(spline([(s.at(.56), f - 58), (s.at(.66), f - 58), (s.at(.60), f - 10), (s.at(.84), f + deep * .2),
                    (s.at(.97), f + deep * .6), (s.x1 + 40, s.y1 + 30), (s.x0 - 40, s.y1 + 30),
                    (s.at(.10), f + deep * .56), (s.at(.30), f + deep * .2), (s.at(.46), f - 10)], 12), WATER, (0, 10))
        s.ripples([(t, deep * d) for t, d in ((.52, .1), (.42, .3), (.66, .34), (.30, .56), (.78, .62), (.55, .78))])
        s.boat(s.at(.50), f + deep * .48)
        s.palm(s.at(.08), f + 50, 1.1)
        s.palm(s.at(.86), f + 10, .95)
        for t in ((.24,) if not s.wide else (.20, .28, .76)):
            s.tree(s.at(t), f - 16, .8)
        s.tufts(((.16, deep * .3), (.06, deep * .44), (.95, deep * .3)))
    elif s.layout == 1:
        s.outside(WATER)
        s.cloud(s.at(.6), y + 90)
        s.hills(((.5, 1.1, 190),))
        s.ground(f - 10, WATER)
        s.ripples([(t, deep * d) for t, d in ((.14, .72), (.34, .34), (.5, .62), (.68, .38), (.86, .74))])
        w = (s.x1 - s.x0) * .17
        for sd, x in ((1, s.x0), (-1, s.x1)):
            s.s(spline([(x - sd * 60, f - 70), (x + sd * w, f - 60), (x + sd * w * 1.2, f + 60),
                        (x + sd * w * .8, f + 140), (x - sd * 60, f + 170)], 10), GRASS, (0, -8))
            s.tree(x + sd * w * .55, f - 30, 1.0)
        a, b, n = s.at(.13), s.at(.87), 9 if not s.wide else 15

        def sag(t: float, k: float = 1) -> float:
            return 184 * k * t * (1 - t)

        for k in range(n + 1):
            t = k / n
            s.stroke([(a + (b - a) * t, f - 150 + sag(t, 1.3)), (a + (b - a) * t, f - 40 + sag(t))], 5)
        for k in range(n * 2):
            t = (k + .5) / (n * 2)
            s.rect(a + (b - a) * t - 22, f - 46 + sag(t), 44, 20, WOOD, 3, width=4.2)
        for dy, k in ((-150, 1.3), (-96, 1.15)):
            s.c.line([(a + (b - a) * t, f + dy + sag(t, k)) for t in np.linspace(0, 1, 12)], 9, (3, 3))
    else:
        s.outside(WATER)
        s.cloud(s.at(.5), y + 90)
        s.hills(((.8, .8, 170), (.2, .5, 120)), y=f - 40)
        s.ground(f - 40, WATER)
        s.ripples([(t, deep * d) for t, d in ((.12, .62), (.36, .44), (.48, .2), (.62, .5), (.8, .7), (.92, .56))])
        tones = (("#E9CDB8", "#8B6B57"), ("#CFE0DA", "#7F8F86"), ("#F3E3B8", "#A98664"))
        for k, t in enumerate((.04, .66) if not s.wide else (.04, .27, .78)):
            (wall, roof), x, w = tones[k], s.at(t), 290
            for q in (.06, .34, .62, .90):
                s.rect(x + w * q, f - 20, 16, 100, WOOD_DARK, 3, width=4.6)
            s.rect(x - 14, f - 30, w + 28, 26, WOOD, 4)
            s.rect(x + 10, f - 220, w - 20, 192, wall, 3, (-9, 0))
            s.s(poly([(x - 24, f - 212), (x + 60, f - 316), (x + w - 60, f - 316), (x + w + 24, f - 212)]), roof,
                (-6, -8))
            s.rect(x + 46, f - 170, 70, 80, "#BFE0E4", 4, width=4.6)
            s.rect(x + w - 116, f - 170, 62, 140, WOOD_DARK, 4, width=4.6)
        s.boat(s.at(.50 if not s.wide else .60), f + 170, .95, "#6F9A95")


def pick_scheme(seed: int) -> int:
    """Which colours, views and clouds a place has. Every one of them follows from this number."""
    return subseed(seed, "scheme") % SCHEMES


def draw_place(name: str, style: str, shape: str, layout: str, seed: int,
               scheme: int | None = None) -> tuple[Ink, dict]:
    c = Ink(*SIZES[style, shape], seed)
    s = Stage(c, style == "frame", LAYOUTS.index(layout), pick_scheme(seed) if scheme is None else scheme)
    PLACES[name][0](s)
    s.frame_edge()
    return c, {"anchors": {"floor": (round(s.mid), round(s.near(.72 if style == "card" else .5))),
                           "wall": (round(s.mid), s.floor), "top": (round(s.mid), s.top),
                           "base": (round(s.mid), s.y1)}}


# ------------------------------------------------------------ in front of the cast
# front: (what it is, body colours, top colour). Each has three designs. The court and session bench is always neutral.
FRONTS = {"counter": ("service counter", ("#4F9088", "#A9B7AE", "#B59B80"), "#D79B5A"),
          "office": ("office desk", ("#B57A45", "#A8B0A4", "#C2AE90"), "#D79B5A"),
          "stall": ("market stall", ("#F3E5BC", "#DDBB84", "#CFD8CB"), "#D79B5A"),
          "bench": ("wooden court or session bench, in neutral wood and stone", ("#8F6F56", "#A99F8C", "#7D7670"),
                    "#B59B80"),
          "table": ("home table", ("#8FBDB7", "#E6DDCB", "#C9A77F"), "#D79B5A")}
STRIPES = {"stall": ("#8F6F86", "#6F9A95", "#9A8468")}


def front_colours(name: str, design: str, seed: int) -> dict[str, str]:
    """The colours the seed picks for one design of a front."""
    bodies = FRONTS[name][1]
    out = {"body_colour": bodies[(LAYOUTS.index(design) + subseed(seed, "front")) % len(bodies)]}
    if name in STRIPES:
        out["stripe_colour"] = STRIPES[name][subseed(seed, "stripe") % len(STRIPES[name])]
    return out


def draw_front(name: str, shape: str, design: str, seed: int, colours: dict | None = None) -> tuple[Ink, dict]:
    """Furniture for people to stand behind. It runs off both sides and the bottom of the frame."""
    c, top, d = Ink(*DESKS[shape], seed), 36, LAYOUTS.index(design)
    colours = colours or front_colours(name, design, seed)
    body, wood = colours["body_colour"], FRONTS[name][2]
    low, start = c.h - 50, top + 124
    c.shape(box(-40, top + 60, c.w + 40, c.h + 40), body, (0, -26), 8)
    if name == "stall":
        stripe, step = colours["stripe_colour"], (104, 150, 74)[d]
        for i, x in enumerate(range(-40, c.w + 40, step)):
            if d == 1:                                                            # boards, half under a plain cloth
                c.line([(x, top + 96), (x + 2, c.h / 2), (x, c.h + 10)], 5, (4, 4))
                c.shape(poly([(x - 4, top + 90), (x + 154, top + 90), (x + 152, top + (232, 208)[i % 2]),
                              (x - 2, top + (208, 232)[i % 2])]), stripe, (0, -10), 5.5)
            elif i % 2:
                c.dab(box(x, top + 70, x + step, c.h + 20), stripe)
                for q in (x, x + step):
                    c.line([(q, top + 90), (q + 3, top + 300), (q, c.h + 10)], 5, (4, 4))
        for x in range(-30, c.w + 30, 90) if d == 2 else ():
            c.shape(spline([(x, top + 84), (x + 90, top + 84), (x + 80, top + 138), (x + 45, top + 164),
                            (x + 10, top + 138)], 8), WHITE, width=5.5)
    elif name == "table" and d == 0:                                              # cloth with a lace edge
        for x in range(40, c.w, 150):
            c.line([(x, top + 90), (x + 12, top + 260), (x - 4, c.h + 10)], 5, (16, 10))
        for x in range(-20, c.w, 74):
            c.shape(spline([(x, top + 84), (x + 74, top + 84), (x + 66, top + 120), (x + 37, top + 138),
                            (x + 8, top + 120)], 8), WHITE, width=5)
    elif name == "table" and d == 1:                                              # checked cloth
        for x in range(-20, c.w, 120):
            c.dab(box(x, top + 70, x + 56, c.h + 20), darker(body, .86), .8)
        for y in range(top + 130, c.h, 120):
            c.dab(box(-20, y, c.w + 20, y + 56), darker(body, .86), .55)
    elif name == "table":                                                         # wide boards
        for k, y in enumerate(range(start + 20, c.h, 130)):
            c.line([(-10, y), (c.w / 2, y + 3), (c.w + 10, y)], 5, (4, 4))
            for x in range(120 + (k % 2) * 200, c.w, 400):
                c.line([(x, y), (x, y + 128)], 5, (4, 4), False)
    elif name == "office" and d != 1:                                             # drawers, or one deep drawer
        for x in range(90, c.w, 420):
            for k in range(2 if d == 0 else 1):
                y, tall = start + k * 190, 150 if d == 0 else low - start
                c.shape(box(x, y, x + 320, y + tall, 10), darker(body, 1.08), width=6)
                c.shape(box(x + 120, y + 62, x + 200, y + 84, 8), BRASS, width=5)
    elif d == 0:                                                                  # tall panels
        for x in range(60, c.w, 224):
            c.outline(box(x, start, x + 176, low, 14), 6)
    elif d == 1:                                                                  # raised panels with an inner line
        for x in range(50, c.w, 360):
            c.shape(box(x, start, x + 296, low, 8), darker(body, 1.1), (-6, -6), 6)
            c.outline(box(x + 28, start + 28, x + 268, low - 28, 5), 4.6)
    else:                                                                         # upright slats
        for x in range(20, c.w, 74):
            c.shape(box(x, start - 10, x + 48, low - 40, 8), darker(body, 1.1), (-5, 0), 5)
    c.shape(poly([(-40, top + 8), (c.w + 40, top), (c.w + 40, top + 88), (-40, top + 94)]), wood, (0, -16), 9)
    for a, b, y in ((.06, .33, 38), (.58, .78, 54), (.8, .96, 40)):
        c.line([(c.w * a, top + y), (c.w * (a + b) / 2, top + y - 5), (c.w * b, top + y)], 4, (16, 30))
    return c, {"anchors": {"top": (c.w // 2, top + 6), "base": (c.w // 2, c.h - 1)}}
