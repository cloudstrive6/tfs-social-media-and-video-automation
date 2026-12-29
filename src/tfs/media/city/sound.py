"""Night City Diorama: the sound each moving thing makes, at the moment it moves on screen.

Owner, 2026-12-27: the whoosh on every change of place "just distracts". So a cut is silent. A sound is heard only when
something in the picture makes it: a gate that shuts, a sign that is turned round, a stamp that lands, rain on a window.
Every sound is made here in code, so there is nothing to license.
"""
from __future__ import annotations

import re

import numpy as np

from .. import sfx_v2 as fx

SR = fx.SR
GAP = 0.3                                                     # seconds between two sounds, at least (rain does not count)
SLOW = {"go_in", "look_down", "slump", "sleep", "rest", "worry", "ask", "relief", "turn", "stop_below", "pass_line", "leave", "cheer", "turn_back", "decide"}
COUNTS = {"calendar", "coins", "clock", "bars", "board"}


def lasts(kind: str, action: str, act_t: float, t1: float) -> float:
    """How long a movement takes: the same numbers as `long` in engine/runtime/city/city.js."""
    if kind in COUNTS:
        return min(1.6, max(0.6, t1 - act_t - 0.35))
    if action == "walk":
        return 1.1
    return min(2.0, max(0.7, (t1 - act_t) * 0.7)) if action in SLOW else 0.55


# ---------------------------------------------------------------- the sounds
def _t(sec: float) -> np.ndarray:
    return np.arange(fx.n(sec)) / SR


def _ring(sec: float, tones, fall: float) -> np.ndarray:
    t = _t(sec)
    return sum(a * np.sin(2 * np.pi * f * t) * np.exp(-t / (fall * (600 / f) ** 0.4)) for f, a in tones)


def _join(sec: float, *parts) -> np.ndarray:
    out = np.zeros(fx.n(sec), np.float32)
    for at, x in parts:
        a = fx.n(at)
        out[a:a + len(x)] += x[: max(0, len(out) - a)]
    return out


def gate():
    """Two iron leaves meeting: a knock and a short, low ring."""
    knock = fx.low(fx.noise(0.6), 900) * np.exp(-_t(0.6) / 0.03)
    return fx.norm(knock + _ring(0.6, [(210, .7), (437, .5), (913, .22), (1490, .1)], 0.16), -23)


def lock():
    """The shackle going in: click, clack."""
    def click(f, k):
        return fx.band(fx.noise(0.07), f * 0.7, f * 1.6) * np.exp(-_t(0.07) / 0.008) * k + _ring(0.07, [(f, .3)], 0.02) * k
    return fx.norm(_join(0.22, (0, click(2100, .6)), (0.09, click(1150, 1.0))), -23)


def sign():
    """A hanging board knocking home on its post."""
    def wood(k):
        return (fx.band(fx.noise(0.2), 250, 1100) * np.exp(-_t(0.2) / 0.018) + _ring(0.2, [(310, .8), (560, .4)], 0.04)) * k
    return fx.norm(_join(0.42, (0, wood(1.0)), (0.13, wood(0.35))), -23)


def fill(dur: float):
    """Something rising in a tube: soft, quick drops, each a little higher than the last."""
    k = max(4, round(dur * 7))
    drops = [(i / k * dur, _ring(0.09, [(430 + 420 * i / k, 1)], 0.02) * (0.6 + 0.4 * i / k)) for i in range(k)]
    return fx.norm(_join(dur + 0.12, *drops), -30)


def alert():
    """Two short notes: the line is passed."""
    return fx.norm(_join(0.5, (0, _ring(0.2, [(784, 1), (1568, .2)], 0.09)), (0.15, _ring(0.34, [(1047, 1), (2094, .2)], 0.12))), -26)


def buzz():
    """A phone humming on a table, twice."""
    t = _t(0.2)
    one = np.sin(2 * np.pi * 172 * t) * (0.7 + 0.3 * np.sign(np.sin(2 * np.pi * 43 * t))) * np.sin(np.pi * t / 0.2) ** 0.5
    return fx.norm(fx.low(_join(0.5, (0, one), (0.28, one)), 1100), -28)


def steps(dur: float):
    """Soft shoes on a wet street."""
    one = fx.low(fx.noise(0.09), 700) * np.exp(-_t(0.09) / 0.018)
    return fx.norm(_join(dur + 0.1, *[(i * 0.24, one * (1 if i % 2 else 0.8)) for i in range(int(dur / 0.24) + 1)]), -29)


def cloth():
    """A blanket being smoothed: two short, dull brushes, too low and too soft to be heard as a sweep."""
    one = fx.band(fx.noise(0.16), 250, 1100) * np.hanning(fx.n(0.16))
    return fx.norm(_join(0.5, (0, one), (0.26, one * 0.7)), -33)


def coins_down():
    return fx.norm(_join(0.7, *[(i * 0.09, _ring(0.18, [(2400 + 170 * (i * 5 % 4), 1), (3900, .4)], 0.05)) for i in range(6)]), -29)


def gavel():
    return fx.norm(fx.band(fx.noise(0.3), 180, 900) * np.exp(-_t(0.3) / 0.02) + _ring(0.3, [(165, 1), (330, .4)], 0.08), -22)


def rain(dur: float, near: bool):
    """Single drops, not a wash of noise, so that it can begin and end without a sweep. Duller through a window."""
    out, many = np.zeros(fx.n(dur), np.float32), int(dur * (95 if near else 60))
    for at in fx._rng.uniform(0, max(0.01, dur - 0.05), many):
        f, k = fx._rng.uniform(900, 3600) * (1 if near else 0.6), fx._rng.uniform(0.15, 1) ** 2
        t, a = _t(0.03), fx.n(at)
        out[a:a + len(t)] += (np.sin(2 * np.pi * f * t) * np.exp(-t / 0.004) * k)[: max(0, len(out) - a)]
    t = _t(dur)[: len(out)]
    return fx.norm(out * np.minimum(1, t / 0.4) * np.clip((dur - t) / 0.4, 0, 1), -33)


MAKE = {"gate": lambda d: gate(), "lock": lambda d: lock(), "sign": lambda d: sign(), "fill": fill, "alert": lambda d: alert(), "buzz": lambda d: buzz(),
        "steps": steps, "cloth": lambda d: cloth(), "coins": lambda d: coins_down(), "gavel": lambda d: gavel(), "stamp": lambda d: fx.stamp_hit(),
        "tick": lambda d: fx.ui_tick(), "cross": lambda d: fx.sub_thump() + np.pad(fx.stamp_hit(), (0, fx.n(0.4) - fx.n(0.3))) * 0.6, "row": lambda d: fx.pop() * 0.6,
        "land": lambda d: fx.card_slap(), "ticks": lambda d: fx.bar_fill(d, 6), "rain": lambda d: rain(d, True), "rain_window": lambda d: rain(d, False)}


# How far each sits under the narrator while he speaks, in dB, its loudest 50 ms against his voice: heard, never in the way. Made by
# peaks alone, a short click came out 32 dB under and a phone 25 (measured 2026-12-28).
UNDER = {"gate": 18, "lock": 18, "sign": 18, "stamp": 18, "cross": 18, "gavel": 18, "land": 21, "alert": 20, "buzz": 22, "coins": 21, "row": 21, "tick": 21, "fill": 24,
         "ticks": 25, "steps": 25, "cloth": 26, "rain": 30, "rain_window": 30}
VOICE = -20.0                                                 # the voice level the sounds are made for, dBFS; `to_voice` moves them to the real one


def to_voice(voice: np.ndarray) -> float:
    """How much louder or softer this narrator is than VOICE, as a gain: the level of the half seconds in which he speaks."""
    w = fx.n(0.5)
    m = len(voice) // w
    if not m:
        return 1.0
    parts = np.sqrt((voice[: m * w].astype(np.float64).reshape(m, w) ** 2).mean(1))
    spoken = parts[parts > parts.max() * 0.25]
    return float(np.clip(np.median(spoken) / fx.db(VOICE), 0.1, 10)) if len(spoken) and parts.max() > 1e-6 else 1.0


def make(sound: str, dur: float = 0.0) -> np.ndarray:
    """One sound at its own level. The mixer turns every sound down by SFX_BUS * (1 - SFX_DUCK) under speech."""
    x = np.asarray(MAKE[sound](dur), dtype=np.float32)
    w = min(len(x), fx.n(0.05))
    loud = np.sqrt(np.max(np.convolve(x.astype(np.float64) ** 2, np.ones(w) / w, "valid")))
    want = fx.db(VOICE - UNDER[sound]) / (fx.SFX_BUS * (1 - fx.SFX_DUCK))
    return (x * min(want / (loud + 1e-9), 0.35 / (np.abs(x).max() + 1e-9))).astype(np.float32)


# ---------------------------------------------------------------- when they are heard
def cues(plan: dict) -> list[dict]:
    """For sfx_v2.mix: one entry for each thing that is seen to happen. A change of place alone is never one."""
    out: list[dict] = []

    def add(sound: str, at: float, s: dict, why: str, dur: float = 0.0) -> None:
        if at < s["t1"] - 0.05:
            out.append({"k": "city", "sound": sound, "t0": round(max(0.0, at), 3), "t1": s["t1"], "dur": round(dur, 3), "why": why})

    wet = any(o["kind"] == "storm" for s in plan["shots"] for o in s["objects"])
    for s in plan["shots"]:
        long = s["t1"] - s["t0"]
        if s["place"] == "bedroom":
            add("rain_window", s["t0"], s, "rain on the bedroom window", long)
        for o in s["objects"]:
            kind, action, at = o["kind"], o["action"], o["act_t"]
            d = lasts(kind, action, at, s["t1"])
            if kind == "storm":
                add("rain", s["t0"], s, "the storm rains on the houses", long)
            elif kind == "family" and wet and s["place"] not in ("home", "bedroom") or kind == "gauge" and re.search(r"\b(YELLOW|ORANGE|RED)\b|\bRAIN", o["text"]):
                add("rain", s["t0"], s, f"rain falls behind the {kind}", long)      # drawn by `shower` in props.js
            if o["in_t"] > s["t0"] + 0.05:
                add("land", o["in_t"] + 0.3, s, f"{kind} lands")
            if action in ("stamp", "tick", "cross"):
                add(action, at, s, f"{action} on the {kind}")
            elif action in ("open", "close") and kind in ("gate", "padlock"):
                add("lock" if kind == "padlock" else "gate", at + (0.05 if action == "open" else d * 0.85), s, f"the {kind} is seen to {action}")
            elif action == "turn":
                add("sign", at + d * 0.85, s, "the sign is turned round")
            elif action in ("stop_below", "pass_line"):
                add("fill", at, s, "the gauge rises", d)
                if action == "pass_line":
                    add("alert", at + d * 0.68, s, "the gauge passes its line")
            elif action in ("walk", "leave", "turn_back"):
                add("steps", at, s, f"{kind} walks", d)
            elif action == "rest":
                add("cloth", at + d * 0.4, s, "the blanket is smoothed")
            elif kind == "board":
                for i, t in enumerate(o.get("rows_t") or []):
                    if t > s["t0"] + 0.05:
                        add("row", t, s, f"row {i + 1} lights")
            elif kind == "phone":
                add("buzz", s["t0"] + 0.1, s, "the phone hums")
            elif kind == "gavel":
                add("gavel", at + d * 0.4, s, "the gavel comes down")
            elif kind == "coins":
                add("coins", at, s, "the coins fall into place")
            elif action == "count" or kind in ("bars", "clock", "ballot"):
                add("ticks", at, s, f"{kind} moves", d)
        if "card" in s:
            add("land", s["card"]["t"], s, "the number lands")
    kept: list[dict] = []
    for c in sorted(out, key=lambda c: c["t0"]):
        last = next((k for k in reversed(kept) if not k["sound"].startswith("rain")), None)
        if c["sound"].startswith("rain") or last is None or c["t0"] - last["t0"] >= GAP or c["sound"] == "alert":
            kept.append(c)
    return kept
