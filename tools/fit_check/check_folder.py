"""Add every .fit file in a folder to a throwaway database through the FIT module and report. Exit code 1 = fail.

Usage: python -m tools.fit_check.check_folder <folder>

Files in athlete_<n> subfolders go to athlete n, others to athlete 1. A file fails if it is refused, if what is
stored differs from the file, if adding it a second time is not reported as a duplicate, or if it has no session.
Decode errors are listed but are not failures: Garmin's advice is to keep what decoded.
"""

import sys
import tempfile
import time
from pathlib import Path

from core.access import open_module
from modules.fit.interface import ADDED, DUPLICATE, fit_content, fit_file, fit_messages, import_fit

ROOT = Path(__file__).resolve().parents[2]


def athlete_of(path: Path) -> int:
    """Return the athlete number from an athlete_<n> folder name, or 1."""
    name = path.parent.name
    return int(name.split("_", 1)[1]) if name.startswith("athlete_") and name[8:].isdigit() else 1


def check_file(conn, path: Path) -> tuple[list[str], list[str]]:
    """Return the failures and the decode errors for one file."""
    content, athlete = path.read_bytes(), athlete_of(path)
    result = import_fit(conn, athlete, content, path.name)
    if result.status != ADDED or result.file_id is None:
        return [f"{path.name}: {result.status} {result.reason}".strip()], []
    failures = []
    if fit_content(conn, result.file_id) != content:
        failures.append(f"{path.name}: stored bytes differ from the file")
    if import_fit(conn, athlete, content, path.name).status != DUPLICATE:
        failures.append(f"{path.name}: adding it again was not reported as a duplicate")
    if not fit_messages(conn, result.file_id, "session"):
        failures.append(f"{path.name}: no session")
    stored = fit_file(conn, result.file_id)
    errors = [f"{path.name}: {e}" for e in stored.decode_errors] if stored else []
    return failures, errors


def check_folder(folder: Path) -> tuple[int, list[str], list[str]]:
    """Return how many files were checked, the failures and the decode errors."""
    files = sorted(folder.rglob("*.fit"))
    failures, errors = [], []
    with tempfile.TemporaryDirectory() as scratch:
        conn = open_module("fit", ROOT, Path(scratch) / "check.db")
        try:
            for path in files:
                bad, noted = check_file(conn, path)
                failures += bad
                errors += noted
        finally:
            conn.close()
    return len(files), failures, errors


def main() -> int:
    """Run the check and print the result."""
    started = time.monotonic()
    count, failures, errors = check_folder(Path(sys.argv[1]))
    print(f"{count} files checked in {time.monotonic() - started:.0f} s")
    print("\n".join(f"  decode error kept: {e}" for e in errors))
    if failures or not count:
        print("FAIL" if count else "FAIL - no .fit files found")
        print("\n".join(f"  - {f}" for f in failures))
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
