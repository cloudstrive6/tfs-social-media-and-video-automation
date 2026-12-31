from types import SimpleNamespace as NS

import pytest

from tfs import db, sample
from tfs.agents import city_topics, editor, trend_scout, writers
from tfs.models import Slate, SlateItem
from tfs.slots import Unit


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("TFS_DATA_DIR", str(tmp_path))


def test_leads_cover_all_routes_without_treating_every_flood_or_family_as_a_case():
    for title in (*city_topics.QUESTIONS, "DPWH flood control scandal", "Municipal graft",
                  "Provincial political clans", "Katiwalian sa barangay", "National government corruption",
                  "COA disallowance", "Audit observation", "Anti-dynasty law", "Korupsiyon",
                  "Dinastiyang pampulitika", "Katiwaliang lokal"):
        assert city_topics.relevant({"title": title}), title
    for title in ("Flood warning", "Family day", "Overpriced coffee", "Forbes Park price", "Class suspension"):
        assert not city_topics.relevant({"title": title})


def test_scout_ranks_the_new_desk_without_changing_general_scout(monkeypatch):
    monkeypatch.setattr(trend_scout, "collect", lambda: {})
    seen = []
    topics = [NS(momentum_score=i, model_dump=lambda x=t: {"title": x})
              for i, t in enumerate(["Flood control contracts", "School holidays"])]
    monkeypatch.setattr(trend_scout.llm, "structured", lambda a, p, s: seen.append(p) or NS(topics=topics))
    assert len(trend_scout.run(city=True)) == 1
    assert len(trend_scout.run()) == 2
    assert city_topics.DESK in seen[0] and city_topics.DESK not in seen[1]


@pytest.mark.parametrize("fresh", [False, True])
def test_editor_uses_relevant_leads_or_a_research_question(monkeypatch, fresh):
    db.add_topics([{"title": "Sports final", "momentum_score": 100}])
    if fresh:
        db.add_topics([{"title": "Flood control audit findings", "momentum_score": 35}])
    u = Unit("sample-vertical-42", "vertical", 0, {"youtube_shorts": editor.now()})

    def make(a, p, schema):
        assert "Sports final" not in p and city_topics.VERIFY in p
        assert ("Flood control audit findings" in p) == fresh
        return Slate(items=[SlateItem(slot_id=u.id, topic_id=2 if fresh else 0,
            working_title=city_topics.QUESTIONS[0], pillar="how_it_works",
            primary_keyword="flood control", brief="Compare award and delivery.", legal_risk="medium")])

    monkeypatch.setattr(editor.llm, "structured", make)
    assert editor.plan([u], city=True) == [u.id]
    item = db.get_item(u.id)
    assert item["data"]["accountability"] and item["data"]["legal_risk"] == "high"
    monkeypatch.setattr(writers.llm, "research", lambda a, p, **opts: p)
    assert city_topics.VERIFY in writers.research(item)


@pytest.mark.parametrize("mode,topic,desk", [
    ("city", "", True), ("city", "Forbes Park price", False),
    ("city", "Provincial political dynasties", True), ("scenes", "", False),
])
def test_sample_preserves_explicit_requests(monkeypatch, mode, topic, desk):
    monkeypatch.setenv("TFS_SAMPLE_FORMAT", mode)
    monkeypatch.setenv("TFS_SAMPLE_TOPIC", topic)
    calls = []
    monkeypatch.setattr(trend_scout, "run", lambda **kw: calls.append(kw.get("city", False)))
    monkeypatch.setattr(editor, "plan", lambda units, **kw: calls.append(kw.get("city", False)) or ["ok"])
    got = {}
    monkeypatch.setattr(db, "set_status", lambda *args, **kw: got.update(kw))
    monkeypatch.setattr(sample.pipeline, "produce", lambda _: pytest.fail("stop before production"))
    with pytest.raises(pytest.fail.Exception, match="stop before production"):
        sample._run("vertical")
    assert calls == ([desk] if topic else [desk, desk])
    assert got.get("owner_request", "") == topic
    assert "accountability" not in got  # stored by the editor before the sample status update


def test_unrelated_or_invented_selection_cannot_take_a_city_slot(monkeypatch):
    ask = "Political dynasties in city government"
    db.add_topics([{"title": ask}])
    u = Unit("sample-specific", "vertical", 0, {"youtube_shorts": editor.now()})
    choice = SlateItem(slot_id=u.id, topic_id=0, working_title="Flood control audit",
                       pillar="how_it_works", primary_keyword="flood control",
                       brief="Compare project status.", legal_risk="medium")
    monkeypatch.setattr(editor.llm, "structured", lambda *args: Slate(items=[choice]))
    assert not editor.plan([u], city=True, requested=ask)
    choice.topic_id = 1
    choice.working_title, choice.primary_keyword = "Sports news", "basketball"
    assert not editor.plan([u], city=True)
    choice.working_title = ask
    assert editor.plan([u], city=True, requested=ask) == [u.id]
    assert db.get_item(u.id)["data"]["accountability"]


def test_future_exclusive_city_route_keeps_carousels_on_general_slate(monkeypatch):
    monkeypatch.setattr(editor, "owner_queue", lambda: [])
    monkeypatch.setattr(editor, "channel", lambda: {"video": {"shorts_looks": ["city"]}, "pillars": {}})
    seen = []
    monkeypatch.setattr(editor.llm, "structured", lambda a,p,s: seen.append(p) or Slate(items=[]))
    units = [Unit("slot-" + k, k, 0, {"test": editor.now()}) for k in ("vertical", "carousel")]
    editor.plan(units, owner_topics=True)
    assert len(seen) == 2
    assert city_topics.DESK in seen[0] and "slot-carousel" not in seen[0]
    assert city_topics.DESK not in seen[1] and "slot-vertical" not in seen[1]


def test_accountability_timing_is_cumulative():
    from tfs.agents.writers import opening_timing
    def line(n, end="."):
        return " ".join(["word"] * n) + end
    assert not opening_timing([line(9), "[S10]", line(8, "?"), line(4), line(6), line(900)])
    rejected = opening_timing([line(8), line(12), line(7, "?"), line(15), line(24)])
    assert any("rule ends at word 66" in issue for issue in rejected)
    assert opening_timing([line(6), line(9, "?"), line(3), line(4)])
    assert opening_timing([line(6), line(8, "?"), line(6), line(4)])
    assert opening_timing([line(9), line(8, "?"), line(4), line(7)])
    assert opening_timing([line(7, " 100,000."), line(6, "?"), line(4), line(6)])
    assert opening_timing([line(8, " 2026."), line(6, "?"), line(4), line(6)])
    assert opening_timing([line(9)])
    assert opening_timing(["Question? Answer. Rule."])
    assert opening_timing(["Risk. Question? ... Rule."])
    assert not opening_timing(["Risk. Question? Hindi. Explanation. Rule."])
    assert opening_timing(["Risk. Question? Hindi. Explanation.", line(30)])


def test_accountability_research_rechecks_all_steps(monkeypatch):
    monkeypatch.setattr(writers, "_brief", lambda item: "project")
    monkeypatch.setattr(writers.llm, "research", lambda agent, text, **kw: text)
    item = {"kind": "vertical", "data": {"accountability": True}}
    for feedback in ("", "amendment"):
        brief = writers.research(item, feedback)
        assert "GPPB resolutions" in brief and "eligibility documents" in brief
        assert "ordinary versus emergency" in brief and "inspection and payment" in brief
    assert "GPPB resolutions" not in writers.research({"kind": "vertical", "data": {}})
