"""Cut and torn paper: page backgrounds, sheets, strips, tape, pins, newsprint, page turns, cut shapes and ransom
letters.

Adapted from newscollage.py in cloveric/claude-drawing-skill (MIT licence, copyright 2026 cloveric; the notice is in
assets/mixed/LICENSE-claude-drawing-skill.txt). Changes: only the fonts in this repo, and each word of newsprint
is one solid rough bar with no letter shapes in it, so the filler can never be read as words.

Every function returns a picture, plus the safe area for text and any named points.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .ink import (CREAM, GOLD, KRAFT, NAVY, RED, TEAL, blur, fbm1d, font, has_glyph, noise2d, rgb, smoothstep,
                  subseed, typeset)

PRINT, STOCK, NEWS = "#1F1C1A", "#FBF5E6", "#E6DDC5"
COLOURS = {"white": STOCK, "cream": CREAM, "kraft": KRAFT, "red": RED, "navy": NAVY, "teal": TEAL, "gold": GOLD,
           "mint": "#7FB5AE", "sage": "#A9B98A", "rose": "#D9A79A", "sky": "#A9C6D6", "news": NEWS}
PAGES = {k: COLOURS[k] for k in ("cream", "kraft", "mint", "sage", "rose", "sky")}
PAGES |= {"teal": "#4B9490", "navy": "#33476E"}
SIZES = {"vertical": (1200, 2080), "wide": (2080, 1200)}
FACES = ("anton", "playfair", "montserrat", "courier", "oswald", "bangers")
PAD = 26
Result = tuple[Image.Image, tuple[int, int, int, int] | None, dict[str, tuple[int, int]]]


class Sheet:
    """One piece of paper: its colour, what is printed on it, and its outline."""

    def __init__(self, w: int, h: int, colour: str, seed: int):
        self.w, self.h = int(w), int(h)
        self.rng = np.random.default_rng(subseed(seed, "sheet"))
        base = rgb(colour)
        self.core = np.clip(base + (1 - base) * .62, 0, 1)
        g = blur(self.rng.random((self.h, self.w)).astype(np.float32), .6)
        self.tooth = np.clip(.5 + (g - g.mean()) / (g.std() * 5), 0, 1)
        cloud = noise2d(self.h, self.w, 70, 3, self.rng)
        self.rgb = base * (1 + .035 * (cloud - .5) + .02 * (self.tooth - .5))[..., None]
        self.mask = np.ones((self.h, self.w), np.float32)

    def print(self, m: np.ndarray, colour: str = PRINT, alpha: float = .94) -> None:
        """Press ink into the paper: a little spread, and not quite even."""
        m = np.clip(np.maximum(m, blur(m, .35) * 1.08), 0, 1) * alpha * (.87 + .13 * self.tooth)
        self.rgb *= 1 - m[..., None] * (1 - rgb(colour))

    def tear(self, sides: str, depth: float = 11, rim: float = 9) -> Sheet:
        """Tear the named sides (t, r, b, l). Along the tear the pale inside of the paper shows. The rest is cut."""
        h, w, rng = self.h, self.w, self.rng
        paper, printed = np.ones((2, h, w), np.float32)
        fibres = Image.new("L", (w, h), 0)
        pen = ImageDraw.Draw(fibres)
        for side in "trbl":
            n, across = (w, h) if side in "tb" else (h, w)
            inward = np.arange(across, dtype=np.float32)[:, None]
            if side in sides:
                off = 2 + depth * (.6 + .45 * fbm1d(n, 70, 4, rng)) + 1.6 * fbm1d(n, 5, 3, rng)
                for _ in range(max(1, n // 260)):
                    bite, middle, wide = rng.uniform(.3, .9), rng.uniform(0, n), rng.uniform(14, 40)
                    off += bite * depth * np.exp(-((np.arange(n) - middle) / wide) ** 2)
                core = rim * np.clip(.35 + 1.1 * fbm1d(n, 45, 3, rng), 0, 1) + .6 * np.abs(fbm1d(n, 3, 2, rng))
                for t in rng.uniform(0, n - 1, n // 9):
                    o, length, lean = off[int(t)] + .8, rng.uniform(1.5, 6), rng.uniform(-4, 4)
                    a, b = (t, o), (t + lean, o - length)
                    pts = {"t": (a, b), "b": ((a[0], h - 1 - a[1]), (b[0], h - 1 - b[1])), "l": (a[::-1], b[::-1]),
                           "r": ((w - 1 - a[1], a[0]), (w - 1 - b[1], b[0]))}[side]
                    pen.line([tuple(map(float, q)) for q in pts], fill=190, width=1)
            else:
                kinks = np.sort(rng.uniform(.1, .9, 2)) * n
                off, core = np.interp(np.arange(n), [0, *kinks, n], rng.uniform(.6, 2.6, 4)), np.zeros(n)
            keep = [np.clip(inward - o + .5, 0, 1).astype(np.float32) for o in (off, off + core)]
            for mask, k in zip((paper, printed), keep):
                k = k[::-1] if side in "br" else k
                mask *= k if side in "tb" else k.T
        edge = np.clip(paper - printed, 0, 1)
        loose = np.asarray(blur(np.asarray(fibres, np.float32) / 255, .4)) * .8 * (1 - paper)
        pale = self.core * (.965 + .06 * self.tooth)[..., None]
        for m in (edge, loose):
            self.rgb = self.rgb * (1 - m[..., None]) + pale * m[..., None]
        self.mask = np.maximum(self.mask * paper, loose)
        return self

    def cut(self, jitter: float = 3) -> Sheet:
        """Scissor-cut to a slightly crooked four-sided shape."""
        w, h, r = self.w * 3, self.h * 3, lambda: float(self.rng.uniform(3, 3 + 3 * jitter))
        pts = [(r(), r()), (w - r(), r()), (w - r(), h - r()), (r(), h - r())]
        im = Image.new("L", (w, h), 0)
        ImageDraw.Draw(im).polygon(pts, fill=255)
        self.mask *= np.asarray(im.reduce(3), np.float32) / 255
        return self

    def wrinkle(self, amount: float, scale: float = 70) -> Sheet:
        """Glue ripples, lit from the upper left like everything else."""
        a, b = noise2d(self.h, self.w, scale, 3, self.rng), noise2d(self.h, self.w, scale * .45, 2, self.rng)
        gy, gx = np.gradient(blur(((1 - np.abs(2 * a - 1)) ** 4 * 3 + b * 2) * amount, 1.5))
        lit = (gx * .5 + gy * .7 + .5) / np.sqrt(gx ** 2 + gy ** 2 + 1) / .5
        self.rgb *= np.clip(1 + .5 * (lit - 1), .8, 1.15)[..., None]
        return self

    def picture(self, pad: int = PAD) -> Image.Image:
        """The finished piece with its soft shadow."""
        px = (np.clip(np.dstack([self.rgb, self.mask]), 0, 1) * 255 + .5).astype(np.uint8)
        page = Image.new("RGBA", (self.w + 2 * pad, self.h + 2 * pad), (0, 0, 0, 0))
        page.paste(Image.fromarray(px), (pad, pad))
        shadow = ImageChops.offset(page.getchannel("A"), 5,
                                   8).filter(ImageFilter.GaussianBlur(7)).point(lambda v: int(v * .42))
        back = Image.new("RGBA", page.size, (43, 27, 11, 0))
        back.putalpha(shadow)
        back.alpha_composite(page)
        return back

    def safe(self, inset_x: float, inset_y: float, pad: int = PAD) -> tuple[int, int, int, int]:
        return (round(pad + inset_x), round(pad + inset_y), round(pad + self.w - inset_x),
                round(pad + self.h - inset_y))


# ------------------------------------------------------------ newsprint that says nothing
def word_shape(x: float, y: float, w: float, unit: float, rng: np.random.Generator, plain: bool) -> np.ndarray:
    """A word as one solid bar with rough edges, standing on the line y. `unit` is the height of a small letter.
    Its middle is never broken, so it holds no letter shapes: separate marks of any kind can be misread as words.
    Headlines are `plain`, a hand-cut bar, because rough edges look like battlements at that size."""
    if plain:
        xs = np.linspace(x, x + w, 4)
        upper, lower = (np.stack([xs, y - rng.uniform(a, b, 4) * unit], 1) for a, b in ((.94, 1.04), (-.04, .06)))
        return np.vstack([upper, lower[::-1]])
    n = max(4, round(w / (unit * .24)))
    xs = np.repeat(np.linspace(x, x + w, n + 1), 2)[1:-1]
    top, low = rng.uniform(.78, 1, n), rng.uniform(0, .12, n)
    top[rng.random(n) < .16] += .42                              # the odd tall stem and tail, as in a line of type
    low[rng.random(n) < .08] -= .36
    upper, lower = (np.stack([xs, y - np.repeat(edge, 2) * unit], 1) for edge in (top, low))
    return np.vstack([upper, lower[::-1]])


def print_news(s: Sheet, columns: int, size: int = 13) -> None:
    """Headline, rules, and columns of word bars."""
    rng, margin, ss = s.rng, 22, 3
    page = Image.new("L", (s.w * ss, s.h * ss), 0)
    pen = ImageDraw.Draw(page)

    def line(x: float, y: float, width: float, tall: float, fill: bool = True) -> None:
        """One line of words, spread to fill the column."""
        unit, words, used = tall * .5, [], 0.0
        while used + (w := rng.uniform(1.6, 7) * unit) + unit * .6 * len(words) < width:
            words.append(w)
            used += w
        gap = (width - used) / (len(words) - 1) if fill and len(words) > 1 else unit * .6
        for w in words:
            pen.polygon([tuple(q) for q in (word_shape(x, y, w, unit, rng, tall > size) * ss).tolist()], fill=255)
            x += w + gap

    def rule(x0: float, y0: float, x1: float, y1: float, shade: int = 255) -> None:
        pen.rectangle([round(v * ss) for v in (x0, y0, x1, y1)], fill=shade)

    wide, y = s.w - 2 * margin, margin + size
    line(margin, y, wide * .3, size, False)
    y += 8
    rule(margin, y, s.w - margin, y + 1)
    for _ in range(2):
        y += size * 3.2
        line(margin, y, wide * rng.uniform(.8, 1), size * 3, False)
    y += size * 1.4
    rule(margin, y, s.w - margin, y + 3)
    y += size * .8
    col = (wide - (columns - 1) * 16) / columns
    for c in range(columns):
        x, yy, left = margin + c * (col + 16), y + size, int(rng.integers(3, 9))
        while yy < s.h - margin:
            left -= 1
            line(x, yy, col * (1 if left else rng.uniform(.3, .8)), size, left > 0)
            yy += size * 1.28
            if not left:
                left, yy = int(rng.integers(4, 11)), yy + (size * .9 if rng.random() < .25 else 0)
        if c:
            rule(x - 9, y, x - 8, s.h - margin, 180)
    s.print(np.asarray(page.reduce(ss), np.float32) / 255, alpha=.64)


# ------------------------------------------------------------ pieces
def newsprint(w: int, h: int, sides: str, seed: int) -> Result:
    s = Sheet(w, h, NEWS, seed)
    print_news(s, max(1, round(w / 250)))
    s.tear(sides, 12, 9).wrinkle(.8)
    return s.picture(), None, {}


def background(shape: str, colour: str, news: bool, seed: int) -> Result:
    """A full page: paper grain, soft creases and, if asked, faint torn newsprint at its edges."""
    w, h = SIZES[shape]
    im = Image.fromarray((np.clip(Sheet(w, h, PAGES[colour], seed).wrinkle(.10).rgb, 0,
                                  1) * 255).astype(np.uint8)).convert("RGBA")
    if news:
        rng = np.random.default_rng(subseed(seed, "scraps"))
        spots = {"vertical": ((-.16, .02), (.78, .45), (-.1, .8)),
                 "wide": ((-.08, -.1), (.8, .42), (-.1, .7), (.62, -.2))}[shape]
        for i, (x, y) in enumerate(spots):
            piece = newsprint(int(rng.integers(440, 620)), int(rng.integers(420, 620)), "trbl", seed + i)[0]
            piece = piece.rotate(float(rng.uniform(-7, 7)), Image.BICUBIC, expand=True)
            piece.putalpha(piece.getchannel("A").point(lambda v: int(v * .42)))
            at = round((x + rng.uniform(-.03, .03)) * w), round((y + rng.uniform(-.03, .03)) * h)
            im.alpha_composite(piece, (max(0, at[0]), max(0, at[1])), (max(0, -at[0]), max(0, -at[1])))
    yy, xx = np.ogrid[0:h, 0:w]
    d = np.hypot((xx - w / 2) / (w * .75), (yy - h / 2) / (h * .72)).astype(np.float32)
    px = np.asarray(im.convert("RGB"), np.float32) * (1 - .2 * np.clip(d - .45, 0, 1))[..., None]
    return Image.fromarray(px.astype(np.uint8)), None, {}


def torn(w: int, h: int, colour: str, seed: int) -> Result:
    """A clean torn sheet for a quote or a document."""
    s = Sheet(w, h, COLOURS[colour], seed).tear("trbl", 11, 9).wrinkle(.14)
    return s.picture(), s.safe(50, 50), {"tape": (PAD + s.w // 2, PAD + 14)}


def strip(w: int, h: int, colour: str, seed: int) -> Result:
    """A strip for a headline, torn at both ends."""
    s = Sheet(w, h, COLOURS[colour], seed).tear("lr", 10, 7).wrinkle(.12)
    return s.picture(), s.safe(38, max(8, h * .12)), {}


def block(w: int, h: int, colour: str, seed: int) -> Result:
    """A scissor-cut rectangle for bars, tiles, waffle squares and cards."""
    s = Sheet(w, h, COLOURS[colour], seed).cut(max(1, min(3.5, min(w, h) * .05)))
    s.wrinkle(.10)
    inset = max(6, min(w, h) * .1)
    return s.picture(), s.safe(inset, inset), {"base": (PAD + s.w // 2, PAD + s.h)}


def dot(size: int, colour: str, seed: int) -> Result:
    """A disc cut with scissors: many short straight cuts."""
    s = Sheet(size, size, COLOURS[colour], seed)
    n = max(26, size // 7)
    t = (np.arange(n) + s.rng.uniform(-.3, .3, n)) / n * 2 * np.pi
    r = size * 1.5 - 3 - s.rng.uniform(0, size * .04, n)
    im = Image.new("L", (size * 3, size * 3), 0)
    ImageDraw.Draw(im).polygon([(size * 1.5 + float(np.cos(a) * q), size * 1.5 + float(np.sin(a) * q)) for a,
                                q in zip(t, r)],
                               fill=255)
    s.mask *= np.asarray(im.reduce(3), np.float32) / 255
    return s.picture(), s.safe(size * .2, size * .2), {}


def tape(w: int, colour: str, seed: int) -> Result:
    """Masking tape with ragged ends. Solid, so a face or a word can never show through it."""
    s = Sheet(w, 64, {"cream": "#E6D6A8", "teal": "#8FBDB7", "red": "#D98A82"}[colour], seed)
    ends = s.rng.uniform(0, 7, (2, 64))
    x = np.arange(s.w)[None]
    s.mask *= ((x >= ends[0][:, None]) & (x < s.w - ends[1][:, None])).astype(np.float32)
    s.rgb *= (1 + .05 * fbm1d(s.w, 4, 2, s.rng))[None, :, None]
    return s.picture(), None, {}


def pin(colour: str, seed: int) -> Result:
    """A round push pin seen from above."""
    size = 92
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    s = Sheet(size, size, COLOURS[colour], seed)
    ball, top = np.hypot(xx - 46, yy - 46), np.hypot(xx - 42, yy - 40)
    s.mask = np.clip(40.5 - ball, 0, 1)
    s.rgb *= (1.06 - .30 * smoothstep(8, 44, np.hypot(xx - 34, yy - 30)))[..., None]
    s.rgb *= (1 - .28 * np.clip(1.6 - np.abs(top - 24), 0, 1))[..., None]
    shine = np.clip(1 - np.hypot(xx - 33, yy - 30) / 8, 0, 1)[..., None]
    s.rgb = s.rgb * (1 - .85 * shine) + .85 * shine
    return s.picture(), None, {"tip": (PAD + 46, PAD + 46)}


def wipe(shape: str, colour: str, seed: int) -> Result:
    """A sheet bigger than the frame that slides across to turn the page. Torn on the two edges that show."""
    w, h = SIZES[shape]
    more_w, more_h, sides = (100, 220, "tb") if shape == "vertical" else (220, 100, "lr")
    s = Sheet(w + more_w, h + more_h, COLOURS[colour], seed).tear(sides, 26, 18).wrinkle(.3)
    return s.picture(20), None, {}


# ------------------------------------------------------------ ransom letters
STYLES = {"white": (STOCK, PRINT), "navy": (NAVY, STOCK), "red": (RED, STOCK), "gold": (GOLD, PRINT),
          "pale": ("#F1ECE0", RED), "teal": (TEAL, STOCK), "news": (NEWS, PRINT)}


def _looks(text: str, size: int, seed: int, papers: str = "", faces: str = ""):
    """The paper, typeface, measurements, tilt and height of each character, or None for a space. The papers and
    typefaces come from the seed, or from the lists given, with one name for each character that is not a space."""
    rng = np.random.default_rng(subseed(seed, "letters"))
    given, last, n = (papers.split(), faces.split()), -1, 0
    for ch in text:
        if ch == " ":
            yield None
            continue
        style = int(rng.choice([i for i in range(len(STYLES)) if i != last]))
        if given[0]:
            style = list(STYLES).index(given[0][n])
        last = style
        # old-style figures and a round 0 read as other characters, and one face has no small letters
        odd = ("playfair", "montserrat") if ch == "0" else ("playfair",) if ch.isdigit() else \
            ("bangers",) if ch.islower() else ()
        face = str(rng.choice([f for f in FACES if f not in odd and has_glyph(f, ch)]))
        if given[1]:
            face = given[1][n]
        f = font(face, round(size * rng.uniform(.94, 1.08)))
        x0, y0, x1, y1 = f.getbbox(ch, anchor="ls")
        tall, pad = y1 - y0, size * rng.uniform(.1, .17)
        small = tall < size * .45                                  # a full stop still gets a letter-sized scrap
        w = max(round(x1 - x0 + 2 * pad), round(size * .34))
        h = round(size * rng.uniform(.98, 1.1)) if small else max(round(tall + 2 * pad), round(size * .98))
        low = h - pad if small and y0 > -size * .4 else (h + tall) / 2
        low = pad + tall if small and y1 < -size * .3 else low
        at = (w - (x1 - x0)) / 2 - x0, low - y1
        yield ch, list(STYLES)[style], face, f, (w, h), at, float(rng.uniform(-5, 5)), \
            float(rng.uniform(-.05, .05)) * size
        n += 1


def letter_looks(text: str, size: int, seed: int) -> dict[str, str]:
    """The papers and typefaces the seed picks, with one name for each character that is not a space."""
    looks = [q for q in _looks(text, size, seed) if q]
    return {"papers": " ".join(q[1] for q in looks), "faces": " ".join(q[2] for q in looks)}


def letters(text: str, size: int, seed: int, papers: str = "", faces: str = "") -> Result:
    """Each character cut from its own paper in its own typeface. `c0`, `c1`... mark the middle of each one."""
    pieces, x, word = [], 0.0, None
    for look in _looks(text, size, seed, papers, faces):
        if look is None:
            x, word = x + size * .34, None
            continue
        ch, style, _, f, (w, h), at, tilt, dy = look
        paper, colour = STYLES[style]
        s = Sheet(w, h, paper, seed * 101 + len(pieces))
        im, word = typeset((w, h), at, ch, f, (x, 0, size), word=word)
        s.print(np.asarray(im, np.float32) / 255,
                colour) if rgb(colour).sum() < 1.6 else _knock(s, np.asarray(im, np.float32) / 255)
        s.cut(max(2.0, size * .03))
        tile = s.picture(14).rotate(tilt, Image.BICUBIC, expand=True)
        pieces.append((tile, x, dy))
        x += w * .98 + size * .03
    if not pieces:
        raise ValueError("letters needs at least one character that is not a space")
    edge = round(size * .08) + 22
    page_h = max(round(t.height + 2 * abs(dy)) for t, _, dy in pieces) + 8
    page = Image.new("RGBA", (round(x + pieces[-1][0].width * .2) + 2 * edge, page_h), (0, 0, 0, 0))
    spots = {}
    for i, (tile, left, dy) in enumerate(pieces):
        at = round(edge - 14 + left), round((page_h - tile.height) / 2 + dy)
        page.alpha_composite(tile, at)
        spots[f"c{i}"] = (at[0] + tile.width // 2, at[1] + tile.height // 2)
    return page, None, spots


def _knock(s: Sheet, m: np.ndarray) -> None:
    """Pale type on coloured paper."""
    pale = rgb(STOCK) * (1 + .02 * (s.tooth - .5))[..., None]
    s.rgb = s.rgb * (1 - m[..., None]) + pale * m[..., None]
