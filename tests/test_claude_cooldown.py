"""Idle Claude spend: scout and creative director stay off while every producing kind is paused, and a confirmed
usage limit opens a cooldown during which nothing starts Claude. No real model or network call can run here."""
from __future__ import annotations

import json
import subprocess
from datetime import timedelta

import pytest


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TFS_DATA_DIR", str(tmp_path))
    yield tmp_path


@pytest.fixture(autouse=True)
def no_real_calls(monkeypatch):
    """Any real Claude CLI run, Anthropic API client or relay request fails the test."""
    from tfs import llm

    def boom(*a, **k):
        raise AssertionError("a real model or network call was attempted")

    monkeypatch.setattr(llm.subprocess, "run", boom)
    monkeypatch.setattr(llm, "client", boom)
    monkeypatch.setattr(llm, "ask", boom)
    monkeypatch.setenv("SUBSCRIPTION_DISPATCH_TOKEN", "")


def _fake_run(calls, result):
    def run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, stdout=json.dumps({"is_error": True, "result": result}), stderr="")
    return run


# ---------------------------------------------------------------- the marker
def test_start_sets_five_hours_by_default_and_expires(data_dir):
    from tfs import cooldown
    from tfs.config import now

    until = cooldown.start("You've hit your limit")
    assert timedelta(hours=4, minutes=59) < until - now() <= timedelta(hours=5)
    assert cooldown.active()
    (data_dir / cooldown.FILE).write_text(json.dumps({"until": (now() - timedelta(minutes=1)).isoformat()}))
    assert not cooldown.active()


def test_reset_time_in_the_message_is_used_and_never_shortened(data_dir):
    from tfs import cooldown
    from tfs.config import now

    epoch = int((now() + timedelta(hours=2)).timestamp())
    until = cooldown.start(f"Claude AI usage limit reached|{epoch}")
    assert abs((until - now()).total_seconds() - 7200) < 5
    again = cooldown.start("You've hit your limit")           # a later 5 h default must not shorten an open one
    assert again == until or again > until


def test_absurd_reset_time_falls_back_to_five_hours(data_dir):
    from tfs import cooldown
    from tfs.config import now

    far = int((now() + timedelta(days=60)).timestamp())
    until = cooldown.start(f"Claude AI usage limit reached|{far}")
    assert until - now() <= timedelta(hours=5)


def test_unreadable_marker_is_no_cooldown(data_dir):
    from tfs import cooldown

    (data_dir / cooldown.FILE).write_text("not json")
    assert not cooldown.active()


# ---------------------------------------------------------------- llm._claude
def test_confirmed_limit_starts_cooldown_then_blocks_the_next_call(monkeypatch):
    from tfs import cooldown, llm

    calls: list = []
    monkeypatch.setattr(llm.shutil, "which", lambda n: "claude")
    monkeypatch.setattr(llm.subprocess, "run", _fake_run(calls, "You've hit your session limit · resets 3pm"))
    with pytest.raises(llm.UsageLimitError):
        llm._claude("trend_scout", "hi", [])
    assert len(calls) == 1 and cooldown.active()
    with pytest.raises(llm.UsageLimitError, match="cooldown"):
        llm._claude("trend_scout", "hi", [])
    assert len(calls) == 1                                     # the second call never started Claude


def test_ordinary_rate_limit_is_not_a_quota(monkeypatch):
    from tfs import cooldown, llm

    calls: list = []
    monkeypatch.setattr(llm.shutil, "which", lambda n: "claude")
    monkeypatch.setattr(llm.subprocess, "run", _fake_run(calls, "API Error: 429 rate_limit_error, try again"))
    with pytest.raises(RuntimeError) as e:
        llm._claude("trend_scout", "hi", [])
    assert not isinstance(e.value, llm.UsageLimitError) and not cooldown.active()


# ---------------------------------------------------------------- scout and creative director gating
@pytest.fixture
def tick_env(monkeypatch):
    from tfs import db, pipeline

    scouts: list = []
    monkeypatch.setattr(db, "last_scout_at", lambda: None)             # always stale
    monkeypatch.setattr(pipeline.trend_scout, "run", lambda: scouts.append(1) or [])
    monkeypatch.setattr(pipeline, "plan_upcoming", lambda: [])
    monkeypatch.setattr(pipeline, "expire_stale", lambda: None)
    monkeypatch.setattr(db, "items_with_status", lambda *s: [])
    monkeypatch.setattr(pipeline.slots, "is_live", lambda *a, **k: True)
    return scouts


def test_scout_skipped_while_every_kind_is_paused(tick_env, monkeypatch):
    from tfs import pipeline

    monkeypatch.setattr(pipeline, "paused_kinds", lambda: {"vertical", "long_form", "carousel"})
    pipeline.tick(max_produce=0)
    assert tick_env == []


def test_scout_runs_when_a_producing_kind_is_on(tick_env, monkeypatch):
    from tfs import pipeline

    monkeypatch.setattr(pipeline, "paused_kinds", lambda: {"long_form", "carousel"})
    pipeline.tick(max_produce=0)
    assert tick_env == [1]


def test_scout_still_runs_during_cooldown_so_the_relay_path_handles_it(tick_env, monkeypatch):
    from tfs import cooldown, pipeline

    monkeypatch.setattr(pipeline, "paused_kinds", lambda: set())
    cooldown.start("You've hit your limit")
    pipeline.tick(max_produce=0)
    assert tick_env == [1]


def test_scout_skipped_when_the_schedule_is_not_live(tick_env, monkeypatch):
    from tfs import pipeline

    monkeypatch.setattr(pipeline, "paused_kinds", lambda: set())
    monkeypatch.setattr(pipeline.slots, "is_live", lambda *a, **k: False)
    pipeline.tick(max_produce=0)
    assert tick_env == []


def test_creative_director_follows_the_same_gate(monkeypatch):
    from tfs import cooldown, pipeline
    from tfs.agents import creative

    runs: list = []
    monkeypatch.setattr(creative, "due", lambda: True)
    monkeypatch.setattr(creative, "run", lambda: runs.append(1))
    monkeypatch.setattr(pipeline.slots, "is_live", lambda *a, **k: True)
    monkeypatch.setattr(pipeline, "paused_kinds", lambda: {"vertical", "long_form", "carousel"})
    pipeline._creative_review()
    assert runs == []
    monkeypatch.setattr(pipeline, "paused_kinds", lambda: {"long_form", "carousel"})
    pipeline._creative_review()
    assert runs == [1]
    cooldown.start("You've hit your limit")
    pipeline._creative_review()
    assert runs == [1, 1]                       # a cooldown does not gate it; _claude() raises at once


# ---------------------------------------------------------------- sample
def test_sample_runs_during_cooldown_and_a_marker_upload_error_cannot_hide_it(monkeypatch):
    from tfs import cooldown, sample, state

    monkeypatch.setattr(state, "pull_cooldown", lambda: None)
    monkeypatch.setattr(state, "push_cooldown", lambda: (_ for _ in ()).throw(OSError("R2 down")))
    monkeypatch.setattr(sample, "_run", lambda kind: "done")
    cooldown.start("You've hit your limit")
    assert sample.run("vertical") == "done"
