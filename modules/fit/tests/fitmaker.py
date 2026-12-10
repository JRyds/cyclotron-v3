"""Write small FIT files for tests, following the FIT protocol: header, definition and data messages, CRC."""

import struct

FIT_EPOCH_UNIX = 631065600
CRC_TABLE = (0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
             0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400)  # fmt: skip
# FIT base types: (code, struct format)
ENUM, UINT8, UINT16, SINT32, UINT32, UINT32Z = (
    (0x00, "B"),
    (0x02, "B"),
    (0x84, "H"),
    (0x85, "i"),
    (0x86, "I"),
    (0x8C, "I"),
)
FILE_ID, SPORT, SESSION, LAP, RECORD, ACTIVITY, PROFILE_ONLY = 0, 12, 18, 19, 20, 34, 9999  # global message numbers


def crc(data: bytes, value: int = 0) -> int:
    """Return Garmin's FIT CRC-16 of the data."""
    for byte in data:
        for nibble in (byte & 0xF, byte >> 4):
            tmp = CRC_TABLE[value & 0xF]
            value = ((value >> 4) & 0x0FFF) ^ tmp ^ CRC_TABLE[nibble]
    return value


def message(number: int, fields: list[tuple[int, tuple[int, str], int | tuple[int, ...]]]) -> bytes:
    """Return a definition message and one data message, both on local message 0. Fields are (num, type, raw).

    A raw value given as a tuple is written as a FIT array of that many values.
    """
    values = [(n, code, fmt, raw if isinstance(raw, tuple) else (raw,)) for n, (code, fmt), raw in fields]
    definition = struct.pack("<BBBHB", 0x40, 0, 0, number, len(values))
    definition += b"".join(struct.pack("<BBB", n, struct.calcsize(fmt) * len(r), code) for n, code, fmt, r in values)
    data = b"\x00" + b"".join(struct.pack("<" + fmt * len(r), *r) for _, _, fmt, r in values)
    return definition + data


def build_fit(messages: list[bytes], bad_crc: bool = False) -> bytes:
    """Return a whole FIT file around the given messages."""
    body = b"".join(messages)
    header = struct.pack("<BBHI4s", 14, 0x20, 2132, len(body), b".FIT")
    header += struct.pack("<H", crc(header))
    end = crc(header + body) ^ (1 if bad_crc else 0)
    return header + body + struct.pack("<H", end)


def fit_seconds(unix: int) -> int:
    """Return a Unix time as FIT seconds."""
    return unix - FIT_EPOCH_UNIX


def file_id(file_type: int = 4, serial: int = 1234, created: int = 1_100_000_000) -> bytes:
    """Return a file_id message: type 4 is an activity, manufacturer 1 is Garmin, product 4440 an Edge."""
    return message(FILE_ID, [(0, ENUM, file_type), (1, UINT16, 1), (2, UINT16, 4440), (3, UINT32Z, serial),
                             (4, UINT32, created)])  # fmt: skip


def record(when: int, heart_rate: int, power: int, distance_m: float) -> bytes:
    """Return a record: distance is stored in centimetres (scale 100)."""
    return message(RECORD, [(253, UINT32, when), (3, UINT8, heart_rate), (7, UINT16, power),
                            (5, UINT32, round(distance_m * 100))])  # fmt: skip


def session(start: int, elapsed_s: float, index: int = 0, first_lap: int = 0, laps: int = 1) -> bytes:
    """Return a cycling session (sport 2, road sub-sport 7); its timestamp is the start, as JP's Edge writes it."""
    return message(SESSION, [(253, UINT32, start), (2, UINT32, start), (7, UINT32, round(elapsed_s * 1000)),
                             (5, ENUM, 2), (6, ENUM, 7), (25, UINT16, first_lap), (26, UINT16, laps),
                             (254, UINT16, index)])  # fmt: skip


def lap(start: int, elapsed_s: float, index: int) -> bytes:
    """Return a lap."""
    return message(LAP, [(253, UINT32, start + round(elapsed_s)), (2, UINT32, start),
                         (7, UINT32, round(elapsed_s * 1000)), (254, UINT16, index)])  # fmt: skip


def activity(when: int, local_offset_s: int = 3600) -> bytes:
    """Return an activity message with its local time, which FIT stores without a time zone."""
    return message(ACTIVITY, [(253, UINT32, when), (5, UINT32, when + local_offset_s), (1, UINT16, 1)])


def ride(start: int = 1_157_520_000, seconds: int = 5) -> bytes:
    """Return a short one-session ride with one record a second."""
    records = [record(start + s, 100 + s, 150 + s, s * 5.5) for s in range(seconds)]
    return build_fit([file_id(), *records, lap(start, seconds - 1, 0), session(start, seconds - 1), activity(start)])
