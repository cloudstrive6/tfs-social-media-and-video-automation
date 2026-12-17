"""Scene templates: builds the page for a checked plan and renders it with the engine the live look already uses.

The page is engine/runtime/scenes.js and scenes.css with the plan written in as window.SPEC. A plan is drawn in the
format it names (`"format": "wide"` for a 1920 x 1080 landscape video) or, naming none, as a vertical Short; FORMATS
gives each format's frame, and scenes.js its own layout for each. A plan with a map also
gets the country's shapes, made by geo.py from assets/geo/ph_provinces.json and written into the page with the plan
(about 90 KB), so the page loads no data file of its own. It is rendered through
atlas.py's own HyperFrames call, so it runs wherever the live look runs, the cloud's Linux machines included.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from ...config import ROOT, channel
from .. import atlas
from ..mixed import tools
from . import geo, spec

RUNTIME = atlas.ENGINE / "runtime"
FILES = {                                                  # name on the page: where it comes from
    "gsap.min.js": atlas.ENGINE / "node_modules/gsap/dist/gsap.min.js",
    "three.module.js": atlas.ENGINE / "node_modules/three/build/three.module.js",
    "three.core.js": atlas.ENGINE / "node_modules/three/build/three.core.js",
    "Anton-Regular.ttf": ROOT / "assets/fonts/Anton-Regular.ttf",
    "Montserrat-ExtraBold.ttf": ROOT / "assets/fonts/Montserrat-ExtraBold.ttf",
    "CourierPrime-Bold.ttf": ROOT / "assets/mixed/fonts/CourierPrime-Bold.ttf",
    "logo.png": ROOT / "assets/textures/tfs_logo.png",
}
# Each format's frame, and the page pixels a box with words must stay inside (see scenes.js, which lays the frame out).
# A vertical Short keeps clear of the platform's buttons on the right. A wide video has no buttons over it, so its safe
# area is the frame less a margin all round, and its captions have a band of their own near the bottom (`band`, in y)
# that no box of a template may reach into.
FORMATS = {
    "vertical": {"size": (1080, 1920), "safe": (60, 918), "rows": (0, 1920)},
    "wide": {"size": (1920, 1080), "safe": (96, 1824), "rows": (54, 1026), "band": (920, 1010)},
}
assert set(FORMATS) == set(spec.FORMATS)
SIZE = FORMATS["vertical"]["size"]


class PlanError(ValueError):
    """The plan cannot be drawn. The message lists everything wrong with it."""


def _format(sp: dict, fmt: str | None) -> tuple[dict, str]:
    """The plan as it will be drawn, and its format. A plan draws in the format it names, or vertically when it names
    none; asking for a format the plan does not name gives it that format, and one it contradicts is refused."""
    if fmt is not None and fmt not in FORMATS:
        raise PlanError(f"{fmt!r} is not a format: the formats are {', '.join(FORMATS)}")
    own = sp.get("format")
    if fmt is not None and own is not None and own != fmt:
        raise PlanError(f"the plan is laid out as {own!r}, and {fmt!r} was asked for")
    if fmt is not None and own is None and fmt != "vertical":
        sp = {**sp, "format": fmt}
    form = spec.format_of(sp)
    if not isinstance(form, str) or form not in FORMATS:
        raise PlanError(f"the plan's format must be one of {', '.join(FORMATS)}, not {form!r}")
    return sp, form


def build_project(sp: dict, out_dir: Path, capture: tuple[int, int] | None = None, fmt: str | None = None) -> Path:
    """Writes index.html and the files it loads. A plan with anything wrong in it is refused before a file is made."""
    sp, form = _format(sp, fmt)
    if problems := spec.check(sp):
        raise PlanError("; ".join(problems))
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, source in FILES.items():
        shutil.copy2(source, out_dir / name)
    css = (RUNTIME / "scenes.css").read_text(encoding="utf-8")
    script = (RUNTIME / "scenes.js").read_text(encoding="utf-8")
    size = FORMATS[form]["size"]
    extra: dict = {"width": size[0], "height": size[1]}
    named = [p["name"] for s in sp["scenes"] if s["kind"] == "map" for p in s["places"]]
    if named:                                              # the shapes are written in by code, never taken from a plan
        extra["map"] = geo.drawing(named)
    plan = json.dumps({**sp, **extra}, ensure_ascii=False).replace("<", "\\u003c")
    cw, ch = capture or size
    marked = "" if form == "vertical" else f' class="{form}"'      # scenes.css styles a wide page by this class
    html = (f'<!doctype html><html{marked}><head><meta charset="utf-8"><style>{css}</style></head><body>'
            f'<div id="stage" data-composition-id="{sp["id"]}" data-start="0" data-duration="{sp["duration"]}" '
            f'data-width="{cw}" data-height="{ch}" data-fps="60">'
            f'<script src="gsap.min.js"></script><script>window.SPEC = {plan};</script>'
            '<script type="importmap">{"imports":{"three":"./three.module.js"}}</script>'
            f'<script type="module">\n{script}\n</script></div></body></html>')
    page = out_dir / "index.html"
    page.write_text(html, encoding="utf-8")
    return page


SAFE = FORMATS["vertical"]["safe"]                         # page pixels: no box with words may pass these (see scenes.js)


def confirm(project: Path, limit: float = 180, edges: bool = False, fmt: str | None = None) -> dict:
    """Loads the built page in the engine's own browser and reads back what the page says about itself.

    The engine draws a page whose script failed as an empty film and reports no error (found 2026-12-15), so nothing
    is rendered until the page has marked itself as built. The browser gets the page's files straight from the
    folder: no web server is started. What it prints goes to a file, not a pipe, so a browser left running can never
    keep this waiting past the limit.

    With `edges` the page is also played through, and the answer says how far its boxes and captions reach to the left and the
    right at their largest, counted from when they are half shown (`left`, `right`, `leftmost`, `widest`), and up
    and down (`top`, `bottom`, `highest`, `lowest`). The boxes of the templates alone reach down to `boxes_bottom`
    (the words of the lowest in `boxes_lowest`), and the caption plates span `caps_left` to `caps_right` and
    `caps_top` to `caps_bottom`. Rendering does not ask for it: the tests do, and hold the answer against FORMATS.

    The page says which format it was built in (`format`). With `fmt`, a page in any other format is refused."""
    node = shutil.which("node") or "node"
    with tempfile.TemporaryFile() as out:
        try:
            subprocess.run([node, str(RUNTIME / "scenes_confirm.mjs"), str(tools.chrome()), str(project.resolve()),
                            *(["edges"] if edges else [])],
                           stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, timeout=limit)
        except subprocess.TimeoutExpired:
            raise PlanError(f"the page could not be checked within {limit:.0f} s") from None
        out.seek(0)
        printed = out.read().decode("utf-8", "replace")
    # the answer is the last line that reads as JSON: Windows can print a line of its own after it when the browser
    # is closed ("The process ... not found", seen 2026-12-18), and that line is not the page's answer
    for line in reversed(printed.strip().splitlines()):
        try:
            said = json.loads(line)
            break
        except ValueError:
            continue
    else:
        raise PlanError(f"the page could not be checked: {printed[-600:]}")
    if not isinstance(said, dict) or said.get("ok") is not True:
        raise PlanError(f"the page could not be built: {said.get('error') if isinstance(said, dict) else said}")
    if fmt is not None and said.get("format") != fmt:
        raise PlanError(f"the page is laid out as {said.get('format')!r}, and {fmt!r} was asked for")
    return said


def render(sp: dict, work: Path, out: Path, fmt: str | None = None) -> Path:
    """A silent MP4 of the plan at 60 fps, in the plan's format (see FORMATS). A side of 1080 is captured as 1088 and
    cropped to 1080 in the video stream itself, for the reason atlas.render gives: a 1080 wide capture loses its last
    8 columns. A wide frame is 1080 high, so it is captured 1088 high and cropped at the bottom the same way."""
    sp, form = _format(sp, fmt)
    w, h = FORMATS[form]["size"]
    cw, ch = atlas._pad16(w), atlas._pad16(h)
    project = work / "scenes"
    build_project(sp, project, capture=(cw, ch))
    confirm(project)
    video = channel()["video"]
    workers = str(video.get("render_workers", max(1, min(4, os.cpu_count() or 2))))
    raw = out.with_name(out.stem + "_capture" + out.suffix)
    atlas._hyperframes(["render", "--fps", str(video.get("fps_vector", 60)), "--quality", "standard", "--workers",
                        workers, "--no-browser-gpu", "-o", str(raw.resolve())], cwd=project, timeout=3600)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-map", "0", "-c", "copy", "-bsf:v",
                    f"h264_metadata=crop_right={cw - w}:crop_bottom={ch - h}", str(out)], check=True)
    raw.unlink(missing_ok=True)
    if bars := atlas.edge_bars(out):
        raise RuntimeError(f"the render has black bars at its edges: {bars}")
    return out


def stills(sp: dict, work: Path, times: list[float], out_dir: Path, fmt: str | None = None) -> list[Path]:
    """One PNG of the page at each time, in the plan's format, for the checks that look at single frames."""
    sp, _ = _format(sp, fmt)
    project = work / "scenes_stills"
    build_project(sp, project)
    confirm(project)
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("frame-*.png"):
        old.unlink()
    atlas._hyperframes(["snapshot", "--at", ",".join(f"{t:.2f}" for t in times), "--no-end", "--describe", "false",
                        "-o", str(out_dir.resolve())], cwd=project, timeout=900)
    frames = sorted(out_dir.glob("frame-*.png"), key=lambda f: int(f.stem.split("-")[1]))
    return frames[:len(times)]
