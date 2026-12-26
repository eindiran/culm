"""
Tests for the print gates and the snapshot command, with the printer replaced by fakes.
"""

import argparse
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from culm import cli
from culm.backends.bambu.camera import Stream
from culm.backends.bambu.printer import BambuPrinter
from culm.backends.bambu.session import PrinterState
from culm.backends.klipper.moonraker import Moonraker
from culm.errors import PrinterError
from culm.notify import Ntfy
from culm.watcher import Event, EventLog, Kind
from fakes import FakeSession, FakeTarget, toml_string

EXIT_USAGE = 2
EXIT_INTERRUPTED = 130


def _args(file: Path, *, approved: bool) -> argparse.Namespace:
    return argparse.Namespace(
        file=file, plate=1, name=None, loaded_filament=None, user_approved=approved, json=False
    )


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
    assert (result.document["started"], result.document["job"]) == (True, "cube")
    assert fields["subtask_name"] == "cube"


def test_a_printer_that_changed_while_the_file_went_up_is_sent_no_start(
    sliced_file: Callable[..., Path], idle_h2s: PrinterState
) -> None:
    session = FakeSession(idle_h2s, {"result": "SUCCESS"}, reports=[{"gcode_state": "RUNNING"}])
    target = FakeTarget(session)
    result = cli.start(_args(sliced_file(), approved=True), target)  # ty: ignore[invalid-argument-type]
    assert (result.code, result.document["started"], session.sent) == (1, False, [])
    assert result.lines[-1] == (
        "not started: not sent: the printer is not idle: its state is RUNNING"
    )


def test_a_start_without_a_reply_is_not_taken_for_another_clients_job(
    sliced_file: Callable[..., Path], idle_h2s: PrinterState
) -> None:
    session = FakeSession(idle_h2s, None, becomes="RUNNING", takes="someone-elses")
    result = cli.start(_args(sliced_file(), approved=True), FakeTarget(session))  # ty: ignore[invalid-argument-type]
    assert (result.code, result.document["started"]) == (1, False)
    assert result.lines[-1] == (
        "not started: the printer did not reply, and it is working on another job, someone-elses"
    )


def test_an_accepted_start_says_when_the_printer_has_not_begun_yet(
    sliced_file: Callable[..., Path], idle_h2s: PrinterState
) -> None:
    target = FakeTarget(FakeSession(idle_h2s, {"result": "SUCCESS"}))
    result = cli.start(_args(sliced_file(), approved=True), target)  # ty: ignore[invalid-argument-type]
    assert (result.code, result.document["printer_state"]) == (0, "FINISH")
    assert result.document["state"] == "finished"
    assert result.lines[-1] == ("started: result=SUCCESS, and it has not left the state FINISH yet")
    begun = FakeTarget(FakeSession(idle_h2s, {"result": "SUCCESS"}, becomes="PREPARE"))
    result = cli.start(_args(sliced_file(), approved=True), begun)  # ty: ignore[invalid-argument-type]
    assert result.lines[-1] == "started: result=SUCCESS"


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
    assert result.document["printer_state"] == (becomes or "FINISH")
    assert "the printer did not reply" in result.lines[-1]
    assert result.lines[-1].startswith("started" if started else "not started")


def _watch(session: FakeSession, minutes: float = 5, job: str | None = None) -> cli.Result:
    args = argparse.Namespace(minutes=minutes, json=True, job=job)
    return cli.watch(args, FakeTarget(session))  # ty: ignore[invalid-argument-type]


def test_watch_follows_a_job_to_its_end_and_lists_each_change(idle_h2s: PrinterState) -> None:
    idle_h2s.status.update(gcode_state="RUNNING", layer_num=1, total_layer_num=2, stg_cur=0)
    reports: list[dict[str, object]] = [
        {"layer_num": 2, "mc_percent": 60},
        {"gcode_state": "FINISH", "mc_percent": 100},
    ]
    result = _watch(FakeSession(idle_h2s, None, reports=reports))
    assert (result.code, result.lines) == (0, ["the job ended in FINISH"])
    assert (result.document["printer_state"], result.document["timed_out"]) == ("FINISH", False)
    changes = result.document["changes"]
    assert isinstance(changes, list)
    assert [(change["state"], change["layer"]) for change in changes] == [
        ("printing", 1),
        ("printing", 2),
        ("finished", 2),
    ]


def test_watch_says_when_time_ran_out_or_nothing_was_running(idle_h2s: PrinterState) -> None:
    idle = _watch(FakeSession(idle_h2s, None))
    assert (idle.code, idle.lines) == (0, ["the printer is idle: its last job ended in FINISH"])
    idle_h2s.status["gcode_state"] = "RUNNING"
    busy = _watch(FakeSession(idle_h2s, None), minutes=0)
    assert (busy.code, busy.document["timed_out"]) == (3, True)
    assert busy.lines == ["still RUNNING after 0 minutes"]


@pytest.mark.parametrize("answers", [True, False])
def test_watch_asks_a_printer_that_has_gone_quiet(
    idle_h2s: PrinterState, monkeypatch: pytest.MonkeyPatch, answers: bool
) -> None:
    idle_h2s.status["gcode_state"] = "RUNNING"

    class Quiet(FakeSession):
        def wait(self, _done: object, _timeout_s: float | None = None) -> bool:
            return False

        def refresh(self, _timeout_s: float | None = None) -> bool:
            self.state.status["gcode_state"] = "FINISH"
            return answers

    monkeypatch.setattr(cli, "_QUIET_S", 0.01)
    if answers:
        assert _watch(Quiet(idle_h2s, None)).lines == ["the job ended in FINISH"]
    else:
        with pytest.raises(PrinterError, match="the printer stopped answering"):
            _watch(Quiet(idle_h2s, None))


def test_watch_waits_for_a_named_job_that_the_printer_has_not_begun(
    idle_h2s: PrinterState,
) -> None:
    idle_h2s.status.update(gcode_state="FINISH", subtask_name="the job before")
    reports: list[dict[str, object]] = [
        {"gcode_state": "PREPARE", "subtask_name": "cube"},
        {"gcode_state": "RUNNING"},
        {"gcode_state": "FINISH"},
    ]
    result = _watch(FakeSession(idle_h2s, None, reports=reports), job="cube")
    changes = result.document["changes"]
    assert isinstance(changes, list)
    assert [change["state"] for change in changes] == [
        "finished",
        "preparing",
        "printing",
        "finished",
    ]
    assert (result.code, result.document["timed_out"]) == (0, False)

    never = _watch(FakeSession(idle_h2s, None), minutes=0.001, job="another")
    assert (never.code, never.document["timed_out"]) == (3, True)
    unchanged = never.document["changes"]
    assert isinstance(unchanged, list)
    assert len(unchanged) == 1
    assert never.lines == ["the printer has not begun another: its last job is cube"]


def test_watch_prints_a_line_for_a_person_on_each_change(
    idle_h2s: PrinterState, capsys: pytest.CaptureFixture[str]
) -> None:
    idle_h2s.status.update(
        gcode_state="RUNNING",
        stg_cur=2,
        layer_num=3,
        total_layer_num=15,
        mc_percent=20,
        mc_remaining_time=6,
        print_error=0x0300400C,
    )
    session = FakeSession(idle_h2s, None, reports=[{"gcode_state": "FAILED", "stg_cur": -1}])
    args = argparse.Namespace(minutes=5, json=False, job=None)
    result = cli.watch(args, FakeTarget(session))  # ty: ignore[invalid-argument-type]
    # Each line starts with the time of day.
    printed = [line.split("  ", 1)[1] for line in capsys.readouterr().out.splitlines()]
    assert printed == [
        "RUNNING  stage 2, layer 3 of 15, 20%, 6 min left, print error 0300400C",
        "FAILED  layer 3 of 15, 20%, print error 0300400C",
    ]
    assert (result.code, result.lines) == (1, ["the job ended in FAILED"])


def test_an_empty_name_to_delete_goes_to_the_storage_which_refuses_it(
    idle_h2s: PrinterState,
) -> None:
    target = FakeTarget(FakeSession(idle_h2s, None))
    cli.files(argparse.Namespace(delete=""), target)  # ty: ignore[invalid-argument-type]
    # Storage.delete refuses a name that is not a plain file name: tests/test_storage.py.
    assert target.fake_storage.deleted == [""]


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
    [
        ["watch", "--minutes=-1"],
        ["check", "--plate=0", "x"],
        ["status", "--timeout=nan"],
        ["status", "--timeout=1e10"],
        ["watch", "--minutes=1e9"],
        ["print", "x.gcode.3mf", "--user"],
        ["events", "--lim=2"],
        [],
    ],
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
    def interrupted(_path: Path) -> cli.Config:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "load_config", interrupted)
    assert cli.main(["status"]) == EXIT_INTERRUPTED
    assert capsys.readouterr() == ("", "")


def test_a_command_without_the_printer_takes_the_printers_options_unlisted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = cli.run(["events", "--host=printer.test", "--timeout=5", f"--config={tmp_path / 'c'}"])
    assert result.lines[0].startswith("no events in ")
    with pytest.raises(SystemExit):
        cli.main(["events", "--help"])
    listed = capsys.readouterr().out
    assert "--limit" in listed
    assert "--host" not in listed
    assert "--timeout" not in listed


def test_events_prints_the_end_of_the_watchers_log(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text(
        f"[watcher]\ndata_dir = {toml_string(tmp_path / 'watcher')}\n", encoding="utf-8"
    )
    assert cli.run(["events", f"--config={config}"]).lines == [
        f"no events in {tmp_path / 'watcher' / 'events.jsonl'}"
    ]
    log = EventLog(tmp_path / "watcher")
    for kind in (Kind.JOB_STARTED, Kind.JOB_FINISHED):
        log.append(Event(kind, "2026-01-02T03:04:05+00:00", "FINISH", "cube"))
    result = cli.run(["events", "--limit=1", f"--config={config}"])
    assert result.lines == ["2026-01-02T03:04:05+00:00 job_finished cube"]


def test_a_test_notification_needs_a_topic_and_no_certificate_file(tmp_path: Path) -> None:
    (tmp_path / "access_code").write_text("12345678\n", encoding="utf-8")
    config = tmp_path / "config.toml"
    config.write_text(
        f'host = "printer.test"\naccess_code_file = {toml_string(tmp_path / "access_code")}\n'
        f"ca_file = {toml_string(tmp_path / 'absent.cer')}\n"
        f"[watcher]\nntfy_topic_file = {toml_string(tmp_path / 'ntfy_topic')}\n",
        encoding="utf-8",
    )
    with pytest.raises(PrinterError, match="no ntfy topic"):
        cli.run(["watcher", "--test-notification", f"--config={config}"])


def test_the_secrets_stay_out_of_what_a_log_line_would_print_of_the_objects(
    tmp_path: Path,
) -> None:
    (tmp_path / "access_code").write_text("12345678\n", encoding="utf-8")
    printer = BambuPrinter("main", "printer.test", access_code_file=tmp_path / "access_code")
    moonraker = Moonraker("klipper.test", api_key="a2V5LW9mLW1vb25yYWtlcg")
    shown = repr((cli.Target(printer), printer.camera(), Ntfy("topic-Zm9vYmFy"), moonraker))
    assert "printer.test" in shown
    assert "klipper.test" in shown
    assert "12345678" not in shown
    assert "Zm9vYmFy" not in shown
    assert "a2V5LW9mLW1vb25yYWtlcg" not in shown
