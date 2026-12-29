"""A dropped upload is tried again, up to a hard cap; the request that makes the post is sent once, whatever happens.
(2026-12-29: one 502 on the upload link made Instagram miss its slot.)"""
from __future__ import annotations

from datetime import timedelta

import pytest
import requests

from tfs.config import now
from tfs.publish import postforme


class Reply:
    def __init__(self, status=200, body=None):
        self.status_code, self._body, self.text = status, body or {}, "upstream said no"

    def json(self):
        return self._body


class Service:
    """Stands in for Post for Me. `link`, `put` and `post` list what each call answers in turn (a status or an
    exception); when a list runs out, its last answer repeats, so a loop without a cap would never end by itself."""

    def __init__(self, monkeypatch, link=(200,), put=(200,), post=(200,)):
        self.plan = {"link": list(link), "put": list(put), "post": list(post)}
        self.calls = {"link": 0, "put": 0, "post": 0}
        self.sent, self.bodies, self.waits, self.clock = [], [], [], 0.0
        self.put_takes, self.timeouts = 0, []
        monkeypatch.setenv("POSTFORME_API_KEY", "k")
        monkeypatch.setattr(postforme, "account_id", lambda platform: "acc")
        monkeypatch.setattr(postforme.requests, "request", self.request)
        monkeypatch.setattr(postforme.requests, "put", self.put)
        monkeypatch.setattr(postforme.time, "sleep", self.sleep)
        monkeypatch.setattr(postforme.time, "monotonic", lambda: self.clock)

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.clock += seconds

    def answer(self, name, body):
        self.calls[name] += 1
        assert self.calls[name] < 50, f"{name} is looping"
        plan = self.plan[name]
        step = plan.pop(0) if len(plan) > 1 else plan[0]
        if isinstance(step, Exception):
            raise step
        return Reply(step, body)

    def request(self, method, url, **kw):
        if url.endswith("/media/create-upload-url"):
            n = self.calls["link"] + 1
            return self.answer("link", {"upload_url": f"https://store/{n}?token=SECRET", "media_url": f"m{n}"})
        assert (method, url) == ("POST", f"{postforme.API}/social-posts"), url
        self.sent.append(kw["json"])
        return self.answer("post", {"id": "post_1"})

    def put(self, url, data, **kw):
        self.bodies.append(data.read())
        self.timeouts.append(kw["timeout"])
        self.clock += self.put_takes
        return self.answer("put", {})


@pytest.fixture
def video(tmp_path):
    f = tmp_path / "v.mp4"
    f.write_bytes(b"whole video")
    return f


def send(video, key="instagram_reel"):
    return postforme.create_post(key, "cap", [video], now() - timedelta(minutes=1), title="t")


def test_a_clean_upload_is_sent_once_with_no_wait(monkeypatch, video):
    s = Service(monkeypatch)
    assert send(video) == "post_1"
    assert s.calls == {"link": 1, "put": 1, "post": 1} and s.waits == []


@pytest.mark.parametrize("key", ["instagram_reel", "tiktok"])
@pytest.mark.parametrize("fault", [500, 502, 503, 504, requests.ConnectionError("x"), requests.ReadTimeout("x")])
@pytest.mark.parametrize("step", ["link", "put"])
def test_a_passing_fault_recovers_and_makes_one_post(monkeypatch, video, key, fault, step):
    s = Service(monkeypatch, **{step: [fault, fault, 200]})
    assert send(video, key) == "post_1"
    assert s.calls[step] == 3 and s.calls["post"] == 1
    assert [m["url"] for m in s.sent[0]["media"]] == ["m3"]          # one file, the one that arrived
    assert set(s.bodies) == {b"whole video"}                         # every try sends the file from its first byte


@pytest.mark.parametrize("fault", [502, requests.ConnectionError("x")])
@pytest.mark.parametrize("step", ["link", "put"])
def test_a_fault_that_never_clears_stops_at_the_cap_and_posts_nothing(monkeypatch, video, fault, step):
    s = Service(monkeypatch, **{step: [fault]})
    with pytest.raises(RuntimeError, match="gave up after 3 of 3 tries; nothing was posted"):
        send(video)
    assert s.calls[step] == 3 and s.calls["post"] == 0 and s.waits == [5, 20]


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 413, 429])
@pytest.mark.parametrize("step", ["link", "put"])
def test_a_refusal_is_not_tried_again(monkeypatch, video, status, step):
    s = Service(monkeypatch, **{step: [status]})
    with pytest.raises(postforme.ApiError):
        send(video)
    assert s.calls[step] == 1 and s.calls["post"] == 0 and s.waits == []


@pytest.mark.parametrize("fault", [500, 502, 503, 504, 429, requests.ConnectionError("x"), requests.ReadTimeout("x")])
def test_the_post_itself_is_never_sent_twice(monkeypatch, video, fault):
    s = Service(monkeypatch, post=[fault, 200])
    with pytest.raises((RuntimeError, requests.RequestException)):
        send(video)
    assert s.calls == {"link": 1, "put": 1, "post": 1} and s.waits == []


def test_no_new_try_after_the_time_budget(monkeypatch, video):
    s = Service(monkeypatch, put=[requests.ReadTimeout("x")])
    s.put_takes = postforme.UPLOAD_BUDGET
    with pytest.raises(RuntimeError, match="gave up after 1 of 3 tries"):
        send(video)
    assert s.calls["put"] == 1 and s.waits == []


def test_an_upload_that_stands_still_gets_a_second_try_then_stops(monkeypatch, video):
    s = Service(monkeypatch, put=[requests.ReadTimeout("x")])
    s.put_takes = postforme.UPLOAD_STALL
    with pytest.raises(RuntimeError, match="gave up after 2 of 3 tries"):
        send(video)
    assert s.calls["put"] == 2 and s.calls["post"] == 0 and s.timeouts == [postforme.UPLOAD_STALL] * 2


@pytest.mark.parametrize("fault", [502, 403, requests.ConnectionError("https://store/1?token=SECRET")])
def test_the_signed_link_stays_out_of_errors_and_logs(monkeypatch, video, caplog, fault):
    import traceback
    Service(monkeypatch, put=[fault])
    with pytest.raises(RuntimeError) as e:
        send(video)
    text = "".join(traceback.format_exception(e.value))
    assert "SECRET" not in text and "SECRET" not in caplog.text


def test_the_caps_are_small_and_match():
    assert postforme.UPLOAD_TRIES == 3 and postforme.UPLOAD_WAITS == (5, 20)
    assert postforme.UPLOAD_STALL == 300 and postforme.UPLOAD_BUDGET == 600
