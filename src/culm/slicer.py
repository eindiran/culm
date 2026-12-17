"""
Slicing with Bambu Studio's command line.

The command line reads only the keys written in a preset file. The presets Bambu Studio
ships name parents and templates, so they are merged into full files before a slice:
epistem/studio-cli-ignores-preset-inheritance.md. The command line also takes Cool Plate
as the build plate unless it is told another: epistem/studio-cli-slice-defaults.md.

A preset is named in one of three ways: by the name of one Bambu Studio ships, by the
name of one the user saved in Bambu Studio, or by the path of a `.json` file. The last
two hold what differs from the preset they name in `inherits`, and are merged with it
like a shipped one: epistem/studio-cli-takes-merged-custom-presets.md.
"""

from __future__ import annotations

import functools
import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from culm.connection import PrinterError

if TYPE_CHECKING:
    from collections.abc import Mapping

DEFAULT_STUDIO_APP = Path("/Applications/BambuStudio.app/Contents")
# Where Bambu Studio keeps the presets its user saved, in one directory per account.
DEFAULT_SAVED_PRESETS = Path("~/Library/Application Support/BambuStudio/user")
SLICE_TIMEOUT_S = 600.0
SLICED_SUFFIX = ".gcode.3mf"
KINDS = ("machine", "process", "filament")
# Keys that describe a preset file and are not settings of the preset that includes it.
_TEMPLATE_META = frozenset({"name", "type", "from", "instantiation", "setting_id"})
# Keys of a custom preset that say what it is and where it came from, and change no setting.
_CUSTOM_META = _TEMPLATE_META | {
    "inherits",
    "version",
    "print_settings_id",
    "filament_settings_id",
    "printer_settings_id",
}
# The lists of the preset index that hold each kind. A printer model is a machine file.
_INDEX_LISTS = {
    "machine": ("machine_model_list", "machine_list"),
    "process": ("process_list",),
    "filament": ("filament_list",),
}


@dataclass(frozen=True)
class SlicerSettings:
    """
    Which Bambu Studio to run and which presets to slice with. None means the default.
    """

    studio_app: Path = DEFAULT_STUDIO_APP
    machine: str | None = None
    """
    Printer preset, such as `Bambu Lab H2S 0.4 nozzle`. It has no default.
    """
    process: str | None = None
    """
    Defaults to the printer preset's `default_print_profile`.
    """
    filament: str | None = None
    """
    Defaults to the first of the printer preset's `default_filament_profile`.
    """
    bed_type: str | None = None
    """
    Build plate, such as `Textured PEI Plate`. Defaults to the printer model's.
    """
    saved_presets: Path = DEFAULT_SAVED_PRESETS
    """
    Directory of the presets the user saved in Bambu Studio.
    """

    @property
    def profiles(self) -> Path:
        """
        Directory of the presets that this Bambu Studio ships for Bambu printers.
        """
        return self.studio_app / "Resources" / "profiles" / "BBL"

    @property
    def executable(self) -> Path:
        """
        The Bambu Studio binary.
        """
        return self.studio_app / "MacOS" / "BambuStudio"


@dataclass(frozen=True)
class Presets:
    """
    The merged presets of one slice, by kind, and the build plate.
    """

    merged: Mapping[str, Mapping[str, object]]
    bed_type: str
    changes: Mapping[str, Mapping[str, object]]
    """
    For each kind whose preset is a custom one: the settings it changes in its parent.
    """

    def name(self, kind: str) -> str:
        """
        Name of the preset of `kind`.
        """
        return str(self.merged[kind].get("name"))


@dataclass(frozen=True)
class SliceReport:
    """
    A finished slice: where the file is, what it was sliced with, and any warnings.
    """

    output: Path
    presets: Presets
    warnings: tuple[str, ...]


# Cached because merging one preset looks up each of its parents and templates.
@functools.cache
def _index(profiles: Path) -> Mapping[str, Mapping[str, Path]]:
    """
    Preset files by kind and preset name, from the index file next to `profiles`.

    A file is not always named after its preset: epistem/studio-preset-file-names.md.
    """
    path = profiles.with_suffix(".json")
    try:
        document = json.loads(path.read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise PrinterError(f"cannot read Bambu Studio's preset index {path}: {e}") from e
    index: dict[str, dict[str, Path]] = {kind: {} for kind in _INDEX_LISTS}
    for kind, lists in _INDEX_LISTS.items():
        for entry in (e for name in lists for e in document.get(name, [])):
            match entry:
                case {"name": str(name), "sub_path": str(sub_path)}:
                    index[kind][name] = profiles / sub_path
    return index


def _saved(saved: Path | None, kind: str) -> dict[str, Path]:
    """
    Files of the presets of `kind` that the user saved in Bambu Studio, by preset name.

    The name is read from the file, as for a shipped preset. A file that is no preset is
    left out.
    """
    found: dict[str, Path] = {}
    for path in sorted(saved.expanduser().glob(f"*/{kind}/*.json")) if saved else ():
        try:
            document = json.loads(path.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        match document:
            case {"name": str(name)}:
                found[name] = path
    return found


def _is_file(name: str) -> bool:
    """
    Whether `name` names a preset by the path of its file.
    """
    return name.endswith(".json")


def _load(profiles: Path, kind: str, name: str, saved: Path | None = None) -> dict[str, object]:
    if _is_file(name):
        path = Path(name).expanduser()
        if not path.is_file():
            raise PrinterError(f"no preset file at {name}")
    else:
        found = _index(profiles)[kind].get(name) or _saved(saved, kind).get(name)
        if found is None:
            raise PrinterError(f"Bambu Studio has no {kind} preset named {name!r}")
        path = found
    try:
        document = json.loads(path.read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise PrinterError(f"cannot read the preset {path}: {e}") from e
    if not isinstance(document, dict):
        raise PrinterError(f"the preset {path} is not a JSON object")
    # A preset file may leave its name to the name of the file.
    document.setdefault("name", path.stem)
    return document


def flatten(profiles: Path, kind: str, name: str, saved: Path | None = None) -> dict[str, object]:
    """
    Settings of a preset with its parents and templates merged in.

    `name` is a shipped preset, one of the user's in `saved`, or the path of a `.json`
    file. A preset's own keys win over its `include` templates, which win over
    `inherits`. Raises `PrinterError` when the preset or one it names is missing.
    """
    own = _load(profiles, kind, name, saved)
    merged: dict[str, object] = {}
    match own.get("inherits"):
        case str(parent) if parent:
            merged.update(flatten(profiles, kind, parent, saved))
    match own.get("include"):
        case list(templates):
            for template in templates:
                settings = flatten(profiles, kind, str(template), saved)
                merged.update({k: v for k, v in settings.items() if k not in _TEMPLATE_META})
    merged.update({k: v for k, v in own.items() if k != "include"})
    merged["inherits"] = ""
    return merged


def preset_names(profiles: Path, kind: str, saved: Path | None = None) -> list[str]:
    """
    Names of the presets of `kind` that a user can select: the shipped ones in order,
    then the ones saved in Bambu Studio.
    """
    shipped = [
        name
        for name in sorted(_index(profiles)[kind])
        if _load(profiles, kind, name).get("instantiation") == "true"
    ]
    return [*shipped, *(name for name in sorted(_saved(saved, kind)) if name not in shipped)]


def _changes(profiles: Path, kind: str, name: str, saved: Path | None) -> dict[str, object] | None:
    """
    The settings a custom preset changes in its parent, or None for a shipped preset.
    """
    if not _is_file(name) and name in _index(profiles)[kind]:
        return None
    own = _load(profiles, kind, name, saved)
    return {key: value for key, value in own.items() if key not in _CUSTOM_META}


def _first(value: object) -> str | None:
    match value:
        case str(text) if text:
            return text
        case [str(text), *_] if text:
            return text
    return None


def _check_compatible(preset: Mapping[str, object], kind: str, machine: str) -> None:
    match preset.get("compatible_printers"):
        case list(printers) if printers and machine not in printers:
            raise PrinterError(f"the {kind} preset {preset.get('name')!r} is not for {machine!r}")


def resolve(settings: SlicerSettings) -> Presets:
    """
    Merge the presets that `settings` names, filling in the printer preset's defaults.

    Raises `PrinterError` when no printer preset is named, a preset is missing, or the
    process or filament preset is for another printer.
    """
    if not settings.machine:
        raise PrinterError(
            "no printer preset: pass --machine or set slicer.machine in the config "
            "(culm presets machine lists them)"
        )
    profiles, saved = settings.profiles, settings.saved_presets
    machine = flatten(profiles, "machine", settings.machine, saved)
    names = {
        "machine": settings.machine,
        "process": settings.process or _first(machine.get("default_print_profile")),
        "filament": settings.filament or _first(machine.get("default_filament_profile")),
    }
    merged: dict[str, Mapping[str, object]] = {"machine": machine}
    changes: dict[str, Mapping[str, object]] = {}
    for kind, name in names.items():
        if not name:
            raise PrinterError(f"the printer preset names no default {kind} preset: pass --{kind}")
        if kind != "machine":
            merged[kind] = flatten(profiles, kind, name, saved)
            _check_compatible(merged[kind], kind, str(machine.get("name")))
        if (changed := _changes(profiles, kind, name, saved)) is not None:
            changes[kind] = changed
    bed_type = settings.bed_type
    if not bed_type:
        model = _load(profiles, "machine", str(machine.get("printer_model")))
        bed_type = _first(model.get("default_bed_type"))
    if not bed_type:
        raise PrinterError("the printer model names no default build plate: pass --bed-type")
    return Presets(merged, bed_type, changes)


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


def slice_model(
    model: Path, output: Path, settings: SlicerSettings, timeout_s: float = SLICE_TIMEOUT_S
) -> SliceReport:
    """
    Slice `model` with Bambu Studio and write the sliced file to `output`.

    Raises `PrinterError` when a preset is missing, Bambu Studio cannot be run, does not
    finish within `timeout_s` seconds, or reports that the slice failed.
    """
    if not model.is_file():
        raise PrinterError(f"no model file at {model}")
    if output.is_dir():
        raise PrinterError(f"{output} is a directory: name the sliced file")
    if output.exists() and output.samefile(model):
        raise PrinterError(f"{output} is the model: the sliced file would replace it")
    presets = resolve(settings)
    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        preset_files = {kind: workdir / f"{kind}.json" for kind in KINDS}
        for kind, path in preset_files.items():
            path.write_text(json.dumps(presets.merged[kind]), encoding="utf-8")
        command = studio_command(
            settings.executable, preset_files, presets.bed_type, model.resolve(), workdir
        )
        try:
            # Without a stdin of its own, Bambu Studio would share the one that `culm mcp`
            # reads its requests from.
            done = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=timeout_s,
                check=False,
                cwd=workdir,
            )
        except subprocess.TimeoutExpired as e:
            raise PrinterError(f"Bambu Studio did not finish within {timeout_s:g} s") from e
        except OSError as e:
            raise PrinterError(f"cannot run {settings.executable}: {e}") from e
        result = _read_result(workdir, done)
        try:
            shutil.move(workdir / f"plate{SLICED_SUFFIX}", output)
        except OSError as e:
            raise PrinterError(f"cannot write the sliced file to {output}: {e}") from e
    return SliceReport(output, presets, _warnings(result))
