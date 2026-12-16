"""One-off publish of an approved video (publish_file.py), offline: every platform tried, failures isolated."""
import json

from tfs import publish_file as pf


class FakeS3:
    def __init__(self, objects):
        self.objects = objects

    def download_file(self, bucket, key, path):
        open(path, "wb").write(self.objects[key])

    def put_object(self, Bucket, Key, Body, ContentType=None):
        if self.fail_put and self.fail_put(Key):
            raise self.fail_put(Key)
        self.objects[Key] = Body

    fail_put = fail_get = None

    def get_object(self, Bucket, Key):
        import io
        if self.fail_get:
            raise self.fail_get
        if Key not in self.objects:
            raise Gone()
        return {"Body": io.BytesIO(self.objects[Key])}


class Gone(Exception):
    """What the store raises for a key that is not there."""
    response = {"Error": {"Code": "NoSuchKey"}}


class Died(BaseException):
    """The process ending in the middle of a run."""


def test_publishes_each_platform_and_isolates_failures(monkeypatch):
    post = {"title": "T", "youtube_description": "d", "tags": ["a"], "facebook": "f", "instagram": "i", "tiktok": "t"}
    s3 = FakeS3({"publish/x/video.mp4": b"v", "publish/x/post.json": json.dumps(post).encode()})
    monkeypatch.setattr(pf.state, "_s3", lambda: s3)
    monkeypatch.setattr(pf.state, "_bucket", lambda: "b")
    sent = []
    monkeypatch.setattr(pf.notify, "send", lambda text: sent.append(text))

    def fake_post(platform, video, p):
        if platform == "instagram_reel":
            raise RuntimeError("Graph API: media not ready")
        return f"id-{platform}", f"https://example/{platform}"
    monkeypatch.setattr(pf, "_post", fake_post)
    res = pf.run("publish/x")
    assert [k for k, v in res.items() if v["ok"]] == ["youtube_shorts", "facebook_reel", "tiktok"]
    assert res["instagram_reel"]["ok"] is False and "not ready" in res["instagram_reel"]["error"]
    assert json.loads(s3.objects["publish/x/result.json"]) == res
    assert "🟢 youtube_shorts" in sent[0] and "❌ instagram_reel" in sent[0]


POST = {"title": "T", "youtube_description": "d", "tags": ["a"], "facebook": "f", "instagram": "i", "tiktok": "t"}
ALL = ["youtube_shorts", "facebook_reel", "instagram_reel", "tiktok"]
MARK = "publish/x/published.json"


def setup(monkeypatch, fail=()):
    """(the fake store, the platforms posted so far, the messages sent). `fail`: platforms whose post raises."""
    s3 = FakeS3({"publish/x/video.mp4": b"v", "publish/x/post.json": json.dumps(POST).encode()})
    monkeypatch.setattr(pf.state, "_s3", lambda: s3)
    monkeypatch.setattr(pf.state, "_bucket", lambda: "b")
    went, sent = [], []
    monkeypatch.setattr(pf.notify, "send", lambda text: sent.append(text))

    def fake_post(platform, video, p):
        if platform in fail:
            raise fail[platform] if isinstance(fail, dict) else RuntimeError("no")
        went.append(platform)
        return f"id-{platform}", f"https://example/{platform}"
    monkeypatch.setattr(pf, "_post", fake_post)
    return s3, went, sent


def done(platform):
    return {"ok": True, "id": f"id-{platform}", "link": f"https://example/{platform}"}


def test_the_first_run_posts_and_writes_the_marker_and_the_second_posts_nothing(monkeypatch, caplog):
    s3, went, sent = setup(monkeypatch)
    pf.run("publish/x")
    marker = json.loads(s3.objects[MARK])
    assert went == ALL and len(sent) == 1
    assert marker["key"] == "publish/x" and marker["complete"] is True and marker["platforms"] == {pl: done(pl) for pl in ALL}
    assert sorted(marker) == ["complete", "key", "platforms", "updated"]
    before = dict(s3.objects)
    s3.download_file = None                                    # not even the video is fetched
    with caplog.at_level("INFO"):
        assert pf.run("publish/x") == marker["platforms"]
    assert went == ALL and len(sent) == 1 and s3.objects == before
    assert [r.message for r in caplog.records] == ["publish-file publish/x: already published (published.json), nothing posted"]


def test_the_marker_is_there_as_soon_as_the_first_platform_is_out(monkeypatch):
    s3, went, _ = setup(monkeypatch)
    seen = []
    real = s3.put_object
    s3.put_object = lambda **k: (real(**k), seen.append((list(went), json.loads(k["Body"]))))
    pf.run("publish/x")
    marks = [(w, m) for w, m in seen if "platforms" in m and "key" in m]
    assert len(marks) == 8                                     # before and after each of four platforms
    first_out = next(m for w, m in marks if w == ["youtube_shorts"])
    assert first_out["platforms"] == {"youtube_shorts": done("youtube_shorts")} and first_out["complete"] is False
    assert marks[0][0] == [] and set(marks[0][1]["platforms"]["youtube_shorts"]) == {"ok", "started"}
    assert [m["complete"] for _, m in marks] == [False] * 7 + [True]


def test_a_run_that_died_after_the_first_platform_posts_only_the_rest_when_started_again(monkeypatch):
    s3, went, sent = setup(monkeypatch)
    calls = []
    real = pf._mark

    def mark(s3_, bucket, key, platforms, wanted):             # dies as it turns to the second platform
        calls.append(1)
        if len(calls) == 3:
            raise Died()
        return real(s3_, bucket, key, platforms, wanted)
    monkeypatch.setattr(pf, "_mark", mark)
    try:
        pf.run("publish/x")
    except Died:
        pass
    assert went == ["youtube_shorts"] and sent == []
    assert json.loads(s3.objects[MARK])["platforms"] == {"youtube_shorts": done("youtube_shorts")}
    monkeypatch.setattr(pf, "_mark", real)
    again = pf.run("publish/x")
    assert went == ALL and went.count("youtube_shorts") == 1 and list(again) == ALL[1:]
    marker = json.loads(s3.objects[MARK])
    assert marker["complete"] is True and marker["platforms"] == {pl: done(pl) for pl in ALL}
    assert json.loads(s3.objects["publish/x/result.json"]) == marker["platforms"]
    assert pf.run("publish/x") == marker["platforms"] and went == ALL


def test_a_post_that_was_started_and_never_recorded_is_not_tried_again(monkeypatch):
    s3, went, sent = setup(monkeypatch, fail={"facebook_reel": Died()})
    try:
        pf.run("publish/x")
    except Died:
        pass
    assert went == ["youtube_shorts"]
    monkeypatch.setattr(pf, "_post", lambda platform, video, p: went.append(platform) or ("id-" + platform, "https://example/" + platform))
    again = pf.run("publish/x")
    assert went == ["youtube_shorts", "instagram_reel", "tiktok"] and list(again) == ["instagram_reel", "tiktok"]
    marker = json.loads(s3.objects[MARK])
    assert marker["complete"] is False and set(marker["platforms"]["facebook_reel"]) == {"ok", "started"}
    assert sent == [sent[0]] and sent[0].endswith(
        "? facebook_reel: started on an earlier run and never recorded, not tried again: check it by hand")
    assert pf.run("publish/x") == marker["platforms"] and went == ["youtube_shorts", "instagram_reel", "tiktok"]


def test_a_platform_that_failed_is_the_only_one_tried_on_the_next_run(monkeypatch):
    s3, went, sent = setup(monkeypatch, fail=("instagram_reel",))
    first = pf.run("publish/x")
    assert went == ["youtube_shorts", "facebook_reel", "tiktok"] and first["instagram_reel"] == {"ok": False, "error": "no"}
    assert json.loads(s3.objects[MARK])["complete"] is False
    monkeypatch.setattr(pf, "_post", lambda platform, video, p: went.append(platform) or ("id-" + platform, "https://example/" + platform))
    assert pf.run("publish/x") == {"instagram_reel": done("instagram_reel")}
    assert went == ["youtube_shorts", "facebook_reel", "tiktok", "instagram_reel"]
    assert json.loads(s3.objects[MARK])["complete"] is True


def test_a_marker_that_cannot_be_read_or_written_posts_nothing(monkeypatch):
    import pytest
    s3, went, sent = setup(monkeypatch)
    for fault in (RuntimeError("timed out"), type("Denied", (Exception,), {"response": {"Error": {"Code": "AccessDenied"}}})("denied")):
        s3.fail_get = fault
        with pytest.raises(pf.MarkerError) as e:
            pf.run("publish/x")
        assert "could not be read" in str(e.value) and "nothing was posted" in str(e.value) and type(fault).__name__ in str(e.value)
    s3.fail_get = None
    for body in (b"not json", b"[]", b'{"platforms": []}', b'{"platforms": {"tiktok": true}}'):
        s3.objects[MARK] = body
        with pytest.raises(pf.MarkerError) as e:
            pf.run("publish/x")
        assert str(e.value) == "publish/x/published.json is not a marker this code can read, so nothing was posted"
    del s3.objects[MARK]
    s3.fail_put = lambda key: RuntimeError("store down") if key == MARK else None
    with pytest.raises(pf.MarkerError) as e:
        pf.run("publish/x")
    assert "could not be written before youtube_shorts" in str(e.value) and "so it was not posted" in str(e.value)
    assert went == [] and sent == [] and MARK not in s3.objects


def test_a_marker_uploaded_by_hand_for_a_request_posted_before_this_check_stops_it(monkeypatch):
    s3, went, sent = setup(monkeypatch)
    s3.objects[MARK] = json.dumps({"key": "publish/x", "complete": True, "platforms": {}}).encode()
    assert pf.run("publish/x") == {} and went == [] and sent == []
