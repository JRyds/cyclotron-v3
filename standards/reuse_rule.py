"""S8: old code gets into v3 only when it is in the reuse register and covered by named v3 tests."""

import ast
import json
from pathlib import Path

from standards.fingerprint import fingerprints
from standards.violation import Violation

APP_FOLDERS = ("core", "modules")


def _register(root: Path) -> dict[str, dict]:
    """Read REUSED from standards/reuse.py without running it."""
    path = root / "standards" / "reuse.py"
    if not path.is_file():
        return {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        target = (
            node.target
            if isinstance(node, ast.AnnAssign)
            else (node.targets[0] if isinstance(node, ast.Assign) else None)
        )
        if isinstance(target, ast.Name) and target.id == "REUSED" and node.value is not None:
            return ast.literal_eval(node.value)
    return {}


def check_reuse(root: Path) -> list[Violation]:
    """S8: every function matching old code is registered, and every registered entry names existing tests."""
    old_path = root / "standards" / "old_fingerprints.json"
    old = json.loads(old_path.read_text(encoding="utf-8")) if old_path.is_file() else {}
    register = _register(root)
    out = []
    for folder in APP_FOLDERS:
        for path in sorted((root / folder).rglob("*.py")) if (root / folder).is_dir() else []:
            for digest, name in fingerprints(path).items():
                if digest in old and digest not in register:
                    rel = path.relative_to(root)
                    out.append(Violation("S8 reuse", f"{rel}:{name} copies {old[digest]} without a register entry"))
    for digest, entry in sorted(register.items()):
        tests = entry.get("tests", ())
        if not tests:
            out.append(Violation("S8 reuse", f"register entry {digest} names no tests"))
        for test in tests:
            if not (root / str(test)).is_file():
                out.append(Violation("S8 reuse", f"register entry {digest} names missing test {test}"))
    return out
