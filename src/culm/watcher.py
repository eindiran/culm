"""
The watcher: follows the printer from an always-on machine, logs what each job did and
notifies the user (`culm watcher`).

It sends the printer nothing but requests for its status. `Tracker` turns successive
status reports into events, `EventLog` keeps them as JSON lines with a camera frame for
the ones that end or interrupt a job, and `Watcher` runs the loop: it keeps one session
open, asks for a report when the printer has been quiet, and reconnects when the printer
stops answering.
"""

from __future__ import annotations

import contextlib
import enum
import json
import logging
import os
import time
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from culm.camera import stream_of
from culm.connection import PrinterError
from culm.notify import NotifyError
from culm.status import IDLE_STATES, health_codes

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from culm.camera import Camera
    from culm.notify import Notifier
    from culm.session import PrinterSession

logger = logging.getLogger(__name__)

_PAUSED = "PAUSE"
_PREPARING = "PREPARE"
_PRINTING = frozenset({"RUNNING", _PAUSED})
# Seconds between attempts to reach a printer that stopped answering.
_RETRY_S = 30.0
# Longest the loop waits for the printer before it looks at `stop`, in seconds. An event
# with its camera frame and its notification is handled whole before the next look.
_TICK_S = 2.0
# Seconds between two touches of the heartbeat file.
_BEAT_S = 30.0
# How long after a job failed or paused an error or health message counts as its reason.
# An H2S had the error of a stop within 30 s of it: epistem/h2s-job-control-commands.md
_FOLLOWS = timedelta(seconds=60)
_HIGH_PRIORITY = 4
_DEFAULT_PRIORITY = 3
# How often a notification is sent before the watcher gives it up, and the seconds
# between two tries.
_NOTIFY_TRIES = 3
_NOTIFY_RETRY_S = 10.0


class Kind(enum.StrEnum):
    """
    What happened. `NOTIFIES` and `WANTS_SNAPSHOT` say what the watcher does about it.
    """

    JOB_STARTED = "job_started"
    JOB_PAUSED = "job_paused"
    JOB_RESUMED = "job_resumed"
    JOB_FINISHED = "job_finished"
    # The printer reports FAILED for a failed job and for one that was stopped:
    # epistem/h2s-job-control-commands.md
    JOB_FAILED = "job_failed"
    # A print error or a health message that came with no change of state.
    ATTENTION = "attention"
    # The same, soon after the job failed or paused: the reason for it.
    JOB_ERROR = "job_error"
    PRINTER_LOST = "printer_lost"
    PRINTER_BACK = "printer_back"


_TITLES = {
    Kind.JOB_STARTED: "Print started",
    Kind.JOB_PAUSED: "Print paused",
    Kind.JOB_RESUMED: "Print resumed",
    Kind.JOB_FINISHED: "Print finished",
    Kind.JOB_FAILED: "Print stopped or failed",
    Kind.ATTENTION: "Printer needs attention",
    Kind.JOB_ERROR: "Print error",
    Kind.PRINTER_LOST: "Printer stopped answering",
    Kind.PRINTER_BACK: "Printer is answering again",
}
NOTIFIES = frozenset(
    {
        Kind.JOB_PAUSED,
        Kind.JOB_FINISHED,
        Kind.JOB_FAILED,
        Kind.ATTENTION,
        Kind.JOB_ERROR,
        Kind.PRINTER_LOST,
        Kind.PRINTER_BACK,
    }
)
WANTS_SNAPSHOT = frozenset({Kind.JOB_PAUSED, Kind.JOB_FINISHED, Kind.JOB_FAILED})
_URGENT = frozenset({Kind.JOB_PAUSED, Kind.JOB_FAILED, Kind.ATTENTION, Kind.PRINTER_LOST})


@dataclass(frozen=True)
class Event:
    """
    One thing the watcher saw, as a line of the event log.
    """

    kind: Kind
    time: str
    """
    UTC, ISO 8601.
    """
    state: str | None
    """
    The printer's `gcode_state` when it happened.
    """
    job: str | None
    print_error: int = 0
    health: tuple[str, ...] = ()
    """
    Codes of the printer's health messages, 16 hex digits each.
    """
    layer: object = None
    """
    The layer the job is on; None for a job that has not begun to print.
    """
    layers: object = None
    """
    How many layers the job has; None, like `layer`, for a job that has not begun to print.
    """
    percent: object = None
    snapshot: str | None = None
    """
    File name of the camera frame under the log's `snapshots` directory, if one was saved.
    """

    @property
    def title(self) -> str:
        """
        The notification's title: what happened, and to which job.
        """
        return f"{_TITLES[self.kind]}: {self.job}" if self.job else _TITLES[self.kind]

    @property
    def message(self) -> str:
        """
        The notification's text, on one line.
        """
        parts = []
        if self.layers and self.layer is not None:
            parts.append(f"Layer {self.layer} of {self.layers}, {self.percent}%.")
        if self.print_error:
            parts.append(f"Print error {self.print_error:08X}.")
        if self.health:
            parts.append(f"Health messages: {', '.join(self.health)}.")
        return " ".join(parts) or f"State {self.state}."


def _transition(old: str, new: str) -> Kind | None:
    """
    The event for a change of `gcode_state`, if it is one the watcher records.
    """
    was_idle, is_idle = old in IDLE_STATES, new in IDLE_STATES
    kind = None
    if new == old:
        pass
    elif new == _PAUSED:
        kind = Kind.JOB_PAUSED
    elif is_idle and not was_idle:
        kind = Kind.JOB_FINISHED if new == "FINISH" else Kind.JOB_FAILED
    elif old == _PAUSED and not is_idle:
        kind = Kind.JOB_RESUMED
    elif was_idle and not is_idle:
        kind = Kind.JOB_STARTED
    return kind


@dataclass
class Tracker:
    """
    Turns successive status reports into events.

    The first report sets the baseline and gives no event, so a watcher that starts during
    a job or next to a finished one reports nothing about it.
    """

    state: str | None = None
    print_error: int = 0
    health: frozenset[str] = frozenset()
    lost: bool = False
    _last: Mapping[str, object] = field(default_factory=dict, repr=False)
    # A job that has just begun still reports the layer the job before it ended on, and
    # at times its number of layers, while it prepares and in its first report as RUNNING:
    # epistem/h2s-preparing-reports-last-jobs-layer.md
    _layer_is_this_jobs: bool = field(default=True, repr=False)
    # The layer that the job before ended on, while the new job still reports it.
    _layer_before: object = field(default=None, repr=False)
    # When the last job_failed or job_paused was raised, until the state changes again.
    _reported_at: datetime | None = field(default=None, repr=False)

    def observe(self, status: Mapping[str, object], now: datetime) -> list[Event]:
        """
        The events that the printer's latest status report amounts to.
        """
        state = status.get("gcode_state")
        if not isinstance(state, str):
            return []
        # An H2S sends its status whole: epistem/h2s-publishes-status-every-second.md.
        # Should a report leave a field out, it says nothing about that field.
        error = status.get("print_error", self.print_error)
        error = error if isinstance(error, int) else 0
        health = health_codes(status["hms"]) if "hms" in status else self.health
        kinds = []
        if self.lost:
            kinds.append(Kind.PRINTER_BACK)
        if self.state is not None:
            if change := _transition(self.state, state):
                kinds.append(change)
                reported = change in (Kind.JOB_FAILED, Kind.JOB_PAUSED)
                self._reported_at = now if reported else None
            trouble = (error and error != self.print_error) or health - self.health
            # The event of a job that fails or pauses carries the trouble that comes in
            # the same report. Trouble in a report soon after is that job's error, and
            # no second urgent event.
            follows = self._reported_at is not None and now - self._reported_at <= _FOLLOWS
            if trouble and change not in (Kind.JOB_FAILED, Kind.JOB_PAUSED):
                kinds.append(Kind.JOB_ERROR if follows else Kind.ATTENTION)
        if Kind.JOB_STARTED in kinds:
            self._layer_is_this_jobs = False
            self._layer_before = self._last.get("layer_num")
        elif state == _PREPARING:
            self._layer_is_this_jobs = False
        elif state in _PRINTING and status.get("layer_num") != self._layer_before:
            self._layer_is_this_jobs = True
        self.state, self.print_error, self.health, self.lost = state, error, health, False
        self._last = dict(status)
        return [self._event(kind, now) for kind in kinds]

    def silent(self, now: datetime) -> list[Event]:
        """
        The event for a printer that stopped answering: one, and only during a job.
        """
        if self.lost or self.state is None or self.state in IDLE_STATES:
            return []
        self.lost = True
        return [self._event(Kind.PRINTER_LOST, now)]

    def _event(self, kind: Kind, now: datetime) -> Event:
        job = self._last.get("subtask_name")
        return Event(
            kind=kind,
            time=now.astimezone(UTC).isoformat(timespec="seconds"),
            state=self.state,
            job=job if isinstance(job, str) and job else None,
            print_error=self.print_error,
            health=tuple(sorted(self.health)),
            layer=self._last.get("layer_num") if self._layer_is_this_jobs else None,
            layers=self._last.get("total_layer_num") if self._layer_is_this_jobs else None,
            percent=self._last.get("mc_percent"),
        )


@dataclass(frozen=True)
class EventLog:
    """
    Events as JSON lines in `directory/events.jsonl`, and camera frames beside them.
    """

    directory: Path
    keep_snapshots: int = 200

    @property
    def file(self) -> Path:
        """
        The JSON lines file.
        """
        return self.directory / "events.jsonl"

    @property
    def snapshots(self) -> Path:
        """
        The directory of camera frames.
        """
        return self.directory / "snapshots"

    @property
    def heartbeat(self) -> Path:
        """
        A file whose modification time says when the watcher's loop last turned.
        """
        return self.directory / "heartbeat"

    def beat(self) -> None:
        """
        Mark the watcher as running now.
        """
        self.directory.mkdir(parents=True, exist_ok=True)
        self.heartbeat.touch()

    def append(self, event: Event) -> None:
        """
        Add one event to the end of the log.
        """
        self.directory.mkdir(parents=True, exist_ok=True)
        line = json.dumps(asdict(event)) + "\n"
        with self.file.open("ab+") as log:
            if log.seek(0, os.SEEK_END):
                log.seek(-1, os.SEEK_END)
                if log.read(1) != b"\n":
                    # A write that was cut short left a line without its end. The event
                    # starts a line of its own, or `read` would skip it with that one.
                    line = "\n" + line
            log.write(line.encode())

    def read(self, limit: int | None = None) -> list[dict[str, object]]:
        """
        The last `limit` events, oldest first; all of them when `limit` is None.

        A line that is not a JSON object is left out: a write that a power loss cut short
        leaves one.
        """
        try:
            lines = self.file.read_text(encoding="utf-8", errors="replace").splitlines()
        except FileNotFoundError:
            return []
        events = []
        for number, line in enumerate(lines, 1):
            try:
                event = json.loads(line) if line.strip() else None
            except json.JSONDecodeError:
                event = line
            if isinstance(event, dict):
                events.append(event)
            elif event is not None:
                logger.warning("%s: line %d is not an event", self.file, number)
        return events if limit is None else events[-limit:] if limit else []

    def snapshot_path(self, event: Event) -> Path:
        """
        Where the camera frame of `event` goes. Creates the directory.
        """
        self.snapshots.mkdir(parents=True, exist_ok=True)
        stamp = event.time.replace("-", "").replace(":", "").removesuffix("+0000")
        return self.snapshots / f"{stamp}-{event.kind}.jpg"

    def prune(self) -> None:
        """
        Delete the oldest camera frames beyond `keep_snapshots`.
        """
        frames = sorted(self.snapshots.glob("*.jpg"))
        for frame in frames[: max(len(frames) - self.keep_snapshots, 0)]:
            frame.unlink()


@dataclass(frozen=True)
class Settings:
    """
    How the watcher behaves. The config's `[watcher]` table sets these.
    """

    data_dir: Path = Path("~/.local/state/culm/watcher")
    """
    Directory of the event log and the camera frames.
    """
    photo: bool = True
    """
    Whether a notification carries the camera frame of its event.
    """
    ntfy_topic_file: Path = Path("~/.config/culm/ntfy_topic")
    """
    File with the ntfy topic to notify. Without the file the watcher only logs.
    """
    ntfy_server: str = "https://ntfy.sh"
    idle_poll_s: float = 300.0
    """
    How long an idle printer may be quiet before the watcher asks for a report.
    """
    busy_poll_s: float = 60.0
    """
    The same during a job.
    """
    lost_after_s: float = 300.0
    """
    How long the printer may go unanswered during a job before the watcher says so.
    """


class Target(Protocol):
    """
    The printer's connections that the watcher uses.
    """

    def session(self) -> PrinterSession:
        """
        Open an MQTT session with the printer.
        """
        ...

    def camera(self) -> Camera:
        """
        The printer's camera.
        """
        ...


def _watched(status: Mapping[str, object]) -> tuple[object, ...]:
    """
    The part of a status report whose change can be an event.
    """
    return status.get("gcode_state"), status.get("print_error"), health_codes(status.get("hms"))


@dataclass
class Watcher:
    """
    Follows one printer: logs its events, saves camera frames and notifies.
    """

    target: Target
    log: EventLog
    notifier: Notifier | None
    settings: Settings = field(default_factory=Settings)
    tracker: Tracker = field(default_factory=Tracker)
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    _silent_since: float | None = None
    # Why the printer cannot be followed, as last logged. None while it answers.
    _lost_for: str | None = None
    _beat_at: float | None = None

    def run(self, stop: Callable[[], bool] = lambda: False) -> None:
        """
        Follow the printer until `stop()` holds, reconnecting when it stops answering.
        """
        while not stop():
            try:
                self._follow(stop)
                reason = "it did not answer a status request"
            except PrinterError as e:
                reason = str(e)
            if stop():
                break
            # Once, and again when the reason changes: a printer that is switched off is
            # tried every half minute for as long as it is off.
            if reason != self._lost_for:
                logger.warning("lost the printer: %s", reason)
                self._lost_for = reason
            if self._silent_since is None:
                self._silent_since = self.clock()
            if self.clock() - self._silent_since >= self.settings.lost_after_s:
                self._handle(self.tracker.silent(datetime.now(UTC)), {})
            retry_at = self.clock() + _RETRY_S
            while self.clock() < retry_at and not stop():
                self._beat()
                self.sleep(_TICK_S)

    def _beat(self) -> None:
        """
        Touch the heartbeat file when the last touch is `_BEAT_S` old.
        """
        now = self.clock()
        if self._beat_at is None or now - self._beat_at >= _BEAT_S:
            # A heartbeat that cannot be written shows as an unhealthy container, and the
            # watcher goes on following the printer.
            with contextlib.suppress(OSError):
                self.log.beat()
            self._beat_at = now

    def _follow(self, stop: Callable[[], bool]) -> None:
        """
        Follow the printer over one session. Returns when it stops answering.
        """
        with self.target.session() as session:
            status = session.wait_for_state().status
            # A printer that sends its firmware list and no status is not back yet.
            if "gcode_state" in status:
                if self._lost_for is not None:
                    logger.info("the printer answers again")
                self._lost_for = None
            while not stop():
                self._silent_since = None
                self._handle(self.tracker.observe(status, datetime.now(UTC)), status)
                seen = _watched(status)
                idle = status.get("gcode_state") in IDLE_STATES
                quiet_s = self.settings.idle_poll_s if idle else self.settings.busy_poll_s
                ask_at = self.clock() + quiet_s
                changed = False
                while not changed and self.clock() < ask_at and not stop():
                    self._beat()
                    changed = session.wait(lambda seen=seen: _watched(status) != seen, _TICK_S)
                # The reports of an idle printer equal each other, so nothing changes.
                # One that is asked for shows that the printer is still there.
                if not changed and not stop() and not session.refresh():
                    return

    def _handle(self, events: list[Event], status: Mapping[str, object]) -> None:
        for event in events:
            image = self._snapshot(event, status) if event.kind in WANTS_SNAPSHOT else None
            logger.info("%s", event.title)
            try:
                self.log.append(replace(event, snapshot=image.name) if image else event)
            except OSError as e:
                # A disk that is full must not cost the notification too.
                logger.error("cannot write %s to %s: %s", event.kind, self.log.file, e)
            if event.kind in NOTIFIES and self.notifier is not None:
                self._notify(self.notifier, event, image if self.settings.photo else None)

    def _notify(self, notifier: Notifier, event: Event, image: Path | None) -> None:
        """
        Send the notification of `event`, again after a pause while it does not get through.

        The last try goes without the image, for a server that takes no attachments.
        """
        priority = _HIGH_PRIORITY if event.kind in _URGENT else _DEFAULT_PRIORITY
        for tries_left in reversed(range(_NOTIFY_TRIES)):
            try:
                notifier.send(
                    event.title,
                    event.message,
                    priority=priority,
                    image=image if tries_left else None,
                )
            except NotifyError as e:
                logger.warning("no notification for %s: %s", event.kind, e)
                if tries_left:
                    self.sleep(_NOTIFY_RETRY_S)
            else:
                return

    def _snapshot(self, event: Event, status: Mapping[str, object]) -> Path | None:
        try:
            path = self.log.snapshot_path(event)
            self.target.camera().snapshot(stream_of(status), path)
            self.log.prune()
        except (PrinterError, OSError) as e:
            logger.warning("no camera frame for %s: %s", event.kind, e)
            return None
        return path
