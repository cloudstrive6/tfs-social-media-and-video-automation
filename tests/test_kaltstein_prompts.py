"""The writer and retention prompts build Shorts on the owner's chosen script frameworks (2026-12-07)."""
from tfs import config


def test_writer_shorts_use_the_three_frameworks_in_beat_order():
    sw = config.load_prompt("scriptwriter")
    for beats in (("Pattern Interrupt", "Problem Setup", "Curiosity Bridge", "Value Delivery", "Reward", "Follow call"),
                  ("**Myth:**", "**Bust:**", "**Rule:**", "**Fix:**"),
                  ("Reversal Command Hook", "Common-Behaviour Callout", "Mechanism Reveal", "Reframe Payoff Close")):
        places = [sw.index(b) for b in beats]
        assert places == sorted(places)
    assert "re-hook" in sw and "70 to 90 spoken words" in sw
    assert "No calls to like or subscribe" not in sw and "No like, share or comment bait" in sw


def test_honesty_rules_outrank_the_framework():
    sw = config.load_prompt("scriptwriter")
    assert "a beat with no sourced fact to carry is cut, not invented" in sw
    assert "never rank one source over another" in sw
    assert "Never promise a secret, a trick or a" in sw
    assert "source said out loud" in sw and "## Structure: long-form" in sw      # sourcing and long-form are unchanged


def test_retention_editor_keeps_the_framework_and_the_loop():
    hm = config.load_prompt("hook_master")
    assert "first beat of the script's framework" in hm and "Keep the framework the" in hm
    assert "a re-hook in the middle" in hm and "the reward at the end" in hm
    assert "never like, share or comment bait" in hm
    assert "at most 28 characters" in hm and "Never sharpen a hedge" in hm           # the on-screen and hedge rules stay


def test_fairness_and_hedges_survive_the_frameworks():
    sw, hm = config.load_prompt("scriptwriter"), config.load_prompt("hook_master")
    assert "in its own scene whenever the dossier records more than one position" in sw     # both sides, not optional
    assert "marked as a belief" in sw and "never stated as fact" in sw and "never stated as fact" in hm
    assert "never your own judgement of which side is wrong" in sw
    assert sw.count("said out loud") >= 3 and "never a bare number" in sw


def test_the_retention_editor_cannot_cut_the_bridge_or_the_follow_line():
    hm = config.load_prompt("hook_master")
    assert "the Curiosity Bridge and the one follow line are exempt" in hm
    assert "the re-hook, in the middle, not at the end" in hm


def test_framework_examples_follow_the_spelling_rule():
    sw = config.load_prompt("scriptwriter")
    part = sw[sw.index("## Structure: Shorts"):sw.index("## Structure: long-form")]
    assert "'yong" not in part and "'yung" not in part and "70 to 90 spoken words, follow line included" in part
