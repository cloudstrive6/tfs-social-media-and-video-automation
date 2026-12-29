"""Researcher -> Head Writer -> Hook Master -> Fact-Check & Legal."""
from __future__ import annotations

import json
import logging
import re
from datetime import date

from .. import llm
from ..amounts import amount_changes, range_problems
from ..config import channel, load_prompt
from ..models import FactCheck, HookReview, RuleCheck, Script
from ..taglish_lint import TL_BARE, TL_NUM, TL_ORD, script_problems

log = logging.getLogger(__name__)


def _brief(item: dict) -> str:
    d = item["data"]
    return json.dumps({k: d.get(k) for k in ("working_title", "pillar", "primary_keyword", "brief", "topic",
                                           "owner_request") if d.get(k)},
                      ensure_ascii=False, default=str)


WORDS_PER_SECOND = 1.8          # Taglish narration pace, numbers read in English


def max_words(kind: str) -> int:
    """Spoken-word ceiling for a format."""
    v = channel()["video"]
    if kind == "vertical":
        return int(v["vertical"]["target_seconds"][1] * WORDS_PER_SECOND)
    if kind == "long_form":
        return int(v["long_form"]["target_minutes"][1] * 60 * WORDS_PER_SECOND)
    return 10 ** 6


def min_words(kind: str) -> int:
    """Spoken-word floor (long-form must reach its minimum length)."""
    if kind == "long_form":
        return int(channel()["video"]["long_form"]["target_minutes"][0] * 60 * WORDS_PER_SECOND)
    return 0


def spoken_words(script: Script) -> int:
    from ..media.tts import clean
    return sum(len(clean(s.text, keep_audio_tags=False).split()) for s in script.scenes)


def _look_notes(item: dict) -> str:
    """The notes of the look, as the last word before the answer: inside the brief they were read and passed over."""
    notes = item["data"].get("look_notes")
    return ("\n\n# Notes for this Short (follow every one: they win over the framework's own wording and over the dossier's advice to the writer)\n"
            + notes if notes else "")


def _length(kind: str) -> str:
    v = channel()["video"]
    if kind == "long_form":
        lo, hi = v["long_form"]["target_minutes"]
        return (f"long-form narration of {lo}-{hi} minutes: between {min_words(kind)} and {max_words(kind)} spoken "
                f"words in total (the narrator reads ~{WORDS_PER_SECOND} words per second); both limits are hard")
    if kind == "vertical":
        lo, hi = v["vertical"]["target_seconds"]
        return (f"vertical video narration of {lo}-{hi} seconds: HARD LIMIT {max_words(kind)} spoken words in total "
                f"(the narrator reads Taglish at ~{WORDS_PER_SECOND} words per second; aim for {int(lo * WORDS_PER_SECOND)}-"
                f"{max_words(kind)})")
    return "carousel (no narration)"


def research(item: dict, newer: str = "") -> str:
    depth = 25 if item["kind"] == "long_form" else 12
    return llm.research(
        "researcher",
        f"Build the dossier for this piece:\n{_brief(item)}\n\n"
        "Search broadly (English and Filipino sources), then write the dossier in the required format. "
        "Prefer Official Gazette, LawPhil, DOLE and other .gov.ph primary text. "
        "In The rule, quote the full operative sentences for eligibility, formula and payment deadline "
        "from the statute or IRR, with source URLs. "
        "For a vertical Short, Another design is optional; do not invent foreign law without a primary source."
        + (f"\n\n# An earlier dossier rested on a rule that has been replaced\nBuild this one on the rule in force today. What a second reader "
           f"found (check it yourself, it is a lead and not a source):\n{newer}" if newer else ""),
        max_searches=depth,
    )


def still_current(item: dict, dossier: str) -> tuple[bool, str]:
    """Whether the rules a dossier rests on are still the rules today, looked up by a reader who did not write it, and what it found.
    An answer without a verdict, or without one page it read, counts as not checked."""
    said = llm.research("currency_checker", f"Today is {date.today():%d %B %Y}.\nThe piece:\n{_brief(item)}\n\n# Dossier\n{dossier}", max_searches=12).strip()
    last = said.splitlines()[-1].strip(" *`.") if said else ""
    return last == "VERDICT: CURRENT" and "http" in said, said


def write_script(item: dict, dossier: str, issue_number: int, feedback: str = "") -> Script:
    return llm.structured(
        "scriptwriter",
        f"Write a {_length(item['kind'])} in `{channel()['channel']['language']}`.\n"
        f"Issue number: {issue_number}\nBrief:\n{_brief(item)}\n\n# Dossier\n{dossier}" + _look_notes(item)
        + (f"\n\n# Editor feedback on the previous draft — fix all of it\n{feedback}" if feedback else ""),
        Script,
    )


# Cut-paper opening on verticals needs letters ≥64–84 px; longer hooks fail layout (sample 13, 2026-12-10).
HOOK_MAX_CHARS = 28


def hook_fit_problems(text: str) -> list[str]:
    """Coded checks the on-screen hook must pass before mixed design."""
    flat = " ".join((text or "").split())
    out: list[str] = []
    if not flat:
        return ["on_screen_hook_text is empty"]
    if len(flat.split()) > 8:
        out.append(f"on_screen_hook_text has {len(flat.split())} words; keep it to 8 or fewer")
    if len(flat) > HOOK_MAX_CHARS:
        out.append(f"on_screen_hook_text is {len(flat)} characters; keep it to {HOOK_MAX_CHARS} or fewer so "
                   f"cut-paper letters fit the opening")
    return out


def hook_pass(item: dict, script: Script) -> HookReview:
    ask = f"Format: {_length(item['kind'])}\nBrief:\n{_brief(item)}\n\n# Script\n{script.model_dump_json()}" + _look_notes(item)
    review = llm.structured("hook_master", ask, HookReview)
    if item.get("kind") == "vertical" and (bad := hook_fit_problems(review.on_screen_hook_text)):
        review = llm.structured(
            "hook_master",
            f"{ask}\n\n# Fix the on-screen hook (keep the script's meaning)\n- " + "\n- ".join(bad),
            HookReview,
        )
        if still := hook_fit_problems(review.on_screen_hook_text):
            raise ValueError(f"on_screen_hook_text still too long for cut paper: {still[0]}")
    return review


def with_city_notes(item: dict) -> dict:
    """The item with the Night City Diorama look's own notes in its brief."""
    return {**item, "data": {**item["data"], "look_notes": load_prompt("city_script_notes")}}


PAPER_NUMBER = re.compile(r"\b(?:series of|s\.)\s*(?:19|20)\d\d\b|\b(?:Order|Circular|Memorandum|Memo|EO|DO|JMC|AO)\s+(?:No\.?|Number|Blg\.?)\s*\d+", re.I)


NUMBERED = re.compile(r"\b(Executive Order|(?:Joint )?(?:Memorandum )?Circular|Department Order|Administrative Order)\s+(?:No\.?|Number|Blg\.?)\s*[\d-]+(?:,?\s*(?:series of|s\.|ng)\s*(?:19|20)\d\d)?", re.I)


def unnumbered(script: Script) -> Script:
    """The kind of paper without its number, which nobody says aloud and the foot of the picture shows: a mend kept bringing it back (2026-12-29)."""
    made = script.model_copy(deep=True)
    for s in made.scenes:
        s.text = NUMBERED.sub(lambda m: m[1].lower() if re.search(r"\bbagong\s*$", s.text[:m.start()], re.I) else "bagong " + m[1].lower(), s.text)
    return made


SOMEBODY = re.compile(r"\b(?:anak|bata|bunso|panganay|nanay|tatay|ina|ama|magulang|lola|lolo|asawa|kapatid|pamilya|estudyante|mag-aaral|guro|teacher|manggagawa|empleyado|kasambahay|drayber|driver|"
                      r"rider|pasahero|tindera|tindero|vendor|magsasaka|mangingisda|pasyente|nurse|OFW|senior|kapitbahay|botante|aplikante|borrower|nangungupahan|child|parent|mother|father|worker|student)\w*",
                      re.I)


OFFICIAL = re.compile(r"\b(?:ALS|TVI|HEI|ADM|CDC|LCE|TCWS|JMC)s?\b")


def story_problems(script: Script, dossier: str = "") -> list[str]:
    """Night City scripts: what the notes ask for and a writer leaves out all the same (2026-12-27: an order's number and series read
    aloud over a still page was where viewers would leave, and nothing was ever asked of them)."""
    out = [f"scene {s.id} reads a paper's number aloud ({m.group()!r}): the foot of the picture shows it. Say only who made the rule and in what kind of paper, in at most six words"
           for s in script.scenes if (m := PAPER_NUMBER.search(s.text))]
    if not any(SOMEBODY.search(s.text) for s in script.scenes[:2]):
        out.append("the opening shows no person with something to lose: begin with somebody in the middle of it and what they must decide now (a parent about to wake a child in a storm), named in the first two scenes")
    elif not SOMEBODY.search(script.scenes[-1].text) and not re.search(r"\b(?:siya|sila|niya|nila|kan[iy]+ya|kanila)\b", script.scenes[-1].text, re.I):
        out.append("the last scene leaves out the person of the opening: end on them, relieved, with what they can now do")
    if m := re.search(r"\bmatulog\s+(?:na\s+)?muna\s+(?:siya|ang\s+\w+)", script.scenes[-1].text, re.I):      # the channel owner's correction, 2026-12-28
        out.append(f"the last line says {m.group()!r}, which tells the child to sleep: speak to the parent, \"Patulugin mo muna siya.\"")
    whole = " ".join(re.sub(r"\[S\d+\w?\]", "", s.text) for s in script.scenes)
    if len(papers := re.findall(r"\b(?:executive order|(?:joint |memorandum )*circular|memorandum order|administrative order|department order)\b", whole, re.I)) > 1:
        out.append(f"the viewer is told of {len(papers)} papers ({', '.join(papers)}): name one, once, where the first rule is told, and drop the others. The foot of the picture names every source")
    if re.search(r"\bwithout (?:the )?need (?:of|for)\b|\bno (?:further )?(?:declaration|announcement|application) (?:is )?(?:needed|required)", dossier, re.I) and not re.search(r"\bkailangan|\bkahit wala", whole, re.I):
        out.append("the biggest surprise of the dossier is not said aloud: that nobody has to announce, declare or ask for it. Say it in the 3rd scene in plain words (`Pero minsan, hindi na kailangan ng anunsyo.`)")
    if m := re.search(r"\bkung wala(?:\s+(?:pa|na|pa rin))?\s*(?:,|at\b|ay\b|may\b)[^.?!]*", whole, re.I):
        out.append(f"{m.group()[:60]!r}: a listener cannot tell what is missing. Name it (`Kung walang anunsyo ang LGU`), and never promise that there is class: a school or another warning may still decide")
    if m := OFFICIAL.search(whole):
        out.append(f"{m.group()!r} is an initial only officials use: leave that small group out, without `lang` or a word that shuts it out")
    if len(re.findall(r"\b(?:Signal|Alert Level)\s+(?:No\.?\s*)?\d", whole, re.I)) > 1 and not re.search(r"\b(?:lugar|bayan|siyudad|lungsod|probinsya|lalawigan|barangay|area)\b", whole, re.I):
        out.append("the levels hold only for the place under the warning, and the script never says so: add `sa lugar ninyo` where the first level is told")
    if (q := whole.rfind("?")) >= 0 and re.match(r"\W*(?:hindi|wala|depende)\b", whole[q + 1:], re.I) and not re.search(r"\b(?:kapag|kung|hanggang|saka|alas|bago)\b", whole[q + 1:], re.I):
        out.append("the question is answered with a no, and then the viewer is not told what to do: say who still decides, by what hour or on what sign (as the dossier gives it), and what to do if it does not come, before the last line")
    said = [x for s in script.scenes[1:] for x in re.split(r"(?<=[.?!])\s+", re.sub(r"\[S\d+\w?\]|\bNo\.", "", s.text).strip()) if x]
    if not any("?" in x for x in said[1:-1]):
        out.append("after the opening the viewer is never asked anything that is then answered: put one real case as a question once the rule has been told (a level that is up, a child in a "
                   "named grade, is there class?), in words the dossier answers, and give its true answer in the very next sentence. Take the words from a line that can be shorter")
    return out


def rule_problems(script: Script, dossier: str, hook_text: str = "", earlier: list[str] = ()) -> list[str]:
    """Lines a second reader finds untrue in some case the dossier itself describes, each with what must change."""
    said = llm.structured("rule_checker", f"# Dossier\n{dossier}\n\n# On-screen hook\n{hook_text}\n\n# Script\n"
                          + "\n".join(f"{s.id}. {s.text}" for s in script.scenes)
                          + ("\n\n# Earlier findings, now mended (this is a second reading)\n- " + "\n- ".join(earlier) if earlier else ""), RuleCheck)
    if not said.rules:
        return ["the rule checker listed no rule, so none was checked"]
    return [f"{r.line!r}: {r.fix or 'not true in every case'} (harm: {r.harm}; dossier: {r.dossier_cases})" for r in said.rules if not r.ok]


def fact_check(script: Script, dossier: str, kind: str = "", hook_text: str = "", rules: list[str] = ()) -> FactCheck:
    fmt = f"# Format\n{_length(kind)}\n\n" if kind in ("long_form", "vertical") else ""
    if rules:
        fmt += ("# Rules said incompletely (a second reader's findings, oldest first: settle each from the dossier and never go back "
                "to an earlier fault)\nChange only the lines named and keep the length. What holds the viewer stays, in its short plain words, unless it is itself named here: the opening, the surprise said early, what a wrong guess costs the person (as a risk, with 'baka'), the question and its one plain answer, what the person watches for and until when, the last line. Every sentence keeps its verb and names its subject: drop a lesser rule before you clip a line. When the answer to the question is untrue only because a second trigger may be up as well, put into the question that it is not up ('Signal No. 1, walang rainfall warning, Grade 3 ang anak mo?'): never answer no and yes in one breath. When an hour holds only in one case, keep the hour and say the case ('kung pang-umaga siya, hanggang 4:30 ng umaga'), never drop it for a vague 'sa umaga'. The best mend is the shortest true line: narrow it to one plain "
                "case, say 'halimbawa', or cut the claim. Never add a new rule, level or paper to mend another. A ladder of levels is told "
                "whole or as one example, never by its ends.\n- " + "\n- ".join(rules) + "\n\n")
    if kind == "carousel":
        fmt = ("# Format\nInstagram/Facebook carousel: each scene is one slide's headline and body, written in "
               "original English. Change wording only where a fact, a name or a legal rule requires it, and keep any "
               "rewrite in natural, complete English sentences (never Taglish, never clipped fragments). Keep "
               "*asterisk* highlights around the same phrase.\n\n")
    if hook_text:
        fmt += f"# On-screen hook text (check it too; return it corrected in on_screen_hook_text)\n{hook_text}\n\n"
        if kind == "vertical" and (bad := hook_fit_problems(hook_text)):
            fmt += "# On-screen hook must also pass\n- " + "\n- ".join(bad) + "\n\n"
    ranges = [f"- scene {s.id}: {p}" for s in script.scenes for p in range_problems(s.text)]
    if ranges and kind != "carousel":                # only this step has the dossier, so only it may settle a scale
        fmt += "# Money ranges to settle from the dossier (rule 3)\n" + "\n".join(ranges) + "\n\n"
    check = llm.structured(
        "fact_checker",
        f"{fmt}# Dossier (the only evidence you may rely on)\n{dossier}\n\n# Script\n{script.model_dump_json()}",
        FactCheck,
    )
    if kind == "vertical":
        final = check.on_screen_hook_text.strip() or hook_text
        if still := hook_fit_problems(final):
            raise ValueError(f"on_screen_hook_text still too long for cut paper: {still[0]}")
    return check


_TAG = re.compile(r"\[S\d+[a-z]?\]")
_DIGITS = re.compile(r"\d[\d,.]*\d|\d")
_TL_SMALL = ({w.split()[0]: n for n, w in TL_NUM.items()} | {w.split()[0]: n for n, w in TL_ORD.items()}
             | {w: n for n, w in TL_BARE.items()} | {"ika" + w: n for n, w in TL_BARE.items() if n > 1}
             | {"una": 1, "ikalawa": 2, "ikatlo": 3})
_TL_SMALL_RX = re.compile(r"\b(" + "|".join(sorted(_TL_SMALL, key=len, reverse=True)) + r")\b", re.I)
_SMALL_TOKEN = re.compile(r"\d[\d,.]*\d|\d|\b[A-Za-z]+\b")


def _big(text: str) -> list[str]:
    """Numbers that must survive a language-only retry exactly: everything but a bare 1 to 10."""
    return sorted(d for d in _DIGITS.findall(text) if not (d.isdigit() and 1 <= int(d) <= 10))


def _small(text: str) -> list[int]:
    """Small counts in order, as digits or Tagalog numerals ("7", "pitong", "ikapito" are all 7), so a retry may
    spell a small count out (owner, 2026-11-26) but may not drop, change or swap one."""
    out = []
    for tok in _SMALL_TOKEN.findall(text):
        if tok.isdigit() and 1 <= int(tok) <= 10:
            out.append(int(tok))
        elif tok.lower() in _TL_SMALL:
            out.append(_TL_SMALL[tok.lower()])
    return out


def _same_small(x: str, y: str) -> bool:
    """Counts other than 1 match in order; 1s may only be added ("isang" and "unang" are also plain words)."""
    a, b = _small(x), _small(y)
    return [n for n in a if n != 1] == [n for n in b if n != 1] and b.count(1) >= a.count(1)


def _same_content(a: Script, b: Script) -> bool:
    """A language-only retry: same sources, and per scene the same id, chapter, speaker, visual, [S#] tags and
    numbers, with no sentence dropped (at least 80% of the words kept). Fact-checked content cannot change."""
    if a.sources != b.sources or len(a.scenes) != len(b.scenes):
        return False
    for x, y in zip(a.scenes, b.scenes):
        if (x.id, x.chapter, x.speaker, x.visual) != (y.id, y.chapter, y.speaker, y.visual):
            return False
        if _TAG.findall(x.text) != _TAG.findall(y.text):
            return False
        if _big(x.text) != _big(y.text) or not _same_small(x.text, y.text):
            return False
        if len(y.text.split()) < 0.8 * len(x.text.split()):
            return False
    return True


def _amounts_changed(checked: Script, edited: Script) -> list[str]:
    return amount_changes([s.text for s in checked.scenes], [s.text for s in edited.scenes])


def narration_edit(script: Script) -> Script:
    """Narration Editor: numbers/dates/acronyms as spoken, no emphasis hyphens, no word split across scenes.
    It has no dossier, so every big amount must keep its value (`amounts.amount_changes`): an edit that changes one
    gets one more try, then the fact-checked script is used whole (scenes of two versions are never mixed, because
    an edit may move words between scenes).
    Then the Taglish lint (owner, 2026-11-25: "Sa 7 buwan ng 2026"): if the edit still has unnatural patterns,
    one more pass with the problems listed; the retry is kept only if it keeps the scenes and the amounts and has
    fewer problems. What remains is logged, never fatal."""
    ids = [s.id for s in script.scenes]
    edited = llm.structured("narration_editor", f"# Script\n{script.model_dump_json()}", Script)
    if [s.id for s in edited.scenes] != ids:        # must be the same scenes; otherwise keep the original
        return script
    changed = _amounts_changed(script, edited)
    if changed:
        log.warning("narration: the edit changed amounts (%s); one more try", "; ".join(changed))
        try:
            edited = llm.structured(
                "narration_editor",
                f"# Script\n{script.model_dump_json()}\n\n# Your last edit changed these amounts. Edit the script "
                f"above again and keep every amount worth exactly what it says (rule 12)\n"
                + "\n".join(f"- {c}" for c in changed),
                Script,
            )
        except llm.UsageLimitError:                 # nothing safe to keep yet: the piece waits, as on the first call
            raise
        except Exception as e:
            log.warning("narration: the second edit failed (%s); using the fact-checked script", e)
            return script
        if [s.id for s in edited.scenes] != ids or _amounts_changed(script, edited):
            log.warning("narration: the second edit is not safe either; using the fact-checked script")
            return script
    problems = script_problems([s.text for s in edited.scenes])
    if not problems:
        return edited
    feedback = "\n".join(f"- {p}" for p in problems)
    try:
        retry = llm.structured(
            "narration_editor",
            f"# Script\n{edited.model_dump_json()}\n\n# Unnatural Taglish still in this script: fix each one "
            f"(rules 7 to 12), change nothing else\n{feedback}",
            Script,
        )
    except Exception as e:                          # the first edit is good enough to keep; never lose it here
        log.warning("narration: Taglish retry failed (%s); keeping the first edit", e)
        retry = None
    if retry is not None and _same_content(edited, retry) and not _amounts_changed(script, retry):
        left = script_problems([s.text for s in retry.scenes])
        if len(left) < len(problems):
            edited, problems = retry, left
    if problems:
        log.warning("narration: Taglish lint left %d problem(s): %s", len(problems), "; ".join(problems))
    return edited
