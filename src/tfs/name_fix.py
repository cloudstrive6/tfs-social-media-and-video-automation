"""`tfs names <item>`: measure every name read more than once in a piece, try respellings of a line, and re-voice one
line with a respelling (2026-11-29, the "Nuvali" read two ways in the Sta. Rosa traffic Short).

  tfs names ITEM                          report every repeated name (word times, syllables, stress, F1/F2, distance)
  tfs names ITEM --try "TEXT" ...         narrate each TEXT (2 takes, the production narrator on Modal) and score how
                                          close its reading of each repeated name is to the piece's other readings
  tfs names ITEM --apply SCENE=TEXT       respell that line for the narrator (captions keep the script), drop its audio,
                                          the cut and the cached reviews, re-queue the item so the next run re-voices
                                          the line and runs every gate again; held posts go out as soon as it is done

Everything it measured or made is copied to data/sample_out (the workflow attaches it encrypted: the repo is public).
"""
from __future__ import annotations

import json
import logging
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

from . import db, name_check, state
from .config import data_dir, item_dir, now
from .models import Script

log = logging.getLogger(__name__)


def _scenes(d: Path) -> list[tuple[int, Path, list]]:
    out = []
    for f in sorted((d / "audio").glob("[0-9][0-9][0-9].json")):
        words = [tuple(w) for w in json.loads(f.read_text(encoding="utf-8")).get("words") or []]
        mp3 = f.with_suffix(".mp3")
        if words and mp3.exists():
            out.append((int(f.stem), mp3, words))
    return out


def _export(rows: list[dict], out: Path, tag: str) -> list[dict]:
    from .media.tts_voxcpm import write_wav
    clean = []
    for row in rows:
        for k, y in enumerate(row.pop("_audio", [])):
            r = row["readings"][k]
            write_wav(out / f"{tag}_{row['name']}_{k}_scene{r['scene']:03d}.wav", y, name_check.SR)
        clean.append(row)
    return clean


def _print(rows: list[dict], title: str) -> None:
    print(f"== {title}")
    for row in rows:
        print(f"{row['name']}: worst distance {row['worst']:.3f}{'  FLAG' if row['flag'] else ''}")
        for k, r in enumerate(row["readings"]):
            syl = "  ".join(f"[{s['dur']:.2f}s {s['level_db']:+.0f}dB {s['pitch_hz']:.0f}Hz F1 {s['f1']} F2 {s['f2']}]"
                            for s in r["syllables"])
            print(f"  #{k} scene {r['scene']} after {r['before']!r} {r['start']:.2f}-{r['end']:.2f}s "
                  f"stress on syllable {r['stressed_syllable']} of {len(r['syllables'])}: {syl}")
        for p in row["pairs"]:
            print(f"  #{p['a']} vs #{p['b']}: {p['distance']:.3f}")


def measure(item_id: str, out: Path) -> list[dict]:
    rows = name_check.check(_scenes(item_dir(item_id)))
    rows = _export(rows, out, "orig")
    _print(rows, f"{item_id}: repeated names")
    return rows


def try_texts(item_id: str, texts: list[str], out: Path, takes: int = 2) -> list[dict]:
    """Narrate each candidate line and compare its name readings with the piece's existing readings."""
    from .media import tts_voxcpm as vx
    d = item_dir(item_id)
    scenes = _scenes(d)
    refs: dict[str, list] = {}
    for row in name_check.check(scenes):
        refs[row["name"]] = row["_audio"]
    results = []
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        lines = [vx.spoken(vx.clean(t, False)) for t in texts]
        for result in vx._narrate([lines], vx.SEED + 7000, takes):
            for c, line_takes in enumerate(result):
                for k, data in enumerate(line_takes):
                    tag = f"try{c}_t{k}"
                    sc = vx.score_take(texts[c], data, tmp, tag)
                    words = vx.map_words(texts[c], sc["words"], sc["dur"])
                    shutil.copy(sc["path"], out / f"{tag}.wav")
                    for i, (w, s, e) in enumerate(words):
                        n = name_check._norm(w)
                        if n not in refs:
                            continue
                        y = name_check.load(out / f"{tag}.wav", s - 0.03, (e - s) + 0.06)
                        name_check_wav = out / f"{tag}_{n}.wav"
                        vx.write_wav(name_check_wav, y, name_check.SR)
                        dist = [round(name_check.dtw_distance(name_check.mfcc(y), name_check.mfcc(r)), 3)
                                for r in refs[n]]
                        syl = name_check.syllables(y)
                        results.append({"text": texts[c], "take": k, "name": n, "letter_match": round(sc["match"], 3),
                                        "heard": sc["heard"], "distance_to_each_reading": dist,
                                        "stressed_syllable": name_check.stressed(syl) + 1, "syllables": syl})
    print("== candidates")
    for r in results:
        print(f"{r['text']!r} take {r['take']}: {r['name']} distance to readings {r['distance_to_each_reading']}, "
              f"stress {r['stressed_syllable']}/{len(r['syllables'])}, letter match {r['letter_match']}")
    return results


def _drop(paths: list[Path]) -> None:
    """Delete files here and in the R2 state (state.push never deletes, so a stale cut would come back)."""
    keys = []
    for f in paths:
        if f.exists():
            keys.append({"Key": state.PREFIX + f.relative_to(data_dir()).as_posix()})
            f.unlink()
    if keys and state.enabled():
        state._s3().delete_objects(Bucket=state._bucket(), Delete={"Objects": keys})
        log.info("dropped %d files from the R2 state", len(keys))


def best(item_id: str, scene: int, find: str, say: str, out: Path, takes: int = 4, limit: float = 20.0,
         rounds: int = 2, install: bool = True) -> str:
    """Narrate the scene's own script line with `find` voiced as `say` (several takes), keep the take whose
    reading of each repeated name is closest to that name's readings in the other scenes, and install it as the
    scene's audio if it is within `limit` (captions keep the script words). Then re-queue like apply()."""
    from .media import tts_voxcpm as vx
    d = item_dir(item_id)
    meta = d / "audio" / f"{scene:03d}.json"
    script = " ".join(w for w, _, _ in json.loads(meta.read_text(encoding="utf-8"))["words"])
    if find not in script:
        raise SystemExit(f"{item_id}: scene {scene} has no {find!r}: {script[:120]!r}")
    spoken_text = vx.spoken(vx.clean(script.replace(find, say), False))
    refs: dict[str, list] = {}
    for row in name_check.check(_scenes(d)):
        refs[row["name"]] = [y for y, r in zip(row["_audio"], row["readings"]) if r["scene"] != scene]
    targets = {name_check._norm(w) for w in find.split()} & set(refs)
    if not targets:
        raise SystemExit(f"{item_id}: {find!r} holds no name read elsewhere in the piece")
    picked = None
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for rnd in range(rounds):
            for result in vx._narrate([[spoken_text]], vx.SEED + 9000 + 1000 * rnd, takes):
                for k, data in enumerate(result[0]):
                    tag = f"best_r{rnd}_t{k}"
                    sc = vx.score_take(script, data, tmp, tag)
                    words = vx.map_words(script, sc["words"], sc["dur"])
                    shutil.copy(sc["path"], out / f"{tag}.wav")
                    dist = []
                    for w, s, e in words:
                        n = name_check._norm(w)
                        if n in targets:
                            y = name_check.load(out / f"{tag}.wav", s - 0.03, (e - s) + 0.06)
                            dist += [name_check.dtw_distance(name_check.mfcc(y), name_check.mfcc(r)) for r in refs[n]]
                    worst = max(dist) if dist else float("inf")
                    print(f"scene {scene} {tag}: distance {worst:.1f}, letter match {sc['match']:.3f}")
                    if sc["match"] >= vx.THRESHOLD and (picked is None or worst < picked[0]):
                        picked = (worst, sc, words, tag)
            if picked and picked[0] <= limit:
                break
        if not picked or picked[0] > limit:
            return (f"{item_id}: no take of scene {scene} came within {limit} (best "
                    f"{picked[0] if picked else float('inf'):.1f}); nothing installed, the piece stays held")
        worst, sc, words, tag = picked
        info = {"words": words, "provider": "voxcpm", "take": tag, "letter_match": round(sc["match"], 3),
                "heard": sc["heard"], "spoken": spoken_text, "name_distance": round(worst, 1)}
        if not install:                                  # kept for a person to hear first; `install SCENE` uses it
            shutil.copy(sc["path"], d / "audio" / f"{scene:03d}.pick.wav")
            (d / "audio" / f"{scene:03d}.pick.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
            shutil.copy(sc["path"], out / f"picked_scene{scene:03d}.wav")
            return (f"{item_id}: scene {scene} picked {tag} (name distance {worst:.1f}, letter match "
                    f"{sc['match']:.3f}); saved as audio/{scene:03d}.pick.wav, nothing changed in the piece")
        mp3 = d / "audio" / f"{scene:03d}.mp3"
        info["duration"] = vx._encode(sc["path"], mp3)
        meta.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    return requeue(item_id, f"scene {scene} re-voiced as {say!r} ({tag}, name distance {worst:.1f}, letter match "
                            f"{sc['match']:.3f})")


def install(item_id: str, scene: int) -> str:
    """Install the take `pick` saved for this scene (after a person heard it) and re-queue the piece."""
    from .media import tts_voxcpm as vx
    d = item_dir(item_id)
    wav, info_f = d / "audio" / f"{scene:03d}.pick.wav", d / "audio" / f"{scene:03d}.pick.json"
    if not wav.exists() or not info_f.exists():
        raise SystemExit(f"{item_id}: no picked take for scene {scene}; run `pick` first")
    info = json.loads(info_f.read_text(encoding="utf-8"))
    info["duration"] = vx._encode(wav, d / "audio" / f"{scene:03d}.mp3")
    (d / "audio" / f"{scene:03d}.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    return requeue(item_id, f"scene {scene} re-voiced with the heard take {info['take']} (name distance "
                            f"{info['name_distance']}, letter match {info['letter_match']})")


def requeue(item_id: str, what: str, hours: float = 5.0) -> str:
    """Drop the cut and cached reviews (here and in R2) and plan the piece again; held posts go when it is done."""
    d = item_dir(item_id)
    _drop([d / "video.mp4", d / "starts.json", *d.glob("qa_r*.json"), d / "qa_polish.json"])
    shutil.rmtree(d / "work", ignore_errors=True)
    posts = db.posts_for_item(item_id)
    held = {p["platform"]: p["remote_id"] for p in posts if p["status"] == "skipped" and p.get("remote_id")}
    with db.conn() as c:
        c.execute("DELETE FROM posts WHERE item_id=? AND status='skipped'", (item_id,))
        deadline = now() + timedelta(hours=hours)
        c.execute("UPDATE items SET anchor_at=? WHERE id=?", (db.iso(deadline), item_id))
    db.set_status(item_id, "planned", "", held_remote_ids=held, fix_note=what, post_at=db.iso(now()))
    return f"{item_id}: {what}; planned again (deadline {db.iso(deadline)}), held posts go out when it is done"


def apply(item_id: str, scene: int, text: str, hours: float = 5.0) -> str:
    """Respell one line and re-queue the item; returns what was done."""
    d = item_dir(item_id)
    item = db.get_item(item_id)
    if not item:
        raise SystemExit(f"{item_id}: no such item")
    script = Script.model_validate_json((d / "narration.json").read_text(encoding="utf-8"))
    if scene not in {s.id for s in script.scenes}:
        raise SystemExit(f"{item_id}: no scene {scene}")
    if text:                                           # empty: re-voice as written (the spoken layer applies)
        fixes_f = d / "qa_fixes.json"
        fixes = json.loads(fixes_f.read_text(encoding="utf-8")) if fixes_f.exists() else {}
        fixes.setdefault("audio", {})[str(scene)] = text
        fixes.setdefault("images", {}); fixes.setdefault("attempts", {}); fixes.setdefault("drop", [])
        fixes_f.write_text(json.dumps(fixes, ensure_ascii=False, indent=1), encoding="utf-8")
    drop = [d / "audio" / f"{scene:03d}{ext}" for ext in (".mp3", ".json")]
    drop += [d / "video.mp4", d / "starts.json", *d.glob("qa_r*.json"), d / "qa_polish.json"]
    _drop(drop)
    shutil.rmtree(d / "work", ignore_errors=True)
    posts = db.posts_for_item(item_id)
    held = {p["platform"]: p["remote_id"] for p in posts if p["status"] == "skipped" and p.get("remote_id")}
    with db.conn() as c:                                   # held posts go: _schedule queues them again when done
        c.execute("DELETE FROM posts WHERE item_id=? AND status='skipped'", (item_id,))
        deadline = now() + timedelta(hours=hours)          # expire_stale must not skip it while it is re-made
        c.execute("UPDATE items SET anchor_at=? WHERE id=?", (db.iso(deadline), item_id))
    db.set_status(item_id, "planned", "", held_remote_ids=held,
                  **({"respelled": {str(scene): text}} if text else {"revoiced": [scene]}))
    return (f"{item_id}: scene {scene} {'respelled for the narrator' if text else 're-voiced'}, its audio, the cut and the cached reviews dropped; "
            f"planned again (deadline {db.iso(deadline)}); held posts removed so it posts when finished "
            f"(earlier remote ids kept in data.held_remote_ids: {held})")


def parse_note(note: str) -> tuple[list[str], list[str]]:
    """The workflow passes its `args` box as TFS_NOTE (never through the shell): steps split by "||", each
    "try TEXT" or "apply SCENE=TEXT"."""
    tries, applies = [], []
    for part in (note or "").split("||"):
        part = part.strip()
        verb, _, rest = part.partition(" ")
        if verb == "try" and rest.strip():
            tries.append(rest.strip())
        elif verb == "apply" and "=" in rest:
            applies.append(rest.strip())
        elif verb == "revoice" and rest.strip().isdigit():
            applies.append(rest.strip() + "=")
        elif verb in ("best", "pick") and "=" in rest and "=>" in rest:
            applies.append(f"{verb}:" + rest.strip())
        elif verb == "install" and rest.strip().isdigit():
            applies.append("install:" + rest.strip())
        elif part:
            raise SystemExit(f"names: cannot read {part!r} (use try TEXT, apply SCENE=TEXT, revoice SCENE, "
                             "best|pick SCENE=FIND=>SAY or install SCENE, split by ||)")
    return tries, applies


def run(item_id: str, tries: list[str] | None = None, applies: list[str] | None = None) -> None:
    import os
    if not tries and not applies:
        tries, applies = parse_note(os.environ.get("TFS_NOTE", ""))
    if not state.enabled():
        raise SystemExit("names: no R2 state bucket configured")
    state.pull()
    state.pull_item(item_id)
    out = data_dir() / "sample_out"
    out.mkdir(parents=True, exist_ok=True)
    report = {"item": item_id, "measured": measure(item_id, out)}
    if tries:
        report["tried"] = try_texts(item_id, tries, out)
    if applies:
        done = []
        for a in applies:
            if a.startswith(("best:", "pick:")):          # best|pick SCENE=FIND=>SAY
                verb, a = a.split(":", 1)
                scene, rest = a.split("=", 1)
                find, say = rest.split("=>", 1)
                done.append(best(item_id, int(scene), find.strip(), say.strip(), out, install=verb == "best"))
                continue
            if a.startswith("install:"):
                done.append(install(item_id, int(a.split(":", 1)[1])))
                continue
            scene, text = a.split("=", 1)
            done.append(apply(item_id, int(scene), text.strip()))
        print("\n".join(done))
        report["applied"] = done
        state.push()
    for sid, mp3, words in _scenes(item_dir(item_id)):
        shutil.copy(mp3, out / f"line_{sid:03d}.mp3")
    (out / "names_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str),
                                           encoding="utf-8")
