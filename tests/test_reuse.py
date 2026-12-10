"""Old code copied into v3 is caught even when renamed, padded or partly rewritten, wherever it is put."""

from pathlib import Path

import pytest

from tests.helpers import ROOT, make_module, rules_broken, write

# A real v1 function (app/vo2max.py: ride_w_per_kg), with every name changed.
RENAMED = '''
def five_min_per_kg(data: dict):
    """Renamed copy."""
    w = (data.get("efforts") or {}).get(SECONDS)
    kg = data.get("kg_used")
    if not w or not kg:
        return None
    return w / kg, w, kg
'''
COPIES = {
    "renamed": RENAMED,
    "padded with pass": RENAMED.replace("    kg = data", "    pass\n    kg = data"),
    "condition rewritten": RENAMED.replace("if not w or not kg:", "if not (w and kg):"),
}


def _with_real_fingerprints(root: Path) -> None:
    """Give an example repo the real fingerprints of the old repos."""
    write(
        root,
        "standards/old_fingerprints.json",
        (ROOT / "standards" / "old_fingerprints.json").read_text(encoding="utf-8"),
    )


@pytest.mark.parametrize("case", sorted(COPIES))
def test_copies_in_a_module_are_caught(tmp_path: Path, case: str) -> None:
    _with_real_fingerprints(tmp_path)
    make_module(tmp_path, "metrics", files={"vo2.py": COPIES[case]})
    assert "S8 reuse" in rules_broken(tmp_path)


@pytest.mark.parametrize("place", ["tools/vo2.py", "standards/vo2.py", "tests/vo2.py", "core/vo2.py"])
def test_copies_outside_modules_are_caught(tmp_path: Path, place: str) -> None:
    _with_real_fingerprints(tmp_path)
    write(tmp_path, place, RENAMED)
    assert "S8 reuse" in rules_broken(tmp_path)


def _register(root: Path, test_path: str) -> None:
    """Register the copy in modules/metrics/vo2.py with one named test."""
    entry = {"source": "v1 app/vo2max.py", "tests": (test_path,)}
    write(root, "standards/reuse.py", f"REUSED = {{'modules/metrics/vo2.py:five_min_per_kg': {entry!r}}}\n")


def test_register_entry_needs_a_real_module_test(tmp_path: Path) -> None:
    _with_real_fingerprints(tmp_path)
    make_module(tmp_path, "metrics", files={"vo2.py": RENAMED})
    _register(tmp_path, "pyproject.toml")
    assert "S8 reuse" in rules_broken(tmp_path)


def test_register_entry_test_must_name_the_function(tmp_path: Path) -> None:
    _with_real_fingerprints(tmp_path)
    make_module(tmp_path, "metrics", files={"vo2.py": RENAMED})
    _register(tmp_path, "modules/metrics/tests/test_metrics_example.py")
    assert "S8 reuse" in rules_broken(tmp_path)


def test_registered_and_tested_copy_passes(tmp_path: Path) -> None:
    _with_real_fingerprints(tmp_path)
    make_module(
        tmp_path,
        "metrics",
        files={
            "vo2.py": RENAMED,
            "tests/test_vo2.py": (
                "from modules.metrics.vo2 import five_min_per_kg\n\n\n"
                "def test_vo2():\n    assert five_min_per_kg({}) is None\n"
            ),
        },
    )
    _register(tmp_path, "modules/metrics/tests/test_vo2.py")
    assert rules_broken(tmp_path) == set()


SPLIT_COPY = """
def first(data):
    w = (data.get("efforts") or {}).get(SECONDS)
    kg = data.get("kg_used")
    return w, kg


def second(w, kg):
    if not w or not kg:
        return None
    return w / kg, w, kg
"""


def test_copy_split_into_two_helpers_is_caught(tmp_path: Path) -> None:
    _with_real_fingerprints(tmp_path)
    make_module(tmp_path, "metrics", files={"vo2.py": SPLIT_COPY})
    assert "S8 reuse" in rules_broken(tmp_path)


def test_register_test_that_only_mentions_the_name_in_a_comment_fails(tmp_path: Path) -> None:
    _with_real_fingerprints(tmp_path)
    files = {"vo2.py": RENAMED, "tests/test_vo2.py": "# five_min_per_kg\n\n\ndef test_nothing():\n    assert True\n"}
    make_module(tmp_path, "metrics", files=files)
    _register(tmp_path, "modules/metrics/tests/test_vo2.py")
    assert "S8 reuse" in rules_broken(tmp_path)


VO2_TEST = (
    "from modules.metrics.vo2 import five_min_per_kg\n\n\ndef test_vo2():\n    assert five_min_per_kg({}) is None\n"
)
BAD_REGISTER_TESTS = {
    "a test in another module": (
        "modules/other/tests/test_vo2.py",
        "def test_vo2():\n    five_min_per_kg = None\n    assert five_min_per_kg is None\n",
    ),
    "a skipped test": (
        "modules/metrics/tests/test_vo2.py",
        "import pytest\n\n\n@pytest.mark.skip\ndef test_vo2():\n    five_min_per_kg = 1\n",
    ),
    "a file switched off": ("modules/metrics/tests/test_vo2.py", "__test__ = False\n" + VO2_TEST),
}


@pytest.mark.parametrize("case", sorted(BAD_REGISTER_TESTS))
def test_register_entry_test_must_be_a_running_test_of_that_module(tmp_path: Path, case: str) -> None:
    path, text = BAD_REGISTER_TESTS[case]
    _with_real_fingerprints(tmp_path)
    make_module(tmp_path, "metrics", files={"vo2.py": RENAMED})
    make_module(tmp_path, "other")
    write(tmp_path, path, text)
    _register(tmp_path, path)
    assert rules_broken(tmp_path) == {"S8 reuse"}


def test_register_entry_may_point_to_a_test_in_a_subfolder_of_the_module(tmp_path: Path) -> None:
    _with_real_fingerprints(tmp_path)
    make_module(tmp_path, "metrics", files={"vo2.py": RENAMED, "tests/unit/test_vo2.py": VO2_TEST})
    _register(tmp_path, "modules/metrics/tests/unit/test_vo2.py")
    assert rules_broken(tmp_path) == set()


def test_split_copy_registered_with_star_passes(tmp_path: Path) -> None:
    _with_real_fingerprints(tmp_path)
    test = "from modules.metrics.vo2 import second\n\n\ndef test_second():\n    assert second(0, 0) is None\n"
    make_module(tmp_path, "metrics", files={"vo2.py": SPLIT_COPY, "tests/test_vo2.py": test})
    entry = {"source": "v1 app/vo2max.py", "function": "second", "tests": ("modules/metrics/tests/test_vo2.py",)}
    write(tmp_path, "standards/reuse.py", f"REUSED = {{'modules/metrics/vo2.py:*': {entry!r}}}\n")
    assert rules_broken(tmp_path) == set()
