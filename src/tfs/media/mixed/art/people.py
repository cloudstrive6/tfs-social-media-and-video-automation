"""The cast: whole figures, or figures that end behind a desk. Every person is original and generic.

Anything not asked for is picked from the seed, so two seeds give two different people while one seed and one set of
choices always gives the same person. Uniforms are plain: no badge, seal, rank, logo or name.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from . import props
from .heads import FACES, HAIR_COLOURS, HAIR_F, HAIR_M, MOODS, SKINS, Face, Head, reach
from .ink import GOLD, NAVY, TEAL, WHITE, Ink, arc, box, darker, oval, place, poly, spline, subseed, tube

BODY, HEAD, ARM, HAND, OTHER_ARM = range(1, 6)          # the parts marked in Ink.owner
COLOURS = {"mustard": "#E9A93A", "teal": "#3E9490", "rust": "#C8673F", "plum": "#8A5A83", "sage": "#8FA876",
           "sky": "#9CC3DC", "navy": "#33496F", "cream": "#EFE4C8", "coral": "#DE8A72",
           "stone": "#D6CFC0", "grey": "#6A6B6E", "khaki": "#8E8674",
           "cocoa": "#8A6652", "denim": "#6F8296", "mauve": "#A88BA0"}
# clothes that could be read as a party's: only these plain colours, whoever asks and whatever the seed
NEUTRAL_CLOTHES = {"uniform": ("grey", "khaki"), "barong": ("cream", "stone")}
# the seed only picks from these: the brighter ones (mustard, rust, navy, coral) are only for a scene that asks
EVERYDAY = ("teal", "plum", "sage", "sky", "cream", "cocoa", "denim", "mauve", "stone", "khaki")
AGES = {"child": (1.12, .70, .66), "young": (1.2, .90, .93), "adult": (1.25, 1.0, 1.0), "elder": (1.22, .95, .95)}
BUILDS = {"slim": 248, "average": 280, "broad": 318}
# job: (usual clothes, extras, hat)
WORK = {"none": (None, (), None), "office": ("shirt", (), None), "teller": ("shirt", ("tie",), None),
        "vendor": ("tee", ("apron",), None), "driver": ("polo", ("towel",), "cap"),
        "farmer": ("sweater", ("towel",), "straw"), "fisher": ("sweater", ("lifevest",), "bucket"),
        "nurse": ("scrubs", ("stethoscope",), None), "teacher": ("cardigan", (), None),
        "student": ("shirt", ("necktie", "backpack"), None), "engineer": ("shirt", ("hivis",), "hardhat"),
        "judge": ("robe", (), None), "lawmaker": ("barong", (), None), "police": ("uniform", (), "peaked"),
        "ofw": ("jacket", ("pillow",), None), "retiree": ("cardigan", (), None),
        "kasambahay": (None, (), None)}
CLOTHES = ("tee", "polo", "shirt", "blouse", "hoodie", "cardigan", "jacket", "sweater", "scrubs", "robe", "barong",
           "uniform")
SHORT_SLEEVES = ("tee", "polo", "scrubs")
ROBE = "#2D2B30"
WORK_COLOUR = {"teller": "#DCE7F2", "office": "#DCE7F2", "nurse": "#6FB0A8", "student": "#FBF6E9",
               "engineer": "#9CC3DC"}
HIJAB = {"teal": "#4E9C95", "plum": "#8E6A92", "sand": "#D9BE93", "navy": "#3C5076", "rose": "#CF8F86"}
BOTTOMS = ("#3B4863", "#5A4A42", "#4C5A50", "#59636F", "#7A6248")
WORK_BOTTOM = {"police": "#4A4A4D", "lawmaker": "#3A383C", "nurse": "#5C9A93", "teller": "#3B4863",
               "student": "#3B4863"}
ITEMS = ("id", "phone", "form", "envelope", "cash", "folder")
POSES = ("rest", "raise", "hold", "point", "think")
PARAMS = {"mood": MOODS, "pose": POSES, "arm": ("low", "mid", "high"), "lean": ("none", "left", "right"),
          "side": ("left", "right"), "item": ITEMS, "body": ("full", "desk"),
          "gender": ("woman", "man"), "age": tuple(AGES), "build": tuple(BUILDS), "skin": tuple(SKINS),
          "hair": tuple(dict.fromkeys(HAIR_F + HAIR_M)), "hijab": ("none", *HIJAB),
          "glasses": ("none", "round", "square"), "clothes": CLOTHES, "colour": tuple(COLOURS), "work": tuple(WORK),
          "apron": (True, False), "tag": ("none", "lanyard", "name_tag")}
DEFAULTS = {"mood": "deadpan", "pose": "rest", "side": "right", "body": "full", "hijab": "none", "work": "none",
            "tag": "none"}
# Blank cards that some jobs may wear, only when asked. They never prove a job, authority or identity.
TAGGED = ("office", "teller", "teacher")
MARKS = (({"pose": ["hold"], "item": ["cash"]}, ("money",)), ({"pose": ["hold"], "item": ["id"]}, ("id_tag",)),
         ({"tag": ["lanyard", "name_tag"]}, ("id_tag",)))


def _others(key: str, *allowed) -> list:
    return [v for v in PARAMS[key] if v not in allowed]


HATTED = [w for w, (_, _, hat) in WORK.items() if hat]
# Requests that cannot be drawn well, or that would be disrespectful or misleading. One is refused when every key
# listed in `when` has one of the values listed for it, counting defaults. A setting with no default that is left out
# never matches, and the seed never picks a blocked combination.
BLOCKED: tuple[tuple[dict[str, list], str], ...] = (
    ({"age": ["child"], "work": _others("work", "none", "student")}, "children are never shown at work"),
    ({"age": ["child"], "clothes": ["scrubs", "robe", "barong", "uniform"]}, "these are working adults' clothes"),
    ({"age": ["child", "young"], "work": ["retiree"]}, "a retiree is an older adult"),
    ({"age": ["child", "young"], "hair": ["receding"]}, "receding hair is drawn for older men"),
    ({"gender": ["woman"], "hair": ["receding"]}, "receding hair is drawn for older men"),
    ({"gender": ["man"], "hijab": list(HIJAB)}, "a hijab is worn by women"),
    ({"hair": list(PARAMS["hair"]), "hijab": list(HIJAB)}, "a hijab covers the hair, so hair has no effect"),
    ({"hair": ["wavy", "curly"], "work": HATTED}, "this hair does not fit under the hat"),
    ({"item": list(ITEMS), "pose": _others("pose", "hold")}, "item only works with pose hold"),
    ({"arm": list(PARAMS["arm"]), "pose": _others("pose", "hold", "point")}, "arm only works with hold and point"),
    ({"apron": [True, False], "work": _others("work", "kasambahay")}, "apron is a choice for kasambahay only"),
    ({"tag": ["lanyard", "name_tag"], "work": _others("work", *TAGGED)}, f"tag only works with {', '.join(TAGGED)}"),
    *(({"mood": ["smirk", "sideeye"], key: values}, "a teasing face on an official takes a side")
      for key, values in (("work", ["police", "lawmaker", "judge"]), ("clothes", ["uniform"]))),
    ({"item": ["cash"], "work": ["police", "lawmaker", "judge"]}, "an official holding cash accuses them"),
    *(({"work": [w], "clothes": _others("clothes", WORK[w][0])}, f"{w} always wears {WORK[w][0]}")
      for w in ("nurse", "judge", "lawmaker", "police")),
    *(({"clothes": [WORK[w][0]], "work": _others("work", "none", w)}, f"{WORK[w][0]} belongs to {w}")
      for w in ("nurse", "judge", "police")),
    ({"clothes": ["barong"], "work": ["vendor", "driver", "farmer", "fisher", "engineer", "ofw", "kasambahay",
                                      "student"]}, "barong does not fit what this job wears"),
    ({"clothes": ["robe"], "colour": list(COLOURS)}, "a robe has one colour, so colour has no effect"),
    ({"work": ["judge"], "colour": list(COLOURS)}, "a robe has one colour, so colour has no effect"),
    *(({key: [value], "colour": _others("colour", *NEUTRAL_CLOTHES[clothes])},
       f"only neutral colours: {', '.join(NEUTRAL_CLOTHES[clothes])}")
      for key, value, clothes in (("clothes", "uniform", "uniform"), ("work", "police", "uniform"),
                                  ("clothes", "barong", "barong"), ("work", "lawmaker", "barong"))),
)


def blocked(p: dict) -> str | None:
    """Why this request cannot be drawn, or None. `p` already has its defaults filled in."""
    return next((why for when, why in BLOCKED if all(k in p and p[k] in v for k, v in when.items())), None)


@dataclass(frozen=True)
class Person:
    face: Face
    age: str
    half: float           # half the width of the shoulders, arms included
    tall: float           # how the height of the body is scaled
    scale: float          # head size
    clothes: str
    extras: tuple[str, ...]
    colour: str
    bottom: str
    skirt: bool
    arm: str
    lean: int             # -1 left, 0 upright, 1 right


def settle(p: dict, seed: int) -> dict:
    """Every setting, with the open ones picked by the seed. Never a blocked combination, and never a change to
    something that was asked for."""
    names = ("gender", "age", "build", "skin", "hair", "glasses", "colour", "clothes", "arm", "lean", "apron")
    roll = dict(zip(names, np.random.default_rng(subseed(seed, "person")).random(len(names)).tolist()))
    p = DEFAULTS | p

    def pick(key: str, options) -> None:
        """Choose for an open setting, skipping anything that would break a rule. If nothing is left, it stays open
        for the next, wider choice."""
        options = [v for v in options if not blocked(p | {key: v})]
        if key not in p and options:
            p[key] = options[int(roll[key] * len(options))]

    work = p["work"]
    if p["hijab"] != "none":
        pick("gender", ("woman",))
    pick("gender", ("man",) if p.get("hair") == "receding" else ("woman", "man"))
    if work in ("student", "retiree", "judge", "lawmaker"):
        pick("age", ({"student": "young", "retiree": "elder"}.get(work, "adult"),))
    if work in ("police", "ofw", "engineer", "nurse", "driver", "teller", "office") or p.get("clothes") == "uniform":
        pick("age", ("adult", "adult", "young"))
    pick("age", ("adult", "adult", "young", "adult", "elder"))
    if p["hijab"] == "none":
        men = ("short", "crew", "wavy") if p["age"] == "child" else \
            [h for h in HAIR_M if h != "receding" or p["age"] == "elder"]
        pick("hair", HAIR_F if p["gender"] == "woman" else men)
    if work == "kasambahay":
        pick("apron", (True, False))
    pick("clothes", (WORK[work][0],) if WORK[work][0] else
         ("tee", "polo", "blouse" if p["gender"] == "woman" else "shirt", "hoodie", "cardigan", "sweater"))
    if p["clothes"] in NEUTRAL_CLOTHES:
        pick("colour", NEUTRAL_CLOTHES[p["clothes"]])
    elif p["clothes"] != "robe" and work not in WORK_COLOUR:
        pick("colour", EVERYDAY)
    pick("build", BUILDS)
    pick("skin", (*SKINS, "light", "tan", "brown"))
    pick("glasses", ("none", "none", "none", "round", "square"))
    pick("lean", PARAMS["lean"])
    if p["pose"] in ("hold", "point"):
        pick("arm", PARAMS["arm"])
    if p["pose"] == "hold":
        p.setdefault("item", "form")
    return p


# What the seed decides besides the open settings, and what the job or the clothes decide. No request can set these.
DETAILS: dict[str, tuple] = {
    "face_shape": tuple(FACES), "nose": (0, 1, 2, 3), "moles": (0, 1, 2), "hair_colour": tuple(HAIR_COLOURS),
    "clothes_colour": tuple(dict.fromkeys((*COLOURS.values(), *WORK_COLOUR.values(), ROBE))),
    # trousers or a skirt only show on a person drawn to the shoes, and never under a robe
    "bottom_colour": (None, *dict.fromkeys((*BOTTOMS, *WORK_BOTTOM.values(),
                                            *(darker(COLOURS[c], .72) for c in NEUTRAL_CLOTHES["uniform"])))),
    "skirt": (None, True, False)}
# Every setting the seed can pick, with the values it can have. None means this person does not use it.
PICKS: dict[str, tuple] = {
    "gender": PARAMS["gender"], "age": ("adult", "young", "elder"), "build": PARAMS["build"], "skin": PARAMS["skin"],
    "hair": (None, *PARAMS["hair"]), "glasses": PARAMS["glasses"],
    "colour": (None, *EVERYDAY, *(c for group in NEUTRAL_CLOTHES.values() for c in group if c not in EVERYDAY)),
    "clothes": CLOTHES, "arm": (None, *PARAMS["arm"]), "lean": PARAMS["lean"], "apron": (None, *PARAMS["apron"]),
    **DETAILS}


def choose(p: dict, seed: int) -> dict:
    """Everything that decides who this is and what they do: every setting and every detail, None for one this person
    does not use. Drawing uses nothing else but the pen's wobble and the paper grain, so giving this its own answer
    back gives the same answer with any seed."""
    given = {k: v for k, v in p.items() if v is not None}
    p = settle({k: v for k, v in given.items() if k in PARAMS}, seed)
    shape, nose, mole, bottom, skirt, shade = np.random.default_rng(subseed(seed, "person details")).random(6)
    work, age, woman = p["work"], p["age"], p["gender"] == "woman"
    tones = ("grey", "white") if age == "elder" else ("black", "black", "brown")
    colour = given.get("clothes_colour") or (
        ROBE if p["clothes"] == "robe" else COLOURS[p["colour"]] if "colour" in p else WORK_COLOUR[work])
    plain = ("engineer", "police", "farmer", "fisher", "nurse")
    details = {"face_shape": tuple(FACES)[int(shape * len(FACES))], "nose": int(nose * 4),
               "moles": max(0, int(mole * 10) - 7), "hair_colour": tones[int(shade * len(tones))],
               "clothes_colour": colour, "bottom_colour": None, "skirt": None}
    if p["body"] == "full" and p["clothes"] != "robe":
        details["bottom_colour"] = darker(colour, .72) if p["clothes"] == "uniform" else \
            WORK_BOTTOM.get(work) or BOTTOMS[int(bottom * len(BOTTOMS))]
        details["skirt"] = bool(woman and p["hijab"] == "none" and skirt < .4 and work not in plain)
    return {k: None for k in PARAMS} | p | details | {k: v for k, v in given.items() if k in DETAILS}


def cast(p: dict, seed: int) -> Person:
    """Turn the settings into one drawable person."""
    p = choose(p, seed)
    work, age, colour, hat = p["work"], p["age"], p["clothes_colour"], WORK[p["work"]][2]
    face = Face(p["skin"], p["hair"] or "bun", p["hair_colour"], p["face_shape"], p["nose"], p["gender"] == "woman",
                age, p["glasses"], HIJAB.get(p["hijab"]), p["moles"], hat,
                (darker(colour, .9), "#333235", "#252427") if hat == "peaked" else None)
    scale, wide, tall = AGES[age]
    extras = (*(("apron",) if p["apron"] else WORK[work][1]), *((p["tag"],) if p["tag"] != "none" else ()))
    return Person(face, age, BUILDS[p["build"]] * wide, tall, scale, p["clothes"], extras, colour,
                  p["bottom_colour"] or "", bool(p["skirt"]), p["arm"] or "mid",
                  {"none": 0, "left": -1, "right": 1}[p["lean"]])


# ------------------------------------------------------------ hands (wrist at 0, 0, pointing up, thumb on the left)
def _open_palm() -> tuple[list, list]:
    fingers = [tube(q, 25, 21) for q in ([(-31, -84), (-38, -118), (-44, -152)], [(-10, -90), (-13, -130), (-15, -168)],
                                         [(11, -90), (14, -126), (18, -160)], [(31, -82), (40, -110), (48, -136)])]
    thumb = tube([(-26, -26), (-58, -54), (-76, -84)], 30, 23)
    return [box(-43, -104, 43, 8, 30), *fingers, thumb], [[(-30, -38), (-6, -58), (-2, -86)],
                                                          [(-26, -78), (8, -74), (34, -82)]]


def _pointing() -> tuple[list, list]:
    """Index finger straight, three fingers folded over the palm. The thumb is drawn after, across the fist."""
    folded = [oval(x, y, rx, ry, rot) for x, y, rx, ry,
              rot in ((6, -80, 16, 23, 0), (27, -74, 15, 21, -8), (44, -62, 13, 18, -14))]
    return ([oval(2, -44, 45, 50), tube([(-22, -62), (-25, -116), (-26, -164)], 28, 22), *folded],
            [[(-6, -62), (-10, -88)], [(16, -58), (17, -90)], [(34, -52), (37, -80)], [(-36, -146), (-30, -152)]])


def _chin_fist() -> tuple[list, list]:
    """A loose fist for the chin to rest on: the back of the hand, four knuckles on top and the thumb to the side."""
    knuckles = [oval(x, y, 15, 21) for x, y in ((-28, -80), (-9, -87), (11, -86), (29, -78))]
    return ([box(-41, -84, 43, 10, 26), *knuckles, tube([(-26, -22), (-50, -42), (-54, -70)], 26, 21)],
            [[(x, -66), (x + 1, -88)] for x in (-18, 1, 20)] + [[(-30, -34), (-40, -48)]])


def _hanging() -> tuple[list, list]:
    """A relaxed hand (drawn pointing up and then turned to hang down)."""
    fingers = [tube(q, 20, 16) for q in ([(-23, -50), (-30, -102)], [(-8, -54), (-11, -116)], [(8, -54), (9, -113)],
                                         [(23, -50), (29, -98)])]
    return ([box(-34, -72, 34, 8, 24), *fingers, tube([(-24, -14), (-48, -40), (-50, -70)], 23, 18)],
            [[(-16, -62), (-19, -84)], [(0, -64), (-1, -88)], [(16, -62), (18, -84)]])


def _gripping() -> tuple[list, list]:
    """A fist closed round a handle, drawn pointing up and then turned to hang down."""
    knuckles = [oval(x, -54, 11, 19) for x in (-25, -8, 9, 26)]
    return ([box(-35, -56, 36, 8, 22), *knuckles, tube([(-26, -10), (-44, -26), (-36, -44)], 22, 18)],
            [[(x, -38), (x, -62)] for x in (-17, 0, 17)])


# The acting arm by (pose, arm): elbow and wrist in body units, then the angle of the hand. The think pose sets its
# wrist from the chin.
ARMS = {("raise", "mid"): ((1.18, 330), (1.30, 74), -6),
        ("hold", "low"): ((1.06, 400), (1.52, 300), 0), ("hold", "mid"): ((1.20, 340), (1.46, 120), 0),
        ("hold", "high"): ((1.40, 220), (1.50, -40), 0),
        ("point", "low"): ((1.10, 276), (1.50, 400), -128), ("point", "mid"): ((1.22, 262), (1.66, 96), -62),
        ("point", "high"): ((1.26, 300), (1.34, 60), -8),
        # the elbow sits in front of the ribs: further out, the chin and shoulder line up and the forearm hides the rest
        ("think", "mid"): ((.74, 452), None, 22)}
LEAN = 32           # how far the shoulders move sideways, and 4 degrees of head tilt
BESIDE_HEAD = 56    # px between the head and an item held beside it. Any closer, and the paper rim fills the space
BESIDE_HAND = 40    # the same for an empty hand, which is smaller
WIDTHS = {"id": 360, "phone": 196, "form": 262, "envelope": 340, "cash": 320, "folder": 330}


class Figure:
    def __init__(self, person: Person, p: dict, seed: int):
        self.p, self.who = DEFAULTS | p, person
        self.pose, self.sd = self.p["pose"], -1 if self.p["side"] == "left" else 1
        self.full = self.p["body"] == "full"
        s, half = person.scale, person.half
        space = {"rest": 0, "think": 0, "raise": 1.42 * half + 130, "hold": 1.52 * half + 340,
                 "point": 1.62 * half + 290}[self.pose]
        self.push = 0.0                                             # how much further out the hand is held
        self.hand_k = 1.2 * (half / 280) ** .5
        if self.pose == "hold":
            space = max(space, self._make_room())
        elif self.pose == "raise" or self.pose == "point" and person.arm != "low":
            space += self._clear_hand()
        side = max(half + 62, 236 * s + 44) + LEAN
        self.case = self.full and self.p["work"] == "ofw"           # travels with a suitcase
        near, far = max(side, half * 1.5 + 40) if self.case else side, max(side, space)
        self.cx = round(near if self.sd > 0 else far)
        self.hy = round(264 * s + 24)                          # room above for the tallest hat and its paper rim
        self.ty = round(self.hy + 188 * s)                     # where the neck meets the clothes
        self.floor = round(self.ty + 985 * person.tall)
        self.c = Ink(round(near + far), self.floor + 48 if self.full else round(self.ty + 640 * person.tall), seed)
        self.skin, self.skin_dark = SKINS[person.face.skin]
        self.sleeve = person.clothes not in SHORT_SLEEVES or person.face.hijab is not None
        self.hem = 520 if self.full else 760
        self.hand = None
        self.head = Head(self.c, self.cx + person.lean * LEAN * 1.1, self.hy, s, person.face, -4 * person.lean)
        self.trunk: list[np.ndarray] = []
        self.rot, self.arm = 0.0, np.zeros((3, 2), np.float32)           # shoulder, elbow and wrist, in pixels
        if self.pose != "rest":
            elbow, wrist, turn = ARMS[self.pose, person.arm if self.pose in ("hold", "point") else "mid"]
            self.rot = turn * self.sd
            x, y = self.head.at([(-14 * self.sd, self.head.chin - 3)])[0]         # just under the chin, off the mouth
            under_chin = place([(0, 104 * self.hand_k)], x, y, 1, self.rot)
            self.arm = np.vstack([self.b([(self.sd * .78, 122), (self.sd * elbow[0], elbow[1])]),
                                  under_chin if wrist is None else self.b([(self.sd * wrist[0], wrist[1])])])
            self.arm[1:, 0] += np.array([.5, 1]) * self.sd * self.push

    def _make_room(self) -> float:
        """Keep what is held clear of the head. It can slide along the hand a little, and then the hand itself moves
        out. Says how far from the middle of the body the item can go, with its paper rim."""
        who = self.who
        self.width = WIDTHS[self.p.get("item", "form")] * max(who.half / 280, .82)
        x, y = ARMS["hold", who.arm][1]
        lean = self.sd * who.lean * LEAN                            # all of it measured towards the hand
        hand = x * who.half + lean * float(np.clip(1 - y / 520, 0, 1.1))
        if who.arm == "low":                                        # below the face, where only its edge comes near
            clear = (208 if who.face.hair in ("curly", "long") and not who.face.hijab else 178) + 8
            clear *= who.scale
        else:
            clear = reach(who.face, self.sd) * who.scale + BESIDE_HEAD
        self.slide = max(0.0, lean * 1.1 + clear + self.width * .5 - hand)
        if who.arm != "low":
            self.push = max(0.0, self.slide - self.width * .3)
        self.slide = min(self.slide - self.push, self.width * .3)
        return hand + self.push + self.slide + self.width * .5 + 44

    def _clear_hand(self) -> float:
        """Keep a raised or pointing hand clear of the head, and say how far out it has to move."""
        who = self.who
        (_, (x, y), turn) = ARMS[self.pose, who.arm if self.pose == "point" else "mid"]
        kind, thumb = (_open_palm, 0) if self.pose == "raise" else (_pointing, 15 * self.hand_k)
        shape = place(np.vstack(kind()[0]) * [self.sd, 1], 0, 0, self.hand_k, turn * self.sd)
        inner = thumb - float((self.sd * shape[:, 0]).min())        # from the wrist to the side nearest the head
        lean = self.sd * who.lean * LEAN
        hand = x * who.half + lean * float(np.clip(1 - y / 520, 0, 1.1))
        head = lean * 1.1 + reach(who.face, self.sd, True) * who.scale
        self.push = max(0.0, head + BESIDE_HAND + inner - hand)
        return self.push

    def b(self, pts) -> np.ndarray:
        """Body units: x in halves of the shoulder width, y in body pixels from the neck. A lean moves the shoulders
        and leaves the hips where they are."""
        P = np.asarray(pts, np.float32)
        x = self.cx + P[:, 0] * self.who.half + self.who.lean * LEAN * np.clip(1 - P[:, 1] / 520, 0, 1.1)
        return np.stack([x, self.ty + P[:, 1] * self.who.tall], 1).astype(np.float32)

    def line(self, pts, width: float = 6, taper=(6, 22), colour: str | None = None) -> None:
        self.c.line(self.b(pts), width, taper, colour=colour)

    def patch(self, pts, colour: str, shade=None, width: float = 6, smooth: bool = False) -> None:
        pts = self.b(pts)
        self.c.shape(spline(pts) if smooth else poly(pts), colour, shade, width)

    def limb(self, pts, w0: float, w1: float) -> np.ndarray:
        return self.thick(self.b(pts), w0, w1)

    def thick(self, pts, w0: float, w1: float) -> np.ndarray:
        """A limb through points that are already in pixels."""
        k = self.who.half / 280
        return tube(pts, w0 * k, w1 * k)

    def along(self, a: int, b: int, t: float) -> np.ndarray:
        """A point on the acting arm, from joint a to joint b (0 shoulder, 1 elbow, 2 wrist)."""
        return self.arm[a] + (self.arm[b] - self.arm[a]) * t

    def place_hand(self, wrist: np.ndarray, rot: float, kind, flip: int) -> tuple[list, list]:
        k = self.hand_k
        parts, lines = kind()

        def turn(q) -> np.ndarray:
            return place(np.asarray(q, np.float32) * [flip, 1], *wrist, k, rot)

        return [turn(q) for q in parts], [turn(q) for q in lines]

    # -------------------------------------------------------- the whole drawing, back to front
    def draw(self, mood: str) -> None:
        c = self.c
        c.who = HEAD
        self.head.back()
        c.who = BODY
        c.part("behind")
        if "backpack" in self.who.extras:
            self.patch([(-.62, 40), (.62, 40), (.66, 330), (-.66, 330)], "#8B4A2B", width=7)
        if self.case:
            self._suitcase()
        if self.who.clothes == "hoodie":
            self.patch([(-.50, 40), (-.42, -34), (0, -56), (.42, -34), (.50, 40)], darker(self.who.colour, .86),
                       width=8, smooth=True)
        if self.full:
            c.part("legs")
            self._legs()
        c.part("arms")
        self._arms_behind()
        c.part("neck")
        s = self.who.scale
        neck = np.vstack([self.head.at([(0, 96)]), self.b([(0, 34 / self.who.tall)])])
        c.shape(tube(neck, 98 * s, 104 * s), self.skin, (-4, 26), 7.5, self.skin_dark)
        c.part("clothes")
        self._clothes()
        under = self.pose == "think" and self.who.face.hijab is not None
        if under:
            c.part("near arm")
            self._think_upper()
        c.who = HEAD
        self.head.hijab_wrap()
        self.head.front(mood)
        self.head.locks()
        c.part("near forearm" if under else "near arm")
        if self.pose == "think":
            if not under:
                self._think_upper()
            self._think_lower()

    # -------------------------------------------------------- arms
    def _arms_behind(self) -> None:
        """Bare forearms and hands that the sleeves will cover."""
        for sd in (-1, 1):
            self.c.who = OTHER_ARM if sd != self.sd else ARM
            if sd == self.sd and self.pose != "rest":
                continue
            if self.full:
                hand = _gripping if self.case and sd == -self.sd else _hanging
                parts, lines = self.place_hand(self.b([(sd * .81, 486)])[0], 180 - sd * 4, hand, -sd)
                self._skin(parts + ([] if self.sleeve else [self.limb([(sd * .82, 240), (sd * .805, 500)], 88, 72)]),
                           lines, 6.6)
            elif not self.sleeve:
                self._skin([self.limb([(sd * .82, 240), (sd * .80, 760)], 88, 76)], [])
        self.c.who = ARM
        if self.pose in ("raise", "point"):
            w = self.arm[2]
            parts, lines = self.place_hand(w, self.rot, _open_palm if self.pose == "raise" else _pointing, self.sd)
            self._skin(parts + self._bare_arm(), lines)
            if self.pose == "point":
                self._thumb(w, self.rot, self.sd)
            x, tip = (0, -90) if self.pose == "raise" else (-26 * self.sd, -164)
            self._mark_hand(place([(x, tip)], *w, self.hand_k, self.rot)[0])
        if self.pose == "hold":
            self._hold()
        self.c.who = BODY

    def _bare_arm(self) -> list:
        return [self.thick(self.arm[:2], 98, 90), self.thick(self.arm[1:], 90, 74)]

    def _cuff(self, a, b, width: float) -> None:
        """A band across the end of a sleeve that runs from a to b (in pixels)."""
        half = width * self.who.half / 560
        along = (b - a) / float(np.hypot(*(b - a)))
        rot = float(np.degrees(np.arctan2(along[0], along[1])))
        self.c.shape(place(box(-half - 3, -13, half + 3, 13, 9), *(b + along * (half - 12)), 1, rot),
                     darker(self.who.colour, .9), width=6.5)

    def _skin(self, parts: list, lines: list, width: float = 7.5) -> None:
        self.c.merge(parts, self.skin, (-7, -6), width, self.skin_dark)
        self._creases(lines)

    def _creases(self, lines: list) -> None:
        for pts in lines:
            if self.head.glow:
                self.c.line(pts, 11, (3, 3), colour=self.head.glow)
            self.c.line(pts, 4.2, (4, 8))

    def _thumb(self, wrist, rot: float, flip: int) -> None:
        (pts,), _ = self.place_hand(wrist, rot, lambda: ([tube([(-38, -30), (-24, -54), (12, -58)], 27, 22)], []), flip)
        self.c.shape(pts, self.skin, (-5, -4), 6.5, self.skin_dark)

    def _mark_hand(self, at) -> None:
        self.hand = (round(float(at[0])), round(float(at[1])))

    def _hold(self) -> None:
        """Forearm, then the palm, the object, and the thumb over its edge: a grip that reads as a grip."""
        c, k = self.c, self.hand_k
        hx, hy = float(self.arm[2][0]), float(self.arm[2][1] - 40 * k)
        self._skin([*self._bare_arm(), oval(hx, hy, 54 * k, 60 * k)], [])
        item, width, gap = self.p.get("item", "form"), self.width, self.slide
        height = width * props.HELD[item][1]
        base = hy - 8 * k
        if item == "id":                          # the word SAMPLE must show: clear of the sleeve and of the thumb
            base = hy - 18 * k
            if self.who.arm == "low":
                sleeve = self.sd * float(self.along(0, 1, .55)[0]) + 64 * self.who.half / 280
                gap = max(gap, sleeve - (self.sd * hx - width * .5))
        middle = hx + self.sd * min(gap, width * .3)
        c.who = BODY
        props.HELD[item][0](c, middle - width * .5, base - height, width)
        c.who = ARM
        thumb = place([(-40, 36), (-38, -8), (-15, -50), (10, -56), (21, -36), (10, -4), (20, 38)], hx, hy, k)
        c.shape(spline(thumb), self.skin, (-5, -4), 6.5, self.skin_dark)
        c.line(place([(0, -48), (9, -42)], hx, hy, k), 3.5, (2, 4))
        self._mark_hand((middle, base - height / 2))

    def _think_upper(self) -> None:
        """The upper arm, hanging in front of the body. With _think_lower, the whole arm is drawn from the shoulder
        down: the forearm comes back up in a clear V, and the fist sits under the chin."""
        c, colour, k = self.c, self.who.colour, self.who.half / 280
        shoulder, elbow, _ = self.arm
        at_shoulder = (self.trunk, oval(*shoulder, 104 * k, 112 * k))
        c.who = ARM
        if self.sleeve:
            c.merge([self.thick([shoulder, elbow], 114, 98)], colour, (-9, -9), 8.5, join=at_shoulder)
        else:
            self._skin([self.thick([self.along(0, 1, .2), elbow], 90, 84)], [])
            c.merge([self.thick([shoulder, self.along(0, 1, .40)], 122, 114)], colour, (-9, -9), 8.5,
                    join=at_shoulder)
        c.who = BODY

    def _think_lower(self) -> None:
        c, colour, k = self.c, self.who.colour, self.who.half / 280
        shoulder, elbow, wrist = self.arm
        hand, lines = self.place_hand(wrist, self.rot, _chin_fist, self.sd)
        bend_at = oval(*elbow, 84 * k)
        if self.sleeve:
            c.who = HAND                                   # with a wrist that runs down inside the cuff
            self._skin([*hand, self.thick([self.along(1, 2, .7), wrist], 72, 72)], lines)
            c.who = ARM
            cuff = self.along(1, 2, .86)
            c.merge([self.thick([elbow, cuff], 98, 84)], colour, (-7, -7), 8.5,
                    join=([self.thick([shoulder, elbow], 114, 98)], bend_at))
            self._cuff(elbow, cuff, 84)
        else:
            c.who = ARM
            c.merge([self.thick([elbow, wrist], 84, 70), *hand], self.skin, (-7, -6), 7.5, self.skin_dark,
                    join=([self.thick([self.along(0, 1, .2), elbow], 90, 84)], bend_at))
            c.claim(hand, HAND)
            self._creases(lines)
        bend = (shoulder + wrist) / 2 - elbow                             # a short crease inside the elbow
        inside = elbow + bend / float(np.hypot(*bend)) * 50 * k
        crease = np.stack([inside, inside + bend / float(np.hypot(*bend)) * 34 * k])
        if self.sleeve:
            c.line(crease, 4.2, (4, 8))                    # on cloth, so without the lighter edge that skin has
        else:
            self._creases([crease])
        self._mark_hand(place([(0, -50)], *wrist, self.hand_k, self.rot)[0])
        c.who = BODY

    # -------------------------------------------------------- legs
    def _legs(self) -> None:
        c, who = self.c, self.who
        shoe = "#3A302C" if who.age != "child" else "#C8673F"
        for sd in (-1, 1):
            x, y = self.b([(sd * .34, 958)])[0]
            k = who.half / 280
            if who.skirt or who.clothes == "robe" or who.age == "child":
                self._skin([self.limb([(sd * .27, 560), (sd * .29, 940)], 84, 60)], [])
            c.shape(spline(place([(-40, 24), (-44, -4), (-22, -34), (16, -34), (46, -4), (64, 12), (62, 26)], 0, 0,
                                 k) * [sd, 1]
                           + [x - sd * 14 * k, y]), shoe, (0, -8), 7)
        if who.clothes == "robe":
            return
        if who.skirt:
            self.patch([(-.56, 430), (.56, 430), (.66, 740), (.02, 756), (-.66, 740)], who.bottom, (-14, -8), 8, True)
            for x in (-.34, 0, .34):
                self.line([(x * .8, 520), (x * 1.15, 720)], 5, (20, 8))
            return
        hem = 700 if who.age == "child" else 936
        c.merge([poly(self.b([(-.60, 440), (.60, 440), (.60, 524), (.05, 600), (-.05, 600), (-.60, 524)])),
                 *(poly(self.b([(sd * .03, 520), (sd * .60, 520), (sd * .56, 720), (sd * .50, hem), (sd * .12, hem),
                                (sd * .05, 720)]))
                   for sd in (-1, 1))], who.bottom, (-12, -6), 8)
        self.line([(0, 534), (0, 592)], 6, (20, 4))
        for sd in (-1, 1):
            self.line([(sd * .16, hem - 26), (sd * .46, hem - 24)], 4, (8, 10))

    # -------------------------------------------------------- clothes
    def _clothes(self) -> None:
        c, who = self.c, self.who
        c.who = BODY
        edges = []
        for sd in (1, -1):
            busy = sd == self.sd and self.pose != "rest"
            arm = [(.84, 130), (.70, 190)] if busy else [(.975, 160), (.88, 214)]
            edges.append([(sd * x, y) for x,
                          y in [(.33, 0), (.62, 22), (.86, 72), *arm, (.66, 256), (.58, 400), (.30, 420)]])
        low, wide = (930, .84) if who.clothes == "robe" and self.full else (self.hem, .67)
        skirt = [(-.655, 246), (.655, 246), (.67, 320), (.67, self.hem), (wide, low), (-wide, low), (-.67, self.hem),
                 (-.67, 320)]
        self.trunk = [spline(self.b([*edges[0], *edges[1][::-1], (0, 40)])), poly(self.b(skirt))]
        sleeves: dict[int, list] = {ARM: [], OTHER_ARM: []}
        for sd in (-1, 1):
            if sd != self.sd or self.pose == "rest":
                low = (480 if self.full else 800) if self.sleeve else 270
                sleeves[ARM if sd == self.sd else OTHER_ARM] = [self.limb(
                    [(sd * .775, 136), (sd * .84, 280), (sd * .815, low)] if self.sleeve else
                    [(sd * .775, 136), (sd * .84, low)], 122, 94 if self.sleeve else 112)]
            elif self.pose == "think":
                continue                                                     # drawn later, in front of the body
            elif self.sleeve:
                sleeves[ARM] = [self.thick(self.arm[:2], 122, 106),
                                self.thick([self.arm[1], self.along(1, 2, .72)], 106, 90)]
            else:
                sleeves[ARM] = [self.thick([self.arm[0], self.along(0, 1, .6)], 122, 112)]
        c.merge([*self.trunk, *sleeves[ARM], *sleeves[OTHER_ARM]], who.colour, (-14, -9), 8.5)
        for part, shapes in sleeves.items():
            c.claim(shapes, part)
        for sd in (-1, 1):
            c.who = ARM if sd == self.sd else OTHER_ARM
            if sd != self.sd or self.pose == "rest":
                low = 500 if self.full and self.sleeve else 330 if self.full else 620
                self.line([(sd * .665, 186), (sd * .68, 280), (sd * .675, low)], 6.5, (8, 10))
            if self.sleeve and self.full and (sd != self.sd or self.pose == "rest"):
                self._cuff(*self.b([(sd * .82, 280), (sd * .815, 480)]), 94)
            elif self.sleeve and sd == self.sd and self.pose in ("raise", "hold", "point"):
                self._cuff(self.arm[1], self.along(1, 2, .72), 90)
        c.who = BODY
        getattr(self, "_" + who.clothes, lambda: None)()
        for extra in who.extras:
            getattr(self, "_" + extra)()

    def _collar(self, colour: str = WHITE) -> None:
        for sd in (-1, 1):
            self.patch([(sd * .34, -4), (sd * .14, 122), (0, 52), (sd * .16, -8)], colour)

    def _buttons(self, top: int = 132, colour: str = WHITE) -> None:
        self.line([(0, 66), (.008, 300), (0, self.hem - 4)], 4.6, (4, 4))
        for y in range(top, self.hem - 30, 104):
            x, yy = self.b([(.055, y)])[0]
            self.c.shape(oval(x, yy, 7.5), colour, width=3.4)

    def _crew(self, depth: float = 66, colour: str | None = None) -> None:
        """A round neckline: a band with skin showing inside it."""
        inner = arc(0, -8, .27, depth - 22, 0, 180)
        self.c.fill(self.b(arc(0, -8, .32, depth - 10, 0, 180)), self.skin, 0)
        self.c.shape(poly(self.b([*arc(0, -8, .36, depth, 0, 180), *inner[::-1]])),
                     colour or darker(self.who.colour, .86), width=5.5)

    def _tee(self) -> None:
        self._crew()

    def _polo(self) -> None:
        self._collar(darker(self.who.colour, .88))
        self.line([(-.05, 60), (-.05, 190), (.06, 192), (.06, 60)], 4.6, (4, 4))
        for y in (104, 150):
            self.c.shape(oval(*self.b([(.005, y)])[0], 6), WHITE, width=3)

    def _shirt(self) -> None:
        self._collar()
        self._buttons()

    def _blouse(self) -> None:
        self._collar("#FFF8E8")
        self._buttons()

    def _hoodie(self) -> None:
        self.line([(-.36, 6), (-.22, 70), (0, 96), (.22, 70), (.36, 6)], 7, (4, 4))
        for sd in (-1, 1):
            self.line([(sd * .11, 88), (sd * .12, 130), (sd * .10, 190)], 8, (2, 2), WHITE)
            self.line([(sd * .13, 92), (sd * .14, 130), (sd * .125, 194)], 3, (2, 3))
        self.patch([(-.36, 340), (.36, 340), (.46, 470), (-.46, 470)], darker(self.who.colour, .93), width=6)

    def _cardigan(self) -> None:
        self.patch([(-.34, -2), (.34, -2), (.22, 240), (.17, self.hem), (-.17, self.hem), (-.22, 240)], "#FFF8E8",
                   width=6)
        self._crew(58, "#FFF8E8")
        for y in range(300, self.hem - 30, 80):
            self.c.shape(oval(*self.b([(.22, y)])[0], 7.5), GOLD, width=3.4)

    def _jacket(self) -> None:
        self.patch([(-.34, 0), (.34, 0), (0, 210)], "#FFF8E8")
        self._crew(58, "#FFF8E8")
        for sd in (-1, 1):
            self.patch([(sd * .36, -6), (sd * .30, 130), (sd * .12, 196), (0, 208), (sd * .18, 20)],
                       darker(self.who.colour, .86))
            self.line([(sd * .30, 372), (sd * .44, 440)], 5, (6, 8))
        self.line([(0, 212), (0, 360), (0, self.hem - 4)], 6, (4, 4))

    def _sweater(self) -> None:
        self._crew(62)
        for y in (250, 290) if "lifevest" not in self.who.extras else ():
            self.c.dab(poly(self.b([(-.655, y), (.655, y), (.655, y + 16), (-.655, y + 16)])), "#F3E5BC")

    def _scrubs(self) -> None:
        self.c.fill(poly(self.b([(-.31, 4), (.31, 4), (0, 164)])), self.skin, 0)
        for sd in (-1, 1):
            self.patch([(sd * .37, -4), (sd * .29, -8), (0, 146), (0, 188)], WHITE, width=5)
        self.patch([(.22, 270), (.50, 270), (.50, 370), (.36, 388), (.22, 370)], darker(self.who.colour, .92),
                   width=5.5)

    def _robe(self) -> None:
        self.patch([(-.30, -4), (.30, -4), (.12, 92), (0, 40), (-.12, 92)], WHITE)
        for sd in (-1, 1):
            self.patch([(sd * .02, 60), (sd * .13, 66), (sd * .16, 196), (sd * .03, 190)], WHITE, width=5)
            self.line([(sd * .30, 120), (sd * .33, 300), (sd * .40, self.hem)], 5, (10, 20), "#4B4557")
        self.line([(0, 200), (.005, 400), (0, self.hem + 200)], 5, (6, 10), "#4B4557")

    def _barong(self) -> None:
        self._collar("#FBF4E2")
        self._buttons(160)
        for sd in (-1, 1):
            self.line([(sd * .20, 150), (sd * .20, 300), (sd * .20, self.hem - 50)], 3.4, (8, 8), "#C2A875")
            for y in range(170, self.hem - 50, 50):
                x, yy = self.b([(sd * .20, y)])[0]
                k = self.who.half / 280
                self.c.dab(spline(place([(0, -20), (12, 0), (0, 20), (-12, 0)], x, yy, k)), "#C2A875")
                self.c.dab(oval(x, yy, 4 * k), "#F8EED6")

    def _uniform(self) -> None:
        self._collar(darker(self.who.colour, .85))
        self._buttons(132, "#D8D2BE")
        for sd in (-1, 1):
            self.line([(sd * .25, 112), (sd * .46, 108), (sd * .66, 98)], 4.2, (6, 10))      # a plain seam, no straps
            self.patch([(sd * .20, 200), (sd * .48, 200), (sd * .48, 296), (sd * .34, 310), (sd * .20, 296)],
                       darker(self.who.colour, .92), width=5)
            self.line([(sd * .20, 228), (sd * .34, 240), (sd * .48, 228)], 4.2, (3, 3))

    # -------------------------------------------------------- things worn for a job
    def _tie(self) -> None:
        self.patch([(-.07, 56), (.07, 56), (.05, 100), (.12, 350), (0, 400), (-.12, 350), (-.05, 100)], NAVY, (-7, 0))

    def _necktie(self) -> None:
        self.patch([(-.06, 56), (.06, 56), (.045, 90), (.09, 230), (0, 262), (-.09, 230), (-.045, 90)], "#5B5A5E",
                   (-5, 0), 5.5)

    def _name_tag(self) -> None:
        self.patch([(.30, 246), (.60, 246), (.60, 312), (.30, 312)], "#FFF8E8", width=5)
        self.line([(.36, 270), (.54, 270)], 5, (2, 3), "#A99F8C")
        self.line([(.36, 290), (.48, 290)], 5, (2, 3), "#A99F8C")

    def _lanyard(self) -> None:
        for sd in (-1, 1):
            self.c.shape(self.limb([(sd * .28, 20), (sd * .16, 170), (sd * .015, 288)], 12, 12), TEAL, width=3.6)
        self.patch([(-.15, 284), (.15, 284), (.15, 400), (-.15, 400)], "#FFF8E8", width=5.5)
        self.line([(-.08, 324), (.08, 324)], 6, (2, 3), "#A99F8C")
        self.line([(-.08, 352), (.04, 352)], 6, (2, 3), "#A99F8C")

    def _apron(self) -> None:
        end = self.hem + 40
        for sd in (-1, 1):
            self.c.shape(self.limb([(sd * .30, 10), (sd * .27, 170)], 20, 20), "#F3E5BC", width=5)
        self.patch([(-.31, 160), (.31, 160), (.52, 320), (.53, end), (-.53, end), (-.52, 320)], "#F3E5BC", (-12, -8),
                   7.5)
        self.patch([(-.27, 360), (.27, 360), (.25, 470), (-.25, 470)], "#E6D29B", width=5.5)

    def _towel(self) -> None:
        for sd in (-1, 1):
            end = 300 if sd > 0 else 260
            self.patch([(sd * .44, 2), (sd * .22, -8), (sd * .17, end), (sd * .42, end + 6)], WHITE, (-6, 0), 6)
            for y in (end - 46, end - 28):
                self.line([(sd * .19, y), (sd * .41, y + 4)], 5, (2, 2), "#6FA7A2")

    def _lifevest(self) -> None:
        for sd in (-1, 1):
            self.patch([(sd * .40, 18), (sd * .60, 50), (sd * .60, 420), (sd * .04, 430), (sd * .04, 190),
                        (sd * .22, 60)],
                       "#E7844F", (-8, -8), 7.5)
        for y in (250, 350):
            self.patch([(-.60, y), (.60, y), (.60, y + 24), (-.60, y + 24)], "#2E3A48", width=4.6)
            self.patch([(-.08, y - 8), (.08, y - 8), (.08, y + 32), (-.08, y + 32)], "#D8D2BE", width=4.6)

    def _stethoscope(self) -> None:
        for pts in ([(-.26, 10), (-.25, 120), (-.15, 220), (-.02, 262)],
                    [(.26, 10), (.27, 120), (.15, 220), (-.02, 262)],
                    [(-.02, 262), (-.02, 310), (-.10, 344)]):
            self.c.shape(self.limb(pts, 11, 11), "#3B4250", width=3)
        self.c.shape(oval(*self.b([(-.11, 356)])[0], 23), "#C9CED6", (-4, -4), 5.5)
        self.c.shape(oval(*self.b([(-.11, 356)])[0], 11), "#8F98A3", width=3.5)

    def _backpack(self) -> None:
        for sd in (-1, 1):
            self.c.shape(self.limb([(sd * .54, 30), (sd * .50, 190), (sd * .645, 350)], 34, 30), "#8B4A2B", (-5, 0), 6)

    def _hivis(self) -> None:
        for sd in (-1, 1):
            self.patch([(sd * .40, 18), (sd * .60, 46), (sd * .58, 500), (sd * .03, 504), (sd * .03, 250),
                        (sd * .22, 60)],
                       "#E98A3C", (-8, -8), 7)
            self.patch([(sd * .42, 28), (sd * .53, 42), (sd * .52, 330), (sd * .41, 330)], "#F6EDC0", width=4.4)
            self.patch([(sd * .05, 330), (sd * .578, 330), (sd * .578, 376), (sd * .05, 376)], "#F6EDC0", width=4.4)

    def _pillow(self) -> None:
        """A travel neck pillow: a fat U round the neck, open at the front."""
        self.c.merge([self.limb([(sd * .28, -34), (sd * .41, 4), (sd * .38, 66), (sd * .16, 108)], 70,
                                78) for sd in (-1, 1)],
                     "#8E6A92", (-7, -7), 7.5)
        for sd in (-1, 1):
            self.line([(sd * .42, -8), (sd * .41, 50), (sd * .26, 96)], 4, (10, 16))

    def _suitcase(self) -> None:
        """A wheeled case. The hand that is not busy closes round its handle."""
        x = -self.sd
        for dx in (.64, 1.0):
            self.c.shape(self.limb([(x * dx, 552), (x * (dx + .08), 660)], 15, 15), "#9AA5B1", width=5)
        self.c.shape(self.limb([(x * .62, 546), (x * 1.02, 546)], 30, 30), "#3B4250", width=6)
        for dx in (.76, 1.24):
            self.c.shape(oval(*self.b([(x * dx, 962)])[0], 17), "#3B4250", width=5.5)
        ends = sorted((x * .64, x * 1.36))
        (x0, y0), (x1, y1) = self.b([(ends[0], 640), (ends[1], 952)])
        self.c.shape(box(x0, y0, x1, y1, 26), "#C8673F", (-12, -10), 8)
        for q in (.25, .5, .75):
            xx = x0 + (x1 - x0) * q
            self.c.line([(xx, y0 + 26), (xx, (y0 + y1) / 2), (xx, y1 - 26)], 5, (10, 10))


def draw(p: dict, seed: int) -> tuple[Ink, dict]:
    """One person in one mood, and what the layout needs to know about the picture."""
    fig = figure(p, seed)
    fig.draw(fig.p["mood"])
    main = fig.head.box
    (hx, hy), (mx, my) = (tuple(map(round, q)) for q in fig.head.at([(0, 0), (0, 106)]).tolist())
    anchors = {"head": (hx, hy), "mouth": (mx, my), "top": (hx, main[1]),
               "base": (fig.cx, fig.floor if fig.full else fig.c.h - 1)}
    if fig.hand:
        anchors["hand"] = fig.hand
    return fig.c, {"faces": (main, *_more_boxes(fig.c.owner, main)), "anchors": anchors}


def figure(p: dict, seed: int) -> Figure:
    p = choose(p, seed)
    return Figure(cast(p, seed), {k: v for k, v in p.items() if v is not None}, seed)


def _more_boxes(owner: np.ndarray, main: tuple[int, int, int, int]) -> list[tuple[int, int, int, int]]:
    """Boxes for what hangs below the main one and must stay clear too: long hair, the rest of a scarf, and the fist
    under the chin."""
    out = []
    for part in (HEAD, HAND):
        left = owner == part
        if part == HEAD:
            left[:main[3]] = False
        for sl in ndimage.find_objects(ndimage.label(left)[0]):
            if sl and (sl[0].stop - sl[0].start) * (sl[1].stop - sl[1].start) > 400:
                out.append((max(0, sl[1].start - 8), max(0, sl[0].start - (0 if part == HEAD else 8)),
                            min(owner.shape[1], sl[1].stop + 8), min(owner.shape[0], sl[0].stop + 8)))
    return out
