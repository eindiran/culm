"""
The `culm` command: status, storage, camera, print jobs and the watcher for a Bambu Lab
printer on the LAN.

Each command prints lines for a person, or one JSON document with `--json`. The exit
status is 0 on success, 1 when the printer or a check says no, and 2 for a command line
that cannot be read. `print` starts a job only with `--user-approved`:
epistem/print-approval-each-print.md.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import logging
import math
import os
import signal
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

from culm.camera import Camera, stream_of
from culm.config import DEFAULT_CONFIG_FILE, Config, load_config
from culm.connection import (
    DEFAULT_TIMEOUT_S,
    PrinterError,
    build_tls_context,
    read_access_code,
)
from culm.job import (
    Limits,
    PrintJob,
    job_problems,
    printer_problems,
    project_file_request,
    read_job,
    slice_problems,
)
from culm.notify import NotifyError, Ntfy, read_topic
from culm.session import PrinterSession
from culm.slicer import (
    KINDS,
    SLICE_TIMEOUT_S,
    SLICED_SUFFIX,
    flatten,
    preset_names,
    slice_model,
)
from culm.status import IDLE_STATES, as_document, layers, summarize, summary
from culm.storage import Storage, check_name
from culm.watcher import EventLog, Watcher
from culm.watcher import Settings as WatcherSettings

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

HOST_VARIABLE = "CULM_HOST"
_DESCRIPTION = """\
Drive a Bambu Lab printer on the LAN: slice a model, check the sliced file against the
printer, start and follow the print, and look at the bed through the camera.
"""
_EPILOG = """\
A print, from a model to the finished part:
  culm slice part.stl
  culm check part.gcode.3mf
  culm snapshot bed.jpg
  culm print part.gcode.3mf --user-approved
  culm watch --minutes 90

Every command takes --json and then prints one JSON document. The exit status is 0 on
success, 1 when the printer or a check says no, and 2 for a command line it cannot read.
"""
# Status fields whose changes `watch` prints.
_WATCHED = ("gcode_state", "stg_cur", "layer_num", "print_error")
# The `stg_cur` of a printer that is in no stage of a job. An idle H2S reports -1.
_NO_STAGE = 255
# The most any number on the command line may be. A wait of more seconds than a clock
# can count raises OverflowError.
_MOST = 1_000_000


@dataclass(frozen=True)
class Target:
    """
    The printer a command talks to, and the settings that apply to it.
    """

    host: str
    access_code: str = field(repr=False)
    ca_file: Path
    timeout_s: float
    limits: Limits
    watcher: WatcherSettings = field(default_factory=WatcherSettings)

    def session(self) -> PrinterSession:
        """
        Open an MQTT session with the printer.
        """
        return PrinterSession(self.host, self.access_code, self.ca_file, timeout_s=self.timeout_s)

    def storage(self) -> Storage:
        """
        Open an FTPS session with the printer's storage.
        """
        return Storage(self.host, self.access_code, self.ca_file, timeout_s=self.timeout_s)

    def camera(self) -> Camera:
        """
        The printer's camera, with the timeout bounding one snapshot.
        """
        return Camera(self.host, self.access_code, timeout_s=self.timeout_s)


@dataclass
class Result:
    """
    What a command reports: its exit status, its JSON document and its text lines.
    """

    code: int
    document: dict[str, object]
    lines: list[str] = field(default_factory=list)


def _accepted(reply: Mapping[str, object] | None) -> bool:
    return reply is not None and str(reply.get("result", "")).upper() == "SUCCESS"


def _describe(reply: Mapping[str, object] | None) -> str:
    if reply is None:
        return "the printer did not reply"
    shown = [f"{key}={reply[key]}" for key in ("result", "reason", "err_code") if key in reply]
    return ", ".join(shown) or "the printer's reply has no result"


def _job_document(path: Path, job: PrintJob) -> dict[str, object]:
    return {
        "file": path.name,
        "plate": job.plate,
        "printer_model": job.printer_model,
        "nozzle_diameter": job.settings.get("nozzle_diameter"),
        "bed_type": job.bed_type,
        "filament_types": list(job.filament_types),
        "print_minutes": None if job.print_seconds is None else round(job.print_seconds / 60),
        "filament_grams": job.filament_grams,
    }


def _job_lines(document: Mapping[str, object]) -> list[str]:
    return [
        f"{key.replace('_', ' ')}: {', '.join(value) if isinstance(value, list) else value}"
        for key, value in document.items()
    ]


def status(_args: argparse.Namespace, target: Target) -> Result:
    """
    Report the printer's firmware, state and whether it can take a job.
    """
    with target.session() as session:
        state = session.wait_for_state()
        problems = printer_problems(state)
        document = {
            **as_document(session.serial, state),
            "summary": summary(state),
            "problems": problems,
        }
        readiness = [f"not ready: {p}" for p in problems] or ["ready for a job"]
        lines = [*summarize(state), *readiness]
    return Result(0, document, lines)


def files(args: argparse.Namespace, target: Target) -> Result:
    """
    List the files in the printer's storage, or delete one.
    """
    with target.storage() as storage:
        if args.delete is not None:
            storage.delete(args.delete)
            return Result(0, {"deleted": args.delete}, [f"deleted {args.delete}"])
        found = storage.files()
    document: dict[str, object] = {"files": [{"name": f.name, "bytes": f.size} for f in found]}
    return Result(0, document, [f"{f.size:>10}  {f.name}" for f in found] or ["no files"])


def _check(args: argparse.Namespace, session: PrinterSession, limits: Limits) -> Result:
    job = read_job(args.file, args.plate)
    state = session.wait_for_state()
    problems = [*printer_problems(state), *job_problems(job, state, limits)]
    job_document = _job_document(args.file, job)
    lines = [*_job_lines(job_document), *(f"problem: {p}" for p in problems)]
    return Result(1 if problems else 0, {"job": job_document, "problems": problems}, lines)


def check(args: argparse.Namespace, target: Target) -> Result:
    """
    Say whether the printer could start a sliced file now, without touching it.
    """
    with target.session() as session:
        result = _check(args, session, target.limits)
    if not result.code:
        result.lines.append("no problems found")
    return result


def start(args: argparse.Namespace, target: Target) -> Result:
    """
    Check a sliced file, upload it and start printing it.
    """
    name = check_name(args.name or args.file.name)
    if not name.endswith(SLICED_SUFFIX):
        raise PrinterError(f"{name} is not a sliced file: its name must end in {SLICED_SUFFIX}")
    with target.session() as session:
        result = _check(args, session, target.limits)
        if result.code:
            result.document.update(started=False)
            result.lines.append("not started")
            return result
        if not args.user_approved:
            result.code = 1
            result.document.update(started=False, approval_missing=True)
            result.lines.append(
                "not started: pass --user-approved once the user has approved this print"
            )
            return result
        with target.storage() as storage:
            storage.upload(args.file, name)
        request = project_file_request(name, args.plate)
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
        ours = began and running == request["subtask_name"]
        started = accepted or (reply is None and ours)
        outcome = _describe(reply)
        if reply is None and ours:
            outcome += f", and its state is now {gcode_state}"
        elif reply is None and began:
            outcome += f", and it is working on another job, {running}"
        elif accepted and not began:
            outcome += f", and it has not left the state {gcode_state} yet"
        result.document.update(
            started=started,
            reply=dict(reply or {}),
            uploaded_as=name,
            job=request["subtask_name"],
            gcode_state=gcode_state,
        )
        result.lines.append(f"uploaded as {name}")
        result.lines.append(f"{'started' if started else 'not started'}: {outcome}")
        result.code = 0 if started else 1
    return result


def _progress(fields: Mapping[str, object]) -> str:
    """
    Where the job is, as one line for a person.
    """
    state = fields.get("gcode_state")
    stage, error = fields.get("stg_cur"), fields.get("print_error")
    details = []
    if isinstance(stage, int) and 0 <= stage < _NO_STAGE:
        details.append(f"stage {stage}")
    if layer := layers(fields):
        details.append(layer)
    if fields.get("mc_percent") is not None:
        details.append(f"{fields['mc_percent']}%")
    if state not in IDLE_STATES and fields.get("mc_remaining_time") is not None:
        details.append(f"{fields['mc_remaining_time']} min left")
    if isinstance(error, int) and error:
        details.append(f"print error {error:08X}")
    return f"{time.strftime('%H:%M:%S')}  {state}  {', '.join(details)}".rstrip()


def watch(args: argparse.Namespace, target: Target) -> Result:
    """
    Follow the current job until the printer is idle again or time runs out.

    With `--job` the printer counts as done only when it is idle and its job has that
    name, so a watch that starts before the printer has begun the job waits for it. The
    name is all it has to go by: when the job before had the same name and the printer
    has not begun, the watch takes that job's end for this one's.
    """
    changes: list[dict[str, object]] = []
    deadline = time.monotonic() + args.minutes * 60
    with target.session() as session:
        fields = session.wait_for_state().status

        def watched() -> tuple[object, ...]:
            return tuple(fields.get(key) for key in _WATCHED)

        def done() -> bool:
            named = args.job is None or fields.get("subtask_name") == args.job
            return named and fields.get("gcode_state") in IDLE_STATES

        seen = None
        while True:
            # The wait below also ends when the time is up, with nothing changed.
            if watched() != seen:
                seen = watched()
                now = datetime.now(UTC).isoformat(timespec="seconds")
                changes.append({"time": now, **dict(zip(_WATCHED, seen, strict=True))})
                if not args.json:
                    print(_progress(fields), flush=True)
            remaining = deadline - time.monotonic()
            if done() or remaining <= 0:
                break
            session.wait(lambda seen=seen: watched() != seen, remaining)
        final, name = fields.get("gcode_state"), fields.get("subtask_name")
        finished = done()
        followed = ("mc_percent", "mc_remaining_time", "layer_num", "total_layer_num")
        document = {
            "gcode_state": final,
            "timed_out": not finished,
            **{key: fields.get(key) for key in followed},
            "print_error": fields.get("print_error"),
            "subtask_name": name,
            "changes": changes,
        }
    if final not in IDLE_STATES:
        ending = f"still {final} after {args.minutes:g} minutes"
    elif not finished:
        ending = f"the printer has not begun {args.job}: its last job is {name}"
    elif len(changes) == 1:
        ending = f"the printer is idle: its last job ended in {final}"
    else:
        ending = f"the job ended in {final}"
    # The lines of the changes were printed as they came.
    return Result(0 if finished and final == "FINISH" else 1, document, [ending])


def _job_control(name: str) -> Callable[[argparse.Namespace, Target], Result]:
    def run(_args: argparse.Namespace, target: Target) -> Result:
        with target.session() as session:
            session.wait_for_state()
            reply = session.command("print", name, param="")
        code = 0 if _accepted(reply) else 1
        return Result(code, {"command": name, "reply": dict(reply or {})}, [_describe(reply)])

    return run


def snapshot(args: argparse.Namespace, target: Target) -> Result:
    """
    Save one frame from the printer's camera as an image.
    """
    with target.session() as session:
        stream = stream_of(session.wait_for_state().status)
    output = args.output or Path(time.strftime("snapshot-%Y%m%d-%H%M%S.jpg"))
    size = target.camera().snapshot(stream, output)
    document: dict[str, object] = {"image": str(output.absolute()), "bytes": size}
    return Result(0, document, [f"saved {output} ({size} bytes)"])


def _event_lines(events: Sequence[Mapping[str, object]], log: EventLog) -> list[str]:
    return [
        " ".join(str(event[key]) for key in ("time", "kind", "job") if event.get(key))
        for event in events
    ] or [f"no events in {log.file}"]


def watcher_command(args: argparse.Namespace, target: Target) -> Result:
    """
    Follow the printer until interrupted: log its events and notify the user.
    """
    settings = target.watcher
    # Read here so that a watcher with a certificate file it cannot use ends at once. In
    # the loop that is one more printer that cannot be reached, tried again for good.
    build_tls_context(target.ca_file)
    try:
        topic = read_topic(settings.ntfy_topic_file.expanduser())
        notifier = Ntfy(topic, settings.ntfy_server) if topic else None
        if args.test_notification:
            if notifier is None:
                raise PrinterError(f"no ntfy topic: put one in {settings.ntfy_topic_file}")
            notifier.send("culm watcher test", "Notifications from the watcher arrive here.")
            return Result(0, {"sent": True}, ["sent a test notification"])
    except NotifyError as e:
        raise PrinterError(str(e)) from e
    # The events are logged as they happen, which a long run needs to show.
    logging.getLogger("culm").setLevel(min(logging.INFO, logging.getLogger().level))
    if notifier is None:
        logging.getLogger(__name__).warning(
            "no ntfy topic in %s: events are logged and not sent", settings.ntfy_topic_file
        )
    log = EventLog(settings.data_dir.expanduser())
    logging.getLogger(__name__).info(
        "following the printer at %s; notifications are %s",
        target.host,
        "off" if notifier is None else "on",
    )
    before = len(log.read())
    deadline = None if args.minutes is None else time.monotonic() + args.minutes * 60
    asked_to_stop = threading.Event()
    if threading.current_thread() is threading.main_thread():
        # `docker stop` sends SIGTERM. The loop ends when it next looks, so the event it
        # is handling is still logged and sent.
        signal.signal(signal.SIGTERM, lambda _signal, _frame: asked_to_stop.set())
    # Ctrl-C is how a run without --minutes ends at a terminal.
    with contextlib.suppress(KeyboardInterrupt):
        Watcher(target, log, notifier, settings).run(
            lambda: (
                asked_to_stop.is_set() or (deadline is not None and time.monotonic() >= deadline)
            )
        )
    events = log.read()[before:]
    lines = _event_lines(events, log) if events else ["no events while the watcher ran"]
    return Result(0, {"events": events, "log": str(log.file)}, lines)


def events_command(args: argparse.Namespace, config: Config) -> Result:
    """
    Print the last events of the watcher's log on this machine.
    """
    log = EventLog(config.watcher.data_dir.expanduser())
    events = log.read(args.limit)
    return Result(0, {"events": events, "log": str(log.file)}, _event_lines(events, log))


def slice_command(args: argparse.Namespace, config: Config) -> Result:
    """
    Slice a model with Bambu Studio and check the sliced file.
    """
    if args.model.suffix.lower() in (".step", ".stp"):
        raise PrinterError("Bambu Studio's command line reads no STEP files: export an STL")
    chosen = {
        key: value
        for key in ("machine", "process", "filament", "bed_type")
        if (value := getattr(args, key))
    }
    settings = dataclasses.replace(config.slicer, **chosen)
    output = args.output or args.model.with_name(f"{args.model.stem}{SLICED_SUFFIX}")
    report = slice_model(args.model, output, settings, args.slice_timeout)
    job = read_job(output)
    problems = slice_problems(job)
    presets = {kind: report.presets.name(kind) for kind in KINDS}
    job_document = _job_document(output, job)
    document: dict[str, object] = {
        "output": str(output),
        "job": job_document,
        "presets": presets,
        "changes": {kind: dict(changed) for kind, changed in report.presets.changes.items()},
        "warnings": list(report.warnings),
        "problems": problems,
    }
    lines = [
        f"sliced file: {output}",
        *(f"{kind} preset: {name}" for kind, name in presets.items()),
        *(
            f"{kind} preset changes: "
            f"{', '.join(f'{key}={value}' for key, value in changed.items()) or 'nothing'}"
            for kind, changed in report.presets.changes.items()
        ),
        *_job_lines(job_document)[1:],
        *(f"warning: {w}" for w in report.warnings),
        *(f"problem: {p}" for p in problems),
    ]
    return Result(1 if problems else 0, document, lines)


def presets_command(args: argparse.Namespace, config: Config) -> Result:
    """
    List the presets Bambu Studio ships, optionally only those for one printer preset.
    """
    profiles, saved = config.slicer.profiles, config.slicer.saved_presets
    names = preset_names(profiles, args.kind, saved)
    shipped = set(preset_names(profiles, args.kind))
    if args.machine and args.machine not in preset_names(profiles, "machine", saved):
        raise PrinterError(
            f"Bambu Studio has no printer preset named {args.machine!r} "
            "(culm presets machine lists them)"
        )
    if args.machine and args.kind != "machine":
        names = [
            name
            for name in names
            if args.machine
            in _as_list(flatten(profiles, args.kind, name, saved).get("compatible_printers"))
        ]
    own = [name for name in names if name not in shipped]
    lines = [f"{name} (saved in Bambu Studio)" if name in own else name for name in names]
    return Result(0, {"presets": names, "saved": own}, lines or ["no presets"])


def _as_list(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def serve_mcp(args: argparse.Namespace, _config: Config) -> Result:
    """
    Serve the commands as MCP tools on stdin and stdout until the client disconnects.
    """
    try:
        # Imported here: the module needs the optional mcp package, and it imports this one.
        from culm import mcp_server  # noqa: PLC0415
    except ImportError as e:
        raise PrinterError(f"culm mcp needs the mcp extra (pip install -e '.[mcp]'): {e}") from e
    common = [f"--config={args.config}", f"--timeout={args.timeout}"]
    if args.host:
        common.append(f"--host={args.host}")
    mcp_server.serve(common)
    return Result(0, {})


class UsageError(PrinterError):
    """
    A command line that cannot be read.
    """

    def __init__(self, message: str, usage: str) -> None:
        """
        `usage`: the usage lines of the command that the command line names.
        """
        super().__init__(message)
        self.usage = usage


class _RaisingParser(argparse.ArgumentParser):
    """
    A parser that reports a bad argument as a UsageError and does not exit.
    """

    def error(self, message: str) -> NoReturn:
        raise UsageError(f"{self.prog}: {message}", self.format_usage())


def _number[N: (int, float)](kind: type[N], minimum: float, unit: str = "") -> Callable[[str], N]:
    """
    An argparse type: a number from `minimum` to `_MOST`, of `unit` if one is given.
    """
    of_unit = f" of {unit}" if unit else ""

    def parse(text: str) -> N:
        try:
            value = kind(text)
        except ValueError:
            value = None
        if value is None or not math.isfinite(value):
            raise argparse.ArgumentTypeError(f"{text!r} is not a number{of_unit}")
        if value < minimum:
            raise argparse.ArgumentTypeError(f"{text} is below {minimum:g}")
        if value > _MOST:
            raise argparse.ArgumentTypeError(f"{text} is above {_MOST:g}")
        return value

    return parse


def _common(*, printer: bool) -> argparse.ArgumentParser:
    """
    The options every command takes. Those for reaching the printer are left out of the
    help of a command that does not talk to it.
    """
    hidden = None if printer else argparse.SUPPRESS
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--json", action="store_true", help="print one JSON document in place of the text"
    )
    common.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_FILE,
        metavar="FILE",
        help="settings file (default: %(default)s)",
    )
    common.add_argument(
        "--host",
        help=hidden or f"printer address (default: ${HOST_VARIABLE}, then host in the config)",
    )
    common.add_argument(
        "--timeout",
        type=_number(float, 0.1, "seconds"),
        default=DEFAULT_TIMEOUT_S,
        metavar="SECONDS",
        help=hidden or "how long to wait for each answer of the printer (default: %(default)g)",
    )
    common.add_argument("-v", "--verbose", action="store_true", help="log debug messages")
    return common


def _parser(
    parser_class: type[argparse.ArgumentParser] = argparse.ArgumentParser,
) -> argparse.ArgumentParser:
    # The parsers of the commands are of the same class as this one.
    # An option is taken only by its whole name: argparse would otherwise read --user as
    # --user-approved, and main looks for --json in the command line by name.
    parser = parser_class(
        prog="culm",
        description=_DESCRIPTION,
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"culm {version('culm')}")
    commands = parser.add_subparsers(
        dest="command", required=True, title="commands", metavar="COMMAND"
    )

    def add(
        name: str, run: Callable[..., Result], summary: str, *, local: bool = False
    ) -> argparse.ArgumentParser:
        # `mcp` runs without a printer and hands these options to the commands it serves.
        parents = [_common(printer=not local or name == "mcp")]
        sub = commands.add_parser(
            name, parents=parents, help=summary, description=summary, allow_abbrev=False
        )
        sub.set_defaults(run=run, local=local)
        return sub

    slice_parser = add("slice", slice_command, "Slice a model with Bambu Studio.", local=True)
    slice_parser.add_argument("model", type=Path, help="an STL or 3MF model")
    slice_parser.add_argument(
        "--output", type=Path, metavar="FILE", help=f"default: MODEL{SLICED_SUFFIX} beside it"
    )
    slice_parser.add_argument(
        "--machine", metavar="PRESET", help="printer preset (default: slicer.machine in the config)"
    )
    slice_parser.add_argument(
        "--process",
        metavar="PRESET",
        help="process preset: a name that presets lists, or the path of a preset .json file "
        "that holds what differs from the preset it inherits (default: the printer preset's)",
    )
    slice_parser.add_argument(
        "--filament",
        metavar="PRESET",
        help="filament preset, named like --process (default: the printer preset's)",
    )
    slice_parser.add_argument(
        "--bed-type", metavar="PLATE", help="build plate (default: the printer model's)"
    )
    slice_parser.add_argument(
        "--slice-timeout",
        type=_number(float, 1, "seconds"),
        default=SLICE_TIMEOUT_S,
        metavar="SECONDS",
        help="how long Bambu Studio may take (default: %(default)g)",
    )
    presets_parser = add(
        "presets",
        presets_command,
        "List the presets Bambu Studio ships and the ones saved in it.",
        local=True,
    )
    presets_parser.add_argument("kind", choices=KINDS, help="which presets to list")
    presets_parser.add_argument(
        "--machine", metavar="PRESET", help="only presets for this printer preset"
    )

    add("status", status, "Report the printer's state, job and readiness.")
    check_parser = add("check", check, "Say whether the printer could start a sliced file now.")
    print_parser = add("print", start, "Check a sliced file, upload it and start printing it.")
    for job_parser in (check_parser, print_parser):
        job_parser.add_argument("file", type=Path, help=f"a sliced {SLICED_SUFFIX} file")
        job_parser.add_argument(
            "--plate",
            type=_number(int, 1),
            default=1,
            metavar="N",
            help="plate of the file (default: %(default)s)",
        )
    print_parser.add_argument(
        "--name", help=f"file name on the printer, ending in {SLICED_SUFFIX} (default: FILE's)"
    )
    print_parser.add_argument(
        "--user-approved",
        action="store_true",
        help="the user approved this print in the session; without it nothing is started",
    )
    watch_parser = add("watch", watch, "Follow the current job until the printer is idle.")
    watch_parser.add_argument(
        "--minutes",
        type=_number(float, 0, "minutes"),
        default=30.0,
        help="how long to follow at most (default: %(default)g)",
    )
    watch_parser.add_argument(
        "--job",
        metavar="NAME",
        help="wait for the job of this name, as print gives it, and follow that one; "
        "a job printed again under one name is not told from the time before",
    )
    for name in ("pause", "resume", "stop"):
        add(name, _job_control(name), f"Send {name} for the current job.")
    snapshot_parser = add("snapshot", snapshot, "Save one frame from the printer's camera.")
    snapshot_parser.add_argument(
        "output",
        type=Path,
        nargs="?",
        metavar="IMAGE",
        help="a .jpg or .png file, replaced if it exists (default: snapshot-DATE-TIME.jpg here)",
    )
    files_parser = add("files", files, "List the files on the printer's USB drive.")
    files_parser.add_argument("--delete", metavar="NAME", help="delete this file instead")

    watcher_parser = add(
        "watcher", watcher_command, "Follow the printer: log its events and notify the user."
    )
    watcher_parser.add_argument(
        "--minutes",
        type=_number(float, 0, "minutes"),
        help="stop after this long (default: run until interrupted)",
    )
    watcher_parser.add_argument(
        "--test-notification", action="store_true", help="send one notification and exit"
    )
    events_parser = add(
        "events", events_command, "Print the last events of the watcher's log.", local=True
    )
    events_parser.add_argument(
        "--limit",
        type=_number(int, 0),
        default=20,
        metavar="N",
        help="how many events, the newest last (default: %(default)s)",
    )
    add("mcp", serve_mcp, "Serve the commands as MCP tools over stdio.", local=True)
    return parser


def _target(args: argparse.Namespace, config: Config) -> Target:
    host = args.host or os.environ.get(HOST_VARIABLE) or config.host
    if not host:
        raise PrinterError(
            f"no printer address: pass --host, set ${HOST_VARIABLE}, or set host in {args.config}"
        )
    return Target(
        host=host,
        access_code=read_access_code(config.access_code_file.expanduser()),
        ca_file=config.ca_file.expanduser(),
        timeout_s=args.timeout,
        limits=config.limits,
        watcher=config.watcher,
    )


def _dispatch(args: argparse.Namespace) -> Result:
    config = load_config(args.config.expanduser())
    # A local command needs no printer, so no address and no access code.
    return args.run(args, config if args.local else _target(args, config))


def run(argv: Sequence[str]) -> Result:
    """
    Run one command line, given without the program name, and return what it reports.

    Raises PrinterError when the command cannot run, and its subclass UsageError for a
    command line that cannot be read.
    """
    return _dispatch(_parser(_RaisingParser).parse_args(argv))


def main(argv: Sequence[str] | None = None) -> int:
    """
    Run one command. Returns its exit status.
    """
    arguments = sys.argv[1:] if argv is None else list(argv)
    as_json = "--json" in arguments
    try:
        args = _parser(_RaisingParser).parse_args(arguments)
        logging.basicConfig(
            level=logging.DEBUG if args.verbose else logging.WARNING,
            format="%(levelname)s: %(message)s",
        )
        result = _dispatch(args)
    except PrinterError as e:
        if as_json:
            print(json.dumps({"error": str(e)}))
        elif isinstance(e, UsageError):
            sys.stderr.write(e.usage)
        print(f"error: {e}", file=sys.stderr)
        return 2 if isinstance(e, UsageError) else 1
    except KeyboardInterrupt:
        # The exit status a shell gives a command that Ctrl-C ended.
        return 130
    if as_json:
        print(json.dumps(result.document, indent=2, sort_keys=True))
    elif result.lines:
        print("\n".join(result.lines))
    return result.code


if __name__ == "__main__":
    sys.exit(main())
