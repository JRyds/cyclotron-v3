"""Check a draft reply to JP against his rules before it is sent. Exit code 1 means do not send.

Usage: python check_reply.py draft.md asks.txt

asks.txt has one line per thing JP asked for in his message, written as:
    ask: <what he asked> | answered: <where in the draft it is answered>
and, if the draft recommends anything, one or more lines:
    checked: <what was verified against code or facts before recommending>
"""

import re
import sys
from pathlib import Path

MAX_WORDS = 350
OPENING_VALIDATION = re.compile(r"^\s*(great|good|excellent|fair) (question|point)", re.IGNORECASE)
FILLER = ("leverage", "robust", "seamless", "game-changer", "deep dive", "at the end of the day", "moving forward")
QUOTE_CHARS = ('"', "“", "”")


def strip_code(text: str) -> str:
    """Remove code blocks and inline code, where quotes and symbols are allowed."""
    text = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    return re.sub(r"`[^`]*`", "", text)


def check(draft: str, asks: str) -> list[str]:
    """Return every rule the draft breaks."""
    failures: list[str] = []
    prose = strip_code(draft)

    ask_lines = [line for line in asks.splitlines() if line.strip().lower().startswith("ask:")]
    if not ask_lines:
        failures.append("No asks listed: every part of JP's message must be listed so none is skipped.")
    for line in ask_lines:
        answered = line.split("| answered:", 1)[1].strip() if "| answered:" in line else ""
        if not answered:
            failures.append(f"Not answered: {line.strip()}")

    if "recommend" in prose.lower():
        checked = [line for line in asks.splitlines() if line.strip().lower().startswith("checked:")]
        if not checked or not all(line.split(":", 1)[1].strip() for line in checked):
            failures.append("A recommendation is made but nothing is listed as checked against code or facts.")

    if any(ch in prose for ch in QUOTE_CHARS):
        failures.append("Quotation marks used outside code.")

    first_line = next((line for line in prose.splitlines() if line.strip()), "")
    if OPENING_VALIDATION.search(first_line):
        failures.append("Opens by validating the question.")

    for word in FILLER:
        if word in prose.lower():
            failures.append(f"Filler word: {word}")

    for line in prose.splitlines():
        stripped = line.strip()
        if not stripped.endswith("?"):
            continue
        numbered = re.match(r"^\d+\.\s", stripped)
        if not numbered:
            failures.append(f"Question not in a numbered list: {stripped}")
        elif "recommend" not in stripped.lower():
            failures.append(f"Numbered question without a recommendation in it: {stripped}")

    words = len(prose.split())
    if words > MAX_WORDS:
        failures.append(f"Too long: {words} words (max {MAX_WORDS}).")

    return failures


def main() -> int:
    """Run the checks and print a pass/fail result."""
    draft = Path(sys.argv[1]).read_text(encoding="utf-8")
    asks = Path(sys.argv[2]).read_text(encoding="utf-8")
    failures = check(draft, asks)
    if failures:
        print("FAIL - do not send:")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
