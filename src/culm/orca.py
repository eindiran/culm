"""
Slicing with OrcaSlicer's command line, with the presets merged as `culm.presets`
describes: into a `.gcode` for a Klipper printer, and into a `.gcode.3mf` for a Bambu
printer, laid out as Bambu Studio's.

OrcaSlicer's app no longer holds its presets as JSON files, so they are read from a
checkout of its source, and the command line needs the build plate named.
"""

from __future__ import annotations

import json
import re
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Self
from xml.etree import ElementTree as ET

from culm import apps
from culm.errors import PrinterError
from culm.presets import (
    KINDS,
    SLICE_TIMEOUT_S,
    Library,
    ListedPresets,
    PresetChoice,
    SliceReport,
    check_paths,
    list_presets,
    move_sliced,
    resolve,
    run_slicer,
)

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Mapping

    from culm.presets import SlicerSettings

NAME = "OrcaSlicer"
# The vendor directory of the filament presets that every printer's presets may name.
_SHARED_FILAMENTS = "OrcaFilamentLibrary"
# What OrcaSlicer names the G-code of the first plate.
_SLICED = "plate_1.gcode"
# The name culm gives the 3MF that holds the G-code.
_SLICED_3MF = "plate.gcode.3mf"
# A warning that OrcaSlicer's own PLA and PETG presets raise in every slice, and Bambu
# Studio's do not.
_ROUTINE_WARNING = "bed_temperature_too_high_than_filament"
# What the other warnings in a sliced 3MF mean, where their name does not say it.
_WARNINGS = {
    "the_actual_nozzle_hrc_smaller_than_the_required_nozzle_hrc": "the filament needs a harder "
    "nozzle than the printer preset has",
}
# The time, thread and level that OrcaSlicer puts before a logged line.
_LOG_PREFIX = re.compile(r"^(\[[^\]]*\]\s*)+")
_LAST_LINE = "run found error, exit"


@dataclass(frozen=True)
class OrcaSlicer:
    """
    OrcaSlicer's command line with the presets to slice with.
    """

    executable: Path
    """
    The OrcaSlicer binary to run.
    """
    profiles: Path
    """
    Directory of the shipped presets as JSON files, with one directory per vendor.
    """
    saved_presets: Path
    """
    Directory of the presets the user saved in OrcaSlicer.
    """
    choice: PresetChoice
    name: str = NAME
    vendor: str | None = None
    """
    The only vendor whose printers to slice for, such as `BBL`. None means every vendor.
    The filaments all vendors share are there either way.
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
        The OrcaSlicer that `settings` name, laid out as on this platform.
        """
        layout, app = apps.orca(), settings.orca_app.expanduser()
        return cls(
            app / layout.executable,
            settings.orca_profiles or app / layout.resources / "profiles",
            settings.orca_saved_presets,
            choice,
            vendor=vendor,
            into_3mf=into_3mf,
        )

    def _vendors(self) -> tuple[Path, ...]:
        root = self.profiles.expanduser()
        # The directory also holds JSON files that index no vendor's presets.
        vendors = tuple(
            sorted(
                vendor
                for index in root.glob("*.json")
                if (vendor := index.with_suffix("")).is_dir()
                and (self.vendor in (None, vendor.name) or vendor.name == _SHARED_FILAMENTS)
            )
        )
        if not vendors:
            if not self.executable.expanduser().is_file():
                raise PrinterError(
                    f"no OrcaSlicer at {self.executable}: set slicer.orca_app in the config "
                    "to the directory it is installed in"
                )
            raise PrinterError(
                f"no OrcaSlicer presets as JSON files in {root}: set slicer.orca_profiles "
                "in the config to resources/profiles of a checkout of OrcaSlicer's source "
                "at the app's version"
            )
        return vendors

    def library(self, machine: str | None = None) -> Library:
        """
        The presets of every vendor, or with `machine` those of that printer preset's
        vendor and the filaments all vendors share.
        """
        vendors = self._vendors()
        everything = Library(NAME, vendors, self.saved_presets)
        if machine is None:
            return everything
        home = everything.vendor("machine", machine)
        shared = tuple(vendor for vendor in vendors if vendor.name == _SHARED_FILAMENTS)
        return Library(NAME, (home, *(v for v in shared if v != home)), self.saved_presets)

    def presets(self, kind: str, machine: str | None = None) -> ListedPresets:
        """
        The presets of `kind`, or with `machine` those for that printer preset.
        """
        return list_presets(self.library, kind, machine)

    def slice(self, model: Path, output: Path, timeout_s: float = SLICE_TIMEOUT_S) -> SliceReport:
        """
        Slice `model` with OrcaSlicer and write the sliced file to `output`.

        Raises `PrinterError` when a preset is missing, OrcaSlicer cannot be run, does
        not finish within `timeout_s` seconds, or does not write the sliced file.
        """
        if model.suffix.lower() not in (".stl", ".3mf"):
            raise PrinterError(f"culm slices an STL or 3MF model with OrcaSlicer: {model.name}")
        check_paths(model, output)
        if not self.choice.machine:
            raise PrinterError(
                "no printer preset: pass --machine or set machine in the config "
                "(culm presets machine lists them)"
            )
        presets = resolve(self.library(self.choice.machine), self.choice)
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            preset_files = {kind: workdir / f"{kind}.json" for kind in KINDS}
            for kind, path in preset_files.items():
                path.write_text(json.dumps(presets.merged[kind]), encoding="utf-8")
            command = self._command(preset_files, presets.bed_type, model.resolve(), workdir)
            done = run_slicer(NAME, command, workdir, timeout_s)
            sliced = workdir / (_SLICED_3MF if self.into_3mf else _SLICED)
            if done.returncode != 0 or not sliced.is_file():
                raise PrinterError(_failure(done))
            warnings = _warnings(sliced) if self.into_3mf else ()
            move_sliced(sliced, output)
        return SliceReport(output, presets, warnings)

    def _command(
        self, preset_files: Mapping[str, Path], bed_type: str, model: Path, workdir: Path
    ) -> list[str]:
        """
        The command line that slices `model` into `workdir`.
        """
        # --min-save leaves the mesh out, as it does for Bambu Studio.
        exported = ["--min-save", "--export-3mf", _SLICED_3MF] if self.into_3mf else []
        return [
            str(self.executable),
            "--curr-bed-type",
            bed_type,
            "--load-settings",
            f"{preset_files['machine']};{preset_files['process']}",
            "--load-filaments",
            str(preset_files["filament"]),
            "--arrange",
            "1",
            "--slice",
            "0",
            *exported,
            "--outputdir",
            str(workdir),
            str(model),
        ]


def _warnings(sliced: Path) -> tuple[str, ...]:
    """
    The warnings in the slice information of a `.gcode.3mf`, less the routine one.
    """
    try:
        with zipfile.ZipFile(sliced) as archive:
            root = ET.fromstring(archive.read("Metadata/slice_info.config"))
    except (OSError, zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        raise PrinterError(f"OrcaSlicer wrote a sliced file that cannot be read: {e}") from e
    found = [warning.get("msg", "") for warning in root.iter("warning")]
    return tuple(
        dict.fromkeys(
            _WARNINGS.get(name, name.replace("_", " "))
            for name in found
            if name and name != _ROUTINE_WARNING
        )
    )


def _failure(done: subprocess.CompletedProcess[bytes]) -> str:
    """
    Why OrcaSlicer wrote no G-code, from its exit status and the last line it printed.
    """
    if done.returncode < 0:
        return f"OrcaSlicer crashed with signal {-done.returncode}"
    printed = (done.stdout + b"\n" + done.stderr).decode("utf-8", "replace")
    lines = [
        text
        for line in printed.splitlines()
        if (text := _LOG_PREFIX.sub("", line.strip())) and text != _LAST_LINE
    ]
    reason = lines[-1] if lines else "it printed nothing"
    return f"OrcaSlicer could not slice the model (exit status {done.returncode}): {reason}"
