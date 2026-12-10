"""Mixed format: checks on the built pages in a real browser, before a full render.

`problems(project)` opens each span once, in one browser, and reads the real boxes of everything on screen at every
moment that matters in every script scene, and on every frame around a page turn beside source text. It returns
{script scene id: [problems]}, so only those scenes are planned again. `screen_text(project)` lists every word the pages
really show, frame by frame. If the browser cannot run, or a picture or font does not load, both raise BuildError:
that is never a pass.

Except for the caption background, it reads boxes and text, not pixels. It cannot judge a drawing, a colour, or
whether a picture fits its story. Boxes are upright, so a turned piece counts as slightly larger than it looks. Only
the finished video can prove what a viewer sees.
"""
from __future__ import annotations

import json
import math
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from . import layout as L
from . import plan as P
from .page import FPS, OVERLAY, BuildError, browse, load

REAL = {"item", "paper", "person", "bubble", "bar"}
COVERED = 0.16            # the least of the content area that must hold something once a page is still
TORN = 26                 # px of a page-turn piece's edge that may be torn away
CONTRAST = 4.5            # the least contrast between white caption letters and what is behind them
PLACE = 2                 # px a piece, a caption or the caption ledge may be from its planned place once it is still
NEAR = 20                 # px that must stay empty around a source card on the real page

# Runs in the page: what is on screen on each of these frames.
LOOK = r"""([frames, frame0, fps]) => {
  const film = Object.values(window.__timelines)[0], stage = document.getElementById("stage");
  const shown = (e) => getComputedStyle(e).visibility !== "hidden";
  const box = (e) => { const r = e.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; };
  const all = (root, q) => [...root.querySelectorAll(q)].filter(shown);
  const solid = (e) => {
    let v = 1;
    for (let x = e; x && x !== stage; x = x.parentElement) v *= +getComputedStyle(x).opacity;
    return v;
  };
  const inked = (e) => {                                      // the words of an element, without anything else in it
    const r = document.createRange(), t = [...e.childNodes].find((x) => x.nodeType === 3);
    r.selectNodeContents(t);
    return box(r);
  };
  return frames.map((frame) => {
    film.time((frame - frame0) / fps, false);
    const pages = [...stage.querySelectorAll(".page")].filter(shown);
    const nodes = pages.flatMap((p) => all(p, ".n").map((n) => ({ id: n.dataset.id, role: n.dataset.role,
      page: p.dataset.key, src: n.dataset.src === "1", z: +n.style.zIndex, box: box(n),
      faces: all(n, ".facebox").map(box),
      marks: all(n, ".hl").map((h) => ({ bar: box(h), words: inked(h.parentElement),
        text: h.parentElement.textContent })),
      letters: all(n, ".set[data-letter]").map((s) => s.dataset.words).join(""),
      text: all(n, ".ln > span").map((s) => {
        // layout sizes ignore turning and scaling, so this compares the words with their paper exactly
        const ln = s.parentElement, left = ln.offsetLeft + s.offsetLeft, safe = [...n.querySelectorAll(".safe")];
        const fits = !safe.length || safe.some((q) => left >= q.offsetLeft - 2 && ln.offsetTop >= q.offsetTop - 2
          && left + s.offsetWidth <= q.offsetLeft + q.offsetWidth + 2
          && ln.offsetTop + ln.offsetHeight <= q.offsetTop + q.offsetHeight + 2);
        return { text: s.textContent, of: ln.dataset.of, box: box(ln.offsetWidth < s.offsetWidth ? ln : s), fits };
      }),
      faint: [n, ...all(n, ".idle, .pics, .set, img, .ln, .face, .rim")].some((e) => solid(e) < 0.999) })));
    const turns = all(stage, ".turn, .reveal").map((e) => ({ box: box(e), faint: solid(e) < 0.999,
      cover: e.classList.contains("turn") }));
    const broken = [...document.images].filter((i) => !i.complete || !i.naturalWidth);
    return { frame, pages: pages.map((p) => p.dataset.key), nodes,
      caps: all(stage, ".cap").map((c) => ({ text: c.textContent, box: box(c) })),
      cams: Object.fromEntries(pages.map((p) => [p.dataset.key, box(p.querySelector(".cam"))])),
      mark: all(stage, "div.mark").map(box), ledge: all(stage, ".ledge").map(box), turns,
      broken: broken.map((i) => i.getAttribute("src")) };
  });
}"""

# Runs in the page: every word on screen on every frame, with runs of frames joined together. It walks every text node
# there is, so a word nobody planned is listed too, and it asks every picture what it says.
TEXT = r"""([frames, frame0, fps]) => {
  const film = Object.values(window.__timelines)[0], stage = document.getElementById("stage");
  const inner = stage.querySelector(".film"), W = inner.offsetWidth, H = inner.offsetHeight;
  const SKIP = new Set(["SCRIPT", "STYLE", "TITLE"]);
  const ids = new Map(), runs = [], open = new Map(), unknown = new Set();
  const id = (e) => ids.get(e) || ids.set(e, ids.size + 1).get(e);
  const group = (n) => {                                      // the lines of one block of words are listed together
    const e = n.parentElement, cap = e.closest(".cap"), ln = e.closest(".ln");
    if (cap) return { holder: cap, key: "c" + id(cap), from: "caption" };
    if (!ln) return { holder: e, key: "t" + id(e), from: e.closest(".mark") ? "watermark" : "unlisted" };
    const node = ln.closest(".n");
    return { holder: ln, key: `l${id(node)}:${ln.dataset.whole}`, from: ln.dataset.of, node };
  };
  const still = new Map();
  for (const frame of frames) {
    film.time((frame - frame0) / fps, false);
    const seen = new Map();
    const turning = [...stage.querySelectorAll(".turn, .reveal")]
      .some((e) => getComputedStyle(e).visibility !== "hidden");
    const add = (g, text, e) => {
      const r = e.getBoundingClientRect(), node = e.closest(".n"), page = e.closest(".page");
      const s = seen.get(g.key) || { text: [], whole: true, ...g, page: page ? page.dataset.key : "",
        scene: page ? +page.dataset.scene : 0, node: node ? node.dataset.id : "" };
      s.text.push([r.y, r.x, text]);
      // readable: all inside the frame, at its full size and at rest, with no page turn on screen
      const now = [r.x, r.y, r.width, r.height].map((v) => Math.round(v * 2)).join(), before = still.get(e);
      still.set(e, now);
      const size = node ? node.getBoundingClientRect() : r;
      const full = !node || size.width > 0.97 * node.offsetWidth && size.height > 0.97 * node.offsetHeight;
      s.whole = s.whole && full && r.x >= -1 && r.y >= -1 && r.right <= W + 1 && r.bottom <= H + 1
        && (g.from === "watermark" || g.from === "caption" || !turning) && (before === undefined || near(before, now));
      seen.set(g.key, s);
    };
    const near = (a, b) => {
      const p = a.split(","), q = b.split(",");
      return p.every((v, i) => Math.abs(v - q[i]) <= 6);
    };
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      if (!n.data.trim() || SKIP.has(n.parentElement.tagName)) continue;
      const style = getComputedStyle(n.parentElement);
      if (style.visibility === "hidden" || style.display === "none") continue;
      const r = document.createRange();
      r.selectNodeContents(n);
      const b = r.getBoundingClientRect();
      if (b.width < 1 || b.height < 1 || b.right < 0 || b.bottom < 0 || b.x > W || b.y > H) continue;
      const g = group(n);
      if (g.from === "caption" && seen.has(g.key)) continue;
      add(g, g.from === "caption" ? g.holder.textContent : n.data, g.from === "caption" ? g.holder : n.parentElement);
    }
    for (const i of document.images) {                        // words that are part of a drawing
      const style = getComputedStyle(i), set = i.closest(".set") || i;
      if (style.visibility === "hidden" || !i.naturalWidth) continue;
      const said = set.dataset.words, b = i.getBoundingClientRect();
      if (b.right < 0 || b.bottom < 0 || b.x > W || b.y > H) continue;
      if (said === undefined || said === "?") unknown.add(i.getAttribute("src"));
      else if (said) {
        const node = i.closest(".n"), letter = set.dataset.letter !== undefined, page = i.closest(".page");
        add(letter ? { key: "letters" + id(page), from: "text" } : { key: "d" + id(set), from: i.closest(".mark")
          ? "watermark" : "drawn" }, said, node || i);
        if (letter) seen.get("letters" + id(page)).letters = (seen.get("letters" + id(page)).letters || [])
          .concat([[+set.dataset.letter, said]]);
      }
    }
    for (const e of document.querySelectorAll("canvas, video, iframe, input, textarea"))
      unknown.add(`<${e.tagName.toLowerCase()}>`);
    for (const e of stage.querySelectorAll("*")) for (const q of frame === frames[0] ? ["::before", "::after"] : []) {
      const c = getComputedStyle(e, q).content;
      if (c && c !== "none" && c !== "normal" && c !== '""') unknown.add(`${q} on .${e.className}`);
    }
    for (const [key, s] of seen) {
      const text = s.letters ? s.letters.sort((a, b) => a[0] - b[0]).map((x) => x[1]).join("")
        : s.text.sort((a, b) => a[0] - b[0] || a[1] - b[1]).map((x) => x[2].trim()).join(" ").replace(/\s+/g, " ");
      const last = open.get(key);
      if (last && last.text === text && last.end === frame) {
        last.end = frame + 1;
        if (s.whole && last.readable.length && last.readable.at(-1)[1] === frame) last.readable.at(-1)[1] = frame + 1;
        else if (s.whole) last.readable.push([frame, frame + 1]);
      } else {
        const run = { key, text, from: s.from, page: s.page, scene: s.scene, node: s.node, start: frame, end: frame + 1,
          readable: s.whole ? [[frame, frame + 1]] : [] };
        runs.push(run);
        open.set(key, run);
      }
    }
  }
  return [{ runs, unknown: [...unknown], first: frames[0], count: frames.length }];
}"""


# Runs in the page: draws the same frames forwards, backwards and in a repeatable shuffled order, and compares
# everything visible: place, size, angle, opacity, drawing order, clipping, colours, text and pictures.
ORDER = r"""async ([frames, frame0, fps]) => {
  const film = Object.values(window.__timelines)[0], stage = document.getElementById("stage");
  const all = [...stage.querySelectorAll("*")], LOOKS = ["opacity", "transform", "zIndex", "clipPath", "color",
    "backgroundColor", "fontFamily", "strokeDashoffset", "textShadow"];
  let parts = 0;
  const state = (frame) => {
    film.time((frame - frame0) / fps, false);
    let hash = 2166136261;
    const mix = (text) => {
      for (let i = 0; i < text.length; i++) hash = Math.imul(hash ^ text.charCodeAt(i), 16777619);
    };
    all.forEach((e, i) => {
      const style = getComputedStyle(e);
      if (style.visibility === "hidden" || style.display === "none") return;
      const r = e.getBoundingClientRect();
      parts++;
      mix(`${i}|${r.x.toFixed(2)}|${r.y.toFixed(2)}|${r.width.toFixed(2)}|${r.height.toFixed(2)}`);
      for (const k of LOOKS) mix(style[k]);
      if (e.tagName === "IMG") mix(`${e.currentSrc}|${e.complete}|${e.naturalWidth}`);
      else if (!e.children.length) mix(e.textContent);
    });
    return hash >>> 0;
  };
  const marks = () => JSON.stringify([document.fonts.status,
    [...document.images].map((i) => i.complete && i.naturalWidth), state(frames[0])]);
  const first = marks();
  if (document.fonts.status !== "loaded" || [...document.images].some((i) => !i.complete || !i.naturalWidth))
    throw new Error("the page says it is ready, but something is still loading");
  await new Promise((done) => setTimeout(done, 1000));
  if (marks() !== first) throw new Error("something on the page changed after it said it was ready");
  const want = new Map(frames.map((f) => [f, state(f)])), different = [];
  const back = [...frames].reverse(), mixed = [...frames];
  let seed = 12345;
  for (let i = mixed.length - 1; i > 0; i--) {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    const j = seed % (i + 1);
    [mixed[i], mixed[j]] = [mixed[j], mixed[i]];
  }
  for (const [order, list] of [["backwards", back], ["shuffled", mixed]])
    for (const f of list) if (state(f) !== want.get(f)) different.push({ frame: f, order });
  return [{ count: frames.length, parts, different }];
}"""


def same_in_any_order(project: Path, frames: list[int] | None = None) -> dict:
    """Whether a frame's contents depend on how it was reached: {"frames", "orders", "parts", "different"}. It covers
    every frame unless `frames` is given, and every visible element on each one. `parts` is how many element checks
    were made. It does not compare pixels (`same_pixels` does), and each span is a page of its own."""
    count = load(project)["frames"]
    frames = list(range(count)) if frames is None else sorted(set(frames))
    got = browse(project, frames, look=ORDER)
    if sum(x["count"] for x in got) != len(frames):
        raise BuildError("the browser did not check every frame in every order")
    return {"frames": len(frames), "orders": ["forwards", "backwards", "shuffled"],
            "parts": sum(x["parts"] for x in got),
            "different": sorted((d for x in got for d in x["different"]), key=lambda d: (d["frame"], d["order"]))}


def pixel_change(one: np.ndarray, two: np.ndarray) -> tuple[int, int, list[int]] | None:
    """None if two pictures are exactly the same. Otherwise how many pixels differ, the largest difference in one
    colour (a difference of 1 in one colour of one pixel counts), and the box they are in."""
    if one.shape != two.shape:
        raise BuildError(f"these pictures have different sizes: {one.shape} and {two.shape}")
    gap = np.abs(one.astype(np.int16) - two.astype(np.int16)).max(axis=2)
    if not gap.any():
        return None
    ys, xs = np.nonzero(gap)
    return len(xs), int(gap.max()), [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]


def same_pixels(project: Path, frames: list[int], fresh: list[int] | None = None) -> dict:
    """Whether these frames have exactly the same pixels however they are reached: on one page that reaches them all
    forwards, on one that reaches them all backwards, and, for the frames in `fresh` (all of them unless it is given),
    on a new page that goes straight to each one. {"frames", "fresh", "different": [(frame, how, pixels, largest
    difference, box)]}."""
    frames = sorted(set(frames))
    alone = frames if fresh is None else sorted(set(fresh))
    if not frames or not set(alone) <= set(frames):
        raise BuildError("there is nothing to compare, or a fresh frame is not one of the frames")
    with tempfile.TemporaryDirectory() as folder:
        def save(how: str, some: list[int], backwards: bool = False) -> dict[int, Path]:
            files = {x: (Path(folder) / f"{how}-{x}.png").resolve() for x in some}
            if sorted(browse(project, some, stills=files, backwards=backwards)) != sorted(some):
                raise BuildError("the browser did not save every frame")
            return files

        def read(path: Path) -> np.ndarray:
            with Image.open(path) as im:
                return np.asarray(im.convert("RGB"))

        forwards = save("forwards", frames)
        ways = {"backwards": save("backwards", frames, True), "fresh": {}}
        for x in alone:
            ways["fresh"] |= save("fresh", [x])
        different = [(x, how, *change) for how, files in ways.items() for x, path in files.items()
                     if (change := pixel_change(read(forwards[x]), read(path)))]
    return {"frames": len(frames), "fresh": len(alone), "different": sorted(different)}


# Runs in the page: when everything that can be seen is on screen. It starts from the page's own elements, never from a
# list. `unknown` has anything that paints but does not say what it is, and any change to the page's elements.
SEEN = r"""([frames, frame0, fps]) => {
  const film = Object.values(window.__timelines)[0], unknown = new Set(), found = [], all = "#stage, #stage *";
  const key = (...v) => JSON.stringify(v), was = new Map();
  const place = (e) => {
    const n = e.closest(".n"), page = e.closest(".page");
    return (n && n.closest(".turn") ? "turn" : page ? page.dataset.key : "") + (n ? "/" + n.dataset.id : "");
  };
  const add = (e, name) => found.push([e, typeof name === "function" ? name : () => name]);
  const OWN = "[data-part], .cap, .mark, .ledge, .scrap, .burst, .reveal";
  for (const e of document.body.querySelectorAll("*")) {
    if (e.matches("script, style")) continue;
    const c = getComputedStyle(e), where = place(e);
    if (e.tagName === "IMG" ? !e.closest(".set, .mark") : e.matches("canvas, video, iframe, object, embed, input"))
      unknown.add(`<${e.tagName.toLowerCase()}> ${e.getAttribute("src") || ""}`);
    const paints = !/rgba\(.*, 0\)|transparent/.test(c.backgroundColor) || c.backgroundImage !== "none" ||
      c.boxShadow !== "none" || c.borderStyle !== "none" || c.outlineStyle !== "none" || e instanceof SVGElement ||
      [...e.childNodes].some((x) => x.nodeType === 3 && x.data.trim());
    if (paints && !e.closest(OWN)) unknown.add(`<${e.tagName.toLowerCase()} class="${e.className}">`);
    for (const q of ["::before", "::after"])
      if (!["none", "normal", '""'].includes(getComputedStyle(e, q).content)) unknown.add(`${q} on .${e.className}`);
    if (e.dataset.part && !["img", "ln", "face"].includes(e.dataset.part)) add(e, key("shape", where, e.dataset.part));
    if (e.matches(".hl")) add(e, key("shape", where, "highlight"));
    for (const what of ["burst", "scrap", "ledge"])
      if (e.classList.contains(what)) add(e, key("shape", where || what, what));
    if (e.matches(".reveal")) add(e, key("shape", "turn", e.classList.contains("flap") ? "flap" : "rim"));
    if (e.matches(".ln")) add(e, () => key("line", where, e.dataset.of, e.dataset.whole, e.offsetTop, e.textContent));
    if (e.matches(".set")) {
      const files = () => [...e.querySelectorAll("img")].map((i) => i.getAttribute("src"));
      add(e, () => key("art", where, files()));
      if (e.dataset.letter !== undefined) add(e, () => key("letter", where, +e.dataset.letter, e.dataset.words));
      else if (e.dataset.words) add(e, () => key("drawn", where, e.dataset.words));
    }
    if (e.matches(".cap")) {
      add(e, () => key("caption", e.textContent));
      [...e.children].forEach((w, i) => add(w, () => {
        const s = getComputedStyle(w), on = w.matches(".key") ? !/, 0\)|transparent/.test(s.backgroundColor)
          : s.color !== "rgb(255, 255, 255)";
        return on ? key("lit", e.textContent, i) : "";
      }));
    }
    if (e.matches(".mark > img")) add(e, () => key("watermark", e.dataset.words, e.getAttribute("src")));
    else if (e.matches(".mark > *")) add(e, () => key("watermark", e.textContent, ""));
  }
  const many = document.querySelectorAll("*").length, steps = [];
  const visible = (e) => {
    const c = getComputedStyle(e);
    return c.visibility !== "hidden" && c.display !== "none" && +c.opacity > 0;
  };
  for (const frame of frames) {
    film.time((frame - frame0) / fps, false);
    if (document.querySelectorAll("*").length !== many) unknown.add("something was added or removed while it played");
    const now = new Map();
    for (const [e, name] of found) {
      if (!visible(e)) continue;
      const k = name();
      if (k) now.set(k, (now.get(k) || 0) + 1);
    }
    for (const k of new Set([...was.keys(), ...now.keys()])) {
      const change = (now.get(k) || 0) - (was.get(k) || 0);
      if (change) steps.push([k, frame, change]);
    }
    was.clear();
    for (const [k, v] of now) was.set(k, v);
  }
  return [{ first: frames[0], count: frames.length, steps, left: [...was], unknown: [...unknown] }];
}"""

Steps = dict[tuple, dict[int, int]]


def _step(steps: Steps, key: tuple, frame: int, change: int) -> None:
    mine = steps.setdefault(key, {})
    mine[frame] = mine.get(frame, 0) + change
    if not mine[frame]:
        del mine[frame]


def _listed(pages: dict, over: dict) -> Steps:
    """The two saved lists as changes: how many of each thing appear (+) or go (-) on each frame."""
    out: Steps = {}

    def show(key: tuple, x: dict, count: int = 1) -> None:
        _step(out, key, x["start"], count)
        _step(out, key, x["end"], -count)

    for page in pages["pages"]:
        for x in page["texts"]:
            show(("text", x["where"], x["from"], x["text"]), x)
        for x in page["art"]:
            show(("art", x["name"], json.dumps(x["params"])), x)
    for x in over["captions"]:
        show(("caption", x["text"]), x)
        for w in x["lit"]:
            show(("lit word", x["text"], w["word"]), w)
    for x in over["watermark"]:
        show(("watermark", x["text"], x["file"]), x)
    for x in over["shapes"]:
        show(("shape", x["where"], x["what"]), x, x["count"])
    return out


def _shown(got: list[dict], film: dict) -> Steps:
    """What the browser saw, as the same kind of changes. A drawing is named by the exact files it shows."""
    art, lines, letters = {}, {}, {}
    places = [(s["key"], n) for s in film["pages"] for n in s["nodes"]]
    for where, n in places + [("turn", n) for u in film["turns"] for n in u["nodes"]]:
        for p in (p for p in n["parts"] if p["t"] == "img"):
            for files, drawn in zip(p["files"], p["art"], strict=True):
                art[f"{where}/{n['id']}", tuple(f"a/{x}" for x in files)] = (drawn["name"],
                                                                             json.dumps(drawn["settings"]))
    raw: Steps = {}
    for part in sorted(got, key=lambda x: x["first"]):
        for k, frame, change in part["steps"]:
            _step(raw, _tuple(json.loads(k)), frame, change)
        for k, count in part["left"]:                         # carried on by the next span, if it is still there
            _step(raw, _tuple(json.loads(k)), part["first"] + part["count"], -count)
    out: Steps = {}
    for key, steps in raw.items():
        what, *rest = key
        if what == "line":
            where, of, block, top, text = rest
            lines.setdefault((where, of, block), []).append((top, text, steps))
            continue
        if what == "letter":
            where, index, text = rest
            letters.setdefault(where.split("/")[0], []).append((index, where, text, steps))
            continue
        if what == "art":
            name = ("art", *art.get((rest[0], rest[1]), ("a drawing that is not planned", f"{rest[0]} {rest[1]}")))
        elif what == "drawn":
            name = ("text", rest[0].split("/")[-1], "drawn", rest[1])
        else:
            name = ("lit word" if what == "lit" else what, *rest)
        for frame, change in steps.items():
            _step(out, name, frame, change)
    for (where, of, _), found in lines.items():               # the lines of one block are one text, and go together
        found.sort(key=lambda x: x[0])
        name = ("text", where.split("/")[-1], of, " ".join(text for _, text, _ in found))
        for frame, change in found[0][2].items():
            _step(out, name, frame, change)
        if any(steps != found[0][2] for _, _, steps in found):
            _step(out, ("text", where, of, "lines of one text that do not appear together"), 0, 1)
    spelled = {"".join(n["all"].upper().split()): n["all"] for _, n in places if n.get("letter") is not None}
    for found in letters.values():                            # cut-out letters: from the first one to the last
        found.sort(key=lambda x: x[0])
        said = "".join(text for _, _, text, _ in found).upper()
        name = ("text", found[0][1].split("/")[-1], "text", spelled.get(said, said))
        _step(out, name, min(min(steps) for *_, steps in found), 1)
        _step(out, name, max(max(steps) for *_, steps in found), -1)
    return out


def _tuple(x):
    return tuple(map(_tuple, x)) if isinstance(x, list) else x


def compare_lists(project: Path, frames: int | None = None) -> list[str]:
    """Compares the saved lists (pages.json and overlay.json) with everything the built pages really show, on every
    frame: each text, drawing, caption, lit word, watermark and shape, when it appears and goes, and how many there
    are. Anything that is not in a list, or cannot be named, is a problem. Returns the problems. It does not compare
    places (`problems` does) or what can be seen under something else, and only the finished video proves what a
    viewer sees. `frames` compares only the first ones."""
    project, manifest = Path(project), load(project)
    if lost := {"film.json", "pages.json", "overlay.json"} - set(manifest["records"]):
        raise BuildError(f"this film was saved without {', '.join(sorted(lost))}")
    pages, over, film = (json.loads((project / f"{n}.json").read_text(encoding="utf-8"))
                         for n in ("pages", "overlay", "film"))
    wrong = []
    for name, saved, version in (("pages.json", pages, L.FINISHED), ("overlay.json", over, OVERLAY)):
        true = {"format": version, "size": manifest["size"], "item": film["item"],
                **{k: manifest[k] for k in ("code_version", "art_version")}}
        wrong += [f"{name} is for another {k}: {saved.get(k)!r}, not {v!r}" for k, v in true.items()
                  if saved.get(k) != v]
    if over.get("frames") != manifest["frames"]:
        wrong.append("overlay.json is for another length")
    if wrong:
        return wrong
    last = manifest["frames"] if frames is None else frames
    got = browse(project, list(range(last)), look=SEEN)
    if sum(x["count"] for x in got) != last:
        raise BuildError("the browser did not check every frame against the lists")
    out = [f"nobody knows what this is: {u}" for u in sorted({u for x in got for u in x["unknown"]})]
    return out + differences(_listed(pages, over), _shown(got, film), last)


def differences(listed: Steps, shown: Steps, last: int) -> list[str]:
    """Everything whose changes are not the same on both sides, up to frame `last`."""
    out = []
    for key in sorted({*listed, *shown}, key=str):
        want, have = ({f: n for f, n in side.get(key, {}).items() if f < last} for side in (listed, shown))
        if want != have:
            at = min(f for f in {*want, *have} if want.get(f) != have.get(f))
            out.append(f"{key}: from frame {at}, the lists say {_say(want, at)} and the page shows {_say(have, at)}")
    return out


def _say(steps: dict[int, int], at: int) -> str:
    return f"{sum(n for f, n in steps.items() if f <= at)} (changes at {sorted(steps)[:6]})"


def probe(project: Path, frames: list[int]) -> list[dict]:
    """What the real pages show on these frames."""
    seen = browse(project, frames, look=LOOK)
    if sorted(x["frame"] for x in seen) != sorted(frames):
        raise BuildError(f"the browser checked {len(seen)} of {len(frames)} frames")
    return seen


def screen_text(project: Path) -> dict:
    """Every word the built pages show, on every frame, read from the pages themselves and not from the plan:
    {"complete": bool, "unknown": [...], "frames": count, "shots": [{"page", "scene", "start", "end",
      "texts": [{"text", "from", "node", "start", "end", "readable": [[start, end]]}]}]}

    Times are frames, and an end is the frame after the last. It has page text, letters, captions, the watermark and
    words in drawings. Captions and the watermark go with the page that has the frame. `from` is the plan's field, or
    "caption", "watermark", "drawn", or "unlisted" for text nobody planned. A text is readable while all of it is
    inside the frame, at full size and at rest, with no page turn on screen. It does not check whether something
    covers it: `problems` does that on chosen frames. `complete` is False, and the list must not be trusted, if
    anything on screen does not say what it shows or if any text is unlisted."""
    manifest = load(project)
    film = json.loads((Path(project) / "film.json").read_text(encoding="utf-8"))
    got = browse(project, list(range(manifest["frames"])), look=TEXT)
    if sum(x["count"] for x in got) != manifest["frames"]:
        raise BuildError("the browser did not read every frame")
    texts: list[dict] = []
    for part in sorted(got, key=lambda x: x["first"]):
        for run in part["runs"]:
            before = next((t for t in texts if t["end"] == run["start"] == part["first"] and all(
                t[k] == run[k] for k in ("text", "from", "page", "node"))), None)
            if before:                                    # carried on from one span into the next
                before["end"] = run["end"]
                if before["readable"] and run["readable"] and before["readable"][-1][1] == run["readable"][0][0]:
                    before["readable"][-1][1] = run["readable"].pop(0)[1]
                before["readable"] += run["readable"]
            else:
                texts.append({k: v for k, v in run.items() if k != "key"})
    unknown = sorted({u for x in got for u in x["unknown"]})
    shots = []
    for s, nxt in zip(film["pages"], [*film["pages"][1:], None]):
        a = round(s["t0"] * FPS)
        b = round(nxt["t0"] * FPS) if nxt else manifest["frames"]
        mine = [t for t in texts if t["page"] == s["key"]]
        for t in (t for t in texts if not t["page"] and t["start"] < b and t["end"] > a):
            mine.append({**t, "start": max(a, t["start"]), "end": min(b, t["end"]),
                         "readable": [[max(a, x), min(b, y)] for x, y in t["readable"] if x < b and y > a]})
        keep = ("text", "from", "node", "start", "end", "readable")
        shots.append({"page": s["key"], "scene": s["scene"], "start": a, "end": b,
                      "texts": [{k: t[k] for k in keep} for t in sorted(mine, key=lambda t: (t["start"], t["text"]))]})
    loose = [t for t in texts if t["from"] == "unlisted" or not t["from"]]
    return {"complete": not unknown and not loose and bool(texts),
            "unknown": unknown + [f"unlisted text: {t['text']!r}" for t in loose], "frames": manifest["frames"],
            "shots": shots}


def caption_contrast(project: Path) -> dict[int, float]:
    """The lowest contrast between white words and any real pixel behind the captions, for each frame looked at: the
    middle of every page, and the start, middle and end of every page turn. The captions themselves are hidden."""
    film = json.loads((Path(project) / "film.json").read_text(encoding="utf-8"))
    f = L.frame((film["w"], film["h"]))
    times = {(s["t0"] + s["t1"]) / 2 for s in film["pages"]} | {u["t"] + u["d"] * k for u in film["turns"]
                                                               for k in (-0.4, -0.2, 0, 0.2, 0.4)}
    frames = sorted({min(film["all"] - 1, max(0, round(t * FPS))) for t in times})
    out = {}
    with tempfile.TemporaryDirectory() as folder:
        files = {x: (Path(folder) / f"{x}.png").resolve() for x in frames}
        if sorted(browse(project, frames, stills=files, hide=".caps")) != frames:
            raise BuildError("the browser did not save every frame for the caption contrast")
        for x, path in files.items():
            with Image.open(path) as im:
                box = (round(0.07 * f.w), f.caps[1] + 4, round(0.93 * f.w), f.caps[1] + f.caps[3] - 4)
                px = np.asarray(im.convert("RGB").crop(tuple(map(round, box))), np.float32) / 255
            linear = np.where(px <= 0.04045, px / 12.92, ((px + 0.055) / 1.055) ** 2.4)
            light = float((linear @ np.array([0.2126, 0.7152, 0.0722])).max())
            out[x] = round(1.05 / (light + 0.05), 2)
    return out


# ---------------------------------------------------------------- when to look
def _moves(sheet: dict) -> list[tuple[float, float]]:
    """(start, end) of every move on a page."""
    out = []
    for n in sheet["nodes"]:
        if "in" in n:
            out.append((n["in"]["t"] - n["in"]["lead"], n["in"]["t"] + max(n["in"]["settle"], 0.5)))
        if n.get("wave"):
            out.append((sheet["t0"], n["wave"][0] + 0.42))
        if n.get("src") and n["off"] is not None:
            out.append((n["off"] - P.LEAVE, n["off"]))
        out += [(t, t + settle) for t, _, settle in n.get("moods", [])]
        out += [(t, t + settle) for t, settle, *_ in n.get("reacts", [])]
        if n.get("acts"):
            out.append((n["acts"]["t"] - 0.1, n["acts"]["t"] + n["acts"]["d"]))
        for p in n["parts"]:
            out += [(t - lead, t + settle) for t, lead, settle in filter(None, p.get("times", []))]
    return out


def moments(film: dict) -> list[int]:
    """Frames to check: the opening (the first frame, and up to 1.2 s), every review frame, every caption's start and
    end, every turn at seven points, each piece on its way, as it lands and once it is still, every highlight once it
    is full, and every single frame around a turn beside source text."""
    times = {0.0, 0.4, 0.8, P.COVER - 1 / FPS, film["total"] - 1 / FPS, *(t for _, t in film["looks"])}
    frames: set[int] = set()
    sourced = {s["key"] for s in film["pages"] if s["sourced"]}
    for c in film["caps"]:
        times |= {c["a"], (c["a"] + c["b"]) / 2, c["b"] - 1 / FPS, c["b"]}
    for old, u in zip(film["pages"], film["turns"]):
        times |= {u["t"] + u["d"] * k for k in (-0.45, -0.35, -0.2, 0, 0.2, 0.35, 0.45)}
        if {old["key"], u["key"]} & sourced or u["key"].endswith("-loop") and old["sourced"]:
            a, b = u["t"] - u["d"] / 2 - P.LEAVE, u["t"] + u["d"] / 2
            frames |= set(range(round(a * FPS) - 2, round(b * FPS) + 4))
    for sheet in film["pages"]:
        times.add(sheet["t1"] - P.TURN / 2 - P.LEAVE - 2 / FPS)
        times |= {t + d + 2 / FPS for n in sheet["nodes"] for t, d in n.get("hl", [])}
        for a, b in _moves(sheet):
            times |= {a + (b - a) * k for k in (0.2, 0.4, 0.6, 1)} | {b + 2 / FPS}
    frames |= {round(t * FPS) for t in times}
    return sorted({min(film["all"] - 1, max(0, x)) for x in frames})


# ---------------------------------------------------------------- what must be true
def _reading(words: list[dict]) -> str:
    """Words in the order they are read: by line, then from left to right."""
    left, out = sorted(words, key=lambda w: w["box"][1] + w["box"][3] / 2), []
    while left:
        top = left[0]["box"]
        line = [w for w in left if w["box"][1] < top[1] + top[3] and top[1] < w["box"][1] + w["box"][3]]
        out += [w["text"] for w in sorted(line, key=lambda w: w["box"][0])]
        left = [w for w in left if w not in line]
    return " ".join(out)


def centre(n: dict) -> tuple[float, float]:
    """Where the middle of a piece at rest belongs on its page. Most turn about their middle, but one that unfolds turns
    about its top and one that stands up turns about its base, as in mixed.js."""
    x, y, w, h = n["box"]
    reach = {"unfold": h / 2, "stand": -h / 2}.get(n.get("in", {}).get("how"), 0.0)
    a = math.radians(n["rot"])
    return x + w / 2 - reach * math.sin(a), y + h / 2 - reach + reach * math.cos(a)


def judge(film: dict, seen: list[dict], size: tuple[int, int]) -> dict[int, list[str]]:
    """Problems by script scene, each reported once, at the first time it is seen."""
    f = L.frame(size)
    zone_x = (0.06 * f.w, 0.86 * f.w) if f.vertical else (0.02 * f.w, 0.98 * f.w)
    zone_y = (f.mark[1] + f.mark[3] if f.mark else 0.02 * f.h, f.caps[1] + 2)
    sheets = {s["key"]: s for s in film["pages"]}
    parts = {n["id"]: n for s in film["pages"] for n in s["nodes"]}
    found: dict[int, dict[str, float]] = {}
    before: dict[str, set[str]] = {}
    eps = 1e-5

    for x in sorted(seen, key=lambda q: q["frame"]):
        t = x["frame"] / FPS
        sheet = next(s for s in reversed(film["pages"]) if s["t0"] <= t + eps)
        turn = next((u for u in film["turns"] if u["t"] - u["d"] / 2 - eps <= t < u["t"] + u["d"] / 2 - eps), None)
        still = not turn and not any(a - eps <= t <= b + eps for a, b in _moves(sheet))

        def add(msg: str, scene: int = sheet["scene"]) -> None:
            found.setdefault(scene, {}).setdefault(msg, t)

        want = [s["key"] for s in film["pages"] if s["show"][0] <= t + eps and (
            t < s["show"][1] - eps or s["show"][1] >= film["total"] - eps)]
        if x["pages"] != want:
            add(f"{sheet['kind']}: the wrong page is on screen ({', '.join(x['pages']) or 'none'})")
        for name in x["broken"]:
            add(f"a picture did not load: {name}")
        if len(x["caps"]) > 1:
            add("captions overlap: " + " / ".join(c["text"] for c in x["caps"]))
        for c in x["caps"]:
            cx, cy, cw, ch = c["box"]
            if cx < 0.06 * f.w or cx + cw > 0.94 * f.w or cy < f.caps[1] - 2 or cy + ch > f.caps[1] + f.caps[3] + 2:
                add(f"the caption {c['text']!r} leaves its place")
            if abs(cx + cw / 2 - f.w / 2) > PLACE:
                add(f"the caption {c['text']!r} is {cx + cw / 2 - f.w / 2:+.0f} px from the middle")
            if not any(gx <= cx and gy <= cy and cx + cw <= gx + gw and cy + ch <= gy + gh
                       for gx, gy, gw, gh in x["ledge"]):
                add(f"the caption {c['text']!r} is not on its ledge")
        g = film["ledge"]
        if len(x["ledge"]) != 1 or any(abs(a - g[k]) > PLACE for a, k in zip(x["ledge"][0], "xywh")):
            add("the caption ledge is missing or out of place")
        if bool(x["mark"]) != film["mark"] or any(abs(m[0] - f.mark[0]) > 1 or abs(m[1] - f.mark[1]) > 1
                                                 for m in x["mark"]):
            add("the watermark is missing or out of place")
        if turn and not turn["reveal"] and abs(turn["t"] - t) < 0.5 / FPS and not _covered(x["turns"], f):
            add("the page changes while the page turn does not cover the whole frame")
        if any(u["faint"] for u in x["turns"]) or any(n["faint"] for n in x["nodes"]):
            add(f"{sheet['kind']}: something is see-through")
        _judge_source(x, sheet, turn, still, f, parts, add)
        if t < P.COVER and x["pages"]:
            mine = [n for n in x["nodes"] if n["page"] == film["pages"][0]["key"]]
            said = "".join(n["letters"] for n in mine) or _reading([w for n in mine for w in n["text"]
                                                                   if w["of"] == "text"])
            if said.replace(" ", "").upper() != film["hook"].replace(" ", "").upper():
                add(f"the opening shows {said!r}, not the approved hook {film['hook']!r}")
            if not any(n["role"] in ("person", "item") for n in mine):
                add("the opening has no person or thing on it")

        real = [n for n in x["nodes"] if n["role"] in REAL and n["box"][2] > 4 and n["box"][3] > 4]
        above = real + [n for n in x["nodes"] if n["role"] == "cover"]
        if not turn:
            for n in real:
                for face in n["faces"]:
                    for other in above:
                        on_top = other["z"] > n["z"] or other["z"] == n["z"] and above.index(other) > above.index(n)
                        if other["id"] != n["id"] and on_top and L.overlap(tuple(other["box"]), tuple(face), 1):
                            add(f"{sheet['kind']}: {other['role']} {other['id']} covers a face")
                    if L.overlap(tuple(face), f.caps) or (f.mark and L.overlap(tuple(face), f.mark)):
                        add(f"{sheet['kind']}: a face is under the captions or the watermark")
                for w in n["text"]:
                    if not w["fits"]:
                        add(f"{sheet['kind']}: {w['text']!r} is outside its paper")
                    if L.overlap(tuple(w["box"]), f.caps, 1):
                        add(f"{sheet['kind']}: {w['text']!r} is in the caption area")
        if still:
            words = [(n["id"], w) for n in real for w in n["text"]]
            for i, (a, w) in enumerate(words):
                for b, v in words[i + 1:]:
                    if a != b and L.overlap(tuple(w["box"]), tuple(v["box"]), 2):
                        add(f"{sheet['kind']}: {w['text']!r} and {v['text']!r} overlap")
            for n in (n for n in real if n["id"] in parts and n["page"] == sheet["key"]):
                (px, py), (kx, ky, kw, _), (bx, by, bw, bh) = centre(parts[n["id"]]), x["cams"][n["page"]], n["box"]
                dx, dy = bx + bw / 2 - kx - px * kw / f.w, by + bh / 2 - ky - py * kw / f.w
                if max(abs(dx), abs(dy)) > PLACE:
                    add(f"{sheet['kind']}: {n['role']} {n['id']} is ({dx:+.0f}, {dy:+.0f}) px from its planned place")
            for n in real:
                bx, by, bw, bh = n["box"]
                past = {"left": zone_x[0] - bx, "right": bx + bw - zone_x[1], "top": zone_y[0] - by,
                        "bottom": by + bh - zone_y[1]}
                for side in (k for k, px in past.items() if px > 0.5 and n["role"] != "person"):
                    add(f"{sheet['kind']}: {n['role']} {n['id']} is past the {side} of the safe area by "
                        f"{past[side]:.0f} px")
            if _filled(x["nodes"], f) < COVERED:
                add(f"{sheet['kind']}: most of the frame is empty")
        if not turn:
            leaving = {i for i, n in parts.items() if n.get("off") is not None and n["off"] - P.LEAVE <= t + 2 / FPS}
            now = {n["id"] for n in x["nodes"] if n["role"] in REAL}
            gone = before.get(sheet["key"], set()) - now - leaving
            if gone:
                add(f"{sheet['kind']}: {', '.join(sorted(gone))} vanished")
            before[sheet["key"]] = now
            due = {n["id"] for n in sheets[sheet["key"]]["nodes"] if n["role"] in REAL
                   and (n["on"] is None or n["on"] <= t - 1 / FPS) and n["id"] not in leaving}
            if due - now:
                add(f"{sheet['kind']}: {', '.join(sorted(due - now))} should be on screen and is not")
    return {scene: [f"{msg} (first at {t:.2f} s)" for msg, t in sorted(ms.items(), key=lambda q: q[1])]
            for scene, ms in sorted(found.items())}


def _judge_source(x: dict, sheet: dict, turn: dict | None, still: bool, f: L.Frame, parts: dict, add) -> None:
    """Source cards on the real page: never on screen with a page turn or another page, whole with their label, clear
    of everything, and highlighted on exactly the planned words."""
    t, cards = x["frame"] / FPS, [n for n in x["nodes"] if n["src"]]
    if cards and (turn or x["turns"] or len(x["pages"]) > 1):
        add(f"{sheet['kind']}: source text is on screen during a page turn")
    for n in cards:
        planned = parts[n["id"]]
        want = {p["text"] for p in planned["parts"] if p["t"] == "ln"}
        if {w["text"] for w in n["text"]} != want:
            add(f"{sheet['kind']}: part of a source card is missing")
        bx, by, bw, bh = n["box"]
        entering = planned.get("in") and t < planned["in"]["t"] + planned["in"]["settle"] + 1 / FPS
        leaving = planned["off"] is not None and t > planned["off"] - P.LEAVE - 1 / FPS
        if not entering and not leaving:
            if abs(bw - planned["box"][2] * L.CAMERA) > 0.03 * bw and bw < planned["box"][2] - 1:
                add(f"{sheet['kind']}: a source card is not at its full size")
            if bx < 0 or by < 0 or bx + bw > f.w or by + bh > f.caps[1]:
                add(f"{sheet['kind']}: a source card is not whole in the frame")
        around = (bx - NEAR, by - NEAR, bw + 2 * NEAR, bh + 2 * NEAR)
        for other in x["nodes"]:
            if other["id"] != n["id"] and other["role"] not in ("page", "ground") and L.overlap(
                    tuple(other["box"]), around) and other["box"][2] > 4:
                add(f"{sheet['kind']}: {other['role']} {other['id']} is too close to source text")
        full = [i for i, (a, d) in enumerate(planned.get("hl", [])) if t > a + d + 1 / FPS]
        if len(n["marks"]) != len(planned.get("hl", [])):
            add(f"{sheet['kind']}: a highlight is missing")
        for i in full if len(n["marks"]) == len(planned.get("hl", [])) and not leaving else []:
            bar, words, text = (n["marks"][i][k] for k in ("bar", "words", "text"))
            left, right = words[0] - bar[0], bar[0] + bar[2] - words[0] - words[2]
            if not -0.5 <= left <= 5 or not -0.5 <= right <= 5 or bar[1] + bar[3] <= words[1] \
                    or bar[1] >= words[1] + words[3] or bar[3] < 0.5 * words[3]:
                add(f"{sheet['kind']}: the highlight does not cover exactly {text!r}")
        planned_marks = [p["text"][a:b] for p in planned["parts"] if p["t"] == "ln" for a, b, *_ in p.get("hl", [])]
        if [m["text"] for m in n["marks"]] != planned_marks:
            add(f"{sheet['kind']}: a highlight is on the wrong words")


def _covered(turns: list[dict], f: L.Frame) -> bool:
    """Whether the pieces of a page turn hide every part of the frame between them, torn edges left out."""
    boxes = [(x + TORN, y + TORN, w - 2 * TORN, h - 2 * TORN) for x, y, w, h in (u["box"] for u in turns if u["cover"])]
    spots = [(f.w * i / 40, f.h * j / 40) for i in range(41) for j in range(41)]
    return all(any(a <= px <= a + c and b <= py <= b + d for a, b, c, d in boxes) for px, py in spots)


def _filled(nodes: list[dict], f: L.Frame) -> float:
    """How much of the content area is under something, counted on a grid. Places waiting to be filled count too."""
    boxes = [n["box"] for n in nodes if n["role"] in REAL | {"ghost", "cover", "string"}]
    x, y, w, h = f.zone
    spots = [(x + w * (i + 0.5) / 24, y + h * (j + 0.5) / 24) for i in range(24) for j in range(24)]
    return sum(any(a <= px <= a + c and b <= py <= b + d for a, b, c, d in boxes) for px, py in spots) / len(spots)


def problems(project: Path) -> dict[int, list[str]]:
    """Every problem the browser can see, by script scene. Raises BuildError if a check could not be done."""
    film = json.loads((Path(project) / "film.json").read_text(encoding="utf-8"))
    found = judge(film, probe(project, moments(film)), (film["w"], film["h"]))
    for frame, contrast in caption_contrast(project).items():
        if contrast < CONTRAST:
            scene = next(s["scene"] for s in reversed(film["pages"]) if s["t0"] <= frame / FPS + 1e-5)
            found.setdefault(scene, []).append(f"white captions have a contrast of only {contrast} to 1 at frame "
                                               f"{frame}; they need {CONTRAST}")
    return found
