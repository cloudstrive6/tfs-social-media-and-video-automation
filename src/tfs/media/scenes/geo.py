"""Scene templates: the places the map template can draw, and their shapes.

A plan names a place by a word or two. Everything drawn for it (the shape, the pin, where the label points) comes from
this file and from assets/geo/ph_provinces.json, never from a model. A name this file does not know is not drawn: the
plan is refused instead.

Three kinds of place can be named:
- a province, by its name in the geo file (or one of the few other spellings in ALSO);
- a region, by one of the names in REGIONS, drawn as all of its provinces and cities together;
- one of the cities in CITIES, drawn as a pin.
The name shown on screen is this file's own spelling of it (see label), never the plan's typing.

Known gaps in the geo file, which this code cannot mend and does not paper over:
- Highly urbanized and independent cities are rows of their own, so a province's shape leaves its city out (Cebu
  without Cebu City, Iloilo without Iloilo City). A region is drawn with its cities.
- Isabela City has no row: it is inside the shape of Basilan. It belongs to the Zamboanga Peninsula, not to the
  Bangsamoro region, so both of those regions would be drawn wrong and neither can be named (UNSURE).
- The barangays of Cotabato province that joined the Bangsamoro region are still inside the shape of Cotabato. The
  province cannot be named (STALE), and neither can Soccsksargen, which would be drawn with them (UNSURE).
- Pateros has no row, so Metro Manila is drawn without that one small town.
- One city of Metro Manila is typed as a province in the file. It is in the capital region, so it cannot be named.
"""
from __future__ import annotations

import json
import math
import re
from functools import lru_cache

from ...config import ROOT

FILE = ROOT / "assets" / "geo" / "ph_provinces.json"
NCR, NIR, IX = "National Capital Region", "Negros Island Region", "Zamboanga Peninsula (Region IX)"
ARMM, XII = "Autonomous Region in Muslim Mindanao (ARMM)", "SOCCSKSARGEN (Region XII)"
# The geo file's own region names, each with the names a plan may use for it. Short forms that are also plain
# English words (CAR) are left out: the word in a script would pass for the place.
REGIONS = {
    NCR: ("Metro Manila", "National Capital Region", "NCR"),
    "Cordillera Administrative Region (CAR)": ("Cordillera Administrative Region", "Cordillera"),
    "Ilocos (Region I)": ("Ilocos Region", "Region I"),
    "Cagayan Valley (Region II)": ("Cagayan Valley", "Region II"),
    "Central Luzon (Region III)": ("Central Luzon", "Region III"),
    "CALABARZON (Region IV-A)": ("Calabarzon", "Region IV-A"),
    "MIMAROPA (Region IV-B)": ("Mimaropa",),
    "Bicol (Region V)": ("Bicol Region", "Bicol", "Region V"),
    "Western Visayas (Region VI)": ("Western Visayas", "Region VI"),
    "Central Visayas (Region VII)": ("Central Visayas", "Region VII"),
    "Eastern Visayas (Region VIII)": ("Eastern Visayas", "Region VIII"),
    IX: ("Zamboanga Peninsula", "Region IX"),
    "Northern Mindanao (Region X)": ("Northern Mindanao", "Region X"),
    "Davao (Region XI)": ("Davao Region", "Region XI"),
    XII: ("Soccsksargen", "Region XII"),
    "Dinagat Islands (Region XIII)": ("Caraga", "Region XIII"),
    ARMM: ("Bangsamoro", "Bangsamoro Autonomous Region", "BARMM"),
    NIR: ("Negros Island Region",),
}
# Regions whose drawn shape is known to be wrong (see the gaps above). They are grouped, so every row still belongs to
# one region, but no plan can name them until the geo file is mended.
UNSURE = frozenset({ARMM, IX, XII})
# The geo file is older than two changes to the regions, so these are moved here: the Negros Island Region
# (Republic Act 12000, 2024) and Sulu, placed in Region IX in 2025 after it left the Bangsamoro region.
MOVED = {"Sulu": IX, "Negros Occidental": NIR, "Bacolod": NIR, "Negros Oriental": NIR, "Siquijor": NIR}
# Provinces whose borders changed after the file was drawn. Their old shape would be wrong under their name, so they
# cannot be named on their own. They are still drawn as land and as part of their region.
STALE = frozenset({"Maguindanao", "Davao del Sur", "Surigao del Norte", "Cotabato"})
ALSO = {"Mindoro Oriental": ("Oriental Mindoro",), "Mindoro Occidental": ("Occidental Mindoro",),
        "Compostela Valley": ("Davao de Oro",), "Samar": ("Western Samar",)}
CITIES = {                                                 # name: (longitude, latitude)
    "Manila": (120.98, 14.60), "Quezon City": (121.03, 14.65), "Baguio": (120.57, 16.43),
    "Baguio City": (120.57, 16.43), "Cebu City": (123.90, 10.32), "Iloilo City": (122.55, 10.70),
    "Bacolod": (122.98, 10.63), "Bacolod City": (122.98, 10.63), "Cagayan de Oro": (124.65, 8.45),
    "Cagayan de Oro City": (124.65, 8.45), "Davao City": (125.63, 7.11), "Zamboanga City": (122.08, 6.92),
    "General Santos": (125.17, 6.12), "General Santos City": (125.17, 6.12),
}
# A name is its words joined by single spaces or hyphens, and nothing else: no other sign, no second space
NAME = re.compile(r"[A-Za-z0-9\u00f1\u00d1]+(?:[ -][A-Za-z0-9\u00f1\u00d1]+)*")
WEST, EAST, SOUTH, NORTH = 116.85, 126.70, 4.55, 20.95     # the frame every map uses, in degrees
SCALE = 60.0                                               # drawing units for one degree of latitude
SQUEEZE = math.cos(math.radians((SOUTH + NORTH) / 2))      # a degree of longitude is this much narrower here
SMALL = 30.0                                               # a place whose largest piece is smaller gets a pin, to be seen


def words(text: str) -> tuple[str, ...]:
    """A name as its words in small letters, so `Tawi-Tawi`, `tawi tawi` and `TAWI-TAWI` are one name."""
    return tuple(re.findall(r"[a-z0-9\u00f1]+", str(text).lower()))


@lru_cache(maxsize=1)
def _file() -> list[dict]:
    return json.loads(FILE.read_text(encoding="utf-8"))


def regions() -> dict[str, list[int]]:
    """Each region of REGIONS, by the geo file's own name for it, with the rows that are in it today."""
    rows = _file()
    return {own: [n for n, r in enumerate(rows) if MOVED.get(r["name"], r["region"]) == own] for own in REGIONS}


@lru_cache(maxsize=1)
def _known() -> dict[tuple[str, ...], tuple[str, dict]]:
    """Every name a plan may use, as its words, with this file's spelling of it and what to draw."""
    rows, grouped = _file(), regions()
    out: dict[tuple[str, ...], tuple[str, dict]] = {}
    for n, r in enumerate(rows):
        if r["type"] == "Province" and n not in grouped[NCR] and r["name"] not in STALE:
            for name in (r["name"], *ALSO.get(r["name"], ())):
                out[words(name)] = (name, {"fill": [n]})
    for own, names in REGIONS.items():
        if own in UNSURE:
            continue
        for name in names:
            out[words(name)] = (name, {"fill": grouped[own]})
            if "Region" not in name and name not in ("Metro Manila", "NCR"):     # `Bicol Region`, `Caraga Region`
                out.setdefault(words(name + " Region"), (name + " Region", {"fill": grouped[own]}))
    for name, at in CITIES.items():
        out[words(name)] = (name, {"at": at})
    return out


@lru_cache(maxsize=1)
def places() -> dict[tuple[str, ...], dict]:
    """Every name a plan may use, as its words, with what to draw: `fill` (rows of the geo file) or `at` (a pin)."""
    return {key: found for key, (_, found) in _known().items()}


def label(name) -> str | None:
    """This file's own spelling of a place, which is what the screen shows, or None when `name` is not exactly a
    known name: its words, in any case, joined by single spaces or hyphens. Anything else typed with a name (a
    question mark, an arrow, letters of another alphabet) makes it no name at all."""
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return None
    found = _known().get(words(name))
    return found[0] if found else None


def place(name) -> dict | None:
    """What to draw for this name, or None when the map does not know it."""
    return _known()[words(name)][1] if label(name) else None


def _xy(lon: float, lat: float) -> tuple[float, float]:
    return round((lon - WEST) * SQUEEZE * SCALE, 1), round((NORTH - lat) * SCALE, 1)


def _path(rows: list[int]) -> str:
    return "".join("M" + "L".join(f"{x:g} {y:g}" for x, y in (_xy(*p) for p in ring)) + "Z"
                   for n in rows for ring in _file()[n]["polys"] if len(ring) >= 3)


def _anchor(ring: list) -> tuple[float, float]:
    """A point that is surely inside a ring, for a label's leader to end on: the middle of the widest stretch of
    the ring along the line through the height of its middle. The middle of its area alone can lie outside a bent
    shape (a province that curls round a bay), and the leader would then point at the sea or at a neighbour."""
    _, cx, cy = _middle(ring)
    pts = [_xy(*p) for p in ring]
    cuts = sorted(x0 + (cy - y0) * (x1 - x0) / (y1 - y0)
                  for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]) if (y0 > cy) != (y1 > cy))
    spans = [(b - a, (a + b) / 2) for a, b in zip(cuts[0::2], cuts[1::2])]
    return (max(spans)[1], cy) if spans else (cx, cy)


def _middle(ring: list) -> tuple[float, float, float]:
    """(area, x, y): a ring's size and the middle of its area, in drawing units."""
    pts = [_xy(*p) for p in ring]
    a = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        cross = x0 * y1 - x1 * y0
        a, cx, cy = a + cross, cx + (x0 + x1) * cross, cy + (y0 + y1) * cross
    if abs(a) < 1e-9:
        return 0.0, pts[0][0], pts[0][1]
    return abs(a) / 2, cx / (3 * a), cy / (3 * a)


@lru_cache(maxsize=1)
def _land() -> str:
    return _path(list(range(len(_file()))))


def drawing(names: list[str]) -> dict:
    """What the page needs to draw a map with these places: the frame, the land, and each place's shape or pin.
    A name the map does not know raises KeyError: the plan check refuses such a plan before this is called."""
    w, h = _xy(EAST, SOUTH)
    out = {"w": w, "h": h, "land": _land(), "places": {}}
    for name in names:
        found = place(name)
        if found is None:
            raise KeyError(name)
        if "at" in found:
            x, y = _xy(*found["at"])
            out["places"][name] = {"x": x, "y": y, "pin": True}
            continue
        rings = [ring for n in found["fill"] for ring in _file()[n]["polys"] if len(ring) >= 3]
        _, largest = max((_middle(ring)[0], ring) for ring in rings)        # the label points at the largest piece
        x, y = _anchor(largest)
        xs, ys = zip(*(_xy(*p) for p in largest))
        out["places"][name] = {"d": _path(found["fill"]), "x": round(x, 1), "y": round(y, 1),
                               "pin": max(max(xs) - min(xs), max(ys) - min(ys)) < SMALL}
    return out
