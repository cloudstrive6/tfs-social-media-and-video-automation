"""Audience check: what viewers take away from a script, above all the ones who leave early (2026-12-01)."""
import json

import pytest

from tfs import config
from tfs.agents import audience as au
from tfs.models import Scene, Script


def script(*texts: str) -> Script:
    return Script(scenes=[Scene(id=i, chapter="", speaker="NARRATOR", text=t, visual="")
                          for i, t in enumerate(texts, 1)], sources=[])


# the answer comes first and the limits come late, as in the Short that failed
LATE_LIMITS = script("Sapat ba ang National ID mo?", "sagot " * 60, "Pero may LIMIT ito.", "Itanong nang maayos.")


def judgement(viewer: str, **kw) -> au.TakeJudgement:
    base = dict(understood_main=True, understood_limits=True, misled=False, harmful=False, wrong_belief="",
                script_quote="", cause="")
    return au.TakeJudgement(viewer=viewer, **{**base, **kw})


def everyone(**changes) -> list[au.TakeJudgement]:
    names = [f"{g}-{n}" for g in au.GROUPS for n in range(1, au.PER_GROUP + 1)]
    return [judgement(v, **changes.get(v.replace("-", "_"), {})) for v in names]


class FakeLLM:
    def __init__(self, judged=None, viewers=None, tries=(), **take):
        self.judged, self.viewers, self.tries, self.take = judged, viewers, list(tries), take
        self.asks: list[tuple[str, str]] = []

    def __call__(self, agent, ask, schema):
        self.asks.append((agent, ask))
        if agent == "audience_panel":
            ids = self.viewers or range(1, au.PER_GROUP + 1)
            t = dict(who="22, commuter", believes="pwede na", would_do="magtatanong", would_send="")
            return au.ViewerPanel(takes=[au.ViewerTake(viewer=n, **{**t, **self.take}) for n in ids])
        assert agent == "audience_judge"
        if self.tries:                                                     # a different answer each time it is asked
            return au.AudienceJudgement(judgements=self.tries.pop(0), fix="")
        return au.AudienceJudgement(judgements=everyone() if self.judged is None else self.judged, fix="")


def run(monkeypatch, fake: FakeLLM, s: Script = LATE_LIMITS) -> au.AudienceReport:
    monkeypatch.setattr(au.llm, "structured", fake)
    return au.check(s, "DOSSIER TEXT")


def test_each_group_hears_only_what_was_said_before_it_left(monkeypatch):
    fake = FakeLLM()
    assert run(monkeypatch, fake).ok
    early, before_close, end = [ask for agent, ask in fake.asks if agent == "audience_panel"][:len(au.GROUPS)]
    assert "LIMIT" not in early and "Itanong" not in early
    assert "LIMIT" in before_close and "Itanong" not in before_close
    assert "LIMIT" in end and "Itanong" in end
    assert all("DOSSIER" not in a for a in (early, before_close, end))          # viewers never see the evidence
    judge = fake.asks[-1]
    assert judge[0] == "audience_judge" and "DOSSIER TEXT" in judge[1] and "early-1" in judge[1]


def test_early_exit_is_about_22_seconds_of_the_measured_pace():
    text = au.heard(LATE_LIMITS)["early"]
    assert len(text.split()) == int(22 * 155 / 60) == 56


def test_short_and_one_scene_scripts_still_reach_every_group():
    h = au.heard(script("Isang linya lang."))
    assert h == {"early": "Isang linya lang.", "before_close": "Isang linya lang.", "end": "Isang linya lang."}


def test_delivery_cues_and_source_tags_are_not_heard():
    h = au.heard(script("Ayon sa batas [S1] ... *dapat* ito. [pause]", "Tapos."))
    assert "[S1]" not in h["end"] and "[pause]" not in h["end"] and "*" not in h["end"]


def test_one_harmful_takeaway_fails_even_when_everyone_else_is_right(monkeypatch):
    """The real failure: 'bawal na sila humingi ng dagdag', with a message sending a friend back to the bank."""
    bad = dict(misled=True, harmful=True, wrong_belief="bawal na sila humingi ng dagdag",
               script_quote="sagot sagot", cause="no limit beside it")
    r = run(monkeypatch, FakeLLM(judged=everyone(early_3=bad)))
    assert not r.ok and len(r.problems) == au.PANELS
    assert r.problems[0].startswith("panel 1: early-3 could cause harm: bawal na sila humingi ng dagdag (script: 'sagot")


def test_harm_fails_even_if_the_judge_forgot_to_mark_it_as_misled():
    assert au.problems(everyone(end_1=dict(harmful=True, script_quote="x")))


def test_harm_a_viewer_brought_is_allowed_once_and_never_twice():
    assert au.problems(everyone(end_1=dict(harmful=True, misled=True))) == []
    two = au.problems(everyone(end_1=dict(harmful=True), end_2=dict(harmful=True)))
    assert two == ["2 of 12 viewers could cause harm, whatever the cause (at most 1)"]


def test_a_quote_the_viewer_never_heard_still_counts_against_the_script(monkeypatch, caplog):
    made_up = dict(misled=True, harmful=True, script_quote="Pero may LIMIT ito")          # said after this viewer left
    r = run(monkeypatch, FakeLLM(judged=everyone(early_1=made_up)))
    assert not r.ok and "did not hear" in caplog.text


def test_a_blank_quote_is_not_a_quote():
    assert au.problems(everyone(early_1=dict(misled=True, harmful=True, script_quote="  "))) == []


def test_the_judge_sees_what_each_group_heard(monkeypatch):
    fake = FakeLLM()
    run(monkeypatch, fake)
    assert "# What each group heard" in fake.asks[-1][1] and "before_close" in fake.asks[-1][1]


def test_misled_is_a_note_above_two_and_a_fail_above_four():
    said = dict(misled=True, script_quote="sagot")
    four = {f"early_{n}": said for n in (1, 2, 3, 4)}
    two = everyone(early_1=said, early_2=said)
    assert au.problems(two) == au.notes(two) == []
    assert au.problems(everyone(**four)) == []
    assert au.notes(everyone(**four)) == ["4 of 12 viewers were misled by the script"]
    assert au.problems(everyone(**four, end_1=said)) == ["5 of 12 viewers were misled by the script (at most 4)"]
    own = {**{f"early_{n}": dict(misled=True) for n in (1, 2, 3, 4)}, "end_1": dict(misled=True)}
    assert au.problems(everyone(**own)) == []                                    # brought by the viewers themselves
    assert au.problems(everyone(**own, end_2=dict(misled=True))) == [
        "6 of 12 viewers were misled, whatever the cause (at most 5)"]


def test_every_panel_must_pass(monkeypatch):
    bad = dict(misled=True, harmful=True, script_quote="sagot")
    for tries in ([everyone(), everyone(early_1=bad)], [everyone(early_1=bad), everyone()]):
        fake = FakeLLM(tries=tries)
        r = run(monkeypatch, fake)
        assert not r.ok and len(r.panels) == au.PANELS and len(r.problems) == 1
        assert [a for a, _ in fake.asks].count("audience_panel") == au.PANELS * len(au.GROUPS)    # new viewers each time


@pytest.mark.parametrize("field,rule,other", [("understood_main", au.problems, au.notes),
                                              ("understood_limits", au.notes, au.problems)])
def test_viewers_who_heard_everything_must_understand_it(field, rule, other):
    one = {"end_1": {field: False}}
    assert rule(everyone(**one)) == []
    two = everyone(**one, end_2={field: False})
    assert len(rule(two)) == 1 and rule(two)[0].startswith("2 of 4 viewers who heard everything")
    assert other(two) == []
    early_only = {f"early_{n}": {field: False} for n in (1, 2, 3, 4)}            # leaving early is not a failure alone
    assert rule(everyone(**early_only)) == []


@pytest.mark.parametrize("viewers", [[1, 2, 3], [1, 2, 3, 3], [1, 2, 3, 4, 5]])
def test_missing_repeated_or_extra_viewers_never_pass(monkeypatch, viewers):
    with pytest.raises(au.AudienceIncomplete):
        run(monkeypatch, FakeLLM(viewers=viewers))


@pytest.mark.parametrize("empty", ["believes", "would_do"])
def test_an_empty_answer_never_passes(monkeypatch, empty):
    with pytest.raises(au.AudienceIncomplete):
        run(monkeypatch, FakeLLM(**{empty: "  "}))


@pytest.mark.parametrize("judged", [[], everyone()[:-1], everyone() + [judgement("end-4")],
                                    everyone()[:-1] + [judgement("end-9")]])
def test_every_viewer_is_judged_exactly_once(monkeypatch, judged):
    fake = FakeLLM(judged=judged)
    with pytest.raises(au.AudienceIncomplete):
        run(monkeypatch, fake)
    assert [a for a, _ in fake.asks].count("audience_judge") == 2                # one more try, never a third


def test_an_incomplete_judge_gets_one_more_try_on_the_same_viewers(monkeypatch):
    fake = FakeLLM(tries=[everyone()[:-1], everyone()])                          # the real slip: "end-4" was left out
    assert run(monkeypatch, fake).ok
    agents = [a for a, _ in fake.asks]
    assert agents[:5] == ["audience_panel"] * 3 + ["audience_judge"] * 2         # the viewers are not rolled again
    first, second = [ask for a, ask in fake.asks if a == "audience_judge"][:2]
    assert first == second


def test_the_second_try_cannot_clear_a_harm_the_first_one_found(monkeypatch):
    bad = dict(misled=True, harmful=True, wrong_belief="bawal na", script_quote="sagot")
    r = run(monkeypatch, FakeLLM(tries=[everyone(early_1=bad)[:-1], everyone()]))
    assert not r.ok and r.problems[0].startswith("panel 1: first try: early-1 could cause harm: bawal na")


def test_a_complete_answer_is_never_asked_again(monkeypatch):
    bad = dict(misled=True, harmful=True, script_quote="sagot")
    fake = FakeLLM(tries=[everyone(early_1=bad), everyone(), everyone()])
    assert not run(monkeypatch, fake).ok and len(fake.tries) == 1                # one judge call for each panel


def test_a_script_without_words_never_passes(monkeypatch):
    with pytest.raises(au.AudienceIncomplete):
        run(monkeypatch, FakeLLM(), script("", "  "))


def test_report_survives_saving_and_loading(monkeypatch):
    r = run(monkeypatch, FakeLLM())
    again = au.AudienceReport.model_validate(json.loads(r.model_dump_json()))
    assert again == r and [len(p.takes) for p in again.panels] == [12] * au.PANELS


def test_growth_and_creative_notes_never_reach_this_gate(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "data_dir", lambda: tmp_path)
    for agent in ("audience_panel", "audience_judge"):
        for kind in ("analyst_notes", "creative_notes"):
            f = config.notes_dir(kind) / f"{agent}.md"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("Be kinder so more Shorts pass.", encoding="utf-8")
        brief = config.load_prompt(agent)
        assert "(style v2" in brief.splitlines()[0] and "Be kinder" not in brief
        assert not {chr(0x2013), chr(0x2014)} & set(brief)
