from modules.fit.values import clean_message, fit_time, message_time, plain


def test_fit_times_become_iso_and_device_relative_times_stay_numbers():
    assert fit_time(1_157_520_000) == "2026-09-05T05:20:00Z"
    assert fit_time(1_157_520_000, "local_date_time") == "2026-09-05T05:20:00"
    assert fit_time(5000) == 5000


def test_values_become_plain_json_values():
    assert plain(9.956436157226562) == 9.956436157226562  # exactly as the SDK decoded it, nothing rounded off
    assert plain(float("nan")) is None and plain(float("inf")) is None
    assert plain(b"\x01\xff") == "01ff"
    assert plain([1.0000000000002, None, (2, 3)]) == [1.0000000000002, None, [2, 3]]
    assert plain({0: 1.5}) == {"0": 1.5}


def test_unnamed_fields_are_left_out_and_counted():
    fields, unnamed = clean_message("record", {"timestamp": 1_157_520_000, 107: 1, 134: 100, "power": 200})
    assert fields == {"timestamp": "2026-09-05T05:20:00Z", "power": 200} and unnamed == 2


def test_a_message_time_is_its_utc_timestamp_or_start_time():
    assert message_time({"timestamp": "2026-09-05T05:20:00Z"}) == "2026-09-05T05:20:00Z"
    assert message_time({"start_time": "2026-09-05T05:20:00Z"}) == "2026-09-05T05:20:00Z"
    assert message_time({"timestamp": 5000}) is None and message_time({}) is None
