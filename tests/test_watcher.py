"""
Tests for turning status reports into events, for the event log, and for the watcher's
loop with the printer replaced by a script of reports.
"""

import argparse
import signal
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Self

import pytest

from culm import cli
from culm.backends.bambu.camera import Stream
from culm.backends.bambu.printer import BambuPrinter
from culm.backends.bambu.session import PrinterState
from culm.backends.bambu.status import status_of
from culm.backends.base import JobState, Status
from culm.errors import PrinterError
from culm.notify import NotifyError
from culm.watcher import Event, EventLog, Kind, Settings, Tracker, Watcher
from fakes import FakeCamera, toml_string

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
STOP_ERROR = 0x0300400C


def report(state: str, **changes: object) -> dict[str, object]:
    """
    A status report of a job named cube at layer 3 of 10.
    """
    return {
        "gcode_state": state,
        "subtask_name": "cube",
        "layer_num": 3,
        "total_layer_num": 10,
        "mc_percent": 30,
        "print_error": 0,
        "hms": [],
        "ipcam": {"rtsp_url": "rtsps://printer.test:322/streaming/live/1"},
        **changes,
    }


def status(state: str, **changes: object) -> Status:
    """
    What `report` amounts to in the terms the tracker takes.
    """
    return status_of(PrinterState(status=report(state, **changes)))


def kinds(tracker: Tracker, *reports: dict[str, object]) -> list[list[str]]:
    return [
        [event.kind.value for event in tracker.observe(status_of(PrinterState(status=r)), NOW)]
        for r in reports
    ]


def test_the_first_report_is_the_baseline() -> None:
    assert kinds(Tracker(), report("RUNNING"), report("FINISH")) == [[], ["job_finished"]]
    assert kinds(Tracker(), report("FINISH"), report("IDLE")) == [[], []]


def test_a_job_from_start_to_finish_with_a_pause() -> None:
    seen = kinds(
        Tracker(),
        report("IDLE"),
        report("PREPARE"),
        report("RUNNING"),
        report("PAUSE"),
        report("RUNNING"),
        report("FINISH"),
    )
    assert seen == [[], ["job_started"], [], ["job_paused"], ["job_resumed"], ["job_finished"]]


def test_a_job_has_no_layer_until_it_prints() -> None:
    last_jobs = {"layer_num": 100, "mc_percent": 0}
    stopped_early, printed = Tracker(), Tracker()
    for tracker in (stopped_early, printed):
        tracker.observe(status("FINISH", total_layer_num=100, **last_jobs), NOW)
        [started] = tracker.observe(status("PREPARE", **last_jobs), NOW)
        assert started.layer is None
    [stopped] = stopped_early.observe(status("FAILED", **last_jobs), NOW)
    assert (stopped.layer, stopped.message) == (None, "State failed.")
    printed.observe(status("RUNNING", layer_num=0, mc_percent=0), NOW)
    [finished] = printed.observe(status("FINISH", layer_num=10, mc_percent=100), NOW)
    assert finished.message == "Layer 10 of 10, 100%."


def test_a_job_that_starts_as_running_has_no_layer_until_the_printer_counts_its_own() -> None:
    # What an H2S sent when a 15-layer job followed another: no PREPARE, and the layer
    # of the job before in the first report as RUNNING.
    tracker = Tracker()
    tracker.observe(status("FINISH", layer_num=15, total_layer_num=15, mc_percent=100), NOW)
    [started] = tracker.observe(
        status("RUNNING", layer_num=15, total_layer_num=15, mc_percent=0), NOW
    )
    assert (started.kind, started.layer, started.layers) == (Kind.JOB_STARTED, None, None)
    tracker.observe(status("RUNNING", layer_num=0, total_layer_num=15, mc_percent=0), NOW)
    [paused] = tracker.observe(status("PAUSE", layer_num=0, total_layer_num=15), NOW)
    assert paused.layer == 0
    [finished] = tracker.observe(
        status("FINISH", layer_num=15, total_layer_num=15, mc_percent=100), NOW
    )
    assert finished.message == "Layer 15 of 15, 100%."


def test_a_job_that_prepares_does_not_show_the_layers_of_the_job_before() -> None:
    # What an H2S sent when a 150-layer job followed one of 13 layers.
    tracker = Tracker()
    tracker.observe(status("FINISH", layer_num=13, total_layer_num=13, mc_percent=100), NOW)
    [started] = tracker.observe(status("PREPARE", layer_num=13, total_layer_num=13), NOW)
    assert (started.layer, started.layers, started.message) == (None, None, "State preparing.")
    tracker.observe(status("RUNNING", layer_num=0, total_layer_num=150, mc_percent=0), NOW)
    [paused] = tracker.observe(status("PAUSE", layer_num=40, total_layer_num=150), NOW)
    assert (paused.layer, paused.layers) == (40, 150)


def test_a_stopped_job_is_one_event_that_carries_its_error() -> None:
    tracker = Tracker()
    tracker.observe(status("RUNNING"), NOW)
    [event] = tracker.observe(status("FAILED", print_error=STOP_ERROR), NOW)
    assert event.kind is Kind.JOB_FAILED
    assert event.title == "Print stopped or failed: cube"
    assert event.message == "Layer 3 of 10, 30%. Print error 0300400C."
    assert event.time == "2026-01-02T03:04:05+00:00"


@pytest.mark.parametrize("state", ["FAILED", "PAUSE"])
def test_trouble_soon_after_a_failed_or_paused_job_is_that_jobs_error(state: str) -> None:
    health = [{"attr": 0x03000100, "code": 0x00010001}]
    tracker = Tracker()
    tracker.observe(status("RUNNING"), NOW)
    assert [event.kind for event in tracker.observe(status(state), NOW)] == [
        Kind.JOB_FAILED if state == "FAILED" else Kind.JOB_PAUSED
    ]
    soon, later = NOW + timedelta(seconds=30), NOW + timedelta(minutes=10)
    [reason] = tracker.observe(status(state, print_error=STOP_ERROR), soon)
    assert (reason.kind, reason.title) == (Kind.JOB_ERROR, "Print error: cube")
    assert reason.message == "Layer 3 of 10, 30%. Print error 0300400C."
    [event] = tracker.observe(status(state, print_error=STOP_ERROR, hms=health), later)
    assert event.kind is Kind.ATTENTION


def test_trouble_without_a_change_of_state_needs_attention_once() -> None:
    health = [{"attr": 0x03000100, "code": 0x00010001}]
    tracker = Tracker()
    seen = kinds(
        tracker,
        report("RUNNING"),
        report("RUNNING", print_error=STOP_ERROR),
        report("RUNNING", print_error=STOP_ERROR),
        report("RUNNING", print_error=STOP_ERROR, hms=health),
        report("RUNNING", hms=health),
    )
    assert seen == [[], ["attention"], [], ["attention"], []]
    assert tracker.health == frozenset({"0300010000010001"})


def test_a_health_notice_is_no_event() -> None:
    notice = [{"attr": 0x05000200, "code": 0x0003000A}]
    tracker = Tracker()
    assert kinds(tracker, report("FINISH"), report("FINISH", hms=notice)) == [[], []]


def test_a_report_that_leaves_out_error_and_health_changes_neither() -> None:
    trouble = {"print_error": STOP_ERROR, "hms": [{"attr": 0x03000100, "code": 0x00010001}]}
    tracker = Tracker()
    tracker.observe(status("RUNNING", **trouble), NOW)
    changed_only: dict[str, object] = {"gcode_state": "RUNNING", "layer_num": 4}
    assert kinds(tracker, changed_only, report("RUNNING", **trouble)) == [[], []]
    assert kinds(tracker, report("RUNNING"), report("RUNNING", **trouble)) == [[], ["attention"]]


def test_a_cancelled_job_is_its_own_event() -> None:
    def klipper(state: JobState) -> Status:
        return Status(state, job="cube.gcode", print_error="", health=frozenset())

    tracker = Tracker()
    tracker.observe(klipper(JobState.PRINTING), NOW)
    [event] = tracker.observe(klipper(JobState.CANCELLED), NOW)
    assert (event.kind, event.title) == (Kind.JOB_CANCELLED, "Print cancelled: cube.gcode")
    assert (event.state, event.message) == ("cancelled", "State cancelled.")
    assert tracker.observe(klipper(JobState.IDLE), NOW) == []


def test_trouble_in_a_status_without_a_job_state_needs_attention_and_changes_no_state() -> None:
    shutdown = frozenset({"Klipper shutdown: MCU 'mcu' shutdown: Timer too close"})
    tracker = Tracker()
    tracker.observe(Status(JobState.PRINTING, job="cube.gcode", health=frozenset()), NOW)
    [event] = tracker.observe(Status(None, health=shutdown), NOW)
    assert (event.kind, event.job, event.state) == (Kind.ATTENTION, "cube.gcode", "printing")
    assert (
        event.message == "Health messages: Klipper shutdown: MCU 'mcu' shutdown: Timer too close."
    )
    assert tracker.observe(Status(None, health=shutdown), NOW) == []
    # The job is gone once Klipper is back.
    [failed] = tracker.observe(Status(JobState.IDLE, health=frozenset()), NOW)
    assert failed.kind is Kind.JOB_FAILED
    assert Tracker().observe(Status(None, health=shutdown), NOW) == []


def test_silence_is_reported_once_and_only_during_a_job() -> None:
    tracker = Tracker()
    tracker.observe(status("RUNNING"), NOW)
    assert [event.kind for event in tracker.silent(NOW)] == [Kind.PRINTER_LOST]
    assert tracker.silent(NOW) == []
    assert kinds(tracker, report("RUNNING")) == [["printer_back"]]

    idle = Tracker()
    idle.observe(status("FINISH"), NOW)
    assert idle.silent(NOW) == []
    assert Tracker().silent(NOW) == []


def test_the_log_returns_the_last_events_and_keeps_the_newest_frames(tmp_path: Path) -> None:
    log = EventLog(tmp_path / "watcher", keep_snapshots=2)
    assert log.read() == []
    for hour, kind in enumerate((Kind.JOB_STARTED, Kind.JOB_PAUSED, Kind.JOB_FINISHED)):
        event = Event(kind, f"2026-01-02T0{hour}:00:00+00:00", "RUNNING", "cube")
        log.append(event)
        log.snapshot_path(event).write_bytes(b"frame")
    log.prune()
    assert [event["kind"] for event in log.read(2)] == ["job_paused", "job_finished"]
    assert sorted(frame.name for frame in log.snapshots.iterdir()) == [
        "20260102T010000-job_paused.jpg",
        "20260102T020000-job_finished.jpg",
    ]


def test_the_log_leaves_out_a_line_that_is_not_an_event(tmp_path: Path) -> None:
    log = EventLog(tmp_path)
    log.append(Event(Kind.JOB_STARTED, "2026-01-02T03:00:00+00:00", "PREPARE", "cube"))
    with log.file.open("ab") as file:
        file.write(b"[1, 2]\n\xff\xfe\n\n")
        # A write that was cut short: a part of an event, and no end of line.
        file.write(b'{"kind": "job_pau')
    log.append(Event(Kind.JOB_FINISHED, "2026-01-02T04:00:00+00:00", "FINISH", "cube"))
    assert [event["kind"] for event in log.read()] == ["job_started", "job_finished"]
    assert [event["kind"] for event in log.read(1)] == ["job_finished"]


@dataclass
class ScriptedSession:
    """
    A session whose printer sends the next scripted report each time the watcher waits,
    and answers a request for its status with the next of `answers` while there is one.
    """

    reports: list[dict[str, object]]
    answers: list[dict[str, object]] = field(default_factory=list)
    state: PrinterState = field(default_factory=PrinterState)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def wait_for_state(self) -> PrinterState:
        self.state.status.update(self.reports.pop(0))
        return self.state

    def wait(self, done: Callable[[], bool], _timeout_s: float | None = None) -> bool:
        if self.reports:
            self.state.status.update(self.reports.pop(0))
        return done()

    def refresh(self, _timeout_s: float | None = None) -> bool:
        if not self.answers:
            return False
        self.state.status.update(self.answers.pop(0))
        return True


@dataclass(frozen=True)
class ScriptedPrinter(BambuPrinter):
    """
    A printer whose sessions play `reports` and `answers`. With `reports` None, or once
    `unreachable` holds a reason, no session can be opened.
    """

    reports: list[dict[str, object]] | None = None
    answers: list[dict[str, object]] = field(default_factory=list)
    unreachable: list[str] = field(default_factory=list)
    fake_camera: FakeCamera = field(default_factory=lambda: FakeCamera(frame=b"frame"))

    def session(self) -> ScriptedSession:  # ty: ignore[incompatible-method-override]
        if self.unreachable:
            raise PrinterError(self.unreachable.pop(0))
        if self.reports is None:
            raise PrinterError("cannot connect to printer.test:8883")
        return ScriptedSession(self.reports, self.answers)

    def camera(self) -> FakeCamera:  # ty: ignore[incompatible-method-override]
        return self.fake_camera

    def preflight(self) -> None:
        return None


def scripted(reports: list[dict[str, object]] | None, **settings: object) -> ScriptedPrinter:
    return ScriptedPrinter("scripted", "printer.test", reports=reports, **settings)  # ty: ignore[invalid-argument-type]


@dataclass
class FakeNotifier:
    """
    Records what it is asked to send. The first `failures` sends do not get through.
    """

    sent: list[tuple[str, str, int, Path | None]] = field(default_factory=list)
    failures: int = 0

    def send(self, title: str, message: str, *, priority: int = 3, image: Path | None) -> None:
        self.sent.append((title, message, priority, image))
        if len(self.sent) <= self.failures:
            raise NotifyError("the ntfy server answered 429 Too Many Requests")


class Clock:
    """
    A clock that moves `step` seconds every time it is read.
    """

    def __init__(self, step: float) -> None:
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


def watcher_for(
    target: ScriptedPrinter, notifier: FakeNotifier, tmp_path: Path, **settings: object
) -> Watcher:
    return Watcher(
        target,
        EventLog(tmp_path),
        notifier,
        Settings(**settings),  # ty: ignore[invalid-argument-type]
        clock=Clock(1.0),
        sleep=lambda _seconds: None,
    )


@pytest.mark.parametrize("photo", [True, False])
def test_a_finished_job_is_logged_with_a_frame_and_notified(tmp_path: Path, photo: bool) -> None:
    target = scripted([report("RUNNING"), report("FINISH", layer_num=10, mc_percent=100)])
    notifier = FakeNotifier()
    watcher = watcher_for(target, notifier, tmp_path, photo=photo)
    watcher.run(lambda: bool(watcher.log.read()))

    [event] = watcher.log.read()
    assert watcher.log.heartbeat.exists()
    frame = watcher.log.snapshots / str(event["snapshot"])
    assert (event["kind"], event["job"], frame.read_bytes()) == ("job_finished", "cube", b"frame")
    assert notifier.sent == [
        ("Print finished: cube", "Layer 10 of 10, 100%.", 3, frame if photo else None)
    ]


@pytest.mark.parametrize(("failures", "images"), [(1, [True, True]), (9, [True, True, False])])
def test_a_notification_that_fails_is_tried_again_and_last_without_its_image(
    tmp_path: Path, failures: int, images: list[bool]
) -> None:
    target = scripted([report("RUNNING"), report("PAUSE")])
    notifier = FakeNotifier(failures=failures)
    pauses: list[float] = []
    watcher = watcher_for(target, notifier, tmp_path)
    watcher.sleep = pauses.append
    watcher.run(lambda: bool(watcher.log.read()))
    assert [event["kind"] for event in watcher.log.read()] == ["job_paused"]
    assert [image is not None for _, _, _, image in notifier.sent] == images
    assert pauses == [10.0] * (len(images) - 1)


def test_the_error_that_follows_a_stopped_job_is_logged_and_sent_without_urgency(
    tmp_path: Path,
) -> None:
    reports = [report("RUNNING"), report("FAILED"), report("FAILED", print_error=STOP_ERROR)]
    notifier = FakeNotifier()
    watcher = watcher_for(scripted(reports), notifier, tmp_path)
    watcher.run(lambda: len(watcher.log.read()) == 2)
    logged = [(event["kind"], event["print_error"]) for event in watcher.log.read()]
    assert logged == [("job_failed", ""), ("job_error", "0300400C")]
    assert [(title, priority) for title, _, priority, _ in notifier.sent] == [
        ("Print stopped or failed: cube", 4),
        ("Print error: cube", 3),
    ]


def test_an_event_that_cannot_be_logged_is_still_notified(tmp_path: Path) -> None:
    # Nothing can be written under a path that is a file, as on a disk that is full.
    (tmp_path / "data").write_text("in the way", encoding="utf-8")
    target = scripted([report("RUNNING"), report("PAUSE")])
    notifier = FakeNotifier()
    watcher = Watcher(
        target,
        EventLog(tmp_path / "data"),
        notifier,
        clock=Clock(1.0),
        sleep=lambda _seconds: None,
    )
    watcher.run(lambda: bool(notifier.sent))
    assert notifier.sent == [("Print paused: cube", "Layer 3 of 10, 30%.", 4, None)]


def test_a_quiet_printer_is_asked_for_its_status_and_the_answer_is_followed(
    tmp_path: Path,
) -> None:
    target = scripted([report("FINISH")], answers=[report("FINISH"), report("PREPARE")])
    watcher = watcher_for(target, FakeNotifier(), tmp_path, idle_poll_s=5.0)
    watcher.run(lambda: bool(watcher.log.read()))
    assert [event["kind"] for event in watcher.log.read()] == ["job_started"]
    assert target.answers == []


def test_a_printer_that_stays_away_is_logged_once_and_again_when_the_reason_changes(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    off, gone = "cannot reach printer.test:8883: timed out", "no route to printer.test"
    target = scripted([report("FINISH")], unreachable=[off, off, off, gone, gone])
    watcher = watcher_for(target, FakeNotifier(), tmp_path)
    with caplog.at_level("INFO", logger="culm.watcher"):
        watcher.run(lambda: target.reports == [])
    assert caplog.messages == [
        f"lost the printer: {off}",
        f"lost the printer: {gone}",
        "the printer answers again",
    ]


def test_a_printer_that_stays_away_during_a_job_is_reported(tmp_path: Path) -> None:
    notifier = FakeNotifier()
    watcher = watcher_for(scripted(None), notifier, tmp_path, lost_after_s=5.0)
    watcher.tracker.observe(status("RUNNING"), NOW)
    watcher.run(lambda: bool(watcher.log.read()))
    [event] = watcher.log.read()
    assert (event["kind"], event["snapshot"]) == ("printer_lost", None)
    assert notifier.sent == [("Printer stopped answering: cube", "Layer 3 of 10, 30%.", 4, None)]


# The signals that ask a watcher to stop. Only Windows has SIGBREAK.
STOP_SIGNALS = {
    name: getattr(signal, name) for name in ("SIGTERM", "SIGBREAK") if hasattr(signal, name)
}


@dataclass
class SignalingCamera(FakeCamera):
    """
    A camera during whose snapshot the process gets `stop`, as from `docker stop`.
    """

    stop: int = signal.SIGTERM

    def snapshot(self, stream: Stream, output: Path) -> int:
        # os.kill() would end the process on Windows, whatever the signal's handler.
        signal.raise_signal(self.stop)
        return super().snapshot(stream, output)


@pytest.mark.parametrize("stop", STOP_SIGNALS.values(), ids=STOP_SIGNALS)
def test_a_watcher_asked_to_stop_finishes_the_event_it_is_handling(
    stop: int, tmp_path: Path
) -> None:
    target = scripted(
        [report("RUNNING"), report("FAILED")],
        fake_camera=SignalingCamera(frame=b"frame", stop=stop),
    )
    command_target = cli.Target(
        target, watcher=Settings(data_dir=tmp_path, ntfy_topic_file=tmp_path / "no-topic")
    )
    before = {each: signal.getsignal(each) for each in STOP_SIGNALS.values()}
    try:
        result = cli.watcher_command(
            argparse.Namespace(test_notification=False, minutes=None), command_target
        )
    finally:
        for each, handler in before.items():
            signal.signal(each, handler)
    [event] = EventLog(tmp_path).read()
    assert (event["kind"], event["snapshot"] is not None) == ("job_failed", True)
    assert result.document["events"] == [event]
    assert result.lines == [f"{event['time']} job_failed cube"]


def test_a_watcher_that_saw_nothing_says_so_and_not_that_its_log_is_empty(tmp_path: Path) -> None:
    (tmp_path / "access_code").write_text("12345678\n", encoding="utf-8")
    (tmp_path / "ca.cer").write_text("", encoding="utf-8")
    config = tmp_path / "config.toml"
    config.write_text(
        f'host = "printer.test"\naccess_code_file = {toml_string(tmp_path / "access_code")}\n'
        f"ca_file = {toml_string(tmp_path / 'ca.cer')}\n"
        f"[watcher]\ndata_dir = {toml_string(tmp_path)}\n"
        f"ntfy_topic_file = {toml_string(tmp_path / 'no-topic')}\n",
        encoding="utf-8",
    )
    EventLog(tmp_path).append(
        Event(Kind.JOB_FINISHED, "2026-01-02T04:00:00+00:00", "FINISH", "cube")
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("culm.backends.bambu.printer.build_tls_context", lambda _ca_file: None)
        result = cli.run(["watcher", "--minutes=0", f"--config={config}"])
    assert (result.document["events"], result.lines) == ([], ["no events while the watcher ran"])


def test_a_watcher_with_a_certificate_file_it_cannot_read_does_not_start(tmp_path: Path) -> None:
    (tmp_path / "access_code").write_text("12345678\n", encoding="utf-8")
    config = tmp_path / "config.toml"
    config.write_text(
        f'host = "printer.test"\naccess_code_file = {toml_string(tmp_path / "access_code")}\n'
        f"ca_file = {toml_string(tmp_path / 'absent.cer')}\n"
        f"[watcher]\ndata_dir = {toml_string(tmp_path)}\n",
        encoding="utf-8",
    )
    with pytest.raises(PrinterError, match="cannot load CA certificates"):
        cli.run(["watcher", "--minutes=0", f"--config={config}"])
