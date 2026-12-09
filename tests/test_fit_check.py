from pathlib import Path

from modules.fit.tests.fitmaker import file_id, ride
from tools.fit_check.check_folder import athlete_of, check_folder


def test_a_folder_of_good_rides_passes(tmp_path: Path) -> None:
    (tmp_path / "athlete_2").mkdir()
    (tmp_path / "athlete_2" / "a.fit").write_bytes(ride(1_157_520_000))
    (tmp_path / "b.fit").write_bytes(ride(1_157_600_000))
    assert check_folder(tmp_path) == (2, [], [])


def test_a_file_that_is_not_a_ride_fails(tmp_path: Path) -> None:
    (tmp_path / "bad.fit").write_bytes(file_id())
    count, failures, _ = check_folder(tmp_path)
    assert count == 1 and failures == ["bad.fit: refused not a FIT file"]


def test_athletes_come_from_folder_names() -> None:
    assert athlete_of(Path("x/athlete_2/a.fit")) == 2
    assert athlete_of(Path("x/rides/a.fit")) == 1
    assert athlete_of(Path("x/athlete_/a.fit")) == 1
