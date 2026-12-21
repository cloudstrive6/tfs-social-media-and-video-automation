"""Cloud timer for one-off publish requests (owner, 2026-12-21: a scheduled post must not depend on a home PC).

A request that should go out later is committed to publish-requests/scheduled/<id>.json:
    {"key": "publish/<id>", "at": "2026-12-21T16:00:00+00:00", "approved_by": ..., "approved_at": ..., "approval": ...}
The video and post.json are already in the private bucket under that key, as for publish-file.

.github/workflows/publish-due.yml runs this every 5 minutes. When a request is due it is moved to
publish-requests/scheduled/done/ and the key is printed; the workflow pushes that move FIRST and only then runs
`tfs publish-file --key <key>`. So each request is tried once: a failed publish is rerun by hand, never in a loop.

Due means: now >= at - LEAD and now <= at + STALE. LEAD is 0: YouTube and Facebook post the moment publish-file runs,
so a post goes out up to about 10 minutes after "at" (more if GitHub's timer runs late), never before. A request more
than STALE past its time is never posted by the timer: it is reported and left for the owner. A key already in done/
is never sent again.
Standard library only, so the workflow needs no install for this step.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

LEAD = timedelta(0)        # YouTube and Facebook post the moment publish-file runs, so never start early
STALE = timedelta(hours=6)
SCHEDULED = Path("publish-requests/scheduled")
DONE = SCHEDULED / "done"
KEY = re.compile(r"publish/[A-Za-z0-9._-]+")   # one shell word: the key goes into an unquoted command line


def load(path: Path) -> tuple[str, datetime]:
    """(key, at) of one request; raises ValueError on a malformed file."""
    d = json.loads(path.read_text(encoding="utf-8"))
    key, at = d.get("key"), d.get("at")
    if not isinstance(key, str) or not KEY.fullmatch(key):
        raise ValueError(f"{path.name}: key must look like publish/<id>")
    if not d.get("approved_by"):
        raise ValueError(f"{path.name}: approved_by is missing")
    if not isinstance(at, str):
        raise ValueError(f"{path.name}: at is missing")
    when = datetime.fromisoformat(at)
    if when.tzinfo is None:
        raise ValueError(f"{path.name}: at needs a UTC offset")
    return key, when


def pick(root: Path, now: datetime) -> tuple[Path | None, list[str]]:
    """The earliest due request (or None) and notes on files that were skipped."""
    notes, due = [], []
    folder = root / SCHEDULED
    sent = set()                                     # keys already sent by the timer or by a direct request
    for old in sorted((root / "publish-requests").glob("*.json")):
        try:
            sent.add(json.loads(old.read_text(encoding="utf-8")).get("key"))
        except (ValueError, OSError):
            pass
    for old in sorted((root / DONE).glob("*.json")) if (root / DONE).is_dir() else []:
        try:
            sent.add(load(old)[0])
        except (ValueError, json.JSONDecodeError):
            pass
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            key, at = load(path)
        except (ValueError, json.JSONDecodeError) as e:
            notes.append(f"SKIP {e}")
            continue
        if key in sent:
            notes.append(f"SKIP {path.name}: {key} was already sent once (in done/); never twice")
        elif now > at + STALE:
            notes.append(f"STALE {path.name}: due {at.isoformat()}, more than {STALE} ago; not posted, check by hand")
        elif now >= at - LEAD:
            due.append((at, path))
        else:
            notes.append(f"WAIT {path.name}: due {at.isoformat()}")
    due.sort()
    return (due[0][1] if due else None), notes


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(".")
    now = datetime.now(timezone.utc)
    path, notes = pick(root, now)
    for n in notes:
        print(n, file=sys.stderr)
    if path is None:
        print("nothing due", file=sys.stderr)
        return 0
    key, _ = load(path)
    (root / DONE).mkdir(parents=True, exist_ok=True)
    path.rename(root / DONE / path.name)
    print(f"DUE {path.name} -> {key}", file=sys.stderr)
    print(key)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
