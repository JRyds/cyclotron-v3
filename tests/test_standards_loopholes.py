"""Every way the independent review got broken code past the standards, now caught. One case per loophole."""

from pathlib import Path

import pytest

from tests.helpers import make_module, rules_broken, write


def two_modules(root: Path, health_files: dict, health_deps=()) -> None:
    """Make a fit module owning fit_file, and a health module holding the code under test."""
    make_module(root, "fit", tables=("fit_file",))
    make_module(root, "fitness")
    make_module(root, "health", depends_on=health_deps, files=health_files)


IMPORT_LOOPHOLES = {
    "relative import of another module": "from ..fit.reader import parse\n",
    "relative import of prefix-named module": "from ..fitness.private import SECRET\n",
    "importlib.import_module": "import importlib\nreader = importlib.import_module('modules.fit.reader')\n",
    "__import__": "r = __import__('modules.fit.reader', fromlist=['x'])\n",
    "exec": "exec('import modules.fit.reader')\n",
    "prefix-named module": "from modules.fitness.private import SECRET\n",
    "private name from interface": "from modules.fit.interface import _x\n",
    "name not in __all__": "from modules.fit.interface import hidden\n",
    "imports standards": "from standards.rules import run_all\n",
}


@pytest.mark.parametrize("case", sorted(IMPORT_LOOPHOLES))
def test_import_loopholes(tmp_path: Path, case: str) -> None:
    two_modules(tmp_path, {"service.py": IMPORT_LOOPHOLES[case]}, health_deps=("fit",))
    assert "S3 imports" in rules_broken(tmp_path)


def test_prefix_named_module_inside_its_own_folder(tmp_path: Path) -> None:
    make_module(tmp_path, "fitness")
    make_module(tmp_path, "fit", files={"evil.py": "from modules.fitness.private import SECRET\n"})
    assert "S3 imports" in rules_broken(tmp_path)


CORE_LOOPHOLES = {
    "importlib in core": "import importlib\nr = importlib.import_module('modules.fit.reader')\n",
    "relative import in core": "from ..modules.fit import reader\n",
}


@pytest.mark.parametrize("case", sorted(CORE_LOOPHOLES))
def test_core_loopholes(tmp_path: Path, case: str) -> None:
    write(tmp_path, "core/db.py", CORE_LOOPHOLES[case])
    assert "S7 core" in rules_broken(tmp_path)


TABLE_LOOPHOLES = {
    "upper case": "SQL = 'SELECT * FROM FIT_FILE'\n",
    "quoted": "SQL = 'SELECT * FROM \"fit_file\"'\n",
    "schema prefix": "SQL = 'SELECT * FROM main.fit_file'\n",
    "comma join": "SQL = 'SELECT * FROM x, fit_file'\n",
    "drop": "SQL = 'DROP TABLE IF EXISTS fit_file'\n",
    "index": "SQL = 'CREATE INDEX ix ON fit_file(id)'\n",
    "f-string": "T = 'fit'\n\n\ndef q(conn):\n    return conn.execute(f'SELECT * FROM {T}_file')\n",
    "concatenation": "def q(conn):\n    return conn.execute('SELECT * FROM fit_' + 'file')\n",
}


@pytest.mark.parametrize("case", sorted(TABLE_LOOPHOLES))
def test_table_use_loopholes(tmp_path: Path, case: str) -> None:
    two_modules(tmp_path, {"service.py": TABLE_LOOPHOLES[case]})
    assert "S5 tables" in rules_broken(tmp_path)


def test_sql_in_text_file(tmp_path: Path) -> None:
    two_modules(tmp_path, {"queries.txt": "SELECT * FROM fit_file"})
    assert "S5 tables" in rules_broken(tmp_path)


UNDECLARED_TABLES = {
    "service.py": "SQL = 'CREATE TABLE health_secret (id INTEGER)'\n",
    "migrations/0001_initial.sql": "CREATE VIRTUAL TABLE health_hidden USING fts5(a);",
    "migrations/0001_temp.sql": "CREATE TEMP TABLE health_hidden2 (a);",
    "migrations/0001_quoted.sql": 'CREATE TABLE "health_hidden3" (a);',
}


@pytest.mark.parametrize("rel", sorted(UNDECLARED_TABLES))
def test_undeclared_table_loopholes(tmp_path: Path, rel: str) -> None:
    make_module(tmp_path, "health", files={rel: UNDECLARED_TABLES[rel]})
    assert "S5 tables" in rules_broken(tmp_path)


def test_table_without_module_prefix(tmp_path: Path) -> None:
    make_module(tmp_path, "health", tables=("days",))
    assert "S5 tables" in rules_broken(tmp_path)


HIDING_PLACES = {
    "underscore folder in modules": "modules/_shared/x.py",
    "loose file in modules": "modules/helpers.py",
    "new top-level package": "lib/x.py",
    "file at repo root": "x.py",
}


@pytest.mark.parametrize("case", sorted(HIDING_PLACES))
def test_hiding_places(tmp_path: Path, case: str) -> None:
    make_module(tmp_path, "fit", tables=("fit_file",))
    write(tmp_path, HIDING_PLACES[case], "from modules.fit.reader import parse\nSQL = 'DELETE FROM fit_file'\n")
    assert rules_broken(tmp_path) & {"S1 declaration", "S9 repo layout"}


INTERFACE_LOOPHOLES = {
    "__all__ only in a comment": "# __all__ intentionally absent\n",
    "exposes a whole file": "from modules.fit import reader\n\n__all__ = ['reader']\n",
    "lists an undefined name": "__all__ = ['ghost']\n",
    "lists a private name": "def _x():\n    return 1\n\n\n__all__ = ['_x']\n",
}


@pytest.mark.parametrize("case", sorted(INTERFACE_LOOPHOLES))
def test_interface_loopholes(tmp_path: Path, case: str) -> None:
    folder = make_module(tmp_path, "fit", files={"reader.py": "def parse():\n    return 1\n"})
    (folder / "interface.py").write_text(INTERFACE_LOOPHOLES[case])
    assert "S2 layout" in rules_broken(tmp_path)


def test_empty_test_file(tmp_path: Path) -> None:
    folder = make_module(tmp_path, "fit")
    (folder / "tests" / "test_fit_example.py").write_text("")
    assert "S2 layout" in rules_broken(tmp_path)


DECLARATION_LOOPHOLES = {
    "code after the fields": 'NAME = "fit"\nPURPOSE = "x"\nDEPENDS_ON = ()\nOWNS_TABLES = ()\nimport os\n',
    "field changed later": 'NAME = "fit"\nPURPOSE = "x"\nDEPENDS_ON = ()\nOWNS_TABLES = ()\nDEPENDS_ON += ("g",)\n',
    "empty purpose": 'NAME = "fit"\nPURPOSE = ""\nDEPENDS_ON = ()\nOWNS_TABLES = ()\n',
    "purpose None": 'NAME = "fit"\nPURPOSE = None\nDEPENDS_ON = ()\nOWNS_TABLES = ()\n',
    "list not tuple": 'NAME = "fit"\nPURPOSE = "x"\nDEPENDS_ON = []\nOWNS_TABLES = ()\n',
    "name mismatch": 'NAME = "other"\nPURPOSE = "x"\nDEPENDS_ON = ()\nOWNS_TABLES = ()\n',
}


@pytest.mark.parametrize("case", sorted(DECLARATION_LOOPHOLES))
def test_declaration_loopholes(tmp_path: Path, case: str) -> None:
    folder = make_module(tmp_path, "fit")
    (folder / "module.py").write_text(DECLARATION_LOOPHOLES[case])
    assert "S1 declaration" in rules_broken(tmp_path)


def test_undeclared_loop_through_runtime_import(tmp_path: Path) -> None:
    make_module(tmp_path, "a", depends_on=("b",), files={"s.py": "from modules.b.interface import ping\n"})
    make_module(tmp_path, "b", files={"s.py": "import importlib\nimportlib.import_module('modules.a.interface')\n"})
    assert "S3 imports" in rules_broken(tmp_path)


def test_oversized_test_file(tmp_path: Path) -> None:
    write(tmp_path, "tests/test_big.py", "def test_f():\n" + "    x = 1\n" * 60)
    assert "S6 size" in rules_broken(tmp_path)
