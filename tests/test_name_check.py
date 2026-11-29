"""Same name, same sound (2026-11-29): repeated names, reading distance, syllables, and the `names` command's parts."""
import json
import wave

import numpy as np
import pytest

from tfs import name_check as nc
from tfs import name_fix


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TFS_DATA_DIR", str(tmp_path))
    yield tmp_path


def test_repeated_names_finds_names_not_function_words():
    scenes = [(1, [("Bago", 0, .2), ("pa", .2, .3), ("magbukas", .3, .7), ("ang", .7, .8), ("mall", .8, 1),
                   ("sa", 1, 1.1), ("Nuvali,", 1.1, 1.6)]),
              (2, [("Nagbukas", 0, .4), ("ang", .4, .5), ("SM", .5, .8), ("Nuvali", .8, 1.3), ("noong", 1.3, 1.5),
                   ("2009.", 1.5, 2)]),
              (3, [("Sa", 0, .1), ("Sta.", .1, .3), ("Rosa", .3, .6), ("ang", .6, .7), ("SM.", .7, 1)])]
    got = nc.repeated_names(scenes)
    assert got["nuvali"] == [(1, 6), (2, 3)] and got["sm"] == [(2, 2), (3, 4)]
    assert "ang" not in got and "sa" not in got and "bago" not in got


def _vowel(f0, formants, secs=0.25, sr=nc.SR):
    t = np.arange(int(secs * sr)) / sr
    src = sum(np.sin(2 * np.pi * f0 * k * t) / k for k in range(1, 30))
    y = np.zeros_like(src)
    for f in formants:                                  # crude formant colouring: resonant harmonics
        y += sum(np.sin(2 * np.pi * f0 * k * t) * np.exp(-((f0 * k - f) / 120) ** 2) for k in range(1, 40))
    return (0.3 * (src * 0.05 + y) / np.abs(src * 0.05 + y).max()).astype(np.float32)


def test_same_reading_is_closer_than_a_different_vowel():
    a = np.concatenate([_vowel(120, (700, 1200)), np.zeros(800, np.float32), _vowel(110, (300, 2200))])
    same = np.concatenate([_vowel(122, (700, 1200)), np.zeros(800, np.float32), _vowel(112, (300, 2200))])
    other = np.concatenate([_vowel(120, (650, 1750)), np.zeros(800, np.float32), _vowel(110, (300, 2200))])
    d_same = nc.dtw_distance(nc.mfcc(a), nc.mfcc(same))
    d_other = nc.dtw_distance(nc.mfcc(a), nc.mfcc(other))
    assert nc.dtw_distance(nc.mfcc(a), nc.mfcc(a)) == pytest.approx(0, abs=1e-9)
    assert d_same < d_other


def test_syllables_and_stress():
    quiet, loud = _vowel(110, (700, 1200), 0.12) * 0.4, _vowel(140, (700, 1200), 0.25)
    y = np.concatenate([quiet, np.zeros(1200, np.float32), loud, np.zeros(1200, np.float32), quiet])
    syl = nc.syllables(y)
    assert len(syl) == 3 and nc.stressed(syl) == 1
    assert all(s["f1"] > 0 for s in syl)


def test_parse_note():
    assert name_fix.parse_note("try Nagbukas ang SM sa Nuvali || apply 4=Nagbukas ang SM sa Nuvali") == (
        ["Nagbukas ang SM sa Nuvali"], ["4=Nagbukas ang SM sa Nuvali"])
    assert name_fix.parse_note("") == ([], [])
    assert name_fix.parse_note("revoice 2") == ([], ["2="])
    assert name_fix.parse_note("best 2=SM Nuvali=>SM, Nuvali") == ([], ["best:2=SM Nuvali=>SM, Nuvali"])
    assert name_fix.parse_note("pick 2=SM Nuvali=>SM, Nuvali || install 2") == (
        [], ["pick:2=SM Nuvali=>SM, Nuvali", "install:2"])
    with pytest.raises(SystemExit):
        name_fix.parse_note("delete everything")


def test_apply_respells_one_line_and_requeues(data_dir, monkeypatch):
    from tfs import db
    from tfs.config import item_dir
    from tfs.models import Scene, Script
    iid = "2026-11-29-vert0"
    d = item_dir(iid)
    (d / "audio").mkdir()
    script = Script(scenes=[Scene(id=1, chapter="Hook", speaker="NARRATOR", text="Nagbukas ang SM Nuvali.",
                                  visual="map")], sources=[])
    (d / "narration.json").write_text(script.model_dump_json(), encoding="utf-8")
    for f in ("audio/001.mp3", "audio/001.json", "video.mp4", "qa_r0.json", "qa_r1.json", "dossier.md"):
        (d / f).write_text("x", encoding="utf-8")
    db.upsert_item(iid, "vertical", "2026-11-29T07:30:00+08:00", "scheduled", {"title": "T"})
    db.queue_post(iid, "tiktok", "2026-11-29T07:30:00+08:00")
    with db.conn() as c:
        c.execute("UPDATE posts SET status='skipped', remote_id='pfm_1'")
    dropped = []
    monkeypatch.setattr(name_fix.state, "enabled", lambda: False)
    monkeypatch.setattr(name_fix, "_drop", lambda paths: [dropped.append(p.name) or p.unlink(missing_ok=True)
                                                          for p in paths])
    out = name_fix.apply(iid, 1, "Nagbukas ang SM sa Nuvali.")
    it = db.get_item(iid)
    assert it["status"] == "planned" and it["anchor_at"] > "2026-11-29T07:30" and "scene 1" in out
    assert it["data"]["post_at"]                                       # apply posts on finish too
    assert it["data"]["held_remote_ids"] == {"tiktok": "pfm_1"} and not db.posts_for_item(iid)
    assert json.loads((d / "qa_fixes.json").read_text(encoding="utf-8"))["audio"] == {"1": "Nagbukas ang SM sa Nuvali."}
    assert {"001.mp3", "001.json", "video.mp4", "qa_r0.json", "qa_r1.json"} <= set(dropped)
    assert (d / "dossier.md").exists()
    with pytest.raises(SystemExit):
        name_fix.apply(iid, 9, "x")


def test_spoken_layer_respells_sm_nuvali_only():
    from tfs.media import tts_voxcpm as vx
    assert vx.spoken("Nagbukas ang SM Nuvali noong 2009.").startswith("Nagbukas ang Esem Nuvali noong")
    assert vx.spoken("Bago pa magbukas ang mall sa Nuvali.") == "Bago pa magbukas ang mall sa Nuvali."
    assert vx.spoken("ang SM Nuvalino") == "ang SM Nuvalino"


def test_requeue_posts_on_finish_even_after_the_slot(data_dir, monkeypatch):
    from tfs import db, pipeline
    from tfs.config import item_dir
    iid = "2026-11-29-vert0"
    item_dir(iid)
    db.upsert_item(iid, "vertical", "2026-11-29T07:30:00+08:00", "skipped",
                   {"title": "T", "platforms": {"tiktok": "2026-11-29T07:30:00+08:00"}})
    monkeypatch.setattr(name_fix.state, "enabled", lambda: False)
    name_fix.requeue(iid, "scene 2 re-voiced")
    it = db.get_item(iid)
    assert it["status"] == "planned" and it["data"]["post_at"] > "2026-11-29T07:30"
    for f in ("_notify_ready",):
        monkeypatch.setattr(pipeline, f, lambda *a, **k: None)
    import tfs.render_archive as ra
    monkeypatch.setattr(ra, "archive_item", lambda *a, **k: None)
    import tfs.archive as ar
    monkeypatch.setattr(ar, "archive_item", lambda *a, **k: None)
    pipeline._schedule(db.get_item(iid), video="v.mp4")
    posts = db.posts_for_item(iid)
    assert posts and all(p["slot_at"] >= it["data"]["post_at"] and p["status"] == "queued" for p in posts)
    assert not db.get_item(iid)["data"].get("post_at")                 # used once, then gone


def test_norm_strips_accents():
    assert nc._norm("Nuváli,") == "nuvali"
