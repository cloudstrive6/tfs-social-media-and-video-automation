"""Orchestrator. Every step writes its artifact to data/items/<id>/ and is skipped if the artifact
exists, so a crashed or approval-paused item resumes exactly where it stopped."""
from __future__ import annotations

import hashlib
import json
import logging
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, TypeVar

from pydantic import BaseModel

from . import db, notify, qa, relative_day, slots
from .amounts import amount_changes, range_problems
from .agents import editor, packaging, trend_scout, writers
from .config import channel, data_dir, env, item_dir, media, now, paused_kinds, schedule
from .llm import UsageLimitError
from .media.tts_voxcpm import VoiceDeferred
from .media import compose, render, tts
from .models import (FactCheck, HookReview, PackagingCheck, ReviewReport, Scene, Script, SeoPack, ShotList,
                     ThumbnailPlan,
                     TitlePlan)

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
SCOUT_EVERY = timedelta(hours=3)
MAX_REWRITES = 2
PUBLISH_EVERY = 60                      # seconds between publish checks while a cloud run is alive
LINGER = timedelta(minutes=35)          # a run stays up for an exact-time post due within this window
HARD_STOP = timedelta(hours=5, minutes=20)  # job timeout is 340 min; leave time to save state
_publishing = threading.Lock()          # the publisher thread and the main thread never publish at once
_STARTED = time.monotonic()             # this job's clock (the process starts with the job step)
SAVE_MARGIN = timedelta(minutes=10)     # kept free at the end of a job to save state to R2
ROUND_MARGIN = 1.2                      # another build + review starts only if 1.2x the longest one still fits
LONG_START = timedelta(minutes=60)      # a long-form's first build + review takes about 4 h (dry run 2026-11-26),
                                        # so a new one only starts in the first hour of a run


class RoundDeferred(Exception):
    """Not enough time left in this job for another build and review; the saved work resumes on the next run."""


def _time_left() -> float:
    return (HARD_STOP - SAVE_MARGIN).total_seconds() - (time.monotonic() - _STARTED)


def _round_secs(d: Path, took: float | None = None) -> float:
    """Longest build + review seen for this item (kept in its folder, so a resumed run knows it too)."""
    f = d / "qa_timing.json"
    try:
        known = float(json.loads(f.read_text(encoding="utf-8")).get("round_secs", 0))
    except (OSError, ValueError):
        known = 0.0
    if took is not None and took > known:
        known = took
        f.write_text(json.dumps({"round_secs": round(took)}), encoding="utf-8")
    return known


def _fits(d: Path) -> bool:
    return _time_left() > _round_secs(d) * ROUND_MARGIN


# ---------------------------------------------------------------- helpers
def cached(path: Path, schema: type[T], make: Callable[[], T]) -> T:
    if path.exists():
        return schema.model_validate_json(path.read_text(encoding="utf-8"))
    obj = make()
    path.write_text(obj.model_dump_json(indent=2), encoding="utf-8")
    return obj


def cached_text(path: Path, make: Callable[[], str]) -> str:
    if not path.exists():
        path.write_text(make(), encoding="utf-8")
    return path.read_text(encoding="utf-8")


def _gate(item: dict, fc: FactCheck) -> bool:
    """Legal/quality gate. Returns True if production may continue."""
    if item["data"].get("approved"):
        return True
    iid = item["id"]
    if fc.verdict == "reject":
        db.set_status(iid, "skipped", "fact-check rejected")
        notify.send(f"⛔ {iid} rejected by fact-check: " + "; ".join(i.problem for i in fc.issues[:5]))
        return False
    rules = channel()["quality"].get("require_human_approval_for", [])
    if not rules and (fc.verdict == "needs_human" or fc.names_living_person_with_allegation):
        reason = ("still names a living person over an unproven allegation" if fc.names_living_person_with_allegation
                  else "fact-check could not clear it")
        db.set_status(iid, "skipped", f"auto-skipped: {reason}")
        notify.send(f"⏭️ {iid} auto-skipped ({reason}). The slot will be filled next cycle.")
        return False
    if fc.verdict == "needs_human" or (fc.names_living_person_with_allegation
                                       and "names_living_person_with_allegation" in rules):
        db.set_status(iid, "awaiting_approval")
        issues = "\n".join(f"- {i.line[:80]} → {i.problem}" for i in fc.issues[:8])
        notify.send(f"🟡 Approval needed: {iid} — {item['data'].get('working_title')}\n"
                    f"Script: {item_dir(iid) / 'factcheck.json'}\n{issues}\n\n"
                    f"Approve: tfs approve {iid}   Reject: tfs reject {iid}")
        return False
    return True


def _script(item: dict, d: Path, dossier: str) -> tuple[Script, HookReview] | None:
    """Writer drafts, Hook Master rewrites; up to MAX_REWRITES rounds to reach the quality bar."""
    q = channel()["quality"]
    issue = db.count_before("long_form", item["id"]) + 1
    feedback, why, days = "", "below quality bar", []
    relative_day.begin(d)                           # only items begun under the check are judged by it
    for rnd in range(MAX_REWRITES + 1):
        draft = cached(d / f"script_r{rnd}.json", Script,
                       lambda: writers.write_script(item, dossier, issue, feedback))
        hook = cached(d / f"hook_r{rnd}.json", HookReview, lambda: writers.hook_pass(item, draft))
        n, limit, floor = writers.spoken_words(hook.script), writers.max_words(item["kind"]), writers.min_words(item["kind"])
        # a relative day word goes back to the writer with every other note, and the draft is never accepted
        days = relative_day.script_problems(hook.script, hook.on_screen_hook_text) if relative_day.judged(d) else []
        day_note = "\n" + relative_day.feedback(days) if days else ""
        why = "relative day words" if days else "below quality bar"
        if n > limit * 1.08:
            feedback = (f"TOO LONG: {n} spoken words; the hard limit is {limit}. Cut to {limit} words or fewer: "
                        "one idea, no second example, shortest possible setup.\n" + "\n".join(hook.fixes)
                        + day_note)
            continue
        if floor and n < floor * 0.95:
            feedback = (f"TOO SHORT: {n} spoken words; long-form must be at least {floor} words "
                        f"({channel()['video']['long_form']['target_minutes'][0]} minutes). Deepen it with another "
                        "chapter, a historical root or a concrete case from the dossier — never padding.\n"
                        + "\n".join(hook.fixes) + day_note)
            continue
        if not days and hook.hook_score >= q["min_hook_score"] and hook.retention_score >= q["min_script_score"]:
            return hook.script, hook
        feedback = ("\n".join(hook.fixes) + f"\n(hook {hook.hook_score}/10, retention {hook.retention_score}/10)"
                    + day_note)
    if days:                                        # one alert, with the real reason and the words refused
        db.set_status(item["id"], "skipped", f"{why} after {MAX_REWRITES + 1} drafts")
        notify.send(f"{item['id']} skipped: relative day words after {MAX_REWRITES + 1} drafts: "
                    + "; ".join(days)[:1200])
        return None
    db.set_status(item["id"], "skipped", f"{why} after {MAX_REWRITES + 1} drafts")
    notify.send(f"⚠️ {item['id']} skipped — script never reached the quality bar.")
    return None


# ---------------------------------------------------------------- video
def _fixes(d: Path) -> dict:
    """Corrections from the review team: {"images": {key: prompt}, "audio": {scene id: tts text}}."""
    f = d / "qa_fixes.json"
    fixes = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    return {"images": {}, "audio": {}, "attempts": {}, "drop": [], **fixes}


FILM = "film.json"
# {"asked": fix rounds asked for, "built": how many of them the finished film holds, "refused": {file: shas the review
# turned down}, "seen": {review file: sha of the film it judged}}. video.mp4 is only ever replaced by a finished film (work/video.mp4 until then), so a round that
# stops leaves the film before it. Nothing here depends on a file being gone: the state bucket never forgets one.


def _film(d: Path) -> dict:
    f = d / FILM
    saved = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    return {"asked": 0, "built": 0, "refused": {}, "seen": {}, **saved}


def _save_film(d: Path, film: dict) -> None:
    part = d / "film.part.json"
    part.write_text(json.dumps(film), encoding="utf-8")
    part.replace(d / FILM)                             # whole or not at all


def _film_ready(d: Path) -> bool:
    """True when video.mp4 is finished and holds every correction asked for so far."""
    film = _film(d)
    return (d / "video.mp4").exists() and (d / "starts.json").exists() and film["built"] == film["asked"]


def _film_done(d: Path, starts: list[float]) -> None:
    """The new film is finished: it takes the place of the one before."""
    new = d / "work" / "video.mp4"
    if new.exists():
        new.replace(d / "video.mp4")
    (d / "starts.json").write_text(json.dumps(starts))
    film = _film(d)
    _save_film(d, film | {"built": film["asked"]})


def _sha(f: Path) -> str:
    with f.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def _refuse(d: Path, film: dict, name: str) -> None:
    """Deletes a file the review turned down and remembers what it held, every version of it."""
    f = d / name
    if f.exists():
        shas = film["refused"].setdefault(name, [])
        if (sha := _sha(f)) not in shas:
            shas.append(sha)
        f.unlink()


def _drop_refused(d: Path) -> None:
    """A take or thumbnail the review turned down is made again, also when a later run finds an old one back in the
    folder."""
    for name, shas in _film(d)["refused"].items():
        f = d / name
        if f.exists() and _sha(f) in shas:
            f.unlink()
            if f.suffix == ".mp3":
                f.with_suffix(".json").unlink(missing_ok=True)


def _voice_who(item: dict) -> dict:
    """Who spends the day's voice requests: the kind, and whether it is a sample (either sign of one is enough,
    so a half-marked sample never spends what is kept for the daily Short)."""
    sample = item["id"].startswith("sample-") or (item.get("data") or {}).get("sample") is True
    return {"kind": item.get("kind"), "sample": sample}


def _voiced(script: Script, d: Path) -> list[Scene]:
    """Scenes as the narrator reads them (the Proofreader or the owner may respell a line so numbers/names come out
    right). Nothing is filtered here: an owner's correction (`tfs names`) may change an amount on purpose."""
    respell = _fixes(d)["audio"]
    return [sc.model_copy(update={"text": respell[str(sc.id)]}) if respell.get(str(sc.id)) else sc
            for sc in script.scenes]


def _safe_respellings(d: Path, respell: dict[str, str]) -> dict[str, str]:
    """The Proofreader's new texts that keep every amount of the line as it is voiced now (it has no dossier). A
    refused one is dropped, so an earlier respelling stays and the scene is only re-voiced."""
    f = d / "narration.json"
    if not f.exists():
        return {k: v for k, v in respell.items() if v}
    try:
        lines = {str(s.id): s.text for s in _voiced(Script.model_validate_json(f.read_text(encoding="utf-8")), d)}
    except ValueError:                                 # unreadable script: use no new respelling, only re-voice
        log.exception("%s: respellings not checked, so not used", d.name)
        return {}
    out = {}
    for k, text in respell.items():
        changed = amount_changes([lines[k]], [text]) if text and k in lines else []
        if changed:
            log.warning("scene %s: respelling not used, it changes an amount (%s)", k, "; ".join(changed))
        elif text:
            out[k] = text
    return out


def _voiced_script(script: Script, d: Path) -> Script:
    return script.model_copy(update={"scenes": _voiced(script, d)})


def _dossier(d: Path) -> str:
    f = d / "dossier.md"
    return f.read_text(encoding="utf-8") if f.exists() else ""


def _use_mixed(item: dict, d: Path) -> bool:
    """Choose once per item and lock it in format.json. Production stays off until mixed_* is true; a sample can
    force mixed with TFS_SAMPLE_FORMAT=mixed without enabling the live switch."""
    fmt = d / "format.json"
    if fmt.exists():
        try:
            return json.loads(fmt.read_text(encoding="utf-8")).get("format") == "mixed"
        except (OSError, ValueError):
            return False
    kind = item.get("kind")
    key = "mixed_vertical" if kind == "vertical" else "mixed_long_form" if kind == "long_form" else None
    if not key:
        return False
    sample = item["id"].startswith("sample-") and (env("TFS_SAMPLE_FORMAT") or "").strip().lower() == "mixed"
    if not (sample or bool(channel().get("video", {}).get(key))):
        return False
    d.mkdir(parents=True, exist_ok=True)
    fmt.write_text(json.dumps({"format": "mixed"}, indent=1) + "\n", encoding="utf-8")
    try:
        db.set_status(item["id"], item["status"], look="mixed")
    except Exception:
        log.exception("mixed %s: could not save look=mixed on the item; format.json still locks the render", item["id"])
    item.setdefault("data", {})["look"] = "mixed"
    return True


SHORT_LOOKS = ("scenes", "atlas")     # the looks a Short may be made and posted in


def _short_looks() -> list[str]:
    """The looks real Shorts take in turn, while video.scenes_vertical is on (owner, 2026-12-18: the scene look and
    the atlas look, one after the other). video.shorts_looks names them in order. A missing or mistyped list, or
    one without the scene look, means the scene look alone, as before."""
    video = channel().get("video", {})
    if video.get("scenes_vertical") is not True:
        return []
    turn = video.get("shorts_looks")
    if isinstance(turn, list) and "scenes" in turn and all(x in SHORT_LOOKS for x in turn):
        return list(dict.fromkeys(turn))
    if turn is not None:
        log.warning("video.shorts_looks is not a list of %s with the scene look in it (%r): the scene look alone", SHORT_LOOKS, turn)
    return ["scenes"]


def _next_look(item: dict) -> str:
    """The look this new Short takes: the owner's pick for a post-now request, else the one after the last
    Short's, or the first when nothing says."""
    looks = _short_looks()
    asked = (item.get("data") or {}).get("look_request")
    if asked in looks:
        return asked
    if len(looks) < 2:
        return looks[0] if looks else ""
    try:
        last = db.last_look("vertical", item["id"])
    except Exception:
        log.exception("%s: could not read the last Short's look; taking the first", item["id"])
        last = ""
    return looks[(looks.index(last) + 1) % len(looks)] if last in looks else looks[0]


def _lock_look(item: dict, d: Path, look: str) -> None:
    d.mkdir(parents=True, exist_ok=True)
    (d / "format.json").write_text(json.dumps({"format": look}, indent=1) + "\n", encoding="utf-8")
    try:
        db.set_status(item["id"], item["status"], look=look, look_at=db.iso(now()))
    except Exception:
        log.exception("%s: could not save look=%s on the item; format.json still locks it", item["id"], look)
    item.setdefault("data", {})["look"] = look


def _use_scenes(item: dict, d: Path) -> bool:
    """Scene templates, for Shorts and long videos. Chosen once per item and locked in format.json. Off in production
    until video.scenes_vertical (Shorts) or video.scenes_long_form (long videos) is true; a sample can force it with
    TFS_SAMPLE_FORMAT=scenes."""
    fmt = d / "format.json"
    if fmt.exists():
        try:
            return json.loads(fmt.read_text(encoding="utf-8")).get("format") == "scenes"
        except (OSError, ValueError):
            return False
    kind = item.get("kind")
    if kind not in ("vertical", "long_form"):
        return False
    if any((d / name).exists() for name in ("atlas.json", "mixed.json", "video.mp4")):
        return False                                # work already begun in another look keeps that look
    sample = item["id"].startswith("sample-") and (env("TFS_SAMPLE_FORMAT") or "").strip().lower() == "scenes"
    key = "scenes_vertical" if kind == "vertical" else "scenes_long_form"
    if not (sample or channel().get("video", {}).get(key) is True):
        return False
    if not _is_sample(item) and _next_look(item) == "atlas":    # this Short's turn is the atlas look: locked as that
        _lock_look(item, d, "atlas")
        return False
    _lock_look(item, d, "scenes")
    return True


class LookError(RuntimeError):
    """A Short that is not in one of the looks Shorts are made and posted in (_short_looks)."""


class SceneFault(RuntimeError):
    """The scene look broke while building, with a plan that had passed. `produce` gives it one more go."""


def _scenes_only(item: dict) -> bool:
    """True for a real Short while video.scenes_vertical is on: only the looks of _short_looks() are made and posted
    (owner, 2026-12-16: the scene look or nothing; 2026-12-18: the scene and atlas looks in turn).
    Samples keep every look, so another look can still be tried without being posted."""
    return (item.get("kind") == "vertical" and not _is_sample(item)      # the same test that keeps a sample unbooked
            and channel().get("video", {}).get("scenes_vertical") is True)


def _look(item_id: str, d: Path | None = None) -> str:
    """The look an item is locked to, or "" when nothing says."""
    try:
        return str(json.loads(((d or item_dir(item_id)) / "format.json").read_text(encoding="utf-8")).get("format") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def _build_video(item: dict, d: Path, script: Script, hook: HookReview) -> tuple[Path, list[float], Path | None, str]:
    """Voice, picture and mix, and (long form) thumbnail; every step cached, so a fix only redoes what it touched.
    Mixed and scenes run only when format.json (or a channel switch / sample override) says so. No look stands in
    for the scene look: a Short whose scene plan is refused or faulty fails, and nothing is posted for it."""
    _drop_refused(d)
    if _use_scenes(item, d):
        from .agents.scene_designer import DesignError
        try:
            return _build_scenes(item, d, script, hook)
        except (UsageLimitError, VoiceDeferred, RoundDeferred, DesignError):
            raise                                      # resumes later as usual, or a refused plan: never retried
        except Exception as e:                         # noqa: BLE001 - a fault while drawing (browser, encoder)
            raise SceneFault(f"{type(e).__name__}: {e}") from e
    if _scenes_only(item) and _look(item["id"], d) not in _short_looks():       # no lock that can be read: not built
        raise LookError(f"{item['id']}: begun in another look; Shorts are made in these looks only: "
                        f"{', '.join(_short_looks())}")
    if _use_mixed(item, d):
        return _build_mixed(item, d, script, hook)
    return _build_atlas(item, d, script, hook)


HERO_CLIP = "assets/broll/hero_ph_push.mp4"   # approved 3D push into Metro Manila (same in every episode)


ATLAS_CARD = {"map": "map", "doc": "document", "cards": "stat", "bars": "bars", "timeline": "timeline",
              "globe": "map", "checklist": "quote", "linechart": "stat", "barchart": "bars", "waffle": "stat",
              "balance": "bars", "dates": "timeline", "media": "none"}       # values must be Shot.card_type literals


def _atlas_describe(s: dict) -> str:
    k = s["k"]
    if k == "broll":
        what = "3D map push into Metro Manila" if s.get("src") == "assets/hero.mp4" else f"real photo ({s.get('credit', '')})"
        return f"{what} with a red label '{s.get('word', '')}'"
    if k == "map":
        return f"paper map, view {s.get('view', 'ph')}" + (f", label '{s['label']}'" if s.get("label") else "")
    if k == "doc":
        return f"document on paper: {s.get('head', '')} {s.get('sec', '')}, highlighted {s.get('hl', [])}"
    if k in ("cards", "bars", "timeline", "seats"):
        return f"{k}: " + "; ".join(" ".join(str(v) for v in it.values() if v) for it in s.get("items", []))
    if k == "compare":
        return f"compare card: {s.get('ph', {})} vs {s.get('nz', {})}"
    stamp = f", stamp '{s['stamp'].get('text', '')}'" if s.get("stamp") else ""
    if k == "globe":
        return (f"line globe turning to {', '.join(h.get('name', h.get('iso', '')) for h in s.get('highlight', [])) or 'the region'}"
                f"; dots {[p.get('name', '') for p in s.get('places', [])]}; routes {[a.get('names', []) for a in s.get('arcs', [])]}"
                + stamp)
    if k == "checklist":
        return "checklist: " + "; ".join(f"{i.get('text', '')} ({i.get('mark', 'tick')})" for i in s.get("items", [])) + stamp
    if k in ("linechart", "barchart", "waffle", "balance", "dates"):
        vals = "; ".join(" ".join(str(v) for kk, v in it.items() if kk in ("label", "value", "big", "small") and v)
                         for it in s.get("items", []))
        return f"{k}: {s.get('head', '')} {s.get('big', '')} {vals} {s.get('callout', '')}".strip() + stamp
    if k == "media":
        what = f"photo card ({s.get('credit', '')})" if s.get("src") else f"drawn {s.get('icon', 'icon')} card"
        return (f"{what} '{s.get('name', '')}'; side list {[r.get('text', '') for r in s.get('rows', [])]}; "
                f"chips {[c.get('text', '') for c in s.get('chips', [])]}") + stamp
    return f"{k}: {s.get('text') or s.get('left', '')} {s.get('right', '')}".strip() + stamp


def _atlas_shotlist(script: Script, starts: list[float], total: float, shots: list[dict]) -> ShotList:
    """The review team's view of an atlas video: per scene, what its shots are meant to show."""
    from .models import Shot

    bounds = list(starts) + [total]
    out = []
    for i, sc in enumerate(script.scenes):
        mine = [s for s in shots if (0.0 if i == 0 else bounds[i]) - 0.01 <= s["t0"] < bounds[i + 1]]   # the opener starts at 0.0 s
        first = mine[0]["k"] if mine else "map"
        out.append(Shot(scene_id=sc.id, kind="card", style="story", image_prompt="",
                        card_type=ATLAS_CARD.get(first, "none"),
                        card_title=" | then ".join(_atlas_describe(s) for s in mine)[:330] or "paper map",
                        card_lines=[], reuse_of_scene=0, motion="static"))
    return ShotList(shots=out)


def _photo_check(item: dict, d: Path, script: Script, shots: list[dict], assets: dict) -> set[str]:
    """One vision call per video: does each picked photo show what its on-screen label names? Returns the srcs that
    do not (debt Shorts: a highway labelled THE HOUSE OF REPRESENTATIVES). Any failure keeps the photos."""
    from . import llm
    from .models import PhotoVerdicts

    photos = [s for s in shots if s.get("src") in assets and s.get("kind", "photo") == "photo"
              and s.get("k") in ("broll", "media")]
    if not photos:
        return set()
    lines = []
    for n, s in enumerate(photos, 1):
        label = " / ".join(x for x in (s.get("word"), s.get("name"), s.get("role")) if x) or "(no label)"
        lines.append(f"{n}. {Path(assets[s['src']]).name}: on-screen label \"{label}\"")
    try:
        got = llm.structured_with_images(
            "photo_checker", f"Topic: {item.get('topic', '')}\n\nPhotos, in order:\n" + "\n".join(lines),
            [assets[s["src"]] for s in photos], PhotoVerdicts)
    except UsageLimitError:
        raise
    except Exception:
        log.exception("photo check failed; keeping the photos")
        return set()
    bad = {photos[v.index - 1]["src"] for v in got.photos if not v.matches and 1 <= v.index <= len(photos)}
    (d / "photo_check.json").write_text(got.model_dump_json(indent=1), encoding="utf-8")
    if bad:
        log.warning("atlas %s: photos that do not show their label: %s", item["id"], sorted(bad))
    return bad


def _atlas_video(item: dict, d: Path, script: Script, size: tuple[int, int], hook_text: str = ""
                 ) -> tuple[list[float], list[dict]]:
    """Style v2: narrator -> Atlas Designer -> licensed photos -> HyperFrames picture -> SFX and music mix ->
    master -14 LUFS -> mux. Captions are drawn by the runtime. Returns (scene starts, shots)."""
    import subprocess

    import numpy as np

    from .config import ROOT
    from .media import atlas, atlas_plan, broll_pick, sfx_v2
    from .models import AtlasPlan

    kind = item["kind"]
    vertical = size[1] > size[0]
    work = d / "work"
    work.mkdir(parents=True, exist_ok=True)
    vcfg = channel()["tts"].get("voxcpm", {})              # local GPU first, Modal after this deadline
    deadline = datetime.fromisoformat(item["anchor_at"]) - timedelta(hours=float(vcfg.get("local_until_hours_before_slot", 5)))
    if item["id"].startswith("sample-"):                     # dry runs never wait for the local GPU
        deadline = now()
    clips = tts.synthesize(_voiced(script, d), d / "audio", item=item["id"], deadline=deadline, **_voice_who(item))
    _check_names(item, d)
    voice, starts, total, chapter_cards = atlas_plan.assemble(clips, script.scenes, kind)
    fixes = _fixes(d)                       # review-team notes on a finished render re-plan only the flagged scenes
    done = fixes.setdefault("replanned", {})
    pending = {k: n for k, n in fixes["images"].items()
               if k.isdigit() and fixes["attempts"].get(k, 0) > done.get(k, 0)}
    notes = "".join(f"\n- scene {k}: {n}" + (" (failed twice: use only a map or a bigtext card)"
                                              if k in fixes["drop"] else "") for k, n in sorted(pending.items()))
    old_plan = None
    if pending:
        if (d / "atlas.json").exists():
            old_plan = AtlasPlan.model_validate_json((d / "atlas.json").read_text(encoding="utf-8"))
        plan = packaging.atlas_plan(item, script, _dossier(d), vertical, notes=notes)
        if old_plan is not None:                     # fix rounds converge: scenes that passed keep their plan
            plan = atlas_plan.merge_plans(old_plan, plan, {int(k) for k in pending})
        (d / "atlas.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")
        # carried out only now: a planner that stops (usage limit) leaves the notes for the next run
        done.update({k: fixes["attempts"][k] for k in pending})
        (d / "qa_fixes.json").write_text(json.dumps(fixes, ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        plan = cached(d / "atlas.json", AtlasPlan,
                      lambda: packaging.atlas_plan(item, script, _dossier(d), vertical, notes=notes))
    hook = hook_text if kind == "vertical" else ""
    # plan QC (2026-11-25): scene families (no run over MAX_FAMILY_RUN s), charts that agree with their own figures,
    # every spoken number on a card or chart on its word, and no scene repeating the previous card-over-map layout.
    # Checked on a dry pass (every photo assumed found) before any photo is fetched; only the flagged scenes are
    # re-planned, once, and merged into the plan.
    dry = atlas_plan.to_shots(plan, script.scenes, clips, starts, total, kind,
                              lambda q, w, a, b: {"kind": "photo", "src": "dry.jpg", "credit": ""}, None, hook=hook)
    probs = atlas_plan.plan_problems(dry, atlas_plan.caption_words(clips, starts), starts, script.scenes)
    if probs and not fixes.get("plan_replanned"):
        log.warning("atlas %s: plan QC failed, re-planning scenes %s once: %s", item["id"], sorted(probs), probs)
        prev = plan
        pnotes = notes + "".join(f"\n- scene {sid}: {p}" for sid, ps in sorted(probs.items()) for p in ps)
        fresh = packaging.atlas_plan(item, script, _dossier(d), vertical, notes=pnotes)
        plan = atlas_plan.merge_plans(prev, fresh, set(probs))
        (d / "atlas.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")
        fixes["plan_replanned"] = {str(k): v for k, v in probs.items()}
        (d / "qa_fixes.json").write_text(json.dumps(fixes, ensure_ascii=False, indent=1), encoding="utf-8")
    picker = broll_pick.Picker(d, item["id"])
    hero = {"k": "broll", "kind": "video", "src": "assets/hero.mp4", "credit": ""} if kind == "long_form" else None
    shots = sorted(atlas_plan.to_shots(plan, script.scenes, clips, starts, total, kind, picker, hero, hook=hook)
                   + chapter_cards, key=lambda s: s["t0"])
    bad = _photo_check(item, d, script, shots, dict(picker.assets))
    if bad:                                          # a photo that does not show its label is never shown with it
        shots = atlas_plan.drop_photos(shots, bad, kind)
    assets = {k: v for k, v in picker.assets.items() if k not in bad}
    if any(s.get("src") == "assets/hero.mp4" for s in shots):
        assets["assets/hero.mp4"] = ROOT / HERO_CLIP
    (d / "atlas_shots.json").write_text(json.dumps(shots, ensure_ascii=False, indent=1), encoding="utf-8")
    (d / "shots.json").write_text(_atlas_shotlist(script, starts, total, shots).model_dump_json(indent=1),
                                  encoding="utf-8")       # what the review team expects each scene to show
    tagged = atlas_plan.add_number_tags(shots, atlas_plan.caption_words(clips, starts))   # every spoken number shows
    if tagged:
        (d / "atlas_shots.json").write_text(json.dumps(shots, ensure_ascii=False, indent=1), encoding="utf-8")
    words = atlas_plan.mark_keys(atlas_plan.caption_words(clips, starts), plan, script.scenes, starts, total, shots)
    (d / "atlas_qc.json").write_text(json.dumps({
        "families": atlas_plan.family_runs(shots), "variety_problems": atlas_plan.variety_problems(shots),
        "plan_problems": atlas_plan.plan_problems(shots, words, starts, script.scenes),
        "photos_rejected": sorted(bad), "number_tags": tagged,
        "builds": [[s["k"], s["t0"], atlas_plan.builds(s)] for s in shots],
        "key_words": [w["w"] for w in words if w.get("key")]}, ensure_ascii=False, indent=1), encoding="utf-8")
    sp = atlas.spec(item["id"].replace(".", "-"), size, shots, words, total)
    picture = work / "picture.mp4"
    atlas.render(sp, work, picture, assets)
    if kind == "long_form":                          # thumbnail art: the hero push (else the first photo) without captions
        pick = next((x for x in shots if x.get("src") == "assets/hero.mp4"), None) or             next((x for x in shots if x.get("k") == "broll"), None)
        if pick:
            try:
                t = round(pick["t0"] + 0.8 * (pick["t1"] - pick["t0"]), 2)
                [png] = atlas.snapshot(dict(sp, words=[]), work, [t], work / "thumb_snap", assets)
                shutil.copy(png, d / "thumb_art.png")
            except Exception:
                log.exception("thumbnail snapshot failed; using a frame of the video")
    mixed, report = sfx_v2.mix(voice.astype(np.float32), shots, total,
                               music_text=" ".join(str((item.get("data") or {}).get(k) or "")
                                                  for k in ("title", "working_title", "angle", "topic")),
                               music_seed=str(item["id"]))
    raw, mastered = work / "mix_raw.wav", work / "mix.wav"
    sfx_v2.write_wav(raw, mixed)
    lufs, peak = sfx_v2.master(raw, mastered)
    report.update(lufs=lufs, peak=peak, licence_problems=picker.problems())
    (d / "sound_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str),
                                         encoding="utf-8")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(picture), "-i", str(mastered), "-map", "0:v",
                    "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(d / "work" / "video.mp4")],
                   check=True)
    render.srt(clips, starts, d / "captions.srt")
    log.info("atlas %s: %d shots, %d photos, %.1f LUFS, peak %.1f, sfx p10 %.1f dB", item["id"], len(shots),
             len(picker.assets), lufs, peak, report.get("voice_over_sfx_db_p10") or 0)
    return starts, shots


def _build_atlas(item: dict, d: Path, script: Script, hook: HookReview) -> tuple[Path, list[float], Path | None, str]:
    import subprocess

    kind = item["kind"]
    vcfg = channel()["video"]["long_form" if kind == "long_form" else "vertical"]
    size = (vcfg["width"], vcfg["height"])
    video, starts_file, shots_file = d / "video.mp4", d / "starts.json", d / "atlas_shots.json"
    if not _film_ready(d):
        starts, _ = _atlas_video(item, d, script, size, hook.on_screen_hook_text)
        _film_done(d, starts)
    starts = json.loads(starts_file.read_text())
    thumb_path, thumb_moment = None, "(no custom thumbnail)"
    if kind == "long_form":
        plan = cached(d / "thumbnails.json", ThumbnailPlan, lambda: packaging.thumbnails(item, script))
        best = plan.concepts[0]
        thumb_moment = best.moment
        art = d / "thumb_art.png"
        if not art.exists():                          # the strongest real frame: the hero push, else the first photo
            shots = json.loads(shots_file.read_text(encoding="utf-8"))
            pick = next((s for s in shots if s.get("src") == "assets/hero.mp4"), None) or \
                next((s for s in shots if s.get("k") == "broll"), shots[0])
            t = round(pick["t0"] + 0.8 * (pick["t1"] - pick["t0"]), 2)
            art.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(t), "-i", str(video), "-frames:v", "1",
                            str(art)], check=True)
        thumb_path = d / "thumbnail.jpg"
        if not thumb_path.exists():
            compose.thumbnail(art, best.overlay_text, thumb_path)
    return video, starts, thumb_path, thumb_moment


def _mixed_video(item: dict, d: Path, script: Script, size: tuple[int, int], hook_text: str = ""
                 ) -> tuple[list[float], list[dict]]:
    """Style mixed: narrator -> mixed designer -> layout.direct -> HyperFrames picture -> SFX and music mix ->
    master -14 LUFS -> mux. Captions are drawn by the runtime. Returns (scene starts, sound cues)."""
    import subprocess

    import numpy as np

    from .agents import mixed_designer as md
    from .media import atlas_plan, sfx_v2
    from .media.mixed import layout as L
    from .media.mixed import library
    from .media.mixed import page as mixed_page
    from .media.mixed import plan as P

    kind = item["kind"]
    work = d / "work"
    work.mkdir(parents=True, exist_ok=True)
    vcfg = channel()["tts"].get("voxcpm", {})
    deadline = datetime.fromisoformat(item["anchor_at"]) - timedelta(hours=float(vcfg.get("local_until_hours_before_slot", 5)))
    if item["id"].startswith("sample-"):
        deadline = now()
    clips = tts.synthesize(_voiced(script, d), d / "audio", item=item["id"], deadline=deadline, **_voice_who(item))
    _check_names(item, d)
    voice, starts, total, chapter_cards = atlas_plan.assemble(clips, script.scenes, kind)
    words = atlas_plan.caption_words(clips, starts)
    fixes = _fixes(d)
    done = fixes.setdefault("replanned", {})
    pending = {k: n for k, n in fixes["images"].items()
               if k.isdigit() and fixes["attempts"].get(k, 0) > done.get(k, 0)}
    notes = [(int(k), n) for k, n in sorted(pending.items())]
    if pending:
        for name in ("mixed.json", "mixed_approved.txt"):
            (d / name).unlink(missing_ok=True)
    plan = md.design(item, script, _dossier(d), words, starts, total, size,
                     catalogue=library.catalogue(), recent=[], cards=chapter_cards, hook_text=hook_text,
                     work=work, saved=d / "mixed_design.json", notes=notes, days=relative_day.judged(d))
    if pending:                                      # carried out only now: a designer that stops leaves the notes
        done.update({k: fixes["attempts"][k] for k in pending})
        (d / "qa_fixes.json").write_text(json.dumps(fixes, ensure_ascii=False, indent=1), encoding="utf-8")
    artist = L.library_artist(work)
    laid, layout_errs = L.direct(plan, script, words, starts, total, size, item["id"], artist, chapter_cards, [])
    if layout_errs:
        raise md.DesignError(f"{item['id']}: layout could not place every page",
                             {sid: [why] for sid, why in layout_errs})
    approved = L.approval(laid, script, size, item["id"], hook_text)
    (d / "mixed.json").write_text(laid.model_dump_json(indent=2), encoding="utf-8")
    (d / "mixed_approved.txt").write_text(approved + "\n", encoding="utf-8")
    (d / "mixed_signature.json").write_text(json.dumps(P.signature(laid), ensure_ascii=False, indent=1),
                                            encoding="utf-8")
    project = mixed_page.build(laid, script, words, starts, total, size, item["id"], work, hook_text, approved,
                               chapter_cards)
    picture = work / "picture.mp4"
    mixed_page.render(project, picture, keep=d / "mixed_spans")
    cues, shotlist = mixed_page.shots(laid, script, words, starts, total, chapter_cards)
    (d / "shots.json").write_text(shotlist.model_dump_json(indent=1), encoding="utf-8")
    (d / "atlas_shots.json").unlink(missing_ok=True)   # qa.py must not take review frames from atlas cue data
    mixed, report = sfx_v2.mix(voice.astype(np.float32), cues, total,
                               music_text=" ".join(str((item.get("data") or {}).get(k) or "")
                                                  for k in ("title", "working_title", "angle", "topic")),
                               music_seed=str(item["id"]))
    raw, mastered = work / "mix_raw.wav", work / "mix.wav"
    sfx_v2.write_wav(raw, mixed)
    lufs, peak = sfx_v2.master(raw, mastered)
    report.update(lufs=lufs, peak=peak, format="mixed")
    (d / "sound_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str),
                                         encoding="utf-8")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(picture), "-i", str(mastered), "-map", "0:v",
                    "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(d / "work" / "video.mp4")],
                   check=True)
    render.srt(clips, starts, d / "captions.srt")
    log.info("mixed %s: %d pages, %d cues, %.1f LUFS, peak %.1f", item["id"], len(laid.scenes), len(cues), lufs, peak)
    return starts, cues


def _build_mixed(item: dict, d: Path, script: Script, hook: HookReview) -> tuple[Path, list[float], Path | None, str]:
    kind = item["kind"]
    vcfg = channel()["video"]["long_form" if kind == "long_form" else "vertical"]
    size = (vcfg["width"], vcfg["height"])
    video, starts_file = d / "video.mp4", d / "starts.json"
    if not _film_ready(d):
        starts, _ = _mixed_video(item, d, script, size, hook.on_screen_hook_text)
        _film_done(d, starts)
    starts = json.loads(starts_file.read_text())
    thumb_path, thumb_moment = None, "(no custom thumbnail)"
    if kind == "long_form":
        from .media.mixed import page as mixed_page
        from .media.mixed import plan as P

        plan_file = d / "mixed.json"
        if not plan_file.exists():
            raise FileNotFoundError(f"{plan_file}: mixed long-form needs the saved plan for thumbnail art")
        mixed_plan = P.MixedPlan.model_validate_json(plan_file.read_text(encoding="utf-8"))
        thumb_plan = cached(d / "thumbnails.json", ThumbnailPlan, lambda: packaging.thumbnails(item, script))
        best = thumb_plan.concepts[0]
        thumb_moment = best.moment
        art = d / "thumb_art.png"
        if not art.exists():
            note = (_fixes(d)["images"].get("thumbnail") or "").strip()
            shown = mixed_page.thumb_art(mixed_plan, item["id"], d / "work_thumb", art, note=note)
            log.info("mixed %s: thumbnail art shows %s", item["id"], shown[:200])
        thumb_path = d / "thumbnail.jpg"
        if not thumb_path.exists():
            compose.thumbnail(art, best.overlay_text, thumb_path)
    return video, starts, thumb_path, thumb_moment


def _scenes_video(item: dict, d: Path, script: Script, hook_text: str = "") -> list[float]:
    """Scene templates: narrator -> scene designer -> fact-match and plan checks -> HyperFrames picture -> SFX and
    music mix -> master -> mux. Captions are drawn by the page. Returns the scene starts."""
    import subprocess

    import numpy as np

    from .agents import scene_designer as sd
    from .media import atlas_plan, sfx_v2
    from .media.scenes import page as scenes_page

    work = d / "work"
    work.mkdir(parents=True, exist_ok=True)
    vcfg = channel()["tts"].get("voxcpm", {})              # same rule as the atlas look: local GPU first
    deadline = datetime.fromisoformat(item["anchor_at"]) - timedelta(hours=float(vcfg.get("local_until_hours_before_slot", 5)))
    if item["id"].startswith("sample-"):                     # dry runs never wait for the local GPU
        deadline = now()
    clips = tts.synthesize(_voiced(script, d), d / "audio", item=item["id"], deadline=deadline, **_voice_who(item))
    _check_names(item, d)
    voice, starts, voiced, _ = atlas_plan.assemble(clips, script.scenes, "vertical")
    words = sd.in_order(atlas_plan.caption_words(clips, starts))
    longest = round(voiced + sd.tail(starts, voiced), 3)    # the most film the plan may ask for after the voice
    fixes = _fixes(d)
    done = fixes.setdefault("replanned", {})
    pending = {k: n for k, n in fixes["images"].items() if fixes["attempts"].get(k, 0) > done.get(k, 0)}
    if pending:
        done.update({k: fixes["attempts"][k] for k in pending})
        (d / "qa_fixes.json").write_text(json.dumps(fixes, ensure_ascii=False, indent=1), encoding="utf-8")
    notes = "".join(f"\n- {k}: {n}" for k, n in sorted(fixes["images"].items()))
    handle = str(channel().get("channel", {}).get("handle") or "")
    plan, _ = sd.design(item, script, _dossier(d), words, starts, longest, hook_text, handle,
                        saved=d / "scenes_design.json", notes=notes, kinds_off=_trial_kinds(item), voiced=voiced,
                        days=relative_day.judged(d))
    _no_trial_scene(item, plan)
    total = plan["duration"]                                # a short breath after the voice, then the film ends
    voice = np.pad(voice.astype(np.float32), (0, max(0, int(total * atlas_plan.SR) - len(voice))))
    (d / "scenes.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    picture = work / "picture.mp4"
    scenes_page.render(plan, work / "scenes", picture)
    (d / "shots.json").write_text(sd.shotlist(plan, script, starts).model_dump_json(indent=1), encoding="utf-8")
    (d / "atlas_shots.json").unlink(missing_ok=True)       # qa.py must not take review frames from atlas cue data
    mixed, report = sfx_v2.mix(voice, sd.cues(plan), total,
                               music_text=" ".join(str((item.get("data") or {}).get(k) or "")
                                                  for k in ("title", "working_title", "angle", "topic")),
                               music_seed=str(item["id"]))
    raw, mastered = work / "mix_raw.wav", work / "mix.wav"
    sfx_v2.write_wav(raw, mixed)
    lufs, peak = sfx_v2.master(raw, mastered)
    report.update(lufs=lufs, peak=peak, format="scenes")
    (d / "sound_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str),
                                         encoding="utf-8")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(picture), "-i", str(mastered), "-map", "0:v",
                    "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(d / "work" / "video.mp4")],
                   check=True)
    render.srt(clips, starts, d / "captions.srt")
    log.info("scenes %s: %d scenes, %.1f s, %.1f LUFS, peak %.1f", item["id"], len(plan["scenes"]), total, lufs, peak)
    return starts


LONG_FORMAT = "wide"     # the one place a long video's format is named: every piece plan is made in it and checked so


def _renderer() -> list[Path]:
    """The files that decide how a plan is drawn: a change to any of them draws every piece again."""
    from .media.scenes import page as scenes_page

    return [scenes_page.RUNTIME / "scenes.js", scenes_page.RUNTIME / "scenes.css", Path(scenes_page.__file__)]


def _drawn_from(plan: dict) -> str:
    """What a piece's picture was drawn from: its plan and the renderer's own files, byte for byte."""
    import hashlib

    from .agents.scene_designer import _sha

    return _sha(plan, [f.name + ":" + hashlib.sha256(f.read_bytes()).hexdigest() for f in _renderer()])


def _pieces_fit(pieces: list[dict]) -> float:
    """The film's length, once every piece is checked to last exactly its window: a piece shorter or longer than
    the time between its start and the next piece's would shift every piece after it against the sound. Fails
    loudly, naming the piece."""
    for p in pieces[:-1]:
        if abs(p["plan"]["duration"] - round(p["t1"] - p["t0"], 3)) > 0.0005:
            raise RuntimeError(f"piece {p['n']} lasts {p['plan']['duration']} s, and its window from {p['t0']} to "
                               f"{p['t1']} is {round(p['t1'] - p['t0'], 3)} s: the pieces after it would drift")
    total = round(pieces[-1]["t0"] + pieces[-1]["plan"]["duration"], 3)
    summed = round(sum(p["plan"]["duration"] for p in pieces), 3)
    if abs(total - summed) > 0.0005:
        raise RuntimeError(f"the film is {total} s, and its {len(pieces)} pieces add up to {summed} s")
    return total


def _piece_notes(images: dict, sub: Script) -> str:
    """The review's notes that one piece of a long video is given: those on its own script scenes, and any that are
    on no scene (the thumbnail's excepted). A note on another piece's scene does not send this one back."""
    ids = {str(sc.id) for sc in sub.scenes}
    return "".join(f"\n- {k}: {n}" for k, n in sorted(images.items())
                   if k in ids or (not str(k).isdigit() and k != "thumbnail"))


def _join(parts: list[Path], out: Path) -> Path:
    """The pieces' pictures joined end to end with the concat demuxer, the streams copied, never encoded again."""
    import subprocess

    listing = out.with_name(out.stem + "_parts.txt")
    listing.write_text("".join("file '" + p.resolve().as_posix().replace("'", "'\\''") + "'\n" for p in parts),
                       encoding="utf-8")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c",
                    "copy", str(out)], check=True)
    return out


def _seconds(path: Path) -> float:
    """The length of a video file, as its container gives it."""
    import subprocess

    said = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                          capture_output=True, text=True, check=True).stdout
    return float(said.strip())


def _scenes_long_video(item: dict, d: Path, script: Script, hook_text: str = "") -> list[float]:
    """Scene templates for a long video: narrator (with the chapter pauses) -> the scene designer, piece by piece
    (scene_designer.design_long) -> each piece drawn on its own -> the pictures joined -> SFX and music mix ->
    master -> mux. A piece whose picture is already drawn from the same plan is not drawn again, so a resumed run or
    a line voiced again redraws only what changed. Returns the scene starts in film time."""
    import subprocess

    import numpy as np

    from .agents import scene_designer as sd
    from .media import atlas_plan, sfx_v2
    from .media.scenes import page as scenes_page

    work = d / "work"
    work.mkdir(parents=True, exist_ok=True)
    vcfg = channel()["tts"].get("voxcpm", {})              # same rule as the atlas look: local GPU first
    deadline = datetime.fromisoformat(item["anchor_at"]) - timedelta(hours=float(vcfg.get("local_until_hours_before_slot", 5)))
    if item["id"].startswith("sample-"):                     # dry runs never wait for the local GPU
        deadline = now()
    clips = tts.synthesize(_voiced(script, d), d / "audio", item=item["id"], deadline=deadline, **_voice_who(item))
    _check_names(item, d)
    voice, starts, voiced, cards = atlas_plan.assemble(clips, script.scenes, "long_form")
    if _is_sample(item):                                     # heard even when a later step stops the sample
        sfx_v2.write_wav(d / "narration.wav", voice)
    words = sd.in_order(atlas_plan.caption_words(clips, starts))
    longest = round(voiced + sd.tail(starts, voiced), 3)    # the most film the last piece may ask for after the voice
    fixes = _fixes(d)
    done = fixes.setdefault("replanned", {})
    pending = {k: n for k, n in fixes["images"].items() if fixes["attempts"].get(k, 0) > done.get(k, 0)}
    if pending:
        done.update({k: fixes["attempts"][k] for k in pending})
        (d / "qa_fixes.json").write_text(json.dumps(fixes, ensure_ascii=False, indent=1), encoding="utf-8")
    handle = str(channel().get("channel", {}).get("handle") or "")
    pieces = sd.design_long(item, script, _dossier(d), words, starts, longest, cards, hook_text, handle, folder=d,
                            notes=lambda sub: _piece_notes(fixes["images"], sub), kinds_off=_trial_kinds(item),
                            voiced=voiced, days=relative_day.judged(d), form=LONG_FORMAT)
    for p in pieces:
        _no_trial_scene(item, p["plan"])
    total = _pieces_fit(pieces)
    voice = np.pad(voice.astype(np.float32), (0, max(0, int(total * atlas_plan.SR) - len(voice))))
    (d / "scenes.json").write_text(json.dumps({"pieces": [{"t0": p["t0"], "plan": p["plan"]} for p in pieces],
                                               "duration": total}, ensure_ascii=False, indent=1), encoding="utf-8")
    drawn = []
    for p in pieces:
        out = work / f"piece_{p['n']:02d}.mp4"
        mark, sha = out.with_suffix(".sha"), _drawn_from(p["plan"])
        if not (out.exists() and mark.exists() and mark.read_text(encoding="utf-8").strip() == sha):
            out.unlink(missing_ok=True)
            mark.unlink(missing_ok=True)
            scenes_page.render(p["plan"], work / f"piece_{p['n']:02d}", out)
            mark.write_text(sha, encoding="utf-8")
            log.info("scenes %s: piece %d drawn", item["id"], p["n"])
        drawn.append(out)
    picture = _join(drawn, work / "picture.mp4")
    want, got = round(sum(p["plan"]["duration"] for p in pieces), 3), _seconds(picture)
    if abs(got - want) > 1 / 60 + 1e-3:
        raise RuntimeError(f"the joined picture is {got:.3f} s, and its {len(pieces)} pieces add up to {want:.3f} s: "
                           "more than a frame apart, so picture and sound would drift")
    at = {sc.id: i for i, sc in enumerate(script.scenes)}
    shots, cues = [], []
    for p in pieces:
        own = [sc for sc in script.scenes if sc.id in set(p["scenes"])]
        mine = script.model_copy(update={"scenes": own})
        shots += sd.shotlist(p["plan"], mine, [round(starts[at[sc.id]] - p["t0"], 3) for sc in own]).shots
        if p["t0"]:                                          # a new piece opens on a new template: a swish there too
            cues.append({"k": "split", "t0": round(max(0.0, p["t0"] - 0.1), 3), "t1": round(p["t0"] + 0.2, 3)})
        cues += [{**c, "t0": round(c["t0"] + p["t0"], 3), "t1": round(c["t1"] + p["t0"], 3)}
                 for c in sd.cues(p["plan"])]
    cues.sort(key=lambda c: c["t0"])
    (d / "shots.json").write_text(ShotList(shots=shots).model_dump_json(indent=1), encoding="utf-8")
    (d / "atlas_shots.json").unlink(missing_ok=True)       # qa.py must not take review frames from atlas cue data
    mixed, report = sfx_v2.mix(voice, cues, total,
                               music_text=" ".join(str((item.get("data") or {}).get(k) or "")
                                                  for k in ("title", "working_title", "angle", "topic")),
                               music_seed=str(item["id"]))
    raw, mastered = work / "mix_raw.wav", work / "mix.wav"
    sfx_v2.write_wav(raw, mixed)
    lufs, peak = sfx_v2.master(raw, mastered)
    report.update(lufs=lufs, peak=peak, format="scenes")
    (d / "sound_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str),
                                         encoding="utf-8")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(picture), "-i", str(mastered), "-map", "0:v",
                    "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(d / "work" / "video.mp4")],
                   check=True)
    render.srt(clips, starts, d / "captions.srt")
    log.info("scenes %s: %d pieces (%d fallbacks), %.1f s, %.1f LUFS, peak %.1f", item["id"], len(pieces),
             sum(p["fallback"] for p in pieces), total, lufs, peak)
    return starts


def _hook_moment(saved: dict) -> float:
    """A second of a long video in the scene look when its hook card is fully shown: well into the first scene, after
    its prop has landed, and before the scene gives way."""
    first = saved["pieces"][0]
    s = first["plan"]["scenes"][0]
    t0, t1 = float(s["t0"]), float(s["t1"])
    t = max(t0 + 0.7 * (t1 - t0), float(s.get("prop_t", t0)) + 0.4)
    return round(first["t0"] + min(t, t1 - 0.1), 2)


def _build_scenes(item: dict, d: Path, script: Script, hook: HookReview) -> tuple[Path, list[float], Path | None, str]:
    video, starts_file = d / "video.mp4", d / "starts.json"
    long = item.get("kind") == "long_form"
    if not _film_ready(d):
        make = _scenes_long_video if long else _scenes_video
        _film_done(d, make(item, d, script, hook.on_screen_hook_text))
    starts = json.loads(starts_file.read_text())
    if not long:
        return video, starts, None, "(no custom thumbnail)"
    import subprocess

    plan = cached(d / "thumbnails.json", ThumbnailPlan, lambda: packaging.thumbnails(item, script))
    best = plan.concepts[0]
    art = d / "thumb_art.png"
    if not art.exists():                              # a frame of the finished film, with the hook card fully shown
        t = _hook_moment(json.loads((d / "scenes.json").read_text(encoding="utf-8")))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(t), "-i", str(video), "-frames:v", "1",
                        str(art)], check=True)
    thumb_path = d / "thumbnail.jpg"
    if not thumb_path.exists():
        compose.thumbnail(art, best.overlay_text, thumb_path)
    return video, starts, thumb_path, best.moment


AUDIO_EXTRA_ROUNDS = 2  # extra re-voice rounds when only the narration still has a major problem
MAX_IMAGE_ATTEMPTS = 1   # regenerate a failing shot once; if it fails again it is replaced (never sinks the video)


def _save_fixes(d: Path, report: ReviewReport) -> list[str]:
    """Record the review's corrections. Returns the image keys to regenerate (the rest were dropped)."""
    fixes = _fixes(d)
    regenerate = []
    for key, prompt in report.redo_images.items():
        fixes["attempts"][key] = fixes["attempts"].get(key, 0) + 1
        if fixes["attempts"][key] > MAX_IMAGE_ATTEMPTS and key != "thumbnail":
            if key not in fixes["drop"]:
                fixes["drop"].append(key)
            log.info("shot %s failed review %d times: replaced by a neighbouring illustration", key,
                     fixes["attempts"][key] - 1)
        else:
            fixes["images"][key] = prompt
            regenerate.append(key)
    fixes["audio"].update(_safe_respellings(d, report.redo_audio))
    (d / "qa_fixes.json").write_text(json.dumps(fixes, ensure_ascii=False, indent=1), encoding="utf-8")
    return regenerate


def _long_fixes(item: dict, report: ReviewReport) -> ReviewReport:
    """The corrections a fix round carries out. In a long video only the lines with a major problem are voiced again:
    the small ones never start a round there (see _reviewed), so they must not ride along and spend the day's voice
    requests."""
    if item.get("kind") != "long_form":
        return report
    return report.model_copy(update={"redo_audio": {k: v for k, v in report.redo_audio.items()
                                                    if k in set(report.major_scenes)}})


def _voice_room(item: dict, report: ReviewReport) -> None:
    """A long video's fix round starts only when the day's voice requests cover every line it voices again. Raises
    RoundDeferred before anything is touched; reads the ledger and reserves nothing (the voice step does that)."""
    if item.get("kind") != "long_form" or not report.redo_audio:
        return
    if (channel().get("tts", {}) or {}).get("provider", "voxcpm") != "gemini":
        return
    from .media import tts_gemini, voice_requests, voice_units
    ledger = voice_requests.from_config()
    if ledger is None:                                 # a machine that does not count: nothing to ask
        return
    takes, ids = max(1, int(tts_gemini._cfg().get("takes", tts_gemini.TAKES))), {int(k) for k in report.redo_audio}
    # lines next to each other may be voiced as one merged take first, and singly when that take cannot be cut
    beside = sum(1 for i in ids if {i - 1, i + 1} & ids) if voice_units.on("long_form") else 0
    need = (len(ids) + beside) * takes
    try:
        n = ledger.room(voice_requests.who(item["id"], **_voice_who(item)), datetime.now(timezone.utc))
    except voice_requests.LedgerError as e:
        raise RoundDeferred(f"{item['id']}: the next fix round waits: the voice request ledger cannot be read ({e})") from e
    need = min(need, n["limit"] - n["set_aside"])      # more than any day holds: a full day is enough to start
    if n["exhausted"] or need > n["left"]:
        raise RoundDeferred(f"{item['id']}: the next fix round waits for the voice: it needs up to {need} requests and "
                            f"{0 if n['exhausted'] else n['left']} are left today (the day ends {n['ends']})")


def _apply_video_fixes(d: Path, report: ReviewReport) -> None:
    film, ready = _film(d), _film_ready(d)
    for key in _save_fixes(d, report):
        if key == "thumbnail":
            for t in ("thumb_art.png", "thumbnail.jpg"):
                _refuse(d, film, t)
            shutil.rmtree(d / "work_thumb", ignore_errors=True)
    for key in report.redo_audio:
        _refuse(d, film, f"audio/{int(key):03d}.mp3")
        (d / "audio" / f"{int(key):03d}.json").unlink(missing_ok=True)
    film["asked"] += 1                                 # one more round carried out: the film before it is kept, not used
    if any(k != "thumbnail" for k in report.redo_images) or report.redo_audio:
        for f in (d / "mixed.json", d / "mixed_approved.txt"):
            f.unlink(missing_ok=True)
        shutil.rmtree(d / "work", ignore_errors=True)
    elif ready:                                        # only the thumbnail: the film itself is as asked
        film["built"] = film["asked"]
    _save_film(d, film)


def _reviewed(item: dict, d: Path, build: Callable[[], T], review: Callable[[T], ReviewReport],
              fix: Callable[[ReviewReport], None]) -> tuple[T, ReviewReport | None] | None:
    """Build → review → fix, up to max_fix_rounds. Returns (build result, final report), or None if skipped."""
    rounds = qa.cfg().get("max_fix_rounds", 2) if qa.enabled() else 0
    history: list[ReviewReport] = []

    def repeated_major() -> bool:          # balanced: a one-off narration flag never blocks
        return len(history) >= 2 and bool(set(history[-2].major_scenes) & set(history[-1].major_scenes))

    def timed(name: str) -> tuple[T, ReviewReport]:
        t0 = time.monotonic()
        b = build()
        film, sha = _film(d), _sha(d / "video.mp4") if (d / "video.mp4").exists() else ""
        # a saved review counts only for the film it judged; one from before `seen` only while nothing was fixed
        if sha and film["seen"].get(name, "" if film["asked"] else sha) != sha:
            (d / name).unlink(missing_ok=True)
        r = cached(d / name, ReviewReport, lambda: qa.safe(review, b))
        if sha:
            _save_film(d, _film(d) | {"seen": _film(d)["seen"] | {name: sha}})
        _round_secs(d, time.monotonic() - t0)
        return b, r

    def no_time(report: ReviewReport) -> bool:
        """True (accept with notes) when only minor narration notes are left; raises when a real problem is left."""
        if _fits(d):
            return False
        left = f"{_time_left() / 60:.0f} min left, a round takes {_round_secs(d) / 60:.0f} min"
        if not report.redo_images and not report.major_audio:
            log.info("review %s: accepted with minor notes; no time for another round (%s)", item["id"], left)
            return True
        raise RoundDeferred(f"{item['id']}: the next fix round resumes on the next run ({left})")

    def fixed_before(n: int) -> ReviewReport | None:
        """The saved review of round `n` when an earlier run already carried out its corrections: the film has moved
        on, so that round is neither built, reviewed nor fixed a second time."""
        f = d / f"qa_r{n}.json"
        if _film(d)["asked"] <= n or not f.exists():
            return None
        old = ReviewReport.model_validate_json(f.read_text(encoding="utf-8"))
        return None if old.passed else old             # it passed: what came after it was only the polish pass

    built = None
    for rnd in range(rounds + 1):
        if not qa.enabled():
            return build(), None
        if old := fixed_before(rnd):
            history.append(old)
            report = old
            continue
        built, report = timed(f"qa_r{rnd}.json")
        history.append(report)
        log.info("review r%d %s: %s", rnd, item["id"], report.summary)
        if report.passed:
            return _polish(item, d, build, review, fix, built, report)
        if rnd < rounds:
            if item["kind"] == "long_form" and not report.redo_images and not report.major_audio:
                log.info("review %s: accepted with minor narration notes (not worth a long-form rebuild)", item["id"])
                return built, report
            if no_time(report):
                return built, report
            fix(report)
    extra = rnd
    while repeated_major() and not report.redo_images and extra < rounds + AUDIO_EXTRA_ROUNDS:
        extra += 1                         # visuals are fine; the same line keeps failing: another take
        if not fixed_before(extra - 1):
            no_time(report)                # a major problem never gets accepted for lack of time: it raises
            fix(report)
        elif old := fixed_before(extra):
            history.append(old)
            report = old
            continue
        built, report = timed(f"qa_r{extra}.json")
        history.append(report)
        log.info("review r%d (voice only) %s: %s", extra, item["id"], report.summary)
        if report.passed:
            return built, report
    if not report.redo_images and not repeated_major():
        log.info("review %s: accepted with notes after %d rounds (no repeated narration problem)", item["id"], rounds)
        return built, report
    problems = "; ".join(report.warnings[:6])
    db.set_status(item["id"], "skipped", f"failed review after {rounds} fix rounds: {problems}"[:2000])
    notify.send(f"⛔ {item['id']} skipped by the review team after {rounds} fix rounds:\n{problems}")
    return None


def _polish(item: dict, d: Path, build: Callable[[], T], review: Callable[[T], ReviewReport],
            fix: Callable[[ReviewReport], None], built: T, report: ReviewReport) -> tuple[T, ReviewReport]:
    """A piece that passed but looks ordinary (appeal below `min_appeal`) gets one improvement pass on the frames
    the reviewers had notes on. The pass is kept only if it still passes review; appeal never blocks a post."""
    cfg = qa.cfg()
    if not report.improve or not report.appeal or report.appeal >= cfg.get("min_appeal", 7) \
            or (d / "qa_polish.json").exists():
        return built, report
    if not _fits(d):                                  # polish is optional: never at the cost of the job limit
        log.info("polish %s: skipped, no time for another round", item["id"])
        return built, report
    targets = dict(sorted(report.improve.items(), key=lambda kv: -len(kv[1]))[:cfg.get("polish_max_frames", 5)])
    log.info("polish %s: appeal %d/10, improving %s", item["id"], report.appeal, sorted(targets))
    snapshot = _snapshot(d)                           # the reviewed version, restored if the pass goes wrong
    try:
        fix(report.model_copy(update={"redo_images": targets, "redo_audio": {}}))
        polished = build()
        after = cached(d / "qa_polish.json", ReviewReport, lambda: qa.safe(review, polished))
    except UsageLimitError:
        _restore(d, snapshot)
        raise
    except Exception:
        log.exception("polish pass failed; posting the reviewed version")
        _restore(d, snapshot)
        return built, report
    keep = after.passed and after.appeal >= report.appeal
    log.info("polish %s: appeal %d -> %d/10, %s", item["id"], report.appeal, after.appeal,
             "kept" if keep else "reverted to the reviewed version")
    if keep:
        if (d / "video.mp4").exists():                 # the reviews on file stand for the polished film from here on
            film = _film(d)
            _save_film(d, film | {"seen": dict.fromkeys(film["seen"], _sha(d / "video.mp4"))})
        shutil.rmtree(snapshot, ignore_errors=True)
        return polished, after
    _restore(d, snapshot)
    return built, report


POLISH_SKIP = ("work", "work_thumb", "qa_frames", "critic", "audio")   # big or unchanged by a polish pass


def _snapshot(d: Path) -> Path:
    snap = d.parent / f"{d.name}.prepolish"
    shutil.rmtree(snap, ignore_errors=True)
    shutil.copytree(d, snap, ignore=lambda folder, names: [n for n in names if Path(folder) == d and
                                                           (n in POLISH_SKIP or n.startswith("work_"))])
    return snap


def _restore(d: Path, snap: Path) -> None:
    """Put the snapshot's files back (the polish pass's replacements are overwritten)."""
    for src in snap.rglob("*"):
        if src.is_file():
            dst = d / src.relative_to(snap)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    if not (snap / FILM).exists():                     # the reviewed film had no correction asked for yet
        _save_film(d, {})
    shutil.rmtree(snap, ignore_errors=True)


def _qa_note(report: ReviewReport | None) -> dict:
    if not report:
        return {}
    return {"qa": {"summary": report.summary, "appeal": report.appeal, "hook_frame": report.hook_frame,
                   "warnings": report.warnings[:10]}}


def _produce_video(item: dict, d: Path, dossier: str) -> None:
    kind = item["kind"]
    result = _script(item, d, dossier)
    if not result:
        return
    script, hook = result
    fc = cached(d / "factcheck.json", FactCheck,
                lambda: writers.fact_check(script, dossier, kind, hook.on_screen_hook_text))
    if not _gate(item, fc):
        return
    if fc.on_screen_hook_text.strip():                                     # the checked version goes on screen
        hook = hook.model_copy(update={"on_screen_hook_text": fc.on_screen_hook_text.strip()})
    script = cached(d / "narration.json", Script, lambda: writers.narration_edit(fc.script))  # read-aloud safe
    # the fact check and the narration edit rewrite after the writer's rounds: what is voiced is checked once more
    if relative_day.judged(d) and (days := relative_day.script_problems(script, hook.on_screen_hook_text)):
        raise ValueError(f"relative day words in the final narration: {'; '.join(days)}"[:1500])

    def review(built) -> ReviewReport:
        video, starts, thumb, _ = built
        shots = ShotList.model_validate_json((d / "shots.json").read_text(encoding="utf-8"))
        dropped = {int(k) for k in _fixes(d)["drop"] if k.isdigit()}
        reused = {s.scene_id for s in shots.shots
                  if s.scene_id in dropped or (s.kind == "reuse" and s.reuse_of_scene in dropped)}
        return qa.review_video(kind, d, _voiced_script(script, d), shots, starts, video, thumb,
                               hook.on_screen_hook_text, reused)

    def fix(report: ReviewReport) -> None:
        report = _long_fixes(item, report)
        _voice_room(item, report)
        _apply_video_fixes(d, report)

    done = _reviewed(item, d, lambda: _build_video(item, d, script, hook), review, fix)
    if not done:
        return
    (video, starts, thumb_path, thumb_moment), report = done
    titles = cached(d / "titles.json", TitlePlan, lambda: packaging.titles(item, script, thumb_moment))
    chapters = render.chapters(script.scenes, starts) if kind == "long_form" else []
    cached(d / "seo.json", SeoPack, lambda: packaging.seo(item, script, titles.primary, chapters))
    titles = _check_packaging(item, d, script, titles, thumb_path)

    _schedule(item, title=titles.primary, video=str(video), thumbnail=str(thumb_path or ""), **_qa_note(report))


def _packaging_sha(d: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    for name in ("titles.json", "seo.json", "thumbnails.json"):
        f = d / name
        h.update(f.read_bytes() if f.exists() else b"-")
    return h.hexdigest()


def _packaging_checked(d: Path) -> bool:
    """True when packaging_check.json covers exactly the titles, captions and thumbnail text on disk now."""
    try:
        return json.loads((d / "packaging_check.json").read_text(encoding="utf-8")).get("sha") == _packaging_sha(d)
    except (OSError, ValueError):
        return False


def _check_packaging(item: dict, d: Path, script: Script, titles: TitlePlan, thumb_path: Path | None) -> TitlePlan:
    """Packaging Legal & Fact Check: writes its corrections into titles.json, seo.json and the thumbnail, then a
    marker holding a hash of what it checked (any later change to those files means a new check)."""
    if _packaging_checked(d):
        return titles
    plan_file = d / "thumbnails.json"
    plan = ThumbnailPlan.model_validate_json(plan_file.read_text(encoding="utf-8")) if plan_file.exists() else None
    overlay = plan.concepts[0].overlay_text if plan and plan.concepts else ""
    pack = SeoPack.model_validate_json((d / "seo.json").read_text(encoding="utf-8"))
    checked = packaging.check_packaging(script, _dossier(d), overlay, titles, pack, days=relative_day.judged(d))
    if thumb_path and (checked.thumbnail_text != overlay or not thumb_path.exists()):
        art = d / "thumb_art.png"                   # redrawn before anything is saved, so a failure redoes it
        if not art.exists():
            raise FileNotFoundError(f"{art}: cannot redraw the thumbnail with the checked text")
        compose.thumbnail(art, checked.thumbnail_text, thumb_path)
    titles = titles.model_copy(update={"primary": checked.title, "alternates": checked.alternates})
    (d / "titles.json").write_text(titles.model_dump_json(indent=2), encoding="utf-8")
    (d / "seo.json").write_text(checked.seo.model_dump_json(indent=2), encoding="utf-8")
    if plan and plan.concepts:
        plan.concepts[0].overlay_text = checked.thumbnail_text
        plan_file.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    (d / "packaging_check.json").write_text(json.dumps({"sha": _packaging_sha(d), "issues": checked.issues},
                                                       ensure_ascii=False, indent=1), encoding="utf-8")
    if checked.issues:
        log.info("packaging check %s: %s", item["id"], "; ".join(checked.issues)[:600])
    return titles


def _ensure_packaging_checked(item: dict, d: Path) -> None:
    """Publish-time gate: a piece made before the check existed, or whose packaging changed since, is checked
    now (or the post fails, and nothing goes out)."""
    if not (d / "seo.json").exists() or _packaging_checked(d):
        return
    if (d / "narration.json").exists():
        script = Script.model_validate_json((d / "narration.json").read_text(encoding="utf-8"))
    else:
        script = FactCheck.model_validate_json((d / "factcheck.json").read_text(encoding="utf-8")).script
    tf = d / "titles.json"
    title = item["data"].get("title") or ""
    titles = TitlePlan.model_validate_json(tf.read_text(encoding="utf-8")) if tf.exists() else \
        TitlePlan(options=[], primary=title, alternates=[])
    if title and title != titles.primary:            # the booked title is the one that would be posted
        titles = titles.model_copy(update={"primary": title})
    thumb = item["data"].get("thumbnail")
    titles = _check_packaging(item, d, script, titles, media(thumb) if thumb else None)
    if titles.primary != title:
        db.set_status(item["id"], item["status"], item.get("error") or "", title=titles.primary)


PLATFORM_LABEL = {"youtube": "YouTube", "youtube_shorts": "YT Shorts", "instagram_reel": "IG Reel",
                  "instagram_carousel": "IG Carousel", "facebook_reel": "FB Reel", "facebook_post": "FB Post", "facebook_video": "FB Video",
                  "tiktok": "TikTok", "tiktok_carousel": "TikTok Photos", "threads_carousel": "Threads"}


def _schedule(item: dict, **artifacts) -> None:
    from . import archive

    if item["data"].get("sample"):                # `tfs sample`: finished, but never queued for posting
        db.set_status(item["id"], "sample", **artifacts)
        return
    try:                                          # the schedule may have changed since this piece was planned
        platforms = {p: db.iso(t) for p, t in slots.unit_by_id(item["id"]).platforms.items()}
        item["data"]["platforms"] = platforms
        artifacts["platforms"] = platforms
    except (StopIteration, ValueError):
        platforms = item["data"]["platforms"]
    if item["data"].pop("post_at", None):         # a held piece re-made after its slot (`tfs names`): post on finish
        platforms = {p: db.iso(now()) for p in platforms}
        item["data"]["platforms"] = platforms
        artifacts["platforms"] = platforms
        artifacts["post_at"] = None               # used once: a later re-queue keeps to its own slots
    for platform, slot in platforms.items():
        if _connected(platform):
            db.queue_post(item["id"], platform, slot)
        else:
            log.info("%s: %s isn't connected yet; not queued", item["id"], platform)
    db.set_status(item["id"], "scheduled", **artifacts)
    log.info("scheduled %s", item["id"])
    _notify_ready(db.get_item(item["id"]))
    archive.archive_item(db.get_item(item["id"]))  # permanent copy in B2 (never blocks posting)
    from . import render_archive                  # final render in the shared studio archive (never blocks posting)
    render_archive.archive_item(db.get_item(item["id"]))


def _connected(platform: str) -> bool:
    """Platforms added before their account is connected are skipped instead of failing every day."""
    if platform == "threads_carousel":
        return bool(env("THREADS_ACCESS_TOKEN") or (data_dir() / "threads_token.json").exists())
    return True


NAME_GAP = 26.0        # MFCC-DTW distance between two readings of one name (2026-11-29, one measured case: good
                       # against good-context retakes 15.7 to 17.7, the wrong "SM Nuvali" 30.4). Report only for now.


def _check_names(item: dict, d: Path) -> None:
    """Same name, same sound: every name read more than once is measured (names_check.json); readings further apart
    than NAME_GAP are logged and named in the Ready message so a person listens there. Never blocks."""
    from . import name_check
    from .name_fix import _scenes
    try:
        rows = name_check.check(_scenes(d), max_distance=NAME_GAP)
    except Exception:                                  # a measuring problem never stops a piece
        log.exception("name check failed for %s", item["id"])
        return
    for r in rows:
        r.pop("_audio", None)
    (d / "names_check.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    flagged = [f"{r['name']} (scenes {', '.join(str(x['scene']) for x in r['readings'])}, {r['worst']:.0f})"
               for r in rows if r["flag"]]
    from .media import tts_voxcpm as vx
    for sid, _, words in _scenes(d):                   # spoken-layer phrases: a person listens there too
        line = " ".join(w for w, _, _ in words)
        meta = json.loads((d / "audio" / f"{sid:03d}.json").read_text(encoding="utf-8"))
        for phrase in vx.listen_points(line):
            flagged.append(f"{phrase} (scene {sid}" + (f", {meta['heard_rule']})" if meta.get("heard_rule") else ")"))
    if flagged:
        log.warning("%s: names read differently: %s", item["id"], "; ".join(flagged))
    current = db.get_item(item["id"])
    if current:
        db.set_status(item["id"], current["status"], current.get("error") or "", names_flagged=flagged)
    item.setdefault("data", {})["names_flagged"] = flagged


def _amounts_to_check(item: dict) -> list[str]:
    """Money ranges voiced with a scale word only at the end, for the Ready message. Never blocks."""
    try:
        d = item_dir(item["id"])
        f = d / "narration.json"
        if not f.exists():
            return []
        script = Script.model_validate_json(f.read_text(encoding="utf-8"))
        return [f"scene {s.id} {p.rsplit(': ', 1)[0]}" for s in _voiced(script, d) for p in range_problems(s.text)]
    except Exception:                                  # a checking problem never stops the message
        log.exception("amount check failed for %s", item["id"])
        return []


def _notify_ready(item: dict) -> None:
    """Telegram: the finished post itself (thumbnail / video / slides) + where and when it goes out."""
    data = item["data"]
    when = "\n".join(f"• {PLATFORM_LABEL.get(p, p)} — {datetime.fromisoformat(t).strftime('%a %d %b, %H:%M')} PHT"
                     for p, t in sorted(data["platforms"].items(), key=lambda kv: kv[1]))
    caption = f"✅ Ready: {data.get('title') or data.get('working_title')}\n{item['kind'].replace('_', ' ')}\n{when}"
    amounts = _amounts_to_check(item)                  # these come first: Telegram cuts captions at 1,024 characters
    notes = [w for w in (data.get("qa") or {}).get("warnings", []) if w.startswith("voice")][:3]
    if amounts:
        caption += "\n💰 Amounts missing a scale word, check: " + "; ".join(amounts)[:200]
    if amounts or notes:
        caption += f"\nTo pull this post: GitHub → Actions → hold → item {item['id']}"
    if data.get("names_flagged"):
        caption += "\n👂 Names read differently, listen: " + "; ".join(data["names_flagged"])[:300]
    if data.get("qa"):
        caption += f"\n🔎 Review: {data['qa']['summary'][:300]}"
        if notes:
            caption += "\n⚠️ Notes:\n• " + "\n• ".join(n[:160] for n in notes)
    if item["kind"] == "carousel":
        notify.send_photos([media(p) for p in data.get("slides", [])], caption)
    elif item["kind"] == "vertical":
        notify.send_video(media(data["video"]), caption)
    else:
        thumb = media(data["thumbnail"]) if data.get("thumbnail") else None
        notify.send_photos([thumb] if thumb else [], caption)


def _post_link(platform: str, remote_id: str) -> str:
    if platform in ("youtube", "youtube_shorts"):
        return f"https://youtu.be/{remote_id}"
    if platform in ("facebook_reel", "facebook_post", "facebook_video"):
        return f"https://www.facebook.com/{remote_id}"
    if platform in ("instagram_reel", "instagram_carousel"):
        return "https://www.instagram.com/thefilipinostandard/"
    if platform == "threads_carousel":
        from .publish import threads
        return threads.permalink(remote_id) or "https://www.threads.com/@thefilipinostandard"
    return ""


def _notify_live(post: dict, remote_id: str) -> None:
    item = db.get_item(post["item_id"])
    title = item["data"].get("title") or item["data"].get("working_title", "")
    notify.send(f"🟢 Live on {PLATFORM_LABEL.get(post['platform'], post['platform'])}: {title}\n"
                f"{_post_link(post['platform'], remote_id)}")


def _alert_once(key: str, text: str, hours: int = 6) -> None:
    """Telegram alert at most once per `hours` for the same kind of problem (marker file travels with the state)."""
    marker = data_dir() / f"alert_{key}.txt"
    if marker.exists() and now() - datetime.fromisoformat(marker.read_text().strip()) < timedelta(hours=hours):
        return
    notify.send(text)
    marker.write_text(now().isoformat(timespec="seconds"))


def _is_sample(item: dict) -> bool:
    """A `tfs sample` piece: its id AND the marker `_schedule` checks before booking. Either one alone is not enough."""
    return item["id"].startswith("sample-") and (item.get("data") or {}).get("sample") is True


TRIAL_KINDS = ("map", "graph")       # scene templates on trial, whatever the settings say or leave out


def _trial_kinds(item: dict) -> list[str]:
    """The scene templates this item may not use: the ones still on trial, for anything that will be posted. Only a
    sample may show them. The list is TRIAL_KINDS plus whatever `video.scenes_trial_kinds` names, so a setting that
    is missing, empty or mistyped can only add to it. The setting may be a list of names or one text with commas;
    names are read in small letters without spaces round them, and anything that is not a name is left out."""
    if _is_sample(item):
        return []
    settings = channel()
    video = settings.get("video") if isinstance(settings, dict) else None
    listed = video.get("scenes_trial_kinds") if isinstance(video, dict) else None
    if isinstance(listed, str):
        listed = listed.split(",")
    out = list(TRIAL_KINDS)
    for name in listed if isinstance(listed, (list, tuple, set, frozenset)) else ():
        name = name.strip().lower() if isinstance(name, str) else ""
        if name and name not in out:
            out.append(name)
    return out


def _no_trial_scene(item: dict, plan: dict) -> None:
    """A second gate, after the designer's own: a plan for anything that will be posted is never drawn when one of
    its scenes uses a template on trial, however the plan came to hold it."""
    held = [k for k in _trial_kinds(item) if any(s.get("kind") == k for s in plan.get("scenes") or [])]
    if held:
        from .agents.scene_designer import DesignError
        raise DesignError(f"{item['id']}: the plan uses a scene template that is still on trial",
                          [f"the `{k}` template is switched off for this Short and may not be used" for k in held])


WAITS = "waits.txt"             # beside a waiting item: why its last run stopped. The item itself is left as it is


def _note_wait(d: Path, why: Exception) -> None:
    try:
        (d / WAITS).write_text(str(why)[:600], encoding="utf-8")
    except OSError:
        log.warning("%s: could not write down why it waits", d.name)


def produce(item_id: str) -> bool:
    """Returns False when the item is waiting (local narration, paused kind), so the run moves on to the next one."""
    item = db.get_item(item_id)
    # a sample is never booked (_schedule), so a new format can be tried while its kind is paused
    if item["kind"] in paused_kinds() and not _is_sample(item):
        log.info("%s: %s production is paused; left as it is", item_id, item["kind"])
        return False
    d = item_dir(item_id)
    if (d / WAITS).exists():                          # an old reason never outlives this run
        (d / WAITS).write_text("", encoding="utf-8")
    try:
        dossier = cached_text(d / "dossier.md", lambda: writers.research(item))
        if item["kind"] == "carousel":                # no style v2 carousel design yet (paused_kinds covers this)
            log.info("%s: carousels have no style v2 design yet; left as it is", item_id)
            return False
        _produce_video(item, d, dossier)
    except VoiceDeferred as e:                       # the local GPU worker has the narration; try again next run
        _note_wait(d, e)
        log.info("waiting for narration: %s", e)
        from .media.tts import VoiceQuotaWait, VoiceRateLimited
        if isinstance(e, VoiceQuotaWait):            # the day's requests do not cover it: its own alert, with numbers
            if _voice_who(item)["sample"]:
                log.warning("%s: a sample waits for voice requests; no alert is sent (%s)", item_id, e)
            else:
                key = "voice_quota_short" if item.get("kind") == "vertical" else "voice_quota"   # one never hides the other
                _alert_once(key, f"Voice requests: {str(e)[:600]}. No request was wasted; it is retried "
                            "every run and no other voice is used.")
        elif isinstance(e, VoiceRateLimited):        # the owner hears once that a Short is waiting for its voice
            _alert_once("voice_limit", f"\u23f8\ufe0f {item_id}: the narrator voice is rate-limited. The piece waits "
                        "for it and is retried every run; no other voice is used.")
        return False
    except RoundDeferred as e:                       # the work so far is saved with the item; the next run goes on
        log.warning("%s", e)
        _note_wait(d, e)
        return False
    except UsageLimitError as e:
        _note_wait(d, e)
        log.warning("usage limit reached; %s will retry on the next run (%s)", item_id, e)
        _alert_once("limit", f"⏸️ Production paused: {str(e)[:300]}\n"
                    "Items are kept and retried every run; nothing broken is posted. "
                    "Top up / upgrade and it resumes by itself.")
    except Exception as e:
        log.exception("production failed for %s", item_id)
        again = (db.get_item(item_id) or {}).get("data", {}).get("look_retries", 0)
        if isinstance(e, SceneFault) and _scenes_only(item) and again < 1:
            # no other look stands in now, so a one-off fault (browser, encoder, a model hiccup) gets one more go
            db.set_status(item_id, item["status"], str(e)[:2000], look_retries=again + 1)
            notify.send(f"\u26a0\ufe0f {item_id}: the scene look hit a fault ({type(e).__name__}); one retry on the next run")
            return True
        db.set_status(item_id, "failed", str(e)[:2000])
        notify.send(f"❌ Production failed: {item_id}: {e}")
    return True


# ---------------------------------------------------------------- publishing
def _provider(platform: str) -> str:
    cfg = channel()["publishing"]
    return cfg.get("overrides", {}).get(platform, cfg["provider"])


def _due(post: dict) -> bool:
    if _provider(post["platform"]) == "postforme":
        return True                       # submitted right away; Post for Me releases it at scheduled_at
    if post["platform"] in ("youtube", "youtube_shorts"):
        return True                       # uploaded right away, YouTube itself releases it at publishAt
    return datetime.fromisoformat(post["slot_at"]) <= now()


def _publish_one(post: dict) -> tuple[str, str]:
    """Returns (status, remote_id). `submitted` = accepted by Post for Me, confirmed later by reconcile()."""
    item = db.get_item(post["item_id"])
    d = item_dir(item["id"])
    _ensure_packaging_checked(item, d)
    item = db.get_item(post["item_id"])
    data = item["data"]
    from .publish import limits
    from .publish.limits import enforce_seo
    seo = enforce_seo(SeoPack.model_validate_json((d / "seo.json").read_text(encoding="utf-8")))
    slot = datetime.fromisoformat(post["slot_at"])
    video = media(data["video"]) if data.get("video") else None
    slides = [media(p) for p in data.get("slides", [])]
    platform = post["platform"]
    caption = {"youtube": seo.youtube_description, "youtube_shorts": seo.youtube_description,
               "instagram_reel": seo.instagram_caption, "instagram_carousel": seo.instagram_caption,
               "facebook_reel": seo.facebook_caption, "facebook_post": seo.facebook_caption,
               "facebook_video": seo.facebook_caption,
               "tiktok": seo.tiktok_caption, "tiktok_carousel": seo.tiktok_caption,
               "threads_carousel": limits.threads_text(seo.instagram_caption)}[platform]
    title = (data["title"] if platform in ("youtube", "facebook_video") else limits.tiktok_photo_title(data.get("title") or "")
             if platform == "tiktok_carousel" else seo.shorts_title)

    if _provider(platform) == "postforme":
        from .publish import postforme
        files = slides if platform in ("instagram_carousel", "facebook_post", "tiktok_carousel") else [video]
        thumb = media(data["thumbnail"]) if platform == "youtube" and data.get("thumbnail") else None
        pid = postforme.create_post(platform, caption, files, slot, title=title, description=caption,
                                    tags=seo.tags, thumbnail=thumb, external_id=f"{item['id']}:{platform}")
        return "submitted", pid

    from .publish import meta, tiktok, youtube
    match platform:
        case "youtube" | "youtube_shorts":
            thumb = media(data["thumbnail"]) if data.get("thumbnail") else None
            # "submitted" until reconcile() confirms YouTube actually made it public at the slot
            vid = youtube.upload(video, title, caption, seo.tags, slot, thumb)
            from .publish import youtube_playlists      # never raises; a failed playlist add leaves the upload alone
            youtube_playlists.add_for(vid, "long_form" if platform == "youtube" else "vertical", data.get("pillar"))
            return "submitted", vid
        case "instagram_reel":
            return "published", meta.ig_reel(video, caption)
        case "facebook_reel":
            return "published", meta.fb_reel(video, caption)
        case "facebook_video":
            return "published", meta.fb_video(video, title, caption)
        case "tiktok":
            return "published", tiktok.post_video(video, caption)
        case "instagram_carousel":
            return "published", meta.ig_carousel(slides, caption)
        case "facebook_post":
            return "published", meta.fb_photos(slides, caption)
        case "threads_carousel":
            from .publish import threads
            return "published", threads.carousel(slides, caption)
    raise ValueError(f"unknown platform {platform}")


def _confirm_youtube(post: dict, late: timedelta) -> None:
    """A direct upload is only 'published' once YouTube reports it public. If it's still private well after
    its publishAt, YouTube has most likely locked it (unaudited API project) — alert instead of assuming."""
    from .publish import youtube

    status = youtube.video_status(post["remote_id"])
    if status.get("privacyStatus") == "public":
        db.finish_post(post["id"], "published", post["remote_id"])
        _notify_live(post, post["remote_id"])
    elif late > timedelta(hours=2):
        db.finish_post(post["id"], "failed", post["remote_id"], f"still {status.get('privacyStatus')} after slot")
        notify.send(f"⚠️ YouTube video {post['remote_id']} ({post['item_id']}) is still "
                    f"{status.get('privacyStatus')} 2h after its slot — check YouTube Studio for a 'Locked' notice. "
                    f"If YouTube is locking API uploads, set publishing.overrides.youtube: postforme.")


def reconcile() -> None:
    """Confirm posts whose slot has passed; record the platform's own id for analytics."""
    from .publish import postforme

    for post in db.posts_with_status("submitted"):
        late = now() - datetime.fromisoformat(post["slot_at"])
        if late < timedelta(minutes=20):
            continue
        if _provider(post["platform"]) == "direct" and post["platform"].startswith("youtube"):
            _confirm_youtube(post, late)
            continue
        res = postforme.results(post["remote_id"], post["platform"])
        if not res:
            if late > timedelta(hours=3):
                db.finish_post(post["id"], "failed", post["remote_id"], "no result from Post for Me after 3h")
                notify.send(f"❌ {post['item_id']} → {post['platform']}: no result from Post for Me")
            continue
        r = res[0]
        if r.get("success"):
            live_id = (r.get("platform_data") or {}).get("id") or post["remote_id"]
            db.finish_post(post["id"], "published", live_id)
            _notify_live(post, live_id)
        else:
            db.finish_post(post["id"], "failed", post["remote_id"], str(r.get("error")))
            notify.send(f"❌ Publish failed: {post['item_id']} → {post['platform']}: {r.get('error')}\n"
                        f"Retry: GitHub → Actions → retry → {post['id']}")


def publish_due() -> int:
    with _publishing:
        return _publish_due()


def _publish_due() -> int:
    done = 0
    for post in db.queued_posts():
        if not _due(post):
            continue
        held = db.get_item(post["item_id"])
        out = any(o["status"] in ("submitted", "published") for o in db.posts_for_item(post["item_id"]))
        # a Short already out on one platform goes to the rest too (owner, 2026-12-16): never half a release
        if held and _scenes_only(held) and _look(held["id"]) not in _short_looks() and not out:
            db.finish_post(post["id"], "skipped", error="not in a look Shorts post in")
            log.warning("%s: %s not posted, it is not in a look Shorts post in", post["item_id"], post["platform"])
            _alert_once(f"look_{post['item_id']}", f"\u23ed\ufe0f {post['item_id']}: not posted, it is not in a look "
                        f"Shorts post in ({', '.join(_short_looks())}).", hours=48)
            continue
        if now() - datetime.fromisoformat(post["slot_at"]) > timedelta(hours=6):
            db.finish_post(post["id"], "skipped", error="missed slot by >6h")
            continue
        try:
            status, remote_id = _publish_one(post)
            db.finish_post(post["id"], status, remote_id)
            if status == "published":
                _notify_live(post, remote_id)
            done += 1
            log.info("%s %s → %s (%s)", status, post["item_id"], post["platform"], remote_id)
        except Exception as e:
            log.exception("publish failed")
            db.finish_post(post["id"], "failed", error=str(e))
            notify.send(f"❌ Publish failed: {post['item_id']} → {post['platform']}: {e}\n"
                        f"Retry: GitHub → Actions → retry → {post['id']}")
    try:
        reconcile()
    except Exception:
        log.exception("reconcile failed")
    return done


# ---------------------------------------------------------------- scheduler tick
def plan_upcoming() -> list[str]:
    if not slots.is_live():                          # schedule master switch (config/schedule.yaml `live`)
        return []
    horizon = now() + timedelta(hours=schedule()["production_lead_hours"] + 2)
    today = now().date()
    units = [u for day in (today, today + timedelta(days=1)) for u in slots.day_units(day)
             if now() < u.anchor <= horizon and not db.get_item(u.id)]
    return editor.plan(units, owner_topics=True) if units else []


def expire_stale() -> None:
    for item in db.items_with_status("planned", "awaiting_approval", "failed"):
        if datetime.fromisoformat(item["anchor_at"]) <= now():
            db.set_status(item["id"], "skipped", item.get("error") or "not ready by first slot", expired=True)
            notify.send(f"⏭️ {item['id']} skipped — not ready by {item['anchor_at']}.")


def producing_enabled() -> bool:
    """True when at least one producing kind is on (schedule `live` and a kind not in `paused`). The trend scout and
    the creative director only feed those kinds, so while all are paused they would spend Claude on nothing.
    Planning and publishing do not depend on this."""
    return slots.is_live() and any(k not in paused_kinds() for k in slots.PREFIX)


def _feeders_may_run(who: str) -> bool:
    """Scout and creative director: only when a producing kind consumes them. During a Claude cooldown they still run:
    `_claude()` fails at once with UsageLimitError and the relay fallback handles them like every other caller."""
    if not producing_enabled():
        log.info("%s skipped: every producing kind is paused or the schedule is not live", who)
        return False
    return True


def tick(max_produce: int = 1) -> None:
    last = db.last_scout_at()
    if (not last or now() - datetime.fromisoformat(last) > SCOUT_EVERY) and _feeders_may_run("trend scout"):
        try:
            trend_scout.run()
        except Exception as e:  # keep producing from the existing pool / evergreen ideas
            log.exception("trend scout failed")
            notify.send(f"⚠️ Trend scout failed: {e}")
    plan_upcoming()
    expire_stale()
    done = 0
    for item in [i for i in db.items_with_status("planned", "approved") if i["kind"] not in paused_kinds()]:
        if done >= max_produce:
            break
        done += 1 if produce(item["id"]) else 0       # an item waiting for local narration does not block the queue


# ---------------------------------------------------------------- one GitHub Actions run
def _next_timed_post() -> datetime | None:
    """Earliest queued post that has to go out at its exact slot (Meta direct: no platform-side scheduling)."""
    return min((datetime.fromisoformat(p["slot_at"]) for p in db.queued_posts() if not _due(p)), default=None)


def _analysis_due() -> bool:
    """Mondays from 09:00 PHT, once; catches up if a whole Monday was missed."""
    marker = data_dir() / "last_analysis.txt"
    last = datetime.fromisoformat(marker.read_text().strip()) if marker.exists() else None
    t = now()
    if last and t - last > timedelta(days=8):
        return True
    return t.weekday() == 0 and t.hour >= 9 and (not last or last.date() != t.date())


def _weekly_analysis() -> None:
    if not _analysis_due():
        return
    from .agents import analyst
    try:
        analyst.run()
    except UsageLimitError as e:
        log.warning("analysis postponed: %s", e)
        return
    except Exception as e:
        log.exception("weekly analysis failed")
        notify.send(f"⚠️ Weekly analysis failed: {e}")
    (data_dir() / "last_analysis.txt").write_text(now().isoformat(timespec="seconds"))


def _owner_requests() -> bool:
    """Make and publish any post-now requests waiting in R2. Returns True if one was handled."""
    from . import post_now, state
    try:
        requests_ = state.take_requests()
    except Exception:
        log.exception("could not read owner requests")
        return False
    for req in requests_:
        if req.get("type") != "post-now":
            continue
        try:
            look = {"look": req["look"]} if req.get("look") else {}
            result = post_now.make(req.get("kind", "carousel"), req.get("topic", ""), req.get("note", ""), **look)
            log.info("post-now: %s", result)
        except UsageLimitError:
            state.add_request(req)                   # try again once the usage window reopens
            raise
        except Exception as e:
            log.exception("post-now request failed")
            notify.send(f"❌ Post-now request failed: {req.get('topic', '')[:120]}: {e}")
    return bool(requests_)


def _creative_review() -> None:
    """Creative Director, twice a day: recurring review notes become standing notes for the designers."""
    from .agents import creative
    if not creative.due() or not _feeders_may_run("creative director"):
        return
    try:
        creative.run()
    except UsageLimitError:
        raise
    except Exception:
        log.exception("creative director failed; trying again next pass")


def _archive_pending() -> None:
    """Retry B2 archiving for finished items this run has on disk (uploads only what's missing)."""
    from . import archive, render_archive

    for item in db.items_with_status("scheduled"):
        if not (item_dir(item["id"]) / "seo.json").exists():
            continue
        if archive.enabled():
            archive.archive_item(item)
        if render_archive.enabled():               # catches up anything published before the key existed
            render_archive.archive_item(item)


def cloud_run(budget: timedelta = timedelta(hours=4)) -> None:
    """Everything one triggered run does, with state restored from and saved back to R2.

    A background thread publishes every minute for the whole run, so a long render never delays a post.
    Runs never overlap (workflow concurrency group); a trigger that arrives mid-run just waits.
    """
    from . import state

    if not state.enabled():   # without saved state every run would re-plan and re-post the same slots
        raise SystemExit("run: no R2 state bucket configured (S3_* secrets) — refusing to run")
    state.pull()
    stop = threading.Event()

    def publisher() -> None:
        while not stop.wait(PUBLISH_EVERY):
            try:
                if publish_due():
                    state.push()
            except Exception:
                log.exception("publisher thread")

    thread = threading.Thread(target=publisher, name="publisher", daemon=True)
    thread.start()
    started, tried, last_tick = now(), set(), None
    try:
        publish_due()
        state.push()
        while now() - started < HARD_STOP:
            if not last_tick or now() - last_tick >= timedelta(minutes=30):
                _weekly_analysis()
                _creative_review()
                tick(max_produce=0)                  # scout if stale, plan upcoming slots, expire stale
                state.push()
                last_tick = now()
            if _owner_requests():                    # post-now requests jump the queue, between pieces
                continue
            todo = [i for i in db.items_with_status("planned", "approved")
                    if i["id"] not in tried and i["kind"] not in paused_kinds()]
            if now() - started > LONG_START:         # too late in this run to start a long-form; the next run does
                todo = [i for i in todo if i["kind"] != "long_form" or (item_dir(i["id"]) / "qa_r0.json").exists()]
            if todo and now() - started < budget:
                tried.add(todo[0]["id"])
                produce(todo[0]["id"])
                state.push()
                continue
            nxt = _next_timed_post()
            if not nxt or nxt - now() > LINGER:
                break
            time.sleep(min(60.0, max(5.0, (nxt - now()).total_seconds())))
        publish_due()
    finally:
        stop.set()
        thread.join(timeout=600)
        _archive_pending()
        state.push()
        state.daily_backup()
        try:
            state.prune()
        except Exception:
            log.exception("prune failed")
