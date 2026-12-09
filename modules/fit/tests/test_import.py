import sqlite3
from datetime import UTC, datetime

import pytest

from modules.fit.interface import (
    ADDED,
    DUPLICATE,
    REFUSED,
    delete_fit,
    fit_content,
    fit_file,
    fit_files,
    fit_message_counts,
    fit_messages,
    import_fit,
)
from modules.fit.tests.fitmaker import (
    PROFILE_ONLY,
    UINT8,
    build_fit,
    file_id,
    lap,
    message,
    record,
    ride,
    session,
)

START = 1_157_520_000  # 2026-09-05T05:20:00Z in FIT seconds


def test_a_ride_is_stored_unchanged_with_its_messages(module_db):
    content = ride(START, seconds=5)
    result = import_fit(module_db, 1, content, "ride.fit", now=datetime(2026, 12, 9, 15, 0, tzinfo=UTC))
    assert result.status == ADDED
    assert fit_content(module_db, result.file_id) == content
    stored = fit_file(module_db, result.file_id)
    assert stored.start_utc == "2026-09-05T05:20:00Z"
    assert (stored.sport, stored.sub_sport, stored.manufacturer, stored.product) == (2, 7, 1, 4440)
    assert stored.imported_utc == "2026-12-09T15:00:00Z"
    assert not stored.session_built and stored.decode_errors == ()
    assert fit_message_counts(module_db, result.file_id) == {
        "activity": 1,
        "file_id": 1,
        "lap": 1,
        "record": 5,
        "session": 1,
    }


def test_values_are_scaled_and_times_are_iso(module_db):
    file = import_fit(module_db, 1, ride(START), "ride.fit").file_id
    second = fit_messages(module_db, file, "record")[1]
    assert second.fields == {
        "timestamp": "2026-09-05T05:20:01Z",
        "heart_rate": 101,
        "power": 151,
        "distance": 5.5,
    }
    assert second.time_utc == "2026-09-05T05:20:01Z" and second.position == 1 and second.session_no == 0
    local = fit_messages(module_db, file, "activity")[0].fields["local_timestamp"]
    assert local == "2026-09-05T06:20:00"  # local time carries no zone


def test_the_same_bytes_are_stored_once_per_athlete(module_db):
    first = import_fit(module_db, 1, ride(START), "a.fit")
    again = import_fit(module_db, 1, ride(START), "b.fit")
    other_athlete = import_fit(module_db, 2, ride(START), "a.fit")
    assert again.status == DUPLICATE and again.file_id == first.file_id
    assert other_athlete.status == ADDED and other_athlete.file_id != first.file_id
    assert [f.original_name for f in fit_files(module_db, 1)] == ["a.fit"]


def test_files_are_listed_newest_ride_first(module_db):
    import_fit(module_db, 1, ride(START), "old.fit")
    import_fit(module_db, 1, ride(START + 86_400), "new.fit")
    assert [f.original_name for f in fit_files(module_db, 1)] == ["new.fit", "old.fit"]
    assert fit_files(module_db, 2) == []


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"not a fit file at all", "not a FIT file"),
        (b"", "not a FIT file"),
        (ride()[:12], "not a FIT file"),
        (build_fit([file_id(file_type=2), record(START, 1, 1, 1)]), "not an activity file (FIT file type 2)"),
        (build_fit([file_id()]), "holds no sessions or records"),
    ],
)
def test_files_that_are_not_rides_are_refused_and_nothing_is_written(module_db, content, reason):
    result = import_fit(module_db, 1, content, "x.fit")
    assert (result.status, result.reason, result.file_id) == (REFUSED, reason, None)
    assert fit_files(module_db, 1) == []


def test_a_file_cut_short_keeps_what_was_read_and_gets_a_built_session(module_db):
    content = ride(START, seconds=5)[:-40]  # loses the lap, session and activity at the end
    stored = fit_file(module_db, import_fit(module_db, 1, content, "cut.fit").file_id)
    assert stored.session_built and stored.start_utc == "2026-09-05T05:20:00Z"
    assert any("bytes remaining" in e for e in stored.decode_errors)
    built = fit_messages(module_db, stored.id, "session")[0].fields
    assert built["start_time"] == "2026-09-05T05:20:00Z" and built["total_elapsed_time"] == 4.0


def test_a_file_with_a_bad_checksum_is_kept_with_the_error_noted(module_db):
    content = build_fit([file_id(), record(START, 90, 100, 0), session(START, 0)], bad_crc=True)
    stored = fit_file(module_db, import_fit(module_db, 1, content, "crc.fit").file_id)
    assert any("CRC" in e for e in stored.decode_errors)
    assert len(fit_messages(module_db, stored.id, "record")) == 1


def test_undocumented_messages_are_counted_not_stored(module_db):
    content = build_fit([file_id(), message(PROFILE_ONLY, [(0, UINT8, 5)]), record(START, 1, 1, 1), session(START, 0)])
    stored = fit_file(module_db, import_fit(module_db, 1, content, "x.fit").file_id)
    assert stored.undocumented_messages == 1
    assert set(fit_message_counts(module_db, stored.id)) == {"file_id", "record", "session"}


def test_deleting_a_file_removes_its_messages(module_db):
    file = import_fit(module_db, 1, ride(START), "ride.fit").file_id
    assert delete_fit(module_db, file) is True
    assert fit_file(module_db, file) is None and fit_messages(module_db, file, "record") == []
    assert fit_message_counts(module_db, file) == {}
    assert delete_fit(module_db, file) is False


def test_the_database_refuses_bad_rows_whatever_the_code_does(module_db):
    with pytest.raises(sqlite3.IntegrityError):
        module_db.execute(
            "INSERT INTO fit_messages (file_id, message, message_count, columns, rows, session_nos) "
            "VALUES (999, 'record', 2, '[]', '[[]]', '[0, 0]')"
        )


def test_messages_split_between_two_sessions_by_time_and_laps_by_index(module_db):
    second = START + 100
    content = build_fit(
        [
            file_id(),
            record(START, 1, 1, 0),
            record(START + 10, 1, 1, 0),
            record(second + 5, 1, 1, 0),
            record(START + 50, 1, 1, 0),  # between the sessions
            lap(START, 10, 0),
            lap(second, 10, 1),
            lap(second + 10, 10, 2),
            session(START, 10, index=0, first_lap=0, laps=1),
            session(second, 20, index=1, first_lap=1, laps=2),
        ]
    )
    file = import_fit(module_db, 1, content, "two.fit").file_id
    assert [m.session_no for m in fit_messages(module_db, file, "record")] == [0, 0, 1, None]
    assert [m.session_no for m in fit_messages(module_db, file, "lap")] == [0, 1, 1]
    assert [m.session_no for m in fit_messages(module_db, file, "session")] == [0, 1]
