-- One row per FIT activity file an athlete has added. The file itself is kept byte for byte, so it can be
-- read again when Garmin's SDK improves. athlete_id refers to an athlete by id only (no cross-module key).
CREATE TABLE fit_files (
    id INTEGER PRIMARY KEY,
    athlete_id INTEGER NOT NULL,
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
    original_name TEXT NOT NULL,
    content BLOB NOT NULL,
    size_bytes INTEGER NOT NULL CHECK (size_bytes = length(content)),
    manufacturer INTEGER,
    product INTEGER,
    serial_number INTEGER,
    time_created_utc TEXT,
    start_utc TEXT,
    sport INTEGER,
    sub_sport INTEGER,
    session_built INTEGER NOT NULL CHECK (session_built IN (0, 1)),
    decode_errors TEXT NOT NULL CHECK (json_valid(decode_errors)),
    undocumented_messages INTEGER NOT NULL CHECK (undocumented_messages >= 0),
    unnamed_fields INTEGER NOT NULL CHECK (unnamed_fields >= 0),
    sdk_version TEXT NOT NULL,
    imported_utc TEXT NOT NULL,
    UNIQUE (athlete_id, sha256)
) STRICT;

CREATE INDEX fit_files_by_athlete_start ON fit_files (athlete_id, start_utc);

-- Every documented message type in a file, as Garmin's SDK decoded it (scale and offset applied, enum codes
-- kept as numbers, times as ISO 8601 text), stored column-wise: the field names once, then one array of values
-- per message in file order, and the session each message falls in (null when none).
CREATE TABLE fit_messages (
    file_id INTEGER NOT NULL REFERENCES fit_files (id) ON DELETE CASCADE,
    message TEXT NOT NULL,
    message_count INTEGER NOT NULL CHECK (message_count > 0),
    columns TEXT NOT NULL CHECK (json_valid(columns) AND json_type(columns) = 'array'),
    rows TEXT NOT NULL CHECK (json_valid(rows) AND json_array_length(rows) = message_count),
    session_nos TEXT NOT NULL CHECK (json_valid(session_nos) AND json_array_length(session_nos) = message_count),
    PRIMARY KEY (file_id, message)
) STRICT, WITHOUT ROWID;
