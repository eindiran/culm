"""
Tests for reading a sliced file and for the checks that guard a print start.
"""

import hashlib
import tracemalloc
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

from culm.backends.bambu import job as job_module
from culm.backends.bambu.job import (
    fitting_filaments,
    job_problems,
    printer_problems,
    printer_warnings,
    project_file_request,
    read_job,
)
from culm.backends.bambu.session import PrinterState
from culm.backends.base import Limits
from culm.errors import PrinterError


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
    with pytest.raises(PrinterError, match=r"no sliced file at .*absent\.gcode\.3mf$"):
        read_job(tmp_path / "absent.gcode.3mf")
    with pytest.raises(PrinterError, match="plate 2"):
        read_job(sliced_file(), plate=2)


def test_read_job_reads_a_gcode_longer_than_one_piece(
    sliced_file: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    whole = read_job(sliced_file())
    # Small enough that every line of the config block spans several pieces.
    monkeypatch.setattr(job_module, "CHUNK_BYTES", 7)
    assert read_job(sliced_file()) == whole
    assert whole.md5_matches


def test_read_job_reports_a_damaged_archive(
    tmp_path: Path, sliced_file: Callable[..., Path]
) -> None:
    damaged = tmp_path / "damaged.gcode.3mf"
    gcode = b"; CONFIG_BLOCK_START\n" + b"G1 X1 Y1\n" * 5000
    with zipfile.ZipFile(damaged, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("Metadata/plate_1.gcode", gcode)
        archive.writestr("Metadata/slice_info.config", "<config/>")
    content = bytearray(damaged.read_bytes())
    # Inside the compressed G-code, past the member's header.
    content[60:80] = bytes(20)
    damaged.write_bytes(content)
    with pytest.raises(PrinterError, match="cannot read"):
        read_job(damaged)


def test_read_job_reports_an_archive_whose_gcode_is_marked_as_encrypted(
    sliced_file: Callable[..., Path],
) -> None:
    path = sliced_file()
    content = bytearray(path.read_bytes())
    # Bit 0 of the flags says encrypted: at offset 6 of a local header, 8 of a central one.
    content[content.index(b"PK\x03\x04") + 6] |= 1
    content[content.index(b"PK\x01\x02") + 8] |= 1
    path.write_bytes(content)
    with pytest.raises(PrinterError, match=r"cannot read .* encrypted"):
        read_job(path)


def test_read_job_does_not_gather_a_gcode_without_line_ends(tmp_path: Path) -> None:
    path = tmp_path / "flat.gcode.3mf"
    gcode = b"G1 X1 Y1 " * 2_500_000
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Metadata/plate_1.gcode", gcode)
        archive.writestr("Metadata/plate_1.gcode.md5", hashlib.md5(gcode).hexdigest())
        archive.writestr(
            "Metadata/slice_info.config",
            '<config><plate><metadata key="index" value="1"/></plate></config>',
        )
    size = len(gcode)
    del gcode
    tracemalloc.start()
    try:
        job = read_job(path)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert (job.settings, job.md5_matches) == ({}, True)
    assert peak < size / 2


def test_a_matching_job_on_an_idle_printer_has_no_problems(
    sliced_file: Callable[..., Path], idle_h2s: PrinterState
) -> None:
    assert printer_problems(idle_h2s) == []
    assert job_problems(read_job(sliced_file()), idle_h2s, Limits()) == []


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"gcode_state": "RUNNING"}, "not idle"),
        ({"hms": [{"attr": 0x03000100, "code": 0x00020001}]}, "message 0300010000020001"),
        ({"hms": [{"attr": 1, "code": 2}]}, "message 0000000100000002"),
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


@pytest.mark.parametrize("code", [0x0003000A, 0x0004000A])
def test_a_health_notice_is_a_warning_and_no_problem(idle_h2s: PrinterState, code: int) -> None:
    idle_h2s.status["hms"] = [{"attr": 0x05000200, "code": code}]
    assert printer_problems(idle_h2s) == []
    assert printer_warnings(idle_h2s) == [
        f"the printer reports the health notice 05000200{code:08X}"
    ]


def test_the_temperatures_are_the_first_layers_on_the_files_build_plate(
    sliced_file: Callable[..., Path],
) -> None:
    settings = {
        "nozzle_temperature_initial_layer": "245",
        "textured_plate_temp_initial_layer": "70",
        "cool_plate_temp_initial_layer": "0",
    }
    job = read_job(sliced_file(changes=settings))
    assert (job.nozzle_temperature, job.bed_temperature) == (245, 70)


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
        "the print takes 20 min 51 s, the limit is 20 min",
        "the print uses 13.85 g of filament, the limit is 10 g",
    ]
    within = Limits(max_print_minutes=21, max_filament_grams=13.85)
    assert job_problems(read_job(sliced_file()), idle_h2s, within) == []


def test_a_print_one_second_over_the_limit_reads_as_over_it(
    sliced_file: Callable[..., Path], idle_h2s: PrinterState
) -> None:
    job = read_job(sliced_file(prediction="1201"))
    assert job_problems(job, idle_h2s, Limits(max_print_minutes=20)) == [
        "the print takes 20 min 1 s, the limit is 20 min"
    ]
    assert job_problems(read_job(sliced_file(prediction="1200")), idle_h2s, Limits(20)) == []


def test_project_file_request_points_at_the_uploaded_file_and_the_external_spool() -> None:
    request = project_file_request("cube.gcode.3mf", 2)
    assert request["url"] == "ftp:///cube.gcode.3mf"
    assert request["param"] == "Metadata/plate_2.gcode"
    assert request["subtask_name"] == "cube"
    assert request["use_ams"] is False
    assert request["ams_mapping2"] == [{"ams_id": 255, "slot_id": 0}]


def test_a_job_is_compared_with_every_slot_of_an_ams(
    sliced_file: Callable[..., Path], idle_h2s: PrinterState
) -> None:
    trays = [{"id": "0", "tray_type": "PETG"}, {"id": "1", "tray_type": "ABS"}]
    # The spool of the last slot is gone, and the printer still names its type.
    trays.append({"id": "2", "tray_type": "TPU"})
    idle_h2s.status["ams"] = {"ams": [{"id": "0", "tray": trays}], "tray_exist_bits": "3"}
    petg = read_job(sliced_file(filaments=("PETG",)))
    assert job_problems(petg, idle_h2s, Limits()) == []
    assert [held.slot for held in fitting_filaments(petg, idle_h2s)] == ["AMS 0 slot 0"]
    tpu = read_job(sliced_file(filaments=("TPU",)))
    assert job_problems(tpu, idle_h2s, Limits()) == [
        "the file is sliced for TPU, the external spool is PLA, AMS 0 slot 0 is PETG, "
        "AMS 0 slot 1 is ABS"
    ]
