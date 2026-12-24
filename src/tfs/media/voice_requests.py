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

Shorts first: `short_reserve` requests of every quota day are kept for production Shorts, less what production
Shorts have already spent or hold that day. Samples and long-form may use only what is above it. A Short reserves
all it needs or nothing; a long-form that does not fit reserves the whole lines that do fit, voices them, and waits
for the rest (the clips are cached, so the next run or day goes on from them).

A refusal by the voice that names a per-day quota marks the day as exhausted: the count can drift (other tools, a
crashed run), so from then on samples, long-form and unknown callers wait without calling until the next quota
day. A production Short is never held back by that mark: it tries, as it did before the ledger existed.

The quota day runs from midnight to midnight in the provider's time zone (ZONE); `reset_hour_utc` in the config is
used only when that zone's data is not installed.

The books are one object per quota day in the private state bucket, changed only with conditional writes. A reserve
carries its item and an expiry, so a crashed run cannot hold requests for ever; the same item reserving again
replaces its own entry.

When the books cannot be read or written: a production Short goes on as before the ledger existed (a warning in the
log, nothing else), anything else waits. A production Short that meets a corrupt object replaces it with a fresh
one. On a machine with no bucket configured at all, every kind runs uncounted with a loud warning.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from .tts import VoiceQuotaWait
from .voice_budget import Conflict, R2Store

log = logging.getLogger(__name__)

PREFIX = "voice_requests/gemini/"   # outside state/ and voice/, so no sync or cleanup touches it
TRIES = 20                          # attempts when other runs change the object at the same moment
ZONE = "America/Los_Angeles"        # the provider's quota day is this zone's calendar day
CONNECT_S, READ_S, ATTEMPTS = 3, 5, 3   # the ledger's own bucket client: a hung bucket costs seconds
# a per-day quota named in a refusal: the quota-id segment "PerDay", or the words "per day" / "daily"
_PER_DAY = re.compile(r"PerDay(?![a-z])|(?i:(?<![a-z0-9])per[ _-]day(?![a-z0-9])|(?<![a-z0-9_])daily(?![a-z0-9_]))")
VERSION = 1                         # the object format this code reads and writes
BUCKET_SETTINGS = ("S3_BACKUP_BUCKET", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY")
_zone_warned = False


class LedgerError(RuntimeError):
    """The books or the config cannot be trusted."""


class Corrupt(LedgerError):
    """The day's object cannot be read as a ledger. `version` is the object that was read."""

    def __init__(self, version: str | None):
        super().__init__("the request ledger is corrupt")
        self.version = version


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
    def in_parts(self) -> bool:
        """A long-form (or a sample of one) may voice the lines that fit now and wait for the rest."""
        return self.kind == "long_form"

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


def _zone():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(ZONE)
    except Exception:                                      # noqa: BLE001 - no zone data on this machine
        return None


def quota_day(now: datetime, reset_hour: int) -> tuple[str, datetime, datetime]:
    """(name, start, end) of the quota day `now` is in: the calendar day of ZONE, named by its date there (which is
    also the UTC date it starts on). Without zone data the day starts at `reset_hour` UTC, and the log says so once."""
    global _zone_warned
    zone = _zone()
    if zone is not None:
        local = _utc(now).astimezone(zone)
        nxt = local.date() + timedelta(days=1)
        start = datetime(local.year, local.month, local.day, tzinfo=zone)
        end = datetime(nxt.year, nxt.month, nxt.day, tzinfo=zone)
        return local.date().isoformat(), start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    if not _zone_warned:
        _zone_warned = True
        log.warning("voice requests: no time zone data for %s; the quota day starts at %02d:00 UTC from the config",
                    ZONE, reset_hour)
    shifted = _utc(now) - timedelta(hours=reset_hour)
    start = shifted.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(hours=reset_hour)
    return shifted.date().isoformat(), start, start + timedelta(days=1)


# ---------------------------------------------------------------- the day's document
def _fresh(cfg: _Config, name: str, start: datetime, end: datetime) -> dict:
    return {"v": VERSION, "day": name, "starts": start.isoformat(), "ends": end.isoformat(), "limit": cfg.limit,
            "spent": [], "holds": [], "exhausted": None, "rebuilt": None, "updated": start.isoformat()}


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
        if not isinstance(doc, dict) or doc["v"] != VERSION or doc["day"] != name:
            raise ValueError("not this day's object")
        for t in ("starts", "ends", "updated"):
            _utc(datetime.fromisoformat(doc[t]))
        if not isinstance(doc["spent"], list) or not isinstance(doc["holds"], list):
            raise ValueError("lists")
        if not all(_entry_ok(e, ("first", "last")) for e in doc["spent"]):
            raise ValueError("spent")
        if not all(_entry_ok(e, ("at", "expires")) for e in doc["holds"]):
            raise ValueError("holds")
        doc.pop("short_voiced", None)                      # written until 2026-12-17; never read now
        doc.setdefault("rebuilt", None)
        for flag in ("exhausted", "rebuilt"):
            f = doc[flag]
            if f is not None:
                if not isinstance(f, dict) or not isinstance(f.get("item"), str):
                    raise ValueError(flag)
                _utc(datetime.fromisoformat(f["at"]))
        return doc
    except (LedgerError, KeyError, TypeError, ValueError, AttributeError) as e:
        raise LedgerError("the request ledger is corrupt") from e


def _newer(body: bytes) -> bool:
    """True when the object says it has a higher format version than this code knows."""
    try:
        v = json.loads(body)["v"]
    except (KeyError, TypeError, ValueError):
        return False
    return type(v) is int and v > VERSION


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
    aside = max(0, cfg.aside - shorts)
    by: dict[str, int] = {}
    for e in doc["spent"]:
        group = "sample" if e["sample"] else (e["kind"] or "other")
        by[group] = by.get(group, 0) + e["n"]
    return {"day": doc["day"], "limit": cfg.limit, "used": used, "reserved": reserved, "set_aside": aside,
            "left": max(0, cfg.limit - used - reserved - aside), "left_for_shorts": max(0, cfg.limit - used - reserved),
            "by_kind": dict(sorted(by.items())), "exhausted": doc["exhausted"] is not None, "ends": doc["ends"]}


def _text(n: dict) -> str:
    by = ", ".join(f"{k} {v}" for k, v in n["by_kind"].items()) or "none"
    flags = "; EXHAUSTED until " + n["ends"] if n["exhausted"] else ""
    return (f"voice requests {n['day']}: used {n['used']} of {n['limit']} ({by}), reserved {n['reserved']}, "
            f"set aside for the Short {n['set_aside']}, left {n['left']}{flags}")


def _mine(rows: list[dict], w: Who) -> dict | None:
    return next((r for r in rows if r["item"] == w.item and r["kind"] == w.kind and r["sample"] == w.sample), None)


def _count(doc: dict, w: Who, n: int, now: datetime) -> None:
    """Adds `n` requests to the item's row. A negative `n` takes requests back off it (never below zero)."""
    if n < 0:
        row = _mine(doc["spent"], w)
        if row is not None:
            row["n"] = max(0, row["n"] + n)
        return
    if n == 0:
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

    def _open(self, cfg: _Config, now: datetime, healer: Who | None) -> tuple[object, dict, str | None, bool]:
        """(store, doc, version, rebuilt). A corrupt object is a fault, unless `healer` (a production Short) is
        here: then a fresh document stands in, to be written over exactly the corrupt version."""
        name, start, end = quota_day(now, cfg.reset_hour)
        store = self.store(name)
        body, version = store.read()
        if body is None:
            return store, _fresh(cfg, name, start, end), version, False
        try:
            return store, _parse(body, name), version, False
        except LedgerError as e:
            if _newer(body):                               # newer code wrote it: never replaced, by anyone
                raise LedgerError("the request ledger was written by newer code than this") from e
            if healer is None or not healer.short:
                raise Corrupt(version) from e
        doc = _fresh(cfg, name, start, end)
        doc["rebuilt"] = {"item": healer.item, "at": _utc(now).isoformat()}
        return store, doc, version, True

    def _change(self, now: datetime, change, healer: Who | None = None):
        """Reads today's object, runs change(cfg, doc) -> (result, changed), saves only if nobody wrote first.
        Every fault leaves as LedgerError, with the type only: a message can hold an address."""
        try:
            cfg = _Config(self.raw)
            for _ in range(TRIES):
                try:
                    store, doc, version, rebuilt = self._open(cfg, now, healer)
                    result, changed = change(cfg, doc)
                    if changed or rebuilt:
                        doc["holds"] = _live(doc, now)
                        doc["updated"] = max(_utc(now).isoformat(), doc["updated"])
                        store.write(json.dumps(doc, sort_keys=True).encode("utf-8"), version)
                    if rebuilt:
                        log.warning("voice requests: the object of %s was corrupt; %s wrote a fresh one, so today's "
                                    "earlier requests are no longer counted", doc["day"], healer.item)
                    return result
                except Conflict:
                    continue
        except LedgerError:
            raise
        except Exception as e:                             # noqa: BLE001
            raise LedgerError(f"the request ledger cannot be used ({type(e).__name__})") from e
        raise LedgerError("other runs keep changing the request ledger")

    def reserve(self, w: Who, need: int, now: datetime, unit: int = 1) -> tuple[int, str, dict]:
        """(granted, reason, numbers). `granted` is `need` when the job fits, and then the reserve is already saved;
        0 when it must wait. A long-form that does not fit is granted the whole lines that do (`unit` requests a
        line, never from the set-aside). An earlier reserve of the same item is replaced, not added to.
        The day's exhausted mark holds back everyone but a production Short."""
        need, unit = _whole(need, "need", 1), _whole(unit, "unit", 1)

        def change(cfg: _Config, doc: dict):
            doc["holds"] = [h for h in doc["holds"] if h["item"] != w.item]
            n = _numbers(cfg, doc, now)
            room = n["left_for_shorts"] if w.short else n["left"]
            if doc["exhausted"] is not None and not w.short:
                return (0, f"the voice refused a request today (its per-day limit); no request until {doc['ends']}",
                        n), False
            why = (f"needs {need} voice requests in the worst case; {room} are left for it today (used {n['used']} of "
                   f"{n['limit']}, reserved {n['reserved']}, set aside for the Short {n['set_aside']}); "
                   f"the day ends {doc['ends']}")
            grant = need if need <= room else (room // unit) * unit if w.in_parts else 0
            if grant <= 0:
                return (0, why, n), False
            utc = _utc(now)
            doc["holds"].append({"item": w.item, "kind": w.kind, "sample": w.sample, "n": grant,
                                 "at": utc.isoformat(), "expires": (utc + cfg.expiry).isoformat()})
            return (grant, "reserved" if grant == need else why, _numbers(cfg, doc, now)), True

        return self._change(now, change, healer=w)

    def top_up(self, w: Who, n: int, now: datetime, step: int | None = None) -> tuple[int, str, dict]:
        """(granted, reason, numbers). Adds to the reserve the item already holds: `n` when it fits in what is left
        for the item now. When it does not fit: with `step`, `n` less as many whole steps as it takes to fit (a
        step is one line's takes, so whole lines drop out); without, or when not even that fits, 0 and nothing is
        written. The same rules as `reserve`: never from the set-aside unless the item is a production Short, and
        not after the day's exhausted mark."""
        n = _whole(n, "n", 1)
        step = None if step is None else _whole(step, "step", 1)

        def change(cfg: _Config, doc: dict):
            nums = _numbers(cfg, doc, now)
            if doc["exhausted"] is not None and not w.short:
                return (0, f"the voice refused a request today (its per-day limit); no request until {doc['ends']}",
                        nums), False
            room = nums["left_for_shorts"] if w.short else nums["left"]
            grant, why = n, "reserved"
            if n > room:
                why = (f"needs {n} more voice requests in the worst case; {room} are left for it today (used "
                       f"{nums['used']} of {nums['limit']}, reserved {nums['reserved']}, set aside for the Short "
                       f"{nums['set_aside']}); the day ends {doc['ends']}")
                grant = n - -(-(n - room) // step) * step if step else 0
                if grant <= 0:
                    return (0, why, nums), False
            utc = _utc(now)
            hold = _mine(_live(doc, now), w)
            if hold is None:
                doc["holds"] = [h for h in doc["holds"] if h["item"] != w.item]
                hold = {"item": w.item, "kind": w.kind, "sample": w.sample, "n": 0, "at": utc.isoformat()}
                doc["holds"].append(hold)
            hold["n"] += grant
            hold["expires"] = (utc + cfg.expiry).isoformat()
            return (grant, why, _numbers(cfg, doc, now)), True

        return self._change(now, change, healer=w)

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

        return self._change(now, change, healer=w)

    def settle(self, w: Who, n: int, now: datetime, refused: bool = False) -> dict:
        """Ends a job: counts `n` requests not counted yet (a negative `n` takes back requests that were counted
        but that the voice turned away without using the day's quota), releases the item's reserve, and records
        that the voice refused a request because of its per-day limit (`refused`)."""
        def change(cfg: _Config, doc: dict):
            before = json.dumps(doc, sort_keys=True)
            _count(doc, w, n, now)
            doc["holds"] = [h for h in doc["holds"] if h["item"] != w.item]
            if refused and doc["exhausted"] is None:
                doc["exhausted"] = {"item": w.item, "at": _utc(now).isoformat()}
            return _numbers(cfg, doc, now), json.dumps(doc, sort_keys=True) != before

        return self._change(now, change, healer=w)

    def summary(self, now: datetime) -> dict:
        """Read-only: used, reserved, set_aside, left, by_kind and the exhausted mark of today. Writes nothing."""
        return self._change(now, lambda cfg, doc: (_numbers(cfg, doc, now), False))

    def room(self, w: Who, now: datetime) -> dict:
        """Read-only, like `summary`, as `reserve` would see it for this item: what the item itself still holds from
        an earlier sitting counts as free."""
        def look(cfg: _Config, doc: dict):
            others = {**doc, "holds": [h for h in doc["holds"] if h["item"] != w.item]}
            return _numbers(cfg, others, now), False

        return self._change(now, look)

    def line(self, now: datetime) -> str:
        """One line for a log. Never raises."""
        try:
            return _text(self.summary(now))
        except LedgerError as e:
            return f"voice requests: the ledger cannot be read ({e})"


@lru_cache
def _client():
    """The ledger's own bucket client: short timeouts and few attempts, so a hung bucket never holds a Short up."""
    import boto3
    from botocore.config import Config

    from ..config import env, require_env
    return boto3.client("s3", endpoint_url=env("S3_ENDPOINT_URL") or None,
                        aws_access_key_id=require_env("S3_ACCESS_KEY_ID"),
                        aws_secret_access_key=require_env("S3_SECRET_ACCESS_KEY"), region_name="auto",
                        config=Config(connect_timeout=CONNECT_S, read_timeout=READ_S,
                                      retries={"total_max_attempts": ATTEMPTS, "mode": "standard"}))


class _Object(R2Store):
    def _client(self):
        from ..config import require_env
        return _client(), require_env("S3_BACKUP_BUCKET")


def from_config() -> Ledger | None:
    """The production ledger, or None on a machine with no state bucket configured at all (nothing to share the
    count through): the caller then runs uncounted and says so loudly. "Not at all" means the bucket name and
    both keys are absent; with only some of them set the bucket counts as configured and failing."""
    from ..config import channel, env
    if not any(env(name) for name in BUCKET_SETTINGS):
        return None
    raw = (channel().get("tts", {}).get("gemini", {}) or {}).get("quota")
    return Ledger(raw, lambda day: _Object(f"{PREFIX}{day}.json"))


def names_daily_quota(body: str) -> bool:
    """True only when a refusal's FULL body names a per-day quota. The opening sentence of a refusal is the same
    for every limit and the quota id comes much later, so this must see the body before it is cut for a message."""
    return bool(_PER_DAY.search(body or ""))


def turned_away(exc: BaseException) -> bool:
    """True when the narrator marked this error as its own HTTP 429 (`http_status`, set where the reply is at
    hand). The message is never read: a scene number or a heard phrase in it must not look like a refusal."""
    return getattr(exc, "http_status", None) == 429


def day_limit(exc: BaseException) -> bool:
    """True when the narrator marked this error as a refusal that names a per-day quota (`daily_quota`, set where
    the full body is still at hand). Anything unclear does not end the day."""
    return getattr(exc, "daily_quota", None) is True


# ---------------------------------------------------------------- one voice job
class Lease:
    """One item's voice job against the ledger. Use it as a context manager around the requests and call `spend()`
    before each one. Waiting is a VoiceQuotaWait, the same wait as a rate-limited voice. `granted` says how many
    requests the job may make now: all of `need`, or for a long-form that does not fit, a whole number of lines
    (`unit` requests each); the caller voices those and then raises `rest()`. `ledger` None means no bucket is
    configured on this machine: every kind runs uncounted."""

    def __init__(self, ledger: Ledger | None, w: Who, need: int, clock=None, unit: int = 1):
        self.ledger, self.who, self.need, self.unit = ledger, w, int(need), max(1, int(unit))
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.granted = self.need     # stays so when the job runs uncounted
        self.why = ""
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
        if self.ledger is None:
            log.warning("voice requests: NOT COUNTED. No state bucket is configured on this machine, so %s makes up "
                        "to %d requests that the day's ledger never sees", self._tag(), self.need)
            return self
        try:
            granted, why, numbers = self.ledger.reserve(self.who, self.need, self.clock(), unit=self.unit)
        except LedgerError as e:
            self._fault(e, "reserve")
            return self
        if not granted:
            log.warning("voice requests: %s makes no request and waits: %s. %s", self._tag(), why, _text(numbers))
            raise VoiceQuotaWait(f"{self._tag()} waits for the voice: {why}")
        self.books, self.granted, self.why = True, granted, why
        log.info("voice requests: %s reserved %d%s. %s", self._tag(), granted,
                 "" if granted == self.need else f" of {self.need}: {granted // self.unit} lines now, the rest waits",
                 _text(numbers))
        return self

    @property
    def lines(self) -> int | None:
        """How many lines to voice in this sitting, or None for all of them."""
        return None if self.granted >= self.need else self.granted // self.unit

    def rest(self) -> VoiceQuotaWait:
        """The wait a partly voiced job ends its sitting with (raise it after the `with` block)."""
        return VoiceQuotaWait(f"{self._tag()} voiced {self.granted // self.unit} lines in this sitting ({self.made} "
                              f"requests) and waits for the rest: it {self.why}")

    def more(self, n: int, step: int | None = None) -> int:
        """Reserves `n` more requests on top of what the job holds and returns how many it got: `n`, or with `step`
        (one line's takes) `n` less whole steps when only that fits, or 0. For what it did not get, nothing was
        written and `why` says why; the caller must not make those requests."""
        if n <= 0:
            return 0
        if self.ledger is None:                # uncounted machine: nothing to ask
            self.granted += n
            return n
        if not self.books:                     # a production Short that already goes on without the ledger
            return n if self.who.short else 0
        try:
            got, why, numbers = self.ledger.top_up(self.who, n, self.clock(), step=step)
        except LedgerError as e:
            self._fault(e, "reserving more")   # raises for anything but a production Short
            return n
        if got < n:
            self.why = why
            log.warning("voice requests: %s gets %d of %d more: %s. %s", self._tag(), got, n, why, _text(numbers))
        if got:
            self.granted += got
            log.info("voice requests: %s reserved %d more (%d in all). %s", self._tag(), got, self.granted,
                     _text(numbers))
        return got

    def spend(self) -> None:
        """Call just before each real request."""
        counted = False
        if self.books:
            try:
                self.ledger.spend(self.who, self.owed + 1, self.clock())
                counted = True
            except LedgerError as e:
                self._fault(e, "counting a request")     # raises for anything but a production Short
        elif self.ledger is not None and not self.who.short:     # a caller that went on after a refused reserve
            raise VoiceQuotaWait(f"{self._tag()} has no reserve in the voice request ledger")
        self.made += 1
        self.owed = 0 if counted else self.owed + 1

    def __exit__(self, kind, exc, tb) -> bool:
        if self.ledger is None or (self.need <= 0 and not self.made):
            return False
        ours = exc is not None and not isinstance(exc, VoiceQuotaWait)
        refused = ours and day_limit(exc)
        # a 429 that is not the per-day limit did not use the day's quota: its request comes back off the count
        back = 1 if ours and not refused and self.made and turned_away(exc) else 0
        try:
            numbers = self.ledger.settle(self.who, self.owed - back, self.clock(), refused=refused)
        except LedgerError as e:
            log.warning("voice requests: %s made %d (%d not in the books): settle failed (%s)",
                        self._tag(), self.made, self.owed, e)
            return False
        self.owed = 0
        log.info("voice requests: %s made %d, released %d%s. %s", self._tag(), self.made,
                 max(0, self.granted - self.made),
                 "; the voice refused (per-day limit), the day is marked exhausted" if refused
                 else "; the last one was turned away (not the per-day limit) and is not counted" if back else "",
                 _text(numbers))
        return False
