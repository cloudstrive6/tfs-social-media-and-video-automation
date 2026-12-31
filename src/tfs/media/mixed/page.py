"""Mixed format: turns a checked plan into HyperFrames pages, and those pages into the silent picture.

The whole film is laid out on one clock, then cut into spans. A span is a page that can draw any frame in its range:
it holds every scene, page turn and caption seen there, and it runs on film time. So a join between spans is exact even
though each span loads only its own pictures. A span's key covers everything its pixels depend on, so a fix renders
only the spans it changed, and a stale span is never used again. Nothing in the project folder has to be kept: the same
plan, script, words, times and item id always rebuild it.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import random
import re
import shutil
import socket
import subprocess
from pathlib import Path

from PIL import Image

from ...config import ROOT
from ...models import Script, Shot, ShotList
from .. import atlas
from ..atlas_plan import DASHES
from . import layout as L
from . import plan as P
from . import flash
from . import tools as T
from .base import code_version, torn
from .motion import LEAD, animate, landings
from .shots import THUMB
from .tools import BuildError

log = logging.getLogger(__name__)
FPS = P.FPS
LOGO = ROOT / "assets/textures/tfs_logo.png"
LOGO_SHA = "7420b649ca9d3d84dfb999c7939e635098122cd06f3fffd640d0c75fdabb848a"
# A span ends at the next page once it is this long, or before its decoded pictures, page turns included, pass this
# size. Chrome refused decodes at about 270 MB when they all came at once, and HyperFrames decodes pictures too.
SPAN_SECONDS, SPAN_MB = 30.0, 200.0
# Seconds a capture may take: to start, then for each frame. Measured with 2 workers on a desktop PC: about 10 s, then
# 0.07 s a frame. The rest is room for a slower cloud machine.
START_LIMIT, FRAME_LIMIT = 300.0, 0.5
HANDLE = "@thefilipinostandard"   # beside the logo, as in mixed.js
BURST, SCRAPS = 0.34, 1.5         # seconds that the ink lines and the paper scraps of mixed.js stay on screen
FIT = 1.04                        # pictures are stored a little larger than shown, for the camera push


def _sha(*parts: bytes | str) -> str:
    h = hashlib.sha256()
    for p in parts:
        p = p.encode("utf-8") if isinstance(p, str) else p
        h.update(len(p).to_bytes(8, "big") + p)
    return h.hexdigest()


# ---------------------------------------------------------------- captions, exactly as Atlas draws them
def captions(words: list[dict], f: L.Frame, end: float, turns: list[tuple[float, float]] | tuple = ()) -> list[dict]:
    """One line at a time. A line is gone when the next one starts, even when the words' times overlap, and only one
    word is lit at a time.

    `turns` holds (when the page changes, how long its turn takes). A line never goes over from one page to the next:
    words from the change on start a new line. A line Atlas would hold for 0.6 s after its last word goes when the turn
    starts, or when its last word's light goes out if that is later, and always by the moment the page changes. Words
    light up, and stop, exactly when they did before."""
    groups, group = [], []
    widest = f.w * 0.86 - 26
    for i, w in enumerate(words):
        if any(d in w["w"] for d in DASHES):
            raise BuildError(f"caption word {w['w']!r} has a dash")
        trial = " ".join(x["w"] for x in [*group, w])
        apart = group and any(group[-1]["t0"] < t - 0.5 / FPS <= w["t0"] for t, _ in turns)
        if group and (apart or len(trial) > f.cap_chars or L.width(trial, "mont", f.cap_font) > widest):
            groups.append(group)
            group = []
        group.append(w)
        if L.width(" ".join(x["w"] for x in group), "mont", f.cap_font) > widest:
            raise BuildError(f"the caption word {w['w']!r} is wider than the screen")
        if w.get("brk") or i == len(words) - 1:
            groups.append(group)
            group = []
    frame = 1 / FPS
    flat = [w for g in groups for w in g]
    begins: list[float] = []
    for w in flat:                                        # starts always move forward, one frame apart at least
        begins.append(round(max(w["t0"], begins[-1] + frame) if begins else max(0.0, w["t0"]), 4))
    out, k = [], 0
    for g in groups:
        a, n = begins[k], k + len(g)
        nxt = begins[n] if n < len(flat) else end
        line = {"a": a, "b": min(nxt, end, round(max(x["t1"] for x in g) + 0.6, 4)), "words": []}
        for j, w in enumerate(g):
            later = begins[k + j + 1] if k + j + 1 < len(flat) else end
            line["words"].append({"w": w["w"], "a": begins[k + j], "b": min(round(w["t1"] + 0.02, 4), later),
                                  **({"key": True} if w.get("key") else {})})
        for t, d in turns:
            if line["a"] < t and t - d / 2 < line["b"]:
                line["b"] = round(min(line["b"], t, max(t - d / 2, line["words"][-1]["b"])), 4)
        out.append(line)
        k = n
    return [c for c in out if c["b"] > c["a"]]


# ---------------------------------------------------------------- the film as data
def _untimed(found: P.Found) -> str:
    return "the plan cannot be timed: " + "; ".join(f"scene {sid}: {msg}" for sid, msg in found[:6])


def film(plan: P.MixedPlan, script: Script, words: list[dict], starts: list[float], total: float,
         size: tuple[int, int], item_id: str, work: Path, hook: str, cards: list[dict] | tuple = ()) -> dict:
    """The whole film on one clock, from a plan that layout.direct has finished. Draws the pieces it needs into
    work/pieces, and never chooses a layout itself."""
    f, artist = L.frame(size), L.library_artist(work)
    pages, found = P.timeline(plan, script, words, starts, total, cards, f.vertical)
    if found:
        raise BuildError(_untimed(found), found[0][0])
    if bad := [*P.hook_problems(plan, pages, hook), *((p.spec.scene, "has no layout; run layout.direct first")
                                                      for p in pages if not p.spec.layout)]:
        raise BuildError(_untimed(bad).replace("timed", "built"), bad[0][0])
    frames = round(total * FPS)
    total = frames / FPS
    looks = P.review_times(starts, total)
    try:
        sheets, turns = L.whole(pages, size, item_id, artist)
    except (L.Fit, L.Refused) as e:
        raise BuildError(f"a page no longer fits its saved layout: {e}") from e
    return {"id": "tfs-" + "".join(c if c.isalnum() else "-" for c in item_id), "w": f.w, "h": f.h, "total": total,
            "all": frames, "mark": f.mark is not None, "push": round(L.CAMERA - 1, 4), "shake": L.SHAKE,
            "hook": " ".join(hook.split()), "leave": P.LEAVE, "ledge": _ledge(f, item_id),
            "pages": sheets, "turns": turns, "item": item_id,
            "listed": L.listing(L.describe(pages, sheets, turns, artist), size, item_id),
            "caps": captions(words, f, pages[-1].end, [(u["t"], u["d"]) for u in turns]),
            "looks": [[s.id, t] for s, t in zip(script.scenes, looks)],
            "pieces": str(Path(work) / "pieces")}


OVERLAY = 1                       # goes up whenever the format of `overlay` changes
# what this code draws itself, with no words and no library drawing in it
SHAPES = ("cut", "ink", "curl", "rule", "tail", "tick", "string", "cells")


def overlay(spec: dict) -> dict:
    """Everything on screen that layout.finished's list leaves out, so the two lists together have it all:
    {"captions": [{"text", "start", "end", "lit": [{"word", "start", "end"}]}],
     "watermark": [{"text", "file", "sha256", "start", "end"}], "shapes": [{"where", "what", "count", "start", "end"}]}

    Frames are counted as in that list, and it says what it is true for in the same way. `lit` is when each word is
    lit, `where` is the page and the piece, and shapes are plain paper, lines, highlights, bars, ink lines, scraps,
    page edges and the caption ledge. A highlight, line or bar is listed with its piece, even before it is drawn in."""
    end, now = spec["all"], L.first_frame
    caps = []
    for c in spec["caps"]:
        a, b = now(c["a"]), min(end, now(c["b"]))
        lit = [{"word": i, "start": max(a, now(w["a"])), "end": b if w.get("key") else min(b, now(w["b"]))}
               for i, w in enumerate(c["words"])]
        if b > a:
            caps.append({"text": " ".join(w["w"] for w in c["words"]), "start": a, "end": b,
                         "lit": [x for x in lit if x["end"] > x["start"]]})
    shapes = [{"where": "ledge", "what": "ledge", "count": 1, "start": 0, "end": end}]

    def show(where: str, what: str, a: int, b: int, count: int = 1) -> None:
        if b > a:
            shapes.append({"where": where, "what": what, "count": count, "start": a, "end": b})

    for s in spec["pages"]:
        first, last = now(s["show"][0]), min(end, now(s["show"][1]))
        for n in s["nodes"]:
            a = first if n["on"] is None else max(first, now(n["on"]))
            b = last if n["off"] is None else min(last, now(n["off"]))
            _shapes(f"{s['key']}/{n['id']}", n, a, b, show)
            for what, count, lasts in (("burst", 1, BURST), ("scrap", len(n.get("scraps") or ()), SCRAPS)):
                if count and (what != "burst" or n.get("burst")):
                    t = n["in"]["t"]
                    show(s["key"], what, max(first, now(t)), min(last, now(t + lasts)), count)
    for u in spec["turns"]:
        a, b = now(u["t"] - u["d"] / 2), min(end, now(u["t"] + u["d"] / 2))
        for n in u["nodes"]:
            _shapes(f"turn/{n['id']}", n, a, b, show)
        if u["reveal"]:
            show("turn", "flap" if u["kind"] == "fold" else "rim", a, b)
    mark = [{"text": "TFS", "file": "tfs_logo.png", "sha256": LOGO_SHA}, {"text": HANDLE, "file": "", "sha256": ""}]
    return {**{k: v for k, v in spec["listed"].items() if k != "pages"}, "format": OVERLAY, "frames": end,
            "captions": caps, "watermark": [{**m, "start": 0, "end": end} for m in mark if spec["mark"]],
            "shapes": shapes}


def _shapes(where: str, n: dict, a: int, b: int, show) -> None:
    for p in n["parts"]:
        if p["t"] in SHAPES:
            show(where, p["t"], a, b, p["n"] if p["t"] == "cells" else 1)
        if p.get("hl"):
            show(where, "highlight", a, b, len(p["hl"]))


def _ledge(f: L.Frame, item_id: str) -> dict:
    """The dark ledge captions sit on. It is part of the scene, with one colour for the whole film."""
    x, y, w, h = L.ledge_box(f)
    outer, face = torn(w, h, random.Random(f"{item_id}:ledge"), "", 3)
    return {"x": x, "y": y, "w": w, "h": h, "outer": outer, "face": face,
            "c": L.LEDGE[L.number(item_id, "ledge") % len(L.LEDGE)]}


def _pictures(*nodes: dict) -> list[dict]:
    return [p for n in nodes for p in n["parts"] if p["t"] == "img"]


def _megabytes(*nodes: dict) -> float:
    """Decoded size of these nodes' pictures, as stored."""
    return sum(p["w"] * p["h"] * FIT ** 2 * 4 * sum(map(len, p["files"]))
               for p in _pictures(*nodes)) / 1e6


def spans(spec: dict) -> list[tuple[int, int]]:
    """Frame ranges (first, after last). A Short is always one range, so it is captured whole. In a long-form, a span
    only ends once a page turn is over, so only the span before a join needs two pages there. `render` refuses a film
    in more than one, because separate captures of the same film have not matched."""
    if spec["h"] > spec["w"]:
        return [(0, spec["all"])]
    cuts, start, mb = [0], 0.0, 0.0
    turns = {u["t"]: u["nodes"] for u in spec["turns"]}
    for sheet, nxt in zip(spec["pages"], [*spec["pages"][1:], None]):
        cost = _megabytes(*sheet["nodes"], *turns.get(sheet["t0"], []))
        after = _megabytes(*nxt["nodes"], *turns.get(nxt["t0"], [])) if nxt else 0.0
        done = sheet["t0"] + P.TURN / 2
        mb += cost
        # this page starts a new span if there is time for one, or if the page after it would make this one too big
        if sheet["t0"] > 0 and (done - start >= SPAN_SECONDS or mb + after > SPAN_MB) and done < spec["total"] - 1:
            cuts.append(math.ceil(done * FPS))
            start, mb = cuts[-1] / FPS, cost
    return list(zip(cuts, [*cuts[1:], spec["all"]]))


def part_of(spec: dict, a: int, b: int) -> dict:
    """Everything that can be seen from frame a up to frame b."""
    seen = lambda x, y: L.first_frame(x) < b and L.first_frame(y) > a  # noqa: E731
    out = {k: v for k, v in spec.items() if k not in ("pieces", "all", "looks", "listed", "item")}
    return {**out, "frame0": a, "frames": b - a,
            "pages": [p for p in spec["pages"] if seen(*p["show"])],
            "turns": [u for u in spec["turns"] if seen(u["t"] - u["d"] / 2, u["t"] + u["d"] / 2)],
            "caps": [c for c in spec["caps"] if seen(c["a"], c["b"])]}


# ---------------------------------------------------------------- the project folder
def _logo() -> Path:
    if not LOGO.exists() or hashlib.sha256(LOGO.read_bytes()).hexdigest() != LOGO_SHA:
        raise BuildError("the watermark picture is missing or is not the channel logo (assets/textures/tfs_logo.png)")
    return LOGO


def _store(part: dict, pieces: Path, out: Path) -> None:
    """Copies of a piece's pictures, cut to their ink and scaled to the size they are shown. Missing or broken pieces
    stop the build."""
    crop = tuple(part["crop"])
    k = min(1.0, part["w"] * FIT / (crop[2] - crop[0]))
    size = (max(1, round((crop[2] - crop[0]) * k)), max(1, round((crop[3] - crop[1]) * k)))
    names = []
    for group in part["files"]:
        names.append([])
        for name in group:
            try:
                with Image.open(pieces / name) as im:
                    solid = im.mode == "RGB"              # a full page: a JPEG is a tenth of the size
                    unique = L.number(name, crop, size, part.get("fade"))
                    stored = f"{Path(name).stem}-{unique:08x}.{'jpg' if solid else 'png'}"
                    names[-1].append(stored)
                    if (out / stored).exists():
                        continue
                    cut = (im if solid else im.convert("RGBA")).crop(crop)
                    cut = cut if cut.size == size else cut.resize(size, Image.Resampling.LANCZOS)
                    if part.get("fade"):
                        tone = Image.new(cut.mode, size, part["fade"])
                        if not solid:                     # a place that fills the frame has no see-through part
                            tone.putalpha(cut.getchannel("A"))
                        cut = Image.blend(cut, tone, 0.42)
                    cut.save(out / stored, **({"quality": 93, "subsampling": 0} if solid else {"compress_level": 3}))
            except OSError as e:
                raise BuildError(f"the drawing {name} is missing or cannot be read: {e}") from e
    part["files"] = names


# Each page's own rules (CSP): only its own files, its own inline code and data, and nothing it could connect to.
RULES = ("default-src 'none'; script-src 'self' file: 'unsafe-inline'; style-src 'self' file: 'unsafe-inline'; "
         "img-src 'self' file: data:; font-src 'self' file: data:; media-src 'self' file: data:; "
         "connect-src 'self'; worker-src 'none'; frame-src 'none'; object-src 'none'; base-uri 'none'; "
         "form-action 'none'")


def _html(span: dict, f: L.Frame) -> str:
    u = min(f.w, f.h) / 1080 * (1.25 if f.vertical else 1.35)         # Atlas's own unit, for its caption style
    ring = max(2, round((2.4 if f.vertical else 2.6) * u))
    shadow = ",".join(f"{x * ring:.1f}px {y * ring:.1f}px 0 rgba(15,20,32,.92)" for x, y in
                      ((1, 0), (-1, 0), (0, 1), (0, -1), (.7, .7), (-.7, .7), (.7, -.7), (-.7, -.7)))
    style = (f"width:{f.w}px;height:{f.h}px;--cap-top:{f.h * (0.72 if f.vertical else 0.86):.1f}px;"
             f"--cap-left:{f.w * 0.07:.1f}px;--cap-width:{f.w * 0.86:.1f}px;"
             f"--cap-font:{f.cap_font}px;--cap-pad:{round(4 * u)}px {round(8 * u)}px;--cap-ring:{shadow}")
    runtime = ROOT / "engine/runtime"
    css, js = ((runtime / name).read_text(encoding="utf-8") for name in ("mixed.css", "mixed.js"))
    data = json.dumps(span, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).replace("</", "<\\/")
    # HyperFrames needs a length before the pictures have loaded, and only then waits for the timeline. Without one it
    # fails a good page and, in 0.8.81, never exits. If the timeline never comes, a strict render fails (_capture).
    return (f'<!doctype html><html><head><meta charset="utf-8">'
            f'<meta http-equiv="Content-Security-Policy" content="{RULES}"><style>{css}</style></head><body>'
            f'<div id="stage" data-composition-id="{span["id"]}" data-start="0" data-fps="{FPS}" '
            f'data-duration="{span["frames"] / FPS!r}" '
            f'data-width="{atlas._pad16(f.w)}" data-height="{atlas._pad16(f.h)}" style="{style}"></div>'
            f'<script src="gsap.min.js"></script>'
            f"<script>window.SPEC={data};</script><script>{js}</script></body></html>")


def _write(spec: dict, ranges: list[tuple[int, int]], project: Path, size: tuple[int, int]) -> Path:
    json.dumps(spec["turns"], allow_nan=False)  # before converting turn times to frame numbers
    f = L.frame(size)
    shared = {"gsap.min.js": atlas.ENGINE / "node_modules/gsap/dist/gsap.min.js",
              "paper.jpg": atlas.TEXTURES / ("paper_v.jpg" if f.vertical else "paper.jpg"),
              **{path.name: path for path, _, _ in L.FONTS.values()}}
    if spec["mark"]:
        shared["tfs_logo.png"] = _logo()
    missing = [name for name, src in shared.items() if not Path(src).exists()]
    if missing:
        raise BuildError(f"these files are missing: {', '.join(missing)}")
    tmp = project.with_name(project.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    pics = tmp / "a"
    pics.mkdir(parents=True)
    nodes = [n for sheet in spec["pages"] for n in sheet["nodes"]] + [n for u in spec["turns"] for n in u["nodes"]]
    for p in {id(p): p for p in _pictures(*nodes)}.values():
        _store(p, Path(spec["pieces"]), pics)
    engine = (ROOT / "engine/package-lock.json").read_text(encoding="utf-8")
    from . import library
    # both versions are a record for reviewers. The keys already change with everything that changes a pixel
    manifest = {"film": spec["id"], "size": list(size), "frames": spec["all"], "art_version": library.ART_VERSION,
                "code_version": code_version(), "spans": []}
    for n, (a, b) in enumerate(ranges):
        span, folder = part_of(spec, a, b), tmp / f"span{n:03d}"
        span.update(textures=["paper.jpg"], fonts=['400 60px "Anton"', '800 60px "Montserrat"',
                                                  '700 60px "Courier Prime"'])
        nodes = [n for s in span["pages"] for n in s["nodes"]] + [n for u in span["turns"] for n in u["nodes"]]
        names = sorted({name for p in _pictures(*nodes) for g in p["files"] for name in g})
        (folder / "a").mkdir(parents=True)
        for name in names:
            shutil.copy2(pics / name, folder / "a" / name)
        for name, src in shared.items():
            shutil.copy2(src, folder / name)
        html = _html(span, f)
        (folder / "index.html").write_text(html, encoding="utf-8", newline="\n")
        files = {p.relative_to(folder).as_posix(): T.sha(p.read_bytes()) for p in sorted(folder.rglob("*"))
                 if p.is_file()}
        manifest["spans"].append({"dir": folder.name, "frame0": a, "frames": b - a, "files": files,
                                  "mb": round(_megabytes(*nodes)),
                                  "key": _sha(json.dumps(files, sort_keys=True), engine, str(FPS))[:20]})
    shutil.rmtree(pics)
    records = {"film.json": {k: v for k, v in spec.items() if k not in ("pieces", "listed")}}
    if "listed" in spec:                                      # a thumbnail is one picture, with no lists of its own
        records |= {"pages.json": spec["listed"], "overlay.json": overlay(spec)}
    for name, what in records.items():
        (tmp / name).write_text(json.dumps(what, ensure_ascii=False, sort_keys=True, allow_nan=False),
                                encoding="utf-8", newline="\n")
    manifest["records"] = {name: T.sha((tmp / name).read_bytes()) for name in records}
    (tmp / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8", newline="\n")
    shutil.rmtree(project, ignore_errors=True)
    tmp.replace(project)
    return project


def build(plan: P.MixedPlan, script: Script, words: list[dict], starts: list[float], total: float,
          size: tuple[int, int], item_id: str, work: Path, hook: str, approved: str,
          cards: list[dict] | tuple = ()) -> Path:
    """The project folder. `plan` is layout.direct's result, exactly as it was checked and reviewed: `approved` is its
    layout.approval, kept from then. `hook` is the approved opening line. `starts`, `total` and `cards` come from
    atlas_plan.assemble and `words` from
    atlas_plan.caption_words; `work` can be empty. Raises BuildError if anything is missing."""
    if approved != L.approval(plan, script, size, item_id, hook):
        raise BuildError("this is not the exact result that was checked and reviewed (or the code or art has "
                         "changed since), so check and review it again")
    spec = film(plan, script, words, starts, total, size, item_id, Path(work), hook, cards)
    return _write(spec, spans(spec), Path(work) / "mixed", size)


def load(project: Path) -> dict:
    """The manifest, after checking that every file is still exactly the one that was built."""
    manifest = json.loads((project / "manifest.json").read_text(encoding="utf-8"))
    for s in manifest["spans"]:
        for name, sha in s["files"].items():
            path = project / s["dir"] / name
            if not path.exists() or T.sha(path.read_bytes()) != sha:
                raise BuildError(f"{s['dir']}/{name} is missing or was changed after the build")
    for name, sha in manifest["records"].items():
        if not (project / name).exists() or T.sha((project / name).read_bytes()) != sha:
            raise BuildError(f"{name} is missing or was changed after the build")
    return manifest


# ---------------------------------------------------------------- capture
def _ff(*args: str) -> str:
    r = subprocess.run(list(args), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise BuildError(f"{args[0]} failed: {r.stderr[-800:]}")
    return r.stdout


def _verify(video: Path, frames: int, size: tuple[int, int]) -> None:
    """Every frame is there, evenly spaced, at the right size."""
    info = json.loads(_ff("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:packet=pts_time", "-of", "json", str(video)))
    times = sorted(float(p["pts_time"]) for p in info["packets"])
    gaps = [b - a for a, b in zip(times, times[1:])]
    got = (info["streams"][0]["width"], info["streams"][0]["height"])
    if len(times) != frames or got != tuple(size) or any(abs(g - 1 / FPS) > 0.002 for g in gaps):
        raise BuildError(f"{video.name} has {len(times)} frames at {got}, with steps of "
                         f"{min(gaps, default=0):.4f} to {max(gaps, default=0):.4f} s; it needs {frames} even frames "
                         f"at {tuple(size)}")


WORKERS = "1"                     # more than one is another kind of join, and only 1 is allowed
# What HyperFrames 0.8.81 prints when it gets over a fault by capturing some frames again, or with other settings. That
# film is not used. Finding none of these lines does not prove that there was no fault.
RECOVERED = re.compile(r"[^\n]*(?:\bretrying\b|single-encoder streaming|capture-attempt-[1-9])[^\n]*", re.I)
LAUNCHED = re.compile(r"\[BrowserManager\] Browser launched \(([^,]+), (\w+), gl=([^,]*), headlessShell=(\w+)")


def _used(log_file: Path) -> dict:
    """What HyperFrames itself says it launched. An installed browser is no proof that it was the one used."""
    text = log_file.read_text(encoding="utf-8", errors="replace")
    if found := RECOVERED.search(text):
        raise BuildError(f"HyperFrames recovered from a fault while it captured this: {found.group(0).strip()[:300]}")
    said = LAUNCHED.findall(text)
    if not said or any(T.CHROME not in version or shell != "true" for version, _, _, shell in said):
        raise BuildError(f"HyperFrames did not say it used its own browser {T.CHROME}: {said or 'no launch line'}")
    return {"launched": said[0][0], "capture": said[0][1], "gl": said[0][2]}


def _capture(project: Path, span: dict, size: tuple[int, int], out: Path) -> None:
    w, h = size
    cw, ch = atlas._pad16(w), atlas._pad16(h)
    raw = out.with_name(out.stem + ".raw.mp4")
    part = out.with_name(out.stem + ".part.mp4")
    said = out.with_suffix(".log")                        # kept only if the capture fails
    try:
        added = T.hyperframes(["render", "--fps", str(FPS), "--quality", "standard", "--workers", WORKERS,
                               "--no-best-effort",
                       "--no-browser-gpu", "--player-ready-timeout", "120000", "-o", str(raw.resolve())],
                      project / span["dir"], span["files"], START_LIMIT + FRAME_LIMIT * span["frames"],
                              said)
        if added:
            log.info("mixed: HyperFrames added these files: %s", ", ".join(added))
        _used(said)
        _ff("ffmpeg", "-y", "-v", "error", "-i", str(raw), "-map", "0:v", "-c", "copy", "-bsf:v",
            f"h264_metadata=crop_right={cw - w}:crop_bottom={ch - h}", str(part))
        _verify(part, span["frames"], size)
        part.replace(out)
        said.unlink(missing_ok=True)
    finally:
        raw.unlink(missing_ok=True)
        part.unlink(missing_ok=True)


def _tidy(store: Path, film_id: str, keys: list[str]) -> tuple[int, int]:
    """Deletes the spans this film used before and does not use now, then notes the ones it uses. A span is only ever
    deleted if this film's own list names it and no other film's does. Returns how many, and their size in bytes."""
    notes = store / f"{film_id}.spans.json"
    lists = {}
    for path in store.glob("*.spans.json"):
        try:
            got = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            got = None
        if not isinstance(got, list) or not all(isinstance(k, str) and re.fullmatch(r"[0-9a-f]{20}", k) for k in got):
            log.warning("mixed: %s cannot be read, so no old span is deleted", path.name)
            return 0, 0
        lists[path] = set(got)
    others = set().union(*(used for path, used in lists.items() if path != notes))
    old = [store / f"{k}.mp4" for k in sorted(lists.get(notes, set()) - set(keys) - others)]
    old = [p for p in old if p.is_file()]
    size = sum(p.stat().st_size for p in old)
    part = notes.with_name(notes.name + ".part")
    part.write_text(json.dumps(sorted(set(keys))), encoding="utf-8")
    for p in old:
        p.unlink()
    part.replace(notes)
    return len(old), size


def _one_part(manifest: dict) -> None:
    if len(manifest["spans"]) != 1:
        raise BuildError(f"this film is in {len(manifest['spans'])} parts. Parts may not be joined, because separate "
                         "captures of the same film have not matched")


def render(project: Path, out: Path, keep: Path | None = None) -> Path:
    """The silent film, captured whole. Parts already in `keep` are used again and new ones are added, so a fix renders
    only what changed. Put `keep` outside work/, which a fix deletes. A temporary capture fault is tried once more,
    once in all, and what the failed capture printed is kept beside the parts as a .log file.
    `out` appears only when it is complete and has passed its checks, flashes included. Only then are parts that this
    film no longer uses deleted from `keep`."""
    manifest, out = load(project), Path(out)
    _one_part(manifest)
    size, store = tuple(manifest["size"]), Path(keep) if keep else project / "video"
    store.mkdir(parents=True, exist_ok=True)
    spare, videos = 1, []
    for span in manifest["spans"]:
        video = store / f"{span['key']}.mp4"
        videos.append(video)
        if video.exists():
            _verify(video, span["frames"], size)
            continue
        while True:
            try:
                _capture(project, span, size, video)
                break
            except BuildError as e:
                if not spare or not e.temporary:
                    raise BuildError(f"could not capture {span['dir']}: {e}") from e
                spare -= 1
                log.warning("mixed: capture of %s failed, trying once more: %s", span["dir"], e)
    part = out.with_name(out.stem + ".part.mp4")
    listing = out.with_name(out.stem + ".part.txt")
    try:
        listing.write_text("ffconcat version 1.0\n" + "".join(
            f"file '{v.resolve().as_posix()}'\nduration {s['frames'] / FPS:.6f}\n"
            for v, s in zip(videos, manifest["spans"])), encoding="utf-8")
        _ff("ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-map", "0:v", "-c",
            "copy", str(part))
        _verify(part, manifest["frames"], size)
        bars = atlas.edge_bars(part)
        if bars:
            raise BuildError(f"the film has a black bar at: {', '.join(bars)}")
        flashes = flash.check(part, size)
        part.replace(out)
    finally:
        part.unlink(missing_ok=True)
        listing.unlink(missing_ok=True)
    keys = [s["key"] for s in manifest["spans"]]
    gone, freed = _tidy(store, manifest["film"], keys)
    kept = sum((store / f"{k}.mp4").stat().st_size for k in set(keys))
    log.info("mixed: %s is %.1f MB in %d spans (%.1f MB kept for fixes); %d old spans deleted (%.1f MB); most flashes "
             "in a second: %d, red %d", out.name, out.stat().st_size / 1e6, len(keys), kept / 1e6, gone, freed / 1e6,
             flashes.general, flashes.red)
    return out


# Runs in Node with the puppeteer-core that HyperFrames installs. It waits for each page's own ready signal, and any
# page error or network request is an error. `hyperframes snapshot` hides a page that failed to load: it returned a
# picture of the first frame for every time asked for, with no error.
BROWSER = r"""
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";
import { readFileSync } from "node:fs";
const job = JSON.parse(readFileSync(0, "utf8"));
const find = createRequire(job.engine + "/node_modules/hyperframes/package.json");
const { default: puppeteer } = await import(pathToFileURL(find.resolve("puppeteer-core")));
// Settings meant to send everything that is not a local file to a port on this machine that nothing listens on
// ("<-loopback>" takes away Chrome's own exceptions for local addresses), to look up no names, and to turn off Chrome's
// own background requests. The pages' own rules (CSP) and the request check below come on top. None of this proves
// that Chrome makes no request of its own.
const LOCAL = { bypass: "<-loopback>", names: "MAP * ~NOTFOUND" };
const ARGS = ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu", "--font-render-hinting=none",
  "--force-color-profile=srgb", "--allow-file-access-from-files", `--proxy-server=http://127.0.0.1:${job.closed}`,
  `--proxy-bypass-list=${LOCAL.bypass}`, `--host-resolver-rules=${LOCAL.names}`, "--dns-prefetch-disable",
  "--disable-quic", "--no-pings", "--no-first-run", "--disable-background-networking", "--disable-component-update",
  "--disable-domain-reliability", "--disable-sync", "--disable-default-apps", "--disable-extensions",
  "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"];
// Chrome uses the last value of a setting that is given twice, so a setting may only be repeated with the same value
const settings = (list) => {
  const all = new Map();
  for (const a of list.filter((x) => x.startsWith("-"))) {
    const key = a.split("=", 1)[0], value = a.slice(key.length + 1);
    if (all.has(key) && all.get(key) !== value) throw new Error(`${key} is both "${all.get(key)}" and "${value}"`);
    all.set(key, value);
  }
  return all;
};
const planned = settings(await puppeteer.defaultArgs({ headless: true, args: [...ARGS] }));
for (const [key, value] of settings(ARGS))
  if (planned.get(key) !== value) throw new Error(`the browser would not be given ${key}=${value}`);
// launch
const browser = await puppeteer.launch({ executablePath: job.chrome, headless: true, args: [...ARGS] });
const given = settings(browser.process().spawnargs.slice(1)), profile = given.get("--user-data-dir") || "";
const extra = [...given.keys()].filter((k) => !planned.has(k)).sort().join();
if (extra !== "--remote-debugging-port,--user-data-dir" || !profile.includes("puppeteer_dev_chrome_profile-")
  || [...planned].some(([key, value]) => given.get(key) !== value)) {
  await browser.close();
  throw new Error(`the browser did not start with exactly the planned settings: ${JSON.stringify([...given])}`);
}
const version = await browser.version();
if (!version.endsWith("/" + job.version)) { await browser.close(); throw new Error(`the browser is ${version}`); }
const out = [];
try {
  for (const span of job.spans) {
    const page = await browser.newPage();
    const errors = [], home = pathToFileURL(span.page).href.replace(/[^/]*$/, "");
    const allowed = (url) => url.startsWith(home) || url.startsWith("data:");
    page.on("pageerror", (e) => errors.push(String((e && e.message) || e)));
    page.on("console", (m) => { if (/Content Security Policy/i.test(m.text())) errors.push(m.text()); });
    await page.setBypassServiceWorker(true);
    await page.setRequestInterception(true);
    page.on("request", (r) => {
      if (allowed(r.url())) return r.continue();
      errors.push("asked for something outside its folder: " + r.url());
      return r.abort();
    });
    await page.setViewport({ width: job.w, height: job.h });
    await page.goto(pathToFileURL(span.page).href, { waitUntil: "load", timeout: 60000 });
    // a script error can stop the page before it can say anything itself, so each wait is short and checks for one
    let state = null;
    for (let n = 0; n < 1200 && !state && !errors.length; n++) {
      state = await page.evaluate(() => window.MIXED && (window.MIXED.ready || window.MIXED.error) && window.MIXED);
      if (!state) await new Promise((done) => setTimeout(done, 100));
    }
    if (!state && !errors.length) errors.push("the page was not ready after 120 s");
    const error = state && state.error;
    if (error || errors.length) throw new Error(`${span.page}: ${error || errors[0]}`);
    if (job.hide) await page.addStyleTag({ content: `${job.hide}{visibility:hidden!important}` });
    const asked = JSON.stringify([span.frames, span.frame0, job.fps]);
    if (job.look) out.push(...await page.evaluate(`(${job.look})(${asked})`));
    for (const [frame, file] of span.stills) {
      const at = await page.evaluate(async (t) => {
        const film = Object.values(window.__timelines)[0];
        film.time(t, false);
        for (const i of document.images) if (getComputedStyle(i).visibility !== "hidden") await i.decode();
        await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
        return film.time();
      }, (frame - span.frame0) / job.fps);
      if (Math.abs(at * job.fps - (frame - span.frame0)) > 0.01) throw new Error(`frame ${frame} is at ${at} s`);
      await page.screenshot({ path: file, clip: { x: 0, y: 0, width: job.w, height: job.h } });
      out.push(frame);
    }
    if (errors.length) throw new Error(`${span.page}: ${errors[0]}`);
    await page.close();
  }
} finally {
  await browser.close();
}
process.stdout.write(JSON.stringify(out));
"""


def open_pages(spans: list[dict], size: tuple[int, int], look: str = "", hide: str = "") -> str:
    """Runs BROWSER on these pages, in HyperFrames' own browser, with everything outside the pages' folders blocked."""
    T.browser_record()
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))                         # held but never listened on, so nothing else can use it
        job = {"engine": str(atlas.ENGINE), "chrome": str(T.chrome()), "version": T.CHROME,
               "closed": closed.getsockname()[1], "fps": FPS, "spans": spans, "look": look, "hide": hide,
               "w": size[0], "h": size[1]}
        return T.run([T.node(), "--input-type=module", "-e", BROWSER],
                     START_LIMIT + 2 * sum(len(s["frames"]) for s in spans), feed=json.dumps(job))


def browse(project: Path, frames: list[int], look: str = "", stills: dict[int, Path] | None = None,
           hide: str = "", backwards: bool = False) -> list:
    """Opens the built pages in one browser and goes to each frame: to run `look` in the page and return what it
    says, or to save `stills`, with anything that matches `hide` left out. `backwards` saves the last still first. A
    browser that fails is an error, never an empty answer."""
    manifest, project, stills = load(project), Path(project), stills or {}
    spans = []
    for s in manifest["spans"]:
        mine = [x for x in frames if s["frame0"] <= x < s["frame0"] + s["frames"]]
        if mine:
            spans.append({"page": str((project / s["dir"] / "index.html").resolve()), "frame0": s["frame0"],
                          "frames": mine,
                          "stills": [[x, str(stills[x])] for x in mine[::-1 if backwards else 1] if x in stills]})
    try:
        return json.loads(open_pages(spans, tuple(manifest["size"]), look, hide))
    except (OSError, BuildError) as e:
        raise BuildError(f"the browser check failed: {e}") from e
    except ValueError as e:
        raise BuildError(f"the browser check gave no result: {e}") from e


def snapshot(project: Path, times: list[float], out_dir: Path) -> list[Path]:
    """Still pictures at these film times, in the same order, each checked to be at its own frame."""
    manifest, out_dir = load(project), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    frames = [min(manifest["frames"] - 1, max(0, round(t * FPS))) for t in times]
    files = {x: (out_dir / f"still-{x:06d}.png").resolve() for x in frames}
    for path in files.values():
        path.unlink(missing_ok=True)                      # never hand back an old picture
    done = browse(project, sorted(files), stills=files)
    missing = [x for x, path in files.items() if x not in done or not path.exists()]
    if missing:
        raise BuildError(f"these frames gave no still: {missing}")
    return [files[x] for x in frames]


# ---------------------------------------------------------------- what the sound mix and the review team need
CARD = {"document": "document", "number": "stat", "waffle": "stat", "line": "stat", "bars": "bars",
        "compare": "bars", "timeline": "timeline", "steps": "timeline", "checklist": "quote", "headline": "quote"}


def _describe(page: P.Page, t: float) -> str:
    """What the page shows at time t, in plain words."""
    s, up = page.spec, lambda key: page.cues.get(key, 0.0) <= t
    if page.card:
        return f"chapter card {page.card.get('num', '')}: {page.card.get('text', '')}"
    bits = [f"'{s.text}'" if s.text and up("text") else "a paper cover" if s.kind == "peak" else "",
            f"key figure {s.big}" if s.big and up("big") else "",
            f"quote \"{s.quote}\"" if s.quote else "", f"source {s.source}" if s.source else ""]
    for i, it in enumerate(s.items):
        if up(f"item{i}"):
            bits.append(" ".join(x for x in (it.value, it.text, it.mark, f"({it.art.name})" if it.art.name else "")
                                 if x))
    for c, p in enumerate(s.cast):
        m = max((m for m in range(len(p.moods)) if m == 0 or page.cues.get(f"mood{c}.{m}", 1e9) <= t), default=0)
        bits.append(f"{p.who} looking {p.moods[m].mood}" + (f", asking '{p.says}'" if p.says and up(f"says{c}")
                                                           else ""))
    return f"{s.kind}: " + "; ".join(b for b in bits if b)


def shots(plan: P.MixedPlan, script: Script, words: list[dict], starts: list[float], total: float,
          cards: list[dict] | tuple = ()) -> tuple[list[dict], ShotList]:
    """(sound cues, review list). The cues are Atlas-style shots for sfx_v2.mix only, kept in memory: never write them
    to atlas_shots.json, because qa.py would then move its review frames. Each event uses the Atlas kind whose sound
    falls on an exact time:
    - `title` with a mat: a chapter card
    - `split`: a page turn or a torn cover (a swish)
    - `dates`: a piece landing (a slap; a key figure of 0 is the reveal)
    - `checklist`: a drawn tick
    - `barchart`: a bar, line or waffle filling
    - `stamp`: a peak landing
    - `tags`: a speech bubble"""
    pages, found = P.timeline(plan, script, words, starts, total, cards)
    if found:
        raise BuildError(_untimed(found), found[0][0])
    looks, cues = P.review_times(starts, total), []

    def add(kind: str, t0: float, t1: float, **more) -> None:
        cues.append({"k": kind, "t0": round(max(0.0, t0), 3), "t1": round(max(t1, t0 + 0.1), 3), **more})

    for n, p in enumerate(pages):
        lands = {k: when[0] for k, when in landings(p, looks).items()}
        if p.card:
            add("title", p.t0, p.t1, mat=True, num=p.card.get("num", ""), text=p.card.get("text", ""))
            continue
        if n:
            add("split", p.t0 - P.TURN / 2, p.t0 + P.TURN / 2)
        for k, t in sorted(lands.items(), key=lambda x: x[1]):
            i = int(k[4:]) if k.startswith("item") else -1
            if k == "text" and p.kind == "peak":
                add("split", t, p.t1, stamp={"text": p.spec.text, "at": t})
            elif k.startswith("item") and p.kind == "checklist":
                add("checklist", t, p.t1, items=[{"text": p.spec.items[i].text, "at": t}])
            elif k.startswith("item") and p.kind in P.CHARTS:
                add("barchart", t - LEAD, p.t1, items=[{"at": round(t - LEAD, 3)}])
            elif k == "big" and p.kind == "waffle":
                add("barchart", t - 0.5, p.t1, items=[{"at": round(t - 0.5, 3)}])
                add("dates", t, p.t1, items=[{"big": p.spec.big, "at": t}])
            elif k.startswith("says"):
                add("map", t, p.t1, tags=[{"text": p.spec.cast[int(k[4:])].says, "at": t}])
            elif k.startswith(("item", "text", "big")):
                add("dates", t, p.t1, items=[{"big": p.spec.big if k == "big" else "", "at": t}])
    bounds, listed = [*starts, total], []
    for i, (sc, look) in enumerate(zip(script.scenes, looks)):
        mine = [p for p in pages if p.t0 < bounds[i + 1] - P.EARLY - 0.01 and p.t1 > bounds[i] + 0.01]
        now = next(p for p in reversed(pages) if p.t0 <= look + 1e-6)
        later = [_describe(p, p.t1) for p in mine if p is not now]
        title = f"in the middle of the scene, {_describe(now, look)}"
        listed.append(Shot(scene_id=sc.id, kind="card", style="story", image_prompt="",
                           card_type=CARD.get(now.kind, "none"),
                           card_title=" | also in this scene: ".join([title, *later])[:330], card_lines=[],
                           reuse_of_scene=0, motion="static"))
    return sorted(cues, key=lambda s: s["t0"]), ShotList(shots=listed)


# ---------------------------------------------------------------- long-form thumbnail art
def thumb_art(plan: P.MixedPlan, item_id: str, work: Path, out: Path, note: str = "",
              scene: int | None = None) -> str:
    """A clean 1920x1080 picture in the film's look, rebuilt from the saved plan alone: one of the film's people with
    one of its objects, and no words, captions or watermark. compose.thumbnail adds the checked words later. `scene`
    picks the script scene; a fix `note` picks a different picture. Only drawings that the library says have no words
    are used. Returns what the picture shows, and says so if something with words was taken out of a person's hands."""
    artist, size, f = L.library_artist(work), (1920, 1080), L.frame((1920, 1080))

    def silent(name: str, params: dict, seed: int) -> bool:
        return getattr(artist.draw(name, params, seed), "words", None) == ()          # unknown words are never none

    def wordless(art: P.Art) -> bool:
        if not art.name or art.name == "letters":
            return False
        params = artist.params(art)
        return silent(art.name, params, L.number(item_id, art.name, sorted(params.items())))

    def dressed(who: P.Person, mood: str) -> tuple[list[P.Param], bool] | None:
        """This person's look with no words on it, and whether their hands had to be emptied for that."""
        for look, emptied in ((who.look, False), ([p for p in who.look if p.key not in ("pose", "item", "arm")], True)):
            base = artist.params(P.Art(name="person", params=look))
            if silent("person", {**base, "body": "desk", "mood": mood}, L.number(item_id, who.who)):
                return look, emptied
        return None

    rank = ["peak", "skit", "metaphor", "close", "headline", "number", "steps", "compare", "document", "checklist"]
    people = [(s, p) for s in sorted(plan.scenes, key=lambda s: rank.index(s.kind) if s.kind in rank else 99)
              for p in s.cast if p.moods]
    things = [(s, it.art) for s in plan.scenes for it in s.items if not it.outside and wordless(it.art)]
    if scene is not None:
        people = sorted(people, key=lambda x: x[0].scene != scene)
        things = sorted(things, key=lambda x: x[0].scene != scene)
    options = [(s, p, m.mood, art) for s, p in people[:6] for m in reversed(p.moods)
               for art in ([a for x, a in things if x.scene == s.scene] or [a for _, a in things] or [None])[:2]]
    options = options or [(s, None, "", art) for s, art in things]
    if not options:
        raise BuildError("the plan has no person or wordless drawing to make thumbnail art from")
    turn = L.number(note) if note else 0
    first = 0 if not note else 1 + turn % max(1, len(options) - 1) if len(options) > 1 else 0
    flips = (True, False) if note and (len(options) == 1 or turn % 2 == 0) else (False, True)
    why = ""
    for s, who, mood, art in [*options[first:], *options[:first]]:
        look = dressed(who, mood) if who else ([], False)
        if look is None:
            why = why or f"{who.who} cannot be drawn without words"
            continue
        cast = [P.Person(who=who.who, look=look[0], moods=[P.MoodAt(mood=mood)])] if who else []
        spec = P.MixedScene(scene=s.scene, kind="skit", bg=s.bg, cast=cast, place=s.place,
                            items=[P.Item(art=art)] if art else [])
        page, key = P.Page(spec, 0.0, 1.0, end=1.0), f"thumb-{s.scene}"
        for flip in flips:
            maker = L.Composer(page, size, item_id, key, THUMB, flip, artist)
            try:
                if art:
                    (ax, ay, aw, ah), _ = THUMB.areas[0]
                    ax = (1 - ax - aw if flip else ax) if who else (1 - aw) / 2
                    x, y, w, h = f.zone
                    maker.things([0], (x + ax * w, y + ay * h, aw * w, ah * h))
                if who:
                    maker.stand(0, THUMB.spots[0])
            except (L.Fit, L.Refused) as e:
                why = why or str(e)
                continue
            maker.world()
            sheet = {"key": key, "kind": "skit", "layout": THUMB.name, "bg": s.bg, "scene": s.scene, "sourced": False,
                     "t0": 0.0, "t1": 1.0, "show": [0.0, 1.0], "turn": "", "goes": "", "nodes": maker.nodes}
            sheet = animate(sheet, page, f, item_id, [])
            return _thumb(sheet, item_id, Path(work), Path(out), who, mood, art, look[1])
    raise BuildError(f"no thumbnail art fits: {why}")


def _thumb(sheet: dict, item_id: str, work: Path, out: Path, who: P.Person | None, mood: str, art: P.Art | None,
           emptied: bool) -> str:
    """Draws the one page of a thumbnail, and says what it shows."""
    spec = {"id": "tfs-thumb", "w": 1920, "h": 1080, "total": 1.0, "all": FPS, "mark": False, "push": 0.0,
            "shake": L.SHAKE, "leave": P.LEAVE, "ledge": None, "hook": "", "pages": [sheet], "turns": [], "caps": [],
            "looks": [], "pieces": str(work / "pieces")}
    project = _write(spec, [(0, FPS)], work / "mixed_thumb", (1920, 1080))
    still = snapshot(project, [0.0], work / "mixed_thumb_still")[0]
    out.parent.mkdir(parents=True, exist_ok=True)
    still.replace(out)
    plain = lambda name: name.split(".")[-1].replace("_", " ")  # noqa: E731
    place = next((p["art"][0]["name"] for n in sheet["nodes"] if n["role"] == "place" for p in n["parts"]), "")
    shown = [f"a cut-paper cartoon of {who.who} (face: {mood}{', hands left empty' if emptied else ''})" if who else "",
             f"a large drawing ({plain(art.name)})" if art else ""]
    return (f"{' beside '.join(x for x in shown if x)}{f', a place behind ({plain(place)})' if place else ''}, on "
            f"{sheet['bg']} paper")
