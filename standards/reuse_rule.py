"""S8: old code gets into v3 only when it is in the reuse register and covered by a named test."""

import ast
import json
from pathlib import Path

from standards.fingerprint import file_units, function_fingerprints, is_copy
from standards.repo import python_files
from standards.violation import Violation


def _register(root: Path) -> dict[str, dict]:
    """Read REUSED from standards/reuse.py without running it."""
    path = root / "standards" / "reuse.py"
    if not path.is_file():
        return {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        target = node.target if isinstance(node, ast.AnnAssign) else None
        if isinstance(node, ast.Assign):
            target = node.targets[0]
        if isinstance(target, ast.Name) and target.id == "REUSED" and node.value is not None:
            return ast.literal_eval(node.value)
    return {}


def _test_uses(test_file: Path, name: str) -> bool:
    """Return True if a test function in the file actually refers to the named function in its code."""
    for node in ast.walk(ast.parse(test_file.read_text(encoding="utf-8-sig"))):
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            for inner in ast.walk(node):
                if (
                    isinstance(inner, ast.Name)
                    and inner.id == name
                    or isinstance(inner, ast.Attribute)
                    and inner.attr == name
                ):
                    return True
    return False


def _entry_problems(root: Path, key: str, entry: dict) -> list[str]:
    """Return what is wrong with one register entry: its tests must be module tests that name the function."""
    function = key.rsplit(":", 1)[-1]
    if function == "*":
        function = str(entry.get("function", ""))
    tests = entry.get("tests", ())
    if not entry.get("source") or not tests:
        return [f"register entry {key} needs a source and at least one test"]
    problems = []
    for test in tests:
        path = root / str(test)
        parts = Path(str(test)).parts
        module_test = len(parts) == 4 and parts[0] == "modules" and parts[2] == "tests"
        core_test = len(parts) == 2 and parts[0] == "tests" and key.startswith("core/")
        if not (module_test or core_test) or not parts[-1].startswith("test_"):
            problems.append(f"register entry {key}: {test} is not a test file for that code")
        elif not path.is_file() or not _test_uses(path, function.split(".")[-1].split("#")[0]):
            problems.append(f"register entry {key}: {test} is missing or has no running test that uses {function}")
    return problems


def check_reuse(root: Path) -> list[Violation]:
    """S8: every function that copies old code is registered, and every entry is covered by a real test."""
    old_path = root / "standards" / "old_fingerprints.json"
    old = json.loads(old_path.read_text(encoding="utf-8")) if old_path.is_file() else {"common": [], "functions": {}}
    common = set(old["common"])
    register = _register(root)
    out = []
    for path in python_files(root):
        rel = path.relative_to(root)
        matched = set()
        for name, hashes in function_fingerprints(path).items():
            source = next((fid for fid, h in old["functions"].items() if is_copy(hashes, h, common)), None)
            matched.add(source)
            if source and f"{rel}:{name}" not in register:
                out.append(Violation("S8 reuse", f"{rel}:{name} copies {source} without a register entry"))
        whole = file_units(path)
        for fid, hashes in old["functions"].items():
            if (
                fid not in matched
                and is_copy(sorted(whole), hashes, common, share=0.8, least=5)
                and f"{rel}:*" not in register
            ):
                out.append(Violation("S8 reuse", f"{rel} holds a split-up copy of {fid} without a register entry"))
    for key, entry in sorted(register.items()):
        out.extend(Violation("S8 reuse", p) for p in _entry_problems(root, key, entry))
    return out
