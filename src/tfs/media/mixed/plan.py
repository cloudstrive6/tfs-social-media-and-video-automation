"""Mixed format: the plan a designer fills in, its timing on spoken words, and every check that needs no browser.

A video plan is a list of pages (MixedScene), one or more per script scene. Every reveal names a word spoken in that
script scene. `timeline` turns those words into times; `problems` returns {script scene id: [what to fix]}, so only
those scenes are planned again. Plotted numbers are always read from the printed figure, never given separately, so a
chart cannot disagree with its own labels.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ..atlas_plan import DASHES, MIN_SHOT, SCALES, chart_problems, word_after, word_time

Kind = Literal["skit", "headline", "document", "compare", "checklist", "number", "bars", "line", "waffle", "timeline",
               "steps", "metaphor", "peak", "close", "chapter"]
Act = Literal["", "tilt", "shake", "jump", "sink", "grow"]


class Strict(BaseModel):
    """A field that does not exist is an error, never ignored: an old or mistyped setting cannot be lost in silence."""
    model_config = ConfigDict(extra="forbid")


class Param(Strict):
    key: str
    value: str                    # converted to the type the art catalogue asks for


class Art(Strict):
    name: str = ""                # a name from the art catalogue, "" for none
    params: list[Param] = []


class MoodAt(Strict):
    mood: str
    at_word: str = ""             # the word the face changes on; "" only for the opening face


class Person(Strict):
    who: str                      # the same name is the same person, drawn the same way, in every scene
    look: list[Param] = []        # the person's catalogue params, without the mood
    moods: list[MoodAt]
    says: str = ""                # a short English question in a speech bubble; people ask, they never claim
    says_word: str = ""


class Mark(Strict):
    text: str                     # exact words from the quote to highlight
    at_word: str


class Item(Strict):
    text: str = ""                # the point, row, step, side, bar or date's own words
    note: str = ""                # compare and timeline only: one smaller line
    value: str = ""               # the printed figure, or the date on a timeline; charts plot exactly this
    mark: Literal["", "tick", "x", "warn"] = ""    # checklist only
    art: Art = Art()
    act: Act = ""                 # what the art does, on `act_word`
    act_word: str = ""
    outside: bool = False         # true for anything not drawn by the art library: it needs a credit
    credit: str = ""              # shown for as long as the item is
    source: str = ""              # compare only: the label of the source this item's words come from
    to: str = ""                  # compare only: who that source is addressed to, as it says
    at_word: str = ""             # the word it lands on; "" only for a first item that is there from the start


class MixedScene(Strict):
    scene: int                    # script scene id
    kind: Kind
    at_word: str = ""             # the word this page starts on; "" for the start of the script scene
    bg: str = "cream"
    place: Art = Art()            # drawn behind the people: skit, headline, metaphor, peak and close
    cast: list[Person] = []
    items: list[Item] = []
    layout: str = ""              # chosen by layout.direct and saved with the plan; "" until then
    text: str = ""                # headline, label or takeaway, in English; the opening page's is the approved hook
    key: str = ""                 # the word or words in `text` to set largest; "" lets the layout choose
    text_word: str = ""           # "" = there from the start
    big: str = ""                 # number and waffle: the key figure
    big_word: str = ""
    quote: str = ""               # document: word for word from the dossier
    marks: list[Mark] = []
    source: str = ""              # what the viewer reads as the source
    to: str = ""                  # document and number: who the source is addressed to, as it says
    terms: list[str] = []         # names and official terms shown in Filipino, each word for word in the dossier
    # What this page's drawings may show. It is never a pass by itself: each one needs its quoted reason, the code's
    # checks, a separate reviewer's complete answer with no problems, and then the final frame check and gate.
    allow: list[Literal["money", "id_tag"]] = []


class MixedPlan(Strict):
    scenes: list[MixedScene]


@dataclass(frozen=True)
class Rule:
    """What a kind can hold: (fewest, most) people and items, and the fields it cannot do without."""
    cast: tuple[int, int] = (0, 0)
    items: tuple[int, int] = (0, 0)
    need: tuple[str, ...] = ()
    item_need: tuple[str, ...] = ()


RULES: dict[str, Rule] = {
    "skit": Rule((1, 2), (0, 2), item_need=("art",)),
    "headline": Rule((0, 1), (0, 1), ("text",), ("art",)),
    "document": Rule((0, 1), (0, 1), ("quote", "source"), ("art",)),
    "compare": Rule((0, 1), (2, 2), ("text",), ("text",)),
    "checklist": Rule((0, 1), (2, 5), ("text",), ("text", "mark")),
    "number": Rule((0, 1), (0, 1), ("big", "big_word", "text"), ("art",)),
    "bars": Rule(items=(2, 4), need=("text",), item_need=("text", "value")),
    "line": Rule(items=(3, 6), need=("text",), item_need=("text", "value")),
    "waffle": Rule(need=("big", "big_word", "text")),
    "timeline": Rule(items=(2, 4), need=("text",), item_need=("text", "value")),
    "steps": Rule(items=(2, 4), need=("text",), item_need=("text",)),
    "metaphor": Rule(items=(1, 3), need=("text",)),
    "peak": Rule((0, 1), (0, 1), ("text", "text_word"), ("art",)),
    "close": Rule((1, 2), (0, 1), ("text",), ("art",)),
    "chapter": Rule((0, 0), (0, 1), (), ("art",)),
}
CHARTS = ("bars", "line")
FPS = 60
# these may change from scene to scene; the rest is who a person is
POSING = {"mood", "pose", "side", "item", "body", "arm", "lean"}
TURN = 34 / FPS                   # seconds a page turn takes; the page changes at its middle frame
LOOP, LOOP_TURN = 18 / FPS, 30 / FPS      # a vertical turns back to its first page this long before its end
LEAVE = 8 / FPS                   # seconds a source card takes to turn over and go, just before a page turn
COVER = 1.2                       # seconds the opening hook must stay up, untouched by a page turn
READ = 0.22                       # seconds to read each word of a source card, once it is whole and still
WITH_PAGE = 0.2                   # a cue this soon after a turn is already there when the sheet uncovers it
BUILD_UP, TEAR = 0.9, 0.45        # seconds a peak's cover waits before its word, and takes to tear away
HOLD = 0.6                        # the shortest time the last reveal stays up
EARLY = 0.1                       # a script scene's page is in place just before its first word
MAX_STILL = {True: 4.0, False: 6.0}       # seconds without a new visible change: vertical, long-form
HISTORY = 5


@dataclass
class Page:
    """One page of the film on the clock. `cues` holds absolute times: text, big, item0, act0, mark0, says0, and
    mood0.1 for person 0's second face."""
    spec: MixedScene
    t0: float
    t1: float = 0.0
    cues: dict[str, float] = field(default_factory=dict)
    card: dict | None = None      # the chapter card from atlas_plan.assemble
    looks: tuple[float, ...] = ()             # the review frames of the whole film
    out: float = 0.0              # how long the page turn after this page takes, or 0 at the very end
    end: float = 0.0              # when the page changes: `t1`, or earlier on a vertical that loops

    @property
    def kind(self) -> str:
        return self.spec.kind


Found = list[tuple[int, str]]


def _cue(words: list[tuple], phrase: str, after: float, before: float) -> float | None:
    """When the whole phrase is spoken in [after, before). atlas_plan.word_after matches only a phrase's first word."""
    tokens = phrase.split()
    while tokens:
        t = word_after(words, phrase, after, before)
        if t is None:
            return None
        i = next(k for k, w in enumerate(words) if w[1] == t and word_time([w], tokens[0]) is not None)
        if len(words) >= i + len(tokens) and all(word_time([words[i + j]], tok) is not None
                                                 for j, tok in enumerate(tokens)):
            return t
        after = t + 0.001
    return None


def _chains(s: MixedScene) -> list[list[tuple[str, str, str]]]:
    """Lists of (cue key, word, what it is) that must be spoken in order."""
    items = [(f"item{i}", it.at_word, f"item {i + 1}") for i, it in enumerate(s.items) if it.at_word]
    return [[("text", s.text_word, "the text")] if s.text_word else [],
            [("big", s.big_word, "the key figure")] if s.big_word else [],
            items,
            [(f"mark{i}", m.at_word, f"highlight {i + 1}") for i, m in enumerate(s.marks)],
            *[[(f"act{i}", it.act_word, f"item {i + 1}'s action")] for i, it in enumerate(s.items) if it.act],
            *[[(f"says{c}", p.says_word, f"{p.who}'s question")] for c, p in enumerate(s.cast) if p.says],
            *[[(f"mood{c}.{m}", x.at_word, f"{p.who}'s {x.mood} face") for m, x in enumerate(p.moods) if m]
              for c, p in enumerate(s.cast)]]


def timeline(plan: MixedPlan, script, words: list[dict], starts: list[float], total: float,
             cards: list[dict] | tuple = (), vertical: bool = False) -> tuple[list[Page], Found]:
    """Every page with its times, in order, and what could not be placed. `starts` and `cards` come straight from
    atlas_plan.assemble; a chapter card becomes its own page, dressed by that script scene's `chapter` scene if the
    plan has one. A vertical ends by turning back to its first page."""
    ids = [sc.id for sc in script.scenes]
    found: Found = []
    if len(starts) != len(ids):
        raise ValueError(f"{len(starts)} start times for {len(ids)} script scenes")
    known = [s for s in plan.scenes if s.scene in ids]
    found += [(ids[0], f"the plan has a page for script scene {s.scene}, which does not exist")
              for s in plan.scenes if s.scene not in ids]
    order = [ids.index(s.scene) for s in known]
    found += [(known[k].scene, "the plan's pages are not in script order")
              for k in range(1, len(order)) if order[k] < order[k - 1]]
    bounds, pages = [*starts, total + 1], []
    looks = review_times(starts, total)
    for i, sid in enumerate(ids):
        a, b = bounds[i], bounds[i + 1]
        spoken = [(w["w"], w["t0"], w["t1"]) for w in words if a - 1e-6 <= w["t0"] < b - 1e-6]
        mine = [s for s in known if s.scene == sid]
        card = next((c for c in cards if abs(c["t1"] - a) < 0.05), None)
        chapters = [s for s in mine if s.kind == "chapter"]
        if len(chapters) > (card is not None):
            found.append((sid, "a chapter page needs a chapter pause before this script scene (long-form only), and "
                               "each pause takes one"))
        if card:
            dress = chapters[0] if chapters else MixedScene(scene=sid, kind="chapter", bg="teal")
            # no word starts a chapter, so if its turn falls on a review frame it waits until just after it
            clear = TURN / 2 + LEAVE + 0.03
            late = next((m for m in looks if abs(m - card["t0"]) < clear), None)
            pages.append(Page(dress, card["t0"] if late is None else late + clear, card=card))
        body, last = [s for s in mine if s.kind != "chapter"], a - 1.0
        if not body:
            found.append((sid, "no page is planned for this script scene"))
        for n, s in enumerate(body):
            t0 = max(0.0, a - EARLY) if n == 0 else _cue(spoken, s.at_word, last + 0.001, b)
            if n == 0 and s.at_word:
                found.append((sid, "the first page of a script scene starts with the scene; leave its at_word empty"))
            if t0 is None:
                why = ("comes before the page it follows" if _cue(spoken, s.at_word, a - 1, b) is not None
                       else "is not spoken in this script scene")
                found.append((sid, f"the {s.kind} page starts on {s.at_word!r}, which {why}"))
                t0 = last + MIN_SHOT
            last = t0
            pages.append(Page(s, t0))
    for p in pages:                                       # a page changes on a whole frame, under its torn sheet
        p.t0 = round(p.t0 * FPS) / FPS
    total = round(total * FPS) / FPS
    if pages:
        pages[0].t0 = 0.0                                 # the first frame is the feed thumbnail
    for p, nxt in zip(pages, [x.t0 for x in pages[1:]] + [total]):
        p.t1 = nxt
        if p.t1 - p.t0 < MIN_SHOT:
            found.append((p.spec.scene, f"the {p.kind} page is up for only {p.t1 - p.t0:.1f} s; give it at least "
                                        f"{MIN_SHOT} s"))
        i = ids.index(p.spec.scene)
        spoken = [(w["w"], w["t0"], w["t1"]) for w in words if bounds[i] - 1e-6 <= w["t0"] < bounds[i + 1] - 1e-6]
        for chain in _chains(p.spec):
            after = p.t0 - 0.001
            for key, word, what in chain:
                if not word.strip():
                    found.append((p.spec.scene, f"{what} has no cue word"))
                    continue
                t = _cue(spoken, word, after, p.t1 - HOLD)
                if t is None:
                    any_t = _cue(spoken, word, bounds[i] - 1, bounds[i + 1])
                    why = ("is not spoken in this script scene" if any_t is None
                           else f"is out of order: it is spoken at {any_t:.1f} s, before the cue ahead of it"
                           if p.t0 <= any_t < after else
                           f"is spoken at {any_t:.1f} s, but this page can only use words from {p.t0:.1f} to "
                           f"{p.t1 - HOLD:.1f} s")
                    found.append((p.spec.scene, f"{what}'s cue word {word!r} {why}"))
                    continue
                p.cues[key] = t
                after = t + 0.001
    for p in pages:
        p.looks, p.out, p.end = tuple(looks), TURN, p.t1
    if pages:
        pages[-1].out = LOOP_TURN if vertical else 0.0
        pages[-1].end = total - LOOP if vertical else total
    return pages, found


def review_times(starts: list[float], total: float) -> list[float]:
    """The frame qa.py looks at for each script scene: the middle, chapter pause included."""
    return [(a + b) / 2 for a, b in zip(starts, [*starts[1:], total])]


def changes(pages: list[Page]) -> list[float]:
    """Every moment something new appears. Captions, idle movement and the camera do not count."""
    return sorted({p.t0 for p in pages} | {t for p in pages for t in p.cues.values()})


# ---------------------------------------------------------------- the checks; each returns [(script scene id, problem)]
def shown(s: MixedScene) -> list[tuple[str, str]]:
    """Every (field, words) a viewer can read on a page, captions aside."""
    out = [("text", s.text), ("big", s.big), ("quote", s.quote), ("source", s.source), ("to", s.to)]
    for it in s.items:
        out += [("item text", it.text), ("item note", it.note), ("item value", it.value), ("credit", it.credit),
                ("item source", it.source), ("item to", it.to)]
    out += [("question", p.says) for p in s.cast]
    return [(k, v) for k, v in out if v.strip()]


LABELS = ("quote", "source", "to", "credit", "item source", "item to")       # a source's own words and names


def source_field(of: str) -> bool:
    """Whether words from this field of the plan are a source's own words or name."""
    return of in ("quote", "source", "to") or of.startswith("items[") and of.endswith((".credit", ".source", ".to"))


def sourced(s: MixedScene) -> bool:
    """Whether the page shows any source text: a quote, or who a source is or speaks to."""
    return any(name in LABELS for name, _ in shown(s))


def key_words(s: MixedScene) -> tuple[str, str, str]:
    """`text` in three parts: before, the part to set largest, and after. The plan's `key` if it has one, else the
    first word with a number, else the longest word."""
    words, bare = s.text.split(), lambda w: w.strip(".,!?:;\"'").lower()  # noqa: E731
    want = [bare(w) for w in s.key.split()]
    if not want and words:
        best = next((w for w in words if re.search(r"\d", w)), max(words, key=len))
        want = [bare(best)]
    for i in range(len(words) - len(want) + 1):
        if [bare(w) for w in words[i:i + len(want)]] == want:
            return " ".join(words[:i]), " ".join(words[i:i + len(want)]), " ".join(words[i + len(want):])
    return "", " ".join(words), ""


def fingerprint(s: MixedScene, narration: str) -> str:
    """Names one exact page and its words. A reviewer's clearance covers this page only: any change needs a new one."""
    return hashlib.sha256(json.dumps([s.model_dump(), " ".join(narration.split())],
                                     sort_keys=True).encode()).hexdigest()[:16]


MOCKING = {"smirk", "sideeye", "smug"}


def face_problems(plan: MixedPlan, script, cleared: list[str] | tuple) -> Found:
    """Mocking faces. Code cannot tell a public office, an official, or a claim about a real person, group or office
    from a harmless scene, so each such page needs an independent reviewer's clearance (its fingerprint)."""
    said, out = {sc.id: sc.text for sc in script.scenes}, []
    for s in plan.scenes:
        faces = {m.mood for p in s.cast for m in p.moods} | {x.value for it in s.items for x in it.art.params
                                                             if x.key == "face"}
        mark = fingerprint(s, said.get(s.scene, ""))
        if faces & MOCKING and mark not in cleared:
            out.append((s.scene, f"{s.kind}: {'/'.join(sorted(faces & MOCKING))} could mock someone; use another face, "
                                 f"or have the independent reviewer clear this exact page (its mark is {mark})"))
    return out


def hook_problems(plan: MixedPlan, pages: list[Page], hook: str) -> Found:
    """The opening page is the cover: the approved hook word for word, there from the first frame and left alone for
    COVER seconds, with someone or something to look at. layout.py checks its size, and qc.py the real page."""
    if not pages:
        return []
    page, s = pages[0], pages[0].spec
    say = lambda msg: (s.scene, f"{s.kind}: {msg}")  # noqa: E731
    out = []
    if not hook.strip():
        out.append(say("there is no approved hook to show on the first frame"))
    elif " ".join(s.text.split()) != " ".join(hook.split()):
        out.append(say(f"the opening page must show the hook word for word, {hook!r}, not {s.text!r}"))
    if s.text_word:
        out.append(say("the hook must be there from the first frame, so leave text_word empty"))
    if s.kind not in ("headline", "skit", "close", "metaphor"):
        out.append(say("the opening page must be a headline, skit, close or metaphor, so the hook can be large"))
    if page.t1 - TURN / 2 < COVER:
        out.append(say(f"the page turn would reach the hook before {COVER} s; start the next page later"))
    if not (s.cast or any(it.art.name and not it.at_word for it in s.items)):
        out.append(say("the first frame needs a person or a drawing as well as words"))
    if sourced(s):
        out.append(say("the opening page cannot show source text"))
    return out


# Everyday Filipino words that are not also English words. "may", "at", "no", "to", "ate" and "pa" are left out, and
# so are names. This catches Taglish, not every Filipino word: the reviewer still reads every line.
FILIPINO = frozenset("""ang ng mga sa ay na ni nina si sina kay kina ito iyan iyon yan yun yung ganito ganyan
ganoon dito diyan doon rito riyan roon ako ikaw ka siya kami tayo kayo sila ko mo niya namin natin ninyo nila
akin iyo kanya amin atin inyo
kanila po ho opo oo hindi huwag wala walang meron mayroon mayroong ba nga lang lamang din rin daw raw muna naman pala
kasi kaya dahil kung kapag pag habang para upang pero ngunit subalit saka pati kahit bakit paano kailan saan
nasaan sino ano anong alin aling ilan ilang magkano gaano lahat bawat kada ilang maraming marami kaunti konti sobra
dapat pwede puwede kailangan gusto ayaw alam bago bagong luma lumang malaki malaking maliit maliit mataas mababa
tao taong bayan bansa pamahalaan gobyerno batas pera presyo sahod trabaho bahay paaralan ospital tanong sagot ngayon
bukas kahapon mamaya noon noong nang nito niyan niyon rito tungkol tulad gaya pang ating aming kanilang kanyang
isang dalawa dalawang tatlo tatlong apat lima limang anim pito pitong walo walong siyam sampu sampung una unang
ikalawa ikalawang ikatlo ikatlong huli huling tama mali totoo talaga mismo sapat bawal libre tumaas bumaba
babayaran bayad bayaran makukuha kunin gawin ginawa sabi sinabi tingnan alamin basahin isipin""".split())
JOINED = re.compile(r"(?:nag|mag|nam|mam|nang|mang|ipa|ipag|naka|maka|nakaka|pinag|pag|ni|na|ma|ka|i)-[a-z]+")


def language_problems(plan: MixedPlan, dossier: str) -> Found:
    """Words on screen are in English. Quotes are never translated, except that the opening hook is always English,
    even in quote marks. Names and official terms are allowed when the plan lists them and the dossier has them."""
    out: Found = []
    opening = next((s for s in plan.scenes if s.kind != "chapter"), None)
    from ...taglish_lint import _TL_UNITS, TL_BARE, TL_NUM, TL_ORD

    words = FILIPINO | set(_TL_UNITS) | {w for t in (TL_NUM, TL_ORD, TL_BARE) for x in t.values() for w in x.split()}
    book = " ".join(dossier.split()).lower()
    for s in plan.scenes:
        out += [(s.scene, f"{s.kind}: the term {t!r} is not in the dossier") for t in s.terms
                if not t.strip() or " ".join(t.split()).lower() not in book]
        for name, t in shown(s):
            if name == "quote":
                continue
            rest = " ".join(t.split())
            if not (s is opening and name == "text"):
                rest = re.sub('["“][^"”]*["”]', " ", rest)
            for term in sorted((" ".join(x.split()) for x in s.terms if x.strip()), key=len, reverse=True):
                rest = re.sub(rf"(?<!\w){re.escape(term)}(?!\w)", " ", rest, flags=re.I)
            hit = [w for w in re.findall(r"[a-zñ]+(?:-[a-zñ]+)*", rest.lower()) if w in words or JOINED.fullmatch(w)]
            if hit:
                out.append((s.scene, f"{s.kind}: {name} {t!r} is not all in English ({', '.join(hit)}); write it in "
                                     f"English, or list an official name or term in `terms`"))
    return out


def day_problems(plan: MixedPlan) -> Found:
    """No relative day word on screen ("today", "bukas"): the video is watched later, so the page writes the date.
    A source's own words are left alone: the quote and label fields, and anything in quote marks (text_problems
    holds those to the dossier word for word)."""
    from ...relative_day import problems as relative

    out: Found = []
    for s in plan.scenes:
        for name, t in shown(s):
            if name in LABELS:
                continue
            rest = re.sub('["\u201c][^"\u201d]*["\u201d]', " ", " ".join(t.split()))
            out += [(s.scene, f"{s.kind}: {name} {t!r} has {p}") for p in relative(rest)]
    return out


def source_problems(plan: MixedPlan, pages: list[Page], dossier: str, catalogue: dict[str, dict]) -> Found:
    """How source text may be used. layout.py and qc.py check where it is, and human_checks lists what only a person
    can judge."""
    out: Found = []
    flat = " ".join(re.sub("[“”]", '"', dossier).split()).lower()
    quoted = re.findall(r'"([^"]+)"', flat)
    for s in plan.scenes:
        say = lambda msg: out.append((s.scene, f"{s.kind}: {msg}"))  # noqa: B023,E731
        if s.kind == "headline":
            text = " ".join(s.text.split()).lower().strip('"“”?!. ')
            if FIGURE.search(s.text):
                say("cut-out letters never show a figure; use a number page, which keeps it with its meaning and label")
            if len(text.split()) >= 3 and any(text in q for q in quoted):
                say("cut-out letters never show a source's own words; use a document page")
        if s.kind in ("number", "waffle") and s.text_word:
            say("a figure and what it means always appear together, so leave text_word empty")
        own = [it for it in s.items if it.source.strip() or it.to.strip()]
        if own and s.kind != "compare":
            say("only a comparison's items have their own source; use the page's source")
        elif own:
            if len(own) < len(s.items) or any(not it.source.strip() for it in s.items):
                say("every source that is compared needs its own label")
            if s.source.strip():
                say("a comparison of sources has one label on each card and none under them")
            for n, it in enumerate(s.items, 1):
                if it.act or it.art.name or it.value or it.note or it.mark:
                    say(f"item {n}: cards that compare sources hold only their words and labels, so neither looks like "
                        f"the winner")
        if not sourced(s):
            continue
        if s.kind in ("headline", "skit", "peak", "chapter"):
            say("this kind of page cannot show source text; use a document, number, chart or comparison page")
        if s.place.name:
            say("source text goes on plain paper, so this page cannot have a place")
        if not plain_page(marked("paper.page", {"colour": s.bg, "news": False}, catalogue)):
            say(f"{s.bg} paper without newsprint is not known to be plain, so no source card can go on it")
        for p in s.cast:
            pose = next((x.value for x in p.look if x.key == "pose"), "rest")
            if pose in ("point", "hold", "raise"):
                say(f"{p.who}'s pose {pose!r} could seem to point at or present the source; use rest or think")
            if p.says:
                say(f"{p.who}'s question could seem to come from the source; ask it on another page")
        for m in s.marks:
            at = s.quote.find(m.text)
            ends = s.quote[max(0, at - 1):at] + s.quote[at + len(m.text):at + len(m.text) + 1] if at >= 0 else ""
            if re.search(r"\w", ends) or m.text != m.text.strip():
                say(f"the highlight {m.text!r} must start and end with whole words")
    for p in pages:
        s = p.spec
        if not sourced(s):
            continue
        start, end = p.t0 + (TURN / 2 if p.t0 > 0 else 0), p.end - (p.out / 2 + LEAVE if p.out else 0)
        cards = [(" ".join([s.quote, s.source, s.to, s.text if s.kind == "number" else ""]), start)]
        if s.kind == "compare" and any(it.source for it in s.items):
            cards = [(" ".join([it.text, it.source, it.to]), max(start, p.cues.get(f"item{i}", 0) + 0.2))
                     for i, it in enumerate(s.items)]
        for words, seen in cards:
            need = max(1.2, READ * len(words.split()))
            if end - seen < need:
                out.append((s.scene, f"{s.kind}: a source card with {len(words.split())} words is whole and still for "
                                     f"{end - seen:.1f} s; it needs {need:.1f} s, so use fewer words or a longer page"))
    return out


def human_checks(plan: MixedPlan, catalogue: dict[str, dict]) -> dict[int, list[str]]:
    """What code cannot judge. Every one of these needs the final reviewer, and none counts as checked."""
    out: dict[int, list[str]] = {}
    last = None
    for s in plan.scenes:
        ask = out.setdefault(s.scene, []).append
        arts = [it.art for it in s.items if it.art.name]
        if sourced(s):
            if s.cast:
                ask(f"{s.kind}: does {' or '.join(p.who for p in s.cast)} seem to speak for, agree with or react "
                    f"against the source?")
            if arts:
                ask(f"{s.kind}: does {', '.join(a.name for a in arts)} act out a check, approval, refusal, payment or "
                    f"result that the source does not support?")
            if last is not None:
                ask(f"{s.kind}: after the source on script scene {last.scene}, could this one seem to overrule, update "
                    f"or explain it?")
            if s.kind == "compare":
                ask("compare: does either source seem more important, newer or right?")
            last = s
        for a in arts:
            got = marked(a.name, {p.key: p.value for p in a.params}, catalogue)
            if got is None or "money" in got:
                ask(f"{s.kind}: is {a.name} needed here, and not money or an amount used as decoration?")
        if any(x.key == "work" and x.value != "none" for p in s.cast for x in p.look):
            ask(f"{s.kind}: is anyone's job or authority shown only by a lanyard, name tag or clothes?")
        if any(p.says for p in s.cast) or s.kind in ("skit", "metaphor"):
            ask(f"{s.kind}: does the drawing tell a story or make a claim that the script does not?")
    return {k: v for k, v in out.items() if v}


def shape_problems(plan: MixedPlan, vertical: bool) -> Found:
    """Each page holds what its kind needs, people stay the same people, and outside pictures carry a credit."""
    out: Found = []
    looks: dict[str, list] = {}
    for s in plan.scenes:
        rule = RULES[s.kind]
        say = lambda msg: out.append((s.scene, f"{s.kind}: {msg}"))  # noqa: B023,E731
        if s.kind == "chapter" and vertical:
            say("chapter cards are long-form only")
        for name, (lo, hi) in (("cast", rule.cast), ("items", rule.items)):
            n = len(getattr(s, name))
            if not lo <= n <= hi:
                say(f"{n} {name}; it takes {lo} to {hi}" if lo != hi else f"{n} {name}; it takes exactly {lo}")
        for f in rule.need:
            if not getattr(s, f).strip():
                say(f"{f} is missing")
        for n, it in enumerate(s.items, 1):
            for f in rule.item_need:
                if not (it.art.name if f == "art" else getattr(it, f)).strip():
                    say(f"item {n} has no {f}")
            if not (it.text or it.art.name):
                say(f"item {n} is empty")
            if n > 1 and not it.at_word.strip():
                say(f"item {n} has no cue word; only a first item may be there from the start")
            if it.act and not it.art.name:
                say(f"item {n} has an action but no art to do it")
            if it.outside and not it.credit.strip():
                say(f"item {n} was not drawn by the art library and has no credit")
        if s.kind == "document" and s.cast and s.items:
            say("there is room for a person or a thing beside the source, not both")
        if s.kind == "headline" and not (s.cast or s.items):
            say("add a person or a thing, so it is a scene and not a title card")
        if s.key.strip() and " ".join(key_words(s)[1].split()).lower() == " ".join(s.text.split()).lower() != \
                " ".join(s.key.split()).lower():
            say(f"the key words {s.key!r} are not in the text {s.text!r}")
        if s.kind == "metaphor" and s.items and not s.items[0].art.name:
            say("item 1 is the object the metaphor is about, so it needs art")
        for p in s.cast:
            if not p.moods or p.moods[0].at_word.strip():
                say(f"{p.who} needs an opening face with no cue word")
            look = sorted((x.key, x.value) for x in p.look if x.key not in POSING)
            if looks.setdefault(p.who, look) != look:
                say(f"{p.who} is drawn differently from the first time")
        if len({p.who for p in s.cast}) < len(s.cast):
            say("the same person is in the scene twice")
    return out


def text_problems(plan: MixedPlan, dossier: str) -> Found:
    """Dashes, and quotes that are not word for word in the dossier. (Fitting is checked in layout.py.)"""
    flat = lambda t: " ".join(re.sub("[“”]", '"', t).replace("’", "'").split())  # noqa: E731
    book, out = flat(dossier), []
    for s in plan.scenes:
        out += [(s.scene, f"{s.kind}: {name} has an em or en dash: {t!r}") for name, t in shown(s)
                if any(d in t for d in DASHES)]
        quotes = [s.quote] if s.quote.strip() else []
        quotes += [q for name, t in shown(s) if name != "quote" for q in re.findall(r'"([^"]+)"', flat(t))]
        out += [(s.scene, f"{s.kind}: this quote is not word for word in the dossier: {q!r}") for q in quotes
                if flat(q).strip('" ') not in book]
        at = 0
        for m in s.marks:
            at = s.quote.find(m.text, at) if m.text else -1
            if at < 0:
                out.append((s.scene, f"{s.kind}: the highlight {m.text!r} is not in the quote, or is out of order"))
                break
            at += len(m.text)
    return out


NUMBER_WORDS = {w: n for n, ws in enumerate((
    "one isa isang", "two dalawa dalawang", "three tatlo tatlong", "four apat", "five lima limang", "six anim",
    "seven pito pitong", "eight walo walong", "nine siyam", "ten sampu sampung"), 1) for w in ws.split()}


# a scale word may follow a space, but a one- or two-letter scale must touch its number: atlas_plan.NUM reads the
# dossier line "A 120, B 60" as 120 billion
FIGURE = re.compile(r"(\d+(?:,\d{3})*(?:\.\d+)?)(?:\s*(%|percent|" + "|".join(k for k in SCALES if len(k) > 2)
                    + r")|(" + "|".join(k for k in ("bn", *SCALES) if len(k) < 3) + r")(?![a-z]))?", re.I)


def figures(text: str) -> list[float]:
    """Every number in the words, with its scale: "₱42.3B" and "42.3 bilyon" are both 4.23e10; "tatlong" is 3."""
    out = [float(m.group(1).replace(",", "")) * SCALES.get((m.group(2) or m.group(3) or "").lower(), 1.0)
           for m in FIGURE.finditer(text.replace("-", " "))]
    return out + [float(NUMBER_WORDS[w]) for w in re.findall(r"[a-z]+", text.lower()) if w in NUMBER_WORDS]


def _digits(text: str) -> list[tuple[str, float]]:
    return [(m.group(0).strip(), figures(m.group(0))[0]) for m in FIGURE.finditer(text.replace("-", " "))]


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(abs(a), abs(b), 1.0)


def number_problems(plan: MixedPlan, script, words: list[dict], starts: list[float], total: float,
                    dossier: str) -> Found:
    """Every figure on screen must be said in its script scene. A chart or timeline label may come from the dossier
    instead, because a chart plots more points than the narrator reads out. Source labels and quotes are exempt."""
    bounds, out = [*starts, total + 1], []
    heard = {sc.id: figures(" ".join(w["w"] for w in words if a - 1e-6 <= w["t0"] < b - 1e-6))
             for sc, a, b in zip(script.scenes, bounds, bounds[1:])}
    book = figures(dossier)
    for s in plan.scenes:
        for name, t in shown(s):
            if name in LABELS:
                continue
            ok = list(heard.get(s.scene, []))
            if s.kind in (*CHARTS, "timeline") and name.startswith("item"):
                ok += book
            out += [(s.scene, f"{s.kind}: {name} shows {said!r}, but the narration of this script scene does not say "
                              f"that number") for said, v in _digits(t) if not any(_same(v, x) for x in ok)]
    return out


def share(text: str) -> float | None:
    """The part of a whole a figure names: "28%" is 0.28, and "3/10", "3 in 10" and "3 sa 10" are 0.3."""
    m = re.search(r"(\d+)\s*(?:/|in|sa|of|out of)\s*(\d+)", text, re.I)
    if m:
        return int(m.group(1)) / int(m.group(2)) if int(m.group(2)) else None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:%|percent)", text, re.I)
    return float(m.group(1)) / 100 if m else None


def value(text: str) -> float | None:
    got = _digits(text)
    return got[0][1] if len(got) == 1 else None


def unit(text: str) -> str:
    """What a figure counts, without its size: "₱42.3B" and "₱900M" are both "₱"."""
    rest = re.sub(r"[\d.,\s]", "", text).lower()
    return re.sub("|".join(sorted((f"{k}$" for k in SCALES), key=len, reverse=True)), "", rest)


def chart_figures(plan: MixedPlan) -> Found:
    """Charts that cannot be drawn from their own printed figures, or that mix units."""
    out: Found = []
    for s in plan.scenes:
        if s.kind in CHARTS:
            vals = [value(it.value) for it in s.items]
            if any(v is None for v in vals):
                out.append((s.scene, f"{s.kind}: every value must be one printed figure, got "
                                     f"{[it.value for it in s.items]}"))
                continue
            if min(vals, default=0) < 0 or not any(vals) or any("-" in it.value for it in s.items):
                out.append((s.scene, f"{s.kind}: the values must be zero or more, and not all zero"))
            if len({unit(it.value) for it in s.items}) > 1:
                out.append((s.scene, f"{s.kind}: the values mix units: {[it.value for it in s.items]}"))
            years = [int(it.text) for it in s.items if re.fullmatch(r"\d{4}", it.text)]
            if s.kind == "line" and years != sorted(set(years)):
                out.append((s.scene, "line: the years are not in order"))
            # the same check the Atlas charts use, on what will be drawn
            drawn = {"k": "barchart", "t0": 0.0, "items": [{"value": it.value, "num": v}
                                                          for it, v in zip(s.items, vals)]}
            if not any(re.search("(milyon|bilyon|trilyon)", it.value, re.I) for it in s.items):
                out += [(s.scene, p.replace("barchart at 0.0 s", s.kind)) for p in chart_problems([drawn])]
        if s.kind == "waffle":
            part = share(s.big)
            if part is None or not 0 <= part <= 1:
                out.append((s.scene, f"waffle: {s.big!r} is not a part of a whole from 0 to 100%, such as 28% or "
                                     f"3 in 10"))
    return out


def still_problems(pages: list[Page], total: float, vertical: bool) -> Found:
    out: Found = []
    times = [*changes(pages), total]
    for a, b in zip(times, times[1:]):
        if b - a > MAX_STILL[vertical] + 1e-6:
            page = next(p for p in reversed(pages) if p.t0 <= a + 1e-6)
            out.append((page.spec.scene, f"nothing new appears from {a:.1f} to {b:.1f} s ({b - a:.1f} s); add a "
                                         f"reveal, a face change or a page at least every "
                                         f"{MAX_STILL[vertical]:.0f} s"))
    return out


def pace_problems(pages: list[Page]) -> Found:
    """One idea at a time: two things must not land almost together on one page."""
    out: Found = []
    for p in pages:
        lands = sorted((t, k) for k, t in p.cues.items() if k.startswith(("item", "text", "big")))
        out += [(p.spec.scene, f"{p.kind}: {k1} and {k2} land {b - a:.2f} s apart; put them on words at least "
                               f"0.3 s apart")
                for (a, k1), (b, k2) in zip(lands, lands[1:]) if b - a < 0.3 - 1e-6]
        if p.kind == "peak" and p.cues.get("text", p.t1) < p.t0 + BUILD_UP:
            out.append((p.spec.scene, f"peak: its word is spoken {p.cues['text'] - p.t0:.1f} s after the page appears; "
                                      f"the cover needs at least {BUILD_UP} s before it, so use a later word"))
    return out


def review_problems(pages: list[Page], script, starts: list[float], total: float) -> Found:
    """The frame the reviewers look at must not be in the middle of a page turn, and must show something."""
    out: Found = []
    for sc, t in zip(script.scenes, review_times(starts, total)):
        page = next(p for p in reversed(pages) if p.t0 <= t + 1e-6)
        near = [p for p in pages[1:] if p.card is None and abs(p.t0 - t) < TURN / 2 + LEAVE + 0.02]
        if near:
            out.append((sc.id, f"a page turns at {near[0].t0:.2f} s, just as the reviewers look ({t:.2f} s); start "
                               f"that page on another word"))
        elif page.kind == "peak" and -0.02 < t - page.cues.get("text", 1e9) < TEAR:
            out.append((sc.id, f"peak: the cover tears at {page.cues['text']:.2f} s, just as the reviewers look "
                               f"({t:.2f} s); use another word"))
        elif page.card is None and not has_content(page, t):
            out.append((sc.id, f"{page.kind}: nothing but paper is on screen when the reviewers look ({t:.2f} s); "
                               f"bring the first reveal forward"))
    return out


def has_content(page: Page, t: float) -> bool:
    s = page.spec
    # a document's quote, a peak's cover, a checklist's title and a chart's title are there from the start
    up = bool(s.cast) or s.kind in ("document", "peak") or bool(s.text and page.cues.get("text", 0) <= t)
    return up or any(page.cues.get(f"item{i}", 0) <= t for i in range(len(s.items)))


def variety_problems(plan: MixedPlan, vertical: bool) -> Found:
    out: Found = []
    body = [s for s in plan.scenes if s.kind != "chapter"]
    for a, b in zip(body, body[1:]):
        if a.kind == b.kind and not (a.kind == "document" and a.source == b.source):
            out.append((b.scene, f"{b.kind} comes twice in a row; use another kind here"))
        if a.place.name and a.place.name == b.place.name:
            out.append((b.scene, f"{b.place.name} comes twice in a row; use another place here, or none"))
    kinds = {s.kind for s in body}
    if vertical and len(kinds) < 4 and body:
        out.append((body[len(body) // 2].scene, f"only {len(kinds)} kinds of scene ({', '.join(sorted(kinds))}); a "
                                                f"vertical needs at least 4"))
    return out


def signature(plan: MixedPlan) -> dict[str, list]:
    """What later videos are compared with: the order of kinds, people (by look), backgrounds and places."""
    cast = {p.who: sorted([x.key, x.value] for x in p.look if x.key not in POSING) for s in plan.scenes for p in s.cast}
    return {"kinds": [s.kind for s in plan.scenes], "cast": list(cast.values()), "bgs": [s.bg for s in plan.scenes],
            "places": [s.place.name for s in plan.scenes if s.place.name],
            "layouts": [f"{s.kind}/{s.layout}" for s in plan.scenes if s.layout]}


def history_problems(plan: MixedPlan, recent: list[dict]) -> Found:
    """`recent` holds the signatures of earlier videos, newest last."""
    mine, out = signature(plan), []
    if not plan.scenes:
        return out
    names = {"kinds": "order of scene kinds", "cast": "cast", "bgs": "order of backgrounds",
             "places": "order of places", "layouts": "order of layouts"}
    first_cast = next((s.scene for s in plan.scenes if s.cast), plan.scenes[0].scene)
    for key, name in names.items():
        if mine[key] and any(old.get(key) == mine[key] for old in recent[-HISTORY:]):
            at = first_cast if key == "cast" else next(s.scene for s in plan.scenes if s.place.name) \
                if key == "places" else plan.scenes[len(plan.scenes) // 2].scene
            out.append((at, f"the {name} is the same as in one of the last {HISTORY} videos; change it here"))
    return out


FIRST_PERSON = re.compile(r"\b(i|i'm|i've|my|me|mine|ako|ko|akin|akong|kong|kami|namin|amin)\b", re.I)
WINNING = re.compile(r"\b(wins?|won|beats?|beaten|defeat\w*|victory|losers?|gotcha|busted|panalo|talo|natalo|tinalo|"
                     r"sumuko)\b", re.I)
GLAD, DOWN = {"glee", "smirk"}, {"shock", "done", "worried", "angry"}


def staging_problems(pages: list[Page]) -> Found:
    """Structural signs of an invented experience, or of a person staged as beating someone or something. This reads
    faces, marks, actions and a short word list. It cannot judge what a drawing means, a story told only in pictures,
    a claim without these words, or the narration."""
    out: Found = []
    for p in pages:
        s = p.spec
        if not s.cast:
            continue
        for who in s.cast:
            if who.says and not who.says.rstrip().endswith("?"):
                out.append((s.scene, f"{who.who} says {who.says!r}; people on screen may only ask a question"))
        for name, t in shown(s):
            if name in LABELS:
                continue
            if FIRST_PERSON.search(t):
                out.append((s.scene, f"{name} {t!r} is in the first person, which makes it an invented experience"))
            if WINNING.search(t):
                out.append((s.scene, f"{name} {t!r} beside a person reads as beating someone"))
        for t in [p.t0, *sorted(p.cues.values())]:
            faces = {who.moods[max(m for m in range(len(who.moods)) if m == 0 or p.cues.get(f"mood{c}.{m}", 1e9) <= t)
                               ].mood for c, who in enumerate(s.cast) if who.moods}
            hit = [it for i, it in enumerate(s.items) if it.mark == "x" or it.act in ("sink", "shake")
                   and p.cues.get(f"act{i}", 1e9) <= t]
            if faces & GLAD and (faces & DOWN or hit):
                out.append((s.scene, f"{s.kind}: a {'/'.join(sorted(faces & GLAD))} face beside "
                                     f"{'an unhappy person' if faces & DOWN else 'something failing'} looks like a win "
                                     f"over it; use a kind or hopeful face"))
                break
    return out


def convert(art: Art, catalogue: dict[str, dict]) -> dict:
    """Catalogue params from the plan's text values. Raises ValueError for a name, key or value the catalogue does not
    have, naming what it does have."""
    if art.name not in catalogue:
        raise ValueError(f"there is no drawing called {art.name!r}")
    allowed, out = catalogue[art.name]["params"], {}
    for p in art.params:
        if p.key not in allowed:
            raise ValueError(f"{art.name} has no setting {p.key!r}; it has {sorted(allowed)}")
        want = allowed[p.key]
        if isinstance(want, (list, tuple)):
            hit = [v for v in want if str(v).lower() == p.value.lower()]
            if not hit:
                raise ValueError(f"{art.name} {p.key} cannot be {p.value!r}; choose from {sorted(map(str, want))}")
            out[p.key] = hit[0]
        elif want["type"] == "int":
            low, high = want["min"], want["max"]
            if not re.fullmatch(r"-?\d{1,6}", p.value) or not low <= int(p.value) <= high:
                raise ValueError(f"{art.name} {p.key} must be a whole number from {low} to {high}, not {p.value!r}")
            out[p.key] = int(p.value)
        else:
            if not 0 < len(p.value.strip()) <= want["max"]:
                raise ValueError(f"{art.name} {p.key} must be 1 to {want['max']} characters, not {p.value!r}")
            out[p.key] = p.value
    return out


def refused(name: str, params: dict, catalogue: dict[str, dict]) -> str:
    """Why the catalogue refuses these settings together, or "". It reads the catalogue's own list and counts its
    defaults, as the library does."""
    entry = catalogue[name]
    full = {**entry.get("defaults", {}), **params}
    for rule in entry.get("blocked", []):
        if all(k in full and full[k] in values for k, values in rule["when"].items()):
            pair = ", ".join(f"{k} {str(full[k])!r}" for k in rule["when"])
            return f"{name} cannot have {pair} together: {rule['why']}"
    return ""


MARKS = frozenset(("source_card", "source_label", "source_page", "decoration", "money", "id_tag"))


def clean_marks(names) -> set[str] | None:
    """These marks as a set, or None if they are missing or broken: the wrong type, a name that is not a mark, one
    given twice, or a source mark beside any other mark."""
    if not isinstance(names, (list, tuple)) or not all(isinstance(m, str) and m in MARKS for m in names):
        return None
    out = set(names)
    broken = len(out) < len(names) or len(out) > 1 and any(m.startswith("source_") for m in out)
    return None if broken else out


def plain_page(names: set[str] | None) -> bool:
    """Whether a page may be behind a source card or label. It must be checked and plain. Source text straight on
    the page would need a `source_page`, but no layout puts it there. Compared sources share one page, so one
    colour."""
    return names is not None and names <= {"source_page"}


def _fits(rule, value) -> bool:
    """Whether a catalogue rule (a list of choices, or the limits of a number or text) allows this value."""
    if isinstance(rule, (list, tuple)):
        return any(value == v and type(value) is type(v) for v in rule)
    if not isinstance(rule, dict):
        return False
    if rule.get("type") == "int":
        return type(value) is int and rule["min"] <= value <= rule["max"]
    if rule.get("type") == "each":                        # one choice for each character that is drawn
        return isinstance(value, str) and bool(value.split()) and all(_fits(rule["values"], v) for v in value.split())
    return rule.get("type") == "text" and isinstance(value, str) and 0 < len(value) <= rule["max"]


def allows(entry: dict, key: str, value) -> bool:
    """Whether the catalogue has this setting with this value: one a plan can ask for, or one only the seed picks."""
    picked = (entry.get("picks") or {}).get(key) or {}
    return any(_fits(rule, value) for rule in ((entry.get("params") or {}).get(key), picked.get("values")))


def marked(name: str, params: dict, catalogue: dict[str, dict]) -> set[str] | None:
    """What the catalogue says a drawing with these settings is, such as "decoration" or "money". Every rule whose
    settings all match counts, defaults filled in, and an empty rule always matches. None means unknown: never safe
    with source text, and never known to have no money or name tag."""
    entry = catalogue.get(name)
    rules = entry.get("marks") if isinstance(entry, dict) else None
    if not isinstance(rules, (list, tuple)):
        return None
    full, out = {**(entry.get("defaults") or {}), **params}, set()
    known = {*(entry.get("params") or {}), *(entry.get("picks") or {})}
    if not all(allows(entry, k, v) for k, v in full.items()):
        return None                                       # settings the catalogue does not have
    for rule in rules:                                    # one broken rule makes them all unknown
        when, names = (rule.get("when"), rule.get("marks")) if isinstance(rule, dict) else (None, None)
        if clean_marks(names) is None or not isinstance(when, dict) or not all(
                k in known and isinstance(v, (list, tuple)) and v for k, v in when.items()):
            return None
        if all(k in full and full[k] in values for k, values in when.items()):
            out |= set(names)
    return clean_marks(sorted(out))


def art_problems(plan: MixedPlan, catalogue: dict[str, dict]) -> Found:
    """Every drawing the catalogue does not have, or refuses to draw as asked. Nothing is drawn to find out."""
    out: Found = []
    colours = catalogue["paper.page"]["params"]["colour"]
    for s in plan.scenes:
        if s.bg not in colours:
            out.append((s.scene, f"{s.kind}: there is no {s.bg!r} page; choose from {colours}"))
        if s.place.name and not s.place.name.startswith("place."):
            out.append((s.scene, f"{s.kind}: {s.place.name!r} is not a place"))
        # pages, furniture and papers are the layout's own, and a face or a place is never an item
        out += [(s.scene, f"{s.kind}: {it.art.name!r} cannot be an item; use a drawing whose name starts with prop.")
                for it in s.items if it.art.name and not it.art.name.startswith("prop.")]
        arts = [it.art for it in s.items if it.art.name] + ([s.place] if s.place.name else [])
        arts += [Art(name="person", params=[*p.look, Param(key="mood", value=m.mood)]) for p in s.cast
                 for m in p.moods]
        # settings the layout or the plan's own fields decide: one given here would be ignored
        own = [(p.who, k, why) for p in s.cast for k, why in (
            ("body", "the layout decides how much of the body shows"), ("mood", "faces go in `moods`"))
            if any(x.key == k for x in p.look)]
        own += [(s.place.name, "shape", "it always matches the video")] if any(
            x.key == "shape" for x in s.place.params) else []
        out += [(s.scene, f"{s.kind}: leave {k!r} out of {name}'s settings; {why}") for name, k, why in own]
        for art in arts:
            try:
                params = convert(art, catalogue)
                if art.name == "person":
                    params["body"] = "desk"               # what parts.py draws, except in a wide view
                if why := refused(art.name, params, catalogue):
                    raise ValueError(why)
                got = marked(art.name, params, catalogue)
                shows = {"money", "id_tag"} & (got if got is not None else {"money", "id_tag"})
                if shows - set(s.allow):
                    raise ValueError(f"{art.name} {'may show' if got is None else 'shows'} "
                                     f"{' and '.join(sorted(shows - set(s.allow)))}, which this page's `allow` does "
                                     f"not list")
            except ValueError as e:
                out.append((s.scene, f"{s.kind}: {e}"))
    return out


def problems(plan: MixedPlan, script, words: list[dict], starts: list[float], total: float, size: tuple[int, int],
             item_id: str, dossier: str, catalogue: dict[str, dict], work: Path, hook: str,
             recent: list[dict] | tuple = (), cards: list[dict] | tuple = (),
             cleared: list[str] | tuple = (), days: bool = True) -> dict[int, list[str]]:
    """Every check that needs no browser. Art the catalogue refuses is found first, before anything is drawn. Layout
    (does all the text fit its paper, does anything touch) is then tried for real, with the real fonts, the real
    drawings and the layouts saved by layout.direct. The drawings are kept in `work` and build() uses them again, so
    give it the same folder. `hook` is the approved on-screen hook, which is always in English,
    and `cleared` holds the fingerprints of pages an independent reviewer has cleared."""
    from . import layout

    vertical = size[1] > size[0]
    pages, found = timeline(plan, script, words, starts, total, cards, vertical)
    # a page with one of these problems cannot be laid out until it is fixed, and nothing is drawn for it
    first = (shape_problems(plan, vertical) + art_problems(plan, catalogue) + text_problems(plan, dossier)
             + chart_figures(plan))
    found += (first + hook_problems(plan, pages, hook)
              + language_problems(plan, dossier) + (day_problems(plan) if days else [])
              + source_problems(plan, pages, dossier, catalogue)
              + face_problems(plan, script, cleared)
              + number_problems(plan, script, words, starts, total, dossier)
              + variety_problems(plan, vertical) + history_problems(plan, list(recent)))
    if pages:
        found += (still_problems(pages, total, vertical) + pace_problems(pages) + staging_problems(pages)
                  + review_problems(pages, script, starts, total)
                  + layout.fit_problems(pages, size, item_id, layout.library_artist(work),
                                        {sid for sid, _ in first}))
    by: dict[int, list[str]] = {}
    for sid, msg in found:
        if msg not in by.setdefault(sid, []):
            by[sid].append(msg)
    return by
