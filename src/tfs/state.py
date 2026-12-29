"""State between GitHub Actions runs, kept in a PRIVATE Cloudflare R2 bucket (S3 API).

Each run starts on a blank machine: `pull()` restores the SQLite DB, analyst notes, schedule override and the
media of items that are still being produced or waiting to be posted; `push()` uploads whatever changed.
Only one run touches the state at a time (GitHub `concurrency` group), so no locking is needed here.

Bucket layout:  state/<path under TFS_DATA_DIR>   backups/tfs-YYYYMMDD.sqlite3   requests/<id>.json
(owner requests such as `post-now`, dropped without the concurrency lock and picked up by the next run)
"""
from __future__ import annotations

import logging
import sqlite3
import threading
from datetime import timedelta
from pathlib import Path

from . import db
from .config import data_dir, env, now, require_env

log = logging.getLogger(__name__)
PREFIX = "state/"
DB = "tfs.sqlite3"
SKIP_DIRS = {"work", "style_preview"}           # render scratch; never needed by a later run
SKIP_TOP = {"music"}                             # data/music: the music library cache (its own R2 prefix)
REQUESTS = "requests/"
KEEP_MEDIA_DAYS = 10                             # after that only an item's text files stay in R2
_lock = threading.Lock()
_db_lock = threading.Lock()                      # one DB upload at a time: an older copy must never land after a newer
_pulled = False                                  # this process works on the bucket's state, so it may write it back
_seen: dict[str, tuple[int, float]] = {}         # rel path -> (size, mtime) as of the last pull/push


def enabled() -> bool:
    return bool(env("S3_BACKUP_BUCKET"))


def _s3():
    from .publish.storage import _s3 as client
    return client()


def _bucket() -> str:
    return require_env("S3_BACKUP_BUCKET")


def _rel(path: Path) -> str:
    return path.relative_to(data_dir()).as_posix()


def _stamp(path: Path) -> None:
    st = path.stat()
    _seen[_rel(path)] = (st.st_size, st.st_mtime)


def _download(key: str) -> None:
    dest = data_dir() / key[len(PREFIX):]
    dest.parent.mkdir(parents=True, exist_ok=True)
    _s3().download_file(_bucket(), key, str(dest))
    _stamp(dest)


def _keys(prefix: str) -> list[str]:
    keys, pages = [], _s3().get_paginator("list_objects_v2")
    for page in pages.paginate(Bucket=_bucket(), Prefix=prefix):
        keys += [o["Key"] for o in page.get("Contents", [])]
    return keys


def _active_items() -> set[str]:
    """Items a run may still need the files of: in production, or with posts not yet confirmed."""
    ids = {i["id"] for i in db.items_with_status("planned", "approved", "awaiting_approval")}
    for status in ("queued", "sending", "submitted"):
        ids |= {p["item_id"] for p in db.posts_with_status(status)}
    return ids


def pull() -> None:
    global _pulled
    if not enabled():
        log.warning("state: S3_BACKUP_BUCKET not set — starting from an empty state")
        return
    keys = _keys(PREFIX)
    if f"{PREFIX}{DB}" in keys:
        _download(f"{PREFIX}{DB}")
    for key in keys:                                # notes, schedule override, tokens
        if ("/" not in key[len(PREFIX):] or key.startswith(f"{PREFIX}analyst_notes_v2/")
                or key.startswith(f"{PREFIX}creative_notes_v2/")):       # standing notes (style v2 only)
            if key != f"{PREFIX}{DB}":
                _download(key)
    active = _active_items()
    for key in keys:
        parts = key[len(PREFIX):].split("/")
        if parts[0] == "items" and len(parts) > 2 and parts[1] in active:
            _download(key)
    _pulled = True
    log.info("state: pulled %d files (%d active items)", len(_seen), len(active))


def pull_cooldown() -> None:
    """Only the Claude usage-limit marker (a sample starts on a blank data dir and must still see an open cooldown)."""
    if not enabled():
        return
    from .cooldown import FILE
    try:
        _download(PREFIX + FILE)
    except Exception:
        log.info("state: no cooldown marker in the bucket")


def push_cooldown() -> None:
    """Upload the marker alone, so a limit hit by a sample reaches the next scheduled run."""
    from .cooldown import FILE
    path = data_dir() / FILE
    if enabled() and path.is_file():
        _s3().upload_file(str(path), _bucket(), PREFIX + FILE)


def pull_item(item_id: str) -> int:
    """Download one item's files (e.g. the slides of a published carousel, which pull() skips)."""
    keys = _keys(f"{PREFIX}items/{item_id}/")
    for key in keys:
        _download(key)
    return len(keys)


def _snapshot() -> Path:
    """Consistent copy of the DB even while the publisher thread writes to it."""
    snap = data_dir() / ".snapshot.sqlite3"
    src, dst = sqlite3.connect(data_dir() / DB), sqlite3.connect(snap)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    return snap


def _changed(folder: Path) -> list[Path]:
    """The files under `folder` that belong in the bucket and are new or changed since they were last there."""
    out = []
    for path in folder.rglob("*"):
        rel = _rel(path)
        folders = rel.split("/")[:-1]
        if (not path.is_file() or path.name.startswith(".")
                or rel.startswith(DB)            # the DB has its own upload; its -journal beside a copy corrupts it
                or SKIP_DIRS & set(folders) or (folders and folders[0] in SKIP_TOP)
                or any(f.startswith("work_") or f.endswith(".prepolish") for f in folders)):
            continue
        st = path.stat()
        if _seen.get(rel) != (st.st_size, st.st_mtime):
            out.append(path)
    return out


def _send(path: Path) -> None:
    st, rel = path.stat(), _rel(path)
    _s3().upload_file(str(path), _bucket(), PREFIX + rel)
    _seen[rel] = (st.st_size, st.st_mtime)


def _upload_db() -> int:
    """The live DB, after the files of every piece it says is booked: a run that starts from the bucket must find what
    its posts need. Returns how many files went with it."""
    with _db_lock:                                # the copy is made inside the lock too
        snap, sent = _snapshot(), 0
        c = sqlite3.connect(snap)
        try:
            booked = [r[0] for r in c.execute(
                "SELECT DISTINCT item_id FROM posts WHERE status IN ('queued','sending','submitted')")]
        finally:
            c.close()
        for item_id in booked:
            for path in _changed(data_dir() / "items" / item_id):
                _send(path)
                sent += 1
        _s3().upload_file(str(snap), _bucket(), f"{PREFIX}{DB}")
        return sent


def save_db() -> None:
    """Save the DB at once: the note that a post is about to be sent must be in the bucket before the post is. It does
    not wait for a push() that is busy with the files of pieces still being made. Raises when the upload fails. A
    process that never pulled (`tfs publish` on a PC) writes nothing, or its own DB would replace the real one."""
    if enabled() and _pulled:
        _upload_db()


def push() -> int:
    """Upload the DB and every new/changed file. Safe to call from several threads."""
    if not enabled() or not (data_dir() / DB).exists():
        return 0
    with _lock:
        sent = _upload_db()
        for path in _changed(data_dir()):
            _send(path)
            sent += 1
    return sent


def add_request(request: dict) -> str:
    """Queue an owner request (e.g. post-now) for the next run. Needs no lock: it's its own object."""
    import json
    key = f"{REQUESTS}{now():%Y%m%d-%H%M%S}.json"
    _s3().put_object(Bucket=_bucket(), Key=key, Body=json.dumps(request).encode("utf-8"),
                     ContentType="application/json")
    return key


def take_requests() -> list[dict]:
    """Owner requests waiting, oldest first; each is removed as it's taken."""
    import json
    out = []
    for key in sorted(_keys(REQUESTS)):
        body = _s3().get_object(Bucket=_bucket(), Key=key)["Body"].read()
        _s3().delete_object(Bucket=_bucket(), Key=key)
        try:
            out.append(json.loads(body))
        except ValueError:
            log.warning("unreadable request %s dropped", key)
    return out


def daily_backup() -> None:
    """Dated DB copy once per day (the live copy is overwritten every run)."""
    if not enabled():
        return
    key = f"backups/tfs-{now().strftime('%Y%m%d')}.sqlite3"
    if _keys(key):
        return
    with _db_lock:
        _s3().upload_file(str(_snapshot()), _bucket(), key)
    log.info("state: daily backup %s", key)


def prune() -> None:
    """Keep R2 inside the free 10 GB: drop media of items whose posts all went out > KEEP_MEDIA_DAYS ago."""
    if not enabled():
        return
    cutoff = db.iso(now() - timedelta(days=KEEP_MEDIA_DAYS))
    keep = _active_items()
    doomed = []
    for key in _keys(f"{PREFIX}items/"):
        parts = key[len(PREFIX):].split("/")
        item = db.get_item(parts[1])
        if (item and parts[1] not in keep and item["anchor_at"] < cutoff
                and not key.endswith((".json", ".md"))):
            doomed.append({"Key": key})
    for i in range(0, len(doomed), 1000):
        _s3().delete_objects(Bucket=_bucket(), Delete={"Objects": doomed[i:i + 1000]})
    if doomed:
        log.info("state: pruned %d old media files", len(doomed))
