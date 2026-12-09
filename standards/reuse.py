"""Register of old code (v1 or v2) deliberately reused in v3. Anything not listed here may not be copied.

Each entry: "file:function" in v3 -> where it matches in the old repos, why it is here, and the tests that cover it.
"""

REUSED: dict[str, dict[str, object]] = {
    "core/db.py:transaction": {
        "source": "cyclotron-v2/backend/storage/database.py:session",
        "why": "Standard commit-or-roll-back pattern, written fresh; matches v2's because the pattern is standard.",
        "tests": ("tests/test_core_db.py",),
    },
}
