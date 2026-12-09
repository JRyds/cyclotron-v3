"""Add a FIT file for an athlete: check it, decode it and store it with its messages in one transaction."""

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from core.db import transaction
from modules.fit import store
from modules.fit.decode import Decoded, NotAFitFile, decode, sdk_version
from modules.fit.sessions import build_missing_session, session_numbers
from modules.fit.values import clean_message

MAX_BYTES = 64 * 1024 * 1024  # far above any real activity file; stops a wrong file filling the database
ADDED, DUPLICATE, REFUSED = "added", "duplicate", "refused"


@dataclass(frozen=True)
class ImportResult:
    """What happened to a file: added, duplicate (same bytes already stored for the athlete) or refused."""

    status: str
    file_id: int | None = None
    reason: str = ""


def _refusal(content: bytes, decoded: Decoded | None) -> str:
    """Return why a file cannot be stored, or an empty string."""
    if decoded is None:
        return "not a FIT file"
    if not decoded.is_activity:
        return f"not an activity file (FIT file type {decoded.file_id.get('type')!r})"
    if not decoded.messages.get("session") and not decoded.messages.get("record"):
        return "holds no sessions or records"
    return ""


def _message_groups(decoded: Decoded) -> tuple[dict[str, list[tuple]], int]:
    """Return each message type's messages as (session_no, fields), and the number of unnamed fields left out."""
    owners = session_numbers(decoded.messages)
    groups: dict[str, list[tuple]] = {}
    unnamed = 0
    for name, items in decoded.messages.items():
        for raw, session_no in zip(items, owners[name], strict=True):
            fields, skipped = clean_message(name, raw)
            unnamed += skipped
            groups.setdefault(name, []).append((session_no, fields))
    return groups, unnamed


def _file_values(athlete_id: int, name: str, content: bytes, decoded: Decoded, built: bool) -> dict:
    """Return the fit_files row for a decoded file, without the unnamed-field count."""
    file_id, _ = clean_message("file_id", decoded.file_id)
    session, _ = clean_message("session", (decoded.messages.get("session") or [{}])[0])
    return {
        "athlete_id": athlete_id,
        "sha256": hashlib.sha256(content).hexdigest(),
        "original_name": name,
        "content": content,
        "size_bytes": len(content),
        "manufacturer": file_id.get("manufacturer"),
        "product": file_id.get("product"),
        "serial_number": file_id.get("serial_number"),
        "time_created_utc": file_id.get("time_created") if isinstance(file_id.get("time_created"), str) else None,
        "start_utc": session.get("start_time") if isinstance(session.get("start_time"), str) else None,
        "sport": session.get("sport"),
        "sub_sport": session.get("sub_sport"),
        "session_built": int(built),
        "decode_errors": json.dumps(decoded.errors),
        "undocumented_messages": decoded.undocumented_messages,
        "sdk_version": sdk_version(),
    }


def import_fit(
    conn: sqlite3.Connection, athlete_id: int, content: bytes, name: str, now: datetime | None = None
) -> ImportResult:
    """Store a FIT activity file for an athlete.

    The same bytes twice are stored once. Anything that is not a readable activity file is refused with the
    reason, and nothing is written.
    """
    if len(content) > MAX_BYTES:
        return ImportResult(REFUSED, reason=f"larger than {MAX_BYTES // (1024 * 1024)} MB")
    existing = store.existing_id(conn, athlete_id, hashlib.sha256(content).hexdigest())
    if existing is not None:
        return ImportResult(DUPLICATE, existing)
    try:
        decoded: Decoded | None = decode(content)
    except NotAFitFile:
        decoded = None
    reason = _refusal(content, decoded)
    if reason or decoded is None:
        return ImportResult(REFUSED, reason=reason)
    built = build_missing_session(decoded.messages)
    groups, unnamed = _message_groups(decoded)
    values = _file_values(athlete_id, name, content, decoded, built)
    values["unnamed_fields"] = unnamed
    values["imported_utc"] = (now or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="seconds")
    values["imported_utc"] = values["imported_utc"].replace("+00:00", "Z")
    with transaction(conn):
        file_id = store.insert_file(conn, values)
        for message, items in groups.items():
            store.insert_messages(conn, file_id, message, items)
    return ImportResult(ADDED, file_id)


def delete_fit(conn: sqlite3.Connection, file_id: int) -> bool:
    """Delete a stored file and all its messages. Return True if it existed."""
    with transaction(conn):
        return store.remove(conn, file_id)
