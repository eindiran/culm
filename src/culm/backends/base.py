"""
What a printer backend gives the commands: a `Printer` for each configured printer and a
`Link` for a live connection to it.

A backend subclasses both and reports in the terms of this module: `Status` for what the
printer is doing, `Job` for a sliced file. A method a backend does not offer raises
`NotImplementedError` with what is missing, which the CLI reports as that command's
failure.
"""

from __future__ import annotations

import enum
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar, Protocol, Self

from culm import filament
from culm.errors import PrinterError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path
    from types import TracebackType

    from culm.filament import Filament, FilamentCheck
    from culm.presets import Slicer, SlicerSettings

DEFAULT_TIMEOUT_S = 15.0
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png")


class JobState(enum.StrEnum):
    """
    What a printer is doing about a job. Each backend maps its own states to these.
    """

    IDLE = "idle"
    # Has taken a job and not begun to print it.
    PREPARING = "preparing"
    PRINTING = "printing"
    PAUSED = "paused"
    FINISHED = "finished"
    # A job that failed. A Bambu printer reports a stopped job this way too.
    FAILED = "failed"
    CANCELLED = "cancelled"
    # A job that ended without the printer saying how.
    ENDED = "ended"
    # A state of the printer's that has no member here. It counts as a job in progress.
    BUSY = "busy"


# States in which the printer is not working on a job.
IDLE_STATES = frozenset(
    {JobState.IDLE, JobState.FINISHED, JobState.FAILED, JobState.CANCELLED, JobState.ENDED}
)


def number(value: object) -> float | None:
    """
    `value` when it is a number, else None.
    """
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return value


def whole(value: object) -> int | None:
    """
    `value` when it is a whole number, else None.
    """
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def as_float(text: object) -> float | None:
    """
    The number that `text` states, else None.
    """
    try:
        return float(str(text))
    except ValueError:
        return None


def table_of(value: object) -> dict[str, object]:
    """
    `value` when it is a JSON object, else an empty one.
    """
    return value if isinstance(value, dict) else {}


def items_of(value: object) -> list[object]:
    """
    `value` when it is a JSON array, else an empty one.
    """
    return value if isinstance(value, list) else []


def text_of(value: object) -> str | None:
    """
    `value` when it is a string that is not empty, else None.
    """
    return value if isinstance(value, str) and value else None


@dataclass(frozen=True)
class Status:
    """
    What a printer reports about itself and its job. A value it did not report is None.
    """

    state: JobState | None
    printer_state: str | None = None
    """
    The printer's own word for `state`, such as `RUNNING` or `complete`.
    """
    job: str | None = None
    """
    The name `watch --job` follows. For a job that ended, the name of that job.
    """
    percent: float | None = None
    minutes_left: float | None = None
    layer: int | None = None
    layers: int | None = None
    stage: str | None = None
    """
    What the job is doing now, in the printer's terms.
    """
    nozzle_c: float | None = None
    nozzle_target_c: float | None = None
    bed_c: float | None = None
    bed_target_c: float | None = None
    print_error: str | None = None
    """
    The error of the job in the printer's terms; empty when it reports none.
    """
    health: frozenset[str] | None = None
    """
    The printer's standing complaints, one code or line each.
    """
    model: str | None = None
    firmware: str | None = None
    extras: Mapping[str, object] = field(default_factory=dict)
    """
    Entries that only this backend has, added to `summary`.
    """
    notes: tuple[str, ...] = ()
    """
    Lines that only this backend has, added to `lines`.
    """

    @property
    def idle(self) -> bool:
        """
        Whether the printer is not working on a job.
        """
        return self.state in IDLE_STATES

    @property
    def layer_text(self) -> str | None:
        """
        `layer N of M`, or None for a job that reports no layers or has not begun to print.

        A Bambu job that is preparing still reports the layer the job before it ended on.
        """
        if not self.layers or self.state is JobState.PREPARING:
            return None
        return f"layer {self.layer} of {self.layers}"

    def summary(self) -> dict[str, object]:
        """
        The status as a JSON object, for `--json` and the MCP server.
        """
        return {
            "model": self.model,
            "firmware": self.firmware,
            "state": self.state,
            "printer_state": self.printer_state,
            "idle": self.idle,
            "job": self.job,
            "percent": self.percent,
            "minutes_left": self.minutes_left,
            "layer": self.layer,
            "layers": self.layers,
            "stage": self.stage,
            "nozzle_c": self.nozzle_c,
            "nozzle_target_c": self.nozzle_target_c,
            "bed_c": self.bed_c,
            "bed_target_c": self.bed_target_c,
            "print_error": self.print_error or None,
            "health": sorted(self.health or ()),
            **self.extras,
        }

    def lines(self) -> list[str]:
        """
        The status as lines for a person. A value the printer did not report gets no line.
        """
        heaters = [
            line
            for line in (
                _heater("nozzle", self.nozzle_c, self.nozzle_target_c),
                _heater("bed", self.bed_c, self.bed_target_c),
            )
            if line
        ]
        lines = [
            f"{self.model or 'printer'}, firmware {self.firmware or 'not reported'}",
            f"state: {self.printer_state or 'not reported'}{' (idle)' if self.idle else ''}",
            self._job_line(),
            ", ".join(heaters) or None,
            f"print error: {self.print_error}" if self.print_error else None,
            f"health messages: {', '.join(sorted(self.health))}" if self.health else None,
            *self.notes,
        ]
        return [line for line in lines if line]

    def _job_line(self) -> str | None:
        if not self.job:
            return None
        parts = [self.job]
        if self.percent is not None:
            parts.append(f"{self.percent:g}%")
        if layer := self.layer_text:
            parts.append(layer)
        if not self.idle and self.minutes_left is not None:
            parts.append(f"{self.minutes_left:g} min left")
        return f"{'last job' if self.idle else 'job'}: {', '.join(parts)}"


def _heater(label: str, now: float | None, target: float | None) -> str | None:
    if now is None:
        return None
    return f"{label} {now:g}{f' of {target:g}' if target else ''} C"


@dataclass(frozen=True)
class StoredFile:
    """
    A file in the printer's storage.
    """

    name: str
    size: int
    """
    Size in bytes.
    """


@dataclass(frozen=True)
class Limits:
    """
    Per-job limits. None means no limit.
    """

    max_print_minutes: float | None = None
    max_filament_grams: float | None = None


class Job(Protocol):
    """
    A sliced file as a backend reads it. A value the file does not state is None.
    """

    @property
    def plate(self) -> int:
        """
        The plate of the file that the job prints.
        """
        ...

    @property
    def printer_model(self) -> str | None:
        """
        The printer the file was sliced for.
        """
        ...

    @property
    def nozzle_diameter(self) -> str | None:
        """
        The nozzle the file was sliced for, in mm.
        """
        ...

    @property
    def bed_type(self) -> str | None:
        """
        The build plate the file was sliced for.
        """
        ...

    @property
    def filament_types(self) -> tuple[str, ...]:
        """
        Material of each filament the job uses, such as PLA.
        """
        ...

    @property
    def nozzle_temperature(self) -> float | None:
        """
        The nozzle temperature of the first layer, in degrees Celsius.
        """
        ...

    @property
    def bed_temperature(self) -> float | None:
        """
        The bed temperature of the first layer, in degrees Celsius.
        """
        ...

    @property
    def print_seconds(self) -> int | None:
        """
        The slicer's estimate of the print time.
        """
        ...

    @property
    def filament_grams(self) -> float | None:
        """
        The slicer's estimate of the filament the job uses.
        """
        ...


def limit_problems(job: Job, limits: Limits) -> list[str]:
    """
    Reasons the job exceeds the limits, or does not state what a limit is set on.
    """
    problems = []
    if limits.max_print_minutes is not None:
        if job.print_seconds is None:
            problems.append("the file does not state its print time, and a time limit is set")
        elif job.print_seconds > limits.max_print_minutes * 60:
            minutes, seconds = divmod(job.print_seconds, 60)
            problems.append(
                f"the print takes {minutes} min {seconds} s, "
                f"the limit is {limits.max_print_minutes:g} min"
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


def check_name(name: str) -> str:
    """
    `name` when it can name a file in the root of a printer's storage.

    Raises `PrinterError` otherwise.
    """
    plain = name and name.isprintable() and not name.startswith(".")
    if not plain or any(mark in name for mark in '/\\"'):
        raise PrinterError(f"{name!r} is not a plain file name")
    return name


def check_path(name: str, barred: str = "") -> str:
    """
    `name` when it can be a path below the directory of a printer's jobs.

    Raises `PrinterError` otherwise, also for one with a character of `barred`.
    """
    parts = name.split("/")
    odd = not name.isprintable() or any(mark in name for mark in ("\\", *barred))
    if odd or any(part in ("", ".", "..") for part in parts):
        raise PrinterError(f"{name!r} is not the name of a file in the printer's storage")
    return name


def check_image(output: Path, suffixes: tuple[str, ...] = IMAGE_SUFFIXES) -> None:
    """
    Raises `PrinterError` unless a camera frame can be saved as `output`.
    """
    if output.suffix.lower() not in suffixes:
        named = " or ".join(suffix for suffix in suffixes if suffix != ".jpeg")
        raise PrinterError(f"{output.name}: the image name must end in {named}")
    if not output.absolute().parent.is_dir():
        raise PrinterError(f"no directory {output.absolute().parent} to save the frame in")


@dataclass(frozen=True)
class Reply:
    """
    A printer's answer to a command.
    """

    accepted: bool
    detail: str
    """
    The answer as one line for a person.
    """
    raw: Mapping[str, object] = field(default_factory=dict)
    """
    The answer as the printer gave it.
    """


@dataclass(frozen=True)
class Started(Reply):
    """
    A printer's answer to the request to start a job.
    """

    job: str = ""
    """
    The name the printer gives the job, which `Status.job` then reports.
    """


@dataclass(frozen=True)
class Option:
    """
    One key of a printer's table in the config that only its backend has.

    `culm add-printer` takes each as `--NAME`, with underscores as dashes.
    """

    name: str
    kind: type[str] | type[int] | type[bool] | type[Path]
    help: str
    choices: tuple[str, ...] = ()
    """
    The values it can have. Empty for any value of its kind.
    """


class Link(ABC):
    """
    A live connection to one printer. Use it as a context manager.
    """

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self.close()

    @abstractmethod
    def close(self) -> None:
        """
        End the connection.
        """

    @property
    @abstractmethod
    def status(self) -> Status:
        """
        The printer's status as last received. Reading it asks the printer nothing.
        """

    @abstractmethod
    def problems(self) -> list[str]:
        """
        Reasons the printer cannot take a job now, one line each.
        """

    def filaments(self) -> list[Filament]:
        """
        Every place the printer is known to hold filament in. This may ask the printer.
        """
        return []

    @abstractmethod
    def wait(self, done: Callable[[], bool], timeout_s: float | None = None) -> bool:
        """
        Take in what the printer reports until `done()` holds. False when time ran out.

        Without `timeout_s` the wait is as long as the printer's answers are given.
        """

    @abstractmethod
    def refresh(self, timeout_s: float | None = None) -> bool:
        """
        Ask the printer for its status now. False when it does not answer in time.
        """

    def report(self) -> dict[str, object]:
        """
        Everything the printer reported, in the backend's own layout, for `--json`.
        """
        return {}

    def start(self, name: str, job: Job) -> Started:
        """
        Start the job of the uploaded file `name`.
        """
        raise NotImplementedError(f"starting a job on a {type(self).__name__}")

    def pause(self) -> Reply:
        """
        Pause the current job.
        """
        raise NotImplementedError(f"pausing a job on a {type(self).__name__}")

    def layer_done(self, layer: int) -> bool:
        """
        Whether the current job is printing and past its first `layer` layers.

        Raises `PrinterError` for a job in which no layer follows that one.
        """
        raise NotImplementedError(f"pausing after a layer on a {type(self).__name__}")

    def resume(self) -> Reply:
        """
        Resume the paused job.
        """
        raise NotImplementedError(f"resuming a job on a {type(self).__name__}")

    def stop(self) -> Reply:
        """
        End the current job for good.
        """
        raise NotImplementedError(f"stopping a job on a {type(self).__name__}")

    def home(self) -> Reply:
        """
        Home every axis of a printer that has no job, and wait until it is done.
        """
        raise NotImplementedError(f"homing on a {type(self).__name__}")

    def level(self) -> Reply:
        """
        Level the bed or the gantry of a printer that has no job, and wait until it is done.
        """
        raise NotImplementedError(f"leveling on a {type(self).__name__}")

    def snapshot(self, output: Path) -> int:
        """
        Save the camera's next frame to `output` and return its size in bytes.

        An existing `output` is replaced only by a whole frame.
        """
        raise NotImplementedError(f"a camera frame from a {type(self).__name__}")


@dataclass(frozen=True)
class Printer(ABC):
    """
    One configured printer. A backend's subclass is a frozen dataclass that adds a field
    with a default for each of its `options`.
    """

    backend: ClassVar[str]
    """
    The name the config's `backend` key selects this class by.
    """
    sliced_suffix: ClassVar[str]
    """
    How the name of a file that the printer can print ends.
    """
    options: ClassVar[tuple[Option, ...]] = ()

    name: str
    """
    The config's name for the printer.
    """
    host: str
    timeout_s: float = DEFAULT_TIMEOUT_S
    """
    How long to wait for each answer of the printer, in seconds.
    """

    @abstractmethod
    def link(self) -> Link:
        """
        Connect to the printer and take in its status.

        Raises `PrinterError` when it cannot be reached or does not report.
        """

    def preflight(self) -> None:  # noqa: B027 - a backend without such a setting checks nothing
        """
        Raise `PrinterError` for a setting that no later attempt to connect can get past.
        """

    def make_slicer(
        self, settings: SlicerSettings, chosen: Mapping[str, str], app: str | None = None
    ) -> Slicer:
        """
        The slicer for this printer's models, with the presets of `chosen` (`machine`,
        `process`, `filament`, `bed_type`) in place of the configured ones.

        `app` is one of `culm.presets.SLICERS`, and None the configured one. Raises
        `PrinterError` for a slicer that does not slice for this printer.
        """
        raise NotImplementedError(
            f"slicing for a {self.backend} printer: slice the model in a slicer that has "
            f"a profile for the printer, and give check and print the sliced file"
        )

    def upload_name(self, name: str) -> str:
        """
        `name` when a sliced file may be stored under it. Raises `PrinterError` otherwise.
        """
        check_name(name)
        if not name.endswith(self.sliced_suffix):
            raise PrinterError(
                f"{name} is not a sliced file: its name must end in {self.sliced_suffix}"
            )
        return name

    def files(self) -> list[StoredFile]:
        """
        The files in the printer's storage, by name.
        """
        raise NotImplementedError(f"listing the files of a {self.backend} printer")

    def upload(self, local: Path, name: str) -> StoredFile:
        """
        Store `local` on the printer as `name`, replacing a file of that name.
        """
        raise NotImplementedError(f"uploading to a {self.backend} printer")

    def delete(self, name: str) -> None:
        """
        Delete the file `name` from the printer's storage.
        """
        raise NotImplementedError(f"deleting a file of a {self.backend} printer")

    def read_job(self, path: Path, plate: int = 1) -> Job:
        """
        Read plate `plate` of the sliced file at `path`.
        """
        raise NotImplementedError(f"reading a sliced file for a {self.backend} printer")

    def slice_problems(self, job: Job) -> list[str]:
        """
        Reasons a file that was just sliced is not a sound slice, whatever printer it is for.
        """
        return []

    def job_problems(self, job: Job, link: Link, limits: Limits) -> list[str]:
        """
        Reasons the job does not fit the printer behind `link` or the limits.
        """
        raise NotImplementedError(f"checking a sliced file against a {self.backend} printer")

    def job_warnings(self, job: Job, link: Link) -> list[str]:
        """
        What the user has to hear about the job before they approve it, one line each.
        """
        return []

    def check_filament(self, job: Job, link: Link, stated: str | None) -> FilamentCheck:
        """
        Compare the job's filament with the loaded one. `stated` is the material the user
        says is loaded, which is needed where the printer does not know.
        """
        return filament.check(job.filament_types, None, stated)
