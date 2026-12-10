"""The reply check passes a good reply and catches every way the review got a bad one through."""

from pathlib import Path

import pytest

from tools.reply_check.check_reply import check, main

DRAFT = "Piece 1 is built and all checks pass.\n\n1. Start piece 2? I recommend yes, nothing is open.\n"
ASKS = "ask: build piece 1 | answered: Piece 1 is built\nchecked: test run output\n"
ANSWERED = "ask: status | answered: this phrase is here\n"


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


CHECKED = ANSWERED + "checked: core/db.py read\n"
AUDIT_FAULTS = {
    "validation in sentence two": ("this phrase is here. Great question, you are right!", ANSWERED, "validating"),
    "well spotted": ("Well spotted! this phrase is here.", ANSWERED, "validating"),
    "makes total sense": ("Makes total sense. this phrase is here.", ANSWERED, "validating"),
    "asks JP for the recommendation": ("this phrase is here.\n1. Which do you recommend?", CHECKED, "without a rec"),
    "says it has none": ("this phrase is here.\n1. A or B? I have no recommendation.", CHECKED, "without a rec"),
    "question on a heading": ("this phrase is here.\n# Shall I delete it?", ANSWERED, "not in a numbered list"),
    "numbered indirect question": ("this phrase is here.\n1. Let me know if you want A.", ANSWERED, "without a rec"),
    "tell me whether": ("this phrase is here. Tell me whether you want A.", ANSWERED, "Indirect question"),
    "we should, unchecked": ("this phrase is here. We should use B.", ANSWERED, "nothing is listed as checked"),
    "empty ask": ("this phrase is here.", "ask: | answered: this phrase is here", "Ask is empty"),
    "one-letter checked": ("this phrase is here. I recommend A.", ANSWERED + "checked: x\n", "too vague"),
    "flattery in inline code": ("this phrase is here. `Great question! fine`", ANSWERED, "validating"),
    "filler in a code block": ("this phrase is here.\n```\nleverage it\n```", ANSWERED, "Filler"),
    "utilise": ("this phrase is here. We utilise it.", ANSWERED, "Filler"),
    "deep-dive": ("this phrase is here. A deep-dive.", ANSWERED, "Filler"),
    "game changer": ("this phrase is here. A game changer.", ANSWERED, "Filler"),
    "one-letter quote": ("this phrase is here. Use 'a' here.", ANSWERED, "Quotation marks"),
    "quote over two lines": ("this phrase is here. He wrote 'hello\nworld' then.", ANSWERED, "Quotation marks"),
    "flattery split by bold": ("this phrase is here. **Great** question!", ANSWERED, "validating"),
    "I advise, unchecked": ("this phrase is here.\n1. Drop it? I advise keeping it.", ANSWERED, "checked"),
    "dot in a file name in the question": (
        "this phrase is here.\n1. Do I recommend editing core/db.py?",
        CHECKED,
        "without a rec",
    ),  # fmt: skip
    "one-word code reason": (
        "this phrase is here.\n```\n" + "x\n" * 12 + "```",
        ANSWERED + "code: x\n",
        "lines of code",
    ),
    "prose on a fence line": (
        "this phrase is here.\n```Shall I drop everything now with all of this?```",
        ANSWERED,
        "Inline",
    ),
    "fixed without proof": ("this phrase is here. The bug is fixed.", ANSWERED, "no proof"),
    "fixed with vague proof": ("this phrase is here. It is repaired.", ANSWERED + "proof: trust me\n", "no proof"),
    "proof that failed": (
        "this phrase is here. The bug is fixed.",
        ANSWERED + "proof: check_8.py crashed badly\n",
        "no proof",
    ),
    "answer of little words": ("the build is done.", "ask: status | answered: the build is", "Not answered"),
}
AUDIT_GOOD = {
    "curly apostrophe copied to asks": ("It’s ready to ship now.", "ask: status | answered: It’s ready to ship"),
    "code block with a language tag": ("this phrase is here.\n```python\n" + "a = 1\n" * 6 + "```", ANSWERED),
    "I suggest in a numbered item": ("this phrase is here.\n1. Keep it? I suggest keeping it.", CHECKED),
    "recommendation on the next line": ("this phrase is here.\n1. Keep it?\n   I recommend keeping it.", CHECKED),
    "I'd recommend": ("this phrase is here.\n1. Keep it? I'd recommend keeping it.", CHECKED),
    "curly decade and possessive": (
        "this phrase is here. In the \u201990s the riders\u2019 bikes were heavy.",
        ANSWERED,
    ),
    "fixed with proof": ("this phrase is here. The bug is fixed.", ANSWERED + "proof: check_7 exit 0, 0 bypasses\n"),
    "file name in inline code": ("this phrase is here. See `robust.py` now.", ANSWERED),
    "decade and plural possessive": ("this phrase is here. In the '90s the riders' bikes were heavy.", ANSWERED),
}


@pytest.mark.parametrize("case", sorted(AUDIT_FAULTS))
def test_each_way_round_from_the_audit_is_caught(case: str) -> None:
    draft, asks, expected = AUDIT_FAULTS[case]
    assert any(expected in f for f in check(draft, asks)), check(draft, asks)


@pytest.mark.parametrize("case", sorted(AUDIT_GOOD))
def test_ordinary_replies_from_the_audit_pass(case: str) -> None:
    assert check(*AUDIT_GOOD[case]) == []


def test_question_marks_are_not_doubled_in_the_message() -> None:
    assert "Question not in a numbered list: Shall I start?" in check("this phrase is here. Shall I start?", ANSWERED)


def test_command_line_exit_codes(tmp_path: Path, capsys, monkeypatch) -> None:
    (tmp_path / "d.md").write_text("this phrase is here.", encoding="utf-8")
    (tmp_path / "a.txt").write_text(ANSWERED, encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["check_reply", str(tmp_path / "d.md"), str(tmp_path / "a.txt")])
    assert main() == 0 and "PASS" in capsys.readouterr().out
    (tmp_path / "d.md").write_text("Great question. this phrase is here.", encoding="utf-8")
    assert main() == 1 and "FAIL - do not send" in capsys.readouterr().out
