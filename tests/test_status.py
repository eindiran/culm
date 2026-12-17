"""Tests for the status summary."""

from bambu_tools import status
from bambu_tools.session import PrinterState


def test_firmware_version_is_the_ota_module() -> None:
    modules = [
        {"name": "mc", "sw_ver": "00.00.01.00"},
        {"name": "ota", "sw_ver": "01.02.00.00"},
    ]
    assert status.firmware_version(modules) == "01.02.00.00"
    assert status.firmware_version([{"name": "mc", "sw_ver": "1"}]) is None


def test_summary_lists_reported_values_and_ams_slots() -> None:
    state = PrinterState(
        modules=[{"name": "ota", "sw_ver": "01.02.00.00"}],
        status={
            "gcode_state": "RUNNING",
            "mc_percent": 42,
            "subtask_name": "",
            "hms": [],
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
    assert status.summarize("SERIAL", state) == [
        "serial: SERIAL",
        "firmware: 01.02.00.00",
        "state: RUNNING",
        "progress (%): 42",
        "health messages: 0",
        "AMS 0 slot 0: PLA #FFFFFFFF",
        "AMS 0 slot 1: empty",
        "status keys: ams, gcode_state, hms, mc_percent, subtask_name",
    ]
