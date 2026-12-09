"""Reduce SQL to its keywords and names, so checks are not fooled by comments, quoting or string values."""

import re

COMMENTS = re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL)
STRING_VALUES = re.compile(r"'(?:[^']|'')*'")
QUOTED_NAMES = re.compile(r'"([^"]*)"|`([^`]*)`|\[([^\]]*)\]')
TRIGGER_START = re.compile(r"\bcreate\s+(?:temp\s+|temporary\s+)?trigger\b")
WORD = re.compile(r"\b(begin|case|end)\b")


def plain_sql(text: str) -> str:
    """Return SQL lower-cased with comments and string values removed and quoted names unquoted."""
    text = COMMENTS.sub(" ", text)
    text = STRING_VALUES.sub("''", text)
    text = QUOTED_NAMES.sub(lambda m: next(g for g in m.groups() if g is not None), text)
    return re.sub(r"\s+", " ", text.lower())


def _body_end(text: str, begin_at: int) -> int:
    """Return where a trigger body's closing END finishes, counting CASE ... END pairs inside it."""
    depth = 0
    for match in WORD.finditer(text, begin_at):
        word = match.group(1)
        if word == "case":
            depth += 1
        elif word == "end" and depth:
            depth -= 1
        elif word == "end":
            return match.end()
    return len(text)


def without_trigger_bodies(text: str) -> str:
    """Return plain SQL with each trigger's BEGIN ... END body removed, keeping its name and table."""
    out, position = [], 0
    for start in TRIGGER_START.finditer(text):
        if start.start() < position:
            continue
        begin = re.compile(r"\bbegin\b").search(text, start.end())
        if not begin:
            break
        out.append(text[position : begin.start()])
        position = _body_end(text, begin.end())
    out.append(text[position:])
    return "".join(out)
