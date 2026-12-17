"""Tests for reading a sliced file and for the checks that guard a print start."""

from collections.abc import Callable
from pathlib import Path

import pytest

from bambu_tools.connection import PrinterError
from bambu_tools.job import Limits, job_problems, printer_problems, project_file_request, read_job
from bambu_tools.session import PrinterState


def test_read_job_takes_settings_and_plate_information(sliced_file: Callable[..., Path]) -> None:
    job = read_job(sliced_file())
    assert job.printer_model == "Bambu Lab H2S"
    assert job.bed_type == "Textured PEI Plate"
    assert job.filament_types == ("PLA",)
    assert job.print_seconds == 1251
    assert job.filament_grams == 13.85
    assert job.md5_matches


def test_read_job_refuses_a_file_that_is_not_sliced(
    tmp_path: Path, sliced_file: Callable[..., Path]
) -> None:
    plain = tmp_path / "notes.3mf"
    plain.write_text("not a zip", encoding="utf-8")
    with pytest.raises(PrinterError, match="cannot read"):
        read_job(plain)
    with pytest.raises(PrinterError, match="plate 2"):
        read_job(sliced_file(), plate=2)


def test_a_matching_job_on_an_idle_printer_has_no_problems(
    sliced_file: Callable[..., Path], idle_h2s: PrinterState
) -> None:
    assert printer_problems(idle_h2s) == []
    assert job_problems(read_job(sliced_file()), idle_h2s, Limits()) == []


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"gcode_state": "RUNNING"}, "not idle"),
        ({"hms": [{"attr": 1, "code": 2}]}, "1 health messages"),
        ({"sdcard": False}, "insert a USB drive"),
        ({"fun": "3EC1AFFF9CFF"}, "signed commands"),
        ({"ams": {"ams": [{"id": "0", "tray": []}]}}, "an AMS is attached"),
    ],
)
def test_printer_problems_name_what_blocks_a_start(
    idle_h2s: PrinterState, change: dict[str, object], expected: str
) -> None:
    idle_h2s.status.update(change)
    problems = printer_problems(idle_h2s)
    assert len(problems) == 1
    assert expected in problems[0]


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ({"printer_model": "Bambu Lab X1 Carbon"}, "sliced for Bambu Lab X1 Carbon"),
        ({"nozzle_diameter": "0.6"}, "0.6 mm nozzle"),
        ({"curr_bed_type": ""}, "which build plate"),
        ({"filament_density": "0"}, "no filament density"),
        ({"machine_start_gcode": r"G28 ; home all axes\nG1 Z5 F5000"}, "generic start G-code"),
    ],
)
def test_job_problems_name_a_file_that_does_not_fit(
    sliced_file: Callable[..., Path],
    idle_h2s: PrinterState,
    settings: dict[str, str],
    expected: str,
) -> None:
    job = read_job(sliced_file(changes=settings))
    problems = job_problems(job, idle_h2s, Limits())
    assert len(problems) == 1
    assert expected in problems[0]


def test_job_problems_cover_filament_checksum_and_limits(
    sliced_file: Callable[..., Path], idle_h2s: PrinterState
) -> None:
    petg = job_problems(read_job(sliced_file(filaments=("PETG",))), idle_h2s, Limits())
    assert petg == ["the file is sliced for PETG, the external spool is PLA"]
    two = job_problems(read_job(sliced_file(filaments=("PLA", "PLA"))), idle_h2s, Limits())
    assert two == ["the file uses 2 filaments: this version prints one"]
    corrupt = job_problems(read_job(sliced_file(stored_md5="0" * 32)), idle_h2s, Limits())
    assert corrupt == ["the G-code does not match the checksum stored in the file"]
    limited = job_problems(
        read_job(sliced_file()), idle_h2s, Limits(max_print_minutes=20, max_filament_grams=10)
    )
    assert limited == [
        "the print takes 21 minutes, the limit is 20",
        "the print uses 13.85 g of filament, the limit is 10 g",
    ]
    within = Limits(max_print_minutes=21, max_filament_grams=13.85)
    assert job_problems(read_job(sliced_file()), idle_h2s, within) == []


def test_project_file_request_points_at_the_uploaded_file_and_the_external_spool() -> None:
    request = project_file_request("cube.gcode.3mf", 2)
    assert request["url"] == "ftp:///cube.gcode.3mf"
    assert request["param"] == "Metadata/plate_2.gcode"
    assert request["subtask_name"] == "cube"
    assert request["use_ams"] is False
    assert request["ams_mapping2"] == [{"ams_id": 255, "slot_id": 0}]
