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


def summarize(serial: str, state: PrinterState) -> list[str]:
    """
    Lines of the summary. A value the printer did not report gets no line.
    """
    status = state.status
    lines = [
        f"serial: {serial}",
        f"firmware: {firmware_version(state.modules) or 'not reported'}",
        f"state: {status.get('gcode_state', 'not reported')}",
    ]
    labels = {
        "subtask_name": "job",
        "mc_percent": "progress (%)",
        "mc_remaining_time": "remaining (min)",
        "layer_num": "layer",
        "total_layer_num": "layers",
        "nozzle_temper": "nozzle (C)",
        "bed_temper": "bed (C)",
        "chamber_temper": "chamber (C)",
        "wifi_signal": "wifi",
        "print_error": "print error",
    }
    lines.extend(
        f"{label}: {status[key]}"
        for key, label in labels.items()
        if status.get(key) not in (None, "")
    )
    hms = status.get("hms")
    if isinstance(hms, list):
        lines.append(f"health messages: {len(hms)}")
    lines.extend(_ams_lines(status))
    lines.append(f"status keys: {', '.join(sorted(status)) or 'none'}")
    return lines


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
        print("\n".join(summarize(serial, state)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
