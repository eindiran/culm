"""
A sliced print file, the checks that decide whether a printer may start it, and the request.

A job is one plate of a `.gcode.3mf` as Bambu Studio writes it. The checks compare what
the file was sliced for with what the printer reports, and return every problem they find
as one line of text. An empty list means the job may start.
"""

from __future__ import annotations

import hashlib
import zipfile
import zlib
from dataclasses import dataclass, field
from typing import IO, TYPE_CHECKING
from xml.etree import ElementTree as ET

from culm.connection import PrinterError
from culm.status import firmware_module

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from culm.session import PrinterState

# States in which the printer is not working on a job.
IDLE_STATES = frozenset({"IDLE", "FINISH", "FAILED"})
# The id of the external spool in the printer's `vir_slot` list:
# epistem/h2s-status-report-layout.md
_EXTERNAL_SPOOL_ID = "255"
# Bit of the status report's `fun` value that says commands must be signed:
# epistem/h2s-signature-required-flag.md
_SIGNATURE_REQUIRED = 0x20000000
# How the start G-code begins when the slicer got presets without their parents:
# epistem/studio-cli-ignores-preset-inheritance.md
_GENERIC_START_GCODE = "G28 ; home all axes"
# How much of the G-code is read at a time.
_CHUNK_BYTES = 1 << 20


@dataclass(frozen=True)
class Limits:
    """
    Per-job limits. None means no limit.
    """

    max_print_minutes: float | None = None
    max_filament_grams: float | None = None


@dataclass(frozen=True)
class PrintJob:
    """
    One plate of a sliced file. A value the file does not state is None.
    """

    plate: int
    settings: Mapping[str, str]
    """
    The slicer settings written in the G-code's config block.
    """
    filament_types: tuple[str, ...]
    """
    Material of each filament the plate uses, such as PLA.
    """
    print_seconds: int | None
    filament_grams: float | None
    md5_matches: bool
    """
    Whether the G-code matches the checksum stored beside it.
    """

    @property
    def printer_model(self) -> str | None:
        """
        The printer the file was sliced for, such as `Bambu Lab H2S`.
        """
        return self.settings.get("printer_model")

    @property
    def bed_type(self) -> str | None:
        """
        The build plate the file was sliced for, such as `Textured PEI Plate`.
        """
        return self.settings.get("curr_bed_type")


@dataclass
class _ConfigBlock:
    """
    The slicer settings between the G-code's CONFIG_BLOCK_START and CONFIG_BLOCK_END lines.
    """

    settings: dict[str, str] = field(default_factory=dict)
    inside: bool = False
    ended: bool = False

    def feed(self, line: bytes) -> None:
        """
        Take the next line of the G-code.
        """
        if line.startswith(b"; CONFIG_BLOCK_START"):
            self.inside = True
        elif line.startswith(b"; CONFIG_BLOCK_END"):
            self.ended = True
        elif self.inside and line.startswith(b"; "):
            key, separator, value = line[2:].decode("utf-8", "replace").partition(" =")
            if separator:
                self.settings[key.strip()] = value.strip()


def _scan_gcode(source: IO[bytes]) -> tuple[dict[str, str], str]:
    """
    The settings of the config block and the MD5 hex digest of the G-code in `source`.

    Reads a piece at a time, so a G-code of hundreds of megabytes is never held whole.
    Bambu Studio writes the block at the top, and the lines after it are only hashed.
    """
    digest = hashlib.md5()
    block = _ConfigBlock()
    rest = b""
    while chunk := source.read(_CHUNK_BYTES):
        digest.update(chunk)
        if block.ended:
            continue
        *lines, rest = (rest + chunk).split(b"\n")
        for line in lines:
            block.feed(line)
            if block.ended:
                break
    if not block.ended:
        block.feed(rest)
    return block.settings, digest.hexdigest()


def _plate_info(slice_info: bytes, plate: int) -> tuple[tuple[str, ...], int | None, float | None]:
    try:
        root = ET.fromstring(slice_info)
    except ET.ParseError as e:
        raise PrinterError(f"the file's slice information is not readable: {e}") from e
    for element in root.iter("plate"):
        metadata = {item.get("key"): item.get("value", "") for item in element.iter("metadata")}
        if metadata.get("index") != str(plate):
            continue
        types = tuple(item.get("type", "") for item in element.iter("filament"))
        seconds = metadata.get("prediction", "")
        grams = metadata.get("weight", "")
        return (
            types,
            int(seconds) if seconds.isdecimal() else None,
            _as_float(grams),
        )
    raise PrinterError(f"the file has no slice information for plate {plate}")


def _as_float(text: object) -> float | None:
    try:
        return float(str(text))
    except ValueError:
        return None


def read_job(path: Path, plate: int = 1) -> PrintJob:
    """
    Read plate `plate` of the sliced file at `path`.

    Raises `PrinterError` when the file is not a sliced `.gcode.3mf` or lacks the plate.
    """
    gcode_name = f"Metadata/plate_{plate}.gcode"
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if gcode_name not in names:
                raise PrinterError(f"{path.name} has no sliced G-code for plate {plate}")
            with archive.open(gcode_name) as source:
                settings, md5 = _scan_gcode(source)
            stored_md5 = (
                archive.read(f"{gcode_name}.md5").decode("ascii", "replace").strip()
                if f"{gcode_name}.md5" in names
                else ""
            )
            slice_info = archive.read("Metadata/slice_info.config")
    except (OSError, zipfile.BadZipFile, KeyError, zlib.error, EOFError, NotImplementedError) as e:
        raise PrinterError(f"cannot read {path} as a sliced .gcode.3mf: {e}") from e
    types, seconds, grams = _plate_info(slice_info, plate)
    return PrintJob(
        plate=plate,
        settings=settings,
        filament_types=types,
        print_seconds=seconds,
        filament_grams=grams,
        md5_matches=md5 == stored_md5.lower(),
    )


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


def _has_ams(status: Mapping[str, object]) -> bool:
    match status.get("ams"):
        case {"ams": list(units)}:
            return bool(units)
    return False


def printer_problems(state: PrinterState) -> list[str]:
    """
    Reasons the printer cannot take a job now, from its reported state.
    """
    status = state.status
    problems = []
    gcode_state = status.get("gcode_state")
    if gcode_state not in IDLE_STATES:
        problems.append(f"the printer is not idle: its state is {gcode_state}")
    match status.get("hms"):
        case list(messages) if messages:
            problems.append(f"the printer reports {len(messages)} health messages")
    if status.get("sdcard") is not True:
        problems.append("the printer reports no storage: insert a USB drive")
    match status.get("fun"):
        case str(flags):
            try:
                signed = int(flags, 16) & _SIGNATURE_REQUIRED
            except ValueError:
                signed = 0
            if signed:
                problems.append(
                    "the printer wants signed commands: turn on Developer Mode on its screen"
                )
    if _has_ams(status):
        problems.append("an AMS is attached: this version prints from the external spool only")
    return problems


def job_problems(job: PrintJob, state: PrinterState, limits: Limits) -> list[str]:
    """
    Reasons the job does not fit the printer or the limits.
    """
    problems = []
    status = state.status
    match firmware_module(state.modules):
        case {"product_name": str(model)}:
            if job.printer_model != model:
                problems.append(
                    f"the file is sliced for {job.printer_model}, the printer is a {model}"
                )
        case _:
            problems.append("the printer did not report its model")
    sliced_nozzle = _as_float(job.settings.get("nozzle_diameter", ""))
    printer_nozzle = _as_float(status.get("nozzle_diameter", ""))
    if sliced_nozzle is None or sliced_nozzle != printer_nozzle:
        problems.append(
            f"the file is sliced for a {job.settings.get('nozzle_diameter')} mm nozzle, "
            f"the printer reports {status.get('nozzle_diameter')} mm"
        )
    problems.extend(_filament_problems(job, status))
    if not job.bed_type:
        problems.append("the file does not say which build plate it was sliced for")
    problems.extend(slice_problems(job))
    problems.extend(_limit_problems(job, limits))
    return problems


def _filament_problems(job: PrintJob, status: Mapping[str, object]) -> list[str]:
    if len(job.filament_types) != 1:
        return [f"the file uses {len(job.filament_types)} filaments: this version prints one"]
    spool = external_spool(status)
    loaded = spool.get("tray_type") if spool else None
    if not loaded:
        return ["the printer reports no filament type for the external spool"]
    if loaded != job.filament_types[0]:
        return [f"the file is sliced for {job.filament_types[0]}, the external spool is {loaded}"]
    return []


def slice_problems(job: PrintJob) -> list[str]:
    """
    Reasons the file is not a sound slice, whatever printer it is for.
    """
    problems = []
    if not job.md5_matches:
        problems.append("the G-code does not match the checksum stored in the file")
    densities = [_as_float(value) for value in job.settings.get("filament_density", "").split(",")]
    if not densities or any(not density for density in densities):
        problems.append("the file has no filament density: the slicer got incomplete presets")
    if job.settings.get("machine_start_gcode", "").startswith(_GENERIC_START_GCODE):
        problems.append("the file has generic start G-code: the slicer got incomplete presets")
    return problems


def _limit_problems(job: PrintJob, limits: Limits) -> list[str]:
    problems = []
    if limits.max_print_minutes is not None:
        if job.print_seconds is None:
            problems.append("the file does not state its print time, and a time limit is set")
        elif job.print_seconds > limits.max_print_minutes * 60:
            problems.append(
                f"the print takes {job.print_seconds / 60:.0f} minutes, "
                f"the limit is {limits.max_print_minutes:g}"
            )
    if limits.max_filament_grams is not None:
        if job.filament_grams is None:
            problems.append("the file does not state its filament weight, and a limit is set")
        elif job.filament_grams > limits.max_filament_grams:
            problems.append(
                f"the print uses {job.filament_grams:g} g of filament, "
                f"the limit is {limits.max_filament_grams:g} g"
            )
    return problems


def project_file_request(name: str, plate: int) -> dict[str, object]:
    """
    The `print` fields that start plate `plate` of the file `name` in the storage root.

    The filament is the external spool and bed leveling is on. An H2S accepted this
    request: epistem/h2s-project-file-request.md.
    """
    return {
        "sequence_id": "20000",
        "param": f"Metadata/plate_{plate}.gcode",
        "url": f"ftp:///{name}",
        "file": name,
        "md5": "",
        "bed_type": "auto",
        "timelapse": False,
        "bed_leveling": True,
        "auto_bed_leveling": 1,
        "flow_cali": False,
        "extrude_cali_flag": 2,
        "extrude_cali_manual_mode": 0,
        "vibration_cali": True,
        "layer_inspect": False,
        "nozzle_offset_cali": 0,
        "use_ams": False,
        "ams_mapping": [-1],
        "ams_mapping2": [{"ams_id": 255, "slot_id": 0}],
        "subtask_name": name.removesuffix(".3mf").removesuffix(".gcode"),
        "profile_id": "0",
        "project_id": "0",
        "subtask_id": "0",
        "task_id": "0",
    }
