"""Record statement fingerprints of every function in the old repos, so copies into v3 are caught.

Usage: python -m tools.fingerprint_old_repos <old repo folder> [<old repo folder> ...]
Writes standards/old_fingerprints.json.
"""

import json
import sys
from collections import Counter
from pathlib import Path

from standards.fingerprint import function_fingerprints

OUTPUT = Path(__file__).resolve().parents[1] / "standards" / "old_fingerprints.json"
COMMON_IN = 15  # a statement seen in this many old functions is too ordinary to count as copying


def collect(repos: list[Path]) -> dict[str, object]:
    """Return the old functions' statement hashes, plus the hashes too common to count."""
    functions: dict[str, list[str]] = {}
    for repo in repos:
        for path in sorted(repo.rglob("*.py")):
            if any(part in (".git", "node_modules", ".venv") for part in path.parts):
                continue
            for name, hashes in function_fingerprints(path).items():
                functions[f"{repo.name}/{path.relative_to(repo).as_posix()}:{name}"] = hashes
    counts = Counter(h for hashes in functions.values() for h in hashes)
    return {"common": sorted(h for h, n in counts.items() if n >= COMMON_IN), "functions": functions}


def main() -> int:
    """Write the fingerprint file and report how many functions were recorded."""
    data = collect([Path(arg) for arg in sys.argv[1:]])
    OUTPUT.write_text(json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Recorded {len(data['functions'])} functions, {len(data['common'])} common statements")
    return 0


if __name__ == "__main__":
    sys.exit(main())
