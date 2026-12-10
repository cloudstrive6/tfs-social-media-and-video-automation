"""Brush-pen drawing on a transparent sheet: flat colour, hard cel shadows, a wobbling ink line, paper grain, a white
scissor-cut rim and a soft shadow. Every drawing comes out as three re-inked pictures of the same thing.

Adapted from cartoon.py and core.py in cloveric/claude-drawing-skill (MIT licence, copyright 2026 cloveric; the
notice is in assets/mixed/LICENSE-claude-drawing-skill.txt). Changes: one layer instead of named groups, cropped and
tiled buffers for speed, merged outlines, and only the fonts in this repo, so a drawing never depends on the machine.

Draw back to front: each fill hides the ink and colour under it.
"""
from __future__ import annotations

import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from scipy import ndimage

REPO = Path(__file__).resolve().parents[5]
FONTS = {"anton": REPO / "assets/fonts/Anton-Regular.ttf", "montserrat": REPO / "assets/fonts/Montserrat-ExtraBold.ttf",
         **{k: REPO / "assets/mixed/fonts" / f for k, f in
            {"bangers": "Bangers-Regular.ttf", "hand": "Mansalva-Regular.ttf", "courier": "CourierPrime-Bold.ttf",
             "playfair": "PlayfairDisplay-ExtraBold.ttf", "oswald": "Oswald-Bold.ttf"}.items()}}

INK, WHITE, RIM = "#231C18", "#FFFDF6", "#FBF6E9"
CREAM, KRAFT, RED, NAVY, TEAL, GOLD = "#EFE4C8", "#C9A173", "#C8202F", "#1B2A49", "#2B8A8A", "#F2B632"
LIGHT = np.array([-0.552, -0.834], np.float32)          # the same upper-left light for every piece
TILE = 1024
Pts = np.ndarray | list


def rgb(colour: str | np.ndarray) -> np.ndarray:
    if isinstance(colour, str):
        return np.array([int(colour[i:i + 2], 16) for i in (1, 3, 5)], np.float32) / 255
    return np.asarray(colour, np.float32)


def darker(colour: str, k: float = 0.78) -> str:
    """A cel-shadow tone: darker and a little cooler, never grey."""
    c = np.clip(rgb(colour) * k * [0.99, 0.97, 1.02], 0, 1)
    return "#" + "".join(f"{round(float(v) * 255):02X}" for v in c)


def subseed(seed: int, name: str) -> int:
    """A stable number for a named part, so redrawing one part never changes another."""
    return zlib.crc32(f"{seed}:{name}".encode())


def smoothstep(a: float, b: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def blur(a: np.ndarray, sigma: float) -> np.ndarray:
    return ndimage.gaussian_filter(a, sigma, truncate=3.0)


def fbm1d(n: int, scale: float, octaves: int, rng: np.random.Generator) -> np.ndarray:
    """Smooth 1D noise in about -1 to 1."""
    x, out, amp, total = np.arange(n, dtype=np.float32), np.zeros(n, np.float32), 1.0, 0.0
    for o in range(octaves):
        k = max(2, int(n / scale * 2 ** o) + 2)
        out += amp * np.interp(x, np.linspace(0, n - 1, k), rng.random(k) * 2 - 1).astype(np.float32)
        total, amp = total + amp, amp * 0.5
    return out / total


def noise2d(h: int, w: int, scale: float, octaves: int, rng: np.random.Generator) -> np.ndarray:
    """Smooth 2D noise, stretched to 0 to 1."""
    out, amp = np.zeros((h, w), np.float32), 1.0
    for o in range(octaves):
        gh, gw = (max(2, int(v / scale * 2 ** o) + 2) for v in (h, w))
        grid = Image.fromarray(rng.random((gh, gw)).astype(np.float32))
        out += amp * np.asarray(grid.resize((w, h), Image.BICUBIC), np.float32)
        amp *= 0.5
    return (out - out.min()) / (np.ptp(out) + 1e-6)


@lru_cache(maxsize=1)
def _stock() -> dict[str, np.ndarray]:
    """Seamless 1024 px tiles of paper tooth, lit grain, slow colour drift and edge wander, made once per process."""
    rng = np.random.default_rng(2026)

    def periodic(cells: int, octaves: int) -> np.ndarray:
        out, amp = np.zeros((TILE, TILE), np.float32), 1.0
        for o in range(octaves):
            k = cells * 2 ** o
            step = TILE // k
            grid = np.pad(rng.random((k, k)).astype(np.float32), 4, mode="wrap")
            big = Image.fromarray(grid).resize(((k + 8) * step,) * 2, Image.BICUBIC)
            out += amp * np.asarray(big, np.float32)[4 * step:4 * step + TILE, 4 * step:4 * step + TILE]
            amp *= 0.5
        return out

    def unit(a: np.ndarray) -> np.ndarray:
        return (a - a.min()) / np.ptp(a)

    def score(a: np.ndarray) -> np.ndarray:
        return (a - a.mean()) / a.std()

    g = score(ndimage.gaussian_filter(rng.random((TILE, TILE)).astype(np.float32), 0.7, mode="wrap"))
    m = score(periodic(256, 2))
    tooth = np.clip(0.5 + (0.45 * g + 0.75 * m) / 3.4, 0, 1)
    soft = ndimage.gaussian_filter(0.35 * g + m, 1.0, mode="wrap")
    slope = [np.roll(soft, -1, axis) - np.roll(soft, 1, axis) for axis in (1, 0)]
    lit = -(slope[0] * LIGHT[0] + slope[1] * LIGHT[1])
    bump = np.clip(score(lit), -3, 3)
    grain = 1 + 0.8 * (0.026 * bump + 0.016 * (tooth - 0.5))
    return {k: v.astype(np.float32) for k, v in
            dict(tooth=tooth, grain=grain, drift=unit(periodic(16, 3)), wander=unit(periodic(64, 2))).items()}


# ------------------------------------------------------------ shapes as points
def spline(pts: Pts, per: int = 12, closed: bool = True) -> np.ndarray:
    """A smooth curve (Catmull-Rom) through control points."""
    P = np.asarray(pts, np.float32)
    if closed:
        a, b, c, d = np.roll(P, 1, 0), P, np.roll(P, -1, 0), np.roll(P, -2, 0)
    else:
        Q = np.vstack([P[:1] * 2 - P[1:2], P, P[-1:] * 2 - P[-2:-1]])
        a, b, c, d = Q[:-3], Q[1:-2], Q[2:-1], Q[3:]
    t = np.linspace(0, 1, per, endpoint=False, dtype=np.float32)[None, :, None]
    a, b, c, d = (q[:, None, :] for q in (a, b, c, d))
    out = 0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t ** 2 + (3 * b - a - 3 * c + d) * t ** 3)
    out = out.reshape(-1, 2)
    return out if closed else np.vstack([out, P[-1:]])


def resample(pts: Pts, step: float, closed: bool = False) -> np.ndarray:
    P = np.asarray(pts, np.float32)
    if closed:
        P = np.vstack([P, P[:1]])
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(P, axis=0).T))])
    n = max(3, int(s[-1] / step) + 1)
    at = np.linspace(0, s[-1], n, endpoint=not closed)
    return np.stack([np.interp(at, s, P[:, 0]), np.interp(at, s, P[:, 1])], 1).astype(np.float32)


def poly(pts: Pts) -> np.ndarray:
    """A straight-sided shape with dense edges, so its ink line stays on the corners."""
    return resample(np.asarray(pts, np.float32), 6, True) if len(pts) > 2 else np.asarray(pts, np.float32)


def place(pts: Pts, x: float = 0, y: float = 0, scale: float = 1, rot: float = 0) -> np.ndarray:
    """Scale, turn counter-clockwise by `rot` degrees, then move."""
    P, t = np.asarray(pts, np.float32) * scale, np.deg2rad(rot)
    c, s = np.cos(t), np.sin(t)
    return np.stack([x + P[:, 0] * c + P[:, 1] * s, y - P[:, 0] * s + P[:, 1] * c], 1).astype(np.float32)


def oval(x: float, y: float, rx: float, ry: float | None = None, rot: float = 0) -> np.ndarray:
    ry = rx if ry is None else ry
    t = np.linspace(0, 2 * np.pi, max(28, int(2 * np.pi * max(rx, ry) / 5)), endpoint=False)
    return place(np.stack([np.cos(t) * rx, np.sin(t) * ry], 1), x, y, 1, rot)


def arc(x: float, y: float, rx: float, ry: float, a0: float, a1: float) -> np.ndarray:
    """Part of an ellipse, in degrees clockwise on screen from the right."""
    t = np.deg2rad(np.linspace(a0, a1, max(8, int(abs(a1 - a0) / 6))))
    return np.stack([x + np.cos(t) * rx, y + np.sin(t) * ry], 1).astype(np.float32)


def box(x0: float, y0: float, x1: float, y1: float, r: float = 0) -> np.ndarray:
    """A rectangle with round corners."""
    if r <= 0:
        return poly([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
    corners = ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180))
    return resample(np.vstack([arc(x, y, r, r, a, a + 90) for x, y, a in corners]), 6, True)


def tube(pts: Pts, w0: float, w1: float, smooth: bool = True) -> np.ndarray:
    """A limb or pipe: a thick line with rounded ends, as an outline."""
    P = resample(spline(pts, closed=False) if smooth and len(pts) > 2 else pts, 5)
    T = np.gradient(P, axis=0)
    T /= np.hypot(T[:, 0], T[:, 1])[:, None] + 1e-6
    N = np.stack([-T[:, 1], T[:, 0]], 1)
    w = np.linspace(w0, w1, len(P))[:, None] / 2
    turn = np.linspace(0, np.pi, 9)[1:-1, None]
    end = P[-1] + (N[-1] * np.cos(turn) + T[-1] * np.sin(turn)) * w1 / 2
    start = P[0] - (N[0] * np.cos(turn) + T[0] * np.sin(turn)) * w0 / 2
    return np.vstack([P + N * w, end, (P - N * w)[::-1], start]).astype(np.float32)


# ------------------------------------------------------------ type, and the list of what can be read on a piece
@dataclass
class Said:
    """Something readable on a piece: what it says, where its middle is and how tall it is."""
    text: str
    x: float
    y: float
    tall: float
    shown: bool = True                # False once everything drawn over it has hidden all of it


_SAID: ContextVar[list[Said] | None] = ContextVar("said", default=None)


@contextmanager
def listening() -> Iterator[list[Said]]:
    """Collect everything readable that is drawn while this is open, whatever it is drawn on."""
    said: list[Said] = []
    token = _SAID.set(said)
    try:
        yield said
    finally:
        _SAID.reset(token)


def _say(text: str, x: float, y: float, tall: float) -> Said:
    """Only the two helpers that draw something readable call this: `typeset`, and `Ink.sign` for signs made of
    shapes. So the list is made by the drawing itself and cannot differ from it."""
    one = Said(text, x, y, tall)
    if (said := _SAID.get()) is not None:
        said.append(one)
    return one


def typeset(size: tuple[int, int], at: tuple[float, float], s: str, f: ImageFont.FreeTypeFont,
            where: tuple[float, float, float], stroke: int = 0, word: Said | None = None) -> tuple[Image.Image, Said]:
    """Set type on a new mask, and list it. No other code may set type. `where` is its middle on the piece (x, y) and
    its height. Give `word` to carry on a word that is drawn one character at a time. Never cache a drawing that has
    type in it: the second time, nothing would be listed."""
    im = Image.new("L", size, 0)
    ImageDraw.Draw(im).text(at, s, font=f, fill=255, anchor="ls", stroke_width=stroke)
    if word is None:
        return im, _say(s, *where)
    word.text += s
    return im, word


def reading_order(said: list[Said]) -> tuple[str, ...]:
    """Every word that still shows, line by line from the top, and left to right in each line."""
    lines: list[list[Said]] = []
    for one in sorted((s for s in said if s.shown), key=lambda s: s.y):
        if lines and one.y - lines[-1][0].y < 0.5 * min(one.tall, lines[-1][0].tall):
            lines[-1].append(one)
        else:
            lines.append([one])
    return tuple(word for line in lines for one in sorted(line, key=lambda s: s.x) for word in one.text.split())


@lru_cache(maxsize=256)
def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS[name]), size, layout_engine=ImageFont.Layout.BASIC)


@lru_cache(maxsize=512)
def has_glyph(name: str, ch: str) -> bool:
    f = font(name, 40)
    return bytes(f.getmask(ch)) != bytes(f.getmask("￿"))


class Ink:
    """One drawing: colour and ink on a transparent sheet."""

    def __init__(self, w: int, h: int, seed: int = 0):
        self.w, self.h, self.seed = w, h, seed
        self.rng = np.random.default_rng(seed)
        self.paint = np.zeros((h, w, 3), np.float32)      # premultiplied by self.cover
        self.cover = np.zeros((h, w), np.float32)
        self.ink = np.zeros((h, w), np.float32)
        self.owner = np.zeros((h, w), np.uint8)           # which part is on top at each pixel (see `who`)
        self.who = 0
        self.said: list[Said] = []
        self.label: np.ndarray | None = None              # which of `said` is on top at each pixel, counting from 1
        oy, ox = np.random.default_rng(subseed(seed, "paper")).integers(0, TILE, 2)
        rows, cols = (np.arange(h) + oy) % TILE, (np.arange(w) + ox) % TILE
        self.tex = {k: v[np.ix_(rows, cols)] for k, v in _stock().items()}

    def part(self, name: str) -> None:
        """Restart the pen's randomness for a named part (see subseed)."""
        self.rng = np.random.default_rng(subseed(self.seed, name))

    # -------------------------------------------------------- areas
    def _box(self, pts: np.ndarray, pad: float) -> tuple[slice, slice] | None:
        (x0, y0), (x1, y1) = np.floor(pts.min(0) - pad).astype(int), np.ceil(pts.max(0) + pad).astype(int) + 1
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(self.w, x1), min(self.h, y1)
        return (slice(y0, y1), slice(x0, x1)) if x1 > x0 and y1 > y0 else None

    @staticmethod
    def _mask(sl: tuple[slice, slice], shapes: list[np.ndarray]) -> np.ndarray:
        h, w = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        im = Image.new("L", (w * 2, h * 2), 0)
        d = ImageDraw.Draw(im)
        for pts in shapes:
            d.polygon([tuple(q) for q in ((pts - (sl[1].start, sl[0].start)) * 2).tolist()], fill=255)
        return np.asarray(im.reduce(2), np.float32) / 255

    def _put(self, sl: tuple[slice, slice], a: np.ndarray, colour: np.ndarray) -> None:
        self.paint[sl] = self.paint[sl] * (1 - a[..., None]) + colour * a[..., None]
        self.cover[sl] = self.cover[sl] * (1 - a) + a
        self._over(sl, a)

    def _press(self, sl: tuple[slice, slice], a: np.ndarray) -> None:
        a = np.clip(a + 3.6 * a * (1 - a) * (self.tex["tooth"][sl] - 0.5), 0, 1)      # ragged on the paper tooth
        self.ink[sl] = 1 - (1 - self.ink[sl]) * (1 - a)
        self._over(sl, a)

    def _over(self, sl: tuple[slice, slice], a: np.ndarray) -> None:
        """Whatever is drawn now hides anything readable under it."""
        if self.label is not None:
            self.label[sl][a > 0.5] = 0

    def _mark(self, one: Said, sl: tuple[slice, slice], m: np.ndarray) -> None:
        """Remember where something readable is. If none of its pixels can be followed, it simply stays listed."""
        if not (m > 0.2).any():
            return
        if self.label is None:
            self.label = np.zeros((self.h, self.w), np.uint16)
        self.said.append(one)
        self.label[sl][m > 0.2] = len(self.said)

    def _colour(self, sl: tuple[slice, slice], mask: np.ndarray, colour: str, slop: float, wander: float,
                bare: bool = False) -> np.ndarray:
        """Flat colour laid a little off the lines; hides everything under it. Returns the painted area. With an
        outline to come, slivers of paper may show beside the colour. Bare colour never leaves any."""
        area = mask
        if slop:
            t = self.rng.uniform(0, 2 * np.pi)
            area = ndimage.shift(mask, (round(np.sin(t) * slop), round(np.cos(t) * slop)), order=0, mode="nearest")
        if wander:
            area = smoothstep(0.3, 0.7, blur(area, 1.2) + (self.tex["wander"][sl] - 0.5) * 0.5 * wander)
        if not bare:
            hide = np.maximum(mask, area)
            self.paint[sl] *= (1 - hide)[..., None]
            self.cover[sl] *= 1 - hide
        self.ink[sl] *= 1 - mask
        self._put(sl, area, rgb(colour) * (1 + 0.1 * (self.tex["drift"][sl] - 0.5))[..., None])
        self.owner[sl][area > 0.5] = self.who
        return area

    def claim(self, shapes: list[Pts], who: int) -> None:
        """Say that these areas, already drawn as part of something bigger (`self.who`), belong to part `who`. Colour
        wanders a pixel or two past its shape, under the ink line, so that edge goes with it."""
        for pts in shapes:
            pts = np.asarray(pts, np.float32)
            sl = self._box(pts, 5)
            if sl:
                inside = self._mask(sl, [pts]) > 0.5
                edge = ndimage.binary_dilation(inside, iterations=3) & (self.owner[sl] == self.who)
                self.owner[sl][inside | edge] = who

    def _shadow(self, sl: tuple[slice, slice], mask: np.ndarray, area: np.ndarray, colour: str, dx: float,
                dy: float) -> None:
        """A hard cel shadow on the side away from the light."""
        s = mask * (1 - ndimage.shift(mask, (-round(dy), -round(dx)), order=0, mode="nearest")) * area
        s = smoothstep(0.35, 0.65, blur(s, 0.8) + (self.tex["wander"][sl] - 0.5) * 0.18) * (s > 0.02)
        self._put(sl, s, rgb(colour))

    def fill(self, pts: Pts, colour: str, slop: float = 0.5, wander: float = 0.2) -> None:
        """Colour with no outline."""
        pts = np.asarray(pts, np.float32)
        sl = self._box(pts, slop + 6)
        if sl:
            self._colour(sl, self._mask(sl, [pts]), colour, slop, wander, bare=True)

    def dab(self, pts: Pts, colour: str, strength: float = 1.0) -> None:
        """Colour laid over what is there: under the ink lines, and only where something is already painted."""
        pts = np.asarray(pts, np.float32)
        sl = self._box(pts, 4)
        if sl:
            self._put(sl, self._mask(sl, [pts]) * self.cover[sl] * strength, rgb(colour))

    def shape(self, pts: Pts, colour: str, shade: tuple[float, float] | None = None, width: float = 8.0,
              dark: str | None = None, weight: float = 0.35) -> None:
        """Colour, a cel shadow offset by `shade`, and one brush outline."""
        pts = np.asarray(pts, np.float32)
        sl = self._box(pts, 10)
        if sl is None:
            return
        mask = self._mask(sl, [pts])
        area = self._colour(sl, mask, colour, 2.0, 1.0)
        if shade:
            self._shadow(sl, mask, area, dark or darker(colour), *shade)
        self.outline(pts, width, weight)

    def merge(self, parts: list[Pts], colour: str, shade: tuple[float, float] | None = None, width: float = 8.0,
              dark: str | None = None, join: tuple[list[Pts], Pts] | None = None) -> None:
        """Several shapes drawn as one: one colour and one outline round all of them (an arm and its fingers).
        `join` is (shapes already drawn, zone): inside the zone there is no line across those shapes, so the new part
        grows out of them (a sleeve out of a shirt) and is never a separate piece laid on top."""
        parts = [np.asarray(p, np.float32) for p in parts]
        sl = self._box(np.vstack(parts), width + 8)
        if sl is None:
            return
        mask = self._mask(sl, parts)
        area = self._colour(sl, mask, colour, *((0, 0, True) if join else (1.0, 0.6)))
        seam = 0.0
        if join:
            deep = ndimage.distance_transform_edt(self._mask(sl, [np.asarray(p, np.float32) for p in join[0]]) > 0.5)
            zone = blur(self._mask(sl, [np.asarray(join[1], np.float32)]), 4)
            seam = (zone * np.clip((deep - width) / 3, 0, 1)).astype(np.float32)
        if shade:
            self._shadow(sl, mask, area * (1 - seam), dark or darker(colour), *shade)
        inside = mask > 0.5
        dist = ndimage.distance_transform_edt(~inside) - ndimage.distance_transform_edt(inside)
        dist = blur(dist.astype(np.float32), 0.8)
        gy, gx = np.gradient(dist)
        away = np.clip(-(gx * LIGHT[0] + gy * LIGHT[1]), -1, 1)
        w = width * (1 + 0.3 * away + 0.35 * (self.tex["wander"][sl] - 0.5))
        self._press(sl, np.clip(w / 2 - np.abs(dist) + 0.5, 0, 1) * (1 - seam))

    # -------------------------------------------------------- the pen
    def _stroke(self, P: np.ndarray, w: np.ndarray, write) -> None:
        """Rasterise a line of changing width in short pieces, so a long line never needs a page-sized buffer."""
        T = np.gradient(P, axis=0)
        T /= np.hypot(T[:, 0], T[:, 1])[:, None] + 1e-6
        N = np.stack([-T[:, 1], T[:, 0]], 1)
        for i in range(0, len(P) - 1, 110):
            j = min(len(P), i + 112)
            sl = self._box(P[i:j], float(w[i:j].max()) / 2 + 3)
            if sl is None:
                continue
            im = Image.new("L", ((sl[1].stop - sl[1].start) * 3, (sl[0].stop - sl[0].start) * 3), 0)
            d = ImageDraw.Draw(im)
            Q, R = (P[i:j] - (sl[1].start, sl[0].start)) * 3, np.maximum(w[i:j] * 1.5, 0.6)
            A, B = (Q + N[i:j] * R[:, None]).tolist(), (Q - N[i:j] * R[:, None]).tolist()
            for k in range(len(Q) - 1):
                d.polygon(A[k] + A[k + 1] + B[k + 1] + B[k], fill=255)
            for (x, y), r in zip(Q[::2].tolist() + Q[-1:].tolist(), R[::2].tolist() + R[-1:].tolist()):
                d.ellipse([x - r, y - r, x + r, y + r], fill=255)
            write(sl, np.asarray(im.reduce(3), np.float32) / 255)

    def _hand(self, P: np.ndarray, width: float, taper: tuple[float, float],
              press: float) -> tuple[np.ndarray, np.ndarray]:
        """The hand's slow wobble and its pressure along the line."""
        n = len(P)
        T = np.gradient(P, axis=0)
        T /= np.hypot(T[:, 0], T[:, 1])[:, None] + 1e-6
        s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(P, axis=0).T))])
        P = P + np.stack([-T[:, 1], T[:, 0]], 1) * (fbm1d(n, 85, 3, self.rng) * 1.6)[:, None]
        w = width * (1 + press * fbm1d(n, 45, 3, self.rng))
        w = w * (0.22 + 0.78 * smoothstep(0, taper[0], s)) * (0.1 + 0.9 * smoothstep(0, taper[1], s[-1] - s))
        return P.astype(np.float32), w.astype(np.float32)

    def line(self, pts: Pts, width: float = 6.0, taper: tuple[float, float] = (8, 14), smooth: bool = True,
             colour: str | None = None) -> None:
        """An open brush line. With a colour it is paint under the ink (a highlight), without one it is ink."""
        P = np.asarray(pts, np.float32)
        P = resample(spline(P, 10, closed=False) if smooth and 3 <= len(P) < 60 else P, 1.8)
        P, w = self._hand(P, width, taper, 0.14)
        self._stroke(P, w, self._writer(colour))

    def outline(self, pts: Pts, width: float = 8.0, weight: float = 0.35, colour: str | None = None) -> None:
        """A closed shape inked in one stroke, its two ends overlapping, heavier on the side away from the light.
        With a colour it is paint under the ink."""
        C = resample(np.asarray(pts, np.float32), 1.8, True)
        n = len(C)
        T = np.roll(C, -1, 0) - np.roll(C, 1, 0)
        out = np.stack([-T[:, 1], T[:, 0]], 1) / (np.hypot(T[:, 0], T[:, 1])[:, None] + 1e-6)
        out *= 1.0 if np.mean(np.sum(out * (C - C.mean(0)), 1)) > 0 else -1.0
        idx = (int(self.rng.integers(n)) + np.arange(int(n * 1.05) + 4)) % n
        P, w = self._hand(C[idx], width, (18, 26), 0.12)
        self._stroke(P, w * (1 + weight * np.clip(out[idx] @ -LIGHT, -1, 1)), self._writer(colour))

    def _writer(self, colour: str | None):
        return self._press if colour is None else lambda sl, a: self._put(sl, a * self.cover[sl], rgb(colour))

    def sign(self, s: str, *shapes: tuple) -> None:
        """Draw a readable sign that is made of shapes, such as a big question mark, and list it as `s`. Each item of
        `shapes` is what `shape` takes."""
        for args in shapes:
            self.shape(*args)
        outlines = [np.asarray(args[0], np.float32) for args in shapes]
        sl = self._box(np.vstack(outlines), 0)
        if sl:
            (top, low), (left, right) = ((q.start, q.stop) for q in sl)
            self._mark(_say(s, (left + right) / 2, (top + low) / 2, low - top), sl, self._mask(sl, outlines))

    def lettering(self, s: str, x: float, y: float, size: float, colour: str = INK, name: str = "hand",
                  bold: float = 0) -> None:
        """Lettering centred on (x, y). It is listed as words on the piece (see `typeset`)."""
        f = font(name, round(size * 2))
        x0, y0, x1, y1 = f.getbbox(s, anchor="ls")
        pad = round(size * 0.3 + 2 * bold) + 4
        sheet = (round(x1 - x0) + 2 * pad, round(y1 - y0) + 2 * pad)
        im, one = typeset(sheet, (pad - x0, pad - y0), s, f, (x, y, size), round(bold * 2))
        im = im.resize((im.width // 2, im.height // 2), Image.BOX)
        left, top = round(x - im.width / 2), round(y - im.height / 2)
        sl = (slice(top, top + im.height), slice(left, left + im.width))
        if top < 0 or left < 0 or sl[0].stop > self.h or sl[1].stop > self.w:
            raise ValueError(f"lettering {s!r} does not fit its drawing")
        m = np.asarray(im, np.float32) / 255
        if colour == INK:
            self._press(sl, m)
        else:
            self.ink[sl] *= 1 - m
            self._put(sl, m, rgb(colour))
        self._mark(one, sl, m)

    # -------------------------------------------------------- the cut-out
    def frames(self, rim: float = 13.0) -> list[Image.Image]:
        """Three pictures with the ink traced afresh each time. The scissor cut and shadow stay put, as one piece of
        paper would. rim=0 leaves no white edge (for furniture that runs off the page)."""
        solid = 1 - (1 - self.cover) * (1 - self.ink)
        if rim:
            grown = blur((solid > 0.35).astype(np.float32), rim * 0.62)
            cut = blur(np.clip((grown - 0.045) * 26, 0, 1), 0.8)
        else:
            cut = np.clip(blur((solid > 0.35).astype(np.float32), 1.6) * 5, 0, 1)
        # gaps inside the piece stay paper, as a scissor cut would leave them, and only the outer edge is soft
        core = ndimage.binary_erosion(ndimage.binary_fill_holes(cut > 0.5), iterations=3, border_value=1)
        alpha = np.where(core, 1, cut).astype(np.float32)
        base = self.paint * self.tex["grain"][..., None]
        under = (rgb(RIM) * self.tex["grain"][..., None]) if rim else rgb(INK)
        base += under * (1 - self.cover)[..., None]
        shadow = Image.new("L", (self.w, self.h), 0)
        mask = Image.fromarray((alpha * 255 + 0.5).astype(np.uint8))
        shadow.paste(mask, (6, 10))
        shadow = shadow.filter(ImageFilter.GaussianBlur(8)).point(lambda v: int(v * 0.38))
        back = Image.new("RGBA", (self.w, self.h), (43, 27, 11, 0))
        back.putalpha(shadow)
        out = []
        for im in self._inked(base):
            im = im.convert("RGBA")
            im.putalpha(mask)
            page = back.copy()
            page.alpha_composite(im)
            out.append(page)
        return out

    def pages(self) -> list[Image.Image]:
        """The same three pictures for a drawing that fills its whole sheet: no cut edge, shadow or see-through part."""
        base = self.paint + rgb(RIM) * (1 - self.cover)[..., None]
        return self._inked(base * self.tex["grain"][..., None])

    def _inked(self, base: np.ndarray) -> list[Image.Image]:
        """The three re-inkings. They only move the ink by a pixel or two, so all three say the same thing. Anything
        readable that is fully covered or trimmed away comes off the list here. If any of it shows, all of it stays."""
        if self.label is not None:
            seen = set(np.unique(self.label[(self.cover > 0.35) | (self.ink > 0.35)]).tolist())
            for n, one in enumerate(self.said, 1):
                one.shown = n in seen
        out = []
        for k in range(3):
            ia = self._retrace(k)[..., None]
            px = np.clip(base * (1 - ia) + rgb(INK) * ia, 0, 1)
            out.append(Image.fromarray((px * 255 + 0.5).astype(np.uint8)))
        return out

    def _retrace(self, k: int) -> np.ndarray:
        """The ink pushed about by a smooth field of a pixel or two."""
        rng = np.random.default_rng(subseed(self.seed, f"boil{k}"))

        def smooth(cell: int) -> np.ndarray:
            gh, gw = self.h // cell + 3, self.w // cell + 3
            grid = Image.fromarray(rng.random((gh, gw)).astype(np.float32))
            grid = grid.resize((gw * cell, gh * cell), Image.BICUBIC)
            return (np.asarray(grid, np.float32)[:self.h, :self.w] - 0.5) * 2

        dy, dx = (1.2 * smooth(44) + 0.675 * smooth(150) for _ in range(2))
        yy, xx = np.mgrid[0:self.h, 0:self.w].astype(np.float32)
        return np.clip(ndimage.map_coordinates(self.ink, [yy + dy, xx + dx], order=1, mode="nearest"), 0, 1)
