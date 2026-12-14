"""Claude usage-limit cooldown: after a confirmed subscription limit, no Claude call until the window reopens.

The marker is one small file at the top of the data dir, so the R2 state pull and push carry it to the next run.
Only a confirmed usage limit (llm._LIMIT) starts it; an ordinary rate limit, a timeout or a bad result never does.
A call made during the cooldown fails at once with UsageLimitError, which the pipeline already treats as
"retry later" (and the private relay already treats as "use the backup").
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone

from .config import data_dir, now

log = logging.getLogger(__name__)
FILE = "claude_cooldown.json"
DEFAULT = timedelta(hours=5)        # the subscription's session window
MAX = timedelta(days=7)             # never trust a reset time further out than the weekly window
_EPOCH = re.compile(r"usage limit reached\|(\d{10})", re.I)


def _reset_from(message: str) -> datetime | None:
    """The reset time when the CLI message carries one as an epoch (`...limit reached|1765800000`)."""
    m = _EPOCH.search(message or "")
    return datetime.fromtimestamp(int(m.group(1)), timezone.utc).astimezone(now().tzinfo) if m else None


def start(message: str = "") -> datetime:
    """Record a confirmed limit. Returns when Claude may be tried again."""
    t = now()
    until = _reset_from(message)
    if until is None or not t < until <= t + MAX:
        until = t + DEFAULT
    path = data_dir() / FILE
    old = until_active()
    if old and old > until:                       # never shorten a cooldown that is already running
        return old
    path.write_text(json.dumps({"until": until.isoformat(timespec="seconds"), "set_at": t.isoformat(timespec="seconds")}),
                    encoding="utf-8")
    log.warning("claude: usage limit confirmed; no Claude calls until %s", until.isoformat(timespec="minutes"))
    return until


def until_active() -> datetime | None:
    """The reset time while the cooldown runs, else None. An unreadable marker counts as no cooldown."""
    path = data_dir() / FILE
    try:
        until = datetime.fromisoformat(json.loads(path.read_text(encoding="utf-8"))["until"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if until.tzinfo is None:
        until = until.replace(tzinfo=now().tzinfo)
    return until if now() < until else None


def active() -> bool:
    return until_active() is not None
