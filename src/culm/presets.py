"""
Presets of Bambu Studio and the slicers derived from it, and what a slice reports.

Such a slicer keeps its presets as JSON files in one directory per vendor, with an index
file `VENDOR.json` beside the directory. Its command line reads only the keys written
in a preset file, so a preset is merged with its parents and templates before a slice.

A preset is named by the name of one the slicer ships, the name of one the user saved
in it, or the path of a `.json` file. The last two hold what differs from the preset
they name in `inherits`.
"""

from __future__ import annotations

import functools
import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from culm import apps
from culm.errors import PrinterError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

SLICE_TIMEOUT_S = 600.0
KINDS = ("machine", "process", "filament")
# The slicers by the names that the config and --slicer give them.
STUDIO, ORCA, PRUSA = SLICERS = ("studio", "orca", "prusa")
# Those that slice for a Bambu printer.
BAMBU_SLICERS = (STUDIO, ORCA)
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
class PresetChoice:
    """
    The presets to slice with, by name or file. None means the default.
    """

    machine: str | None = None
    """
    Printer preset, such as `Bambu Lab H2S 0.4 nozzle`. It has no default.
    """
    process: str | None = None
    """
    Defaults to the printer preset's `default_print_profile`. PrusaSlicer has no default.
    """
    filament: str | None = None
    """
    It has no default: the printer preset's is most often PLA, whatever is loaded.
    """
    bed_type: str | None = None
    """
    Build plate, such as `Textured PEI Plate`. Defaults to the printer model's.
    """


@dataclass(frozen=True)
class SlicerSettings:
    """
    The `[slicer]` table of the config: where the slicers are, and the presets for a
    Bambu printer. Any other printer names its presets in its own table.

    The paths default to those of this platform's `culm.apps.Layout`.
    """

    choice: PresetChoice = PresetChoice()
    bambu_slicer: str = STUDIO
    """
    The slicer for a Bambu printer: one of `BAMBU_SLICERS`.
    """
    studio_app: Path = field(default_factory=lambda: apps.studio().app)
    """
    Bambu Studio's app directory.
    """
    saved_presets: Path = field(default_factory=lambda: apps.studio().saved_presets)
    """
    Directory of the presets the user saved in Bambu Studio.
    """
    orca_app: Path = field(default_factory=lambda: apps.orca().app)
    """
    OrcaSlicer's app directory.
    """
    orca_profiles: Path | None = None
    """
    Directory of OrcaSlicer's presets as JSON files: `resources/profiles` of a checkout
    of its source at the app's version. None means the app's own.
    """
    orca_saved_presets: Path = field(default_factory=lambda: apps.orca().saved_presets)
    """
    Directory of the presets the user saved in OrcaSlicer.
    """
    prusa_app: Path = field(default_factory=lambda: apps.prusa().app)
    """
    PrusaSlicer's app directory.
    """
    prusa_datadir: Path = field(default_factory=lambda: apps.prusa().saved_presets)
    """
    The directory where PrusaSlicer keeps its settings and presets.
    """


@dataclass(frozen=True)
class Presets:
    """
    The merged presets of one slice, by kind, and the build plate.
    """

    merged: Mapping[str, Mapping[str, object]]
    bed_type: str
    """
    Empty for a slicer that has no such setting.
    """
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


@dataclass(frozen=True)
class ListedPresets:
    """
    The presets of one kind that a user can choose from.
    """

    names: tuple[str, ...]
    saved: frozenset[str]
    """
    The names of those the user saved in the slicer.
    """


# Cached because merging one preset looks up each of its parents and templates.
@functools.cache
def _index(vendor: Path) -> Mapping[str, Mapping[str, Path]]:
    """
    Preset files by kind and preset name, from the index file next to `vendor`.

    A file is not always named after its preset.
    """
    path = vendor.with_suffix(".json")
    try:
        document = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError) as e:
        # ValueError: text that is not JSON, or not UTF-8.
        raise PrinterError(f"cannot read the preset index {path}: {e}") from e
    index: dict[str, dict[str, Path]] = {kind: {} for kind in _INDEX_LISTS}
    for kind, lists in _INDEX_LISTS.items():
        for entry in (e for name in lists for e in document.get(name, [])):
            match entry:
                case {"name": str(name), "sub_path": str(sub_path)}:
                    index[kind][name] = vendor / sub_path
    return index


def vendor_directories(profiles: Path) -> tuple[Path, ...]:
    """
    The vendor directories in a slicer's directory of shipped presets, in order.
    """
    # The directory also holds JSON files that index no vendor's presets.
    return tuple(
        sorted(
            vendor
            for index in profiles.expanduser().glob("*.json")
            if (vendor := index.with_suffix("")).is_dir()
        )
    )


def _is_file(name: str) -> bool:
    """
    Whether `name` names a preset by the path of its file.
    """
    return name.endswith(".json")


def _read(path: Path) -> dict[str, object]:
    try:
        document = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError) as e:
        raise PrinterError(f"cannot read the preset {path}: {e}") from e
    if not isinstance(document, dict):
        raise PrinterError(f"the preset {path} is not a JSON object")
    # A preset file may leave its name to the name of the file.
    document.setdefault("name", path.stem)
    return document


def first(value: object) -> str | None:
    """
    `value` when it is a string, or its first item when it is a list of them.
    """
    match value:
        case str(text) if text:
            return text
        case [str(text), *_] if text:
            return text
    return None


@dataclass(frozen=True)
class Library:
    """
    The presets one slicer can slice with.
    """

    slicer: str
    """
    The slicer's name, for messages.
    """
    vendors: tuple[Path, ...]
    """
    The vendor directories of the shipped presets. A name is looked up in each in turn.
    """
    saved: Path | None = None
    """
    Directory of the presets the user saved in the slicer, in one directory per account.
    """

    def _saved(self, kind: str) -> dict[str, Path]:
        """
        Files of the saved presets of `kind`, by preset name.

        The name is read from the file. A file that is no preset is left out. The slicers
        keep a preset that inherits from none, such as a filament the user made, in `base`.
        """
        found: dict[str, Path] = {}
        root = self.saved.expanduser() if self.saved else None
        patterns = (f"*/{kind}/base/*.json", f"*/{kind}/*.json")
        for path in (p for pattern in patterns for p in sorted(root.glob(pattern))) if root else ():
            try:
                document = json.loads(path.read_text("utf-8"))
            except (OSError, ValueError):
                continue
            match document:
                case {"name": str(name)}:
                    found[name] = path
        return found

    def _shipped(self, kind: str, name: str, near: Path | None = None) -> tuple[Path, Path] | None:
        """
        The vendor directory and the file of a shipped preset, looking in `near` first.
        """
        for vendor in (*((near,) if near else ()), *self.vendors):
            if path := _index(vendor)[kind].get(name):
                return vendor, path
        return None

    def _find(self, kind: str, name: str, near: Path | None) -> tuple[Path | None, Path]:
        if _is_file(name):
            path = Path(name).expanduser()
            if not path.is_file():
                raise PrinterError(f"no preset file at {name}")
            return near, path
        if found := self._shipped(kind, name, near):
            return found
        if saved := self._saved(kind).get(name):
            return near, saved
        raise PrinterError(f"{self.slicer} has no {kind} preset named {name!r}")

    def load(self, kind: str, name: str) -> dict[str, object]:
        """
        The preset as its file holds it. Raises `PrinterError` when there is none.
        """
        return _read(self._find(kind, name, None)[1])

    def is_shipped(self, kind: str, name: str) -> bool:
        """
        Whether `name` is the name of a preset the slicer ships.
        """
        return not _is_file(name) and self._shipped(kind, name) is not None

    def vendor(self, kind: str, name: str) -> Path:
        """
        The vendor directory of a shipped preset, or of the nearest shipped preset that a
        custom one inherits from. Raises `PrinterError` when there is none.
        """
        seen = set()
        while name not in seen:
            seen.add(name)
            if not _is_file(name) and (found := self._shipped(kind, name)):
                return found[0]
            match self.load(kind, name).get("inherits"):
                case str(parent) if parent:
                    name = parent
                case _:
                    break
        raise PrinterError(f"the {kind} preset {name!r} inherits from no preset of {self.slicer}")

    def flatten(self, kind: str, name: str, near: Path | None = None) -> dict[str, object]:
        """
        Settings of a preset with its parents and templates merged in.

        A preset's own keys win over its `include` templates, which win over `inherits`.
        The presets a shipped preset names are looked up in its own vendor first.
        Raises `PrinterError` when the preset or one it names is missing.
        """
        vendor, path = self._find(kind, name, near)
        own = _read(path)
        merged: dict[str, object] = {}
        match own.get("inherits"):
            case str(parent) if parent:
                merged.update(self.flatten(kind, parent, vendor))
        match own.get("include"):
            case list(templates):
                for template in templates:
                    settings = self.flatten(kind, str(template), vendor)
                    merged.update({k: v for k, v in settings.items() if k not in _TEMPLATE_META})
        merged.update({k: v for k, v in own.items() if k != "include"})
        merged["inherits"] = ""
        return merged

    def names(self, kind: str, *, saved: bool = True) -> list[str]:
        """
        Names of the presets of `kind` that a user can select: the shipped ones in order,
        then, with `saved`, the ones saved in the slicer.
        """
        shipped = sorted(
            {
                name
                for vendor in self.vendors
                for name, path in _index(vendor)[kind].items()
                if _read(path).get("instantiation") == "true"
            }
        )
        own = sorted(self._saved(kind)) if saved else ()
        return [*shipped, *(name for name in own if name not in shipped)]

    def changes(self, kind: str, name: str) -> dict[str, object] | None:
        """
        The settings a custom preset changes in its parent, or None for a shipped preset.
        """
        if self.is_shipped(kind, name):
            return None
        own = self.load(kind, name)
        return {key: value for key, value in own.items() if key not in _CUSTOM_META}


def _is_for(library: Library, kind: str, name: str, machine: str) -> bool:
    """
    Whether a preset can be sliced with for the printer preset `machine`. One that lists
    no printers is for all of them. A saved preset whose parent is another vendor's is
    not for this library's printers.
    """
    try:
        printers = library.flatten(kind, name).get("compatible_printers")
    except PrinterError:
        return False
    return not printers or (isinstance(printers, list) and machine in printers)


def list_presets(
    library_for: Callable[[str | None], Library], kind: str, machine: str | None
) -> ListedPresets:
    """
    The presets of `kind`, or with `machine` those for that printer preset, from the library
    that `library_for` gives for a printer preset, or for None the whole one.
    """
    everything = library_for(None)
    if machine and machine not in everything.names("machine"):
        raise PrinterError(
            f"{everything.slicer} has no printer preset named {machine!r} "
            "(culm presets machine lists them)"
        )
    library = library_for(machine) if machine else everything
    names = library.names(kind)
    if machine and kind != "machine":
        names = [name for name in names if _is_for(library, kind, name, machine)]
    shipped = set(library.names(kind, saved=False))
    return ListedPresets(tuple(names), frozenset(names) - shipped)


def need_filament(choice: PresetChoice) -> str:
    """
    The chosen filament preset. Raises `PrinterError` when none is named.
    """
    if not choice.filament:
        raise PrinterError(
            "no filament preset: find out which filament is loaded, from the printer or the "
            "user, and pass its preset with --filament "
            f"(culm presets filament --machine '{choice.machine}' lists them)"
        )
    return choice.filament


def _check_compatible(preset: Mapping[str, object], kind: str, machine: str) -> None:
    match preset.get("compatible_printers"):
        case list(printers) if printers and machine not in printers:
            raise PrinterError(f"the {kind} preset {preset.get('name')!r} is not for {machine!r}")


def resolve(library: Library, choice: PresetChoice) -> Presets:
    """
    Merge the presets that `choice` names, filling in the printer preset's defaults.

    Raises `PrinterError` when no printer or filament preset is named, a preset is missing,
    the process or filament preset is for another printer, or nothing names a build plate.
    """
    if not choice.machine:
        raise PrinterError("no printer preset: pass --machine (culm presets machine lists them)")
    filament = need_filament(choice)
    machine = library.flatten("machine", choice.machine)
    vendor = library.vendor("machine", choice.machine)

    @functools.cache
    def model() -> Mapping[str, object]:
        match machine.get("printer_model"):
            case str(name) if name and library.is_shipped("machine", name):
                return library.flatten("machine", name, vendor)
        return {}

    names = {
        "machine": choice.machine,
        "process": choice.process or first(machine.get("default_print_profile")),
        "filament": filament,
    }
    merged: dict[str, Mapping[str, object]] = {"machine": machine}
    changes: dict[str, Mapping[str, object]] = {}
    for kind, name in names.items():
        if not name:
            raise PrinterError(f"the printer preset names no default {kind} preset: pass --{kind}")
        if kind != "machine":
            merged[kind] = library.flatten(kind, name, vendor)
            _check_compatible(merged[kind], kind, str(machine.get("name")))
        if (changed := library.changes(kind, name)) is not None:
            changes[kind] = changed
    bed_type = (
        choice.bed_type
        or first(machine.get("default_bed_type"))
        or first(model().get("default_bed_type"))
    )
    if not bed_type:
        raise PrinterError("the printer preset names no default build plate: pass --bed-type")
    return Presets(merged, bed_type, changes)


class Slicer(Protocol):
    """
    A slicer that `culm slice` runs for the printers of one backend.
    """

    @property
    def name(self) -> str:
        """
        The slicer's name, for messages.
        """
        ...

    def presets(self, kind: str, machine: str | None = None) -> ListedPresets:
        """
        The presets of `kind` to choose from: all of them, or those for a printer preset.
        """
        ...

    def slice(self, model: Path, output: Path, timeout_s: float = SLICE_TIMEOUT_S) -> SliceReport:
        """
        Slice `model` and write the sliced file to `output`.

        Raises `PrinterError` when a preset is missing, the slicer cannot be run, does
        not finish within `timeout_s` seconds, or reports that the slice failed.
        """
        ...


def check_paths(model: Path, output: Path) -> None:
    """
    Raise `PrinterError` when `model` cannot be sliced into `output`.
    """
    if not model.is_file():
        raise PrinterError(f"no model file at {model}")
    if output.is_dir():
        raise PrinterError(f"{output} is a directory: name the sliced file")
    if output.exists() and output.samefile(model):
        raise PrinterError(f"{output} is the model: the sliced file would replace it")


def slice_command(
    executable: Path,
    presets: Presets,
    model: Path,
    workdir: Path,
    *,
    into_3mf: str | None = None,
) -> list[str]:
    """
    The command line with which Bambu Studio or OrcaSlicer slices `model` into `workdir`,
    where it also writes the merged presets.

    The slicer writes the G-code of each plate, and with `into_3mf` a sliced file of that
    name with every plate.
    """
    files = {kind: workdir / f"{kind}.json" for kind in KINDS}
    for kind, path in files.items():
        path.write_text(json.dumps(presets.merged[kind]), encoding="utf-8")
    # --min-save leaves the mesh out, as the sliced file that the slicer's window exports does.
    exported = ["--min-save", "--export-3mf", into_3mf] if into_3mf else []
    return [
        str(executable),
        "--curr-bed-type",
        presets.bed_type,
        "--load-settings",
        f"{files['machine']};{files['process']}",
        "--load-filaments",
        str(files["filament"]),
        "--arrange",
        "1",
        "--slice",
        "0",
        *exported,
        "--outputdir",
        str(workdir),
        str(model.resolve()),
    ]


def plate_count(workdir: Path) -> int:
    """
    How many plates the slice in `workdir` takes. Each has a G-code file of its own there.
    """
    return len(list(workdir.glob("plate_*.gcode")))


def check_one_plate(plates: int) -> None:
    """
    Raise `PrinterError` when a slice into a `.gcode` takes more than one plate.
    """
    if plates > 1:
        raise PrinterError(
            f"the model takes {plates} plates, and a .gcode holds one: slice fewer of "
            "its parts at a time"
        )


def plates_warning(plates: int) -> tuple[str, ...]:
    """
    A warning for a `.gcode.3mf` with more than one plate.
    """
    if plates <= 1:
        return ()
    return (
        f"the model takes {plates} plates, each a print of its own: the job is plate 1, and "
        "check and print take another one with --plate",
    )


def run_slicer(
    name: str, command: list[str], workdir: Path, timeout_s: float
) -> subprocess.CompletedProcess[bytes]:
    """
    Run a slicer's command line in `workdir` and return what it printed.

    Raises `PrinterError` when it cannot be run or does not finish within `timeout_s`.
    """
    try:
        # Without a stdin of its own, the slicer would share the one that `culm mcp`
        # reads its requests from.
        return subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout_s,
            check=False,
            cwd=workdir,
        )
    except subprocess.TimeoutExpired as e:
        raise PrinterError(f"{name} did not finish within {timeout_s:g} s") from e
    except OSError as e:
        raise PrinterError(f"cannot run {command[0]}: {e}") from e


def move_sliced(sliced: Path, output: Path) -> None:
    """
    Move the file a slicer wrote to `output`.
    """
    try:
        shutil.move(sliced, output)
    except OSError as e:
        raise PrinterError(f"cannot write the sliced file to {output}: {e}") from e
