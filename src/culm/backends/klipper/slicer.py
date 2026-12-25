"""
Slicing for a Klipper printer with OrcaSlicer's command line, with the presets merged as
`culm.presets` describes.

OrcaSlicer's app no longer holds its presets as JSON files, so they are read from a
checkout of its source, and the command line needs the build plate named:
epistem/orcaslicer-cli-slice-for-klipper.md.
"""

from __future__ import annotations

import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from culm.errors import PrinterError
from culm.presets import (
    KINDS,
    SLICE_TIMEOUT_S,
    Library,
    PresetChoice,
    SliceReport,
    check_paths,
    move_sliced,
    resolve,
    run_slicer,
)

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Mapping

NAME = "OrcaSlicer"
# The vendor directory of the filament presets that every printer's presets may name.
_SHARED_FILAMENTS = "OrcaFilamentLibrary"
# What OrcaSlicer names the G-code of the first plate.
_SLICED = "plate_1.gcode"
# The time, thread and level that OrcaSlicer puts before a logged line.
_LOG_PREFIX = re.compile(r"^(\[[^\]]*\]\s*)+")
_LAST_LINE = "run found error, exit"


@dataclass(frozen=True)
class OrcaSlicer:
    """
    OrcaSlicer's command line with the presets to slice with.
    """

    app: Path
    """
    The `Contents` directory of the OrcaSlicer to run.
    """
    profiles: Path | None
    """
    Directory of the shipped presets as JSON files. None means the app's own.
    """
    saved_presets: Path
    """
    Directory of the presets the user saved in OrcaSlicer.
    """
    choice: PresetChoice
    name: str = NAME

    @property
    def executable(self) -> Path:
        """
        The OrcaSlicer binary.
        """
        return self.app / "MacOS" / "OrcaSlicer"

    def _vendors(self) -> tuple[Path, ...]:
        root = (self.profiles or self.app / "Resources" / "profiles").expanduser()
        # The directory also holds JSON files that index no vendor's presets.
        vendors = tuple(
            sorted(
                vendor
                for index in root.glob("*.json")
                if (vendor := index.with_suffix("")).is_dir()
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

    def slice(self, model: Path, output: Path, timeout_s: float = SLICE_TIMEOUT_S) -> SliceReport:
        """
        Slice `model` with OrcaSlicer and write the G-code to `output`.

        Raises `PrinterError` when a preset is missing, OrcaSlicer cannot be run, does
        not finish within `timeout_s` seconds, or does not write the G-code.
        """
        if model.suffix.lower() not in (".stl", ".3mf"):
            raise PrinterError(f"culm slices an STL or 3MF model with OrcaSlicer: {model.name}")
        check_paths(model, output)
        if not self.choice.machine:
            raise PrinterError(
                "no printer preset: pass --machine or set machine for the printer in the "
                "config (culm presets machine lists them)"
            )
        presets = resolve(self.library(self.choice.machine), self.choice)
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            preset_files = {kind: workdir / f"{kind}.json" for kind in KINDS}
            for kind, path in preset_files.items():
                path.write_text(json.dumps(presets.merged[kind]), encoding="utf-8")
            command = orca_command(
                self.executable, preset_files, presets.bed_type, model.resolve(), workdir
            )
            done = run_slicer(NAME, command, workdir, timeout_s)
            sliced = workdir / _SLICED
            if done.returncode != 0 or not sliced.is_file():
                raise PrinterError(_failure(done))
            move_sliced(sliced, output)
        return SliceReport(output, presets, ())


def orca_command(
    executable: Path, preset_files: Mapping[str, Path], bed_type: str, model: Path, workdir: Path
) -> list[str]:
    """
    The OrcaSlicer command line that slices `model` into `workdir`.
    """
    return [
        str(executable),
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
        "--outputdir",
        str(workdir),
        str(model),
    ]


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
