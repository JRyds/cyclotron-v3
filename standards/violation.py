"""A broken rule: which rule, and where."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Violation:
    """One broken rule: which rule, and where."""

    rule: str
    detail: str
