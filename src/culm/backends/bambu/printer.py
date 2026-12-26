"""
The backend for a Bambu Lab printer in LAN Only mode with Developer Mode.

`BambuPrinter` opens the printer's three connections: MQTT for status and commands, FTPS
for its storage and RTSP for its camera. `BambuLink` is one MQTT session.
"""

from __future__ import annotations

import contextlib
import dataclasses
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from culm import apps
from culm.backends.bambu.camera import Camera, stream_of
from culm.backends.bambu.connection import (
    DEFAULT_ACCESS_CODE_FILE,
    DEFAULT_CA_FILE,
    build_tls_context,
    read_access_code,
)
from culm.backends.bambu.job import (
    PrintJob,
    fitting_filaments,
    job_problems,
    printer_problems,
    printer_warnings,
    project_file_request,
    read_job,
    slice_problems,
)
from culm.backends.bambu.session import PrinterSession
from culm.backends.bambu.slicer import SLICED_SUFFIX, VENDOR, StudioSlicer
from culm.backends.bambu.status import IDLE_STATES, as_document, filaments_of, status_of
from culm.backends.bambu.storage import Storage
from culm.backends.base import (
    Job,
    Limits,
    Link,
    Option,
    Printer,
    Reply,
    Started,
    Status,
    StoredFile,
)
from culm.errors import PrinterError
from culm.filament import Filament, FilamentCheck, contradiction
from culm.orca import OrcaSlicer
from culm.presets import BAMBU_SLICERS, ORCA

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from culm.backends.bambu.session import PrinterState
    from culm.presets import SlicerSettings


def _accepted(reply: Mapping[str, object] | None) -> bool:
    return reply is not None and str(reply.get("result", "")).upper() == "SUCCESS"


def _describe(reply: Mapping[str, object] | None) -> str:
    if reply is None:
        return "the printer did not reply"
    shown = [f"{key}={reply[key]}" for key in ("result", "reason", "err_code") if key in reply]
    return ", ".join(shown) or "the printer's reply has no result"


class BambuLink(Link):
    """
    An MQTT session with a Bambu printer, open from the first full status on.
    """

    def __init__(self, printer: BambuPrinter) -> None:
        """
        Raises `PrinterError` when the printer cannot be reached or sends no report.
        """
        self._printer = printer
        self._stack = contextlib.ExitStack()
        self._session = self._stack.enter_context(printer.session())
        try:
            self._session.wait_for_state()
        except BaseException:
            self._stack.close()
            raise

    def close(self) -> None:
        """
        Disconnect from the printer.
        """
        self._stack.close()

    @property
    def state(self) -> PrinterState:
        """
        What the printer sent, merged across its reports.
        """
        return self._session.state

    @property
    def status(self) -> Status:
        """
        The merged reports as a `Status`.
        """
        return status_of(self._session.state)

    def report(self) -> dict[str, object]:
        """
        The serial number, the firmware modules and the whole status report.
        """
        return as_document(self._session.serial, self._session.state)

    def problems(self) -> list[str]:
        """
        Reasons the printer cannot take a job now.
        """
        return printer_problems(self._session.state)

    def filaments(self) -> list[Filament]:
        """
        The external spool and the slots of each AMS.
        """
        return filaments_of(self._session.state)

    def wait(self, done: Callable[[], bool], timeout_s: float | None = None) -> bool:
        """
        Handle the reports the printer pushes until `done()` holds.
        """
        return self._session.wait(done, timeout_s)

    def refresh(self, timeout_s: float | None = None) -> bool:
        """
        Ask for a full status report and wait for a report.
        """
        return self._session.refresh(timeout_s)

    def start(self, name: str, job: Job) -> Started:
        """
        Send the request that starts the uploaded file `name`, and say whether it began.
        Sends nothing when the printer changed while the file went up.
        """
        session = self._session
        request = project_file_request(name, job.plate)
        subtask = str(request["subtask_name"])
        # Takes in the reports that came during the upload.
        session.wait(lambda: False, 0)
        if problems := self.problems():
            return Started(False, f"not sent: {problems[0]}", {}, subtask)
        reply = session.command("print", "project_file", **request)
        accepted = _accepted(reply)
        if accepted or reply is None:
            # A job that begins leaves the idle states within seconds. For one whose reply
            # was lost on the way, that is the only sign that it began.
            session.wait(lambda: session.state.status.get("gcode_state") not in IDLE_STATES)
        gcode_state = session.state.status.get("gcode_state")
        running = session.state.status.get("subtask_name")
        began = isinstance(gcode_state, str) and gcode_state not in IDLE_STATES
        # Without a reply, a printer that left idle began this job only if the job it
        # names is this one: another client may have started its own meanwhile.
        ours = began and running == subtask
        outcome = _describe(reply)
        if reply is None and ours:
            outcome += f", and its state is now {gcode_state}"
        elif reply is None and began:
            outcome += f", and it is working on another job, {running}"
        elif accepted and not began:
            outcome += f", and it has not left the state {gcode_state} yet"
        return Started(accepted or (reply is None and ours), outcome, dict(reply or {}), subtask)

    def _job_control(self, name: str) -> Reply:
        reply = self._session.command("print", name, param="")
        return Reply(_accepted(reply), _describe(reply), dict(reply or {}))

    def pause(self) -> Reply:
        """
        Send `pause`.
        """
        return self._job_control("pause")

    def resume(self) -> Reply:
        """
        Send `resume`.
        """
        return self._job_control("resume")

    def stop(self) -> Reply:
        """
        Send `stop`. The printer then reports the job as FAILED.
        """
        return self._job_control("stop")

    def snapshot(self, output: Path) -> int:
        """
        Save one frame of the stream that the status report names.
        """
        stream = stream_of(self._session.state.status)
        return self._printer.camera().snapshot(stream, output)


@dataclass(frozen=True)
class BambuPrinter(Printer):
    """
    A Bambu Lab printer on the LAN. Jobs are `.gcode.3mf` files, as Bambu Studio and
    OrcaSlicer write them.
    """

    backend: ClassVar[str] = "bambu"
    sliced_suffix: ClassVar[str] = SLICED_SUFFIX
    options: ClassVar[tuple[Option, ...]] = (
        Option("access_code_file", Path, "file that holds the printer's LAN access code"),
        Option("ca_file", Path, "CA certificates that sign the printer's certificate"),
    )
    access_code_file: Path = DEFAULT_ACCESS_CODE_FILE
    ca_file: Path = DEFAULT_CA_FILE

    def make_slicer(
        self, settings: SlicerSettings, chosen: Mapping[str, str], app: str | None = None
    ) -> StudioSlicer | OrcaSlicer:
        """
        Bambu Studio or OrcaSlicer, with the presets of the config's `[slicer]` table or of
        `chosen`. Both have the presets for Bambu printers under the same names.
        """
        choice = dataclasses.replace(settings.choice, **chosen)
        if app not in (None, *BAMBU_SLICERS):
            raise PrinterError("culm slices for a Bambu printer with Bambu Studio or OrcaSlicer")
        if (app or settings.bambu_slicer) == ORCA:
            return OrcaSlicer.installed(settings, choice, vendor=VENDOR, into_3mf=True)
        layout, directory = apps.studio(), settings.studio_app.expanduser()
        return StudioSlicer(
            directory / layout.executable,
            directory / layout.resources / "profiles",
            settings.saved_presets,
            choice,
        )

    def _access_code(self) -> str:
        return read_access_code(self.access_code_file.expanduser())

    def session(self) -> PrinterSession:
        """
        Open an MQTT session with the printer.
        """
        return PrinterSession(
            self.host, self._access_code(), self.ca_file.expanduser(), timeout_s=self.timeout_s
        )

    def storage(self) -> Storage:
        """
        Open an FTPS session with the printer's storage.
        """
        return Storage(
            self.host, self._access_code(), self.ca_file.expanduser(), timeout_s=self.timeout_s
        )

    def camera(self) -> Camera:
        """
        The printer's camera, with the timeout bounding one snapshot.
        """
        return Camera(self.host, self._access_code(), timeout_s=self.timeout_s)

    def link(self) -> BambuLink:
        """
        Open an MQTT session and wait for the printer's status.
        """
        return BambuLink(self)

    def preflight(self) -> None:
        """
        Raise `PrinterError` for an access code or a certificate file that cannot be used.
        """
        self._access_code()
        build_tls_context(self.ca_file.expanduser())

    def files(self) -> list[StoredFile]:
        """
        The files in the root of the USB drive.
        """
        with self.storage() as storage:
            return storage.files()

    def upload(self, local: Path, name: str) -> StoredFile:
        """
        Store `local` in the root of the USB drive.
        """
        with self.storage() as storage:
            return storage.upload(local, name)

    def delete(self, name: str) -> None:
        """
        Delete a file from the root of the USB drive.
        """
        with self.storage() as storage:
            storage.delete(name)

    def read_job(self, path: Path, plate: int = 1) -> PrintJob:
        """
        Read one plate of a `.gcode.3mf`.
        """
        return read_job(path, plate)

    def slice_problems(self, job: Job) -> list[str]:
        """
        Reasons the file is not a sound slice: a checksum mismatch or incomplete presets.
        """
        if not isinstance(job, PrintJob):
            raise PrinterError("a Bambu printer prints a .gcode.3mf")
        return slice_problems(job)

    def job_problems(self, job: Job, link: Link, limits: Limits) -> list[str]:
        """
        Compare the file with the printer's model, nozzle and filament, and with the limits.
        """
        if not isinstance(job, PrintJob) or not isinstance(link, BambuLink):
            raise PrinterError("a Bambu printer checks a .gcode.3mf over its own connection")
        return job_problems(job, link.state, limits)

    def job_warnings(self, job: Job, link: Link) -> list[str]:
        """
        The printer's health notices, which are the same for every job.
        """
        if not isinstance(link, BambuLink):
            raise PrinterError("a Bambu printer checks a .gcode.3mf over its own connection")
        return printer_warnings(link.state)

    def check_filament(self, job: Job, link: Link, stated: str | None) -> FilamentCheck:
        """
        The filaments the printer holds that fit the job, which `job_problems` asks for.
        `stated` only has to agree with what the printer reports.
        """
        if not isinstance(job, PrintJob) or not isinstance(link, BambuLink):
            raise PrinterError("a Bambu printer checks a .gcode.3mf over its own connection")
        fitting = tuple(fitting_filaments(job, link.state))
        return FilamentCheck(fitting) + contradiction(fitting or link.filaments(), stated)
