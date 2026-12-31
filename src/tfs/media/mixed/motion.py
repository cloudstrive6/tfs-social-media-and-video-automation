"""Mixed format: when everything on a page moves. Landings fall on their spoken words, never on a review frame.

The picture, the sound and layout.finished all use the times worked out here.
"""
from __future__ import annotations

import math
import random

from . import plan as P
from .base import PAPER, Box, Frame, overlap, turned
from .tools import BuildError
from .turns import REVEALS

LEAD, SETTLE = 0.32, 0.34         # seconds a piece travels before its word, and rocks after it
NUDGE = 0.09                      # a landing may move this far off its word to stay clear of a review frame
LEAN, RIP_TURN = 9, 14            # the most a piece turns as it flies in, and as a torn half flies off, in degrees
RIP = 0.42                        # seconds a torn half takes to fly off
REACH = 10                        # px, the most a reaction moves a head
# what a new face does to the whole body, once, on its word: the feeling is what moves it
REACT = {"shock": "back", "angry": "in", "glee": "hop", "hope": "up", "kind": "nod", "worried": "shrink",
         "done": "sag", "thinking": "tilt", "smirk": "tilt", "sideeye": "aside"}


def dodge(t: float, lead: float, settle: float, looks: list[float]) -> tuple[float, float, float]:
    """A landing that is never moving when the reviewers look. It travels and settles faster, and if that is not
    enough it moves off its word by at most NUDGE."""
    for m in looks:
        if t - lead < m <= t:                             # still travelling: set off after they have looked
            t = t if t - m >= 0.14 else t + NUDGE
            lead = min(lead, t - m - 0.02)
        elif t < m < t + settle:                          # still rocking: be still before they look
            t = t if m - t >= 0.14 else t - NUDGE
            settle = min(settle, m - t - 0.02)
    return round(t, 4), round(max(lead, 0.05), 4), round(max(settle, 0.05), 4)


def landings(page: P.Page, looks: list[float]) -> dict[str, tuple[float, float, float]]:
    """(landing, travel, settle) for every cue that happens after its page is uncovered. The picture and the sound
    both use these, so they always agree. A cue that is missing here is already done when the page appears."""
    soon = page.t0 + (P.WITH_PAGE if page.t0 > 0 else 0.0)
    out, sourced = {}, P.sourced(page.spec)
    for key, t in page.cues.items():
        if sourced and key.startswith(("item", "big")):
            # a source card comes whole, after its page turn is over: until then it counts as already there
            if t - 0.2 < ready(page):
                continue
        if t > soon:
            slow = key == "text" and page.kind == "peak" or key.startswith("item") and page.kind == "bars"
            lead, settle = (0.0, SETTLE) if key.startswith("mood") else (0.1, 0.5) if key.startswith("act") \
                else (0.5 if slow else LEAD, SETTLE)
            out[key] = dodge(t, min(lead, t - page.t0), settle, looks)
    return out


def ready(page: P.Page) -> float:
    """When the page turn onto this page is over. A source card appears then, whole and still: on the first frame."""
    return page.t0 + (P.TURN / 2 if page.t0 > 0 else 0.0)


def gone(page: P.Page) -> float:
    """When a source card has turned over and left, just before the next page turn starts."""
    return page.end - page.out / 2 if page.out else page.end


def _clear_ways(n: dict, f: Frame, faces: list[Box], turn: float) -> dict[str, tuple[float, float]]:
    """The straight paths off the frame on which a piece, turning steadily by `turn` on the way, never crosses a face
    or the captions. Followed step by step, with room for the small overshoot when a piece lands."""
    x, y, w, h = n["box"]
    left, right, up = -(x + w + 120), f.w - x + 120, -(y + h + 120)
    out = {}
    for name, dx, dy in (("left", left, 0.0), ("right", right, 0.0), ("up", 0.0, up), ("up left", left, up),
                         ("up right", right, up)):
        path = []
        for k in (i / 24 for i in range(25)):
            a, b, c, d = turned((x, y, w, h), n["rot"] + turn * k)
            path.append((a + dx * k - 14, b + dy * k - 6, c + 28, d + 12))
        if not any(overlap(at, spot) for at in path for spot in [*faces, f.caps]):
            out[name] = (round(dx, 1), round(dy, 1))
    return out


def face_boxes(nodes: list[dict]) -> list[Box]:
    return [(n["box"][0] + p["x"] - 14, n["box"][1] + p["y"] - 14, p["w"] + 28, p["h"] + 28)
             for n in nodes for p in n["parts"] if p["t"] == "face"]


def tear_paths(n: dict, f: Frame, faces: list[Box]) -> tuple[dict, float]:
    """Test the actual signed rotation. In a tight layout try a flatter tear before refusing."""
    for degrees in (RIP_TURN, RIP_TURN / 2, 0):
        spin = degrees if n["half"] else -degrees
        ways = _clear_ways(n, f, faces, spin)
        if ways:
            return ways, spin
    return {}, 0


def _entry(n: dict, f: Frame, faces: list[Box], rng: random.Random) -> dict:
    """How a piece arrives: a path that never crosses a face or the captions, or a move on the spot."""
    ways = _clear_ways(n, f, faces, LEAN)
    clear = [{"how": "slide", "dx": dx, "dy": dy} for k, (dx, dy) in ways.items() if k in ("left", "right", "up")]
    if any(p["t"] == "img" for p in n["parts"]) and n["role"] == "item":
        clear.append({"how": "stand"})
    near = sorted((c for c in clear if c["how"] == "slide"), key=lambda c: abs(c["dx"]) + abs(c["dy"]))[:2]
    spots = [{"how": "flip"}, {"how": "unfold"}] if n["role"] != "bubble" else [{"how": "unfold"}]
    options = [*near, *near, *(c for c in clear if c["how"] == "stand"), *spots]
    return dict(rng.choice(options))


def _seen(n: dict, page: P.Page) -> list[float | None]:
    """When this piece comes into view and when it is gone, or None for as long as its page is up. mixed.js shows and
    hides it at exactly these times, and layout.finished lists them, so the two cannot differ."""
    came = n.get("in")
    if n["role"] == "cover":
        return [came["t"], round(came["t"] + RIP, 4)] if "half" in n else [None, came["t"]]
    if n.get("src"):
        start = round(came["t"] - came["lead"], 4) if came else ready(page) if page.t0 > 0 else None
        return [start, round(gone(page), 4) if page.out else None]
    return [round(came["t"] - came["lead"], 4) if came and came["how"] != "under" else None, None]


def animate(sheet: dict, page: P.Page, f: Frame, item_id: str, looks: list[float]) -> dict:
    """Puts the page's moves on the clock: landings on their words, then faces, actions, highlights and the camera."""
    rng = random.Random(f"{item_id}:{sheet['key']}:move")
    nodes = sheet["nodes"]
    faces = face_boxes(nodes)
    sheet.update(focus=[], bumps=[], t0=page.t0, t1=page.end)
    opening = page.t0 <= 0.0
    soon = page.t0 + (0.0 if opening else P.WITH_PAGE)
    lands, waved = landings(page, looks), 0

    for n in nodes:
        when = lands.get(n.pop("cue", ""))
        if when and n["role"] in ("item", "paper", "bubble", "bar", "cover"):
            t, lead, settle = when
            letter = n.get("letter")
            if letter is not None:                        # letters flip over one by one, from just before the word to
                move = {"how": "flip"}                    # just after it, unless the reviewers are looking then
                if not any(t - 0.4 < m < t + 0.6 for m in looks):
                    t = round(t - 0.08 + min(letter, 16) * 0.01, 4)
            elif n.get("src"):                            # never in from the side, which would show part of it first
                move, lead = {"how": "flip"}, min(lead, 0.18)
            elif n.pop("under", False):
                move = {"how": "under"}
            elif n.get("how") == "flip":
                move, lead = {"how": "flip"}, min(lead, 0.18)
            elif n["role"] in ("bar", "cover"):
                move = {"how": n["role"]}
                if "half" in n:                           # each half flies off its own side, unless a face is there
                    ways, spin = tear_paths(n, f, faces)
                    if not ways:
                        raise BuildError(f"script scene {sheet['scene']}: the torn cover cannot leave without "
                                         f"crossing a face", sheet["scene"])
                    own, other = ("right", "left") if n["half"] else ("left", "right")
                    side = next(k for k in (f"up {own}", own, "up", f"up {other}", other) if k in ways)
                    move.update(dx=ways[side][0], dy=ways[side][1], turn=spin)
            else:
                move = _entry(n, f, faces, rng)
            if move["how"] in ("flip", "unfold", "stand"):
                lead = min(lead, 0.2)
            n["in"] = {**move, "t": t, "lead": lead, "settle": settle}
            n["lean"] = round(rng.uniform(4, LEAN) * rng.choice((-1, 1)), 2)
            x, y, w, h = n["box"]
            if n["role"] in ("item", "paper") and not letter:
                sheet["focus"].append([t, round(x + w / 2, 1), round(y + h / 2, 1)])
                if move["how"] in ("slide", "under"):
                    sheet["bumps"].append([t, 7 if n.get("burst") else 3])
            if n.get("burst") and sheet["kind"] == "peak" and not any(t < m < t + 1.6 for m in looks):
                n["scraps"] = [{"w": rng.randrange(26, 62), "h": rng.randrange(18, 40), "r": rng.randrange(-420, 420),
                                "x": round(rng.uniform(-1, 1), 3), "up": round(rng.uniform(0.04, 0.2), 3),
                                "c": PAPER[rng.choice(("red", "gold", "teal", "navy", "white"))]} for _ in range(18)]
        elif n["role"] == "cover":                        # a peak's cover always waits for its word
            raise BuildError(f"script scene {sheet['scene']}: the peak's word comes before its page is up",
                             sheet["scene"])
        else:
            n.pop("burst", None)
            n.pop("under", None)
            covered = not opening and sheet["turn"] not in REVEALS        # under a reveal it would be seen to jump
            if covered and n["role"] in ("item", "paper", "ghost") and "letter" not in n:
                at = page.t0 + 0.04 + 0.03 * min(waved, 5)
                waved += 1
                if not n.get("src") and not any(at - 0.02 < m < at + 0.42 for m in looks):
                    n["wave"] = [round(at, 4), round(rng.uniform(0.6, 1.4) * rng.choice((-1, 1)), 2)]
        if "moods" in n:
            # a face due as the page opens is already on when the sheet uncovers it
            swaps = [x for x in n["moods"] if x[0] in page.cues]
            n["moods"], tall = [], n["box"][3]
            n["squash"] = round(min(0.045, 16 / tall), 4)
            for key, m, mood in swaps:
                t, _, settle = lands.get(key, (round(page.t0, 4), 0, 0.05))
                n["moods"].append([t, m, settle])
                if key in lands and mood in REACT:        # one short movement that carries the feeling, then still
                    n.setdefault("reacts", []).append([t, settle, REACT[mood], round(math.degrees(REACH / tall), 3)])
        how = n.pop("act", "")
        if how and (when := lands.get(f"act{n['n']}")):
            n["acts"] = {"how": how, "t": when[0], "d": when[2]}
        if n.pop("marks", False):                         # a highlight's lines are filled one after another
            bars = [x for p in n["parts"] for x in p.get("hl", [])]
            n["hl"] = [[0.0, 0.0] for _ in bars]
            for m in sorted({x[3] for x in bars}):
                mine = [x for x in bars if x[3] == m]
                total, done = sum(b - a for a, b, *_ in mine), 0
                t, _, whole = dodge(max(page.cues[f"mark{m}"], ready(page) + 0.05), 0.0, min(1.0, total / 24), looks)
                for a, b, i, _ in mine:
                    n["hl"][i] = [round(t + whole * done / total, 4), round(whole * (b - a) / total, 4)]
                    done += b - a
        if "fill" in n:
            t = lands[n["fill"]][0] if n["fill"] in lands else soon + 0.05
            # the squares finish filling as the figure lands, and wait if the reviewers are looking
            n["fill"] = [round(t, 4), round(min([0.9, t - page.t0, *(t - m - 0.02 for m in looks if t - 0.92 < m < t
                                                                   - 0.06)]), 4)]
        for p in n["parts"]:
            if p["t"] == "string":
                p["times"] = [lands.get(key) for key in p.pop("cues")]
        if "n" in n:
            n["item"] = n.pop("n")
        n["on"], n["off"] = _seen(n, page)
    sheet["focus"].sort()
    return sheet
