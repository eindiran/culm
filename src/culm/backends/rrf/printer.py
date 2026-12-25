"""
The backend for a printer that runs RepRapFirmware on a board in standalone mode, such as
a Duet. Jobs are `.gcode` files.

`RrfLink` asks for the parts of the object model that it reads: once when it opens, and
again each time a wait comes due. The firmware does not say how its last job ended. It gives
the job's duration, which is 0 for one that was cancelled. RepRapFirmware 2 has no object
model: `culm.backends.rrf.legacy` lays its status out as one.

A command goes in with `rr_gcode`, which answers before the firmware has carried it out. The
link then waits for the state the command leads to, or for an error among the replies.
"""

from __future__ import annotations

import dataclasses
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from culm.backends.base import (
    Job,
    JobState,
    Limits,
    Link,
    Option,
    Printer,
    Reply,
    Started,
    Status,
    StoredFile,
    limit_problems,
    number,
    whole,
)
from culm.backends.klipper.gcode import SUFFIX, GcodeJob, read_gcode, words_of
from culm.backends.rrf.duet import DEFAULT_PORT, Duet, read_password
from culm.backends.rrf.legacy import LegacyModel
from culm.errors import PrinterError
from culm.orca import OrcaSlicer
from culm.presets import ORCA, PresetChoice

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    from culm.presets import SlicerSettings

# Where RepRapFirmware keeps the files of jobs.
_ROOT = "0:/gcodes"
# The parts of the object model that make up the status.
_PARTS = ("state", "job", "heat")
# `state.status` during a job:
# https://github.com/Duet3D/RepRapFirmware/wiki/Object-Model-Documentation#statestatus
# `idle` and `halted` are told apart below, and any other word is a busy printer.
_STATES = {
    "processing": JobState.PRINTING,
    "pausing": JobState.PRINTING,
    "resuming": JobState.PRINTING,
    "paused": JobState.PAUSED,
    "held": JobState.PAUSED,
}
_IDLE = "idle"
_HALTED = "halted"
_OFF = "off"
# Seconds between two requests for the status during a job and beside one. The second is
# less than the 8 s after which the board ends a session.
POLL_BUSY_S = 2.0
POLL_IDLE_S = 5.0
# Seconds between two looks at what a command did.
POLL_COMMAND_S = 0.3
# Time allowed for a command to take effect, which runs the printer's macros.
_MACRO_TIMEOUT_S = 60.0
# The directories below `_ROOT` that are listed, in levels.
_MOST_LEVELS = 8
# The words that RepRapFirmware's G-code has:
# https://docs.duet3d.com/User_manual/Reference/Gcode_meta_commands
_META_COMMANDS = frozenset(
    {"ABORT", "BREAK", "CONTINUE", "ECHO", "ELIF", "ELSE", "GLOBAL", "IF", "SET", "SKIP"}
) | {"VAR", "WHILE"}
# The most missing commands that a warning names.
_MOST_NAMED = 5
_VOLUME = re.compile(r"^\d+:")


def _table(value: object) -> Mapping[str, object]:
    return value if isinstance(value, dict) else {}


def _items(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def job_name(path: object) -> str | None:
    """
    A job's path as the firmware gives it, as the path below the directory of the jobs.

    That is `cube.gcode` for `0:/gcodes/cube.gcode`, whichever program started the job.
    """
    if not isinstance(path, str) or not path:
        return None
    return _VOLUME.sub("", path).removeprefix("/").removeprefix("gcodes/")


def quoted(text: str) -> str:
    """
    `text` as a string in G-code, where a quote and an apostrophe are written twice.
    """
    return '"' + text.replace('"', '""').replace("'", "''") + '"'


class RrfLink(Link):
    """
    A printer's status as the board last gave it, and the commands that act on its job.
    """

    def __init__(self, printer: RrfPrinter) -> None:
        """
        Raises `PrinterError` when the board cannot be reached or refuses the login.
        """
        self._printer = printer
        self._api = printer.api()
        self._model: dict[str, object] = {}
        self._poll_at = 0.0
        self._source: Duet | LegacyModel = self._api
        self._api.connect()
        try:
            if not self._api.has_model():
                self._source = LegacyModel(self._api)
            self._poll()
            self._model["boards"] = self._source.model("boards")
            self._model["tools"] = self._source.model("tools")
        except PrinterError:
            self._api.close()
            raise

    def close(self) -> None:
        """
        End the session.
        """
        self._api.close()

    def _poll(self) -> None:
        """
        Ask for the parts of the object model that change.
        """
        for part in _PARTS:
            self._model[part] = self._source.model(part)
        if not self._part("state"):
            raise PrinterError(f"{self._api.where} does not report its state")
        self._poll_at = time.monotonic() + (POLL_IDLE_S if self.status.idle else POLL_BUSY_S)

    def _part(self, name: str) -> Mapping[str, object]:
        return _table(self._model.get(name))

    def _word(self) -> str | None:
        return _text(self._part("state").get("status"))

    def _running(self) -> str | None:
        """
        The job the printer is working on. None beside a job.
        """
        return job_name(_table(self._part("job").get("file")).get("fileName"))

    def _state(self) -> JobState | None:
        word = self._word()
        if word is None:
            return None
        if word == _HALTED:
            return JobState.FAILED
        if word in _STATES:
            return _STATES[word]
        if word not in (_IDLE, _OFF) and self._running():
            return JobState.BUSY
        # The firmware is also busy when it moves or runs a macro beside a job.
        return self._last_state()

    def _last_state(self) -> JobState:
        """
        How the last job ended. Idle when there was none, or the power went off during it.
        """
        job = self._part("job")
        if not job.get("lastFileName"):
            return JobState.IDLE
        duration = number(job.get("lastDuration"))
        if duration is None:
            return JobState.IDLE if self._word() == _OFF else JobState.ENDED
        return JobState.FINISHED if duration else JobState.CANCELLED

    def _heater(self, index: object) -> tuple[float | None, float | None]:
        """
        The temperature of heater `index` and the one it is set to, 0 for one that is off.
        """
        heaters = _items(self._part("heat").get("heaters"))
        at = whole(index)
        if at is None or not 0 <= at < len(heaters):
            return None, None
        heater = _table(heaters[at])
        state = heater.get("state")
        target = heater.get(str(state)) if state in ("active", "standby") else 0
        return number(heater.get("current")), number(target)

    def _nozzle(self) -> tuple[float | None, float | None]:
        """
        The first heater of the selected tool, or of the first tool when none is selected.
        """
        tools = [_table(tool) for tool in _items(self._model.get("tools")) if tool]
        selected = self._part("state").get("currentTool")
        tool = next((tool for tool in tools if tool.get("number") == selected), None)
        heaters = _items((tool or (tools[0] if tools else {})).get("heaters"))
        return self._heater(heaters[0]) if heaters else (None, None)

    def _complaints(self) -> Iterator[str]:
        """
        What keeps the printer from working until somebody sees to it.
        """
        if self._word() == _HALTED:
            yield "the firmware is halted after an emergency stop: it needs a reset"
        if self._word() == _OFF:
            yield "the motors and heaters have no power"
        for index, heater in enumerate(_items(self._part("heat").get("heaters"))):
            if _table(heater).get("state") == "fault":
                yield f"heater {index} has a fault"
        box = _table(self._part("state").get("messageBox"))
        shown = (_text(box.get("title")), _text(box.get("message")))
        if text := ": ".join(" ".join(part.split()) for part in shown if part):
            yield f"the printer shows a message: {text}"

    @property
    def status(self) -> Status:
        """
        The object model as a `Status`.

        `percent` is the part of the file that was read. The time left is the slicer's, from
        the M73 in the file, or else what the firmware works out from that part.
        """
        job, state = self._part("job"), self._state()
        file, left = _table(job.get("file")), _table(job.get("timesLeft"))
        running = self._running()
        position, size = number(job.get("filePosition")), number(file.get("size"))
        seconds = number(left.get("slicer"))
        if seconds is None:
            seconds = number(left.get("file"))
        percent = None
        if running and position is not None and size:
            percent = min(round(position / size * 100), 100)
        elif state is JobState.FINISHED:
            percent = 100
        nozzle, bed_heaters = self._nozzle(), _items(self._part("heat").get("bedHeaters"))
        bed = self._heater(bed_heaters[0] if bed_heaters else None)
        boards = _items(self._model.get("boards"))
        board = _table(boards[0] if boards else None)
        firmware = [_text(board.get("firmwareName")), _text(board.get("firmwareVersion"))]
        return Status(
            state=state,
            printer_state=self._word(),
            job=running or job_name(job.get("lastFileName")),
            percent=percent,
            minutes_left=round(seconds / 60) if running and seconds is not None else None,
            layer=whole(job.get("layer")) if running else None,
            layers=(whole(file.get("numLayers")) or None) if running else None,
            stage=_text(self._part("state").get("displayMessage")),
            nozzle_c=nozzle[0],
            nozzle_target_c=nozzle[1],
            bed_c=bed[0],
            bed_target_c=bed[1],
            print_error="",
            health=frozenset(self._complaints()),
            model=self._printer.model,
            firmware=" ".join(part for part in firmware if part) or None,
            extras={"board": _text(board.get("name"))},
        )

    def report(self) -> dict[str, object]:
        """
        The parts of the object model that were asked for.
        """
        return dict(self._model)

    def problems(self) -> list[str]:
        """
        Reasons the printer cannot take a job now.
        """
        problems = sorted(self._complaints())
        status = self.status
        if not status.idle or self._word() not in (_IDLE, _OFF, _HALTED):
            problems.append(f"the printer is not idle: its state is {status.printer_state}")
        return problems

    def wait(self, done: Callable[[], bool], timeout_s: float | None = None) -> bool:
        """
        Ask for the status each time it is due, until `done()` holds.

        Raises `PrinterError` when a request fails.
        """
        waited = self._printer.timeout_s if timeout_s is None else timeout_s
        deadline = time.monotonic() + waited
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

    def _replies(self) -> int | None:
        """
        How many replies the firmware has given, which grows with each new one.
        """
        return whole(_table(self._source.model("seqs")).get("reply"))

    def _command(self, code: str, reached: Callable[[], bool]) -> Reply:
        """
        Send `code` and wait until `reached()` holds or the firmware refuses the code.

        The reply is not accepted when `reached()` does not hold in time. A macro that `code`
        runs can reply with errors of its own, which refuse nothing.
        """
        refusal = re.compile(rf"Error: {code.split(maxsplit=1)[0]}\b")
        before = self._replies()
        answer = self._api.request("/rr_gcode", {"gcode": code})
        if answer.get("err"):
            return Reply(False, f"the printer did not take {code}", answer)
        deadline = time.monotonic() + max(self._printer.timeout_s, _MACRO_TIMEOUT_S)
        while True:
            count = self._replies()
            if count != before:
                before = count
                text = " ".join(self._source.reply().split())
                if refusal.search(text):
                    return Reply(False, text, {"reply": text})
            self._poll()
            word = self._word()
            if reached():
                return Reply(True, f"sent {code}, and the printer is {word}", {"state": word})
            if time.monotonic() >= deadline:
                detail = f"sent {code}, and the printer has not left the state {word} yet"
                return Reply(False, detail, {"state": word})
            time.sleep(POLL_COMMAND_S)

    def start(self, name: str, job: Job) -> Started:
        """
        Start the uploaded file `name` unless the printer changed while the file went up.
        """
        self._poll()
        if problems := self.problems():
            return Started(False, f"not sent: {problems[0]}", {}, name)
        reply = self._command(f"M32 {quoted(f'{_ROOT}/{name}')}", lambda: self._running() == name)
        return Started(reply.accepted, reply.detail, reply.raw, name)

    def pause(self) -> Reply:
        """
        Pause the job: the firmware runs pause.g.

        The firmware puts the pause off until a macro that the job runs has ended.
        """
        reply = self._command("M25", lambda: self.status.state is JobState.PAUSED)
        if not reply.accepted and "state" in reply.raw:
            detail = f"{reply.detail}: it may still pause once the macro it runs has ended"
            return dataclasses.replace(reply, detail=detail)
        return reply

    def layer_done(self, layer: int) -> bool:
        """
        Whether the firmware has begun a layer after layer `layer`.
        """
        status = self.status
        if status.state is not JobState.PRINTING or not status.job:
            return False
        if status.layers is not None and status.layers <= layer:
            raise PrinterError(
                f"{status.job} has {status.layers} layers: it cannot pause after layer {layer}"
            )
        return status.layer is not None and status.layer > layer

    def resume(self) -> Reply:
        """
        Resume the paused job: the firmware runs resume.g.
        """
        if self.status.state is not JobState.PAUSED:
            # M24 would start the file that was selected last.
            return Reply(False, f"not sent: the printer is {self._word()}, not paused")
        return self._command("M24", lambda: self._word() in ("resuming", "processing"))

    def stop(self) -> Reply:
        """
        Cancel the job: the firmware runs cancel.g, or else stop.g.

        The firmware cancels only a paused job, so one that prints is paused first.
        """
        if not self._running():
            # M0 would turn off the heaters of a printer that has no job.
            return Reply(False, f"not sent: the printer is {self._word()} and has no job")
        if self._word() == "pausing":
            self.wait(lambda: self._word() != "pausing", _MACRO_TIMEOUT_S)
        if self.status.state is not JobState.PAUSED:
            paused = self.pause()
            if not paused.accepted:
                detail = f"not stopped: {paused.detail}. Stop it again once it is paused"
                return Reply(False, detail, paused.raw)
        return self._command("M0", lambda: self.status.idle)


def _check_path(name: str) -> str:
    """
    `name` when it can name a file below the directory of the jobs.
    """
    parts = name.split("/")
    odd = "\\" in name or ":" in name or not name.isprintable()
    if odd or any(part in ("", ".", "..") for part in parts):
        raise PrinterError(f"{name!r} is not the name of a file in the printer's storage")
    return name


def _listed(api: Duet, directory: str) -> Iterator[Mapping[str, object]]:
    """
    The entries of `directory`, which the board gives in as many answers as it needs.
    """
    first = 0
    while True:
        answer = api.request("/rr_filelist", {"dir": directory, "first": str(first)})
        if err := answer.get("err"):
            reason = "no SD card is mounted" if err == 1 else "there is no such directory"
            raise PrinterError(f"cannot list {directory} on the printer: {reason}")
        yield from (_table(entry) for entry in _items(answer.get("files")))
        following = whole(answer.get("next")) or 0
        if following <= first:
            return
        first = following


@dataclass(frozen=True)
class RrfPrinter(Printer):
    """
    A printer whose board runs RepRapFirmware and listens at `host`.
    """

    backend: ClassVar[str] = "rrf"
    sliced_suffix: ClassVar[str] = SUFFIX
    options: ClassVar[tuple[Option, ...]] = (
        Option("port", int, f"the board's HTTP port (default: {DEFAULT_PORT})"),
        Option("password_file", Path, "file that holds the password M551 sets in config.g"),
        Option("model", str, "the printer model a sliced file has to name"),
        Option("machine", str, "OrcaSlicer printer preset that culm slice uses"),
        Option("process", str, "OrcaSlicer process preset (default: the printer preset's)"),
        Option("filament", str, "OrcaSlicer filament preset for a slice that names none"),
        Option("bed_type", str, "build plate for a slice, such as Textured PEI Plate"),
    )

    port: int = DEFAULT_PORT
    password_file: Path | None = None
    model: str | None = None
    machine: str | None = None
    process: str | None = None
    filament: str | None = None
    bed_type: str | None = None

    def slicer(
        self, settings: SlicerSettings, chosen: Mapping[str, str], app: str | None = None
    ) -> OrcaSlicer:
        """
        OrcaSlicer with this printer's presets, or those of `chosen`.
        """
        if app not in (None, ORCA):
            raise PrinterError("culm slices for a RepRapFirmware printer with OrcaSlicer only")
        own = PresetChoice(self.machine, self.process, self.filament, self.bed_type)
        return OrcaSlicer.installed(settings, dataclasses.replace(own, **chosen))

    def api(self) -> Duet:
        """
        A session with the board that is not open yet.
        """
        password = read_password(self.password_file.expanduser()) if self.password_file else None
        return Duet(self.host, self.port, password=password, timeout_s=self.timeout_s)

    def link(self) -> RrfLink:
        """
        Log in and ask for the printer's status.
        """
        return RrfLink(self)

    def preflight(self) -> None:
        """
        Raise `PrinterError` for a password file that cannot be used.
        """
        self.api()

    def files(self) -> list[StoredFile]:
        """
        The files below the directory of the jobs, by path.
        """
        found = []
        with self.api() as api:
            waiting = [("", 1)]
            while waiting:
                prefix, level = waiting.pop()
                for entry in _listed(api, f"{_ROOT}/{prefix}".removesuffix("/")):
                    match entry:
                        case {"type": "d", "name": str(name)} if level < _MOST_LEVELS:
                            waiting.append((f"{prefix}{name}/", level + 1))
                        case {"type": "f", "name": str(name), "size": int(size)}:
                            found.append(StoredFile(f"{prefix}{name}", size))
        return sorted(found, key=lambda file: file.name)

    def upload(self, local: Path, name: str) -> StoredFile:
        """
        Store `local` in the directory of the jobs, and see that it has its size there.
        """
        target = f"{_ROOT}/{self.upload_name(name)}"
        with self.api() as api:
            size = api.upload(local, target)
            # RepRapFirmware 2 keeps the case of the name of a file that it replaces.
            stored = [
                entry.get("size")
                for entry in _listed(api, _ROOT)
                if str(entry.get("name")).casefold() == name.casefold()
            ]
        if stored != [size]:
            found = f"{stored[0]} bytes" if stored else "not"
            raise PrinterError(f"{name} is {found} on the printer, {size} bytes locally")
        return StoredFile(name, size)

    def delete(self, name: str) -> None:
        """
        Delete the file at the path `name` below the directory of the jobs.
        """
        target = f"{_ROOT}/{_check_path(name)}"
        with self.api() as api:
            if api.request("/rr_delete", {"name": target}).get("err") != 0:
                raise PrinterError(f"the printer did not delete {name}: is it there?")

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
        problems = []
        if job.print_seconds is None:
            problems.append("the G-code states no print time: the slicer got incomplete presets")
        if job.bed_temperature == 0:
            problems.append(
                "the G-code heats the bed to 0: the filament preset has no temperature "
                f"for the build plate {job.bed_type}"
            )
        return problems

    def job_problems(self, job: Job, link: Link, limits: Limits) -> list[str]:
        """
        Compare the file with the printer's `model` and with the limits.

        The firmware does not know the diameter of its nozzle.
        """
        problems = []
        if self.model and job.printer_model != self.model:
            sliced_for = job.printer_model or "a printer it does not name"
            problems.append(f"the file is sliced for {sliced_for}, the printer is a {self.model}")
        problems.extend(limit_problems(job, limits))
        return problems

    def job_warnings(self, job: Job, link: Link) -> list[str]:
        """
        Name the commands that are words, which a file sliced for Klipper has.
        """
        if not isinstance(job, GcodeJob) or not job.path:
            return []
        foreign = [word for word in words_of(job.path) if word not in _META_COMMANDS]
        if not foreign:
            return []
        more = len(foreign) - _MOST_NAMED
        named = ", ".join(foreign[:_MOST_NAMED]) + (f" and {more} more" if more > 0 else "")
        return [f"commands RepRapFirmware does not have: {named}. Is the file sliced for Klipper?"]
