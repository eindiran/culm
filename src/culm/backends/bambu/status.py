"""
A Bambu printer's reports as a `Status`, and the `culm-status` command that prints one.

The command asks the printer to report and changes nothing on it.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from culm.backends.bambu.connection import (
    DEFAULT_ACCESS_CODE_FILE,
    DEFAULT_CA_FILE,
    read_access_code,
)
from culm.backends.bambu.session import PrinterSession, PrinterState
from culm.backends.base import DEFAULT_TIMEOUT_S, JobState, Status, number, whole
from culm.errors import PrinterError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

# The module of a get_version reply that carries the printer's firmware version.
_FIRMWARE_MODULE = "ota"
# The printer's `gcode_state` values. One that is not listed here counts as a job in progress.
_STATES = {
    "IDLE": JobState.IDLE,
    "PREPARE": JobState.PREPARING,
    "RUNNING": JobState.PRINTING,
    "PAUSE": JobState.PAUSED,
    "FINISH": JobState.FINISHED,
    # Also the state after a stop: epistem/h2s-job-control-commands.md
    "FAILED": JobState.FAILED,
}
# The `gcode_state` values in which the printer is not working on a job.
IDLE_STATES = frozenset({"IDLE", "FINISH", "FAILED"})
# The id of the external spool in the printer's `vir_slot` list:
# epistem/h2s-status-report-layout.md
_EXTERNAL_SPOOL_ID = "255"
# The `stg_cur` of a printer that is in no stage of a job. An idle H2S reports -1.
_NO_STAGE = 255


def firmware_module(modules: Sequence[Mapping[str, object]]) -> Mapping[str, object] | None:
    """
    The module of a get_version list that describes the printer's firmware, if any.
    """
    for module in modules:
        if module.get("name") == _FIRMWARE_MODULE:
            return module
    return None


def firmware_version(modules: Sequence[Mapping[str, object]]) -> str | None:
    """
    Printer firmware version from a get_version module list, or None when absent.
    """
    match firmware_module(modules):
        case {"sw_ver": str(version)}:
            return version
    return None


def _ams_lines(status: Mapping[str, object]) -> list[str]:
    lines: list[str] = []
    match status.get("ams"):
        case {"ams": list(units)}:
            for unit in units:
                match unit:
                    case {"id": unit_id, "tray": list(trays)}:
                        lines.extend(_tray_line(unit_id, tray) for tray in trays)
    return lines


def _tray_line(unit_id: object, tray: object) -> str:
    match tray:
        case {"id": tray_id, "tray_type": str(material), "tray_color": str(color)} if material:
            return f"AMS {unit_id} slot {tray_id}: {material} #{color}"
        case {"id": tray_id}:
            return f"AMS {unit_id} slot {tray_id}: empty"
    return f"AMS {unit_id}: unreadable slot"


def external_spool(status: Mapping[str, object]) -> Mapping[str, object] | None:
    """
    The `vir_slot` entry of a status report that describes the external spool, if any.
    """
    match status.get("vir_slot"):
        case list(slots):
            for slot in slots:
                match slot:
                    case {"id": str(slot_id)} if slot_id == _EXTERNAL_SPOOL_ID:
                        return slot
    return None


def health_codes(messages: object) -> frozenset[str]:
    """
    The codes of a status report's `hms` list, 16 hex digits each.
    """
    codes = set()
    for message in messages if isinstance(messages, list) else ():
        match message:
            case {"attr": int(attr), "code": int(code)}:
                codes.add(f"{attr:08X}{code:08X}")
            case _:
                codes.add(str(message))
    return frozenset(codes)


def _print_error(status: Mapping[str, object]) -> str | None:
    """
    The report's `print_error` as 8 hex digits, empty for none, None when not reported.
    """
    if "print_error" not in status:
        return None
    error = status["print_error"]
    return f"{error:08X}" if isinstance(error, int) and error else ""


def _stage(status: Mapping[str, object]) -> str | None:
    stage = status.get("stg_cur")
    return f"stage {stage}" if isinstance(stage, int) and 0 <= stage < _NO_STAGE else None


def status_of(state: PrinterState) -> Status:
    """
    What the printer's reports amount to, in the terms every backend uses.

    `percent`, `minutes_left` and the layers are the report's `mc_percent`,
    `mc_remaining_time`, `layer_num` and `total_layer_num`.
    """
    status = state.status
    firmware = firmware_module(state.modules) or {}
    gcode_state = status.get("gcode_state")
    name = status.get("subtask_name")
    model = firmware.get("product_name")
    spool = external_spool(status)
    notes = [
        f"external spool: {spool.get('tray_type') or 'no filament set'}" if spool else None,
        f"wifi: {status['wifi_signal']}" if status.get("wifi_signal") else None,
        *_ams_lines(status),
    ]
    return Status(
        state=_STATES.get(gcode_state, JobState.BUSY) if isinstance(gcode_state, str) else None,
        printer_state=gcode_state if isinstance(gcode_state, str) else None,
        job=name if isinstance(name, str) and name else None,
        percent=number(status.get("mc_percent")),
        minutes_left=number(status.get("mc_remaining_time")),
        layer=whole(status.get("layer_num")),
        layers=whole(status.get("total_layer_num")),
        stage=_stage(status),
        nozzle_c=number(status.get("nozzle_temper")),
        nozzle_target_c=number(status.get("nozzle_target_temper")),
        bed_c=number(status.get("bed_temper")),
        bed_target_c=number(status.get("bed_target_temper")),
        print_error=_print_error(status),
        health=health_codes(status["hms"]) if "hms" in status else None,
        model=model if isinstance(model, str) else None,
        firmware=firmware_version(state.modules),
        extras={
            "external_spool": spool
            and {"type": spool.get("tray_type"), "color": spool.get("tray_color")}
        },
        notes=tuple(note for note in notes if note),
    )


def as_document(serial: str, state: PrinterState) -> dict[str, object]:
    """
    Everything the printer reported, in the shape `--json` prints.
    """
    return {"serial": serial, "modules": state.modules, "status": state.status}


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="culm-status",
        description="Print the firmware version and status of a Bambu Lab printer on the LAN. "
        "Read-only: it asks the printer to report and sends no other command.",
    )
    parser.add_argument("host", help="IP address or hostname of the printer")
    parser.add_argument(
        "--access-code-file",
        type=Path,
        default=DEFAULT_ACCESS_CODE_FILE,
        help="file holding the printer's access code (default: %(default)s)",
    )
    parser.add_argument(
        "--ca-file",
        type=Path,
        default=DEFAULT_CA_FILE,
        help="CA certificates that sign printer certificates (default: Bambu Studio's copy)",
    )
    parser.add_argument(
        "--serial", help="fail unless the printer's certificate names this serial number"
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_S,
        metavar="SECONDS",
        help="how long to wait for the printer's reports (default: %(default)s)",
    )
    parser.add_argument(
        "--json", action="store_true", help="print everything the printer reported, as JSON"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="log debug messages")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """
    Run the check. Returns 0 when the printer reported, 1 on any failure.
    """
    args = _parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s: %(message)s",
    )
    try:
        with PrinterSession(
            args.host,
            read_access_code(args.access_code_file.expanduser()),
            args.ca_file,
            timeout_s=args.timeout,
            expected_serial=args.serial,
        ) as session:
            state = session.wait_for_state()
            serial = session.serial
    except PrinterError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(as_document(serial, state), indent=2, sort_keys=True))
    else:
        print("\n".join([f"serial: {serial}", *status_of(state).lines()]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
