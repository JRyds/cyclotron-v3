"""The database itself refuses rows that break the FIT tables' rules, whatever the code does.

Each case starts from a row the database accepts and breaks one rule, so every CHECK constraint is shown to work
on its own (a missing file row cannot stand in for it).
"""

import sqlite3

import pytest

FILE_ROW = {
    "athlete_id": 1,
    "sha256": "0" * 64,
    "original_name": "a.fit",
    "content": b"\x01\x02",
    "size_bytes": 2,
    "session_built": 0,
    "decode_errors": "[]",
    "undocumented_messages": 0,
    "unnamed_fields": 0,
    "sdk_version": "21.222.0",
    "imported_utc": "2026-12-10T00:00:00Z",
}
MESSAGE_ROW = {
    "message": "record",
    "message_count": 2,
    "columns": '["power"]',
    "rows": "[[1], [2]]",
    "session_nos": "[0, 0]",
}


def _insert(conn, table: str, row: dict):
    """Insert one row with its columns named."""
    names = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    return conn.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})", tuple(row.values()))


def test_good_rows_are_accepted(module_db):
    file_id = _insert(module_db, "fit_files", FILE_ROW).lastrowid
    _insert(module_db, "fit_messages", MESSAGE_ROW | {"file_id": file_id})
    assert module_db.execute("SELECT COUNT(*) FROM fit_messages").fetchone()[0] == 1


BAD_FILE_ROWS = {
    "sha256 too short": {"sha256": "abc"},
    "size does not match content": {"size_bytes": 3},
    "session_built not 0 or 1": {"session_built": 2},
    "decode_errors not JSON": {"decode_errors": "not json"},
    "negative undocumented count": {"undocumented_messages": -1},
    "negative unnamed count": {"unnamed_fields": -1},
}


@pytest.mark.parametrize("case", sorted(BAD_FILE_ROWS))
def test_each_rule_on_fit_files_is_enforced(module_db, case: str):
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(module_db, "fit_files", FILE_ROW | BAD_FILE_ROWS[case])


BAD_MESSAGE_ROWS = {
    "no messages": {"message_count": 0, "rows": "[]", "session_nos": "[]"},
    "columns not a list": {"columns": '{"power": 1}'},
    "columns not JSON": {"columns": "power"},
    "rows not JSON": {"rows": "rows"},
    "rows count differs": {"rows": "[[1]]"},
    "session numbers count differs": {"session_nos": "[0]"},
    "session numbers not JSON": {"session_nos": "zero"},
}


@pytest.mark.parametrize("case", sorted(BAD_MESSAGE_ROWS))
def test_each_rule_on_fit_messages_is_enforced(module_db, case: str):
    file_id = _insert(module_db, "fit_files", FILE_ROW).lastrowid
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(module_db, "fit_messages", MESSAGE_ROW | {"file_id": file_id} | BAD_MESSAGE_ROWS[case])


def test_messages_need_a_stored_file(module_db):
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        _insert(module_db, "fit_messages", MESSAGE_ROW | {"file_id": 999})
