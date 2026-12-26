"""
Slicing with PrusaSlicer's command line into a `.gcode`, for a Klipper or a RepRapFirmware
printer.

PrusaSlicer finds presets by name in its data directory: those of the printers its setup
wizard added, and the ones the user saved. It lists them as JSON. It also accepts the name of
a printer preset that was not added and then slices for another printer, and it exits with 0
for some slices that failed. So the names are looked up before a slice, and the G-code is
checked after it.
"""

from __future__ import annotations

import json
import re
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Self

from culm import apps
from culm.errors import PrinterError
from culm.presets import (
    SLICE_TIMEOUT_S,
    ListedPresets,
    PresetChoice,
    Presets,
    SliceReport,
    check_paths,
    move_sliced,
    need_filament,
    run_slicer,
)

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Iterator, Mapping, Sequence

    from culm.presets import SlicerSettings

NAME = "PrusaSlicer"
_MODELS = (".stl", ".3mf", ".step", ".stp")
# The file that PrusaSlicer writes to its data directory when it is first set up.
_SETTINGS_FILE = "PrusaSlicer.ini"
_QUERY_TIMEOUT_S = 60.0
# Per kind of preset: the option that names one, and where the data directory keeps saved ones.
_OPTIONS = {
    "machine": ("--printer-profile", "printer"),
    "process": ("--print-profile", "print"),
    "filament": ("--material-profile", "filament"),
}
# Settings that say what a preset is and which others it goes with, and change no G-code.
_META = re.compile(r"\w+_settings_id|inherits\w*|compatible_\w+")
_PRINTER_PRESET = re.compile(r"^; printer_settings_id = (.*?)\s*$", re.MULTILINE)
_EDGE_BYTES = 512 << 10
# The time, thread and level that PrusaSlicer puts before a logged line.
_LOG_PREFIX = re.compile(r"^(\[[^\]]*\]\s*){3}")
_PROGRESS = re.compile(r"^\s*\d+%? => ")
_WARNING = "print warning: "
_EXPORTED = "Slicing result exported to "
# A part on the bed in a 3MF, and the label that the G-code has for one that is printed, in
# each form of the setting `gcode_label_objects`.
_PLACED = re.compile(rb"<(?:\w+:)?item\b[^>]*>")
_LEFT_OUT_ON_PURPOSE = re.compile(rb"""\bprintable\s*=\s*["']0""")
_LABELS = (
    re.compile(rb"^; printing object .*", re.MULTILINE),
    re.compile(rb"^M486 S\d+", re.MULTILINE),
)
# Klipper's label. Two parts can have the same one, and each is defined once.
_DEFINED = re.compile(rb"^EXCLUDE_OBJECT_DEFINE ", re.MULTILINE)
_LABEL_SETTING = "gcode_label_objects"
_SCRIPT_FOUND = "A post-processing script has been detected"


def _items(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def _names(profiles: object) -> list[str]:
    """
    The names in a list of profiles, which are objects with a `name` or the names alone.
    """
    named = (entry.get("name") if isinstance(entry, dict) else entry for entry in _items(profiles))
    return [name for name in named if isinstance(name, str)]


def _merged(lists: Sequence[ListedPresets]) -> ListedPresets:
    """
    The presets of several lists, each one once.
    """
    return ListedPresets(
        tuple(dict.fromkeys(name for listed in lists for name in listed.names)),
        frozenset(name for listed in lists for name in listed.saved),
    )


def _listed(shipped: object, saved: object) -> ListedPresets:
    return ListedPresets((*_names(shipped), *_names(saved)), frozenset(_names(saved)))


@dataclass(frozen=True)
class PrusaSlicer:
    """
    PrusaSlicer's command line with the presets to slice with.
    """

    executable: Path
    """
    The PrusaSlicer binary to run.
    """
    datadir: Path
    """
    The directory where PrusaSlicer keeps its settings and presets.
    """
    choice: PresetChoice
    name: str = NAME

    @classmethod
    def installed(cls, settings: SlicerSettings, choice: PresetChoice) -> Self:
        """
        The PrusaSlicer that `settings` name, laid out as on this platform.
        """
        app = settings.prusa_app.expanduser()
        return cls(app / apps.prusa().executable, settings.prusa_datadir.expanduser(), choice)

    def _run(self, workdir: Path, *args: str, timeout_s: float = _QUERY_TIMEOUT_S) -> _Printed:
        if not self.executable.is_file():
            raise PrinterError(
                f"no PrusaSlicer at {self.executable}: set slicer.prusa_app in the config to "
                "the directory it is installed in"
            )
        if not (self.datadir / _SETTINGS_FILE).is_file():
            raise PrinterError(
                f"PrusaSlicer has no settings in {self.datadir}: open it once and add the "
                "printer in its setup wizard, or set slicer.prusa_datadir in the config"
            )
        command = [str(self.executable), "--datadir", str(self.datadir), *args]
        return _Printed.of(run_slicer(NAME, command, workdir, timeout_s))

    def _query(self, *args: str) -> Mapping[str, object]:
        """
        The JSON object that answers a query. PrusaSlicer exits with 1 after every query.
        """
        with tempfile.TemporaryDirectory() as tmp:
            printed = self._run(Path(tmp), *args)
        try:
            document = json.loads(printed.stdout)
        except json.JSONDecodeError as e:
            raise PrinterError(f"PrusaSlicer did not list its presets: {printed.reason()}") from e
        return document if isinstance(document, dict) else {}

    def _machines(self) -> ListedPresets:
        """
        The presets of the printers that were added to PrusaSlicer.
        """
        found = []
        for model in _items(self._query("--query-printer-models").get("printer_models")):
            if not isinstance(model, dict) or model.get("technology") != "FFF":
                continue
            # A printer of the user's own, which is no vendor's, has no variants.
            if "variants" not in model:
                found.append(_listed([], model.get("printer_profiles")))
            for variant in _items(model.get("variants")):
                if isinstance(variant, dict):
                    shipped, saved = "printer_profiles", "user_printer_profiles"
                    found.append(_listed(variant.get(shipped), variant.get(saved)))
        return _merged(found)

    def _processes(self, machine: str) -> tuple[ListedPresets, dict[str, ListedPresets]]:
        """
        The process presets for the printer preset `machine`, and the filament presets that
        go with each of them.
        """
        found = self._query("--query-print-filament-profiles", f"--printer-profile={machine}")
        shipped, saved = found.get("print_profiles"), found.get("user_print_profiles")
        filaments = {
            str(process.get("name")): _listed(
                process.get("filament_profiles"), process.get("user_filament_profiles")
            )
            for process in (*_items(shipped), *_items(saved))
            if isinstance(process, dict)
        }
        return _listed(shipped, saved), filaments

    def presets(self, kind: str, machine: str | None = None) -> ListedPresets:
        """
        The presets of `kind` for the printers that were added to PrusaSlicer, or with
        `machine` for that printer preset.
        """
        machines = self._machines()
        if kind == "machine":
            return machines
        if machine:
            self._need("machine", machine, machines)
        found = []
        for name in [machine] if machine else machines.names:
            processes, filaments = self._processes(name)
            found.extend([processes] if kind == "process" else filaments.values())
        return _merged(found)

    def _need(self, kind: str, name: str, listed: ListedPresets) -> None:
        """
        Raise `PrinterError` unless `name` is among the presets that can be sliced with.
        """
        if name in listed.names:
            return
        if kind == "machine":
            raise PrinterError(
                f"PrusaSlicer has no printer preset named {name!r}: add the printer in its "
                "setup wizard (culm presets machine lists the ones it has)"
            )
        raise PrinterError(
            f"PrusaSlicer has no {kind} preset named {name!r} that goes with the other presets "
            f"(culm presets {kind} --machine PRESET lists them)"
        )

    def _chosen(self) -> tuple[dict[str, str], frozenset[str]]:
        """
        The chosen preset of each kind, and the kinds whose preset is one the user saved.
        """
        choice = self.choice
        if not choice.machine:
            raise PrinterError(
                "no printer preset: pass --machine or set machine in the config "
                "(culm presets machine lists them)"
            )
        if choice.bed_type:
            raise PrinterError(
                "PrusaSlicer has no setting for the build plate: leave bed_type out, and choose "
                "a filament preset with the right bed temperature"
            )
        machines = self._machines()
        self._need("machine", choice.machine, machines)
        if not choice.process:
            raise PrinterError(
                "no process preset: PrusaSlicer names no default, so pass --process or set "
                f"process in the config (culm presets process --machine '{choice.machine}' "
                "lists them)"
            )
        filament = need_filament(choice)
        processes, filaments = self._processes(choice.machine)
        self._need("process", choice.process, processes)
        self._need("filament", filament, filaments[choice.process])
        chosen = {"machine": choice.machine, "process": choice.process, "filament": filament}
        lists = {
            "machine": machines,
            "process": processes,
            "filament": filaments[choice.process],
        }
        return chosen, frozenset(kind for kind, name in chosen.items() if name in lists[kind].saved)

    def slice(self, model: Path, output: Path, timeout_s: float = SLICE_TIMEOUT_S) -> SliceReport:
        """
        Slice `model` with PrusaSlicer and write the G-code to `output`.

        Raises `PrinterError` when a preset is missing or does not go with the others,
        PrusaSlicer cannot be run, does not finish within `timeout_s` seconds, writes no
        G-code for the chosen printer, or leaves out a part of a 3MF.
        """
        if model.suffix.lower() not in _MODELS:
            raise PrinterError(f"PrusaSlicer slices an STL, 3MF or STEP model: {model.name}")
        check_paths(model, output)
        chosen, saved = self._chosen()
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            sliced = workdir / "plate.gcode"
            placed = _placed_parts(model) if model.suffix.lower() == ".3mf" else 0
            printed = self._run(
                workdir,
                *_named(chosen),
                *(self._labels(chosen, workdir) if placed > 1 else ()),
                "--no-binary-gcode",
                "--export-gcode",
                f"--output={sliced}",
                str(model.resolve()),
                timeout_s=timeout_s,
            )
            if printed.status or not sliced.is_file():
                raise PrinterError(f"PrusaSlicer could not slice the model: {printed.reason()}")
            if (sliced_for := _printer_preset(sliced)) != chosen["machine"]:
                raise PrinterError(
                    f"PrusaSlicer sliced for {sliced_for}, and {chosen['machine']} was chosen"
                )
            if placed > 1 and (missing := placed - _printed_parts(sliced)) > 0:
                raise PrinterError(
                    f"PrusaSlicer leaves out {missing} of the {placed} parts of {model.name}, "
                    "which are not wholly on the bed: move them there in PrusaSlicer's window, "
                    "or slice fewer parts at a time"
                )
            changes, unknown = self._changes(chosen, saved, workdir)
            move_sliced(sliced, output)
        presets = Presets({kind: {"name": name} for kind, name in chosen.items()}, "", changes)
        return SliceReport(output, presets, (*printed.warnings(), *unknown))

    def _labels(self, chosen: Mapping[str, str], workdir: Path) -> tuple[str, ...]:
        """
        The option that labels the parts in the G-code, for presets that do not. The labels
        are comments.
        """
        labeled = self._settings(chosen, workdir).get(_LABEL_SETTING) in ("octoprint", "firmware")
        return () if labeled else ("--gcode-label-objects=octoprint",)

    def _changes(
        self, chosen: Mapping[str, str], saved: frozenset[str], workdir: Path
    ) -> tuple[dict[str, dict[str, object]], list[str]]:
        """
        The settings each saved preset changes in the preset it inherits from, by kind, and a
        warning for each one that cannot be compared.
        """
        changes: dict[str, dict[str, object]] = {}
        unknown = []
        for kind in chosen:
            if kind not in saved:
                continue
            parent = self._parent(kind, chosen[kind])
            own = self._settings(chosen, workdir)
            base = self._settings({**chosen, kind: parent}, workdir) if parent else {}
            if own and base:
                changes[kind] = {
                    key: value
                    for key, value in own.items()
                    if base.get(key) != value and not _META.fullmatch(key)
                }
            else:
                unknown.append(
                    f"what the saved {kind} preset {chosen[kind]} changes is not known: it "
                    "inherits from no preset that goes with the others"
                )
        return changes, unknown

    def _parent(self, kind: str, name: str) -> str | None:
        """
        The preset that the saved preset `name` inherits from.
        """
        return _read_settings(self.datadir / _OPTIONS[kind][1] / f"{name}.ini").get("inherits")

    def _settings(self, chosen: Mapping[str, str], workdir: Path) -> dict[str, str]:
        """
        Every setting of the presets together. Empty when PrusaSlicer does not merge them.
        """
        path = workdir / "settings.ini"
        path.unlink(missing_ok=True)
        self._run(workdir, *_named(chosen), f"--save={path}")
        return _read_settings(path)


def _named(chosen: Mapping[str, str]) -> Iterator[str]:
    """
    The options that name the presets. As one argument each, so that PrusaSlicer does not
    take the model for a second filament.
    """
    return (f"{_OPTIONS[kind][0]}={name}" for kind, name in chosen.items())


def _read_settings(path: Path) -> dict[str, str]:
    """
    The `key = value` lines of the file at `path`. Empty when it cannot be read.
    """
    try:
        lines = path.read_text("utf-8").splitlines()
    except (OSError, UnicodeError):
        return {}
    pairs = (line.partition("=") for line in lines if "=" in line and line[:1] != "#")
    return {key.strip(): value.strip() for key, _, value in pairs}


def _placed_parts(model: Path) -> int:
    """
    How many parts a 3MF places on the bed to be printed. 0 for a file that cannot be read,
    which PrusaSlicer then refuses itself.

    PrusaSlicer keeps the places that a 3MF gives its parts. It arranges those of other files.
    """
    try:
        with zipfile.ZipFile(model) as archive:
            models = [archive.read(n) for n in archive.namelist() if n.endswith(".model")]
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
        return 0
    placed = (item for text in models for item in _PLACED.findall(text))
    return sum(not _LEFT_OUT_ON_PURPOSE.search(item) for item in placed)


def _printed_parts(gcode: Path) -> int:
    """
    How many parts the labels in a G-code file name.
    """
    text = gcode.read_bytes()
    return max(len(_DEFINED.findall(text)), *(len(set(label.findall(text))) for label in _LABELS))


def _printer_preset(gcode: Path) -> str | None:
    """
    The printer preset that the settings at the end of a G-code file name.
    """
    with gcode.open("rb") as source:
        source.seek(max(gcode.stat().st_size - _EDGE_BYTES, 0))
        found = _PRINTER_PRESET.findall(source.read().decode("utf-8", "replace"))
    return found[-1] if found else None


@dataclass(frozen=True)
class _Printed:
    """
    What a run of PrusaSlicer printed, and its exit status.
    """

    status: int
    stdout: str
    stderr: str

    @classmethod
    def of(cls, done: subprocess.CompletedProcess[bytes]) -> Self:
        """
        The output of a finished run as text.
        """
        printed = (text.decode("utf-8", "replace") for text in (done.stdout, done.stderr))
        return cls(done.returncode, *printed)

    def reason(self) -> str:
        """
        Why there is no result: the last line that is no progress, before any logged line.
        """
        if self.status < 0:
            return f"it crashed with signal {-self.status}"
        if _SCRIPT_FOUND in self.stdout:
            return (
                "the process preset has a post-processing script, which culm does not run: "
                "choose a preset without one, or slice in PrusaSlicer's window"
            )
        lines = [
            line.strip()
            for line in (*self.stdout.splitlines(), *self.stderr.splitlines())
            if line.strip() and not _PROGRESS.match(line)
        ]
        said = [line for line in lines if not _LOG_PREFIX.match(line)]
        if said:
            return said[-1]
        return _LOG_PREFIX.sub("", lines[-1]) if lines else "it printed nothing"

    def warnings(self) -> tuple[str, ...]:
        """
        The warnings about the sliced model, one line each.
        """
        found: list[list[str]] = []
        inside = False
        for line in self.stdout.splitlines():
            if line.startswith(_WARNING):
                found.append([line.removeprefix(_WARNING)])
                inside = True
            elif _PROGRESS.match(line) or line.startswith(_EXPORTED):
                inside = False
            elif inside:
                found[-1].append(line)
        return tuple(" ".join(" ".join(lines).split()) for lines in found)
