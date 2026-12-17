"""Tests for how report messages are merged into a printer's state."""

import json

from bambu_tools.session import PrinterState


def _report(document: dict[str, object]) -> bytes:
    return json.dumps(document).encode()


def test_merge_keeps_earlier_status_keys_across_partial_reports() -> None:
    state = PrinterState()
    state.merge(
        _report({"print": {"command": "push_status", "gcode_state": "RUNNING", "mc_percent": 10}})
    )
    state.merge(_report({"print": {"mc_percent": 11}}))
    assert state.status["gcode_state"] == "RUNNING"
    assert state.status["mc_percent"] == 11


def test_merge_ignores_what_is_not_a_report() -> None:
    state = PrinterState()
    for payload in (b"not json", b"\xff\xfe", _report({"other": 1}), _report({"print": 5})):
        state.merge(payload)
    assert state == PrinterState()


def test_complete_needs_both_firmware_and_print_state() -> None:
    state = PrinterState()
    state.merge(_report({"print": {"gcode_state": "IDLE"}}))
    assert not state.complete
    state.merge(_report({"info": {"command": "get_version", "module": [{"name": "ota"}, 7]}}))
    assert state.complete
    assert state.modules == [{"name": "ota"}]


def test_command_replies_are_kept_apart_from_status() -> None:
    state = PrinterState()
    state.merge(_report({"print": {"command": "push_status", "gcode_state": "FINISH"}}))
    state.merge(_report({"print": {"command": "project_file", "result": "SUCCESS", "err_code": 0}}))
    state.merge(_report({"system": {"command": "ledctrl", "result": "success"}}))
    assert state.replies == {
        "project_file": {"result": "SUCCESS", "err_code": 0},
        "ledctrl": {"result": "success"},
    }
    assert "result" not in state.status
    assert state.status["gcode_state"] == "FINISH"
