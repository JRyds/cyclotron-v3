"""Check a draft reply to JP against his rules before it is sent. Exit code 1 means do not send.

Usage: python -m tools.reply_check.check_reply draft.md asks.txt

asks.txt has one line per thing JP asked for in his message:
    ask: <what he asked> | answered: <a phrase copied exactly from the draft where it is answered>
and, if the draft recommends or suggests anything, one or more lines:
    checked: <what was verified against code or facts before recommending: a file, a command or 3+ words>
and, if the draft says anything is fixed, repaired or resolved, one line per check that proves it:
    proof: <the script that was run and the result showing it passed (passed, exit 0), in 3 or more words>
and, only if the reply needs more than a few lines of code (a command to paste, say):
    code: <why, in 3 or more words>

asks.txt is written by Claude itself, so it can only show that each ask was matched to a part of the reply; it
cannot show that the ask list is complete. The answered phrase must hold at least two words that carry meaning,
so a fragment such as "the build is" cannot stand in for an answer.
"""

import re
import sys
from pathlib import Path

MAX_WORDS = 350
MAX_CODE_LINES = 6
MAX_CODE_LINES_WITH_REASON = 30
MAX_INLINE_CODE_WORDS = 8
VALIDATION = re.compile(
    r"\b(great|good|excellent|fair|valid|smart|brilliant|nice|interesting)\s+(question|point|catch|call|idea|thinking"
    r"|spot|observation)\b|\b(you'?re|you are) (absolutely |totally |completely |quite |so |entirely )?right\b"
    r"|\bspot on\b|\bwell spotted\b|\bmakes (total|perfect|complete|a lot of) sense\b|\b(love|like) (this|that) "
    r"(idea|question)\b",
    re.IGNORECASE,
)
RECOMMENDS = re.compile(
    r"\b(recommend\w*|i suggest|i'd suggest|my suggestion|my advice|you should|we should|i would go|i'd (go|pick|use"
    r"|choose)|i prefer|go with|best option|my pick)\b",
    re.IGNORECASE,
)
OWN_RECOMMENDATION = re.compile(
    r"\b(i|we)(\s+would|'d)?\s+(recommend|suggest|advise|go with|pick|choose|prefer)\b"
    r"|\bmy (recommendation|suggestion|advice|pick) (is|would be)\b|\brecommended:|\brecommendation:",
    re.IGNORECASE,
)
FILLER = re.compile(
    r"\b(leverag(e|es|ed|ing)|robust\w*|seamless\w*|game[- ]?changers?|deep[- ]?dives?|at the end of the day"
    r"|utili[sz](e|es|ed|ing|ation)|comprehensive\w*|streamlin(e|es|ed|ing)|crucial\w*)\b",
    re.IGNORECASE,
)
QUOTE_MARKS = '"“”‘‚„«»‹›「」＂″'
ELISIONS = re.compile(r"(?<!\w)'(?=(\d0s|\d\ds?|n'|em|til|cause|tis|twas)\b)|(?<=\bn)'(?=\s)", re.IGNORECASE)
QUOTES = re.compile(
    rf"[{QUOTE_MARKS}]|‘[^’]+’|(?<![\w'])’\w[^\n]*?’(?!\w)"
    r"|(^|[\s(\[—-])'(?:[^']|'(?=\w))+?'(?=[\s.,;:!?)\]—-]|$)"
)
QUESTION = re.compile(r"[^.?!\n]*\?")
INDIRECT_QUESTION = re.compile(
    r"\b(let me know|tell me (if|whether|what|which|when|how)|(do|would) you (want|like|prefer)|want me to"
    r"|(shall|should) (i|we)\b|your call|up to you)",
    re.IGNORECASE,
)
NUMBERED = re.compile(r"^\s*\d+[.)]\s")
MARKUP = re.compile(r"[*_()\[\]>#]")
URL = re.compile(r"https?://\S+")
FENCE = re.compile(r"(```|~~~)[\w+.-]*[ \t]*\n(.*?)\1", re.DOTALL)  # a real block: the fence line holds no prose
FILE_NAMES = re.compile(r"[\w./-]*\w\.\w+[\w./-]*")  # robust.py, core/db.py: names, not words
STOPWORDS = set(
    "a an the is are was were be been being it it's its to of in on at and or but this that these those i we you "
    "he she they for with as by from do does did has have had so not no yes".split()
)
PATHLIKE = re.compile(r"\w[/.]\w")


def normalise(text: str) -> str:
    """Turn curly apostrophes and full-width question marks into plain ones, so variants can't slip past."""
    text = text.replace("’", "'")  # a curly apostrophe or closing quote is read as a straight one
    return text.replace("？", "?")


def split_code(text: str) -> tuple[str, list[str], list[str]]:
    """Return the prose without code, the bodies of fenced code blocks, and the inline code spans."""
    blocks = [m.group(2) for m in FENCE.finditer(text)]
    prose = FENCE.sub("", text)
    spans = re.findall(r"`[^`]*`", prose)
    return re.sub(r"`[^`]*`", "", prose), blocks, spans


def _meaningful(phrase: str) -> int:
    """Return how many words in a phrase carry meaning (are not little words such as the, is, to)."""
    return sum(1 for w in re.findall(r"[\w']+", phrase.lower()) if w not in STOPWORDS)


def _ask_failures(prose: str, asks: str) -> list[str]:
    """Every part of JP's message must be listed with a phrase from the draft that answers it."""
    ask_lines = [line for line in asks.splitlines() if line.strip().lower().startswith("ask:")]
    if not ask_lines:
        return ["No asks listed: every part of JP's message must be listed so none is skipped."]
    failures = []
    for line in ask_lines:
        asked, _, answered = line.strip()[4:].partition("| answered:")
        answered = answered.strip()
        if len(asked.strip()) < 2:
            failures.append(f"Ask is empty: say what JP asked for: {line.strip()}")
        if len(answered.split()) < 3 or _meaningful(answered) < 2 or answered not in prose:
            failures.append(
                f"Not answered (needs a phrase of 3+ words, 2 of them meaningful, copied from the draft's prose): "
                f"{line.strip()}"
            )
    return failures


def _code_failures(blocks: list[str], spans: list[str], asks: str) -> list[str]:
    """Code is allowed only in small amounts, so it can't be used to hide prose from the checks."""
    failures = []
    code_lines = sum(len(b.strip("\n").splitlines()) for b in blocks)
    has_reason = re.search(r"^code:\s*\S+(\s+\S+){2,}", asks, re.MULTILINE)  # a reason of 3+ words
    limit = MAX_CODE_LINES_WITH_REASON if has_reason else MAX_CODE_LINES
    if code_lines > limit:
        failures.append(
            f"{code_lines} lines of code (limit {limit}; a code: reason raises it to {MAX_CODE_LINES_WITH_REASON})."
        )
    failures += [f"Inline code too long: {s[:40]}" for s in spans if len(s.split()) > MAX_INLINE_CODE_WORDS]
    return failures


def _items(prose: str) -> list[tuple[bool, str]]:
    """Return each line of prose as (numbered, text), with indented lines joined to the numbered item above them."""
    items: list[tuple[bool, str]] = []
    for line in prose.splitlines():
        plain = MARKUP.sub("", URL.sub("", line))
        if items and items[-1][0] and line[:1].isspace() and plain.strip():
            items[-1] = (True, items[-1][1] + " " + plain.strip())
        else:
            items.append((bool(NUMBERED.match(line)), plain.strip()))
    return items


def _recommends_itself(item: str) -> bool:
    """Return True if a numbered item holds Claude's own recommendation in a sentence that is not a question."""
    sentences = re.split(r"(?<=[.?!])\s+", item)  # a dot inside a file name does not end a sentence
    return any(OWN_RECOMMENDATION.search(s) for s in sentences if not s.strip().endswith("?"))


def _question_failures(prose: str) -> list[str]:
    """Every question, direct or indirect, sits in a numbered item that also holds Claude's own recommendation."""
    failures = []
    for numbered, plain in _items(prose):
        asks_something = "?" in plain or INDIRECT_QUESTION.search(plain)
        if not asks_something:
            continue
        if not numbered:
            failures += [f"Question not in a numbered list: {q.strip()}" for q in QUESTION.findall(plain)]
            if INDIRECT_QUESTION.search(plain):
                failures.append(f"Indirect question not in a numbered list: {plain}")
        elif not _recommends_itself(plain):
            failures.append(f"Numbered question without a recommendation in it: {plain}")
    return failures


def _checked_failures(prose: str, asks: str) -> list[str]:
    """Require checked: lines naming what was verified (a file, a command, or 3+ words)."""
    if not RECOMMENDS.search(prose) and not OWN_RECOMMENDATION.search(prose):
        return []
    checked = [line.split(":", 1)[1].strip() for line in asks.splitlines() if line.lower().startswith("checked:")]
    real = [c for c in checked if len(c.split()) >= 3 or PATHLIKE.search(c)]
    if not checked or len(real) != len(checked):
        return ["A recommendation is made but nothing is listed as checked against code or facts (or it is too vague)."]
    return []


CLAIMS_DONE = re.compile(r"\b(fixed|repaired|resolved)\b", re.IGNORECASE)


def _proof_failures(prose: str, asks: str) -> list[str]:
    """Require a proof: line naming a check script that passed for every claim that something is fixed."""
    if not CLAIMS_DONE.search(prose):
        return []
    proofs = [line.split(":", 1)[1].strip() for line in asks.splitlines() if line.lower().startswith("proof:")]
    real = [
        p
        for p in proofs
        if len(p.split()) >= 3
        and re.search(r"\w+\.py|\bcheck_\d+|\bpytest\b", p)
        and re.search(r"\b(pass(ed|es)?|exit 0|blocked|caught)\b", p, re.IGNORECASE)
        and not re.search(r"\b(crash\w*|fail\w*|error\w*|exit [1-9])\b", p, re.IGNORECASE)
    ]
    if not proofs or len(real) != len(proofs):
        return ["Says something is fixed, but no proof: line names a check script that passed."]
    return []


def check(draft: str, asks: str) -> list[str]:
    """Return every rule the draft breaks."""
    draft, asks = normalise(draft), normalise(asks)
    prose, blocks, spans = split_code(draft)
    failures = _ask_failures(prose, asks) + _code_failures(blocks, spans, asks) + _question_failures(prose)
    failures += _checked_failures(prose, asks) + _proof_failures(prose, asks)
    if QUOTES.search(ELISIONS.sub("", re.sub(r"\d+\"", "", URL.sub("", prose)))):
        failures.append("Quotation marks used outside code.")
    plain = re.sub(r"[*_~]", "", draft)  # bold or italic marks can't split a phrase
    if VALIDATION.search(plain):  # code and inline code included, so validation can't hide there
        failures.append("Flattery: validating JP, in the opening or anywhere else.")
    failures += [f"Filler word: {m.group(0)}" for m in FILLER.finditer(FILE_NAMES.sub(" ", plain))]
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
