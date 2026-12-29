"""The regular schedule writes `sending` into the bucket before it sends a post, so a run that dies during the send
never makes the next run send it again."""
from __future__ import annotations

import shutil
import sqlite3
import sys
import threading
from datetime import timedelta

import pytest
import requests

from tfs import cli, db, hold, pipeline, state
from tfs.config import data_dir, now
from tfs.publish import meta, storage, threads, youtube_playlists
from tfs.publish.unclear import MAYBE

DB = "state/tfs.sqlite3"


class Died(BaseException):
    """The machine goes away: nothing after this point of the run happens."""


class Bucket:
    def __init__(self):
        self.objects, self.fail, self.before = {}, None, None

    def upload_file(self, path, bucket, key, **kw):
        if self.before:
            self.before(key)
        if self.fail and key == DB:
            raise self.fail
        self.objects[key] = open(path, "rb").read()

    def download_file(self, bucket, key, path):
        open(path, "wb").write(self.objects[key])

    def get_paginator(self, _):
        class P:
            def paginate(s, Bucket, Prefix):
                yield {"Contents": [{"Key": k} for k in sorted(self.objects) if k.startswith(Prefix)]}
        return P()

    def rows(self):
        """platform -> status, as the bucket's own copy of the DB has it."""
        f = data_dir().parent / "look.sqlite3"
        f.write_bytes(self.objects[DB])
        c = sqlite3.connect(f)
        try:
            return dict(c.execute("SELECT platform, status FROM posts").fetchall())
        finally:
            c.close()


@pytest.fixture
def world(monkeypatch, tmp_path):
    """A schedule with three posts due, saved in a pretend bucket, and a run that has pulled it."""
    monkeypatch.setenv("TFS_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    r2 = Bucket()
    monkeypatch.setenv("S3_BACKUP_BUCKET", "b")
    monkeypatch.setattr(storage, "_s3", lambda: r2)
    monkeypatch.setattr(state, "_pulled", False)
    monkeypatch.setattr(state, "_seen", {})
    monkeypatch.setattr(pipeline, "_sent", {})
    monkeypatch.setattr(pipeline, "_due", lambda p: True)
    monkeypatch.setattr(pipeline, "_notify_live", lambda *a: None)
    monkeypatch.setattr(pipeline, "reconcile", lambda: None)
    r2.told, r2.went = [], []
    monkeypatch.setattr(pipeline.notify, "send", lambda t: r2.told.append(t))
    slot = db.iso(now() + timedelta(hours=1))
    db.upsert_item("it1", "carousel", slot, "scheduled", {})
    for pl in ("tiktok_carousel", "instagram_carousel", "facebook_post"):
        db.queue_post("it1", pl, slot)
    state.push()
    new_run(monkeypatch)
    monkeypatch.setattr(pipeline, "_publish_one", lambda p: r2.went.append(p["platform"]) or ("published", "r"))
    return r2


def new_run(monkeypatch):
    """A blank machine: only the bucket is left."""
    shutil.rmtree(data_dir())
    data_dir().mkdir(exist_ok=True)
    monkeypatch.setattr(state, "_seen", {})
    monkeypatch.setattr(state, "_pulled", False)
    monkeypatch.setattr(pipeline, "_sent", {})
    state.pull()


def test_the_note_is_in_the_bucket_before_each_post_goes_out(world, monkeypatch):
    seen = []
    monkeypatch.setattr(pipeline, "_publish_one", lambda p: seen.append((p["platform"], world.rows())) or ("published", "r"))
    assert pipeline._publish_due() == 3
    assert [rows[pl] for pl, rows in seen] == ["sending"] * 3
    assert list(seen[1][1].values()).count("published") == 1        # the one before it is already on record there
    assert set(world.rows().values()) == {"published"}              # and the last one, without waiting for a push
    assert world.told == []


@pytest.mark.parametrize("out", [True, False])
def test_a_run_that_dies_during_a_send_is_never_followed_by_a_second_one(world, monkeypatch, out):
    def dies(p):
        if out:
            world.went.append(p["platform"])
        raise Died()
    with monkeypatch.context() as m:
        m.setattr(pipeline, "_publish_one", dies)
        with pytest.raises(Died):
            pipeline._publish_due()
    first = "tiktok_carousel"
    for n in range(3):                                              # three later runs
        new_run(monkeypatch)
        pipeline._publish_due()
    assert world.went.count(first) == (1 if out else 0)
    assert world.went.count("facebook_post") == world.went.count("instagram_carousel") == 1
    row = next(p for p in db.posts_for_item("it1") if p["platform"] == first)
    assert row["status"] == "failed" and row["error"].startswith(MAYBE)
    told = [t for t in world.told if "May have gone out" in t]
    assert len(told) == 1 and f"checked:{row['id']}" in told[0] and "Post for Me" in told[0]


def test_a_run_that_dies_right_after_a_pass_leaves_nothing_in_doubt(world, monkeypatch):
    pipeline._publish_due()                                         # and no push() after it
    new_run(monkeypatch)
    assert pipeline._publish_due() == 0 and len(world.went) == 3 and world.told == []


def test_nothing_is_sent_when_the_note_cannot_be_saved(world):
    world.fail = OSError("bucket down")
    for _ in range(3):
        assert pipeline._publish_due() == 0
    assert world.went == [] and len(db.queued_posts()) == 3
    assert len(world.told) == 1 and "nothing was sent" in world.told[0]
    world.fail = None
    assert pipeline._publish_due() == 3 and len(world.went) == 3    # it goes on by itself, once each


def test_a_note_that_cannot_be_written_or_put_back_still_goes_out_once(world, monkeypatch):
    real = db.finish_post
    world.fail = OSError("bucket down")

    def locked(post_id, status, *a, **k):
        if status == "queued":
            raise sqlite3.OperationalError("database is locked")
        return real(post_id, status, *a, **k)
    monkeypatch.setattr(db, "finish_post", locked)
    pipeline._publish_due()
    assert world.went == []
    world.fail = None
    monkeypatch.setattr(db, "finish_post", real)
    pipeline._publish_due()
    assert sorted(world.went) == ["facebook_post", "instagram_carousel", "tiktok_carousel"]
    assert not any("May have gone out" in t for t in world.told)


def test_a_clear_failure_is_still_an_ordinary_one(world, monkeypatch):
    monkeypatch.setattr(pipeline, "_publish_one", lambda p: 1 / 0)
    pipeline._publish_due()
    assert set(world.rows().values()) == {"failed"}
    assert not any((p["error"] or "").startswith(MAYBE) for p in db.posts_with_status("failed"))
    assert all("Publish failed" in t for t in world.told) and len(world.told) == 3


def test_the_packaging_check_comes_before_the_note(world, monkeypatch):
    seen = []
    monkeypatch.setattr(pipeline, "_ensure_packaging_checked", lambda item, d: seen.append(world.rows()))
    pipeline._publish_due()
    assert seen[0]["tiktok_carousel"] == "queued"


def test_a_process_that_never_pulled_leaves_the_bucket_alone(world, monkeypatch):
    before = dict(world.objects)
    monkeypatch.setattr(state, "_pulled", False)
    pipeline._publish_due()
    assert world.objects == before


def test_an_older_copy_never_lands_after_the_note(world):
    """push() takes its copy, then its upload is slow; the note's copy must still be the last one in."""
    slow, go = threading.Event(), threading.Event()

    def before(key):
        if threading.current_thread().name == "push" and key == DB:
            slow.set()
            go.wait(5)
    world.before = before
    t = threading.Thread(target=state.push, name="push")
    t.start()
    assert slow.wait(5)
    post = db.queued_posts()[0]
    db.finish_post(post["id"], "sending")
    note = threading.Thread(target=state.save_db, name="note")
    note.start()
    note.join(0.3)
    assert note.is_alive()                                          # it waits for its turn
    go.set()
    t.join(5), note.join(5)
    assert world.rows()[post["platform"]] == "sending"


def test_the_note_does_not_wait_for_a_long_media_upload(world):
    (data_dir() / "items" / "being_made").mkdir(parents=True)
    (data_dir() / "items" / "being_made" / "video.mp4").write_bytes(b"v")
    busy, go = threading.Event(), threading.Event()

    def before(key):
        if key.endswith("video.mp4"):
            busy.set()
            go.wait(5)
    world.before = before
    t = threading.Thread(target=state.push)
    t.start()
    assert busy.wait(5)
    note = threading.Thread(target=state.save_db)
    note.start()
    note.join(3)
    assert not note.is_alive()
    go.set()
    t.join(5)


def test_retry_and_hold_know_the_note(world, monkeypatch, capsys):
    post = db.queued_posts()[0]
    db.finish_post(post["id"], "sending")
    state.push()

    def retry(what):
        monkeypatch.setattr(sys, "argv", ["tfs", "retry", str(what)])
        cli.main()
        return post["id"] in {p["id"] for p in db.queued_posts()}
    assert not retry(post["id"]) and "NOT re-queued" in capsys.readouterr().out
    done = hold.run("test")
    assert any("NOT held" in d and post["platform"] in d for d in done)
    assert retry(f"checked:{post['id']}")


def test_no_key_in_an_error_text(monkeypatch):
    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "KEY123")
    monkeypatch.setattr(threads, "token", lambda: "KEY123")

    def drop(method, url, params=None, **kw):
        raise requests.ConnectionError(f"HTTPSConnectionPool: Max retries exceeded with url: {url}?{params}")
    monkeypatch.setattr(requests, "request", drop)
    monkeypatch.setattr(requests, "get", lambda url, **kw: drop("GET", url, **kw))
    creds = type("C", (), {"token": "KEY123", "refresh": lambda s, r: None})()
    monkeypatch.setattr("tfs.publish.youtube._creds", lambda: creds)
    import traceback
    for call in (lambda: meta._call("GET", "1/video_reels"), lambda: threads._call("GET", "me"),
                 youtube_playlists.granted_scopes):
        with pytest.raises(requests.ConnectionError) as e:
            call()
        assert "KEY123" not in str(e.value) + "".join(traceback.format_exception(e.value))


def book(item_id, *platforms):
    """A piece the main thread has just finished: its files are here, nothing of it is in the bucket yet."""
    d = data_dir() / "items" / item_id
    d.mkdir(parents=True)
    (d / "video.mp4").write_bytes(b"film")
    slot = db.iso(now() + timedelta(hours=1))
    db.upsert_item(item_id, "carousel", slot, "scheduled", {})
    for pl in platforms:
        db.queue_post(item_id, pl, slot)


def needs_the_file(world):
    def publish(p):
        if p["item_id"] == "new":
            assert (data_dir() / "items" / "new" / "video.mp4").read_bytes() == b"film"
        world.went.append((p["item_id"], p["platform"]))
        return "published", "r"
    return publish


def test_a_crash_right_after_a_piece_is_finished_still_leaves_its_files_for_the_next_run(world, monkeypatch):
    with db.conn() as c:
        c.execute("DELETE FROM posts")
    book("new", "tiktok_carousel", "facebook_post")

    def dies(p):
        raise Died()
    with monkeypatch.context() as m:
        m.setattr(pipeline, "_publish_one", dies)
        with pytest.raises(Died):
            pipeline._publish_due()
    monkeypatch.setattr(pipeline, "_publish_one", needs_the_file(world))
    new_run(monkeypatch)
    pipeline._publish_due()
    assert world.went == [("new", "facebook_post")]                 # the other platform goes out
    stuck = next(p for p in db.posts_for_item("new") if p["platform"] == "tiktok_carousel")
    monkeypatch.setattr(sys, "argv", ["tfs", "retry", f"checked:{stuck['id']}"])
    cli.main()                                                      # looked: it isn't there
    new_run(monkeypatch)
    pipeline._publish_due()
    assert world.went == [("new", "facebook_post"), ("new", "tiktok_carousel")]


def test_the_note_for_one_piece_carries_the_files_of_another_just_booked(world, monkeypatch):
    def publish(p):
        if p["item_id"] == "it1" and not (data_dir() / "items" / "new").exists():
            book("new", "threads_carousel")                         # the main thread finishes a piece meanwhile
        return needs_the_file(world)(p)
    monkeypatch.setattr(pipeline, "_publish_one", publish)
    pipeline._publish_due()
    assert "state/items/new/video.mp4" in world.objects


def test_nothing_is_sent_when_the_files_cannot_be_saved(world):
    book("new", "threads_carousel")

    def before(key):
        if key.endswith("video.mp4"):
            raise OSError("bucket down")
    world.before = before
    pipeline._publish_due()
    assert world.went == [] and "new" not in str(world.objects.keys())


def test_an_alert_that_breaks_does_not_fail_the_waiting_posts(world, monkeypatch):
    world.fail = OSError("bucket down")
    (data_dir() / "alert_sending_note.txt").write_text("")
    pipeline._publish_due()
    assert len(db.queued_posts()) == 3 and db.posts_with_status("failed") == []
    world.fail = None
    pipeline._publish_due()
    assert len(world.went) == 3


def test_an_old_ending_in_memory_never_requeues_a_later_send(world, monkeypatch):
    post = db.queued_posts()[0]
    monkeypatch.setattr(pipeline, "_sent", {post["id"]: ("queued", "", "")})

    def cut(p):
        raise Died()
    with monkeypatch.context() as m:
        m.setattr(pipeline, "_publish_one", cut)
        with pytest.raises(Died):
            pipeline._publish_due()
    pipeline._publish_due()                                         # the same process goes on
    assert post["platform"] not in world.went


def test_posts_that_waited_too_long_are_told_in_one_message(world):
    with db.conn() as c:
        c.execute("UPDATE posts SET slot_at=?", (db.iso(now() - timedelta(hours=7)),))
    pipeline._publish_due()
    pipeline._publish_due()
    assert world.went == [] and len(world.told) == 1 and "facebook_post" in world.told[0]


def test_a_journal_file_never_reaches_the_bucket(world):
    for name in ("tfs.sqlite3-journal", "tfs.sqlite3-wal", "note.txt"):
        (data_dir() / name).write_bytes(b"x")
    assert [f.name for f in state._changed(data_dir())] == ["note.txt"]


def test_an_error_type_that_needs_more_than_a_text_is_still_clean():
    from tfs.publish.unclear import no_link_in_errors
    with pytest.raises(requests.RequestException) as e:
        with no_link_in_errors("x"):
            raise requests.JSONDecodeError("url?token=KEY123", "doc", 0)
    assert "KEY123" not in str(e.value)
