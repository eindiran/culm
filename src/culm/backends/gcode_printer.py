"""
What the backends share whose printers take plain G-code and are asked for their status
over HTTP.

`PollingLink` asks for the status when a wait comes due. `GcodePrinter` slices for such a
printer and reads its files.
"""

from __future__ import annotations

import time
from abc import abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from culm.backends.base import Link, Option, Printer
from culm.backends.gcode import SUFFIX, GcodeJob, gcode_problems, read_gcode
from culm.errors import PrinterError
from culm.presets import ORCA, PresetChoice
from culm.slicers import GCODE_SLICERS, gcode_slicer

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from culm.backends.base import Job
    from culm.orca import OrcaSlicer
    from culm.presets import SlicerSettings
    from culm.prusa import PrusaSlicer

# The options of each backend's printers that `GcodePrinter` has a field for.
GCODE_OPTIONS = (
    Option("model", str, "the printer model a sliced file has to name"),
    Option("slicer", str, "what culm slice slices with (default: orca)", GCODE_SLICERS),
    Option("machine", str, "the slicer's printer preset that culm slice uses"),
    Option(
        "process",
        str,
        "the slicer's process preset (default: the printer preset's; prusa has none)",
    ),
    Option("filament", str, "the slicer's filament preset for a slice that names none"),
    Option("bed_type", str, "build plate for a slice with orca, such as Textured PEI Plate"),
)
# The most commands that a warning names.
_MOST_NAMED = 5


def named_commands(commands: Sequence[str]) -> str:
    """
    The first few commands, and how many more there are, for a warning.
    """
    more = len(commands) - _MOST_NAMED
    return ", ".join(commands[:_MOST_NAMED]) + (f" and {more} more" if more > 0 else "")


class PollingLink(Link):
    """
    A link to a printer that sends no status unless it is asked.
    """

    def __init__(self, timeout_s: float) -> None:
        """
        `timeout_s`: how long a wait lasts that names no time of its own.
        """
        self._timeout_s = timeout_s
        # When to ask for the status next, on the clock of time.monotonic().
        self._poll_at = 0.0

    @abstractmethod
    def _poll(self) -> None:
        """
        Ask for the status and set `_poll_at`. Raises `PrinterError` when there is none.
        """

    def wait(self, done: Callable[[], bool], timeout_s: float | None = None) -> bool:
        """
        Ask for the status each time it is due, until `done()` holds.

        Raises `PrinterError` when a request fails.
        """
        deadline = time.monotonic() + (self._timeout_s if timeout_s is None else timeout_s)
        while not done():
            now = time.monotonic()
            if now >= deadline:
                return False
            if self._poll_at > now:
                time.sleep(min(self._poll_at, deadline) - now)
            if time.monotonic() >= self._poll_at:
                self._poll()
        return True

    def refresh(self, timeout_s: float | None = None) -> bool:
        """
        Ask for the status now. Raises `PrinterError` where another backend returns False.
        """
        self._poll()
        return True


@dataclass(frozen=True)
class GcodePrinter(Printer):
    """
    A printer whose jobs are `.gcode` files.
    """

    sliced_suffix: ClassVar[str] = SUFFIX

    model: str | None = None
    slicer: str = ORCA
    machine: str | None = None
    process: str | None = None
    filament: str | None = None
    bed_type: str | None = None

    def make_slicer(
        self, settings: SlicerSettings, chosen: Mapping[str, str], app: str | None = None
    ) -> OrcaSlicer | PrusaSlicer:
        """
        OrcaSlicer or PrusaSlicer with this printer's presets, or those of `chosen`.
        """
        own = PresetChoice(self.machine, self.process, self.filament, self.bed_type)
        return gcode_slicer(settings, own, chosen, own=self.slicer, app=app)

    def read_job(self, path: Path, plate: int = 1) -> GcodeJob:
        """
        Read what the slicer's comments in a `.gcode` file say about the job.
        """
        if plate != 1:
            raise PrinterError(f"a G-code file holds one plate, and plate {plate} was asked for")
        return read_gcode(path)

    def slice_problems(self, job: Job) -> list[str]:
        """
        Reasons the G-code is not a sound slice: no print time, or a cold bed.
        """
        return gcode_problems(job)

    def model_problems(self, job: Job) -> list[str]:
        """
        Whether the file is sliced for another printer than the configured `model`.
        """
        if not self.model or job.printer_model == self.model:
            return []
        sliced_for = job.printer_model or "a printer it does not name"
        return [f"the file is sliced for {sliced_for}, the printer is a {self.model}"]
