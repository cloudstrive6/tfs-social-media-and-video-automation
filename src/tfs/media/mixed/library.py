"""The drawing library of the mixed format: ask for a piece by name and get picture files plus their measurements.

    piece = make(Req("person", {"mood": "shock", "work": "teacher"}, seed=7), out_dir)

The same request always gives the same pixels, and files are made once and then reused. Drawing needs no network, no
browser and no fonts beyond the ones in this repo. `catalogue()` lists every name, what it accepts, its defaults and
the combinations it refuses. A setting that is left out takes its default if it has one, so leaving it out and passing
the default are the same request. Settings with no default are picked by the seed. A request is never quietly changed:
anything that cannot be drawn as asked raises ValueError.
"""
from __future__ import annotations

import hashlib
import json
import os
import unicodedata
import uuid
from dataclasses import asdict, dataclass, field
from functools import lru_cache, partial
from io import BytesIO
from pathlib import Path
from typing import Callable

import numpy
import PIL
import scipy
from PIL import Image, features

from .art import paper, people, places, props, source
from .art.ink import FONTS, Ink, has_glyph, listening, reading_order, subseed

VISIBLE = 8         # alpha (of 255) below this cannot be seen
# only a plain hyphen is allowed
DASHES = {chr(n) for n in (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2015, 0x2212)}
Box = tuple[int, int, int, int]
Value = str | int | float | bool | None
# What the layout and plan checks need to know about a piece, always listed in this order. The first three mean it is
# safe for that one use with source text. No piece can have one of those together with any other mark.
SAFE = ("source_card", "source_label", "source_page")
MARKS = (*SAFE, "decoration", "money", "id_tag")
SOURCE_INK, SOURCE_HIGHLIGHT = source.INK, source.HIGHLIGHT        # words on source paper, and the tan behind them


def art_files() -> list[Path]:
    """Every file that decides what a drawing looks like."""
    return [Path(__file__), *sorted((Path(__file__).parent / "art").glob("*.py")), *sorted(FONTS.values())]


def engines() -> tuple[str, ...]:
    """The versions of the libraries that draw."""
    return (numpy.__version__, scipy.__version__, PIL.__version__, str(features.version("freetype2")))


def art_version(files: list[Path], versions: tuple[str, ...]) -> str:
    """Changes with the code, the fonts or the drawing libraries, so old files are never served for new art."""
    digest = hashlib.sha256(repr(versions).encode())
    for f in files:
        data = f.read_bytes()
        digest.update(f.name.encode() + hashlib.sha256(data.replace(b"\r\n",
                                                                    b"\n") if f.suffix == ".py" else data).digest())
    return digest.hexdigest()[:12]


ART_VERSION = art_version(art_files(), engines())


@dataclass(frozen=True)
class Req:
    name: str
    params: dict
    seed: int = 0


def _check_marks(marks) -> None:
    if not isinstance(marks, tuple) or marks != tuple(m for m in MARKS if m in marks):
        raise ValueError(f"marks must be a tuple of these, once each and in this order: {MARKS}, not {marks!r}")
    if set(SAFE) & set(marks) and len(marks) > 1:
        raise ValueError(f"a piece that is safe for source text cannot have another mark: {marks}")


def _check_settings(settings) -> None:
    if not isinstance(settings, tuple) or not all(
            isinstance(q, tuple) and len(q) == 2 and isinstance(q[0], str) and q[0] and
            (q[1] is None or type(q[1]) in (str, int, float, bool)) for q in settings):
        raise ValueError(f"settings must be a tuple of (name, plain value) pairs, not {settings!r}")
    if [q[0] for q in settings] != sorted({q[0] for q in settings}):
        raise ValueError(f"settings must be sorted, with each name once: {settings!r}")


@dataclass(frozen=True)
class Piece:
    id: str
    files: tuple[str, ...]
    w: int
    h: int
    ink: Box
    faces: tuple[Box, ...] = ()
    text: Box | None = None
    anchors: dict[str, tuple[int, int]] = field(default_factory=dict)
    # Every word, number and sign that can be read on this exact piece, as drawn and in reading order. () means it was
    # checked and has none. It has no default, so a piece that skipped make() cannot look as if it was checked.
    words: tuple[str, ...] = field(kw_only=True)
    # What this exact piece is marked as (see MARKS). () means it was checked and has none. It has no default either.
    marks: tuple[str, ...] = field(kw_only=True)
    # Every setting that decides what this exact piece shows, as (name, value) pairs sorted by name: what was asked
    # for, the defaults, and whatever the seed picked. None means the piece does not use it. It has no default either.
    settings: tuple[tuple[str, Value], ...] = field(kw_only=True)

    def __post_init__(self) -> None:
        _check_marks(self.marks)
        _check_settings(self.settings)
        if not isinstance(self.words, tuple) or not all(isinstance(w, str) and w.split() == [w] for w in self.words):
            raise ValueError(f"{self.id}: words must be a tuple of single words, not {self.words!r}")


Art = tuple[list[Image.Image], dict]


@dataclass(frozen=True)
class Entry:
    what: str
    params: dict[str, dict | list]
    # Draws from the finished settings. All it may take from the seed is wobble, grain and other tiny details.
    draw: Callable[[dict, int], Art]
    defaults: dict = field(default_factory=dict)
    blocked: tuple[tuple[dict[str, list], str], ...] = ()       # (settings that clash, why)
    # (settings, the marks they give). Every rule that applies adds its marks, and {} always applies. There is no
    # default, so a new kind of piece cannot be left unmarked by accident.
    marks: tuple[tuple[dict[str, list], tuple[str, ...]], ...] = field(kw_only=True)
    sizes: dict[str, dict] = field(default_factory=dict)        # source paper only
    # Every setting the seed can pick, and the values it can have. `choose` picks them: this is the only place where
    # the seed decides what a piece shows.
    picks: dict[str, dict | list] = field(default_factory=dict)
    choose: Callable[[dict, int], dict] = lambda full, seed: full


def _int(low: int, high: int, default: int) -> dict:
    return {"type": "int", "min": low, "max": high, "default": default}


# ------------------------------------------------------------ how each kind is drawn
def _person(p: dict, seed: int) -> Art:
    c, meta = people.draw(p, seed)
    return c.frames(), meta


def _pick(options, seed: int, what: str):
    """The seed's choice for a setting that was left open."""
    return options[subseed(seed, what) % len(options)]


def _choose_prop(name: str, full: dict, seed: int) -> dict:
    out, quiet, designs = dict(full), props.colours(name)[1], props.PROPS[name].designs
    if quiet:
        out.setdefault("colour", _pick(quiet, seed, "accent"))
    if designs:
        faced = full.get("face", "none") != "none" and name in props.FACE_DESIGN
        out.setdefault("design", _pick([props.FACE_DESIGN[name]] if faced else designs, seed, "design"))
    return out


def _prop(name: str, p: dict, seed: int) -> Art:
    spec = props.PROPS[name]
    face = p.get("face", "none")
    c = Ink(spec.w, spec.h, seed)
    board = props.Board(c, props.COLOURS[p.get("colour", "teal")], p.get("design", ""))
    c.part("body")
    spec.draw(board)
    meta: dict = {"anchors": board.anchors, "text": spec.text}
    if face != "none":
        c.part("face")
        x, y, k = spec.face
        props.object_face(c, x, y, k, face)
        meta["faces"] = (tuple(round(v) for v in (x - 216 * k, y - 146 * k, x + 216 * k, y + 206 * k)),)
        meta["anchors"]["mouth"] = (round(x), round(y + 136 * k))
    return c.frames(), meta


def _choose_place(full: dict, seed: int) -> dict:
    return {"layout": _pick(places.LAYOUTS, seed, "layout"), "scheme": places.pick_scheme(seed)} | full


def _place(name: str, p: dict, seed: int) -> Art:
    c, meta = places.draw_place(name, p["style"], p["shape"], p["layout"], seed, p["scheme"])
    return (c.pages() if p["style"] == "frame" else c.frames()), meta


def _choose_front(name: str, full: dict, seed: int) -> dict:
    out = {"design": _pick(places.LAYOUTS, seed, "design")} | full
    return out | places.front_colours(name, out["design"], seed)


def _front(name: str, p: dict, seed: int) -> Art:
    c, meta = places.draw_front(name, p["shape"], p["design"], seed, p)
    return c.frames(rim=0), meta


def _paper(fn: Callable[..., paper.Result], p: dict, seed: int) -> Art:
    image, text, anchors = fn(**p, seed=seed)
    return [image], {"text": text, "anchors": anchors}


def _choose_letters(full: dict, seed: int) -> dict:
    return full | paper.letter_looks(full["text"], full["size"], seed)


def _colours(first: str) -> list[str]:
    return [first, *(c for c in paper.COLOURS if c != first)]


SHAPE = ["tall", "wide"]
LETTERS = {"text": {"type": "text", "max": 32}, "size": _int(40, 600, 150)}
PAPER: dict[str, tuple[str, Callable[..., paper.Result], dict]] = {
    "paper.page": ("full-page paper background, with or without faint newsprint at its edges", paper.background,
                   {"shape": list(paper.SIZES), "colour": list(paper.PAGES), "news": [True, False]}),
    "paper.turn": ("torn sheet bigger than the frame, for turning the page", paper.wipe,
                   {"shape": list(paper.SIZES), "colour": _colours("teal")}),
    "paper.news": ("torn newspaper whose words are plain rough bars with no letters in them", paper.newsprint,
                   {"w": _int(240, 1800, 700), "h": _int(240, 1800, 900), "sides": ["trbl", "rtb", "ltb", "tb", "lr"]}),
    "paper.strip": ("headline strip with torn ends", paper.strip,
                    {"w": _int(160, 1800, 700), "h": _int(60, 400, 118), "colour": _colours("teal")}),
    "paper.block": ("scissor-cut rectangle for bars, tiles, waffle squares, labels and cards", paper.block,
                    {"w": _int(24, 1800, 160), "h": _int(24, 1800, 160), "colour": _colours("teal")}),
    "paper.dot": ("scissor-cut disc for timelines, dots and number badges", paper.dot,
                  {"size": _int(40, 700, 120), "colour": _colours("teal")}),
    "paper.tape": ("piece of masking tape with ragged ends", paper.tape,
                   {"w": _int(100, 500, 210), "colour": ["cream", "teal", "red"]}),
    "paper.pin": ("push pin seen from above", paper.pin, {"colour": ["teal", "red", "gold", "navy"]}),
    "doc.sheet": ("clean torn sheet for a list or a note. Its edges are torn, so never for source text", paper.torn,
                  {"w": _int(240, 1800, 900), "h": _int(200, 1800, 640), "colour": _colours("white")})}
DECORATION = ("paper.turn", "paper.news", "paper.strip", "paper.tape", "paper.pin", "doc.sheet")
SOURCE = {"source.card": ("plain paper card with a bold frame, for a quote, a rule or a source", source.card,
                          source.CARDS, source.CARD[-1], "source_card"),
          "source.label": ("plain paper label with a bold frame, for a source name or a TO line", source.label,
                           source.LABELS, source.LABEL[-1], "source_label")}


def _first(params: dict) -> dict:
    """Defaults: the first of each list, or the number given. A text has no default."""
    return {k: v[0] if isinstance(v, list) else v["default"] for k, v in params.items()
            if isinstance(v, list) or "default" in v}


@lru_cache(maxsize=1)
def _entries() -> dict[str, Entry]:
    who = ("an original, generic person: anything left out is picked from the seed, and the same person in another "
           "mood lines up exactly; `clothes` replaces the usual clothes of `work`; `item` is for pose hold (form if "
           "left out); `arm` is how high a hold or point is; `lean` is the way the body leans; `side` is the arm that "
           "acts, and at rest it only moves an OFW's suitcase; `apron` is for kasambahay; body full is drawn to the "
           "shoes, desk needs furniture in front. Clothes, hijabs and things worn for a job are generic. Never use "
           "them to show or prove a real person, office, rank, school or religion")
    out = {"person": Entry(who, {k: list(v) for k, v in people.PARAMS.items()}, _person, dict(people.DEFAULTS),
                           people.BLOCKED, marks=people.MARKS, choose=people.choose,
                           picks={k: list(v) for k, v in people.PICKS.items()})}
    for name, spec in props.PROPS.items():
        allowed = props.colours(name)[0]
        params: dict[str, dict | list] = {"colour": allowed} if allowed else {}
        if spec.designs:
            params["design"] = list(spec.designs)
        if spec.face:
            params["face"] = list(props.FACES)
        clash = ()
        if name in props.FACE_DESIGN:
            clash = (({"design": [d for d in spec.designs if d != props.FACE_DESIGN[name]],
                       "face": list(props.FACES[1:])},
                      "this design has no room for a face"),)
        if name == "ballot_box":
            clash = (({"face": ["smug"]}, "a teasing face on a ballot box takes a side"),)
        out[f"prop.{name}"] = Entry(spec.what, params, partial(_prop, name), {"face": "none"} if spec.face else {},
                                    clash, marks=(({}, props.MARKS[name]),) if name in props.MARKS else (),
                                    choose=partial(_choose_prop, name),
                                    picks=({"colour": props.colours(name)[1]} if allowed else {}) |
                                    ({"design": list(spec.designs)} if spec.designs else {}))
    for name, (_, what) in places.PLACES.items():
        params = {"shape": SHAPE, "style": ["card", "frame"], "layout": list(places.LAYOUTS)}
        out[f"place.{name}"] = Entry(f"background, as a picture card or a frame that fills the screen. {what}", params,
                                     partial(_place, name), {"shape": "tall", "style": "card"}, marks=(),
                                     choose=_choose_place,
                                     picks={"layout": list(places.LAYOUTS),
                                            "scheme": {"type": "int", "min": 0, "max": places.SCHEMES - 1}})
    for name, (what, bodies, _) in places.FRONTS.items():
        where = "furniture in front of people, off both sides and the bottom of the frame"
        out[f"front.{name}"] = Entry(f"{where}: {what}", {"shape": SHAPE, "design": list(places.LAYOUTS)},
                                     partial(_front, name), {"shape": "tall"}, marks=(),
                                     choose=partial(_choose_front, name),
                                     picks={"design": list(places.LAYOUTS), "body_colour": list(bodies)} |
                                     ({"stripe_colour": list(places.STRIPES[name])} if name in places.STRIPES else {}))
    for name, (what, fn, params) in PAPER.items():
        marks = (({}, ("decoration",)),) if name in DECORATION else ()
        if name == "paper.page":                      # only this one is plain, pale paper from edge to edge
            marks = (({"news": [True]}, ("decoration",)),
                     ({"news": [False], "colour": ["cream"]}, ("source_page",)))
        out[name] = Entry(what, params, partial(_paper, fn), _first(params), marks=marks)
    for name, (what, fn, sizes, margins, mark) in SOURCE.items():
        params = {"size": list(sizes), "shape": list(source.SHAPES), "texture": list(source.TEXTURES)}
        out[name] = Entry(f"{what}. The seed only changes the paper grain, so two with the same settings match exactly",
                          params, partial(_paper, fn), _first(params), marks=(({}, (mark,)),),
                          sizes={size: source.boxes(size, margins) | {"suits": list(suits)}
                                 for size, suits in sizes.items()})
    what = ("ransom letters, each cut from its own paper: one line of up to 32 characters. Anchors c0, c1... are their "
            "middles. Ask for one character at a time to land them one by one. No dashes, only a plain hyphen")
    out["letters"] = Entry(what, LETTERS, partial(_paper, paper.letters), _first(LETTERS),
                           marks=(({}, ("decoration",)),), choose=_choose_letters,
                           picks={"papers": {"type": "each", "values": list(paper.STYLES)},
                                  "faces": {"type": "each", "values": list(paper.FACES)}})
    return out


def catalogue() -> dict[str, dict]:
    """Every name with:
    - what: one line on what it is
    - params: each setting, with a list of allowed values or the limits of a number or text
    - defaults: what a setting is when it is left out (one that is not listed here is picked by the seed)
    - blocked: combinations that are refused. One applies when every setting listed in `when` has one of its values,
      counting defaults. A setting with no default that is left out never matches.
    - marks: [{"when": ..., "marks": [...]}], matched in the same way. Every one that applies adds its marks, and an
      empty `when` always applies. [] means the piece was checked and never has a mark. See MARKS.
    - picks: each setting the seed can pick when a request leaves it open. `values` is what it can have, in the same
      form as `params`, and `plan` says whether a request can set it too. null means the piece does not use it. A
      setting of type `each` is text with one of its values for each character that is not a space, in order.
    - sizes: for source paper, each size's whole picture (`outer`), paper and text area, measured from the top left of
      the picture, and the videos it suits. Empty for everything else.
    - highlight: for source paper, the one colour that may go behind exact words on it."""
    out = {}
    for name, e in _entries().items():
        out[name] = {"what": e.what, "params": e.params, "defaults": e.defaults,
                     "blocked": [{"when": when, "why": why} for when, why in e.blocked],
                     "marks": [{"when": when, "marks": marks} for when, marks in e.marks],
                     "picks": {k: {"values": v, "plan": k in e.params} for k, v in e.picks.items()}, "sizes": e.sizes}
        if name in SOURCE:
            out[name]["highlight"] = SOURCE_HIGHLIGHT
    return json.loads(json.dumps(out))


def _applies(when: dict[str, list], full: dict) -> bool:
    return all(k in full and full[k] in values for k, values in when.items())


def _marks(entry: Entry, full: dict) -> tuple[str, ...]:
    """The marks of one exact request. Only its settings count, never its seed."""
    found = {m for when, marks in entry.marks if _applies(when, full) for m in marks}
    if found - set(MARKS):
        raise ValueError(f"unknown marks: {sorted(found - set(MARKS))}")
    return tuple(m for m in MARKS if m in found)


def _check(req: Req) -> tuple[Entry, dict]:
    """The entry and the full settings, defaults included."""
    entry = _entries().get(req.name)
    if entry is None:
        raise ValueError(f"unknown piece {req.name!r}")
    if isinstance(req.seed, bool) or not isinstance(req.seed, int):
        raise ValueError(f"{req.name}: the seed must be a whole number, not {req.seed!r}")
    for key, value in req.params.items():
        if key not in entry.params:
            raise ValueError(f"{req.name} has no setting {key!r}; it takes {sorted(entry.params)}")
        allowed = entry.params[key]
        if isinstance(allowed, list):
            if not any(value == a and type(value) is type(a) for a in allowed):
                raise ValueError(f"{req.name}: {key} cannot be {value!r}; choose from {allowed}")
        elif allowed["type"] == "int":
            if isinstance(value, bool) or not isinstance(value, int) or not allowed["min"] <= value <= allowed["max"]:
                raise ValueError(f"{req.name}: {key} must be a whole number from {allowed['min']} to "
                                 f"{allowed['max']}, not {value!r}")
        elif not isinstance(value, str) or not value.strip() or len(value) > allowed["max"]:
            raise ValueError(f"{req.name}: {key} must be 1 to {allowed['max']} characters, not {value!r}")
        elif DASHES & set(value):
            raise ValueError(f"{req.name}: {key} cannot have a dash; use a plain hyphen")
        elif hidden := {ch for ch in value if ch != " " and (ch.isspace() or not ch.isprintable()
                                                             or unicodedata.combining(ch))}:
            raise ValueError(f"{req.name}: {key} has characters that cannot be drawn on their own: {sorted(hidden)!a}")
        elif missing := {ch for ch in value if ch != " " and not any(has_glyph(f, ch) for f in paper.FACES)}:
            raise ValueError(f"{req.name}: no typeface here has {sorted(missing)}")
    if req.name == "letters" and "text" not in req.params:
        raise ValueError("letters needs text")
    full = entry.defaults | req.params
    if req.name == "person" and full["pose"] == "hold":
        full.setdefault("item", "form")
    for when, why in entry.blocked:
        if _applies(when, full):
            raise ValueError(f"{req.name}: {', '.join(f'{k}={full[k]!r}' for k in when)} cannot be used: {why}")
    return entry, full


def _settings(entry: Entry, full: dict, seed: int) -> tuple[tuple[str, Value], ...]:
    """Everything that decides what this piece shows. Drawing is given exactly this and nothing else."""
    chosen = entry.choose(full, seed)
    if changed := [k for k in full if k not in chosen or chosen[k] is not full[k] and chosen[k] != full[k]]:
        raise ValueError(f"{changed} must stay as they were asked for")
    names = {*entry.params, *entry.picks}
    if extra := set(chosen) - names:
        raise ValueError(f"chosen but not listed: {sorted(extra)}")
    if missing := set(entry.picks) - set(chosen):
        raise ValueError(f"listed but not chosen: {sorted(missing)}")
    return tuple((k, chosen.get(k)) for k in sorted(names))


def _write(path: Path, data: bytes) -> None:
    """Write beside the file and then swap it in, so a stopped job never leaves half a file under its real name."""
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temp.write_bytes(data)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _seal(piece: dict, sizes: dict) -> str:
    """A checksum of what a record says, so one that is old, damaged or edited is never believed."""
    return hashlib.sha256(json.dumps([piece, sizes], sort_keys=True).encode()).hexdigest()


def _cached(record: Path) -> Piece | None:
    """The piece on disk, if its record and every picture are whole. A record whose words, marks or settings are
    missing, broken or changed is never loaded: the piece is drawn again."""
    try:
        saved = json.loads(record.read_text(encoding="utf-8"))
        d, sizes = saved["piece"], saved["bytes"]
        if saved["seal"] != _seal(d, sizes) or d["id"] != record.stem or not all(
                isinstance(d[k], list) for k in ("words", "marks", "settings")):
            return None
        if any((record.parent / f).stat().st_size != size for f, size in sizes.items()):
            return None
        return Piece(d["id"], tuple(d["files"]), d["w"], d["h"], tuple(d["ink"]), tuple(tuple(f) for f in d["faces"]),
                     tuple(d["text"]) if d["text"] else None, {k: tuple(v) for k, v in d["anchors"].items()},
                     words=tuple(d["words"]), marks=tuple(d["marks"]), settings=tuple(map(tuple, d["settings"])))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _id(name: str, full: dict, seed: int) -> str:
    key = json.dumps([name, full, seed, ART_VERSION], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(key.encode()).hexdigest()[:20]


def piece_id(req: Req) -> str:
    """The id a request will have, without drawing it. A request that cannot be drawn raises ValueError."""
    return _id(req.name, _check(req)[1], req.seed)


def make(req: Req, out_dir: Path) -> Piece:
    """Draw a piece into out_dir, or reuse it if it is already there."""
    entry, full = _check(req)
    pid = _id(req.name, full, req.seed)
    record = Path(out_dir) / f"{pid}.json"
    marks, settings = _marks(entry, full), _settings(entry, full, req.seed)
    # as text, because Python says True == 1
    if (done := _cached(record)) and done.marks == marks and json.dumps(done.settings) == json.dumps(settings):
        return done
    record.parent.mkdir(parents=True, exist_ok=True)
    with listening() as said:                              # whatever sets type or draws a sign lists it here
        images, meta = entry.draw({k: v for k, v in settings if v is not None}, req.seed)
    sizes = {}
    for i, im in enumerate(images):
        name = f"{pid}_{i}.png" if len(images) > 1 else f"{pid}.png"
        buffer = BytesIO()
        im.save(buffer, "PNG", compress_level=3)
        _write(record.parent / name, buffer.getvalue())
        sizes[name] = buffer.tell()
    alpha = images[0].getchannel("A") if images[0].mode == "RGBA" else None
    ink = alpha.point(lambda v: 255 if v >= VISIBLE else 0).getbbox() if alpha else (0, 0, *images[0].size)
    anchors = {k: (int(x), int(y)) for k, (x, y) in meta.get("anchors", {}).items()}
    anchors.setdefault("top", ((ink[0] + ink[2]) // 2, ink[1]))
    anchors.setdefault("base", ((ink[0] + ink[2]) // 2, ink[3]))
    piece = Piece(pid, tuple(sizes), *images[0].size, ink, meta.get("faces", ()), meta.get("text"), anchors,
                  words=reading_order(said), marks=marks, settings=settings)
    plain = json.loads(json.dumps(asdict(piece)))
    _write(record, json.dumps({"piece": plain, "bytes": sizes, "seal": _seal(plain, sizes)}).encode())
    return piece
