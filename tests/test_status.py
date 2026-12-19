"""
Tests for the status summary.
"""

from culm.backends.bambu import status
from culm.backends.bambu.session import PrinterState


def test_firmware_version_is_the_ota_module() -> None:
    modules = [
        {"name": "mc", "sw_ver": "00.00.01.00"},
        {"name": "ota", "sw_ver": "01.02.00.00"},
    ]
    assert status.firmware_version(modules) == "01.02.00.00"
    assert status.firmware_version([{"name": "mc", "sw_ver": "1"}]) is None


def test_the_lines_for_a_person_give_the_job_the_heaters_and_any_trouble() -> None:
    state = PrinterState(
        modules=[{"name": "ota", "sw_ver": "01.02.00.00", "product_name": "Bambu Lab H2S"}],
        status={
            "gcode_state": "RUNNING",
            "subtask_name": "cube",
            "mc_percent": 42,
            "mc_remaining_time": 12,
            "layer_num": 3,
            "total_layer_num": 10,
            "nozzle_temper": 219.5,
            "nozzle_target_temper": 220,
            "bed_temper": 65.0,
            "bed_target_temper": 0,
            "print_error": 0x0300400C,
            "hms": [{"attr": 0x03000100, "code": 0x00010001}],
            "vir_slot": [{"id": "255", "tray_type": "PLA", "tray_color": "161616FF"}],
            "ams": {
                "ams": [
                    {
                        "id": "0",
                        "tray": [
                            {"id": "0", "tray_type": "PLA", "tray_color": "FFFFFFFF"},
                            {"id": "1"},
                        ],
                    }
                ]
            },
        },
    )
    assert status.status_of(state).lines() == [
        "Bambu Lab H2S, firmware 01.02.00.00",
        "state: RUNNING",
        "job: cube, 42%, layer 3 of 10, 12 min left",
        "nozzle 219.5 of 220 C, bed 65 C",
        "print error: 0300400C",
        "health messages: 0300010000010001",
        "external spool: PLA",
        "AMS 0 slot 0: PLA #FFFFFFFF",
        "AMS 0 slot 1: empty",
    ]


def test_an_idle_printer_shows_its_last_job_and_no_line_for_what_it_did_not_report() -> None:
    state = PrinterState(
        status={"gcode_state": "FINISH", "subtask_name": "cube", "mc_percent": 100, "hms": []}
    )
    assert status.status_of(state).lines() == [
        "printer, firmware not reported",
        "state: FINISH (idle)",
        "last job: cube, 100%",
    ]
    assert status.status_of(PrinterState()).lines() == [
        "printer, firmware not reported",
        "state: not reported",
    ]


def test_the_summary_gives_the_state_in_both_terms_and_adds_the_spool(
    idle_h2s: PrinterState,
) -> None:
    idle_h2s.status.update(subtask_name="cube", mc_percent=100, print_error=0x0300400C)
    summary = status.status_of(idle_h2s).summary()
    given = {key: value for key, value in summary.items() if value is not None}
    assert given == {
        "model": "Bambu Lab H2S",
        "firmware": "01.02.00.00",
        "state": "finished",
        "printer_state": "FINISH",
        "idle": True,
        "job": "cube",
        "percent": 100,
        "print_error": "0300400C",
        "health": [],
        "external_spool": {"type": "PLA", "color": "161616FF"},
    }
    nothing = status.status_of(PrinterState()).summary()
    assert (nothing["state"], nothing["idle"], nothing["external_spool"]) == (None, False, None)


def test_a_state_this_version_does_not_know_counts_as_a_job_in_progress() -> None:
    unknown = status.status_of(PrinterState(status={"gcode_state": "SLICING"}))
    assert (unknown.state, unknown.printer_state, unknown.idle) == ("busy", "SLICING", False)


def test_a_job_that_is_preparing_shows_no_layer() -> None:
    # What an H2S reported while a 15-layer job prepared after one of 100 layers.
    preparing = {
        "gcode_state": "PREPARE",
        "subtask_name": "watcher-test",
        "mc_percent": 0,
        "mc_remaining_time": 9,
        "layer_num": 100,
        "total_layer_num": 15,
    }
    assert status.status_of(PrinterState(status=dict(preparing))).lines()[2] == (
        "job: watcher-test, 0%, 9 min left"
    )
    printing = PrinterState(status={**preparing, "gcode_state": "RUNNING", "layer_num": 1})
    assert status.status_of(printing).layer_text == "layer 1 of 15"
