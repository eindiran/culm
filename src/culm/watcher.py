"""
The watcher: follows the printer from an always-on machine, logs what each job did and
notifies the user (`culm watcher`).

It sends the printer nothing but requests for its status. `Tracker` turns successive
statuses into events, `EventLog` keeps them as JSON lines with a camera frame for the
ones that end or interrupt a job, and `Watcher` runs the loop: it keeps one link open,
asks for the status when the printer has been quiet, and connects again when the printer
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
from typing import TYPE_CHECKING

from culm.backends.base import IDLE_STATES, JobState
from culm.errors import PrinterError
from culm.notify import NotifyError

if TYPE_CHECKING:
    from collections.abc import Callable

    from culm.backends.base import Link, Printer, Status
    from culm.notify import Notifier

logger = logging.getLogger(__name__)

_PRINTING = frozenset({JobState.PRINTING, JobState.PAUSED})
# Seconds between attempts to reach a printer that stopped answering.
_RETRY_S = 30.0
# Longest the loop waits for the printer before it looks at `stop`, in seconds. An event
# with its camera frame and its notification is handled whole before the next look.
_TICK_S = 2.0
# Seconds between two touches of the heartbeat file.
_BEAT_S = 30.0
# How long after a job failed or paused an error or health message counts as its reason.
# An H2S had the error of a stop within 30 s of it.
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
    # A Bambu printer reports a job that was stopped as failed.
    JOB_FAILED = "job_failed"
    JOB_CANCELLED = "job_cancelled"
    # The printer did not say how the job ended.
    JOB_ENDED = "job_ended"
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
    Kind.JOB_CANCELLED: "Print cancelled",
    Kind.JOB_ENDED: "Print ended",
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
        Kind.JOB_CANCELLED,
        Kind.JOB_ENDED,
        Kind.ATTENTION,
        Kind.JOB_ERROR,
        Kind.PRINTER_LOST,
        Kind.PRINTER_BACK,
    }
)
_ENDS_OR_INTERRUPTS = frozenset(
    {Kind.JOB_PAUSED, Kind.JOB_FAILED, Kind.JOB_CANCELLED, Kind.JOB_ENDED}
)
WANTS_SNAPSHOT = _ENDS_OR_INTERRUPTS | {Kind.JOB_FINISHED}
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
    The `JobState` of the printer when it happened.
    """
    job: str | None
    print_error: str = ""
    """
    The job's error in the printer's terms.
    """
    health: tuple[str, ...] = ()
    """
    The printer's health messages, one code or line each.
    """
    layer: int | None = None
    """
    The layer the job is on; None for a job that has not begun to print.
    """
    layers: int | None = None
    """
    How many layers the job has; None when `layer` is.
    """
    percent: float | None = None
    snapshot: str | None = None
    """
    File name of the camera frame under the log's `snapshots` directory, if one was saved.
    """
    printer: str | None = None
    """
    The config's name for the printer.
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
            done = "" if self.percent is None else f", {self.percent:g}%"
            parts.append(f"Layer {self.layer} of {self.layers}{done}.")
        if self.print_error:
            parts.append(f"Print error {self.print_error}.")
        if self.health:
            parts.append(f"Health messages: {', '.join(self.health)}.")
        return " ".join(parts) or f"State {self.state}."


_ENDINGS = {
    JobState.FINISHED: Kind.JOB_FINISHED,
    JobState.CANCELLED: Kind.JOB_CANCELLED,
    JobState.ENDED: Kind.JOB_ENDED,
}


def _transition(old: JobState, new: JobState) -> Kind | None:
    """
    The event for a change of state, if it is one the watcher records.
    """
    was_idle, is_idle = old in IDLE_STATES, new in IDLE_STATES
    kind = None
    if new == old:
        pass
    elif new is JobState.PAUSED:
        kind = Kind.JOB_PAUSED
    elif is_idle and not was_idle:
        kind = _ENDINGS.get(new, Kind.JOB_FAILED)
    elif old is JobState.PAUSED and not is_idle:
        kind = Kind.JOB_RESUMED
    elif was_idle and not is_idle:
        kind = Kind.JOB_STARTED
    return kind


@dataclass
class Tracker:
    """
    Turns successive statuses into events.

    The first status sets the baseline and gives no event, so a watcher that starts during
    a job or next to a finished one reports nothing about it.
    """

    state: JobState | None = None
    print_error: str = ""
    health: frozenset[str] = frozenset()
    lost: bool = False
    _last: Status | None = field(default=None, repr=False)
    # A job that has just begun still reports the layer the job before it ended on, and
    # at times its number of layers, while it prepares and in its first report as printing.
    _layer_is_this_jobs: bool = field(default=True, repr=False)
    # The layer that the job before ended on, while the new job still reports it.
    _layer_before: int | None = field(default=None, repr=False)
    # When the last event of `_ENDS_OR_INTERRUPTS` was raised, until the state changes again.
    _reported_at: datetime | None = field(default=None, repr=False)

    def observe(self, status: Status, now: datetime) -> list[Event]:
        """
        The events that the printer's latest status amounts to.

        A status without a job state changes none: it can only bring trouble.
        """
        # A status that leaves the error or the health out says nothing about it. An H2S
        # sends its status whole.
        error = self.print_error if status.print_error is None else status.print_error
        health = self.health if status.health is None else status.health
        state = status.state
        if state is None:
            if self.state is None:
                return []
            kinds = self._trouble(None, error, health, now)
            self.print_error, self.health = error, health
            return [self._event(kind, now) for kind in kinds]
        kinds = [Kind.PRINTER_BACK] if self.lost else []
        if self.state is not None:
            change = _transition(self.state, state)
            if change:
                kinds.append(change)
                self._reported_at = now if change in _ENDS_OR_INTERRUPTS else None
            kinds.extend(self._trouble(change, error, health, now))
        if Kind.JOB_STARTED in kinds:
            self._layer_is_this_jobs = False
            self._layer_before = self._last.layer if self._last else None
        elif state is JobState.PREPARING:
            self._layer_is_this_jobs = False
        elif state in _PRINTING and status.layer != self._layer_before:
            self._layer_is_this_jobs = True
        self.state, self.print_error, self.health, self.lost = state, error, health, False
        self._last = status
        return [self._event(kind, now) for kind in kinds]

    def _trouble(
        self, change: Kind | None, error: str, health: frozenset[str], now: datetime
    ) -> list[Kind]:
        """
        The event for an error or a health message that the status before did not have.

        The event of a job that ends or pauses carries the trouble that comes in the same
        status. Trouble in a status soon after is that job's error, and no second urgent
        event.
        """
        new = (error and error != self.print_error) or health - self.health
        if not new or change in _ENDS_OR_INTERRUPTS:
            return []
        follows = self._reported_at is not None and now - self._reported_at <= _FOLLOWS
        return [Kind.JOB_ERROR if follows else Kind.ATTENTION]

    def silent(self, now: datetime) -> list[Event]:
        """
        The event for a printer that stopped answering: one, and only during a job.
        """
        if self.lost or self.state is None or self.state in IDLE_STATES:
            return []
        self.lost = True
        return [self._event(Kind.PRINTER_LOST, now)]

    def _event(self, kind: Kind, now: datetime) -> Event:
        last, own_layer = self._last, self._layer_is_this_jobs
        return Event(
            kind=kind,
            time=now.astimezone(UTC).isoformat(timespec="seconds"),
            state=self.state,
            job=last.job if last else None,
            print_error=self.print_error,
            health=tuple(sorted(self.health)),
            layer=last.layer if last and own_layer else None,
            layers=last.layers if last and own_layer else None,
            percent=last.percent if last else None,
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


def _watched(status: Status) -> tuple[object, ...]:
    """
    The part of a status whose change can be an event.
    """
    return status.state, status.print_error, status.health


@dataclass
class Watcher:
    """
    Follows one printer: logs its events, saves camera frames and notifies.
    """

    printer: Printer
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
            # Logged once per reason: a printer that is off is retried for as long as it is.
            if reason != self._lost_for:
                logger.warning("lost the printer: %s", reason)
                self._lost_for = reason
            if self._silent_since is None:
                self._silent_since = self.clock()
            if self.clock() - self._silent_since >= self.settings.lost_after_s:
                self._handle(self.tracker.silent(datetime.now(UTC)), None)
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
        Follow the printer over one link. Returns when it stops answering.
        """
        with self.printer.link() as link:
            # A printer that answers without a job state is not back yet.
            if link.status.state is not None:
                if self._lost_for is not None:
                    logger.info("the printer answers again")
                self._lost_for = None
            while not stop():
                self._silent_since = None
                status = link.status
                self._handle(self.tracker.observe(status, datetime.now(UTC)), link)
                seen = _watched(status)
                quiet_s = self.settings.idle_poll_s if status.idle else self.settings.busy_poll_s
                ask_at = self.clock() + quiet_s
                changed = False
                while not changed and self.clock() < ask_at and not stop():
                    self._beat()
                    changed = link.wait(lambda seen=seen: _watched(link.status) != seen, _TICK_S)
                # The statuses of an idle printer equal each other, so nothing changes.
                # One that is asked for shows that the printer is still there.
                if not changed and not stop() and not link.refresh():
                    return

    def _handle(self, events: list[Event], link: Link | None) -> None:
        for event in events:
            image = self._snapshot(event, link) if event.kind in WANTS_SNAPSHOT else None
            logger.info("%s", event.title)
            logged = replace(event, printer=self.printer.name, snapshot=image and image.name)
            try:
                self.log.append(logged)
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

    def _snapshot(self, event: Event, link: Link | None) -> Path | None:
        if link is None:
            return None
        try:
            path = self.log.snapshot_path(event)
            link.snapshot(path)
            self.log.prune()
        except (PrinterError, NotImplementedError, OSError) as e:
            logger.warning("no camera frame for %s: %s", event.kind, e)
            return None
        return path
