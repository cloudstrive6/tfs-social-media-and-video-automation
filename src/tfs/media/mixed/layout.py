"""Mixed format: where everything goes, for verticals and for real 16:9. The other modules come in through here.

`direct` picks every page's layout once, before any check or review, and saves it in the plan. Everything after that
uses the saved layout and never picks again, so what was checked is what is built. `finished` lists every word and
drawing of every page from the same data the page is drawn from. The work is split up: base.py (frames, text, boxes,
art), shots.py (the layouts), parts.py (what a page is made of), kinds.py (each kind's main part), world.py (what is
behind and below) and motion.py (when it moves). This file checks each finished page.

Only a Fit or a Refused is a problem with the plan. If this code fails in any other way, that is a LayoutError.
"""
from __future__ import annotations

import json
import math
import random

from . import plan as P
from .base import (ACCENTS, APART, CAMERA, CLEAR, FONTS, GAP, INK, PAPER, SHAKE, SIZES, SPILL_X,  # noqa: F401
                   SPILL_Y, WITH_PLACE, Artist, Box, Draw, Fit, Frame, LayoutError, Refused, Unmarked, _font, around,
                   fit, frame, inset, library_artist, margins, number, overlap, room, turned, width)
from .base import code_version, number_hash, wrong_settings
from .kinds import Kinds
from .motion import animate, face_boxes, tear_paths
from .parts import REAL
from .shots import CLOSE, MEDIUM, SHOTS, Shot, boxes, parts
from .turns import REVEALS, choose
from .turns import build as build_turn
from .world import LEDGE, World, ledge_box  # noqa: F401

IN_MAIN = ("compare", "checklist", "bars", "line", "timeline", "steps")       # their items are the main part itself
TEXT_IN_MAIN = ("headline", "number", "waffle", "peak", "close", "chapter")
LABEL_IN_CARD = ("document", "number", "waffle")
LABEL_ROOM = 84 + GAP + 26        # px for the label of a chart's source, its shadow and a clear gap
HOOK = {True: (64, 110), False: (72, 120)}        # px: the smallest and the largest words of the opening hook
BIG_THING = 0.12                  # the part of the frame a drawing must fill to be what a page is about


class Composer(Kinds, World):
    """Builds and checks one page in one layout."""

    def build(self) -> list[dict]:
        s, shot, f = self.s, self.shot, self.f
        beside = [] if s.kind in IN_MAIN else list(range(s.kind == "metaphor", len(s.items)))
        if len(shot.spots) != len(s.cast) or not shot.items[0] <= len(beside) <= shot.items[1]:
            raise Fit(f"the layout {shot.name!r} {OTHER_NUMBER} of people or things")
        if shot.chest and self.sourced:
            raise Fit("nothing on a page with source text may overlap a person")
        x, y, w, h = f.zone
        h -= CLEAR if self.sourced else 0
        have = {"main"} if s.kind not in ("skit", "metaphor") else set()
        have |= {name for name, there in (
            ("text", s.text.strip() and s.kind not in TEXT_IN_MAIN), ("items", beside), ("grid", s.kind == "waffle"),
            ("i0", s.kind == "metaphor"), ("ask", any(p.says for p in s.cast))) if there}
        if have - parts(shot):
            raise Fit(f"the layout {shot.name!r} has nowhere to show {', '.join(sorted(have - parts(shot)))}")
        got: dict[str, Box] = {}
        for (ax, ay, aw, ah), tree in shot.areas:
            ax = 1 - ax - aw if self.flip else ax
            got.update(boxes(tree, (x + ax * w, y + ay * h, aw * w, ah * h), have, self.flip, GAP))
        if s.source.strip() and s.kind not in LABEL_IN_CARD:
            name = "main" if "main" in got else "i0"
            if name not in got:
                raise Fit("this kind of page has nowhere to show the source; remove it or use another kind")
            bx, by, bw, bh = got[name]
            got[name] = (bx, by, bw, bh - LABEL_ROOM)
            self.source((bx, by + bh - 84, bw, 84))
        if "main" in got:
            getattr(self, f"main_{s.kind}")(got["main"])
        if "grid" in got:
            self.grid(got["grid"])
        if "i0" in got:
            self.thing(0, got["i0"])
        if "text" in got:
            self.title(got["text"])
        if "items" in got:
            self.things(beside, got["items"])
        if "ask" in got:
            self.bubble(got["ask"])
        for c in sorted(range(len(s.cast)), key=lambda c: shot.spots[c].back):
            self.stand(c, shot.spots[c])
        if "ask" in got:
            self.point(next(c for c, p in enumerate(s.cast) if p.says))
        self.complete()
        self.check()
        self.world()
        self.check_world()
        return self.nodes

    def complete(self) -> None:
        """Everything the plan asks for is on the page: words, credits, drawings, people, highlights and the place.
        Without this, something a layout has no room for would be left out and nobody would know."""
        s, flat = self.s, lambda t: "".join(t.split()).upper()
        on = [flat(t) for t in self.placed]
        lost = [f"the {name} {t!r}" for name, t in P.shown(s)
                if not any(flat(t).strip('"\u201c\u201d') in x for x in on)]
        lost += [f"item {i}'s drawing" for i, it in enumerate(s.items, 1)
                 if it.art.name and not any(a is it.art for a in self.drawn)]
        lost += [f"{p.who}" for c, p in enumerate(s.cast)
                 if not any(n["role"] == "person" and n["who"] == c for n in self.nodes)]
        lost += ["the place"] if s.place.name and s.kind not in WITH_PLACE else []
        lost += ["a highlight"] if s.marks and s.kind != "document" else []
        lost += ["a tick or cross"] if s.kind != "checklist" and any(it.mark for it in s.items) else []
        if lost:
            raise Fit(f"this kind of page has nowhere to show {', '.join(lost)}; remove it or use another kind")

    # ------------------------------------------------ the checks on a finished page
    def check(self) -> None:
        """Nothing that matters leaves its area, touches anything else that matters, or comes near a head."""
        f = self.f
        real = [n for n in self.nodes if n["role"] in REAL]
        hulls = {n["id"]: turned(tuple(n["box"]), n["rot"]) for n in real}
        x0, y0, w, h = f.zone
        for n in (n for n in real if n["role"] != "person"):
            x, y, bw, bh = hulls[n["id"]]
            if x < x0 - SPILL_X or y < y0 - SPILL_Y or x + bw > x0 + w + SPILL_X or y + bh > y0 + h + SPILL_Y:
                raise Fit(f"{n['role']} {n.get('cue') or n['id']} would leave the safe area; use less on this page")
        things = [n for n in real if n["role"] != "person"]
        for i, a in enumerate(things):
            for b in things[i + 1:]:
                if overlap(hulls[a["id"]], hulls[b["id"]], 4):
                    raise Fit(f"{a['role']} {a['cue'] or a['id']} and {b['role']} {b['cue'] or b['id']} would touch; "
                              f"use less on this page")
        for p in (n for n in real if n["role"] == "person"):
            head = next(q for q in p["parts"] if q["t"] == "face")
            if p["box"][0] + head["x"] < x0 - 2 or p["box"][0] + head["x"] + head["w"] > x0 + w + 2:
                raise Fit("a head would leave the safe area")
            if not p["full"] and p["box"][1] + p["box"][3] < f.ground + 20:
                raise Fit("a body would end above the furniture, in mid-air")
            for face in (q for q in p["parts"] if q["t"] == "face"):
                spot = inset((p["box"][0] + face["x"], p["box"][1] + face["y"], face["w"], face["h"]), -12)
                over = next((n for n in real if n is not p and overlap(hulls[n["id"]], spot)
                             and (n["role"] != "person" or n["z"] > p["z"]
                                  or n["z"] == p["z"] and real.index(n) > real.index(p))), None)
                if over or overlap(spot, f.caps) or f.mark and overlap(spot, f.mark) or spot[1] + spot[3] > f.ground:
                    raise Fit(f"a face, hair, scarf or hand would be covered by "
                              f"{over['role'] if over else 'the furniture, captions or watermark'}")
        self.check_source(real, hulls)
        if self.page.t0 <= 0 and self.page.card is None:
            low, high = HOOK[self.v]
            sizes = [p["s"] for n in real for p in n["parts"] if p["t"] == "ln" and p["of"] == "text"]
            sizes += [n["tall"] for n in real if n.get("letter") is not None]
            if not sizes or min(sizes) < low or max(sizes) < high:
                raise Fit(f"the opening hook would be {min(sizes, default=0):.0f} to {max(sizes, default=0):.0f} px; "
                          f"it needs at least {low}, and {high} for its key word")

    def check_source(self, real: list[dict], hulls: dict[str, Box]) -> None:
        """Source text sits whole on its own plain, straight card, in plain ink, and everything keeps clear of it."""
        cards = [n for n in self.nodes if n.get("src")]
        for n in self.nodes:
            for p in n["parts"]:
                named = p["t"] == "ln" and P.source_field(p["of"])
                if named and not n.get("src"):
                    raise Fit(f"{p['text']!r} is source text but is not on a source card")
                if (named or p.get("source")) and p["t"] == "ln" and p["c"] != self.artist.ink:
                    raise Fit("source text is not in the art library's own ink")
                if named and p["of"] != "quote" and p["s"] < self.f.sizes["label"][1]:
                    raise Fit(f"a source's label would be {p['s']} px; it needs {self.f.sizes['label'][1]}")
        for n in cards:
            papers = [m for p in n["parts"] if p.get("source") and p["t"] == "img" for m in p["marks"]]
            if not papers or any(m not in (["source_card"], ["source_label"]) for m in papers):
                raise Fit("source text is not on paper marked as safe for it")
            if n["rot"]:
                raise Fit("a source card is never turned")
            fields = {p["of"].split(".")[-1] for p in n["parts"] if p["t"] == "ln"}
            if fields & {"quote", "to"} and "source" not in fields:
                raise Fit("a source's words are apart from its label")
            around_it = inset(tuple(n["box"]), -CLEAR)
            for other in self.nodes:
                if other is n or other["role"] in ("page", "ground"):
                    continue
                near = inset(tuple(n["box"]), -APART) if other["role"] in ("person", "bubble") else around_it
                box = hulls.get(other["id"]) or turned(tuple(other["box"]), other["rot"])
                tails = [p for p in other["parts"] if p["t"] == "tail"]
                box = inset(box, -28) if tails else box
                if overlap(box, near):
                    raise Fit(f"{other['role']} {other['id']} is too close to source text")
        pair = [n for n in cards if n.get("pair")]
        if self.s.kind == "compare" and any(it.source for it in self.s.items):
            level = {round(n["box"][1], 1) for n in pair} if self.shot.how == "side" else \
                {round(n["box"][0], 1) for n in pair}
            if len(pair) != len(self.s.items) or len(level) != 1 or any(
                    (n["card"], n["sizes"], n["box"][2:], _paper(n)) != (pair[0]["card"], pair[0]["sizes"],
                                                                        pair[0]["box"][2:], _paper(pair[0]))
                    for n in pair):
                raise Fit("sources that are compared need matching cards, words of the same size and level tops")

    def check_world(self) -> None:
        """What is behind and below a page with source text is plain too."""
        if not self.sourced:
            return
        for n in self.nodes:
            for p in (p for p in n["parts"] if p["t"] == "img"):
                if n["role"] == "page" and not all(P.plain_page(None if m is None else set(m)) for m in p["marks"]) \
                        or n["role"] in ("news", "place"):
                    raise Fit("what is behind source text is not known to be plain paper")
                if any(m is None or "decoration" in m for m in p["marks"]):
                    raise Fit("there is decoration, or a drawing with unknown marks, on a page with source text")
        low = max((n["box"][1] + n["box"][3] for n in self.nodes if n.get("src")), default=0)
        if low + CLEAR > self.f.ground:
            raise Fit("source text is too close to the floor or furniture")


def _paper(n: dict) -> list:
    return [(a["name"], sorted(a["params"].items())) for p in n["parts"] if p.get("source") and p["t"] == "img"
            for a in p["art"]]


# ---------------------------------------------------------------- choosing a layout, once
def _name(shot: Shot, flip: bool) -> str:
    return f"{shot.name}, mirrored" if flip else shot.name


def _layouts(kind: str, vertical: bool) -> dict[str, tuple[Shot, bool]]:
    return {_name(shot, flip): (shot, flip) for shot in SHOTS[vertical][kind] for flip in (False, True)}


def _built(page: P.Page, size: tuple[int, int], item_id: str, key: str, layout: str, artist: Artist) -> dict:
    """One page in one layout, as plain data. Fit and Refused are about the plan. Anything else is our own fault."""
    known = _layouts(page.kind, size[1] > size[0])
    if layout not in known:
        raise Fit(f"there is no {page.kind} layout called {layout!r}; leave `layout` empty and direct the plan again")
    shot, flip = known[layout]
    try:
        nodes = Composer(page, size, item_id, key, shot, flip, artist).build()
        if page.kind == "peak":
            faces = face_boxes(nodes)
            if any(not tear_paths(n, frame(size), faces)[0] for n in nodes if "half" in n):
                raise Fit("the torn cover has no exit clear of faces and captions")
    except (Fit, Refused):
        raise
    except (ArithmeticError, LookupError, TypeError, ValueError, AttributeError) as e:
        raise LayoutError(f"the layout {layout!r} failed on the {page.kind} page of script scene {page.spec.scene}: "
                          f"{type(e).__name__}: {e}") from e
    return {"key": key, "kind": page.kind, "layout": layout, "bg": page.spec.bg, "scene": page.spec.scene,
            "sourced": P.sourced(page.spec), "t0": page.t0, "t1": page.end, "nodes": nodes}


def framing(sheet: dict, size: tuple[int, int]) -> tuple[str, int]:
    """What a page looks like at a glance: how close it is, and which third of the frame its subject is in."""
    unit, people, things = min(size), [], []
    for n in sheet["nodes"]:
        x = n["box"][0]
        if n["role"] == "person":
            head = next(p for p in n["parts"] if p["t"] == "face")
            people.append((head["w"] / unit, x + head["x"] + head["w"] / 2))
        elif n["role"] == "item":
            things += [(p["w"] * p["h"] / (size[0] * size[1]), x + p["x"] + p["w"] / 2) for p in n["parts"]
                       if p["t"] == "img" and not p.get("paper")]
    third = lambda at: min(2, max(0, int(3 * at / size[0])))  # noqa: E731
    if people:
        head, at = max(people)
        return ("close" if head >= CLOSE else "medium" if head >= MEDIUM else "wide"), third(at)
    if things and max(things)[0] >= BIG_THING:
        return "thing", third(max(things)[1])
    return f"{sheet['kind']} {sheet['layout'].split(',')[0]}", 1


def compose(page: P.Page, size: tuple[int, int], item_id: str, key: str, artist: Artist) -> dict:
    """One page in the layout saved in its plan."""
    if not page.spec.layout:
        raise Fit("this page has no layout yet; run layout.direct first")
    return _built(page, size, item_id, key, page.spec.layout, artist)


OTHER_NUMBER = "is for another number"


def too_full(page: P.Page, whys: list[str]) -> str:
    """What is wrong with a page that fits none of the layouts tried, and how to fix it without touching a source. It
    gives the most common reason, whatever order the layouts were tried in."""
    real = [w for w in whys if OTHER_NUMBER not in w] or ["no layout is for this many people and things"]
    why = min(set(real), key=lambda w: (-real.count(w), w))
    fix = ("Keep every source, its label and its rule exactly as they are: never shorten, shrink or drop one. Instead "
           "use fewer people or drawings, or fewer words that are not from a source, or give each source a page of "
           "its own" if P.sourced(page.spec) else
           "Use fewer people or drawings, or fewer words, or split this into two pages")
    return f"{page.kind}: {why}. {fix}."


def direct(plan: P.MixedPlan, script, words: list[dict], starts: list[float], total: float, size: tuple[int, int],
           item_id: str, artist: Artist, cards: list[dict] | tuple = (),
           recent: list[dict] | tuple = ()) -> tuple[P.MixedPlan, list[tuple[int, str]]]:
    """(a copy of the plan with every layout chosen, [(script scene id, problem)]).

    It changes two things only: it fills each empty `layout`, and it adds a plain `chapter` page for a chapter pause
    that has none. A layout already there is kept, so a fix changes only the pages that were planned again. Each
    page gets a layout that fits, and, where it can, one that looks different from the pages on each side and from
    recent videos. Run it before any check or review: those must all see its result."""
    vertical = size[1] > size[0]
    plan = plan.model_copy(deep=True)
    pages, _ = P.timeline(plan, script, words, starts, total, cards, vertical)
    for page in pages:
        if page.card and not any(s is page.spec for s in plan.scenes):
            at = next((i for i, s in enumerate(plan.scenes) if s.scene == page.spec.scene), len(plan.scenes))
            plan.scenes.insert(at, page.spec)
    old = {name for sig in recent for name in sig.get("layouts", [])}
    found, made, used = [], [None] * len(pages), []
    names = keys(pages)
    for i, page in enumerate(pages):
        if page.spec.layout:
            try:
                made[i] = compose(page, size, item_id, names[i], artist)
            except (Fit, Refused):
                continue                                  # the plan checks will say so
    for i, page in enumerate(pages):
        if page.spec.layout:
            used += [(page.kind, page.spec.layout.split(",")[0])]
            continue
        order = list(_layouts(page.kind, vertical))
        random.Random(f"{item_id}:{names[i]}:{page.kind}").shuffle(order)
        sides = (made[i - 1] if i else None, made[i + 1] if i + 1 < len(pages) else None)
        near = [framing(m, size) for m in sides if m]
        best, whys = None, []
        for layout in order:
            try:
                sheet = _built(page, size, item_id, names[i], layout, artist)
            except (Fit, Refused) as e:
                whys.append(str(e))
                continue
            look, plain = framing(sheet, size), layout.split(",")[0]
            cost = 4 * (look in near) + 2 * (sheet["sourced"] and (page.kind, plain) in used) \
                + (f"{page.kind}/{layout}" in old) + 8 * (i == 0 and look[0] not in ("close", "thing"))
            if best is None or cost < best[0]:
                best = (cost, layout, sheet)
            if not cost:
                break
        if best is None:
            found.append((page.spec.scene, too_full(page, whys)))
            continue
        page.spec.layout, made[i] = best[1], best[2]
        used.append((page.kind, best[1].split(",")[0]))
    return plan, found


def approval(plan: P.MixedPlan, script, size: tuple[int, int], item_id: str, hook: str) -> str:
    """Names one exact result of `direct`, with the narration, video and hook it was made for, and the code and art
    that made it. Whoever checks and reviews a plan keeps this, and page.build refuses anything else."""
    from . import library

    said = [[sc.id, sc.chapter, sc.text] for sc in script.scenes]
    return number_hash([FINISHED, plan.model_dump(), said, list(size), item_id, " ".join(hook.split()),
                        code_version(), library.ART_VERSION])


def keys(pages: list[P.Page]) -> list[str]:
    seen: dict[int, int] = {}
    out = []
    for p in pages:
        n = seen[p.spec.scene] = seen.get(p.spec.scene, -1) + 1
        out.append(f"s{p.spec.scene}-{'c' if p.card else n}")
    return out


def shot_problems(sheets: list[dict], size: tuple[int, int]) -> list[tuple[int, str]]:
    """No two pages in a row framed the same way, different layouts for the source pages of one video, and an
    opening that is a strong picture."""
    out, looks = [], [framing(s, size) for s in sheets]
    for a, b, sheet in zip(looks, looks[1:], sheets[1:]):
        if a == b:
            out.append((sheet["scene"], f"{sheet['kind']}: this page is framed like the one before it ({a[0]}); "
                                        f"use another layout or kind"))
    plain = [(s["kind"], s["layout"].split(",")[0]) for s in sheets if s["sourced"]]
    if len(plain) > 1 and len(set(plain)) == 1:
        out.append((next(s["scene"] for s in reversed(sheets) if s["sourced"]),
                    "every page with source text has the same layout; use another here"))
    if sheets and looks[0][0] not in ("close", "thing"):
        out.append((sheets[0]["scene"], f"{sheets[0]['kind']}: the first frame needs a close-up or one large thing, "
                                        f"not a {looks[0][0]} view"))
    return out


def fit_problems(pages: list[P.Page], size: tuple[int, int], item_id: str, artist: Artist,
                 skip: set[int] | frozenset = frozenset()) -> list[tuple[int, str]]:
    """Builds every page for real in its saved layout, at the sizes of the real drawings. Script scenes in `skip`
    have a problem that must be fixed first, so nothing is drawn for them. A LayoutError goes straight up."""
    out, sheets = [], []
    for page, key in zip(pages, keys(pages)):
        if page.spec.scene in skip:
            continue
        try:
            sheets.append(compose(page, size, item_id, key, artist))
        except (Fit, Refused) as e:
            out.append((page.spec.scene, too_full(page, [str(e)])))
    return out + (shot_problems(sheets, size) if len(sheets) == len(pages) else [])


# ---------------------------------------------------------------- the finished pages, and everything on them
def sheets(pages: list[P.Page], size: tuple[int, int], item_id: str, artist: Artist) -> list[dict]:
    """Every page built and timed. The film is drawn from exactly this, and so is `finished`."""
    names, out = keys(pages), []
    kinds = choose(pages, item_id, names, size[1] > size[0])
    for i, (page, key) in enumerate(zip(pages, names)):
        sheet = compose(page, size, item_id, key, artist)
        came, goes = kinds[i - 1] if i else "", kinds[i] if i < len(kinds) else ""
        # a reveal shows this page before it has the frame to itself, or the next one before this one is gone
        sheet["show"] = [round(page.t0 - (P.TURN / 2 if came in REVEALS else 0), 6),
                         round(page.end + (P.TURN / 2 if goes in REVEALS else 0), 6)]
        sheet.update(turn=came, goes=goes)
        out.append(animate(sheet, page, frame(size), item_id, list(page.looks)))
    return out


FINISHED = 1                      # goes up whenever the format of `finished` changes


def whole(pages: list[P.Page], size: tuple[int, int], item_id: str, artist: Artist) -> tuple[list[dict], list[dict]]:
    """Everything that is ever on screen apart from captions, their ledge and the watermark: every page, and every page
    turn. A vertical ends on its first page again, held still as it was on the first frame, so it loops."""
    f, made = frame(size), sheets(pages, size, item_id, artist)
    if f.vertical:
        back = json.loads(json.dumps(made[0]))
        start, end = pages[-1].end, pages[-1].t1
        back.update(key=back["key"] + "-loop", t0=start, t1=end, show=[start, end], still=True, focus=[], bumps=[],
                    turn=made[-1]["goes"], goes="")
        # only what is there on the first frame
        back["nodes"] = [{k: v for k, v in n.items() if k not in ("burst", "scraps", "in", "acts", "reacts")}
                         | {"on": None, "off": None} | ({"moods": []} if "moods" in n else {}) for n in back["nodes"]
                         if n["on"] is None]
        made.append(back)
    return made, [build_turn(new["turn"], new["t0"], old, new, f, item_id, artist, "still" in new)
                  for old, new in zip(made, made[1:])]


class Incomplete(RuntimeError):
    """The list of what is on a page is not complete, so nothing may be checked against it."""


def finished(pages: list[P.Page], size: tuple[int, int], item_id: str, artist: Artist) -> list[dict]:
    """Every word and drawing on every page, from the same data the pages are drawn from (`sheets`):
    [{"scene", "kind", "texts": [{"where", "text", "from", "start", "end"}],
      "art": [{"name", "params", "words", "marks", "start", "end"}]}]

    `start` is the first frame it is on screen and `end` is the frame after the last, at 60 a second. Anything that
    comes back is listed again. `from` is the plan's field, or what the layout added ("step number", "cover", or
    "drawn" for words in a drawing). `params` is the drawn piece's own Piece.settings, exactly as it is saved. If
    anything is missing, unknown or does not match, it raises Incomplete. A page turn is listed with the page it
    brings in, so its times can start before that page does. FINISHED is this format's version: save every list as
    `listing` makes it. It is what the film is built from: only the finished video can
    prove what a viewer sees. Captions, the watermark and shapes are in page.overlay's list instead."""
    return describe(pages, *whole(pages, size, item_id, artist), artist)


def describe(pages: list[P.Page], made: list[dict], turns: list[dict], artist: Artist) -> list[dict]:
    """`finished`, from what `whole` has already made."""
    out = []
    for page, sheet in zip(pages, made):
        texts, art = _on_page(sheet, artist)
        flat = lambda t: "".join(t.split()).upper().strip('"\u201c\u201d')  # noqa: E731
        places = {n["id"]: n.get("seq", 0) for n in sheet["nodes"]}
        title = flat("".join(x["text"] for x in sorted(texts, key=lambda x: places[x["where"]]) if x["from"] == "text"))
        for name, text in P.shown(page.spec):
            if flat(text) not in [flat(x["text"]) for x in texts] and not (name == "text" and flat(text) == title):
                raise Incomplete(f"script scene {page.spec.scene}: the {name} {text!r} is not on the page")
        out.append({"scene": page.spec.scene, "kind": page.kind, "texts": texts, "art": art})
    if len(made) > len(pages):                            # the first page comes back at the end of a vertical
        texts, art = _on_page(made[-1], artist)
        out[0]["texts"] += texts
        out[0]["art"] += art
    for n, turn in enumerate(turns):                      # a turn belongs to the page it brings in
        nodes = [{**x, "on": turn["t"] - turn["d"] / 2, "off": turn["t"] + turn["d"] / 2} for x in turn["nodes"]]
        texts, art = _on_page({"show": [0.0, pages[-1].t1], "nodes": nodes}, artist)
        out[(n + 1) % len(out)]["texts"] += texts
        out[(n + 1) % len(out)]["art"] += art
    return out


def listing(made: list[dict], size: tuple[int, int], item_id: str) -> dict:
    """What to save: a list from `finished`, with everything it is true for. Another version can never be read as it."""
    from . import library

    return {"format": FINISHED, "code_version": code_version(), "art_version": library.ART_VERSION,
            "size": list(size), "item": item_id, "pages": made}


def _on_page(sheet: dict, artist: Artist) -> tuple[list[dict], list[dict]]:
    """The words and drawings of these nodes, each with the frames it is on screen."""
    first, last = map(first_frame, sheet["show"])
    texts: list[dict] = []
    art: list[dict] = []
    letters: list[tuple[int, int, dict]] = []
    for n in sheet["nodes"]:
        a = first if n["on"] is None else max(first, first_frame(n["on"]))
        b = last if n["off"] is None else min(last, first_frame(n["off"]))
        if n.get("letter") is not None:
            letters.append((a, b, n))
        blocks: dict[int, list[dict]] = {}
        for p in (p for p in n["parts"] if p["t"] == "ln"):
            if not p.get("of"):
                raise Incomplete(f"{n['id']}: nobody knows where {p['text']!r} comes from")
            blocks.setdefault(p["whole"], []).append(p)
        texts += [{"where": n["id"], "text": " ".join(p["text"] for p in lines), "from": lines[0]["of"], "start": a,
                   "end": b} for lines in blocks.values()]
        for p in (p for p in n["parts"] if p["t"] == "img"):
            for drawn, words, marks, spans in zip(p["art"], p["words"], p["marks"], _faces(n, a, b), strict=True):
                pairs = drawn["settings"]
                if pairs is None or words is None or marks is None:
                    raise Incomplete(f"{n['id']}: the settings, words or marks of {drawn['name']} are unknown")
                pairs = tuple(map(tuple, pairs)) if isinstance(pairs, list) else pairs        # a copied page
                wrong = wrong_settings(pairs, drawn["params"], artist.catalogue.get(drawn["name"], {}))
                if wrong is None or wrong:
                    raise Incomplete(f"{n['id']}: {drawn['name']} has the wrong settings: {wrong or 'unreadable'}")
                if P.marked(drawn["name"], {k: v for k, v in pairs if v is not None}, artist.catalogue) != set(marks):
                    raise Incomplete(f"{n['id']}: {drawn['name']} is not marked as the catalogue says")
                for start, end in spans:
                    art.append({"name": drawn["name"], "params": pairs, "words": words, "marks": marks,
                                "start": start, "end": end})
                    if words and n.get("letter") is None:
                        texts.append({"where": n["id"], "text": " ".join(words), "from": "drawn", "start": start,
                                      "end": end})
    if letters:
        said = " ".join("".join(n["ch"] for _, _, n in letters if n["line"] == k)
                        for k in sorted({n["line"] for _, _, n in letters}))
        if said.replace(" ", "") != "".join(letters[0][2]["all"].upper().split()):
            raise Incomplete(f"the cut-out letters say {said!r}, not {letters[0][2]['all']!r}")
        texts.append({"where": letters[0][2]["id"], "text": letters[0][2]["all"], "from": "text",
                      "start": min(a for a, _, _ in letters), "end": max(b for _, b, _ in letters)})
    return texts, art


def first_frame(t: float) -> int:
    """The first frame a change at this time is seen on, with the same tolerance as the runtime (SOON in mixed.js)."""
    return math.ceil((t - 1e-6) * P.FPS)


def _faces(n: dict, a: int, b: int) -> list[list[tuple[int, int]]]:
    """For each picture of a node, when it is on screen. Only a person has more than one: a face for each mood."""
    if n["role"] != "person":
        return [[(a, b)] if b > a else []]
    spans: list[list[tuple[int, int]]] = [[] for _ in n["parts"][0]["files"]]
    now, since = 0, a
    for t, m, _ in n.get("moods", []):
        at = min(b, max(a, first_frame(t)))
        if m != now:
            spans[now] += [(since, at)] if at > since else []
            now, since = m, at
    spans[now] += [(since, b)] if b > since else []
    return spans
