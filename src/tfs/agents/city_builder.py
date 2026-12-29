"""Builds a place or an object the Night City Diorama library does not have, for one script, with nobody watching.

One model writes the item as a small function of the library's own shapes. Code reads it before it runs: only the kit it
is handed, no words of its own on it, no way to reach the page, the network or the clock. It is drawn in a browser that
may load nothing but its own folder, code measures it, and a second model that did not write it judges the pictures.
TRIES tries, then the planner's stand-in is used. What passes is kept for every later script.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from pydantic import BaseModel

from ..media.city import library, page

log = logging.getLogger(__name__)
AGENT, JUDGE = "city_builder", "city_item_judge"
TRIES, LONGEST = 3, 9000
# what a drawing function never needs: ways out of the page, other code, the clock, chance, and text or pictures of its own
BANNED = re.compile(r"\b(import|export|require|eval|Function|constructor|prototype|__proto__|window|globalThis|document|navigator|"
                    r"location|fetch|XMLHttpRequest|WebSocket|EventSource|Worker|postMessage|localStorage|sessionStorage|indexedDB|setTimeout|"
                    r"setInterval|requestAnimationFrame|performance|Date|Math\s*\.\s*random|crypto|async|await|while|do|debugger|"
                    r"CanvasTexture|TextureLoader|FileLoader|ImageLoader|ObjectLoader|ImageBitmapLoader|DataTexture|VideoTexture|\w+Loader|Audio\w*|"
                    r"SpotLight|DirectionalLight|HemisphereLight|AmbientLight)\b|[`\\@#]\s*\{|\\u|\\x|//|/\*|data:|https?:|(?<=[\w)\]])\s*\[\s*['\"]")


class Built(BaseModel):
    code: str                     # (k, o) => { ...; return group }
    moves: bool = False           # it does something when its action comes


class Verdict(BaseModel):
    ok: bool
    problems: list[str] = []


def code_problems(code: str, kind: str, has_text: bool = False, levels: int = 0) -> list[str]:
    """Why this code may not be run. Read before anything is drawn."""
    out = []
    body = code.strip()
    if len(body) > LONGEST:
        out.append(f"the code is {len(body)} characters, and at most {LONGEST} may be used")
    if not re.match(r"\(\s*k\s*(,\s*o\s*)?\)\s*=>\s*\{", body) or not body.rstrip(";").endswith("}"):
        out.append("the code must be one arrow function: (k, o) => { ... return group; }")
    if found := BANNED.search(body):
        out.append(f"{found.group()!r} may not be used: draw with the kit only, with no comments, no loader, no light and no words")
    for call in re.finditer(r"\bplate\s*\(([^;]*?)\)", body):
        if kind != "object" or not re.search(r",\s*o\.text\s*$", call.group(1)):
            out.append("plate() shows words, and the only words allowed are the ones the plan passes: plate(w, h, o.text), on an object")
    if kind == "object" and has_text and "o.text" not in body:
        out.append("the plan gives this object words: show them with k.plate(w, h, o.text)")
    if levels and not (re.search(r"\bo\.to\b", body) and re.search(r"\bg\.act\s*=", body)):
        out.append(f"this object stands at one of {levels} levels: g.act must take it from level o.from to level o.to, and no further")
    for n in re.findall(r"<=?\s*(\d{3,})", body):
        if int(n) > 400:
            out.append(f"a loop to {n} is too long: at most 400 pieces")
    return out


def _spec(item: dict) -> tuple[dict, list[float]]:
    """A little film that shows the item alone, near and far, and in use, for the judge."""
    name, shots = item["name"], []
    thing = lambda kind, t: {"kind": kind, "in_t": t, "act_t": t + 0.4, "action": "count", "label": "", "text": "SAMPLE" if kind == name and item["has_text"] else "", "lines": [],  # noqa: E731
                             "mark": "", "colour": "red", "from": 1, "to": 9, "look": "staff"}
    views = ([("rooftop", "orbit", [name]), ("desk", "push", [name]), ("street", "slide", ["person", name])] if item["type"] == "object"
             else [(name, "wide", []), (name, "push", ["person"]), (name, "slide", ["clock"])])
    if re.search(r"\bflat\b|\blying\b|\blies\b|\bfrom above\b", f"{item.get('about', '')} {item['name']}", re.I) and item["type"] == "object":
        views[1] = ("desk", "top", [name])                     # a card on its back is known only from above
    top = item.get("levels", 0)
    for n, (place, camera, things) in enumerate(views):
        shots.append({"place": place, "camera": camera, "t0": n * 2.0, "t1": n * 2.0 + 2, "source": "", "objects": [thing(k, n * 2.0) | ({"to": (1, (top + 1) // 2, top)[n]} if top and k == name else {}) for k in things]})
    made = [{"name": name, "type": item["type"], "indoors": item["indoors"], "code": item["code"]}]
    return {"id": name, "duration": 6.0, "shots": shots, "captions": [], "hook": "", "hook_until": 0, "map_names": [], "made": made}, [1.0, 1.9, 3.0, 3.9, 5.9]


SMALL = re.compile(r"^the words on \S+ are (\d+) pixels tall and need (\d+)")
PLATE = re.compile(r"(k\.plate\(\s*)(\d*\.?\d+)(\s*,\s*)(\d*\.?\d+)(\s*,\s*o\.text)")


def larger_plate(code: str, found: list[str]) -> str:
    """The same code with its plate enlarged, when letters a little too small are all that is wrong; else ''. No try is spent on that."""
    small = [SMALL.match(x) for x in found]
    if not found or not all(small):
        return ""
    k = max(int(m[2]) / max(int(m[1]), 1) for m in small) * 1.12        # and a little over: a larger plate also moves the camera back
    if k > 1.7 or not PLATE.search(code):
        return ""
    return PLATE.sub(lambda m: f"{m[1]}{float(m[2]) * k:.2f}{m[3]}{float(m[4]) * k:.2f}{m[5]}", code)


def build(new, work: Path, call=None, judge=None, draw=None) -> dict | None:
    """The item, passed and kept, or None after TRIES tries. `new` is the planner's NewItem."""
    from .. import llm
    call = call or (lambda user: llm.structured(AGENT, user, Built))
    judge = judge or (lambda user, images: llm.structured_with_images(JUDGE, user, images, Verdict))
    draw = draw or page.stills
    item = {"name": new.name, "type": new.type, "indoors": new.indoors, "about": new.about, "has_text": new.has_text, "levels": new.levels}
    problems: list[str] = []
    last, tries = "", []
    n, tries_left = -1, TRIES
    while (n := n + 1) < tries_left:
        body = {**item, "brief": new.brief}
        if last:
            body |= {"your_last_code": last, "problems": problems}
        try:
            made = call(json.dumps(body, ensure_ascii=False, indent=1))
            last, problems = made.code, code_problems(made.code, new.type, item["has_text"], new.levels)
            if not problems:
                plan, times = _spec({**item, "code": made.code})
                at = (plan, work / f"try{n + 1}", times, work / f"try{n + 1}" / "stills")
                try:
                    pictures, found = draw(*at)
                except page.PageSlow:                        # a busy computer is no fault of the code: drawn once more
                    pictures, found = draw(*at)
                problems = [x for f in found for x in f["found"]]
                for m in range(2):
                    larger = larger_plate(last, problems)
                    if not larger or code_problems(larger, new.type, item["has_text"], new.levels):
                        break
                    last = larger
                    plan, times = _spec({**item, "code": last})
                    here = work / f"try{n + 1}_plate{m + 1}"
                    pictures, found = draw(plan, here, times, here / "stills")
                    problems = [x for f in found for x in f["found"]]
                if not problems:
                    shown = {"level_in_each_picture": [1, 1, *[(new.levels + 1) // 2] * 2, new.levels][:len(pictures)]} if new.levels else {}
                    said = judge(json.dumps(body | {"pictures": [p.name for p in pictures]} | shown, ensure_ascii=False, indent=1), pictures)
                    problems = [] if said.ok else (said.problems or ["refused, with no reason given"])
        except page.PageError as e:                          # its code did not run: said back like any other fault
            problems = [str(e)[:500]]
        tries.append({"code": last, "problems": problems})
        work.mkdir(parents=True, exist_ok=True)
        (work.parent / f"{work.name}_tries.json").write_text(json.dumps(tries, ensure_ascii=False, indent=1), encoding="utf-8")
        if problems and item["has_text"] and n >= 1 and all(SMALL.match(p) for p in problems):      # right in every way but its words: they go to a label, and the thing is kept (2026-12-29: a marked square on the ground was given up over its letters)
            item["has_text"], tries_left = False, max(tries_left, n + 2)
            problems = ["it carries no words any more: its name floats over it as a label. Take the plate and every use of o.text out, and keep all the rest as it is"]
        if not problems:
            item |= {"code": last, "moves": made.moves or new.levels > 0, "passed": True}
            library.keep(item)
            log.info("city: built %s %s on try %d", new.type, new.name, n + 1)
            return item
        log.warning("city: %s refused on try %d: %s", new.name, n + 1, "; ".join(problems[:4]))
    return None
