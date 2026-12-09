"""The reply check passes a good reply and catches each rule a bad reply breaks."""

from tools.reply_check.check_reply import check

GOOD_ASKS = "ask: build v3 | answered: paragraph 1\nchecked: build order against old imports\n"


def test_good_reply_passes() -> None:
    draft = "Piece 1 is built.\n\n1. Start piece 2? I recommend yes, it has no open questions.\n"
    assert check(draft, GOOD_ASKS) == []


def test_each_broken_rule_is_caught() -> None:
    cases = {
        "Not answered": ("Fine.", "ask: build v3 | answered:"),
        "No asks listed": ("Fine.", ""),
        "nothing is listed as checked": ("I recommend this.", "ask: x | answered: y"),
        "Quotation marks": ('He said "no".', "ask: x | answered: y"),
        "validating": ("Great question. Fine.", "ask: x | answered: y"),
        "Filler": ("We leverage it.", "ask: x | answered: y"),
        "not in a numbered list": ("Shall I start?", "ask: x | answered: y"),
        "without a recommendation": ("1. Shall I start?", "ask: x | answered: y"),
        "Too long": ("word " * 400, "ask: x | answered: y"),
    }
    for expected, (draft, asks) in cases.items():
        failures = check(draft, asks)
        assert any(expected in f for f in failures), f"{expected!r} not caught: {failures}"
