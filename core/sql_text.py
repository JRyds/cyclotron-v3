"""Reduce SQL to its keywords and names, so checks are not fooled by comments, quoting or string values.

Comments, string values and quoted names are read in one pass from left to right, as SQLite reads them, so a
comment marker inside a string (or a quote inside a comment) cannot hide the SQL around it. Statements are split
where SQLite itself says a statement is complete, so a trigger body is always one statement with its trigger.
"""

import re
import sqlite3

QUOTE_ENDS = {"'": "'", '"': '"', "`": "`", "[": "]"}
KEYWORD_NAMES = {"begin", "case", "end", "when", "then", "else", "commit", "rollback", "savepoint", "release"}
TRIGGER = re.compile(r"^\s*create\s+(?:temp\s+|temporary\s+)?trigger\b")
BEGIN = re.compile(r"\bbegin\b")


def _quoted_name(name: str) -> str:
    """Return a quoted name as a plain word that can never be mistaken for a keyword."""
    word = re.sub(r"\W", "_", name.lower())
    return f"quoted_{word}" if word in KEYWORD_NAMES or not word else word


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
    """Return SQL lower-cased with comments and string values removed and quoted names unquoted."""
    out, i = [], 0
    while i < len(text):
        if text.startswith(("--", "/*"), i):
            out.append(" ")
            i = _skip_comment(text, i)
        elif text[i] in QUOTE_ENDS:
            quote = text[i]
            content, i = _read_quoted(text, i)
            out.append(" '' " if quote == "'" else f" {_quoted_name(content)} ")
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
