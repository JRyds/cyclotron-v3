"""The standards hold on this repo, valid modules pass, and every rule catches a broken example."""

from pathlib import Path

import pytest

from core.order import build_order
from core.registry import read_declaration
from standards.rules import ALL_RULES, run_all
from tests.helpers import ROOT, make_module, rules_broken, write


def test_this_repo_meets_every_standard() -> None:
    assert run_all(ROOT) == []


def test_valid_example_modules_pass(tmp_path: Path) -> None:
    make_module(tmp_path, "fit", tables=("fit_file",))
    make_module(
        tmp_path,
        "health",
        depends_on=("fit",),
        tables=("health_day",),
        files={"service.py": "from modules.fit.interface import ping\n\nSQL = 'SELECT id FROM health_day'\n"},
    )
    assert rules_broken(tmp_path) == set()


def test_build_order_follows_dependencies(tmp_path: Path) -> None:
    make_module(tmp_path, "zeta")
    make_module(tmp_path, "alpha", depends_on=("zeta",))
    decls = [read_declaration(p) for p in sorted((tmp_path / "modules").iterdir())]
    assert build_order(decls) == ["zeta", "alpha"]


BROKEN_CASES = {
    "S1 declaration": lambda r: write(r, "modules/fit/module.py", 'NAME = "fit"\n') or make_module(r, "ok"),
    "S2 layout": lambda r: (make_module(r, "fit") / "interface.py").write_text("x = 1\n", encoding="utf-8"),
    "S3 imports": lambda r: (
        make_module(r, "fit"),
        make_module(r, "health", files={"service.py": "from modules.fit.reader import parse\n"}),
    ),
    "S4 order": lambda r: (make_module(r, "a", depends_on=("b",)), make_module(r, "b", depends_on=("a",))),
    "S5 tables": lambda r: make_module(r, "fit", files={"migrations/0001_initial.sql": "CREATE TABLE fit_x (a);"}),
    "S6 size": lambda r: make_module(r, "fit", files={"big.py": "def f():\n" + "    x = 1\n" * 60}),
    "S7 core": lambda r: write(r, "core/db.py", "import modules.fit\n"),
    "S8 reuse": lambda r: write(
        r, "standards/reuse.py", "REUSED = {'core/x.py:f': {'source': 'v1', 'tests': ('pyproject.toml',)}}\n"
    ),
    "S9 repo layout": lambda r: write(r, "lib/x.py", "X = 1\n"),
}


@pytest.mark.parametrize("rule", sorted(BROKEN_CASES))
def test_each_rule_catches_a_broken_example(tmp_path: Path, rule: str) -> None:
    BROKEN_CASES[rule](tmp_path)
    assert rule in rules_broken(tmp_path)


def test_every_rule_has_a_broken_example(tmp_path: Path) -> None:
    rule_ids = set()
    for name, case in BROKEN_CASES.items():
        root = tmp_path / name.replace(" ", "_")
        root.mkdir()
        case(root)
        rule_ids |= rules_broken(root)
    assert set(BROKEN_CASES) == rule_ids
    assert len(BROKEN_CASES) == len(ALL_RULES)


def test_a_file_over_400_lines_breaks_s6_and_one_at_400_does_not(tmp_path: Path) -> None:
    make_module(tmp_path, "fit", files={"long.py": "X = 1\n" * 400})
    assert rules_broken(tmp_path) == set()
    make_module(tmp_path, "health", files={"long.py": "X = 1\n" * 401})
    assert [v.detail for v in run_all(tmp_path)] == ["modules/health/long.py is over 400 lines"]


def test_depending_on_a_module_that_does_not_exist_breaks_s4(tmp_path: Path) -> None:
    make_module(tmp_path, "health", depends_on=("weather",))
    assert [(v.rule, v.detail) for v in run_all(tmp_path) if v.rule == "S4 order"] == [
        ("S4 order", "health depends on unknown module(s): weather")
    ]
