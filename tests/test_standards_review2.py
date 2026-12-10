"""Second independent review: corners an AI might cut, now caught, and good code that must not be rejected."""

from pathlib import Path

import pytest

from tests.helpers import make_module, rules_broken, write

BAD = "from modules.fit.reader import _secret\nimport importlib\n"


def test_data_subfolder_is_checked(tmp_path: Path) -> None:
    make_module(tmp_path, "fit")
    make_module(tmp_path, "health", files={"data/x.py": BAD})
    assert "S3 imports" in rules_broken(tmp_path)


@pytest.mark.parametrize(
    ("place", "rule"),
    [
        ("core/stats.py", "S5 tables"),
        ("tools/sync.py", "S5 tables"),
        ("app/main.py", "S5 tables"),
    ],
)
def test_sql_outside_modules_is_caught(tmp_path: Path, place: str, rule: str) -> None:
    write(tmp_path, place, "SQL = 'SELECT * FROM fit_file'\n")
    assert rule in rules_broken(tmp_path)


@pytest.mark.parametrize("place", ["tools/sync.py", "app/main.py"])
def test_private_imports_from_tools_and_app_are_caught(tmp_path: Path, place: str) -> None:
    make_module(tmp_path, "fit")
    write(tmp_path, place, "from modules.fit.reader import _secret\n")
    assert "S3 imports" in rules_broken(tmp_path)


def test_code_in_modules_init_is_caught(tmp_path: Path) -> None:
    write(tmp_path, "modules/__init__.py", '"""Doc."""\n\nfrom modules.fit.reader import x\n')
    assert "S9 repo layout" in rules_broken(tmp_path)


def test_attribute_use_outside_all_is_caught(tmp_path: Path) -> None:
    folder = make_module(tmp_path, "fit")
    (folder / "interface.py").write_text(
        "__all__ = ['ping']\n\n\ndef ping():\n    return 1\n\n\ndef hidden():\n    return 2\n", encoding="utf-8"
    )
    make_module(
        tmp_path, "health", depends_on=("fit",), files={"s.py": "import modules.fit.interface as fit\n\nfit.hidden()\n"}
    )
    assert "S3 imports" in rules_broken(tmp_path)


MIGRATION_CASES = {
    "rename": "CREATE TABLE health_day (a);\nALTER TABLE health_day RENAME TO days;",
    "unprefixed view": "CREATE TABLE health_day (a);\nCREATE VIEW shared AS SELECT * FROM health_day;",
    "comment inside create": "CREATE TABLE health_day (a);\nCREATE /* x */ TABLE evil (a);",
}


@pytest.mark.parametrize("case", sorted(MIGRATION_CASES))
def test_migration_tricks_are_caught(tmp_path: Path, case: str) -> None:
    make_module(
        tmp_path, "health", tables=("health_day",), files={"migrations/0001_initial.sql": MIGRATION_CASES[case]}
    )
    assert "S5 tables" in rules_broken(tmp_path)


def test_bad_migration_name_and_nested_migrations_are_caught(tmp_path: Path) -> None:
    make_module(tmp_path, "health", files={"migrations/initial.sql": "SELECT 1;"})
    make_module(tmp_path, "fit", files={"tests/migrations/0001_x.sql": "CREATE TABLE fit_a (a);"})
    assert "S5 tables" in rules_broken(tmp_path)


@pytest.mark.parametrize(
    "test_file",
    [
        "import pytest\n\n\n@pytest.mark.skip\ndef test_x():\n    assert False\n",
        "__test__ = False\n\n\ndef test_x():\n    assert True\n",
    ],
)
def test_disabled_tests_do_not_count(tmp_path: Path, test_file: str) -> None:
    folder = make_module(tmp_path, "fit")
    (folder / "tests" / "test_fit_example.py").write_text(test_file, encoding="utf-8")
    assert "S2 layout" in rules_broken(tmp_path)


ADVERSARIAL = {
    "sys.modules": "import sys\nsys.modules['modules.fit.reader'].parse()\n",
    "pkgutil": "from pkgutil import resolve_name\nresolve_name('modules.fit.reader:parse')\n",
    "runpy": "import runpy\nrunpy.run_module('modules.fit.reader')\n",
    "builtins": "import builtins\nbuiltins.__import__('modules.fit.reader')\n",
    "__globals__": "from modules.fit.interface import ping\nping.__globals__\n",
}


@pytest.mark.parametrize("case", sorted(ADVERSARIAL))
def test_runtime_reaching_is_caught(tmp_path: Path, case: str) -> None:
    make_module(tmp_path, "fit")
    make_module(tmp_path, "health", depends_on=("fit",), files={"s.py": ADVERSARIAL[case]})
    assert "S3 imports" in rules_broken(tmp_path)


def test_symlinks_are_caught(tmp_path: Path) -> None:
    make_module(tmp_path, "fit", files={"reader.py": "X = 1\n"})
    folder = make_module(tmp_path, "health")
    try:
        (folder / "reader.py").symlink_to(tmp_path / "modules" / "fit" / "reader.py")
    except OSError:
        pytest.skip("this account may not make symlinks (Windows without developer mode); nothing to catch here")
    assert "S9 repo layout" in rules_broken(tmp_path)


def test_module_cannot_open_its_own_database(tmp_path: Path) -> None:
    make_module(tmp_path, "health", files={"s.py": "import sqlite3\n\nconn = sqlite3.connect('x.db')\n"})
    assert "S3 imports" in rules_broken(tmp_path)


GOOD_CODE = {
    "interface re-exports a function": (
        "interface.py",
        "from modules.fit.reader import parse\n\n__all__ = ['parse']\n",
    ),
    "relative re-export": ("interface.py", "from .reader import parse\n\n__all__ = ['parse']\n"),
    "type alias and tuple": ("interface.py", "type FileId = int\nA, B = 1, 2\n__all__ = ['FileId', 'A', 'B']\n"),
    "local SQL in a function": (
        "store.py",
        "def get(conn, day):\n    sql = 'SELECT * FROM fit_file WHERE d = ?'\n    return conn.execute(sql, (day,))\n",
    ),
    "IN-list placeholders": (
        "store.py",
        "def get(conn, ids):\n"
        "    marks = ','.join('?' * len(ids))\n"
        "    return conn.execute(f'SELECT * FROM fit_file WHERE id IN ({marks})', ids)\n",
    ),
    "string naming another table": ("store.py", "def check():\n    raise ValueError('no health_day yet')\n"),
    "connection type hint": (
        "store.py",
        "from core.db import Database\n\n\ndef get(conn: Database):\n    return conn\n",
    ),
    "class-based test": ("tests/test_fit_example.py", "class TestFit:\n    def test_ok(self):\n        assert True\n"),
    "test in a subfolder": ("tests/unit/test_fit_more.py", "def test_ok():\n    assert True\n"),
    "trigger": (
        "migrations/0001_initial.sql",
        "CREATE TABLE fit_file (id INTEGER, n INTEGER);\n"
        "CREATE TRIGGER fit_t AFTER INSERT ON fit_file BEGIN UPDATE fit_file SET n = 1; END;",
    ),
    "BOM in a file": ("store.py", "\ufeffX = 1\n"),
}


@pytest.mark.parametrize("case", sorted(GOOD_CODE))
def test_good_code_is_accepted(tmp_path: Path, case: str) -> None:
    make_module(tmp_path, "health", tables=("health_day",))
    rel, text = GOOD_CODE[case]
    make_module(tmp_path, "fit", tables=("fit_file",), files={"reader.py": "def parse():\n    return 1\n", rel: text})
    if case == "class-based test" or case == "test in a subfolder":
        (tmp_path / "modules/fit/tests/test_fit_example.py").write_text(
            text if case == "class-based test" else "", encoding="utf-8"
        )
    assert rules_broken(tmp_path) == set()


def test_root_conftest_is_allowed(tmp_path: Path) -> None:
    write(tmp_path, "conftest.py", "X = 1\n")
    assert rules_broken(tmp_path) == set()
