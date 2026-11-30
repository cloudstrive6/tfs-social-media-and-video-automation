"""Whole-video looks for the atlas engine, and which one a piece gets (2026-11-30).

The owner, 2026-11-30: "Also for the creativity/style/design, you need to use different styles as well and not just a
templated one that we have. Also use full vertical/full screen b-rolls as well often too. We need to have different
styles/designs of the video as whole for TFS."

The drawing lives in engine/runtime/atlas_looks.js; this module names the looks, ships their fonts and picks one per
piece. The pick is deterministic: the look that best fits the topic, never the look of the piece just before it (by
posting time), ties going to the look used least recently. A piece keeps its look through every fix round
(cached in the item folder as look.json).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Look:
    name: str
    label: str
    atlas: str                       # the style-atlas cards it is built from
    fonts: tuple[tuple[str, str], ...] = ()     # (CSS family, file in assets/fonts)
    fit: tuple[str, ...] = ()        # topic words that suit it (lower case, matched on word starts)
    broll_every: float = 10.0        # Shorts: at most this many seconds between full-screen photos
    grammar: str = ""                # what the designer plans differently in this look (layouts, kinds, pacing)


LOOKS: dict[str, Look] = {l.name: l for l in (
    Look("paper", "Atlas Paper", "TFS style v2 (approved 2026-11-24)", (),
         ("constitution", "election", "vote", "senate", "congress", "president", "rights", "law", "bill", "charter",
          "civil service", "barangay", "local government", "official", "good governance"),
         grammar="Atlas Paper: the map carries the story; cards and charts over the paper map; one map move per scene."),
    Look("case", "Case File", "21 Pin Wall", (("Courier Prime", "CourierPrime-Bold.ttf"), ("Inter", "Inter-ExtraBold.otf"),
                                              ("Mansalva", "Mansalva-Regular.ttf")),
         ("audit", "coa", "ghost", "corrupt", "plunder", "graft", "ombudsman", "sandiganbayan", "case", "court",
          "impeach", "anomal", "overpric", "kickback", "probe", "investigat", "charge", "fraud", "flood control",
          "accountab", "trial", "complaint", "lifestyle check", "saln"),
         grammar="Case File: build the piece as an investigator's board. Favour `doc` shots (the actual text, circled), `checklist` verdicts, `stamp`s on the turn, `dates` for the timeline of what happened and `media` cards of the places and bodies involved; few charts (one at most, for the key amount); the map only to say where."),
    Look("blueprint", "Blueprint", "05 Blueprint Build", (("Oswald", "Oswald-Bold.ttf"), ("Inter", "Inter-ExtraBold.otf"),
                                                          ("Courier Prime", "CourierPrime-Bold.ttf")),
         ("budget", "road", "bridge", "infrastructure", "traffic", "train", "rail", "mrt", "lrt", "subway", "dpwh",
          "project", "debt", "tax", "flood", "dam", "airport", "port", "expressway", "highway", "power", "water",
          "how ", "process", "plan", "build"),
         grammar="Blueprint: explain how the thing works or where the money goes. Favour `barchart`, `linechart`, `balance`, `waffle` and `timeline` builds with labelled parts, one step per spoken point; a `broll` of the road, rail or structure named; numbers build on their words."),
    Look("night", "Night Desk", "07 Neon Sign, 11 LED Wall", (("Bebas Neue", "BebasNeue-Regular.ttf"), ("Inter", "Inter-ExtraBold.otf"),
                                                              ("Courier Prime", "CourierPrime-Bold.ttf")),
         ("price", "inflation", "scam", "hack", "crime", "drug", "security", "china", "west philippine sea", "oil",
          "electric", "rate", "icc", "war", "breaking", "warning", "fake", "online", "cyber", "rice"),
         grammar="Night Desk: urgent and number-led. Open on the single most striking figure as a `bigtext` or `balance` count-up; short shots (about 2 to 4 s each), one big number per shot, `stamp`s for the verdict; a `broll` of the place or object at least every 10 s."),
    Look("film", "Documentary", "24 Museum Gallery, editorial photo-led", (("Playfair Display", "PlayfairDisplay-ExtraBold.ttf"),
                                                                           ("Inter", "Inter-ExtraBold.otf"), ("Oswald", "Oswald-Bold.ttf")),
         ("ofw", "remittance", "abroad", "migrant", "history", "heritage", "culture", "typhoon", "disaster",
          "earthquake", "island", "province", "family", "poverty", "farmer", "fisher", "school", "teacher",
          "health", "hospital", "life", "people"), broll_every=7.0,
         grammar="Documentary: photo-led. Most scenes open on a full-screen `broll` or `media` photo of a place or object the line names (at least every 7 s); cards stay few and short, one idea each; at most one chart; let the photos breathe (4 to 6 s), with the lower third doing the explaining."),
)}
DEFAULT = "paper"


def look(name: str) -> Look:
    return LOOKS.get(name) or LOOKS[DEFAULT]


def fit_score(name: str, text: str) -> int:
    t = " " + re.sub(r"\s+", " ", text.lower()) + " "
    return sum(1 for w in LOOKS[name].fit if (" " + w) in t)


def pick(text: str, recent: list[str], allowed: list[str] | None = None) -> str:
    """The look for a piece about `text`. `recent` lists the looks of the pieces before it, newest first: the newest
    is never repeated; among the rest the best topic fit wins, then the one used least recently, then the order of
    LOOKS."""
    names = [n for n in (allowed or list(LOOKS)) if n in LOOKS] or [DEFAULT]
    last = recent[0] if recent else None
    pool = [n for n in names if n != last] or names
    order = list(LOOKS)

    def age(n: str) -> int:                       # how many pieces ago it was used (never: very old)
        return recent.index(n) if n in recent else 10_000

    return max(pool, key=lambda n: (fit_score(n, text), age(n), -order.index(n)))


def font_css(name: str) -> str:
    """@font-face rules for the look's extra fonts. One file per family, declared across every weight so the
    browser never fakes a bold."""
    return "".join(f"@font-face{{font-family:'{fam}';font-weight:100 900;src:url({f})}}" for fam, f in look(name).fonts)


def font_files(name: str) -> list[str]:
    return [f for _, f in look(name).fonts]


def cached(d: Path, text: str, recent: list[str], allowed: list[str] | None = None, saved: str = "") -> str:
    """The piece's look, picked once and kept in <item>/look.json so every fix round and re-render keeps it. If that
    file is lost or unreadable, the look saved with the item (`saved`) is kept rather than picking a new one."""
    p = d / "look.json"
    if p.exists():
        try:
            name = json.loads(p.read_text(encoding="utf-8")).get("look", "")
            if name in LOOKS:
                return name
        except ValueError:
            pass
    name = saved if saved in LOOKS else pick(text, recent, allowed)
    p.write_text(json.dumps({"look": name, "after": recent[:3]}, ensure_ascii=False), encoding="utf-8")
    return name
