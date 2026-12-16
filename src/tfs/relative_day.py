"""Relative day and time words are refused wherever a viewer reads or hears them (owner, 2026-12-17: a Short said
"Bukas, yung presiding officer ang magsasabi"). A video is made hours before its slot and stays up afterwards, so
"bukas", "today" or "last week" is false by the time it is watched. The piece writes the date instead ("sa December
17, 2026", "on December 17, 2026"). Code only, no model call.

Each problem is a short string naming the words and the fix, so it can go back to a writer as feedback.
Not refused: bare "ngayon" (now, nowadays), "this year", "the last week of May", "tatlong beses sa isang linggo",
the names in `_NAMES`, and source citations (a line with a link, and the lines under a "Sources" heading).
The checks cannot tell a source's quoted words from the piece's own in narration or captions, so a quote there is
refused too. Only the mixed look has that notion (media/mixed/plan.py leaves its quote fields alone).

Only items begun under this check are judged (`begin`, `judged`): an item that already had a cached draft when this
code first saw it carries no marker and passes through untouched, at every step, so no item is half old and half new.
"""
from __future__ import annotations

import re
from pathlib import Path

MARKER = "day_check.json"
_SRC = re.compile(r"\[S\d+[a-z]?\]")
_LINK = re.compile(r"https?://|\bwww\.", re.I)
# the SEO brief's description block: a "Sources" line, then one source per line until a blank line
_SOURCES = re.compile(r"\W*(?:mga\s+)?(?:sources?|source\s+list|references?|sanggunian|pinagkunan)\W*", re.I)
# names that hold one of the words; anything else with the word in it is refused
_NAMES = re.compile(r"(?<![^\W_])(?:usa\s+today|manila\s+today|(?:the\s+)?today\s+show|abante\s+tonight|"
                    r"bukas[\s-]palad|bukas-loob|today\.com)(?![^\W_])", re.I)
_COUNT = r"(?:\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|a\s+few|few|several)"
_GAP = r"[\s-]+"                                         # "ngayong araw", "ngayong-araw", "this-week"
OPEN_SENSE = (' (code cannot tell "tomorrow" from "open": if it means open, write "open" or "nakabukas")')
PER_WEEK = ' (if it means "every week", write "kada linggo")'
# (pattern, extra note). Longest phrases first, so one place gives one problem.
_WORDS = [
    (rf"sa{_GAP}susunod{_GAP}na{_GAP}linggo", ""), (rf"noong{_GAP}isang{_GAP}linggo", ""),
    (rf"sa{_GAP}isang{_GAP}linggo", PER_WEEK),
    (rf"ngayong{_GAP}(?:araw|gabi|umaga|hapon|linggo|buwan)", ""), (rf"sa{_GAP}makalawa", ""),
    (r"kahapong?", ""), (r"(?:kani-)?kanina(?:ng)?", ""), (r"mamaya(?:-maya)?(?:ng)?", ""), (r"kagabi(?:ng)?", ""),
    (r"bukas(?:-makalawa)?", OPEN_SENSE),
    (rf"this{_GAP}morning", ""), (rf"(?:this|next|last){_GAP}(?:week|month)", ""),
    (rf"(?:{_COUNT}{_GAP})?(?:days?|hours?){_GAP}ago", ""),
    (r"today", ""), (r"tonight", ""), (r"tomorrow", ""), (r"yesterday", ""),
]
_NOTE = [note for _, note in _WORDS]
_WEEK = next(i for i, (p, _) in enumerate(_WORDS, 1) if "week|month" in p)
# whole words; a hyphen or an underscore is not part of the word ("kani-kanina", "_bukas_"), a letter is ("nakabukas")
_RX = re.compile(r"(?<![^\W_])(?:" + "|".join(f"({p})" for p, _ in _WORDS) + r")(?![^\W_])", re.I)
_THE = re.compile(r"(?<![^\W_])the\s+$", re.I)            # "the last week of May", "the next week": a span, not a day
_OF = re.compile(r"\s+of(?![^\W_])", re.I)
_TIMES = re.compile(r"(?<![^\W_])(?:beses|ulit|kada|bawat)\s+$", re.I)   # "tatlong beses sa isang linggo"
FIX = ('a relative day word is false once the video is watched later; write the date ("sa December 17, 2026", '
       '"on December 17, 2026")')


def _checked(text: str) -> str:
    """The text without source citations: lines with a link, and the lines under a Sources heading."""
    out, listing = [], False
    for line in _SRC.sub("", text or "").splitlines():
        if not line.strip():
            listing = False
        elif _SOURCES.fullmatch(line):
            listing = True
        elif not listing and not _LINK.search(line):
            out.append(_NAMES.sub(" ", line))
    return "\n".join(out)


def problems(text: str) -> list[str]:
    """Relative day and time words in one piece of text (source tags and source citations ignored)."""
    t, out = _checked(text), []
    for m in _RX.finditer(t):
        note = _NOTE[m.lastindex - 1]
        if m.lastindex == _WEEK and (_THE.search(t[:m.start()]) or _OF.match(t, m.end())):
            continue
        if note == PER_WEEK and _TIMES.search(t[:m.start()]):
            continue
        out.append(f'"{" ".join(m.group(0).split())}": {FIX}{note}')
    return out


def script_problems(script, hook_text: str = "") -> list[str]:
    """Problems for a whole script, each prefixed with its scene id, then the on-screen hook's."""
    out = [f"scene {s.id}: {p}" for s in script.scenes for p in problems(s.text)]
    return out + [f"on_screen_hook_text: {p}" for p in problems(hook_text)]


def packaging_problems(thumbnail_text: str, title: str, seo) -> list[str]:
    """Problems in what is posted with the video: thumbnail text, the title, the description and each platform's
    caption. Alternate titles are not posted, and tags are search terms, so both are left alone."""
    fields = [("thumbnail_text", thumbnail_text), ("title", title)]
    fields += [(name, getattr(seo, name)) for name in ("youtube_description", "shorts_title", "instagram_caption",
                                                        "facebook_caption", "tiktok_caption")]
    return [f"{name}: {p}" for name, text in fields for p in problems(text)]


def feedback(found: list[str]) -> str:
    """The fix note a writer gets."""
    return ("RELATIVE DAY WORDS (refused by a code check; write the date instead):\n"
            + "\n".join(f"- {p}" for p in found))


def begin(d: Path) -> None:
    """Mark an item as begun under this check, before its first draft is written. An item that already has a draft
    is never marked: it was made before the check and is not judged by it."""
    if not (d / MARKER).exists() and not any((d / f).exists() for f in ("script_r0.json", "hook_r0.json",
                                                                       "factcheck.json", "narration.json")):
        (d / MARKER).write_text('{"relative_day": 1}', encoding="utf-8")


def judged(d: Path) -> bool:
    return (Path(d) / MARKER).exists()
