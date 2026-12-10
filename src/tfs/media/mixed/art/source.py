"""Plain paper for quotes, rules, source names and TO lines: cut by hand, with one inked frame and nothing else. No
newsprint, tape, halftone, torn edge, seal or official-looking mark.

Cards with the same size, shape and texture always match exactly: same cut edge, same ink line, same text area. The
wobble of the scissors and the pen comes from the size and shape alone, and the seed only changes a fine grain in the
paper. Text areas depend on the size alone. Every corner is sharp, because round corners look like an ID card.
"""
from __future__ import annotations

import numpy as np

from .ink import RIM, _stock, noise2d, rgb, subseed
from .paper import PAD, PRINT, STOCK, Result, Sheet

INK = PRINT                                 # near-black: the frames, and the words on them
HIGHLIGHT = "#E6CB98"                       # the one pale tan to go behind exact words, on either texture
SHAPES = ("square", "bowed", "slanted")
TEXTURES = {"smooth": STOCK, "laid": "#F4EDDD"}
BOTH, TALL, WIDE = ("vertical", "wide"), ("vertical",), ("wide",)
# paper width and height, not counting the shadow, and the videos each one suits
CARDS = {"800x460": BOTH, "540x460": BOTH, "540x620": BOTH, "800x300": BOTH, "800x620": BOTH, "800x820": TALL,
         "1200x460": WIDE, "1200x620": WIDE}
# 84 px holds one line of 40 px label text and 132 px holds two, with accents and hanging letters
LABELS = {"460x84": BOTH, "300x84": BOTH, "640x84": BOTH, "800x84": BOTH, "540x132": BOTH, "800x132": BOTH,
          "1200x84": WIDE}
# frame width, pale rim outside it, how far a corner is cut in or a side bows out, how far the scissors stray, and the
# text margins (across, down)
CARD, LABEL = (8, 8, 14, 2.6, (44, 44)), (5, 4, 6, 1.0, (26, 16))
BOWS = (.75, .28, .5, .2)                   # how much the top, right, bottom and left side bow out: never all alike


def _depth(w: int, h: int, shape: str, bend: float) -> np.ndarray:
    """How far inside the outline each pixel is. Below zero is outside."""
    y, x = np.mgrid[0:h, 0:w].astype(np.float32) + .5
    if shape == "square":
        return np.minimum(np.minimum(x, w - x), np.minimum(y, h - y))
    if shape == "bowed":                                       # each side is a small part of its own big circle
        sides = zip((np.abs(x - w / 2), np.abs(y - h / 2)) * 2, (y, w - x, h - y, x), (w / 2, h / 2) * 2, BOWS)
        out = []
        for along, inward, half, bow in sides:
            r = (half * half + (bend * bow) ** 2) / (2 * bend * bow)
            out.append(r - np.hypot(along, np.maximum(r - inward, 0)))
        return np.min(out, axis=0)
    corners = [(0, bend * .8), (w - bend, 0), (w, h - bend * .6), (bend * .7, h)]
    return np.min([((bx - ax) * (y - ay) - (by - ay) * (x - ax)) / np.hypot(bx - ax, by - ay)
                   for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1])], axis=0)


def boxes(size: str, margins: tuple[int, int]) -> dict[str, list[int]]:
    """The whole picture, the paper in it and the text area, measured from the top left of the picture."""
    w, h = map(int, size.split("x"))
    return {"outer": [w + 2 * PAD, h + 2 * PAD], "paper": [PAD, PAD, PAD + w, PAD + h],
            "text": [PAD + margins[0], PAD + margins[1], PAD + w - margins[0], PAD + h - margins[1]]}


def _fibres(shade: np.ndarray, count: int, rng: np.random.Generator) -> None:
    """Short hairs pressed into the paper, a little lighter or darker than it. Too faint to be read as a mark."""
    h, w = shade.shape
    for _ in range(count):
        n = int(rng.integers(12, 34))
        t = rng.uniform(0, 2 * np.pi) + .03 * np.arange(n) * rng.uniform(-1, 1) * 2
        x = np.clip(rng.uniform(0, w) + np.cumsum(np.cos(t)), 0, w - 1).astype(int)
        y = np.clip(rng.uniform(0, h) + np.cumsum(np.sin(t)), 0, h - 1).astype(int)
        shade[y, x] += rng.choice((-.045, -.03, .02))


def _paper(w: int, h: int, texture: str) -> np.ndarray:
    """What the paper looks like before any grain: fibres, the light falling across it, and the same lit surface as
    every other piece. The same for every sheet of one size and texture."""
    rng = np.random.default_rng(subseed(0, f"{w}x{h} {texture}"))
    grain = _stock()["grain"]
    rows, cols = np.ix_(np.arange(h) % grain.shape[0], np.arange(w) % grain.shape[1])
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    shade = 1 + 1.15 * (grain[rows, cols] - 1) + .014 * (.5 - (x / w + y / h) / 2)
    shade += .016 * (noise2d(h, w, 150, 2, rng) - .5)
    if texture == "laid":                # fine ribs that drift and fade in and out, so they never look like ruled lines
        drift = 7 * noise2d(h, w, 240, 2, rng) + 2.2 * noise2d(h, w, 40, 2, rng)
        shade += .030 * np.cos((y + drift) * 2 * np.pi / 5.3) * noise2d(h, w, 34, 3, rng)
        shade += .020 * (noise2d(h, w, 9, 2, rng) - .5)
    _fibres(shade, w * h // (1500 if texture == "laid" else 2600), rng)
    deep = np.maximum(.965 - shade, 0)                  # no spot may be so dark that the tan does not show on it
    return shade + deep - .03 * np.tanh(deep / .03)


def _plain(size: str, shape: str, texture: str, seed: int, kind: tuple) -> Result:
    frame, rim, bend, stray, margins = kind
    w, h = map(int, size.split("x"))
    hand = np.random.default_rng(subseed(0, f"{size} {shape}"))            # never the seed, so matching cards match

    def wander(scale: float, octaves: int = 2) -> np.ndarray:
        n = noise2d(h, w, scale, octaves, hand)
        return n - n.mean()

    depth = _depth(w, h, shape, bend) - stray * (.5 + wander(130, 3))      # the cut edge, always inside the size
    middle = rim + frame / 2 + stray * .9 * wander(70)
    thick = frame * (1 + .42 * wander(38, 3))
    line = np.clip(thick / 2 - np.abs(depth - middle) + .5, 0, 1)
    tooth = _stock()["tooth"][np.ix_(np.arange(h) % 1024, np.arange(w) % 1024)]
    line = np.clip(line + 3.6 * line * (1 - line) * (tooth - .5), 0, 1)    # ragged on the paper, like every ink line
    s = Sheet(w, h, TEXTURES[texture], seed)
    fine = np.where(np.abs(depth - middle) < frame / 2 + 3, 0, .018 * (s.tooth - .5))     # none in the line or its edge
    colour = np.where((depth < middle)[..., None], rgb(RIM), rgb(TEXTURES[texture]))
    s.rgb = colour * (_paper(w, h, texture) + fine)[..., None]
    y, x = np.mgrid[0:h, 0:w]
    low = np.clip((x / w + y / h - .75) * 3, 0, 1)                         # the cut side, away from the light
    s.rgb *= (1 - .16 * low * np.clip(2.2 - depth, 0, 1))[..., None]
    s.rgb = np.clip(s.rgb * (1 - line[..., None]) + rgb(INK) * line[..., None], 0, 1)
    s.mask = np.clip(depth + .5, 0, 1).astype(np.float32)
    return s.picture(), tuple(boxes(size, margins)["text"]), {}


def card(size: str, shape: str, texture: str, seed: int) -> Result:
    return _plain(size, shape, texture, seed, CARD)


def label(size: str, shape: str, texture: str, seed: int) -> Result:
    return _plain(size, shape, texture, seed, LABEL)
