"""Budget guard for paid narration (VoxCPM2 on Modal). It decides and keeps the books; it never calls Modal.

How a paid call goes:
1. `reserve()` runs BEFORE the call and returns one Decision. Two amounts are worked out:
   - estimate: what the call should cost, on the high side. Today's pace and the redo caps use it.
   - hold: the most it can bill inside the configured time limits. The ledger counts this until the call is settled,
     so a call that costs more than its estimate still fits under the cap.
2. `settle()` runs AFTER the call and swaps the hold for a known amount. A call that is never settled (crash, timeout,
   cancelled run) keeps its whole hold. Nothing here can turn an unknown amount into a smaller one.

Where each amount came from (`basis` in the ledger):
   reserved = running or crashed, whole hold    unknown = the call ended but its time is not known, whole hold
   worker   = seconds reported by the function  wall    = upper bound from the caller's clock
   other    = spend typed in from Modal's usage page (opening balance, test renders)
Only Modal's usage page is the real bill. Its billing reports need a Team or Enterprise plan.

The month is the UTC calendar month, the same as Modal's billing cycle. Each month splits into samples, redos and
first narrations; redos and first narrations split again between the kinds, by the cost of the planned schedule. A
pool opens day by day, `lead_days` ahead, and unused money carries forward. No pool can spend another pool's money.

The ledger is one object in the private state bucket, changed only with conditional writes. A second object (the
marker) proves a ledger was opened, so a lost ledger never looks like a first run. A first run also needs
`opening` in the config, which stops working after its `until` date. Any problem means: no paid call, and an alert.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

CREDIT_USD = 30.0                 # Modal's monthly credit and the workspace limit; the cap must stay below it
WARN_AT = (70, 90)                # percent of the cap; each is sent once a month
TRIES = 20                        # attempts when other runs change the ledger at the same moment
CLOCK_SLACK = timedelta(minutes=10)
OPEN = ("reserved", "unknown")    # the real cost is not known, so the whole hold counts
POOLS = ("first", "redo", "sample", "other")
MICRO = 1_000_000                 # money is kept as whole millionths of a dollar, so sums are exact


class BudgetError(RuntimeError):
    """The books or the config cannot be trusted: no paid call."""


class Conflict(Exception):
    """Another run changed the object first: read it again."""


class VoiceBudgetWait(RuntimeError):
    """No paid narration now. The piece keeps its work and waits; after its slot it expires. It is never posted."""


class VoiceBudgetStop(RuntimeError):
    """The piece has used up its redos: it stops. It is never posted as it is."""


@dataclass(frozen=True)
class Call:
    """One call to the narrator. `lines` is the total over all its chunks; give `words`, `audio_s` or both."""
    key: str                      # unique for each real call
    piece: str
    kind: str                     # long_form | vertical
    lines: int
    words: int = 0
    audio_s: float = 0.0
    takes: int = 1
    redo: bool = False            # the guard also counts any later paid call for the same piece as a redo
    sample: bool = False
    provider: str = "modal"       # only "local" is free


@dataclass(frozen=True)
class Decision:
    allow: bool
    action: str                   # go | wait | stop
    reason: str
    key: str = ""
    pool: str = ""
    estimate_usd: float = 0.0
    hold_usd: float = 0.0
    left_month_usd: float = 0.0   # under the cap, after this call if it is allowed
    left_today_usd: float = 0.0   # in this call's pool today, after this call if it is allowed
    redos_left: int = 0
    alert: bool = False           # the owner must be told: the books or the config are broken


def enforce(d: Decision) -> Decision:
    """Returns an allowed decision; raises the right exception for a denied one."""
    if d.allow:
        return d
    raise (VoiceBudgetStop if d.action == "stop" else VoiceBudgetWait)(d.reason)


def take_key(text: str, seed: int, take: int, voice: dict) -> str:
    """Cache name of one raw take. `voice` holds everything else that changes the sound (model, master clip...)."""
    raw = json.dumps([text, int(seed), int(take), voice], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- numbers, time, config
def _num(v, name: str, zero_ok: bool = False) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 or (v == 0 and not zero_ok):
        raise BudgetError(f"{name} is missing or not a valid number")
    return float(v)


def _count(v, name: str) -> int:
    if _num(v, name) != int(v):
        raise BudgetError(f"{name} must be a whole number")
    return int(v)


def _up(usd: float) -> int:
    return math.ceil(usd * MICRO)                          # always rounded up


def _down(usd: float) -> int:
    return math.floor(usd * MICRO)                         # allowances are rounded down


def _utc(t: datetime) -> datetime:
    if t.tzinfo is None:
        raise BudgetError("a time without a time zone")
    return t.astimezone(timezone.utc)


def month(now: datetime) -> tuple[datetime, datetime]:
    """Modal's billing cycle: from the first of the month (UTC) up to the first of the next month."""
    start = _utc(now).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return start, (start + timedelta(days=32)).replace(day=1)


class _Config:
    """tts.voxcpm.budget from channel.yaml. A missing or wrong value raises, so it can never mean "free"."""

    def __init__(self, raw: dict):
        try:
            self._read(raw)
        except (KeyError, TypeError, AttributeError) as e:
            raise BudgetError(f"budget config is missing or incomplete ({type(e).__name__}: {e})") from e

    def _read(self, raw: dict) -> None:
        self.ledger, self.opening = str(raw["ledger"]), raw.get("opening")
        cap = _num(raw["cap_usd"], "cap_usd")
        if cap >= CREDIT_USD:
            raise BudgetError(f"cap_usd must be below the US${CREDIT_USD:.0f} credit")
        self.cap = _down(cap)
        self.samples = _down(_num(raw["samples_usd"], "samples_usd", zero_ok=True))
        self.redo_share = _num(raw["redo_share"], "redo_share")
        if self.redo_share >= 1:
            raise BudgetError("redo_share must be below 1")
        self.lead = _num(raw["lead_days"], "lead_days", zero_ok=True)
        p, w, e = raw["prices"], raw["worker"], raw["estimate"]
        self.rate = (_num(p["gpu_s"], "gpu_s")                               # US$ per second of one container
                     + _num(p["cpu_core_s"], "cpu_core_s") * _num(w["cpu_cores"], "cpu_cores")
                     + _num(p["memory_gib_s"], "memory_gib_s") * _num(w["memory_gib"], "memory_gib"))
        self.chunk = _count(w["chunk_lines"], "chunk_lines")
        self.containers = _count(w["containers"], "containers")
        self.overhead = _num(w["startup_s"], "startup_s") + _num(w["idle_s"], "idle_s")
        self.limit = _num(w["limit_s"], "limit_s")                           # one chunk: start + run + idle limits
        self.speed = _num(e["gpu_s_per_audio_s"], "gpu_s_per_audio_s")
        self.words_per_s = _num(e["words_per_s"], "words_per_s")
        self.plan = raw["plan"]
        weight = {"first": {}, "redo": {}}
        for kind, k in self.plan.items():
            _count(k["redo_cap_calls"], "redo_cap_calls")
            _num(k["redo_cap_usd"], "redo_cap_usd")
            n = _num(k["per_week"], "per_week")
            weight["first"][kind] = n * self.seconds(_num(k["audio_s"], "audio_s"), _count(k["lines"], "lines"))
            weight["redo"][kind] = (n * _num(k["redo_calls"], "redo_calls")
                                    * self.seconds(_num(k["redo_audio_s"], "redo_audio_s"), 1))
        self.shares = {pool: {kind: v / sum(by.values()) for kind, v in by.items()} for pool, by in weight.items()}

    def seconds(self, audio_s: float, lines: int) -> float:
        """Billed seconds for this much generated audio; every chunk pays its own start and idle time (high side)."""
        return audio_s * self.speed + math.ceil(lines / self.chunk) * self.overhead

    def price(self, call: Call) -> tuple[int, int, timedelta]:
        """(estimate, hold, longest time the call may run)."""
        if call.kind not in self.plan:
            raise BudgetError(f"unknown kind {call.kind!r}")
        if not call.key or not call.piece:
            raise BudgetError("a call needs a key and a piece")
        chunks = math.ceil(_count(call.lines, "lines") / self.chunk)
        audio = max(_num(call.audio_s, "audio_s", zero_ok=True),
                    _num(call.words, "words", zero_ok=True) / self.words_per_s)
        audio = _num(audio, "words or audio_s") * _count(call.takes, "takes")
        estimate = _up(self.seconds(audio, call.lines) * self.rate)
        hold = max(estimate, _up(chunks * self.limit * self.rate))
        return estimate, hold, timedelta(seconds=math.ceil(chunks / self.containers) * self.limit)


# ---------------------------------------------------------------- the ledger document
def _checksum(doc: dict) -> str:
    body = {k: v for k, v in doc.items() if k != "sum"}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()


def _parse(body: bytes) -> dict:
    try:
        doc = json.loads(body)
        if doc["v"] != 1 or doc["sum"] != _checksum(doc):
            raise ValueError("checksum")
        times = [doc["opened"], doc["updated"]]
        for c in doc["calls"]:
            if type(c["usd"]) is not int or c["usd"] < 0 or c["pool"] not in POOLS:
                raise ValueError("bad entry")
            times += [c["at"], c["ends"]]
        for t in times:
            _utc(datetime.fromisoformat(t))
        return doc
    except (BudgetError, KeyError, TypeError, ValueError) as e:
        raise BudgetError("the ledger is corrupt") from e


def _in_month(doc: dict, now: datetime) -> list[dict]:
    start, end = month(now)
    return [c for c in doc["calls"] if start <= datetime.fromisoformat(c["at"]) < end]


def _pool_money(cfg: _Config, doc: dict, pool: str, kind: str, now: datetime) -> tuple[int, int, int]:
    """(whole month, opened by today, used) for one pool, in millionths of a dollar."""
    calls = _in_month(doc, now)
    start, end = month(now)
    free = max(0, cfg.cap - sum(c["usd"] for c in calls if c["pool"] == "other"))
    samples = min(cfg.samples, free)
    if pool == "sample":                                   # one small pool for all kinds, not opened day by day
        return samples, samples, sum(c["usd"] for c in calls if c["pool"] == "sample")
    redo = math.floor((free - samples) * cfg.redo_share)
    size = redo if pool == "redo" else free - samples - redo
    total = math.floor(size * cfg.shares[pool][kind])
    opened = datetime.fromisoformat(doc["opened"])
    first_day = opened.day if opened >= start else 1       # a ledger opened mid-month spreads over the days left
    days = (end - start).days - first_day + 1
    part = min(1.0, (_utc(now).day - first_day + 1 + cfg.lead) / days)
    used = sum(c["usd"] for c in calls if c["pool"] == pool and c["kind"] == kind)
    return total, math.floor(total * part), used


# ---------------------------------------------------------------- where the two objects live
class R2Store:
    """One small object in the private state bucket. It is outside state/, so a state sync never overwrites it."""

    def __init__(self, key: str):
        self.key = key

    def _client(self):
        from . import voice_queue
        return voice_queue._s3(), voice_queue._bucket()

    def read(self) -> tuple[bytes | None, str | None]:
        from botocore.exceptions import ClientError
        s3, bucket = self._client()
        try:
            got = s3.get_object(Bucket=bucket, Key=self.key)
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") == "NoSuchKey":
                return None, None
            raise                                          # no access, no bucket, outage: not the same as missing
        return got["Body"].read(), got["ETag"]

    def write(self, body: bytes, version: str | None) -> None:
        """Creates the object (version None) or replaces exactly that version; otherwise raises Conflict."""
        from botocore.exceptions import ClientError
        s3, bucket = self._client()
        only_if = {"IfMatch": version} if version else {"IfNoneMatch": "*"}
        try:
            s3.put_object(Bucket=bucket, Key=self.key, Body=body, ContentType="application/json", **only_if)
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("PreconditionFailed", "ConditionalRequestConflict", "412"):
                raise Conflict from e
            raise


def from_config() -> "Budget":
    """The production guard. A missing budget section makes every paid call a denial."""
    from ..config import channel
    raw = channel().get("tts", {}).get("voxcpm", {}).get("budget")
    name = raw.get("ledger") if isinstance(raw, dict) else None
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9-]{1,40}", name):
        raw, name = None, "none"
    return Budget(raw, R2Store(f"voice_budget/{name}.json"), R2Store(f"voice_budget_opened/{name}.json"))


# ---------------------------------------------------------------- the guard
class Budget:
    def __init__(self, raw: dict | None, ledger, marker):
        self.raw, self.ledger, self.marker = raw, ledger, marker

    def _load(self, cfg: _Config, now: datetime) -> tuple[dict, str | None]:
        # The marker is read first and written last, so "marker but no ledger" can only mean a lost ledger.
        mark, _ = self.marker.read()
        body, version = self.ledger.read()
        if body is None:
            if mark is not None:
                raise BudgetError("the ledger is missing but was opened before (lost, not a first run)")
            self.ledger.write(self._seal(self._first(cfg, now), now), None)
            raise Conflict                                 # read it back through the normal path
        doc = _parse(body)
        if doc["ledger"] != cfg.ledger:
            raise BudgetError("the ledger belongs to another name")
        if mark is None:
            self.marker.write(json.dumps({"id": doc["id"]}).encode("utf-8"), None)
        else:
            try:
                same = json.loads(mark)["id"] == doc["id"]
            except (KeyError, TypeError, ValueError):
                same = False
            if not same:
                raise BudgetError("the ledger and its marker do not match")
        if _utc(now) < datetime.fromisoformat(doc["updated"]) - CLOCK_SLACK:
            raise BudgetError("the clock is behind the ledger")
        return doc, version

    def _first(self, cfg: _Config, now: datetime) -> dict:
        o = cfg.opening
        try:
            until = date.fromisoformat(str(o["until"]))
            spent = o["spent_usd"]
        except (KeyError, TypeError, ValueError) as e:
            raise BudgetError("no ledger, and no valid opening in the config") from e
        if _utc(now).date() > until:
            raise BudgetError(f"no ledger, and the opening ended on {until} (treated as lost)")
        doc = {"v": 1, "ledger": cfg.ledger, "id": uuid.uuid4().hex, "opened": _utc(now).isoformat(), "warned": {},
               "calls": []}
        doc["calls"].append(self._other("opening", _up(_num(spent, "opening spent_usd", zero_ok=True)), now))
        return doc

    @staticmethod
    def _other(key: str, usd: int, now: datetime) -> dict:
        at = _utc(now).isoformat()
        return {"key": key, "nonce": "", "piece": "", "kind": "", "pool": "other", "redo": False, "estimate": usd,
                "hold": usd, "usd": usd, "basis": "other", "at": at, "ends": at}

    @staticmethod
    def _seal(doc: dict, now: datetime) -> bytes:
        keep = month(month(now)[0] - timedelta(days=1))[0]           # this month and last month are kept
        doc["calls"] = [c for c in doc["calls"] if datetime.fromisoformat(c["at"]) >= keep]
        doc["updated"] = max(_utc(now).isoformat(), doc.get("updated", ""))
        doc["sum"] = _checksum(doc)
        return json.dumps(doc, sort_keys=True).encode("utf-8")

    def _change(self, now: datetime, change):
        """Reads the ledger, runs change(cfg, doc) -> (result, changed), and saves only if nobody else wrote first."""
        cfg = _Config(self.raw)
        for _ in range(TRIES):
            try:
                doc, version = self._load(cfg, now)
                result, changed = change(cfg, doc)
                if changed:
                    self.ledger.write(self._seal(doc, now), version)
                return result
            except Conflict:
                continue
        raise BudgetError("other runs keep changing the ledger")

    def reserve(self, call: Call, now: datetime) -> Decision:
        """Asks for one call. If allowed, its hold is already saved in the bucket. Never raises: problems are denials."""
        if call.provider == "local":
            return Decision(True, "go", "local GPU: free", call.key)
        nonce = uuid.uuid4().hex                           # tells our own saved write from another run's
        try:
            return self._change(now, lambda cfg, doc: self._decide(cfg, doc, call, now, nonce))
        except BudgetError as e:
            why = str(e)
        except Exception as e:                             # noqa: BLE001 - only the type: messages can hold addresses
            why = type(e).__name__
        return Decision(False, "wait", f"no paid narration, the voice budget cannot be trusted: {why}", call.key,
                        alert=True)

    @staticmethod
    def _decide(cfg: _Config, doc: dict, call: Call, now: datetime, nonce: str) -> tuple[Decision, bool]:
        estimate, hold, longest = cfg.price(call)
        used_all = sum(c["usd"] for c in _in_month(doc, now))
        mine = [c for c in doc["calls"] if c["piece"] == call.piece]
        redos = [c for c in mine if c["redo"]]
        redo = call.redo or bool(mine)
        pool = "sample" if call.sample else "redo" if redo else "first"
        total, today, used = _pool_money(cfg, doc, pool, call.kind, now)
        cap_calls, cap_usd = cfg.plan[call.kind]["redo_cap_calls"], _down(cfg.plan[call.kind]["redo_cap_usd"])

        def answer(action: str, reason: str, spent: int = 0, redo_used: int = 0) -> Decision:
            return Decision(action == "go", action, reason, call.key, pool, estimate / MICRO, hold / MICRO,
                            max(0, cfg.cap - used_all - spent) / MICRO, max(0, today - used - spent) / MICRO,
                            max(0, cap_calls - len(redos) - redo_used))

        for c in doc["calls"]:
            if c["key"] == call.key:
                if c["nonce"] == nonce:                    # our write was saved but its reply was lost
                    return answer("go", "reserved"), False
                return answer("wait", "this call key was used before; a key pays for one call only"), False
        if redo and len(redos) >= cap_calls:
            return answer("stop", f"redo cap: {len(redos)} of {cap_calls} paid redo calls used; stop this piece"), False
        if redo and sum(c["usd"] for c in redos) + estimate > cap_usd:
            return answer("stop", f"redo cap: US${cap_usd / MICRO:.2f} for this piece; stop this piece"), False
        utc = _utc(now)
        if any(c["basis"] in OPEN and utc < datetime.fromisoformat(c["ends"]) for c in mine):
            return answer("wait", "an earlier call for this piece may still be running"), False
        if utc + longest >= month(now)[1]:
            return answer("wait", "too close to the end of Modal's month; it would bill into the next one"), False
        if used_all + hold > cfg.cap:
            return answer("wait", "monthly cap reached"), False
        if used + hold > total:
            return answer("wait", f"this month's {pool} money for {call.kind} is used up"), False
        if used + estimate > today:
            return answer("wait", f"today's {pool} money for {call.kind} is used up; more opens tomorrow"), False
        doc["calls"].append({"key": call.key, "nonce": nonce, "piece": call.piece, "kind": call.kind, "pool": pool,
                             "redo": redo, "estimate": estimate, "hold": hold, "usd": hold, "basis": "reserved",
                             "at": utc.isoformat(), "ends": (utc + longest).isoformat()})
        return answer("go", "reserved", hold, int(redo)), True

    def settle(self, key: str, now: datetime, seconds: float | None = None, basis: str = "wall") -> float:
        """Records what a finished call cost and returns the US$ now counted for it. `seconds` is the billed time
        summed over its containers, start and idle included. No usable time keeps the whole hold ("unknown").
        Raises on ledger trouble: the hold stays, so the caller alerts and carries on."""
        known = (basis in ("worker", "wall") and isinstance(seconds, (int, float)) and not isinstance(seconds, bool)
                 and math.isfinite(seconds) and seconds > 0)

        def change(cfg: _Config, doc: dict):
            c = next((c for c in doc["calls"] if c["key"] == key and c["pool"] != "other"), None)
            if c is None:
                raise BudgetError("settling a call that was never reserved")
            if c["basis"] not in OPEN or (not known and c["basis"] == "unknown"):
                return c["usd"] / MICRO, False             # settled already: the first answer stays
            if known:
                c["usd"] = _up(seconds * cfg.rate)         # above the hold too: the books tell the truth
            c["basis"] = basis if known else "unknown"
            return c["usd"] / MICRO, True

        return self._change(now, change)

    def record_other(self, key: str, usd: float, now: datetime) -> None:
        """Counts Modal spend made outside the guard (a test render, or the gap to Modal's usage page), once per key."""
        amount = _up(_num(usd, "usd"))

        def change(cfg: _Config, doc: dict):
            if any(c["key"] == key for c in doc["calls"]):
                return None, False
            doc["calls"].append(self._other(key, amount, now))
            return None, True

        self._change(now, change)

    def take_warnings(self, now: datetime) -> list[str]:
        """The 70 and 90 percent warnings not sent yet this month. They are marked as sent before they are returned."""
        def change(cfg: _Config, doc: dict):
            used, tag = sum(c["usd"] for c in _in_month(doc, now)), f"{month(now)[0]:%Y-%m}"
            sent = doc["warned"].get(tag, [])
            new = [p for p in WARN_AT if used * 100 >= cfg.cap * p and p not in sent]
            if new:
                doc["warned"] = {tag: sent + new}
            return [f"Voice budget {tag}: {p}% of the US${cfg.cap / MICRO:.2f} cap is used (US${used / MICRO:.2f})."
                    for p in new], bool(new)
        return self._change(now, change)

    def status(self, now: datetime) -> str:
        """One line for the run report and Telegram. It also opens the first ledger. Never raises."""
        def change(cfg: _Config, doc: dict):
            calls, (start, end) = _in_month(doc, now), month(now)
            by = {b: sum(c["usd"] for c in calls if c["basis"] in b) / MICRO
                  for b in (("worker",), ("wall",), OPEN, ("other",))}
            used = sum(c["usd"] for c in calls)
            left = []
            for pool in ("first", "redo"):
                for kind in cfg.plan:
                    _, today, spent = _pool_money(cfg, doc, pool, kind, now)
                    left.append(f"{kind} {pool} {max(0, today - spent) / MICRO:.2f}")
            return (f"Voice budget {start:%Y-%m} (UTC): US${used / MICRO:.2f} of {cfg.cap / MICRO:.2f} used "
                    f"({used * 100 // cfg.cap}%): worker time {by[('worker',)]:.2f}, clock upper bound "
                    f"{by[('wall',)]:.2f}, unknown or running (full hold) {by[OPEN]:.2f}, entered by hand "
                    f"{by[('other',)]:.2f}. Left today: {', '.join(left)}. New month: {end:%Y-%m-%d} 00:00 UTC."), False
        try:
            return self._change(now, change)
        except BudgetError as e:
            why = str(e)
        except Exception as e:                             # noqa: BLE001 - only the type, as in reserve()
            why = type(e).__name__
        return f"Voice budget: NO PAID NARRATION, the books cannot be trusted ({why})."
