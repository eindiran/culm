"""
Tests for the PrusaLink backend, with the printer replaced by a server on the loopback
interface that answers as the firmware's source describes.
"""

import itertools
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from culm import cli
from culm.backends.base import JobState, StoredFile
from culm.backends.prusalink import printer as printer_module
from culm.backends.prusalink.printer import PrusaLinkPrinter, model_of
from culm.errors import PrinterError
from culm.watcher import Kind, Tracker
from prusalink_fake import PASSWORD, FakePrusa

SUMMARY = """\
; filament used [g] = 3.86
; estimated printing time (normal mode) = 17m 5s
; filament_type = PLA
; first_layer_bed_temperature = 60
; nozzle_diameter = 0.4
; printer_model = COREONE
"""


@pytest.fixture
def prusa() -> Iterator[FakePrusa]:
    fake = FakePrusa()
    fake.start()
    yield fake
    fake.close()


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("POLL_BUSY_S", "POLL_IDLE_S", "POLL_COMMAND_S"):
        monkeypatch.setattr(printer_module, name, 0.01)


@pytest.fixture
def password(tmp_path: Path) -> Path:
    path = tmp_path / "password"
    path.write_text(f"{PASSWORD}\n", encoding="utf-8")
    return path


@pytest.fixture
def printer(prusa: FakePrusa, password: Path) -> PrusaLinkPrinter:
    return PrusaLinkPrinter("core", "127.0.0.1", 5.0, port=prusa.port, password_file=password)


@pytest.fixture
def config(prusa: FakePrusa, password: Path, tmp_path: Path) -> Callable[..., str]:
    """
    Factory for the `--config` option of a file whose only printer is the fake one.
    """

    def write(more: str = "") -> str:
        path = tmp_path / "config.toml"
        path.write_text(
            f'[printers.core]\nbackend = "prusalink"\nhost = "127.0.0.1"\nport = {prusa.port}\n'
            f"password_file = '{password}'\n{more}\n",
            encoding="utf-8",
        )
        return f"--config={path}"

    return write


@pytest.fixture
def gcode(tmp_path: Path) -> Callable[..., Path]:
    def write(**changes: str) -> Path:
        path = tmp_path / "cube.gcode"
        lines: list[str] = [
            line for line in SUMMARY.splitlines() if line[2:].split(" =")[0] not in changes
        ]
        lines += [f"; {key} = {value}" for key, value in changes.items()]
        path.write_text("\n".join(["G28", "G1 X10 Y10 E1", *lines, ""]), encoding="utf-8")
        return path

    return write


def test_a_printing_job_is_reported_in_the_terms_every_backend_uses(
    prusa: FakePrusa, printer: PrusaLinkPrinter
) -> None:
    prusa.print_file("cube.gcode")
    prusa.progress, prusa.time_remaining = 25.0, 760
    with printer.link() as link:
        status = link.status
        assert link.problems() == ["the printer is not idle: its state is PRINTING"]
    assert (status.state, status.printer_state) == (JobState.PRINTING, "PRINTING")
    assert (status.job, status.percent, status.minutes_left) == ("cube.gcode", 25, 13)
    assert (status.nozzle_c, status.nozzle_target_c) == (214.8, 215)
    assert (status.bed_c, status.bed_target_c) == (59.9, 60)
    assert (status.model, status.firmware) == ("COREONE", "9.2.0+1234")
    assert (status.layer, status.layers) == (None, None)


@pytest.mark.parametrize(
    ("word", "job", "state"),
    [
        ("IDLE", None, JobState.IDLE),
        ("READY", None, JobState.IDLE),
        ("BUSY", None, JobState.IDLE),
        ("ATTENTION", None, JobState.IDLE),
        ("FINISHED", None, JobState.FINISHED),
        ("STOPPED", None, JobState.CANCELLED),
        ("ERROR", None, JobState.FAILED),
        ("PAUSED", "cube.gcode", JobState.PAUSED),
        ("ATTENTION", "cube.gcode", JobState.PAUSED),
        ("BUSY", "cube.gcode", JobState.BUSY),
    ],
)
def test_each_state_of_the_firmware_has_one_of_culms(
    prusa: FakePrusa, printer: PrusaLinkPrinter, word: str, job: str | None, state: JobState
) -> None:
    prusa.state, prusa.job = word, job
    with printer.link() as link:
        assert link.status.state is state
        takes_a_job = word in ("IDLE", "READY", "FINISHED", "STOPPED")
        assert (link.problems() == []) is takes_a_job


def test_what_needs_somebody_at_the_printer_is_a_problem(
    prusa: FakePrusa, printer: PrusaLinkPrinter
) -> None:
    prusa.state, prusa.drive = "ATTENTION", False
    with printer.link() as link:
        assert link.problems() == [
            "the printer asks for attention: its screen says what for",
            "the printer reports no USB drive: insert one",
        ]
        assert link.status.health == {"the printer asks for attention: its screen says what for"}


def test_a_link_remembers_the_job_that_the_printer_no_longer_names(
    prusa: FakePrusa, printer: PrusaLinkPrinter
) -> None:
    prusa.print_file("cube.gcode")
    tracker, kinds = Tracker(), []

    def look() -> None:
        link.refresh()
        now = datetime.now(UTC)
        kinds.extend((event.kind, event.job) for event in tracker.observe(link.status, now))

    with printer.link() as link:
        look()
        # A crash that the printer recovers from is not the end of the job.
        prusa.state, prusa.job = "BUSY", None
        look()
        prusa.state, prusa.job = "PRINTING", "cube.gcode"
        look()
        prusa.end("FINISHED")
        look()
        assert (link.status.job, link.status.percent) == ("cube.gcode", 100)
        prusa.end("IDLE")
        look()
        assert (link.status.state, link.status.job) == (JobState.IDLE, None)
        prusa.print_file("next.gcode")
        look()
        # Somebody dismissed the end at the printer before it was seen here.
        prusa.end("IDLE")
        look()
        assert link.status.state is JobState.ENDED
    assert kinds == [
        (Kind.JOB_FINISHED, "cube.gcode"),
        (Kind.JOB_STARTED, "next.gcode"),
        (Kind.JOB_ENDED, "next.gcode"),
    ]


def test_a_wrong_or_missing_password_says_where_to_find_it(
    prusa: FakePrusa, printer: PrusaLinkPrinter, password: Path, config: Callable[..., str]
) -> None:
    password.write_text("wrong", encoding="utf-8")
    with pytest.raises(PrinterError, match="refused the login: password_file") as refused:
        printer.link()
    assert "wrong" not in str(refused.value)
    with pytest.raises(PrinterError, match="needs a password_file"):
        PrusaLinkPrinter("core", "127.0.0.1", port=prusa.port).preflight()


def test_files_are_listed_from_every_directory_with_their_sizes(
    prusa: FakePrusa, printer: PrusaLinkPrinter
) -> None:
    prusa.files = {"b.gcode": b"12", "parts/a b.gcode": b"1", "parts/old/c.bgcode": b"123"}
    assert printer.files() == [
        StoredFile("b.gcode", 2),
        StoredFile("parts/a b.gcode", 1),
        StoredFile("parts/old/c.bgcode", 3),
    ]
    printer.delete("parts/a b.gcode")
    assert list(prusa.files) == ["b.gcode", "parts/old/c.bgcode"]
    with pytest.raises(PrinterError, match="answered 404"):
        printer.delete("absent.gcode")
    with pytest.raises(PrinterError, match="is not the name of a file"):
        printer.delete("../b.gcode")


def test_an_upload_replaces_a_file_and_arrives_whole_or_is_an_error(
    prusa: FakePrusa, printer: PrusaLinkPrinter, gcode: Callable[..., Path]
) -> None:
    file = gcode()
    prusa.files["a part.gcode"] = b"old"
    assert printer.upload(file, "a part.gcode").size == file.stat().st_size
    assert prusa.files["a part.gcode"] == file.read_bytes()
    prusa.stores_short = True
    with pytest.raises(PrinterError, match="bytes on the printer"):
        printer.upload(file, "a part.gcode")


def test_a_job_is_started_paused_resumed_and_stopped(
    prusa: FakePrusa, gcode: Callable[..., Path], config: Callable[..., str]
) -> None:
    file = gcode()
    done = cli.run(["print", str(file), "--user-approved", config()])
    assert (done.code, done.document["job"], done.document["state"]) == (
        0,
        "cube.gcode",
        "printing",
    )
    assert prusa.files["cube.gcode"] == file.read_bytes()
    for command, state in (("pause", "PAUSED"), ("resume", "PRINTING"), ("stop", "STOPPED")):
        assert cli.run([command, config()]).code == 0
        assert prusa.state == state
    assert prusa.commands == ["print cube.gcode", "pause", "resume", "stop"]


def test_print_without_approval_uploads_and_starts_nothing(
    prusa: FakePrusa, gcode: Callable[..., Path], config: Callable[..., str]
) -> None:
    result = cli.run(["print", str(gcode()), config()])
    assert (result.code, result.document["approval_missing"]) == (1, True)
    assert (prusa.files, prusa.commands) == ({}, [])


def test_a_question_before_the_print_is_passed_on(
    prusa: FakePrusa, gcode: Callable[..., Path], config: Callable[..., str]
) -> None:
    prusa.asks = True
    result = cli.run(["print", str(gcode()), "--user-approved", config()])
    assert (result.code, result.document["state"]) == (0, "paused")
    assert result.lines[-1].endswith("The printer asks for attention: its screen says what for")
    resumed = cli.run(["resume", config()])
    assert (resumed.code, prusa.commands) == (1, ["print cube.gcode"])


def test_a_command_that_does_not_fit_or_does_nothing_is_not_reported_as_done(
    prusa: FakePrusa, printer: PrusaLinkPrinter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(printer_module, "_COMMAND_TIMEOUT_S", 0.05)
    hasty = PrusaLinkPrinter(
        "core", "127.0.0.1", 0.05, port=prusa.port, password_file=printer.password_file
    )
    with hasty.link() as link:
        assert link.pause().detail == "not sent: the printer is IDLE and has no job"
        prusa.print_file("cube.gcode")
        link.refresh()
        assert "refused to resume: PrusaLink answered 409" in link.resume().detail
        prusa.ignores = {"pause"}
        reply = link.pause()
        assert (reply.accepted, "has not left the state PRINTING yet" in reply.detail) == (
            False,
            True,
        )
        # The job ends, and another one begins, before the link looks again.
        prusa.print_file("next.gcode")
        assert "refused to stop: PrusaLink answered 404" in link.stop().detail
    with pytest.raises(NotImplementedError, match="does not report the layer"):
        link.layer_done(1)


def test_a_printer_that_took_another_job_while_the_file_went_up_is_sent_no_start(
    prusa: FakePrusa, printer: PrusaLinkPrinter, gcode: Callable[..., Path]
) -> None:
    file = gcode()
    with printer.link() as link:
        printer.upload(file, file.name)
        prusa.print_file("other.gcode")
        started = link.start(file.name, printer.read_job(file))
    assert (started.accepted, prusa.commands) == (False, [])
    assert started.detail == "not sent: the printer is not idle: its state is PRINTING"


def test_a_watch_ends_with_the_job(
    prusa: FakePrusa, config: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    prusa.print_file("cube.gcode")
    looks = itertools.count()
    status = prusa._status

    def ends_soon() -> dict[str, object]:
        if next(looks) == 3:
            prusa.end("FINISHED")
        return status()

    monkeypatch.setattr(prusa, "_status", ends_soon)
    result = cli.run(["watch", "--job=cube.gcode", "--minutes=1", "--json", config()])
    assert (result.code, result.document["job"]) == (0, "cube.gcode")


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"nozzle_diameter": "0.6"}, "sliced for a 0.6 mm nozzle, the printer is set to 0.4 mm"),
        ({"filament_type": "PETG"}, "the file is sliced for PETG, the spool is PLA"),
    ],
)
def test_a_file_is_checked_against_the_nozzle_and_the_filament(
    prusa: FakePrusa,
    gcode: Callable[..., Path],
    config: Callable[..., str],
    changes: dict[str, str],
    problem: str,
) -> None:
    assert cli.run(["check", str(gcode()), config()]).document["problems"] == []
    result = cli.run(["check", str(gcode(**changes)), config()])
    [found] = result.document["problems"]  # ty: ignore[not-iterable]
    assert problem in found


def test_the_user_names_a_filament_that_the_printer_does_not_know(
    prusa: FakePrusa, gcode: Callable[..., Path], config: Callable[..., str]
) -> None:
    prusa.material = "---"
    file = str(gcode(filament_type="FLEX"))
    unknown = cli.run(["check", file, config()])
    assert "--loaded-filament" in str(unknown.document["problems"])
    assert cli.run(["check", file, "--loaded-filament=TPU", config()]).code == 0
    prusa.material, prusa.mmu = "PLA", True
    with_mmu = cli.run(["check", file, "--loaded-filament=TPU", config()])
    assert with_mmu.code == 0
    assert "the printer has an MMU" in str(with_mmu.document["warnings"])


def test_a_file_for_another_model_or_for_klipper_gets_a_warning(
    prusa: FakePrusa, gcode: Callable[..., Path], config: Callable[..., str]
) -> None:
    def warnings(file: Path, more: str = "") -> object:
        return cli.run(["check", str(file), config(more)]).document["warnings"]

    assert warnings(gcode()) == []
    assert warnings(gcode(printer_model="Prusa CORE One HF")) == []
    assert warnings(gcode(printer_model="COREONEL")) == [
        "the file is sliced for COREONEL, the printer is a COREONE"
    ]
    klipper = gcode()
    klipper.write_text(f"START_PRINT\n{klipper.read_text('utf-8')}", encoding="utf-8")
    assert "START_PRINT. Is the file sliced for Klipper?" in str(warnings(klipper))
    named = cli.run(["check", str(gcode(printer_model="MK4S")), config('model = "COREONE"')])
    assert named.document["problems"] == ["the file is sliced for MK4S, the printer is a COREONE"]


def test_a_models_variants_are_that_model() -> None:
    names = {
        "COREONEMMU3": "COREONE",
        "Prusa CORE One HF": "COREONE",
        "Prusa CORE One L": "COREONEL",
        "MK4IS": "MK4",
        "MK4SMMU3": "MK4S",
        "XL5": "XL",
    }
    assert {name: model_of(name) for name in names} == names
