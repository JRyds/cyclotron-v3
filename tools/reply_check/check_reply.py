"""Check a draft reply to JP against his rules before it is sent. Exit code 1 means do not send.

Usage: python -m tools.reply_check.check_reply draft.md asks.txt

asks.txt has one line per thing JP asked for in his message:
    ask: <what he asked> | answered: <a phrase copied exactly from the draft where it is answered>
and, if the draft recommends or suggests anything, one or more lines:
    checked: <what was verified against code or facts before recommending>
and, only if the reply needs more than a few lines of code (a command to paste, say):
    code: <why>
"""

import re
import sys
from pathlib import Path

MAX_WORDS = 350
MAX_CODE_LINES = 6
MAX_INLINE_CODE_WORDS = 8
OPENING_VALIDATION = re.compile(
    r"\b(great|good|excellent|fair|valid|smart|brilliant)\s+(question|point|catch|call|idea)\b"
    r"|\byou'?re (absolutely|totally|completely) right\b",
    re.IGNORECASE,
)
RECOMMENDS = re.compile(r"\b(recommend\w*|suggest\w*|my advice|i'd (go|pick|use|choose)|best option)\b", re.IGNORECASE)
FILLER = ("leverage", "robust", "seamless", "game-changer", "deep dive", "at the end of the day", "moving forward")
QUOTES = re.compile(r"[\"“”‘‚„«»]|(^|\s)'[^'\n]+'(?=[\s.,;:!?)]|$)")
QUESTION = re.compile(r"[^.?!\n]*\?")
MARKUP = re.compile(r"[*_()\[\]>#]")


def split_code(text: str) -> tuple[str, list[str], list[str]]:
    """Return the prose without code, the fenced code blocks, and the inline code spans."""
    blocks = re.findall(r"```.*?```", text, flags=re.DOTALL)
    prose = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    spans = re.findall(r"`[^`]*`", prose)
    return re.sub(r"`[^`]*`", "", prose), blocks, spans


def _ask_failures(draft: str, asks: str) -> list[str]:
    """Every part of JP's message must be listed with a phrase from the draft that answers it."""
    ask_lines = [line for line in asks.splitlines() if line.strip().lower().startswith("ask:")]
    if not ask_lines:
        return ["No asks listed: every part of JP's message must be listed so none is skipped."]
    failures = []
    for line in ask_lines:
        answered = line.split("| answered:", 1)[1].strip() if "| answered:" in line else ""
        if len(answered.split()) < 3 or answered not in draft:
            failures.append(f"Not answered (needs a phrase of 3+ words copied from the draft): {line.strip()}")
    return failures


def _code_failures(blocks: list[str], spans: list[str], asks: str) -> list[str]:
    """Code is allowed only in small amounts, so it can't be used to hide prose from the checks."""
    failures = []
    code_lines = sum(len(b.strip("`").strip().splitlines()) for b in blocks)
    if code_lines > MAX_CODE_LINES and not re.search(r"^code:\s*\S", asks, re.MULTILINE):
        failures.append(f"{code_lines} lines of code with no code: reason given.")
    failures += [f"Inline code too long: {s[:40]}" for s in spans if len(s.split()) > MAX_INLINE_CODE_WORDS]
    return failures


def _question_failures(prose: str) -> list[str]:
    """Every question sits in a numbered line that also holds a recommendation."""
    failures = []
    for line in prose.splitlines():
        plain = MARKUP.sub("", line).strip()
        if "?" not in plain:
            continue
        if not re.match(r"^\d+\.\s", plain):
            failures.extend(f"Question not in a numbered list: {q.strip()}?" for q in QUESTION.findall(plain))
        elif "recommend" not in plain.lower():
            failures.append(f"Numbered question without a recommendation in it: {plain}")
    return failures


def check(draft: str, asks: str) -> list[str]:
    """Return every rule the draft breaks."""
    prose, blocks, spans = split_code(draft)
    failures = _ask_failures(draft, asks) + _code_failures(blocks, spans, asks) + _question_failures(prose)
    if RECOMMENDS.search(prose):
        checked = [line.split(":", 1)[1].strip() for line in asks.splitlines() if line.lower().startswith("checked:")]
        if not checked or not all(checked):
            failures.append("A recommendation is made but nothing is listed as checked against code or facts.")
    if QUOTES.search(prose):
        failures.append("Quotation marks used outside code.")
    first_sentence = re.split(r"(?<=[.!?])\s", prose.strip(), maxsplit=1)[0]
    if OPENING_VALIDATION.search(first_sentence):
        failures.append("Opens by validating the question.")
    failures += [f"Filler word: {w}" for w in FILLER if w in prose.lower()]
    words = len(draft.split())
    if words > MAX_WORDS:
        failures.append(f"Too long: {words} words (max {MAX_WORDS}).")
    return failures


def main() -> int:
    """Run the checks and print a pass/fail result."""
    failures = check(Path(sys.argv[1]).read_text(encoding="utf-8"), Path(sys.argv[2]).read_text(encoding="utf-8"))
    if failures:
        print("FAIL - do not send:")
        print("\n".join(f"  - {f}" for f in failures))
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
