"""On-screen hooks for vertical mixed must fit cut-paper letters."""
from tfs.agents.writers import HOOK_MAX_CHARS, hook_fit_problems


def test_long_hook_is_rejected_and_short_ones_pass():
    assert HOOK_MAX_CHARS == 28
    bad = hook_fit_problems("WHO GETS KASAMBAHAY 13TH-MONTH PAY, AND WHEN?")
    assert bad and "characters" in bad[0]
    assert hook_fit_problems("KASAMBAHAY BONUS DUE?") == []
    assert hook_fit_problems("WHO GETS THE BONUS?") == []
    assert "words" in hook_fit_problems("ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE")[0]
