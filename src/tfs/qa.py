"""Review team: checks a rendered piece before it is scheduled.

- Proofreader: Whisper (faster-whisper, on the runner's CPU) transcribes the finished video; each scene's words
  are compared with the script, and the `audio_qa` agent judges the scenes that differ (Taglish spelling noise
  vs. real problems: skipped words, wrong numbers or names, garbled audio).
- Visual QA: the `visual_qa` agent looks at a frame from every shot (plus the hook frame and thumbnail) next to
  what each frame was meant to show.

Returns a ReviewReport; pipeline.py applies the fixes (new image prompt, re-voice, re-render) and re-reviews.
"""
from __future__ import annotations

import difflib
import json
import logging
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from . import llm
from .config import channel
from .llm import UsageLimitError
from .media.render import ff
from .media.tts import clean, duration
from .models import AudioQA, ReviewReport, Script, ShotList, VisualQA

log = logging.getLogger(__name__)
SECOND_EARS = ["large-v3-turbo", "medium"]               # Night City Diorama only, while it is on trial


def cfg() -> dict:
    return channel()["quality"].get("review", {})


def enabled() -> bool:
    return bool(cfg().get("enabled", True))


# ---------------------------------------------------------------- Proofreader (Whisper)
def words(text: str) -> list[str]:
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", s)


def scene_match(expected: str, heard: str) -> float:
    a, b = words(expected), words(heard)
    if not a:
        return 1.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


@lru_cache
def _whisper(model: str = ""):
    from faster_whisper import WhisperModel
    return WhisperModel(model or cfg().get("whisper_model", "small"), device="cpu", compute_type="int8")


def proper_nouns(script: Script) -> str:
    """Names and places from the script, given to Whisper as hints so it spells a correctly-read name correctly
    (otherwise Whisper's own mishearing of Filipino names looks like a narrator error)."""
    names = set()
    for scene in script.scenes:
        for sentence in re.split(r"(?<=[.!?])\s+", clean(scene.text, False)):
            for word in sentence.split()[1:]:                    # skip the capitalised first word
                word = word.strip(",.;:!?\"'()“”‘’")
                if word[:1].isupper():
                    names.add(word)
    return ", ".join(sorted(names))[:600]


def audio16k(media: Path):
    """16 kHz mono float32 via ffmpeg. faster-whisper's own decoder goes through PyAV, whose newer releases dropped
    an argument it passes (`metadata_errors`) and broke the cloud dry run on 2026-11-24; an array avoids PyAV."""
    import subprocess

    import numpy as np

    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(media), "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def transcribe(media: Path, hints: str = "") -> list[tuple[str, float, float]]:
    segments, _ = _whisper().transcribe(audio16k(media), language=cfg().get("whisper_language") or None,
                                        word_timestamps=True, beam_size=5, hotwords=hints or None)
    return [(w.word.strip(), w.start, w.end) for seg in segments for w in (seg.words or [])]


def split_by_scene(heard: list[tuple[str, float, float]], bounds: list[float]) -> list[str]:
    """Assign each transcribed word to the scene whose time span holds its midpoint."""
    out = [[] for _ in range(len(bounds) - 1)]
    for word, start, end in heard:
        mid = (start + end) / 2
        for i in range(len(out)):
            if bounds[i] - 0.15 <= mid < bounds[i + 1] - 0.15 or (i == len(out) - 1 and mid >= bounds[i] - 0.15):
                out[i].append(word)
                break
    return [" ".join(w) for w in out]


def transcribe_scenes(media: Path, bounds: list[float], hints: str = "") -> list[str]:
    """Each scene's own slice of audio transcribed on its own. One Whisper pass over a 10-minute long-form lost its
    place from about scene 13 on (2026-11-25: whole scenes reported silent, a different set each round, while every
    line had scored 0.9 or more when it was recorded); per-scene slices cannot drift."""
    audio = audio16k(media)
    out = []
    for i in range(len(bounds) - 1):
        a, b = max(0, int((bounds[i] - 0.15) * 16000)), int((bounds[i + 1] - 0.15) * 16000)
        piece = audio[a:b] if i < len(bounds) - 2 else audio[a:]
        if len(piece) < 1600:                              # under 0.1 s: nothing to hear
            out.append("")
            continue
        segments, _ = _whisper().transcribe(piece, language=cfg().get("whisper_language") or None, beam_size=5,
                                            hotwords=hints or None, condition_on_previous_text=False)
        out.append(" ".join(s.text.strip() for s in segments).strip())
    return out


def listen_again(rows: list[dict], script: Script, bounds: list[float], media: Path, ears: list[str]) -> None:
    """Lines the first speech model did not recognise, heard by others; each keeps its best hearing. One model alone called two good
    lines garbled and failed a Short whose voice was fine to the channel owner (2026-12-28)."""
    import numpy as np

    audio, hints, order = audio16k(media), proper_nouns(script), {s.id: i for i, s in enumerate(script.scenes)}
    for ear in ears:
        for r in (r for r in rows if r["match"] < cfg().get("min_scene_match", 0.8)):
            i = order[r["scene_id"]]
            piece = audio[max(0, int((bounds[i] - 0.15) * 16000)):int((bounds[i + 1] + 0.1) * 16000)]
            try:
                said, _ = _whisper(ear).transcribe(np.pad(piece, 4800), language=cfg().get("whisper_language") or None, beam_size=5,
                                                   hotwords=hints or None, condition_on_previous_text=False)
                heard = " ".join(s.text.strip() for s in said).strip()
            except Exception as e:                         # a model that cannot be fetched leaves the first hearing as it is
                log.warning("second listening with %s failed: %s", ear, e)
                break
            if (match := round(scene_match(r["expected"], heard), 2)) > r["match"]:
                r |= {"heard": heard, "match": match}


def proofread(script: Script, starts: list[float], video: Path, ears: list[str] = ()) -> tuple[dict[str, str], list[str], str, list[str]]:
    total = duration(video)
    heard = transcribe_scenes(video, starts + [total], proper_nouns(script))
    rows = []
    for scene, text in zip(script.scenes, heard):
        expected = clean(scene.text, keep_audio_tags=False)
        rows.append({"scene_id": scene.id, "speaker": scene.speaker, "expected": expected, "heard": text,
                     "match": round(scene_match(expected, text), 2)})
    if ears and any(r["match"] < cfg().get("min_scene_match", 0.8) for r in rows):
        listen_again(rows, script, starts + [total], video, ears)
    flagged = [r for r in rows if r["match"] < cfg().get("min_scene_match", 0.8)]
    avg = sum(r["match"] for r in rows) / max(len(rows), 1)
    if not flagged:
        return {}, [], f"narration matches the script ({avg:.0%} word match)", []
    verdict = llm.structured("audio_qa", "Scenes whose transcription differs from the script:\n\n"
                             + json.dumps(flagged, ensure_ascii=False, indent=1), AudioQA)
    redo = {str(v.scene_id): v.tts_text for v in verdict.scenes if not v.ok}
    warnings = [f"voice, scene {v.scene_id} ({v.severity}): {v.problem}" for v in verdict.scenes if not v.ok]
    major = [str(v.scene_id) for v in verdict.scenes if not v.ok and v.severity == "major"]
    return redo, warnings, f"{verdict.summary} ({avg:.0%} word match)", major


# ---------------------------------------------------------------- Visual QA
def grab(video: Path, t: float, out: Path) -> Path:
    ff(["-ss", f"{max(t, 0):.2f}", "-i", str(video.resolve()), "-frames:v", "1", "-vf", "scale=540:-2",
        "-q:v", "3", out.name], cwd=out.parent)
    return out


def grab_two(video: Path, early: float, late: float, out: Path) -> Path:
    """Two moments of one shot side by side: a picture can say the opposite of its line until a mark lands."""
    shot = ["-frames:v", "1", "-vf", "scale=540:-2"]
    two = [out.with_name(f"{out.stem}_{k}.png") for k in ("a", "b")]
    for t, f in zip((early, late), two):
        ff(["-ss", f"{max(t, 0):.2f}", "-i", str(video.resolve()), *shot, f.name], cwd=out.parent)
    ff(["-i", two[0].name, "-i", two[1].name, "-filter_complex", "hstack=2", "-frames:v", "1", "-q:v", "3", out.name],
       cwd=out.parent)
    return out


def _look(frames: list[tuple[str, Path, dict]], context: str) -> tuple[list, int, int, list[str]]:
    """Visual QA over frames in batches. Returns (verdicts, appeal, hook score, notes)."""
    per_call = cfg().get("frames_per_call", 12)
    verdicts, appeals, hooks, notes = [], [], [], []
    for i in range(0, len(frames), per_call):
        batch = frames[i:i + per_call]
        brief = [{"frame": label, "file": path.name, **info} for label, path, info in batch]
        user = (f"{context}\n\n"
                f"Frames to review (answer once per frame, echoing its `frame` label):\n"
                + json.dumps(brief, ensure_ascii=False, indent=1))
        qa = llm.structured_with_images("visual_qa", user, [p for _, p, _ in batch], VisualQA)
        verdicts += qa.frames
        appeals.append(qa.appeal_score)
        if any(label == "hook" for label, _, _ in batch):
            hooks.append(qa.hook_frame_score)
        notes += qa.notes
    appeal = round(sum(appeals) / len(appeals)) if appeals else 0
    return verdicts, appeal, (hooks[0] if hooks else appeal), notes


def look_line(d: Path) -> str:
    """What the reviewer is told about the look, after the format: a line the prompt has a section for, or nothing.
    Only an item locked to the scene templates (format.json, written by the pipeline) gets one."""
    try:
        look = json.loads((d / "format.json").read_text(encoding="utf-8")).get("format")
    except (OSError, ValueError, AttributeError):
        look = ""
    return {"scenes": " Look: scene templates.", "city": " Look: night city diorama."}.get(look, "")


def city_frames(d: Path) -> list[tuple[int, int, tuple[float, float], dict]]:
    """Night City Diorama: (script scene, shot number, two moments, what it shows) for every shot. A scene holds several shots
    and a mark lands on its spoken word, so one frame from the middle of a scene can miss both (2026-12-26: a cross that
    was on screen was refused as missing). Each shot is judged a third of the way in and again just before its cut."""
    try:
        shots = json.loads((d / "city.json").read_text(encoding="utf-8"))["shots"]
    except (OSError, ValueError, KeyError):
        return []
    out = []
    for n, s in enumerate(shots, 1):
        things = [", ".join(x for x in (f"{o['kind']} ({o['action']})", o["text"], o["label"], *o.get("rows", [])) if x) for o in s["objects"]]
        out.append((s["script_scene"], n, (s["t0"] + (s["t1"] - s["t0"]) / 3, max((s["t0"] + s["t1"]) / 2, s["t1"] - 0.15)),
                    {"type": "diorama shot", "meant_to_show": f"{s['place']}{' (another town)' if s.get('elsewhere') else ''}: {'; '.join(things) or 'the place itself'}"[:350]}))
    return out


def review_video(kind: str, d: Path, script: Script, shots: ShotList, starts: list[float], video: Path,
                 thumbnail: Path | None, hook_text: str, reused: set[int] | None = None) -> ReviewReport:
    frame_dir = d / "qa_frames"
    frame_dir.mkdir(exist_ok=True)
    total = duration(video)
    bounds = starts + [total]
    by_scene = {s.scene_id: s for s in shots.shots}
    source = {s.scene_id: (s.reuse_of_scene if s.kind == "reuse" else s.scene_id) for s in shots.shots}

    picks = list(range(len(script.scenes)))
    cap = cfg().get("max_frames", 48)
    if len(picks) > cap:
        step = len(picks) / cap
        picks = sorted({int(i * step) for i in range(cap)})
    frames: list[tuple[str, Path, dict]] = []
    from .media.atlas_plan import settled_time
    atlas_shots = json.loads((d / "atlas_shots.json").read_text(encoding="utf-8")) \
        if (d / "atlas_shots.json").exists() else []
    if kind == "vertical":
        frames.append(("hook", grab(video, 0.4, frame_dir / "hook.jpg"),
                       {"meant_to_show": f"opening frame with the on-screen hook: {hook_text}"}))
    city = city_frames(d) if "night city" in look_line(d) else []
    lines = {s.id: clean(s.text, False)[:220] for s in script.scenes}
    for scene_id, n, t, info in city:
        frames.append((f"scene {scene_id} shot {n}", grab_two(video, *t, frame_dir / f"shot{n:03d}.jpg"),
                       {"line": lines.get(scene_id, "")} | info))
    for i in [] if city else picks:
        scene = script.scenes[i]
        shot = by_scene.get(scene.id)
        info = {"line": clean(scene.text, False)[:220]}
        if shot:
            info |= {"type": shot.kind if shot.kind != "card" else f"card:{shot.card_type}",
                     "style": shot.style if shot.kind != "card" else "",
                     "meant_to_show": (shot.image_prompt or f"{shot.card_title} {shot.card_lines}")[:350]}
        if (shot and shot.kind == "reuse") or scene.id in (reused or set()):
            info["reused"] = True
        t = (bounds[i] + bounds[i + 1]) / 2
        if atlas_shots:                  # atlas: judge the scene once its count-ups and rows have landed, not mid-count
            t = settled_time(atlas_shots, bounds[i], bounds[i + 1])
        frames.append((f"scene {scene.id}", grab(video, t, frame_dir / f"scene{scene.id:03d}.jpg"), info))
    if thumbnail and thumbnail.exists():
        frames.append(("thumbnail", thumbnail, {"meant_to_show": "YouTube thumbnail (16:9); must read at phone size"}))

    fmt = "9:16 vertical (Shorts/Reels/TikTok) with burned captions" if kind == "vertical" else \
        "16:9 YouTube long-form"
    verdicts, appeal, hook_score, notes = _look(frames, f"Format: {fmt}.{look_line(d)}")

    redo_images, warnings, improve = {}, list(notes), {}
    for v in verdicts:
        for p in v.problems:
            warnings.append(f"{v.frame}: {p}")
        if not v.blocking:
            m = re.search(r"\d+", v.frame)
            if v.problems and m and v.frame.startswith("scene") and by_scene.get(int(m.group())):
                sid = int(m.group())
                improve[str(source.get(sid, sid))] = "; ".join(v.problems)
            elif v.problems and v.frame == "thumbnail":
                improve["thumbnail"] = "; ".join(v.problems)
            continue
        if v.frame == "thumbnail" and (v.fix_prompt or v.problems):
            redo_images["thumbnail"] = v.fix_prompt or "; ".join(v.problems)
            continue
        m = re.search(r"\d+", v.frame)
        scene_id = int(m.group()) if m and v.frame.startswith("scene") else (script.scenes[0].id if v.frame == "hook"
                                                                             else None)
        shot = by_scene.get(scene_id) if scene_id is not None else None
        note = v.fix_prompt or "; ".join(v.problems)   # atlas: the designer re-plans the scene from these notes
        if shot and note:
            redo_images[str(source.get(scene_id, scene_id))] = note
        else:
            warnings.append(f"{v.frame}: blocking but not auto-fixable (card/caption) — {'; '.join(v.problems)}")

    voice = d / "work" / "narration.wav"                     # clean voice track (no music/effects)
    redo_audio, voice_warnings, voice_summary, major = proofread(script, starts, voice if voice.exists() else video, SECOND_EARS if city else [])
    warnings += voice_warnings
    return ReviewReport(passed=not redo_images and not redo_audio, major_audio=bool(major), major_scenes=major,
                        redo_images=redo_images, improve=improve,
                        redo_audio=redo_audio,
                        warnings=warnings, appeal=appeal, hook_frame=hook_score,
                        summary=f"visual appeal {appeal}/10, hook frame {hook_score}/10; {voice_summary}")


def safe(fn, *args) -> ReviewReport:
    """A broken reviewer must never stop the channel: report and let the piece through (usage limits excepted)."""
    try:
        return fn(*args)
    except UsageLimitError:
        raise
    except Exception as e:
        log.exception("review failed")
        return ReviewReport(passed=True, redo_images={}, redo_audio={}, warnings=[f"review unavailable: {e}"],
                            appeal=0, hook_frame=0, summary="review unavailable")
