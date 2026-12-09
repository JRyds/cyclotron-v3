"""Read a FIT file's bytes with Garmin's FIT SDK. No database code here."""

from dataclasses import dataclass, field

import garmin_fit_sdk
from garmin_fit_sdk import Decoder, Profile, Stream

ACTIVITY_FILE = 4  # file_id.type for an activity file, from Garmin's file type list
NAME_OF_KEY = {m["messages_key"]: m["name"] for m in Profile["messages"].values()}


class NotAFitFile(ValueError):
    """Raised when the bytes are not a FIT file at all."""


@dataclass
class Decoded:
    """Every documented message type in a file, in file order, with the SDK's raw values (times as FIT seconds)."""

    messages: dict[str, list[dict]] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    undocumented_messages: int = 0

    @property
    def file_id(self) -> dict:
        """Return the file's first file_id message, or an empty one."""
        return (self.messages.get("file_id") or [{}])[0]

    @property
    def is_activity(self) -> bool:
        """Return True if the file says it is an activity file."""
        return self.file_id.get("type") == ACTIVITY_FILE


def sdk_version() -> str:
    """Return the installed Garmin FIT SDK version."""
    return str(garmin_fit_sdk.__version__)


def decode(content: bytes) -> Decoded:
    """Decode a FIT file. As Garmin advises, what decoded before any error is kept and the error is noted."""
    stream = Stream.from_byte_array(bytearray(content))
    if not Decoder(stream).is_fit():
        raise NotAFitFile("not a FIT file")
    stream.reset()
    raw, errors = Decoder(stream).read(convert_types_to_strings=False, convert_datetimes_to_dates=False)
    out = Decoded(errors=[f"{type(e).__name__}: {e}" for e in errors])
    for key, messages in raw.items():
        name = NAME_OF_KEY.get(key)
        if name is None:
            out.undocumented_messages += len(messages)
        elif messages:
            out.messages[name] = messages
    return out
