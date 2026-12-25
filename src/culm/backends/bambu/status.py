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
from culm.filament import Filament
from culm.text import write_utf8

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
    # Also the state after a stop.
    "FAILED": JobState.FAILED,
}
# The `gcode_state` values in which the printer is not working on a job.
IDLE_STATES = frozenset({"IDLE", "FINISH", "FAILED"})
# The id of the external spool in the printer's `vir_slot` list.
_EXTERNAL_SPOOL_ID = "255"
# The bit of an extruder's `info` that its filament sensor sets, and the kinds of AMS by the
# name of their module, as ha-bambulab reads them.
_FILAMENT_IN_EXTRUDER = 0x2
_AMS_MODULES = {"ams": "AMS", "ams_f1": "AMS Lite", "n3f": "AMS 2 Pro", "n3s": "AMS HT"}
# Units below this id have four slots. An AMS HT, with one slot, has an id from 128 on.
_FOUR_SLOT_UNITS = 4
# The levels of a health message that keep no job from printing: common and info. Bambu
# Studio's DevHMS.h names them. Fatal is 1 and serious 2.
_NOTICE_LEVELS = frozenset({3, 4})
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


def _nozzle_range(tray: Mapping[str, object]) -> tuple[float, float] | None:
    try:
        low, high = (float(str(tray.get(f"nozzle_temp_{end}"))) for end in ("min", "max"))
    except ValueError:
        return None
    return (low, high) if high else None


def _filament(
    tray: Mapping[str, object], slot: str, *, loaded: bool, present: bool | None
) -> Filament:
    material = str(tray.get("tray_type") or "") or None
    color = str(tray.get("tray_color") or "")
    return Filament(
        "printer",
        slot,
        material,
        present=True if loaded else present,
        loaded=loaded,
        name=str(tray.get("tray_sub_brands") or "") or None,
        color=f"#{color}" if material and color else None,
        nozzle_range=_nozzle_range(tray),
    )


def _fed_slots(status: Mapping[str, object]) -> set[tuple[int, int]]:
    """
    The unit and the slot whose filament is in an extruder, for each extruder that has some.
    """
    match status:
        case {"device": {"extruder": {"info": list(extruders)}}}:
            pass
        case _:
            return set()
    fed = set()
    for extruder in extruders:
        match extruder:
            case {"snow": int(slot), "info": int(flags)} if flags & _FILAMENT_IN_EXTRUDER:
                fed.add((slot >> 8, slot & 0xFF))
    return fed


def _spool_bits(ams: Mapping[str, object]) -> int | None:
    try:
        return int(str(ams.get("tray_exist_bits")), 16)
    except ValueError:
        return None


def _ams_models(modules: Sequence[Mapping[str, object]]) -> dict[int, str]:
    """
    The model of each AMS by the id of the unit.
    """
    models = {}
    for module in modules:
        kind, _, number = str(module.get("name")).partition("/")
        if kind in _AMS_MODULES and number.isdecimal():
            models[int(number)] = _AMS_MODULES[kind]
    return models


def _ams_filaments(state: PrinterState, fed: set[tuple[int, int]]) -> list[Filament]:
    ams = state.status.get("ams")
    if not isinstance(ams, dict):
        return []
    models, bits = _ams_models(state.modules), _spool_bits(ams)
    found = []
    for unit in ams.get("ams") or ():
        match unit:
            case {"id": unit_id, "tray": list(trays)} if str(unit_id).isdecimal():
                index = int(str(unit_id))
            case _:
                continue
        for tray in trays:
            if not isinstance(tray, dict) or not str(tray.get("id")).isdecimal():
                continue
            slot = int(str(tray["id"]))
            if bits is not None and index < _FOUR_SLOT_UNITS:
                present = bool(bits >> (index * 4 + slot) & 1)
            else:
                # A slot that holds nothing is reported with its id alone.
                present = len(tray) > 1
            name = f"{models.get(index, 'AMS')} {index} slot {slot}"
            found.append(_filament(tray, name, loaded=(index, slot) in fed, present=present))
    return found


def filaments_of(state: PrinterState) -> list[Filament]:
    """
    The filament on the external spool and in each slot of each AMS, as the user set it at
    the printer or its RFID tag names it. Units and slots are numbered from 0, as reported.

    An AMS and an AMS 2 Pro report their slots alike and differ in the name of their
    module.
    """
    fed = _fed_slots(state.status)
    spool = external_spool(state.status)
    loaded = any(unit == int(_EXTERNAL_SPOOL_ID) for unit, _ in fed)
    external = [_filament(spool, "external spool", loaded=loaded, present=None)] if spool else []
    return [*external, *_ams_filaments(state, fed)]


def health_codes(messages: object) -> tuple[frozenset[str], frozenset[str]]:
    """
    The codes of a status report's `hms` list, 16 hex digits each: the ones that keep the
    printer from a job, and the notices. A message whose level is unknown is no notice.
    """
    codes, notices = set(), set()
    for message in messages if isinstance(messages, list) else ():
        match message:
            case {"attr": int(attr), "code": int(code)}:
                kind = notices if code >> 16 in _NOTICE_LEVELS else codes
                kind.add(f"{attr:08X}{code:08X}")
            case _:
                codes.add(str(message))
    return frozenset(codes), frozenset(notices)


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
    health, notices = health_codes(status.get("hms"))
    notes = [
        f"health notices: {', '.join(sorted(notices))}" if notices else None,
        f"wifi: {status['wifi_signal']}" if status.get("wifi_signal") else None,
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
        health=health if "hms" in status else None,
        model=model if isinstance(model, str) else None,
        firmware=firmware_version(state.modules),
        extras={
            "health_notices": sorted(notices),
            "external_spool": spool
            and {"type": spool.get("tray_type"), "color": spool.get("tray_color")},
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
    write_utf8()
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
        held = (filament.line() for filament in filaments_of(state))
        print("\n".join([f"serial: {serial}", *status_of(state).lines(), *held]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
