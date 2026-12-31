"""Scene templates: builds the page for a checked plan and renders it with the engine the live look already uses.

The page is engine/runtime/scenes.js and scenes.css with the plan written in as window.SPEC. A plan with a map also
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
SIZE = (1080, 1920)


class PlanError(ValueError):
    """The plan cannot be drawn. The message lists everything wrong with it."""


def build_project(sp: dict, out_dir: Path, capture: tuple[int, int] | None = None) -> Path:
    """Writes index.html and the files it loads. A plan with anything wrong in it is refused before a file is made."""
    if problems := spec.check(sp):
        raise PlanError("; ".join(problems))
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, source in FILES.items():
        shutil.copy2(source, out_dir / name)
    css = (RUNTIME / "scenes.css").read_text(encoding="utf-8")
    script = (RUNTIME / "scenes.js").read_text(encoding="utf-8")
    extra: dict = {"width": SIZE[0], "height": SIZE[1]}
    named = [p["name"] for s in sp["scenes"] if s["kind"] == "map" for p in s["places"]]
    if named:                                              # the shapes are written in by code, never taken from a plan
        extra["map"] = geo.drawing(named)
    plan = json.dumps({**sp, **extra}, ensure_ascii=False).replace("<", "\\u003c")
    cw, ch = capture or SIZE
    html = (f'<!doctype html><html><head><meta charset="utf-8"><style>{css}</style></head><body>'
            f'<div id="stage" data-composition-id="{sp["id"]}" data-start="0" data-duration="{sp["duration"]}" '
            f'data-width="{cw}" data-height="{ch}" data-fps="60">'
            f'<script src="gsap.min.js"></script><script>window.SPEC = {plan};</script>'
            '<script type="importmap">{"imports":{"three":"./three.module.js"}}</script>'
            f'<script type="module">\n{script}\n</script></div></body></html>')
    page = out_dir / "index.html"
    page.write_text(html, encoding="utf-8")
    return page


SAFE = (60, 918)                                           # page pixels: no box with words may pass these (see scenes.js)


def confirm(project: Path, limit: float = 180, edges: bool = False) -> dict:
    """Loads the built page in the engine's own browser and reads back what the page says about itself.

    The engine draws a page whose script failed as an empty film and reports no error (found 2026-12-15), so nothing
    is rendered until the page has marked itself as built. The browser gets the page's files straight from the
    folder: no web server is started. What it prints goes to a file, not a pipe, so a browser left running can never
    keep this waiting past the limit.

    With `edges` the page is also played through, and the answer says how far its boxes and captions reach to the left and the
    right at their largest, counted from when they are half shown (`left`, `right`, `leftmost`, `widest`).
    Rendering does not ask for it: the tests do, and hold the answer against SAFE."""
    node = shutil.which("node") or "node"
    # A late browser shutdown warning on stderr must never become the JSON result.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            subprocess.run([node, str(RUNTIME / "scenes_confirm.mjs"), str(tools.chrome()), str(project.resolve()),
                            *(["edges"] if edges else [])],
                           stdin=subprocess.DEVNULL, stdout=out, stderr=err, timeout=limit, check=True)
        except subprocess.CalledProcessError as exc:
            err.seek(0)
            detail = err.read().decode("utf-8", "replace")[-600:]
            raise PlanError(f"the page could not be checked: exit {exc.returncode}: {detail}") from None
        except subprocess.TimeoutExpired:
            raise PlanError(f"the page could not be checked within {limit:.0f} s") from None
        out.seek(0)
        printed = out.read().decode("utf-8", "replace")
    try:
        said = json.loads(printed.strip().splitlines()[-1])
    except (IndexError, ValueError):
        raise PlanError(f"the page could not be checked: {printed[-600:]}") from None
    if not isinstance(said, dict) or said.get("ok") is not True:
        raise PlanError(f"the page could not be built: {said.get('error') if isinstance(said, dict) else said}")
    return said


def render(sp: dict, work: Path, out: Path) -> Path:
    """A silent MP4 of the plan at 60 fps. The page is captured 1088 wide and cropped to 1080 in the video stream
    itself, for the reason atlas.render gives: a 1080 wide capture loses its last 8 columns."""
    w, h = SIZE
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


def stills(sp: dict, work: Path, times: list[float], out_dir: Path) -> list[Path]:
    """One PNG of the page at each time, for the checks that look at single frames."""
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
