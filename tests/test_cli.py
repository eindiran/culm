"""
Tests for the print gates and the snapshot command, with the printer replaced by fakes.
"""

import argparse
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from culm import cli
from culm.camera import Stream
from culm.connection import PrinterError
from culm.session import PrinterState
from culm.watcher import Event, EventLog, Kind
from fakes import FakeSession, FakeTarget

EXIT_USAGE = 2
EXIT_INTERRUPTED = 130


def _args(file: Path, *, approved: bool) -> argparse.Namespace:
    return argparse.Namespace(file=file, plate=1, name=None, user_approved=approved, json=False)


def test_print_without_approval_uploads_and_starts_nothing(
    sliced_file: Callable[..., Path], idle_h2s: PrinterState
) -> None:
    target = FakeTarget(FakeSession(idle_h2s, {"result": "SUCCESS"}))
    result = cli.start(_args(sliced_file(), approved=False), target)  # ty: ignore[invalid-argument-type]
    assert result.code == 1
    assert "--user-approved" in result.lines[-1]
    assert result.document["approval_missing"] is True
    assert target.fake_storage.uploaded == []
    assert target.fake_session.sent == []


def test_print_with_a_problem_uploads_and_starts_nothing(
    sliced_file: Callable[..., Path], idle_h2s: PrinterState
) -> None:
    idle_h2s.status["gcode_state"] = "RUNNING"
    target = FakeTarget(FakeSession(idle_h2s, {"result": "SUCCESS"}))
    result = cli.start(_args(sliced_file(), approved=True), target)  # ty: ignore[invalid-argument-type]
    assert result.code == 1
    assert result.document["problems"] == ["the printer is not idle: its state is RUNNING"]
    assert target.fake_storage.uploaded == []
    assert target.fake_session.sent == []


def test_approved_print_uploads_then_sends_project_file(
    sliced_file: Callable[..., Path], idle_h2s: PrinterState
) -> None:
    file = sliced_file()
    target = FakeTarget(FakeSession(idle_h2s, {"result": "SUCCESS", "err_code": 0}))
    result = cli.start(_args(file, approved=True), target)  # ty: ignore[invalid-argument-type]
    assert result.code == 0
    assert target.fake_storage.uploaded == [(file, "cube.gcode.3mf")]
    [(section, name, fields)] = target.fake_session.sent
    assert (section, name, fields["url"]) == ("print", "project_file", "ftp:///cube.gcode.3mf")
    assert result.document["started"] is True


def test_a_rejected_start_is_reported_as_not_started(
    sliced_file: Callable[..., Path], idle_h2s: PrinterState
) -> None:
    reply: dict[str, object] = {
        "result": "fail",
        "reason": "Unsupported print file path or name",
    }
    target = FakeTarget(FakeSession(idle_h2s, reply))
    result = cli.start(_args(sliced_file(), approved=True), target)  # ty: ignore[invalid-argument-type]
    assert result.code == 1
    assert result.document["started"] is False
    assert result.lines[-1].startswith("not started: result=fail")


@pytest.mark.parametrize(("becomes", "started"), [("PREPARE", True), (None, False)])
def test_a_start_without_a_reply_goes_by_whether_the_printer_left_idle(
    sliced_file: Callable[..., Path], idle_h2s: PrinterState, becomes: str | None, started: bool
) -> None:
    target = FakeTarget(FakeSession(idle_h2s, None, becomes=becomes))
    result = cli.start(_args(sliced_file(), approved=True), target)  # ty: ignore[invalid-argument-type]
    assert (result.code, result.document["started"]) == (0 if started else 1, started)
    assert result.document["gcode_state"] == (becomes or "FINISH")
    assert "the printer did not reply" in result.lines[-1]
    assert result.lines[-1].startswith("started" if started else "not started")


def test_snapshot_takes_the_stream_the_printer_reports(idle_h2s: PrinterState) -> None:
    idle_h2s.status["ipcam"] = {"rtsp_url": "rtsps://192.0.2.7:322/streaming/live/1"}
    target = FakeTarget(FakeSession(idle_h2s, None))
    output = Path("frames/now.png")
    result = cli.snapshot(argparse.Namespace(output=output), target)  # ty: ignore[invalid-argument-type]
    assert target.fake_camera.taken == [(Stream(322, "/streaming/live/1"), output)]
    assert result.document == {"image": str(output.absolute()), "bytes": 1234}


def test_snapshot_names_the_image_itself_when_given_no_name(idle_h2s: PrinterState) -> None:
    idle_h2s.status["ipcam"] = {"rtsp_url": "rtsps://192.0.2.7:322/streaming/live/1"}
    target = FakeTarget(FakeSession(idle_h2s, None))
    cli.snapshot(argparse.Namespace(output=None), target)  # ty: ignore[invalid-argument-type]
    [(_, output)] = target.fake_camera.taken
    assert output.name.startswith("snapshot-")
    assert output.suffix == ".jpg"


def test_snapshot_without_a_reported_stream_runs_no_camera(idle_h2s: PrinterState) -> None:
    idle_h2s.status["ipcam"] = {"rtsp_url": "disable"}
    target = FakeTarget(FakeSession(idle_h2s, None))
    with pytest.raises(PrinterError, match="no camera stream"):
        cli.snapshot(argparse.Namespace(output=None), target)  # ty: ignore[invalid-argument-type]
    assert target.fake_camera.taken == []


def test_run_reports_a_bad_argument_without_exiting() -> None:
    with pytest.raises(PrinterError, match="invalid choice: 'nozzle'"):
        cli.run(["presets", "nozzle"])
    with pytest.raises(PrinterError, match="unrecognized arguments: --fast"):
        cli.run(["status", "--fast"])


@pytest.mark.parametrize(
    "argv",
    [["watch", "--minutes=-1"], ["check", "--plate=0", "x"], ["status", "--timeout=nan"], []],
)
def test_main_answers_a_bad_command_line_with_status_2(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(argv) == EXIT_USAGE
    plain = capsys.readouterr()
    assert (plain.out, plain.err.splitlines()[0][:6]) == ("", "usage:")
    assert plain.err.splitlines()[-1].startswith("error: culm")

    assert cli.main([*argv, "--json"]) == EXIT_USAGE
    as_json = capsys.readouterr()
    assert json.loads(as_json.out)["error"] in as_json.err
    assert "usage:" not in as_json.err


def test_main_ends_quietly_when_interrupted(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def interrupted(_args: argparse.Namespace) -> cli.Result:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_dispatch", interrupted)
    assert cli.main(["status"]) == EXIT_INTERRUPTED
    assert capsys.readouterr() == ("", "")


def test_a_command_without_the_printer_takes_the_printers_options_unlisted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = cli.run(["events", "--host=printer.test", "--timeout=5", f"--config={tmp_path / 'c'}"])
    assert result.lines == ["no events"]
    with pytest.raises(SystemExit):
        cli.main(["events", "--help"])
    listed = capsys.readouterr().out
    assert "--limit" in listed
    assert "--host" not in listed
    assert "--timeout" not in listed


def test_events_prints_the_end_of_the_watchers_log(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text(f'[watcher]\ndata_dir = "{tmp_path / "watcher"}"\n', encoding="utf-8")
    assert cli.run(["events", f"--config={config}"]).lines == ["no events"]
    log = EventLog(tmp_path / "watcher")
    for kind in (Kind.JOB_STARTED, Kind.JOB_FINISHED):
        log.append(Event(kind, "2026-01-02T03:04:05+00:00", "FINISH", "cube"))
    result = cli.run(["events", "--limit=1", f"--config={config}"])
    assert result.lines == ["2026-01-02T03:04:05+00:00 job_finished cube"]


def test_a_test_notification_needs_a_topic(tmp_path: Path) -> None:
    (tmp_path / "access_code").write_text("12345678\n", encoding="utf-8")
    config = tmp_path / "config.toml"
    config.write_text(
        f'host = "printer.test"\naccess_code_file = "{tmp_path / "access_code"}"\n'
        f'[watcher]\nntfy_topic_file = "{tmp_path / "ntfy_topic"}"\n',
        encoding="utf-8",
    )
    with pytest.raises(PrinterError, match="no ntfy topic"):
        cli.run(["watcher", "--test-notification", f"--config={config}"])
