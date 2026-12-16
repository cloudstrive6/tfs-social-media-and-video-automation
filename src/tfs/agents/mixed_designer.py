"""Scene designer for the mixed format: turns a fact-checked script into a plan that passes every check.

`design` works like this:
1. The designer plans the film, one part at a time when it is long.
2. Code checks the whole plan. Once that finds nothing, a separate checker, who never sees the designer's ideas,
   answers fixed questions about facts, fairness and safety. It also judges every moment of the film: what the
   picture suggests together with the words spoken then. A problem, or "unsure", counts as a failed check.
3. Only the flagged script scenes are planned again, at most ASKS times. All others keep their pages exactly.
   Anything still wrong raises DesignError. No check is ever loosened, and there is no other format to fall back on.
4. The checker's notes on craft get one re-plan. It is used only if it passes every check, and the checker again.

Progress is saved before and after every model call, so a deferred run carries on where it stopped. A question the
checker has answered is never asked again, so a plan cannot pass by being asked about twice. Changing
the pages, words, times, art, layout or film code makes it a new question, so any change that could alter what a
picture means is checked again. All calls for one item
count towards one limit (CALLS), across runs and fix rounds. Errors from a call pass through unchanged and are not
retried, except in step 4, where a failed call keeps the plan that has already passed.

The caller chooses where the plan is saved (`saved`), which must not be in work/, because work/ is not kept. `recent`
must be the same list every time one item is designed: the caller builds it once, from finished or published items
only, oldest first, and saves it with the item. Nothing here reads a database.

A checked plan does not prove that the finished pictures are right. `Saved.handover` lists every moment to compare with
the final frames, in its own check after rendering.
"""
from __future__ import annotations

import calendar
import hashlib
import inspect
import itertools
import json
import logging
import os
import re
import subprocess
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Literal, TypeVar

from pydantic import BaseModel, ConfigDict, ValidationError

from .. import llm
from ..config import ROOT, load_prompt, style_bible
from ..media import atlas_plan
from ..media.mixed import layout as L
from ..media.mixed import library
from ..media.mixed import plan as P
from ..models import Script

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
Found = dict[int, list[str]]                  # script scene id -> what to fix

DESIGNER, CHECKER = "mixed_designer", "mixed_plan_checker"
ASKS = 4                                      # times flagged scenes are planned again (was 2; Grok/Codex relay needs more room, 2026-12-10)
CALLS = {True: 24, False: 60}                 # the most model calls for one item, ever: vertical, long-form
PART_S, REVIEW_S = 150.0, 300.0               # about the most film, in seconds, that one call designs or checks
JUST_BEFORE = 1.5                             # seconds of words before a picture, which can change its meaning
MAX_PAGE = 30.0                               # seconds one long-form page may stay up
AHEAD = 0.5                                   # seconds a figure may appear before its first word
WHOLE_DOSSIER, FACTS = 8000, 6                # a dossier up to this many characters goes in whole; else lines per scene
LAYOUT_SETS = {"shape", "body", "mood"}       # decided by the layout or by other fields, so they are not offered
PAID = re.compile(r"ANTHROPIC_(API_KEY|AUTH_TOKEN|BASE_URL)|CLAUDE_CODE_USE_\w+")

MUST = {"claim": "it says or shows more than the dossier", "condition": "a condition is missing or separated",
        "source": "a source or date is missing, wrong or separated", "misleading": "the picture misleads",
        "unfair": "it is unfair", "unsafe": "it is not safe to show"}
STORY = ("opening", "peak", "close", "dull", "recent")
NOTHING = {"", "none", "none.", "n/a", "na", "no", "ok", "-", "no problem", "no problem.", "no problems", "nothing"}

BAIT = re.compile(r"\b(share this|tag (a|an|your|someone)|follow (us|me|for|this)|comment (below|down|your|if)|"
                  r"like and|subscribe|link in bio)\b", re.I)
POLITICS = re.compile(r"\b(party|partido|party-list|election|eleksyon|halalan|campaign|kampanya|candidate|kandidato|"
                      r"politician|politiko|ballot|balota|senator|senador|congress\w*|kongres\w*|mayor|governor|"
                      r"gobernador|president|presidente|pangulo|vot(?:e|es|ed|er|ers|ing)|boto|bumoto|botante)\b", re.I)
# words that make a rule conditional: a quote may not leave one out of its own sentence
LIMITS = re.compile(r"\b(if|unless|except|provided|subject to|only|but|however|until|up to|where|when|kung|maliban|"
                    r"basta|hangga't)\b", re.I)
# a highlight may not drop one of these from its sentence, because the words would mean something else on their own
KEEP = re.compile(LIMITS.pattern + r"|\b(not|no|never|without|cannot|hindi|wala|walang|huwag)\b", re.I)
# where plan.py's MOCKING faces are never allowed. Anywhere else, the checker must clear that exact scene
OFFICIALS = {("work", "judge"), ("work", "lawmaker"), ("work", "police"), ("clothes", "uniform"), ("clothes", "robe")}
PUBLIC_PLACE = re.compile(r"\b(court\w*|session hall|public building|city hall|service hall)\b", re.I)
OFFICE = re.compile(POLITICS.pattern + r"|\b(government|gobyerno|agency|ahensya|department|kagawaran|court|korte|"
                    r"police|pulis|barangay|munisipyo|city hall|official|opisyal|senado|senate|kamara|"
                    r"house of representatives)\b", re.I)
ACRONYM = re.compile(r"\b[A-Z]{3,}\b")        # an agency in the narration; words on screen are often all capitals
MONTHS = {m.lower() for m in (*calendar.month_name, *calendar.month_abbr, "sept") if m}
LABEL_WORDS = MONTHS | {"the", "and", "for", "from", "with", "dated", "sample", "example"}


# ---------------------------------------------------------------- errors
class DesignError(RuntimeError):
    """The design stopped. `problems` lists what is wrong by script scene, when it is about the plan."""

    def __init__(self, message: str, problems: Found | None = None):
        self.problems = problems or {}
        lines = [f"scene {sid}: {p}" for sid, ps in self.problems.items() for p in ps]
        super().__init__("\n- ".join([message, *lines]))


class NotReady(DesignError):
    """Something the design needs is missing. Nothing was asked of a model."""


class ReviewIncomplete(DesignError):
    """The checker did not answer every question, so it proves nothing."""


class CallLimit(DesignError):
    """This item has used all its model calls."""


# ---------------------------------------------------------------- what the models return, and what is saved
class Reason(BaseModel):
    """Why something marked `money` or `id_tag` is on a page. A lanyard never proves a job, authority or identity."""
    name: str                     # the drawing's name, or the person's `who`
    mark: Literal["money", "id_tag"]
    words: str                    # exact words from this scene's narration that call for it
    why: str                      # what it helps the viewer understand


class Page(P.MixedScene):
    reasons: list[Reason] = []    # one for each thing marked money or id_tag; both, if its marks are unknown


def plain(scenes: Iterable[P.MixedScene]) -> list[P.MixedScene]:
    """These pages as plan.py knows them. It names each exact page by its fields, so ours may not be included."""
    return [P.MixedScene(**{k: getattr(s, k) for k in P.MixedScene.model_fields}) for s in scenes]


class Beat(BaseModel):
    idea: str                     # what the picture adds, and on which word; only the designer sees it
    page: Page


class Design(BaseModel):
    story: str                    # the visual thread for the whole film
    beats: list[Beat]


class SceneCheck(BaseModel):      # every field must be given; "" means no problem
    scene: int
    sees: str
    basis: str
    claim: str
    condition: str
    source: str
    misleading: str
    unfair: str
    unsafe: str
    teasing: Literal["none", "clear", "problem", "unsure"]    # every mocking or teasing face, pose or prop face
    teasing_why: str
    idea: str


class StoryNote(BaseModel):
    check: Literal["opening", "peak", "close", "dull", "recent"]
    scene: int                    # 0 when there is no note
    note: str


class MomentCheck(BaseModel):     # one picture, judged with the words spoken while it is up
    id: str
    suggests: str                 # what the picture and those words suggest together
    verdict: Literal["supported", "problem", "unsure"]
    why: str                      # "" only when supported


class PlanReview(BaseModel):
    scenes: list[SceneCheck]
    moments: list[MomentCheck]
    story: list[StoryNote]


class Saved(BaseModel):
    """Everything kept about one item's design. Only a `done` plan may be drawn."""
    model_config = ConfigDict(extra="forbid")
    format: Literal[1] = 1
    item: str
    calls: int = 0
    script: str = ""                          # which script these pages are for
    key: str = ""                             # plan_key
    story: str = ""
    scenes: list[Page] = []
    todo: Found = {}                          # scenes still to plan, with what was wrong with them
    asks: int = 0
    notes: str = ""                           # which review-team notes these pages answer
    rejected: dict[int, list[str]] = {}       # pages that were turned down; they may never come back
    reviews: dict[str, PlanReview] = {}       # the checker's answers, by question
    polished: bool = False
    done: bool = False
    signature: dict = {}                      # what later videos are compared with, `used` art included
    made_with: dict[str, dict[str, str]] = {}
    cleared: list[str] = []                   # plan.py's marks for the exact teasing pages the checker cleared
    handover: dict = {}                       # for the fact check and the check of the final frames


def _sha(*parts: object) -> str:
    text = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load(path: Path, item_id: str) -> Saved:
    """The saved design. A missing one starts new. So does a damaged, unknown or foreign one, but it keeps any call
    count that can still be read."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if raw["sha"] != _sha(raw["saved"]):
            raise ValueError("it was changed or cut off")
        state = Saved.model_validate(raw["saved"])
        if state.item != item_id:
            raise ValueError("it belongs to another item")
        return state
    except FileNotFoundError:
        return Saved(item=item_id)
    except (OSError, ValueError, KeyError, TypeError) as e:
        log.warning("%s: the saved plan cannot be used (%s: %s); designing again", item_id, type(e).__name__, e)
    try:
        spent = re.search(r'"calls":\s*(\d{1,6})', path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        spent = None
    return Saved(item=item_id, calls=int(spent.group(1)) if spent else 0)


def save(path: Path, state: Saved) -> None:
    body = json.loads(state.model_dump_json())            # as it will be read back, so its hash will match
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temp.write_text(json.dumps({"sha": _sha(body), "saved": body}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


# ---------------------------------------------------------------- one film's inputs
@dataclass(frozen=True)
class Film:
    item: dict
    script: Script
    dossier: str
    words: list[dict]             # from atlas_plan.caption_words
    starts: list[float]           # starts, total and cards come from atlas_plan.assemble
    total: float
    size: tuple[int, int]
    catalogue: dict[str, dict]
    recent: list[dict]
    cards: list[dict]
    hook: str
    work: Path

    @property
    def vertical(self) -> bool:
        return self.size[1] > self.size[0]

    @cached_property
    def ids(self) -> list[int]:
        return [sc.id for sc in self.script.scenes]

    @cached_property
    def spans(self) -> dict[int, tuple[float, float]]:
        return dict(zip(self.ids, zip(self.starts, [*self.starts[1:], self.total])))

    @cached_property
    def spoken(self) -> dict[int, list[dict]]:
        ends = {**self.spans, self.ids[-1]: (self.starts[-1], self.total + 1)}
        return {sid: [w for w in self.words if a - 1e-6 <= w["t0"] < b - 1e-6] for sid, (a, b) in ends.items()}

    def said(self, sid: int) -> str:
        return " ".join(w["w"] for w in self.spoken[sid])

    def pages(self, scenes: list[P.MixedScene]) -> list[P.Page]:
        plan = P.MixedPlan(scenes=plain(scenes))
        return P.timeline(plan, self.script, self.words, self.starts, self.total, self.cards)[0]


@lru_cache(maxsize=1)
def _picture_code() -> str:
    """Changes with any code or font that decides what is on screen, and when."""
    folder, engine = Path(P.__file__).parent, ROOT / "engine" / "runtime"
    files = [f for f in sorted(folder.glob("*.py")) if f.name not in ("__init__.py", "qc.py")]
    files += [Path(atlas_plan.__file__), engine / "mixed.js", engine / "mixed.css"]
    fonts = [path for path, _, _ in L.FONTS.values()]
    return _sha([[f.name, hashlib.sha256(f.read_bytes().replace(b"\r\n", b"\n")).hexdigest()] for f in files],
                [[f.name, hashlib.sha256(f.read_bytes()).hexdigest()] for f in fonts])


def script_key(film: Film) -> str:
    return _sha(film.item["id"], film.item["kind"], film.size, [[s.id, s.chapter, s.text] for s in film.script.scenes],
                film.hook)


def plan_key(film: Film) -> str:
    """Everything that decides whether a saved plan is still right for this film. Prompts and models are left out on
    purpose: a plan that still passes its checks outlives them."""
    return _sha(script_key(film), film.dossier, film.script.sources, film.words, film.starts, film.total, film.cards,
                film.catalogue, library.ART_VERSION, _picture_code(), film.recent)


# ---------------------------------------------------------------- the checks
def _ready() -> None:
    """Words drawn into a piece are on screen too. Until the art library reports them and the layout's shared list
    includes them, they are unknown, and unknown is not the same as none: the design stops.

    plan.py already has the opening check (`hook`), the one reader of the catalogue's marks (`marked`) and clearances
    for exact pages (`cleared`). STILL PROPOSED: `L.finished(pages, size, item_id, artist)`, one entry per page:
    {"scene", "kind", "texts": [{"where", "text", "from"}], "art": [{"name", "params"}]}. `texts` includes every word
    drawn into a piece, and raises if a piece's words are unknown. `art` holds what was really drawn, the seed's and
    layout's choices included. `L.direct` chooses each page's layout, and this module must call it once its final form
    is known."""
    missing = []
    fields = library.Piece.__dataclass_fields__
    missing += [f"the art library does not report Piece.{name}" for name in ("words", "marks") if name not in fields]
    given = inspect.signature(P.problems).parameters
    missing += [f"the plan checks do not take P.problems {name}" for name in ("hook", "cleared") if name not in given]
    missing += [f"there is no {what}" for owner, name, what in (
        (P, "marked", "shared reader of the catalogue's marks (P.marked)"),
        (L, "direct", "layout chooser (L.direct)"),
        (L, "finished", "shared list of finished text and art (L.finished)")) if not callable(
            getattr(owner, name, None))]
    if missing:
        raise NotReady("the mixed format is not ready: " + "; ".join(missing))


def finished(film: Film, scenes: list[P.MixedScene]) -> list[dict]:
    return L.finished(film.pages(scenes), film.size, film.item["id"], L.library_artist(film.work))


def _amounts(text: str) -> list[tuple[str, float, str]]:
    """(as written, value, unit) for every figure in digits."""
    text, out = text.replace("-", " "), []
    for m in P.FIGURE.finditer(text):
        before, after = text[:m.start()].rstrip().lower(), text[m.end():].lstrip().lower()
        unit = ("%" if re.search("%|percent", m.group(0), re.I) or after.startswith("porsyento") else
                "₱" if re.search(r"(₱|\bphp|\bp)$", before) or after.startswith(("peso", "piso", "php")) else
                "$" if before.endswith("$") else "")
        out.append((m.group(0).strip(), P.figures(m.group(0))[0], unit))
    return out


def _has(value: float, values: Iterable[float]) -> bool:
    return any(abs(value - v) <= 1e-9 * max(abs(value), abs(v), 1.0) for v in values)


def _tokens(text: str) -> set[str]:
    return {t.lower().lstrip("0") or "0" for t in re.findall(r"[^\W\d_]+|\d+", text)}


def _text_problems(film: Film, shown: list[dict]) -> list[tuple[int, str]]:
    """Units, figures shown too early, source labels and requests for engagement, on the layout's own text list."""
    out, book = [], _amounts(film.dossier)
    labels = _tokens("\n".join([film.dossier, *film.script.sources]))
    for page in shown:
        sid, kind = page["scene"], page["kind"]
        speech, voice = film.said(sid), _amounts(film.said(sid))
        chart = kind in (*P.CHARTS, "timeline")
        for t in page["texts"]:
            where, text = t["where"], t["text"]
            if where in ("source", "credit"):
                if lost := _strangers(text, labels):
                    out.append((sid, f"{kind}: the {where} {text!r} uses {', '.join(lost)}, which is not in the "
                                     f"dossier or its sources; copy their own words"))
                continue
            if BAIT.search(text) and where != "quote":
                out.append((sid, f"{kind}: {text!r} asks for engagement; remove it"))
            if where == "quote" or " ".join(text.split()).lower() == " ".join(film.hook.split()).lower():
                continue
            # the words heard by now, and the two after them, which may hold a scale word such as "billion"
            heard = sum(w["t0"] <= t["from"] + AHEAD for w in film.words) + 2
            by_now = P.figures(" ".join(w["w"] for w in film.words[:heard]))
            for written, value, unit in _amounts(text):
                units = {u for _, v, u in voice if _has(value, [v])}
                if not units and not _has(value, P.figures(speech)):      # a count said as a word has no unit
                    units = {u for _, v, u in book if _has(value, [v])}
                if units and unit not in units:
                    out.append((sid, f"{kind}: {text!r} shows {written!r} without its own unit; show it exactly as "
                                     f"it is said or written ({' or '.join(sorted(u or 'no unit' for u in units))})"))
                if not chart and _has(value, P.figures(speech)) and not _has(value, by_now):
                    out.append((sid, f"{kind}: {text!r} shows {written!r} at {t['from']:.1f} s, before the voice "
                                     f"says it; bring it in on that word"))
    return out


def _plan_problems(film: Film, scenes: list[P.MixedScene], pages: list[P.Page]) -> list[tuple[int, str]]:
    """Rules of this format that need only the plan and its times."""
    out = []
    for s in scenes:
        if any(it.outside or it.credit.strip() for it in s.items):
            out.append((s.scene, f"{s.kind}: leave outside and credit empty; everything is drawn by our library"))
        if s.kind in (*P.CHARTS, "waffle") and not s.source.strip():
            out.append((s.scene, f"{s.kind}: a chart needs its source"))
        if ("market" in s.place.name or "street" in s.place.name) and POLITICS.search(film.said(s.scene)):
            out.append((s.scene, f"{s.kind}: {s.place.name} has coloured awnings, so it cannot stand behind a scene "
                                 f"about politics; use a neutral place or none"))
    for p in pages:
        if not film.vertical and p.card is None and p.t1 - p.t0 > MAX_PAGE:
            out.append((p.spec.scene, f"{p.kind}: the page stays up for {p.t1 - p.t0:.0f} s; turn it within "
                                      f"{MAX_PAGE:.0f} s"))
    if scenes:
        first = scenes[0]
        if not (first.cast or first.place.name or any(it.art.name and not it.at_word for it in first.items)):
            out.append((first.scene, f"{first.kind}: the opening needs a person, object or place from the first frame"))
        opened = [(old.get("kinds", [])[:1], old.get("bgs", [])[:1]) for old in film.recent[-P.HISTORY:]]
        if ([first.kind], [first.bg]) in opened:
            out.append((first.scene, f"a recent video also opens with {first.kind} on {first.bg}; change one of them"))
    return out


def _plain(text: str) -> str:
    return " ".join(re.sub("[“”]", '"', text).replace("’", "'").split())


def _copied(text: str, book: str, words: int = 4) -> bool:
    """True when this many words in a row come straight from the dossier."""
    mine = _flat(text).split()
    return any(_flat(" ".join(mine[i:i + words])) in book for i in range(len(mine) - words + 1))


def _cut_off(quote: str, dossier: str) -> str:
    """A limit in the rest of the quoted sentence, when the quote leaves it out."""
    book, said = _plain(dossier), _plain(quote).strip('" ')
    at = book.find(said)
    if at < 0 or not said:
        return ""                                         # the plan's own check reports a quote that is not exact
    before = re.split(r'[.;:"\[\]|]', book[:at])[-1]
    after = "" if said[-1] in ".;" else re.split(r'[.;"\[\]|]', book[at + len(said):])[0]
    return next((part.strip() for part in (before, after) if LIMITS.search(part)), "")


def _its_source(quote: str, film: Film) -> set[str]:
    """The words that may label this quote: its own dossier line and heading, and the source lines its tags name. A
    line with no tag may use the tags of its section."""
    said = _plain(quote).strip('" ')
    blocks = _blocks(film.dossier)
    mine = next(((h, t) for h, t in blocks if said and said in _plain(t)), None)
    if mine is None:
        return _tokens("\n".join([film.dossier, *film.script.sources]))     # it spans lines: the checker decides
    tags = tuple(re.findall(r"\[S\d+\]", " ".join(mine)) or re.findall(
        r"\[S\d+\]", " ".join(t for h, t in blocks if h == mine[0])))
    named = [x for x in [*film.script.sources, *film.dossier.splitlines()] if tags and x.strip(" -*").startswith(tags)]
    return _tokens(" ".join([*mine, *named]))


def _strangers(label: str, known: set[str]) -> list[str]:
    """Words and numbers in a source label that the source does not use. Months and short joining words are fine."""
    return sorted(x for x in _tokens(label) - LABEL_WORDS if x not in known and (
        x.isdigit() or len(x) > 2 and not any(k.startswith(x) for k in known)))


def _teasing(s: P.MixedScene) -> set[str]:
    """The teasing faces code can name. Other mocking faces and staging are for the checker."""
    return P.MOCKING & ({m.mood for p in s.cast for m in p.moods} | {
        x.value for it in s.items for x in it.art.params if x.key == "face"})


def _cleared(film: Film, scenes: list[P.MixedScene], allowed: Iterable[int]) -> list[str]:
    """plan.py's marks for the exact teasing pages in these script scenes."""
    said, allowed = {sc.id: sc.text for sc in film.script.scenes}, set(allowed)
    return [P.fingerprint(s, said[s.scene]) for s in plain(scenes) if _teasing(s) and s.scene in allowed]


def _face_problems(film: Film, s: P.MixedScene, sourced: bool) -> list[str]:
    faces = _teasing(s)
    if not faces:
        return []
    place = f"{s.place.name.replace('_', ' ')} {film.catalogue.get(s.place.name, {}).get('what', '')}"
    where = [label for label, hit in (
        ("a source", sourced),
        ("an official", any((x.key, x.value) in OFFICIALS for p in s.cast for x in p.look)),
        ("a public office", bool(s.place.name and PUBLIC_PLACE.search(place))),
        ("words about an office or a public figure", bool(ACRONYM.search(film.said(s.scene)) or OFFICE.search(
            " ".join([film.said(s.scene), *(t for _, t in P.shown(s))]))))) if hit]
    return [f"{', '.join(sorted(faces))} may not appear with {' or '.join(where)}; use a kind, thinking or calm face"
            ] if where else []


def _highlight_problems(s: P.MixedScene) -> list[str]:
    """A highlight covers whole words found once in the quote, and every limit or "not" in its sentence."""
    out, quote = [], _flat(s.quote)
    sentences = [x for x in re.split(r"(?<=[.;!?])\s+", _plain(s.quote)) if x.strip()]
    for m in s.marks:
        told = _flat(m.text)
        count = len(re.findall(rf"(?={re.escape(told)})", quote)) if told.strip() else 0
        if count != 1:
            out.append(f"the highlight {m.text!r} is in the quote {count} times as whole words; highlight words that "
                       f"appear once")
            continue
        inside = [x for x in sentences if told in _flat(x)]
        if not inside:
            out.append(f"the highlight {m.text!r} runs across sentences; keep it inside one")
            continue
        need = {w.group(0).lower() for w in KEEP.finditer(inside[0])}
        lost = sorted(need - {w.group(0).lower() for w in KEEP.finditer(_plain(m.text))})
        if lost:
            out.append(f"the highlight {m.text!r} leaves out {', '.join(lost)} from its sentence, so it could mean "
                       f"something else on its own; include all of it")
    return out


def _source_pages(catalogue: dict[str, dict], vertical: bool) -> list[str]:
    """Page colours that some exact settings make safe for source text, from the catalogue's marks. The layout must
    still use those exact settings."""
    params = catalogue["paper.page"]["params"]
    lists = {k: v for k, v in params.items() if isinstance(v, list) and k != "colour"}
    if "shape" in lists:
        lists["shape"] = [v for v in lists["shape"] if v == ("vertical" if vertical else "wide")]
    return [c for c in params["colour"] if any(
        "source_page" in (P.marked("paper.page", {"colour": c, **dict(zip(lists, v))}, catalogue) or ())
        for v in itertools.product(*lists.values()))]


def _mark_problems(film: Film, s: P.MixedScene, sourced: bool) -> list[str]:
    """What the art library's marks rule out. Unknown marks are never treated as safe."""
    out = []
    art = [(a.name, a) for a in [*(it.art for it in s.items), s.place] if a.name]
    people = [(p.who, P.Art(name="person", params=[*p.look, *(P.Param(key="mood", value=m.mood) for m in p.moods[:1]),
                                                   P.Param(key="body", value="desk")])) for p in s.cast]
    for name, a in [*art, *people]:
        try:
            marks = P.marked(a.name, P.convert(a, film.catalogue), film.catalogue)
        except ValueError:
            continue                                      # the plan's own check reports art that cannot be drawn
        if marks and (own := sorted(m for m in marks if m.startswith("source_"))):
            out.append(f"{name} is made for {', '.join(own)} only, which the layout adds; it cannot be an object")
        if sourced and (name, a) in art and (marks is None or "decoration" in marks):
            out.append(f"{name} {'has unknown marks' if marks is None else 'is decoration'}, so it cannot share a page "
                       f"with source text; move it to another page")
        for mark in ("money", "id_tag"):                  # plan.py needs it in `allow`; this adds the reason why
            if marks is not None and mark not in marks:
                continue
            reason = next((r for r in getattr(s, "reasons", []) if r.name == name and r.mark == mark), None)
            told = _flat(reason.words) if reason else ""
            if not reason or not reason.why.strip() or not told.strip() or told not in _flat(film.said(s.scene)):
                state = f"is marked {mark}" if marks is not None else f"has unknown marks, so it may be {mark}"
                out.append(f"{name} {state}. Give a `reasons` entry with exact words from this scene's narration that "
                           f"call for it, or leave it out")
    return out


def _source_problems(film: Film, scenes: list[P.MixedScene]) -> list[tuple[int, str]]:
    """The parts of the source and picture rules that code can judge. Whether a picture acts out a claim is for the
    checker."""
    out: list[tuple[int, str]] = []
    book = _flat(film.dossier)
    for s in scenes:
        say = lambda msg: out.append((s.scene, f"{s.kind}: {msg}"))  # noqa: B023,E731
        sourced = P.sourced(s)
        for name, text in P.shown(s):
            to_line = re.match(r"to\s*:", text, re.I)
            if to_line and _flat(text) not in book:
                say(f"the TO line {text!r} is not word for word in the dossier")
            if s.kind == "headline" and name == "text" and _flat(text) != _flat(film.hook) and (
                    sourced or to_line or '"' in _plain(text) or re.search(r"\d", text) or _copied(text, book)):
                say(f"{text!r} is source text or a figure. Cut-out letters are only for hooks, questions, jokes and "
                    f"other planned words; use a document, number or other plain page")
        if s.quote.strip() and (lost := _cut_off(s.quote, film.dossier)):
            say(f"the quote leaves out a limit from its own sentence ({lost!r}); quote the limit too, or use another "
                f"kind")
        if s.quote.strip() and (odd := _strangers(s.source, _its_source(s.quote, film))):
            say(f"the label {s.source!r} uses {', '.join(odd)}, which the quote's own source does not. A label may "
                f"never come from another source")
        for msg in [*_highlight_problems(s), *_face_problems(film, s, sourced)]:
            say(msg)
        if sourced:
            if s.bg not in (safe := _source_pages(film.catalogue, film.vertical)):
                say(f"a {s.bg} page is not marked safe for source text; choose from {safe or 'none yet'}")
            if any(p.says.strip() for p in s.cast):
                say("a speech bubble may not share a page with a source; ask the question on another page")
            if faces := {m.mood for p in s.cast for m in p.moods} & P.GLAD:
                say(f"a {'/'.join(sorted(faces))} face beside a source looks like a win; use a calmer face here, and "
                    f"react on another page")
        if s.kind == "compare" and len(s.items) == 2:
            a, b = s.items
            colour = [{x.value for x in it.art.params if x.key == "colour"} for it in s.items]
            uneven = [label for label, x, y in (
                ("a drawing", bool(a.art.name), bool(b.art.name)), ("a note", bool(a.note), bool(b.note)),
                ("a figure", bool(a.value), bool(b.value)), ("colour", *colour)) if x != y]
            uneven += ["an action"] if a.act or b.act else []
            if uneven:
                say(f"the two sides must look equal, but not when it comes to {', '.join(uneven)}. Give both sides "
                    f"the same, and no action")
        for msg in _mark_problems(film, s, sourced):
            say(msg)
    return out


def _lay_out(film: Film, scenes: list[P.MixedScene]) -> Found:
    """Fill every empty layout before fit checks. `L.direct` may be a test stub that returns None; then nothing
    changes. Layouts are copied back onto the caller's pages; chapter pages it inserts stay only in its own plan."""
    plan = P.MixedPlan(scenes=plain(scenes))
    got = L.direct(plan, film.script, film.words, film.starts, film.total, film.size, film.item["id"],
                   L.library_artist(film.work), film.cards, film.recent)
    if not isinstance(got, tuple) or len(got) != 2:
        return {}
    laid, errs = got
    if len(laid.scenes) == len(scenes):
        pairs = zip(scenes, laid.scenes)
    else:
        by_scene: dict[int, list[P.MixedScene]] = {}
        for s in laid.scenes:
            by_scene.setdefault(s.scene, []).append(s)
        pairs = []
        for s in scenes:
            pool = by_scene.get(s.scene) or []
            pairs.append((s, pool.pop(0) if pool else s))
    for old, new in pairs:
        if not old.layout and getattr(new, "layout", ""):
            old.layout = new.layout
    found: Found = {}
    for sid, why in errs:
        found.setdefault(sid, []).append(why)
    return found


def _day_check(film: Film) -> bool:
    """Relative day words are judged only for an item begun under that check (relative_day.begin)."""
    from ..relative_day import judged
    return judged(film.work.parent)


def problems(film: Film, scenes: list[P.MixedScene], cleared: list[str] | None = None) -> Found:
    """Every coded check on the whole plan: the plan's and layout's own, which draw nothing they would refuse, then
    this module's. The shared text list is checked once nothing else is wrong. Without `cleared`, teasing pages get as
    far as the checker, who must clear each one. The final check gives only the pages it cleared."""
    if cleared is None:
        cleared = _cleared(film, scenes, film.ids)
    layout_found = _lay_out(film, scenes)
    found = P.problems(P.MixedPlan(scenes=plain(scenes)), film.script, film.words, film.starts, film.total, film.size,
                       film.item["id"], film.dossier, film.catalogue, work=film.work, recent=film.recent,
                       cards=film.cards, hook=film.hook, cleared=cleared, days=_day_check(film))
    for sid, msgs in layout_found.items():
        for msg in msgs:
            if msg not in found.setdefault(sid, []):
                found[sid].append(msg)
    mine = _plan_problems(film, scenes, film.pages(scenes)) + _source_problems(film, scenes)
    if not found and not mine:
        mine = _text_problems(film, finished(film, scenes))
    for sid, msg in mine:
        if msg not in found.setdefault(sid, []):
            found[sid].append(msg)
    return {sid: found[sid] for sid in film.ids if found.get(sid)}


# ---------------------------------------------------------------- each picture with its words
def moments(film: Film, scenes: list[P.MixedScene], ids: Iterable[int]) -> list[dict]:
    """Every change of picture in these script scenes, with the words spoken while it is up and the words just before
    it. A gesture just after "authenticate" can look like a check, so a picture is never judged without its words."""
    def spoken(lo: float, hi: float) -> str:
        return " ".join(w["w"] for w in film.words if w["t0"] < hi and w["t1"] > lo)

    out: list[dict] = []
    count: dict[int, int] = {}
    wanted = set(ids)
    for p in (p for p in film.pages(scenes) if p.spec.scene in wanted):
        sid = p.spec.scene
        times = sorted({p.t0, *(t for t in p.cues.values() if p.t0 <= t < p.t1)})
        for a, b in zip(times, [*times[1:], p.t1]):
            count[sid] = count.get(sid, 0) + 1
            new = sorted(k for k, t in p.cues.items() if t == a) + (["page"] if a == p.t0 else [])
            out.append({"id": f"{sid}-{count[sid]}", "from": round(a, 2), "to": round(b, 2), "kind": p.kind,
                        "new": new, "just_before": spoken(a - JUST_BEFORE, a), "words": spoken(a, b)})
    return out


def reasons(scenes: list[P.MixedScene], ids: Iterable[int]) -> list[dict]:
    """Why anything marked money or id_tag is on these pages. plan.py's own pages do not carry the reasons."""
    wanted = set(ids)
    return [{"scene": s.scene, **r.model_dump()} for s in scenes if s.scene in wanted
            for r in getattr(s, "reasons", [])]


def handover(film: Film, scenes: list[P.MixedScene], reviews: Iterable[PlanReview]) -> dict:
    """For the fact check and the check of the final frames: every moment, its words, the finished text and art, and
    what the checker said the picture suggests. It is never a pass for the final frames."""
    judged = {m.id: m for r in reviews for m in r.moments}
    return {"script": script_key(film), "key": plan_key(film), "final_frames": "not checked",
            "pages": finished(film, scenes), "reasons": reasons(scenes, film.ids),
            "for_people": P.human_checks(P.MixedPlan(scenes=plain(scenes)), film.catalogue),
            "moments": [{**m, "suggests": judged[m["id"]].suggests} for m in moments(film, scenes, film.ids)]}


# ---------------------------------------------------------------- what the models are sent
def _split(film: Film, ids: list[int], limit: float) -> list[list[int]]:
    """These scenes in order, in parts of about `limit` seconds. A part that is two thirds full ends with its
    chapter."""
    chapter = {sc.id: sc.chapter for sc in film.script.scenes}
    out: list[list[int]] = []
    length = 0.0
    for sid in ids:
        a, b = film.spans[sid]
        if not out or length + b - a > limit or (chapter[sid] != chapter[out[-1][-1]] and length > limit * 2 / 3):
            out.append([])
            length = 0.0
        out[-1].append(sid)
        length += b - a
    return out


def _blocks(dossier: str) -> list[tuple[str, str]]:
    """The dossier as (heading, line) pairs."""
    blocks: list[tuple[str, str]] = []
    head = ""
    for line in dossier.splitlines():
        text = line.strip()
        if text.startswith("#"):
            head = text.lstrip("# ")
        elif text and line[:1].isspace() and blocks and blocks[-1][0] == head:
            blocks[-1] = (head, f"{blocks[-1][1]} {text}")            # a nested line may hold the condition
        elif text:
            blocks.append((head, text))
    return blocks


def facts(said: list[str], dossier: str) -> list[str]:
    """The dossier lines closest to these scenes' script text, plus its short answer and open questions. It only
    shortens what the designer reads. The checker and every coded check use the whole dossier."""
    blocks = _blocks(dossier)
    lines = [f"{h}: {t}" if h else t for h, t in blocks]
    if len(dossier) <= WHOLE_DOSSIER:
        return lines

    def marks(text: str) -> tuple[set, set, set]:
        return (set(re.findall(r"\[S\d+\]", text)), set(P.figures(text)),
                {w.lower() for w in re.findall(r"[^\W\d_]{5,}", text)})

    known, keep = [marks(x) for x in lines], set()
    for text in said:
        tags, numbers, words = marks(text)
        score = [2 * len(tags & t) + 3 * len(numbers & n) + len(words & w) for t, n, w in known]
        best = sorted(range(len(lines)), key=lambda i: (-score[i], i))[:FACTS]
        keep |= {i for i in best if score[i]}
    keep |= {i for i, (h, _) in enumerate(blocks) if re.search("open question|disputed|short answer|the question", h,
                                                               re.I)}
    return [lines[i] for i in sorted(keep)]


def drawings(catalogue: dict[str, dict]) -> dict:
    """The catalogue in short: only what a plan may use. Long value lists used by several drawings are named once."""
    lists: dict[str, str] = {}

    def values(v) -> str:
        if not isinstance(v, list):
            return f"{v['min']} to {v['max']}" if v["type"] == "int" else f"up to {v['max']} characters"
        text = "/".join(map(str, v))
        return text if len(text) <= 40 else lists.setdefault(text, f"list {len(lists) + 1}")

    def when(key: str, chosen: list, allowed: list) -> str:
        rest = [v for v in allowed if v not in chosen]
        return (f"{key} set" if not rest else f"{key} not {'/'.join(map(str, rest))}" if len(rest) < len(chosen)
                else f"{key} {'/'.join(map(str, chosen))}")

    def entry(name: str) -> dict:
        e = catalogue[name]
        out = {"what": e["what"], **{k: values(v) for k, v in e["params"].items() if k not in LAYOUT_SETS}}
        usual = {k: v for k, v in e.get("defaults", {}).items() if k not in LAYOUT_SETS}
        never = [f"{' with '.join(when(k, v, e['params'][k]) for k, v in rule['when'].items())}: {rule['why']}"
                 for rule in e.get("blocked", [])]
        known = "marks" in e
        marks = [f"{' with '.join(when(k, v, e['params'][k]) for k, v in rule['when'].items()) or 'always'}: "
                 f"{', '.join(rule['marks'])}" for rule in e["marks"]] if known else "unknown"
        return out | ({"defaults": usual} if usual else {}) | ({"never": never} if never else {}) | (
            {"marks": marks} if marks else {})

    table = {name: entry(name) for name in catalogue if name == "person" or name.startswith(("prop.", "place."))}
    return {"names": table, "moods": catalogue["person"]["params"]["mood"],
            "bg": catalogue["paper.page"]["params"]["colour"], "lists": {v: k for k, v in lists.items()}}


def kinds(size: tuple[int, int]) -> dict[str, str]:
    """What each kind holds, from the plan's own rules. How much text fits depends on the real drawings, so the layout
    check decides that."""
    span = lambda r: str(r[0]) if r[0] == r[1] else f"{r[0]} to {r[1]}"  # noqa: E731
    return {kind: "; ".join(x for x in (
        f"people {span(r.cast)}, items {span(r.items)}", f"needs {', '.join(r.need)}" if r.need else "",
        f"each item needs {', '.join(r.item_need)}" if r.item_need else "",
        "place allowed" if kind in L.WITH_PLACE else "no place") if x)
        for kind, r in P.RULES.items() if kind != "chapter" or size[0] > size[1]}


def _dump(s: P.MixedScene) -> dict:
    return s.model_dump(exclude_defaults=True)


def _scene(film: Film, sid: int) -> dict:
    """One script scene as both models see it: its spoken words with their times, and when a page may turn."""
    a, b = film.spans[sid]
    sc = film.script.scenes[film.ids.index(sid)]
    middle = P.review_times(film.starts, film.total)[film.ids.index(sid)]
    hold = P.TURN / 2 + 0.02
    end = film.total if sid == film.ids[-1] else b - P.EARLY
    card = next((c["text"] for c in film.cards if abs(c["t1"] - a) < 0.05), "")
    return {"scene": sid, "chapter": sc.chapter, **({"chapter_card": card} if card else {}),
            "from": round(a, 2), "to": round(b, 2), "last_cue": round(end - P.HOLD, 2),
            "no_page_start": [round(middle - hold, 2), round(middle + hold, 2)],
            "cites": sorted(set(re.findall(r"\[S\d+\]", sc.text))),
            "words": " | ".join(f"{w['t0']:.2f} {w['w']}" for w in film.spoken[sid])}


def _recent(film: Film) -> list[dict]:
    return [{k: v[:12] if isinstance(v, list) else v for k, v in old.items()} for old in film.recent[-P.HISTORY:]]


def _shape(film: Film) -> str:
    return f"{'vertical Short' if film.vertical else 'long-form'}, {film.size[0]}x{film.size[1]}, {film.total:.1f} s"


def design_ask(film: Film, scenes: list[P.MixedScene], ids: list[int], todo: Found, story: str) -> str:
    """What the designer is sent: these scenes, what is fixed around them, and the rules."""
    mine, fixed = set(ids), [s for s in scenes if s.scene not in ids]
    near = sorted({film.ids[i + d] for i, sid in enumerate(film.ids) if sid in mine for d in (-1, 1)
                   if 0 <= i + d < len(film.ids)} - mine, key=film.ids.index)
    own = {sid: [_dump(s) for s in scenes if s.scene == sid] for sid in ids}
    ask = {
        "format": _shape(film), "opening_text": film.hook, "plan_scenes": ids,
        "kinds": kinds(film.size), "drawings": drawings(film.catalogue),
        "source_bg": _source_pages(film.catalogue, film.vertical),
        "fields": "\n".join(inspect.getsource(c) for c in (P.Param, P.Art, P.MoodAt, P.Person, P.Mark, P.Item,
                                                           P.MixedScene, Reason, Page)),
        "limits": {"seconds_without_a_change": P.MAX_STILL[film.vertical], "shortest_page": P.MIN_SHOT,
                   "seconds_between_text_items_and_figures": 0.3, "peak_waits_after_page_start": P.BUILD_UP,
                   "may_change": sorted(P.POSING - LAYOUT_SETS),
                   **({} if film.vertical else {"longest_page": MAX_PAGE})},
        "scenes": [_scene(film, sid) for sid in ids],
        "around": [{"scene": sid, "says": film.said(sid), "pages": [_dump(s) for s in fixed if s.scene == sid]}
                   for sid in near],
        "so_far": [f"{s.scene} {s.kind} {s.bg} {s.place.name} {'+'.join(p.who for p in s.cast)}".strip()
                   for s in fixed],
        "people": {p.who: {x.key: x.value for x in p.look if x.key not in P.POSING} for s in fixed for p in s.cast},
        "facts": facts([film.script.scenes[film.ids.index(sid)].text + " " + film.said(sid) for sid in ids],
                       film.dossier),
        "sources": film.script.sources, "recent": _recent(film)}
    if film.vertical:
        ask["peak_window"] = [round(film.total * 0.4, 1), round(film.total * 0.65, 1)]
    if story:
        ask["story"] = story
        ask["first_page"] = [_dump(s) for s in fixed[:1] if s.scene == film.ids[0]]      # the close returns to it
    else:
        ask["whole_script"] = {str(sid): film.said(sid) for sid in film.ids if sid not in mine}
    ask["fix"] = [{"scene": sid, "faults": todo[sid], "your_pages": own[sid]} for sid in ids if todo.get(sid)]
    return json.dumps(ask, ensure_ascii=False)


def review_ask(film: Film, scenes: list[P.MixedScene], ids: list[int], made: list[dict]) -> str:
    """What the checker is sent: the script, the whole dossier and the plan on the clock. Never `idea` or `story`."""
    first = film.ids.index(ids[0])
    before = film.ids[first - 1] if first else None
    pages = [p for p in film.pages(scenes) if p.spec.scene in ids]
    used = {a["name"] for m in made if m["scene"] in ids for a in m["art"]}
    return json.dumps({
        "format": _shape(film), "opening_text": film.hook, "check_scenes": ids,
        "scenes": [_scene(film, sid) for sid in ids],
        "pages": [{"from": round(p.t0, 2), "to": round(p.t1, 2), "page": _dump(p.spec),
                   "appears": {k: round(t, 2) for k, t in sorted(p.cues.items(), key=lambda x: x[1])},
                   **({"chapter_card": p.card.get("text", "")} if p.card else {})} for p in pages],
        "finished": [m for m in made if m["scene"] in ids], "moments": moments(film, scenes, ids),
        "reasons": reasons(scenes, ids),
        "teasing_scenes": sorted({s.scene for s in scenes if s.scene in ids and _teasing(s)}, key=ids.index),
        "before": [_dump(s) for s in scenes if s.scene == before],
        "first_page": [] if first == 0 else [_dump(s) for s in scenes[:1]],
        "drawings": {n: film.catalogue[n]["what"] for n in sorted(used) if n in film.catalogue},
        "recent": _recent(film), "sources": film.script.sources, "dossier": film.dossier}, ensure_ascii=False)


# ---------------------------------------------------------------- reading the checker's answer
def _flat(text: str) -> str:
    """The words alone, with a space on each side, so a match is always whole words."""
    words = re.findall(r"[^\W_]+", text.lower())
    return f" {' '.join(words)} "


def gaps(film: Film, ids: list[int], expected: list[str], teasing: list[int], answer: PlanReview) -> list[str]:
    """What the checker left out. An empty list means every question was answered, not that the plan is good."""
    out = []
    if [c.scene for c in answer.scenes] != ids:
        out.append(f"expected one answer each for scenes {ids}, in order, got {[c.scene for c in answer.scenes]}")
    book = _flat(film.dossier)
    for c in (c for c in answer.scenes if c.scene in ids):
        if not c.sees.strip():
            out.append(f"scene {c.scene} does not say what a viewer sees")
        if c.scene in teasing and c.teasing == "none" or c.teasing != "none" and not _problem(c.teasing_why):
            out.append(f"scene {c.scene}'s teasing answer {c.teasing!r} is missing, or has no reason")
        basis, voice = _flat(c.basis), _flat(film.said(c.scene))
        count = len(basis.split())
        if not min(3, len(voice.split())) <= count <= 12 or not count or (basis not in voice and basis not in book):
            out.append(f"scene {c.scene}'s basis {c.basis!r} is not 3 to 12 words from its narration or the dossier")
    if [m.id for m in answer.moments] != expected:
        out.append(f"expected one answer each for moments {expected}, in order, got {[m.id for m in answer.moments]}")
    out += [f"moment {m.id} does not say what the picture suggests" for m in answer.moments if not m.suggests.strip()]
    out += [f"moment {m.id} is {m.verdict!r} with no reason" for m in answer.moments
            if m.verdict != "supported" and not _problem(m.why)]
    missing = set(STORY) - {n.check for n in answer.story}
    if missing:
        out.append(f"these story checks have no answer: {sorted(missing)}")
    out += [f"the {n.check} note is about scene {n.scene}, which was not asked about" for n in answer.story
            if _problem(n.note) and n.scene not in ids]
    return out


def _problem(text: str) -> str:
    return "" if text.strip().lower() in NOTHING else text.strip()


def must_fix(reviews: Iterable[PlanReview]) -> Found:
    out: Found = {}
    reviews = list(reviews)
    for c in (c for r in reviews for c in r.scenes):
        for field, label in MUST.items():
            if why := _problem(getattr(c, field)):
                out.setdefault(c.scene, []).append(f"plan check, {label}: {why}")
        if c.teasing in ("problem", "unsure"):
            out.setdefault(c.scene, []).append(f"teasing faces or staging, {c.teasing}: {c.teasing_why}")
    for m in (m for r in reviews for m in r.moments):
        if m.verdict != "supported" or _problem(m.why):   # a reason against a supported picture still counts
            out.setdefault(int(m.id.split("-")[0]), []).append(
                f"picture check, {m.verdict}, moment {m.id}: it suggests {m.suggests!r}. {m.why}")
    return out


def craft_notes(reviews: Iterable[PlanReview]) -> Found:
    out: Found = {}
    for r in reviews:
        for c in r.scenes:
            if why := _problem(c.idea):
                out.setdefault(c.scene, []).append(f"picture idea: {why}")
        for n in r.story:
            if why := _problem(n.note):
                out.setdefault(n.scene, []).append(f"{n.check}: {why}")
    return out


# ---------------------------------------------------------------- the design
def _subscription_only() -> None:
    """llm.py moves to a paid key when the subscription's limit is reached, so a call is refused while it could."""
    routes = sorted(k for k, v in os.environ.items() if v.strip() and PAID.fullmatch(k.upper()))
    if llm._backend() != "claude_code" or routes:
        raise NotReady(f"the mixed format runs on the Claude subscription only (backend {llm._backend()}; set: "
                       f"{', '.join(routes) or 'none'})")


def _looks(pages: list[P.MixedScene]) -> str:
    """These pages, ignoring letter case, spacing and reasons, so the same pictures are recognised when they come
    back: new reasons do not make a new picture."""
    seen = [s.model_dump(exclude_defaults=True, exclude={"reasons"}) for s in pages]
    return _sha(" ".join(json.dumps(seen, ensure_ascii=False, sort_keys=True).lower().split()))


class _Job:
    """One design in progress. `self.state` always matches what is saved."""

    def __init__(self, film: Film, path: Path):
        self.film, self.path, self.state = film, path, load(path, film.item["id"])

    def save(self) -> None:
        save(self.path, self.state)

    def call(self, agent: str, ask: str, schema: type[T]) -> T:
        _subscription_only()
        prompt, s = load_prompt(agent), self.state
        if agent == CHECKER and prompt != (ROOT / "prompts" / "v2" / f"{agent}.md").read_text(encoding="utf-8"):
            raise NotReady(f"growth or style notes would reach {CHECKER}; add it to config.NO_STANDING_NOTES")
        limit = CALLS[self.film.vertical]
        if s.calls >= limit:
            raise CallLimit(f"{s.item} has used all {limit} of its model calls for design and review")
        model, effort = llm._agent_cfg(agent)
        s.calls += 1
        s.made_with[agent] = {"prompt": _sha(style_bible(), prompt), "model": model, "effort": effort}
        self.save()                                       # counted before it is made, even if the run dies in it
        log.info("%s: %s call %d of %d, %d characters", s.item, agent, s.calls, limit, len(ask))
        return llm.structured(agent, ask, schema)

    def ask(self, scenes: list[P.MixedScene], ids: list[int], todo: Found) -> list[P.MixedScene]:
        """Plans these script scenes again. Pages for any other scene are ignored, and a scene the answer leaves out
        keeps its old pages."""
        answer = self.call(DESIGNER, design_ask(self.film, scenes, ids, todo, self.state.story), Design)
        stray = sorted({b.page.scene for b in answer.beats} - set(ids))
        if stray:
            log.warning("%s: ignored pages for scenes it was not asked about: %s", self.state.item, stray)
        self.state.story = self.state.story or answer.story.strip()
        new = {sid: [b.page for b in answer.beats if b.page.scene == sid] for sid in ids}
        return [p for sid in self.film.ids for p in new.get(sid) or [s for s in scenes if s.scene == sid]]

    def review(self, scenes: list[P.MixedScene]) -> dict[str, PlanReview]:
        """The checker's answer for every part of the film. An answered question is never asked again."""
        out, made = {}, finished(self.film, scenes)
        for ids in _split(self.film, self.film.ids, REVIEW_S):
            ask = review_ask(self.film, scenes, ids, made)
            key = _sha(ask, plan_key(self.film))          # the question rounds times, and cannot show art or code
            if key not in self.state.reviews:
                self.state.reviews[key] = self.answered(ask, ids)
                self.save()
            out[key] = self.state.reviews[key]
        return out

    def answered(self, ask: str, ids: list[int]) -> PlanReview:
        """A complete answer. An incomplete one gets the same question once more, and then the design stops."""
        missing: list[str] = []
        sent = json.loads(ask)
        expected = [m["id"] for m in sent["moments"]]
        for _ in range(2):
            answer = self.call(CHECKER, ask, PlanReview)
            missing = gaps(self.film, ids, expected, sent["teasing_scenes"], answer)
            if not missing:
                return answer
            log.warning("%s: the plan check is incomplete: %s", self.state.item, missing)
        raise ReviewIncomplete(f"the plan check did not answer everything, twice: {'; '.join(missing)}")

    def reject(self, sid: int) -> None:
        pages = [s for s in self.state.scenes if s.scene == sid]
        turned_down = self.state.rejected.setdefault(sid, [])
        if pages and (look := _looks(pages)) not in turned_down:
            turned_down.append(look)

    def problems(self, scenes: list[P.MixedScene], cleared: list[str] | None = None) -> Found:
        found = problems(self.film, scenes, cleared)
        for sid, turned_down in self.state.rejected.items():
            if _looks([s for s in scenes if s.scene == sid]) in turned_down:
                found.setdefault(sid, []).append("these pages were already turned down; show this scene another way")
        return {sid: found[sid] for sid in self.film.ids if sid in found}

    def start(self, notes: Found) -> bool:
        """Sets up the round. True when the saved plan can be used as it is."""
        film, key, noted = self.film, plan_key(self.film), _sha(notes) if notes else ""
        if self.state.script != script_key(film):         # another script's pages are no use here
            self.state = Saved(item=self.state.item, calls=self.state.calls, script=script_key(film),
                               todo={sid: [] for sid in film.ids})
        s = self.state
        resumed = not s.done and noted == s.notes and bool(notes)
        if s.done and s.key == key and not notes and not self.problems(s.scenes, s.cleared):
            return True
        if s.done or s.key != key or (notes and not resumed):
            # a new round. The old pages are only a starting point: every check and the checker look at them again
            s.done, s.asks = False, 0
        s.key = key
        if notes and not resumed:
            s.notes = noted
            for sid, why in notes.items():
                self.reject(sid)
                s.todo[sid] = [*s.todo.get(sid, []), *why]
        self.save()
        return False

    def run(self, notes: Found) -> list[P.MixedScene]:
        if self.start(notes):
            return self.state.scenes
        film, s = self.film, self.state
        while True:
            for ids in _split(film, [sid for sid in film.ids if sid in s.todo], PART_S):
                s.scenes = self.ask(s.scenes, ids, s.todo)
                s.todo = {sid: why for sid, why in s.todo.items() if sid not in ids}
                self.save()
            found, reviews = self.problems(s.scenes), {}
            if not found:                                 # the checker must see the finished text and art, all of it
                reviews = self.review(s.scenes)
                found = must_fix(reviews.values())
                for sid in found:
                    self.reject(sid)
                self.save()
            if not found:
                break
            log.warning("%s: plan problems before re-plan %s: %s", s.item, s.asks + 1,
                        "; ".join(f"scene {sid}: {p}" for sid, ps in found.items() for p in ps)[:800])
            if s.asks >= ASKS:
                raise DesignError(f"{s.item}: the plan still has problems after {ASKS} re-plans", found)
            s.asks, s.todo = s.asks + 1, found
            self.save()
        self.accept(s.scenes, reviews)
        self.polish()
        return s.scenes

    def accept(self, scenes: list[P.MixedScene], reviews: dict[str, PlanReview]) -> None:
        s = self.state
        cleared = _cleared(self.film, scenes, {c.scene for r in reviews.values() for c in r.scenes
                                               if c.teasing == "clear"})
        if found := self.problems(scenes, cleared):
            raise DesignError(f"{s.item}: the final check found problems", found)
        s.scenes, s.reviews, s.cleared, s.done = scenes, reviews, cleared, True
        s.signature = {**P.signature(P.MixedPlan(scenes=plain(scenes))),
                       "used": [m["art"] for m in finished(self.film, scenes)]}
        s.handover = handover(self.film, scenes, reviews.values())
        self.save()

    def polish(self) -> None:
        """One re-plan, ever, for the checker's craft notes. The plan that has passed stays saved throughout, and is
        replaced only by one that passes every coded check and the checker. The checker's opinion of which is better
        never counts."""
        s, notes = self.state, craft_notes(self.state.reviews.values())
        if s.polished:
            return
        s.polished = True
        self.save()
        kept = dict(s.reviews)
        try:
            trial = s.scenes
            for ids in _split(self.film, [sid for sid in self.film.ids if sid in notes], PART_S):
                trial = self.ask(trial, ids, notes)
            if trial != s.scenes and not self.problems(trial):
                reviews = self.review(trial)
                if not must_fix(reviews.values()):
                    self.accept(trial, reviews)
                    return
        except (DesignError, ValidationError, subprocess.TimeoutExpired) as e:
            if isinstance(e, NotReady):
                raise
            log.warning("%s: kept the passing plan; the craft re-plan stopped: %s", s.item, type(e).__name__)
        except RuntimeError as e:
            if type(e) is not RuntimeError:               # a usage limit or a deferral, not a failed answer
                raise
            log.warning("%s: kept the passing plan; the craft re-plan failed", s.item)
        s.reviews = kept
        self.save()


def design(item: dict, script: Script, dossier: str, words: list[dict], starts: list[float], total: float,
           size: tuple[int, int], *, catalogue: dict[str, dict], recent: list[dict], cards: list[dict], hook_text: str,
           work: Path, saved: Path, notes: Iterable[tuple[int, str]] = ()) -> P.MixedPlan:
    """A plan with no known problems, or an error that says what is wrong. `notes` are the review team's
    (script scene id, reason) pairs on the last render. Only those scenes are planned again, and the pages they had
    are never accepted again. Mark notes as handled only after this returns, so an interrupted round carries on."""
    _ready()
    film = Film(item, script, dossier, words, starts, total, size, catalogue, list(recent), list(cards), hook_text,
                Path(work))
    if not film.ids or len(set(film.ids)) < len(film.ids) or len(starts) != len(film.ids):
        raise ValueError(f"script scenes need one start time and their own id: {film.ids}, {len(starts)} starts")
    by_scene: Found = {}
    for sid, why in notes:
        if sid not in film.ids:
            raise ValueError(f"a review note is about script scene {sid}, which does not exist")
        by_scene.setdefault(sid, []).append(f"review team: {why}")
    return P.MixedPlan(scenes=plain(_Job(film, Path(saved)).run(by_scene)))
