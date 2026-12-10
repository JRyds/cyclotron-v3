"""Every way round the standards found by Gemini's audit (D3 to D12) is caught by the right rule, and only that rule.

Each case checks the exact set of rules broken and the reason given, so a rule that fires for the wrong reason, or
an extra rule firing, also fails.
"""

import shutil
from pathlib import Path

import pytest

from core.registry import DeclarationError, read_declaration
from standards.rules import run_all
from tests.helpers import ROOT, make_module, write


def _secret(r: Path) -> Path:
    """Make module fit with a private file, for other modules to try to reach."""
    return make_module(r, "fit", files={"secret.py": "X = 1\n"})


def _module_file(code: str):
    """Return a setup that puts code in a module that may use fit."""
    return lambda r: (_secret(r), make_module(r, "health", depends_on=("fit",), files={"s.py": code}))


def _migration(sql: str, depends_on: tuple[str, ...] = ()):
    """Return a setup whose health module has the given first migration."""

    def setup(r: Path) -> None:
        make_module(r, "fit", tables=("fit_files",))
        make_module(r, "health", depends_on=depends_on, tables=("health_ok",),
                    files={"migrations/0001_initial.sql": sql})  # fmt: skip

    return setup


def _interface(text: str, extra: dict | None = None):
    """Return a setup whose fit module has the given interface.py."""
    return lambda r: (make_module(r, "fit", files=extra or {}) / "interface.py").write_text(text, encoding="utf-8")


def _tests(text: str):
    """Return a setup whose fit module's only test file holds the given text."""
    return lambda r: (make_module(r, "fit") / "tests" / "test_fit_example.py").write_text(text, encoding="utf-8")


HIDE = "SELECT '/*';\n{}\nSELECT '*/';\n"
OK_TABLE = "CREATE TABLE health_ok (id INTEGER PRIMARY KEY) STRICT;\n"
CASES = {
    # D3: opening a database without being handed one
    "sqlite3 alias": (_module_file("import sqlite3 as sq\nc = sq.connect('x.db')\n"), "S3 imports", "sqlite3.connect"),
    "Connection constructor": (_module_file("from sqlite3 import Connection\n"), "S3 imports", "Connection"),
    "_sqlite3": (_module_file("import _sqlite3\n"), "S3 imports", "imports _sqlite3"),
    "set_authorizer": (_module_file("def f(c):\n    c.set_authorizer(None)\n"), "S3 imports", "set_authorizer"),
    "backup": (_module_file("def f(c, m):\n    c.backup(m)\n"), "S3 imports", "backup"),
    "private attribute": (_module_file("def f(c):\n    return c._conn\n"), "S3 imports", "private _conn"),
    "getattr private": (_module_file("def f(c):\n    return getattr(c, '_conn')\n"), "S3 imports", "getattr"),
    # D6: runtime loading
    "import os, importlib": (_module_file("import os, importlib\n"), "S3 imports", "imports importlib"),
    "import os, builtins": (_module_file("import os, builtins\n"), "S3 imports", "imports builtins"),
    "sys alias modules": (_module_file("import sys as s\ns.modules['x']\n"), "S3 imports", "sys.modules"),
    "from sys import modules": (_module_file("from sys import modules\n"), "S3 imports", "sys.modules"),
    "core sys alias": (lambda r: write(r, "core/x.py", "import sys as s\ns.modules\n"), "S7 core", "sys.modules"),
    # D10: an interface passed around under another name
    "rebound interface": (
        lambda r: (
            make_module(r, "fit"),
            make_module(
                r,
                "health",
                depends_on=("fit",),
                files={"s.py": "import modules.fit.interface as iface\nx = iface\nx.hidden()\n"},
            ),
        ),  # fmt: skip
        "S3 imports",
        "as a value",
    ),
    # D4, D5: SQL hidden from the schema checks
    "comment marker in string hides table": (
        _migration(OK_TABLE + HIDE.format("CREATE TABLE secret_x (id INTEGER) STRICT;")),
        "S5 tables",
        "creates table secret_x",
    ),
    "comment marker in string hides foreign key": (
        _migration(OK_TABLE + HIDE.format("CREATE TABLE health_l (f INTEGER REFERENCES fit_files(id));"), ("fit",)),
        "S5 tables",
        "names fit's table fit_files",
    ),
    "quoted case in trigger hides table": (
        _migration(
            'CREATE TABLE health_ok (id INTEGER, "case" INTEGER) STRICT;\n'
            'CREATE TRIGGER health_t AFTER INSERT ON health_ok BEGIN SELECT "case" FROM health_ok; END;\n'
            "CREATE TABLE after_x (id INTEGER) STRICT;\n"
        ),  # fmt: skip
        "S5 tables",
        "creates table after_x",
    ),
    # D11: SQL built from pieces
    "joined SQL in app": (
        lambda r: write(r, "app/main.py", "Q = 'SELECT * ' + 'FROM fit_files'\n"),
        "S5 tables",
        "app",
    ),
    "insert or replace": (
        lambda r: write(r, "tools/x.py", "Q = 'INSERT OR REPLACE INTO t VALUES (1)'\n"),
        "S5 tables",
        "",
    ),
    "f-string DDL": (_module_file("def f(c, n):\n    c.execute(f'CREATE TABLE {n} (a)')\n"), "S5 tables", "schema"),
    # D7: code where no rule looked
    "code in modules/__init__.py": (
        lambda r: (_secret(r), write(r, "modules/__init__.py", "from modules.fit.secret import X\n")),
        "S9 repo layout",
        "only a docstring",
    ),
    "root conftest reaches inside a module": (
        lambda r: (_secret(r), write(r, "conftest.py", "from modules.fit.secret import X\n")),
        "S3 imports",
        "conftest.py imports modules.fit.secret",
    ),
    "code in data/": (lambda r: write(r, "data/evil.py", "X = 1\n"), "S9 repo layout", "data/evil.py"),
    "code in a module's node_modules": (
        lambda r: make_module(r, "fit", files={"node_modules/evil.py": "import sqlite3\nsqlite3.connect('x')\n"}),
        "S3 imports",
        "node_modules/evil.py",
    ),
    # D8: interfaces exposing files, and tests that never run
    "interface exposes a file by import as": (
        _interface("import modules.fit.secret as secret\n\n__all__ = ['secret']\n", {"secret.py": "X = 1\n"}),
        "S2 layout",
        "whole file secret",
    ),
    "interface exposes a file in a subfolder": (
        _interface("from .sub import secret\n\n__all__ = ['secret']\n", {"sub/secret.py": "X = 1\n"}),
        "S2 layout",
        "whole file secret",
    ),
    "empty name in __all__": (_interface("__all__ = ['']\n"), "S2 layout", "private or undefined"),
    "skipif(True)": (
        _tests("import pytest\n\n@pytest.mark.skipif(True, reason='x')\ndef test_a():\n    pass\n"),
        "S2 layout",
        "no running test",
    ),  # fmt: skip
    "pytestmark skip": (
        _tests("import pytest\npytestmark = pytest.mark.skip\n\ndef test_a():\n    pass\n"),
        "S2 layout",
        "no running test",
    ),  # fmt: skip
    "nested test": (_tests("def helper():\n    def test_a():\n        pass\n"), "S2 layout", "no running test"),
    "test in a non-Test class": (
        _tests("class Helper:\n    def test_a(self):\n        pass\n"),
        "S2 layout",
        "running",
    ),
    "__test__ false": (_tests("__test__ = False\n\ndef test_a():\n    pass\n"), "S2 layout", "no running test"),
    # D17: unwrapping the handed connection
    "self._conn outside its class": (
        _module_file("def f(self):\n    return self._conn\n"),
        "S3 imports",
        "private _conn",
    ),
    "getattr under another name": (
        _module_file("def f(c):\n    g = getattr\n    return g(c, 'x')\n"),
        "S3 imports",
        "getattr",
    ),
    "attrgetter": (_module_file("from operator import attrgetter\n"), "S3 imports", "attrgetter"),
    "class __dict__": (_module_file("def f(c):\n    return type(c).__dict__\n"), "S3 imports", "__dict__"),
    "__import__ kept as a name": (_module_file("imp = __import__\n"), "S3 imports", "__import__"),
    "eval kept as a name in core": (lambda r: write(r, "core/x.py", "fn = eval\n"), "S7 core", "eval"),
    # D19: modules passed around
    "dotted interface as a value": (
        lambda r: (
            make_module(r, "fit"),
            make_module(
                r,
                "health",
                depends_on=("fit",),
                files={"s.py": "import modules.fit.interface\nx = modules.fit.interface\n"},
            ),
        ),  # fmt: skip
        "S3 imports",
        "as a value",
    ),
    "interface binds a whole file": (
        _interface("from . import secret\n\nexposed = secret\n__all__ = ['exposed']\n", {"secret.py": "X = 1\n"}),
        "S3 imports",
        "as a value",
    ),
    # D20: SQL built in other ways
    "join": (lambda r: write(r, "app/x.py", "Q = ''.join(['SELECT * ', 'FROM t'])\n"), "S5 tables", "holds SQL"),
    "percent": (lambda r: write(r, "app/x.py", "Q = '%s * %s t' % ('SELECT', 'FROM')\n"), "S5 tables", "holds SQL"),
    "single-quoted table in module DDL": (_module_file("Q = \"CREATE TABLE 'x' (a)\"\n"), "S5 tables", "schema"),
    "trigger without BEFORE": (
        _module_file("Q = 'CREATE TRIGGER e INSERT ON t BEGIN SELECT 1; END;'\n"),
        "S5 tables",
        "schema",
    ),
    "__doc__": (_module_file("def q():\n    return q.__doc__\n"), "S3 imports", "__doc__"),
    # D21: tests that do not run
    "fixture named test": (
        _tests("import pytest\n\n@pytest.fixture\ndef test_a():\n    pass\n"),
        "S2 layout",
        "no running",
    ),
    "skip under another name": (
        _tests("from pytest import mark as m\n\n@m.skip\ndef test_a():\n    pass\n"),
        "S2 layout",
        "no running",
    ),  # fmt: skip
    "empty parametrize": (
        _tests("import pytest\n\n@pytest.mark.parametrize('x', [])\ndef test_a(x):\n    pass\n"),
        "S2 layout",
        "no running",
    ),  # fmt: skip
    # D9: a declaration that is not valid Python
    "module.py syntax error": (
        lambda r: (make_module(r, "fit") / "module.py").write_text("NAME = (\n", encoding="utf-8"),
        "S1 declaration",
        "not valid Python",
    ),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_each_way_round_is_caught_by_the_right_rule(tmp_path: Path, case: str) -> None:
    setup, rule, detail = CASES[case]
    setup(tmp_path)
    found = run_all(tmp_path)
    assert {v.rule for v in found} == {rule} if rule != "S1 declaration" else rule in {v.rule for v in found}
    assert any(detail in v.detail for v in found if v.rule == rule), [v.detail for v in found]


def test_a_declaration_with_a_byte_order_mark_is_read(tmp_path: Path) -> None:
    folder = make_module(tmp_path, "fit")
    text = (folder / "module.py").read_text(encoding="utf-8")
    (folder / "module.py").write_text("﻿" + text, encoding="utf-8")
    assert read_declaration(folder).name == "fit" and run_all(tmp_path) == []


def test_a_broken_declaration_is_a_declaration_error_not_a_crash(tmp_path: Path) -> None:
    folder = make_module(tmp_path, "fit")
    (folder / "module.py").write_text("NAME = (\n", encoding="utf-8")
    with pytest.raises(DeclarationError, match="not valid Python"):
        read_declaration(folder)


def test_rule_messages_use_forward_slashes_on_every_system(tmp_path: Path) -> None:
    shutil.copytree(ROOT / "core", tmp_path / "core")
    write(tmp_path, "app/x.py", "Q = 'DELETE FROM t'\n")
    found = [v.detail for v in run_all(tmp_path)]
    assert found == ["app/x.py holds SQL; only modules touch data, through their own tables"]


def test_a_class_may_use_its_own_private_attributes_and_a_parameter_may_shadow_a_module(tmp_path: Path) -> None:
    code = (
        "import math\n\n\nclass Box:\n    def __init__(self):\n        self._n = 1\n\n    def n(self):\n"
        "        return self._n\n\n\ndef area(math):\n    return math\n"
    )
    make_module(tmp_path, "fit", files={"box.py": code})
    assert run_all(tmp_path) == []


def test_marked_tests_that_still_run_count(tmp_path: Path) -> None:
    text = "import pytest\n\n__test__ = True\n\n@pytest.mark.parametrize('x', [1])\ndef test_a(x):\n    assert x\n"
    (make_module(tmp_path, "fit") / "tests" / "test_fit_example.py").write_text(text, encoding="utf-8")
    assert run_all(tmp_path) == []


@pytest.mark.parametrize("test", ["", "modules/fit/tests/../../other/tests/test_x.py", "/abs/test_x.py"])
def test_register_entries_with_odd_test_paths_are_refused_not_crashed(tmp_path: Path, test: str) -> None:
    make_module(tmp_path, "fit")
    entry = {"source": "v1", "tests": (test,)}
    write(tmp_path, "standards/reuse.py", f"REUSED = {{'modules/fit/x.py:f': {entry!r}}}\n")
    assert {v.rule for v in run_all(tmp_path)} == {"S8 reuse"}


def test_a_web_method_name_on_its_own_is_not_sql(tmp_path: Path) -> None:
    write(tmp_path, "app/routes.py", 'def is_delete(method: str) -> bool:\n    return method == "DELETE"\n')
    assert run_all(tmp_path) == []


@pytest.mark.parametrize(
    ("files", "detail"),
    [
        ({"0001_a.sql": "CREATE TABLE fit_a (id INTEGER);", "0003_b.sql": "SELECT 1;"}, "no gap or repeat"),
        ({"0001_a.sql": "CREATE TABLE fit_a (id INTEGER);", "0001_b.sql": "SELECT 1;"}, "no gap or repeat"),
        ({"0001_a.sql": "BEGIN; CREATE TABLE fit_a (id INTEGER); COMMIT;"}, "controls transactions"),
    ],
)
def test_migration_mistakes_are_caught_before_they_run(tmp_path: Path, files: dict, detail: str) -> None:
    make_module(tmp_path, "fit", tables=("fit_a",), files={f"migrations/{k}": v for k, v in files.items()})
    assert any(detail in v.detail for v in run_all(tmp_path) if v.rule == "S5 tables")


@pytest.mark.parametrize(
    "text", ['"""Handles DELETE requests."""\n', 'ALLOW = "GET, POST, DELETE"\n', 'LABELS = ("UPDATE profile",)\n']
)
def test_ordinary_app_text_with_capital_words_is_not_sql(tmp_path: Path, text: str) -> None:
    write(tmp_path, "app/web.py", text)
    assert run_all(tmp_path) == []


@pytest.mark.parametrize(
    "text",
    [
        "import pytest\n\ndef test_a():\n    pytest.skip('later')\n",
        "def test_a():\n    pass\n",
        "import pytest\n\n@pytest.mark.parametrize('x', argvalues=[])\ndef test_a(x):\n    assert x\n",
    ],
)
def test_tests_that_check_nothing_do_not_count(tmp_path: Path, text: str) -> None:
    (make_module(tmp_path, "fit") / "tests" / "test_fit_example.py").write_text(text, encoding="utf-8")
    assert {v.rule for v in run_all(tmp_path)} == {"S2 layout"}


def test_a_test_that_fails_on_purpose_counts(tmp_path: Path) -> None:
    text = "import pytest\n\ndef test_a():\n    if 1 > 2:\n        pytest.fail('maths broke')\n"
    (make_module(tmp_path, "fit") / "tests" / "test_fit_example.py").write_text(text, encoding="utf-8")
    assert run_all(tmp_path) == []
