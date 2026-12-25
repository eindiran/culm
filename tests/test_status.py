"""
Tests for the status summary.
"""

import pytest

from culm.backends.bambu import status
from culm.backends.bambu.session import PrinterState
from culm.filament import Filament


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
            "hms": [
                {"attr": 0x03000100, "code": 0x00010001},
                {"attr": 0x05000200, "code": 0x0003000A},
            ],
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
        "health notices: 050002000003000A",
    ]
    assert [filament.line() for filament in status.filaments_of(state)] == [
        "external spool: PLA #161616FF",
        "AMS 0 slot 0: PLA #FFFFFFFF",
        "AMS 0 slot 1: empty",
    ]


@pytest.mark.parametrize(("module", "model"), [("ams/1", "AMS"), ("n3f/1", "AMS 2 Pro")])
def test_the_slots_of_both_generations_of_the_ams_are_read(module: str, model: str) -> None:
    trays = [
        {
            "id": "0",
            "tray_type": "PETG",
            "tray_sub_brands": "PETG HF",
            "tray_color": "00AE42FF",
            "nozzle_temp_min": "230",
            "nozzle_temp_max": "260",
        },
        {"id": "1", "tray_type": "", "tray_color": "00000000", "nozzle_temp_max": "0"},
        {"id": "2"},
        # What the printer last knew of a spool can stay after the spool is gone.
        {"id": "3", "tray_type": "PLA", "tray_color": "FFFFFFFF"},
    ]
    state = PrinterState(
        modules=[{"name": "ota"}, {"name": module}],
        status={
            "ams": {"ams": [{"id": "1", "tray": trays}], "tray_exist_bits": "30"},
            # Unit 1, slot 0, and the filament sensor's bit.
            "device": {"extruder": {"info": [{"id": 0, "snow": 0x0100, "info": 0x40E}]}},
        },
    )
    held = status.filaments_of(state)
    assert held[0] == Filament(
        "printer",
        f"{model} 1 slot 0",
        "PETG",
        present=True,
        loaded=True,
        name="PETG HF",
        color="#00AE42FF",
        nozzle_range=(230, 260),
    )
    assert [filament.line() for filament in held[1:]] == [
        f"{model} 1 slot 1: material not set",
        f"{model} 1 slot 2: empty",
        f"{model} 1 slot 3: empty",
    ]


def test_the_external_spool_is_loaded_only_when_the_extruder_holds_its_filament(
    idle_h2s: PrinterState,
) -> None:
    # What an H2S without an AMS reported with a spool loaded, and the same without the
    # filament sensor's bit.
    for flags, loaded in ((1038, True), (1036, False)):
        extruder = {"id": 0, "snow": 65280, "info": flags}
        idle_h2s.status["device"] = {"extruder": {"info": [extruder]}}
        [spool] = status.filaments_of(idle_h2s)
        assert (spool.slot, spool.loaded) == ("external spool", loaded)
        # A type that is set does not say that a spool is there.
        assert spool.present is (True if loaded else None)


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
        "health_notices": [],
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
