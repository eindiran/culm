"""
Slicing with Bambu Studio's command line, with the presets merged as `culm.presets`
describes.

The command line takes Cool Plate as the build plate unless it is told another.
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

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

NAME = "Bambu Studio"
SLICED_SUFFIX = ".gcode.3mf"
# The vendor directory of the presets for Bambu printers, in Bambu Studio and OrcaSlicer.
VENDOR = "BBL"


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

    def library(self, machine: str | None = None) -> Library:
        """
        The presets this Bambu Studio ships for Bambu printers and the ones saved in it.
        """
        return Library(NAME, (self.profiles / VENDOR,), self.saved_presets)

    def presets(self, kind: str, machine: str | None = None) -> ListedPresets:
        """
        The presets of `kind`, or with `machine` those for that printer preset.
        """
        return list_presets(self.library, kind, machine)

    def slice(self, model: Path, output: Path, timeout_s: float = SLICE_TIMEOUT_S) -> SliceReport:
        """
        Slice `model` with Bambu Studio and write the sliced file to `output`.

        Raises `PrinterError` when a preset is missing, Bambu Studio cannot be run, does
        not finish within `timeout_s` seconds, or reports that the slice failed.
        """
        if model.suffix.lower() in (".step", ".stp"):
            raise PrinterError("Bambu Studio's command line reads no STEP files: export an STL")
        check_paths(model, output)
        if not self.choice.machine:
            raise PrinterError(
                "no printer preset: pass --machine or set slicer.machine in the config "
                "(culm presets machine lists them)"
            )
        presets = resolve(self.library(), self.choice)
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            preset_files = {kind: workdir / f"{kind}.json" for kind in KINDS}
            for kind, path in preset_files.items():
                path.write_text(json.dumps(presets.merged[kind]), encoding="utf-8")
            command = studio_command(
                self.executable, preset_files, presets.bed_type, model.resolve(), workdir
            )
            done = run_slicer(NAME, command, workdir, timeout_s)
            result = _read_result(workdir, done)
            move_sliced(workdir / f"plate{SLICED_SUFFIX}", output)
        return SliceReport(output, presets, _warnings(result))


def studio_command(
    executable: Path, preset_files: Mapping[str, Path], bed_type: str, model: Path, workdir: Path
) -> list[str]:
    """
    The Bambu Studio command line that slices `model` into `workdir`.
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
        # Leaves the mesh out, as the sliced file that Bambu Studio's window exports does.
        "--min-save",
        "--export-3mf",
        f"plate{SLICED_SUFFIX}",
        "--outputdir",
        str(workdir),
        str(model),
    ]


def _read_result(workdir: Path, done: subprocess.CompletedProcess[bytes]) -> dict[str, object]:
    try:
        result = json.loads((workdir / "result.json").read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as e:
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
