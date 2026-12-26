"""
The `culm` command: status, storage, camera, print jobs and the watcher for a printer on
the LAN, through the backend of that printer (`culm.backends`).

Each command prints lines for a person, or one JSON document with `--json`; `_EPILOG`
gives the exit statuses. `print` starts a job only with `--user-approved`.
"""

from __future__ import annotations

import argparse
import contextlib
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

from culm.backends import BACKENDS
from culm.backends.base import DEFAULT_TIMEOUT_S, JobState, Limits, Link
from culm.config import (
    DEFAULT_CONFIG_FILE,
    MAIN,
    Config,
    PrinterEntry,
    add_printer,
    load_config,
)
from culm.errors import PrinterError
from culm.filament import base_material
from culm.notify import NotifyError, Ntfy, read_topic
from culm.presets import KINDS, SLICE_TIMEOUT_S, SLICERS
from culm.text import write_utf8
from culm.watcher import EventLog, Watcher
from culm.watcher import Settings as WatcherSettings

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from culm.backends.base import Job, Printer, Reply, Status

HOST_VARIABLE = "CULM_HOST"
PRINTER_VARIABLE = "CULM_PRINTER"
_DESCRIPTION = """\
Drive a 3D printer on the LAN, a Bambu Lab printer, a Klipper printer behind Moonraker or
a RepRapFirmware or a Prusa printer: check a sliced file against the printer, start and follow the
print, and look at the bed through the camera. It also slices the model, with Bambu Studio,
OrcaSlicer or PrusaSlicer.
"""
_EPILOG = """\
A print, from a model to the finished part:
  culm slice part.stl --filament 'Bambu PETG Basic @BBL H2S'
  culm check part.gcode.3mf
  culm snapshot bed.jpg
  culm print part.gcode.3mf --user-approved
  culm watch --minutes 90

Every command takes --json and then prints one JSON document. The exit status is 0 on
success, 1 when the printer or a check says no, 2 for a command line it cannot read, and 3
when the time of a watch ran out before the job ended, or that of a pause before its layer.
"""
# The exit status of a watch or a pause whose time ran out, and the time without --minutes.
_TIMED_OUT = 3
_WATCH_MINUTES = 30.0
# How long a watch takes a printer that reports no change at its word, in seconds.
_QUIET_S = 60.0
# The signals that ask a watcher to stop. Only Windows has SIGBREAK, which Ctrl-Break and
# a process that sends CTRL_BREAK_EVENT raise there, where SIGTERM never arrives.
_STOP_SIGNALS = tuple(
    getattr(signal, name) for name in ("SIGTERM", "SIGBREAK") if hasattr(signal, name)
)
# The most any number on the command line may be. A wait of more seconds than a clock
# can count raises OverflowError.
_MOST = 1_000_000


@dataclass(frozen=True)
class Target:
    """
    The printer a command talks to, and the settings that apply to it.
    """

    printer: Printer
    limits: Limits = field(default_factory=Limits)
    watcher: WatcherSettings = field(default_factory=WatcherSettings)


@dataclass
class Result:
    """
    What a command reports: its exit status, its JSON document and its text lines.
    """

    code: int
    document: dict[str, object]
    lines: list[str] = field(default_factory=list)


def _job_document(path: Path, job: Job) -> dict[str, object]:
    return {
        "file": path.name,
        "plate": job.plate,
        "printer_model": job.printer_model,
        "nozzle_diameter": job.nozzle_diameter,
        "bed_type": job.bed_type,
        "filament_types": list(job.filament_types),
        "nozzle_temperature": job.nozzle_temperature,
        "bed_temperature": job.bed_temperature,
        "print_minutes": None if job.print_seconds is None else round(job.print_seconds / 60),
        "filament_grams": job.filament_grams,
    }


def _job_lines(document: Mapping[str, object]) -> list[str]:
    """
    A line for each thing the sliced file states.
    """
    return [
        f"{key.replace('_', ' ')}: {', '.join(value) if isinstance(value, list) else value}"
        for key, value in document.items()
        if value not in (None, [])
    ]


def status(_args: argparse.Namespace, target: Target) -> Result:
    """
    Report the printer's firmware, state and whether it can take a job.
    """
    printer = target.printer
    with printer.link() as link:
        current, problems = link.status, link.problems()
        filaments = link.filaments()
        document = {
            **link.report(),
            "printer": printer.name,
            "backend": printer.backend,
            "summary": current.summary(),
            "filaments": [filament.document() for filament in filaments],
            "problems": problems,
        }
    held = [filament.line() for filament in filaments]
    readiness = [f"not ready: {p}" for p in problems] or ["ready for a job"]
    return Result(0, document, [*current.lines(), *held, *readiness])


def files(args: argparse.Namespace, target: Target) -> Result:
    """
    List the files in the printer's storage, or delete one.
    """
    if args.delete is not None:
        target.printer.delete(args.delete)
        return Result(0, {"deleted": args.delete}, [f"deleted {args.delete}"])
    found = target.printer.files()
    document: dict[str, object] = {"files": [{"name": f.name, "bytes": f.size} for f in found]}
    return Result(0, document, [f"{f.size:>10}  {f.name}" for f in found] or ["no files"])


def _check(args: argparse.Namespace, job: Job, link: Link, target: Target) -> Result:
    printer = target.printer
    filament = printer.check_filament(job, link, args.loaded_filament)
    problems = [
        *link.problems(),
        *printer.job_problems(job, link, target.limits),
        *filament.problems,
    ]
    warnings = [*filament.warnings, *printer.job_warnings(job, link)]
    job_document = _job_document(args.file, job)
    document: dict[str, object] = {
        "job": job_document,
        "filaments": [used.document() for used in filament.used],
        "warnings": warnings,
        "problems": problems,
    }
    lines = [
        *_job_lines(job_document),
        *(f"prints with: {used.statement()}" for used in filament.used if used.material),
        *(f"warning: {w}" for w in warnings),
        *(f"problem: {p}" for p in problems),
    ]
    return Result(1 if problems else 0, document, lines)


def check(args: argparse.Namespace, target: Target) -> Result:
    """
    Say whether the printer could start a sliced file now, without touching it.
    """
    job = target.printer.read_job(args.file, args.plate)
    with target.printer.link() as link:
        result = _check(args, job, link, target)
    if not result.code:
        result.lines.append("no problems found")
    return result


def start(args: argparse.Namespace, target: Target) -> Result:
    """
    Check a sliced file, upload it and start printing it.
    """
    printer = target.printer
    name = printer.upload_name(args.name or args.file.name)
    job = printer.read_job(args.file, args.plate)
    with printer.link() as link:
        result = _check(args, job, link, target)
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
        printer.upload(args.file, name)
        try:
            started = link.start(name, job)
        except PrinterError as e:
            raise PrinterError(
                f"{e}. The print may have started: look at the printer's status before "
                "printing it again"
            ) from e
        current = link.status
        result.document.update(
            started=started.accepted,
            reply=dict(started.raw),
            uploaded_as=name,
            job=started.job,
            state=current.state,
            printer_state=current.printer_state,
        )
        result.lines.append(f"uploaded as {name}")
        result.lines.append(f"{'started' if started.accepted else 'not started'}: {started.detail}")
        result.code = 0 if started.accepted else 1
    return result


def _watched(status: Status) -> dict[str, object]:
    """
    The part of a status whose changes `watch` prints.
    """
    return {
        "state": status.state,
        "stage": status.stage,
        "layer": status.layer,
        "print_error": status.print_error or None,
    }


def _progress(status: Status) -> str:
    """
    Where the job is, as one line for a person.
    """
    details = [status.stage, status.layer_text]
    if status.percent is not None:
        details.append(f"{status.percent:g}%")
    if not status.idle and status.minutes_left is not None:
        details.append(f"{status.minutes_left:g} min left")
    if status.print_error:
        details.append(f"print error {status.print_error}")
    shown = ", ".join(detail for detail in details if detail)
    return f"{time.strftime('%H:%M:%S')}  {status.printer_state}  {shown}".rstrip()


def watch(args: argparse.Namespace, target: Target) -> Result:
    """
    Follow the current job until the printer is idle again or time runs out.

    With `--job` the printer counts as done only when it is idle and its job has that
    name, so a watch that starts before the job waits for it. An earlier job of the
    same name is taken for it. Raises `PrinterError` when the printer stops answering.
    """
    changes: list[dict[str, object]] = []
    deadline = time.monotonic() + args.minutes * 60
    with target.printer.link() as link:

        def done() -> bool:
            current = link.status
            named = args.job is None or current.job == args.job
            return named and current.idle

        seen = None
        while True:
            # The wait below also ends when the time is up, with nothing changed.
            if _watched(link.status) != seen:
                seen = _watched(link.status)
                now = datetime.now(UTC).isoformat(timespec="seconds")
                changes.append({"time": now, **seen})
                if not args.json:
                    print(_progress(link.status), flush=True)
            remaining = deadline - time.monotonic()
            if done() or remaining <= 0:
                break
            quiet_s = min(remaining, _QUIET_S)
            changed = link.wait(lambda seen=seen: _watched(link.status) != seen, quiet_s)
            # A link that only listens does not notice that the printer is gone.
            if not changed and quiet_s < remaining and not link.refresh():
                raise PrinterError("the printer stopped answering")
        final, finished = link.status, done()
    document = {
        "state": final.state,
        "printer_state": final.printer_state,
        "timed_out": not finished,
        "percent": final.percent,
        "minutes_left": final.minutes_left,
        "layer": final.layer,
        "layers": final.layers,
        "print_error": final.print_error or None,
        "job": final.job,
        "changes": changes,
    }
    if not final.idle:
        ending = f"still {final.printer_state} after {args.minutes:g} minutes"
    elif not finished:
        ending = f"the printer has not begun {args.job}: its last job is {final.job}"
    elif len(changes) == 1:
        ending = f"the printer is idle: its last job ended in {final.printer_state}"
    else:
        ending = f"the job ended in {final.printer_state}"
    code = 0 if final.state is JobState.FINISHED else 1
    # The lines of the changes were printed as they came.
    return Result(code if finished else _TIMED_OUT, document, [ending])


# The method of the printer's link that each of these commands calls.
_CONTROLS: dict[str, Callable[[Link], Reply]] = {
    "pause": lambda link: link.pause(),
    "resume": lambda link: link.resume(),
    "stop": lambda link: link.stop(),
    "home": lambda link: link.home(),
    "level": lambda link: link.level(),
}


def _control(name: str) -> Callable[[argparse.Namespace, Target], Result]:
    def run(_args: argparse.Namespace, target: Target) -> Result:
        with target.printer.link() as link:
            reply = _CONTROLS[name](link)
        document = {"command": name, "reply": dict(reply.raw)}
        return Result(0 if reply.accepted else 1, document, [reply.detail])

    return run


def pause(args: argparse.Namespace, target: Target) -> Result:
    """
    Pause the current job, with `--after-layer` once it has printed that many layers.
    """
    if args.after_layer is None:
        if args.job is not None or args.minutes is not None:
            raise PrinterError("--job and --minutes go with --after-layer")
        return _control("pause")(args, target)
    layer = args.after_layer
    minutes = _WATCH_MINUTES if args.minutes is None else args.minutes
    with target.printer.link() as link:

        def named() -> bool:
            return args.job is None or link.status.job == args.job

        def ended() -> bool:
            return named() and link.status.idle

        in_time = link.wait(lambda: ended() or (named() and link.layer_done(layer)), minutes * 60)
        over = ended()
        reply = link.pause() if in_time and not over else None
        final = link.status
    document = {
        "command": "pause",
        "after_layer": layer,
        "job": final.job,
        "timed_out": not in_time,
        "paused": reply is not None and reply.accepted,
        "reply": dict(reply.raw) if reply else {},
    }
    if not in_time:
        line = f"not paused: layer {layer} was not finished after {minutes:g} minutes"
        return Result(_TIMED_OUT, document, [line])
    if reply is None:
        line = f"not paused: the printer is idle, its last job ended in {final.printer_state}"
        return Result(1, document, [line])
    if not reply.accepted:
        return Result(1, document, [reply.detail])
    return Result(0, document, [f"paused after layer {layer}"])


def snapshot(args: argparse.Namespace, target: Target) -> Result:
    """
    Save one frame from the printer's camera as an image.
    """
    output = args.output or Path(time.strftime("snapshot-%Y%m%d-%H%M%S.jpg"))
    with target.printer.link() as link:
        size = link.snapshot(output)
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
    # Checked here so that a setting no retry gets past ends the watcher at once. The loop
    # would retry it forever as a printer that cannot be reached.
    printer = target.printer
    printer.preflight()
    # INFO, so that a long run shows each event as it is logged.
    logging.getLogger("culm").setLevel(min(logging.INFO, logging.getLogger().level))
    if notifier is None:
        logging.getLogger(__name__).warning(
            "no ntfy topic in %s: events are logged and not sent", settings.ntfy_topic_file
        )
    log = EventLog(settings.data_dir.expanduser())
    logging.getLogger(__name__).info(
        "following the %s printer %s at %s; notifications are %s",
        printer.backend,
        printer.name,
        printer.host,
        "off" if notifier is None else "on",
    )
    before = len(log.read())
    deadline = None if args.minutes is None else time.monotonic() + args.minutes * 60
    asked_to_stop = threading.Event()
    if threading.current_thread() is threading.main_thread():
        # `docker stop` sends SIGTERM. The loop ends when it next looks, so the event it
        # is handling is still logged and sent.
        for stop in _STOP_SIGNALS:
            signal.signal(stop, lambda _signal, _frame: asked_to_stop.set())
    # Ctrl-C is how a run without --minutes ends at a terminal.
    with contextlib.suppress(KeyboardInterrupt):
        Watcher(printer, log, notifier, settings).run(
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


def _slicing_printer(args: argparse.Namespace, config: Config) -> Printer:
    """
    The printer to slice for. Slicing reaches no printer, so one without an address will do.
    """
    entry = _entry(args, config)
    return open_printer(entry, entry.host or "", DEFAULT_TIMEOUT_S)


def slice_command(args: argparse.Namespace, config: Config) -> Result:
    """
    Slice a model with the slicer of the printer's backend and check the sliced file.
    """
    printer = _slicing_printer(args, config)
    chosen = {
        key: value
        for key in ("machine", "process", "filament", "bed_type")
        if (value := getattr(args, key))
    }
    slicer = printer.make_slicer(config.slicer, chosen, args.slicer)
    output = args.output or args.model.with_name(f"{args.model.stem}{printer.sliced_suffix}")
    printer.upload_name(output.name)
    report = slicer.slice(args.model, output, args.slice_timeout)
    job = printer.read_job(output)
    problems = printer.slice_problems(job)
    presets = {kind: report.presets.name(kind) for kind in KINDS}
    job_document = _job_document(output, job)
    document: dict[str, object] = {
        "output": str(output),
        "slicer": slicer.name,
        "job": job_document,
        "presets": presets,
        "bed_type": report.presets.bed_type or None,
        "changes": {kind: dict(changed) for kind, changed in report.presets.changes.items()},
        "warnings": list(report.warnings),
        "problems": problems,
    }
    lines = [
        f"sliced file: {output}",
        f"slicer: {slicer.name}",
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
    List the presets the printer's slicer ships and the ones saved in it, optionally only
    those for one printer preset.
    """
    slicer = _slicing_printer(args, config).make_slicer(config.slicer, {}, args.slicer)
    listed = slicer.presets(args.kind, args.machine)
    own = [name for name in listed.names if name in listed.saved]
    lines = [f"{name} (saved in {slicer.name})" if name in own else name for name in listed.names]
    return Result(0, {"presets": list(listed.names), "saved": own}, lines or ["no presets"])


def printers_command(args: argparse.Namespace, config: Config) -> Result:
    """
    List the printers of the config and say which one a command acts on.
    """
    try:
        default = config.entry(os.environ.get(PRINTER_VARIABLE) or None).name
    except PrinterError:
        default = None
    rows: list[dict[str, object]] = [
        {
            "name": entry.name,
            "backend": entry.backend,
            "host": entry.host,
            "default": entry.name == default,
        }
        for entry in config.printers.values()
    ]
    lines = [
        f"{row['name']}  {row['backend']}  {row['host'] or 'no address'}"
        f"{'  (default)' if row['default'] else ''}"
        for row in rows
    ]
    return Result(0, {"printers": rows}, lines or [f"no printers in {args.config}"])


def add_printer_command(args: argparse.Namespace, _config: Config) -> Result:
    """
    Add a printer and its backend to the config.
    """
    own = {option.name for option in BACKENDS[args.backend].options}
    options = {}
    for backend in BACKENDS.values():
        for option in backend.options:
            value = getattr(args, option.name)
            if value is None or option.name in options:
                continue
            if option.name not in own:
                flags = ", ".join(_flag(name) for name in sorted(own)) or "none"
                raise PrinterError(
                    f"{_flag(option.name)} is not an option of a {args.backend} printer: "
                    f"its options are {flags}"
                )
            options[option.name] = value
    entry = PrinterEntry(args.name, args.backend, args.address, options)
    path = args.config.expanduser()
    add_printer(path, entry, make_default=args.default)
    document: dict[str, object] = {
        "added": entry.name,
        "backend": entry.backend,
        "host": entry.host,
        "default": args.default,
        "config": str(path),
    }
    lines = [
        f"added the {entry.backend} printer {entry.name} at {entry.host} to {path}",
        f"culm status --printer {entry.name} asks it for its status",
    ]
    return Result(0, document, lines)


def _flag(name: str) -> str:
    return f"--{name.replace('_', '-')}"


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
    if args.printer:
        common.append(f"--printer={args.printer}")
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


def _material(text: str) -> str:
    """
    An argparse type: the name of a filament material.
    """
    if base_material(text) is None:
        raise argparse.ArgumentTypeError(f"{text!r} is not a material, such as PETG")
    return text.strip()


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
        "--printer",
        metavar="NAME",
        help=hidden
        or f"printer of the config to act on (default: ${PRINTER_VARIABLE}, then the "
        "config's default_printer)",
    )
    common.add_argument(
        "--host",
        help=hidden
        or f"printer address, in place of the one in the config (the printer main: "
        f"default ${HOST_VARIABLE})",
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


def _add_printer_arguments(parser: argparse.ArgumentParser) -> None:
    """
    The arguments of `add-printer`: the printer, its backend and each backend's options.
    """
    parser.add_argument(
        "name", metavar="NAME", help="what to call the printer: --printer takes this name"
    )
    parser.add_argument(
        "address",
        metavar="HOST",
        help="IP address or hostname of the printer. A router can give the printer another "
        "address: use a hostname, or reserve the address in the router",
    )
    parser.add_argument(
        "--backend",
        required=True,
        choices=sorted(BACKENDS),
        help="what the printer runs: bambu for a Bambu Lab printer in LAN Only mode, "
        "klipper for Klipper behind Moonraker, rrf for RepRapFirmware on a Duet or similar board, "
        "prusalink for a Prusa printer with PrusaLink, such as a CORE One",
    )
    parser.add_argument(
        "--default", action="store_true", help="make this the printer a command acts on"
    )
    kinds: dict[type, Callable[[str], object]] = {int: _number(int, 1), str: str, Path: Path}
    added: set[str] = set()
    for backend in BACKENDS.values():
        for option in backend.options:
            if option.name in added:
                continue
            added.add(option.name)
            described = f"{backend.backend}: {option.help}"
            if option.kind is bool:
                parser.add_argument(
                    _flag(option.name), action="store_true", default=None, help=described
                )
            else:
                parser.add_argument(
                    _flag(option.name),
                    type=kinds[option.kind],
                    choices=option.choices or None,
                    metavar=option.name.rsplit("_", 1)[-1].upper(),
                    help=described,
                )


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

    slice_parser = add(
        "slice",
        slice_command,
        "Slice a model for the printer that --printer names.",
        local=True,
    )
    slice_parser.add_argument(
        "model", type=Path, help="an STL or 3MF model, or a STEP file for prusa"
    )
    slice_parser.add_argument(
        "--output",
        type=Path,
        metavar="FILE",
        help="default: beside the model, named MODEL.gcode.3mf or MODEL.gcode",
    )
    slice_parser.add_argument(
        "--machine", metavar="PRESET", help="printer preset (default: the config's)"
    )
    slice_parser.add_argument(
        "--process",
        metavar="PRESET",
        help="process preset: a name that presets lists, or the path of a preset .json file "
        "that holds what differs from the preset it inherits (default: the printer preset's). "
        "prusa takes only names and has no default",
    )
    slice_parser.add_argument(
        "--filament",
        metavar="PRESET",
        help="filament preset, named like --process, for the filament that is loaded "
        "(default: the config's; without one nothing is sliced)",
    )
    slice_parser.add_argument(
        "--bed-type",
        metavar="PLATE",
        help="build plate (default: the printer model's; not for prusa)",
    )
    slice_parser.add_argument(
        "--slice-timeout",
        type=_number(float, 1, "seconds"),
        default=SLICE_TIMEOUT_S,
        metavar="SECONDS",
        help="how long the slicer may take (default: %(default)g)",
    )
    presets_parser = add(
        "presets",
        presets_command,
        "List the presets that the slicer of the printer --printer names ships, and the "
        "ones saved in it.",
        local=True,
    )
    presets_parser.add_argument("kind", choices=KINDS, help="which presets to list")
    presets_parser.add_argument(
        "--machine", metavar="PRESET", help="only presets for this printer preset"
    )
    for slicing_parser in (slice_parser, presets_parser):
        slicing_parser.add_argument(
            "--slicer",
            choices=SLICERS,
            help="Bambu Studio, OrcaSlicer or PrusaSlicer. A Bambu printer takes studio or orca "
            "(default: the config's bambu_slicer, or else studio), a Klipper printer any of them, "
            "and any other printer orca or prusa (default: the slicer in its table, or else orca)",
        )

    add("printers", printers_command, "List the printers of the config.", local=True)
    add_parser = add(
        "add-printer",
        add_printer_command,
        "Add a printer to the config and choose the backend that drives it.",
        local=True,
    )
    _add_printer_arguments(add_parser)

    add("status", status, "Report the printer's state, job and readiness.")
    check_parser = add("check", check, "Say whether the printer could start a sliced file now.")
    print_parser = add("print", start, "Check a sliced file, upload it and start printing it.")
    for job_parser in (check_parser, print_parser):
        job_parser.add_argument(
            "file",
            type=Path,
            help="a sliced file: .gcode.3mf for a Bambu printer, .gcode for any other",
        )
        job_parser.add_argument(
            "--plate",
            type=_number(int, 1),
            default=1,
            metavar="N",
            help="plate of the file (default: %(default)s)",
        )
        job_parser.add_argument(
            "--loaded-filament",
            type=_material,
            metavar="TYPE",
            help="material the user says is loaded, such as PETG; needed for a printer that "
            "does not know it",
        )
    print_parser.add_argument(
        "--name", help="file name on the printer, ending like FILE's (default: FILE's)"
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
        default=_WATCH_MINUTES,
        help="how long to follow at most (default: %(default)g)",
    )
    watch_parser.add_argument(
        "--job",
        metavar="NAME",
        help="wait for the job of this name, as print gives it, and follow that one; "
        "a job printed again under one name is not told from the time before",
    )
    pause_parser = add("pause", pause, "Pause the current job, now or after a layer.")
    pause_parser.add_argument(
        "--after-layer",
        type=_number(int, 1),
        metavar="N",
        help="wait until the job has printed N layers, and pause then",
    )
    pause_parser.add_argument(
        "--job",
        metavar="NAME",
        help="with --after-layer, wait for the job of this name, as print gives it",
    )
    pause_parser.add_argument(
        "--minutes",
        type=_number(float, 0, "minutes"),
        help=f"with --after-layer, how long to wait at most (default: {_WATCH_MINUTES:g})",
    )
    for name in ("resume", "stop"):
        add(name, _control(name), f"Send {name} for the current job.")
    add("home", _control("home"), "Home every axis of a printer without a job. It moves.")
    add(
        "level",
        _control("level"),
        "Level the bed or gantry of a printer without a job, with the command its config has, "
        "and home it first where it is not homed. It moves.",
    )
    snapshot_parser = add("snapshot", snapshot, "Save one frame from the printer's camera.")
    snapshot_parser.add_argument(
        "output",
        type=Path,
        nargs="?",
        metavar="IMAGE",
        help="a .jpg or .png file, replaced if it exists (default: snapshot-DATE-TIME.jpg here)",
    )
    files_parser = add("files", files, "List the files in the printer's storage.")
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


def _entry(args: argparse.Namespace, config: Config) -> PrinterEntry:
    """
    The printer of the config that the command line, or else the environment, names.
    """
    return config.entry(args.printer or os.environ.get(PRINTER_VARIABLE) or None)


def open_printer(entry: PrinterEntry, host: str, timeout_s: float) -> Printer:
    """
    The printer of `entry` at `host`.
    """
    return entry.open(host, timeout_s)


def _target(args: argparse.Namespace, config: Config) -> Target:
    entry = _entry(args, config)
    # The variable names the address of the printer that the top-level keys describe.
    from_environment = os.environ.get(HOST_VARIABLE) if entry.name == MAIN else None
    host = args.host or from_environment or entry.host
    if not host:
        raise PrinterError(
            f"no printer address: pass --host, set ${HOST_VARIABLE}, or set host in {args.config}"
        )
    return Target(open_printer(entry, host, args.timeout), config.limits, config.watcher)


def _dispatch(args: argparse.Namespace) -> Result:
    config = load_config(args.config.expanduser())
    try:
        # A local command needs no printer, so no address and no access code.
        return args.run(args, config if args.local else _target(args, config))
    except NotImplementedError as e:
        raise PrinterError(f"not implemented: {e}") from e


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
    write_utf8()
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
