"""A post that may have gone out is never sent again by a rerun; a clear refusal can be."""
from __future__ import annotations

import json
import sys
from datetime import timedelta
from types import SimpleNamespace

import pytest
import requests

from test_postforme_upload_retry import Service
from test_publish_file import MARK, setup
from tfs import publish_file as pf
from tfs.config import now
from tfs.publish import meta, postforme, threads, tiktok, youtube
from tfs.publish.unclear import MAYBE, Unclear, last_step


@pytest.fixture
def video(tmp_path):
    f = tmp_path / "v.mp4"
    f.write_bytes(b"film")
    return f


@pytest.fixture(autouse=True)
def no_waits(monkeypatch):
    for m in (meta, youtube, threads):
        monkeypatch.setattr(m.time, "sleep", lambda s: None)


# ---- Post for Me (Instagram, TikTok)
@pytest.mark.parametrize("answer", [requests.ReadTimeout("x?token=SECRET"), requests.ConnectionError("x?token=SECRET"),
                                    500, 502, 503, 504, 408, 409])
def test_a_lost_answer_to_the_post_request_is_unclear_and_sent_once(monkeypatch, video, answer):
    s = Service(monkeypatch, post=(answer,))
    with pytest.raises(Unclear) as e:
        postforme.create_post("tiktok", "c", [video], now(), title="t")
    assert s.calls["post"] == 1 and "SECRET" not in str(e.value) and "may have gone out" in str(e.value)


@pytest.mark.parametrize("answer", [400, 401, 403, 422, 429])
def test_a_refused_post_is_an_ordinary_failure(monkeypatch, video, answer):
    s = Service(monkeypatch, post=(answer,))
    with pytest.raises(postforme.ApiError):
        postforme.create_post("tiktok", "c", [video], now(), title="t")
    assert s.calls["post"] == 1


def test_a_failed_upload_is_an_ordinary_failure(monkeypatch, video):
    s = Service(monkeypatch, link=(502,))
    with pytest.raises(RuntimeError) as e:
        postforme.create_post("tiktok", "c", [video], now(), title="t")
    assert not isinstance(e.value, Unclear) and s.calls["post"] == 0


def test_a_reply_without_an_id_is_unclear(monkeypatch, video):
    monkeypatch.setattr(postforme, "account_id", lambda p: "acc")
    monkeypatch.setattr(postforme, "upload", lambda *a: "m")
    monkeypatch.setattr(postforme, "_call", lambda *a, **k: {})
    with pytest.raises(Unclear):
        postforme.create_post("tiktok", "c", [video], now(), title="t")


def test_a_slide_check_that_breaks_is_unclear_and_a_cancelled_carousel_is_not(monkeypatch, video):
    monkeypatch.setattr(postforme, "account_id", lambda p: "acc")
    monkeypatch.setattr(postforme, "upload", lambda path, p: path.name)
    other = video.with_name("w.jpg")
    seen = []

    def call(method, path, platform=None, **kw):
        seen.append(method)
        if method == "GET" and broken:
            raise requests.ReadTimeout("x")
        return {"id": "p1", "media": [{"url": "w.jpg"}, {"url": "v.mp4"}]}
    monkeypatch.setattr(postforme, "_call", call)
    broken = True
    with pytest.raises(Unclear):
        postforme.create_post("tiktok_carousel", "c", [video, other], now(), title="t")
    broken = False
    with pytest.raises(postforme.Cancelled):
        postforme.create_post("tiktok_carousel", "c", [video, other], now(), title="t")
    assert seen[-1] == "DELETE"


# ---- Meta (Facebook, Instagram) and Threads
def graph(monkeypatch, finish):
    """Meta's API: `finish` lists what the publishing request answers in turn."""
    monkeypatch.setenv("META_PAGE_ID", "1")
    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "t")
    tries = []

    def request(method, url, data=None, params=None, files=None, timeout=None):
        if (data or {}).get("upload_phase") == "start":
            return SimpleNamespace(status_code=200, json=lambda: {"video_id": "v1", "upload_url": "https://u"})
        if method == "GET":
            return SimpleNamespace(status_code=200, json=lambda: {"data": []})
        tries.append(url)
        step = finish[min(len(tries), len(finish)) - 1]
        if isinstance(step, Exception):
            raise step
        status, body = step
        return SimpleNamespace(status_code=status, json=lambda: body)
    monkeypatch.setattr(meta.requests, "request", request)
    monkeypatch.setattr(meta.requests, "post", lambda *a, **k: SimpleNamespace(raise_for_status=lambda: None))
    return tries


def err(message, code, status=400):
    return status, {"error": {"message": message, "code": code}}


UNKNOWN = err("An unknown error occurred", 1)
REFUSED = err("Invalid parameter", 100)


@pytest.mark.parametrize("finish,tries", [([requests.ReadTimeout("t")], 1), ([UNKNOWN], 3), ([err("Fatal", -1)], 1),
                                          ([err("Service temporarily unavailable", 2)], 1), ([err("Bad", 100, 500)], 1),
                                          ([UNKNOWN, REFUSED], 2), ([err("no code", None)], 1)])
def test_facebook_without_a_clear_answer_is_unclear(monkeypatch, video, finish, tries):
    seen = graph(monkeypatch, finish)
    with pytest.raises(Unclear):
        meta.fb_reel(video, "d")
    assert len(seen) == tries


def test_facebook_refusals_are_ordinary_and_a_good_answer_still_works(monkeypatch, video):
    graph(monkeypatch, [REFUSED])
    with pytest.raises(meta.GraphError):
        meta.fb_reel(video, "d")
    graph(monkeypatch, [(200, {"success": True})])
    assert meta.fb_reel(video, "d") == "v1"
    seen = graph(monkeypatch, [UNKNOWN, (200, {"success": True})])
    assert meta.fb_reel(video, "d") == "v1" and len(seen) == 2


def test_facebook_look_up_that_times_out_after_an_unknown_error_is_unclear(monkeypatch, video):
    graph(monkeypatch, [UNKNOWN])
    looks = []

    def look(*a):
        looks.append(1)
        if len(looks) > 1:
            raise requests.ReadTimeout("t")
    monkeypatch.setattr(meta, "_existing_reel", look)
    with pytest.raises(Unclear):
        meta.fb_reel(video, "d")


def test_facebook_failure_before_the_publishing_step_is_ordinary(monkeypatch, video):
    seen = graph(monkeypatch, [UNKNOWN])

    def post(*a, **k):
        raise requests.ReadTimeout("t")
    monkeypatch.setattr(meta.requests, "post", post)
    with pytest.raises(requests.ReadTimeout):
        meta.fb_reel(video, "d")
    assert seen == []


@pytest.mark.parametrize("answer,unclear", [(UNKNOWN, True), (requests.ReadTimeout("t"), True), (REFUSED, False)])
def test_the_other_publishing_requests_follow_the_same_rule(monkeypatch, answer, unclear):
    graph(monkeypatch, [answer])
    monkeypatch.setattr(threads, "token", lambda: "t")
    monkeypatch.setattr(threads, "_create", lambda *a, **k: {"id": "c"})
    monkeypatch.setattr(threads, "_wait_ready", lambda c: None)
    monkeypatch.setattr(meta, "_hosted_image_url", lambda p: "u")
    monkeypatch.setattr(meta, "_page_photo", lambda p: "ph")
    for send in (lambda: meta._publish("1", "c"), lambda: meta.fb_photos(["a"], "m"), lambda: threads.carousel(["a"], "m")):
        with pytest.raises(Unclear if unclear else meta.GraphError):
            send()


@pytest.mark.parametrize("answers,unclear", [(["unknown error"], True), (["unknown error", "Invalid"], True)])
def test_a_long_facebook_video_follows_the_same_rule(monkeypatch, video, answers, unclear):
    monkeypatch.setenv("META_PAGE_ID", "1")
    monkeypatch.setattr(meta, "_existing_video", lambda *a: None)
    n = []

    def call(page, files=None, **p):
        if p["upload_phase"] == "start":
            return {"upload_session_id": "s", "video_id": "v", "start_offset": 0, "end_offset": 4}
        if p["upload_phase"] == "transfer":
            return {"start_offset": 4, "end_offset": 4}
        n.append(1)
        m = answers[min(len(n), len(answers)) - 1]
        raise meta.GraphError(m, 1 if "unknown" in m else 100)
    monkeypatch.setattr(meta, "_video_call", call)
    with pytest.raises(Unclear):
        meta.fb_video(video, "t", "d")


# ---- YouTube
class HttpError(Exception):
    def __init__(self, status):
        self.resp = SimpleNamespace(status=status)


def tube(monkeypatch, steps, began=True, thumb=None):
    request = SimpleNamespace(resumable_uri="https://up" if began else None, n=0)

    def next_chunk():
        request.n += 1
        assert request.n < 20, "looping"
        step = steps[min(request.n, len(steps)) - 1]
        if isinstance(step, Exception):
            raise step
        return None, step
    request.next_chunk = next_chunk

    def set_thumb(**k):
        raise thumb
    api = SimpleNamespace(videos=lambda: SimpleNamespace(insert=lambda **k: request),
                          thumbnails=lambda: SimpleNamespace(set=set_thumb))
    monkeypatch.setattr(youtube, "api", lambda: api)
    monkeypatch.setattr(youtube, "HttpError", HttpError)
    monkeypatch.setattr(youtube, "MediaFileUpload", lambda *a, **k: None)
    return request


@pytest.mark.parametrize("steps,began,unclear,tries", [
    ([OSError("eof")], True, True, 6), ([HttpError(503)], True, True, 6), ([OSError("eof"), HttpError(404)], True, True, 2), ([HttpError(408)], True, True, 1),
    ([ValueError("odd")], True, True, 1), ([{}], True, True, 1),
    ([OSError("eof")], False, False, 6), ([HttpError(403)], False, False, 1), ([HttpError(400)], True, False, 1),
    ([ValueError("odd")], False, False, 1)])
def test_youtube(monkeypatch, video, steps, began, unclear, tries):
    r = tube(monkeypatch, steps, began)
    with pytest.raises(Exception) as e:
        youtube.upload(video, "t", "d", ["a"], now())
    assert isinstance(e.value, Unclear) is unclear and r.n == tries


def test_youtube_thumbnail_failure_never_uploads_the_video_again(monkeypatch, video):
    tube(monkeypatch, [{"id": "vid1"}], thumb=OSError("x"))
    with pytest.raises(Unclear) as e:
        youtube.upload(video, "t", "d", ["a"], now(), thumbnail=video)
    assert "vid1" in str(e.value)


def test_tiktok_direct(monkeypatch, video):
    monkeypatch.setattr(tiktok, "_access_token", lambda: "t")
    monkeypatch.setattr(tiktok.requests, "post", lambda *a, **k: SimpleNamespace(
        json=lambda: {"data": {"upload_url": "https://u", "publish_id": "p"}}))

    def put(*a, **k):
        raise requests.ReadTimeout("t")
    monkeypatch.setattr(tiktok.requests, "put", put)
    with pytest.raises(Unclear):
        tiktok.post_video(video, "c")


def test_an_error_nobody_thought_of_is_unclear():
    with pytest.raises(Unclear):
        with last_step("X"):
            raise KeyError("id")


# ---- the one-off request (publish_file)
def test_an_unclear_platform_is_never_tried_again_and_the_rest_goes_on(monkeypatch):
    s3, went, sent = setup(monkeypatch, fail={"facebook_reel": Unclear("Facebook", "ReadTimeout"),
                                              "tiktok": RuntimeError("refused")})
    with pytest.raises(pf.ByHand) as e:
        pf.run("publish/x")
    assert str(e.value) == "publish/x: facebook_reel gave no clear answer; check by hand"
    assert went == ["youtube_shorts", "instagram_reel"]
    entry = json.loads(s3.objects[MARK])["platforms"]["facebook_reel"]
    assert entry["ok"] is False and entry["started"] and "may have gone out" in entry["error"]
    assert "? facebook_reel: MAY HAVE GONE OUT, a rerun will not try it" in sent[0]
    assert "Failed: tiktok. A rerun will try only that one." in sent[0]
    tried = []
    monkeypatch.setattr(pf, "_post", lambda pl, v, p: tried.append(pl) or ("id", "link"))
    for _ in range(3):                                         # any number of reruns
        with pytest.raises(pf.ByHand):
            pf.run("publish/x")
    assert tried == ["tiktok"]                                 # the clear failure, once; never facebook_reel
    assert "facebook_reel: gave no clear answer on an earlier run, not tried again" in sent[-1]


def test_after_a_look_by_hand_the_record_is_set_right_and_a_rerun_finishes(monkeypatch):
    s3, went, sent = setup(monkeypatch, fail={"tiktok": Unclear("Post for Me", "502")})
    with pytest.raises(pf.ByHand):
        pf.run("publish/x")
    monkeypatch.setattr(pf, "_post", lambda pl, v, p: went.append(pl) or ("id", "link"))
    marker = json.loads(s3.objects[MARK])
    marker["platforms"]["tiktok"] = {"ok": False}              # looked: it isn't there
    s3.objects[MARK] = json.dumps(marker).encode()
    pf.run("publish/x")
    assert went.count("tiktok") == 1 and json.loads(s3.objects[MARK])["complete"] is True


def test_the_message_does_not_claim_nothing_was_posted(monkeypatch):
    s3, went, sent = setup(monkeypatch, fail={"tiktok": Unclear("Post for Me", "502")})
    s3.objects["publish/x/post.json"] = json.dumps(
        json.loads(s3.objects["publish/x/post.json"]) | {"platforms": ["tiktok"]}).encode()
    with pytest.raises(pf.ByHand):
        pf.run("publish/x")
    assert sent[0].startswith("? Not sure if anything was posted: T")


# ---- the regular schedule and `tfs retry`
def test_the_schedule_marks_it_and_retry_refuses_until_it_was_checked(monkeypatch, capsys):
    from tfs import cli, db, pipeline, state
    slot = (now() + timedelta(hours=1)).isoformat()
    db.upsert_item("it1", "carousel", slot, "scheduled", {})
    for pl in ("tiktok_carousel", "instagram_carousel", "facebook_post", "threads_carousel"):
        db.queue_post("it1", pl, slot)
    faults = {"tiktok_carousel": Unclear("Post for Me", "502"), "instagram_carousel": RuntimeError("refused")}

    def publish(post):
        if post["platform"] in faults:
            raise faults[post["platform"]]
        return "published", "r1"
    sent = []
    monkeypatch.setattr(pipeline, "_due", lambda p: True)
    monkeypatch.setattr(pipeline, "_publish_one", publish)
    monkeypatch.setattr(pipeline, "_notify_live", lambda *a: None)
    monkeypatch.setattr(pipeline, "reconcile", lambda: None)
    monkeypatch.setattr(pipeline.notify, "send", lambda t: sent.append(t))
    monkeypatch.setattr(state, "enabled", lambda: False)
    pipeline._publish_due()
    ids = {p["platform"]: p["id"] for p in db.posts_for_item("it1")}
    tk, ig, fb = ids["tiktok_carousel"], ids["instagram_carousel"], ids["facebook_post"]
    failed = {p["id"]: p["error"] for p in db.posts_with_status("failed")}
    assert set(failed) == {tk, ig} and failed[tk].startswith(MAYBE) and not failed[ig].startswith(MAYBE)
    assert any(f"checked:{tk}" in t and "May have gone out" in t for t in sent)

    def retry(what):
        monkeypatch.setattr(sys, "argv", ["tfs", "retry", str(what)])
        cli.main()
        return {p["id"] for p in db.queued_posts()}
    assert retry(tk) == set() and "NOT re-queued" in capsys.readouterr().out
    assert retry(fb) == set()                                  # one that is out is not sent again either
    assert retry("failed") == {ig}
    assert retry("it1") == {ig}
    assert retry(f"checked:{tk}") == {ig, tk}


def one_post(monkeypatch, platform="tiktok_carousel"):
    from tfs import db, pipeline
    slot = (now() + timedelta(hours=1)).isoformat()
    db.upsert_item("it1", "carousel", slot, "scheduled", {})
    db.queue_post("it1", platform, slot)
    sent, went = [], []
    monkeypatch.setattr(pipeline, "_due", lambda p: True)
    monkeypatch.setattr(pipeline, "reconcile", lambda: None)
    monkeypatch.setattr(pipeline.notify, "send", lambda t: sent.append(t))
    monkeypatch.setattr(pipeline, "_sent", {})
    return db, pipeline, sent, went


@pytest.mark.parametrize("answer", ["out", "unclear"])
def test_a_record_that_does_not_save_never_sends_the_post_again(monkeypatch, answer):
    db, pipeline, sent, went = one_post(monkeypatch)

    def publish(post):
        went.append(post["id"])
        if answer == "unclear":
            raise Unclear("Post for Me", "502")
        return "submitted", "r1"
    monkeypatch.setattr(pipeline, "_publish_one", publish)
    real = db.finish_post

    def locked(post_id, status, *a, **k):
        if status != "sending":                                # the note saves, the record after the send does not
            raise RuntimeError("database is locked")
        return real(post_id, status, *a, **k)
    monkeypatch.setattr(db, "finish_post", locked)
    pipeline._publish_due()
    pipeline._publish_due()
    assert len(went) == 1 and db.queued_posts() == [] and [p["id"] for p in db.posts_with_status("sending")] == went
    monkeypatch.setattr(db, "finish_post", real)
    pipeline._publish_due()
    row = db.posts_for_item("it1")[0]
    assert len(went) == 1 and pipeline._sent == {}
    assert (row["status"], row["remote_id"]) == (("submitted", "r1") if answer == "out" else ("failed", ""))
    assert answer == "out" or row["error"].startswith(MAYBE)


def test_a_live_message_that_breaks_does_not_make_the_post_failed(monkeypatch):
    db, pipeline, sent, went = one_post(monkeypatch)
    monkeypatch.setattr(pipeline, "_publish_one", lambda p: ("published", "r1"))
    monkeypatch.setattr(pipeline, "_notify_live", lambda *a: 1 / 0)
    assert pipeline._publish_due() == 1
    assert db.posts_for_item("it1")[0]["status"] == "published" and sent == []


@pytest.mark.parametrize("platform,place", [("tiktok_carousel", "Post for Me"), ("youtube_shorts", "YouTube Studio")])
def test_the_message_says_where_a_held_post_shows(monkeypatch, platform, place):
    db, pipeline, sent, went = one_post(monkeypatch, platform)

    def publish(post):
        raise Unclear("X", "502")
    monkeypatch.setattr(pipeline, "_publish_one", publish)
    pipeline._publish_due()
    assert place in sent[0].split("\n")[1] and "checked:" in sent[0]


def test_instagram_direct_does_not_retry_an_unclear_answer(monkeypatch):
    seen = graph(monkeypatch, [err("Media not ready", 1, 500), err("already published", 100)])
    with pytest.raises(Unclear):
        meta._publish("1", "c")
    assert len(seen) == 1


def test_a_late_save_is_not_turned_into_a_missed_slot(monkeypatch):
    db, pipeline, sent, went = one_post(monkeypatch)
    row = db.queued_posts()[0]
    with db.conn() as c:
        c.execute("UPDATE posts SET status='sending', slot_at=?", ((now() - timedelta(hours=7)).isoformat(),))
    monkeypatch.setattr(pipeline, "_sent", {row["id"]: ("submitted", "r1", "")})
    monkeypatch.setattr(pipeline, "_publish_one", lambda p: pytest.fail("sent again"))
    pipeline._publish_due()
    assert db.posts_for_item("it1")[0]["status"] == "submitted"
