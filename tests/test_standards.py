"""The standards hold on this repo, and every rule is proven to catch a deliberately broken module."""

from pathlib import Path

import pytest

from standards.declaration import read_declaration
from standards.order import build_order
from standards.rules import ALL_RULES, run_all

ROOT = Path(__file__).resolve().parents[1]


def make_module(root: Path, name: str, depends_on=(), tables=(), files=None, interface=True, tests=True) -> Path:
    """Write a valid example module, then let a test break one thing about it."""
    folder = root / "modules" / name
    (folder / "migrations").mkdir(parents=True)
    (folder / "module.py").write_text(
        f'NAME = "{name}"\nPURPOSE = "example"\nDEPENDS_ON = {tuple(depends_on)!r}\nOWNS_TABLES = {tuple(tables)!r}\n'
    )
    if interface:
        (folder / "interface.py").write_text("__all__ = []\n")
    if tests:
        (folder / "tests").mkdir()
        (folder / "tests" / "test_example.py").write_text("def test_ok():\n    assert True\n")
    if tables:
        sql = "\n".join(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY) STRICT;" for t in tables)
        (folder / "migrations" / "0001_initial.sql").write_text(sql)
    for rel, text in (files or {}).items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(text)
    return folder


def rules_broken(root: Path) -> set[str]:
    """Return the names of the rules that fail for an example repo."""
    return {v.rule for v in run_all(root)}


def test_this_repo_meets_every_standard() -> None:
    assert run_all(ROOT) == []


def test_valid_example_modules_pass(tmp_path: Path) -> None:
    make_module(tmp_path, "fit", tables=("fit_file",))
    make_module(
        tmp_path,
        "activities",
        depends_on=("fit",),
        tables=("activity",),
        files={"service.py": "from modules.fit.interface import *\n"},
    )
    assert rules_broken(tmp_path) == set()


def test_build_order_follows_dependencies(tmp_path: Path) -> None:
    make_module(tmp_path, "zeta")
    make_module(tmp_path, "alpha", depends_on=("zeta",))
    decls = [read_declaration(p) for p in sorted((tmp_path / "modules").iterdir())]
    assert build_order(decls) == ["zeta", "alpha"]


BROKEN_CASES = {
    "S1 declaration": lambda r: (make_module(r, "fit") / "module.py").write_text('NAME = "fit"\n'),
    "S2 layout": lambda r: make_module(r, "fit", tests=False),
    "S3 imports": lambda r: (
        make_module(r, "fit"),
        make_module(r, "health", files={"service.py": "from modules.fit.reader import parse\n"}),
    ),
    "S4 order": lambda r: (make_module(r, "a", depends_on=("b",)), make_module(r, "b", depends_on=("a",))),
    "S5 tables": lambda r: (
        make_module(r, "fit", tables=("fit_file",)),
        make_module(r, "health", files={"service.py": 'SQL = "SELECT * FROM fit_file"\n'}),
    ),
    "S6 size": lambda r: make_module(r, "fit", files={"big.py": "def f():\n" + "    x = 1\n" * 60}),
    "S7 core": lambda r: (r / "core").mkdir() or (r / "core" / "db.py").write_text("import modules.fit\n"),
    "S8 reuse": lambda r: (
        (r / "standards").mkdir()
        or (r / "standards" / "reuse.py").write_text(
            "REUSED = {'abc': {'source': 'v1', 'tests': ('modules/x/tests/test_missing.py',)}}\n"
        )
    ),
}


@pytest.mark.parametrize("rule", sorted(BROKEN_CASES))
def test_each_rule_catches_a_broken_example(tmp_path: Path, rule: str) -> None:
    BROKEN_CASES[rule](tmp_path)
    assert rule in rules_broken(tmp_path)


def test_every_rule_has_a_broken_example() -> None:
    assert len(BROKEN_CASES) == len(ALL_RULES)


# A real v1 function (app/vo2max.py) with every name changed, as someone copying it quietly would.
RENAMED_V1_COPY = '''
def five_min_per_kg(data: dict):
    """Renamed copy."""
    w = (data.get("efforts") or {}).get(SECONDS)
    kg = data.get("kg_used")
    if not w or not kg:
        return None
    return w / kg, w, kg
'''


def _with_real_fingerprints(root: Path) -> None:
    """Give an example repo the real fingerprints of the old repos."""
    (root / "standards").mkdir(exist_ok=True)
    (root / "standards" / "old_fingerprints.json").write_text(
        (ROOT / "standards" / "old_fingerprints.json").read_text()
    )


def test_renamed_copy_of_real_v1_code_is_caught(tmp_path: Path) -> None:
    _with_real_fingerprints(tmp_path)
    make_module(tmp_path, "metrics", files={"vo2.py": RENAMED_V1_COPY})
    assert "S8 reuse" in rules_broken(tmp_path)


def test_registered_copy_with_tests_passes(tmp_path: Path) -> None:
    from standards.fingerprint import fingerprints

    _with_real_fingerprints(tmp_path)
    folder = make_module(tmp_path, "metrics", files={"vo2.py": RENAMED_V1_COPY})
    digest = next(iter(fingerprints(folder / "vo2.py")))
    entry = {"source": "v1 app/vo2max.py", "tests": ("modules/metrics/tests/test_example.py",)}
    (tmp_path / "standards" / "reuse.py").write_text(f"REUSED = {{{digest!r}: {entry!r}}}\n")
    assert rules_broken(tmp_path) == set()
