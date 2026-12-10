"""Mixed format: the world a page stands in: its paper, its place, what people stand behind, and the floor.

A page with source text gets only plain paper that the art library marks as safe, straight edges, and no newsprint
anywhere. Captions always sit on one dark ledge across the whole frame. It stays in front of every page and page turn,
so captions have the same calm background on every frame.
"""
from __future__ import annotations

import random

from . import plan as P
from .base import ANYWHERE, FRONTS, PAPER, SHAKE, Box, Frame, Unmarked, inset, marks, number, overlap
from .parts import Parts

LEDGE = ("#1B2A49", "#1F4E4E", "#4B3022", "#2C4632", "#43273F")       # each at least 7 to 1 against white words
# Floors that suit a place. Only hints: any other place, or none, gets an indoor one, picked by the item id and page.
GROUNDS = {"place.street": "road", "place.night_street": "road", "place.road_works": "road", "place.farm": "grass",
           "place.river": "water", "place.port": "water", "place.city_hall": "steps", "place.court": "steps",
           "place.home": "planks", "place.kitchen": "tiles", "place.hospital": "tiles", "place.classroom": "planks"}
FLOORS = ("planks", "tiles", "papers")
EDGE = "#1F1C1A"


def ledge_box(f: Frame) -> Box:
    return (-30.0, f.caps[1] - 4, f.w + 60.0, f.caps[3] + 8)


class World(Parts):
    def world(self) -> None:
        f, r, place = self.f, self.rng, self.s.place.name
        flat = {"shape": "vertical" if self.v else "wide", "colour": self.s.bg, "news": not self.sourced}
        page = self.backdrop("paper.page", flat, r.randrange(12), "page")
        if self.sourced and not P.plain_page(marks(page)):
            raise Unmarked(f"{self.s.bg} paper without newsprint is not known to be plain")
        if not self.sourced and not place:
            self.newsprint()
        if place:
            self.place(place)
        if any(n["role"] == "person" and not n["full"] for n in self.nodes):
            front = self.furniture(place)
            self.backdrop(front, self.pick(front, {}), number(self.item_id, self.key, "front") % 50, "ground")
        else:
            self.floor(GROUNDS.get(place) or FLOORS[number(self.item_id, self.key, "floor") % len(FLOORS)])

    def newsprint(self) -> None:
        """Torn newspaper tucked behind the page's pieces, off its corners."""
        f, r = self.f, self.rng
        spots = ([(610, -60, 580, 400), (700, 420, 480, 460), (-150, 380, 440, 440), (-130, 880, 430, 440)]
                 if self.v else [(-90, -70, 640, 430), (1330, -80, 700, 440), (-110, 480, 520, 470)])
        # the handle and pale letters would be lost against newsprint
        clear = [tuple(n["box"]) for n in self.nodes if n.get("letter") is not None]
        clear += [inset(f.mark, -30)] if f.mark else []
        spots = [b for b in spots if not any(overlap(b, p) for p in clear)]
        for b in r.sample(spots, min(2, len(spots))):
            img = self.image("paper.news", {"w": round(b[2]), "h": round(b[3])}, r.randrange(20), b, (0.5, 0.5))
            self.node("news", self.where(img), [img], rot=r.uniform(-7, 7))

    def place(self, name: str) -> None:
        f = self.f
        given = self.params(self.s.place)
        if any(n.get("full") for n in self.nodes):        # in a wide view people stand in the place itself
            given.setdefault("style", "frame")
        params = self.pick(name, given)
        seed = number(self.item_id, self.key, name)
        if params.get("style") == "frame":                # fills the screen at the size it was drawn
            piece = self.draw(name, params, seed)
            x, y = (f.w - piece.w) / 2, (f.h - piece.h) / 2
            # the camera only pushes in, so a jump is all that could show an edge
            if min(-x, -y) <= SHAKE:
                raise ValueError(f"{name} as a frame is {piece.w}x{piece.h}, which would show its edge when the page "
                                 f"jumps; it needs more than {SHAKE} px past every side")
            img = self.picture([piece], [0, 0, piece.w, piece.h], x, y, piece.w, piece.h)
        else:                                             # a picture card that stands behind the people
            high = f.ground + 50 - f.mark[1] - f.mark[3] if f.mark else f.ground + 40
            img = self.image(name, params, seed, (20, f.ground + 50 - high, f.w - 40, high))
        img["fade"] = PAPER.get(self.s.bg, PAPER["cream"])        # mixed with the page's colour, so it stays back
        self.node("place", self.where(img), [img])

    def pick(self, name: str, given: dict) -> dict:
        """The settings the plan gave, this film's shape, and, for anything the plan left open, one of the catalogue's
        choices, picked by the item id and the page: a place does not look the same every day. A setting the plan gave
        is never changed (plan.art_problems does not let it give the shape)."""
        out, shape = dict(given), "tall" if self.v else "wide"
        if out.get("shape", shape) != shape:
            raise ValueError(f"{name}: this film's shape is {shape!r}, not {out['shape']!r}")
        for key, allowed in self.artist.catalogue.get(name, {}).get("params", {}).items():
            if key == "shape":
                out[key] = shape
            elif key not in out and isinstance(allowed, list):
                out[key] = allowed[number(self.item_id, self.key, name, key) % len(allowed)]
        return out

    def furniture(self, place: str) -> str:
        """Furniture to hide where bodies end: the place's own, one that suits it, or one that suits any."""
        have = sorted(n for n in self.artist.catalogue if n.startswith("front."))
        if not have:
            raise ValueError("the art library has no furniture, so bodies would end in mid-air")
        own = [n for n in (place.replace("place.", "front."), FRONTS.get(place, "")) if n in have]
        any_ = [n for n in ANYWHERE if n in have] or have
        return own[0] if own else any_[number(self.item_id, self.key, "front") % len(any_)]

    def backdrop(self, name: str, params: dict, seed: int, role: str):
        """A drawing wider than the frame: the page itself, or furniture whose top edge sits on the ground line."""
        piece = self.draw(name, params, seed)
        x = (self.f.w - piece.w) / 2
        y = (self.f.h - piece.h) / 2 if role == "page" else self.f.ground - piece.anchors["top"][1]
        if x > -20 or x + piece.w < self.f.w + 20 or y + piece.h < self.f.h + SHAKE + 1:
            raise ValueError(f"{name} does not reach past the edges of the frame")
        part = self.picture([piece], [0, 0, piece.w, piece.h], x, y, piece.w, piece.h)
        self.node(role, (x, y, piece.w, piece.h), [part])
        return piece

    # ------------------------------------------------ floors: drawn shapes with no words, from the ground line down
    def floor(self, kind: str) -> None:
        f = self.f
        low = f.caps[1] + f.caps[3] + 4                   # where the caption ledge ends
        w, top, end = f.w + 80.0, f.ground - 4.0, f.h + 60.0
        box = (-40.0, top, w, end - top)
        rng = random.Random(f"{self.item_id}:{self.key}:floor")
        shapes = getattr(self, f"_{kind}")(w, end - top, low - top, rng)
        self.node("ground", box, [{"t": "ink", "x": box[0], "y": top, "w": round(w), "h": round(end - top),
                                   "shapes": shapes}])

    @staticmethod
    def _shape(points: list[tuple[float, float]], fill: str, line: float = 5) -> list:
        return ["M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in points) + "Z", fill, line]

    @staticmethod
    def _stroke(points: list[tuple[float, float]], line: float = 5, colour: str = EDGE) -> list:
        return ["M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in points), "", line, colour]

    def _slab(self, w: float, h: float, fill: str, rng: random.Random) -> list:
        """Everything below the ground line, with a top edge that is a little uneven, as if cut by hand."""
        top = [(x, 4 + rng.uniform(-2, 2)) for x in range(0, int(w) + 60, 60)]
        return self._shape([*top, (w + 60, h + 20), (0, h + 20)], fill, 7)

    def _planks(self, w: float, h: float, low: float, rng: random.Random) -> list[list]:
        fill = rng.choice(("#C08A55", "#A9764A", "#8E6B4E", "#B79A78"))
        out, y, step = [self._slab(w, h, fill, rng)], low + 34, max(64.0, (h - low) / 5)
        while y < h:
            out.append(self._stroke([(0, y), (w / 2, y + rng.uniform(-3, 3)), (w, y)]))
            for x in range(int(rng.uniform(60, 300)), int(w), 420):
                out.append(self._stroke([(x, y), (x + rng.uniform(-3, 3), y + step)], 4))
            y += step
        return out

    def _tiles(self, w: float, h: float, low: float, rng: random.Random) -> list[list]:
        fill, other = rng.choice((("#DDE5E0", "#A9C1BC"), ("#EFE0C2", "#D8B98D"), ("#D9DEE8", "#AFBACB")))
        out, rows, middle = [self._slab(w, h, fill, rng)], 4, w / 2
        ys = [low + (h + 20 - low) * (k / rows) ** 1.3 for k in range(rows + 1)]
        for k in range(rows):
            for n in range(-6, 6):
                if (n + k) % 2 == 0:                      # squares that widen towards us
                    a, b = 150 * (1 + ys[k] / h), 150 * (1 + ys[k + 1] / h)
                    out.append(self._shape([(middle + n * a, ys[k]), (middle + (n + 1) * a, ys[k]),
                                            (middle + (n + 1) * b, ys[k + 1]), (middle + n * b, ys[k + 1])], other, 4))
        return out

    def _road(self, w: float, h: float, low: float, rng: random.Random) -> list[list]:
        out = [self._slab(w, h, "#6A6B6E", rng), self._shape([(0, 0), (w, 0), (w, 26), (0, 30)], "#C9C3B4")]
        y = low + (h - low) * 0.45
        for x in range(int(rng.uniform(-160, 0)), int(w), 300):
            out.append(self._shape([(x, y), (x + 170, y - 3), (x + 158, y + 30), (x - 14, y + 32)], "#F0D995", 4))
        return out

    def _grass(self, w: float, h: float, low: float, rng: random.Random) -> list[list]:
        fill = rng.choice(("#8FA876", "#7F9D6C", "#9BAF7B"))
        out = [self._slab(w, h, fill, rng)]
        for n in range(26):
            x, y = w * (n + rng.random()) / 26, rng.uniform(low + 50, max(low + 60, h - 30))
            for lean in (-16, 0, 16):
                out.append(self._stroke([(x, y), (x + lean, y - rng.uniform(26, 40))], 5, "#4C6043"))
        return out

    def _steps(self, w: float, h: float, low: float, rng: random.Random) -> list[list]:
        face, tread = rng.choice((("#B9B2A3", "#D8D2C4"), ("#A99F8C", "#CBC1AC"), ("#9FA9A2", "#C6CEC8")))
        out, y, step = [self._slab(w, h, face, rng)], low + 20, max(70.0, (h - low) / 4)
        while y < h + 20:
            out.append(self._shape([(0, y), (w, y), (w, y + step * 0.36), (0, y + step * 0.36)], tread))
            y += step
        return out

    def _water(self, w: float, h: float, low: float, rng: random.Random) -> list[list]:
        out = [self._slab(w, h, rng.choice(("#7FB5C4", "#6FA5B8", "#8CBFC0")), rng)]
        for n in range(9):
            x, y = w * rng.random(), rng.uniform(low + 30, max(low + 40, h - 20))
            out.append(self._stroke([(x, y), (x + 34, y - 12), (x + 68, y), (x + 102, y - 12), (x + 136, y)], 6,
                                    "#F3F7F3"))
        return out

    def _papers(self, w: float, h: float, low: float, rng: random.Random) -> list[list]:
        """Plain sheets lying on a desk: no words, print or torn edges."""
        out = [self._slab(w, h, rng.choice(("#8E6B4E", "#5F7F7B", "#8A7B95")), rng)]
        for n in range(6):
            x, y = w * (n + 0.5) / 6 + rng.uniform(-70, 70), rng.uniform(low + 90, max(low + 100, h - 40))
            a, half, tall = rng.uniform(-9, 9), rng.uniform(110, 160), rng.uniform(110, 170)
            out.append(self._shape([(x - half + a, y - tall / 2), (x + half, y - tall / 2 + a),
                                    (x + half - a, y + tall / 2), (x - half, y + tall / 2 - a)],
                                   rng.choice(("#FBF6E9", "#EFE4C8", "#DDE5E0")), 5))
        return out
