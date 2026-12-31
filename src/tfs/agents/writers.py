"""Researcher -> Head Writer -> Hook Master -> Fact-Check & Legal."""
from __future__ import annotations

import json
import logging
import re
from datetime import date

from . import city_topics
from .. import llm
from ..amounts import amount_changes, range_problems
from ..config import channel, load_prompt
from ..models import FactCheck, Focus, Heard, HookReview, RuleCheck, Script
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


def _length(kind: str, *, city: bool = False) -> str:
    if city and kind == "vertical":
        return ("Night City Diorama vertical video narration with no target runtime or total word count. "
                "Follow the question through its evidence, conditions and human consequence. "
                "Use as many scenes as the complete answer needs. End there. Remove repetition and padding.")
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
        + ("\n" + city_topics.VERIFY
           + "\nFor procurement, check the official GPPB resolutions and advisories index for later amendments "
             "to every step you mention, including eligibility documents, ordinary versus emergency awards, "
             "inspection and payment. Cite the controlling instruments, effective dates, applicable transition "
             "and procurement mode for each. Recheck all steps on revision, including any newly introduced ones. "
             "Do not add unrelated eligibility or deadline details. Flag any unresolved applicability."
           if item["data"].get("accountability") else "")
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
        f"Write a {_length(item['kind'], city=item.get('_city_story', False))} in `{channel()['channel']['language']}`.\n"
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
    ask = f"Format: {_length(item['kind'], city=item.get('_city_story', False))}\nBrief:\n{_brief(item)}\n\n# Script\n{script.model_dump_json()}" + _look_notes(item)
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


def with_city_notes(item: dict, focus: Focus | None = None) -> dict:
    """The item with the Night City Diorama look's own notes in its brief, and the one question it answers."""
    return {**item, "_city_story": True, "data": {**item["data"], "look_notes": load_prompt("city_script_notes") + ("\n\n" + focus_text(focus) if focus else "")}}


def focus_problems(f: Focus) -> list[str]:
    out = [] if f.about in ("rule", "price", "accountability") else ["`about` must be rule, price or accountability"]
    if not 2 <= len(f.board_rows) <= 4 or any(len(r) > 34 or ":" not in r for r in f.board_rows):
        out.append("`board_rows` holds two to four rows, each CASE: RESULT in at most 34 characters")
    if len(f.board_title) > 28:
        out.append("`board_title` has at most 28 characters")
    if "?" not in f.question or len(f.question.split()) > 14:
        out.append("`question` is one question of under 12 words")
    if m := OFFICIAL.search(" ".join((f.board_title, *f.board_rows))):
        out.append(f"the board says {m.group()!r}, an initial only officials use: name the group as a family does (day care), or leave a small group out")
    needed = " ".join((f.person_words, f.question, f.answer, f.turn, f.do_next)).lower()
    if both := [w for w in f.never_said if w.strip() and w.lower() in needed]:
        out.append(f"{', '.join(both)}: in `never_said` and yet needed in the answer, the turn or what to do next")
    return out


def focus(item: dict, dossier: str) -> Focus:
    """The one question of one person that a Night City Short answers. Told every level and office, viewers left in the middle (2026-12-29)."""
    ask = f"Brief:\n{_brief(item)}\n\n# Dossier\n{dossier}"
    civic = bool(item["data"].get("accountability"))
    if civic:
        ask += "\n\nUse the accountability focus.\n" + city_topics.VERIFY
    else:
        ask += "\n\nUse the rule or price focus for this assignment."
    prompt = ask
    for _ in range(3):
        made = llm.structured("city_focus", prompt, Focus)
        bad = focus_problems(made)
        if civic != (made.about == "accountability"):
            bad.append("Use accountability for this assignment" if civic else "Choose rule or price")
        if not bad:
            return made
        prompt = f"{ask}\n\n# Your last choice\n{made.model_dump_json()}\n\n# Mend this in it\n- " + "\n- ".join(bad)
    raise ValueError(f"no usable question for the Short: {'; '.join(bad)}")


def focus_text(f: Focus) -> str:
    return ("# The one question of this Short (chosen from the dossier; the dossier stays the only evidence)\n"
            f"Kind of story: {f.about}\n"
            f"{city_topics.VERIFY if f.about == 'accountability' else ''}\n"
            f"Person: {f.person}\nSaid as: {f.person_words}\nQuestion: {f.question}\nAnswer: {f.answer}\nSurprise: {f.surprise}\nTurn: {f.turn}\n"
            f"What they do next: {f.do_next}\nOpening: {f.opening}\nLast line, kept as it is: {f.last_line}\nWhat a wrong guess costs: {f.cost}\nThe rule comes from: {f.rule_from} [{f.source}]\n"
            f"On the board, shown and never read aloud: {f.board_title} | " + " | ".join(f.board_rows)
            + (f"\nNever voiced: {', '.join(f.never_said)}" if f.never_said else ""))


ANSWER = re.compile(r"\W*(?:wala|oo|hindi|meron|mayroon|may|puwede|pwede|bawal|libre)\b", re.I)
AMOUNT = re.compile(r"\W*(?:(?:mga|halos|mahigit|higit|kulang|around|about|almost|more than)\s+)*(?:sa\s+)?(?:P?\d|isa|dalawa|tatlo|apat|lima|anim|pito|walo|siyam|sampu|"
                    r"one|two|three|four|five|six|seven|eight|nine|ten|twelve)", re.I)      # a question about a price is answered with the amount
LIST_COMES = re.compile(r"\b(?:mamaya|susunod|sa dulo)\b", re.I)      # a few words that promise the list to everybody else
KEEP = re.compile(r"\bi-?(?:screenshot|save|share|send)\b|\b(?:screenshot|nasa (?:board|listahan|larawan))\b", re.I)


LIVE = re.compile(r"\b(?:nagtaas|itinaas|nakataas|nagdeklara|idineklara|nag-?announce|nag-?anunsyo|inanunsyo|nagsuspinde|sinuspinde)\s+na\b", re.I)
BETWEEN = 30                                                 # words from the answer to the turn: both reviews found this stretch slow, the rule told twice and then its paper (2026-12-29)


LOOSE_HOUR = re.compile(r"\bp(?:u|w)?wedeng?\b(?:(?!\b(?:bago|by|hanggang|dapat)\b)[^.?!])*?\b(?:\d{1,2}:\d\d|(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)(?: (?:fifteen|thirty|forty-five))?)\s*(?:AM|PM)\b", re.I)


BREATH = 18                                                  # words in one spoken sentence: a list of three conditions was lost on the first hearing (2026-12-29)


def opening_timing(lines: list[str]) -> list[str]:
    """Estimate accountability beats before synthesis. Actual delivery still needs listening."""
    from ..media.tts_voxcpm import spoken

    words = " ".join(re.sub(r"\[S\d+\w?\]", "", line) for line in lines)
    before, mark, after = words.partition("?")
    if not mark:
        return ["Ask the resident's question aloud in the opening."]
    parts = re.split(r"(?<=[.!])\s+", before.strip())
    setup = " ".join(parts[:-1])
    reply = re.split(r"(?<=[.!?])\s+", after.strip(), maxsplit=2)
    # A single-word reply followed by an explanation is one answer beat.
    if len(reply) >= 2 and len(reply[0].split()) == 1 and reply[0].casefold().rstrip(".!") in {"oo", "hindi", "wala", "meron"}:
        reply = [reply[0] + " " + reply[1]] + re.split(r"(?<=[.!?])\s+", reply[2], maxsplit=1) if len(reply) > 2 else []
    if len(reply) < 2:
        return ["Give a short answer followed by the decisive record or rule."]
    problems = []
    total = 0
    for label, phrase, seconds, budget in (("setup", setup, 5, 9), ("question", parts[-1], 10, 8),
                                           ("answer", reply[0], 12, 5), ("rule", reply[1], 15, None)):
        if not re.search(r"\w", phrase):
            problems.append(f"Missing spoken {label} beat.")
        count = len(spoken(phrase).replace("-", " ").split())
        total += count
        limit = int(seconds * WORDS_PER_SECOND)
        if budget and count > budget:
            problems.append(f"{label} uses {count} spoken words, allow {budget}.")
        if total > limit:
            problems.append(f"{label} ends at word {total}, limit {limit} by {seconds}s. "
                            "Shorten the setup first. Let the shot carry the setting.")
    return problems


def off_focus(script: Script, f: Focus, dossier: str = "") -> list[str]:
    """Where a script leaves its one question."""
    texts = [re.sub(r"\[S\d+\w?\]", "", s.text) for s in script.scenes]
    whole, out = " ".join(texts), []
    if whole.lower().count(f.person_words.lower()) < 2:
        out.append(f"the Short is about one person, and {f.person_words!r} is said fewer than twice: say it in the question and again with the answer")
    if not any("?" in t for t in texts[:4]):
        out.append(f"the one question is not asked in the first four scenes: {f.question!r}")
    if said := [w for w in f.never_said if w.strip() and re.search(r"(?<!\w)" + re.escape(w.strip()) + r"(?!\w)", whole, re.I)]:
        out.append(f"{', '.join(said)}: these are on the board and are never read aloud. Take them out of the voice, and use the time for the person of the question")
    plain = lambda x: re.sub(r"\W+", " ", x).strip().lower()
    end = re.split(r"(?<=[.?!])\s+", f.last_line.strip())[-1]
    if not plain(texts[-1]).endswith(plain(end)):
        out.append(f"the last line is not the one chosen: close with {f.last_line!r}, which keeps the promise of the opening")
    civic = f.about == "accountability"
    if civic:
        out.extend(opening_timing(texts))
    board = [t for t in texts if KEEP.search(t)]
    if not civic and not board:
        out.append("nothing points to the board: one short line hands it to everybody else (`Mas malaki na yung anak mo? I-screenshot mo itong listahan.`)")
    elif not civic and all(len(t.split()) < 5 for t in board):
        out.append(f"{board[0]!r} does not say who the board is for: `Mas malaki na yung anak mo? I-screenshot mo itong listahan.`")
    q = whole.find("?")
    if f.about == "price" and (m := re.search(r"\b(?:ilan|ilang|magkano|gaano)\b[^.?!]*\?", whole, re.I)):      # `Minimum wage ka?` names the viewer, and is not the question
        q = m.end() - 1
    opening = plain(f.answer).split()[:3]
    if civic and q >= 0 and (not opening or plain(whole[q + 1:]).split()[:len(opening)] != opening):
        out.append(f"Answer the question immediately with the verified opening words of {f.answer!r}")
    if q >= 0 and not civic and not (ANSWER.match(whole[q + 1:]) or f.about == "price" and AMOUNT.match(whole[q + 1:])):
        out.append(f"the question is not answered at once: the very next words are the plain answer (`Wala.` `Oo.` `Hindi pa.`), and then why, from this: {f.answer!r}. The surprise belongs in the same breath: {f.surprise!r}")
    for x in re.split(r"(?<=[.?!])\s+", re.sub(r"\bNo\.", "No", " ".join(texts[:-1]))):
        if (m := LIVE.search(x)) and not re.search(r"\b(?:pag|kapag|kung|sakaling|halimbawa)\b", x[:m.start()], re.I):
            out.append(f"{x!r} sounds like news of today, and the Short is watched on days with no such thing: put it as a case (`Pag nagtaas ng Signal No. 1 ang PAGASA, may pasok ba siya?`)")
    if q >= 0 and (m := re.compile(r"(?<=[.?!])\s+(?:pero|paano|eh)\b", re.I).search(whole, q + 1)):      # the turn opens with one of these, as a question or not
        turn = m.start()
        if (n := len(whole[q + 1:turn].split())) > BETWEEN:
            out.append(f"{n} words stand between the question and the turn, and at most {BETWEEN} may: the answer with its trigger, the surprise, and one short line that opens the turn (`Pero may isang kaso na hindi automatic.`). "
                       "Say the result once, and leave out the sentence about the paper: the foot of the picture names it")
    out += [f"{x!r} is {n} words, and one hearing holds at most {BREATH}: one condition and one result in a sentence. When nothing at all is up, say so in one word (`Pero pag baha lang, walang signal o warning, hindi automatic.`), then who decides in the next sentence"
            for x in re.split(r"(?<=[.?!])\s+", re.sub(r"\bNo\.", "No", whole)) if (n := len(x.split())) > BREATH]
    after = re.compile(r"(?<=[.?!])\s+(?:pero|paano|eh)\b", re.I).search(whole, q + 1) if q >= 0 else None
    if q >= 0 and not after:
        out.append(f"the turn is gone: after the answer, a line that opens with `Pero` makes the story bigger or turns it round: {f.turn!r}. Narrow it until it is true, and never leave it out")
    elif f.about == "price" and after and not re.search(r"\d|\b(?:libo|thousand|hundred|daan|milyon|million)", whole[after.start():].split("listahan")[0]):
        out.append(f"the turn has lost its amount, and it is the peak of the story: {f.turn!r}. Narrow it until it is true, and never leave the amount out")
    if q >= 0 and not civic and not any(x.search(whole[q:after.start() if after else None]) for x in (LIST_COMES, KEEP)):      # or the list itself, already there
        out.append("everybody the answer does not concern leaves after it: before the turn, a few words say the list is coming (`Mamaya, may listahan para sa ibang sahod.`)")
    if (m := LOOSE_HOUR.search(whole)) and re.search(r"\bnot later than\b|\bno later than\b|\bdeadline\b|\bbago\b|\bby \d", dossier or "deadline", re.I):
        out.append(f"{m.group()!r}: a listener cannot tell whether that hour is the earliest or the latest. A deadline is said as one, with who acts: `Kung pang-umaga yung pasok, dapat mag-announce si mayor bago mag-four thirty AM.`")
    if re.search(r"\b(?:pero )?minsan\b", whole, re.I):
        out.append("`minsan` makes a sure answer sound unsure: this Short is about one case, so say it flatly")
    return out


PAPER_NUMBER = re.compile(r"\b(?:series of|s\.)\s*(?:19|20)\d\d\b|\b(?:Order|Circular|Memorandum|Memo|EO|DO|JMC|AO)\s+(?:No\.?|Number|Blg\.?)\s*\d+", re.I)


NUMBERED = re.compile(r"\b(Executive Order|(?:Joint )?(?:Memorandum )?Circular|Department Order|Administrative Order)\s+(?:No\.?|Number|Blg\.?)\s*[\d-]+(?:,?\s*(?:series of|s\.|ng)\s*(?:19|20)\d\d)?", re.I)


def unnumbered(script: Script) -> Script:
    """The kind of paper without its number, which nobody says aloud and the foot of the picture shows: a mend kept bringing it back (2026-12-29)."""
    made = script.model_copy(deep=True)
    for s in made.scenes:
        s.text = NUMBERED.sub(lambda m: m[1].lower() if re.search(r"\bbagong\s*$", s.text[:m.start()], re.I) else "bagong " + m[1].lower(), s.text)
    return made


SOMEBODY = re.compile(r"\b(?:anak|bata|kinder|bunso|panganay|nanay|tatay|ina|ama|magulang|lola|lolo|asawa|kapatid|pamilya|estudyante|mag-aaral|guro|teacher|manggagawa|empleyado|kasambahay|drayber|driver|"
                      r"rider|pasahero|tindera|tindero|vendor|magsasaka|mangingisda|pasyente|nurse|OFW|senior|kapitbahay|botante|aplikante|borrower|nangungupahan|child|parent|mother|father|worker|student)\w*",
                      re.I)


OFFICIAL = re.compile(r"\b(?:ALS|TVI|HEI|ADM|CDC|LCE|TCWS|JMC)s?\b")


def story_problems(script: Script, dossier: str = "", f: Focus | None = None) -> list[str]:
    """Night City scripts: what the notes ask for and a writer leaves out all the same (2026-12-27: an order's number and series read
    aloud over a still page was where viewers would leave, and nothing was ever asked of them)."""
    out = [f"scene {s.id} reads a paper's number aloud ({m.group()!r}): the foot of the picture shows it. Say only who made the rule and in what kind of paper, in at most six words"
           for s in script.scenes if (m := PAPER_NUMBER.search(s.text))]
    if not any(SOMEBODY.search(s.text) for s in script.scenes[:2]):
        out.append("the opening shows no person with something to lose: begin with somebody in the middle of it and what they must decide now (a parent about to wake a child in a storm), named in the first two scenes")
    elif not SOMEBODY.search(script.scenes[-1].text) and not re.search(r"\b(?:siya|sila|niya|nila|kan[iy]+ya|kanila)\b", script.scenes[-1].text, re.I) and not (f and f.about == "price" and re.search(r"\b(?:ka|kang|mo)\b", script.scenes[-1].text, re.I)):
        out.append("the last scene leaves out the person of the opening: end on them, relieved, with what they can now do")
    if m := re.search(r"\bmatulog\s+(?:na\s+)?muna\s+(?:siya|ang\s+\w+)", script.scenes[-1].text, re.I):      # the channel owner's correction, 2026-12-28
        out.append(f"the last line says {m.group()!r}, which tells the child to sleep: speak to the parent, \"Patulugin mo muna siya.\"")
    whole = " ".join(re.sub(r"\[S\d+\w?\]", "", s.text) for s in script.scenes)
    if len(papers := re.findall(r"\b(?:executive order|(?:joint |memorandum )*circular|memorandum order|administrative order|department order)\b", whole, re.I)) > 1:
        out.append(f"the viewer is told of {len(papers)} papers ({', '.join(papers)}): name one, once, where the first rule is told, and drop the others. The foot of the picture names every source")
    if not f and re.search(r"\bwithout (?:the )?need (?:of|for)\b|\bno (?:further )?(?:declaration|announcement|application) (?:is )?(?:needed|required)", dossier, re.I) and not re.search(r"\bkailangan|\bkahit wala", whole, re.I):
        out.append("the biggest surprise of the dossier is not said aloud: that nobody has to announce, declare or ask for it. Say it in the 3rd scene in plain words (`Pero minsan, hindi na kailangan ng anunsyo.`)")
    if m := re.search(r"\bkung wala(?:\s+(?:pa|na|pa rin))?\s*(?:,|at\b|ay\b|may\b)[^.?!]*", whole, re.I):
        out.append(f"{m.group()[:60]!r}: a listener cannot tell what is missing. Name it (`Kung walang anunsyo ang LGU`), and never promise that there is class: a school or another warning may still decide")
    if m := OFFICIAL.search(whole):
        out.append(f"{m.group()!r} is an initial only officials use: leave that small group out, without `lang` or a word that shuts it out")
    if len(re.findall(r"\b(?:Signal|Alert Level)\s+(?:No\.?\s*)?\d", whole, re.I)) > 1 and not re.search(r"\b(?:lugar|bayan|siyudad|lungsod|probinsya|lalawigan|barangay|area)\b", whole, re.I):
        out.append("the levels hold only for the place under the warning, and the script never says so: add `sa lugar ninyo` where the first level is told")
    if (not f or f.about != "accountability") and (q := whole.rfind("?")) >= 0 and re.match(r"\W*(?:hindi|wala|depende)\b", whole[q + 1:], re.I) and not re.search(r"\b(?:kapag|kung|hanggang|saka|alas|bago)\b", whole[q + 1:], re.I):
        out.append("the question is answered with a no, and then the viewer is not told what to do: say who still decides, by what hour or on what sign (as the dossier gives it), and what to do if it does not come, before the last line")
    said = [x for s in script.scenes[1:] for x in re.split(r"(?<=[.?!])\s+", re.sub(r"\[S\d+\w?\]|\bNo\.", "", s.text).strip()) if x]
    if f:
        out += off_focus(script, f, dossier)
    elif not any("?" in x for x in said[1:-1]):
        out.append("after the opening the viewer is never asked anything that is then answered: put one real case as a question once the rule has been told (a level that is up, a child in a "
                   "named grade, is there class?), in words the dossier answers, and give its true answer in the very next sentence. Take the words from a line that can be shorter")
    return out


def rule_problems(script: Script, dossier: str, hook_text: str = "", earlier: list[str] = (), f: Focus | None = None) -> list[str]:
    """Lines a second reader finds untrue in some case the dossier itself describes, each with what must change."""
    said = llm.structured("rule_checker", f"# Dossier\n{dossier}\n\n{focus_text(f) + chr(10) * 2 if f else ''}# On-screen hook\n{hook_text}\n\n# Script\n"
                          + "\n".join(f"{s.id}. {s.text}" for s in script.scenes)
                          + ("\n\n# Earlier findings, now mended (this is a second reading)\n- " + "\n- ".join(earlier) if earlier else ""), RuleCheck)
    if not said.rules:
        return ["the rule checker listed no rule, so none was checked"]
    return [f"{r.line!r}: {r.fix or 'not true in every case'} (harm: {r.harm}; dossier: {r.dossier_cases})" for r in said.rules if not r.ok]


def heard(script: Script, f: Focus, refused: list[str] = ()) -> Heard:
    """A first listener's scores for the script as talk, and a wording for each line that sounds like a memo (3 of 5 four times running, 2026-12-29)."""
    return llm.structured("city_ear", f"# The question it answers\n{f.question}\n\n# The lines, as voiced\n" + "\n".join(f"{s.id}. {_TAG.sub('', s.text).strip()}" for s in script.scenes)
                          + ("\n\n# Refused wordings\n- " + "\n- ".join(refused) if refused else ""), Heard)


def reworded(script: Script, said: Heard) -> Script:
    """The script with the listener's wordings. Each line keeps its sources, and the last sentence of all stays as it was."""
    made, new = script.model_copy(deep=True), {x.id: _TAG.sub("", x.text).strip() for x in said.lines}
    for n, s in enumerate(made.scenes):
        if not (text := new.get(s.id)):
            continue
        end = re.split(r"(?<=[.?!])\s+", _TAG.sub("", s.text).strip())[-1]
        if n == len(made.scenes) - 1 and not text.endswith(end):
            continue
        s.text = " ".join([text, *_TAG.findall(s.text)])
    return made


def fact_check(script: Script, dossier: str, kind: str = "", hook_text: str = "", rules: list[str] = (), f: Focus | None = None,
               *, city: bool = False) -> FactCheck:
    fmt = f"# Format\n{_length(kind, city=city or f is not None)}\n\n" if kind in ("long_form", "vertical") else ""
    if f:
        fmt += focus_text(f) + "\nStay inside this question. A level, group or office that stands only on the board is never put into the voice to make a line complete.\n\n"
    if rules:
        fmt += ("# Rules said incompletely (a second reader's findings, oldest first: settle each from the dossier and never go back "
                "to an earlier fault)\nChange only the lines named. Use enough words to make each correction clear within the format. What holds the viewer stays, in its short plain words, unless it is itself named here: the opening, the surprise said early, what a wrong guess costs the person (as a risk, with 'baka'), the question and its one plain answer, what the person watches for and until when, the last line. Every sentence keeps its verb and names its subject: drop a lesser rule before you clip a line. When the answer to the question is untrue only because a second trigger may be up as well, put into the question that it is not up ('Signal No. 1, walang rainfall warning, Grade 3 ang anak mo?'): never answer no and yes in one breath. When an hour holds only in one case, keep the hour and say the case ('kung pang-umaga siya, hanggang 4:30 ng umaga'), never drop it for a vague 'sa umaga'. The best mend is the shortest true line: narrow it to one plain "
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
