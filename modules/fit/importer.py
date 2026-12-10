"""Add a FIT file for an athlete: check it, decode it and store it with its messages in one transaction."""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime

from core.db import Database, transaction
from modules.fit import store
from modules.fit.decode import Decoded, NotAFitFile, decode, sdk_version
from modules.fit.sessions import build_missing_session, session_numbers
from modules.fit.values import RELATIVE_TIME_LIMIT, clean_message, fit_time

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
    if _start_seconds(decoded.messages) is None:
        return "has no date and time anywhere (only device-relative times or none), so it cannot be placed in time"
    return ""


def _start_seconds(messages: dict[str, list[dict]]) -> int | None:
    """Return the activity's start as FIT seconds: the session's start time, else the earliest dated message.

    Times below Garmin's limit count from when the device was switched on, so they are not dates.
    """
    session = (messages.get("session") or [{}])[0]
    start = _whole(session.get("start_time"))
    if _dated(start):
        return start
    dated = [
        t
        for items in messages.values()
        for m in items
        for t in (_whole(m.get("timestamp")), _whole(m.get("start_time")))
        if _dated(t)
    ]
    return min(dated, default=None)


def _dated(seconds: int | None) -> bool:
    """Return True for a FIT time that is a real date: not device-relative and not past the year 9999."""
    return seconds is not None and seconds >= RELATIVE_TIME_LIMIT and isinstance(fit_time(seconds), str)


SQLITE_INTEGER = range(-(2**63), 2**63)  # what an SQLite INTEGER column can hold


def _whole(value: object) -> int | None:
    """Return a whole number SQLite can hold as it is, and anything else (a list or a huge number) as None."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value in SQLITE_INTEGER else None


def _text(value: object) -> str | None:
    """Return text as it is, and anything else as None."""
    return value if isinstance(value, str) else None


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
        "manufacturer": _whole(file_id.get("manufacturer")),
        "product": _whole(file_id.get("product")),
        "serial_number": _whole(file_id.get("serial_number")),
        "time_created_utc": _text(file_id.get("time_created")),
        "start_utc": _text(fit_time(start)) if (start := _start_seconds(decoded.messages)) is not None else None,
        "sport": _whole(session.get("sport")),
        "sub_sport": _whole(session.get("sub_sport")),
        "session_built": int(built),
        "decode_errors": json.dumps(decoded.errors),
        "undocumented_messages": decoded.undocumented_messages,
        "sdk_version": sdk_version(),
    }


def import_fit(conn: Database, athlete_id: int, content: bytes, name: str, now: datetime | None = None) -> ImportResult:
    """Store a FIT activity file (any sport) for an athlete.

    The same bytes twice are stored once. Anything that is not a readable activity file is refused with the
    reason, and nothing is written. Inside a transaction the caller has open, the caller's changes stay open.
    """
    if now is not None and now.utcoffset() is None:
        raise ValueError("now must carry a time zone (datetime.now(UTC)); a bare time would be read as local time")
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


def delete_fit(conn: Database, file_id: int) -> bool:
    """Delete a stored file and all its messages. Return True if it existed."""
    with transaction(conn):
        return store.remove(conn, file_id)
