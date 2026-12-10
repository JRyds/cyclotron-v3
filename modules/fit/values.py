"""Turn the values Garmin's SDK decodes into plain JSON-ready values, with FIT times as ISO 8601 text."""

import math
from datetime import UTC, datetime, timedelta

from garmin_fit_sdk import Profile

FIT_EPOCH = datetime(1989, 12, 31, tzinfo=UTC)
RELATIVE_TIME_LIMIT = 0x10000000  # FIT spec: date_time values below this count seconds since device power-on
TIME_TYPES = ("date_time", "local_date_time")


def _time_fields() -> dict[str, dict[str, str]]:
    """Return, for each message name, its fields (sub-fields included) that hold a FIT time, and the time type."""
    out: dict[str, dict[str, str]] = {}
    for message in Profile["messages"].values():
        found = out.setdefault(message["name"], {})
        for field in message["fields"].values():
            for item in [field, *field.get("sub_fields", [])]:
                if item["type"] in TIME_TYPES:
                    found[item["name"]] = item["type"]
    return out


TIME_FIELDS = _time_fields()


def fit_time(seconds: int, kind: str = "date_time") -> str | int:
    """Return a FIT time as ISO 8601: UTC ends in Z, local time has no zone.

    Device-relative times, and impossible times from damaged files, stay numbers.
    """
    if seconds < RELATIVE_TIME_LIMIT:
        return seconds
    try:
        moment = FIT_EPOCH + timedelta(seconds=seconds)
    except OverflowError:  # a damaged file's time past the year 9999 stays the number it was
        return seconds
    if kind == "local_date_time":
        return moment.replace(tzinfo=None).isoformat()
    return moment.isoformat().replace("+00:00", "Z")


def plain(value: object) -> object:
    """Return a value JSON can hold exactly: bytes as hex, NaN and infinity as None, containers converted."""
    if isinstance(value, float):  # kept exactly as the SDK decoded it, so nothing past any decimal place is lost
        return value if math.isfinite(value) else None
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).hex()
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    return value


def clean_message(name: str, fields: dict) -> tuple[dict, int]:
    """Return a message's named fields as plain values, and how many unnamed (undocumented) fields were left out."""
    times = TIME_FIELDS.get(name, {})
    out: dict[str, object] = {}
    unnamed = 0
    for key, value in fields.items():
        if not isinstance(key, str):
            unnamed += 1
        elif key in times and isinstance(value, int):
            out[key] = fit_time(value, times[key])
        else:
            out[key] = plain(value)
    return out, unnamed


def message_time(fields: dict) -> str | None:
    """Return a cleaned message's UTC time (its timestamp, else its start time) as ISO text, or None."""
    for key in ("timestamp", "start_time"):
        value = fields.get(key)
        if isinstance(value, str) and value.endswith("Z"):
            return value
    return None
