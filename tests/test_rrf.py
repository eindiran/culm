"""
Tests for the RepRapFirmware backend, with the board replaced by a server on the loopback
interface that answers as the firmware's documentation and source describe.
"""

import asyncio
import os
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from mcp.types import CallToolResult

from culm import cli
from culm.backends.base import JobState, StoredFile
from culm.backends.rrf import duet as duet_module
from culm.backends.rrf import legacy as legacy_module
from culm.backends.rrf import printer as printer_module
from culm.backends.rrf.printer import RrfLink, RrfPrinter, job_name, quoted
from culm.errors import PrinterError
from culm.mcp_server import build
from culm.watcher import Kind, Tracker
from rrf_fake import ROOT, FakeDuet

SUMMARY = """\
; filament used [g] = 3.68
; estimated printing time (normal mode) = 1h 2m 5s
; filament_type = PLA
; nozzle_diameter = 0.4
; printer_model = Troodon 2.0 - RRF
"""
PLA = "--loaded-filament=PLA"
CUBE = f"{ROOT}cube.gcode"


@pytest.fixture(params=[3, 2], ids=["rrf3", "rrf2"])
def either(request: pytest.FixtureRequest, duet: FakeDuet) -> FakeDuet:
    """
    A board with the version of the firmware that the test's name ends in.
    """
    duet.version_2 = request.param == 2
    return duet


@pytest.fixture
def duet() -> Iterator[FakeDuet]:
    fake = FakeDuet()
    fake.start()
    yield fake
    fake.close()


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("POLL_BUSY_S", "POLL_IDLE_S", "POLL_COMMAND_S"):
        monkeypatch.setattr(printer_module, name, 0.01)
    monkeypatch.setattr(duet_module, "_BUSY_WAIT_S", 0.01)
    monkeypatch.setattr(legacy_module, "REPLY_WAIT_S", 0.01)


@pytest.fixture
def config(duet: FakeDuet, tmp_path: Path) -> Callable[..., str]:
    """
    Factory for the `--config` option of a file whose only printer is the fake board.
    """

    def write(more: str = "", *, limits: str = "") -> str:
        path = tmp_path / "config.toml"
        path.write_text(
            f'[printers.troodon]\nbackend = "rrf"\nhost = "127.0.0.1"\nport = {duet.port}\n'
            f"{more}\n[limits]\n{limits}\n",
            encoding="utf-8",
        )
        return f"--config={path}"

    return write


@pytest.fixture
def gcode(tmp_path: Path) -> Path:
    path = tmp_path / "cube.gcode"
    path.write_text(f"G28\nG1 X10 Y10 E1\n{SUMMARY}", encoding="utf-8")
    return path


def rrf(duet: FakeDuet, **options: object) -> RrfPrinter:
    return RrfPrinter("troodon", "127.0.0.1", 5.0, port=duet.port, **options)  # ty: ignore[invalid-argument-type]


def test_a_printing_job_is_reported_in_the_terms_every_backend_uses(duet: FakeDuet) -> None:
    duet.print_file(CUBE)
    duet.model["job"].update(filePosition=250, layer=12)
    duet.model["job"]["file"].update(size=1000, numLayers=50)
    duet.model["job"]["timesLeft"].update(file=2400, slicer=1800)
    duet.model["state"].update(currentTool=0, displayMessage="Layer 12")
    duet.model["heat"]["heaters"] = [
        {"active": 65, "current": 64.9, "standby": 0, "state": "active"},
        {"active": 210, "current": 209.6, "standby": 150, "state": "active"},
    ]
    with rrf(duet).link() as link:
        status = link.status
    assert (status.state, status.printer_state) == (JobState.PRINTING, "processing")
    assert status.lines() == [
        "printer, firmware RepRapFirmware for Duet 2 WiFi/Ethernet 3.5.4",
        "state: processing",
        "job: cube.gcode, 25%, layer 12 of 50, 30 min left",
        "nozzle 209.6 of 210 C, bed 64.9 of 65 C",
    ]
    assert (status.stage, status.extras) == ("Layer 12", {"board": "Duet 2 WiFi"})


def test_the_time_left_is_the_firmwares_when_the_file_has_no_m73(duet: FakeDuet) -> None:
    duet.print_file(CUBE)
    duet.model["job"]["timesLeft"]["file"] = 2400
    with rrf(duet).link() as link:
        assert (link.status.minutes_left, link.status.percent) == (40, None)


@pytest.mark.parametrize(
    ("word", "state"),
    [
        ("idle", JobState.IDLE),
        ("processing", JobState.PRINTING),
        ("pausing", JobState.PRINTING),
        ("resuming", JobState.PRINTING),
        ("paused", JobState.PAUSED),
        ("cancelling", JobState.BUSY),
        ("simulating", JobState.BUSY),
        ("busy", JobState.BUSY),
        ("changingTool", JobState.BUSY),
        ("a word of a later version", JobState.BUSY),
    ],
)
def test_each_state_of_the_firmware_has_one_of_culms(
    duet: FakeDuet, word: str, state: JobState
) -> None:
    duet.print_file(CUBE, word)
    with rrf(duet).link() as link:
        assert link.status.state is state


def test_a_printer_that_moves_without_a_job_has_no_job_and_takes_none(either: FakeDuet) -> None:
    duet, tracker = either, Tracker()
    duet.print_file(CUBE)
    with rrf(duet).link() as link:
        duet.end(1234)
        for word in ("idle", "busy", "idle"):
            duet.model["state"]["status"] = word
            link.refresh()
            assert link.status.state is JobState.FINISHED
            assert tracker.observe(link.status, datetime.now(UTC)) == []
            refusals = [] if word == "idle" else ["the printer is not idle: its state is busy"]
            assert link.problems() == refusals


def test_the_duration_of_the_last_job_says_how_it_ended(duet: FakeDuet) -> None:
    duet.print_file(CUBE)
    duet.end(1234)
    with rrf(duet).link() as link:
        assert (link.status.state, link.status.job) == (JobState.FINISHED, "cube.gcode")
        assert (link.status.percent, link.problems()) == (100, [])
        duet.model["job"]["lastDuration"] = 0
        link.refresh()
        assert (link.status.state, link.status.percent) == (JobState.CANCELLED, None)


def test_what_needs_somebody_at_the_printer_is_a_problem(duet: FakeDuet) -> None:
    duet.model["heat"]["heaters"][1]["state"] = "fault"
    duet.model["state"]["messageBox"] = {"title": "Filament", "message": "Load it\nnow"}
    with rrf(duet).link() as link:
        assert link.problems() == [
            "heater 1 has a fault",
            "the printer shows a message: Filament: Load it now",
        ]
        assert link.status.health == frozenset(link.problems())
        duet.model["state"].update(status="halted", messageBox=None)
        link.refresh()
        assert link.status.state is JobState.FAILED
        assert "halted after an emergency stop" in link.problems()[1]
        duet.model["state"]["status"] = "off"
        link.refresh()
        assert "the motors and heaters have no power" in link.problems()


def test_a_password_is_needed_only_where_the_board_has_one(duet: FakeDuet, tmp_path: Path) -> None:
    duet.password = "a &+ b"
    with pytest.raises(PrinterError, match="refused the login: give the printer a password_file"):
        rrf(duet).link()
    file = tmp_path / "password"
    file.write_text(f"{duet.password}\n", encoding="utf-8")
    with rrf(duet, password_file=file).link() as link:
        assert link.status.state is JobState.IDLE
    with pytest.raises(PrinterError, match="no password file"):
        rrf(duet, password_file=tmp_path / "absent").preflight()
    file.write_text("\n", encoding="utf-8")
    with pytest.raises(PrinterError, match="is empty"):
        rrf(duet, password_file=file).preflight()


def test_no_message_has_the_password(duet: FakeDuet, tmp_path: Path) -> None:
    file = tmp_path / "password"
    file.write_text("c2VjcmV0", encoding="utf-8")
    printer = rrf(duet, password_file=file)
    duet.close()
    with pytest.raises(PrinterError, match="cannot reach the printer") as raised:
        printer.link()
    duet.start()
    assert "c2VjcmV0" not in str(raised.value)
    assert "c2VjcmV0" not in repr(printer.api())


def test_a_session_of_its_own_is_ended_and_a_shared_one_is_not(duet: FakeDuet) -> None:
    with rrf(duet).link():
        assert len(duet.keys) == 1
    assert not duet.keys
    duet.gives_keys = False
    with rrf(duet).link() as link:
        assert link.status.state is JobState.IDLE
    assert duet.addressed
    assert duet.requests.count("/rr_disconnect") == 1


def test_a_session_that_ran_out_is_opened_again(duet: FakeDuet) -> None:
    with rrf(duet).link() as link:
        duet.expire()
        assert link.refresh()
        assert duet.requests.count("/rr_connect") == 2


def test_a_board_that_is_short_of_memory_is_asked_again(duet: FakeDuet) -> None:
    with rrf(duet).link() as link:
        duet.busy_answers = 2
        assert link.refresh()
        duet.busy_answers = 99
        with pytest.raises(PrinterError, match="answered /rr_model with 503"):
            link.refresh()
        duet.busy_answers = 0


def test_a_printer_that_is_not_a_standalone_board_says_so(duet: FakeDuet) -> None:
    duet.sessions_left = 0
    with pytest.raises(PrinterError, match="no session left"):
        rrf(duet).link()
    duet.sessions_left = 8
    duet.model["state"] = None
    with pytest.raises(PrinterError, match="does not report its state"):
        rrf(duet).link()
    assert not duet.keys
    duet.standalone = False
    with pytest.raises(PrinterError, match="SBC mode"):
        rrf(duet).link()


def test_files_are_listed_from_every_page_and_directory(duet: FakeDuet) -> None:
    for name in ("d.gcode", "a.gcode", "c.gcode", "b.gcode", "sub dir/e.gcode"):
        duet.files[f"{ROOT}{name}"] = name.encode()
    printer = rrf(duet)
    assert printer.files() == [
        StoredFile("a.gcode", 7),
        StoredFile("b.gcode", 7),
        StoredFile("c.gcode", 7),
        StoredFile("d.gcode", 7),
        StoredFile("sub dir/e.gcode", 15),
    ]
    printer.delete("sub dir/e.gcode")
    assert f"{ROOT}sub dir/e.gcode" not in duet.files
    with pytest.raises(PrinterError, match=r"did not delete absent\.gcode"):
        printer.delete("absent.gcode")
    for name in ("", "../sys/config.g", "a//b.gcode", "sub\\a.gcode", "1:/a.gcode"):
        with pytest.raises(PrinterError, match="not the name of a file"):
            printer.delete(name)
    duet.files.clear()
    with pytest.raises(PrinterError, match="there is no such directory"):
        printer.files()


def test_an_upload_arrives_whole_or_is_an_error(duet: FakeDuet, tmp_path: Path) -> None:
    content = os.urandom(300_000)
    local = tmp_path / "a part+1.gcode"
    local.write_bytes(content)
    printer = rrf(duet)
    assert printer.upload(local, local.name) == StoredFile(local.name, len(content))
    assert duet.files == {f"{ROOT}a part+1.gcode": content}
    duet.stores_short = True
    with pytest.raises(PrinterError, match="is 299999 bytes on the printer, 300000 bytes loc"):
        printer.upload(local, local.name)
    duet.corrupts = True
    with pytest.raises(PrinterError, match="did not store"):
        printer.upload(local, local.name)
    with pytest.raises(PrinterError, match=r"its name must end in \.gcode"):
        printer.upload(local, "part.gcode.3mf")


def test_an_upload_can_replace_a_file_whose_name_differs_in_case(
    either: FakeDuet, gcode: Path
) -> None:
    duet = either
    duet.files[f"{ROOT}Cube.gcode"] = b"G28"
    content = gcode.read_bytes()
    assert rrf(duet).upload(gcode, gcode.name) == StoredFile("cube.gcode", len(content))
    assert list(duet.files.values()) == [content]


def test_a_job_is_started_paused_resumed_and_stopped(
    either: FakeDuet, duet: FakeDuet, gcode: Path, config: Callable[..., str]
) -> None:
    done = cli.run(["print", str(gcode), "--user-approved", PLA, config()])
    assert (done.code, done.document["job"]) == (0, "cube.gcode")
    assert duet.files[CUBE] == gcode.read_bytes()
    for command, state in (("pause", "paused"), ("resume", "processing"), ("pause", "paused")):
        assert cli.run([command, config()]).code == 0
        assert duet.model["state"]["status"] == state
    assert cli.run(["stop", config()]).code == 0
    assert duet.codes == [f'M32 "{CUBE}"', "M25", "M24", "M25", "M0"]
    assert duet.model["job"]["lastDuration"] == 0


def test_a_printing_job_is_paused_before_it_is_stopped(either: FakeDuet) -> None:
    duet = either
    duet.print_file(CUBE)
    with rrf(duet).link() as link:
        assert link.stop().accepted
        assert (link.status.state, link.status.job) == (JobState.CANCELLED, "cube.gcode")
    assert duet.codes == ["M25", "M0"]


def test_a_job_that_does_not_pause_is_not_reported_as_stopped(
    duet: FakeDuet, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(printer_module, "_MACRO_TIMEOUT_S", 0.05)
    duet.print_file(CUBE)
    duet.ignores = {"M25"}
    with RrfPrinter("troodon", "127.0.0.1", 0.05, port=duet.port).link() as link:
        reply = link.stop()
    assert not reply.accepted
    assert "has not left the state processing" in reply.detail
    assert "Stop it again once it is paused" in reply.detail
    assert duet.codes == ["M25"]


def test_a_command_without_effect_is_not_reported_as_done(
    either: FakeDuet, gcode: Path, config: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    duet = either
    monkeypatch.setattr(printer_module, "_MACRO_TIMEOUT_S", 0.05)
    duet.ignores = {"M32", "M25"}
    brief = "--timeout=0.1"
    started = cli.run(["print", str(gcode), "--user-approved", PLA, brief, config()])
    assert (started.code, started.document["started"]) == (1, False)
    duet.print_file(CUBE)
    duet.model["job"]["layer"] = 2
    paused = cli.run(["pause", "--after-layer=1", brief, config()])
    assert (paused.code, paused.document["paused"]) == (1, False)
    assert "it may still pause" in paused.lines[0]


def test_an_error_in_the_pause_macro_does_not_keep_a_job_from_being_stopped(
    either: FakeDuet,
) -> None:
    duet = either
    duet.pause_error = "Error: M106: Fan number 1 is disabled"
    duet.print_file(CUBE)
    with rrf(duet).link() as link:
        assert link.stop().accepted
    assert duet.codes == ["M25", "M0"]


def test_a_printer_without_a_job_is_sent_nothing_to_stop_or_resume(duet: FakeDuet) -> None:
    with rrf(duet).link() as link:
        assert not link.stop().accepted
        assert not link.resume().accepted
        assert duet.codes == []
        refused = link.pause()
    assert not refused.accepted
    assert refused.detail.startswith("Error: M25: Cannot pause print")


def test_a_connection_that_is_lost_after_the_start_does_not_hide_the_print(
    duet: FakeDuet, gcode: Path, config: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def lost(_link: RrfLink) -> None:
        if duet.codes:
            raise PrinterError("cannot reach the printer")

    monkeypatch.setattr(RrfLink, "_poll", _also(lost, RrfLink._poll))
    with pytest.raises(
        PrinterError, match=r"cannot reach the printer\. The print may have started"
    ):
        cli.run(["print", str(gcode), "--user-approved", PLA, config()])
    assert duet.codes == [f'M32 "{CUBE}"']


def _also(first: Callable[[RrfLink], None], then: Callable[[RrfLink], None]) -> object:
    def both(link: RrfLink) -> None:
        first(link)
        then(link)

    return both


def test_a_start_is_refused_with_what_the_firmware_says(either: FakeDuet, gcode: Path) -> None:
    duet = either
    printer = rrf(duet)
    job = printer.read_job(gcode)
    with printer.link() as link:
        started = link.start("absent.gcode", job)
        assert (started.accepted, started.job) == (False, "absent.gcode")
        assert "Could not find file" in started.detail
        duet.print_file(CUBE)
        assert link.start("cube.gcode", job).detail == (
            "not sent: the printer is not idle: its state is processing"
        )
    assert len(duet.codes) == 1


def test_a_layer_is_done_once_the_next_one_begins(duet: FakeDuet) -> None:
    duet.print_file(CUBE)
    with rrf(duet).link() as link:
        assert not link.layer_done(1)
        for layer, done in ((1, False), (2, True)):
            duet.model["job"]["layer"] = layer
            link.refresh()
            assert link.layer_done(1) is done
        duet.model["job"]["file"]["numLayers"] = 5
        link.refresh()
        with pytest.raises(PrinterError, match="has 5 layers: it cannot pause after layer 5"):
            link.layer_done(5)


def test_an_agent_can_ask_for_the_whole_report(
    either: FakeDuet, config: Callable[..., str]
) -> None:
    result = asyncio.run(build([config()]).call_tool("printer_status", {"report": True}))
    assert isinstance(result, CallToolResult)
    assert result.structured_content is not None
    assert result.structured_content["report"]["state"]["status"] == "idle"


def test_a_watch_ends_with_the_job(duet: FakeDuet, config: Callable[..., str]) -> None:
    duet.print_file(CUBE)
    duet.end(600)
    watched = cli.run(["watch", "--job=cube.gcode", config()])
    assert (watched.code, watched.document["state"]) == (0, "finished")


def test_a_file_is_checked_against_the_model_the_limits_and_the_filament(
    gcode: Path, config: Callable[..., str]
) -> None:
    fits = cli.run(["check", str(gcode), PLA, config('model = "Troodon 2.0 - RRF"')])
    assert (fits.code, fits.document["problems"]) == (0, [])
    limits = "max_print_minutes = 30"
    other = cli.run(["check", str(gcode), config('model = "Voron 2.4"', limits=limits)])
    problems = str(other.document["problems"])
    assert other.code == 1
    assert "sliced for Troodon 2.0 - RRF, the printer is a Voron 2.4" in problems
    assert "the limit is 30 min" in problems


def test_a_file_sliced_for_klipper_gets_a_warning(duet: FakeDuet, gcode: Path) -> None:
    printer = rrf(duet)
    with printer.link() as link:
        assert printer.job_warnings(printer.read_job(gcode), link) == []
        gcode.write_text(f"PRINT_START BED=60\nif true\n  echo 1\nG28\n{SUMMARY}")
        assert printer.job_warnings(printer.read_job(gcode), link) == [
            "commands RepRapFirmware does not have: PRINT_START. Is the file sliced for Klipper?"
        ]


def test_names_go_to_the_firmware_and_come_back() -> None:
    assert quoted("0:/gcodes/Bob's.gcode") == "\"0:/gcodes/Bob''s.gcode\""
    for path in ("0:/gcodes/sub/a.gcode", "/gcodes/sub/a.gcode", "gcodes/sub/a.gcode"):
        assert job_name(path) == "sub/a.gcode"
    assert job_name(None) is None


def test_version_2_reports_a_job_in_the_same_terms(duet: FakeDuet) -> None:
    duet.version_2 = True
    duet.print_file(CUBE)
    duet.model["job"].update(filePosition=250, layer=12)
    duet.model["job"]["file"].update(size=1000, printTime=2400)
    duet.model["state"].update(messageBox={"title": "Filament", "message": "Load it"})
    duet.model["heat"]["heaters"] = [
        {"active": 65, "current": 64.9, "standby": 0, "state": "active"},
        {"active": 210, "current": 209.6, "standby": 150, "state": "standby"},
    ]
    with rrf(duet).link() as link:
        status = link.status
    assert (status.state, status.printer_state) == (JobState.PRINTING, "processing")
    # Three quarters of the slicer's 2400 s.
    assert (status.job, status.percent, status.minutes_left) == ("cube.gcode", 25, 30)
    assert (status.layer, status.layers) == (12, None)
    assert (status.nozzle_c, status.nozzle_target_c) == (209.6, 150)
    assert (status.bed_c, status.bed_target_c) == (64.9, 65)
    assert status.health == frozenset({"the printer shows a message: Filament: Load it"})
    assert status.firmware == "RepRapFirmware for Duet 2 WiFi/Ethernet 3.5.4"


def test_the_time_left_does_not_shrink_while_version_2_heats(duet: FakeDuet) -> None:
    # The board counts the time to heat up as time printed: the fake's 600 s.
    duet.version_2 = True
    duet.print_file(CUBE)
    duet.model["job"]["file"].update(size=1000, printTime=2400)
    with rrf(duet).link() as link:
        assert (link.status.percent, link.status.minutes_left) == (0, 40)


def test_version_2_can_end_a_job_between_the_status_and_the_reply(duet: FakeDuet) -> None:
    duet.version_2 = True
    duet.print_file(CUBE)
    with rrf(duet).link() as link:
        duet.reply = f"Finished printing file {CUBE}, print time was 0h 27m\n"
        duet.replies += 1
        link.refresh()
        assert link.status.state is JobState.PRINTING
        duet.forgets_replies = True
        duet.end(1620)
        link.refresh()
        assert (link.status.state, link.status.job) == (JobState.FINISHED, "cube.gcode")


def test_version_2_says_how_a_job_ended_only_while_it_is_followed(duet: FakeDuet) -> None:
    duet.version_2 = True
    for duration, state in ((3700, JobState.FINISHED), (0, JobState.CANCELLED)):
        duet.print_file(CUBE)
        with rrf(duet).link() as link:
            duet.end(duration)
            link.refresh()
            assert (link.status.state, link.status.job) == (state, "cube.gcode")
    duet.forgets_replies = True
    duet.print_file(CUBE)
    with rrf(duet).link() as link:
        duet.end(3700)
        link.refresh()
        assert (link.status.state, link.status.job) == (JobState.ENDED, "cube.gcode")
    with rrf(duet).link() as link:
        assert (link.status.state, link.status.job) == (JobState.IDLE, None)


def test_an_end_that_version_2_does_not_explain_is_not_reported_as_a_failure(
    duet: FakeDuet,
) -> None:
    duet.version_2 = True
    tracker = Tracker()
    duet.print_file(CUBE)
    with rrf(duet).link() as link:
        tracker.observe(link.status, datetime.now(UTC))
        duet.forgets_replies = True
        duet.end(3700)
        link.refresh()
        [event] = tracker.observe(link.status, datetime.now(UTC))
    assert (event.kind, event.title) == (Kind.JOB_ENDED, "Print ended: cube.gcode")
