"""Shot planner for the Night City Diorama look: turns a finished, fact-checked and voiced script into a shot list.

The planner (a model) chooses a place, objects, what they do and a camera move for each stretch of the script, and may ask
for at most NEW items the library does not have. Code does the rest and trusts none of it:
- every time comes from the narrator's own words;
- every word on screen goes through scene_designer.fact_problems, the live look's own fact rules, by being laid out as one
  of its designs: words on an object, a label or a card are free lines, words on a document are copied from its source;
- the shot rules below (a source on every shot, no place twice in a row with the same camera, no place over a third);
- a second model that did not write the plan reads every line; a third looks at a picture of every shot before the film.
"""
from __future__ import annotations

import json
import logging
import math
import re
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from pathlib import Path

from pydantic import BaseModel, model_validator

from ..media.city import library, page, sound
from ..models import Script, Shot as ReviewShot, ShotList
from . import scene_designer as sd

log = logging.getLogger(__name__)
AGENT, CHECKER, LOOKER = "city_designer", "city_plan_checker", "city_shot_judge"
ATTEMPTS, LOOKS, NEW, AFTER = 8, 3, 4, 3                                # planner calls, looks at the stills, new items for one video
# AFTER: plans still allowed once an item could not be built: a plan made around it is a new plan (2026-12-29)
LAST = 3                                                      # in the last three plans a refused sign goes too, not only small words
DROP = 2                                                      # from the third plan on, words that are still refused are taken off the screen
SHORT, LONG, THINGS, CARDS = 0.9, 4.6, 3, 2
PAPER = 2.4                                                   # seconds a paper with only a heading may be the whole picture: twice it was where viewers left (2026-12-28)
LONG_BOARD = 9.0                                              # a board changes with every row, so it may stay for a whole ladder of levels
ROW_FOR = 0.6                                                 # seconds a row of a board is lit before the cut, at least
CROSS_WITHIN = 0.6                                            # words that are not so may stand uncrossed for no longer than this
MOST = {"text": 26, "label": 27, "stamp": 14, "card_big": 9, "card_small": 34, "line": 110, "row": 32}
TIGHT = [6.0, 0.0, 8.0, 6.0, 1.06, 0.92]                       # a step nearer than any named camera, for words that miss the size by a little
MOVE = ((-50, 50), (-50, 50), (3, 60), (3, 60), (1, 2.2), (.9, 1.6))   # limits of a camera move of the planner's own
LOOK = {"barong", "terno", "staff"}
DATE = r"(?:(?:signed|issued|released|published|approved|accessed|dated|updated)\s+)?(?:(?:[A-Z][a-z]+\s+\d{1,2},?\s+)?(?:19|20)\d\d|\d{1,2}\s+[A-Z][a-z]+\s+(?:19|20)\d\d)"
PAPER_NAME = re.compile(r"\b(?:Order|Circular|Memorandum|Memo|Act|Code|Manual|Resolution|Ordinance|Proclamation|Constitution|Bulletin|Advisory|Rules?|Regulations?|G\.R\.|Decision)\b")
ONE_LINE = 42                                                 # characters of a source label that fit on one line
HOOK_FOR = 2.8                                                # seconds the approved hook stays up, at most


class Thing(BaseModel):
    kind: str
    cue: str = ""                 # the narrator's words at which it lands; "" = with the shot
    label: str = ""
    text: str = ""
    lines: str = ""               # document: words copied from the shot's source
    mark: str = ""                # the part of `lines` to highlight
    wrapped_statement: bool = False  # one claim in two simultaneous lines
    rows: list[str] = []          # board: 2 to 4 short lines, "WHEN: WHAT"
    row_cues: list[str] = []      # board: for each row, the words at which it lights; empty = found by code from the row's own words
    action: str = "land"
    action_cue: str = ""
    stamp: str = ""
    colour: str = "red"
    start: int = 1
    end: int = 1
    look: str = "staff"
    words_taken_off: bool = False                            # leave it out: code sets it


class CityShot(BaseModel):
    script_scene: int
    cue: str = ""                 # the narrator's words at which this shot begins; "" only for the first of a scene
    role: str = ""                # the first three shots only: money, gap, stakes (code sets the order)
    place: str
    elsewhere: bool = False       # the same kind of place, but another town's: drawn in other colours
    camera: str = "push"
    move: list[float] = []        # a camera move of its own: turn, height and distance, from and to
    things: list[Thing] = []
    map_places: list[str] = []
    lit: int = 0
    card_big: str = ""
    card_small: str = ""
    card_cue: str = ""
    source: str                   # the source id behind what this shot says
    source_label: str = ""        # optional section of the very same source


class NewItem(BaseModel):
    name: str
    type: str                     # object or place
    indoors: bool = False
    has_text: bool = False        # an object that carries words the plan gives it
    about: str                    # one line: what it is
    brief: str                    # what it must look like and do
    levels: int = 0               # an object that stands at one of so many levels (a gauge, a signal mast), 2 to 5; else 0
    stand_in: str                 # the library item used if it cannot be built


class CityDesign(BaseModel):
    labels: list[sd.Label]
    shots: list[CityShot]
    keys: list[str] = []          # spoken words to highlight in the captions
    new: list[NewItem] = []

    @model_validator(mode="after")
    def _plain_ids(self):
        for held in (*self.labels, *self.shots):
            held.source = sd.bare(held.source)
        return self


class Seen(BaseModel):
    shot: int
    ok: bool
    problem: str = ""


class Look(BaseModel):
    shots: list[Seen]


# ---------------------------------------------------------------- what is on screen, as the live look's own rules read it
def shadow(design: CityDesign) -> tuple[sd.Design, dict[int, str]]:
    """The words of the plan laid out as a scene_designer.Design, one part for each, and the name of what each part is."""
    parts: list[sd.Part] = []
    names: dict[int, str] = {}

    def add(where: str, **k) -> None:
        parts.append(sd.Part(script_scenes=[], **k))
        names[len(parts)] = where

    for n, s in enumerate(design.shots):
        at = f"shot {n + 1}"
        for i, o in enumerate(s.things):
            it = f"{at} object {i + 1} ({o.kind})"
            for name, text in (("text", o.text), ("label", o.label), ("stamp", o.stamp if o.action == "stamp" else "")):
                if text:
                    add(f"{it} {name}", kind="question", lines=[text.replace("\n", " ") if name == "label" else text])
            display_rows = [" ".join(o.rows)] if o.wrapped_statement else o.rows
            for j, r in enumerate(display_rows):                          # each row has its own name, or two rows look like two verdicts on one
                add(f"{it} row {j + 1}", kind="question", lines=[r])
            if o.kind == "calendar" and o.end != o.start:
                add(f"{it} last number", kind="question", lines=[str(o.end)])
            if o.lines:
                add(f"{it} lines", kind="cards", cards=[sd.Card(source=s.source, rules=[o.lines], mark=o.mark)])
        if s.card_big or s.card_small:
            add(f"{at} card", kind="question", lines=[f"{s.card_big} {s.card_small}".strip()])
        if s.place == "map" and s.map_places:
            add(f"{at} map", kind="map", source=s.source, places=[sd.Place(name=p) for p in s.map_places])
    return sd.Design(labels=design.labels, parts=parts, end_bubble=[]), names


def _named(text: str, names: dict[int, str]) -> str:
    return re.sub(r"part (\d+) \(\w+\)(?: question| card \d+ rule \d+)?", lambda m: names.get(int(m.group(1)), m.group()), text)


PEOPLE = {"family", "person", "group", "pupils"}
READ = {"phone", "receipt", "id_card", "book", "signpost"}      # things a viewer reads: never blank (2026-12-29: an empty phone in the hook)
# the opening of the owner's course (2026-12-29): the most striking picture, the open question, the person who loses. Fast camera moves, each over in about a second
OPENING, OPEN_FOR = ("money", "gap", "stakes"), 2.6           # seconds one of them may last, so that a settled camera never stands long
FAST = ("crash", "whip", "drop", "rush")
SLOW = ("push", "orbit", "low", "close", "slide", "crane", "top")
ANSWERS = {"stamp", "tick", "relief", "rest", "cheer", "leave", "turn_back"}


def opens(d: CityDesign) -> bool:
    return len(d.shots) > 5


def has_person(kind: str, extra: dict[str, dict] | None) -> bool:
    """A person of the library, or an item built for this script with one standing in it."""
    return kind in PEOPLE or "k.person(" in ((extra or {}).get(kind) or {}).get("code", "")


def opening_problems(d: CityDesign, extra: dict[str, dict] | None = None) -> list[str]:
    """The first three pictures: what each must show. Their cameras are set by code (`cameras`)."""
    if not opens(d):
        return []
    out, words = [], lambda o: o.kind in library.WITH_TEXT and o.kind not in ("gate", "two_towns", "gauge", "clock")
    for n, (s, role) in enumerate(zip(d.shots, OPENING)):
        at = f"shot {n + 1} is the {role} shot"
        if s.role != role:
            out.append(f"shot {n + 1}: the first three shots have the `role` money, gap and stakes, in that order")
        if role == "money" and (not s.things or all(words(o) for o in s.things)):
            out.append(f"{at}: show the most striking picture of the story, happening, never a paper, a sign, a phone or an empty place")
        if role == "stakes" and not any(has_person(o.kind, extra) for o in s.things):
            out.append(f"{at}: show the person who loses if the answer is wrong (`family` or `person`), feeling it")
        if any(o.action in ANSWERS for o in s.things):
            out.append(f"{at}: it gives the answer or the relief away. The opening only asks: keep that action for later")
    asleep = [n for n, s in enumerate(d.shots[:3]) if any(o.kind == "family" and o.action == "sleep" for o in s.things)]
    if asleep and (up := [n for n, s in enumerate(d.shots[:3]) if any(o.kind in ("family", "pupils") and o.action != "sleep" for o in s.things)]):
        out.append(f"shot {asleep[0] + 1} shows the child asleep and shot {up[0] + 1} shows the child up and about, in the same few seconds: there show the parent alone (`person` with `worry`, in the `home`)")
    if any(s.role for s in d.shots[3:]):
        out.append("only the first three shots have a `role`")
    return out


def cameras(d: CityDesign) -> None:
    """Sets what needs no new plan: a fast move of its own for each opening shot, and never the same move twice running."""
    if not opens(d):
        return
    for n, s in enumerate(d.shots):
        by = [d.shots[k].camera for k in (n - 1, n + 1) if 0 <= k < len(d.shots)]
        if n < len(OPENING):
            used = [x.camera for x in d.shots[:n]]
            s.move = []
            if s.camera not in FAST or s.camera in used:
                s.camera = next(c for c in FAST if c not in used)
        elif s.camera in FAST or (n and s.camera == by[0] and s.camera != "wide"):
            words = any(o.text or o.rows or o.lines for o in s.things)
            s.camera, s.move = ("wide" if not s.things else next(c for c in (("close", "push", "low") if words else ("orbit", "low", "push", "close")) if c not in by)), []
DANGER = re.compile(r"\b(?:baha|bumaha|binaha|bagyo|lindol|sunog|flood\w*)\b|flood", re.I)
ALONE = 4                                                     # shots in a row with nobody in them, at most: signs alone felt cold (2026-12-29)
# a word that narrows or widens a rule when it is said, and the words that keep it on a sign (2026-12-27: "kindergarten pababa lang" over a sign that said KINDERGARTEN)
LIMITS = {"pababa": {"below", "down", "lower", "under", "younger"}, "pataas": {"up", "higher", "above", "over"}, "lang": {"only", "just", "up"}, "lamang": {"only", "just", "up"}}      # UP TO KINDERGARTEN is a limit too, and shuts out no smaller child


DAYPART = {"umaga": "morning", "hapon": "afternoon", "gabi": "evening"}      # "kung pang-umaga siya": a card must be able to say MORNING (2026-12-29)


SCHOOL_DAY = re.compile(r"\b(?:pasok|klase|class(?:es)?)\b", re.I)


def limits_said(script: Script) -> str:
    """The narrator's limits in English, so that the fact rules know the words a whole sign needs."""
    out = []
    for sc in script.scenes:
        w = [sd._word(x) for x in sc.text.split()]
        for a, b, c in zip(["", *w], w, [*w[1:], ""]):
            if b in ("pababa", "pataas"):
                ends = ("below", "lower") if b == "pababa" else ("up", "higher", "above")
                out += [f"{a} {j} {e}{' only' * (c in ('lang', 'lamang'))}." for e in ends for j in ("and", "or")]
            elif b in ("lang", "lamang") and a:
                out.append(f"{a} only.")
            elif b in ("pati", "kasama"):
                out.append(f"{c} too.")
            if part := next((v for k, v in DAYPART.items() if re.fullmatch(rf"(?:pang?-?)?{k}", b)), ""):
                out.append(f"{part}. for {part} classes. {part} classes.")
            if (b == "hindi" and c == "pa") or (b in ("wala", "walang") and c == "pa"):
                out.append("not yet.")
            if b in ("walang", "wala") and c in ("anunsyo", "announcement", "abiso", "advisory", "post"):
                out.append("no announcement yet. no announcement.")
    return "\n".join(out)


def limits_missing(text: str, on: list[dict]) -> list[str]:
    """Limits the narrator puts right behind a word of this sign that the sign itself leaves out."""
    shown, out = {sd._word(x) for x in re.split(r"[\s:,]+", text)} - {""}, []
    for i, w in enumerate(on):
        if sd._word(w["w"]) not in shown - SMALL or str(w["w"])[-1] in ".,;:?!":
            continue
        for near in on[i + 1:i + 4]:
            if (k := sd._word(near["w"])) in LIMITS and not LIMITS[k] & shown:
                out.append(k)
            if str(near["w"])[-1] in ".,;:?!" or sd._word(near["w"]) not in LIMITS:
                break
    return list(dict.fromkeys(out))


LEVEL = re.compile(r"\b([A-Za-z]{3,})\s+(?:No\.?\s*|Number\s+)?(\d)\b")


def levels_left_out(o: Thing, before: str) -> list[str]:
    """Levels the narrator has named by the end of this shot that the board of the same levels does not hold."""
    head = o.text.split()[-1:]
    rows = {(m[1].lower(), m[2]) for r in o.rows for m in [LEVEL.search(r) or LEVEL.search(" ".join([*head, r]))] if m}
    kinds = {k for k, _ in rows if sum(k == x for x, _ in rows) > 1}
    said = {(m[1].lower(), m[2]) for m in LEVEL.finditer(before)}
    return sorted(f"{k.upper()} {v}" for k, v in said - rows if k in kinds)


COUNTS = {2: ("dalawa",), 3: ("tatlo",), 4: ("apat",), 5: ("lima",)}
SCHOOL = re.compile(r"\b(?:elementary|high school|kindergarten|pre-?school|day ?care|college|tech-?voc\w*|senior high|junior high|klase|eskwela\w*|paaralan|estudyante|grade \d+)\b", re.I)
BARE = {"home", "desk", "rooftop", "classroom", "bedroom"}         # rooms that say nothing by themselves
NOT_SCHOOL = {"market", "bank", "hospital", "court", "courthouse", "workplace", "senate", "house_of_representatives", "palace", "capitol", "chamber"}
GRADE = re.compile(r"\b(?:grade\s+(\d+)|(high school|senior high|junior high))\b", re.I)


def child_size(script: Script) -> int:
    """0 for a small child, 1 for a teenager: the one the narrator asks about (Grade 7 and up), the same in the whole Short."""
    for sc in script.scenes:
        for q in re.findall(r"[^.?!]*\?", re.sub(r"\bNo\.", "No", sc.text)):
            if m := GRADE.search(q):
                return int(bool(m[2]) or int(m[1]) >= 7)
    return 0


def shape_problems(d: CityDesign, script: Script, extra: dict[str, dict], left: int = NEW, failed: dict[str, str] | None = None) -> list[str]:
    """The shot rules, with nothing about facts or times."""
    out: list[str] = []
    book = library.catalogue(extra)
    new = {n.name: n for n in d.new}
    if len(d.new) > left:
        out.append(f"{len(d.new)} new items are asked for, and {f'only {left} more' if left < NEW else f'at most {NEW}'} can be built for this video: keep the ones the story cannot do without")
    for n in d.new:
        if n.name in (failed or {}):
            out.append(f"new item {n.name!r} was tried for this video and could not be built: use {failed[n.name]!r} or another library item")
        if not library.NAME.fullmatch(n.name) or n.name in book["places"] or n.name in book["objects"]:
            out.append(f"new item {n.name!r}: its name must be 3 to 25 small letters or underscores and not one the library has")
        if n.type not in ("object", "place") or n.stand_in not in book["places" if n.type == "place" else "objects"]:
            out.append(f"new item {n.name!r}: `type` is object or place, and `stand_in` names a library item of that type")
        if n.levels and (n.type != "object" or not 2 <= n.levels <= 5):
            out.append(f"new item {n.name!r}: `levels` is 2 to 5 for an object that stands at a level, else 0")
        if not any(n.name in (s.place, *(o.kind for o in s.things)) for s in d.shots):
            out.append(f"new item {n.name!r} is not used by any shot")
    ids = [sc.id for sc in script.scenes]
    with_family = [any(o.kind == "family" for o in s.things) for s in d.shots]
    if len(ids) > 3 and any(with_family[:3 if opens(d) else 1]) and not any(f for k, (f, s) in enumerate(zip(with_family, d.shots)) if (k > 2 or not opens(d)) and s.script_scene not in (ids[0], ids[-1])):
        out.append("the family opens the story and is then forgotten: bring them back in a middle scene, where the rule touches them (`walk`, `turn_back`, `ask`, `sleep`)")
    out += opening_problems(d, extra)
    start = len(OPENING) if opens(d) else 1
    first, lastly = [o for s in d.shots[:start] for o in s.things if o.kind == "family"], [o for o in d.shots[-1].things if o.kind == "family"]
    told_levels: dict[str, set] = {}
    spoken = " ".join(sc.text for sc in script.scenes)
    # A section cited under a numbered rule or article is not a warning level.
    spoken = re.sub(r"\b(?:Rule\s+\d+|Article\s+(?:[IVXLCDM]+|\d+)),?\s+Section\s+\d+\b",
                    " ", spoken, flags=re.I)
    for m in LEVEL.finditer(spoken):
        told_levels.setdefault(m[1].lower(), set()).add(m[2])
    if (most := max((len(v) for v in told_levels.values()), default=0)) >= 3 and not any(o.kind == "board" and len(o.rows) >= 3 for s in d.shots for o in s.things):
        out.append(f"the narrator tells a ladder of {most} levels, and no shot shows it whole: at the last level use a `board` with a row for every level, the one picture a viewer can save")
    if first and len(ids) > 3 and not lastly:
        out.append("the family opened the story, so the last picture shows the same `family`, relieved (`relief`, or `rest` in the `bedroom`): a new item would show a stranger")
    if first and lastly and lastly[0].action not in ("relief", "rest"):
        out.append("the family opened the story worried: the last picture shows them relieved, with the action `relief`, or `rest` in the `bedroom`")
    if [i for n, i in enumerate(s.script_scene for s in d.shots) if n == 0 or i != d.shots[n - 1].script_scene] != ids:
        return out + [f"the shots must cover every script scene in order ({ids}), each scene's shots together"]
    used: dict[str, int] = {}
    before: dict[tuple, int] = {}                             # one picture is shown once; only the last shot may go back to the first
    for n, s in enumerate(d.shots):
        for o in s.things:
            seen = (s.place, o.kind, o.action, o.text, o.lines, o.stamp, o.end)
            if o.kind not in PEOPLE and seen in before and not (n == len(d.shots) - 1 and before[seen] == 0):
                out.append(f"shot {n + 1} shows the same picture as shot {before[seen] + 1} ({o.kind}, {o.action}, {s.place}): show what is new in this line")
            same = ("", o.kind, o.action, o.text)            # the same sign over another street is the same picture to a viewer (2026-12-29)
            if (o.kind in ("signpost", "gauge", "turn_sign") or (extra.get(o.kind) or {}).get("levels")) and o.text and seen not in before and same in before:
                out.append(f"shot {n + 1} shows the {o.kind} {o.text!r} again, as shot {before[same] + 1} did, before another background: show the people of this line, or another thing")
            before.setdefault(same, n)
            before.setdefault(seen, n)
            if o.kind == "family" and (s.place, "family", o.action) in before and n != len(d.shots) - 1:
                out.append(f"shot {n + 1} shows the family doing the same thing in the same place as shot {before[(s.place, 'family', o.action)] + 1} ({o.action}, {s.place}): another place, another action, or the thing this line is about")
            before.setdefault((s.place, o.kind, o.action), n)
            if o.kind == "family" and o.action in ("sleep", "rest") and s.place in ("home", *library.OUTSIDE):
                out.append(f"shot {n + 1}: a bed does not stand in {s.place!r}: use the place `bedroom`")
        at = f"shot {n + 1}"
        used[s.place] = used.get(s.place, 0) + 1
        if s.place not in book["places"] and not (s.place in new and new[s.place].type == "place"):
            out.append(f"{at}: {s.place!r} is not a place in the library")
        if s.elsewhere and s.place not in library.ELSEWHERE and not (s.place in new or s.place in extra):
            out.append(f"{at}: `elsewhere` is for a place another town has too: {sorted(library.ELSEWHERE)}")
        if s.camera not in library.CAMERAS:
            out.append(f"{at}: {s.camera!r} is not a camera move")
        if s.move and (len(s.move) != 6 or any(not a <= v <= b for v, (a, b) in zip(s.move, MOVE))):
            out.append(f"{at}: `move` is six numbers inside {MOVE}")
        if s.camera in FAST and n >= len(OPENING):
            out.append(f"{at}: the camera {s.camera!r} is for the first three shots only")
        if n and s.place == d.shots[n - 1].place and s.elsewhere == d.shots[n - 1].elsewhere and s.camera == d.shots[n - 1].camera:
            out.append(f"{at} has the same place and camera as the shot before it: change one")
        if (own := [o.kind for o in s.things if o.kind not in PEOPLE and has_person(o.kind, extra)]) and any(o.kind in ("person", "family") for o in s.things):
            out.append(f"{at}: {own[0]!r} already has its person in it, and the same one stands beside it a second time: take the `person` or `family` out")
        if not s.cue and n and d.shots[n - 1].script_scene == s.script_scene:
            out.append(f"{at} needs a `cue`: only the first shot of a script scene starts with the scene")
        if len(s.things) > THINGS or sum(bool(o.label) for o in s.things) > 2:
            out.append(f"{at}: at most {THINGS} objects, and at most 2 of them labelled")
        if (s.place == "map") != bool(s.map_places) or len(s.map_places) > 3 or (s.place == "map" and s.things):
            out.append(f"{at}: a map shot, and only a map shot, names 1 to 3 `map_places`, and it holds no objects")
        told = " ".join(sc.text for sc in script.scenes).lower()
        for p in s.map_places:                                # one marked city under a rule for the whole country says: only there (2026-12-29)
            if p.lower() not in told and re.sub(r" (city|province)$", "", p.lower()) not in told:
                out.append(f"{at}: the map marks {p}, and the narrator never names it: a viewer elsewhere thinks the rule is not for them. Show the thing the line is about instead")
        if s.lit and (s.place != "chamber" or not 0 < s.lit <= 24):
            out.append(f"{at}: `lit` is for the chamber only, 1 to 24")
        if any(o.kind in ("turn_sign",) and not o.text for o in s.things):
            out.append(f"{at}: a `turn_sign` needs the `text` that is turned to the viewer")
        for o in s.things:
            if o.kind == "two_towns" and (len(both := [x.strip() for x in o.text.split("/")]) != 2 or not all(0 < len(x) <= 20 for x in both) or both[0] == both[1]):
                out.append(f"{at}: `two_towns` needs `text` with two different signs of at most 20 characters each, and a slash between them")
        if (s.place in library.INDOORS or (extra.get(s.place) or {}).get("indoors") or s.place in new and new[s.place].indoors) and (wet := [o.kind for o in s.things if o.kind in library.WEATHER]):
            out.append(f"{at}: {wet[0]!r} stands in the rain, never inside a room ({s.place}): use `school`, `street`, `city_hall` or `rooftop`")
        if s.camera == "wide" and s.things:
            out.append(f"{at}: `wide` shows the place alone. Use another camera, or take the objects out")
        if not s.things and s.camera != "wide" and s.place not in ("map", "chamber"):
            out.append(f"{at} shows a place with no object: use the camera `wide`, or land an object")
        if (s.card_big or s.card_small) and any(o.kind == "levels" for o in s.things):
            out.append(f"{at}: `levels` already shows the number: leave the card out, since its words name another thing than the one being said")
        for name, text in (("card_big", s.card_big), ("card_small", s.card_small)):
            if len(text) > MOST[name]:
                out.append(f"{at} {name} is {len(text)} characters, and at most {MOST[name]} fit")
        for i, o in enumerate(s.things):
            it = f"{at} object {i + 1} ({o.kind})"
            own = book["objects"].get(o.kind)
            if own is None and not (o.kind in new and new[o.kind].type == "object"):
                out.append(f"{it} is not an object in the library")
            if o.action not in library.ACTIONS and o.action not in (own["own_actions"] if own else ["count"]):
                out.append(f"{it} cannot do {o.action!r}")
            if (o.action == "stamp") != bool(o.stamp):
                out.append(f"{it}: `stamp` holds the word for the action `stamp`, and is empty otherwise")
            made = o.kind in new and new[o.kind].has_text or (extra.get(o.kind) or {}).get("has_text")
            if o.text and o.kind not in library.WITH_TEXT and not made:
                out.append(f"{it} has no room for `text`: use `label`")
            if o.lines and (o.kind != "document" or (o.mark and o.mark not in o.lines)):
                out.append(f"{it}: `lines` are for a document only, and `mark` is a part of them, letter for letter")
            if (o.kind == "board") != bool(o.rows) or len(o.rows) > 4 or len(o.rows) == 1:
                out.append(f"{it}: a board, and only a board, has 2 to 4 `rows`")
            if o.kind == "board" and (not o.text or len(s.things) > 1 or any(not r.strip() or r.count(":") > 1 for r in o.rows)):
                out.append(f"{it}: a board stands alone in its shot, has `text` as its heading, and at most one colon in a row")
            if o.wrapped_statement and (o.kind != "board" or len(o.rows) != 2 or o.row_cues or
                                        any(":" in row for row in o.rows)):
                out.append(f"{it}: one wrapped statement needs two plain lines shown together")
            if o.row_cues and len(o.row_cues) != len(o.rows):
                out.append(f"{it}: `row_cues` is empty, or has one cue for every row")
            levels = new[o.kind].levels if o.kind in new else (extra.get(o.kind) or {}).get("levels", 0)
            if levels and (o.action != "count" or not 1 <= o.end <= levels):
                out.append(f"{it} stands at a level: use the action `count`, with `end` the level that is said then, 1 to {levels}")
            if o.kind == "levels" and not 2 <= o.end <= 5:
                out.append(f"{it}: `end` is how many levels there are, 2 to 5")
            if any(re.fullmatch(r"(THE )?(HEAVY )?RAINFALL WARNING", x.strip()) for x in (o.text, o.label)):
                out.append(f"{it}: a rainfall warning is named with its colour (RED RAINFALL WARNING): not every warning counts. When two colours count, name both (ORANGE OR RED RAINFALL)")
            if o.kind in READ and not (o.text or o.words_taken_off):
                out.append(f"{it} is blank, and a viewer reads it: give it `text` ({'the message, or NO ANNOUNCEMENT YET when the narrator says there is none' if o.kind == 'phone' else 'its heading'})")
            if o.kind == "storm" and len(s.things) > 1:
                out.append(f"{it}: the storm is the danger of the story and stands alone, filling the picture. Give the other thing its own shot")
            if o.kind == "gauge" and re.search(r"\b(?:SUSPEN|AUTOMATIC|APPROV|ALLOW|REQUIRE)", o.text):
                out.append(f"{it}: a gauge measures something real (rain, wind, a score). {o.text!r} is a result, which nobody can read off a tube: show what is measured, or the people it happens to")
            if re.search(r"\bNOT\b|\bNO\b(?!\.)", o.label) and re.search(r"\d", o.label) and ":" not in o.label:
                out.append(f"{it}: the label {o.label!r} runs its case and its answer together: write WHO AT WHAT, a colon, then the answer (GRADE 9 AT NO. 1: NOT YET)")
            if o.kind == "gauge" and len(s.things) > 1:
                out.append(f"{it}: a gauge has its own sign beside it, so it stands alone: with people there too, everything is small. Give the people their own shot")
            if o.kind == "clock" and o.text and not re.fullmatch(r"(?:1[0-2]|[1-9]):[0-5]\d", o.text):
                out.append(f"{it}: the `text` of a clock is only the hour, as H:MM (4:30), or empty")
            if o.kind == "lgu" and o.text and not re.search(r"\d", o.text):
                out.append(f"{it}: the hall carries its name already. Its `text` is only the hour until which it may decide (UNTIL 4:30 AM), else empty")
            if o.kind == "lgu" and s.place == "city_hall":
                out.append(f"{it}: the small hall is lost before the large one: stand it on the `rooftop` or in the `street`")
            if o.kind == "pupils" and not 1 <= o.end <= 3:
                out.append(f"{it}: `end` is 1 to 3 pupils")
            if any(re.search(r"\bPLUS\b.*\bAND BELOW\b", x) for x in (o.text, o.label, *o.rows)):
                out.append(f"{it}: a sign says what is added (PLUS HIGH SCHOOL) or how far it goes (HIGH SCHOOL AND BELOW), never both")
            if o.kind == "document" and not o.text:
                out.append(f"{it} needs `text` as its heading")
            if o.look not in LOOK or not 0 <= o.start <= o.end <= 9999 or o.colour not in ("red", "green", "amber"):
                out.append(f"{it}: `look` is one of {sorted(LOOK)}, `colour` red, green or amber, and `start` to `end` counts up")
            for name, text in (("text", o.text), ("label", o.label), ("stamp", o.stamp), ("line", o.lines), *(("row", r) for r in o.rows)):
                if name == "label" and "\n" in text:
                    breaks = text.split("\n")
                    if len(s.things) == 1 and len(breaks) == 2 and all(x.strip() and len(x) <= MOST[name] for x in breaks):
                        continue
                    out.append(f"{it}: a two-line label must fit each line and stand alone")
                if len(text) > MOST[name] and (o.kind, name) != ("two_towns", "text"):      # two signs, each measured above
                    out.append(f"{it} {name} is {len(text)} characters, and at most {MOST[name]} fit")
    felt = [(n + 1, o.action) for n, s in enumerate(d.shots) for o in s.things if has_person(o.kind, extra) and o.kind != "pupils"]
    if len(felt) > 4:                                        # the weakest part of two Shorts running: one sad face, arms hanging (2026-12-29)
        if len({a for _, a in felt} - set(library.ACTIONS)) < 4:
            out.append(f"the person does nearly the same thing in every picture ({', '.join(f'shot {n}: {a}' for n, a in felt)}): at least four different things are felt or done in one Short, each fitting its line (`look_down`, `worry`, `stunned` at the biggest number, `slump`, `relief`, `walk`, `go_in`)")
        if still := [n for n, a in felt if a in ("land", "count")][2:]:
            out.append(f"shots {', '.join(map(str, still))}: the person only stands there (`land`): give each a feeling or an act of its own; at most two such pictures are allowed")
    run = 0
    for n, s in enumerate(d.shots):
        run = 0 if s.place in ("office", "chamber") or any(has_person(o.kind, extra) or o.kind == "turn_sign" for o in s.things) else run + 1
        if run == ALONE + 1:
            out.append(f"shots {n + 1 - ALONE} to {n + 1} show nobody, and at most {ALONE} in a row may: put the people of the line in one of them, doing something (`pupils`, `family`, `person`)")
    most = max(2, math.ceil(len(d.shots) / 3))
    out += [f"{p!r} is the place of {k} of {len(d.shots)} shots, and at most {most} may share one" for p, k in used.items() if k > most]
    if (k := sum(s.camera == "push" and not s.move for s in d.shots)) > len(d.shots) / 2:
        out.append(f"{k} of {len(d.shots)} shots push in, and at most half may: change some to orbit, low, crane, slide or close")
    if (k := sum(o.kind == "gauge" and o.action == "stop_below" for s in d.shots for o in s.things)) > 1:
        out.append(f"{k} shots show a gauge that stays under its line, and one is enough: show the others with the people of the line (`family`, `person`) or the sky they look at")
    if (k := sum(o.kind == "phone" for s in d.shots for o in s.things)) > 2:
        out.append(f"{k} shots show a phone, and at most 2 may: show the others with the thing itself (the signal mast, the sky, the people)")
    if (k := sum(o.kind == "clock" for s in d.shots for o in s.things)) > 1:
        out.append(f"{k} shots show a clock, and one is enough: show the others with the people who watch for that hour (`person`, `family`)")
    if (k := sum(bool(s.card_big) for s in d.shots)) > CARDS:
        out.append(f"{k} shots have a number card, and at most {CARDS} may: show the others with objects")
    return out


def fact_problems(d: CityDesign, script: Script, dossier: str, hook_text: str, days: bool = True) -> list[str]:
    dark, names = shadow(d)
    out = [_named(p, names) for p in sd.fact_problems(dark, script, f"{dossier}\n\n{limits_said(script)}", hook_text, (), days)]
    lines = sd.source_lines(script, dossier)
    for n, shot in enumerate(d.shots, 1):
        if not shot.source_label:
            continue
        title = shot.source_label
        if (len(title) > 60 or re.fullmatch(DATE, title.strip()) or not sd.COPIED_TEXT.fullmatch(title)
                or not lines.get(shot.source) or sd._copied(title, [lines[shot.source]], guard=False)):
            out.append(f"shot {n}: section label must come from its own source {shot.source} and fit 60 characters")
    known = {lab.source for lab in d.labels}
    out += [f"shot {n + 1}: its source {s.source!r} has no label" for n, s in enumerate(d.shots) if s.source not in known]
    out += [f"label for {lab.source} is only a date ({lab.label!r}): name the paper, or who published it" for lab in d.labels if re.fullmatch(DATE, lab.label.strip())]
    out += [f"label for {lab.source} is {len(lab.label)} characters, and at most 60 fit" for lab in d.labels if len(lab.label) > 60]
    return out


# ---------------------------------------------------------------- times and words
ABSENT = {"wala", "walang", "walay", "no", "without"}          # the thing named next is not there
SMALL = set("a an and any at all for from in is of on or the to up below above higher lower down only too also ang ay mga na ng ni o pa pag kapag kung sa si may lang pati din rin".split())    # name no level
SPELLED = re.compile(r"\b[A-Z](?:-[A-Z])+\b")                  # L-G-U, as the narrator is told to say it


def absent_at(o: Thing, words: list[dict], t0: float, t1: float) -> float | None:
    """When the narrator says that this very thing is not there ("walang signal", over a board that says SIGNAL)."""
    names = {w for w in map(sd._word, f"{o.text} {o.label} {o.kind.replace('_', ' ')}".split()) if len(w) > 2}
    on = [w for w in words if t0 - 0.05 <= w["t0"] < t1]
    return next((a["t0"] for a, *near in zip(on, on[1:], [*on[2:], {"w": ""}])
                 if sd._word(a["w"]) in ABSENT and not (sd._word(a["w"]) == "no" and re.match(r"\W*\d", str(near[0]["w"]))) and any(sd._word(b["w"]) in names for b in near)), None)


def row_times(o: Thing, words: list[dict], t0: float, t1: float) -> list[float | None]:
    """When each row of a board is said while the board is on: at its own cue, else at the first word only that row has. A row
    that lights before its line tells a viewer without sound that the level above applies already (2026-12-27)."""
    if o.row_cues:
        inside = [sd.find(c, words, t0 - 0.05, t1) if c else None for c in o.row_cues]
        return [t0 if x is None and c and sd.find(c, words, 0, t0) is not None else x for x, c in zip(inside, o.row_cues)]
    has = [{w for w in map(sd._word, r.replace(":", " ").replace(",", " ").split()) if w} for r in o.rows]
    head = {sd._word(w) for w in o.text.split()} | SMALL
    own = [h - head - set().union(*(x for x in has if x is not h)) for h in has]
    out, after = [], t0 - 0.05
    heard = {sd._word(w["w"]) for w in words if w["t0"] < t0 - 0.05}

    def taught(mine: set[str]) -> bool:                      # a number alone is not enough: the level's own words were said in an earlier shot
        digits = {w for w in mine if w.isdigit()}
        return digits <= heard and bool((mine - digits) & heard)

    def said(mine: set[str]) -> float | None:
        return next((w["t0"] for w in words if after < w["t0"] < t1 and sd._word(w["w"]) in mine), None)

    for mine in own:                                         # in the order of the rows, and a level's number is surer than any other of its words
        at = said({w for w in mine if w.isdigit()})
        at = said(mine) if at is None else at
        out.append(t0 if at is None and taught(mine) else at)
        after = after if at is None else at
    return out


CONDITIONS = {"kapag", "pag", "kung", "maliban", "hangga't", "hanggat", "basta", "kahit", "if", "when", "unless"}      # what follows holds only then
LEANS = {"pa", "na", "ba", "mo", "ko", "ka", "din", "rin", "lang", "nga", "po", "muna", "siya", "niya"}      # lean on the word before them
CAPTION = 21                                                  # characters on one line of a caption


def two_lines(part: list[dict], room: int = CAPTION) -> list[list[dict]] | None:
    """These words on one or two caption lines, or None when they do not fit."""
    size = lambda ws: len(" ".join(x["w"] for x in ws))
    if size(part) <= CAPTION:
        return [part]
    cuts = [k for k in range(1, len(part)) if size(part[:k]) <= room and size(part[k:]) <= room]
    if not cuts:
        return None
    # even lines, a number stays with its word ("Grade 3"), a small word goes with what follows it, and `pa` or `mo` with what came before
    k = min(cuts, key=lambda k: abs(size(part[:k]) - size(part[k:])) + 30 * part[k]["w"][0].isdigit() + 4 * (sd._word(part[k - 1]["w"]) in SMALL)
            + 6 * (sd._word(part[k]["w"]) in LEANS) - 8 * (part[k - 1]["w"][-1] in ",;:"))
    return [part[:k], part[k:]]


def parted(part: list[dict], i: int) -> bool:
    """True when a cut before word i takes a "not" away from what it denies: "suspendido ang Grade 3" alone says the opposite (2026-12-28)."""
    for w in reversed(part[max(0, i - 4):i]):
        if w["w"][-1] in ",;:":
            return False
        if sd._word(w["w"]) in sd.NEGATORS:
            return True
    return False


def condition_cut(part: list[dict], i: int) -> float:
    """What a cut before word i costs when it takes an "if" from its clause, or the clause from what follows: "suspendido na" without its
    "kapag sakop kayo" is a flat claim to a viewer without sound (2026-12-28)."""
    for back, w in enumerate(reversed(part[max(0, i - 8):i])):
        if w["w"][-1] in ",;:" and back:
            return 0.0
        if sd._word(w["w"]) in CONDITIONS:
            return 1.2 if part[i - 1]["w"][-1] in ",;:" else 4.0
    return 0.0


def phrases(part: list[dict]) -> list[list[list[dict]]]:
    """One sentence as the fewest captions that fit, cut where it breathes: no word is left alone on the screen (2026-12-27: "klase.", "mo.")."""
    best: list[tuple[float, list]] = [(0.0, [])]
    room = CAPTION + 4 * any(sd._word(w["w"]) in sd.NEGATORS | CONDITIONS for w in part)      # the page sets a long line a little smaller
    for j in range(1, len(part) + 1):
        options = []
        for i in range(j - 1, -1, -1):
            if (lines := two_lines(part[i:j], room)) is None:
                break
            end = part[j - 1]["w"]
            cost = 1 + 5 * (j - i == 1 and len(part) > 1) + 3 * (i > 0 and part[i]["w"][0].isdigit()) + 4 * parted(part, i) + condition_cut(part, i) + 2 * (i > 0 and sd._word(part[i]["w"]) in LEANS) + 0.6 * (1 - len(" ".join(w["w"] for w in part[i:j])) / (2 * CAPTION + 1)) ** 2
            cost += 0 if j == len(part) else -0.35 if end[-1] in ",;:" else 0.35 * (sd._word(end) in SMALL)
            options.append((best[i][0] + cost, [*best[i][1], lines]))
        best.append(min(options, key=lambda x: x[0]))
    return best[-1][1]


def captions(words: list[dict], keys: list[str], total: float) -> list[dict]:
    """The narrator's words in phrases of at most two short lines. Every word has its own time and keeps its place."""
    want = {sd._word(k) for k in keys if sd._word(k)}
    parts: list[list[dict]] = [[]]                            # a phrase never runs over the end of a sentence
    for w in words:
        text = "".join(ch for ch in sd.TAGLISH.sub("yung", str(w["w"])) if ch.isprintable()).strip()
        text = SPELLED.sub(lambda m: m.group().replace("-", ""), text)
        if text:
            parts[-1].append({"w": text, "t": round(float(w["t0"]), 3), "key": sd._word(text) in want})
            if text[-1] in ".?!" and not re.fullmatch(r"(?:No|Art|Sec|Secs)\.", text):
                parts.append([])
    groups = [g for part in parts for g in phrases(part)]
    out = []
    for n, g in enumerate(groups):
        lit = 0
        for w in (w for ln in g for w in ln):                # at most two highlighted words in one phrase
            lit += w["key"]
            w["key"] = w["key"] and lit <= 2
        on = 0.0 if n == 0 else g[0][0]["t"]
        out.append({"on": on, "off": groups[n + 1][0][0]["t"] if n + 1 < len(groups) else total, "lines": g})
    if out:                                                  # the first word is up on the very first frame
        out[0]["lines"][0][0]["t"] = 0.0
    return out


NAMED = [(re.compile(r"\bgate\b", re.I), ("gate",), ""),
         (re.compile(r"\b(?:mayor|governor|alkalde|gobernador)\b", re.I), ("lgu",), r"\b(?:MAYOR|GOVERNOR)\b|\bbarong\b")]      # his clothes show him when a check has taken his label


_review_clock = ContextVar("city_review_clock", default=None)


def _cut_times(d, script, words, starts, total):
    begin = dict(zip([sc.id for sc in script.scenes], starts))
    ends = dict(zip([sc.id for sc in script.scenes], [*starts[1:], total]))
    problems, cuts = [], []
    for n, s in enumerate(d.shots):
        lo, hi = begin[s.script_scene], ends[s.script_scene]
        at = sd.find(s.cue, words, lo - 0.05, hi) if s.cue else lo
        if at is None:
            problems.append(f"shot {n + 1}: the narrator does not say {s.cue!r} in script scene {s.script_scene}")
            at = lo
        cuts.append(0.0 if n == 0 else round((max(0.0, at - 0.1)) * page.FPS) / page.FPS)
    cuts.append(round(total * page.FPS) / page.FPS)
    return cuts, problems


def frame_counts(cuts):
    """Count the frames actually rendered, including at fractional-second boundaries."""
    frames = [round(t * page.FPS) for t in cuts]
    return [b - a for a, b in zip(frames, frames[1:])]


def reviewer_brief(brief: str, user: str) -> str:
    """Keep the evidence, separate revision history from the candidate under review."""
    try:
        task = json.loads(user)
    except ValueError:
        return brief
    if not isinstance(task, dict):
        return brief
    task.pop("your_last_plan", None)
    task.pop("problems_with_your_last_plan", None)
    task["review_scope"] = ("Only the answer is a candidate. Quote shot labels only from that answer. "
                            "Use the dossier to check meaning. Never treat a reference, an example, "
                            "or a prior correction as current on-screen text.")
    return brief.replace(user, json.dumps(task, ensure_ascii=False), 1)


def review_clock(candidate, check):
    """Give the independent reviewer the renderer clock for this exact candidate only."""
    args = _review_clock.get()
    if args is None or not isinstance(candidate, CityDesign):
        return check
    try:
        cuts, errors = _cut_times(candidate, *args)
    except KeyError:
        return check  # shape validation reports bad scene IDs
    clock = {"fps": page.FPS, "minimum_frames_inclusive": round(SHORT * page.FPS),
             "shot_frames_in_order": frame_counts(cuts), "cue_errors": errors}
    head, sep, payload = check.partition("\n")
    return (head + " Use these measured frame counts as authoritative for duration. "
            "Never infer timing from cue text, overlapping words or estimates. Equality passes. "
            "Check staging, accuracy, meaning, readability and all other rules independently. "
            "Report only shots that need changes. " + json.dumps(clock) + sep + payload)


def make_plan(d: CityDesign, script: Script, words: list[dict], starts: list[float], total: float, item_id: str, hook_text: str,
              extra: dict[str, dict]) -> tuple[dict, list[str]]:
    """(plan, problems): the shot list with every time set from the narrator's words."""
    labels = {lab.source: lab.label for lab in d.labels}
    cuts, problems = _cut_times(d, script, words, starts, total)
    names = list(dict.fromkeys(p for s in d.shots for p in s.map_places))
    shots = []
    durations = frame_counts(cuts)
    for n, s in enumerate(d.shots):
        t0, t1 = cuts[n], cuts[n + 1]
        at, last = f"shot {n + 1}", t1 - 0.35
        if durations[n] < round(SHORT * page.FPS):
            problems.append(f"{at} lasts {t1 - t0:.2f} s, and needs {SHORT} s: join it to another shot or move its cue")
        most = LONG_BOARD if any(o.kind == "board" for o in s.things) else LONG
        if n < len(OPENING) and opens(d) and durations[n] > round(OPEN_FOR * page.FPS):
            problems.append(f"{at} opens the video and lasts {t1 - t0:.1f} s, and at most {OPEN_FOR} s may pass there: cut at an earlier `cue`, also inside a line")
        if durations[n] > round(most * page.FPS):
            problems.append(f"{at} lasts {t1 - t0:.1f} s, and at most {most} s may pass before a cut: split it at another cue")

        def when(cue: str, what: str, usual: float) -> float:
            found = sd.find(cue, words, t0 - 0.05, t1 + 0.12) if cue else None
            if cue and found is None:
                problems.append(f"{at} {what}: the narrator does not say {cue!r} while this shot is on")
            return round(max(t0, min(usual if found is None else found - 0.05, last)), 3)

        spoken = " ".join(str(w["w"]) for w in words if t0 - 0.05 <= w["t0"] < t1)
        if s.place in NOT_SCHOOL and (m := SCHOOL.search(re.sub(r"[,.:;?!]", "", spoken))):
            problems.append(f"{at}: the line is about {m.group()!r} and the picture stands in {s.place!r}: choose a place those people belong to (`classroom`, `school`, `bedroom`, `home`)")
        if len(s.things) == 1 and s.things[0].kind == "document" and not (s.things[0].lines or s.things[0].words_taken_off) and s.things[0].action != "stamp" and durations[n] > round(PAPER * page.FPS):
            problems.append(f"{at} holds a paper with only a heading for {t1 - t0:.1f} s, and viewers leave there: at most {PAPER} s, then cut at a `cue` to what the rule does (a gate that closes by itself, a signal that goes up)")
        if not s.things and not s.card_big and s.place in BARE and not any(re.sub(r"\W", "", str(w["w"])).lower() in ABSENT for w in words if t0 - 0.05 <= w["t0"] < t1):
            problems.append(f"{at} is an empty {s.place}, which shows nothing of its line: put the people or the thing the line is about in it, or join it with the shot before or after")
        for word, kinds, sign in NAMED:                     # a thing the narrator names is in the picture (2026-12-29: "sarado yung gate" over a living room)
            if (m := word.search(spoken)) and not any(o.kind in kinds or sign and re.search(sign, f"{o.label} {o.text}" + (" barong" if o.look == "barong" and o.kind in ("person", "turn_sign") else "")) for o in s.things):
                problems.append(f"{at}: the narrator says {m.group()!r}, and it is not in the picture: show it here ({', '.join(kinds)}), or cut to it at that word")
        hooked = {sd._word(w) for w in hook_text.split()} - {""}
        if 0 < n < len(OPENING):
            for i, o in enumerate(s.things):
                if o.text and {sd._word(w) for w in o.text.split()} - {""} <= hooked:
                    problems.append(f"{at} object {i + 1} ({o.kind}) text ({o.text!r}): it repeats the hook that has just been on the screen. Show the next thing of the story instead")
        things = []
        for i, o in enumerate(s.things):
            if o.kind == "lgu" and not any(re.match(r"(l-?g-?u|report|ulat|munisipyo|mayor|alkalde|pamahalaang|lokal)", str(w["w"]).lower()) for w in words if t0 - 0.05 <= w["t0"] < t1):
                problems.append(f"{at} object {i + 1} (lgu) shows the local government and its report, and the narrator names neither while it is on")
            if o.kind == "levels" and not any(re.sub(r"\W", "", str(w["w"])).lower().startswith((*COUNTS.get(o.end, ()), str(o.end))) for w in words if t0 - 0.05 <= w["t0"] < t1):
                problems.append(f"{at} object {i + 1} (levels) shows {o.end} levels, and the narrator does not say that number while it is on")
            if o.kind == "gauge" and o.action == "land" and WARNING.search(o.text):
                o = o.model_copy(update={"action": "pass_line"})             # a warning that is named has been reached: never an empty tube
            lands = when(o.cue, f"object {i + 1}", t0 + 0.28 * i)
            if i == 0 and lands > t0 + 0.5:
                lands = t0                                   # a shot never opens on an empty place
            acts = max(when(o.action_cue, f"object {i + 1} action", lands + 0.55), min(lands + 0.3, last))
            on = [w for w in words if t0 - 0.05 <= w["t0"] < t1]
            for sign in (o.text, o.label, o.stamp, *o.rows):
                if sign and (lost := limits_missing(sign, on)):
                    problems.append(f"{at} object {i + 1} ({o.kind}): the sign {sign!r} leaves out the limit the narrator says ({', '.join(lost)}): write it whole, with "
                                    + " and ".join("/".join(sorted(LIMITS[k])).upper() for k in lost))
            if o.kind == "board" and (lost := levels_left_out(o, " ".join(str(w["w"]) for w in words if w["t0"] < t1))):
                problems.append(f"{at} object {i + 1} (board) leaves out {', '.join(lost)}, which the narrator has named: a ladder is shown whole. A row said in an earlier shot is lit from the start")
            if o.action != "stop_below" and not re.match(r"(?:NO|NOT|WALANG?)\s", o.text, re.I) and (gone := absent_at(o, words, t0, t1)) is not None:
                if o.action != "cross" and o.kind not in PEOPLE:         # any thing can be crossed out, and a planner asked eight times never did it (2026-12-29)
                    o = o.model_copy(update={"action": "cross"})
                if o.action != "cross":
                    problems.append(f"{at} object {i + 1} ({o.kind}): the narrator says it is not there, and the picture shows it. Leave it out and "
                                    "show the place without it, or give it the action `cross`")
                acts = min(acts, max(lands, round(gone - 0.05, 3)))      # crossed as the word is said, never first shown as if it were there
            if o.kind == "gate" and o.action == "close" and not o.action_cue:
                acts = lands                                 # a closed gate is never first seen open (2026-12-29)
            if o.action == "cross" and (o.text or o.label):
                acts = min(acts, round(lands + CROSS_WITHIN, 3))         # false words never stand alone long enough to be believed
            lit = row_times(o, words, t0, t1) if o.kind == "board" else []
            if o.wrapped_statement:
                lit = [lands] * len(o.rows)
            elif lit and re.search(r"\b(?:i-?)?(?:screenshot|save)\b|\blistahan\b", spoken, re.I):
                lit = [round(lands + .15 * (j + 1), 3) for j in range(len(lit))]      # a list handed over to be saved is whole at once: nothing on it is being told
            for j, x in enumerate(lit):
                if x is None:
                    problems.append(f"{at} object {i + 1} (board) row {j + 1} ({o.rows[j]!r}): nothing of it is said while this shot is on, and a row lights only "
                                    "when it is said, after the row above it. Keep the board on until then, drop the row, or give `row_cues` with the narrator's own words for every row")
                elif round(t1 * page.FPS) - math.ceil(x * page.FPS - 1e-8) < round(ROW_FOR * page.FPS):
                    problems.append(f"{at} object {i + 1} (board) row {j + 1} ({o.rows[j]!r}) lights {t1 - x:.1f} s before the cut: keep the board on until that line is finished")
            things.append(({"wrapped_statement": True} if o.wrapped_statement else {}) | {"kind": o.kind, "in_t": round(lands, 3), "act_t": round(acts, 3), "action": o.action, "label": o.label, "text": f"{o.start}:00" if o.kind == "clock" and not o.text and 1 < o.start <= 12 else o.text,
                           "lines": [o.lines] if o.lines else [], "mark": o.stamp if o.action == "stamp" else o.mark, "colour": o.colour,
                           "from": o.start, "to": o.end, "look": o.look,
                           "rows": [re.sub(r"^NO\.\s*(?=\d)", "", r) for r in o.rows] if o.text.upper().endswith("NO.") else o.rows} | ({"rows_t": [round(max(lands, (x or t0) - 0.05), 3) for x in lit]} if lit else {}))
        shot = {"place": s.place, "camera": s.camera, "t0": t0, "t1": t1, "objects": things, "source": s.source_label or labels.get(s.source, ""),
                "script_scene": s.script_scene}
        if s.move:
            shot["move"] = s.move
        if s.elsewhere:
            shot["elsewhere"] = True
        if s.lit:
            shot |= {"lit": s.lit, "lit_t": when(s.card_cue, "card", t0 + 0.3)}
        if s.card_big:
            shot["card"] = {"big": s.card_big, "small": s.card_small, "t": when(s.card_cue, "card", t0 + 0.25)}
        if s.map_places:
            shot |= {"pins": [names.index(p) for p in s.map_places],
                     "pins_t": [when(p if sd.find(p, words, t0, t1) is not None else "", "place", t0 + 0.3 + 0.4 * i) for i, p in enumerate(s.map_places)]}
        shots.append(shot)
    used = {s.place for s in d.shots} | {o.kind for s in d.shots for o in s.things}
    plan = {"id": re.sub(r"[^A-Za-z0-9_-]", "-", item_id)[:64], "duration": cuts[-1], "shots": shots, "captions": captions(words, d.keys, cuts[-1]), "child": child_size(script),
            "hook": hook_text.strip(), "hook_until": hook_until(shots), "map_names": names,
            "made": [{"name": n, "type": m["type"], "indoors": bool(m.get("indoors")), "code": m["code"], "levels": m.get("levels", 0)} for n, m in extra.items() if n in used]}
    return plan, problems


def hook_until(shots: list[dict]) -> float:
    """The hook leaves with a cut, after at least 1.8 s when it can: the first shot may be too short to read it."""
    ends = [s["t1"] for s in shots[:3] if s["t1"] <= HOOK_FOR + 0.4 and "card" not in s]
    return round(min(HOOK_FOR, shots[0]["t1"]) if not ends else next((t for t in ends if t >= 1.8), ends[-1]), 3)


WARNING = re.compile(r"\b(?:YELLOW|ORANGE|RED|WARNINGS?)\b", re.I)


def without_new(d: CityDesign, failed: dict[str, str]) -> CityDesign:
    """The same design with each item that could not be built replaced by its stand-in."""
    made = d.model_copy(deep=True)
    for s in made.shots:
        s.place = failed.get(s.place, s.place)
        for o in s.things:
            if o.kind in failed:
                o_was, o.kind = o.kind, failed[o.kind]
                if o.action not in library.ACTIONS and o.action not in library.OBJECTS.get(o.kind, ("", ()))[1]:
                    o.action = "land"
                if o.kind not in library.WITH_TEXT and len({w for w in o_was.split("_") if len(w) > 3} & set(re.findall(r"[a-z]+", f"{o.label} {o.text}".lower()))) > 1:
                    o.label = o.text = ""                        # a small house named ONE SQUARE METER is a false picture (2026-12-29)
                if o.text and o.kind not in library.WITH_TEXT:   # the stand-in has no plate: its words become its label
                    o.label, o.text = o.label or (o.text if len(o.text) <= MOST["label"] else ""), ""
        for o in s.things:
            if o.kind in failed.values() and o.kind in READ and not o.text:
                o.words_taken_off = True                         # no words were checked for it: the shot judge decides whether it may stand there
        once: list[Thing] = []                                   # two items with one stand-in: it stands there once
        for o in s.things:
            if o.kind not in failed.values() or not any((o.kind, o.action, o.text) == (x.kind, x.action, x.text) for x in once):
                once.append(o)
        s.things = once
    made.new = [n for n in made.new if n.name not in failed]
    return made


NO_CLASS = re.compile(r"\bsuspendido\b|\bwala(?:ng| nang| rin(?:g| siyang)?| na) pasok\b", re.I)


def none_up(o) -> bool:
    """A gauge whose named warning is not up: its sign reads NO and the name, written by the drawing itself."""
    return o.kind == "gauge" and o.action == "stop_below" and bool(re.search(r"\b(?:YELLOW|ORANGE|RED|SURGE|SIGNAL OR)\b", o.text))


def tidy(d: CityDesign, script: Script, dossier: str, extra: dict[str, dict]) -> CityDesign:
    """Small slips that need no new plan: a part of a source label that is not in that source's own line goes, and an
    object told to do what it cannot simply lands. Everything is checked afterwards as usual."""
    made, lines = d.model_copy(deep=True), sd.source_lines(script, dossier)
    for o in (o for s in made.shots for o in s.things):
        o.words_taken_off = False                            # set by code alone
    for lab in made.labels:
        bits = [b.strip() for b in re.split(r",(?!\s*(?:19|20)\d\d\b)", lab.label) if b.strip()]      # a date keeps its year
        kept = [b for b in bits if lab.source in lines and not sd._copied(b, [lines[lab.source]], guard=False)]
        if kept and len(kept) < len(bits):
            lab.label = ", ".join(kept)
        while len(lab.label) > ONE_LINE and len(kept) > 1:   # a law or an order keeps its name (2026-12-29: only "signed October 28, 2026" was left); a news item keeps who published it and when
            kept = kept[:-1] if PAPER_NAME.search(kept[0]) and len(kept[0]) <= 60 else kept[1:]
            lab.label = ", ".join(kept)
    book, new = library.catalogue(extra)["objects"], {n.name for n in made.new}
    for s in made.shots:                                    # a road sign beside people makes them tiny: its words hang over them instead
        who = [o for o in s.things if o.kind in PEOPLE]
        for o in [o for o in s.things if o.kind == "signpost" and who and not who[0].label and o.action == "land" and len(o.text) <= MOST["label"]]:
            who[0].label = o.text
            s.things.remove(o)
    for s in made.shots:
        if s.place == "city_hall" and any(o.kind == "lgu" for o in s.things):
            s.place = "rooftop"                            # the small hall is lost before the large one
        said = next((c.text for c in script.scenes if c.id == s.script_scene), "")
        for o in s.things:
            if o.kind == "lgu" and o.action == "decide" and not re.search(r"\b(?:report|ulat)\w*", next((c.text for c in script.scenes if c.id == s.script_scene), ""), re.I):
                o.action, o.action_cue = "land", ""           # the paper REPORT comes only when the narrator speaks of one
            if o.kind == "board" and len(o.rows) > 3 and sum(bool(re.search(r"\d", r)) for r in o.rows) == len(o.rows) - 1:
                keep = [i for i, r in enumerate(o.rows) if re.search(r"\d", r)]      # a ladder of levels, and one row that is none of them: that one is the turn, told by the voice
                o.rows, o.row_cues = [o.rows[i] for i in keep], [o.row_cues[i] for i in keep] if o.row_cues else []
            if none_up(o):
                o.text = re.sub(r"^NO | WARNING$", "", o.text)          # the sign writes its own NO and its own WARNING
                if re.search(r"\bstorm surge\b", said, re.I) and "SURGE" not in o.text and re.search(r"\bwala", said, re.I):
                    o.text = "RAINFALL OR STORM SURGE"         # both that are said not to be up (2026-12-29)
                elif re.search(r"\bwalang signal (?:o|at|ni) (?:walang )?warning\b", said, re.I):
                    o.text = "SIGNAL OR"                       # drawn as NO SIGNAL OR WARNING, as it is said: one colour would leave the others open
            if o.kind in ("turn_sign", "person") and re.search(r"\b(?:MAYOR|GOVERNOR)\b", o.label):
                o.look = "barong"                             # not dressed like the child of the story
            if o.kind == "family" and o.action in ("ask", "worry") and s.script_scene == script.scenes[-1].id:
                o.action, o.action_cue = "relief", ""          # the good news has been told: nobody frowns at the end
            if o.kind == "pupils" and o.action in ("land", "count") and (o.action == "land" or o.start == o.end) and NO_CLASS.search(next((c.text for c in script.scenes if c.id == s.script_scene), "")):
                o.action, o.action_cue = "leave", ""          # no class for them: they go home, and never stand there as if it were open
            if s.card_big and o.kind in ("phone", "signpost") and s.card_big.upper() in o.text.upper() and (hm := re.search(r"\d{1,2}:\d\d", s.card_big)):
                o.kind, o.text, o.action, o.action_cue = "clock", hm.group(), "land", ""      # the card says the hour: the clock shows it, and nothing says it twice
        if (part := next((v for k, v in DAYPART.items() if re.search(rf"\b(?:pang?-?)?{k}\b", said, re.I)), "")) and re.search(r"\b(?:hanggang|bago)\b", said, re.I) \
                and re.fullmatch(r"\d{1,2}(?::\d\d)? ?[AP]\.?M\.?", s.card_big) and SCHOOL_DAY.search(said) and part.upper() not in s.card_small.upper():
            s.card_small = f"DEADLINE FOR {part.upper()} CLASSES"      # the limit the narrator puts on the hour, in words a person uses
        if s.place == "desk" and any(o.kind in PEOPLE for o in s.things):
            s.place = "office"                               # the desk is seen from above it: people there would stand on the desktop
    if sum(o.kind == "family" for s in made.shots for o in s.things) >= 3:
        for n, s in enumerate(made.shots):
            said = next((c.text for c in script.scenes if c.id == s.script_scene), "")
            if n >= len(OPENING) and not s.things and s.place not in library.INDOORS and DANGER.search(f"{said} {s.place}") and s.place not in ("map", "chamber"):
                s.things, s.camera, s.move = [Thing(kind="family", action="worry")], "low", []      # the danger happens to somebody: seen from afar it was an empty flood (2026-12-29)
        for o in (o for s in made.shots for o in s.things if o.kind == "pupils" and o.end <= 1 and not child_size(script)):
            went = any(x.kind == "family" and x.action == "turn_back" for s in made.shots for x in s.things)
            o.kind, o.action, o.action_cue = "family", "relief" if went else "turn_back", ""      # one story, one child: no stranger's child in between (2026-12-29)
    if any(o.kind == "family" for s in made.shots[:3] for o in s.things):
        for o in (o for s in made.shots[:3] for o in s.things if o.kind == "person"):
            o.look = "terno"                                 # the family's own parent, dressed as in the other pictures: not a stranger
    cameras(made)
    for s in made.shots:
        if any(o.kind == "levels" for o in s.things):
            s.card_big = s.card_small = ""                 # the steps show the number: a card beside them names another thing
        for o in s.things:
            if o.kind in book and o.kind not in new and o.action not in library.ACTIONS and o.action not in book[o.kind]["own_actions"]:
                o.action, o.action_cue, o.stamp = "land", "", ""
            if (top := (extra.get(o.kind) or {}).get("levels")) and (m := re.search(r"\bNO\.? ?(\d)\b", o.text, re.I)) and 1 <= int(m[1]) <= top:
                o.action, o.end, o.stamp = "count", int(m[1]), ""      # its own plate says the level: the two never differ
                o.start = min(o.start, o.end)
    return made


def nearer(d: CityDesign, problems: list[str]) -> CityDesign | None:
    """The same design with a nearer camera on each shot whose words are too small to read: a matter of framing, so no new plan is asked for."""
    made, done = d.model_copy(deep=True), False
    for n in sorted({int(m[1]) - 1 for p in problems if (m := re.match(r"shot (\d+): .*pixels tall", p))}):
        if made.shots[n].camera in FAST:
            continue                                         # an opening shot already ends as near as its object allows
        s, by = made.shots[n], [made.shots[k] for k in (n - 1, n + 1) if 0 <= k < len(made.shots)]
        free = [c for c in ("close", "low", "push") if c != s.camera and not any(b.camera == c for b in by)]
        if s.move != TIGHT:                                  # near already and still too small: one step nearer (33 pixels of 34 cost a plan three times, 2026-12-29)
            s.camera, s.move, done = (free[0], [], True) if free and s.camera != "close" else (s.camera, [*TIGHT], True)
    return made if done else None


def without_small_words(d: CityDesign, problems: list[str]) -> CityDesign:
    """The same design with no words on a phone that no camera brings near enough: the phone then shows a plain bell, never a blank card."""
    made = d.model_copy(deep=True)
    for p in problems:
        if m := re.match(r"shot (\d+): the words on phone are .*pixels tall", p):
            for o in made.shots[int(m[1]) - 1].things:
                if o.kind == "phone":
                    o.text, o.words_taken_off = "", True
    return made


def without_refused(d: CityDesign, problems: list[str], signs: bool = False, hook_text: str = "") -> tuple[CityDesign, list[str]] | None:
    """The same design with each refused line, label or stamp taken off its object, and the names of what went. None when
    anything else is wrong. It only ever takes words away, and what is left goes through every check again. With `signs`, a thing
    whose own `text` is refused goes whole, and a board takes the question of the hook, which is already checked, as its heading."""
    made, gone, out = d.model_copy(deep=True), [], []
    for p in problems:
        if signs and (c := re.match(r"shot (\d+) card \(", p)) and made.shots[int(c[1]) - 1].things:
            s = made.shots[int(c[1]) - 1]                    # the narrator says it and the thing shows it: one card never costs the whole plan (2026-12-29)
            s.card_big = s.card_small = ""
            gone.append(c.group()[:-2])
            continue
        if r := re.match(r"shot (\d+) object (\d+) \(board\) row (\d+) \((['\"])(.*?)\4\)", p):      # one row refused again and again cost the whole plan (2026-12-29)
            b = made.shots[int(r[1]) - 1].things[int(r[2]) - 1]
            if len(b.rows) <= 3 or r[5] not in b.rows:
                return None
            i = b.rows.index(r[5])
            b.rows, b.row_cues = b.rows[:i] + b.rows[i + 1:], b.row_cues[:i] + b.row_cues[i + 1:]
            gone.append(f"shot {r[1]} object {r[2]} (board) row {r[5]!r}")
            continue
        m = re.match(r"shot (\d+) object (\d+) \(\w+\) (lines|label|stamp|text) \(", p)
        if not m or m[3] == "text" and not signs:
            return None
        o, name = made.shots[int(m[1]) - 1].things[int(m[2]) - 1], m[3]
        if name == "lines":
            o.lines, o.mark, o.words_taken_off = "", "", True      # the last way out: such a paper may stay longer than PAPER
        elif name == "label":
            o.label = ""
        elif name == "text" and o.kind == "board":
            asked = hook_text.split("?")[0].strip() + "?" if "?" in hook_text else hook_text
            if not asked or o.text == asked:
                return None
            o.text = asked
        elif name == "text":
            out.append((made.shots[int(m[1]) - 1], o))
        else:
            o.stamp, o.action, o.action_cue = "", "land", ""
        gone.append(m.group()[:-2])
    for s, o in out:
        s.things = [x for x in s.things if x is not o]
        if not s.things and not s.card_big:
            s.camera, s.move = "wide", []                    # the place alone
    return made, list(dict.fromkeys(gone))


def board_note(f) -> str:
    """The board of a one-question Short, for the planner."""
    if getattr(f, "about", "") == "accountability":
        return (f"\n- Follow the resident ({f.person}) through one question. Show one readable board during "
                "the handover. These are draft meanings, not mandatory labels: "
                f"{f.board_title!r}, {f.board_rows}. Prefer the precise supported wording from the latest "
                "review over these drafts. Every label must use words from the script, dossier or hook. "
                "Keep qualifications and both possible outcomes. Allow the last row time to be read. "
                "Never repeat the hook on a prop.")
    return (f"\n- This Short answers one question of one person ({f.person}): that person is in most of the pictures, looks the same in all of them, and what they feel changes with the answer."
            f"\n- Its one `board` comes where the narrator hands it over (a line such as `I-screenshot mo ito`) and stays for that whole line. Its `text` is {f.board_title!r} and its `rows` are {f.board_rows}. "
            "No other shot repeats a row of it.")


# ---------------------------------------------------------------- the calls
def _ask(script, dossier, starts, total, hook_text, extra, told, notes, last, left: int = NEW) -> str:
    ends = [*starts[1:], total]
    body = {"script": [{"id": sc.id, "text": sc.text, "seconds": round(b - a, 2)} for sc, a, b in zip(script.scenes, starts, ends)],
            "hook_text": hook_text, "library": library.catalogue(extra), "most_new_items": left, "dossier": dossier,
            "sources": [f"[{k}] {v}" for k, v in sd.source_lines(script, dossier).items()]}
    if notes:
        body["review_notes"] = notes
    if told:
        body["problems_with_your_last_plan"] = told
    if last is not None:
        body["your_last_plan"] = last.model_dump()
    return json.dumps(body, ensure_ascii=False, indent=1)


def _checker_ask(d: CityDesign, script: Script, dossier: str, hook_text: str, removed: list[str] = ()) -> str:
    dark, names = shadow(d)
    body = json.loads(sd.check_ask(dark, script, dossier, hook_text, removed))
    for ln in body["lines"]:
        ln["where"] = _named(ln["where"], names)
        n = re.match(r"shot (\d+)", ln["where"])
        if (g := re.match(r"shot (\d+) object (\d+) \(gauge\) text", ln["where"])) and none_up(d.shots[int(g[1]) - 1].things[int(g[2]) - 1]):
            ln["text"] = f"NO {ln['text']} WARNING"                   # as a viewer reads it
        if n and (ln["kind"] == "free line" or d.shots[int(n[1])-1].source_label):
            shot = d.shots[int(n.group(1)) - 1]
            ln["shown_under"] = shot.source_label or {lab.source: lab.label for lab in d.labels}.get(shot.source, "")
    body["section_labels"] = {str(n): shot.source_label for n, shot in enumerate(d.shots, 1) if shot.source_label}
    body["pictures"] = [f"shot {n + 1} (script scene {s.script_scene}): {s.place}{' (another town)' if s.elsewhere else ''}; " + ", ".join(f"{o.kind} {o.action} {o.stamp}".strip() for o in s.things)
                        for n, s in enumerate(d.shots)]
    return json.dumps(body, ensure_ascii=False, indent=1)


def _checked(d: CityDesign, answer) -> list[str]:
    """As scene_designer.check_problems: a line passes only on exactly one verdict, and that verdict ok. A verdict on a
    picture (`shot 3`) may only refuse."""
    dark, names = shadow(d)
    lines = {_named(ln["where"], names): ln["text"] for ln in sd.shown(dark)}
    if not isinstance(answer, sd.PlanCheck):
        return ["the plan checker gave no usable answer, so no line was passed"]
    out, got = [], {}
    for v in answer.verdicts:
        got.setdefault(v.where, []).append(v)
        if v.where not in lines and not re.fullmatch(r"shot \d+", v.where):
            out.append(f"the plan checker judged {v.where!r}, which is not a line of this plan")
        elif not v.ok:
            out.append(f"{v.where} ({lines.get(v.where, 'the picture')!r}): the plan checker refused it: {v.why or 'no reason given'}")
    return out + [f"{w} ({t!r}): the plan checker gave no single verdict on it" for w, t in lines.items() if len(got.get(w, [])) != 1]


def side_by_side(pictures: list[Path], out: Path) -> Path:
    from PIL import Image
    small = [Image.open(p).convert("RGB").resize((540, 960)) for p in pictures]
    wide = Image.new("RGB", (540 * len(small) + 12 * (len(small) - 1), 960), "white")
    for i, x in enumerate(small):
        wide.paste(x, (i * 552, 0))
    wide.save(out, quality=88)
    return out


def drawn_problems(plan: dict, work: Path) -> list[str]:
    """What the page itself finds wrong with its own layout, near the end of every shot."""
    times = [round(s["t1"] - 0.06, 3) for s in plan["shots"]]
    _, layout = page.stills(plan, work, times, work / "stills")
    return [f"shot {times.index(min(times, key=lambda x: abs(x - f['t']))) + 1}: {x}" for f in layout for x in f["found"]]


def look(plan: dict, script: Script, words: list[dict], work: Path, judge) -> list[str]:
    """Draws three moments of every shot and has the page and a model that did not write the plan look at them: a picture that is
    right at the end can say the opposite of its line until then (2026-12-27: a gauge named ORANGE that stood at red)."""
    moments = [(s["t0"] + min(0.7, 0.4 * (s["t1"] - s["t0"])), (s["t0"] + s["t1"]) / 2, s["t1"] - 0.06) for s in plan["shots"]]    # early: once a mark has landed
    times = [t for m in moments for t in m]
    at = (plan, work, [round(t, 3) for t in times], work / "stills")
    try:
        frames, layout = page.stills(*at)
    except page.PageSlow:                                    # a busy computer is no fault of the plan: drawn once more
        frames, layout = page.stills(*at)
    level = {m["name"] for m in plan.get("made") or [] if m.get("levels")}
    out = [f"shot {times.index(min(times, key=lambda x: abs(x - f['t']))) // 3 + 1}: {x}" for f in layout for x in f["found"]]
    rows = [side_by_side(frames[3 * n:3 * n + 3], work / f"shot{n + 1:02d}.jpg") for n in range(len(plan["shots"]))]
    def parts(s: dict) -> list[str]:
        cut = [s["t0"] - 0.05, *moments[plan["shots"].index(s)][:2], s["t1"]]
        return [" ".join(w["w"] for w in words if a <= w["t0"] < b) for a, b in zip(cut, cut[1:])]

    shots = [{"shot": n + 1, "image": rows[n].name, "said_up_to_each_moment": parts(s), "said": " ".join(w["w"] for w in words if s["t0"] - 0.05 <= w["t0"] < s["t1"]),
              "place": s["place"] + (" (another town)" if s.get("elsewhere") else ""), "objects": [{k: o[k] for k in ("kind", "action", "text", "label", "mark", "rows") if o.get(k)} | ({"rows_taught_in_an_earlier_shot": taught} if (taught := [r for r, t in zip(o["rows"], o.get("rows_t") or []) if t <= o["in_t"] + 0.06]) else {}) | ({"level": o["to"]} if o["kind"] in level else {}) for o in s["objects"]]}
             for n, s in enumerate(plan["shots"])]
    answer = judge(json.dumps({"shots": shots}, ensure_ascii=False, indent=1), rows)
    seen = {v.shot: v for v in answer.shots}
    for n in range(len(shots)):
        v = seen.get(n + 1)
        if v is None or not v.ok:
            out.append(f"shot {n + 1}: " + (f"seen on its picture: {v.problem}" if v else "it was not looked at"))
    return out


def design(item: dict, script: Script, dossier: str, words: list[dict], starts: list[float], total: float, hook_text: str, work: Path,
           saved: Path | None = None, notes: str = "", call=None, check=None, judge=None, build=None, days: bool = True) -> tuple[dict, CityDesign]:
    """(plan, design), or DesignError. A design saved for the same script, timings and notes is used again as it is."""
    if wrong := sd.timing_problems(script, words, starts, total):
        raise sd.DesignError(f"{item['id']}: the voice timings cannot carry a plan", wrong)
    from .. import llm
    from . import city_builder
    call = call or (lambda user: llm.structured(AGENT, user, CityDesign))
    check = check or (lambda user: llm.structured(CHECKER, user, sd.PlanCheck))
    judge = judge or (lambda user, images: llm.structured_with_images(LOOKER, user, images, Look))
    build = build or city_builder.build
    key = sd._sha([[sc.id, sc.text] for sc in script.scenes], starts, total, hook_text, notes, dossier)
    extra, last, tries = dict(library.built()), None, []
    if saved and saved.exists():
        try:
            old = json.loads(saved.read_text(encoding="utf-8"))
            last, extra = CityDesign.model_validate(old["design"]), {**extra, **{k: v for k, v in old["made"].items() if "levels" in v}}
            if old["key"] == key:
                plan, wrong = make_plan(last, script, words, starts, total, item["id"], hook_text, extra)
                if not wrong:
                    return plan, last
        except (OSError, ValueError, KeyError, TypeError):
            last, extra = None, dict(library.built())
    told: list[str] = []
    looks, tried, lost, limit, n = 0, 0, {}, ATTEMPTS, -1
                              # tried: new items built or attempted for this video, NEW in all. lost: the failed ones and their stand-ins

    def words_checked(made: CityDesign, removed: list[str] = ()) -> tuple[dict, list[str]]:
        plan, problems = {}, shape_problems(made, script, extra, NEW - tried, lost)
        if not problems:
            plan, problems = make_plan(made, script, words, starts, total, item["id"], hook_text, extra)
            problems += fact_problems(made, script, dossier, hook_text, days)
        return plan, problems or _checked(made, check(_checker_ask(made, script, dossier, hook_text, removed)))

    while (n := n + 1) < limit:
        token = _review_clock.set((script, words, starts, total))
        try:
            made = call(_ask(script, dossier, starts, total, hook_text, extra, told, notes, last, NEW - tried))
        finally:
            _review_clock.reset(token)
        made = tidy(made, script, dossier, extra)
        plan, problems = words_checked(made)
        # words refused in try after try come off the picture, and the plan that is left is checked again from the start
        if problems and n >= DROP and (less := without_refused(made, problems, n >= limit - LAST, hook_text)):
            log.warning("city %s: taken off the screen: %s", item["id"], "; ".join(less[1]))
            tries.append({"design": made.model_dump(), "problems": problems})
            made = less[0]
            plan, problems = words_checked(made, less[1])
        if not problems:
            failed = {}
            tried += len(made.new)
            with ThreadPoolExecutor(2) as two:               # two at a time: four take no longer than two did one by one
                done = list(two.map(lambda new: build(new, work / f"new_{new.name}"), made.new))
            for new, got in zip(made.new, done):
                if got:
                    extra[new.name] = got
                else:
                    failed[new.name] = lost[new.name] = new.stand_in
                    log.warning("city %s: %s could not be built; %s stands in", item["id"], new.name, new.stand_in)
            if failed:
                limit = max(limit, n + 1 + AFTER)
            made = without_new(made, failed)
            made.new = []
            for o in (o for s in made.shots for o in s.things if o.kind in extra and o.text and not extra[o.kind].get("has_text")):
                o.label, o.text = o.label or (o.text if len(o.text) <= MOST["label"] else ""), ""      # it was built without words
            plan, problems = make_plan(made, script, words, starts, total, item["id"], hook_text, extra)
            problems += shape_problems(made, script, extra)
        if not problems and looks < LOOKS:                    # the last look's notes are passed on to the review of the film
            looks += 1
            problems = look(plan, script, words, work / "look", judge)
            for _ in range(2):                               # words too small to read: the camera goes nearer, and only the page looks again
                if not any("pixels tall" in p for p in problems) or not (near := nearer(made, problems)) or shape_problems(near, script, extra):
                    break
                again, wrong = make_plan(near, script, words, starts, total, item["id"], hook_text, extra)
                if wrong:
                    break
                made, plan = near, again
                problems = [p for p in problems if "pixels tall" not in p] + drawn_problems(plan, work / "nearer")
            if any("words on phone" in p for p in problems) and not shape_problems(plain := without_small_words(made, problems), script, extra):
                again, wrong = make_plan(plain, script, words, starts, total, item["id"], hook_text, extra)
                if not wrong:
                    made, plan = plain, again
                    problems = [p for p in problems if "words on phone" not in p]
            if problems and n == limit - 1:               # the review of the finished film decides on these
                log.warning("city %s: filmed with notes: %s", item["id"], "; ".join(problems[:6]))
                problems = []
        tries.append({"design": made.model_dump(), "problems": problems})
        if saved:
            saved.with_name("city_tries.json").write_text(json.dumps(tries, ensure_ascii=False, indent=1), encoding="utf-8")
        if not problems:
            if saved:
                used = {m["name"] for m in plan["made"]}
                saved.write_text(json.dumps({"key": key, "design": made.model_dump(), "made": {k: v for k, v in extra.items() if k in used}},
                                            ensure_ascii=False, indent=1), encoding="utf-8")
            return plan, made
        log.warning("city %s: plan refused (%d problems): %s", item["id"], len(problems), "; ".join(problems[:6]))
        last, told = made, [t[:400] for t in told][-10:] + [f"try {n + 1}: {p}" for p in problems]
    raise sd.DesignError(f"{item['id']}: no shot plan passed the checks after {limit} tries", problems)


# ---------------------------------------------------------------- sound and the review's list
def cues(plan: dict) -> list[dict]:
    """For sfx_v2.mix: the sound of each thing that is seen to move (media/city/sound.py). A cut is silent."""
    return sound.cues(plan)


def shotlist(plan: dict, script: Script, starts: list[float]) -> ShotList:
    """What the review team should see in the middle of each script scene, which is the frame it looks at."""
    out = []
    for sc, a, b in zip(script.scenes, starts, [*starts[1:], plan["duration"]]):
        s = next((x for x in plan["shots"] if x["t0"] <= (a + b) / 2 < x["t1"]), plan["shots"][-1])
        lines = [x for o in s["objects"] for x in (f"{o['kind']} ({o['action']})", o["text"], o["label"], *o["lines"], *o.get("rows", [])) if x]
        lines += [s["card"]["big"], s["card"]["small"]] if "card" in s else []
        out.append(ReviewShot(scene_id=sc.id, kind="card", style="story", image_prompt="", card_type="none", card_title=f"diorama: {s['place']}"[:330],
                              card_lines=[x for x in lines if x][:8], reuse_of_scene=0, motion="static"))
    return ShotList(shots=out)
