"""Record a fingerprint of every function in the old repos, so copies into v3 are caught.

Usage: python -m tools.fingerprint_old_repos <old repo folder> [<old repo folder> ...]
Writes standards/old_fingerprints.json.
"""

import json
import sys
from pathlib import Path

from standards.fingerprint import fingerprints

OUTPUT = Path(__file__).resolve().parents[1] / "standards" / "old_fingerprints.json"


def collect(repos: list[Path]) -> dict[str, str]:
    """Return {fingerprint: repo/file:function} for every Python file in the given repos."""
    found: dict[str, str] = {}
    for repo in repos:
        for path in sorted(repo.rglob("*.py")):
            if any(part in (".git", "node_modules", ".venv") for part in path.parts):
                continue
            for digest, name in fingerprints(path).items():
                found.setdefault(digest, f"{repo.name}/{path.relative_to(repo)}:{name}")
    return found


def main() -> int:
    """Write the fingerprint file and report how many functions were recorded."""
    found = collect([Path(arg) for arg in sys.argv[1:]])
    OUTPUT.write_text(json.dumps(dict(sorted(found.items())), indent=0) + "\n", encoding="utf-8")
    print(f"Recorded {len(found)} functions to {OUTPUT.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
