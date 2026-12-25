"""
The backend for a Klipper printer behind Moonraker. Jobs are `.gcode` files.

Moonraker pushes status only over its WebSocket, which this backend does not use.
`KlipperLink` asks for the status over HTTP: once when it opens, and again each time a
wait comes due. Klipper that is starting or not connected to Moonraker is reported as a
printer that cannot be reached, and Klipper that has shut down or failed as a status with
a health message.
"""

from __future__ import annotations

import contextlib
import dataclasses
import re
import time
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar
from urllib.parse import quote, urljoin

from culm import apps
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
    check_image,
    limit_problems,
    number,
    whole,
)
from culm.backends.klipper.filament import (
    HAPPY_HARE,
    HAPPY_HARE_SETTINGS,
    SENSOR_PREFIX,
    check_gates,
    check_sensors,
    gates_of,
    in_use,
    spool_of,
)
from culm.backends.klipper.gcode import SUFFIX, GcodeJob, layer_end, read_gcode, tools_of, words_of
from culm.backends.klipper.moonraker import (
    DEFAULT_PORT,
    Moonraker,
    MoonrakerError,
    NoAnswerError,
    read_api_key,
)
from culm.backends.klipper.slicer import OrcaSlicer
from culm.errors import PrinterError
from culm.filament import Filament, FilamentCheck, check, contradiction
from culm.presets import PresetChoice

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from culm.presets import SlicerSettings

# The printer objects whose status is asked for:
# https://moonraker.readthedocs.io/en/latest/printer_objects/
_OBJECTS = (
    "webhooks",
    "print_stats",
    "virtual_sdcard",
    "display_status",
    "pause_resume",
    "extruder",
    "heater_bed",
    "toolhead",
)
# `print_stats.state`. Klipper keeps `complete`, `cancelled` and `error` until the next job.
_STATES = {
    "standby": JobState.IDLE,
    "printing": JobState.PRINTING,
    "paused": JobState.PAUSED,
    "complete": JobState.FINISHED,
    "cancelled": JobState.CANCELLED,
    "error": JobState.FAILED,
}
_READY = "ready"
# The `webhooks.state` values of a Klipper that answers and cannot print.
_FAULTED = ("shutdown", "error")
# Seconds between two requests for the status during a job and beside one. Moonraker's
# documentation recommends 1 to 2 seconds to a client that polls.
POLL_BUSY_S = 2.0
POLL_IDLE_S = 5.0
# Time allowed for an answer to start, pause, resume and cancel, which run the printer's
# macros before they answer.
_MACRO_TIMEOUT_S = 60.0
# Time allowed for homing and leveling, which answer once they are done. It is shorter than
# the longest call of an MCP client: epistem/mcp-wait-cap-under-client-timeout.md
_MOTION_TIMEOUT_S = 270.0
_AXES = frozenset("xyz")
# The command that levels the printer, by the section of printer.cfg that it needs.
_LEVELING = {"quad_gantry_level": "QUAD_GANTRY_LEVEL", "z_tilt": "Z_TILT_ADJUST"}
# What both commands print after each round of probing, where printer.cfg sets `retries`.
_PROBED_RANGE = re.compile(r"Probed points range: ([\d.]+) tolerance: ([\d.]+)")
# The least progress through the file from which the time left is worked out without a
# slicer's estimate, and from which the progress that M73 sets is believed.
_LEAST_PROGRESS = 0.01
# The most missing commands that a warning names.
_MOST_NAMED = 5
_JPEG_SUFFIXES = (".jpg", ".jpeg")


def resolve_address(host: str, address: str, *, https: bool = False) -> str:
    """
    A webcam address as Moonraker stores it, as a whole address.

    One without a host is on the printer's host at the default port, where Moonraker's
    documentation places it: https://moonraker.readthedocs.io/en/latest/configuration/#webcam
    """
    return urljoin(f"{'https' if https else 'http'}://{host}/", address)


def _table(value: object) -> Mapping[str, object]:
    return value if isinstance(value, dict) else {}


def _as_float(text: object) -> float | None:
    try:
        return float(str(text))
    except ValueError:
        return None


class KlipperLink(Link):
    """
    A printer's status as Moonraker last gave it, and the commands that act on its job.
    """

    def __init__(self, printer: KlipperPrinter) -> None:
        """
        Raises `PrinterError` when Moonraker cannot be reached or Klipper is not there.
        """
        self._printer = printer
        self._api = printer.api()
        self._objects: Mapping[str, object] = {}
        # The slicer's print time of each file that was seen printing, in seconds.
        self._estimates: dict[str, float | None] = {}
        # Where layers end in the files that were seen printing, by file and layer.
        self._layer_ends: dict[tuple[str, int], int] = {}
        self._poll_at = 0.0
        self._server: Mapping[str, object] = {}
        self._info: Mapping[str, object] = {}
        self._poll()
        self._server = _table(self._ask("GET", "/server/info"))
        self._info = _table(self._ask("GET", "/printer/info"))

    def close(self) -> None:
        """
        Nothing is held open between two requests.
        """

    def _ask(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, str] | None = None,
        body: Mapping[str, object] | None = None,
    ) -> object:
        """
        The result of a request whose failure only leaves a value out of the status.
        """
        try:
            return self._api.request(method, path, query=query, body=body)
        except PrinterError:
            return None

    def _poll(self) -> None:
        """
        Ask for the status of `_OBJECTS`.

        Raises `PrinterError` when Moonraker does not answer, or Klipper is starting or
        not connected to it.
        """
        try:
            answer = self._api.request(
                "POST", "/printer/objects/query", body={"objects": dict.fromkeys(_OBJECTS)}
            )
        except MoonrakerError as e:
            if e.status != HTTPStatus.SERVICE_UNAVAILABLE:
                raise
            server = _table(self._ask("GET", "/server/info"))
            raise PrinterError(
                "Klipper is not connected to Moonraker: "
                f"klippy_state is {server.get('klippy_state', 'not reported')}"
            ) from e
        objects = _table(_table(answer).get("status"))
        klippy = _table(objects.get("webhooks")).get("state")
        if klippy != _READY and klippy not in _FAULTED:
            raise PrinterError(f"Klipper is not ready: its state is {klippy}")
        self._objects = objects
        status = self.status
        filename = status.job
        if filename and not status.idle and filename not in self._estimates:
            # Asked for here, so that reading the status sends no request.
            metadata = self._ask("GET", "/server/files/metadata", query={"filename": filename})
            self._estimates[filename] = number(_table(metadata).get("estimated_time"))
        self._poll_at = time.monotonic() + (POLL_IDLE_S if status.idle else POLL_BUSY_S)

    def _object(self, name: str) -> Mapping[str, object]:
        return _table(self._objects.get(name))

    def _klippy(self) -> tuple[str, str]:
        """
        Klipper's state and the first line of its message about it.
        """
        webhooks = self._object("webhooks")
        message = str(webhooks.get("state_message") or "").strip().splitlines()
        return str(webhooks.get("state")), message[0] if message else ""

    def _homed_axes(self) -> str | None:
        """
        The axes that are homed, such as `xy`. None when Klipper does not say.
        """
        homed = self._object("toolhead").get("homed_axes")
        return homed if isinstance(homed, str) else None

    def _minutes_left(self, state: JobState | None, progress: float | None) -> float | None:
        """
        The slicer's print time less the time printed, or else the time printed scaled by
        the progress. None beside a job.
        """
        stats = self._object("print_stats")
        printed = number(stats.get("print_duration"))
        filename = stats.get("filename")
        if state not in (JobState.PRINTING, JobState.PAUSED) or printed is None:
            return None
        estimate = self._estimates.get(filename) if isinstance(filename, str) else None
        if estimate:
            return round(max(estimate - printed, 0) / 60)
        if progress and progress >= _LEAST_PROGRESS:
            return round((printed / progress - printed) / 60)
        return None

    @property
    def status(self) -> Status:
        """
        The objects' status as a `Status`.

        `job` is `print_stats.filename`, a path below Moonraker's `gcodes` root. `percent`
        is `display_status.progress`, which follows the slicer's M73 where the file has
        them, and `virtual_sdcard.progress`, the part of the file that was read, where
        Klipper reports no other or the file has only just begun.
        """
        stats = self._object("print_stats")
        display = self._object("display_status")
        extruder, bed = self._object("extruder"), self._object("heater_bed")
        klippy, message = self._klippy()
        printer_state = stats.get("state")
        known = isinstance(printer_state, str)
        state = _STATES.get(printer_state, JobState.BUSY) if known else None
        filename = stats.get("filename")
        progress = number(display.get("progress"))
        read = number(self._object("virtual_sdcard").get("progress"))
        # A job that has just begun still shows the progress the job before it ended on,
        # until its first M73: epistem/klipper-backend-run-against-virtual-printer.md
        if progress is None or (read is not None and read < _LEAST_PROGRESS):
            progress = read
        layer_info = _table(stats.get("info"))
        error = stats.get("message") if state is JobState.FAILED else ""
        text = display.get("message")
        homed = self._homed_axes()
        faulted = klippy != _READY
        return Status(
            state=state,
            printer_state=printer_state if known else f"klipper {klippy}",
            job=filename if isinstance(filename, str) and filename else None,
            percent=None if progress is None else round(progress * 100),
            minutes_left=self._minutes_left(state, progress),
            layer=whole(layer_info.get("current_layer")),
            layers=whole(layer_info.get("total_layer")),
            stage=text if isinstance(text, str) and text else None,
            nozzle_c=number(extruder.get("temperature")),
            nozzle_target_c=number(extruder.get("target")),
            bed_c=number(bed.get("temperature")),
            bed_target_c=number(bed.get("target")),
            print_error=" ".join(str(error or "").split()),
            health=frozenset({f"Klipper {klippy}: {message}".rstrip(": ")} if faulted else ()),
            model=self._printer.model,
            firmware=_text(self._info.get("software_version")),
            extras={
                "klippy_state": klippy,
                "moonraker": self._server.get("moonraker_version"),
                "homed_axes": homed,
            },
            notes=() if homed is None else (f"homed axes: {' '.join(homed) or 'none'}",),
        )

    def report(self) -> dict[str, object]:
        """
        Moonraker's server information, Klipper's host information and the objects' status.
        """
        return {
            "server": dict(self._server),
            "klipper": dict(self._info),
            "status": dict(self._objects),
        }

    def problems(self) -> list[str]:
        """
        Reasons the printer cannot take a job now.
        """
        problems = []
        klippy, message = self._klippy()
        status = self.status
        if klippy != _READY:
            problems.append(f"Klipper is not ready: {klippy}: {message}".rstrip(": "))
        if not self._object("virtual_sdcard"):
            problems.append("printer.cfg has no [virtual_sdcard]: Klipper cannot print a file")
        if not self._object("pause_resume"):
            problems.append(
                "printer.cfg has no [pause_resume]: a job could not be paused or cancelled"
            )
        if status.state is not None and not status.idle:
            problems.append(f"the printer is not idle: its state is {status.printer_state}")
        return problems

    def objects(self, *names: str) -> dict[str, Mapping[str, object]]:
        """
        The status of printer objects beside `_OBJECTS`. That of one the printer does not
        have is empty.
        """
        body = {"objects": dict.fromkeys(names)}
        found = _table(_table(self._ask("POST", "/printer/objects/query", body=body)).get("status"))
        return {name: _table(found.get(name)) for name in names}

    def sensors(self) -> dict[str, Mapping[str, object]]:
        """
        The status of each filament sensor by its name in printer.cfg.
        """
        listed = _table(self._ask("GET", "/printer/objects/list")).get("objects")
        names = [
            str(name)
            for name in (listed if isinstance(listed, list) else ())
            if str(name).startswith(SENSOR_PREFIX)
        ]
        found = self.objects(*names) if names else {}
        return {name.removeprefix(SENSOR_PREFIX): status for name, status in found.items()}

    def active_spool(self) -> Filament | None:
        """
        The spool that is active in Spoolman. None when Moonraker has no Spoolman or no
        spool is set. Its material is None when Spoolman does not answer.
        """
        spool_id = whole(_table(self._ask("GET", "/server/spoolman/status")).get("spool_id"))
        if spool_id is None:
            return None
        request = {"request_method": "GET", "path": f"/v1/spool/{spool_id}"}
        return spool_of(self._ask("POST", "/server/spoolman/proxy", body=request))

    def filaments(self) -> list[Filament]:
        """
        Happy Hare's gates, and the active spool in Spoolman where no gate feeds the printer.
        """
        mmu = self.objects(HAPPY_HARE)[HAPPY_HARE]
        spool = None if in_use(mmu) else self.active_spool()
        return [*gates_of(mmu), *([spool] if spool else [])]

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

    def _command(self, action: str, body: Mapping[str, object] | None = None) -> Reply:
        """
        The answer to `POST /printer/print/ACTION`. A refusal is a reply that is not accepted.
        """
        return self._post(f"/printer/print/{action}", body, _MACRO_TIMEOUT_S)

    def _post(self, path: str, body: Mapping[str, object] | None, timeout_s: float) -> Reply:
        """
        The answer to a request that has the printer do something, given up to `timeout_s`.
        """
        allowed_s = max(self._printer.timeout_s, timeout_s)
        try:
            result = self._api.request("POST", path, body=body, timeout_s=allowed_s)
        except MoonrakerError as e:
            return Reply(False, str(e), {"error": str(e)})
        return Reply(True, f"Moonraker answered {result}", {"result": result})

    def start(self, name: str, job: Job) -> Started:
        """
        Start the uploaded file `name` unless the printer changed while the file went up.
        """
        self._poll()
        if problems := self.problems():
            return Started(False, f"not sent: {problems[0]}", {}, name)
        reply = self._command("start", {"filename": name})
        if reply.accepted:
            self._poll_at = 0.0
            self.wait(lambda: not self.status.idle and self.status.job == name)
        status = self.status
        detail = reply.detail
        if reply.accepted and (status.idle or status.job != name):
            detail += f", and the printer has not left the state {status.printer_state} yet"
        return Started(reply.accepted, detail, reply.raw, name)

    def pause(self) -> Reply:
        """
        Pause the job: Klipper runs its PAUSE macro.
        """
        return self._command("pause")

    def layer_done(self, layer: int) -> bool:
        """
        Whether Klipper has read the job's file past the end of layer `layer`.

        Klipper knows the layer only from a slicer that sends it, so the end is looked up in
        the file on the printer: epistem/klipper-pause-after-layer-lags-a-move.md
        """
        status = self.status
        if status.state is not JobState.PRINTING or not status.job:
            return False
        key = (status.job, layer)
        if key not in self._layer_ends:
            with contextlib.closing(self._api.download(status.job)) as pieces:
                end, layers = layer_end(pieces, layer)
            if end is None:
                marks = f"marks {layers} layers" if layers else "does not mark its layers"
                raise PrinterError(f"{status.job} {marks}: it cannot pause after layer {layer}")
            self._layer_ends[key] = end
        read = whole(self._object("virtual_sdcard").get("file_position"))
        return read is not None and read >= self._layer_ends[key]

    def resume(self) -> Reply:
        """
        Resume the job: Klipper runs its RESUME macro.
        """
        return self._command("resume")

    def stop(self) -> Reply:
        """
        Cancel the job: Klipper runs its CANCEL_PRINT macro and reports `cancelled`.
        """
        return self._command("cancel")

    def _move(self, script: str) -> Reply:
        """
        Run G-code that moves the printer, unless it has a job or cannot move.
        """
        klippy, message = self._klippy()
        if klippy != _READY:
            return Reply(False, f"not sent: Klipper is not ready: {klippy}: {message}".rstrip(": "))
        if not self.status.idle:
            return Reply(False, f"not sent: the printer is {self.status.printer_state}")
        try:
            return self._post("/printer/gcode/script", {"script": script}, _MOTION_TIMEOUT_S)
        except NoAnswerError as e:
            raise PrinterError(f"{e}: the printer may still be moving") from e

    def home(self) -> Reply:
        """
        Home every axis with G28.
        """
        reply = self._move("G28")
        return dataclasses.replace(reply, detail="homed") if reply.accepted else reply

    def level(self) -> Reply:
        """
        Run the leveling command that printer.cfg has, after homing where an axis is not homed.

        The reply's `raw` has `probed_ranges_mm`, the range of the probed heights in each
        round, and `tolerance_mm`. Both are empty without `retries` in printer.cfg.
        """
        settings = self._settings()
        command = next((run for section, run in _LEVELING.items() if section in settings), None)
        if command is None:
            sections = " or ".join(f"[{section}]" for section in _LEVELING)
            raise PrinterError(f"printer.cfg has no {sections}: the printer cannot level itself")
        homed = set(self._homed_axes() or "") >= _AXES
        before = self._console()
        reply = self._move(command if homed else f"G28\n{command}")
        # Klipper gives the ranges only as text on its console.
        since = before[-1][0] if before else 0.0
        probed = [
            (float(found[1]), float(found[2]))
            for at, text in self._console()
            if at > since and (found := _PROBED_RANGE.search(text))
        ]
        ranges = [probed_range for probed_range, _ in probed]
        tolerance = probed[-1][1] if probed else None
        detail = f"{command} done" if reply.accepted else reply.detail
        if ranges:
            detail += (
                f", probed range {' -> '.join(f'{r:g}' for r in ranges)} mm, "
                f"tolerance {tolerance:g} mm"
            )
        raw = {
            **reply.raw,
            "ran": command,
            "probed_ranges_mm": ranges,
            "tolerance_mm": tolerance,
        }
        return Reply(reply.accepted, detail, raw)

    def _console(self) -> list[tuple[float, str]]:
        """
        The lines of Klipper's console that Moonraker keeps, oldest first, with their times.
        """
        stored = _table(self._ask("GET", "/server/gcode_store")).get("gcode_store")
        lines = []
        for entry in stored if isinstance(stored, list) else ():
            match entry:
                case {"message": str(text), "time": int(at) | float(at)}:
                    lines.append((float(at), text))
        return lines

    def _settings(self) -> Mapping[str, object]:
        """
        The sections of printer.cfg with their settings.
        """
        body = {"objects": {"configfile": ["settings"]}}
        found: object = self._ask("POST", "/printer/objects/query", body=body)
        for key in ("status", "configfile", "settings"):
            found = _table(found).get(key)
        return _table(found)

    def commands(self) -> frozenset[str]:
        """
        The commands and macros the printer has. Empty when Klipper does not say.

        An older Klipper lists only those with a help text, which nearly all have whose name
        is a word: epistem/klipper-lists-commands-by-version.md
        """
        if self._klippy()[0] != _READY:
            # Klipper then lists the few commands that work in that state.
            return frozenset()
        listed = self.objects("gcode")["gcode"].get("commands")
        return frozenset(_table(listed) or _table(self._ask("GET", "/printer/gcode/help")))

    def nozzle_diameter(self) -> float | None:
        """
        The `nozzle_diameter` of printer.cfg's `[extruder]`, in mm.
        """
        return number(_table(self._settings().get("extruder")).get("nozzle_diameter"))

    def _snapshot_url(self) -> str:
        """
        The printer's `snapshot_url`, or that of the first webcam Moonraker lists.
        """
        address = self._printer.snapshot_url
        if not address:
            listed = _table(self._api.request("GET", "/server/webcams/list")).get("webcams")
            for webcam in listed if isinstance(listed, list) else ():
                match webcam:
                    case {"snapshot_url": str(url), **rest} if url and rest.get("enabled", True):
                        address = url
                        break
        if not address:
            raise PrinterError(
                "Moonraker lists no webcam with a snapshot address: "
                "set snapshot_url for this printer"
            )
        return resolve_address(self._printer.host, address, https=self._printer.https)

    def snapshot(self, output: Path) -> int:
        """
        Save the JPEG frame that the camera's snapshot address serves.
        """
        if output.suffix.lower() == ".png":
            raise NotImplementedError("saving a Klipper camera frame as PNG: name the image .jpg")
        check_image(output, _JPEG_SUFFIXES)
        url = self._snapshot_url()
        content_type, frame = self._api.fetch(url, self._printer.snapshot_key())
        if content_type != "image/jpeg" or not frame:
            raise PrinterError(
                f"no camera frame: {url} answered {content_type}, {len(frame)} bytes"
            )
        # The frame replaces `output` only once it is whole on disk.
        partial = output.with_name(f".{output.stem}.partial{output.suffix}")
        try:
            partial.write_bytes(frame)
            partial.replace(output)
        except OSError as e:
            raise PrinterError(f"cannot save a camera frame to {output}: {e.strerror}") from e
        finally:
            partial.unlink(missing_ok=True)
        return len(frame)


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _check_path(name: str) -> str:
    """
    `name` when it can name a file below Moonraker's `gcodes` root.
    """
    parts = name.split("/")
    if not name.isprintable() or "\\" in name or any(part in ("", ".", "..") for part in parts):
        raise PrinterError(f"{name!r} is not the name of a file in the printer's storage")
    return name


@dataclass(frozen=True)
class KlipperPrinter(Printer):
    """
    A Klipper printer whose Moonraker listens at `host`.
    """

    backend: ClassVar[str] = "klipper"
    sliced_suffix: ClassVar[str] = SUFFIX
    options: ClassVar[tuple[Option, ...]] = (
        Option("port", int, f"Moonraker's port (default: {DEFAULT_PORT})"),
        Option("https", bool, "reach Moonraker over HTTPS"),
        Option(
            "api_key_file",
            Path,
            "file that holds Moonraker's API key, for a machine Moonraker does not trust",
        ),
        Option(
            "snapshot_url",
            str,
            "address of one camera frame (default: the first webcam Moonraker lists)",
        ),
        Option(
            "snapshot_key_file",
            Path,
            "file that holds the key the camera at snapshot_url takes in an X-Api-Key header",
        ),
        Option("model", str, "the printer model a sliced file has to name"),
        Option("machine", str, "OrcaSlicer printer preset that culm slice uses"),
        Option("process", str, "OrcaSlicer process preset (default: the printer preset's)"),
        Option("filament", str, "OrcaSlicer filament preset for a slice that names none"),
        Option("bed_type", str, "build plate for a slice, such as Textured PEI Plate"),
    )

    port: int = DEFAULT_PORT
    https: bool = False
    api_key_file: Path | None = None
    snapshot_url: str | None = None
    snapshot_key_file: Path | None = None
    model: str | None = None
    machine: str | None = None
    process: str | None = None
    filament: str | None = None
    bed_type: str | None = None

    def slicer(self, settings: SlicerSettings, chosen: Mapping[str, str]) -> OrcaSlicer:
        """
        OrcaSlicer with this printer's presets, or those of `chosen`.
        """
        own = PresetChoice(self.machine, self.process, self.filament, self.bed_type)
        layout, app = apps.orca(), settings.orca_app.expanduser()
        return OrcaSlicer(
            app / layout.executable,
            settings.orca_profiles or app / layout.resources / "profiles",
            settings.orca_saved_presets,
            dataclasses.replace(own, **chosen),
        )

    def api(self) -> Moonraker:
        """
        The printer's Moonraker, with the API key if the printer has a file for one.
        """
        key = read_api_key(self.api_key_file.expanduser()) if self.api_key_file else None
        return Moonraker(
            self.host, self.port, https=self.https, api_key=key, timeout_s=self.timeout_s
        )

    def snapshot_key(self) -> str | None:
        """
        The camera's key, if the printer has a file for one.

        It belongs to `snapshot_url`, so without one it is an error: the key must not go to
        whatever address Moonraker lists.
        """
        if self.snapshot_key_file is None:
            return None
        if self.snapshot_url is None:
            raise PrinterError("snapshot_key_file needs snapshot_url, the address the key is for")
        return read_api_key(self.snapshot_key_file.expanduser())

    def link(self) -> KlipperLink:
        """
        Ask Moonraker for the printer's status.
        """
        return KlipperLink(self)

    def preflight(self) -> None:
        """
        Raise `PrinterError` for a key file that cannot be used.
        """
        self.api()
        self.snapshot_key()

    def files(self) -> list[StoredFile]:
        """
        The files below Moonraker's `gcodes` root, by path.
        """
        listed = self.api().request("GET", "/server/files/list", query={"root": "gcodes"})
        found = []
        for entry in listed if isinstance(listed, list) else ():
            match entry:
                case {"path": str(path), "size": int(size)}:
                    found.append(StoredFile(path, size))
        return sorted(found, key=lambda file: file.name)

    def upload(self, local: Path, name: str) -> StoredFile:
        """
        Store `local` in Moonraker's `gcodes` root.
        """
        stored = self.api().upload(local, self.upload_name(name))
        return StoredFile(name, whole(stored.get("size")) or 0)

    def delete(self, name: str) -> None:
        """
        Delete the file at the path `name` below the `gcodes` root.
        """
        self.api().request("DELETE", f"/server/files/gcodes/{quote(_check_path(name))}")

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
        if isinstance(job, GcodeJob) and job.bed_temperature == 0:
            problems.append(
                "the G-code heats the bed to 0: the filament preset has no temperature "
                f"for the build plate {job.bed_type}"
            )
        return problems

    def job_problems(self, job: Job, link: Link, limits: Limits) -> list[str]:
        """
        Compare the file with the printer's `model` and its nozzle, and with the limits.
        """
        if not isinstance(link, KlipperLink):
            raise PrinterError("a Klipper printer checks a file over its own connection")
        problems = []
        if self.model and job.printer_model != self.model:
            sliced_for = job.printer_model or "a printer it does not name"
            problems.append(f"the file is sliced for {sliced_for}, the printer is a {self.model}")
        sliced_nozzle = _as_float(job.nozzle_diameter)
        printer_nozzle = link.nozzle_diameter()
        if None not in (sliced_nozzle, printer_nozzle) and sliced_nozzle != printer_nozzle:
            problems.append(
                f"the file is sliced for a {job.nozzle_diameter} mm nozzle, "
                f"printer.cfg gives {printer_nozzle:g} mm"
            )
        problems.extend(limit_problems(job, limits))
        return problems

    def job_warnings(self, job: Job, link: Link) -> list[str]:
        """
        Name the commands in the file that the printer does not have, such as macros.
        """
        if not isinstance(job, GcodeJob) or not isinstance(link, KlipperLink):
            raise PrinterError("a Klipper printer checks a .gcode over its own connection")
        known = link.commands()
        missing = [word for word in words_of(job.path) if word not in known] if job.path else []
        if not known or not missing:
            return []
        more = len(missing) - _MOST_NAMED
        named = ", ".join(missing[:_MOST_NAMED]) + (f" and {more} more" if more > 0 else "")
        return [f"commands the printer does not list, which Klipper skips: {named}"]

    def check_filament(self, job: Job, link: Link, stated: str | None) -> FilamentCheck:
        """
        Compare the job's filament with that of the gates it prints from, with the active
        spool in Spoolman, or else with what the user says.
        """
        if not isinstance(job, GcodeJob) or not isinstance(link, KlipperLink):
            raise PrinterError("a Klipper printer checks a .gcode over its own connection")
        found = link.objects(HAPPY_HARE, HAPPY_HARE_SETTINGS)
        mmu = found[HAPPY_HARE]
        if in_use(mmu):
            tools = tools_of(job.path) if job.path else ()
            settings = found[HAPPY_HARE_SETTINGS]
            result = check_gates(mmu, settings, job.filament_types, tools, stated)
        else:
            result = check(job.filament_types, link.active_spool(), stated)
            result += check_sensors(link.sensors())
        return result + contradiction(result.used, stated)
