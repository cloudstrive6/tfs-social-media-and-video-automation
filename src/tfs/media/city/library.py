"""What a shot can be made of: the places, objects, actions and camera moves the page can draw, with one line on each for
the planner, plus the items built for earlier scripts (see agents/city_builder.py), which join the library once passed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ...config import ROOT, data_dir

PLACES = {
    "desk": "a wooden government desk by tall windows (signing, papers, a decision)", "office": "a public counter with numbered windows and people waiting",
    "court": "inside a courtroom, the bench and three empty chairs", "courthouse": "outside a courthouse with columns", "home": "a living room at night, sofa and table (the viewer's own life)",
    "street": "a street with houses and a small corner store", "market": "a public market with stalls", "school": "outside a school", "classroom": "inside a classroom: a blackboard and rows of empty chairs (a class, or no class)", "jeepney_inside": "inside a jeepney, from the back step: two benches of passengers facing each other, the driver ahead", "hospital": "outside a hospital",
    "bank": "outside a bank, generic", "city_hall": "outside a city or town hall", "workplace": "outside an office building", "house_of_representatives": "outside the House of Representatives",
    "senate": "outside the Senate", "palace": "outside the Palace, the river front", "capitol": "the House, the Senate and the Palace joined by glowing roads",
    "chamber": "a session hall with 24 desks; `lit` desks light up and stay lit (exactly 24 seats: only for the Senate or a share of members)",
    "rooftop": "a round platform above the city, for an idea with no place of its own", "map": "the Philippines as a raised map; the places in `map_places` rise and glow",
}
FEEL = ("worry", "relief", "look_down", "stunned", "slump")      # what any person does with the whole body, also one inside an item built for a script
ACTIONS = ("land", "stamp", "tick", "cross")                  # any object can do these
OBJECTS: dict[str, tuple[str, tuple[str, ...]]] = {           # what it is, and what only it can do
    "document": ("a sheet of paper; `text` is its heading, `lines` its words copied from the source, large", ()), "book": ("a law book with `text` on its cover", ()),
    "receipt": ("a receipt with `text` as its heading", ()), "id_card": ("a made-up ID card with `text` as its heading", ()), "envelope": ("a sealed letter, `text` optional", ()),
    "phone": ("a phone showing `text`, never blank", ()), "calendar": ("a desk calendar; `text` is its heading (DAY, YEAR), counts from `start` to `end`", ("count",)),
    "coins": ("three stacks of coins", ("count",)), "cash": ("a bundle of money, no real note", ()), "clock": ("a clock whose hands turn; `text` is the very hour that is said, as H:MM (4:30), else empty", ("count",)),
    "padlock": ("a padlock", ("open", "close")), "scale": ("a balance scale", ("tip_left", "tip_right", "balance")), "gate": ("a gate with `text` over it", ("open", "close")),
    "gavel": ("a judge's gavel that comes down", ("count",)), "ballot": ("a ballot box with `text` on it; a ballot drops in", ("count",)), "key": ("a key", ()), "house": ("a small house", ()),
    "jeepney": ("a jeepney", ()), "medkit": ("a first aid case", ()), "megaphone": ("a megaphone", ()), "hardhat": ("a worker's hard hat", ()), "rice": ("a sack of rice", ()),
    "signpost": ("a road sign with `text`", ()), "person": ("one figure with a plain drawn face; `look` is barong, terno or staff; `raise` lifts a hand, to announce (it reads as a wave: a person who suspends, opens or closes something is a `turn_sign`); `worry` holds the head, `relief` lets the worry go; `look_down` bends to see what is at the feet; `stunned` leans back with both hands on the head (a number too big to take in); `slump` hangs the head and shoulders, tired; `go_in` walks away from us with a lunch bag, into the place behind (to work, home)", ("walk", "raise", "go_in", *FEEL)), "group": ("three people", ()),
    "family": ("a parent and a child with a school bag, under one umbrella outdoors: the viewer's own side of the story; their faces and arms show what they feel: `worry` holds the head while the child looks up, `ask` opens the arms to the viewer with a question, `relief` smiles while the child jumps for joy, `turn_back` turns home. In the `bedroom`: `sleep` is the child asleep and the worried parent who reaches out to wake it and stops, `rest` is the same bed when the parent, relieved, draws the blanket up, takes the hands back and lets the child sleep", ("walk", "turn_back", "worry", "ask", "relief", "sleep", "rest")),
    "turn_sign": ("a person (`look`) who turns a hanging sign round until its `text` (CLASSES SUSPENDED, OFFICE OPEN) faces the viewer: somebody decides", ("turn",)),
    "two_towns": ("two small town halls side by side, each named LGU and with its own sign: one town decides one thing and the next another. `text` holds both signs with a slash between them (CLASSES SUSPENDED / NOT SUSPENDED), each at most 20 characters", ("differ",)),
    "gauge": ("a tall tube with a line across it (red, or the colour that its text names: YELLOW, ORANGE or RED), `text` names the line (THRESHOLD, ORANGE RAINFALL: say what is measured), optional: what is measured rises and passes the line, or stops below it, so the rule is not met: a named warning then reads NO by itself (NO ORANGE RAINFALL)", ("stop_below", "pass_line")),
    "pupils": ("one to three pupils with school bags, by age: small (day care to kindergarten), middle (elementary and high school), nearly grown (college); `count` with `start` and `end` 1 to 3 brings in the next age as the narrator adds it, `leave` sends them home glad, `cheer` makes them jump with their arms up: no class", ("count", "leave", "cheer")),
    "lgu": ("one town hall named LGU under a large question mark: nobody knows yet what it decides. With `decide` the paper REPORT comes to it: it waits for a report, only where the narrator says so. When the narrator gives the hour until which it may decide, `text` holds that hour (UNTIL 4:30 AM) and stands there instead of the question mark", ("decide",)),
    "levels": ("steps that rise, each with its number, lit one after the other: for a line that says only how many levels, steps or tiers there are; `end` is how many, 2 to 5", ("count",)),
    "storm": ("a typhoon at full strength: a great dark wheel of cloud turning over two houses, palms bent by the wind, hard rain, a loose roof sheet; always alone in its shot", ()),
    "board": ("a standing board with `text` as its heading and 2 to 4 `rows`, each lighting up as it is said: the thing worth saving", ("count",)),
}
WITH_TEXT = {"document", "book", "receipt", "id_card", "envelope", "phone", "calendar", "gate", "ballot", "signpost", "rice", "board", "turn_sign", "two_towns", "gauge", "lgu", "clock"}
ELSEWHERE = {"courthouse", "school", "hospital", "bank", "city_hall", "workplace", "street", "market"}    # places another town has too
OUTSIDE = ELSEWHERE | {"house_of_representatives", "senate", "palace", "capitol", "rooftop", "desk", "office", "court", "chamber", "classroom", "jeepney_inside"}    # where nobody sleeps
INDOORS = {"desk", "office", "court", "home", "chamber", "classroom", "jeepney_inside"}
WEATHER = {"storm", "gauge", "signal_mast"}                   # it rains on these, so they never stand in a room
CAMERAS = {"push": "moves in, the usual one", "orbit": "goes round it", "low": "from low down, makes it stand tall", "top": "from above", "crane": "comes down from high up", "slide": "passes sideways",
           "crash": "opening only: rushes straight in", "whip": "opening only: swings fast round to it", "drop": "opening only: falls from high above", "rush": "opening only: races in along the ground",
           "close": "near and calm", "wide": "shows the whole place, with no object in it"}
NAME = re.compile(r"[a-z][a-z_]{2,24}")
FOLDERS = (ROOT / "assets/city_library",)                     # in the repo; a run's own folder comes on top


def folders() -> list[Path]:
    return [*FOLDERS, data_dir() / "city_library"]


def built() -> dict[str, dict]:
    """Items built for earlier scripts that passed: name -> its card, with `code`. A damaged one is left out."""
    out: dict[str, dict] = {}
    for folder in folders():
        for card in sorted(folder.glob("*.json")) if folder.is_dir() else ():
            try:
                item = json.loads(card.read_text(encoding="utf-8"))
                code = card.with_suffix(".js").read_text(encoding="utf-8")
                if NAME.fullmatch(card.stem) and item["name"] == card.stem and item["type"] in ("object", "place") and item["passed"] is True and "levels" in item:    # older cards cannot be told where to stop
                    out[card.stem] = {**item, "code": code}
            except (OSError, ValueError, KeyError, TypeError):
                continue
    return out


def keep(item: dict) -> None:
    folder = data_dir() / "city_library"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{item['name']}.js").write_text(item["code"], encoding="utf-8", newline="\n")
    (folder / f"{item['name']}.json").write_text(json.dumps({k: v for k, v in item.items() if k != "code"}, indent=1) + "\n", encoding="utf-8", newline="\n")


def catalogue(extra: dict[str, dict] | None = None) -> dict:
    """Everything the planner may name."""
    more = {**built(), **(extra or {})}
    places = {**PLACES, **{n: m["about"] for n, m in more.items() if m["type"] == "place"}}
    objects = {n: {"about": about, "own_actions": list(own)} for n, (about, own) in OBJECTS.items()}
    objects |= {n: {"about": m["about"], "own_actions": (["count"] if m.get("moves") else []) + (list(FEEL) if m.get("code", "").count("k.person(") == 1 else []), "carries_text": bool(m.get("has_text")), **({"levels": m["levels"]} if m.get("levels") else {})} for n, m in more.items() if m["type"] == "object"}
    return {"places": places, "objects": objects, "actions_for_any_object": list(ACTIONS), "cameras": CAMERAS}
