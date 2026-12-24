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


ENDS = "2026-12-18T08:00:00+00:00"
LONG_SAMPLE = vr.Who("sample-long", "long_form", True)
UNKNOWN = vr.Who("(no item)", "")


def refused(daily=True):
    """The error the narrator raises for a 429, marked the way `_call` marks it."""
    e = RuntimeError(REFUSED)
    e.daily_quota = daily
    e.http_status = 429
    return e


def fresh_doc(**changes):
    return {"v": 1, "day": "2026-12-17", "starts": "2026-12-17T08:00:00+00:00", "ends": ENDS, "limit": 100,
            "spent": [], "holds": [], "exhausted": None, "rebuilt": None, "updated": "2026-12-17T08:00:00+00:00",
            **changes}


def why(need, room, used, reserved, aside):
    return (f"needs {need} voice requests in the worst case; {room} are left for it today (used {used} of 100, "
            f"reserved {reserved}, set aside for the Short {aside}); the day ends {ENDS}")


# ---------------------------------------------------------------- the day and the config
def test_the_quota_day_is_the_pacific_calendar_day():
    pytest.importorskip("zoneinfo").ZoneInfo(vr.ZONE)        # this machine has the zone data
    assert vr.quota_day(at(7, 59), 3) == ("2026-12-16", at(8, day=16), at(8, day=17))    # winter: midnight is 08:00 UTC
    assert vr.quota_day(at(8, 0), 3) == ("2026-12-17", at(8, day=17), at(8, day=18))
    manila = datetime(2026, 12, 17, 15, 59, tzinfo=timezone(timedelta(hours=8)))         # 07:59 UTC
    assert vr.quota_day(manila, 3)[0] == "2026-12-16"

    def july(hour, minute=0, day=10):
        return datetime(2026, 7, day, hour, minute, tzinfo=timezone.utc)
    assert vr.quota_day(july(6, 59), 3) == ("2026-07-09", july(7, day=9), july(7, day=10))       # summer: 07:00 UTC
    assert vr.quota_day(july(7, 0), 3) == ("2026-07-10", july(7, day=10), july(7, day=11))
    spring = datetime(2026, 3, 8, 12, tzinfo=timezone.utc)   # the clocks go forward on this day: it has 23 hours
    name, start, end = vr.quota_day(spring, 3)
    assert (name, end - start) == ("2026-03-08", timedelta(hours=23))


def test_without_zone_data_the_config_hour_is_used_and_the_log_says_so_once(monkeypatch, caplog):
    monkeypatch.setattr(vr, "_zone", lambda: None)
    monkeypatch.setattr(vr, "_zone_warned", False)
    assert vr.quota_day(at(7, 59), 8) == ("2026-12-16", at(8, day=16), at(8, day=17))
    assert vr.quota_day(at(8, 0), 8) == ("2026-12-17", at(8, day=17), at(8, day=18))
    assert vr.quota_day(at(8, 0), 7) == ("2026-12-17", at(7, day=17), at(7, day=18))
    assert [r.getMessage() for r in caplog.records] == [
        "voice requests: no time zone data for America/Los_Angeles; the quota day starts at 08:00 UTC from the config"]


def test_the_real_config_carries_the_limit_once():
    quota = channel()["tts"]["gemini"]["quota"]
    assert quota == {"daily_requests": 100, "reset_hour_utc": 8, "short_reserve": 24, "reserve_hours": 2}
    cfg = vr._Config(quota)
    assert (cfg.limit, cfg.reset_hour, cfg.aside, cfg.expiry) == (100, 8, 24, timedelta(hours=2))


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
    granted, reason, n = led.reserve(SHORT, 18, at(9))
    assert (granted, reason) == (18, "reserved")
    assert n == {"day": "2026-12-17", "limit": 100, "used": 0, "reserved": 18, "set_aside": 0, "left": 82,
                 "left_for_shorts": 82, "by_kind": {}, "exhausted": False, "ends": ENDS}
    assert bucket.doc() == fresh_doc(updated="2026-12-17T09:00:00+00:00", holds=[
        {"item": "vertical-a", "kind": "vertical", "sample": False, "n": 18,
         "at": "2026-12-17T09:00:00+00:00", "expires": "2026-12-17T11:00:00+00:00"}])
    for minute in (1, 2, 3):
        led.spend(SHORT, 1, at(9, minute))
    assert bucket.doc()["spent"] == [{"item": "vertical-a", "kind": "vertical", "sample": False, "n": 3,
                                      "first": "2026-12-17T09:01:00+00:00", "last": "2026-12-17T09:03:00+00:00"}]
    assert bucket.doc()["holds"] == [{"item": "vertical-a", "kind": "vertical", "sample": False, "n": 15,
                                      "at": "2026-12-17T09:00:00+00:00", "expires": "2026-12-17T11:03:00+00:00"}]
    n = led.settle(SHORT, 0, at(9, 5))
    assert (n["used"], n["reserved"], n["set_aside"], n["left"], n["left_for_shorts"]) == (3, 0, 15, 82, 97)
    assert bucket.doc() == fresh_doc(updated="2026-12-17T09:05:00+00:00", spent=[
        {"item": "vertical-a", "kind": "vertical", "sample": False, "n": 3,
         "first": "2026-12-17T09:01:00+00:00", "last": "2026-12-17T09:03:00+00:00"}])
    assert list(bucket.objects) == ["2026-12-17"]


def test_a_new_quota_day_gets_its_own_object():
    led, bucket = ledger()
    led.reserve(SHORT, 18, at(7, 30))                        # still the day that began on the 16th
    led.spend(SHORT, 1, at(7, 59))
    led.spend(SHORT, 1, at(8, 0))                            # the job runs across the reset
    led.settle(SHORT, 0, at(8, 1))
    assert sorted(bucket.objects) == ["2026-12-16", "2026-12-17"]
    assert rows(bucket.doc("2026-12-16"), "spent") == [("vertical-a", "vertical", False, 1)]
    assert rows(bucket.doc("2026-12-17"), "spent") == [("vertical-a", "vertical", False, 1)]
    assert led.summary(at(8, 2))["used"] == 1


def test_every_request_is_recorded_with_its_item_and_kind():
    led, bucket = ledger()
    for w, n in ((SHORT, 11), (SAMPLE, 4), (LONG, 30), (SHORT, 2), (LONG_SAMPLE, 5)):
        assert led.reserve(w, n, at())[0] == n
        led.spend(w, n, at())
        led.settle(w, 0, at())
    assert rows(bucket.doc(), "spent") == [("vertical-a", "vertical", False, 13), ("sample-a", "vertical", True, 4),
                                           ("long-a", "long_form", False, 30), ("sample-long", "long_form", True, 5)]
    assert led.summary(at())["by_kind"] == {"long_form": 30, "sample": 9, "vertical": 13}
    assert led.summary(at())["used"] == 52


def test_a_job_that_does_not_fit_reserves_nothing():
    led, bucket = ledger()
    led.reserve(SHORT, 18, at())
    led.settle(SHORT, 18, at())
    assert led.reserve(LONG, 82, at())[0] == 82              # exactly what is left
    before = bucket.doc()
    assert led.reserve(SAMPLE, 1, at())[:2] == (0, why(1, 0, 18, 82, 0))
    assert led.reserve(SHORT_B, 1, at())[:2] == (0, why(1, 0, 18, 82, 0))
    assert led.reserve(LONG_SAMPLE, 1, at())[:2] == (0, why(1, 0, 18, 82, 0))
    assert bucket.doc() == before


def test_a_short_reserves_all_it_needs_or_nothing():
    led, bucket = ledger()
    led.reserve(LONG, 82, at())
    assert led.reserve(SHORT, 20, at(), unit=2)[:2] == (0, why(20, 18, 0, 82, 18))
    assert led.reserve(SAMPLE, 20, at(), unit=2)[0] == 0
    assert rows(bucket.doc(), "holds") == [("long-a", "long_form", False, 82)]


# ---------------------------------------------------------------- Shorts first
def test_the_set_aside_is_kept_for_a_production_short():
    led, bucket = ledger()
    assert led.summary(at()) == {"day": "2026-12-17", "limit": 100, "used": 0, "reserved": 0, "set_aside": 18,
                                 "left": 82, "left_for_shorts": 100, "by_kind": {}, "exhausted": False, "ends": ENDS}
    assert led.reserve(SAMPLE, 83, at())[:2] == (0, why(83, 82, 0, 0, 18))
    assert led.reserve(UNKNOWN, 83, at())[0] == 0
    assert bucket.objects == {}
    assert led.reserve(SAMPLE, 82, at())[0] == 82
    assert led.reserve(vr.Who("sample-b", "vertical", True), 1, at())[0] == 0          # only the set-aside is left
    assert led.reserve(LONG, 1, at())[0] == 0
    assert led.reserve(SHORT, 18, at())[0] == 18             # and the Short gets it
    assert rows(bucket.doc(), "holds") == [("sample-a", "vertical", True, 82), ("vertical-a", "vertical", False, 18)]


def test_the_set_aside_is_the_reserve_less_what_shorts_spent_or_hold():
    led, _ = ledger()
    led.reserve(SHORT, 10, at())
    assert led.summary(at())["set_aside"] == 8               # 10 of the 18 are held by the Short
    led.spend(SHORT, 4, at())
    assert led.summary(at())["set_aside"] == 8               # 4 spent and 6 held
    led.settle(SHORT, 0, at())
    n = led.summary(at())
    assert (n["used"], n["reserved"], n["set_aside"], n["left"], n["left_for_shorts"]) == (4, 0, 14, 82, 96)
    led.reserve(SHORT_B, 20, at())
    led.settle(SHORT_B, 20, at())                            # Shorts have now spent more than the set-aside
    n = led.summary(at())
    assert (n["used"], n["set_aside"], n["left"], n["left_for_shorts"]) == (24, 0, 76, 76)


def test_a_voiced_short_does_not_open_the_set_aside():
    led, bucket = ledger()
    led.reserve(SHORT, 2, at())                              # an older Short re-voices one line
    led.spend(SHORT, 1, at())
    led.settle(SHORT, 0, at())
    assert led.summary(at())["set_aside"] == 17
    assert led.reserve(SAMPLE, 83, at())[0] == 0             # 82 is all a sample can ever have
    assert led.reserve(SAMPLE, 82, at())[0] == 82
    led.settle(SAMPLE, 82, at())
    assert led.reserve(SHORT_B, 17, at())[0] == 17           # the day's Short still has its requests
    assert "short_voiced" not in bucket.doc()


def test_a_sample_or_a_long_form_never_uses_up_the_set_aside():
    led, bucket = ledger()
    for w in (SAMPLE, LONG, LONG_SAMPLE):
        led.reserve(w, 5, at())
        led.settle(w, 5, at())
    n = led.summary(at())
    assert (n["used"], n["set_aside"], n["left"], n["left_for_shorts"]) == (15, 18, 67, 85)


def test_a_sample_is_known_by_either_sign():
    assert vr.who("sample-20261217", "vertical").short is False
    assert vr.who("vertical-1", "vertical", sample=True).short is False
    assert vr.who("vertical-1", "vertical").short is True
    assert vr.who("long-1", "long_form").short is False
    assert vr.who(None, None) == UNKNOWN and UNKNOWN.short is False and UNKNOWN.in_parts is False
    assert (LONG.in_parts, LONG_SAMPLE.in_parts, SHORT.in_parts, SAMPLE.in_parts) == (True, True, False, False)


# ---------------------------------------------------------------- a long-form in sittings
def test_a_long_form_that_does_not_fit_reserves_the_whole_lines_that_do():
    led, bucket = ledger()
    granted, reason, n = led.reserve(LONG, 180, at(), unit=2)            # 90 lines, more than a whole day
    assert (granted, reason) == (82, why(180, 82, 0, 0, 18))
    assert (n["reserved"], n["set_aside"], n["left"]) == (82, 18, 0)
    assert rows(bucket.doc(), "holds") == [("long-a", "long_form", False, 82)]
    led.settle(LONG, 82, at())
    assert led.reserve(LONG, 98, at(), unit=2)[0] == 0       # nothing above the set-aside is left today
    assert led.reserve(LONG, 98, at(8, 0, day=18), unit=2)[0] == 82      # the next day it goes on


def test_a_sitting_is_whole_lines_and_never_from_the_set_aside():
    led, bucket = ledger()
    led.reserve(SAMPLE, 77, at())
    led.settle(SAMPLE, 77, at())                             # 5 are left above the set-aside
    assert led.reserve(LONG, 40, at(), unit=2)[0] == 4       # two whole lines, not two and a half
    led.settle(LONG, 4, at())
    assert led.reserve(LONG_SAMPLE, 40, at(), unit=2)[0] == 0            # 1 is left: not one whole line
    assert led.reserve(LONG_SAMPLE, 40, at(), unit=1)[0] == 1
    n = led.summary(at())
    assert (n["used"], n["reserved"], n["set_aside"], n["left"], n["left_for_shorts"]) == (81, 1, 18, 0, 18)


# ---------------------------------------------------------------- a real refusal by the voice
def test_the_exhausted_mark_holds_back_everyone_but_a_production_short():
    led, bucket = ledger()
    led.reserve(SAMPLE, 20, at(9))
    led.spend(SAMPLE, 3, at(9, 1))
    n = led.settle(SAMPLE, 0, at(9, 2), refused=True)
    assert n["exhausted"] is True
    assert bucket.doc()["exhausted"] == {"item": "sample-a", "at": "2026-12-17T09:02:00+00:00"}
    before = bucket.doc()
    gone = f"the voice refused a request today (its per-day limit); no request until {ENDS}"
    for w in (SAMPLE, LONG, LONG_SAMPLE, UNKNOWN):
        assert led.reserve(w, 1, at(23))[:2] == (0, gone)
    assert bucket.doc() == before
    assert led.reserve(SHORT, 18, at(23))[:2] == (18, "reserved")        # the Short tries, as before the ledger
    assert rows(bucket.doc(), "holds") == [("vertical-a", "vertical", False, 18)]
    assert led.reserve(SAMPLE, 1, at(8, 0, day=18))[0] == 1  # the next quota day is clean
    assert bucket.doc("2026-12-18")["exhausted"] is None


PER_MINUTE = (
    '{"error": {"code": 429, "message": "You exceeded your current quota, please check your plan and billing '
    'details. For more information on this error, head to: https://example.invalid/rate-limits. To monitor your '
    'current usage, head to: https://example.invalid/usage and look at the limits of the plan this project is '
    'on before the request is sent again.\\n* Quota exceeded '
    'for metric: voice.example/generate_requests_per_model, limit: 10\\nPlease retry in 41s.", "status": '
    '"RESOURCE_EXHAUSTED", "details": [{"quotaId": "GenerateRequestsPerMinutePerProjectPerModel"}]}}')
PER_DAY = PER_MINUTE.replace("PerMinute", "PerDay").replace("limit: 10", "limit: 100")


@pytest.mark.parametrize("body, daily", [
    (PER_MINUTE, False), (PER_DAY, True),
    ('{"error": {"code": 429, "message": "Resource has been exhausted (e.g. check quota).", '
     '"status": "RESOURCE_EXHAUSTED"}}', False),
    ('{"error": {"message": "limit: 100 requests per day"}}', True),
    ('{"error": {"message": "limit: 10 requests per minute"}}', False),
    ("", False),
    ('{"quotaId": "RequestsPerDay"}', True), ('{"metric": "voice.example/requests_per_day"}', True),
    ('{"message": "the daily limit is reached"}', True), ('{"message": "Daily quota"}', True),
    ('{"message": "limit per-day reached"}', True),
    ('{"quotaId": "RequestsPerDaylightHour"}', False), ('{"quotaId": "SuperDayPass"}', False),
    ('{"message": "a super day for it"}', False), ('{"message": "per daytime hour"}', False),
    ('{"message": "undaily"}', False), ('{"metric": "daily_ish"}', False), ('{"metric": "requests_per_dayx"}', False),
])
def test_only_a_body_that_names_a_per_day_quota_ends_the_day(body, daily, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(tts_gemini.requests, "post", lambda *a, **k: SimpleNamespace(status_code=429, text=body))
    assert vr.names_daily_quota(body) is daily
    with pytest.raises((RuntimeError, tts_gemini.UsageLimitError)) as e:
        tts_gemini._call("Isang linya.")
    assert e.value.daily_quota is daily and vr.day_limit(e.value) is daily
    assert e.value.http_status == 429 and vr.turned_away(e.value) is True
    assert tts._gemini_rate_limited(e.value) is True         # it is still a waiting voice for the pipeline
    kind = "billing or key problem (429)" if "quota" in body[:400].lower() else "HTTP 429"
    assert str(e.value) == f"Gemini TTS {kind}: {body[:200]}"            # the message is cut as it always was


def test_the_quota_id_is_past_the_cut_of_the_message():
    assert "PerDay" in PER_DAY and "PerDay" not in PER_DAY[:400] and "PerMinute" not in PER_MINUTE[:400]


@pytest.mark.parametrize("status, body", [(401, "API key not valid per day"), (403, "daily"), (500, "per day"),
                                          (400, "requests per day")])
def test_an_error_that_is_not_a_refusal_never_ends_the_day(status, body, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(tts_gemini.requests, "post", lambda *a, **k: SimpleNamespace(status_code=status, text=body))
    with pytest.raises((RuntimeError, tts_gemini.UsageLimitError)) as e:
        tts_gemini._call("Isang linya.")
    assert e.value.daily_quota is False and vr.day_limit(e.value) is False


def test_an_error_without_the_mark_never_ends_the_day():
    assert vr.day_limit(RuntimeError(REFUSED)) is False
    assert vr.day_limit(RuntimeError("Gemini TTS HTTP 429: Rate limit exceeded")) is False
    assert vr.day_limit(refused(daily="yes")) is False
    assert vr.day_limit(refused()) is True


# ---------------------------------------------------------------- reserves that would leak
def test_a_crashed_runs_reserve_expires():
    led, bucket = ledger()
    led.reserve(SAMPLE, 82, at(9))                           # then the run dies: no spend, no settle
    other = vr.Who("sample-b", "vertical", True)
    assert led.reserve(other, 1, at(10, 59))[0] == 0
    assert led.summary(at(10, 59))["reserved"] == 82
    assert led.summary(at(11, 0))["reserved"] == 0
    assert led.reserve(other, 1, at(11, 0))[0] == 1
    assert rows(bucket.doc(), "holds") == [("sample-b", "vertical", True, 1)]          # the dead one is dropped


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
    assert led.reserve(SHORT, 12, at(9, 30))[0] == 12        # the next run reserves what it still needs
    assert bucket.doc()["holds"] == [{"item": "vertical-a", "kind": "vertical", "sample": False, "n": 12,
                                      "at": "2026-12-17T09:30:00+00:00", "expires": "2026-12-17T11:30:00+00:00"}]
    assert led.summary(at(9, 30))["reserved"] == 12 and led.summary(at(9, 30))["used"] == 6


def test_a_replaced_reserve_is_not_counted_against_the_item_itself():
    led, _ = ledger()
    led.reserve(SAMPLE, 82, at(9))
    assert led.reserve(SAMPLE, 82, at(9, 5))[0] == 82        # its own 82 do not stand in its way


# ---------------------------------------------------------------- races and faults
def test_two_runs_racing_for_the_last_requests_get_them_once():
    led, bucket = ledger()
    other = vr.Ledger(CFG, bucket)
    bucket.before_write = lambda: other.reserve(vr.Who("sample-b", "vertical", True), 82, at())
    granted, _, n = led.reserve(SAMPLE, 82, at())
    assert granted == 0 and n["left"] == 0
    assert rows(bucket.doc(), "holds") == [("sample-b", "vertical", True, 82)]


def test_endless_conflicts_are_a_ledger_fault():
    class Busy:
        def read(self):
            return None, None

        def write(self, body, version):
            raise Conflict
    with pytest.raises(vr.LedgerError, match="keep changing"):
        vr.Ledger(CFG, lambda day: Busy()).reserve(SHORT, 18, at())


CORRUPT = [
    b"", b"not json", b"[]", b'{"v": 0}', b'{"v": "2"}', b'{"v":1,"day":"2026-12-17"',
    json.dumps(fresh_doc(day="2026-12-16")).encode(),
    json.dumps(fresh_doc(spent=[{"item": "x", "kind": "vertical", "sample": False, "n": -4,
                                 "first": "2026-12-17T08:00:00+00:00", "last": "2026-12-17T08:00:00+00:00"}])).encode(),
    json.dumps(fresh_doc(holds=[{"item": "x", "kind": "vertical", "sample": False, "n": 1,
                                 "at": "2026-12-17T08:00:00", "expires": "soon"}])).encode(),
    json.dumps(fresh_doc(exhausted="yes")).encode(),
    json.dumps(fresh_doc(rebuilt=7)).encode(),
]


@pytest.mark.parametrize("body", CORRUPT)
@pytest.mark.parametrize("w", [SAMPLE, LONG, LONG_SAMPLE, UNKNOWN])
def test_a_corrupt_object_is_a_fault_for_anything_but_a_short_and_is_left_alone(body, w):
    led, bucket = ledger()
    bucket.objects["2026-12-17"] = (body, 1)
    for call in (lambda: led.reserve(w, 18, at()), lambda: led.spend(w, 1, at()),
                 lambda: led.settle(w, 1, at()), lambda: led.summary(at())):
        with pytest.raises(vr.Corrupt) as e:
            call()
        assert e.value.version == "1"
    assert bucket.objects["2026-12-17"] == (body, 1)
    assert led.line(at()) == "voice requests: the ledger cannot be read (the request ledger is corrupt)"


@pytest.mark.parametrize("body", CORRUPT)
def test_a_production_short_replaces_a_corrupt_object_with_a_fresh_one(body, caplog):
    led, bucket = ledger()
    bucket.objects["2026-12-17"] = (body, 1)
    with pytest.raises(vr.Corrupt):
        led.summary(at())                                    # reading never repairs
    assert bucket.objects["2026-12-17"] == (body, 1)
    with lease(led, SHORT, 18) as job:
        for _ in range(11):
            job.spend()
    rebuilt = {"item": "vertical-a", "at": "2026-12-17T09:00:00+00:00"}
    assert bucket.doc() == fresh_doc(updated="2026-12-17T09:12:00+00:00", rebuilt=rebuilt, spent=[
        {"item": "vertical-a", "kind": "vertical", "sample": False, "n": 11,
         "first": "2026-12-17T09:01:00+00:00", "last": "2026-12-17T09:11:00+00:00"}])
    assert [r.getMessage() for r in caplog.records if r.levelname == "WARNING"] == [
        "voice requests: the object of 2026-12-17 was corrupt; vertical-a wrote a fresh one, so today's earlier "
        "requests are no longer counted"]
    assert led.reserve(SAMPLE, 82, at(9, 30))[0] == 82       # and the others can use the day again


@pytest.mark.parametrize("body", [b'{"v": 2}', json.dumps(fresh_doc(v=2, units=[])).encode(), b'{"v": 99, "day": 7}'])
def test_an_object_from_newer_code_is_never_rebuilt(body, caplog):
    led, bucket = ledger()
    bucket.objects["2026-12-17"] = (body, 1)
    for w in (SHORT, SAMPLE, LONG):
        with pytest.raises(vr.LedgerError) as e:
            led.reserve(w, 2, at())
        assert not isinstance(e.value, vr.Corrupt)
        assert str(e.value) == "the request ledger was written by newer code than this"
    made = []
    with lease(led, SHORT, 18) as job:                       # the Short goes on, uncounted
        job.spend()
        made.append(1)
    with pytest.raises(tts.VoiceQuotaWait, match="only a production Short may voice without it"):
        with lease(led, SAMPLE, 2):
            raise AssertionError("the body must not run")
    assert made == [1] and bucket.objects["2026-12-17"] == (body, 1) and bucket.writes == 0


def test_the_fresh_object_replaces_only_the_corrupt_version_it_read():
    led, bucket = ledger()
    bucket.objects["2026-12-17"] = (b"not json", 1)
    seen = []

    def another_run_repairs_first():
        good = fresh_doc(spent=[{"item": "sample-a", "kind": "vertical", "sample": True, "n": 40,
                                 "first": "2026-12-17T08:30:00+00:00", "last": "2026-12-17T08:30:00+00:00"}])
        bucket.objects["2026-12-17"] = (json.dumps(good).encode(), 2)
        seen.append("repaired")
    bucket.before_write = another_run_repairs_first
    assert led.reserve(SHORT, 18, at())[0] == 18
    doc = bucket.doc()
    assert seen == ["repaired"] and doc["rebuilt"] is None   # the Short's fresh object lost the race and was dropped
    assert rows(doc, "spent") == [("sample-a", "vertical", True, 40)]
    assert rows(doc, "holds") == [("vertical-a", "vertical", False, 18)]


def test_an_object_written_before_the_set_aside_change_still_reads():
    led, bucket = ledger()
    old = {k: v for k, v in fresh_doc(short_voiced={"item": "vertical-a", "at": "2026-12-17T08:10:00+00:00"},
                                      spent=[{"item": "vertical-a", "kind": "vertical", "sample": False, "n": 11,
                                              "first": "2026-12-17T08:05:00+00:00",
                                              "last": "2026-12-17T08:10:00+00:00"}]).items() if k != "rebuilt"}
    bucket.objects["2026-12-17"] = (json.dumps(old).encode(), 1)
    n = led.summary(at())
    assert (n["used"], n["set_aside"], n["left"]) == (11, 7, 82)         # the old mark opens nothing
    led.reserve(SAMPLE, 1, at())
    assert "short_voiced" not in bucket.doc() and bucket.doc()["rebuilt"] is None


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
    led.settle(SHORT, 7, at())
    led.reserve(SAMPLE, 6, at())
    led.spend(SAMPLE, 2, at())
    led.reserve(LONG, 5, at())
    led.settle(LONG, 1, at(), refused=True)
    writes = bucket.writes
    assert led.line(at()) == ("voice requests 2026-12-17: used 10 of 100 (long_form 1, sample 2, vertical 7), "
                              f"reserved 4, set aside for the Short 11, left 75; EXHAUSTED until {ENDS}")
    assert bucket.writes == writes


# ---------------------------------------------------------------- the ledger's own bucket client
def test_the_ledgers_bucket_client_gives_up_in_seconds(monkeypatch):
    import boto3
    made = []
    monkeypatch.setenv("S3_ACCESS_KEY_ID", "test-id")
    monkeypatch.setenv("S3_SECRET_ACCESS_KEY", "test-secret-not-real")
    monkeypatch.setenv("S3_BACKUP_BUCKET", "test-bucket")
    monkeypatch.setattr(boto3, "client", lambda *a, **k: made.append((a, k)) or "client")
    vr._client.cache_clear()
    try:
        assert vr._Object("voice_requests/gemini/2026-12-17.json")._client() == ("client", "test-bucket")
        assert vr._Object("x")._client() == ("client", "test-bucket")
    finally:
        vr._client.cache_clear()
    assert len(made) == 1 and made[0][0] == ("s3",)
    cfg = made[0][1]["config"]
    assert (cfg.connect_timeout, cfg.read_timeout, cfg.retries) == (3, 5, {"total_max_attempts": 3, "mode": "standard"})
    assert (vr.CONNECT_S, vr.READ_S, vr.ATTEMPTS) == (3, 5, 3)           # at most 2 retries after the first try


def test_the_production_ledger_uses_that_client_and_one_object_a_day(monkeypatch):
    monkeypatch.setenv("S3_BACKUP_BUCKET", "test-bucket")
    led = vr.from_config()
    obj = led.store("2026-12-17")
    assert isinstance(obj, vr._Object) and obj.key == "voice_requests/gemini/2026-12-17.json"
    assert led.raw == channel()["tts"]["gemini"]["quota"]


# ---------------------------------------------------------------- one job (Lease)
def lease(led, w, need, hour=9, unit=1):
    clock = iter(at(hour, m) for m in range(60))
    return vr.Lease(led, w, need, clock=lambda: next(clock), unit=unit)


def test_a_job_counts_each_request_and_releases_the_rest(caplog):
    led, bucket = ledger()
    caplog.set_level(logging.INFO, logger="tfs.media.voice_requests")
    with lease(led, SHORT, 18) as job:
        assert (job.granted, job.lines) == (18, None)
        for _ in range(11):
            job.spend()
        assert rows(bucket.doc(), "holds") == [("vertical-a", "vertical", False, 7)]
    assert rows(bucket.doc(), "spent") == [("vertical-a", "vertical", False, 11)] and bucket.doc()["holds"] == []
    assert [r.getMessage() for r in caplog.records] == [
        "voice requests: vertical-a (vertical) reserved 18. voice requests 2026-12-17: used 0 of 100 (none), "
        "reserved 18, set aside for the Short 0, left 82",
        "voice requests: vertical-a (vertical) made 11, released 7. voice requests 2026-12-17: used 11 of 100 "
        "(vertical 11), reserved 0, set aside for the Short 7, left 82"]


def test_a_job_that_does_not_fit_waits_like_a_rate_limited_voice(caplog):
    led, bucket = ledger()
    led.reserve(LONG, 82, at())
    before = bucket.doc()
    with pytest.raises(tts.VoiceQuotaWait) as e:
        with lease(led, SAMPLE, 2):
            raise AssertionError("the body must not run")
    assert isinstance(e.value, tts.VoiceRateLimited) and isinstance(e.value, vx.VoiceDeferred)
    assert str(e.value) == "sample-a (sample) waits for the voice: " + why(2, 0, 0, 82, 18)
    assert bucket.doc() == before
    assert [r.levelname for r in caplog.records] == ["WARNING"]
    assert caplog.records[0].getMessage() == (
        "voice requests: sample-a (sample) makes no request and waits: " + why(2, 0, 0, 82, 18) + ". voice requests "
        "2026-12-17: used 0 of 100 (none), reserved 82, set aside for the Short 18, left 0")


def test_a_long_form_job_is_told_how_many_lines_fit_and_ends_with_the_wait(caplog):
    led, bucket = ledger()
    caplog.set_level(logging.INFO, logger="tfs.media.voice_requests")
    with lease(led, LONG, 180, unit=2) as job:
        assert (job.granted, job.lines) == (82, 41)
        for _ in range(50):
            job.spend()
    assert rows(bucket.doc(), "spent") == [("long-a", "long_form", False, 50)] and bucket.doc()["holds"] == []
    wait = job.rest()
    assert isinstance(wait, tts.VoiceQuotaWait)
    assert str(wait) == ("long-a (long_form) voiced 41 lines in this sitting (50 requests) and waits for the rest: it "
                         + why(180, 82, 0, 0, 18))
    assert [r.getMessage() for r in caplog.records] == [
        "voice requests: long-a (long_form) reserved 82 of 180: 41 lines now, the rest waits. voice requests "
        "2026-12-17: used 0 of 100 (none), reserved 82, set aside for the Short 18, left 0",
        "voice requests: long-a (long_form) made 50, released 32. voice requests 2026-12-17: used 50 of 100 "
        "(long_form 50), reserved 0, set aside for the Short 18, left 32"]


def test_the_reserve_is_released_on_any_exception():
    led, bucket = ledger()
    with pytest.raises(ZeroDivisionError):
        with lease(led, LONG, 40) as job:
            job.spend()
            job.spend()
            1 / 0
    assert rows(bucket.doc(), "spent") == [("long-a", "long_form", False, 2)]
    assert bucket.doc()["holds"] == [] and bucket.doc()["exhausted"] is None


def test_a_per_day_refusal_in_a_job_marks_the_day_but_never_stops_a_short():
    led, bucket = ledger()
    with pytest.raises(RuntimeError):
        with lease(led, SHORT, 18) as job:
            job.spend()
            job.spend()
            raise refused()
    assert rows(bucket.doc(), "spent") == [("vertical-a", "vertical", False, 2)] and bucket.doc()["holds"] == []
    assert bucket.doc()["exhausted"] == {"item": "vertical-a", "at": "2026-12-17T09:03:00+00:00"}
    with pytest.raises(tts.VoiceQuotaWait, match="the voice refused a request today"):
        with lease(led, SAMPLE, 2):
            raise AssertionError("the body must not run")
    with pytest.raises(tts.VoiceQuotaWait, match="the voice refused a request today"):
        with lease(led, LONG, 2):
            raise AssertionError("the body must not run")
    tried = []
    with lease(led, SHORT, 16) as job:                       # the next run of the Short tries the voice again
        job.spend()
        tried.append(1)
    with lease(led, SHORT_B, 18) as job:                     # and so does another production Short
        job.spend()
        tried.append(2)
    assert tried == [1, 2]
    assert rows(bucket.doc(), "spent") == [("vertical-a", "vertical", False, 3), ("vertical-b", "vertical", False, 1)]


@pytest.mark.parametrize("error", [refused(daily=False), RuntimeError(REFUSED), RuntimeError("HTTP 500")])
def test_a_refusal_that_does_not_name_the_day_marks_nothing(error):
    led, bucket = ledger()
    with pytest.raises(RuntimeError):
        with lease(led, SAMPLE, 20) as job:
            job.spend()
            raise error
    assert bucket.doc()["exhausted"] is None and bucket.doc()["holds"] == []
    assert led.reserve(SHORT, 18, at(10))[0] == 18 and led.reserve(LONG, 5, at(10))[0] == 5


def test_a_request_turned_away_without_using_the_quota_is_taken_back_off_the_count(caplog):
    led, bucket = ledger()
    caplog.set_level(logging.INFO, logger="tfs.media.voice_requests")
    with pytest.raises(RuntimeError):
        with lease(led, SAMPLE, 20) as job:
            for _ in range(3):
                job.spend()
            raise refused(daily=False)                       # the third request got a per-minute 429
    assert rows(bucket.doc(), "spent") == [("sample-a", "vertical", True, 2)]
    assert bucket.doc()["holds"] == [] and bucket.doc()["exhausted"] is None
    assert caplog.records[-1].getMessage() == (
        "voice requests: sample-a (sample) made 3, released 17; the last one was turned away (not the per-day "
        "limit) and is not counted. voice requests 2026-12-17: used 2 of 100 (sample 2), reserved 0, set aside for "
        "the Short 18, left 80")


def test_a_per_day_refusal_and_any_other_error_stay_counted():
    for error, n in ((refused(), 3), (RuntimeError("Gemini TTS HTTP 500: internal"), 3), (ZeroDivisionError(), 3)):
        led, bucket = ledger()
        with pytest.raises(type(error)):
            with lease(led, SAMPLE, 20) as job:
                for _ in range(3):
                    job.spend()
                raise error
        assert rows(bucket.doc(), "spent") == [("sample-a", "vertical", True, n)]


@pytest.mark.parametrize("error", [
    tts_gemini.NarrationQualityError("narration below 0.7 letter match for scene 429: best 0.650 heard 'x'"),
    tts_gemini.NarrationQualityError("narration below 0.7 letter match for scene 12: best 0.650 heard 'ang rate "
                                     "limit ng tubig'"),
    RuntimeError("Gemini TTS HTTP 429: Rate limit exceeded, RESOURCE_EXHAUSTED, Free Tier"),     # the words, no mark
    RuntimeError(REFUSED),
])
def test_only_the_narrators_own_mark_takes_a_request_back_never_the_words_of_a_message(error):
    assert tts._gemini_rate_limited(error) is True           # the message alone would have looked like a refusal
    assert vr.turned_away(error) is False
    led, bucket = ledger()
    with pytest.raises(type(error)):
        with lease(led, SAMPLE, 20) as job:
            for _ in range(5):
                job.spend()
            raise error
    assert rows(bucket.doc(), "spent") == [("sample-a", "vertical", True, 5)]


def test_the_narrator_marks_every_refused_reply_with_its_status(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    for status, back in ((429, True), (500, False), (400, False), (403, False)):
        monkeypatch.setattr(tts_gemini.requests, "post",
                            lambda *a, status=status, **k: SimpleNamespace(status_code=status, text="scene 429 said no"))
        with pytest.raises((RuntimeError, tts_gemini.UsageLimitError)) as e:
            tts_gemini._call("Isang linya.")
        assert (e.value.http_status, vr.turned_away(e.value), e.value.daily_quota) == (status, back, False)


def test_a_take_back_that_cannot_be_written_leaves_the_request_counted():
    led, bucket = ledger()
    with pytest.raises(RuntimeError):
        with lease(led, SAMPLE, 20) as job:
            for _ in range(3):
                job.spend()
            bucket.write_error = OSError("read-only")
            raise refused(daily=False)
    assert rows(bucket.doc(), "spent") == [("sample-a", "vertical", True, 3)]
    assert rows(bucket.doc(), "holds") == [("sample-a", "vertical", True, 17)]         # it expires on its own


def test_a_short_that_ran_uncounted_owes_one_less_after_a_turned_away_request():
    led, bucket = ledger()
    bucket.read_error = OSError("down")
    with pytest.raises(RuntimeError):
        with lease(led, SHORT, 18) as job:
            for _ in range(4):
                job.spend()
            bucket.read_error = None
            raise refused(daily=False)
    assert rows(bucket.doc(), "spent") == [("vertical-a", "vertical", False, 3)]


def test_a_job_with_everything_voiced_never_touches_the_bucket():
    led, bucket = ledger()
    bucket.read_error = OSError("down")
    for w in (SHORT, LONG, SAMPLE):
        with lease(led, w, 0) as job:
            assert job.lines is None
    assert bucket.reads == 0 and bucket.objects == {}


# ---------------------------------------------------------------- when the books fail
def test_a_production_short_goes_on_when_the_ledger_cannot_be_read(caplog):
    led, bucket = ledger()
    bucket.read_error = OSError("down")
    made = []
    with lease(led, SHORT, 18) as job:
        assert job.lines is None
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


@pytest.mark.parametrize("w", [LONG, SAMPLE, LONG_SAMPLE, UNKNOWN])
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


# ---------------------------------------------------------------- a machine with no bucket at all
BUCKET = {"S3_BACKUP_BUCKET": "test-bucket", "S3_ACCESS_KEY_ID": "test-id", "S3_SECRET_ACCESS_KEY": "test-secret-not-real"}


def bucket_settings(monkeypatch, names):
    for name, value in BUCKET.items():
        if name in names:
            monkeypatch.setenv(name, value)
        else:
            monkeypatch.delenv(name, raising=False)


def test_without_any_bucket_setting_there_is_no_ledger(monkeypatch):
    assert vr.BUCKET_SETTINGS == tuple(BUCKET)
    bucket_settings(monkeypatch, ())
    assert vr.from_config() is None


@pytest.mark.parametrize("names", [
    ("S3_BACKUP_BUCKET",), ("S3_ACCESS_KEY_ID",), ("S3_SECRET_ACCESS_KEY",),
    ("S3_BACKUP_BUCKET", "S3_ACCESS_KEY_ID"), ("S3_BACKUP_BUCKET", "S3_SECRET_ACCESS_KEY"),
    ("S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY"),
])
def test_a_partly_set_bucket_is_a_failing_ledger_not_an_uncounted_machine(names, monkeypatch, caplog):
    import boto3
    bucket_settings(monkeypatch, names)
    monkeypatch.setattr(boto3, "client", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network in tests")))
    vr._client.cache_clear()
    led = vr.from_config()
    assert isinstance(led, vr.Ledger)
    made = []
    with vr.Lease(led, SHORT, 18, clock=lambda: at(9)) as job:           # the Short goes on
        job.spend()
        made.append(1)
    for w in (SAMPLE, LONG, LONG_SAMPLE, UNKNOWN):
        with pytest.raises(tts.VoiceQuotaWait, match="only a production Short may voice without it"):
            with vr.Lease(led, w, 2, clock=lambda: at(9)):
                raise AssertionError("the body must not run")
    assert made == [1] and not any("NOT COUNTED" in r.getMessage() for r in caplog.records)
    vr._client.cache_clear()


@pytest.mark.parametrize("w", [SHORT, SAMPLE, LONG, LONG_SAMPLE, UNKNOWN])
def test_without_a_ledger_every_kind_runs_uncounted_and_the_log_is_loud(w, caplog):
    with vr.Lease(None, w, 6, unit=2) as job:
        assert (job.granted, job.lines) == (6, None)
        for _ in range(6):
            job.spend()
    assert job.made == 6
    assert [(r.levelname, r.getMessage()) for r in caplog.records] == [(
        "WARNING", f"voice requests: NOT COUNTED. No state bucket is configured on this machine, so {w.item} "
        f"({w.group}) makes up to 6 requests that the day's ledger never sees")]


# ---------------------------------------------------------------- wired into the narrator
@pytest.fixture
def narrator(tmp_path, monkeypatch):
    """The Gemini narrator with a counted fake voice and the memory ledger. `calls` lists every request made."""
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    led, bucket = ledger()
    calls, plan = [], {"match": [], "error_at": None, "error": refused()}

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
    def wrapped(self, ledger_, w, need, clock=None, unit=1):
        init(self, ledger_, w, need, clock=lambda: at(9), unit=unit)
    return wrapped


def script(n):
    return [SimpleNamespace(id=i + 1, text=f"Linya bilang {'abcdefghijklmnop'[i]} ng kuwento.") for i in range(n)]


def voiced(narrator):
    return sorted(p.name for p in narrator.out.glob("*.mp3"))


def test_the_narrator_reserves_the_worst_case_and_counts_second_takes(narrator):
    narrator.plan["match"] = [0.95, 0.80, 0.95, 0.95]        # line 2 needs its second take
    clips = tts.synthesize(script(3), narrator.out, item="vertical-a", kind="vertical")
    assert len(clips) == 3 and len(narrator.calls) == 4
    doc = narrator.bucket.doc()
    assert rows(doc, "spent") == [("vertical-a", "vertical", False, 4)] and doc["holds"] == []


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
    assert narrator.calls == [] and voiced(narrator) == []
    assert rows(narrator.bucket.doc(), "holds") == [("long-a", "long_form", False, 80)]
    clips = tts.synthesize(script(1), narrator.out, item="sample-a", kind="vertical", sample=True)  # needs 2
    assert len(clips) == 1 and len(narrator.calls) == 1
    assert rows(narrator.bucket.doc(), "spent") == [("sample-a", "vertical", True, 1)]


def test_a_short_is_voiced_whole_or_not_at_all(narrator):
    narrator.led.reserve(SAMPLE, 82, at(9))
    narrator.led.reserve(SHORT_B, 10, at(9))                 # 8 are left for another Short
    with pytest.raises(tts.VoiceQuotaWait):
        tts.synthesize(script(5), narrator.out, item="vertical-a", kind="vertical")     # needs 10
    assert narrator.calls == [] and voiced(narrator) == []
    assert len(tts.synthesize(script(4), narrator.out, item="vertical-a", kind="vertical")) == 4


def test_a_sample_is_counted_as_a_sample_even_without_the_flag(narrator):
    tts.synthesize(script(1), narrator.out, item="sample-a", kind="vertical")
    assert rows(narrator.bucket.doc(), "spent") == [("sample-a", "vertical", True, 1)]
    assert narrator.led.summary(at(9))["set_aside"] == 18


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


# ---------------------------------------------------------------- a long-form in sittings, through the narrator
def test_a_long_form_voices_the_lines_that_fit_keeps_them_and_waits(narrator):
    narrator.led.reserve(SAMPLE, 77, at(9))
    narrator.led.settle(SAMPLE, 77, at(9))                   # 5 requests are left above the set-aside
    lines = script(3) + [SimpleNamespace(id=4, text="[pause]")] + script(8)[4:]        # ids 1 2 3 4 5 6 7 8
    with pytest.raises(tts.VoiceQuotaWait) as e:
        tts.synthesize(lines, narrator.out, item="long-a", kind="long_form")           # needs 7 lines x 2
    assert isinstance(e.value, tts.VoiceRateLimited)         # the same waiting state as a rate-limited voice
    assert str(e.value) == ("long-a (long_form) voiced 2 lines in this sitting (2 requests) and waits for the rest: "
                            "it " + why(14, 5, 77, 0, 18))
    assert voiced(narrator) == ["001.mp3", "002.mp3", "004.mp3"]         # two voiced lines and the silent one
    assert len(narrator.calls) == 2
    doc = narrator.bucket.doc()
    assert rows(doc, "spent") == [("sample-a", "vertical", True, 77), ("long-a", "long_form", False, 2)]
    assert doc["holds"] == []
    with pytest.raises(tts.VoiceQuotaWait):                  # the next run goes on from the cache: 3 are left
        tts.synthesize(lines, narrator.out, item="long-a", kind="long_form")
    assert voiced(narrator) == ["001.mp3", "002.mp3", "003.mp3", "004.mp3"] and len(narrator.calls) == 3
    with pytest.raises(tts.VoiceQuotaWait) as e:             # 2 are left: one whole line again
        tts.synthesize(lines, narrator.out, item="long-a", kind="long_form")
    assert len(narrator.calls) == 4 and "voiced 1 lines in this sitting" in str(e.value)
    with pytest.raises(tts.VoiceQuotaWait, match="waits for the voice: needs 6 voice requests"):
        tts.synthesize(lines, narrator.out, item="long-a", kind="long_form")           # 1 left: no whole line
    assert len(narrator.calls) == 4
    n = narrator.led.summary(at(9))
    assert (n["used"], n["reserved"], n["set_aside"], n["left"], n["left_for_shorts"]) == (81, 0, 18, 1, 19)
    assert len(tts.synthesize(script(9), narrator.out / "s", item="vertical-a", kind="vertical")) == 9


def test_a_long_form_that_fits_is_voiced_in_one_go(narrator):
    clips = tts.synthesize(script(8), narrator.out, item="long-a", kind="long_form")
    assert len(clips) == 8 and len(narrator.calls) == 8
    assert rows(narrator.bucket.doc(), "spent") == [("long-a", "long_form", False, 8)]


def test_a_sample_of_a_long_form_is_voiced_in_sittings_too(narrator):
    narrator.led.reserve(SAMPLE, 78, at(9))
    with pytest.raises(tts.VoiceQuotaWait, match=r"sample-long \(sample\) voiced 2 lines in this sitting"):
        tts.synthesize(script(6), narrator.out, item="sample-long", kind="long_form", sample=True)
    assert voiced(narrator) == ["001.mp3", "002.mp3"]
    assert rows(narrator.bucket.doc(), "spent") == [("sample-long", "long_form", True, 2)]


# ---------------------------------------------------------------- refusals, through the narrator
def test_a_per_day_refusal_keeps_the_clips_and_marks_the_day_and_the_short_tries_again(narrator):
    narrator.plan["error_at"] = 2
    with pytest.raises(tts.VoiceRateLimited) as e:
        tts.synthesize(script(4), narrator.out, item="vertical-a", kind="vertical")
    assert not isinstance(e.value, tts.VoiceQuotaWait)       # the voice itself refused
    assert voiced(narrator) == ["001.mp3", "002.mp3"]
    doc = narrator.bucket.doc()
    assert rows(doc, "spent") == [("vertical-a", "vertical", False, 3)]  # the refused request is counted too
    assert doc["holds"] == [] and doc["exhausted"] == {"item": "vertical-a", "at": "2026-12-17T09:00:00+00:00"}
    with pytest.raises(tts.VoiceQuotaWait, match="the voice refused a request today"):
        tts.synthesize(script(1), narrator.out / "s", item="sample-a", kind="vertical", sample=True)
    with pytest.raises(tts.VoiceQuotaWait, match="the voice refused a request today"):
        tts.synthesize(script(1), narrator.out / "l", item="long-a", kind="long_form")
    assert len(narrator.calls) == 2                          # neither of them called the voice
    narrator.plan["error_at"] = None
    assert len(tts.synthesize(script(4), narrator.out, item="vertical-a", kind="vertical")) == 4
    assert len(narrator.calls) == 4                          # the Short was never held back by the mark
    assert rows(narrator.bucket.doc(), "spent") == [("vertical-a", "vertical", False, 5)]


def test_a_per_minute_refusal_waits_but_does_not_mark_the_day(narrator):
    narrator.plan.update(error_at=1, error=refused(daily=False))
    with pytest.raises(tts.VoiceRateLimited):
        tts.synthesize(script(3), narrator.out, item="sample-a", kind="vertical", sample=True)
    doc = narrator.bucket.doc()
    assert rows(doc, "spent") == [("sample-a", "vertical", True, 1)] and doc["exhausted"] is None  # 1 sent, 1 turned away
    narrator.plan["error_at"] = None
    assert len(tts.synthesize(script(3), narrator.out, item="sample-a", kind="vertical", sample=True)) == 3


def test_another_fault_of_the_voice_releases_the_reserve_and_is_not_a_wait(narrator):
    narrator.plan.update(error_at=1, error=RuntimeError("Gemini TTS HTTP 500: internal"))
    with pytest.raises(RuntimeError) as e:
        tts.synthesize(script(3), narrator.out, item="vertical-a", kind="vertical")
    assert not isinstance(e.value, vx.VoiceDeferred)
    doc = narrator.bucket.doc()
    assert rows(doc, "spent") == [("vertical-a", "vertical", False, 2)]
    assert doc["holds"] == [] and doc["exhausted"] is None


def test_with_the_bucket_down_the_short_is_voiced_and_a_sample_is_not(narrator):
    narrator.bucket.read_error = OSError("down")
    assert len(tts.synthesize(script(2), narrator.out / "a", item="vertical-a", kind="vertical")) == 2
    with pytest.raises(tts.VoiceQuotaWait):
        tts.synthesize(script(2), narrator.out / "b", item="sample-a", kind="vertical", sample=True)
    with pytest.raises(tts.VoiceQuotaWait):
        tts.synthesize(script(2), narrator.out / "c", item="long-a", kind="long_form")
    assert len(narrator.calls) == 2 and narrator.bucket.objects == {}


def test_with_no_bucket_configured_every_kind_is_voiced_uncounted(narrator, monkeypatch, caplog):
    monkeypatch.setattr(vr, "from_config", lambda: None)
    assert len(tts.synthesize(script(2), narrator.out / "a", item="vertical-a", kind="vertical")) == 2
    assert len(tts.synthesize(script(2), narrator.out / "b", item="sample-a", kind="vertical", sample=True)) == 2
    assert len(tts.synthesize(script(16), narrator.out / "c", item="long-a", kind="long_form")) == 16
    assert len(narrator.calls) == 20 and narrator.bucket.objects == {} and narrator.bucket.reads == 0
    loud = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert len(loud) == 3 and all("NOT COUNTED" in m for m in loud)


def test_a_quota_wait_never_uses_the_other_voice(narrator, monkeypatch):
    used = []
    monkeypatch.setattr(vx, "synthesize", lambda *a, **k: used.append("voxcpm") or [])
    narrator.led.reserve(LONG, 82, at(9))
    with pytest.raises(tts.VoiceQuotaWait):
        tts.synthesize(script(1), narrator.out, item="sample-a", kind="vertical", sample=True)
    assert used == [] and narrator.calls == []


# ---------------------------------------------------------------- the pipeline
def test_the_pipeline_says_who_is_voicing():
    from tfs import pipeline
    assert pipeline._voice_who({"id": "vertical-1", "kind": "vertical", "data": {}}) == {"kind": "vertical", "sample": False}
    assert pipeline._voice_who({"id": "sample-1", "kind": "vertical", "data": {}}) == {"kind": "vertical", "sample": True}
    assert pipeline._voice_who({"id": "vertical-1", "kind": "vertical", "data": {"sample": True}}) == {
        "kind": "vertical", "sample": True}
    assert pipeline._voice_who({"id": "long-1", "kind": "long_form"}) == {"kind": "long_form", "sample": False}


def produce(monkeypatch, it, error):
    from tfs import pipeline
    told, saved = [], []
    monkeypatch.setattr(pipeline, "paused_kinds", lambda: set())
    monkeypatch.setattr(pipeline.db, "get_item", lambda i: it)
    monkeypatch.setattr(pipeline.db, "set_status", lambda *a, **k: saved.append(a))
    monkeypatch.setattr(pipeline, "cached_text", lambda *a: "dossier")
    monkeypatch.setattr(pipeline, "_alert_once", lambda key, text, **k: told.append((key, text)))
    monkeypatch.setattr(pipeline.notify, "send", lambda *a, **k: told.append(("send", a)))

    def wait(*a):
        raise error
    monkeypatch.setattr(pipeline, "_produce_video", wait)
    assert pipeline.produce(it["id"]) is False               # waiting, not failed
    assert saved == []
    return told


PIECE = {"id": "vertical-2026-12-17", "kind": "vertical", "status": "planned", "data": {}}


def test_a_quota_wait_has_its_own_alert_with_the_numbers(monkeypatch):
    wait = tts.VoiceQuotaWait("vertical-2026-12-17 (vertical) waits for the voice: " + why(20, 18, 0, 82, 18))
    assert produce(monkeypatch, PIECE, wait) == [(
        "voice_quota_short", "Voice requests: vertical-2026-12-17 (vertical) waits for the voice: needs 20 voice requests "
        "in the worst case; 18 are left for it today (used 0 of 100, reserved 82, set aside for the Short 18); the "
        f"day ends {ENDS}. No request was wasted; it is retried every run and no other voice is used.")]


def test_a_rate_limited_voice_keeps_its_own_alert(monkeypatch):
    told = produce(monkeypatch, PIECE, tts.VoiceRateLimited("the Gemini voice is rate-limited"))
    assert [key for key, _ in told] == ["voice_limit"] and "rate-limited" in told[0][1]


def test_a_partly_voiced_long_form_is_waiting_too(monkeypatch):
    it = {"id": "long-2026-12-17", "kind": "long_form", "status": "planned", "data": {}}
    wait = tts.VoiceQuotaWait("long-2026-12-17 (long_form) voiced 41 lines in this sitting (50 requests) and waits")
    assert [key for key, _ in produce(monkeypatch, it, wait)] == ["voice_quota"]         # not the Short's key


@pytest.mark.parametrize("it", [
    {"id": "sample-2026-12-17", "kind": "vertical", "status": "planned", "data": {"sample": True}},
    {"id": "sample-2026-12-17", "kind": "long_form", "status": "planned", "data": {}},
    {"id": "vertical-2026-12-17", "kind": "vertical", "status": "planned", "data": {"sample": True}},
])
def test_a_waiting_sample_sends_no_telegram_at_all(it, monkeypatch, caplog):
    assert produce(monkeypatch, it, tts.VoiceQuotaWait("waits for the voice: needs 4")) == []
    assert [r.getMessage() for r in caplog.records if r.levelname == "WARNING"] == [
        f"{it['id']}: a sample waits for voice requests; no alert is sent (waits for the voice: needs 4)"]


# ---------------------------------------------------------------- a reserve that grows
def test_a_top_up_adds_to_the_reserve_all_or_nothing_and_writes_nothing_when_refused():
    led, bucket = ledger()
    led.reserve(SAMPLE, 70, at())
    led.settle(SAMPLE, 70, at())
    assert led.reserve(LONG, 4, at())[0] == 4                # 12 are left above the Short's 18; 8 after this
    led.spend(LONG, 3, at())
    writes = bucket.writes
    granted, reason, n = led.top_up(LONG, 8, at(9, 30))
    assert (granted, reason, n["reserved"], n["left"]) == (8, "reserved", 9, 0)
    assert rows(bucket.doc(), "holds") == [("long-a", "long_form", False, 9)]
    assert bucket.doc()["holds"][0]["expires"] == "2026-12-17T11:30:00+00:00" and bucket.writes == writes + 1
    granted, reason, n = led.top_up(LONG, 1, at(9, 30))
    assert granted == 0 and reason == ("needs 1 more voice requests in the worst case; 0 are left for it today (used "
                                       f"73 of 100, reserved 9, set aside for the Short 18); the day ends {ENDS}")
    assert bucket.writes == writes + 1 and rows(bucket.doc(), "holds") == [("long-a", "long_form", False, 9)]
    assert led.top_up(SHORT, 18, at(9, 30))[0] == 18         # the set-aside is still the Short's
    assert led.top_up(SHORT, 1, at(9, 30))[0] == 0


def test_a_top_up_after_the_reserve_ran_out_or_expired_starts_a_new_one_and_the_mark_holds_it_back():
    led, bucket = ledger()
    assert led.top_up(LONG, 2, at())[0] == 2                 # nothing held before
    assert rows(bucket.doc(), "holds") == [("long-a", "long_form", False, 2)]
    assert led.top_up(LONG, 2, at(12))[0] == 2               # the first one expired at 11:00
    assert rows(bucket.doc(), "holds") == [("long-a", "long_form", False, 2)]
    led.settle(SHORT, 0, at(12), refused=True)
    writes = bucket.writes
    granted, reason, _ = led.top_up(LONG, 2, at(12))
    assert granted == 0 and reason.startswith("the voice refused a request today") and bucket.writes == writes
    assert led.top_up(SHORT, 2, at(12))[0] == 2
    with pytest.raises(vr.LedgerError):
        led.top_up(LONG, 0, at(12))


def test_a_job_may_reserve_more_and_never_spends_past_what_it_holds(caplog):
    led, bucket = ledger()
    led.reserve(SAMPLE, 76, at())
    led.settle(SAMPLE, 76, at())                             # 6 are left above the Short's 18
    caplog.set_level(logging.INFO, logger="tfs.media.voice_requests")
    with lease(led, LONG, 2) as job:
        job.spend()
        job.spend()
        assert job.more(0) == 0 and job.more(4) == 4 and job.granted == 6
        assert rows(bucket.doc(), "holds") == [("long-a", "long_form", False, 4)]
        assert job.more(1) == 0 and job.granted == 6         # nothing is left
        assert job.why.startswith("needs 1 more voice requests in the worst case; 0 are left")
        job.spend()
    assert rows(bucket.doc(), "spent")[-1] == ("long-a", "long_form", False, 3) and bucket.doc()["holds"] == []
    said = [r.getMessage() for r in caplog.records]
    assert said[1].startswith("voice requests: long-a (long_form) reserved 4 more (6 in all). ")
    assert said[2].startswith("voice requests: long-a (long_form) gets 0 of 1 more: needs 1 more voice requests")
    assert said[3].startswith("voice requests: long-a (long_form) made 3, released 3. ")


def test_reserving_more_on_an_uncounted_machine_or_with_failed_books():
    with vr.Lease(None, LONG, 2, clock=at) as job:
        assert job.more(4) == 4 and job.granted == 6
    led, bucket = ledger()
    with lease(led, LONG, 2) as job:
        bucket.read_error = OSError("down")
        with pytest.raises(tts.VoiceQuotaWait, match="reserving more"):
            job.more(2)
    led, bucket = ledger()
    bucket.read_error = OSError("down")
    with lease(led, SHORT, 2) as job:                        # a production Short already goes on uncounted
        assert job.more(2) == 2


def test_a_top_up_with_a_step_drops_whole_lines_until_it_fits():
    led, bucket = ledger()
    led.reserve(SAMPLE, 75, at())
    led.settle(SAMPLE, 75, at())                             # 7 are left above the Short's 18
    led.reserve(LONG, 2, at())                               # 5 after this
    granted, reason, n = led.top_up(LONG, 8, at(), step=2)   # four lines of two takes: two fit
    assert granted == 4 and n["left"] == 1 and rows(bucket.doc(), "holds") == [("long-a", "long_form", False, 6)]
    assert reason == ("needs 8 more voice requests in the worst case; 5 are left for it today (used 75 of 100, "
                      f"reserved 2, set aside for the Short 18); the day ends {ENDS}")
    writes = bucket.writes
    assert led.top_up(LONG, 3, at(), step=2)[0] == 1         # 3 is one line and a half already held: the 1 completes it
    assert led.top_up(LONG, 2, at(), step=2)[0] == 0 and led.top_up(LONG, 2, at())[0] == 0
    assert bucket.writes == writes + 1
    with pytest.raises(vr.LedgerError):
        led.top_up(LONG, 2, at(), step=0)


def test_a_job_that_gets_part_of_what_it_asked_for_knows_how_much(caplog):
    led, bucket = ledger()
    led.reserve(SAMPLE, 76, at())
    led.settle(SAMPLE, 76, at())                             # 6 are left
    with lease(led, LONG, 2) as job:
        assert job.more(6, step=2) == 4 and job.granted == 6
        assert job.why.startswith("needs 6 more voice requests in the worst case; 4 are left")
    assert [r.getMessage().split(". voice requests")[0] for r in caplog.records if r.levelname == "WARNING"] == [
        "voice requests: long-a (long_form) gets 4 of 6 more: needs 6 more voice requests in the worst case; 4 are "
        f"left for it today (used 76 of 100, reserved 2, set aside for the Short 18); the day ends {ENDS}"]


def test_the_room_an_item_has_counts_its_own_leftover_reserve_as_free():
    led, bucket = ledger()
    before = led.room(LONG, at())["left"]
    led.reserve(LONG, 4, at())
    writes = bucket.writes
    assert led.room(LONG, at())["left"] == before and led.room(SAMPLE, at())["left"] == before - 4
    assert bucket.writes == writes                          # it only looks
