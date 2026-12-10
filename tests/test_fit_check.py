from pathlib import Path

from modules.fit.tests.fitmaker import file_id, ride
from tools.fit_check import check_folder as check_folder_module
from tools.fit_check.check_folder import athlete_of, check_folder, main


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


def test_an_empty_folder_fails(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setattr("sys.argv", ["check_folder", str(tmp_path)])
    assert main() == 1 and "no .fit files found" in capsys.readouterr().out


def test_good_folder_passes_from_the_command_line(tmp_path: Path, capsys, monkeypatch) -> None:
    (tmp_path / "a.fit").write_bytes(ride(1_157_520_000))
    monkeypatch.setattr("sys.argv", ["check_folder", str(tmp_path)])
    assert main() == 0 and capsys.readouterr().out.rstrip().endswith("PASS")


def test_decode_errors_are_listed_but_do_not_fail(tmp_path: Path) -> None:
    (tmp_path / "cut.fit").write_bytes(ride(1_157_520_000)[:-40])
    count, failures, errors = check_folder(tmp_path)
    assert (count, failures) == (1, []) and any("bytes remaining" in e for e in errors)


def test_a_second_import_not_seen_as_duplicate_fails(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "a.fit").write_bytes(ride(1_157_520_000))
    real = check_folder_module.import_fit
    monkeypatch.setattr(check_folder_module, "import_fit", lambda c, a, b, n: real(c, a + len(n) * 0 + _bump(), b, n))
    _, failures, _ = check_folder(tmp_path)
    assert failures == ["a.fit: adding it again was not reported as a duplicate"]


_CALLS = iter(range(1, 100))


def _bump() -> int:
    """Give each import a new athlete, so the second import of the same bytes is not a duplicate."""
    return next(_CALLS)
