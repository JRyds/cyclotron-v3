"""Register of old code (v1 or v2) deliberately reused in v3. Anything not listed here may not be copied.

Each entry: fingerprint -> where it came from, where it now lives, and the v3 tests that cover it.
"""

REUSED: dict[str, dict[str, object]] = {}
