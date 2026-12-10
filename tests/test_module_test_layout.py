"""Two modules with same-named test files must both run, so module tests never clash in CI."""

import subprocess
import sys
from pathlib import Path

from tests.helpers import ROOT, make_module


def test_same_named_test_files_in_two_modules_both_run(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text((ROOT / "pyproject.toml").read_text(encoding="utf-8"), encoding="utf-8")
    for name in ("fit", "health"):
        folder = make_module(tmp_path, name)
        (folder / "tests" / "test_basic.py").write_text("def test_basic():\n    assert True\n", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "modules", "-p", "no:cacheprovider"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "4 passed" in result.stdout
