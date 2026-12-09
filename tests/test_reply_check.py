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
    "you're right": ("You\u2019re absolutely right. this phrase is here.", ANSWERED, "validating"),
    "spot on": ("Spot on, this phrase is here.", ANSWERED, "validating"),
    "curly single quote pair": ("this phrase is here. \u2019no\u2019 then.", ANSWERED, "Quotation marks"),
    "quote in brackets": ("this phrase is here. ('not now')", ANSWERED, "Quotation marks"),
    "quote with apostrophe": ("this phrase is here. 'don't do it'", ANSWERED, "Quotation marks"),
    "corner brackets": ("this phrase is here. \u300cno\u300d", ANSWERED, "Quotation marks"),
    "full-width question mark": ("this phrase is here. Shall I start\uff1f", ANSWERED, "not in a numbered list"),
    "indirect question": ("this phrase is here. Let me know if you want it.", ANSWERED, "Indirect question"),
    "you should": ("this phrase is here. You should use B.", ANSWERED, "nothing is listed as checked"),
    "go with": ("this phrase is here. I\u2019d go with B.", ANSWERED, "nothing is listed as checked"),
    "utilize": ("this phrase is here. We utilize it.", ANSWERED, "Filler"),
    "answer only inside code": ("Fine.\n```\nthis phrase is here\n```", ANSWERED, "Not answered"),
    "code reason unlocks only 30 lines": (
        "this phrase is here.\n```\n" + "x\n" * 40 + "```",
        ANSWERED + "code: cmd\n",
        "lines of code",
    ),
}

NOT_FAULTS = {
    "url with query": "this phrase is here. See https://x.y/a?b=1",
    "question heading": "## What broke?\nthis phrase is here.",
    "inches": 'this phrase is here. 29" wheels',
    "rock n roll": "this phrase is here. rock 'n' roll",
    "suggest as plain verb": "this phrase is here. The logs suggest it failed.",
    "apostrophes": "this phrase is here. It's JP's app.",
}


@pytest.mark.parametrize("case", sorted(NOT_FAULTS))
def test_ordinary_writing_is_not_flagged(case: str) -> None:
    assert check(NOT_FAULTS[case], ANSWERED) == []


@pytest.mark.parametrize("case", sorted(CASES))
def test_each_way_round_is_caught(case: str) -> None:
    draft, asks, expected = CASES[case]
    failures = check(draft, asks)
    assert any(expected in f for f in failures), f"{expected!r} not caught: {failures}"
