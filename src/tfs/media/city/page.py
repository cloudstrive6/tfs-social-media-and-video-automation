"""Night City Diorama: writes the page for a checked plan, asks it what is wrong with its own frames, and draws the film.

The page is engine/runtime/city with the plan written in as window.SPEC. engine/runtime/city/render.mjs draws it on the
processor alone. Items built for a script are written beside the page as files of their own; the browser is let to no
address but this folder.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from ...config import ROOT, channel
from .. import atlas
from ..mixed import tools
from ..scenes import geo

RUNTIME = atlas.ENGINE / "runtime" / "city"
LOGO = ROOT / "assets/textures/tfs_logo.png"                  # the same picture the paper and atlas looks use
FPS = 60
# an item built for a script sees none of these: inside it each is an empty name (city_builder also refuses most by name)
HIDDEN = ("window, self, globalThis, top, parent, frames, opener, document, location, navigator, history, fetch, XMLHttpRequest, WebSocket, "
          "EventSource, Worker, postMessage, localStorage, sessionStorage, indexedDB, setTimeout, setInterval, requestAnimationFrame, performance, "
          "Date, crypto, Function, Image, open, close, alert")


class PageError(RuntimeError):
    """The page could not be drawn."""


class PageSlow(PageError):
    """The computer was too busy to draw it in time. The page itself may be fine."""


def country(names: list[str]) -> dict:
    """The provinces for the raised map, in drawing units. `on` is the number of the named place a row belongs to."""
    found = [geo.place(n) for n in names]
    rows = [{"polys": [[geo._xy(*p) for p in ring] for ring in row["polys"] if len(ring) >= 3]} for row in geo._file()]
    pins = []
    for n, f in enumerate(found):
        if "at" in f:
            pins.append(geo._xy(*f["at"]))
            continue
        for r in f["fill"]:
            rows[r]["on"] = n
        rings = [ring for r in f["fill"] for ring in geo._file()[r]["polys"] if len(ring) >= 3]
        pins.append(geo._anchor(max(rings, key=lambda ring: geo._middle(ring)[0])))
    return {"rows": rows, "pins": pins, "names": [(geo.label(n) or n).upper() for n in names]}


def build(plan: dict, project: Path) -> Path:
    project.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "assets/fonts/Montserrat-ExtraBold.ttf", project / "m8.ttf")
    shutil.copy2(LOGO, project / LOGO.name)
    plan = {**plan}
    if any(s["place"] == "map" for s in plan["shots"]):
        plan["map"] = country(plan["map_names"])
    for old in project.glob("made_*.js"):
        old.unlink()
    for m in plan.get("made") or []:
        (project / f"made_{m['name']}.js").write_text(f"export default (({HIDDEN}) => {m['code'].strip().rstrip(';')})();\n", encoding="utf-8", newline="\n")
    plan["made"] = [{k: v for k, v in m.items() if k != "code"} for m in plan.get("made") or []]
    text = json.dumps(plan, ensure_ascii=False).replace("<", "\\u003c")
    page = project / "index.html"
    page.write_text((RUNTIME / "page.html").read_text(encoding="utf-8").replace("__PLAN__", text), encoding="utf-8", newline="\n")
    return page


def _run(project: Path, job: dict, limit: float) -> dict:
    """What render.mjs says. Its output goes to a file, so a browser left behind never keeps this waiting."""
    (project / "job.json").write_text(json.dumps(job), encoding="utf-8")
    with tempfile.TemporaryFile() as out:
        try:
            subprocess.run([shutil.which("node") or "node", str(RUNTIME / "render.mjs"), str(tools.chrome()), str(project.resolve()),
                            str((project / "job.json").resolve())], stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, timeout=limit)
        except subprocess.TimeoutExpired:
            raise PageSlow(f"the page was not drawn within {limit:.0f} s") from None
        out.seek(0)
        printed = out.read().decode("utf-8", "replace")
    try:
        said = json.loads(printed.strip().splitlines()[-1])
    except (IndexError, ValueError):
        raise PageError(f"the page could not be drawn: {printed[-600:]}") from None
    if said.get("ok") is not True:
        kind = PageSlow if re.search(r"time(d )?out", str(said.get("error")), re.I) else PageError
        raise kind(f"the page could not be drawn: {said.get('error')}")
    return said


def workers() -> int:
    """Browsers at once. A free runner (4 processors) is fastest with 2: 1.34 s a frame, against 1.97 s with 4 (measured
    2026-12-25)."""
    return int(channel()["video"].get("city_workers") or max(1, min(4, (os.cpu_count() or 2) // 2)))


def stills(plan: dict, project: Path, times: list[float], out: Path) -> tuple[list[Path], list[dict]]:
    """One picture for each time, and what the page says is wrong with its own layout there."""
    build(plan, project)
    for old in out.glob("still-*.jpg") if out.is_dir() else ():
        old.unlink()
    said = _run(project, {"mode": "stills", "at": times, "workers": workers(), "out": str(out.resolve())}, 420 + 25 * len(times))
    return sorted(out.glob("still-*.jpg")), said["layout"]


def _keys(plan: dict) -> list[dict]:
    """Where each shot's frames end, and a key for everything those frames show: a shot is drawn again only when its own
    data, the words over it, an item built for it or the page's code has changed."""
    code = hashlib.sha256(b"".join(f.read_bytes() for f in [*sorted(RUNTIME.iterdir()), LOGO] if f.is_file())).hexdigest()
    out = []
    for n, s in enumerate(plan["shots"]):
        words = [c for c in plan["captions"] if c["on"] - 0.1 < s["t1"] and c["off"] + 5 > s["t0"]]
        made = [m for m in plan.get("made") or [] if m["name"] in {s["place"], *(o["kind"] for o in s["objects"])}]
        shows = [code, FPS, s, words, made, plan["hook"] if s["t0"] < plan["hook_until"] else "", plan.get("map_names") if s["place"] == "map" else ""]
        out.append({"end": round(s["t1"] * FPS), "key": hashlib.sha256(json.dumps(shows, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]})
    return out


def render(plan: dict, project: Path, out: Path) -> dict:
    """A silent 1080 x 1920 film at 60 fps. Shots already drawn are kept in `project` and used again."""
    build(plan, project)
    film = project / "film.mp4"
    said = _run(project, {"mode": "video", "fps": FPS, "workers": workers(), "out": str(film.resolve()), "cuts": _keys(plan)}, 4.5 * 3600)
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(film, out)
    return said
