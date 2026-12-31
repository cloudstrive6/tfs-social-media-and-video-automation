"""Natural Taglish (owner, 2026-11-25: "Sa 7 buwan ng 2026" is not how anyone says it; a blind reviewer flagged
"Bayaran mo ba yon?"; 2026-11-26: "Isang chief justice", not "one chief justice"). Small counts are Tagalog
linked numerals, big figures stay digits read in English with English units; a future question takes the
contemplated aspect. Guide with sources: the studio notes wiki/answers/tfs-natural-taglish-2026-11.md."""
import re

import pytest

from tfs import config
from tfs.media.tts_voxcpm import spoken
from tfs.amounts import amount_changes, range_problems
from tfs.taglish_lint import problems, script_problems

# Lines the dry runs actually produced (runs 3 and 4 of the ₱170,598 debt follow-up, 2026-11-25).
DRY_RUN_BAD = [
    "Ayon sa Presidential Decree 1177, automatic appropriation ang debt service, bayad bago ang budget debate. "
    "Sa 7 buwan ng 2026, ₱1.37 trillion na ang nabayaran. [S14][S7]",
    "Sabi ng post sa feed mo, may utang kang ₱170,598. [S6] Bayaran mo ba yon?",
    "Pero ₱1.37 trillion ang debt service sa unang 7 buwan ng 2026, pondong hindi na mapupunta sa ospital. [S4]",
    "Pero totoo ang bayad, ₱1.37 trillion sa 7 months. [S10]",
]

NATURAL = [
    "Sa unang pitong buwan ng 2026, ₱1.37 trillion na ang nabayaran. [S14][S7]",
    "Sabi ng post sa feed mo, may utang kang ₱170,598. [S6] Babayaran mo ba yon?",
    "Kailangan mo bang bayaran?",
    "Ikaw ba ang magbabayad?",
    "Saan mo ba makikita ang utang ng bansa?",
    "Alam mo ba kung sino ang nangutang?",
    "₱1.37 trillion ang nabayaran sa loob lang ng pitong buwan.",
    "30 days mula nang matanggap niya ang bill.",
    "Sa anim na taong termino, isang beses lang.",
    "Isang chief justice lang ang uupo bilang presiding officer.",
    "20 to 3 ang boto, ayon sa journal ng Senado.",
    "Step 1: sa House, ayon sa Article 11, Section 3 ng 1987 Constitution.",
    "24 na senador ang bumoto, ayon sa journal ng Senado.",
    "Hindi, average lang yon: ₱19.66 trillion, hinati sa 115 million na Pilipino. [S1][S18]",
    "Bumaba ito sa 55.9% noong July 2026.",
    "Ayon sa Article 7, Section 20 ng 1987 Constitution, ang Republika ang nangungutang.",
    "Hindi yon bill na nakapangalan sa iyo.",
    "Yung budget na yon ang pinag-uusapan, hindi ang share mo.",
]


@pytest.mark.parametrize("line", DRY_RUN_BAD)
def test_dry_run_lines_are_flagged(line):
    assert problems(line), line


@pytest.mark.parametrize("line", NATURAL)
def test_natural_lines_pass(line):
    assert problems(line) == [], (line, problems(line))


def test_each_rule_names_the_fix():
    assert "pitong buwan" in problems("7 buwan na ang lumipas.")[0]
    assert "tatlong taon" in problems("3 taon ang termino.")[0]
    assert "24 months" in problems("24 buwan ang lumipas.")[0]
    # The owner, 2026-11-26: "Isang chief justice", not "one chief justice"; "Isang pangulo", not "one pangulo".
    assert "isang chief" in problems("1 chief justice lang ang uupo.")[0]
    assert "isang pangulo" in problems("one pangulo lang")[0]
    assert "tatlong taon" in problems("3 years ang termino.")[0]
    assert "ikapitong" in problems("sa 7th month ng 2026")[0]
    assert "digits" in problems("Dalawampu't apat na senador ang bumoto.")[0]
    assert "trillion" in problems("₱19.66 trilyon ang utang.")[0]
    assert "%" in problems("55.9 porsyento ang boto.")[0]
    assert "July" in problems("noong Hulyo 15, 2026")[0]
    assert "ikapitong" in problems("sa ika-7 buwan")[-1]
    assert "Babayaran" in problems("Bayaran mo ba yon?")[0]
    assert "Gawin ba" in problems("Gawin ba yon ng Senado?")[0]
    assert "sa loob ng tatlong taon" in problems("Natapos ito sa 3 years.")[-1]
    # The owner, 2026-11-25: "iyong" is "yung" (the/that) or "mo" (your); "sa iyo" and "yon" are fine.
    msg = problems("Hindi bill ang iyong share sa utang.")[0]
    assert "yung" in msg and "share mo" in msg
    assert problems("Iyong budget na yon ang pinag-uusapan.")
    assert "spell it" in problems("'Yung budget na yon ang pinag-uusapan.")[0]
    assert "after ng or sa" in problems("Tumaas ang presyo ng yung bigas.")[0]
    assert problems("Yung budget na yon, napunta sa bahay mo.") == []


def test_script_problems_name_the_scene():
    assert script_problems(["Okay ito.", "Bayaran mo ba yon?"])[0].startswith("scene 2: ")


def test_the_narrator_reads_the_natural_forms_in_english():
    assert spoken("sa unang pitong buwan ng 2026") == "sa unang pitong buwan ng twenty twenty-six"
    assert spoken("isang chief justice") == "isang chief justice"
    assert spoken("1 chief justice") == "one chief justice"          # why the script spells out "isang"
    assert spoken("₱1.37 trillion") == "one point three seven trillion pesos"


def _brief(monkeypatch, tmp_path, name):
    monkeypatch.setattr(config, "channel", lambda: {"video": {"engine": "atlas"}})
    monkeypatch.setattr(config, "data_dir", lambda: tmp_path)
    return config.load_prompt(name)


def test_scriptwriter_write_and_not_table_matches_the_lint(monkeypatch, tmp_path):
    """Every 'Write' example in the brief passes the lint and every 'Not' example fails it, so the brief and the
    checks cannot drift apart."""
    sw = _brief(monkeypatch, tmp_path, "scriptwriter")
    section = sw.split("## Natural Taglish", 1)[1].split("\n## ", 1)[0]
    rows = [r for r in section.splitlines() if r.startswith("| ") and not r.startswith("| Write") and "---" not in r]
    assert len(rows) >= 6
    for row in rows:
        write, avoid = [c.strip() for c in row.strip("|").split("|")][:2]
        assert problems(write) == [], (write, problems(write))
        assert problems(avoid), avoid


def test_scriptwriter_reference_script_is_natural(monkeypatch, tmp_path):
    sw = _brief(monkeypatch, tmp_path, "scriptwriter")
    ref = sw.split("## A reference you may imitate", 1)[1].split("\n## ", 1)[0]
    lines = [s.strip() for s in re.split(r"\s/\s", ref.split("\n", 1)[1].replace("\n", " ")) if s.strip()]
    assert len(lines) >= 5
    assert script_problems(lines) == []


def test_briefs_carry_the_language_rules(monkeypatch, tmp_path):
    sw = _brief(monkeypatch, tmp_path, "scriptwriter")
    ed = _brief(monkeypatch, tmp_path, "narration_editor")
    assert "A number and its unit are in the same language" in sw
    assert "Babayaran" in sw and "Babayaran" in ed
    assert '"7 buwan" becomes "pitong buwan"' in ed and '"1 chief justice" becomes "isang chief justice"' in ed
    assert '"iyong" never stays' in ed and "Never \"iyong\"" in sw
    assert "A number and its unit are in the same language" in config.style_bible()


# ---------------------------------------------------------------- the narration editor step runs the lint
def _script(*texts):
    from tfs.models import Scene, Script
    return Script(scenes=[Scene(id=i, chapter="Hook", speaker="NARRATOR", text=t, visual="map")
                          for i, t in enumerate(texts, 1)], sources=["[S1] x"])


def _fake_editor(monkeypatch, replies):
    from tfs.agents import writers
    calls = []

    def structured(agent, prompt, model):
        calls.append((agent, prompt))
        return replies[len(calls) - 1]
    monkeypatch.setattr(writers.llm, "structured", structured)
    return writers, calls


def test_clean_edit_makes_one_call(monkeypatch):
    clean = _script("Babayaran mo ba yon?", "Sa unang pitong buwan ng 2026, ₱1.37 trillion na ang nabayaran.")
    writers, calls = _fake_editor(monkeypatch, [clean])
    assert writers.narration_edit(clean) == clean and len(calls) == 1


def test_flagged_edit_gets_one_retry_with_the_problems(monkeypatch):
    bad = _script("Bayaran mo ba yon?", "Sa 7 buwan ng 2026, ₱1.37 trillion na ang nabayaran.")
    fixed = _script("Babayaran mo ba yon?", "Sa unang pitong buwan ng 2026, ₱1.37 trillion na ang nabayaran.")
    writers, calls = _fake_editor(monkeypatch, [bad, fixed])
    assert writers.narration_edit(bad) == fixed and len(calls) == 2
    assert calls[1][0] == "narration_editor"
    assert "scene 1:" in calls[1][1] and "scene 2:" in calls[1][1] and "Babayaran" in calls[1][1]


def test_worse_or_reshaped_retry_is_dropped_and_logged(monkeypatch, caplog):
    bad = _script("Bayaran mo ba yon?", "Okay ito.")
    worse = _script("Bayaran mo ba yon?", "3 taon na.")
    writers, calls = _fake_editor(monkeypatch, [bad, worse])
    with caplog.at_level("WARNING"):
        assert writers.narration_edit(bad) == bad
    assert "Taglish lint left 1 problem" in caplog.text
    reshaped = _script("Babayaran mo ba yon?")                       # lost a scene: never used
    writers, calls = _fake_editor(monkeypatch, [bad, reshaped])
    caplog.clear()
    with caplog.at_level("WARNING"):
        assert writers.narration_edit(bad) == bad and len(calls) == 2
    assert "Taglish lint left 1 problem" in caplog.text


def test_retry_that_changes_content_is_dropped(monkeypatch):
    """The retry runs after the fact check, so it may only change wording: no lost tag, number or sentence."""
    bad = _script("Sa 7 buwan ng 2026, ₱1.37 trillion na ang nabayaran. [S14][S7] Buwis ang pinagkukunan.")
    for retry in (_script("Sa unang pitong buwan ng 2026, ₱1.37 trillion na ang nabayaran. [S14] Buwis ang pinagkukunan."),
                  _script("Sa unang pitong buwan ng 2026, ₱1.4 trillion na ang nabayaran. [S14][S7] Buwis ang pinagkukunan."),
                  _script("Sa unang walong buwan ng 2026, ₱1.37 trillion na ang nabayaran. [S14][S7] Buwis ang pinagkukunan."),
                  _script("Buwis ang pinagkukunan. [S14][S7] 7 2026 ₱1.37")):
        writers, calls = _fake_editor(monkeypatch, [bad, retry])
        assert writers.narration_edit(bad) == bad, retry.scenes[0].text
    good = _script("Sa unang pitong buwan ng 2026, ₱1.37 trillion na ang nabayaran. [S14][S7] Galing yon sa buwis.")
    writers, calls = _fake_editor(monkeypatch, [bad, good])
    assert writers.narration_edit(bad) == good


def test_failed_retry_keeps_the_first_edit(monkeypatch, caplog):
    from tfs.agents import writers
    bad = _script("Bayaran mo ba yon?")
    calls = []

    def structured(agent, prompt, model):
        calls.append(agent)
        if len(calls) == 2:
            raise RuntimeError("usage limit")
        return bad
    monkeypatch.setattr(writers.llm, "structured", structured)
    with caplog.at_level("WARNING"):
        assert writers.narration_edit(bad) == bad
    assert "retry failed" in caplog.text and len(calls) == 2


def test_first_edit_with_other_scenes_returns_the_original_without_retry(monkeypatch):
    original = _script("Bayaran mo ba yon?", "Okay ito.")
    writers, calls = _fake_editor(monkeypatch, [_script("Babayaran mo ba yon?")])
    assert writers.narration_edit(original) == original and len(calls) == 1


# ---------------------------------------------------------------- small counts (owner, 2026-11-26), review cases
def _says(line, fix):
    return any(fix in p for p in problems(line))


@pytest.mark.parametrize("line", [
    "Noong July 4 nagdeklara ang Senado.", "Sa June 5 magsisimula ang hearing.", "Grade 7 na estudyante siya.",
    "Ayon sa Executive Order 1 na inilabas noong 2022.", "Category 5 na bagyo ang tumama.", "Top 3 na probinsya.",
    "Sa 3rd and final reading, pumasa ang bill.", "Republic Act 9184 ang batas.", "Section 1 ng Article 11.",
    "Ten Commandments ang tawag dito.", "Mula 5 hanggang 20 years ang parusa.", "10:30 ng umaga nagsimula.",
])
def test_labels_dates_and_references_are_not_counts(line):
    assert problems(line) == [], (line, problems(line))


def test_zero_never_crashes():
    problems("Sa 0 araw ng palugit, wala nang extension.")          # used to raise KeyError: 0


def test_bare_counts_and_big_tagalog_words_are_caught():
    assert _says("1 lang ang bumoto.", '"isa lang"')
    assert _says("2 o 3 senador ang nag-abstain.", '"dalawa o"') and _says("2 o 3 senador", '"tatlong senador"')
    assert _says("1 sa bawat 3 Pilipino ang may utang.", '"isa sa"')
    for big in ("isang daang taon", "dalawang daang libo", "sandaang tao", "sampung libong piso",
                "isang trilyong piso", "limang bilyong piso"):
        assert _says(f"Umabot sa {big} ang halaga.", "digits"), big
    assert _says("Tumaas nang tatlong porsyento ang presyo.", "percent sign")


def test_retry_may_spell_out_small_counts_but_not_change_or_swap_them(monkeypatch):
    bad = _script("Tatlong senador at 2 congressman ang bumoto noong 2026, sa ika-7 buwan.")
    spelled = _script("Tatlong senador at dalawang congressman ang bumoto noong 2026, sa ikapitong buwan.")
    swapped = _script("Dalawang senador at tatlong congressman ang bumoto noong 2026, sa ikapitong buwan.")
    added = _script("Tatlong senador at dalawang congressman at limang mayor ang bumoto noong 2026, sa ikapitong buwan.")
    writers, calls = _fake_editor(monkeypatch, [bad, spelled])
    assert writers.narration_edit(bad) == spelled
    for retry in (swapped, added):
        writers, calls = _fake_editor(monkeypatch, [bad, retry])
        assert writers.narration_edit(bad) == bad, retry.scenes[0].text


def test_voice_and_fact_check_briefs_keep_small_counts_as_words(monkeypatch, tmp_path):
    qa = _brief(monkeypatch, tmp_path, "audio_qa")
    fc = _brief(monkeypatch, tmp_path, "fact_checker")
    assert "never in Tagalog number words" not in qa and "Small\ncounts of 1 to 10 stay Tagalog words" in qa
    assert "small counts of 1 to 10 stay Tagalog words" in fc


def test_yon_pwede_and_law_dates(monkeypatch, tmp_path):
    """The owner, 2026-11-27: "yon sounds more natural", "pwede is what we normally use", and law dates as
    "ikalawang Lunes ng Mayo"."""
    assert _says("Average iyon, hindi bill.", '"yon"')
    assert _says("Puwede bang magbayad?", '"pwede"')
    assert _says("tuwing second Monday ng May ang eleksyon", '"ikalawang Lunes"')
    for ok in ("Average yon, hindi bill.", "Pwede bang magbayad ang gustong tumulong?",
               "Tuwing ikalawang Lunes ng Mayo ang eleksyon, ayon sa Article 6, Section 8.",
               "Babayaran mo ba yon?"):
        assert problems(ok) == [], (ok, problems(ok))
    assert _says("Bayaran mo ba yon?", "Babayaran")
    ed = _brief(monkeypatch, tmp_path, "narration_editor")
    assert '"iyon" (that) becomes "yon"' in ed and '"ikalawang Lunes ng\n   Mayo"' in ed


# ---------------------------------------------------------------- amounts keep their scale (debt Short, 2026-11-26)
RANGE = "₱42.3 billion hanggang ₱118.5 billion ang loss."


@pytest.mark.parametrize("line", [
    "Ayon sa D-O-F, ₱42.3 hanggang ₱118.5 billion ang economic loss.", "₱42.3-₱118.5 billion",
    "₱42.3\u2013118.5 billion", "₱42.3\u2212118.5 billion", "₱42.3 to ₱118.5B", "₱42.3 hanggang ₱118.5-billion",
    "mula ₱42.3 [S4] hanggang sa 118.5 billion", "₱42.3 [S4, S5] hanggang ₱118.5 bilyon",
    "₱42.3\nhanggang ₱118.5 billion", "₱42.3 ... hanggang ₱118.5 billion", "₱42.3 [pause] hanggang ₱118.5 billion",
    "*₱42.3* hanggang *₱118.5 billion*", "₱42.3 hanggang halos ₱118.5 billion", "₱42.3 hanggang mahigit ₱118.5 billion",
    "₱42.3 kada taon hanggang ₱118.5 billion", "₱42.3 patungong ₱118.5 billion", "P42.3 hanggang P118.5 billion",
    "Php 42.3 hanggang Php 118.5 bilyong piso", "US$5 to US$10 million", "$5 hanggang $10 million",
    "nasa pagitan ng ₱42.3 at ₱118.5 billion", "hanggang 118.5 billion, o ₱42.3 hanggang 118.5 billion ang loss",
    "₱42.3 hanggang 118.5 billion na pondo", "₱42.3 hanggang 118.5 billion economic loss",
    "₱42.3 hanggang 118.5 billion posibleng nawala", "₱42.3 noong 2023 hanggang ₱118.5 billion",
    "mula ₱42.3, umabot sa ₱118.5 billion", "₱42.3 to ₱118.5 B", "₱42.3 to ₱118.5bn", "₱42.3 to 118.5B",
    "₱1,200 hanggang ₱1,500 billion", "₱500 hanggang ₱1 million",       # can be right: the dossier decides
])
def test_half_scaled_range_is_found(line):
    assert len(range_problems(line)) == 1
    assert not any("no scale word" in p for p in problems(line))     # never sent to the language-only retry


@pytest.mark.parametrize("line", [
    RANGE, "₱42.3B TO ₱118.5B", "₱42.3 billion-₱118.5 billion", "₱42.3-billion to ₱118.5-billion",
    "₱500 hanggang ₱1,000", "hanggang ₱118.5 billion ang posibleng nawala", "₱500 million hanggang ₱1 billion",
    "₱170,598 ang share, at ₱19.66 trillion ang utang", "20 to 3 ang boto", "mula January hanggang July 2026",
    "Nagbayad siya ng ₱500 at ₱1 million ang multa.", "₱500 to 3 million families",
    "₱500 hanggang 3 million na pamilya", "₱500 to 2 million mga botante",
    "₱5,000, hanggang 2 million beneficiaries", "between ₱500 and 3 million voters", "₱500 to 10 m",
    "₱500,000 hanggang ₱1 million ang multa", "₱42,300,000,000 hanggang ₱118.5 billion",
])
def test_good_amounts_pass(line):
    assert range_problems(line) == []


def test_code_never_adds_a_scale():
    assert spoken("₱500 hanggang ₱1 million") == "five hundred pesos hanggang one million pesos"


@pytest.mark.parametrize("checked,edited", [
    (RANGE, "₱42.3 hanggang ₱118.5 billion ang loss."), (RANGE, "₱42.3 hanggang ₱118.5 ang loss."),
    (RANGE, "₱42.3 billion hanggang ₱118.5 ang loss."), (RANGE, "₱118.5 billion ang loss."),
    ("₱19.66 trillion ang utang.", "₱19.66 ang utang."), ("₱19.66 trillion ang utang.", "₱19.66 billion ang utang."),
    ("₱500 hanggang ₱1 million.", "₱500 million hanggang ₱1 million."),
    ("₱500 hanggang ₱1 million, ₱2 billion hanggang ₱3 billion.",
     "₱500 million hanggang ₱1 million, ₱2 hanggang ₱3 billion."),
    ("₱42.3 billion noong 2023 hanggang ₱118.5 billion.", "₱42.3 noong 2023 hanggang ₱118.5 billion."),
    ("₱5 million at ₱6 billion.", "₱5 billion at ₱6 million."),
    ("₱5.5 billion", "five point five pesos"), ("₱500", "five hundred million pesos"),
    ("five point five billion pesos", "five point five pesos"),
    ("₱0.5 million", "₱0.5"), ("₱800,000 hanggang ₱1.2 million", "₱800 million hanggang ₱1.2 million"),
    ("₱500,000", "₱500 million"), ("₱500,000", "₱500"), ("₱500", "₱500,000"), ("₱170,598", "₱170"),
    ("500 pamilya", "500 million pamilya"), ("500 pamilya", "500 thousand pamilya"),
    ("₱42.3 B", "₱42.3 million"), ("₱42.3bn", "₱42.3"),
    ("5 pesos", "5 million pesos"), ("₱500 libo", "₱500"), ("₱5K", "₱5"), ("₱20k", "₱20"), ("₱5", "₱6"),
    ("500 pesos", "50 pesos"), ("five hundred pesos", "fifty pesos"),
])
def test_changed_amount_is_found(checked, edited):
    assert amount_changes([checked], [edited])


@pytest.mark.parametrize("checked,edited", [
    ("₱19.66 trilyon", "₱19.66 trillion"), ("₱500 hanggang ₱1 milyon", "₱500 hanggang ₱1 million"),
    ("P500 hanggang P1 million", "₱500 hanggang ₱1 million"), ("₱1,000,000", "₱1 million"), ("₱42.3B", "₱42.3 billion"),
    ("₱42.3-billion", "₱42.3 billion"), ("limang daang piso", "₱500"), ("limang bilyong piso", "₱5 billion"),
    ("₱5.5 billion noong 2026", "five point five billion pesos noong twenty twenty-six"),
    ("₱1,500 billion", "one thousand five hundred billion pesos"), ("₱42.3 [S4] billion", "₱42.3 billion [S4]"),
    ("Article 1, isang milyong Pilipino", "Article 1, 1 million Pilipino"),
    ("Section 5: limang bilyong piso", "Section 5: ₱5 billion"), ("₱42.3 B", "₱42.3 billion"),
    ("5 pesos", "limang pesos"), ("1 peso", "isang peso"), ("five pesos", "limang pesos"),
    ("10 dollars", "sampung dollars"), ("₱500 libo", "₱500,000"), ("500 libong piso", "₱500,000"),
    ("₱5K", "₱5,000"), ("₱20k", "₱20,000"),
    ("₱42.3bn", "₱42.3 billion"), ("Section 3-B", "Section 3 B"),
    ("₱118.5 billion", "one hundred and eighteen point five billion pesos"),
    ("₱3.25 million", "three point twenty-five million pesos"), ("₱3.25 million", "three point two five million pesos"),
    ("₱170,598", "one hundred seventy thousand five hundred ninety-eight pesos"),
    ("₱170,598, 7 buwan, 1 chief justice", "₱170,598, pitong buwan, isang chief justice"),
])
def test_same_amount_spelled_another_way_passes(checked, edited):
    assert amount_changes([checked], [edited]) == []


def test_an_amount_may_move_between_scenes():
    assert amount_changes(["Ang loss ay ₱42.3", "billion hanggang ₱118.5 billion."],
                          ["Ang loss ay ₱42.3 billion", "hanggang ₱118.5 billion."]) == []


def test_glued_scale_is_a_spelling_fix():
    assert "pesosB" in spoken("₱42.3B")
    for bad in ("₱42.3B", "₱42.3-billion", "₱42.3 B", "₱42.3bn", "₱5K", "₱20k"):
        assert any("separate word" in p for p in problems(bad))
    assert problems("₱42.3 billion ang budget.") == []


def test_fact_checker_gets_the_ranges_with_the_dossier(monkeypatch):
    from tfs.models import FactCheck
    half = _script("Okay ito.", "₱42.3 hanggang ₱118.5 billion ang loss. [S1]")
    reply = FactCheck(verdict="pass", script=half, issues=[], names_living_person_with_allegation=False,
                      on_screen_hook_text="HOW MUCH?")
    writers, calls = _fake_editor(monkeypatch, [reply] * 3)
    writers.fact_check(half, "DOF: ₱42.3 billion to ₱118.5 billion", "vertical")
    assert "Money ranges to settle" in calls[0][1] and "- scene 2:" in calls[0][1]
    assert "DOF: ₱42.3 billion to ₱118.5 billion" in calls[0][1]
    writers.fact_check(half, "x", "carousel")
    writers.fact_check(_script(RANGE), "x", "vertical")
    assert "Money ranges" not in calls[1][1] + calls[2][1]


def test_edit_that_changes_an_amount_gets_one_more_try(monkeypatch):
    checked, bad = _script(RANGE, "Okay ito."), _script("₱42.3 hanggang ₱118.5 billion ang loss.", "Okay na ito.")
    good = _script(RANGE, "Okay na ito.")
    writers, calls = _fake_editor(monkeypatch, [bad, good])
    assert writers.narration_edit(checked) == good and len(calls) == 2
    assert RANGE in calls[1][1] and "₱42.3 billion" in calls[1][1].split("# Your last edit")[1]


def test_two_unsafe_edits_use_the_whole_checked_script(monkeypatch, caplog):
    # the first amount moved into the next scene and lost its scale: mixing scenes would drop it altogether
    checked = _script("Ang loss ay ₱42.3 billion", "hanggang ₱118.5 billion, ayon sa DOF.")
    bad = _script("Ang loss ay", "₱42.3 hanggang ₱118.5 billion, ayon sa DOF.")
    for second in (bad, _script("Ang loss.")):
        writers, calls = _fake_editor(monkeypatch, [bad, second])
        caplog.clear()
        with caplog.at_level("WARNING"):
            assert writers.narration_edit(checked) == checked and len(calls) == 2
        assert "using the fact-checked script" in caplog.text


def test_second_edit_errors(monkeypatch):
    from tfs.agents import writers
    checked, bad = _script(RANGE), _script("₱42.3 hanggang ₱118.5 billion ang loss.")
    for error in (RuntimeError("bad json"), writers.llm.UsageLimitError("limit")):
        calls = []

        def structured(agent, prompt, model):
            calls.append(agent)
            if len(calls) == 2:
                raise error
            return bad
        monkeypatch.setattr(writers.llm, "structured", structured)
        if isinstance(error, writers.llm.UsageLimitError):
            with pytest.raises(writers.llm.UsageLimitError):         # the piece waits; nothing unsafe is cached
                writers.narration_edit(checked)
        else:
            assert writers.narration_edit(checked) == checked


def test_taglish_retry_may_not_change_an_amount(monkeypatch):
    first = _script("Bayaran mo ba yon? ₱42.3 billion hanggang ₱118.5 billion.")
    retry = _script("Babayaran mo ba yon? ₱42.3 billion hanggang ₱118.5.")
    writers, calls = _fake_editor(monkeypatch, [first, retry])
    assert writers.narration_edit(first) == first and len(calls) == 2


def _piece(monkeypatch, tmp_path, *texts, audio=None):
    import json

    from tfs import pipeline
    monkeypatch.setattr(pipeline, "item_dir", lambda i: tmp_path)
    script = _script(*texts)
    (tmp_path / "narration.json").write_text(script.model_dump_json(), encoding="utf-8")
    if audio:
        (tmp_path / "qa_fixes.json").write_text(json.dumps({"audio": audio}), encoding="utf-8")
    return pipeline, script


def _proofread(pipeline, d, redo):
    from tfs.models import ReviewReport
    report = ReviewReport.model_construct(redo_images={}, redo_audio=redo)
    pipeline._save_fixes(d, report)


def test_proofreader_respelling_may_not_change_an_amount(monkeypatch, tmp_path):
    pipeline, script = _piece(monkeypatch, tmp_path, RANGE, "₱5.5 billion ang budget ng DPWH.", "Okay.",
                              audio={"2": "₱5.5 billion ang budget ng D-P-W-H."})
    _proofread(pipeline, tmp_path, {"1": "₱42.3 hanggang ₱118.5 billion ang loss.",
                                    "2": "five point five pesos ang budget ng D-P-W-H.", "3": ""})
    assert [s.text for s in pipeline._voiced(script, tmp_path)] == [
        RANGE, "₱5.5 billion ang budget ng D-P-W-H.", "Okay."]            # the earlier good respelling stays
    _proofread(pipeline, tmp_path, {"2": "five point five billion pesos ang budget ng D-P-W-H."})
    assert pipeline._voiced(script, tmp_path)[1].text == "five point five billion pesos ang budget ng D-P-W-H."
    assert pipeline._amounts_to_check({"id": "x"}) == []


def test_small_peso_edit_that_the_lint_asks_for_is_kept(monkeypatch):
    checked = _script("Dagdag na 5 pesos sa pamasahe, ayon sa DOTR.")
    edited = _script("Dagdag na limang pesos sa pamasahe, ayon sa D-O-T-R.")
    assert any("limang pesos" in p for p in problems(checked.scenes[0].text))
    writers, calls = _fake_editor(monkeypatch, [edited])
    assert writers.narration_edit(checked) == edited and len(calls) == 1


def test_unreadable_script_only_skips_the_respelling(monkeypatch, tmp_path):
    pipeline, _ = _piece(monkeypatch, tmp_path, RANGE)
    for text in ("", "not json", "[]"):
        (tmp_path / "narration.json").write_text(text, encoding="utf-8")
        assert pipeline._safe_respellings(tmp_path, {"1": "x"}) == {}


def test_owner_correction_of_an_amount_is_always_voiced(monkeypatch, tmp_path):
    """`tfs names apply` writes to the same file: the owner's text wins, and the Proofreader may not undo it."""
    from tfs import name_fix
    pipeline, script = _piece(monkeypatch, tmp_path, "₱42.3 hanggang ₱118.5 billion ang loss.",
                              "₱19.66 billion ang utang.")
    monkeypatch.setattr(name_fix, "item_dir", lambda i: tmp_path)
    monkeypatch.setattr(name_fix.db, "get_item", lambda i: {"id": i})
    monkeypatch.setattr(name_fix, "_drop", lambda paths: None)
    monkeypatch.setattr(name_fix, "requeue", lambda item, what: what)
    name_fix.apply("x", 1, RANGE)
    name_fix.apply("x", 2, "₱19.66 trillion ang utang.")
    want = [RANGE, "₱19.66 trillion ang utang."]
    assert [s.text for s in pipeline._voiced(script, tmp_path)] == want
    assert pipeline._amounts_to_check({"id": "x"}) == []
    _proofread(pipeline, tmp_path, {"1": "₱42.3 hanggang ₱118.5 billion ang loss.", "2": "₱19.66 billion ang utang."})
    assert [s.text for s in pipeline._voiced(script, tmp_path)] == want


def test_hold_line_survives_long_names_and_notes(monkeypatch, tmp_path):
    pipeline, _ = _piece(monkeypatch, tmp_path, "Okay.")
    sent = []
    monkeypatch.setattr(pipeline, "media", lambda p: p)
    monkeypatch.setattr(pipeline.notify, "send_video", lambda m, c: sent.append(c[:1024]))
    slots = {p: "2026-11-30T20:30:00+08:00" for p in ("youtube_shorts", "facebook_reel", "instagram_reel", "tiktok")}
    pipeline._notify_ready({"id": "x", "kind": "vertical", "data": {
        "title": "T" * 100, "platforms": slots, "video": "v.mp4", "names_flagged": ["N" * 400],
        "qa": {"summary": "S" * 600, "warnings": ["voice " + "w" * 200] * 3}}})
    assert sent[0].count("hold → item x") == 1 and "Names read differently" in sent[0]
    assert "Amounts missing" not in sent[0]


def test_ready_message_keeps_the_amount_warning(monkeypatch, tmp_path):
    pipeline, _ = _piece(monkeypatch, tmp_path, "Okay.", "₱42.3 hanggang ₱118.5 billion")
    assert pipeline._amounts_to_check({"id": "x"}) == ['scene 2 "₱42.3 hanggang ₱118.5 billion"']
    sent = []
    monkeypatch.setattr(pipeline, "media", lambda p: p)
    monkeypatch.setattr(pipeline.notify, "send_video", lambda m, c: sent.append(c[:1024]))
    slots = {p: "2026-11-30T20:30:00+08:00" for p in ("youtube_shorts", "facebook_reel", "instagram_reel", "tiktok")}
    pipeline._notify_ready({"id": "x", "kind": "vertical", "data": {
        "title": "T" * 100, "platforms": slots, "video": "v.mp4", "names_flagged": ["N" * 400],
        "qa": {"summary": "S" * 600, "warnings": ["voice " + "w" * 200] * 3}}})
    for part in ("Amounts missing a scale word", "scene 2", "hold → item x", "Names read differently"):
        assert part in sent[0], part
    (tmp_path / "narration.json").write_text("not json", encoding="utf-8")
    assert pipeline._amounts_to_check({"id": "x"}) == []


def test_briefs_ask_for_both_scales():
    for name in ("scriptwriter", "fact_checker", "narration_editor"):
        text = (config.ROOT / "prompts" / "v2" / f"{name}.md").read_text(encoding="utf-8")
        assert "₱42.3 billion hanggang ₱118.5 billion" in re.sub(r"\s+", " ", text), name
    assert "stays worth exactly" in (config.ROOT / "prompts" / "v2" / "audio_qa.md").read_text(encoding="utf-8")
