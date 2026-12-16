"""Pipeline wire for the mixed format: off by default, locked by format.json, sample override only."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tfs import pipeline


@pytest.fixture(autouse=True)
def no_db(monkeypatch):
    monkeypatch.setattr(pipeline.db, "set_status", lambda *a, **k: None)


def test_mixed_stays_off_without_switch_or_sample(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "channel", lambda: {"video": {"mixed_vertical": False, "mixed_long_form": False}})
    monkeypatch.delenv("TFS_SAMPLE_FORMAT", raising=False)
    item = {"id": "vertical-2026-12-10", "kind": "vertical", "status": "planned", "data": {}}
    assert pipeline._use_mixed(item, tmp_path / "item") is False
    assert not (tmp_path / "item" / "format.json").exists()


def test_sample_override_locks_format_json_without_channel_switch(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "channel", lambda: {"video": {"mixed_vertical": False, "mixed_long_form": False}})
    monkeypatch.setenv("TFS_SAMPLE_FORMAT", "mixed")
    item = {"id": "sample-vertical-20261210", "kind": "vertical", "status": "planned", "data": {}}
    d = tmp_path / "item"
    assert pipeline._use_mixed(item, d) is True
    assert json.loads((d / "format.json").read_text(encoding="utf-8")) == {"format": "mixed"}
    assert item["data"]["look"] == "mixed"
    # a second call reads the lock, even if the env is cleared
    monkeypatch.delenv("TFS_SAMPLE_FORMAT", raising=False)
    assert pipeline._use_mixed(item, d) is True


def test_channel_switch_enables_production_vertical(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "channel", lambda: {"video": {"mixed_vertical": True, "mixed_long_form": False}})
    monkeypatch.delenv("TFS_SAMPLE_FORMAT", raising=False)
    item = {"id": "vertical-2026-12-10", "kind": "vertical", "status": "planned", "data": {}}
    assert pipeline._use_mixed(item, tmp_path / "item") is True


def test_build_video_routes_to_mixed_when_locked(tmp_path, monkeypatch):
    d = tmp_path / "item"
    d.mkdir()
    (d / "format.json").write_text(json.dumps({"format": "mixed"}), encoding="utf-8")
    called = {}

    def fake_mixed(item, folder, script, hook):
        called["mixed"] = True
        return Path("video.mp4"), [0.0], None, "(no custom thumbnail)"

    def fake_atlas(*_a):
        called["atlas"] = True
        return Path("video.mp4"), [0.0], None, "(no custom thumbnail)"

    monkeypatch.setattr(pipeline, "_build_mixed", fake_mixed)
    monkeypatch.setattr(pipeline, "_build_atlas", fake_atlas)
    item = {"id": "sample-vertical-1", "kind": "vertical", "status": "planned", "data": {"sample": True}}
    out = pipeline._build_video(item, d, script=None, hook=None)
    assert called == {"mixed": True}
    assert out[0].name == "video.mp4"


def test_checker_is_in_no_standing_notes():
    from tfs import config
    from tfs.agents import mixed_designer as md

    assert md.CHECKER in config.NO_STANDING_NOTES


def test_sample_still_produces_when_kind_is_paused(monkeypatch):
    item = {"id": "sample-vertical-20261210", "kind": "vertical", "status": "planned",
            "data": {"sample": True}}
    monkeypatch.setattr(pipeline, "paused_kinds", lambda: {"vertical", "long_form"})
    monkeypatch.setattr(pipeline.db, "get_item", lambda _id: item)
    called = {}

    def fake_research(_item):
        called["research"] = True
        return "dossier"

    monkeypatch.setattr(pipeline, "cached_text", lambda path, make: make())
    monkeypatch.setattr(pipeline.writers, "research", fake_research)
    monkeypatch.setattr(pipeline, "_produce_video", lambda *a, **k: called.setdefault("video", True))
    monkeypatch.setattr(pipeline, "item_dir", lambda _id: __import__("pathlib").Path("."))
    assert pipeline.produce(item["id"]) is True
    assert called == {"research": True, "video": True}


def test_paused_kind_still_blocks_non_sample(monkeypatch):
    item = {"id": "vertical-2026-12-10", "kind": "vertical", "status": "planned", "data": {}}
    monkeypatch.setattr(pipeline, "paused_kinds", lambda: {"vertical"})
    monkeypatch.setattr(pipeline.db, "get_item", lambda _id: item)
    monkeypatch.setattr(pipeline.writers, "research", lambda *_a: (_ for _ in ()).throw(AssertionError("no")))
    assert pipeline.produce(item["id"]) is False
