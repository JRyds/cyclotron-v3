"""Reduce SQL to its keywords and names, so checks are not fooled by comments, quoting or string values."""

import re

COMMENTS = re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL)
STRING_VALUES = re.compile(r"'(?:[^']|'')*'")
QUOTED_NAMES = re.compile(r'"([^"]*)"|`([^`]*)`|\[([^\]]*)\]')
TRIGGER_BODY = re.compile(r"\bcreate\s+(?:temp\s+|temporary\s+)?trigger\b.*?\bbegin\b.*?\bend\b", re.DOTALL)


def plain_sql(text: str) -> str:
    """Return SQL lower-cased with comments and string values removed and quoted names unquoted."""
    text = COMMENTS.sub(" ", text)
    text = STRING_VALUES.sub("''", text)
    text = QUOTED_NAMES.sub(lambda m: next(g for g in m.groups() if g is not None), text)
    return re.sub(r"\s+", " ", text.lower())


def without_trigger_bodies(text: str) -> str:
    """Return plain SQL with the BEGIN ... END bodies of triggers removed."""
    return TRIGGER_BODY.sub("create trigger", text)
