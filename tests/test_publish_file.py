"""One-off publish of an approved video (publish_file.py), offline: every platform tried, failures isolated."""
import json

from tfs import publish_file as pf


class FakeS3:
    def __init__(self, objects):
        self.objects = objects

    def download_file(self, bucket, key, path):
        open(path, "wb").write(self.objects[key])

    def put_object(self, Bucket, Key, Body, ContentType=None):
        fault = self.fail_put and self.fail_put(Key)
        if fault:
            raise fault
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


BY_HAND = "? {}: started on an earlier run and never recorded, not tried again: check it by hand"
NOTHING, NOW = chr(0x274C) + " Nothing new was posted: T", chr(0x1F4E3) + " Published now: T"
GREEN, RED = chr(0x1F7E2), chr(0x274C)


def post_all(went):
    return lambda platform, video, p: went.append(platform) or ("id-" + platform, "https://example/" + platform)


def test_a_post_that_was_started_and_never_recorded_is_not_tried_again_and_every_run_says_so_and_fails(monkeypatch):
    import pytest
    s3, went, sent = setup(monkeypatch, fail={"facebook_reel": Died()})
    with pytest.raises(Died):
        pf.run("publish/x")
    assert went == ["youtube_shorts"] and sent == []
    monkeypatch.setattr(pf, "_post", post_all(went))
    with pytest.raises(pf.ByHand) as e:                        # the rest is done first, then the run fails
        pf.run("publish/x")
    assert str(e.value) == "publish/x: facebook_reel started on an earlier run and never recorded; check by hand"
    assert went == ["youtube_shorts", "instagram_reel", "tiktok"]
    marker = json.loads(s3.objects[MARK])
    assert marker["complete"] is False and set(marker["platforms"]["facebook_reel"]) == {"ok", "started"}
    assert sent == [f"{NOW}\n{GREEN} instagram_reel: https://example/instagram_reel\n{GREEN} tiktok: https://example/tiktok\n"
                    + BY_HAND.format("facebook_reel")]
    for n in (2, 3):                                           # with nothing else to do it still says so, and still fails
        with pytest.raises(pf.ByHand):
            pf.run("publish/x")
        assert went == ["youtube_shorts", "instagram_reel", "tiktok"] and len(sent) == n
        assert sent[-1] == f"{NOTHING}\n" + BY_HAND.format("facebook_reel")
    assert json.loads(s3.objects[MARK]) == marker


def test_the_only_platform_left_started_is_never_a_silent_green_run(monkeypatch):
    import pytest
    s3, went, sent = setup(monkeypatch, fail={"tiktok": Died()})
    s3.objects["publish/x/post.json"] = json.dumps(POST | {"platforms": ["tiktok"]}).encode()
    with pytest.raises(Died):
        pf.run("publish/x")
    monkeypatch.setattr(pf, "_post", post_all(went))
    s3.download_file = lambda bucket, key, path: (None if key.endswith("post.json") else 1 / 0) or open(path, "wb").write(
        s3.objects[key])                                       # the video is not fetched for nothing
    for n in (1, 2):
        with pytest.raises(pf.ByHand) as e:
            pf.run("publish/x")
        assert str(e.value) == "publish/x: tiktok started on an earlier run and never recorded; check by hand"
        assert went == [] and sent == [f"{NOTHING}\n" + BY_HAND.format("tiktok")] * n


def test_a_name_given_twice_is_posted_once(monkeypatch):
    s3, went, sent = setup(monkeypatch)
    s3.objects["publish/x/post.json"] = json.dumps(POST | {"platforms": ["tiktok", "youtube_shorts", "tiktok", "tiktok"]}).encode()
    assert list(pf.run("publish/x")) == ["tiktok", "youtube_shorts"] and went == ["tiktok", "youtube_shorts"]
    assert sent == [f"{NOW}\n{GREEN} tiktok: https://example/tiktok\n{GREEN} youtube_shorts: https://example/youtube_shorts"]
    assert json.loads(s3.objects[MARK])["complete"] is True


def test_a_record_that_cannot_be_saved_after_a_post_stops_the_run_and_tells_what_went_out(monkeypatch):
    import pytest
    s3, went, sent = setup(monkeypatch)
    puts = []
    s3.fail_put = lambda key: (puts.append(key) or len(puts) == 4) and RuntimeError("store down")    # after platform 2
    with pytest.raises(pf.MarkerError) as e:
        pf.run("publish/x")
    assert str(e.value) == "publish/x/published.json could not be saved after facebook_reel (RuntimeError: store down)"
    assert went == ["youtube_shorts", "facebook_reel"]         # nothing after the one that could not be recorded
    assert sent == [f"{NOW}\n{GREEN} youtube_shorts: https://example/youtube_shorts\n{GREEN} facebook_reel: "
                    f"https://example/facebook_reel\nRECORD NOT SAVED: {e.value}. Went out on this run: youtube_shorts, "
                    "facebook_reel. Went out before: nothing. Check the platforms before any rerun."]
    # the marker still says facebook_reel was started, so the next run does not post it again
    s3.fail_put = None
    with pytest.raises(pf.ByHand):
        pf.run("publish/x")
    assert went == ["youtube_shorts", "facebook_reel", "instagram_reel", "tiktok"]


def test_a_record_that_cannot_be_written_before_a_later_platform_tells_which_went_out(monkeypatch):
    import pytest
    s3, went, sent = setup(monkeypatch)
    puts = []
    s3.fail_put = lambda key: (puts.append(key) or len(puts) == 3) and RuntimeError("store down")    # before platform 2
    with pytest.raises(pf.MarkerError) as e:
        pf.run("publish/x")
    assert str(e.value) == ("publish/x/published.json could not be written before facebook_reel (RuntimeError: store "
                            "down), so it was not posted")
    assert went == ["youtube_shorts"]
    assert sent == [f"{NOW}\n{GREEN} youtube_shorts: https://example/youtube_shorts\nRECORD NOT SAVED: {e.value}. Went "
                    "out on this run: youtube_shorts. Went out before: nothing. Check the platforms before any rerun."]
    s3.fail_put = lambda key: key.endswith("result.json") and RuntimeError("store down")
    with pytest.raises(pf.MarkerError) as e:                   # and the result file, after everything went out
        pf.run("publish/x")
    assert str(e.value) == "publish/x/result.json could not be saved (RuntimeError: store down)"
    assert went == ALL and sent[1].endswith(
        f"RECORD NOT SAVED: {e.value}. Went out on this run: facebook_reel, instagram_reel, tiktok. Went out before: "
        "youtube_shorts. Check the platforms before any rerun.")
    assert json.loads(s3.objects[MARK])["complete"] is True


def test_a_platform_that_failed_is_the_only_one_tried_on_the_next_run_and_is_not_called_published(monkeypatch):
    s3, went, sent = setup(monkeypatch, fail=("instagram_reel",))
    first = pf.run("publish/x")
    assert went == ["youtube_shorts", "facebook_reel", "tiktok"] and first["instagram_reel"] == {"ok": False, "error": "no"}
    assert json.loads(s3.objects[MARK])["complete"] is False
    assert sent[0].startswith(NOW + "\n") and sent[0].endswith(
        f"{RED} instagram_reel: no\n{GREEN} tiktok: https://example/tiktok\nFailed: instagram_reel. A rerun will try only that one.")
    assert pf.run("publish/x") == {"instagram_reel": {"ok": False, "error": "no"}}      # it fails again: nothing new went out
    assert sent[1] == f"{NOTHING}\n{RED} instagram_reel: no\nFailed: instagram_reel. A rerun will try only that one."
    assert went == ["youtube_shorts", "facebook_reel", "tiktok"]
    monkeypatch.setattr(pf, "_post", post_all(went))
    assert pf.run("publish/x") == {"instagram_reel": done("instagram_reel")}
    assert went == ["youtube_shorts", "facebook_reel", "tiktok", "instagram_reel"]
    assert sent[2] == f"{NOW}\n{GREEN} instagram_reel: https://example/instagram_reel"
    assert json.loads(s3.objects[MARK])["complete"] is True
    s3b, went_b, sent_b = setup(monkeypatch, fail=ALL)         # every platform fails
    pf.run("publish/x")
    assert went_b == [] and sent_b[0].startswith(NOTHING + "\n") and sent_b[0].endswith(
        "Failed: youtube_shorts, facebook_reel, instagram_reel, tiktok. A rerun will try only those.")


def test_a_marker_that_cannot_be_read_or_written_posts_nothing(monkeypatch):
    import pytest
    s3, went, sent = setup(monkeypatch)
    denied = type("Denied", (Exception,), {"response": {"Error": {"Code": "AccessDenied"}}})("denied")
    odd = [type("Odd", (Exception,), {"response": r})("odd") for r in ("text", 5, [], {"Error": "text"}, {"Error": None}, {})]
    for fault in (RuntimeError("timed out"), denied, *odd):
        s3.fail_get = fault
        with pytest.raises(pf.MarkerError) as e:
            pf.run("publish/x")
        assert str(e.value) == (f"publish/x/published.json could not be read ({type(fault).__name__}: {fault}), so nothing "
                                "was posted")
    s3.fail_get = None
    good_entry = {"ok": True, "id": "a", "link": "b"}
    for body in ("not json", [], "x", None, 1, {}, {"complete": True}, {"platforms": []}, {"platforms": None},
                 {"platforms": {}, "complete": "true"}, {"platforms": {}, "complete": 1}, {"platforms": {}, "complete": None},
                 {"platforms": {}, "Complete": True}, {"Platforms": {}}, {"platforms": {}, "done": True},
                 {"platforms": {"tiktok": True}}, {"platforms": {"tiktok": {}}}, {"platforms": {"tiktok": {"ok": "true"}}},
                 {"platforms": {"tiktok": {"ok": 1}}}, {"platforms": {"tiktok": {"ok": None}}},
                 {"platforms": {"tiktok": {"id": "a", "link": "b"}}}, {"platforms": {"tiktok": {"OK": True}}},
                 {"platforms": {"tiktok": good_entry | {"Ok": True}}}, {"platforms": {"youtube_shorts": good_entry, "tiktok": {}}}):
        s3.objects[MARK] = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        with pytest.raises(pf.MarkerError) as e:
            pf.run("publish/x")
        assert str(e.value) == "publish/x/published.json is not a marker this code can read, so nothing was posted", body
    del s3.objects[MARK]
    s3.fail_put = lambda key: RuntimeError("store down") if key == MARK else None
    with pytest.raises(pf.MarkerError) as e:
        pf.run("publish/x")
    assert str(e.value) == ("publish/x/published.json could not be written before youtube_shorts (RuntimeError: store "
                            "down), so it was not posted")
    assert went == [] and sent == [] and MARK not in s3.objects


def test_a_marker_of_the_right_shape_is_read_as_it_stands(monkeypatch):
    s3, went, sent = setup(monkeypatch)
    for body in ({"key": "publish/x", "complete": True, "updated": "2026-12-17T00:00:00+00:00", "platforms": {}},
                 {"complete": True, "platforms": {}}, {"key": "k", "complete": True, "platforms": {"tiktok": {"ok": True}}}):
        s3.objects[MARK] = json.dumps(body).encode()
        assert pf.run("publish/x") == body["platforms"] and went == [] and sent == []
    part = {"platforms": {"youtube_shorts": {"ok": True, "id": "a", "link": "b"}, "tiktok": {"ok": False, "error": "no"}}}
    s3.objects[MARK] = json.dumps(part).encode()               # no `complete`: the missing ones are posted
    assert list(pf.run("publish/x")) == ["facebook_reel", "instagram_reel", "tiktok"] and went == ALL[1:]


def test_a_marker_uploaded_by_hand_for_a_request_posted_before_this_check_stops_it(monkeypatch):
    s3, went, sent = setup(monkeypatch)
    s3.objects[MARK] = json.dumps({"key": "publish/x", "complete": True, "platforms": {}}).encode()
    assert pf.run("publish/x") == {} and went == [] and sent == []
