"""Work out which session each message belongs to, following Garmin's activity file guidance.

Works on the SDK's raw values, where times are FIT seconds.
"""

import math

TIME_KEYS = ("timestamp", "start_time")


def build_missing_session(messages: dict[str, list[dict]]) -> bool:
    """Give a file with records but no session (a recording cut short) one session built from its records.

    This is Garmin's advice. Only what the records show is filled in. Return True if a session was built.
    """
    if messages.get("session"):
        return False
    stamps = [r["timestamp"] for r in messages.get("record", []) if isinstance(r.get("timestamp"), int)]
    if not stamps:
        return False
    sport = (messages.get("sport") or [{}])[0]
    first, last = min(stamps), max(stamps)
    session = {"start_time": first, "timestamp": last, "total_elapsed_time": float(last - first)}
    session |= {k: sport[k] for k in ("sport", "sub_sport") if k in sport}
    messages["session"] = [session]
    return True


def _span(session: dict) -> tuple[int, int] | None:
    """Return a session's first and last second.

    Some devices (JP's Edge among them) write the start time as the session's timestamp, so the end is the later
    of the timestamp and start plus elapsed time.
    """
    start, end, elapsed = session.get("start_time"), session.get("timestamp"), session.get("total_elapsed_time")
    if not isinstance(start, int):
        return None
    ends = [e for e in (end,) if isinstance(e, int)]
    if isinstance(elapsed, (int, float)) and math.isfinite(elapsed):
        ends.append(start + math.ceil(elapsed))
    return (start, max(ends)) if ends else None


def _moment(message: dict) -> int | None:
    """Return the FIT time a message happened at, or None."""
    return next((message[k] for k in TIME_KEYS if isinstance(message.get(k), int)), None)


def session_numbers(messages: dict[str, list[dict]]) -> dict[str, list[int | None]]:
    """Return, for every message, the number of the session it falls in (None if none).

    Laps go by each session's first_lap_index and num_laps when it has them; everything else goes by time.
    """
    spans = [_span(s) for s in messages.get("session", [])]

    def by_time(message: dict) -> int | None:
        if len(spans) == 1 and spans[0] is None:
            return 0  # one session with no times: everything in the file belongs to it
        moment = _moment(message)
        if moment is None:
            return None
        return next((n for n, span in enumerate(spans) if span and span[0] <= moment <= span[1]), None)

    lap_owner: dict[int, int] = {}
    for n, session in enumerate(messages.get("session", [])):
        first, count = session.get("first_lap_index"), session.get("num_laps")
        if isinstance(first, int) and isinstance(count, int):
            for lap in range(first, first + count):
                lap_owner.setdefault(lap, n)
    out = {}
    for name, items in messages.items():
        if name == "session":
            out[name] = list(range(len(items)))
        elif name == "lap":
            out[name] = [lap_owner.get(i, by_time(m)) for i, m in enumerate(items)]
        else:
            out[name] = [by_time(m) for m in items]
    return out
