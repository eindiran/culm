"""
The backend for a Prusa printer with the Buddy firmware, such as a CORE One, through its
PrusaLink. Jobs are `.gcode` files on the printer's USB drive.

`PrusaLinkSession` asks for the status once when it opens, and again each time a wait comes due.
PrusaLink names a job only while it runs, and then says at most how the last one ended. A link
that saw the job keeps its name.

A command is answered before the printer has carried it out. The link then waits for the state
the command leads to.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from culm.backends.base import (
    Job,
    JobState,
    Limits,
    Link,
    Option,
    Reply,
    Started,
    Status,
    StoredFile,
    as_float,
    check_path,
    items_of,
    limit_problems,
    number,
    table_of,
    text_of,
    whole,
)
from culm.backends.gcode import GcodeJob, words_of
from culm.backends.gcode_printer import (
    GcodePrinter,
    PollingLink,
    gcode_options,
    named_commands,
)
from culm.backends.prusalink.api import DEFAULT_PORT, PrusaLink, RefusedError, read_password
from culm.errors import PrinterError
from culm.filament import Filament, FilamentCheck, check, contradiction

if TYPE_CHECKING:
    from collections.abc import Callable

_ATTENTION = "ATTENTION"
_ERROR = "ERROR"
# `printer.state` of a printer that takes a job.
_FREE = frozenset({"IDLE", "READY", "FINISHED", "STOPPED"})
# `printer.state` as the state of a job. A printer that needs attention during a job waits for
# somebody, as a paused one does. Any other word is a busy printer.
_STATES = {
    "PRINTING": JobState.PRINTING,
    "PAUSED": JobState.PAUSED,
    _ATTENTION: JobState.PAUSED,
    "FINISHED": JobState.FINISHED,
    "STOPPED": JobState.CANCELLED,
    _ERROR: JobState.FAILED,
}
# The states of a job that has not ended.
_UNFINISHED = frozenset({JobState.PRINTING, JobState.PAUSED, JobState.BUSY})
# The models by the number that `/api/version` gives, named as PrusaSlicer names them:
# https://github.com/prusa3d/Prusa-Firmware-Buddy/blob/master/include/common/printer_model_data.hpp
_MODELS = {
    "1.3.5": "MK3.5",
    "1.3.6": "MK3.5S",
    "1.3.9": "MK3.9",
    "1.3.10": "MK3.9S",
    "1.4.0": "MK4",
    "1.4.1": "MK4S",
    "2.1.0": "MINI",
    "3.1.0": "XL",
    "7.1.0": "COREONE",
    "7.2.0": "COREONEOAK",
    "7.10.0": "COREONEINDX",
    "8.1.0": "COREONEL",
    "8.10.0": "COREONELINDX",
}
# What a slicer adds to a model's name for its nozzle, its firmware or its MMU.
_VARIANT = re.compile(r"(HF|IS|MMU\d\w*|(?<=XL)\d)$")
# What `/api/printer` names when the printer knows of no filament.
_NO_FILAMENT = "---"
# Seconds between two requests for the status during a job and beside one.
POLL_BUSY_S = 2.0
POLL_IDLE_S = 5.0
# Seconds between two looks at what a command did.
POLL_COMMAND_S = 0.5
# Time allowed for a command to take effect. The printer parks its head first.
_COMMAND_TIMEOUT_S = 60.0
# The directories below the root of the drive that are listed, in levels.
_MOST_LEVELS = 8


def model_of(name: str) -> str:
    """
    A printer model as a slicer names it, without its variant: COREONE for `COREONEMMU3` and
    for `Prusa CORE One HF`.
    """
    model = re.sub(r"[\s-]", "", name.upper().removeprefix("PRUSA"))
    while (shorter := _VARIANT.sub("", model)) != model:
        model = shorter
    return model


class PrusaLinkSession(PollingLink):
    """
    A printer's status as PrusaLink last gave it, and the commands that act on its job.
    """

    def __init__(self, printer: PrusaLinkPrinter) -> None:
        """
        Raises `PrinterError` when PrusaLink cannot be reached or refuses the password.
        """
        super().__init__(printer.timeout_s)
        self._printer = printer
        self._api = printer.api()
        self._answer: dict[str, object] = {}
        # The id and the name of the job that runs, or of the last one this link saw.
        self._job: tuple[int, str] | None = None
        # Whether that job is over although the printer did not say how it ended.
        self._ended_unseen = False
        # The state at the last poll.
        self._last_state = JobState.IDLE
        self._info = self._api.get("/api/v1/info")
        self._version = self._api.get("/api/version")
        self._storage = self._api.get("/api/v1/storage")
        self._poll()

    def close(self) -> None:
        """
        Nothing is held open between two requests.
        """

    def _poll(self) -> None:
        """
        Ask for the status, and for the name of a job that this link has not seen yet.
        """
        self._answer = self._api.get("/api/v1/status")
        word = self._word()
        if word is None:
            raise PrinterError(f"{self._api.where} does not report its state")
        running = self._running()
        if running is not None:
            if self._job is None or self._job[0] != running:
                # Empty when the job ended between the two requests.
                job = self._api.get("/api/v1/job")
                if name := text_of(table_of(job.get("file")).get("display_name")):
                    self._job = (running, name)
            self._ended_unseen = False
        elif self._job and word in ("IDLE", "READY") and self._last_state in _UNFINISHED:
            self._ended_unseen = True
        self._last_state = self._state()
        self._poll_at = time.monotonic() + (POLL_IDLE_S if self.status.idle else POLL_BUSY_S)

    def _part(self, name: str) -> dict[str, object]:
        return table_of(self._answer.get(name))

    def _word(self) -> str | None:
        return text_of(self._part("printer").get("state"))

    def _running(self) -> int | None:
        """
        The id of the job the printer is working on. None beside a job.
        """
        return whole(self._part("job").get("id"))

    def _state(self) -> JobState:
        word = self._word() or ""
        if word in ("FINISHED", "STOPPED", _ERROR):
            return _STATES[word]
        if self._running() is not None:
            return _STATES.get(word, JobState.BUSY)
        if word == "BUSY" and self._last_state in _UNFINISHED:
            # The printer names no job while it recovers from a crash or a power loss.
            return JobState.BUSY
        return JobState.ENDED if self._ended_unseen else JobState.IDLE

    def _complaint(self) -> str | None:
        """
        What keeps the printer from working until somebody sees to it.
        """
        if self._word() == _ATTENTION:
            return "the printer asks for attention: its screen says what for"
        if self._word() == _ERROR:
            return "the printer reports an error: its screen says which"
        return None

    @property
    def model(self) -> str | None:
        """
        The model the printer says it is. None for one that is not in `_MODELS`.
        """
        return _MODELS.get(str(self._version.get("printer")))

    @property
    def nozzle_diameter(self) -> float | None:
        """
        The nozzle set at the printer, in mm. With several tools it is the first one's.
        """
        return number(self._info.get("nozzle_diameter"))

    @property
    def has_mmu(self) -> bool:
        """
        Whether a multi-material unit feeds the printer.
        """
        return self._info.get("mmu") is True

    @property
    def status(self) -> Status:
        """
        The answer as a `Status`. PrusaLink reports no layers.
        """
        job, printer = self._part("job"), self._part("printer")
        state, complaint = self._state(), self._complaint()
        left = number(job.get("time_remaining"))
        running, name = self._running(), None
        if self._job and state is not JobState.IDLE and running in (None, self._job[0]):
            name = self._job[1]
        percent = number(job.get("progress"))
        if percent is None and state is JobState.FINISHED:
            percent = 100
        return Status(
            state=state,
            printer_state=self._word(),
            job=name,
            percent=percent,
            minutes_left=None if left is None else round(left / 60),
            nozzle_c=number(printer.get("temp_nozzle")),
            nozzle_target_c=number(printer.get("target_nozzle")),
            bed_c=number(printer.get("temp_bed")),
            bed_target_c=number(printer.get("target_bed")),
            print_error="",
            health=frozenset({complaint} if complaint else ()),
            model=self._printer.model or self.model,
            firmware=text_of(self._version.get("firmware")),
            extras={"mmu": self.has_mmu, "nozzle_diameter": self.nozzle_diameter},
        )

    def report(self) -> dict[str, object]:
        """
        PrusaLink's answers for the status, the printer, its versions and its storage.
        """
        return {
            "status": self._answer,
            "info": self._info,
            "version": self._version,
            "storage": self._storage,
        }

    def problems(self) -> list[str]:
        """
        Reasons the printer cannot take a job now.
        """
        complaint, word = self._complaint(), self._word()
        problems = [complaint] if complaint else []
        if not complaint and word not in _FREE:
            problems.append(f"the printer is not idle: its state is {word}")
        drives = [table_of(drive) for drive in items_of(self._storage.get("storage_list"))]
        if not any(drive.get("name") == "usb" and drive.get("available") for drive in drives):
            problems.append("the printer reports no USB drive: insert one")
        return problems

    def filaments(self) -> list[Filament]:
        """
        The filament that was chosen at the printer when it was loaded. It has no material when
        the printer knows none, and with an MMU, of whose slots PrusaLink reports only one.
        """
        telemetry = table_of(self._api.get("/api/printer").get("telemetry"))
        material = text_of(telemetry.get("material"))
        if self.has_mmu or material == _NO_FILAMENT:
            material = None
        return [Filament("printer", "spool", material, loaded=material is not None)]

    def _command(self, send: Callable[[], None], sent: str, reached: Callable[[], bool]) -> Reply:
        """
        Send a request and wait until `reached()` holds. The reply is not accepted when the
        printer refuses, or `reached()` does not hold in time.
        """
        try:
            send()
        except RefusedError as e:
            if e.status not in (HTTPStatus.CONFLICT, HTTPStatus.NOT_FOUND):
                raise
            return Reply(False, f"the printer refused to {sent}: {e}", {"error": str(e)})
        deadline = time.monotonic() + max(self._printer.timeout_s, _COMMAND_TIMEOUT_S)
        while True:
            self._poll()
            word = self._word()
            if reached():
                return Reply(True, f"sent {sent}, and the printer is {word}", {"state": word})
            if time.monotonic() >= deadline:
                detail = f"sent {sent}, and the printer has not left the state {word} yet"
                return Reply(False, detail, {"state": word})
            time.sleep(POLL_COMMAND_S)

    def start(self, name: str, job: Job) -> Started:
        """
        Start the uploaded file `name` unless the printer changed while the file went up.

        A question that the printer asks before it prints, such as one about the filament,
        counts as a start: the job waits for the answer.
        """
        self._storage = self._api.get("/api/v1/storage")
        self._poll()
        if problems := self.problems():
            return Started(False, f"not sent: {problems[0]}", {}, name)
        reply = self._command(
            lambda: self._api.print(name), "start", lambda: self._running() is not None
        )
        detail = reply.detail
        if reply.accepted and (complaint := self._complaint()):
            detail += f". {complaint[0].upper()}{complaint[1:]}"
        return Started(reply.accepted, detail, reply.raw, name)

    def _control(self, command: str, reached: Callable[[], bool]) -> Reply:
        running = self._running()
        if running is None:
            return Reply(False, f"not sent: the printer is {self._word()} and has no job")
        return self._command(lambda: self._api.control(running, command), command, reached)

    def pause(self) -> Reply:
        """
        Pause the job.
        """
        return self._control("pause", lambda: self._word() == "PAUSED")

    def layer_done(self, layer: int) -> bool:
        """
        Raises `NotImplementedError`: PrusaLink reports no layers.
        """
        raise NotImplementedError("pausing after a layer: PrusaLink does not report the layer")

    def resume(self) -> Reply:
        """
        Resume the paused job. One that waits for an answer goes on only at the printer.
        """
        if self._word() == _ATTENTION:
            return Reply(False, f"not sent: {self._complaint()}")
        return self._control("resume", lambda: self._word() == "PRINTING")

    def stop(self) -> Reply:
        """
        Cancel the job.
        """
        return self._control("stop", lambda: self.status.idle)


@dataclass(frozen=True)
class PrusaLinkPrinter(GcodePrinter):
    """
    A Prusa printer whose PrusaLink listens at `host`.
    """

    backend: ClassVar[str] = "prusalink"
    options: ClassVar[tuple[Option, ...]] = (
        Option("port", int, f"PrusaLink's port (default: {DEFAULT_PORT})"),
        Option("password_file", Path, "file that holds the PrusaLink password"),
        *gcode_options(),
    )

    port: int = DEFAULT_PORT
    password_file: Path | None = None

    def api(self) -> PrusaLink:
        """
        The printer's PrusaLink.
        """
        if self.password_file is None:
            raise PrinterError(
                "the printer needs a password_file with the password that it shows under "
                "Settings > Network > PrusaLink"
            )
        password = read_password(self.password_file.expanduser())
        return PrusaLink(self.host, self.port, password=password, timeout_s=self.timeout_s)

    def link(self) -> PrusaLinkSession:
        """
        Ask PrusaLink for the printer's status.
        """
        return PrusaLinkSession(self)

    def preflight(self) -> None:
        """
        Raise `PrinterError` for a password file that is missing or cannot be used.
        """
        self.api()

    def files(self) -> list[StoredFile]:
        """
        The G-code files on the USB drive, by path. PrusaLink lists no others.
        """
        api = self.api()
        found = []
        waiting = [("", "", 1)]
        while waiting:
            # The printer finds a path by the short names, and a person knows the long ones.
            short, shown, level = waiting.pop()
            for entry in items_of(api.file(short).get("children")):
                match entry:
                    case {"name": str(name), "type": str(kind), **rest}:
                        path = f"{short}{name}"
                        label = f"{shown}{text_of(rest.get('display_name')) or name}"
                        if kind != "FOLDER":
                            size = whole(api.file(path).get("size")) or 0
                            found.append(StoredFile(label, size))
                        elif level < _MOST_LEVELS:
                            waiting.append((f"{path}/", f"{label}/", level + 1))
        return sorted(found, key=lambda file: file.name)

    def upload(self, local: Path, name: str) -> StoredFile:
        """
        Store `local` on the USB drive, and see that it has its size there.
        """
        stored = self.api().upload(local, self.upload_name(name))
        size = local.stat().st_size
        if stored != size:
            raise PrinterError(f"{name} is {stored} bytes on the printer, {size} bytes locally")
        return StoredFile(name, size)

    def delete(self, name: str) -> None:
        """
        Delete the file at the path `name` on the USB drive.
        """
        self.api().delete(check_path(name))

    def job_problems(self, job: Job, link: Link, limits: Limits) -> list[str]:
        """
        Compare the file with the printer's `model` and its nozzle, and with the limits.
        """
        if not isinstance(link, PrusaLinkSession):
            raise PrinterError("a PrusaLink printer checks a file over its own connection")
        problems = self.model_problems(job)
        sliced, own = as_float(job.nozzle_diameter), link.nozzle_diameter
        if None not in (sliced, own) and sliced != own:
            problems.append(
                f"the file is sliced for a {job.nozzle_diameter} mm nozzle, the printer is set "
                f"to {own:g} mm"
            )
        return [*problems, *limit_problems(job, limits)]

    def job_warnings(self, job: Job, link: Link) -> list[str]:
        """
        What the printer may stop at: a file for another model, tools of an MMU, and commands
        that are words, which a file sliced for Klipper has.
        """
        if not isinstance(job, GcodeJob) or not isinstance(link, PrusaLinkSession):
            raise PrinterError("a PrusaLink printer checks a .gcode over its own connection")
        warnings = []
        if not self.model and link.model and model_of(job.printer_model or "") != link.model:
            sliced_for = job.printer_model or "a printer it does not name"
            warnings.append(f"the file is sliced for {sliced_for}, the printer is a {link.model}")
        if link.has_mmu:
            warnings.append(
                "the printer has an MMU, and PrusaLink does not say what is in its slots: check "
                "them at the printer"
            )
        if job.path and (foreign := words_of(job.path)):
            warnings.append(
                f"commands the printer does not have: {named_commands(foreign)}. Is the file "
                "sliced for Klipper?"
            )
        return warnings

    def check_filament(self, job: Job, link: Link, stated: str | None) -> FilamentCheck:
        """
        Compare the job's filament with the one set at the printer, or else with what the user
        says.
        """
        [found] = link.filaments()
        result = check(job.filament_types, found, stated)
        return result + contradiction(result.used, stated)
