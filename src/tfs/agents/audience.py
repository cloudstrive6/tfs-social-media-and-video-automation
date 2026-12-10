"""Audience check: what do viewers take away from a script, above all the ones who leave early?

Why it exists (2026-12-01): a Short whose every claim had passed the fact check still left simulated viewers believing
banks are "bawal na" (not allowed) to ask for anything more. The fact check tests what a script says; this tests what
people would believe and do after hearing it. It runs before narration, so a failure costs no voice or render time.

- Each group of viewers hears only the words spoken before it stops watching (EARLY_S seconds, just before the last
  scene, the end). A group that left early never sees the limits that came later.
- A second agent compares each viewer's own words with the script and the dossier.
- A wrong belief counts against the script when the judge quotes the words behind it. A quote that viewer never
  heard is logged and still counts. Mistakes viewers bring with them have their own, looser limits.
- PANELS separate panels are simulated and every one must pass: one lucky panel never clears a script.
- Harm the script caused always fails. A few half-listening viewers get something wrong in any script, so smaller
  misunderstandings become `notes` (fix them if you can) until they pass the limits.
- The pass rule is plain code. Missing, extra or repeated viewers never pass. The judge gets one more try on the
  same viewer answers, which cannot clear a harm the first try found; after that, AudienceIncomplete.
"""
from __future__ import annotations

import json
import logging
import math
import re

from pydantic import BaseModel

from .. import llm
from ..media.tts import clean
from ..models import Script

log = logging.getLogger(__name__)

SPOKEN_WPM = 155            # measured pace of the narrator in a finished Short (writers.WORDS_PER_SECOND is a budget)
EARLY_S = 22
PER_GROUP = 4
PANELS = 2
GROUPS = ("early", "before_close", "end")
NOTE_MISLED = 2             # of one panel's 12 viewers, misled by the script's own words: above this, a note
MAX_MISLED = 4              # above this, a fail
MAX_MISLED_ANY = 5          # whatever the cause
MAX_HARMFUL_ANY = 1         # whatever the cause; harm caused by the script's words is never allowed
MIN_END_MAIN = 3            # of PER_GROUP viewers who heard everything
MIN_END_LIMITS = 3          # below this, a note: 4 viewers are too few to fail a script on every condition


class AudienceIncomplete(RuntimeError):
    """The check did not get one answer and one judgement for every viewer, so it proves nothing."""


class ViewerTake(BaseModel):
    viewer: int                   # 1..PER_GROUP
    who: str                      # age, situation, how closely they listen
    believes: str                 # in their own words
    would_do: str                 # next time they meet this situation
    would_send: str               # the exact message to a friend, "" for none


class ViewerPanel(BaseModel):
    takes: list[ViewerTake]


class TakeJudgement(BaseModel):
    viewer: str                   # for example "early-2"
    understood_main: bool
    understood_limits: bool       # true when the script has no limits or conditions to understand
    misled: bool                  # believes something false, too broad or too certain
    harmful: bool                 # would do something, or tell others to, that could really hurt a person
    wrong_belief: str             # their words, "" for none
    script_quote: str             # the exact words they heard that led to it, "" when they brought it themselves
    cause: str                    # one line: how those words, or their order, led to it


class AudienceJudgement(BaseModel):
    judgements: list[TakeJudgement]
    fix: str                      # the smallest change (cut, reorder, simplify) that removes the main cause, "" for none


class PanelReport(BaseModel):
    problems: list[str]
    notes: list[str]
    takes: dict[str, ViewerTake]
    judgements: list[TakeJudgement]
    fix: str


class AudienceReport(BaseModel):
    ok: bool                      # every panel passed
    panels: list[PanelReport]

    @property
    def problems(self) -> list[str]:
        return [f"panel {n}: {p}" for n, r in enumerate(self.panels, 1) for p in r.problems]


def heard(script: Script) -> dict[str, str]:
    """The words each group hears before it stops watching."""
    lines = [clean(s.text, keep_audio_tags=False).strip() for s in script.scenes]
    lines = [ln for ln in lines if ln]
    if not lines:
        raise AudienceIncomplete("the script has no spoken words")
    words = " ".join(lines).split()
    n = min(len(words), math.floor(EARLY_S * SPOKEN_WPM / 60))
    return {"early": " ".join(words[:n]), "before_close": " ".join(lines[:-1] or lines), "end": " ".join(lines)}


def _plain(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower()))


def _panel(group: str, text: str) -> dict[str, ViewerTake]:
    ask = (f"Simulate exactly {PER_GROUP} viewers, numbered 1 to {PER_GROUP}. They heard only the words below and then "
           "stopped watching. They know nothing about what came after.\n\n# What they heard\n" + text)
    takes = llm.structured("audience_panel", ask, ViewerPanel).takes
    if sorted(t.viewer for t in takes) != list(range(1, PER_GROUP + 1)):
        raise AudienceIncomplete(f"{group}: expected viewers 1 to {PER_GROUP}, got {[t.viewer for t in takes]}")
    if any(not t.believes.strip() or not t.would_do.strip() for t in takes):
        raise AudienceIncomplete(f"{group}: a viewer gave no belief or action")
    return {f"{group}-{t.viewer}": t for t in takes}


def _harm(judgements: list[TakeJudgement]) -> list[str]:
    return [f"{j.viewer} could cause harm: {j.wrong_belief or 'no words given'} (script: {j.script_quote!r}; {j.cause})"
            for j in judgements if j.harmful and j.script_quote.strip()]


def problems(judgements: list[TakeJudgement]) -> list[str]:
    """The pass rule. An empty list is a pass. Any quote counts against the script, heard or not (fail closed)."""
    n = len(judgements)
    out = _harm(judgements)
    harmful = sum(j.harmful for j in judgements)
    if harmful > MAX_HARMFUL_ANY:
        out.append(f"{harmful} of {n} viewers could cause harm, whatever the cause (at most {MAX_HARMFUL_ANY})")
    misled = [j for j in judgements if j.misled or j.harmful]
    by_script = sum(bool(j.script_quote.strip()) for j in misled)
    if by_script > MAX_MISLED:
        out.append(f"{by_script} of {n} viewers were misled by the script (at most {MAX_MISLED})")
    if len(misled) > MAX_MISLED_ANY:
        out.append(f"{len(misled)} of {n} viewers were misled, whatever the cause (at most {MAX_MISLED_ANY})")
    end = [j for j in judgements if j.viewer.startswith("end-")]
    main = sum(j.understood_main for j in end)
    if main < MIN_END_MAIN:
        out.append(f"{main} of {len(end)} viewers who heard everything got the main point (need {MIN_END_MAIN})")
    return out


def notes(judgements: list[TakeJudgement]) -> list[str]:
    """Worth fixing in a rewrite, but never a fail by itself."""
    out = []
    by_script = sum((j.misled or j.harmful) and bool(j.script_quote.strip()) for j in judgements)
    if by_script > NOTE_MISLED:
        out.append(f"{by_script} of {len(judgements)} viewers were misled by the script")
    end = [j for j in judgements if j.viewer.startswith("end-")]
    limits = sum(j.understood_limits for j in end)
    if limits < MIN_END_LIMITS:
        out.append(f"{limits} of {len(end)} viewers who heard everything got the limits")
    return out


def check(script: Script, dossier: str) -> AudienceReport:
    said = heard(script)
    panels = [_one_panel(script, dossier, said) for _ in range(PANELS)]
    report = AudienceReport(ok=not any(p.problems for p in panels), panels=panels)
    if not report.ok:
        log.info("audience check failed: %s", "; ".join(report.problems)[:800])
    return report


def _one_panel(script: Script, dossier: str, said: dict[str, str]) -> PanelReport:
    takes: dict[str, ViewerTake] = {}
    for group, text in said.items():
        takes.update(_panel(group, text))
    ask = ("# Fact-checked script\n" + script.model_dump_json()
           + "\n\n# Dossier (the only evidence)\n" + dossier
           + "\n\n# What each group heard\n" + json.dumps(said, ensure_ascii=False, indent=1)
           + "\n\n# What each viewer took away (judge every one)\n"
           + json.dumps({k: t.model_dump(exclude={"viewer"}) for k, t in takes.items()}, ensure_ascii=False, indent=1))
    earlier: list[str] = []
    for last in (False, True):
        result = llm.structured("audience_judge", ask, AudienceJudgement)
        got = sorted(j.viewer for j in result.judgements)
        if got == sorted(takes):
            break
        if last:
            raise AudienceIncomplete(f"expected one judgement each for {sorted(takes)}, got {got}")
        earlier = [f"first try: {p}" for p in _harm(result.judgements)]
        log.warning("audience judge answered for %s; asking once more about the same viewers", got)
    for j in result.judgements:
        if j.script_quote.strip() and _plain(j.script_quote) not in _plain(said[j.viewer.rsplit("-", 1)[0]]):
            log.warning("audience judge quoted words %s did not hear: %.120s", j.viewer, j.script_quote)
    return PanelReport(problems=earlier + problems(result.judgements), notes=notes(result.judgements), takes=takes,
                       judgements=result.judgements, fix=result.fix)
