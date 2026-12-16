"""Relative day and time words are refused wherever a viewer reads or hears them (owner, 2026-12-17: a Short said
"Bukas, yung presiding officer ang magsasabi"). A video is made hours before its slot and stays up afterwards, so
"bukas", "today" or "last week" is false by the time it is watched. The piece writes the date instead ("sa December
17", "on December 17, 2026"). Code only, no model call.

Each problem is a short string naming the words and the fix, so it can go back to a writer as feedback.
Not refused: bare "ngayon" (now, nowadays) and "this year".
The checks cannot tell a source's quoted words from the piece's own in narration or captions, so a quote there is
refused too. Only the mixed look has that notion (media/mixed/plan.py leaves its quote fields alone).
"""
from __future__ import annotations

import re

_SRC = re.compile(r"\[S\d+[a-z]?\]")
_URL = re.compile(r"https?://\S+")
_COUNT = r"(?:\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|a\s+few|few|several)"
OPEN_SENSE = (' (code cannot tell "tomorrow" from "open": if it means open, write "open" or "nakabukas")')
PER_WEEK = ' (if it means "every week", write "kada linggo")'
COUNTED_FROM = ' (a time limit says what it counts from: "within 30 days of the notice")'
# (pattern, extra note). Longest phrases first, so one place gives one problem.
_WORDS = [
    (r"sa\s+susunod\s+na\s+linggo", ""), (r"noong\s+isang\s+linggo", ""), (r"sa\s+isang\s+linggo", PER_WEEK),
    (r"ngayong\s+(?:araw|gabi|umaga|hapon|linggo|buwan)", ""), (r"sa\s+makalawa", ""),
    (r"kahapon", ""), (r"kanina(?:ng)?", ""), (r"mamaya(?:ng)?", ""), (r"kagabi", ""), (r"bukas", OPEN_SENSE),
    (r"this\s+morning", ""), (r"(?:this|next|last)\s+(?:week|month)", ""),
    (r"(?:" + _COUNT + r"\s+)?(?:days?|hours?)\s+ago", ""), (r"in\s+" + _COUNT + r"\s+days?", COUNTED_FROM),
    (r"today", ""), (r"tonight", ""), (r"tomorrow", ""), (r"yesterday", ""),
]
_NOTE = [note for _, note in _WORDS]
# whole words: "nakabukas", "bukas-palad" and "kaarawan" are other words
_RX = re.compile(r"(?<![\w-])(?:" + "|".join(f"({p})" for p, _ in _WORDS) + r")(?![\w-])", re.I)
FIX = 'a relative day word is false once the video is watched later; write the date ("sa December 17", "on December 17, 2026")'


def problems(text: str) -> list[str]:
    """Relative day and time words in one piece of text (source tags and links ignored)."""
    t = _URL.sub(" ", _SRC.sub("", text or ""))
    return [f'"{" ".join(m.group(0).split())}": {FIX}{_NOTE[m.lastindex - 1]}' for m in _RX.finditer(t)]


def script_problems(script, hook_text: str = "") -> list[str]:
    """Problems for a whole script, each prefixed with its scene id, then the on-screen hook's."""
    out = [f"scene {s.id}: {p}" for s in script.scenes for p in problems(s.text)]
    return out + [f"on_screen_hook_text: {p}" for p in problems(hook_text)]


def packaging_problems(thumbnail_text: str, title: str, alternates: list[str], seo) -> list[str]:
    """Problems in everything posted with the video: thumbnail text, titles, the description and each platform's
    caption. Tags are search terms, not sentences, and are left alone."""
    fields = [("thumbnail_text", thumbnail_text), ("title", title)]
    fields += [(f"alternate title {i}", a) for i, a in enumerate(alternates, 1)]
    fields += [(name, getattr(seo, name)) for name in ("youtube_description", "shorts_title", "instagram_caption",
                                                        "facebook_caption", "tiktok_caption")]
    return [f"{name}: {p}" for name, text in fields for p in problems(text)]


def feedback(found: list[str]) -> str:
    """The fix note a writer gets."""
    return ("RELATIVE DAY WORDS (refused by a code check; write the date instead):\n"
            + "\n".join(f"- {p}" for p in found))
