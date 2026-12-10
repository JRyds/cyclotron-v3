"""Reduce SQL to its keywords and names, so checks are not fooled by comments or quoting.

Comments, string values and quoted names are read in one pass from left to right, as SQLite reads them, so a
comment marker inside a string (or a quote inside a comment) cannot hide the SQL around it. Statements are split
where SQLite itself says a statement is complete, so a trigger body is always one statement with its trigger.
"""

import re
import sqlite3

QUOTE_ENDS = {"'": "'", '"': '"', "`": "`", "[": "]"}
KEYWORD_NAMES = set(
    "begin case end when then else commit rollback savepoint release transaction select insert update delete "
    "replace into from create drop alter rename table index view trigger temp temporary pragma attach detach "
    "vacuum reindex analyze with values on as set where references foreign key".split()
)
TRIGGER = re.compile(r"^\s*create\s+(?:temp\s+|temporary\s+)?trigger\b")
BEGIN = re.compile(r"\bbegin\b")


def _quoted_name(name: str) -> str:
    """Return quoted text as one plain word that can never be mistaken for a keyword or for a different name.

    SQLite accepts a name in any kind of quotes, single quotes included ('fit_files' can name a table), so quoted
    text of every kind becomes a word. A plain name stays itself; anything else (a-foo, two words, a keyword,
    empty text) gets an odd_ prefix, so it can never pass for a declared, prefixed name.
    """
    word = name.lower()
    if re.fullmatch(r"[a-z_][a-z0-9_]*", word) and word not in KEYWORD_NAMES:
        return word
    return "odd_" + re.sub(r"\W", "_", word)


def _skip_comment(text: str, i: int) -> int:
    """Return where a comment starting at i ends."""
    if text.startswith("--", i):
        end = text.find("\n", i)
        return len(text) if end < 0 else end
    end = text.find("*/", i + 2)
    return len(text) if end < 0 else end + 2


def _read_quoted(text: str, i: int) -> tuple[str, int]:
    """Return the content of a quoted string or name starting at i, and where it ends. Doubled quotes are kept."""
    close = QUOTE_ENDS[text[i]]
    j, out = i + 1, []
    while j < len(text):
        if text[j] == close:
            if close != "]" and text.startswith(close * 2, j):
                out.append(close)
                j += 2
                continue
            return "".join(out), j + 1
        out.append(text[j])
        j += 1
    return "".join(out), j


def plain_sql(text: str) -> str:
    """Return SQL lower-cased, with comments removed and anything quoted turned into one plain word."""
    out, i = [], 0
    while i < len(text):
        if text.startswith(("--", "/*"), i):
            out.append(" ")
            i = _skip_comment(text, i)
        elif text[i] in QUOTE_ENDS:
            content, i = _read_quoted(text, i)
            out.append(f" {_quoted_name(content)} ")
        else:
            out.append(text[i].lower())
            i += 1
    return re.sub(r"\s*\.\s*(?=[a-z_])", ".", re.sub(r"\s+", " ", "".join(out)))


def split_statements(text: str) -> list[str]:
    """Split SQL into statements where SQLite says each one is complete (trigger bodies stay whole)."""
    statements, current = [], []
    position = 0
    for match in re.finditer(";", text):
        current.append(text[position : match.end()])
        position = match.end()
        if sqlite3.complete_statement("".join(current)):
            statements.append("".join(current))
            current = []
    rest = "".join(current) + text[position:]
    if rest.strip():
        statements.append(rest)
    return statements


def plain_statements(text: str) -> list[str]:
    """Return each statement as plain SQL, with every trigger's BEGIN ... END body removed."""
    out = []
    for statement in split_statements(text):
        plain = plain_sql(statement).strip()
        if TRIGGER.match(plain):
            begin = BEGIN.search(plain)
            plain = plain[: begin.start()] if begin else plain
        if plain.strip(" ;"):
            out.append(plain.strip())
    return out


TABLE_POSITIONS = (
    re.compile(r"\breferences\s+(?:main\.)?([a-z_]\w*)"),
    re.compile(r"\b(?:from|join|into|update|table|on)\s+(?:or\s+\w+\s+)?(?:main\.)?([a-z_]\w*)"),
)
FROM_LIST = re.compile(
    r"\bfrom\s+((?:main\.)?[a-z_]\w*(?:\s+(?:as\s+)?[a-z_]\w*)?(?:\s*,\s*(?:main\.)?[a-z_]\w*"
    r"(?:\s+(?:as\s+)?[a-z_]\w*)?)+)"
)


def table_references(plain: str) -> set[str]:
    """Return the names standing where SQL names a table (after FROM, JOIN, INTO, UPDATE, REFERENCES, ON ...).

    A column that happens to share a table's name is not counted.
    """
    found = {m.group(1) for pattern in TABLE_POSITIONS for m in pattern.finditer(plain)}
    for listed in FROM_LIST.finditer(plain):  # every table in FROM a, b, c
        found |= {item.split()[0].removeprefix("main.") for item in listed.group(1).split(",")}
    return found
