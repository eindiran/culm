"""
Slicing with Bambu Studio's command line, with the presets merged as `culm.presets`
describes: into a `.gcode.3mf` for a Bambu printer, and into a `.gcode` for a Klipper
printer.

The command line takes Cool Plate as the build plate unless it is told another. It writes
G-code for Klipper and Marlin only: it refuses the presets it ships for RepRapFirmware.
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Self

from culm import apps
from culm.errors import PrinterError
from culm.presets import (
    SLICE_TIMEOUT_S,
    Library,
    ListedPresets,
    PresetChoice,
    SliceReport,
    check_one_plate,
    check_paths,
    list_presets,
    move_sliced,
    plate_count,
    plates_warning,
    resolve,
    run_slicer,
    slice_command,
    vendor_directories,
)

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Mapping

    from culm.presets import SlicerSettings

NAME = "Bambu Studio"
# What Bambu Studio names the G-code of the first plate.
_SLICED = "plate_1.gcode"
# The name culm gives the 3MF that holds the G-code.
_SLICED_3MF = "plate.gcode.3mf"


@dataclass(frozen=True)
class StudioSlicer:
    """
    Bambu Studio's command line with the presets to slice with.
    """

    executable: Path
    """
    The Bambu Studio binary to run.
    """
    profiles: Path
    """
    Directory of the presets this Bambu Studio ships, with one directory per vendor.
    """
    saved_presets: Path
    """
    Directory of the presets the user saved in Bambu Studio.
    """
    choice: PresetChoice
    name: str = NAME
    vendor: str | None = None
    """
    The only vendor whose printers to slice for, such as `BBL`. None means every vendor.
    """
    into_3mf: bool = False
    """
    Whether the sliced file is a `.gcode.3mf` and not the G-code alone.
    """

    @classmethod
    def installed(
        cls,
        settings: SlicerSettings,
        choice: PresetChoice,
        *,
        vendor: str | None = None,
        into_3mf: bool = False,
    ) -> Self:
        """
        The Bambu Studio that `settings` name, laid out as on this platform.
        """
        layout, app = apps.studio(), settings.studio_app.expanduser()
        return cls(
            app / layout.executable,
            app / layout.resources / "profiles",
            settings.saved_presets,
            choice,
            vendor=vendor,
            into_3mf=into_3mf,
        )

    def library(self, machine: str | None = None) -> Library:
        """
        The presets of every vendor, or with `machine` those of that printer preset's
        vendor, and the ones saved in Bambu Studio.
        """
        vendors = tuple(
            vendor
            for vendor in vendor_directories(self.profiles)
            if self.vendor in (None, vendor.name)
        )
        if not vendors:
            raise PrinterError(
                f"no Bambu Studio presets in {self.profiles}: set slicer.studio_app in the "
                "config to the directory Bambu Studio is installed in"
            )
        everything = Library(NAME, vendors, self.saved_presets)
        if machine is None:
            return everything
        return Library(NAME, (everything.vendor("machine", machine),), self.saved_presets)

    def presets(self, kind: str, machine: str | None = None) -> ListedPresets:
        """
        The presets of `kind`, or with `machine` those for that printer preset.
        """
        return list_presets(self.library, kind, machine)

    def slice(self, model: Path, output: Path, timeout_s: float = SLICE_TIMEOUT_S) -> SliceReport:
        """
        Slice `model` with Bambu Studio and write the sliced file to `output`.

        Raises `PrinterError` when a preset is missing, Bambu Studio cannot be run, does
        not finish within `timeout_s` seconds, reports that the slice failed, or needs more
        than one plate for a `.gcode`.
        """
        if model.suffix.lower() in (".step", ".stp"):
            raise PrinterError("Bambu Studio's command line reads no STEP files: export an STL")
        check_paths(model, output)
        if not self.choice.machine:
            raise PrinterError(
                "no printer preset: pass --machine or set machine in the config "
                "(culm presets machine lists them)"
            )
        presets = resolve(self.library(self.choice.machine), self.choice)
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            into_3mf = _SLICED_3MF if self.into_3mf else None
            command = slice_command(self.executable, presets, model, workdir, into_3mf=into_3mf)
            done = run_slicer(NAME, command, workdir, timeout_s)
            result = _read_result(workdir, done)
            plates = plate_count(workdir)
            if not self.into_3mf:
                check_one_plate(plates)
            warnings = (*plates_warning(plates), *_warnings(result))
            move_sliced(workdir / (into_3mf or _SLICED), output)
        return SliceReport(output, presets, warnings)


def _read_result(workdir: Path, done: subprocess.CompletedProcess[bytes]) -> dict[str, object]:
    try:
        result = json.loads((workdir / "result.json").read_text("utf-8"))
    except (OSError, ValueError) as e:
        last = done.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["no output"]
        raise PrinterError(
            f"Bambu Studio exited with status {done.returncode} and wrote no result: {last[0]}"
        ) from e
    if not isinstance(result, dict) or result.get("return_code") != 0:
        message = result.get("error_string") if isinstance(result, dict) else result
        raise PrinterError(f"Bambu Studio could not slice the model: {message}")
    return result


def _warnings(result: Mapping[str, object]) -> tuple[str, ...]:
    found = []
    match result.get("sliced_plates"):
        case list(plates):
            for plate in plates:
                match plate:
                    case {"warning_message": str(message)} if message:
                        found.append(message)
    return tuple(found)
