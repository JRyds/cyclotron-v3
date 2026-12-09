"""Shared test setup. Module tests get a database connection limited to their own module's tables."""

from pathlib import Path

import pytest

from core.access import open_module

ROOT = Path(__file__).resolve().parent


@pytest.fixture
def module_db(request: pytest.FixtureRequest, tmp_path: Path):
    """Give a module's test a fresh, migrated database it can use only through its own tables."""
    parts = Path(str(request.path)).resolve().relative_to(ROOT).parts
    if parts[0] != "modules":
        raise RuntimeError("module_db is only for tests inside a module")
    conn = open_module(parts[1], ROOT, tmp_path / "test.db")
    yield conn
    conn.close()
