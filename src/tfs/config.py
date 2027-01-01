"""Loads config/*.yaml, prompts and environment. Everything else imports from here."""
from __future__ import annotations

import os
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import truststore
import yaml
from dotenv import load_dotenv

# Use the OS certificate store (works behind antivirus/corporate HTTPS inspection on Windows).
truststore.inject_into_ssl()

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

PHT = ZoneInfo("Asia/Manila")


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def require_env(name: str) -> str:
    value = env(name)
    if not value:
        raise RuntimeError(f"Missing environment variable {name} (see .env.example)")
    return value


@lru_cache
def load_yaml(name: str) -> dict:
    return yaml.safe_load((ROOT / "config" / f"{name}.yaml").read_text(encoding="utf-8"))


def channel() -> dict:
    return load_yaml("channel")


def schedule() -> dict:
    """config/schedule.yaml, with slot changes the analyst wrote to the data dir layered on top."""
    merged = dict(load_yaml("schedule"))
    override = data_dir() / "schedule_override.yaml"
    if override.exists():                          # {"slots": {kind: [HH:MM, ...]}}; older per-platform keys are ignored
        changed = (yaml.safe_load(override.read_text()) or {}).get("slots") or {}
        merged["slots"] = {**merged["slots"], **{k: v for k, v in changed.items() if k in merged["slots"]}}
    return merged


def paused_kinds() -> set[str]:
    """Production kinds on pause (schedule.yaml `paused`): not planned, produced or posted. Carousels also pause until
    a style v2 carousel design exists (prompts/v2/carousel_designer.md)."""
    paused = set(schedule().get("paused") or [])
    if not (ROOT / "prompts" / "v2" / "carousel_designer.md").exists():
        paused.add("carousel")
    return paused


def sources() -> dict:
    return load_yaml("sources")


def data_dir() -> Path:
    path = Path(env("TFS_DATA_DIR") or ROOT / "data")
    path.mkdir(parents=True, exist_ok=True)
    return path


def media(path: str) -> Path:
    """A stored artifact path, re-rooted onto this machine's data dir if the run's workspace moved."""
    p = Path(path)
    if p.exists() or "items" not in p.parts:
        return p
    return data_dir().joinpath(*p.parts[len(p.parts) - p.parts[::-1].index("items") - 1:])


def item_dir(item_id: str) -> Path:
    path = data_dir() / "items" / item_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def notes_dir(kind: str) -> Path:
    """Standing notes folder ("analyst_notes" or "creative_notes"); style v2 notes live in their own `_v2` folder."""
    return data_dir() / f"{kind}_v2"


def style_bible() -> str:
    """Style Bible v2, the channel's only style bible."""
    return (ROOT / "docs" / "STYLE_BIBLE_V2.md").read_text(encoding="utf-8")


V2_NATIVE = {"atlas_designer"}      # written for the atlas engine from the start; lives in prompts/


NO_STANDING_NOTES = {"packaging_checker", "audience_panel", "audience_judge", "mixed_plan_checker",
                     "scene_plan_checker"}


class RetiredBriefError(RuntimeError):
    """An agent with no style v2 brief was asked for; there is no other brief to fall back on."""



# Only these creative roles choose an approach. Reviewers receive their original, independent briefs.
_VIDEO_SELECTION = {
    "scriptwriter": (
        "For video only, compare two approaches within the required structure before drafting. "
        "For example, contrast a misconception with the actual rule, explain a hidden cause through a familiar "
        "decision, or demonstrate the consequence of a choice. Use only a supported angle. Pick one permitted "
        "framework for a Short and preserve the required chapter order for long form. Show the promise early, "
        "connect causes to consequences, renew interest with new proof and pay off the original question."
    ),
    "hook_master": (
        "For video only, compare two ways to express the existing first beat without changing the chosen "
        "framework, facts or required ending. Prefer a specific visible decision or consequence that this "
        "script actually resolves. Check each renewed question has a distinct answer."
    ),
}
_VISUAL_SELECTION = (
    "Compare two ways to show the same approved idea, such as following one object through a change or "
    "holding on a decision and its consequence. Use the clearest permitted staging, scale and pacing for "
    "this sentence. Honour the exact approved script, timing, design vocabulary and audio. Never copy a "
    "reference composition or add decorative changes just to get movement."
)
for _designer in ("atlas_designer", "scene_designer", "mixed_designer", "city_designer"):
    _VIDEO_SELECTION[_designer] = _VISUAL_SELECTION


def _video_selection(agent: str) -> str:
    choice = _VIDEO_SELECTION.get(agent)
    if not choice:
        return ""
    return (
        "\n\n## Per-video creative selection v1\nOptional treatments [For a misconception, show a counterexample then explain why. For a mystery, plant a visible clue then revisit its meaning. For scale, establish a familiar landmark then match framing across the change. For atmosphere, follow a quiet action then hold for its effect. When motion helps a spoken reveal, land the camera reveal on the key word then hold for clarity. When an object carries the story, show it clearly on the decisive beat then check that hands and captions leave the detail visible. When the outcome raises a useful question, show the verified result first then explain only supported causes without delaying warnings.] Keep all format, safety and approval rules. Story check v2. Where useful, show who cares and why, invite a fair guess, then answer it with evidence, a choice or a consequence. Let the answer cause the next question or stop. In longer work give each chapter a result that advances or complicates the central question and room to absorb it. Check that available material earns the runtime. Keep warnings and direct fixes immediate. Respect locked work and the required output. " + choice +
        " Choose for this audience's knowledge, topic, duration, available evidence and promised payoff. "
        "Use comparable audience results when supplied. The owner brief, sources, fairness, format, "
        "language and safety rules take precedence. Keep this comparison internal. Return only the required output."
    )


def load_prompt(agent: str) -> str:
    """Agent prompt plus any standing notes for it. Only style v2 briefs exist (prompts/v2/, plus the atlas designer
    in prompts/); any other agent name raises."""
    path = ROOT / "prompts" / "v2" / f"{agent}.md"
    if not path.exists():
        if agent not in V2_NATIVE:
            raise RetiredBriefError(f"no style v2 brief for '{agent}'")
        path = ROOT / "prompts" / f"{agent}.md"
    prompt = path.read_text(encoding="utf-8") + _video_selection(agent)
    if __package__ and agent in _VIDEO_SELECTION:
        from . import creative_guidance
        prompt = creative_guidance.refresh(prompt)
    if agent in NO_STANDING_NOTES:          # a legal gate never takes growth or style advice
        return prompt
    notes = notes_dir("analyst_notes") / f"{agent}.md"
    if notes.exists():
        prompt += "\n\n## Standing notes from the Growth Analyst\n" + notes.read_text(encoding="utf-8")
    creative = notes_dir("creative_notes") / f"{agent}.md"
    if creative.exists() and creative.read_text(encoding="utf-8").strip():
        prompt += ("\n\n## Standing notes from the Creative Director (from recent reviews; follow them)\n"
                   + creative.read_text(encoding="utf-8"))
    return prompt


def now() -> datetime:
    return datetime.now(PHT)
