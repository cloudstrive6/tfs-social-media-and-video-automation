"""Offline tests for the paid narration budget guard: no network, no real clock, no Modal."""
import copy
import json
import random
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tfs.media import voice_budget as vb

PHT = timezone(timedelta(hours=8))
CFG = {
    "ledger": "test", "opening": {"until": "2026-12-07", "spent_usd": 0},
    "cap_usd": 26, "samples_usd": 1, "redo_share": 0.30, "lead_days": 5,
    "prices": {"gpu_s": 0.000222, "cpu_core_s": 0.0000131, "memory_gib_s": 0.00000222},
    "worker": {"cpu_cores": 2, "memory_gib": 12, "containers": 4, "chunk_lines": 16, "startup_s": 75, "idle_s": 20,
               "limit_s": 1520},
    "estimate": {"gpu_s_per_audio_s": 8.5, "words_per_s": 1.5},
    "plan": {
        "long_form": {"per_week": 3, "audio_s": 690, "lines": 75, "redo_calls": 3, "redo_audio_s": 50,
                      "redo_cap_calls": 6, "redo_cap_usd": 2.0},
        "vertical": {"per_week": 21, "audio_s": 46.5, "lines": 6, "redo_calls": 1, "redo_audio_s": 20,
                     "redo_cap_calls": 4, "redo_cap_usd": 0.5}}}
RATE = 0.000222 + 2 * 0.0000131 + 12 * 0.00000222


class Store:
    """Memory object with R2's conditional writes, plus switches for the failures a bucket can have."""

    def __init__(self):
        self.body, self.n, self.lock = None, 0, threading.Lock()
        self.read_error = self.write_error = None
        self.lose_reply = False                       # the write is saved, but the caller is told it failed
        self.before_write = None                      # runs once, like another run writing first

    def read(self):
        if self.read_error:
            raise self.read_error
        with self.lock:
            return self.body, (str(self.n) if self.body is not None else None)

    def write(self, body, version):
        hook, self.before_write = self.before_write, None
        if hook:
            hook()
        if self.write_error:
            raise self.write_error
        with self.lock:
            if version != (str(self.n) if self.body is not None else None):
                raise vb.Conflict
            self.body, self.n = body, self.n + 1
        if self.lose_reply:
            self.lose_reply = False
            raise vb.Conflict


def at(day=1, hour=2, month=12, year=2026, tz=timezone.utc, **kw):
    return datetime(year, month, day, hour, tzinfo=tz, **kw)


def guard(cfg=None, **changes):
    return vb.Budget({**copy.deepcopy(cfg or CFG), **changes}, Store(), Store())


def short(key, piece=None, **kw):
    return vb.Call(**{"key": key, "piece": piece or key, "kind": "vertical", "lines": 6, "audio_s": 46.5, **kw})


def long(key, piece=None, **kw):
    return vb.Call(**{"key": key, "piece": piece or key, "kind": "long_form", "lines": 75, "audio_s": 690, **kw})


def fix(key, piece, **kw):
    return short(key, piece, lines=1, audio_s=kw.pop("audio_s", 8), redo=True, **kw)


def doc(g):
    return json.loads(g.ledger.body)


def used(g, now):
    return sum(c["usd"] for c in vb._in_month(doc(g), now))


def entry(g, key):
    return next(c for c in doc(g)["calls"] if c["key"] == key)


# ---------------------------------------------------------------- price and estimate
def test_rate_estimate_and_hold():
    cfg = vb._Config(CFG)
    assert cfg.rate == pytest.approx(0.00027484)
    est, hold, longest = cfg.price(short("a"))
    assert est == vb._up((46.5 * 8.5 + 95) * RATE) and hold == vb._up(1520 * RATE) and longest == timedelta(seconds=1520)
    est, hold, longest = cfg.price(long("b"))                 # 75 lines = 5 chunks on 4 containers, so two waves
    assert est == vb._up((690 * 8.5 + 5 * 95) * RATE) and hold == vb._up(5 * 1520 * RATE)
    assert longest == timedelta(seconds=2 * 1520)
    assert cfg.price(short("c", takes=2))[0] > cfg.price(short("c"))[0]
    assert cfg.price(short("d", audio_s=0, words=90))[0] == cfg.price(short("d", audio_s=60))[0]
    assert cfg.price(short("e", audio_s=10, words=90))[0] == cfg.price(short("e", audio_s=60))[0]  # the larger one
    est, hold, _ = cfg.price(short("f", audio_s=5000))        # an estimate above the limits raises the hold
    assert hold == est > vb._up(1520 * RATE)


def test_shares_come_from_the_schedule():
    cfg = vb._Config(CFG)
    assert cfg.shares["first"]["long_form"] == pytest.approx(19020 / (19020 + 21 * (46.5 * 8.5 + 95)))
    assert cfg.shares["redo"]["vertical"] == pytest.approx(21 * 265 / (21 * 265 + 9 * 520))
    assert all(sum(s.values()) == pytest.approx(1) for s in cfg.shares.values())


# ---------------------------------------------------------------- first run, new month, lost or broken books
def test_first_run_opens_the_ledger_with_the_spend_so_far():
    g = guard(opening={"until": "2026-12-07", "spent_usd": 3.21})
    d = g.reserve(short("a"), at(2))
    assert d.allow and d.action == "go" and not d.alert and d.pool == "first"
    assert entry(g, "opening")["usd"] == 3_210_000 and entry(g, "a")["basis"] == "reserved"
    assert json.loads(g.marker.body)["id"] == doc(g)["id"]
    assert d.left_month_usd == pytest.approx(26 - 3.21 - d.hold_usd)


def test_status_can_open_the_first_ledger():
    g = guard()
    assert "US$0.00 of 26.00" in g.status(at(1)) and g.marker.body
    assert g.reserve(short("a"), at(20)).allow                # opened in time, so the late first call is fine


def test_first_run_is_refused_without_a_valid_opening():
    for opening in (None, {}, {"until": "2026-12-07"}, {"until": "soon", "spent_usd": 0},
                    {"until": "2026-12-07", "spent_usd": -1}, {"until": "2026-12-07", "spent_usd": None}):
        g = guard(opening=opening)
        d = g.reserve(short("a"), at(1))
        assert not d.allow and d.alert and d.action == "wait" and g.ledger.body is None
    late = guard().reserve(short("a"), at(8))                 # the opening window is over
    assert not late.allow and late.alert


def test_lost_ledger_is_not_a_first_run_even_inside_the_opening_window():
    g = guard()
    assert g.reserve(short("a"), at(1)).allow
    g.ledger.body = None
    d = g.reserve(short("b"), at(1, 5))
    assert not d.allow and d.alert and "lost" in d.reason and g.ledger.body is None
    assert "NO PAID NARRATION" in g.status(at(1, 5))


def test_lost_ledger_and_marker_after_the_window_is_refused():
    g = guard()
    assert g.reserve(short("a"), at(1)).allow
    g.ledger.body = g.marker.body = None
    assert g.reserve(short("b"), at(9)).alert


def test_lost_ledger_in_a_new_month_is_not_mistaken_for_the_new_month():
    g = guard()
    g.reserve(short("a"), at(1))
    g.ledger.body = None
    assert g.reserve(short("b"), at(1, month=1, year=2027)).alert


def test_crash_between_ledger_and_marker_heals_itself():
    g = guard()
    g.marker.write_error = OSError("killed")
    assert g.reserve(short("a"), at(1)).alert                 # no paid call until both objects are saved
    assert g.ledger.body and not g.marker.body
    g.marker.write_error = None
    assert g.reserve(short("a"), at(1, 3)).allow and g.marker.body


@pytest.mark.parametrize("body", [b"", b"not json", b"{}", b"[]", b"null", b"\xff\xfe", b'{"v": 1, "calls": []}'])
def test_corrupt_ledger_is_refused_and_not_overwritten(body):
    g = guard()
    g.reserve(short("a"), at(1))
    g.ledger.body = body
    d = g.reserve(short("b"), at(1, 3))
    assert not d.allow and d.alert and g.ledger.body == body
    with pytest.raises(vb.BudgetError):
        g.settle("a", at(1, 3), seconds=100)
    assert g.ledger.body == body


def test_edited_or_negative_amount_is_refused():
    g = guard()
    g.reserve(short("a"), at(1))
    bad = doc(g)
    bad["calls"][-1]["usd"] = 1                               # hand edit: the checksum no longer matches
    g.ledger.body = json.dumps(bad).encode()
    assert g.reserve(short("b"), at(1, 3)).alert
    bad["calls"][-1]["usd"] = -5_000_000                      # negative, with a matching checksum
    bad["sum"] = vb._checksum(bad)
    g.ledger.body = json.dumps(bad).encode()
    assert g.reserve(short("b"), at(1, 3)).alert


@pytest.mark.parametrize("mark", [b'{"id": "other"}', b"", b"[]", b"null"])
def test_marker_that_does_not_match_is_refused(mark):
    g = guard()
    g.reserve(short("a"), at(1))
    g.marker.body = mark
    assert g.reserve(short("b"), at(1, 3)).alert


@pytest.mark.parametrize("store", ["ledger", "marker"])
def test_unreadable_bucket_is_refused_without_leaking_its_address(store):
    g = guard()
    g.reserve(short("a"), at(1))
    getattr(g, store).read_error = OSError("https://account.example/bucket")
    d = g.reserve(short("b"), at(1, 3))
    assert not d.allow and d.alert and "example" not in d.reason and "example" not in g.status(at(1, 3))


def test_reservation_that_cannot_be_saved_is_refused():
    g = guard()
    g.reserve(short("a"), at(1))
    g.ledger.write_error = OSError("down")
    assert g.reserve(short("b"), at(1, 3)).alert
    assert [c["key"] for c in doc(g)["calls"]] == ["opening", "a"]


@pytest.mark.parametrize("path,value", [
    (("prices", "gpu_s"), None), (("prices", "gpu_s"), 0), (("prices", "cpu_core_s"), -1),
    (("prices", "memory_gib_s"), "cheap"), (("prices",), None), (("cap_usd",), 30), (("cap_usd",), 99),
    (("cap_usd",), -1), (("cap_usd",), float("nan")), (("cap_usd",), True), (("redo_share",), 1),
    (("worker", "limit_s"), None), (("worker", "chunk_lines"), 1.5), (("estimate", "words_per_s"), 0),
    (("plan", "vertical", "redo_cap_usd"), None), (("plan", "vertical", "redo_cap_calls"), -2), (("plan",), {}),
    (("samples_usd",), float("inf"))])
def test_bad_price_or_config_is_refused(path, value):
    cfg = copy.deepcopy(CFG)
    place = cfg
    for k in path[:-1]:
        place = place[k]
    place[path[-1]] = value
    d = vb.Budget(cfg, Store(), Store()).reserve(short("a"), at(1))
    assert not d.allow and d.alert and d.action == "wait"


def test_missing_config_or_key_is_refused():
    assert vb.Budget(None, Store(), Store()).reserve(short("a"), at(1)).alert
    for k in CFG:
        if k == "opening":
            continue
        cfg = copy.deepcopy(CFG)
        del cfg[k]
        assert vb.Budget(cfg, Store(), Store()).reserve(short("a"), at(1)).alert, k


@pytest.mark.parametrize("bad", [
    {"audio_s": -1}, {"audio_s": 0}, {"audio_s": float("nan")}, {"words": -5}, {"lines": 0}, {"lines": -3},
    {"takes": 0}, {"takes": -1}, {"kind": "carousel"}, {"key": ""}, {"piece": ""}])
def test_bad_call_is_refused(bad):
    g = guard()
    call = {"key": "a", "piece": "p", "kind": "vertical", "lines": 6, "audio_s": 46.5, **bad}
    d = g.reserve(vb.Call(**call), at(1))
    assert not d.allow and d.alert


def test_time_without_a_zone_and_a_clock_that_went_back_are_refused():
    g = guard()
    assert g.reserve(short("a"), datetime(2026, 12, 1, 2)).alert
    assert g.reserve(short("a"), at(5)).allow
    assert g.reserve(short("b"), at(5, 1, minute=55)).allow   # a few minutes between runners is normal
    assert g.reserve(short("c"), at(4)).alert


# ---------------------------------------------------------------- local GPU
def test_local_gpu_is_always_free_even_with_broken_books():
    for g in (guard(), vb.Budget(None, Store(), Store())):
        g.ledger.read_error = OSError("down")
        for n in range(50):
            d = g.reserve(short(f"l{n}", "p", provider="local", redo=True), at(31, 23))
            assert d.allow and d.estimate_usd == d.hold_usd == 0 and not d.alert
        assert g.ledger.body is None
    g = guard()
    assert not g.reserve(short("x", provider="other", audio_s=-1), at(1)).allow     # anything else counts as paid


# ---------------------------------------------------------------- reserve, settle, crashes, repeats
def test_settle_swaps_the_hold_for_the_real_time():
    g = guard()
    d = g.reserve(short("a"), at(1))
    assert entry(g, "a")["usd"] == round(d.hold_usd * 1e6)
    assert g.settle("a", at(1, 3), seconds=250, basis="wall") == pytest.approx(250 * RATE, abs=1e-5)
    assert entry(g, "a")["basis"] == "wall"
    assert g.settle("a", at(1, 4), seconds=1, basis="worker") == pytest.approx(250 * RATE, abs=1e-5)  # first one stays
    assert g.settle("a", at(1, 4)) == pytest.approx(250 * RATE, abs=1e-5)
    with pytest.raises(vb.BudgetError):
        g.settle("never-reserved", at(1, 4), seconds=5)
    with pytest.raises(vb.BudgetError):
        g.settle("opening", at(1, 4), seconds=5)


def test_crash_keeps_the_whole_hold_for_the_month():
    g = guard()
    hold = g.reserve(short("a"), at(1)).hold_usd
    for day in (1, 9, 31):                                    # nobody ever settles it
        assert used(g, at(day, 12)) == round(hold * 1e6)
    g.status(at(31))
    assert used(g, at(31)) == round(hold * 1e6)


@pytest.mark.parametrize("seconds", [None, 0, -5, float("nan"), float("inf"), True, "90"])
def test_unknown_time_is_never_zero(seconds):
    g = guard()
    hold = g.reserve(short("a"), at(1)).hold_usd
    assert g.settle("a", at(1, 3), seconds=seconds) == pytest.approx(hold)
    assert entry(g, "a")["basis"] == "unknown"
    assert g.settle("a", at(1, 4), seconds=100, basis="worker") == pytest.approx(100 * RATE, abs=1e-5)


def test_unknown_basis_name_is_not_a_measurement():
    g = guard()
    hold = g.reserve(short("a"), at(1)).hold_usd
    assert g.settle("a", at(1, 3), seconds=1, basis="guess") == pytest.approx(hold)


def test_call_that_costs_more_than_its_estimate():
    g = guard()
    d = g.reserve(short("a"), at(1))
    secs = d.hold_usd / RATE - 1                              # far above the estimate, inside the hold
    assert g.settle("a", at(1, 3), seconds=secs) > d.estimate_usd * 2
    assert used(g, at(1)) <= round(d.hold_usd * 1e6)
    g.reserve(short("b"), at(2))                              # a crash loop can bill past the hold: the books say so
    assert g.settle("b", at(2, 3), seconds=200_000) > 26
    d = g.reserve(short("c"), at(3))
    assert not d.allow and d.left_month_usd == 0 and d.left_today_usd == 0


def test_one_pools_overrun_shuts_every_pool_at_the_cap():
    g = guard()
    assert g.reserve(short("a"), at(1)).allow
    g.settle("a", at(1, 3), seconds=25.8 / RATE)              # a crash loop billed far past the hold
    d = g.reserve(fix("r", "other"), at(31))                  # the redo pool is untouched, but the month is not
    assert not d.allow and d.action == "wait" and "cap" in d.reason
    assert not g.reserve(short("s", sample=True), at(31)).allow


def test_a_key_pays_once():
    g = guard()
    assert g.reserve(short("a", "p"), at(1)).allow
    before = g.ledger.body
    for _ in range(3):                                        # open, then settled: the same key never pays again
        d = g.reserve(short("a", "p"), at(1, 5))
        assert not d.allow and d.action == "wait" and not d.alert and g.ledger.body == before
        g.settle("a", at(1, 5), seconds=100)
        before = g.ledger.body


def test_concurrent_reservations_with_one_key_pay_once():
    g, got = guard(), []
    g.status(at(1))
    start = threading.Barrier(8)

    def run():
        start.wait()
        got.append(g.reserve(short("same", "p"), at(1)))
    threads = [threading.Thread(target=run) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(d.allow for d in got) == 1 and [c["key"] for c in doc(g)["calls"]].count("same") == 1


def test_two_runs_racing_for_the_last_money_get_it_once():
    g = guard()
    g.status(at(1))
    g.record_other("used", 25.3, at(31))                      # US$0.70 left; a sample holds about US$0.42
    other = vb.Budget(g.raw, g.ledger, g.marker)
    rival = []
    g.ledger.before_write = lambda: rival.append(other.reserve(short("rival", sample=True), at(31)))
    mine = g.reserve(short("mine", sample=True), at(31))
    assert rival[0].allow and not mine.allow and used(g, at(31)) <= 26_000_000


def test_first_run_race_opens_one_ledger():
    g = guard(opening={"until": "2026-12-07", "spent_usd": 2})
    other = vb.Budget(g.raw, g.ledger, g.marker)
    g.ledger.before_write = lambda: other.reserve(short("rival"), at(1))
    assert g.reserve(short("mine"), at(1)).allow
    assert [c["key"] for c in doc(g)["calls"]] == ["opening", "rival", "mine"]


def test_saved_write_with_a_lost_reply_is_still_ours():
    g = guard()
    g.status(at(1))
    g.ledger.lose_reply = True
    assert g.reserve(short("a"), at(1)).allow
    assert [c["key"] for c in doc(g)["calls"]] == ["opening", "a"]
    g.ledger.lose_reply = True
    assert g.settle("a", at(1, 3), seconds=100) == pytest.approx(100 * RATE, abs=1e-5)


def test_endless_conflicts_are_refused():
    g = guard()
    g.status(at(1))

    def conflict(*_):
        raise vb.Conflict
    g.ledger.write = conflict
    assert g.reserve(short("a"), at(1)).alert


def test_a_piece_waits_while_its_earlier_call_may_still_run():
    g = guard()
    assert g.reserve(short("a", "p"), at(1, 2)).allow         # the runner dies here; Modal may still be working
    d = g.reserve(short("b", "p"), at(1, 2, minute=10))
    assert not d.allow and d.action == "wait" and "still be running" in d.reason
    assert g.reserve(short("other"), at(1, 2, minute=10)).allow           # other pieces go on
    d = g.reserve(short("c", "p"), at(1, 3))                  # past the 1,520 s limit: allowed, and it is a redo
    assert d.allow and d.pool == "redo" and entry(g, "a")["basis"] == "reserved"


# ---------------------------------------------------------------- month boundary
def test_month_edges_follow_utc_not_manila():
    assert vb.month(at(1, 7, month=1, year=2027, tz=PHT))[0] == at(1, 0)       # 07:00 in Manila is still December
    assert vb.month(at(1, 8, month=1, year=2027, tz=PHT))[0] == at(1, 0, month=1, year=2027)
    assert vb.month(at(31, 23, minute=59)) == (at(1, 0), at(1, 0, month=1, year=2027))
    assert vb.month(at(29, month=2, year=2028))[1] == at(1, 0, month=3, year=2028)


def test_new_month_starts_at_zero_without_an_opening():
    g = guard()
    g.reserve(long("a"), at(1))
    g.raw["opening"] = None
    jan = at(1, 8, month=1, year=2027, tz=PHT)                # the first second of Modal's January
    d = g.reserve(long("b"), jan)
    assert d.allow and d.pool == "first" and used(g, jan) == round(d.hold_usd * 1e6)
    assert used(g, at(31)) > 0                                # December's books are kept through January
    assert g.reserve(short("c"), at(1, month=2, year=2027)).allow
    assert "a" not in [c["key"] for c in doc(g)["calls"]]


def test_no_call_can_run_over_the_month_end():
    g = guard()
    g.status(at(1))
    d = g.reserve(short("a"), at(31, 23, minute=40))          # 20 minutes left, the call may run for 25
    assert not d.allow and d.action == "wait" and "month" in d.reason and not d.alert
    assert g.reserve(short("a"), at(31, 23, minute=30)).allow
    assert not g.reserve(long("b"), at(31, 23, minute=15)).allow           # a long-form needs 51 minutes
    assert g.reserve(short("c"), at(1, 0, month=1, year=2027)).allow


def test_settling_after_the_month_end_stays_in_the_old_month():
    g = guard()
    g.reserve(short("a"), at(31, 23))
    assert g.ledger.body is None                              # the opening window was over, so nothing was opened
    g = guard(opening={"until": "2026-12-31", "spent_usd": 0})
    assert g.reserve(short("a"), at(31, 23)).allow
    g.settle("a", at(1, 1, month=1, year=2027), seconds=300)
    assert used(g, at(31)) == vb._up(300 * RATE) and used(g, at(1, month=1, year=2027)) == 0


def test_piece_caps_carry_over_the_month_end():
    g = guard(opening={"until": "2026-12-31", "spent_usd": 0})
    for n in range(4):
        assert g.reserve(fix(f"r{n}", "p"), at(31, 10 + n)).allow
        g.settle(f"r{n}", at(31, 10 + n), seconds=120)
    assert g.reserve(fix("r4", "p"), at(1, month=1, year=2027)).action == "stop"


# ---------------------------------------------------------------- pacing, shares, redo reserve
def spend_first(g, make, now, secs, n=400):
    """Makes first narrations until one is denied; returns (how many went through, the denial)."""
    for i in range(n):
        key = f"{make.__name__}-{now:%m%d}-{i}"
        d = g.reserve(make(key), now)
        if not d.allow:
            return i, d
        g.settle(key, now, seconds=secs)
    raise AssertionError("never denied")


def test_day_one_has_room_for_the_days_work_but_not_the_month():
    g = guard()
    assert g.reserve(long("l"), at(1)).allow                  # 1 December 2026 is a Tuesday: 1 long-form, 3 Shorts
    g.settle("l", at(1, 4), seconds=2890)
    for n in range(3):
        assert g.reserve(short(f"s{n}"), at(1, 5)).allow
        g.settle(f"s{n}", at(1, 5), seconds=260)
    _, d = spend_first(g, short, at(1, 6), 400)
    assert "today" in d.reason and d.action == "wait" and not d.alert
    assert used(g, at(1)) < 0.2 * 26e6


def test_early_late_and_catch_up_days():
    cfg = vb._Config(CFG)

    def opened(g, day):
        total, today, _ = vb._pool_money(cfg, doc(g), "first", "vertical", at(day))
        return total, today
    g = guard()
    g.status(at(1))
    total, day1 = opened(g, 1)
    assert day1 == pytest.approx(total * 6 / 31, abs=1) and opened(g, 10)[1] == pytest.approx(total * 15 / 31, abs=1)
    assert opened(g, 26)[1] == opened(g, 31)[1] == total      # everything is open at the end, never more
    n, _ = spend_first(g, short, at(1), 400)
    assert not g.reserve(short("x"), at(1, 20)).allow         # used up early: today stays shut...
    assert g.reserve(short("y"), at(2)).allow                 # ...and tomorrow opens one more day
    quiet = guard()                                           # catch-up: nothing spent until day 10
    quiet.status(at(1))
    assert spend_first(quiet, short, at(10), 400)[0] > n * 2


def test_ledger_opened_mid_month_spreads_over_the_days_left():
    g = guard(opening={"until": "2026-12-21", "spent_usd": 10})
    g.status(at(21))
    total, today, _ = vb._pool_money(vb._Config(CFG), doc(g), "first", "vertical", at(21))
    assert today == pytest.approx(total * 6 / 11, abs=1)      # 11 days left and 5 lead days, no burst for 1 to 20
    assert total < 0.7 * (26e6 - 10e6)                        # what was spent before shrinks every pool


def test_long_forms_and_shorts_keep_their_own_shares():
    g = guard()
    g.status(at(1))
    done, d = spend_first(g, long, at(28), 3500)
    assert "long_form" in d.reason and done >= 8
    assert g.reserve(short("s"), at(28)).allow                # long-forms cannot use the Shorts' money
    g = guard()
    g.status(at(1))
    _, d = spend_first(g, short, at(28), 400)
    assert "vertical" in d.reason
    assert g.reserve(long("l"), at(28)).allow                 # and the other way round


def test_first_narrations_never_touch_the_redo_reserve():
    g = guard()
    g.status(at(1))
    for make in (long, short):                                # the worst case: none of the calls is ever settled
        for n in range(300):
            if not g.reserve(make(f"{make.__name__}{n}"), at(31, 2)).allow:
                break
    assert used(g, at(31)) <= 0.7 * 25e6
    for n in range(8):
        d = g.reserve(fix(f"redo{n}", f"piece{n}"), at(31, 3))
        assert d.allow and d.pool == "redo"
    d = g.reserve(short("redo-none"), at(31, 4))
    assert not d.allow and d.pool == "first"


def test_redos_never_take_first_narration_money():
    g = guard()
    g.status(at(1))
    for n in range(300):
        d = g.reserve(fix(f"r{n}", f"p{n}"), at(31, 2))
        if not d.allow:
            break
    assert d.action == "wait" and d.pool == "redo" and g.reserve(short("new"), at(31, 3)).allow


def test_samples_have_their_own_small_pool():
    g = guard()
    g.status(at(1))
    assert not g.reserve(long("big", sample=True), at(5)).allow            # a long-form sample holds over US$1
    got = [g.reserve(short(f"s{n}", sample=True), at(5)).allow for n in range(5)]
    assert got.count(True) == 2
    assert g.reserve(short("real"), at(5)).allow
    assert g.reserve(short("s0-again", "s0", sample=True), at(5, 5)).pool == "sample"


# ---------------------------------------------------------------- redo caps
def test_redo_count_cap_stops_the_piece():
    g = guard()
    assert g.reserve(short("first", "p"), at(5, 1)).allow
    g.settle("first", at(5, 1), seconds=250)
    for n in range(4):                                        # the redo flag is off: a later paid call is a redo anyway
        d = g.reserve(short(f"r{n}", "p", lines=1, audio_s=6), at(5, 2 + n))
        assert d.allow and d.pool == "redo" and d.redos_left == 3 - n
        g.settle(f"r{n}", at(5, 2 + n), seconds=110)
    for again in (fix("r4", "p"), short("r5", "p"), fix("r6", "p", sample=True)):
        d = g.reserve(again, at(9))
        assert not d.allow and d.action == "stop" and not d.alert and d.redos_left == 0
    with pytest.raises(vb.VoiceBudgetStop):
        vb.enforce(d)
    assert g.reserve(short("q"), at(9)).allow                 # only that piece stops


def test_redo_cost_cap_counts_failed_takes():
    g = guard()
    assert g.reserve(fix("r0", "p"), at(5, 1)).allow          # crashed: its whole hold (about US$0.42) counts
    d = g.reserve(fix("r1", "p", audio_s=40), at(5, 3))
    assert not d.allow and d.action == "stop" and "US$0.50" in d.reason
    assert g.reserve(fix("r1", "p", audio_s=2), at(5, 3)).allow            # a smaller one still fits


def test_enforce_raises_the_right_error():
    g = guard()
    d = g.reserve(short("a"), at(1))
    assert vb.enforce(d) is d
    with pytest.raises(vb.VoiceBudgetWait):
        vb.enforce(g.reserve(short("a"), at(1)))
    assert not issubclass(vb.VoiceBudgetWait, vb.VoiceBudgetStop)
    assert not issubclass(vb.VoiceBudgetStop, vb.VoiceBudgetWait)


# ---------------------------------------------------------------- warnings, status, other spend
def test_each_warning_is_sent_once_a_month():
    g = guard()
    g.status(at(1))
    assert g.take_warnings(at(2)) == []
    g.record_other("x1", 18.19, at(2))
    assert g.take_warnings(at(2)) == []                       # US$18.19 is just under 70%
    g.record_other("x2", 0.01, at(2))
    assert len(w := g.take_warnings(at(2))) == 1 and "70%" in w[0]
    assert g.take_warnings(at(3)) == []
    g.record_other("x3", 5.2, at(4))
    assert len(w := g.take_warnings(at(4))) == 1 and "90%" in w[0]
    again = vb.Budget(g.raw, g.ledger, g.marker)              # a new cloud run remembers what was sent
    assert again.take_warnings(at(5)) == []
    jan = at(2, month=1, year=2027)
    assert again.take_warnings(jan) == []
    again.record_other("y", 25, jan)                          # a jump over both sends both, once
    assert len(again.take_warnings(jan)) == 2 and again.take_warnings(jan) == []


def test_concurrent_warnings_are_sent_once():
    g = guard()
    g.record_other("x", 19, at(2))
    other, rival = vb.Budget(g.raw, g.ledger, g.marker), []
    g.ledger.before_write = lambda: rival.extend(other.take_warnings(at(2)))
    assert len(g.take_warnings(at(2)) + rival) == 1


def test_other_spend_counts_once_and_blocks_calls():
    g = guard()
    g.record_other("blender-1", 0.10, at(2))
    g.record_other("blender-1", 0.10, at(2))
    assert used(g, at(2)) == 100_000
    for bad in (-1, 0, float("nan"), None):
        with pytest.raises(vb.BudgetError):
            g.record_other("bad", bad, at(2))
    g.record_other("gap", 25.89, at(2))
    assert not g.reserve(short("a"), at(31)).allow


def test_status_says_what_is_measured_and_what_is_not():
    g = guard()
    for key, kw in (("a", {"seconds": 1000, "basis": "wall"}), ("b", {"seconds": 1000, "basis": "worker"}), ("c", {})):
        assert g.reserve(short(key), at(5)).allow
        g.settle(key, at(5), **kw)
    line = g.status(at(5))
    assert "\n" not in line and len(line) < 500
    assert "worker time 0.27" in line and "clock upper bound 0.27" in line and "full hold) 0.42" in line
    assert "New month: 2027-01-01 00:00 UTC" in line


def test_take_key_changes_with_text_seed_take_and_voice():
    voice = {"model": "m", "master": "x"}
    base = vb.take_key("Anim na taon.", 19, 0, voice)
    assert base == vb.take_key("Anim na taon.", 19, 0, dict(reversed(voice.items())))
    others = [vb.take_key("Anim na taon", 19, 0, voice), vb.take_key("Anim na taon.", 1019, 0, voice),
              vb.take_key("Anim na taon.", 19, 1, voice), vb.take_key("Anim na taon.", 19, 0, {**voice, "master": "y"})]
    assert len({base, *others}) == 5


def test_module_has_no_long_dashes():
    text = Path(vb.__file__).read_text(encoding="utf-8")
    assert chr(0x2013) not in text and chr(0x2014) not in text


# ---------------------------------------------------------------- R2 store (fake client)
class FakeS3:
    def __init__(self, code=None):
        self.code, self.sent = code, {}

    def _maybe_fail(self):
        if self.code:
            from botocore.exceptions import ClientError
            raise ClientError({"Error": {"Code": self.code}}, "op")

    def get_object(self, **kw):
        self._maybe_fail()

    def put_object(self, **kw):
        self.sent = kw
        self._maybe_fail()


def test_r2_store_uses_conditional_writes_and_only_missing_means_missing(monkeypatch):
    from botocore.exceptions import ClientError
    store, s3 = vb.R2Store("voice_budget/x.json"), FakeS3()
    monkeypatch.setattr(store, "_client", lambda: (s3, "b"))
    store.write(b"1", None)
    assert s3.sent["IfNoneMatch"] == "*" and "IfMatch" not in s3.sent
    store.write(b"1", '"tag"')
    assert s3.sent["IfMatch"] == '"tag"' and "IfNoneMatch" not in s3.sent
    s3.code = "PreconditionFailed"
    with pytest.raises(vb.Conflict):
        store.write(b"1", '"tag"')
    s3.code = "NoSuchKey"
    assert store.read() == (None, None)
    for code in ("AccessDenied", "NoSuchBucket", "InternalError"):
        s3.code = code
        with pytest.raises(ClientError):
            store.read()
        with pytest.raises(ClientError):
            store.write(b"1", None)


def test_from_config_without_a_budget_section_refuses(monkeypatch):
    import tfs.config
    for budget in (None, "x", {"ledger": "../up"}, {"ledger": None}):
        monkeypatch.setattr(tfs.config, "channel", lambda b=budget: {"tts": {"voxcpm": {"budget": b}}})
        g = vb.from_config()
        assert g.raw is None and g.reserve(short("a"), at(1)).alert


# ---------------------------------------------------------------- the main promise
@pytest.mark.parametrize("seed", range(12))
def test_spend_and_open_holds_never_pass_the_cap(seed):
    """Random calls over three months: some cost more than their estimate, some crash, some share a key, some lose
    the race, some replies are lost. After every step, settled spend plus open holds stays at or under the cap."""
    rnd = random.Random(seed)
    cfg = copy.deepcopy(CFG)
    cfg["cap_usd"], cfg["redo_share"] = rnd.choice([3, 9, 26]), rnd.choice([0.1, 0.3, 0.5])
    cfg["opening"]["spent_usd"] = rnd.choice([0, 1.5])
    g = vb.Budget(cfg, Store(), Store())
    cap, now, open_calls, allowed, denied, over = vb._down(cfg["cap_usd"]), at(1), [], 0, 0, 0

    def new_call():
        piece = f"p{rnd.randrange(150)}"
        make = rnd.choice([long, short, short, short])
        kw = {"redo": rnd.random() < 0.3, "sample": rnd.random() < 0.05, "takes": rnd.choice([1, 1, 2])}
        if kw["redo"]:
            kw.update(lines=rnd.randint(1, 20), audio_s=rnd.uniform(2, 120))
        return make(f"k{rnd.randrange(5000)}", piece, **kw)

    for _ in range(900):
        now += timedelta(minutes=rnd.choice([1, 10, 120, 480]))
        if rnd.random() < 0.1:
            rival = new_call()
            g.ledger.before_write = lambda r=rival: open_calls.append(g.reserve(r, now))
        g.ledger.lose_reply = rnd.random() < 0.1
        d = g.reserve(new_call(), now)
        g.ledger.before_write, g.ledger.lose_reply = None, False
        assert not d.alert, d.reason
        allowed, denied = allowed + d.allow, denied + (not d.allow)
        open_calls = [c for c in open_calls + [d] if c.allow]
        if open_calls and rnd.random() < 0.7:
            c = open_calls.pop(rnd.randrange(len(open_calls)))
            if rnd.random() < 0.8:                            # the other 20% crash and are never settled
                cost = rnd.uniform(0, c.hold_usd * 0.999)
                over += cost > c.estimate_usd
                secs = rnd.choice([cost / RATE, cost / RATE, cost / RATE, None, -1])
                g.settle(c.key, now, seconds=secs, basis=rnd.choice(["wall", "worker"]))
        books = doc(g)
        months = {c["at"][:7] for c in books["calls"]}
        for m in months:
            assert sum(c["usd"] for c in books["calls"] if c["at"].startswith(m)) <= cap
        assert len({c["key"] for c in books["calls"]}) == len(books["calls"])
    assert allowed > 5 and denied > 20 and over > 0 and now > at(1, month=2, year=2027)
