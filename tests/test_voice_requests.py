"""Offline tests for the Gemini voice request ledger: no network, no real clock, no real bucket, no voice."""
import json
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from tfs.config import channel
from tfs.media import tts, tts_gemini
from tfs.media import tts_voxcpm as vx
from tfs.media import voice_requests as vr
from tfs.media.voice_budget import Conflict

CFG = {"daily_requests": 100, "reset_hour_utc": 8, "short_reserve": 18, "reserve_hours": 2}
SHORT = vr.Who("vertical-a", "vertical")
SHORT_B = vr.Who("vertical-b", "vertical")
LONG = vr.Who("long-a", "long_form")
SAMPLE = vr.Who("sample-a", "vertical", True)
REFUSED = 'Gemini TTS HTTP 429: {"error":{"message":"limit: 100 requests per day","status":"RESOURCE_EXHAUSTED"}}'


class Bucket:
    """Memory objects with conditional writes, one per quota day, plus switches for the faults a bucket can have."""

    def __init__(self):
        self.objects, self.reads, self.writes = {}, 0, 0
        self.read_error = self.write_error = None
        self.before_write = None                      # runs once, like another run writing first

    def __call__(self, day):
        bucket = self

        class Object:
            def read(self):
                bucket.reads += 1
                if bucket.read_error:
                    raise bucket.read_error
                got = bucket.objects.get(day)
                return (None, None) if got is None else (got[0], str(got[1]))

            def write(self, body, version):
                hook, bucket.before_write = bucket.before_write, None
                if hook:
                    hook()
                if bucket.write_error:
                    raise bucket.write_error
                got = bucket.objects.get(day)
                if version != (None if got is None else str(got[1])):
                    raise Conflict
                bucket.objects[day] = (body, (got[1] if got else 0) + 1)
                bucket.writes += 1
        return Object()

    def doc(self, day="2026-12-17"):
        return json.loads(self.objects[day][0])


def at(hour=9, minute=0, day=17):
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)


def ledger(**changes):
    bucket = Bucket()
    return vr.Ledger({**CFG, **changes}, bucket), bucket


def rows(doc, name):
    return [(e["item"], e["kind"], e["sample"], e["n"]) for e in doc[name]]


# ---------------------------------------------------------------- the day and the config
def test_the_quota_day_starts_at_the_reset_hour_in_utc():
    assert vr.quota_day(at(7, 59), 8) == ("2026-12-16", at(8, day=16), at(8, day=17))
    assert vr.quota_day(at(8, 0), 8) == ("2026-12-17", at(8, day=17), at(8, day=18))
    manila = datetime(2026, 12, 17, 15, 59, tzinfo=timezone(timedelta(hours=8)))       # 07:59 UTC
    assert vr.quota_day(manila, 8)[0] == "2026-12-16"


def test_the_real_config_carries_the_limit_once():
    quota = channel()["tts"]["gemini"]["quota"]
    assert quota == {"daily_requests": 100, "reset_hour_utc": 8, "short_reserve": 18, "reserve_hours": 2}
    cfg = vr._Config(quota)
    assert (cfg.limit, cfg.reset_hour, cfg.aside, cfg.expiry) == (100, 8, 18, timedelta(hours=2))


@pytest.mark.parametrize("raw", [
    None, {}, {**CFG, "daily_requests": 0}, {**CFG, "daily_requests": "100"}, {**CFG, "daily_requests": True},
    {**CFG, "reset_hour_utc": 24}, {**CFG, "reset_hour_utc": None}, {**CFG, "short_reserve": 101},
    {**CFG, "short_reserve": -1}, {**CFG, "reserve_hours": 0}, {**CFG, "reserve_hours": "2"},
    {k: v for k, v in CFG.items() if k != "daily_requests"}, {k: v for k, v in CFG.items() if k != "reset_hour_utc"},
])
def test_a_missing_or_wrong_config_value_is_a_ledger_fault(raw):
    bucket = Bucket()
    with pytest.raises(vr.LedgerError):
        vr.Ledger(raw, bucket).reserve(SHORT, 18, at())
    assert bucket.objects == {} and bucket.writes == 0


# ---------------------------------------------------------------- reserve, spend, settle
def test_reserve_spend_and_settle_keep_one_object_for_the_day():
    led, bucket = ledger()
    fits, why, n = led.reserve(SHORT, 18, at(9))
    assert (fits, why) == (True, "reserved")
    assert n == {"day": "2026-12-17", "limit": 100, "used": 0, "reserved": 18, "set_aside": 0, "left": 82,
                 "left_for_shorts": 82, "by_kind": {}, "short_voiced": False, "exhausted": False,
                 "ends": "2026-12-18T08:00:00+00:00"}
    assert bucket.doc() == {
        "v": 1, "day": "2026-12-17", "starts": "2026-12-17T08:00:00+00:00", "ends": "2026-12-18T08:00:00+00:00",
        "limit": 100, "spent": [], "short_voiced": None, "exhausted": None, "updated": "2026-12-17T09:00:00+00:00",
        "holds": [{"item": "vertical-a", "kind": "vertical", "sample": False, "n": 18,
                   "at": "2026-12-17T09:00:00+00:00", "expires": "2026-12-17T11:00:00+00:00"}]}
    for minute in (1, 2, 3):
        led.spend(SHORT, 1, at(9, minute))
    assert bucket.doc()["spent"] == [{"item": "vertical-a", "kind": "vertical", "sample": False, "n": 3,
                                      "first": "2026-12-17T09:01:00+00:00", "last": "2026-12-17T09:03:00+00:00"}]
    assert bucket.doc()["holds"] == [{"item": "vertical-a", "kind": "vertical", "sample": False, "n": 15,
                                      "at": "2026-12-17T09:00:00+00:00", "expires": "2026-12-17T11:03:00+00:00"}]
    n = led.settle(SHORT, 0, at(9, 5), voiced=True)
    assert (n["used"], n["reserved"], n["set_aside"], n["left"], n["short_voiced"]) == (3, 0, 0, 97, True)
    assert bucket.doc()["holds"] == []
    assert bucket.doc()["short_voiced"] == {"item": "vertical-a", "at": "2026-12-17T09:05:00+00:00"}
    assert list(bucket.objects) == ["2026-12-17"]


def test_a_new_quota_day_gets_its_own_object():
    led, bucket = ledger()
    led.reserve(SHORT, 18, at(7, 30))                        # still the day that began on the 16th
    led.spend(SHORT, 1, at(7, 59))
    led.spend(SHORT, 1, at(8, 0))                            # the job runs across the reset
    led.settle(SHORT, 0, at(8, 1), voiced=True)
    assert sorted(bucket.objects) == ["2026-12-16", "2026-12-17"]
    assert rows(bucket.doc("2026-12-16"), "spent") == [("vertical-a", "vertical", False, 1)]
    assert rows(bucket.doc("2026-12-17"), "spent") == [("vertical-a", "vertical", False, 1)]
    assert led.summary(at(8, 2))["used"] == 1


def test_every_request_is_recorded_with_its_item_and_kind():
    led, bucket = ledger()
    for w, n in ((SHORT, 11), (SAMPLE, 4), (LONG, 30), (SHORT, 2), (vr.Who("sample-long", "long_form", True), 5)):
        assert led.reserve(w, n, at())[0] is True
        led.spend(w, n, at())
        led.settle(w, 0, at(), voiced=True)
    assert rows(bucket.doc(), "spent") == [("vertical-a", "vertical", False, 13), ("sample-a", "vertical", True, 4),
                                           ("long-a", "long_form", False, 30), ("sample-long", "long_form", True, 5)]
    assert led.summary(at())["by_kind"] == {"long_form": 30, "sample": 9, "vertical": 13}
    assert led.summary(at())["used"] == 52


def test_a_job_that_does_not_fit_reserves_nothing():
    led, bucket = ledger()
    led.reserve(SHORT, 18, at())
    led.spend(SHORT, 18, at())
    led.settle(SHORT, 0, at(), voiced=True)
    assert led.reserve(LONG, 82, at())[0] is True            # exactly what is left
    before = bucket.doc()
    fits, why, n = led.reserve(SAMPLE, 1, at())
    assert fits is False and n["left"] == 0
    assert why == ("needs 1 voice requests in the worst case, 0 are left for it today; "
                   "the day ends 2026-12-18T08:00:00+00:00")
    assert bucket.doc() == before
    fits, why, _ = led.reserve(SHORT_B, 1, at())
    assert fits is False and bucket.doc() == before


def test_a_job_larger_than_a_whole_day_is_told_so():
    led, bucket = ledger()
    fits, why, _ = led.reserve(LONG, 150, at())
    assert fits is False and bucket.objects == {}
    assert why == ("needs 150 voice requests in the worst case, 82 are left for it today (18 are kept for the Short)"
                   "; a whole day allows only 82, so it cannot fit as it is; the day ends 2026-12-18T08:00:00+00:00")


# ---------------------------------------------------------------- Shorts first
def test_the_set_aside_is_kept_for_a_production_short():
    led, bucket = ledger()
    assert led.summary(at()) == {"day": "2026-12-17", "limit": 100, "used": 0, "reserved": 0, "set_aside": 18,
                                 "left": 82, "left_for_shorts": 100, "by_kind": {}, "short_voiced": False,
                                 "exhausted": False, "ends": "2026-12-18T08:00:00+00:00"}
    assert led.reserve(LONG, 83, at())[0] is False
    assert led.reserve(SAMPLE, 83, at())[0] is False
    assert led.reserve(vr.Who("sample-long", "long_form", True), 83, at())[0] is False
    assert bucket.objects == {}
    assert led.reserve(LONG, 82, at())[0] is True
    assert led.reserve(SAMPLE, 1, at())[0] is False          # only the set-aside is left
    assert led.reserve(SHORT, 18, at())[0] is True           # and the Short gets it
    assert rows(bucket.doc(), "holds") == [("long-a", "long_form", False, 82), ("vertical-a", "vertical", False, 18)]


def test_the_shorts_own_reserve_and_requests_count_towards_the_set_aside():
    led, _ = ledger()
    led.reserve(SHORT, 10, at())
    assert led.summary(at())["set_aside"] == 8               # 10 of the 18 are already held by the Short
    led.spend(SHORT, 4, at())
    assert led.summary(at())["set_aside"] == 8
    led.settle(SHORT, 0, at(), voiced=False)                 # it failed: not voiced yet
    n = led.summary(at())
    assert (n["used"], n["reserved"], n["set_aside"], n["left"], n["short_voiced"]) == (4, 0, 14, 82, False)


def test_the_set_aside_opens_once_the_short_is_voiced():
    led, bucket = ledger()
    led.reserve(SHORT, 18, at())
    led.spend(SHORT, 9, at())
    assert led.reserve(LONG, 83, at(9, 1))[0] is False       # 9 used, 9 held, nothing set aside beyond that: 82 left
    led.settle(SHORT, 0, at(9, 2), voiced=True)
    assert led.reserve(LONG, 91, at(9, 3))[0] is True        # 100 - 9
    assert bucket.doc()["short_voiced"] == {"item": "vertical-a", "at": "2026-12-17T09:02:00+00:00"}


def test_a_sample_or_a_long_form_never_marks_the_short_as_voiced():
    led, bucket = ledger()
    for w in (SAMPLE, LONG):
        led.reserve(w, 5, at())
        led.spend(w, 5, at())
        led.settle(w, 0, at(), voiced=True)
    assert bucket.doc()["short_voiced"] is None and led.summary(at())["set_aside"] == 18


def test_a_sample_is_known_by_either_sign():
    assert vr.who("sample-20261217", "vertical").short is False
    assert vr.who("vertical-1", "vertical", sample=True).short is False
    assert vr.who("vertical-1", "vertical").short is True
    assert vr.who("long-1", "long_form").short is False
    assert vr.who(None, None) == vr.Who("(no item)", "", False) and vr.who(None, None).short is False


# ---------------------------------------------------------------- a real refusal by the voice
def test_a_refusal_marks_the_day_and_everyone_waits_without_calling():
    led, bucket = ledger()
    led.reserve(SHORT, 18, at(9))
    led.spend(SHORT, 3, at(9, 1))
    n = led.settle(SHORT, 0, at(9, 2), refused=True)
    assert n["exhausted"] is True
    assert bucket.doc()["exhausted"] == {"item": "vertical-a", "at": "2026-12-17T09:02:00+00:00"}
    before = bucket.doc()
    for w in (SHORT, SHORT_B, LONG, SAMPLE):
        fits, why, _ = led.reserve(w, 1, at(23))
        assert (fits, why) == (False, "the voice refused a request today; no request until 2026-12-18T08:00:00+00:00")
    assert bucket.doc() == before
    assert led.reserve(SHORT, 18, at(8, 0, day=18))[0] is True         # the next quota day is clean
    assert bucket.doc("2026-12-18")["exhausted"] is None


def test_which_errors_end_the_day():
    assert vr.day_limit(RuntimeError(REFUSED)) is True
    assert vr.day_limit(RuntimeError("Gemini TTS HTTP 429: Rate limit exceeded")) is True
    assert vr.day_limit(RuntimeError("Gemini TTS HTTP 429: quota exceeded for requests per minute")) is False
    assert vr.day_limit(RuntimeError("Gemini TTS HTTP 429: requests per minute and requests per day")) is True
    assert vr.day_limit(RuntimeError("Gemini TTS HTTP 500: internal")) is False
    assert vr.day_limit(RuntimeError("the audio could not be decoded")) is False


# ---------------------------------------------------------------- reserves that would leak
def test_a_crashed_runs_reserve_expires():
    led, bucket = ledger()
    led.reserve(LONG, 82, at(9))                             # then the run dies: no spend, no settle
    assert led.reserve(SAMPLE, 1, at(10, 59))[0] is False
    assert led.summary(at(10, 59))["reserved"] == 82
    assert led.summary(at(11, 0))["reserved"] == 0
    assert led.reserve(SAMPLE, 1, at(11, 0))[0] is True
    assert rows(bucket.doc(), "holds") == [("sample-a", "vertical", True, 1)]          # the dead one is dropped


def test_each_request_keeps_a_running_jobs_reserve_alive():
    led, bucket = ledger()
    led.reserve(LONG, 82, at(9))
    led.spend(LONG, 1, at(10, 30))
    assert led.summary(at(12, 29))["reserved"] == 81
    assert led.summary(at(12, 30))["reserved"] == 0


def test_the_same_item_replaces_its_own_reserve():
    led, bucket = ledger()
    led.reserve(SHORT, 18, at(9))
    led.spend(SHORT, 6, at(9, 1))                            # the run dies with 12 still held
    assert led.reserve(SHORT, 12, at(9, 30))[0] is True      # the next run reserves what it still needs
    assert bucket.doc()["holds"] == [{"item": "vertical-a", "kind": "vertical", "sample": False, "n": 12,
                                      "at": "2026-12-17T09:30:00+00:00", "expires": "2026-12-17T11:30:00+00:00"}]
    assert led.summary(at(9, 30))["reserved"] == 12 and led.summary(at(9, 30))["used"] == 6


def test_a_replaced_reserve_is_not_counted_against_the_item_itself():
    led, _ = ledger()
    led.reserve(LONG, 82, at(9))
    assert led.reserve(LONG, 82, at(9, 5))[0] is True        # its own 82 do not stand in its way


# ---------------------------------------------------------------- races and faults
def test_two_runs_racing_for_the_last_requests_get_them_once():
    led, bucket = ledger()
    led.reserve(SHORT, 18, at())
    led.settle(SHORT, 18, at(), voiced=True)
    other = vr.Ledger(CFG, bucket)
    bucket.before_write = lambda: other.reserve(LONG, 82, at())
    fits, why, n = led.reserve(SAMPLE, 82, at())
    assert fits is False and n["left"] == 0
    assert rows(bucket.doc(), "holds") == [("long-a", "long_form", False, 82)]


def test_endless_conflicts_are_a_ledger_fault():
    led, bucket = ledger()

    class Busy:
        def read(self):
            return None, None

        def write(self, body, version):
            raise Conflict
    with pytest.raises(vr.LedgerError, match="keep changing"):
        vr.Ledger(CFG, lambda day: Busy()).reserve(SHORT, 18, at())


@pytest.mark.parametrize("body", [
    b"", b"not json", b"[]", b'{"v": 2}',
    json.dumps({"v": 1, "day": "2026-12-16", "starts": "2026-12-17T08:00:00+00:00", "ends": "2026-12-18T08:00:00+00:00",
                "limit": 100, "spent": [], "holds": [], "short_voiced": None, "exhausted": None,
                "updated": "2026-12-17T08:00:00+00:00"}).encode(),
    json.dumps({"v": 1, "day": "2026-12-17", "starts": "2026-12-17T08:00:00+00:00", "ends": "2026-12-18T08:00:00+00:00",
                "limit": 100, "spent": [{"item": "x", "kind": "vertical", "sample": False, "n": -4,
                                         "first": "2026-12-17T08:00:00+00:00", "last": "2026-12-17T08:00:00+00:00"}],
                "holds": [], "short_voiced": None, "exhausted": None, "updated": "2026-12-17T08:00:00+00:00"}).encode(),
    json.dumps({"v": 1, "day": "2026-12-17", "starts": "2026-12-17T08:00:00+00:00", "ends": "2026-12-18T08:00:00+00:00",
                "limit": 100, "spent": [], "holds": [{"item": "x", "kind": "vertical", "sample": False, "n": 1,
                                                      "at": "2026-12-17T08:00:00", "expires": "soon"}],
                "short_voiced": None, "exhausted": None, "updated": "2026-12-17T08:00:00+00:00"}).encode(),
    json.dumps({"v": 1, "day": "2026-12-17", "starts": "2026-12-17T08:00:00+00:00", "ends": "2026-12-18T08:00:00+00:00",
                "limit": 100, "spent": [], "holds": [], "short_voiced": None, "exhausted": "yes",
                "updated": "2026-12-17T08:00:00+00:00"}).encode(),
])
def test_a_corrupt_object_is_a_fault_and_is_not_overwritten(body):
    led, bucket = ledger()
    bucket.objects["2026-12-17"] = (body, 1)
    for call in (lambda: led.reserve(SHORT, 18, at()), lambda: led.spend(SHORT, 1, at()),
                 lambda: led.settle(SHORT, 1, at()), lambda: led.summary(at())):
        with pytest.raises(vr.LedgerError):
            call()
    assert bucket.objects["2026-12-17"] == (body, 1)
    assert led.line(at()) == "voice requests: the ledger cannot be read (the request ledger is corrupt)"


def test_a_bucket_fault_does_not_leak_its_message():
    led, bucket = ledger()
    bucket.read_error = OSError("https://account.example/private-bucket refused")
    with pytest.raises(vr.LedgerError) as e:
        led.reserve(SHORT, 18, at())
    assert str(e.value) == "the request ledger cannot be used (OSError)"


def test_a_time_without_a_zone_is_refused():
    led, _ = ledger()
    with pytest.raises(vr.LedgerError):
        led.reserve(SHORT, 18, datetime(2026, 12, 17, 9))


def test_the_summary_writes_nothing():
    led, bucket = ledger()
    assert led.line(at()) == ("voice requests 2026-12-17: used 0 of 100 (none), reserved 0, "
                              "set aside for the Short 18, left 82")
    assert bucket.objects == {} and bucket.writes == 0
    led.reserve(SHORT, 18, at())
    led.spend(SHORT, 7, at())
    led.settle(SHORT, 0, at(), voiced=True)
    led.reserve(SAMPLE, 6, at())
    led.spend(SAMPLE, 2, at())
    writes = bucket.writes
    assert led.line(at()) == ("voice requests 2026-12-17: used 9 of 100 (sample 2, vertical 7), reserved 4, "
                              "set aside for the Short 0, left 87; Short voiced")
    assert bucket.writes == writes


# ---------------------------------------------------------------- one job (Lease)
def lease(led, w, need, hour=9):
    clock = iter(at(hour, m) for m in range(60))
    return vr.Lease(led, w, need, clock=lambda: next(clock))


def test_a_job_counts_each_request_and_releases_the_rest(caplog):
    led, bucket = ledger()
    caplog.set_level(logging.INFO, logger="tfs.media.voice_requests")
    with lease(led, SHORT, 18) as job:
        for _ in range(11):
            job.spend()
        assert rows(bucket.doc(), "holds") == [("vertical-a", "vertical", False, 7)]
    assert rows(bucket.doc(), "spent") == [("vertical-a", "vertical", False, 11)] and bucket.doc()["holds"] == []
    assert bucket.doc()["short_voiced"]["item"] == "vertical-a"
    assert [r.getMessage() for r in caplog.records] == [
        "voice requests: vertical-a (vertical) reserved 18. voice requests 2026-12-17: used 0 of 100 (none), "
        "reserved 18, set aside for the Short 0, left 82",
        "voice requests: vertical-a (vertical) made 11, released 7. voice requests 2026-12-17: used 11 of 100 "
        "(vertical 11), reserved 0, set aside for the Short 0, left 89; Short voiced"]


def test_a_job_that_does_not_fit_waits_like_a_rate_limited_voice(caplog):
    led, bucket = ledger()
    led.reserve(LONG, 82, at())
    before = bucket.doc()
    with pytest.raises(tts.VoiceQuotaWait) as e:
        with lease(led, SAMPLE, 2):
            raise AssertionError("the body must not run")
    assert isinstance(e.value, tts.VoiceRateLimited) and isinstance(e.value, vx.VoiceDeferred)
    assert str(e.value) == ("sample-a (sample) waits for the voice: needs 2 voice requests in the worst case, "
                            "0 are left for it today (18 are kept for the Short); the day ends 2026-12-18T08:00:00+00:00")
    assert bucket.doc() == before
    assert [r.levelname for r in caplog.records] == ["WARNING"]
    assert "sample-a (sample) makes no request and waits" in caplog.records[0].getMessage()


def test_the_reserve_is_released_on_any_exception():
    led, bucket = ledger()
    with pytest.raises(ZeroDivisionError):
        with lease(led, LONG, 40) as job:
            job.spend()
            job.spend()
            1 / 0
    assert rows(bucket.doc(), "spent") == [("long-a", "long_form", False, 2)]
    assert bucket.doc()["holds"] == [] and bucket.doc()["exhausted"] is None and bucket.doc()["short_voiced"] is None


def test_a_refused_request_in_a_job_marks_the_day():
    led, bucket = ledger()
    with pytest.raises(RuntimeError):
        with lease(led, SHORT, 18) as job:
            job.spend()
            job.spend()
            raise RuntimeError(REFUSED)
    assert rows(bucket.doc(), "spent") == [("vertical-a", "vertical", False, 2)] and bucket.doc()["holds"] == []
    assert bucket.doc()["exhausted"]["item"] == "vertical-a" and bucket.doc()["short_voiced"] is None
    with pytest.raises(tts.VoiceQuotaWait, match="the voice refused a request today"):
        with lease(led, SHORT_B, 18):
            raise AssertionError("the body must not run")


def test_a_job_with_everything_voiced_never_touches_the_bucket():
    led, bucket = ledger()
    bucket.read_error = OSError("down")
    for w in (SHORT, LONG, SAMPLE):
        with lease(led, w, 0):
            pass
    assert bucket.reads == 0 and bucket.objects == {}


# ---------------------------------------------------------------- when the books fail
def test_a_production_short_goes_on_when_the_ledger_cannot_be_read(caplog):
    led, bucket = ledger()
    bucket.read_error = OSError("down")
    made = []
    with lease(led, SHORT, 18) as job:
        for i in range(9):
            job.spend()
            made.append(i)
    assert len(made) == 9 and bucket.objects == {}
    assert bucket.reads == 2                                 # the reserve and one last try at settle, not one a request
    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert warnings == [
        "voice requests: vertical-a (vertical): reserve failed (the request ledger cannot be used (OSError)); "
        "the Short goes on without the ledger",
        "voice requests: vertical-a (vertical) made 9 (9 not in the books): settle failed "
        "(the request ledger cannot be used (OSError))"]


def test_a_short_that_went_on_uncounted_is_counted_when_the_bucket_is_back():
    led, bucket = ledger()
    bucket.read_error = OSError("down")
    with lease(led, SHORT, 18) as job:
        for _ in range(9):
            job.spend()
        bucket.read_error = None
    assert rows(bucket.doc(), "spent") == [("vertical-a", "vertical", False, 9)]
    assert bucket.doc()["short_voiced"]["item"] == "vertical-a"


@pytest.mark.parametrize("w", [LONG, SAMPLE, vr.Who("sample-long", "long_form", True), vr.Who("(no item)", "")])
def test_anything_else_waits_when_the_ledger_cannot_be_read(w):
    led, bucket = ledger()
    bucket.read_error = OSError("down")
    with pytest.raises(tts.VoiceQuotaWait, match="only a production Short may voice without it"):
        with lease(led, w, 4):
            raise AssertionError("the body must not run")


@pytest.mark.parametrize("w", [LONG, SAMPLE])
def test_anything_else_waits_when_the_reserve_cannot_be_saved(w):
    led, bucket = ledger()
    bucket.write_error = OSError("read-only")
    with pytest.raises(tts.VoiceQuotaWait):
        with lease(led, w, 4):
            raise AssertionError("the body must not run")
    assert bucket.objects == {}


def test_a_write_fault_in_the_middle_stops_a_long_form_before_its_next_request():
    led, bucket = ledger()
    made = []
    with pytest.raises(tts.VoiceQuotaWait, match="failed at counting a request"):
        with lease(led, LONG, 40) as job:
            for i in range(5):
                if i == 2:
                    bucket.write_error = OSError("read-only")
                job.spend()
                made.append(i)
    assert made == [0, 1]
    assert rows(bucket.doc(), "spent") == [("long-a", "long_form", False, 2)]


def test_a_write_fault_in_the_middle_does_not_stop_a_production_short():
    led, bucket = ledger()
    made = []
    with lease(led, SHORT, 18) as job:
        for i in range(5):
            if i == 2:
                bucket.write_error = OSError("read-only")
            if i == 4:
                bucket.write_error = None
            job.spend()
            made.append(i)
    assert made == [0, 1, 2, 3, 4]
    assert rows(bucket.doc(), "spent") == [("vertical-a", "vertical", False, 5)]       # the 3 owed are settled at the end
    assert bucket.doc()["holds"] == []


def test_a_bad_config_lets_only_the_short_through():
    bucket = Bucket()
    led = vr.Ledger({**CFG, "daily_requests": None}, bucket)
    with lease(led, SHORT, 18) as job:
        job.spend()
    with pytest.raises(tts.VoiceQuotaWait):
        with lease(led, SAMPLE, 2):
            raise AssertionError("the body must not run")
    assert bucket.objects == {}


# ---------------------------------------------------------------- wired into the narrator
@pytest.fixture
def narrator(tmp_path, monkeypatch):
    """The Gemini narrator with a counted fake voice and the memory ledger. `calls` lists every request made."""
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    led, bucket = ledger()
    calls, plan = [], {"match": [], "error_at": None, "error": RuntimeError(REFUSED)}

    def fake_call(text):
        if plan["error_at"] is not None and len(calls) == plan["error_at"]:
            raise plan["error"]
        calls.append(text)
        return b"wav"

    def fake_score(text, data, tmp, tag):
        match = plan["match"].pop(0) if plan["match"] else 0.95
        return {"path": tmp / f"{tag}.wav", "dur": 0.4, "heard": text, "words": [], "match": match,
                "edge_cut": [0.0, 0.0]}

    monkeypatch.setattr(tts_gemini, "_call", fake_call)
    monkeypatch.setattr(vx, "score_take", fake_score)
    monkeypatch.setattr(vx, "_encode", lambda wav, mp3: (mp3.write_bytes(b"ID3"), 0.4)[1])
    monkeypatch.setattr(vx, "heard_problem", lambda *a, **k: None)
    monkeypatch.setattr(vx, "map_words", lambda script, heard, dur: [[w, 0.0, 0.1] for w in script.split()])
    monkeypatch.setattr(vx, "write_wav", lambda *a, **k: None)
    monkeypatch.setattr(vr, "from_config", lambda: led)
    monkeypatch.setattr(tts, "channel", lambda: {"tts": {"provider": "gemini"}})
    monkeypatch.setattr(tts_gemini, "_cfg", lambda: {"takes": 2, "threshold": 0.85})
    monkeypatch.setattr(vr.Lease, "__init__", _fixed_clock(vr.Lease.__init__))
    return SimpleNamespace(led=led, bucket=bucket, calls=calls, plan=plan, out=tmp_path / "audio")


def _fixed_clock(init):
    def wrapped(self, ledger_, w, need, clock=None):
        init(self, ledger_, w, need, clock=lambda: at(9))
    return wrapped


def script(n):
    return [SimpleNamespace(id=i + 1, text=f"Linya bilang {'abcdefghijklmnop'[i]} ng kuwento.") for i in range(n)]


def test_the_narrator_reserves_the_worst_case_and_counts_second_takes(narrator):
    narrator.plan["match"] = [0.95, 0.80, 0.95, 0.95]        # line 2 needs its second take
    clips = tts.synthesize(script(3), narrator.out, item="vertical-a", kind="vertical")
    assert len(clips) == 3 and len(narrator.calls) == 4
    doc = narrator.bucket.doc()
    assert rows(doc, "spent") == [("vertical-a", "vertical", False, 4)]
    assert doc["holds"] == [] and doc["short_voiced"]["item"] == "vertical-a"


def test_the_worst_case_is_the_lines_not_voiced_yet_times_the_takes(narrator):
    lines = script(4) + [SimpleNamespace(id=9, text="[pause]")]          # nothing to say: no request
    texts, ids = [tts.clean(s.text) for s in lines], [s.id for s in lines]
    assert tts_gemini.requests_needed(texts, narrator.out, ids) == 8
    tts.synthesize(lines[:1], narrator.out, item="vertical-a", kind="vertical")
    assert tts_gemini.requests_needed(texts, narrator.out, ids) == 6


def test_a_job_that_does_not_fit_makes_no_request_at_all(narrator):
    narrator.led.reserve(LONG, 80, at(9))                    # 2 are left above the Short's set-aside
    with pytest.raises(tts.VoiceQuotaWait):
        tts.synthesize(script(2), narrator.out, item="sample-a", kind="vertical", sample=True)      # needs 4
    assert narrator.calls == [] and not list(narrator.out.glob("*.mp3"))
    assert rows(narrator.bucket.doc(), "holds") == [("long-a", "long_form", False, 80)]
    clips = tts.synthesize(script(1), narrator.out, item="sample-a", kind="vertical", sample=True)  # needs 2
    assert len(clips) == 1 and len(narrator.calls) == 1
    assert rows(narrator.bucket.doc(), "spent") == [("sample-a", "vertical", True, 1)]


def test_a_sample_is_counted_as_a_sample_even_without_the_flag(narrator):
    tts.synthesize(script(1), narrator.out, item="sample-a", kind="vertical")
    assert rows(narrator.bucket.doc(), "spent") == [("sample-a", "vertical", True, 1)]
    assert narrator.bucket.doc()["short_voiced"] is None


def test_a_revoice_is_counted_too(narrator):
    tts.synthesize(script(3), narrator.out, item="vertical-a", kind="vertical")
    (narrator.out / "002.json").unlink()                     # the audio review sends line 2 back
    tts.synthesize(script(3), narrator.out, item="vertical-a", kind="vertical")
    assert len(narrator.calls) == 4
    assert rows(narrator.bucket.doc(), "spent") == [("vertical-a", "vertical", False, 4)]


def test_a_cached_item_makes_no_request_and_no_bucket_call(narrator):
    tts.synthesize(script(2), narrator.out, item="vertical-a", kind="vertical")
    reads, writes = narrator.bucket.reads, narrator.bucket.writes
    narrator.bucket.read_error = OSError("down")
    assert len(tts.synthesize(script(2), narrator.out, item="long-a", kind="long_form")) == 2
    assert (narrator.bucket.reads, narrator.bucket.writes, len(narrator.calls)) == (reads, writes, 2)


def test_a_real_refusal_keeps_the_clips_marks_the_day_and_later_runs_do_not_call(narrator):
    narrator.plan["error_at"] = 2
    with pytest.raises(tts.VoiceRateLimited) as e:
        tts.synthesize(script(4), narrator.out, item="vertical-a", kind="vertical")
    assert not isinstance(e.value, tts.VoiceQuotaWait)       # the voice itself refused
    assert sorted(p.name for p in narrator.out.glob("*.mp3")) == ["001.mp3", "002.mp3"]
    doc = narrator.bucket.doc()
    assert rows(doc, "spent") == [("vertical-a", "vertical", False, 3)]  # the refused request is counted too
    assert doc["holds"] == [] and doc["exhausted"]["item"] == "vertical-a" and doc["short_voiced"] is None
    narrator.plan["error_at"] = None
    with pytest.raises(tts.VoiceQuotaWait, match="the voice refused a request today"):
        tts.synthesize(script(4), narrator.out, item="vertical-a", kind="vertical")
    assert len(narrator.calls) == 2


def test_another_fault_of_the_voice_releases_the_reserve_and_is_not_a_wait(narrator):
    narrator.plan.update(error_at=1, error=RuntimeError("Gemini TTS HTTP 500: internal"))
    with pytest.raises(RuntimeError) as e:
        tts.synthesize(script(3), narrator.out, item="vertical-a", kind="vertical")
    assert not isinstance(e.value, vx.VoiceDeferred)
    doc = narrator.bucket.doc()
    assert rows(doc, "spent") == [("vertical-a", "vertical", False, 2)]
    assert doc["holds"] == [] and doc["exhausted"] is None and doc["short_voiced"] is None


def test_with_the_bucket_down_the_short_is_voiced_and_a_sample_is_not(narrator):
    narrator.bucket.read_error = OSError("down")
    assert len(tts.synthesize(script(2), narrator.out / "a", item="vertical-a", kind="vertical")) == 2
    with pytest.raises(tts.VoiceQuotaWait):
        tts.synthesize(script(2), narrator.out / "b", item="sample-a", kind="vertical", sample=True)
    with pytest.raises(tts.VoiceQuotaWait):
        tts.synthesize(script(2), narrator.out / "c", item="long-a", kind="long_form")
    assert len(narrator.calls) == 2 and narrator.bucket.objects == {}


def test_a_quota_wait_never_uses_the_other_voice(narrator, monkeypatch):
    used = []
    monkeypatch.setattr(vx, "synthesize", lambda *a, **k: used.append("voxcpm") or [])
    narrator.led.reserve(LONG, 82, at(9))
    with pytest.raises(tts.VoiceQuotaWait):
        tts.synthesize(script(1), narrator.out, item="sample-a", kind="vertical", sample=True)
    assert used == [] and narrator.calls == []


def test_the_pipeline_says_who_is_voicing():
    from tfs import pipeline
    assert pipeline._voice_who({"id": "vertical-1", "kind": "vertical", "data": {}}) == {"kind": "vertical", "sample": False}
    assert pipeline._voice_who({"id": "sample-1", "kind": "vertical", "data": {}}) == {"kind": "vertical", "sample": True}
    assert pipeline._voice_who({"id": "vertical-1", "kind": "vertical", "data": {"sample": True}}) == {
        "kind": "vertical", "sample": True}
    assert pipeline._voice_who({"id": "long-1", "kind": "long_form"}) == {"kind": "long_form", "sample": False}


def test_produce_treats_a_quota_wait_as_waiting(monkeypatch):
    from tfs import pipeline
    it = {"id": "vertical-2026-12-17", "kind": "vertical", "status": "planned", "data": {}}
    told, saved = [], []
    monkeypatch.setattr(pipeline, "paused_kinds", lambda: set())
    monkeypatch.setattr(pipeline.db, "get_item", lambda i: it)
    monkeypatch.setattr(pipeline.db, "set_status", lambda *a, **k: saved.append(a))
    monkeypatch.setattr(pipeline, "cached_text", lambda *a: "dossier")
    monkeypatch.setattr(pipeline, "_alert_once", lambda key, text, **k: told.append(key))

    def wait(*a):
        raise tts.VoiceQuotaWait("waits for the voice")
    monkeypatch.setattr(pipeline, "_produce_video", wait)
    assert pipeline.produce(it["id"]) is False
    assert saved == [] and told == ["voice_limit"]
