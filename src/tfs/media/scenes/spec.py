"""Scene templates: what a plan may hold, checked before any page is built.

A plan is a list of scenes that follow each other with no gap. Each scene is one of a few fixed layouts (KINDS) with
its own words and its own times, all in seconds from the start of the film. The layouts live in
engine/runtime/scenes.js. This file only says which fields a layout takes and how long each may be, so that the text
always fits its box. It never checks whether the words are true: that is the fact check's job.

A plan may name its format (FORMATS): "vertical", the Short, or "wide", a 1920 x 1080 landscape video. One that names
none is vertical. The limits are the same in both, so one plan can be drawn in either frame: each frame's layout in
scenes.js is made to hold the longest texts allowed here.
"""
from __future__ import annotations

import re

from . import geo

FORMATS = ("vertical", "wide")
KINDS = ("hook", "doc_list", "quote", "cards", "question", "map", "graph", "sources", "end")
SHORTEST = {"hook": 1.5, "doc_list": 1.5, "quote": 3.0, "cards": 2.5, "question": 2.0, "map": 3.0, "graph": 3.5,
            "sources": 3.0, "end": 1.5}
SHORT = 1.2                                   # seconds, for a template with no figure of its own above
LEAD = 0.4                                    # a timed thing needs this long before its scene ends, to be seen
HOLD = 3.0                                    # seconds a scene may stand with nothing new landing on it
EPS = 1e-6                                    # times are sums of rounded seconds: 31.342 - 29.842 is not quite 1.5
MOVING = ("hook", "end")                      # the town moves by itself for as long as these are on screen
ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
HANDLE = re.compile(r"@[A-Za-z0-9._]{1,30}")
LAST = ("end", "sources")                     # the film may only stop on a frame that still has words on it
# A long video is drawn as pieces joined end to end (plan key `piece`). Only the first opens on a hook and only the
# last stops on an ending: the frames either side of a join belong to one film. A plan with no `piece` is a film.
PIECES = ("first", "middle", "last")
CAPTION = 34                                  # characters in one caption line
CAPTION_HOLD = 26                             # a line held together by a number: fits the safe width at 38 px or more
# A graph value as its source writes it: digits with commas or a decimal point, a peso sign before or a percent
# sign after. Nothing else, so the page can place it on the scale without guessing what a word means.
AMOUNT = re.compile(r"(-?)(\u20b1?)(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(%?)")


def format_of(sp: dict) -> str:
    """The format a plan is drawn in: the one it names, or vertical. A plan naming any other is refused by check()."""
    return sp.get("format") or "vertical"


def number(value) -> bool:
    """A real, finite time in seconds. True and False, NaN, infinity and absurd sizes are not."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and -1e6 < value < 1e6   # NaN fails both


def _text(problems: list[str], where: str, value, most: int, needed: bool = True) -> str:
    if value is None and not needed:
        return ""
    if not isinstance(value, str) or not value.strip():
        problems.append(f"{where} is missing")
        return ""
    if value != value.strip() or not value.isprintable():
        problems.append(f"{where} has a line break, a hidden character, or a space at its start or end")
    if len(value) > most:
        problems.append(f"{where} is {len(value)} characters, and at most {most} fit")
    return value


def _texts(problems: list[str], where: str, values, least: int, most: int, longest: int) -> list[str]:
    if not isinstance(values, list) or not least <= len(values) <= most:
        problems.append(f"{where} must hold {least} to {most} texts")
        return []
    return [_text(problems, f"{where}[{n}]", v, longest) for n, v in enumerate(values)]


def _mark(problems: list[str], where: str, text: str, mark) -> None:
    if mark is None:
        return
    if not isinstance(mark, str) or not mark or mark not in text:
        problems.append(f"{where}: the marked words are not an exact part of the text")


def _hook(p, w, s):
    _text(p, f"{w}.big", s.get("big"), 14)
    _text(p, f"{w}.small", s.get("small"), 40, needed=False)
    if s.get("prop") is not None:
        _text(p, f"{w}.prop.title", s["prop"].get("title") if isinstance(s["prop"], dict) else None, 18)
    if number(s.get("prop_t")) and number(s.get("t0")) and s["prop_t"] < s["t0"] + 0.2 - EPS:
        p.append(f"{w}.prop_t must be at least 0.2 s after the scene starts")


def _doc_list(p, w, s):
    _texts(p, f"{w}.docs", s.get("docs"), 2, 3, 60)


def _quote(p, w, s):
    _text(p, f"{w}.label", s.get("label"), 60)
    _text(p, f"{w}.to", s.get("to"), 70, needed=False)
    _mark(p, f"{w}.mark", _text(p, f"{w}.quote", s.get("quote"), 220), s.get("mark"))
    given = [s[k] for k in ("label_t", "sheet_t", "open_t", "mark_t", "mark_end_t") if number(s.get(k))]
    if given != sorted(given):
        p.append(f"{w}: label_t, sheet_t, open_t, mark_t and mark_end_t must be in that order")


def _cards(p, w, s):
    cards = s.get("cards")
    if not isinstance(cards, list) or not 1 <= len(cards) <= 2 or not all(isinstance(c, dict) for c in cards):
        p.append(f"{w}.cards must hold 1 or 2 cards")
        return
    for n, card in enumerate(cards):
        at = f"{w}.cards[{n}]"
        _text(p, f"{at}.label", card.get("label"), 70)
        rules = card.get("rules")
        two = isinstance(rules, list) and len(rules) == 2
        got = _texts(p, f"{at}.rules", rules, 1, 2, 60 if two else 110)
        _mark(p, f"{at}.mark", got[0] if got else "", card.get("mark"))
        if "rules_t" in card and (not isinstance(card["rules_t"], list) or not isinstance(rules, list)
                                  or len(card["rules_t"]) != len(rules)):
            p.append(f"{at}.rules_t needs one time for each rule")
    if "in_t" in cards[0]:
        p.append(f"{w}.cards[0].in_t is not used: the first card is there from the start of the scene")
    if len(cards) == 2 and number(s.get("t0")):
        if not number(cards[1].get("in_t")) or cards[1]["in_t"] < s["t0"] + 0.5 - EPS:
            p.append(f"{w}.cards[1].in_t must be a time at least 0.5 s after the scene starts")


def _question(p, w, s):
    _text(p, f"{w}.lead", s.get("lead"), 10, needed=False)
    lines = _texts(p, f"{w}.lines", s.get("lines"), 1, 3, 14)
    if "lines_t" in s and (not isinstance(s["lines_t"], list) or len(s["lines_t"]) != len(lines)):
        p.append(f"{w}.lines_t needs one time for each line")


def amount(text) -> tuple[str, float] | None:
    """(signs, number) of a graph value: `\u20b11,250.5` is (`\u20b1`, 1250.5) and `6.1%` is (`%`, 6.1). None when
    the text is not one plain number."""
    m = AMOUNT.fullmatch(text) if isinstance(text, str) else None
    if not m:
        return None
    return m.group(2) + m.group(5), float(m.group(1) + m.group(3).replace(",", "") + (m.group(4) or ""))


def _map(p, w, s):
    _text(p, f"{w}.heading", s.get("heading"), 28)
    label = _text(p, f"{w}.label", s.get("label"), 60, needed=False)
    places = s.get("places")
    if not isinstance(places, list) or not 1 <= len(places) <= 3 or not all(isinstance(x, dict) for x in places):
        p.append(f"{w}.places must hold 1 to 3 places")
        return
    drawn = []
    for n, place in enumerate(places):
        at = f"{w}.places[{n}]"
        name = _text(p, f"{at}.name", place.get("name"), 32)
        found = geo.place(name) if name else None
        if name and found is None:
            p.append(f"{at}.name: {name!r} is not a place the map can draw")
        elif found in drawn:
            p.append(f"{at}.name: {name!r} is on this map twice")
        elif name and name != geo.label(name).upper():       # what is typed goes on screen: only the map's own name
            p.append(f"{at}.name: {name!r} must be written as the map writes it, {geo.label(name).upper()!r}")
        drawn.append(found)
        if _text(p, f"{at}.note", place.get("note"), 44, needed=False) and not label:
            p.append(f"{at}.note needs the label of its source on the map")


def _graph(p, w, s):
    _text(p, f"{w}.title", s.get("title"), 30)
    unit = _text(p, f"{w}.unit", s.get("unit"), 30, needed=False)
    _text(p, f"{w}.label", s.get("label"), 60)
    points = s.get("points")
    if not isinstance(points, list) or not 3 <= len(points) <= 6 or not all(isinstance(x, dict) for x in points):
        p.append(f"{w}.points must hold 3 to 6 points")              # two points are not a trend
        return
    wide = len(points) <= 4                                # fewer points leave each one more room
    seen, signs = [], set()
    for n, point in enumerate(points):
        at = f"{w}.points[{n}]"
        x = _text(p, f"{at}.x", point.get("x"), 14 if wide else 8)
        if x and x.lower() in seen:
            p.append(f"{at}.x: {x!r} is on this graph twice")
        seen.append(x.lower())
        value = _text(p, f"{at}.value", point.get("value"), 9 if wide else 7)
        got = amount(value) if value else None
        if value and got is None:
            p.append(f"{at}.value: {value!r} is not a plain number (digits, with commas, a decimal point, a peso "
                     "sign before or a percent sign after)")
        elif got:
            signs.add(got[0])
    if len(signs) > 1:
        p.append(f"{w}.points mix units: every value must carry the same peso or percent sign, or none")
    if signs == {""} and not unit:
        p.append(f"{w}.unit is missing: values with no peso or percent sign need their unit shown")


def _sources(p, w, s):
    _mark(p, f"{w}.mark", _text(p, f"{w}.head", s.get("head"), 44), s.get("mark"))
    items = s.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= 3 or not all(isinstance(i, dict) for i in items):
        p.append(f"{w}.items must hold 1 to 3 sources")
        return
    most = 72 if len(items) > 2 else 90                    # three rows are lower than one or two (see scenes.js)
    for n, item in enumerate(items):
        _text(p, f"{w}.items[{n}].rule", item.get("rule"), most)
        _text(p, f"{w}.items[{n}].label", item.get("label"), 60)
    landed = [i["in_t"] for i in items if number(i.get("in_t"))]
    if landed != sorted(landed):
        p.append(f"{w}.items must land in the order they are listed")
    if "follow_t" in s and number(s.get("t1")) and (not number(s["follow_t"]) or s["follow_t"] > s["t1"] - 0.5 + EPS):
        p.append(f"{w}.follow_t must be at least 0.5 s before the scene ends")


def _end(p, w, s):
    bubble = s.get("bubble")
    if not isinstance(bubble, str) or not 1 <= len(bubble.split("\n")) <= 2:
        p.append(f"{w}.bubble must be one or two lines")
    else:
        for n, line in enumerate(bubble.split("\n")):
            _text(p, f"{w}.bubble line {n + 1}", line, 16)
    _text(p, f"{w}.bar", s.get("bar"), 18, needed=False)


FIELDS = {"hook": _hook, "doc_list": _doc_list, "quote": _quote, "cards": _cards, "question": _question,
          "map": _map, "graph": _graph, "sources": _sources, "end": _end}


def _times(found: list, where: str, value) -> None:
    """Every number under a key that ends in _t, with where it was found."""
    if isinstance(value, dict):
        for key, inner in value.items():
            if key.endswith("_t"):
                found.extend((f"{where}.{key}", t) for t in (inner if isinstance(inner, list) else [inner]))
            else:
                _times(found, f"{where}.{key}", inner)
    elif isinstance(value, list):
        for n, inner in enumerate(value):
            _times(found, f"{where}[{n}]", inner)


def _sweeps(found: list, value) -> None:
    """Every (mark_t, mark_end_t) pair with words to mark: a highlight that is still being drawn between its two
    times. Two times with nothing to highlight draw nothing, so they are no sweep."""
    if isinstance(value, dict):
        if number(value.get("mark_t")) and number(value.get("mark_end_t")) and value.get("mark"):
            found.append((value["mark_t"], value["mark_end_t"]))
        for inner in value.values():
            _sweeps(found, inner)
    elif isinstance(value, list):
        for inner in value:
            _sweeps(found, inner)


def stands(s: dict) -> list[tuple[float, float]]:
    """(from, to) of every stretch of one scene in which the plan lands nothing new. The scene's own start and end
    count as changes, and so do a beat (`beats_t`) and a highlight for as long as it is being drawn. The slow drift
    every scene has does not: it keeps the frame alive, but it gives the viewer nothing new to look at. Places,
    points and rows that a plan leaves untimed are spread over the scene by the page itself, so such a scene has no
    stretch to report."""
    if any("in_t" not in x for k in ("places", "points", "items") for x in s.get(k) or [] if isinstance(x, dict)):
        return []
    found: list = []
    _times(found, "", s)
    t0, t1 = s["t0"], s["t1"]
    points = sorted({t0, t1, *(t for _, t in found if number(t) and t0 <= t <= t1)})
    sweeps: list = []
    _sweeps(sweeps, s)
    return [(a, b) for a, b in zip(points, points[1:]) if not any(x <= a and b <= y for x, y in sweeps)]


def _hold(s: dict) -> tuple[float, float]:
    """(seconds, from when) of the longest stretch of one scene in which the plan lands nothing new (see stands)."""
    return max(((b - a, a) for a, b in stands(s)), default=(0.0, s["t0"]))


def hold(sp: dict) -> float:
    """The longest time, in seconds, that any scene of a plan stands with nothing scheduled to change on it. Scenes
    over the moving town are left out. A plan whose times cannot be read gives 0: check() names those faults."""
    try:
        return round(max((_hold(s)[0] for s in sp["scenes"] if s.get("kind") not in MOVING), default=0.0), 3)
    except (AttributeError, KeyError, TypeError):
        return 0.0


def check(sp: dict) -> list[str]:
    """Everything wrong with a plan, in plain words. An empty list means the page can be built."""
    problems: list[str] = []
    duration, scenes = sp.get("duration"), sp.get("scenes")
    if not isinstance(sp.get("id"), str) or not ID.fullmatch(sp["id"]):
        problems.append("the plan's id must be 1 to 64 letters, digits, hyphens or underscores")
    if "format" in sp and sp["format"] not in FORMATS:
        problems.append(f"the plan's format must be one of {', '.join(FORMATS)}, not {sp['format']!r}")
    if "piece" in sp and sp["piece"] not in PIECES:
        problems.append(f"the plan's piece must be one of {', '.join(PIECES)}, not {sp['piece']!r}")
    if "piece" in sp and format_of(sp) != "wide":         # pieces are only ever cut from a long, landscape video
        problems.append(f"a piece of a long video must be laid out wide, not {format_of(sp)!r}")
    if not number(duration) or duration <= 0:
        return problems + ["the plan has no length"]
    if not isinstance(scenes, list) or not scenes or not all(isinstance(s, dict) for s in scenes):
        return problems + ["the plan has no scenes"]
    before = 0.0
    for n, s in enumerate(scenes):
        where, kind = f"scene {n + 1}", s.get("kind")
        if kind not in KINDS:
            problems.append(f"{where}: {kind!r} is not a scene template")
            continue
        t0, t1 = s.get("t0"), s.get("t1")
        if not number(t0) or not number(t1):
            problems.append(f"{where} has no start or end time")
            break
        if abs(t0 - before) > 0.011:
            problems.append(f"{where} starts at {t0}, but the scene before it ends at {before}")
        if t1 - t0 < SHORTEST.get(kind, SHORT) - EPS:
            problems.append(f"{where} ({kind}) lasts {t1 - t0:.2f} s, and needs {SHORTEST.get(kind, SHORT)} s")
        before = t1
        FIELDS[kind](problems, where, s)
        if "beats_t" in s and (kind in MOVING or not isinstance(s["beats_t"], list)):
            problems.append(f"{where}.beats_t must be a list of times, and the town needs none: it moves by itself")
        found: list = []
        _times(found, where, s)
        for name, t in found:
            if not number(t) or not t0 - EPS <= t <= t1 - LEAD + EPS:
                problems.append(f"{name} is {t!r}: it must be inside its scene ({t0} to {t1}) and at least "
                                f"{LEAD} s before its end")
        still, since = _hold(s) if kind not in MOVING else (0.0, t0)
        if still > HOLD + 0.001:
            problems.append(f"{where} ({kind}) stands for {still:.1f} s from {since:.1f} s with nothing new landing "
                            f"on it, and at most {HOLD} s may pass. Land something in that stretch: give the part "
                            "another rule, card, line, place or point, or split it into two parts")
    if abs(before - duration) > 0.011:
        problems.append(f"the last scene ends at {before}, but the film is {duration} s long")
    if scenes[0].get("kind") != "hook" and sp.get("piece") in (None, "first"):
        problems.append("the first scene must be a hook, so the first frame has words on it")
    if scenes[-1].get("kind") not in LAST and sp.get("piece") in (None, "last"):
        problems.append("the last scene must be an ending or a sources card, so the last frame is not empty")
    if "handle" in sp and (not isinstance(sp["handle"], str) or not HANDLE.fullmatch(sp["handle"])):
        problems.append("the handle must be @ and up to 30 letters, digits, dots or underscores")
    if any(s.get("kind") == "sources" and "follow_t" in s for s in scenes) and not sp.get("handle"):
        problems.append("a follow line needs the channel's handle")
    problems.extend(_captions(sp.get("captions"), duration))
    return problems


def _captions(captions, duration: float) -> list[str]:
    if not isinstance(captions, list) or not all(isinstance(c, dict) for c in captions):
        return ["the plan has no caption list"]
    problems, before = [], 0.0
    for n, c in enumerate(captions):
        where = f"caption {n + 1}"
        text, on, off = c.get("text"), c.get("on"), c.get("off")
        _text(problems, where, text, CAPTION)
        if not number(on) or not number(off):
            problems.append(f"{where} has no times")
            continue
        if not max(0.0, before - 0.001) <= on < off <= duration + 0.001:
            problems.append(f"{where} runs from {on} to {off}, which overlaps the one before or runs past the end")
        before = off
    return problems
