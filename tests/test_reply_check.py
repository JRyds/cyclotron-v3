"""The reply check passes a good reply and catches every way the review got a bad one through."""

import pytest

from tools.reply_check.check_reply import check

DRAFT = "Piece 1 is built and all checks pass.\n\n1. Start piece 2? I recommend yes, nothing is open.\n"
ASKS = "ask: build piece 1 | answered: Piece 1 is built\nchecked: test run output\n"
ANSWERED = "ask: x | answered: this phrase is here\n"


def test_good_reply_passes() -> None:
    assert check(DRAFT, ASKS) == []


CASES = {
    "answer phrase not in draft": ("Fine.", "ask: build v3 | answered: yes", "Not answered"),
    "no asks": ("Fine.", "", "No asks listed"),
    "recommend unchecked": ("this phrase is here. I recommend this.", ANSWERED, "nothing is listed as checked"),
    "suggest unchecked": ("this phrase is here. I suggest doing it.", ANSWERED, "nothing is listed as checked"),
    "double quotes": ('this phrase is here. He said "no".', ANSWERED, "Quotation marks"),
    "single quotes": ("this phrase is here. He said 'no' then.", ANSWERED, "Quotation marks"),
    "curly single quotes": ("this phrase is here. He said ‘maybe’.", ANSWERED, "Quotation marks"),
    "guillemets": ("this phrase is here. He said «non».", ANSWERED, "Quotation marks"),
    "great question": ("Great question. this phrase is here.", ANSWERED, "validating"),
    "that's a great question": ("That's a great question. this phrase is here.", ANSWERED, "validating"),
    "great catch": ("Great catch, this phrase is here.", ANSWERED, "validating"),
    "filler": ("this phrase is here. We leverage it.", ANSWERED, "Filler"),
    "plain question": ("this phrase is here. Shall I start?", ANSWERED, "not in a numbered list"),
    "question then text": ("this phrase is here. Shall I start? Let me know.", ANSWERED, "not in a numbered list"),
    "bold question": ("this phrase is here. **Shall I start?**", ANSWERED, "not in a numbered list"),
    "bracketed question": ("this phrase is here. (Shall I start?)", ANSWERED, "not in a numbered list"),
    "numbered, no recommendation": ("this phrase is here.\n1. Shall I start?", ANSWERED, "without a recommendation"),
    "too long": ("this phrase is here. " + "word " * 400, ANSWERED, "Too long"),
    "hidden in a code block": (
        "this phrase is here.\n```\n" + "Great question! leverage\n" * 10 + "```",
        ANSWERED,
        "lines of code",
    ),
    "hidden in inline code": ("this phrase is here. `" + "word " * 20 + "`", ANSWERED, "Inline code too long"),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_each_way_round_is_caught(case: str) -> None:
    draft, asks, expected = CASES[case]
    failures = check(draft, asks)
    assert any(expected in f for f in failures), f"{expected!r} not caught: {failures}"
