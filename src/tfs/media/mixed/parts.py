"""Mixed format: the pieces a page is made of: papers, words, drawings, people, source cards and panels."""
from __future__ import annotations

import math
import random

from . import plan as P
from .base import (ACCENTS, APART, DARK, FONTS, GAP, HIDDEN, INK, PAPER, ROLE_FONT, SIZES, SPILL_X, SPILL_Y,
                   WHITE, Z, Artist, Block, Box, Card, Color, Fit, _font, _room, around, cols, fit, frame,
                   inset, marks, number, overlap, room, rows, torn, turned, width)
from .shots import Shot, Spot

REAL = ("item", "paper", "person", "bubble", "bar")       # nodes the viewer must be able to see whole
SHOULDERS = 0.24                                          # of a head's width, shown below the chin
SPACE = 22                                                # px between blocks of words on one sheet


class Parts:
    """Builds one page's nodes. Parts are placed in page pixels, then written relative to their node."""

    def __init__(self, page: P.Page, size: tuple[int, int], item_id: str, key: str, shot: Shot, flip: bool,
                 artist: Artist):
        self.page, self.s, self.f, self.shot, self.flip = page, page.spec, frame(size), shot, flip
        self.item_id, self.key, self.artist = item_id, key, artist
        self.params = artist.params
        self.asked: dict[int, dict] = {}                  # each drawing's name and real settings
        self.kept: list = []                              # keeps every drawing alive, so its id stays its own
        self.v, self.sourced = self.f.vertical, P.sourced(page.spec)
        self.rng = random.Random(f"{item_id}:{key}")
        self.nodes: list[dict] = []
        self.placed: list[str] = []                       # every piece of text and art put on the page
        self.drawn: list[P.Art] = []
        spare = [c for c in ACCENTS if c != self.s.bg]
        self.rng.shuffle(spare)
        self.accents = spare

    def draw(self, name: str, params: dict, seed: int):
        """A finished drawing. `settings` is what the library really used, seed-picked settings included."""
        piece = self.artist.draw(name, params, seed)
        self.kept.append(piece)
        self.asked[id(piece)] = {"name": name, "params": dict(params), "settings": getattr(piece, "settings", None)}
        return piece

    # ------------------------------------------------ parts
    def node(self, role: str, box: Box, parts: list[dict], cue: str = "", rot: float = 0.0, z: int | None = None,
             **more) -> dict:
        x, y = box[0], box[1]
        safe = [p["safe"] for p in parts if p.get("safe")]
        for p in (q for q in parts if q["t"] == "ln" and safe):
            w = width(p["text"], next(k for k, v in FONTS.items() if v[1] == p["f"]), p["s"])
            left = p["x"] + ((p["w"] - w) / 2 if p["a"] == "center" else 0)
            if not any(a - 1 <= left and b - 1 <= p["y"] and left + w <= a + c + 1 and p["y"] + p["h"] <= b + d + 1
                       for a, b, c, d in safe):
                raise Fit(f"{p['text']!r} would leave its paper")
        for p in parts:
            if p.get("safe"):
                p["safe"] = [round(a - b, 1) for a, b in zip(p["safe"], (x, y, 0, 0))]
            p["x"], p["y"] = round(p["x"] - x, 1), round(p["y"] - y, 1)
        n = {"id": f"{self.key}.{len(self.nodes)}", "role": role, "z": Z.get(role, Z["paper"]) if z is None else z,
             "box": [round(a, 1) for a in box], "rot": round(rot, 2), "parts": parts, "cue": cue, **more}
        self.nodes.append(n)
        return n

    def tilt(self, b: Box, most: float = 2.2) -> float:
        """A small turn, limited by the size of the piece so its corners never reach past the room kept for them:
        whatever the item id, a page that fits straight also fits turned."""
        limit = math.degrees(math.asin(min(1, 1.8 * min(SPILL_X, SPILL_Y) / max(b[2], b[3]))))
        return self.rng.uniform(0.35, 1) * min(most, limit) * self.rng.choice((-1, 1))

    def cut(self, box: Box, colour: Color, edges: str = "lr", deep: float = 7, hole: bool = False) -> dict:
        """Paper drawn by the browser: a page turn, the cover that tears in two, and the hollow where a piece will
        land (`hole`). All other paper is drawn by the library."""
        outer, face = torn(box[2], box[3], self.rng, edges, deep)
        return {"t": "cut", "x": box[0], "y": box[1], "w": round(box[2], 1), "h": round(box[3], 1),
                "c": PAPER.get(colour, colour), "outer": outer, "face": face, "hole": hole}

    def hollow(self, box: Box, rot: float = 0.0) -> None:
        self.node("ghost", box, [self.cut(box, self.shade(), "", 4, hole=True)], rot=rot)

    def picture(self, pieces: list, crop: list, x: float, y: float, w: float, h: float, **more) -> dict:
        """One picture, or one for each mood. It keeps how each was asked for, what it says and how it is marked; None
        means unknown."""
        said = [None if getattr(p, "words", None) is None else list(p.words) for p in pieces]
        known = [marks(p) for p in pieces]
        return {"t": "img", "x": x, "y": y, "w": round(w, 1), "h": round(h, 1),
                "files": [list(p.files) for p in pieces], "crop": crop, "words": said,
                "marks": [None if k is None else sorted(k) for k in known],
                "art": [self.asked[id(p)] for p in pieces], **more}

    def paper(self, kind: str, box: Box, colour: str) -> dict:
        """A piece of the library's paper whose sheet, shadow aside, is exactly this box."""
        low_w, low_h, high_w, high_h = SIZES[kind]
        if box[2] < low_w - 1 or box[3] < low_h - 1:
            kind, (low_w, low_h, high_w, high_h) = "paper.block", SIZES["paper.block"]
        k = min(1.0, high_w / box[2], high_h / box[3])
        size = {"w": max(low_w, round(box[2] * k)), "h": max(low_h, round(box[3] * k))}
        return self.sheet_of(self.draw(kind, {**size, "colour": colour}, self.rng.randrange(40)), kind, box, k)

    def sheet_of(self, piece, name: str, box: Box, k: float = 1.0) -> dict:
        if piece.text is None:
            raise ValueError(f"{name} does not say where words are safe")
        x0, y0, x1, y1 = piece.text                       # the safe area is centred on the sheet
        crop = _room(piece)
        ox, oy = box[0] + box[2] / 2 - (x0 + x1) / 2 / k, box[1] + box[3] / 2 - (y0 + y1) / 2 / k
        return self.picture([piece], crop, ox + crop[0] / k, oy + crop[1] / k, (crop[2] - crop[0]) / k,
                            (crop[3] - crop[1]) / k, paper=True,
                            safe=[ox + x0 / k, oy + y0 / k, (x1 - x0) / k, (y1 - y0) / k])

    def lines(self, block: Block, box: Box, colour: Color, of: str, align: str = "center", **more) -> list[dict]:
        """The block's lines, with their capitals centred top to bottom in the box as far as the hanging letters
        leave room for it. `of` is where the words come from: a plan field, or what the layout added."""
        name = ROLE_FONT[block.role]
        _, asc, desc, cap = _font(name)
        said = " ".join(block.lines)
        self.placed.append(said)
        x, y, w, h = box
        top = min(y + (h - block.h + block.drop) / 2, y + h - block.h)
        return [{"t": "ln", "x": x, "y": top + i * FONTS[name][2] * block.size, "w": round(w, 1), "s": block.size,
                 # this line height puts the top of the capitals at the top of the element
                 "lh": round((2 * cap - asc + desc) * block.size, 2), "h": round(cap * block.size, 1),
                 "f": FONTS[name][1], "c": colour, "a": align, "text": line, "of": of,
                 "whole": len(self.placed), **more}
                for i, line in enumerate(block.lines)]

    def words(self, text: str, role: str, box: Box, of: str, colour: Color = INK, align: str = "center") -> list[dict]:
        return self.lines(fit(text, role, box[2], box[3], self.f), box, colour, of, align) if text.strip() else []

    def tag(self, block: Block, kind: str, colour: str, box: Box, of: str,
            at: tuple[float, float] = (0.5, 0.5)) -> tuple[Box, list[dict]]:
        """Words on paper cut to fit them, placed in the box at `at` (0 to 1 across and down)."""
        w, h = around(kind, block.w, block.h)
        b = (box[0] + (box[2] - w) * at[0], box[1] + (box[3] - h) * at[1], w, h)
        return b, [self.paper(kind, b, colour), *self.lines(block, b, WHITE if colour in DARK else INK, of)]

    def label(self, text: str, role: str, box: Box, colour: str, of: str, cue: str = "", kind: str = "paper.strip",
              at: tuple[float, float] = (0.5, 0.5), tilt: float = 2.2, most: int = 9999) -> dict | None:
        """Words on their own piece of paper, in a box of their own. Torn paper never shares a page with a source."""
        if not text.strip():
            return None
        if self.sourced or box[3] < SIZES[kind][1] or box[2] < SIZES[kind][0]:
            kind = "paper.block"
        if kind == "paper.strip" and role == "head" and box[3] > 320:
            kind = "doc.sheet"                            # a strip can only be so tall
        inner = room(kind, (0, 0, box[2], min(box[3], SIZES[kind][3])))
        b, parts = self.tag(fit(text, role, inner[2], inner[3], self.f, most), kind, colour, box, of, at)
        return self.node("paper", b, parts, cue, self.tilt(b, tilt))

    def title(self, box: Box, role: str = "title") -> None:
        """The page's title, with its key word or number far larger than the rest: the words are stacked, or stand
        side by side in a wide, low box. If neither fits, it is all one size. The opening hook is set as large as a
        headline."""
        s, role = self.s, "head" if self.page.t0 <= 0 else role
        before, key, after = P.key_words(s)
        if self.shot.title == "poster" and (before or after):
            ways = (self._across, self._stacked) if box[2] > box[3] * 2.6 else (self._stacked, self._across)
            for way in ways:
                nodes, placed = len(self.nodes), len(self.placed)
                try:
                    way(box, [x for x in ((before, False), (key, True), (after, False)) if x[0]])
                    self.placed.append(" ".join(s.text.split()).upper())
                    return
                except Fit:
                    del self.nodes[nodes:], self.placed[placed:]
        kind = "paper.block" if self.shot.title == "block" else "paper.strip"
        self.label(s.text, role, box, self.accents[0], "text", "text", kind)

    def _words_of(self, cells: list[Box], words: list[tuple[str, bool]], sides: list[float]) -> None:
        """Each part of a title on its own paper. The key part is set first, then the rest well below its size."""
        size = 0
        for n in sorted(range(len(words)), key=lambda n: not words[n][1]):
            (t, key), b, at = words[n], cells[n], (sides[n], 0.5)
            if key:
                made = self.label(t, "head", b, self.accents[0], "text", "text", "paper.block", at, 1.6)
                size = next(p["s"] for p in made["parts"] if p["t"] == "ln")
            else:
                made = self.label(t, "title", b, self.accents[1 + n % 2], "text", "text", "paper.strip", at, 1.6,
                                  int(size / 1.4))
            made["seq"] = n                               # its place in the sentence

    def _stacked(self, box: Box, words: list[tuple[str, bool]]) -> None:
        sides = [0.0 if key else (0.12, 0.6)[n > 0] for n, (_, key) in enumerate(words)]
        self._words_of(rows(box, *[2.1 if key else 1 for _, key in words], gap=10), words,
                       [1 - x for x in sides] if self.flip else sides)

    def _across(self, box: Box, words: list[tuple[str, bool]]) -> None:
        wide = [max(3, len(t)) * (1.9 if key else 1.0) + 1.5 for t, key in words]
        cells = [b if key else (b[0], b[1] + b[3] * 0.2, b[2], b[3] * 0.62)
                 for b, (_, key) in zip(cols(box, *wide, gap=14), words)]
        mid = next(n for n, (_, key) in enumerate(words) if key)
        self._words_of(cells, words, [1.0 if n < mid else 0.0 if n > mid else 0.5 for n in range(len(words))])

    def image(self, name: str, params: dict, seed: int, box: Box, at: tuple[float, float] = (0.5, 1.0)) -> dict:
        """A drawing as large as the box allows, but never larger than it was drawn."""
        piece = self.draw(name, params, seed)
        x0, y0, x1, y1 = _room(piece)
        k = min(1.0, box[2] / (x1 - x0), box[3] / (y1 - y0))
        return self.picture([piece], [x0, y0, x1, y1], box[0] + (box[2] - (x1 - x0) * k) * at[0],
                            box[1] + (box[3] - (y1 - y0) * k) * at[1], (x1 - x0) * k, (y1 - y0) * k)

    def shape(self, name: str, params: dict, seed: int) -> tuple[float, float]:
        x0, y0, x1, y1 = _room(self.draw(name, params, seed))
        return x1 - x0, y1 - y0

    @staticmethod
    def where(part: dict) -> Box:
        return part["x"], part["y"], part["w"], part["h"]

    def art(self, art: P.Art, box: Box, at: tuple[float, float] = (0.5, 1.0)) -> dict:
        params = self.params(art)
        self.drawn.append(art)
        return self.image(art.name, params, number(self.item_id, art.name, sorted(params.items())), box, at)

    # ------------------------------------------------ people
    def stand(self, c: int, spot: Spot) -> dict:
        """Person c, with the largest head this spot allows. Everyone is placed after everything else, so a head, and
        the hair, scarf, hat or hand near it, stays clear of all words, things and the other person. People also keep
        well away from source text. A body ends behind the furniture, or shows the shoes: never in mid-air."""
        who, f = self.s.cast[c], self.f
        base = {**self.params(P.Art(name="person", params=who.look)), "body": "full" if spot.full else "desk"}
        if why := P.refused("person", base, self.artist.catalogue):
            raise Fit(why)
        moods = list(dict.fromkeys(m.mood for m in who.moods))
        pieces = [self.draw("person", {**base, "mood": m}, number(self.item_id, who.who)) for m in moods]
        first = pieces[0]
        if any((p.w, p.h) != (first.w, first.h) for p in pieces):
            raise ValueError(f"{who.who}'s faces are drawn at different sizes, so they cannot swap in place")
        if not all(p.faces for p in pieces):
            raise ValueError(f"the drawing of {who.who} does not say where the face is")
        hull_of = lambda found: tuple(pick(b[i] for b in found)  # noqa: E731
                                      for i, pick in enumerate((min, min, max, max)))
        # the first box is the head, in every mood. The others (long hair, a scarf, a hat, a hand) do not set the size
        # or the place of the head, but nothing may cover them either
        head = hull_of([p.faces[0] for p in pieces])
        keep = [head, *sorted({tuple(b) for p in pieces for b in p.faces[1:]})]
        x0, y0, x1, y1 = hull_of([*(_room(p) for p in pieces), *keep])
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(first.w, x1), min(first.h, y1)
        lowest, unit = max(b[3] for b in keep), min(f.w, f.h)
        zx, zy, zw, zh = f.zone
        ceiling, wide = zy + zh * spot.top, head[2] - head[0]
        others = [n for n in self.nodes if n["role"] in REAL]
        size = min(spot.most, wide / unit)                # never larger than it was drawn
        while size >= spot.least - 1e-6:
            k = size * unit / wide
            foot = f.ground - 8 if spot.full else max(f.ground + 34, ceiling + (y1 - y0) * k)
            top = foot - (y1 - y0) * k
            # shoulders always show: a head on its own looks like a ball on a desk
            low = max((lowest - y0) * k + 16, (head[3] - y0 + SHOULDERS * wide) * k)
            if top >= ceiling - 1 and top + low <= f.ground:
                for step in (0, 0.03, -0.03, 0.07, -0.07, 0.11, -0.11):
                    middle = zx + zw * ((1 - spot.x if self.flip else spot.x) + step)
                    middle = min(max(middle, zx + wide * k / 2), zx + zw - wide * k / 2)
                    left = middle - ((head[0] + head[2]) / 2 - x0) * k
                    hull = (left, top, (x1 - x0) * k, foot - top)
                    found = [(left + (a - x0) * k, top + (b - y0) * k, (d - a) * k, (e - b) * k) for a, b, d, e in keep]
                    if self._free(hull, found, others, spot.back):
                        return self._person(c, pieces, [x0, y0, x1, y1], hull, found, moods, spot)
            size -= 0.015
        raise Fit(f"{who.who} does not fit here with a face at least {spot.least:.0%} of the frame's short side; use "
                  f"fewer or shorter things on this page")

    def _free(self, hull: Box, found: list[Box], others: list[dict], back: bool) -> bool:
        f = self.f
        for spot in (inset(b, -14) for b in found):
            if spot[0] < 0 or spot[0] + spot[2] > f.w or overlap(spot, f.caps) or f.mark and overlap(spot, f.mark):
                return False
        for n in others:
            b = turned(tuple(n["box"]), n["rot"])
            if n["role"] == "person":
                theirs = [inset((b[0] + p["x"], b[1] + p["y"], p["w"], p["h"]), -14) for p in n["parts"]
                          if p["t"] == "face"]
                if back and any(overlap(x, b) for x in found) or not back and any(overlap(x, hull) for x in theirs):
                    return False
            elif any(overlap(inset(x, -14), b) for x in found) or n.get("src") and overlap(inset(hull, -APART), b):
                return False
        return True

    def _person(self, c: int, pieces: list, crop: list, hull: Box, found: list[Box], moods: list[str],
                spot: Spot) -> dict:
        parts = [self.picture(pieces, crop, *hull)]
        parts += [{"t": "face", "x": x, "y": y, "w": round(w, 1), "h": round(h, 1)} for x, y, w, h in found]
        swaps = [[f"mood{c}.{m}", moods.index(x.mood), x.mood] for m, x in enumerate(self.s.cast[c].moods) if m]
        return self.node("person", hull, parts, moods=swaps, who=c, z=Z["person"] - spot.back, full=spot.full)

    # ------------------------------------------------ source text
    def plain(self, card: Card, use: str, x: float, y: float) -> tuple[dict, Box]:
        """One of the catalogue's source cards at its own size, with its top left corner here, and its safe area. The
        finished piece must say the same as the catalogue."""
        piece = self.draw(card.name, {"size": card.size, **self.texture(card)},
                          number(self.item_id, self.key, use) % 40)
        if use not in (marks(piece) or ()) or piece.text is None:
            raise ValueError(f"the finished {card.name} is not marked {use}, so no source text can go on it")
        x0, y0, x1, y1 = piece.text
        if any(abs(a - b) > 1 for a, b in zip(piece.text, card.text)):
            raise ValueError(f"the safe area of the finished {card.name} is not the one in the catalogue")
        crop, ox, oy = _room(piece), x - card.paper[0], y - card.paper[1]
        part = self.picture([piece], crop, ox + crop[0], oy + crop[1], crop[2] - crop[0], crop[3] - crop[1], paper=True,
                            safe=[ox + x0, oy + y0, x1 - x0, y1 - y0], source=True)
        return part, tuple(part["safe"])

    def texture(self, card: Card) -> dict:
        """The same paper for every card in this film, so two sources never look different."""
        out = {}
        for key, allowed in self.artist.catalogue[card.name]["params"].items():
            if key != "size" and isinstance(allowed, list):
                out[key] = allowed[number(self.item_id, "source", key) % len(allowed)]
        return out

    def arrange(self, card: Card, body: list[tuple[str, str, float]], label: str, to: str,
                caps: dict[str, int]) -> tuple[list[Block], Block, Block | None] | None:
        """The words of a source card at the sizes this card allows, or None if they do not all fit."""
        w, h = card.text[2] - card.text[0], card.text[3] - card.text[1]
        small = caps.get("label", 9999)
        try:
            foot = fit(label, "label", w, h * 0.45 if body else h, self.f, small)
            who = fit(to, "label", w, h * 0.3, self.f, small) if to.strip() else None
            left = h - foot.h - SPACE * 1.6 - (who.h + SPACE if who else 0)
            cells = rows((0, 0, w, left), *[weight for *_, weight in body], gap=SPACE) if body else []
            return [fit(text, role, w, cell[3], self.f, caps.get(role, 9999))
                    for (text, role, _), cell in zip(body, cells)], foot, who
        except (Fit, ZeroDivisionError):
            return None

    def choose(self, use: str, box: Box, texts: list[tuple]) -> tuple[Card, dict[str, int]]:
        """The one card that every one of these texts fits, with the largest words, and those sizes. Cards that are
        compared always match, even when one has far less to say. Nothing is cut or shrunk below a readable size."""
        best = None
        for card in self.artist.cards(use):
            if card.w > box[2] + 0.5 or card.h > box[3] + 0.5 or ("vertical" if self.v else "wide") not in \
                    card.suits:
                continue
            made = [self.arrange(card, *t, {}) for t in texts]
            if None in made:
                continue
            caps: dict[str, int] = {}
            for blocks, foot, who in made:
                for b in [*blocks, foot, *([who] if who else [])]:
                    caps[b.role] = min(b.size, caps.get(b.role, 9999))
            if None in [self.arrange(card, *t, caps) for t in texts]:
                continue
            rank = (min([caps[role] for body, *_ in texts for _, role, _ in body] or [caps["label"]]),
                    -card.w * card.h)
            if best is None or rank > best[0]:
                best = (rank, card, caps)
        if best is None:
            raise Fit(f"no {use.replace('_', ' ')} holds {texts[0][1]!r} and its text at a readable size in "
                      f"{box[2]:.0f} x {box[3]:.0f} px; shorten it, use another layout or split the scene")
        return best[1], best[2]

    def source_card(self, card: Card, caps: dict[str, int], x: float, y: float, body: list[tuple[str, str, float]],
                    label: str, of: dict, to: str = "", cue: str = "", use: str = "source_card", **more) -> dict:
        """Everything one source says here, on one plain card: who it is to, its words, and its own label. It is one
        piece, so nothing in it moves by itself."""
        made = self.arrange(card, body, label, to, caps)
        if made is None:
            raise Fit(f"{label!r} and its text do not fit their card")
        blocks, foot, who = made
        part, (left, at, w, h) = self.plain(card, use, x, y)
        parts, end = [part], at + h
        if who:
            parts += self.lines(who, (left, at, w, who.h), self.artist.ink, of["to"], "left", source=True)
            at += who.h + SPACE
        spare = end - foot.h - SPACE * 1.6 - at - sum(b.h for b in blocks) - SPACE * (len(blocks) - 1)
        at += max(0.0, min(spare / 2, 60.0)) if body else 0.0
        for block, field in zip(blocks, of["body"]):
            parts += self.lines(block, (left, at, w, block.h), self.artist.ink, field, "left", source=True)
            at += block.h + SPACE
        if body:
            parts.append({"t": "rule", "x": left, "y": end - foot.h - SPACE * 0.8, "w": round(w * 0.3), "h": 4})
        parts += self.lines(foot, (left, end - foot.h, w, foot.h), self.artist.ink, of["label"], "left", source=True)
        return self.node("item", (x, y, card.w, card.h), parts, cue, src=True, card=f"{card.name} {card.size}",
                         sizes={b.role: b.size for b in [*blocks, foot]}, **more)

    def one_source(self, box: Box, body: list[tuple[str, str, float]], fields: list[str], cue: str = "",
                   **more) -> dict:
        """The page's one source card, as large as its words allow, in the middle of its box."""
        s = self.s
        card, caps = self.choose("source_card", box, [(body, s.source, s.to)])
        return self.source_card(card, caps, box[0] + (box[2] - card.w) / 2, box[1] + (box[3] - card.h) / 2, body,
                                s.source, {"body": fields, "label": "source", "to": "to"}, s.to, cue, **more)

    def source(self, box: Box) -> None:
        """The label of a chart's source, on its own plain card, at the left of its box."""
        card, caps = self.choose("source_label", box, [([], self.s.source, "")])
        self.source_card(card, caps, box[0], box[1] + (box[3] - card.h) / 2, [], self.s.source,
                         {"body": [], "label": "source"}, use="source_label")

    # ------------------------------------------------ groups of parts
    def credit(self, i: int, box: Box) -> tuple[Box, list[dict], list[Box]]:
        """Room for a picture's credit at the foot of its box. It is source text, so it gets a plain card too."""
        it = self.s.items[i]
        if not it.credit.strip():
            return box, [], []
        card, caps = self.choose("source_label", box, [([], it.credit, "")])
        x, y = box[0] + (box[2] - card.w) / 2, box[1] + box[3] - card.h
        _, foot, _ = self.arrange(card, [], it.credit, "", caps)
        part, (left, top, w, h) = self.plain(card, "source_label", x, y)
        return ((box[0], box[1], box[2], box[3] - card.h - 12),
                [part, *self.lines(foot, (left, top + (h - foot.h) / 2, w, foot.h), self.artist.ink,
                                   f"items[{i}].credit", source=True)],
                [(x, y, card.w, card.h)])

    def thing(self, i: int, box: Box) -> dict:
        """Item i as a drawing with its words on a paper tag under it. Both land together."""
        it = self.s.items[i]
        inner, parts, sheets = self.credit(i, box)
        held = bool(parts)
        tag = it.text
        foot = min(112.0, max(72.0, inner[3] * 0.22)) if tag else 0.0
        pic, low = rows(inner, inner[3] - foot - 8 * bool(tag), foot, gap=8)
        colour = self.accents[i % len(self.accents)]
        if tag:
            inner = room("paper.block", low)
            sheet, made = self.tag(fit(tag, "body", inner[2], inner[3], self.f), "paper.block", colour, low,
                                   f"items[{i}].text", (0.5, 0))
            sheets.append(sheet)
            parts += made
        parts.insert(0, self.art(it.art, pic, (0.5, 1.0 if tag else 0.6)))
        found = [self.where(parts[0]), *sheets]           # the sheets themselves, without their soft shadows
        x, y = min(b[0] for b in found), min(b[1] for b in found)
        hull = (x, y, max(b[0] + b[2] for b in found) - x, max(b[1] + b[3] for b in found) - y)
        return self.node("item", hull, parts, f"item{i}", 0.0 if held else self.tilt(hull, 2.5), act=it.act, n=i,
                         **({"src": True} if held else {}))

    def panel(self, i: int, box: Box, colour: str = "white", tab: str = "") -> dict:
        """Item i on its own sheet of paper: a drawing, a date or a figure, its words and a note. Before its word, a
        hollow in the page holds its place, so the page is never half empty."""
        it = self.s.items[i]
        if it.at_word and not it.credit.strip():          # nothing may lie around a source's name
            self.hollow(inset(box, HIDDEN))
        accent = self.accents[i % len(self.accents)]
        torn_paper = not self.sourced and min(box[2], box[3]) > 300 and number(self.item_id, self.key, "panel") % 2
        kind = "doc.sheet" if torn_paper else "paper.block"
        parts = [self.paper(kind, box, colour)]
        safe, inner = room(kind, box), inset(box, 30 if kind == "doc.sheet" else 18)
        if tab:
            side = min(110.0, inner[3] * 0.62, inner[2] * 0.3)
            n, inner = cols(inner, side, inner[2] - side - 18, gap=18)
            n = (n[0], n[1] if n[3] > n[2] * 2 else n[1] + max(0, n[3] - n[2] * 1.15) / 2, n[2],
                 min(n[3], n[2] * 1.15))
            parts += [self.paper("paper.block", n, accent),
                      *self.words(tab, "value", room("paper.block", n), "step number",
                                  WHITE if accent in DARK else INK)]
        inner, credit, _ = self.credit(i, inner)
        parts += credit
        if it.art.name:
            across = inner[2] > inner[3] * 1.5
            pic, inner = cols(inner, 1, 1.5, gap=16) if across else rows(inner, 1.4, 1, gap=10)
            parts.append(self.art(it.art, pic, (0.5, 0.5)))
        x, y = max(inner[0], safe[0]), max(inner[1], safe[1])
        inner = (x, y, min(inner[0] + inner[2], safe[0] + safe[2]) - x,
                 min(inner[1] + inner[3], safe[1] + safe[3]) - y)
        val, txt, note = rows(inner, 1.15 if it.value else 0, 1.4, 0.8 if it.note else 0, gap=10)
        bright = not self.sourced and accent != "gold"
        parts += self.words(it.value, "value", val, f"items[{i}].value", PAPER[accent] if bright else INK)
        parts += self.words(it.text, "body", txt, f"items[{i}].text")
        parts += self.words(it.note, "small", note, f"items[{i}].note")
        return self.node("item", box, parts, f"item{i}", 0.0 if credit else self.tilt(box, 1.4), act=it.act, n=i,
                         **({"src": True} if credit else {}))

    def things(self, items: list[int], box: Box) -> None:
        """Several items in one box, each as a drawing or, without one, on its own sheet."""
        if not items:
            return
        cells = (cols if box[2] > box[3] else rows)(box, *[1] * len(items), gap=GAP)
        for i, b in zip(items, cells):
            (self.thing if self.s.items[i].art.name else self.panel)(i, b)

    def shade(self) -> Color:
        """The page's own colour, a little darker: for places that are still empty."""
        c = PAPER.get(self.s.bg, PAPER["cream"])
        return "#" + "".join(f"{round(int(c[j:j + 2], 16) * 0.84):02X}" for j in (1, 3, 5))

    def string(self, pts: list[tuple[float, float]], cues: list[str], colour: Color = PAPER["red"]) -> None:
        """A red string pinned from point to point. Each stretch reaches its pin on that pin's word."""
        x, y = min(p[0] for p in pts) - 20, min(p[1] for p in pts) - 20
        w, h = max(p[0] for p in pts) + 20 - x, max(p[1] for p in pts) + 20 - y
        self.node("string", (x, y, w, h), [{"t": "string", "x": x, "y": y, "w": round(w), "h": round(h), "c": colour,
                                            "pts": [[round(a - x, 1), round(b - y, 1)] for a, b in pts],
                                            "cues": cues}])

    def letters(self, text: str, box: Box, cue: str = "") -> None:
        """A cut-out newspaper headline, one drawing per letter, with its key word the largest. Letters are sized for
        the widest they may be. They are never used for source text (plan.source_problems)."""
        wide = lambda c: {" ": 0.42}.get(c, 0.5 if c in "I1.,!'\":;-" else 0.98 if c in "MW%" else 0.8)  # noqa: E731
        flat = " ".join(text.upper().split())
        self.placed.append(flat)
        before, key, after = (t.upper() for t in P.key_words(self.s))
        groups = [(t, 1.45 if t == key and (before or after) else 1.0) for t in (before, key, after) if t]
        most, least = (190, 84) if self.v else (230, 96)
        for size in range(most, least - 1, -4):
            made: list[tuple[str, float]] = []
            for part, k in groups:
                line = ""
                for word in part.split():
                    trial = f"{line} {word}".strip()
                    if line and sum(map(wide, trial)) * size * k > box[2]:
                        made.append((line, size * k))
                        line = word
                    else:
                        line = trial
                made.append((line, size * k))
            if max(sum(map(wide, t)) * s for t, s in made) <= box[2] and sum(s for _, s in made) * 1.1 <= box[3]:
                break
        else:
            raise Fit(f"the headline {flat!r} does not fit in letters at least {least} px tall; shorten it")
        gap = 5.0
        cells, at = [], 0
        for text_line, s in made:
            ask, row = {"size": min(600, round(s * 1.25 / 20) * 20)}, []
            for ch in text_line:
                seed = number(self.item_id, self.key, at) % 97
                at += 1
                w, h = (0.42, 1.0) if ch == " " else self.shape("letters", {"text": ch, **ask}, seed)
                row.append((ch, seed, ask, min(w / h, wide("M")) * s))
            cells.append((row, s))
        long = max(sum(w for *_, w in row) + gap * (len(row) - 1) for row, _ in cells)
        grow = min(1.2, box[2] / long, box[3] / (sum(s for _, s in cells) * 1.1))
        if min(s for _, s in cells) * grow < least - 1:
            raise Fit(f"the headline {flat!r} does not fit in letters at least {least} px tall; shorten it")
        y, k = box[1] + (box[3] - sum(s for _, s in cells) * 1.1 * grow) / 2, 0
        for n, (row, s) in enumerate(cells):
            x = box[0] + (box[2] - sum(w for *_, w in row) * grow - gap * (len(row) - 1)) / 2
            for ch, seed, ask, w in row:
                if ch != " ":
                    img = self.image("letters", {"text": ch, **ask}, seed, (x, y, w * grow, s * grow), (0.5, 0.5))
                    self.node("paper", self.where(img), [{**img, "of": "text"}], cue, self.rng.uniform(-1.5, 1.5),
                              letter=k, line=n, ch=ch, all=" ".join(text.split()), tall=round(s * grow, 1))
                    k += 1
                x += w * grow + gap
            y += s * grow * 1.1

    def bubble(self, box: Box) -> None:
        """The question someone on this page asks."""
        c = next((c for c, p in enumerate(self.s.cast) if p.says), None)
        if c is not None:
            self.label(self.s.cast[c].says, "body", inset(box, 0, 14), "white", f"cast[{c}].says", f"says{c}",
                       "paper.block",
                       tilt=1).update(role="bubble", who=c)

    def point(self, c: int) -> None:
        """A tail on the bubble, towards the face of the person asking."""
        bubble = next(n for n in self.nodes if n["role"] == "bubble")
        person = next(n for n in self.nodes if n["role"] == "person" and n["who"] == c)
        face = next(p for p in person["parts"] if p["t"] == "face")
        x, y, w, h = bubble["box"]
        fx, fy = person["box"][0] + face["x"] + face["w"] / 2 - x, person["box"][1] + face["y"] - y
        if fy > h - 12:                                   # the face is below: the tail hangs from the bottom edge
            at = min(w - 60.0, max(60.0, fx))
            tip = (at + max(-26.0, min(26.0, (fx - at) / 2)), h + 24)
            pts = [(at - 22, h - 4), (at + 22, h - 4), tip]
        else:
            edge, out = (w, 26) if fx > w else (0, -26)
            pts = [(edge - out / 7, h / 2 - 20), (edge - out / 7, h / 2 + 20), (edge + out, h / 2 + 16)]
        bubble["parts"].append({"t": "tail", "x": 0, "y": 0, "w": round(w), "h": round(h),
                                "d": "M" + "L".join(f"{a:.1f} {b:.1f}" for a, b in pts) + "Z"})
