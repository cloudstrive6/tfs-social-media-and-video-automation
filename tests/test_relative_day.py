"""Relative day and time words are refused wherever a viewer reads or hears them (owner, 2026-12-17): the video is
made hours before its slot and stays up, so "bukas" or "today" is false when it is watched. Every fixture is made up."""
import re

import pytest

from tfs import config, relative_day
from tfs.relative_day import FIX, OPEN_SENSE, PER_WEEK


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TFS_DATA_DIR", str(tmp_path))
    yield tmp_path


# (a made-up line, the words refused in it, the extra note): every word on the owner's list
CASES = [
    ("Bukas, yung komite ang magpapasya.", "Bukas", OPEN_SENSE),
    ("Lalabas bukas na ang listahan.", "bukas", OPEN_SENSE),
    ("Kahapon lumabas ang memo.", "Kahapon", ""),
    ("Kanina lang inilabas ang listahan.", "Kanina", ""),
    ("Kaninang umaga nagsimula ang pila.", "Kaninang", ""),
    ("Mamaya pa ilalabas ang resulta.", "Mamaya", ""),
    ("Mamayang gabi ang botohan.", "Mamayang", ""),
    ("Kagabi natapos ang bilangan.", "Kagabi", ""),
    ("Ngayong araw ang deadline.", "Ngayong araw", ""),
    ("Ngayong gabi ilalabas ang bilang.", "Ngayong gabi", ""),
    ("Ngayong umaga nag-file ang komite.", "Ngayong umaga", ""),
    ("Ngayong hapon ang pirmahan.", "Ngayong hapon", ""),
    ("Ngayong linggo ang pagdinig.", "Ngayong linggo", ""),
    ("Ngayong buwan ang bayaran.", "Ngayong buwan", ""),
    ("Sa makalawa ang susunod na pagdinig.", "Sa makalawa", ""),
    ("Noong isang linggo pumasa ang ordinansa.", "Noong isang linggo", ""),
    ("Sa susunod na linggo ang pirmahan.", "Sa susunod na linggo", ""),
    ("Sa isang linggo lalabas ang desisyon.", "Sa isang linggo", PER_WEEK),
    ("Today ang huling araw ng filing.", "Today", ""),
    ("Tonight ilalabas ang bilang.", "Tonight", ""),
    ("Tomorrow ang botohan sa komite.", "Tomorrow", ""),
    ("Yesterday pumasa ang panukala.", "Yesterday", ""),
    ("This morning nag-file ang komite.", "This morning", ""),
    ("This week ang pagdinig.", "This week", ""),
    ("Next week ang pirmahan.", "Next week", ""),
    ("Last week pumasa ang ordinansa.", "Last week", ""),
    ("This month ang bayaran.", "This month", ""),
    ("Next month magsisimula ang singil.", "Next month", ""),
    ("Last month lumabas ang ulat.", "Last month", ""),
    ("Pumasa ito 3 days ago.", "3 days ago", ""),
    ("Pumasa ito days ago, sabi ng opisina.", "days ago", ""),
    ("Lumabas ang memo two hours ago.", "two hours ago", ""),
    ("Lumabas ang memo hours ago.", "hours ago", ""),
    # spellings a review found passing (2026-12-17): doubled forms, linkers, hyphens and underscores
    ("Kani-kanina lang inilabas ang listahan.", "Kani-kanina", ""),
    ("Mamaya-maya ilalabas ang resulta.", "Mamaya-maya", ""),
    ("Bukas-makalawa lalabas ang desisyon.", "Bukas-makalawa", OPEN_SENSE),
    ("Sa kahapong pagdinig, pumasa ito.", "kahapong", ""),
    ("Sa kagabing sesyon, natapos ang bilangan.", "kagabing", ""),
    ("Ngayong-araw ang deadline.", "Ngayong-araw", ""),
    ("Ang pagdinig ay this-week pa.", "this-week", ""),
    ("Lumabas ang memo 24-hours ago.", "24-hours ago", ""),
    ("Lalabas _bukas_ ang listahan.", "bukas", OPEN_SENSE),
    ("Bukas sa publiko ang talaan.", "Bukas", OPEN_SENSE),
    ("Vote today-only ang paalala.", "today", ""),
    # "the" before it does not make it a date, and "this" never names a span (review, 2026-12-17)
    ("In the last week, three members filed.", "last week", ""),
    ("Over the last month prices rose.", "last month", ""),
    ("In the next week the office decides.", "next week", ""),
    ("The last week saw long lines.", "last week", ""),
    ("This week of hearings ends the count.", "This week", ""),
    ("This month of December ang bayaran.", "This month", ""),
    # an outlet's name passes only as it is written; the same words in a sentence do not
    ("May pila in Manila today.", "today", ""),
    ("Ano ang nangyayari in the USA today.", "today", ""),
    ("Babalik ulit sa isang linggo ang komite.", "sa isang linggo", PER_WEEK),
    # a link does not hide the rest of its line
    ("The office votes today. Watch: https://example.org/x", "today", ""),
    ("Votes today www.example.org", "today", ""),
]
CAPTIONS = ("youtube_description", "shorts_title", "instagram_caption", "facebook_caption", "tiktok_caption")


def _script(*texts):
    from tfs.models import Scene, Script
    return Script(scenes=[Scene(id=i, chapter="Hook", speaker="NARRATOR", text=t, visual="map")
                          for i, t in enumerate(texts, 1)], sources=["[S1] x"])


def _seo(**changed):
    from tfs.models import SeoPack
    fields = dict(youtube_description="The committee decides on December 17, 2026.", tags=["committee vote"],
                  shorts_title="Who decides the vote?", instagram_caption="Who decides the vote?",
                  facebook_caption="Who decides the vote?", tiktok_caption="Who decides the vote?")
    return SeoPack(**(fields | changed))


def _said(words, note=""):
    return f'"{words}": {FIX}{note}'


@pytest.mark.parametrize("line, words, note", CASES)
def test_every_listed_word_is_refused_in_narration(line, words, note):
    assert relative_day.problems(line) == [_said(words, note)]
    script = _script("Sino ang magpapasya sa December 17, 2026? [S1]", line + " [S1]")
    assert relative_day.script_problems(script) == [f"scene 2: {_said(words, note)}"]
    assert relative_day.problems(line.upper()) == [_said(words.upper(), note)]


@pytest.mark.parametrize("n, line, words, note", [(i, *c) for i, c in enumerate(CASES)])
def test_every_listed_word_is_refused_in_a_caption(n, line, words, note):
    field = CAPTIONS[n % len(CAPTIONS)]
    found = relative_day.packaging_problems("", "Who decides the vote?", _seo(**{field: line}))
    assert found == [f"{field}: {_said(words, note)}"]


def test_title_thumbnail_and_hook_are_checked_too():
    found = relative_day.packaging_problems("VOTE IS TOMORROW", "The vote is today", _seo())
    assert found == [f"thumbnail_text: {_said('TOMORROW')}", f"title: {_said('today')}"]
    assert relative_day.script_problems(_script("Sino ang magpapasya?"), "VOTE IS TONIGHT") == [
        f"on_screen_hook_text: {_said('TONIGHT')}"]


def test_bukas_meaning_open_is_refused_too_and_the_note_says_why():
    """Code cannot tell "tomorrow" from "open", so both are refused and the note names the way out. Only the known
    compounds pass, not every hyphen."""
    assert relative_day.problems("Bukas ang opisina hanggang 5 PM.") == [_said("Bukas", OPEN_SENSE)]
    assert relative_day.problems("Bukas-sara ang tanggapan.") == [_said("Bukas", OPEN_SENSE)]
    assert '"open"' in OPEN_SENSE and "nakabukas" in OPEN_SENSE
    for other in ("Nakabukas ang opisina hanggang 5 PM.", "Magbubukas ang opisina sa December 17, 2026.",
                  "Bukas-palad ang pagtanggap nila.", "Bukas-loob niyang tinanggap ang pasya.",
                  "Umawit ang Bukas Palad sa pagbubukas.", "Binuksan ang opisina noong December 17, 2026.",
                  "Kinabukasan ng pagdinig, lumabas ang ulat."):
        assert relative_day.problems(other) == [], other


@pytest.mark.parametrize("line", [
    "Ngayon, iba na ang patakaran.", "Hanggang ngayon, walang sagot ang opisina.", "This year lumabas ang ulat.",
    "Ngayong taon ang bayaran.", "Sa December 17, 2026 ang botohan.", "On December 17, 2026 the committee votes.",
    "Within 30 days of the notice, sasagot ang opisina.", "Sa loob ng pitong araw mula sa abiso.",
    "Tuwing kaarawan niya, may ulat.",
    # legal periods and spans, not days (review, 2026-12-17)
    "The office must answer in 15 days.", "Matatapos ang palugit in 5 days mula sa abiso.",
    "It passed in the last week of May.", "Sa last week of session ito pumasa.", "Next month of filing ito.",
    # weekday phrases are not judged by code (the briefs ask for the date)
    "Sa Lunes may pagdinig.", "Nitong Lunes pumasa ito.", "On Monday the committee votes.",
    "Sarado sa Sabado at Linggo.", "Sa Biyernes Santo walang pasok.", "Sa Linggo ng Wika ito ginanap.",
    "Kada isang linggo may ulat.", "Read it at https://example.org/today/next-week",
    "The last month of the year is for the budget.", "Tatlong beses sa isang linggo ang pagdinig.",
    "Dalawang beses sa isang linggo sila nagpupulong.",
    # names of outlets and shows
    "Ayon sa USA Today, pumasa ito.", "Sabi ng Manila Today, may pagdinig.", "Napanood ito sa Today Show.",
    "Iniulat ng Abante Tonight ang bilang.", "Nasa today.com ang ulat.",
])
def test_bare_ngayon_dates_spans_and_names_pass(line):
    assert relative_day.problems(line) == []
    assert relative_day.script_problems(_script(line), "WHO DECIDES ON DECEMBER 17?") == []


def test_two_words_in_one_line_are_two_problems_in_order():
    assert relative_day.problems("Kahapon pumasa, bukas pipirmahan, next week ipatutupad.") == [
        _said("Kahapon"), _said("bukas", OPEN_SENSE), _said("next week")]
    assert relative_day.problems("Ayon sa Manila Today, today ang botohan.") == [_said("today")]
    assert relative_day.problems("Isang beses sa isang linggo, at sa isang linggo lalabas ito.") == [
        _said("sa isang linggo", PER_WEEK)]
    assert relative_day.problems("Noong Linggo pumasa ito, at noong isang linggo nilagdaan.") == [
        _said("noong isang linggo")]
    assert relative_day.problems("Bukas Palad ang umawit bukas, ayon sa USA TODAY.") == [
        _said("bukas", OPEN_SENSE), _said("TODAY")]


# ---------------------------------------------------------------- source citations are not the piece's own words
DESCRIPTION = ("Who decides the vote? The committee decides on December 17, 2026.\n\n"
               "This Short explains the count.\n\n"
               "Sources:\n"
               "Sample office: registration ends today: https://example.org/a\n"
               "Bukas na ang botohan, sabi ng komite - www.example.org/b\n"
               "https://example.org/this-week/tomorrow\n\n"
               "More explainers on our channel.\n"
               "YouTube: https://example.org/@sample\n\n"
               "#vote #SampleChannel")


def test_a_source_headline_with_today_or_bukas_does_not_fail_the_description():
    assert relative_day.problems(DESCRIPTION, citations=True) == []
    assert relative_day.packaging_problems("", "Who decides the vote?", _seo(youtube_description=DESCRIPTION)) == []
    for heading in ("Sources", "SOURCES:", "Mga source:", "Source:", "Mga sanggunian:"):
        text = f"The count.\n\n{heading}\nKomite: bukas na ang botohan today https://example.org/c\n"
        assert relative_day.problems(text, citations=True) == [], heading
    assert relative_day.problems("Read more:\nhttps://example.org/today/next-week", citations=True) == []


def test_only_the_description_has_a_source_list():
    """In a caption, a title or the narration a "Sources" line or a link hides nothing (review, 2026-12-17)."""
    assert relative_day.problems(DESCRIPTION) == [_said("today"), _said("Bukas", OPEN_SENSE)]
    assert relative_day.problems("Sources\nThe vote is today") == [_said("today")]
    found = relative_day.packaging_problems("", "T", _seo(
        tiktok_caption="Sources\nThe vote is today", instagram_caption="Vote tomorrow: https://example.org/a",
        facebook_caption="The office votes today. Watch: https://example.org/x"))
    assert found == [f"instagram_caption: {_said('tomorrow')}", f"facebook_caption: {_said('today')}",
                     f"tiktok_caption: {_said('today')}"]


def test_a_sentence_with_a_link_in_the_description_is_checked():
    text = DESCRIPTION.replace("This Short explains the count.", "The office votes today. Watch: https://example.org/x")
    assert relative_day.packaging_problems("", "T", _seo(youtube_description=text)) == [
        f"youtube_description: {_said('today')}"]
    assert relative_day.problems("Sources:\n\nThe vote is today.", citations=True) == [_said("today")]


def test_the_source_list_ends_at_the_first_line_without_a_link():
    assert relative_day.problems("Sources:\nA https://example.org/a\nThe vote is today", citations=True) == [
        _said("today")]
    assert relative_day.problems("Sources:\nThe vote is today\nB today https://example.org/b", citations=True) == [
        _said("today"), _said("today")]
    # outside the list a headline with its link is the piece's own line: only the link is taken out
    for line in ("Vote today: https://example.org/a", "Sample office says the vote is today - https://example.org/a"):
        assert relative_day.problems(line, citations=True) == [_said("today")], line
        assert relative_day.packaging_problems("", "T", _seo(youtube_description=line)) == [
            f"youtube_description: {_said('today')}"]


def test_the_piece_own_words_around_the_sources_are_still_checked():
    text = DESCRIPTION.replace("This Short explains the count.", "The vote is today.").replace(
        "More explainers on our channel.", "More explainers tomorrow.")
    assert relative_day.packaging_problems("", "T", _seo(youtube_description=text)) == [
        f"youtube_description: {_said('today')}", f"youtube_description: {_said('tomorrow')}"]
    assert relative_day.problems("Our sources say the vote is today.") == [_said("today")]


# ---------------------------------------------------------------- the refusal reaches the writer (pipeline._script)
ITEM = {"id": "v1", "kind": "vertical", "data": {}}


def _writers_room(monkeypatch, drafts):
    from tfs import pipeline
    from tfs.models import HookReview

    asked, status, told = [], [], []

    def write_script(item, dossier, issue, feedback=""):
        asked.append(feedback)
        return drafts[len(asked) - 1]

    def hook_pass(item, draft):
        return HookReview(script=draft, hook_score=9, retention_score=9, on_screen_hook_text="WHO DECIDES?",
                          fixes=["tighten the opening"])
    monkeypatch.setattr(pipeline, "channel", lambda: {"quality": {"min_hook_score": 7, "min_script_score": 7}})
    monkeypatch.setattr(pipeline.db, "count_before", lambda *a: 0)
    monkeypatch.setattr(pipeline.db, "set_status", lambda *a, **k: status.append(a))
    monkeypatch.setattr(pipeline.notify, "send", lambda text: told.append(text))
    monkeypatch.setattr(pipeline.writers, "write_script", write_script)
    monkeypatch.setattr(pipeline.writers, "hook_pass", hook_pass)
    monkeypatch.setattr(pipeline.writers, "spoken_words", lambda s: 100)
    monkeypatch.setattr(pipeline.writers, "max_words", lambda kind: 110)
    monkeypatch.setattr(pipeline.writers, "min_words", lambda kind: 0)
    return pipeline, asked, status, told


def test_a_refused_draft_goes_back_to_the_writer_with_the_reason(monkeypatch, tmp_path):
    bad = _script("Bukas, yung komite ang magpapasya. [S1]", "Kahapon lumabas ang memo. [S1]")
    good = _script("Sa December 17, yung komite ang magpapasya. [S1]", "Noong December 15 lumabas ang memo. [S1]")
    pipeline, asked, status, told = _writers_room(monkeypatch, [bad, good])
    script, hook = pipeline._script(ITEM, tmp_path, "dossier")
    assert script == good and status == [] and told == []
    assert asked == ["", "tighten the opening\n(hook 9/10, retention 9/10)\n"
                         "RELATIVE DAY WORDS (refused by a code check; write the date instead):\n"
                         f"- scene 1: {_said('Bukas', OPEN_SENSE)}\n- scene 2: {_said('Kahapon')}"]
    assert relative_day.judged(tmp_path)


def test_a_draft_that_keeps_the_word_fails_after_the_usual_rounds_and_the_alert_says_why(monkeypatch, tmp_path):
    bad = _script("Tomorrow ang botohan sa komite. [S1]")
    pipeline, asked, status, told = _writers_room(monkeypatch, [bad] * 5)
    assert pipeline._script(ITEM, tmp_path, "dossier") is None
    assert len(asked) == pipeline.MAX_REWRITES + 1 == 3
    assert status == [("v1", "skipped", "relative day words after 3 drafts")]
    assert told == [f"v1 skipped: relative day words after 3 drafts: scene 1: {_said('Tomorrow')}"]


def test_a_low_score_skip_sends_only_the_usual_alert(monkeypatch, tmp_path):
    pipeline, asked, status, told = _writers_room(monkeypatch, [_script("Sa December 17 ang botohan. [S1]")] * 5)
    monkeypatch.setattr(pipeline, "channel", lambda: {"quality": {"min_hook_score": 10, "min_script_score": 10}})
    assert pipeline._script(ITEM, tmp_path, "dossier") is None
    assert status == [("v1", "skipped", "below quality bar after 3 drafts")] and len(told) == 1


def test_a_too_long_draft_gets_both_notes(monkeypatch, tmp_path):
    bad = _script("Tomorrow ang botohan sa komite. [S1]")
    good = _script("Sa December 17 ang botohan sa komite. [S1]")
    pipeline, asked, status, told = _writers_room(monkeypatch, [bad, good])
    words = iter([200, 100])
    monkeypatch.setattr(pipeline.writers, "spoken_words", lambda s: next(words))
    assert pipeline._script(ITEM, tmp_path, "dossier")[0] == good
    assert asked[1].startswith("TOO LONG: 200 spoken words")
    note = relative_day.feedback(["scene 1: " + _said("Tomorrow")])
    assert asked[1].endswith("tighten the opening\n" + note)


def _after_the_writers(monkeypatch, pipeline, clean, edited):
    from tfs.models import FactCheck

    reviewed = []
    monkeypatch.setattr(pipeline.writers, "fact_check", lambda *a: FactCheck(
        verdict="pass", script=clean, issues=[], names_living_person_with_allegation=False))
    monkeypatch.setattr(pipeline, "_gate", lambda item, fc: True)
    monkeypatch.setattr(pipeline.writers, "narration_edit", lambda s: edited)
    monkeypatch.setattr(pipeline, "_reviewed", lambda *a, **k: reviewed.append(1) and None)
    return reviewed


def test_a_word_added_after_the_writers_rounds_fails_the_item(monkeypatch, tmp_path):
    """The fact check and the narration edit rewrite later: what is voiced is checked once more, before any voice."""
    from tfs import pipeline
    from tfs.models import HookReview

    clean = _script("Sa December 17 ang botohan sa komite. [S1]")
    hook = HookReview(script=clean, hook_score=9, retention_score=9, on_screen_hook_text="WHO DECIDES?", fixes=[])
    monkeypatch.setattr(pipeline, "_script", lambda item, d, dossier: (clean, hook))
    reviewed = _after_the_writers(monkeypatch, pipeline, clean, _script("Bukas ang botohan sa komite. [S1]"))
    relative_day.begin(tmp_path)
    with pytest.raises(ValueError) as e:
        pipeline._produce_video(ITEM, tmp_path, "dossier")
    assert str(e.value) == f"relative day words in the final narration: scene 1: {_said('Bukas', OPEN_SENSE)}"
    assert reviewed == []                            # nothing is voiced or drawn for a refused narration


# ---------------------------------------------------------------- items made before the check are not judged by it
def _cached(d, text):
    from tfs.models import HookReview

    old = _script(text)
    hook = HookReview(script=old, hook_score=9, retention_score=9, on_screen_hook_text="VOTE TOMORROW?", fixes=[])
    (d / "script_r0.json").write_text(old.model_dump_json(), encoding="utf-8")
    (d / "hook_r0.json").write_text(hook.model_dump_json(), encoding="utf-8")
    return old


def test_an_item_with_a_cached_draft_and_narration_passes_through_untouched(monkeypatch, tmp_path):
    """Cached hook with "bukas" plus cached narration: no redraft, no failure, and no marker, so later steps (the
    packaging check, a resumed run) do not judge it either."""
    old = _cached(tmp_path, "Bukas, yung komite ang magpapasya. [S1]")
    (tmp_path / "narration.json").write_text(old.model_dump_json(), encoding="utf-8")
    pipeline, asked, status, told = _writers_room(monkeypatch, [])
    reviewed = _after_the_writers(monkeypatch, pipeline, old, None)
    pipeline._produce_video(ITEM, tmp_path, "dossier")
    assert asked == [] and status == [] and told == [] and reviewed == [1]
    assert not relative_day.judged(tmp_path)
    assert pipeline._script(ITEM, tmp_path, "dossier")[0] == old and not relative_day.judged(tmp_path)

    seen = {}
    monkeypatch.setattr(pipeline.packaging, "check_packaging",
                        lambda *a, **k: seen.update(k) or (_ for _ in ()).throw(RuntimeError("stop here")))
    (tmp_path / "seo.json").write_text(_seo().model_dump_json(), encoding="utf-8")
    (tmp_path / "dossier.md").write_text("made up", encoding="utf-8")
    with pytest.raises(RuntimeError):
        pipeline._check_packaging(ITEM, tmp_path, old, _titles(), None)
    assert seen == {"days": False}


def test_an_item_begun_under_the_check_is_still_judged_when_it_resumes_from_its_cache(monkeypatch, tmp_path):
    relative_day.begin(tmp_path)                     # written before its first draft, on an earlier run
    _cached(tmp_path, "Bukas, yung komite ang magpapasya. [S1]")
    good = _script("Sa December 17, yung komite ang magpapasya. [S1]")
    pipeline, asked, status, told = _writers_room(monkeypatch, [good])
    assert pipeline._script(ITEM, tmp_path, "dossier")[0] == good
    assert asked == ["\n(hook 9/10, retention 9/10)\n" + relative_day.feedback(
        [f"scene 1: {_said('Bukas', OPEN_SENSE)}", f"on_screen_hook_text: {_said('TOMORROW')}"])]


def test_begin_never_marks_an_item_that_already_has_work(tmp_path):
    for name in ("script_r0.json", "script_r1.json", "hook_r0.json", "factcheck.json", "narration.json",
                 "titles.json", "seo.json", "video.mp4", "audio"):
        d = tmp_path / ("had_" + name.split(".")[0])
        d.mkdir()
        (d / name).mkdir() if name == "audio" else (d / name).write_text("{}", encoding="utf-8")
        relative_day.begin(d)
        assert not relative_day.judged(d), name
    new = tmp_path / "new"
    new.mkdir()
    (new / "dossier.md").write_text("made up", encoding="utf-8")
    relative_day.begin(new)
    assert relative_day.judged(new)


# ---------------------------------------------------------------- titles and captions (the packaging check's own retry)
def _checker(monkeypatch, answers):
    from tfs import llm
    from tfs.models import PackagingCheck

    asks = []

    def structured(agent, user, schema):
        asks.append((agent, user))
        title, pack = answers[len(asks) - 1]
        return PackagingCheck(thumbnail_text="", title=title, alternates=["This week in the committee"], seo=pack)
    monkeypatch.setattr(llm, "structured", structured)
    return asks


def _titles(primary="Who decides the vote?"):
    from tfs.models import TitlePlan
    return TitlePlan(options=[], primary=primary, alternates=["Last week's vote"])


def test_a_refused_caption_goes_to_the_packaging_check_with_the_reason(monkeypatch):
    """An alternate title is never posted, so "Last week's vote" there is not a problem."""
    from tfs.agents import packaging

    asks = _checker(monkeypatch, [("Who decides the vote?", _seo())])
    written = _seo(tiktok_caption="The committee votes tomorrow. #vote")
    out = packaging.check_packaging(_script("Sa December 17 ang botohan. [S1]"), "", "", _titles(), written)
    assert out.seo == _seo() and len(asks) == 1 and asks[0][0] == "packaging_checker"
    assert asks[0][1].endswith("# Dossier (the only evidence)\n"
                               "\n\n# RELATIVE DAY WORDS (refused by a code check; write the date instead):\n"
                               f"- tiktok_caption: {_said('tomorrow')}\nTake the date from the script or the dossier.")


def test_clean_packaging_is_asked_as_before(monkeypatch):
    from tfs.agents import packaging

    asks = _checker(monkeypatch, [("Who decides the vote?", _seo(youtube_description=DESCRIPTION))])
    packaging.check_packaging(_script("Sa December 17 ang botohan. [S1]"), "", "", _titles(),
                              _seo(youtube_description=DESCRIPTION))
    assert len(asks) == 1 and "RELATIVE DAY" not in asks[0][1] and asks[0][1].endswith("# Dossier (the only evidence)\n")


def test_a_word_the_check_leaves_gets_its_one_retry_then_fails_the_piece(monkeypatch):
    from tfs.agents import packaging

    left = _seo(facebook_caption="The committee voted last week.")
    asks = _checker(monkeypatch, [("The vote is today", left), ("Who decides the vote?", _seo())])
    out = packaging.check_packaging(_script("Sa December 17 ang botohan. [S1]"), "", "", _titles(), _seo())
    assert out.title == "Who decides the vote?" and len(asks) == 2
    assert "RELATIVE DAY" not in asks[0][1]
    assert asks[1][1].endswith("\n\n# RELATIVE DAY WORDS (refused by a code check; write the date instead):\n"
                               f"- title: {_said('today')}\n- facebook_caption: {_said('last week')}\n"
                               "Take the date from the script or the dossier.")

    asks = _checker(monkeypatch, [("The vote is today", left)] * 3)
    with pytest.raises(ValueError) as e:
        packaging.check_packaging(_script("Sa December 17 ang botohan. [S1]"), "", "", _titles(), _seo())
    assert len(asks) == 2
    assert str(e.value) == ("packaging still has relative day words: "
                            f"title: {_said('today')}; facebook_caption: {_said('last week')}")


def test_packaging_of_an_item_made_before_the_check_is_not_judged(monkeypatch):
    from tfs.agents import packaging

    left = _seo(facebook_caption="The committee voted last week.")
    asks = _checker(monkeypatch, [("The vote is today", left)])
    out = packaging.check_packaging(_script("Bukas ang botohan. [S1]"), "", "", _titles(), left, days=False)
    assert out.title == "The vote is today" and len(asks) == 1 and "RELATIVE DAY" not in asks[0][1]


# ---------------------------------------------------------------- words on screen (the mixed look's plan checks)
def test_a_mixed_page_with_a_relative_day_word_goes_back_to_the_designer():
    from tfs.media.mixed import plan as P

    plan = P.MixedPlan(scenes=[
        P.MixedScene(scene=1, kind="headline", text="THE VOTE IS TOMORROW"),
        P.MixedScene(scene=2, kind="document", text="WHAT THE NOTICE SAYS", source="Sample Office notice",
                     quote="The sample office opens today for a layout test."),
        P.MixedScene(scene=3, kind="checklist", text='THE NOTICE SAYS "OPEN TODAY"',
                     items=[P.Item(text="File on December 17"), P.Item(text="Results last week", note="Paid today")]),
    ])
    assert P.day_problems(plan) == [
        (1, f"headline: text 'THE VOTE IS TOMORROW' has {_said('TOMORROW')}"),
        (3, f"checklist: item text 'Results last week' has {_said('last week')}"),
        (3, f"checklist: item note 'Paid today' has {_said('today')}"),
    ]
    import inspect

    from tfs.agents import mixed_designer as md
    # part of the checks the designer answers to, and only for an item begun under the check
    assert "(day_problems(plan) if days else [])" in inspect.getsource(P.problems)
    assert "days=film.days" in inspect.getsource(md.problems)


def test_the_mixed_look_is_told_by_the_pipeline_whether_the_item_is_judged():
    import inspect

    from tfs import pipeline
    from tfs.agents import mixed_designer as md

    assert md.Film.__dataclass_fields__["days"].default is True
    assert inspect.signature(md.design).parameters["days"].default is True
    assert "Path(work), days)" in inspect.getsource(md.design)
    assert "days=relative_day.judged(d))" in inspect.getsource(pipeline._mixed_video)


# ---------------------------------------------------------------- the writers are told
def _brief(monkeypatch, tmp_path, name):
    monkeypatch.setattr(config, "channel", lambda: {"video": {"engine": "atlas"}})
    monkeypatch.setattr(config, "data_dir", lambda: tmp_path)
    return " ".join(config.load_prompt(name).split())


def test_every_brief_that_writes_viewer_text_says_so_and_the_examples_pass(monkeypatch, tmp_path):
    sw, seo = _brief(monkeypatch, tmp_path, "scriptwriter"), _brief(monkeypatch, tmp_path, "seo_writer")
    assert ('a code check refuses them, because the video is watched days later. Say the date with its year ("sa '
            'December 17, 2026")') in sw
    assert "Relative words stay Tagalog" not in sw and 'also in place of a bare weekday ("nitong Lunes")' in sw
    assert ('are refused by a code check, because a post is read days later: write the date with its year ("on '
            'December 17, 2026")') in seo
    for name in ("hook_master", "fact_checker", "narration_editor", "title_writer"):
        brief = _brief(monkeypatch, tmp_path, name)
        assert "are refused by a code check, because the video is watched days later" in brief, name
        assert "the date with its year" in brief and "December 17, 2026" in brief, name
    raw = config.load_prompt("scriptwriter")
    ref = raw.split("## A reference you may imitate", 1)[1].split("\n## ", 1)[0]
    lines = [s.strip() for s in re.split(r"\s/\s", ref.split("\n", 1)[1].replace("\n", " ")) if s.strip()]
    assert len(lines) >= 5 and [p for line in lines for p in relative_day.problems(line)] == []
