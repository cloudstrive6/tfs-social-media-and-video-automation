"""`tfs sample`: produce one vertical or carousel right now so the look and voice can be reviewed.

Runs on a blank data dir (no R2 state), goes through the real pipeline (scout → editor → research → script →
hook → fact-check → visuals → voice → render), but is never queued for posting. The result goes to Telegram
and to data/sample_out/ (the workflow can attach it, encrypted, for review).
"""
from __future__ import annotations

import logging
import shutil
from datetime import timedelta
from pathlib import Path

from . import db, notify, pipeline, state
from .agents import city_topics
from .agents import editor, trend_scout
from .config import data_dir, env, now, schedule
from .slots import Unit

log = logging.getLogger(__name__)


def run(kind: str = "vertical") -> Path:
    state.pull_cooldown()                  # a sample starts blank: fetch the marker so _claude() sees an open cooldown
    try:
        return _run(kind)
    finally:
        try:
            state.push_cooldown()          # a limit hit here is shared with the scheduled runs
        except Exception:
            log.exception("could not upload the cooldown marker; the sample result stands")


def _run(kind: str) -> Path:
    topic = (env("TFS_SAMPLE_TOPIC") or "").strip()
    city = kind == "vertical" and env("TFS_SAMPLE_FORMAT").lower() == "city"
    civic = city and (not topic or city_topics.relevant({"title": topic}))
    if topic:
        db.add_topics([{"title": topic, "momentum_score": 100, "why_now": "requested sample topic"}])
    else:
        try:
            if city:
                trend_scout.run(city=True)
            else:
                trend_scout.run()
        except Exception:
            log.exception("trend scout failed; the editor falls back to an evergreen idea")
    unit = Unit(id=f"sample-{kind}-{now():%Y%m%d-%H%M}", kind=kind, index=0,
                platforms={p: now() + timedelta(days=1) for p in schedule()["platforms"][kind]})
    planned = editor.plan([unit], city=True, requested=topic) if civic else editor.plan([unit])
    if not planned:
        raise SystemExit("sample: the editor did not assign a topic")
    # a requested topic is the owner's own angle: it reaches every writer as `owner_request`, over the editor's brief
    extra = {"owner_request": topic} if topic else {}
    db.set_status(unit.id, "planned", sample=True, **extra)
    pipeline.produce(unit.id)

    item = db.get_item(unit.id)
    data = item["data"]
    d = pipeline.item_dir(unit.id)
    out = data_dir() / "sample_out"
    out.mkdir(exist_ok=True)
    rejected = item["status"] != "sample"
    if rejected:                       # keep what was made, so the review itself can be judged
        why = ("out of job time before the next fix round: this is the last reviewed version"
               if item["status"] == "planned" else item.get("error") or "")
        (out / "REJECTED.txt").write_text(f"{item['status']}: {why}", encoding="utf-8")
        files = [d / "video.mp4"] if (d / "video.mp4").exists() else sorted((d / "slides").glob("slide*.jpg"))
    else:
        files = [Path(data["video"])] if data.get("video") else [Path(p) for p in data.get("slides", [])]
    for f in files:
        shutil.copy2(f, out / f.name)
    for extra in ("seo.json", "titles.json", "dossier.md", "factcheck.json", "script_r0.json", "hook_r0.json", "narration.json", "rule_check.json", "rules_current.md", "rules_outdated_0.md", "rules_outdated_1.md", "motion.json", "atlas.json", "atlas_shots.json", "atlas_qc.json",
                  "format.json", "city.json", "city_design.json", "city_tries.json", "scenes.json", "scenes_design.json", "scenes_tries.json", "mixed.json", "mixed_design.json", "mixed_signature.json", "mixed_approved.txt",
                  "licences.json", "sound_report.json", "captions.srt", "thumbnail.jpg", "critic_r0.json", "critic_r1.json", "qa_timing.json", "qa_r0.json", "qa_r1.json", "qa_r2.json", "qa_r3.json", "qa_r4.json"):   # factcheck.json holds the final script
        src = pipeline.item_dir(unit.id) / extra
        if src.exists():
            shutil.copy2(src, out / extra)
    if (built := data_dir() / "city_library").is_dir():      # places and objects made for this script
        shutil.copytree(built, out / "city_library", dirs_exist_ok=True)
    caption = (f"🧪 SAMPLE{' — REJECTED by review' if rejected else ''} (not scheduled): "
               f"{data.get('title') or data.get('working_title')}")
    if data.get("qa"):
        caption += f"\n🔎 Review: {data['qa']['summary']}"
    if files and files[0].suffix == ".mp4":
        notify.send_video(files[0], caption)
    elif files:
        notify.send_photos(files, caption)
    if rejected and not files:
        raise SystemExit(f"sample not produced: {item['status']} — {item.get('error') or ''}")
    return out
