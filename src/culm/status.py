"""
Read-only status check for a Bambu Lab printer on the LAN.

Logs in to the printer's MQTT broker, lets it report its firmware versions and its full
status, prints a summary, and disconnects. The requests it publishes make the printer
report and change nothing on it.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from culm.connection import (
    DEFAULT_ACCESS_CODE_FILE,
    DEFAULT_CA_FILE,
    DEFAULT_TIMEOUT_S,
    PrinterError,
    read_access_code,
)
from culm.session import PrinterSession, PrinterState

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

# The module of a get_version reply that carries the printer's firmware version.
_FIRMWARE_MODULE = "ota"
# States in which the printer is not working on a job.
IDLE_STATES = frozenset({"IDLE", "FINISH", "FAILED"})
# The state of a job that the printer has taken and not begun to print.
_PREPARING = "PREPARE"
# The id of the external spool in the printer's `vir_slot` list:
# epistem/h2s-status-report-layout.md
_EXTERNAL_SPOOL_ID = "255"
# The fields of the status report that the summary carries, under the printer's names.
SUMMARY_FIELDS = (
    "gcode_state",
    "subtask_name",
    "mc_percent",
    "mc_remaining_time",
    "layer_num",
    "total_layer_num",
    "nozzle_temper",
    "nozzle_target_temper",
    "bed_temper",
    "bed_target_temper",
    "print_error",
    "hms",
)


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


def summary(state: PrinterState) -> dict[str, object]:
    """
    What the printer is and what it is doing, for `--json` and the MCP server.

    The fields of `SUMMARY_FIELDS` keep the printer's names and are left out when the
    printer did not report them: mc_remaining_time is in minutes, hms lists its health
    messages. `idle` says whether the state is one of `IDLE_STATES`.
    """
    firmware = firmware_module(state.modules) or {}
    status = state.status
    spool = external_spool(status)
    return {
        "model": firmware.get("product_name"),
        "firmware": firmware.get("sw_ver"),
        "idle": status.get("gcode_state") in IDLE_STATES,
        **{key: status[key] for key in SUMMARY_FIELDS if key in status},
        "external_spool": spool
        and {"type": spool.get("tray_type"), "color": spool.get("tray_color")},
    }


def layers(status: Mapping[str, object]) -> str | None:
    """
    `layer N of M` for the job the status describes, or None when it reports none.

    A job that is preparing has no layer yet, and the printer still reports the one the
    job before it ended on: epistem/h2s-preparing-reports-last-jobs-layer.md.
    """
    if not status.get("total_layer_num") or status.get("gcode_state") == _PREPARING:
        return None
    return f"layer {status.get('layer_num')} of {status['total_layer_num']}"


def _number(value: object) -> str:
    return f"{value:g}" if isinstance(value, int | float) else str(value)


def _job_line(status: Mapping[str, object], *, idle: bool) -> str | None:
    name = status.get("subtask_name")
    if not name:
        return None
    parts = [str(name)]
    if status.get("mc_percent") is not None:
        parts.append(f"{_number(status['mc_percent'])}%")
    if layer := layers(status):
        parts.append(layer)
    if not idle and status.get("mc_remaining_time") is not None:
        parts.append(f"{_number(status['mc_remaining_time'])} min left")
    return f"{'last job' if idle else 'job'}: {', '.join(parts)}"


def _heater(status: Mapping[str, object], key: str, label: str) -> str | None:
    if status.get(key) is None:
        return None
    target = status.get(key.replace("_temper", "_target_temper"))
    toward = f" of {_number(target)}" if target else ""
    return f"{label} {_number(status[key])}{toward} C"


def summarize(state: PrinterState) -> list[str]:
    """
    The summary as lines for a person. A value the printer did not report gets no line.
    """
    status = state.status
    firmware = firmware_module(state.modules) or {}
    gcode_state = status.get("gcode_state")
    idle = gcode_state in IDLE_STATES
    spool = external_spool(status)
    error = status.get("print_error")
    codes = sorted(health_codes(status.get("hms")))
    heaters = [
        line
        for line in (
            _heater(status, "nozzle_temper", "nozzle"),
            _heater(status, "bed_temper", "bed"),
        )
        if line
    ]
    lines = [
        f"{firmware.get('product_name') or 'printer'}, "
        f"firmware {firmware_version(state.modules) or 'not reported'}",
        f"state: {gcode_state or 'not reported'}{' (idle)' if idle else ''}",
        _job_line(status, idle=idle),
        ", ".join(heaters) or None,
        spool and f"external spool: {spool.get('tray_type') or 'no filament set'}",
        status.get("wifi_signal") and f"wifi: {status['wifi_signal']}",
        f"print error: {error:08X}" if isinstance(error, int) and error else None,
        f"health messages: {', '.join(codes)}" if codes else None,
        *_ams_lines(status),
    ]
    return [str(line) for line in lines if line]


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
        print("\n".join([f"serial: {serial}", *summarize(state)]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
