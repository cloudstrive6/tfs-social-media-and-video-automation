"""The reviewed b-roll library: full-screen photos the planner can always use (2026-11-30).

The owner, 2026-11-30: "Also use full vertical/full screen b-rolls as well often too." The last eight Shorts had no
full-screen photo at all: one-off Commons searches for an office returned street corners and the photo check rightly
threw them out. The library is a fixed set of photos of recurring TFS subjects, each looked at by a person and shown
only with its own honest label ("A FLOODED STREET IN MANILA (FILE)"), never with the narration's word.

Where it lives: library.json plus the graded photos, in a local folder named by TFS_BROLL_LIBRARY (tests, the PC) or
in the state bucket under broll-library/ (the cloud). Built by tools/broll_library.py from config/broll_library.yaml.
A missing library is an empty one: the planner then works exactly as before.
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)
PREFIX = "broll-library/"


@dataclass
class Entry:
    id: str
    label: str                      # shown with the photo, always ("EDSA, METRO MANILA (FILE)")
    tags: list[str]                 # subject phrases the photo honestly shows ("edsa", "traffic", "bus")
    file: str
    focus: str = "50% 50%"
    title: str = ""
    licence: str = ""
    licence_url: str = ""
    author: str = ""
    credit: str = ""
    page: str = ""
    government_origin: bool = False
    specific: bool = False          # a named public work or office: never in a piece about wrongdoing
    generic: bool = False           # an establishing shot used when nothing else matches (skyline, Manila Bay, money)
    extra: dict = field(default_factory=dict)


# words that make a piece about wrongdoing: a `specific` photo (a named bridge, a city hall, the Palace) is never shown
# in it, so a photo can never imply that the project or office it shows is the one in question
SENSITIVE = re.compile(r"ghost|anomal|corrupt|kurakot|overpric|kickback|plunder|graft|fraud|audit|disallow|scam|"
                       r"nakaw|ninakaw|bribe|suhol|sabwatan|irregular|charged|kaso|impeach|investigat|imbestiga", re.I)


def _norm(t: str) -> str:
    import unicodedata
    t = "".join(ch for ch in unicodedata.normalize("NFKD", t.lower()) if not unicodedata.combining(ch))
    return " " + re.sub(r"[^a-z0-9]+", " ", t).strip() + " "


class Library:
    def __init__(self, entries: list[Entry], local: Path | None = None, fetch=None):
        self.entries = entries
        self.local = local
        self._fetch = fetch                  # (key, dest) -> None, for the bucket copy

    @classmethod
    def from_manifest(cls, rows: list[dict], local: Path | None = None, fetch=None) -> "Library":
        keys = {f for f in Entry.__dataclass_fields__ if f != "extra"}
        return cls([Entry(**{k: v for k, v in r.items() if k in keys}) for r in rows], local, fetch)

    @classmethod
    def load(cls) -> "Library":
        """TFS_BROLL_LIBRARY (a folder with library.json) first, then the state bucket; empty on any failure."""
        local = os.environ.get("TFS_BROLL_LIBRARY", "").strip()
        try:
            if local:
                p = Path(local)
                return cls.from_manifest(json.loads((p / "library.json").read_text(encoding="utf-8")), local=p)
            from .. import state
            s3, bucket = state._s3(), state._bucket()
            rows = json.loads(s3.get_object(Bucket=bucket, Key=PREFIX + "library.json")["Body"].read())
            return cls.from_manifest(rows, fetch=lambda key, dest: s3.download_file(bucket, PREFIX + key, str(dest)))
        except Exception as e:  # noqa: BLE001 - no library means the planner works as before
            log.info("no b-roll library (%s)", e)
            return cls([])

    def match(self, text: str, used: set[str] | None = None, generic: bool = False,
              context: str = "") -> Entry | None:
        """The entry whose subject phrases best match `text` (each matched phrase scores its word count), skipping
        `used` ids. With nothing matching: the first unused generic establishing shot when `generic`, else None. A
        library photo is never shown for a subject it does not show; its own label always names what it shows.
        `context` (the whole piece) only counts for the wrongdoing check, never for a match."""
        t, used = _norm(text), used or set()
        sensitive = bool(SENSITIVE.search(f"{text} {context}"))
        best, score = None, 0
        for e in self.entries:
            if e.id in used or (sensitive and e.specific):
                continue
            sc = sum(len(tag.split()) for tag in e.tags if _norm(tag) in t)
            if sc > score:
                best, score = e, sc
        if best is None and generic:
            best = next((e for e in self.entries if e.generic and e.id not in used), None)
        return best

    def path(self, e: Entry, dest_dir: Path) -> Path:
        if self.local:
            return self.local / e.file
        dest = dest_dir / e.file
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            self._fetch(e.file, dest)
        return dest
