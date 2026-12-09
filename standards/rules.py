"""Every modular standard as a check that returns its violations. An empty list means the rule holds."""

from pathlib import Path

from standards.imports_rule import check_core, check_imports, check_order
from standards.layout_rule import check_declarations, check_layout, check_repo_layout
from standards.reuse_rule import check_reuse
from standards.size_rule import check_sizes
from standards.tables_rule import check_tables
from standards.violation import Violation

ALL_RULES = (
    check_declarations,
    check_layout,
    check_imports,
    check_order,
    check_tables,
    check_sizes,
    check_core,
    check_reuse,
    check_repo_layout,
)


def run_all(root: Path) -> list[Violation]:
    """Run every rule against a repository root and return all violations."""
    return [v for rule in ALL_RULES for v in rule(root)]
