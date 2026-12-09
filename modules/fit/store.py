"""All SQL for the FIT module's two tables."""

import json
import sqlite3
from dataclasses import dataclass

from modules.fit.values import message_time

FILE_COLUMNS = (
    "athlete_id, sha256, original_name, content, size_bytes, manufacturer, product, serial_number, "
    "time_created_utc, start_utc, sport, sub_sport, session_built, decode_errors, undocumented_messages, "
    "unnamed_fields, sdk_version, imported_utc"
)
SUMMARY_COLUMNS = (
    "id, athlete_id, original_name, size_bytes, manufacturer, product, serial_number, time_created_utc, start_utc, "
    "sport, sub_sport, session_built, decode_errors, undocumented_messages, unnamed_fields, sdk_version, imported_utc"
)


@dataclass(frozen=True)
class FitFile:
    """What is stored about one FIT file, without its bytes or messages."""

    id: int
    athlete_id: int
    original_name: str
    size_bytes: int
    manufacturer: int | None
    product: int | None
    serial_number: int | None
    time_created_utc: str | None
    start_utc: str | None
    sport: int | None
    sub_sport: int | None
    session_built: bool
    decode_errors: tuple[str, ...]
    undocumented_messages: int
    unnamed_fields: int
    sdk_version: str
    imported_utc: str


@dataclass(frozen=True)
class FitMessage:
    """One decoded message: its place in the file, its session, its UTC time and its fields."""

    position: int
    session_no: int | None
    time_utc: str | None
    fields: dict


def _first(conn: sqlite3.Connection, sql: str, params: tuple) -> sqlite3.Row | None:
    """Return the first row a query gives, or None."""
    return next(iter(conn.execute(sql, params)), None)


def _file(row: sqlite3.Row) -> FitFile:
    """Build a FitFile from a summary row."""
    values = dict(row)
    values["session_built"] = bool(values["session_built"])
    values["decode_errors"] = tuple(json.loads(values["decode_errors"]))
    return FitFile(**values)


def existing_id(conn: sqlite3.Connection, athlete_id: int, sha256: str) -> int | None:
    """Return the id of the athlete's file with these exact bytes, if already stored."""
    found = _first(conn, "SELECT id FROM fit_files WHERE athlete_id = ? AND sha256 = ?", (athlete_id, sha256))
    return found["id"] if found is not None else None


def insert_file(conn: sqlite3.Connection, values: dict) -> int:
    """Store a file's row and return its id."""
    names = [n.strip() for n in FILE_COLUMNS.split(",")]
    marks = ", ".join("?" for _ in names)
    cursor = conn.execute(f"INSERT INTO fit_files ({FILE_COLUMNS}) VALUES ({marks})", [values[n] for n in names])
    return int(cursor.lastrowid)


def insert_messages(conn: sqlite3.Connection, file_id: int, message: str, items: list[tuple]) -> None:
    """Store one message type of a file, given as (session_no, fields) per message in file order."""
    columns = sorted({key for _, fields in items for key in fields})
    rows = [[fields.get(c) for c in columns] for _, fields in items]
    sql = (
        "INSERT INTO fit_messages (file_id, message, message_count, columns, rows, session_nos) "
        "VALUES (?, ?, ?, ?, ?, ?)"
    )
    conn.execute(sql, (file_id, message, len(items), _json(columns), _json(rows), _json([n for n, _ in items])))


def _json(value: object) -> str:
    """Return compact JSON, refusing NaN and infinity, which JSON cannot hold."""
    return json.dumps(value, allow_nan=False, separators=(",", ":"))


def files_of(conn: sqlite3.Connection, athlete_id: int) -> list[FitFile]:
    """Return an athlete's files, newest ride first."""
    rows = conn.execute(
        f"SELECT {SUMMARY_COLUMNS} FROM fit_files WHERE athlete_id = ? ORDER BY start_utc DESC, id DESC", (athlete_id,)
    )
    return [_file(r) for r in rows]


def file_by_id(conn: sqlite3.Connection, file_id: int) -> FitFile | None:
    """Return one file's summary, or None."""
    found = _first(conn, f"SELECT {SUMMARY_COLUMNS} FROM fit_files WHERE id = ?", (file_id,))
    return _file(found) if found is not None else None


def content_of(conn: sqlite3.Connection, file_id: int) -> bytes | None:
    """Return a file's original bytes, or None."""
    found = _first(conn, "SELECT content FROM fit_files WHERE id = ?", (file_id,))
    return bytes(found["content"]) if found is not None else None


def messages_of(conn: sqlite3.Connection, file_id: int, message: str) -> list[FitMessage]:
    """Return a file's messages of one type, in file order. Fields a message did not hold are left out."""
    sql = "SELECT columns, rows, session_nos FROM fit_messages WHERE file_id = ? AND message = ?"
    found = _first(conn, sql, (file_id, message))
    if found is None:
        return []
    columns = json.loads(found["columns"])
    pairs = zip(json.loads(found["rows"]), json.loads(found["session_nos"]), strict=True)
    out = []
    for position, (values, session_no) in enumerate(pairs):
        fields = {c: v for c, v in zip(columns, values, strict=True) if v is not None}
        out.append(FitMessage(position, session_no, message_time(fields), fields))
    return out


def message_counts(conn: sqlite3.Connection, file_id: int) -> dict[str, int]:
    """Return how many messages of each type a file holds."""
    rows = conn.execute(
        "SELECT message, message_count FROM fit_messages WHERE file_id = ? ORDER BY message", (file_id,)
    )
    return {r["message"]: r["message_count"] for r in rows}


def remove(conn: sqlite3.Connection, file_id: int) -> bool:
    """Delete a file and its messages. Return True if it existed."""
    return conn.execute("DELETE FROM fit_files WHERE id = ?", (file_id,)).rowcount > 0
