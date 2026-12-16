"""Request ledger for the Gemini narrator: how many voice requests each quota day has used, and who used them.

The voice model allows a fixed number of requests a day (`tts.gemini.quota` in channel.yaml: the limit, the UTC hour
the day starts, the set-aside for the daily Short, how long a reserve lives). Nothing here calls the voice; it only
decides and keeps the books, like voice_budget.py does for money.

How one voice job goes (see `Lease`):
1. reserve: BEFORE the first request the job reserves its worst case (lines still to voice x takes). If that does not
   fit in what is left of the day, the job makes no request and waits, so it never starts what it cannot finish.
2. spend: each real request (second takes and re-voices too) moves one from the job's reserve to the day's count,
   and keeps the reserve alive.
3. settle: the unused reserve is released, also when the job fails.

Shorts first: until a production Short has been voiced in the quota day, `short_reserve` requests are kept for
production Shorts only. Samples and long-form may use what is above it.

A real refusal by the voice (429) marks the day as exhausted: the count can drift (other tools, a crashed run), so
from then on every job waits without calling until the next quota day.

The books are one object per quota day in the private state bucket, changed only with conditional writes. A reserve
carries its item and an expiry, so a crashed run cannot hold requests for ever; the same item reserving again
replaces its own entry.

When the books cannot be read or written: a production Short goes on as before the ledger existed (a warning in the
log, nothing else), anything else waits.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .tts import VoiceQuotaWait, _gemini_rate_limited
from .voice_budget import Conflict, R2Store

log = logging.getLogger(__name__)

PREFIX = "voice_requests/gemini/"   # outside state/ and voice/, so no sync or cleanup touches it
TRIES = 20                          # attempts when other runs change the object at the same moment
_PER_MINUTE = re.compile(r"per[\s_-]?minute", re.I)
_PER_DAY = re.compile(r"per[\s_-]?day", re.I)


class LedgerError(RuntimeError):
    """The books or the config cannot be trusted."""


@dataclass(frozen=True)
class Who:
    item: str
    kind: str                       # vertical | long_form | ...
    sample: bool = False

    @property
    def short(self) -> bool:
        """A production Short: the only spender of the set-aside."""
        return self.kind == "vertical" and not self.sample

    @property
    def group(self) -> str:
        return "sample" if self.sample else (self.kind or "other")


def who(item: str | None, kind: str | None, sample: bool = False) -> Who:
    name = str(item or "").strip() or "(no item)"
    return Who(name, str(kind or "").strip(), bool(sample) or name.startswith("sample-"))


# ---------------------------------------------------------------- config and time
def _whole(v, name: str, low: int, high: int | None = None) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v < low or (high is not None and v > high):
        raise LedgerError(f"tts.gemini.quota.{name} is missing or not a valid whole number")
    return v


class _Config:
    """tts.gemini.quota from channel.yaml. A missing or wrong value raises; no number is repeated in the code."""

    def __init__(self, raw):
        if not isinstance(raw, dict):
            raise LedgerError("tts.gemini.quota is missing")
        self.limit = _whole(raw.get("daily_requests"), "daily_requests", 1)
        self.reset_hour = _whole(raw.get("reset_hour_utc"), "reset_hour_utc", 0, 23)
        self.aside = _whole(raw.get("short_reserve"), "short_reserve", 0, self.limit)
        hours = raw.get("reserve_hours")
        if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not 0 < hours <= 24:
            raise LedgerError("tts.gemini.quota.reserve_hours is missing or not a valid number")
        self.expiry = timedelta(hours=float(hours))


def _utc(t: datetime) -> datetime:
    if not isinstance(t, datetime) or t.tzinfo is None:
        raise LedgerError("a time without a time zone")
    return t.astimezone(timezone.utc)


def quota_day(now: datetime, reset_hour: int) -> tuple[str, datetime, datetime]:
    """(name, start, end) of the quota day `now` is in. The name is the UTC date the day starts on."""
    shifted = _utc(now) - timedelta(hours=reset_hour)
    start = shifted.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(hours=reset_hour)
    return shifted.date().isoformat(), start, start + timedelta(days=1)


# ---------------------------------------------------------------- the day's document
def _fresh(cfg: _Config, name: str, start: datetime, end: datetime) -> dict:
    return {"v": 1, "day": name, "starts": start.isoformat(), "ends": end.isoformat(), "limit": cfg.limit,
            "spent": [], "holds": [], "short_voiced": None, "exhausted": None, "updated": start.isoformat()}


def _entry_ok(e, times: tuple[str, ...]) -> bool:
    if not isinstance(e, dict) or not isinstance(e.get("item"), str) or not e["item"]:
        return False
    if not isinstance(e.get("kind"), str) or type(e.get("sample")) is not bool:
        return False
    if type(e.get("n")) is not int or e["n"] < 0:
        return False
    for t in times:
        _utc(datetime.fromisoformat(e[t]))
    return True


def _parse(body: bytes, name: str) -> dict:
    try:
        doc = json.loads(body)
        if not isinstance(doc, dict) or doc["v"] != 1 or doc["day"] != name:
            raise ValueError("not this day's object")
        for t in ("starts", "ends", "updated"):
            _utc(datetime.fromisoformat(doc[t]))
        if not isinstance(doc["spent"], list) or not isinstance(doc["holds"], list):
            raise ValueError("lists")
        if not all(_entry_ok(e, ("first", "last")) for e in doc["spent"]):
            raise ValueError("spent")
        if not all(_entry_ok(e, ("at", "expires")) for e in doc["holds"]):
            raise ValueError("holds")
        for flag in ("short_voiced", "exhausted"):
            f = doc[flag]
            if f is not None:
                if not isinstance(f, dict) or not isinstance(f.get("item"), str):
                    raise ValueError(flag)
                _utc(datetime.fromisoformat(f["at"]))
        return doc
    except (LedgerError, KeyError, TypeError, ValueError, AttributeError) as e:
        raise LedgerError("the request ledger is corrupt") from e


def _is_short(e: dict) -> bool:
    return e["kind"] == "vertical" and not e["sample"]


def _live(doc: dict, now: datetime) -> list[dict]:
    utc = _utc(now)
    return [h for h in doc["holds"] if h["n"] > 0 and datetime.fromisoformat(h["expires"]) > utc]


def _numbers(cfg: _Config, doc: dict, now: datetime) -> dict:
    """The read-only summary of one day: used, reserved, set aside, left, and the count by kind."""
    live = _live(doc, now)
    used, reserved = sum(e["n"] for e in doc["spent"]), sum(h["n"] for h in live)
    shorts = sum(e["n"] for e in doc["spent"] if _is_short(e)) + sum(h["n"] for h in live if _is_short(h))
    aside = 0 if doc["short_voiced"] else max(0, cfg.aside - shorts)
    by: dict[str, int] = {}
    for e in doc["spent"]:
        group = "sample" if e["sample"] else (e["kind"] or "other")
        by[group] = by.get(group, 0) + e["n"]
    return {"day": doc["day"], "limit": cfg.limit, "used": used, "reserved": reserved, "set_aside": aside,
            "left": max(0, cfg.limit - used - reserved - aside), "left_for_shorts": max(0, cfg.limit - used - reserved),
            "by_kind": dict(sorted(by.items())), "short_voiced": doc["short_voiced"] is not None,
            "exhausted": doc["exhausted"] is not None, "ends": doc["ends"]}


def _text(n: dict) -> str:
    by = ", ".join(f"{k} {v}" for k, v in n["by_kind"].items()) or "none"
    flags = ("; EXHAUSTED until " + n["ends"] if n["exhausted"] else "") + ("; Short voiced" if n["short_voiced"] else "")
    return (f"voice requests {n['day']}: used {n['used']} of {n['limit']} ({by}), reserved {n['reserved']}, "
            f"set aside for the Short {n['set_aside']}, left {n['left']}{flags}")


def _mine(rows: list[dict], w: Who) -> dict | None:
    return next((r for r in rows if r["item"] == w.item and r["kind"] == w.kind and r["sample"] == w.sample), None)


def _count(doc: dict, w: Who, n: int, now: datetime) -> None:
    if n <= 0:
        return
    at, row = _utc(now).isoformat(), _mine(doc["spent"], w)
    if row is None:
        doc["spent"].append({"item": w.item, "kind": w.kind, "sample": w.sample, "n": n, "first": at, "last": at})
    else:
        row["n"], row["last"] = row["n"] + n, at


# ---------------------------------------------------------------- the ledger
class Ledger:
    """`store(day)` returns the object of one quota day: read() -> (bytes | None, version), write(bytes, version)."""

    def __init__(self, raw, store):
        self.raw, self.store = raw, store

    def _open(self, cfg: _Config, now: datetime) -> tuple[object, dict, str | None]:
        name, start, end = quota_day(now, cfg.reset_hour)
        store = self.store(name)
        body, version = store.read()
        return store, (_fresh(cfg, name, start, end) if body is None else _parse(body, name)), version

    def _change(self, now: datetime, change):
        """Reads today's object, runs change(cfg, doc) -> (result, changed), saves only if nobody wrote first.
        Every fault leaves as LedgerError, with the type only: a message can hold an address."""
        try:
            cfg = _Config(self.raw)
            for _ in range(TRIES):
                try:
                    store, doc, version = self._open(cfg, now)
                    result, changed = change(cfg, doc)
                    if changed:
                        doc["holds"] = _live(doc, now)
                        doc["updated"] = max(_utc(now).isoformat(), doc["updated"])
                        store.write(json.dumps(doc, sort_keys=True).encode("utf-8"), version)
                    return result
                except Conflict:
                    continue
        except LedgerError:
            raise
        except Exception as e:                             # noqa: BLE001
            raise LedgerError(f"the request ledger cannot be used ({type(e).__name__})") from e
        raise LedgerError("other runs keep changing the request ledger")

    def reserve(self, w: Who, need: int, now: datetime) -> tuple[bool, str, dict]:
        """(fits, reason, numbers). If it fits, the reserve is already saved. An earlier reserve of the same item is
        replaced, not added to."""
        need = _whole(need, "need", 1)

        def change(cfg: _Config, doc: dict):
            doc["holds"] = [h for h in doc["holds"] if h["item"] != w.item]
            n = _numbers(cfg, doc, now)
            room = n["left_for_shorts"] if w.short else n["left"]
            if doc["exhausted"] is not None:
                return (False, f"the voice refused a request today; no request until {doc['ends']}", n), False
            if need > room:
                never = cfg.limit if w.short else cfg.limit - cfg.aside
                why = (f"needs {need} voice requests in the worst case, {room} are left for it today"
                       + (f" ({n['set_aside']} are kept for the Short)" if n["set_aside"] and not w.short else "")
                       + (f"; a whole day allows only {never}, so it cannot fit as it is" if need > never else "")
                       + f"; the day ends {doc['ends']}")
                return (False, why, n), False
            utc = _utc(now)
            doc["holds"].append({"item": w.item, "kind": w.kind, "sample": w.sample, "n": need,
                                 "at": utc.isoformat(), "expires": (utc + cfg.expiry).isoformat()})
            return (True, "reserved", _numbers(cfg, doc, now)), True

        return self._change(now, change)

    def spend(self, w: Who, n: int, now: datetime) -> dict:
        """Counts `n` real requests and takes them off the item's reserve, which stays alive for another expiry.
        It always counts, also over the limit: the books tell the truth. (A saved write whose reply is lost is
        counted twice; that errs on the safe side.)"""
        def change(cfg: _Config, doc: dict):
            _count(doc, w, n, now)
            hold = _mine(doc["holds"], w)
            if hold is not None:
                hold["n"] = max(0, hold["n"] - n)
                hold["expires"] = (_utc(now) + cfg.expiry).isoformat()
            return _numbers(cfg, doc, now), n > 0

        return self._change(now, change)

    def settle(self, w: Who, n: int, now: datetime, voiced: bool = False, refused: bool = False) -> dict:
        """Ends a job: counts `n` requests not counted yet, releases the item's reserve, and records that the day's
        Short is voiced (`voiced`, production Shorts only) or that the voice refused a request (`refused`)."""
        def change(cfg: _Config, doc: dict):
            before = json.dumps(doc, sort_keys=True)
            _count(doc, w, n, now)
            doc["holds"] = [h for h in doc["holds"] if h["item"] != w.item]
            at = _utc(now).isoformat()
            if voiced and w.short and doc["short_voiced"] is None:
                doc["short_voiced"] = {"item": w.item, "at": at}
            if refused and doc["exhausted"] is None:
                doc["exhausted"] = {"item": w.item, "at": at}
            return _numbers(cfg, doc, now), json.dumps(doc, sort_keys=True) != before

        return self._change(now, change)

    def summary(self, now: datetime) -> dict:
        """Read-only: used, reserved, set_aside, left, by_kind, and the two flags of today. Writes nothing."""
        return self._change(now, lambda cfg, doc: (_numbers(cfg, doc, now), False))

    def line(self, now: datetime) -> str:
        """One line for a log. Never raises."""
        try:
            return _text(self.summary(now))
        except LedgerError as e:
            return f"voice requests: the ledger cannot be read ({e})"


def from_config() -> Ledger:
    from ..config import channel
    raw = (channel().get("tts", {}).get("gemini", {}) or {}).get("quota")
    return Ledger(raw, lambda day: R2Store(f"{PREFIX}{day}.json"))


def day_limit(exc: BaseException) -> bool:
    """True when a voice error is a refusal that ends the day. A refusal that names only a per-minute limit is not."""
    if not _gemini_rate_limited(exc):
        return False
    msg = str(exc)
    return not (_PER_MINUTE.search(msg) and not _PER_DAY.search(msg))


# ---------------------------------------------------------------- one voice job
class Lease:
    """One item's voice job against the ledger. Use it as a context manager around the requests and call `spend()`
    before each one. Waiting is a VoiceQuotaWait, the same wait as a rate-limited voice."""

    def __init__(self, ledger: Ledger, w: Who, need: int, clock=None):
        self.ledger, self.who, self.need = ledger, w, int(need)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.made = 0                # requests really sent
        self.owed = 0                # sent, not yet in the books
        self.books = False           # the reserve is saved and the books still answer

    def _tag(self) -> str:
        return f"{self.who.item} ({self.who.group})"

    def _fault(self, e: LedgerError, doing: str) -> None:
        """Bookkeeping trouble: a production Short carries on uncounted, anything else waits."""
        self.books = False
        if self.who.short:
            log.warning("voice requests: %s: %s failed (%s); the Short goes on without the ledger", self._tag(), doing, e)
            return
        raise VoiceQuotaWait(f"{self._tag()} waits: the voice request ledger failed at {doing} ({e}), "
                             "and only a production Short may voice without it") from e

    def __enter__(self) -> "Lease":
        if self.need <= 0:
            log.info("voice requests: %s needs no new request", self._tag())
            return self
        try:
            fits, why, numbers = self.ledger.reserve(self.who, self.need, self.clock())
        except LedgerError as e:
            self._fault(e, "reserve")
            return self
        if not fits:
            log.warning("voice requests: %s makes no request and waits: %s. %s", self._tag(), why, _text(numbers))
            raise VoiceQuotaWait(f"{self._tag()} waits for the voice: {why}")
        self.books = True
        log.info("voice requests: %s reserved %d. %s", self._tag(), self.need, _text(numbers))
        return self

    def spend(self) -> None:
        """Call just before each real request."""
        counted = False
        if self.books:
            try:
                self.ledger.spend(self.who, self.owed + 1, self.clock())
                counted = True
            except LedgerError as e:
                self._fault(e, "counting a request")     # raises for anything but a production Short
        elif not self.who.short:     # a guard for a caller that went on after a refused reserve
            raise VoiceQuotaWait(f"{self._tag()} has no reserve in the voice request ledger")
        self.made += 1
        self.owed = 0 if counted else self.owed + 1

    def __exit__(self, kind, exc, tb) -> bool:
        if self.need <= 0 and not self.made:
            return False
        refused = exc is not None and not isinstance(exc, VoiceQuotaWait) and day_limit(exc)
        try:
            numbers = self.ledger.settle(self.who, self.owed, self.clock(), voiced=exc is None, refused=refused)
        except LedgerError as e:
            log.warning("voice requests: %s made %d (%d not in the books): settle failed (%s)",
                        self._tag(), self.made, self.owed, e)
            return False
        self.owed = 0
        log.info("voice requests: %s made %d, released %d%s. %s", self._tag(), self.made,
                 max(0, self.need - self.made), "; the voice refused, the day is marked exhausted" if refused else "",
                 _text(numbers))
        return False
