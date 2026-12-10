"""Mixed format: what each kind of scene draws in its main box. shots.py decides where that box is."""
from __future__ import annotations

import math

from . import plan as P
from .base import (DARK, GAP, INK, PAPER, WHITE, Z, Box, Fit, around, cols, fit, inset, number, room, rows)
from .parts import SPACE, Parts


class Kinds(Parts):
    def main_headline(self, box: Box) -> None:
        self.letters(self.s.text, box, "text")

    # ------------------------------------------------ source text
    def main_document(self, box: Box) -> None:
        """The quote, who it is to and its source, on one card. Highlights go behind exact words (see `marked`)."""
        s = self.s
        quote = "\u201c" + " ".join(s.quote.strip().strip('"\u201c\u201d').split()) + "\u201d"
        n = self.one_source(box, [(quote, "quote", 1.0)], ["quote"], marks=bool(s.marks))
        if s.marks:
            self.marked(n, quote)

    def marked(self, n: dict, quote: str) -> None:
        """Puts each highlight on the letters it covers, line by line. mixed.js draws it inside the line, behind those
        letters, so it has their exact place and size whatever the font size is."""
        lines = [p for p in n["parts"] if p["t"] == "ln" and p["f"] == "Courier Prime"]
        n["tan"] = self.artist.catalogue[n["card"].split()[0]]["highlight"]
        starts, at = [], 0
        for p in lines:
            at = quote.index(p["text"], at)
            starts.append(at)
            at += len(p["text"])
        seek, count = 0, 0
        for m, mark in enumerate(self.s.marks):
            want = " ".join(mark.text.split())
            a = quote.index(want, seek)
            b = seek = a + len(want)
            for p, la in zip(lines, starts):
                lo, hi = max(a, la), min(b, la + len(p["text"]))
                if lo < hi:
                    p.setdefault("hl", []).append([lo - la, hi - la, count, m])
                    count += 1

    def main_number(self, box: Box) -> None:
        """A figure and what it means, always on one sheet, with its source when it has one."""
        s = self.s
        body = [(s.big, "big", 2.4), (s.text, "title", 1.0)]
        if self.sourced:
            self.one_source(box, body, ["big", "text"], "big")
            return
        self.figure(box, body, "red" if s.bg != "red" else "navy")

    main_waffle = main_number

    def figure(self, box: Box, body: list[tuple[str, str, float]], colour: str) -> None:
        """Words of different sizes on one coloured sheet, which lands on a darker patch that has been waiting."""
        inner = room("paper.block", box)
        cells = rows(inner, *[w for *_, w in body], gap=SPACE)
        blocks = [fit(text, role, b[2], b[3], self.f) for (text, role, _), b in zip(body, cells)]
        w = max(b.w for b in blocks)
        h = sum(b.h for b in blocks) + SPACE * (len(blocks) - 1)
        w, h = around("paper.block", w, h)
        sheet = (box[0] + (box[2] - w) / 2, box[1] + (box[3] - h) / 2, w, h)
        parts = [self.paper("paper.block", sheet, colour)]
        at = sheet[1] + (h - sum(b.h for b in blocks) - SPACE * (len(blocks) - 1)) / 2
        for b, field in zip(blocks, ("big", "text")):
            parts += self.lines(b, (sheet[0], at, w, b.h), WHITE if colour in DARK else INK, field)
            at += b.h + SPACE
        turn = self.tilt(sheet, 1.4)
        self.hollow(inset(sheet, 26), turn)
        self.node("paper", sheet, parts, "big", turn, burst=True)

    def main_compare(self, box: Box) -> None:
        """Two sides. Two sources always get matching cards, the same letters and, side by side, the same top, so
        neither looks more important. Other pairs may be stepped."""
        s, n = self.s, len(self.s.items)
        how = self.shot.how
        if any(it.source for it in s.items):
            if how == "stagger":
                raise Fit("sources that are compared are never stepped")
            cells = (cols if how == "side" else rows)(box, *[1] * n, gap=GAP + 64)         # shadows included
            texts = [([(it.text, "body", 1.0)], it.source, it.to) for it in s.items]
            card, caps = self.choose("source_card", cells[0], texts)
            gap = GAP + 64
            span = n * card.w + (n - 1) * gap if how == "side" else n * card.h + (n - 1) * gap
            for i, (body, label, to) in enumerate(texts):
                if how == "side":
                    x, y = box[0] + (box[2] - span) / 2 + i * (card.w + gap), box[1] + (box[3] - card.h) / 2
                else:
                    x, y = box[0] + (box[2] - card.w) / 2, box[1] + (box[3] - span) / 2 + i * (card.h + gap)
                self.source_card(card, caps, x, y, body, label, {
                    "body": [f"items[{i}].text"], "label": f"items[{i}].source", "to": f"items[{i}].to"}, to,
                                 f"item{i}", n=i, pair=True)
            return
        if how == "stagger":
            x, y, w, h = box
            cells = ([(x + i * w * 0.14, y + i * (h / 2 + 14), w * 0.86, h / 2 - 14) for i in range(n)] if self.v else
                     [(x + i * (w / 2 + 14), y + i * h * 0.14, w / 2 - 14, h * 0.86) for i in range(n)])
        else:
            cells = (cols if how == "side" else rows)(box, *[1] * n, gap=GAP + 24 * self.sourced)
        for i, b in enumerate(cells):
            self.panel(i, b)

    # ------------------------------------------------ lists
    def main_checklist(self, box: Box) -> None:
        s, how = self.s, self.shot.how
        count = len(s.items)
        on_sheet = how == "sheet" and not self.sourced
        cells = rows(inset(box, 26, 24) if on_sheet else box, *[1] * count, gap=14)
        if how == "stagger":
            step = min(70.0, box[2] * 0.2 / max(1, count - 1))
            cells = [(x + (count - 1 - i if self.flip else i) * step, y, w - step * (count - 1), h)
                     for i, (x, y, w, h) in enumerate(cells)]
        side = min(cells[0][3] - 16, 96)
        if on_sheet:                                      # one sheet with rows; the others are separate strips
            self.node("ghost", box, [self.paper("doc.sheet", box, "white"), *[
                {"t": "tick", "x": b[0] + 18, "y": b[1] + (b[3] - side) / 2, "w": round(side), "h": round(side),
                 "m": ""} for b in cells]])
        for i, (it, b) in enumerate(zip(s.items, cells)):
            if not on_sheet and it.at_word:
                self.hollow(inset(b, 4))
            tick = (b[0] + 18, b[1] + (b[3] - side) / 2)
            words = (tick[0] + side + 22, b[1] + 8, b[2] - side - 62, b[3] - 16)
            self.node("item", b, [self.paper("paper.block", b, "cream" if on_sheet else "white"),
                                  {"t": "tick", "x": tick[0], "y": tick[1], "w": round(side), "h": round(side),
                                   "m": it.mark},
                                  *self.words(it.text, "body", words, f"items[{i}].text", INK, "left")],
                      f"item{i}", n=i)

    def main_steps(self, box: Box) -> None:
        s, n, how = self.s, len(self.s.items), self.shot.how
        x, y, w, h = box
        if how == "across":
            cells = cols(box, *[1] * n)
        elif how == "climb" and not self.v:
            tall = h * (0.62 if n > 2 else 0.76)
            cells = [(b[0], y + (h - tall) * (n - 1 - i) / max(1, n - 1), b[2], tall)
                     for i, b in enumerate(cols(box, *[1] * n))]
        elif how in ("climb", "zigzag"):
            shift = min(60.0, w * 0.24 / max(1, n - 1)) if how == "climb" else w * 0.16
            turns = [i if how == "climb" else i % 2 for i in range(n)]
            cells = [(x + k * shift, b[1], w - max(turns) * shift, b[3]) for k, b in zip(turns, rows(box, *[1] * n))]
        else:
            cells = rows(box, *[1] * n)
        for i, b in enumerate(cells):
            self.panel(i, b, tab=str(i + 1))

    def main_timeline(self, box: Box) -> None:
        n, how = len(self.s.items), self.shot.how
        x, y, w, h = box
        if how == "down":
            cells = [(x + 34, b[1], w - 34, b[3]) for b in rows(box, *[1] * n)]
            pins = [(b[0], b[1] + b[3] / 2) for b in cells]
        elif how == "stairs":
            shift = w * 0.22 / max(1, n - 1)
            cells = [(x + 34 + i * shift, b[1], w * 0.78 - 34, b[3]) for i, b in enumerate(rows(box, *[1] * n))]
            pins = [(b[0], b[1] + b[3] / 2) for b in cells]
        elif how == "across":
            cells = [(b[0], y + 26 * (i % 2), b[2], h - 26) for i, b in enumerate(cols(box, *[1] * n))]
            pins = [(b[0] + b[2] / 2, b[1] + 14) for b in cells]
        elif self.v:
            step = h / (n + 1)
            cells = [(x if i % 2 == 0 else x + w / 2 + 14, y + i * step, w / 2 - 14, 2 * step - GAP) for i in range(n)]
            pins = [(b[0] + (b[2] - 12 if i % 2 == 0 else 12), b[1] + 34) for i, b in enumerate(cells)]
        else:
            step, half = w / (n + 1), h / 2
            cells = [(x + i * step, y if i % 2 == 0 else y + half + 14, 2 * step - GAP, half - 14) for i in range(n)]
            pins = [(b[0] + b[2] / 2, b[1] + (b[3] - 12 if i % 2 == 0 else 12)) for i, b in enumerate(cells)]
        self.string(pins, [f"item{i}" for i in range(n)])
        for i, b in enumerate(cells):
            self.panel(i, b)

    # ------------------------------------------------ charts
    def main_bars(self, body: Box) -> None:
        s = self.s
        vals = [P.value(it.value) or 0.0 for it in s.items]
        top = max(vals) or 1.0
        upright = self.shot.how == "up"
        cells = cols(body, *[1] * len(vals)) if upright else rows(body, *[1] * len(vals))
        tags = [fit(it.value, "value", (b[2] if upright else b[2] * 0.42) - 60, 84, self.f)
                for it, b in zip(s.items, cells)]
        tag_w, tag_h = (max(around("paper.block", t.w, t.h)[k] for t in tags) for k in (0, 1))
        for i, (it, v, b, tag) in enumerate(zip(s.items, vals, cells, tags)):
            colour = self.accents[i % len(self.accents)]
            if upright:
                mid, name = rows(b, 1 - 120 / b[3], 120 / b[3], gap=12)
                space = mid[3] - tag_h - 14
                full = (mid[0] + mid[2] * 0.14, mid[1] + mid[3] - space, mid[2] * 0.72, space)
                long = space * v / top
                bar = (full[0], full[1] + space - long, full[2], long)
                tag_box = (mid[0], bar[1] - tag_h - 12, mid[2], tag_h)
            else:
                name, mid = rows(b, 0.85, 1, gap=10)
                space = mid[2] - tag_w - 14
                full = (mid[0], mid[1], space, mid[3])
                long = space * v / top
                bar = (full[0], full[1], long, full[3])
                tag_box = (bar[0] + long + 14, mid[1], tag_w, mid[3])
            self.hollow(full)
            if long >= 1:                                 # the mask shows exactly `long` of a bar that may be longer
                real = max(long, 24.0)
                sheet = (bar[0], bar[1], bar[2], real) if upright else (bar[0] + long - real, bar[1], real, bar[3])
                self.node("bar", bar, [self.paper("paper.block", sheet, colour)], f"item{i}", z=Z["item"],
                          how="up" if upright else "right", n=i)
            tb, parts = self.tag(tag, "paper.block", "white" if upright or s.bg != "cream" else "gold", tag_box,
                                 f"items[{i}].value", (0.5 if upright else 0, 1 if upright else 0.5))
            self.node("item", tb, parts, f"item{i}", n=i, how="flip")
            inner = room("paper.block", name)
            nb, parts = self.tag(fit(it.text, "body", inner[2], inner[3], self.f), "paper.block", "white", name,
                                 f"items[{i}].text", (0.5 if upright else 0, 0 if upright else 0.5))
            self.node("paper", nb, parts)

    def main_line(self, body: Box) -> None:
        s = self.s
        n, vals = len(s.items), [P.value(it.value) or 0.0 for it in s.items]
        plot, names = rows(body, 1 - 64 / body[3], 64 / body[3], gap=14)
        years = [float(it.text) for it in s.items if len(it.text) == 4 and it.text.isdigit()]
        at = years if len(years) == n and len(set(years)) == n else [float(i) for i in range(n)]
        step = plot[2] / n
        xs = [plot[0] + step / 2 + (plot[2] - step) * (a - at[0]) / (at[-1] - at[0]) for a in at]
        near = min((b - a for a, b in zip(xs, xs[1:])), default=step)
        blocks = [fit(it.value, "body", near - 34, 52, self.f) for it in s.items]
        lift = max(around("paper.block", b.w, b.h)[1] for b in blocks) + 60
        top = max(vals) or 1.0
        base = plot[1] + plot[3] - 12
        ys = [base - (plot[3] - lift - 24) * v / top for v in vals]        # always from zero
        floor = {"t": "rule", "x": plot[0] + 14, "y": base, "w": round(plot[2] - 28), "h": 5}
        back = [] if self.shot.how == "bare" else [self.paper(
            "paper.block" if self.sourced else "doc.sheet", plot, "white")]
        self.node("ghost", plot, [*back, floor])
        self.string(list(zip(xs, ys)), [f"item{i}" for i in range(n)])
        for i, (it, x, y, b) in enumerate(zip(s.items, xs, ys, blocks)):
            w, h = around("paper.block", b.w, b.h)
            tb, parts = self.tag(b, "paper.block", "gold", (x - w / 2, y - h - 26, w, h),
                                 f"items[{i}].value")
            self.node("item", tb, parts, f"item{i}", n=i, how="flip")
            cell = (x - (near - 10) / 2, names[1], near - 10, names[3])
            inner = room("paper.block", cell)
            nb, parts = self.tag(fit(it.text, "small", inner[2], inner[3], self.f), "paper.block", "white", cell,
                                 f"items[{i}].text", (0.5, 0))
            self.node("paper", nb, parts)

    def grid(self, box: Box) -> None:
        """A waffle's squares, next to its figure."""
        s = self.s
        part = P.share(s.big) or 0.0
        of = next((int(d) for d in [s.big.split("/")[-1].split()[-1]] if d.isdigit() and 2 <= int(d) <= 20), 100)
        across = {"tall": 5, "flat": 20}.get(self.shot.how, 10) if of == 100 else \
            of if self.shot.how == "flat" and of <= 10 else 2 if self.shot.how == "tall" else math.ceil(of / 2)
        down = math.ceil(of / across)
        cell = min(box[2] / across, box[3] / down)
        x0, y0 = box[0] + (box[2] - cell * across) / 2, box[1] + (box[3] - cell * down) / 2
        sheet = (x0, y0, cell * across, cell * down)
        colour = next(c for c in self.accents if c not in ("gold", "red"))
        self.node("item", sheet, [self.paper("paper.block", inset(sheet, -12), "white"), {
            "t": "cells", "x": x0, "y": y0, "w": round(sheet[2], 1), "h": round(sheet[3], 1), "n": of, "cols": across,
            "cell": round(cell, 2), "fill": round(part * of, 6), "c": PAPER[colour], "off": "#DCCFB0"}], "", 0,
            fill="big")

    # ------------------------------------------------ the peak, the close and chapter cards
    def main_peak(self, box: Box) -> None:
        s, across = self.s, number(self.item_id, self.key, "tear") % 2
        colour = "navy" if s.bg != "navy" else "teal"
        n = self.label(s.text, "head", box, colour, "text", "text", "doc.sheet", tilt=1.2)
        if n is None:
            raise Fit("a peak needs its text")
        n.update(burst=True, under=True)
        b = tuple(n["box"])
        # the cover is cut to the statement and torn in two on its word
        big = (b[0] - 12, b[1] - 12, b[2] + 24, b[3] + 24)
        paper, ask = "kraft" if s.bg != "kraft" else "cream", inset(big, 20)
        halves = rows(big, 1, 1, gap=-14) if across else cols(big, 1, 1, gap=-14)        # they meet under the tear
        for j, half in enumerate(halves):
            edges = ("b", "t")[j] if across else ("r", "l")[j]
            self.node("cover", half, [self.cut(half, paper, edges, 10), *self.words("?", "big", ask, "cover")], "text",
                      half=j)
        self.node("cover", big, [self.cut(big, paper, "lr"), *self.words("?", "big", ask, "cover")], "text",
                  z=Z["cover"] + 1)

    def main_close(self, box: Box) -> None:
        self.shot_title(box, "head")

    def shot_title(self, box: Box, role: str) -> None:
        """A large sign. Its key word is far larger, unless the words are too few or too many for that."""
        try:
            at, placed = len(self.nodes), len(self.placed)
            self.title(box, role)
        except Fit:
            del self.nodes[at:], self.placed[placed:]
            self.label(self.s.text, role, box, self.accents[0], "text", "text", "paper.block")

    def main_chapter(self, box: Box) -> None:
        card = self.page.card or {}
        num, title, kicker = str(card.get("num", "")), str(card.get("text", "")), str(card.get("kicker", ""))
        paper = [self.paper("doc.sheet", box, "white")]
        inner = room("doc.sheet", box)
        if self.shot.how == "over":
            top, body = rows(inner, 1, 2)
            n, k = cols(top, 1, 3)
        elif self.shot.how == "banner":
            n, body = cols(inner, 1, 4.2, gap=44)
            k, body = rows(body, 1, 2.6)
        else:
            n, body = cols(inner, 1, 2.6, gap=44)
            k, body = rows(body, 1, 4)
        paper += [self.paper("paper.block", n, "navy"),
                  *self.words(num, "big", room("paper.block", n), "card.num", WHITE),
                  *self.words(kicker, "body", k, "card.kicker", PAPER["teal"], "left"),
                  *self.words(title, "head", body, "card.text", INK, "left")]
        self.node("item", box, paper, rot=self.tilt(box, 1.2))
