"""`tfs sample` with the topic "voice-probe": the same five narration lines voiced twice, once as one merged
unit and once line by line, so the owner can hear the two side by side before merged units are switched on.

Nothing is planned, written, rendered or posted. Both passes go through the day's request ledger as a sample of a
long-form, so the Short's share of the day is never touched. The lines are from a Short that was fact-checked and
published; the probe adds no new claim.

Every whole take of a merged unit is kept as it was heard (`takes/`), cut or refused, with what the listener wrote
down for it: a refused take is the one the owner most needs to hear, and the pipeline itself throws it away.
"""
from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

TOPIC = "voice-probe"
LINES = [
    "Akala ng marami, 16 na senador pa rin ang kailangan para ma-convict ang isang bise presidente.",
    "Yon ang ruling noong July 6, pero binaligtad ito ng impeachment court noong September 23.",
    "Ayon sa Article 11, Section 3(6) ng 1987 Constitution, kailangan ng two-thirds ng lahat ng miyembro ng Senado.",
    "Pero ang Senado ang nagdedesisyon kung sino ang bibilangin, at hinayaan yon ng Korte Suprema.",
    "Kaya yung senador na kayang bumoto pero hindi dumalo ay bilang pa rin, at parang botong acquit yon.",
]


def run(out: Path) -> Path:
    from .config import channel
    from .media import tts, voice_units
    from .models import Scene

    out.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(out / "probe.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger("tfs.media").addHandler(handler)
    scenes = [Scene(id=i + 1, chapter="Probe", speaker="NARRATOR", text=t, visual="") for i, t in enumerate(LINES)]
    gem = ((channel().get("tts") or {}).get("gemini") or {})
    report = {"provider": (channel().get("tts") or {}).get("provider"), "model": gem.get("model"),
              "voice": gem.get("voice"), "lines": LINES}
    real, score = voice_units._raw, voice_units.vx.score_take
    kept: list[dict] = []

    def keep(text, data, tmp, tag):
        pick = score(text, data, tmp, tag)
        if str(tag).startswith("unit_"):                   # a whole take of a merged unit, before any cut
            (out / "takes").mkdir(exist_ok=True)
            shutil.copy2(pick["path"], out / "takes" / f"{tag}.wav")
            kept.append({"file": f"takes/{tag}.wav", "sent": text, "heard": pick["heard"],
                         "match": round(pick["match"], 3), "duration": round(pick["dur"], 3),
                         "words": [[w, round(s, 3), round(e, 3)] for w, s, e in pick["words"]]})
        return pick

    voice_units.vx.score_take = keep
    try:
        for name, merged in (("merged", True), ("single", False)):
            voice_units._raw = lambda merged=merged: {**real(), "long_form": merged}
            try:
                clips = tts.synthesize(scenes, out / name, item=f"{TOPIC}-{name}", kind="long_form", sample=True)
                report[name] = [{"file": f"{name}/{c.path.name}", "duration": round(c.duration, 3),
                                 "words": [[w, round(s, 3), round(e, 3)] for w, s, e in c.words]} for c in clips]
            except Exception as exc:                       # the other pass is still worth hearing
                logging.getLogger(__name__).exception("voice probe: the %s pass failed", name)
                report[name] = {"error": f"{type(exc).__name__}: {str(exc)[:300]}"}
    finally:
        voice_units._raw, voice_units.vx.score_take = real, score
        logging.getLogger("tfs.media").removeHandler(handler)
        handler.close()
    report["takes"] = kept
    (out / "probe.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    return out
