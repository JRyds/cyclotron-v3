"""Edge cases from real FIT files and damaged ones: other sports, arrays, missing times, size, open transactions."""

from datetime import datetime

import pytest

from modules.fit.importer import _start_seconds
from modules.fit.interface import (
    ADDED,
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
    ENUM,
    FILE_ID,
    RECORD,
    SESSION,
    SPORT,
    UINT8,
    UINT16,
    UINT32,
    UINT32Z,
    build_fit,
    file_id,
    message,
    record,
    session,
)
from modules.fit.values import RELATIVE_TIME_LIMIT, fit_time

START = 1_157_520_000
MAX_BYTES = 64 * 1024 * 1024


def run_session(start: int, sport: int) -> bytes:
    """Return a session for any sport (1 running, 5 swimming, 11 walking, 10 training)."""
    return message(SESSION, [(253, UINT32, start), (2, UINT32, start), (7, UINT32, 60_000), (5, ENUM, sport)])


@pytest.mark.parametrize("sport", [1, 5, 10, 11])
def test_activities_of_any_sport_are_kept(module_db, sport: int):
    result = import_fit(
        module_db, 1, build_fit([file_id(), record(START, 1, 1, 1), run_session(START, sport)]), "x.fit"
    )
    assert result.status == ADDED and fit_file(module_db, result.file_id).sport == sport


def test_a_file_larger_than_the_limit_is_refused():
    result = import_fit(None, 1, b"\x00" * (MAX_BYTES + 1), "huge.fit")  # refused before the database is touched
    assert (result.status, result.reason) == (REFUSED, "larger than 64 MB")


def test_a_built_session_takes_the_sport_from_the_sport_message(module_db):
    content = build_fit([file_id(), message(SPORT, [(0, ENUM, 1), (1, ENUM, 3)]), record(START, 1, 1, 1)])
    stored = fit_file(module_db, import_fit(module_db, 1, content, "run.fit").file_id)
    built = fit_messages(module_db, stored.id, "session")[0].fields
    assert stored.session_built and (stored.sport, stored.sub_sport) == (1, 3)
    assert (built["sport"], built["sub_sport"]) == (1, 3)


def test_summary_fields_written_as_arrays_by_a_damaged_file_are_kept_as_unknown(module_db):
    bad_file_id = message(FILE_ID, [(0, ENUM, 4), (1, UINT16, (1, 2)), (2, UINT16, (3, 4))])
    bad_session = message(SESSION, [(2, UINT32, START), (7, UINT32, 1000), (5, ENUM, (2, 7)), (6, ENUM, (1, 1))])
    result = import_fit(module_db, 1, build_fit([bad_file_id, record(START, 1, 1, 1), bad_session]), "arr.fit")
    stored = fit_file(module_db, result.file_id)
    assert result.status == ADDED
    assert (stored.manufacturer, stored.product, stored.sport, stored.sub_sport) == (None, None, None, None)


def test_valid_array_fields_are_stored_as_lists(module_db):
    phase = message(RECORD, [(253, UINT32, START), (69, UINT8, (10, 20, 30, 40))])
    file = import_fit(module_db, 1, build_fit([file_id(), phase, session(START, 0)]), "phase.fit").file_id
    fields = fit_messages(module_db, file, "record")[0].fields
    assert isinstance(fields["left_power_phase"], list) and len(fields["left_power_phase"]) == 4


def test_records_without_any_time_and_no_session_are_refused(module_db):
    untimed = message(RECORD, [(3, UINT8, 120), (7, UINT16, 180)])
    result = import_fit(module_db, 1, build_fit([file_id(), untimed]), "untimed.fit")
    assert result.status == REFUSED and "placed in time" in result.reason
    assert fit_files(module_db, 1) == []


def test_a_file_with_only_a_session_is_kept(module_db):
    result = import_fit(module_db, 1, build_fit([file_id(), session(START, 60)]), "summary.fit")
    assert result.status == ADDED and fit_message_counts(module_db, result.file_id) == {"file_id": 1, "session": 1}


def test_import_inside_a_callers_open_transaction_leaves_it_open(module_db):
    first = import_fit(module_db, 7, build_fit([file_id(), session(START, 60)]), "a.fit").file_id
    assert module_db.in_transaction is False  # nothing was open, so the import committed
    module_db.execute("UPDATE fit_files SET original_name = 'renamed.fit' WHERE id = ?", (first,))
    assert module_db.in_transaction
    import_fit(module_db, 7, build_fit([file_id(serial=9), session(START + 99, 60)]), "b.fit")
    assert module_db.in_transaction  # the caller's change is still open: not committed by the import
    module_db.rollback()
    assert fit_file(module_db, first).original_name == "a.fit"
    assert [f.original_name for f in fit_files(module_db, 7)] == ["a.fit"]


def test_missing_ids_give_empty_answers(module_db):
    assert fit_file(module_db, 999) is None and fit_content(module_db, 999) is None
    assert fit_messages(module_db, 999, "record") == [] and fit_message_counts(module_db, 999) == {}
    assert delete_fit(module_db, 999) is False


def test_device_relative_times_stop_exactly_at_the_fit_limit():
    assert fit_time(RELATIVE_TIME_LIMIT - 1) == RELATIVE_TIME_LIMIT - 1
    assert fit_time(RELATIVE_TIME_LIMIT) == "1998-07-03T21:24:16Z"  # 2**28 seconds after 1989-12-31


def test_numbers_too_big_for_the_database_or_the_calendar_do_not_crash(module_db):
    huge_maker = message(FILE_ID, [(0, ENUM, 4), (1, UINT16, 1), (3, UINT32Z, 5)])
    far_future = message(RECORD, [(253, UINT32, 2**32 - 2)])
    result = import_fit(module_db, 1, build_fit([huge_maker, far_future, session(START, 0)]), "odd.fit")
    assert result.status == ADDED
    assert fit_time(2**40) == 2**40  # past the year 9999: kept as the number it was


def test_a_file_with_only_device_relative_times_is_refused(module_db):
    relative = message(RECORD, [(253, UINT32, 10), (7, UINT16, 200)])
    result = import_fit(module_db, 1, build_fit([file_id(), relative]), "rel.fit")
    assert result.status == REFUSED and "placed in time" in result.reason


def test_a_session_without_a_start_takes_the_first_dated_record_and_owns_every_record(module_db):
    no_start = message(SESSION, [(5, ENUM, 2)])
    file = import_fit(module_db, 1, build_fit([file_id(), no_start, record(START, 1, 1, 1)]), "s.fit").file_id
    assert fit_file(module_db, file).start_utc == "2026-09-05T05:20:00Z"
    assert [m.session_no for m in fit_messages(module_db, file, "record")] == [0]


def test_a_time_without_a_zone_is_refused():
    with pytest.raises(ValueError, match="time zone"):
        import_fit(None, 1, build_fit([file_id(), session(START, 0)]), "x.fit", now=datetime(2026, 12, 10, 8, 0))


def test_a_start_past_the_year_9999_is_not_a_date():
    messages = {"session": [{"start_time": 1 << 40}], "record": [{"timestamp": START}]}
    assert _start_seconds(messages) == START
    assert _start_seconds({"record": [{"timestamp": 1 << 40}]}) is None
