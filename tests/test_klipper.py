"""
Tests for the Klipper backend, with Moonraker replaced by a server on the loopback
interface that answers as Moonraker's documentation describes.
"""

import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from culm import cli
from culm.backends.base import JobState, StoredFile
from culm.backends.klipper import printer as printer_module
from culm.backends.klipper.moonraker import Moonraker
from culm.backends.klipper.printer import KlipperPrinter, resolve_address
from culm.errors import PrinterError
from culm.watcher import EventLog, Settings, Watcher
from fakes import toml_string
from moonraker_fake import FRAME, FakeMoonraker

PRUSA_SUMMARY = """\
; filament used [g] = 3.68
; total filament used [g] = 3.68
; estimated printing time (normal mode) = 1h 2m 5s
; filament_type = PETG
; nozzle_diameter = 0.4
; printer_model = MK4
"""
# What the user says is loaded: the filament the file is sliced for.
PETG = "--loaded-filament=PETG"


@pytest.fixture
def moonraker() -> Iterator[FakeMoonraker]:
    fake = FakeMoonraker()
    fake.start()
    yield fake
    fake.close()


@pytest.fixture(autouse=True)
def quick_polls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(printer_module, "POLL_BUSY_S", 0.01)
    monkeypatch.setattr(printer_module, "POLL_IDLE_S", 0.01)


@pytest.fixture
def config(moonraker: FakeMoonraker, tmp_path: Path) -> Callable[..., str]:
    """
    Factory for the `--config` option of a file whose only printer is the fake Moonraker.
    """

    def write(more: str = "", *, limits: str = "") -> str:
        path = tmp_path / "config.toml"
        path.write_text(
            f'[printers.voron]\nbackend = "klipper"\nhost = "127.0.0.1"\n'
            f"port = {moonraker.port}\n{more}\n[limits]\n{limits}\n"
            f"[watcher]\ndata_dir = {toml_string(tmp_path / 'watcher')}\n",
            encoding="utf-8",
        )
        return f"--config={path}"

    return write


@pytest.fixture
def gcode(tmp_path: Path) -> Path:
    path = tmp_path / "cube.gcode"
    path.write_text(f"G28\nG1 X10 Y10 E1\n{PRUSA_SUMMARY}", encoding="utf-8")
    return path


def klipper(moonraker: FakeMoonraker, **options: object) -> KlipperPrinter:
    return KlipperPrinter("voron", "127.0.0.1", 5.0, port=moonraker.port, **options)  # ty: ignore[invalid-argument-type]


def printing(moonraker: FakeMoonraker, **stats: object) -> None:
    moonraker.objects["print_stats"].update(
        state="printing", filename="cube.gcode", print_duration=600.0, **stats
    )


def test_a_printing_job_is_reported_in_the_terms_every_backend_uses(
    moonraker: FakeMoonraker,
) -> None:
    printing(moonraker, info={"total_layer": 50, "current_layer": 12})
    moonraker.objects["display_status"].update(progress=0.25, message="Layer 12")
    moonraker.objects["virtual_sdcard"]["progress"] = 0.2
    moonraker.objects["extruder"].update(temperature=219.6, target=220.0)
    moonraker.metadata["cube.gcode"] = {"estimated_time": 2400.0}
    with klipper(moonraker).link() as link:
        status = link.status
    assert (status.state, status.printer_state) == (JobState.PRINTING, "printing")
    assert (status.job, status.stage) == ("cube.gcode", "Layer 12")
    # The slicer's 2400 s less the 600 s printed.
    assert (status.percent, status.layer, status.layers, status.minutes_left) == (25, 12, 50, 30)
    assert status.lines() == [
        "printer, firmware v0.14.0",
        "state: printing",
        "job: cube.gcode, 25%, layer 12 of 50, 30 min left",
        "nozzle 219.6 of 220 C, bed 23.1 C",
        "homed axes: none",
    ]
    assert moonraker.asked("GET /server/files/metadata") == [
        "GET /server/files/metadata?filename=cube.gcode"
    ]


def test_the_time_left_comes_from_the_progress_when_the_file_has_no_estimate(
    moonraker: FakeMoonraker,
) -> None:
    printing(moonraker)
    moonraker.objects["display_status"]["progress"] = None
    moonraker.objects["virtual_sdcard"]["progress"] = 0.2
    with klipper(moonraker).link() as link:
        # 600 s for a fifth of the file leaves 2400 s.
        assert (link.status.percent, link.status.minutes_left) == (20, 40)
    moonraker.objects["print_stats"]["state"] = "complete"
    with klipper(moonraker).link() as link:
        assert (link.status.state, link.status.minutes_left) == (JobState.FINISHED, None)


def test_a_job_that_has_just_begun_does_not_show_the_progress_of_the_job_before(
    moonraker: FakeMoonraker,
) -> None:
    # What a simulated printer reported when a job followed one that had ended at 100%.
    printing(moonraker)
    moonraker.objects["display_status"]["progress"] = 1.0
    moonraker.objects["virtual_sdcard"]["progress"] = 0.0
    with klipper(moonraker).link() as link:
        assert link.status.percent == 0


def test_a_klipper_that_shut_down_is_a_status_with_a_health_message(
    moonraker: FakeMoonraker,
) -> None:
    printing(moonraker)
    moonraker.objects["webhooks"].update(
        state="shutdown", state_message="MCU 'mcu' shutdown: Heater extruder not heating\nOnce..."
    )
    with klipper(moonraker).link() as link:
        status, problems = link.status, link.problems()
    complaint = "Klipper shutdown: MCU 'mcu' shutdown: Heater extruder not heating"
    assert (status.state, status.health) == (JobState.PRINTING, frozenset({complaint}))
    assert problems == [
        "Klipper is not ready: shutdown: MCU 'mcu' shutdown: Heater extruder not heating",
        "the printer is not idle: its state is printing",
    ]


def test_a_klipper_that_is_starting_or_away_cannot_be_followed(moonraker: FakeMoonraker) -> None:
    moonraker.objects["webhooks"]["state"] = "startup"
    with pytest.raises(PrinterError, match="Klipper is not ready: its state is startup"):
        klipper(moonraker).link()
    moonraker.klippy_connected = False
    with pytest.raises(PrinterError, match="not connected to Moonraker: klippy_state is disc"):
        klipper(moonraker).link()


def test_a_printer_cfg_without_the_sections_moonraker_needs_takes_no_job(
    moonraker: FakeMoonraker,
) -> None:
    for name in ("print_stats", "virtual_sdcard", "pause_resume"):
        moonraker.objects[name] = {}
    with klipper(moonraker).link() as link:
        assert link.status.state is None
        assert link.problems() == [
            "printer.cfg has no [virtual_sdcard]: Klipper cannot print a file",
            "printer.cfg has no [pause_resume]: a job could not be paused or cancelled",
        ]


def test_the_api_key_goes_with_each_request_and_a_refusal_says_what_to_set(
    moonraker: FakeMoonraker, tmp_path: Path
) -> None:
    moonraker.api_key = "a2V5LW9mLW1vb25yYWtlcg"
    with pytest.raises(PrinterError, match=r"refused the request \(401\).*trusted_clients"):
        klipper(moonraker).link()
    (tmp_path / "key").write_text(f"{moonraker.api_key}\n", encoding="utf-8")
    with klipper(moonraker, api_key_file=tmp_path / "key").link() as link:
        assert link.status.state is JobState.IDLE
    with pytest.raises(PrinterError, match="no API key file"):
        klipper(moonraker, api_key_file=tmp_path / "absent").preflight()


def test_what_answers_at_the_address_has_to_be_moonraker(moonraker: FakeMoonraker) -> None:
    moonraker.api_key = None
    api = Moonraker("127.0.0.1", moonraker.port)
    with pytest.raises(PrinterError, match="did not answer as Moonraker does"):
        api.request("GET", "/webcam/")
    with pytest.raises(PrinterError, match="Moonraker answered 404: Not Found"):
        api.request("GET", "/server/nothing")
    moonraker.answers_after_s = 0.5
    slow = Moonraker("127.0.0.1", moonraker.port, timeout_s=0.1)
    with pytest.raises(PrinterError, match=r"did not answer /server/info within 0\.1 s"):
        slow.request("GET", "/server/info")
    moonraker.close()
    moonraker.start()
    with pytest.raises(
        PrinterError, match=r"cannot reach Moonraker at 127\.0\.0\.1.* still its address"
    ):
        api.request("GET", "/server/info")


def test_files_are_listed_and_deleted_by_their_path(moonraker: FakeMoonraker) -> None:
    moonraker.files.update({"b.gcode": b"12", "sub dir/a.gcode": b"1"})
    printer = klipper(moonraker)
    assert printer.files() == [StoredFile("b.gcode", 2), StoredFile("sub dir/a.gcode", 1)]
    printer.delete("sub dir/a.gcode")
    assert list(moonraker.files) == ["b.gcode"]
    assert moonraker.asked("DELETE") == ["DELETE /server/files/gcodes/sub%20dir/a.gcode"]
    for name in ("", "../printer.cfg", "a//b.gcode", "sub\\a.gcode"):
        with pytest.raises(PrinterError, match="not the name of a file"):
            printer.delete(name)
    assert len(moonraker.asked("DELETE")) == 1


def test_an_upload_arrives_whole_with_its_checksum(
    moonraker: FakeMoonraker, tmp_path: Path
) -> None:
    # Longer than the piece in which a file is sent.
    content = os.urandom(2_500_000)
    local = tmp_path / "part.gcode"
    local.write_bytes(content)
    assert klipper(moonraker).upload(local, "part.gcode") == StoredFile("part.gcode", len(content))
    assert moonraker.files == {"part.gcode": content}
    assert moonraker.checksums == [True]
    moonraker.stores_short = True
    with pytest.raises(PrinterError, match=r"2499999 bytes on the printer, 2500000 locally"):
        klipper(moonraker).upload(local, "part.gcode")
    with pytest.raises(PrinterError, match=r"its name must end in \.gcode"):
        klipper(moonraker).upload(local, "part.gcode.3mf")


def test_an_upload_answer_without_a_size_is_checked_against_the_file_list(
    moonraker: FakeMoonraker, tmp_path: Path
) -> None:
    local = tmp_path / "part.gcode"
    local.write_bytes(b"G1 X1\n")
    moonraker.states_size = False
    assert klipper(moonraker).upload(local, "part.gcode") == StoredFile("part.gcode", 6)
    moonraker.stores_short = True
    with pytest.raises(PrinterError, match=r"5 bytes on the printer, 6 locally"):
        klipper(moonraker).upload(local, "part.gcode")


def test_status_says_whether_the_printer_can_take_a_job(
    moonraker: FakeMoonraker, config: Callable[..., str]
) -> None:
    result = cli.run(["status", config()])
    assert result.lines == [
        "printer, firmware v0.14.0",
        "state: standby (idle)",
        "nozzle 24.9 C, bed 23.1 C",
        "homed axes: none",
        "ready for a job",
    ]
    summary = result.document["summary"]
    assert isinstance(summary, dict)
    assert (result.document["backend"], summary["state"]) == ("klipper", "idle")
    assert (summary["klippy_state"], summary["moonraker"]) == ("ready", "v0.11.0")
    printing(moonraker)
    assert cli.run(["status", config()]).lines[-1] == (
        "not ready: the printer is not idle: its state is printing"
    )


def test_check_compares_the_file_with_the_model_the_nozzle_and_the_limits(
    moonraker: FakeMoonraker, config: Callable[..., str], gcode: Path
) -> None:
    result = cli.run(["check", str(gcode), PETG, config()])
    assert (result.code, result.lines[-1]) == (0, "no problems found")
    # The file names no build plate, and gets no line for one.
    assert not [line for line in result.lines if line.startswith("bed type")]
    job = result.document["job"]
    assert isinstance(job, dict)
    assert (job["print_minutes"], job["filament_grams"], job["filament_types"]) == (
        62,
        3.68,
        ["PETG"],
    )
    moonraker.nozzle_diameter = 0.6
    unfit = cli.run(
        ["check", str(gcode), PETG, config('model = "Voron 2.4"', limits="max_print_minutes = 30")]
    )
    assert (unfit.code, unfit.document["problems"]) == (
        1,
        [
            "the file is sliced for MK4, the printer is a Voron 2.4",
            "the file is sliced for a 0.4 mm nozzle, printer.cfg gives 0.6 mm",
            "the print takes 62 min 5 s, the limit is 30 min",
        ],
    )
    with pytest.raises(PrinterError, match="holds one plate"):
        cli.run(["check", str(gcode), "--plate=2", config()])


def test_a_print_whose_loaded_filament_nobody_named_is_refused(
    moonraker: FakeMoonraker, config: Callable[..., str], gcode: Path
) -> None:
    for command in (["check"], ["print", "--user-approved"]):
        result = cli.run([*command, str(gcode), config()])
        assert result.code == 1
        assert result.document["filaments"] == []
        assert result.document["problems"] == [
            "the printer does not report which filament is loaded: ask the user, and pass "
            "what they say with --loaded-filament"
        ]
    assert moonraker.files == {}
    assert moonraker.asked("POST /printer/print") == []


def test_the_filament_the_user_names_is_compared_with_the_files(
    moonraker: FakeMoonraker, config: Callable[..., str], gcode: Path
) -> None:
    other = cli.run(["print", str(gcode), "--loaded-filament=PLA", "--user-approved", config()])
    assert (other.code, other.document["problems"]) == (
        1,
        ["the file is sliced for PETG, the user says PLA is loaded"],
    )
    assert moonraker.files == {}
    variant = cli.run(["check", str(gcode), "--loaded-filament=PETG-CF", config()])
    assert (variant.code, variant.document["warnings"]) == (
        0,
        ["the file is sliced for PETG, the user says PETG-CF is loaded"],
    )
    assert "prints with: the user says PETG-CF is loaded" in variant.lines
    with pytest.raises(PrinterError, match="is not a material, such as PETG"):
        cli.run(["check", str(gcode), "--loaded-filament= ", config()])


def test_print_without_approval_uploads_and_starts_nothing(
    moonraker: FakeMoonraker, config: Callable[..., str], gcode: Path
) -> None:
    result = cli.run(["print", str(gcode), PETG, config()])
    assert (result.code, result.document["approval_missing"]) == (1, True)
    assert moonraker.files == {}
    assert moonraker.asked("POST /printer/print") == []


def test_an_approved_print_uploads_the_file_and_then_starts_it(
    moonraker: FakeMoonraker, config: Callable[..., str], gcode: Path
) -> None:
    result = cli.run(["print", str(gcode), PETG, "--user-approved", config()])
    assert (result.code, result.lines[-2:]) == (
        0,
        ["uploaded as cube.gcode", "started: Moonraker answered ok"],
    )
    assert moonraker.files == {"cube.gcode": gcode.read_bytes()}
    acted = [
        request for request in moonraker.requests if "upload" in request or "/print/" in request
    ]
    assert acted == ["POST /server/files/upload", "POST /printer/print/start"]
    assert (result.document["started"], result.document["job"]) == (True, "cube.gcode")
    assert (result.document["state"], result.document["reply"]) == ("printing", {"result": "ok"})


def test_a_printer_that_took_another_job_while_the_file_went_up_is_sent_no_start(
    moonraker: FakeMoonraker, config: Callable[..., str], gcode: Path
) -> None:
    # The status at the check is idle; the one asked for before the start is not.
    moonraker.script = [{}, {"print_stats": {"state": "printing", "filename": "other.gcode"}}]
    result = cli.run(["print", str(gcode), PETG, "--user-approved", config()])
    assert (result.code, result.document["started"]) == (1, False)
    assert result.lines[-1] == (
        "not started: not sent: the printer is not idle: its state is printing"
    )
    assert moonraker.asked("POST /printer/print") == []


def test_a_start_that_moonraker_refuses_is_reported_with_its_reason(
    moonraker: FakeMoonraker, config: Callable[..., str], gcode: Path
) -> None:
    moonraker.refuses["start"] = "Print Start Failed: file not found"
    result = cli.run(["print", str(gcode), PETG, "--user-approved", config()])
    assert (result.code, result.document["started"]) == (1, False)
    assert result.lines[-1] == (
        "not started: Moonraker answered 400: Print Start Failed: file not found"
    )


def test_pause_resume_and_stop_reach_moonraker_and_a_refusal_exits_1(
    moonraker: FakeMoonraker, config: Callable[..., str]
) -> None:
    printing(moonraker)
    states = []
    for command in ("pause", "resume", "stop"):
        result = cli.run([command, config()])
        assert (result.code, result.document["reply"]) == (0, {"result": "ok"})
        states.append(moonraker.objects["print_stats"]["state"])
    assert states == ["paused", "printing", "cancelled"]
    assert moonraker.asked("POST /printer/print") == [
        "POST /printer/print/pause",
        "POST /printer/print/resume",
        "POST /printer/print/cancel",
    ]
    moonraker.refuses["resume"] = "Print is not paused, resume aborted"
    refused = cli.run(["resume", config()])
    assert (refused.code, refused.lines) == (
        1,
        ["Moonraker answered 400: Print is not paused, resume aborted"],
    )


@pytest.mark.parametrize(
    ("ends", "state", "code"), [("complete", "finished", 0), ("cancelled", "cancelled", 1)]
)
def test_watch_follows_a_job_to_its_end(
    moonraker: FakeMoonraker, config: Callable[..., str], ends: str, state: str, code: int
) -> None:
    printing(moonraker, info={"total_layer": 2, "current_layer": 1})
    moonraker.script = [
        {},
        {"print_stats": {"info": {"total_layer": 2, "current_layer": 2}}},
        {"print_stats": {"state": ends}},
    ]
    result = cli.run(["watch", "--minutes=1", "--job=cube.gcode", "--json", config()])
    assert (result.code, result.lines) == (code, [f"the job ended in {ends}"])
    assert (result.document["state"], result.document["timed_out"]) == (state, False)
    changes = result.document["changes"]
    assert isinstance(changes, list)
    assert [(change["state"], change["layer"]) for change in changes] == [
        ("printing", 1),
        ("printing", 2),
        (state, 2),
    ]


def test_snapshot_saves_the_frame_of_the_first_webcam_that_is_on(
    moonraker: FakeMoonraker, config: Callable[..., str], tmp_path: Path
) -> None:
    address = f"http://127.0.0.1:{moonraker.port}/webcam/?action=snapshot"
    moonraker.webcams = [
        {"name": "off", "enabled": False, "snapshot_url": "http://127.0.0.1:9/off"},
        {"name": "bed", "enabled": True, "snapshot_url": address},
    ]
    image = tmp_path / "bed.jpg"
    result = cli.run(["snapshot", str(image), config()])
    assert (image.read_bytes(), result.document["bytes"]) == (FRAME, len(FRAME))
    assert moonraker.asked("GET /webcam") == ["GET /webcam/?action=snapshot"]

    moonraker.frame_type = "text/html"
    with pytest.raises(PrinterError, match=r"no camera frame: .* answered text/html"):
        cli.run(["snapshot", str(image), config()])
    assert image.read_bytes() == FRAME
    with pytest.raises(PrinterError, match="not implemented: saving a Klipper camera frame as PNG"):
        cli.run(["snapshot", str(tmp_path / "bed.png"), config()])
    moonraker.webcams = []
    with pytest.raises(PrinterError, match="lists no webcam with a snapshot address"):
        cli.run(["snapshot", str(image), config()])


def _warnings(gcode: Path, config: str) -> object:
    return cli.run(["check", str(gcode), PETG, config]).document["warnings"]


def test_check_warns_of_commands_the_printer_does_not_have(
    moonraker: FakeMoonraker, config: Callable[..., str], tmp_path: Path
) -> None:
    file = tmp_path / "part.gcode"
    lines = "print_start BED=60\nG28\nM117 HELLO THERE\nT0\n;COMMENT\n  EXCLUDE_OBJECT_START NAME=a"
    file.write_text(f"{PRUSA_SUMMARY}{lines}", encoding="utf-8")
    # The printer says nothing about its commands.
    assert _warnings(file, config()) == []
    moonraker.help = {"PRINT_START": "G-Code macro"}
    excluded = ["commands the printer does not list, which Klipper skips: EXCLUDE_OBJECT_START"]
    assert _warnings(file, config()) == excluded
    # A newer Klipper lists the commands without a help text too.
    every = {"PRINT_START": {}, "EXCLUDE_OBJECT_START": {}, "G28": {}}
    moonraker.objects["gcode"] = {"commands": every}
    assert _warnings(file, config()) == []
    # One that has shut down lists only what works in that state.
    moonraker.objects["gcode"] = {"commands": {"STATUS": {}}}
    moonraker.objects["webhooks"]["state"] = "shutdown"
    assert _warnings(file, config()) == []


def test_a_warning_names_five_missing_commands(
    moonraker: FakeMoonraker, config: Callable[..., str], tmp_path: Path
) -> None:
    file = tmp_path / "part.gcode"
    file.write_text(PRUSA_SUMMARY + "".join(f"WORD_{n}\n" for n in range(7)), encoding="utf-8")
    moonraker.help = {"PRINT_START": "G-Code macro"}
    [warning] = cli.run(["check", str(file), PETG, config()]).document["warnings"]  # ty: ignore[not-iterable]
    assert "WORD_0, WORD_1, WORD_2, WORD_3, WORD_4 and 2 more" in warning


def test_the_cameras_key_goes_to_the_camera_alone(
    moonraker: FakeMoonraker, config: Callable[..., str], tmp_path: Path
) -> None:
    image, key = tmp_path / "bed.jpg", tmp_path / "camera_key"
    key.write_text("camera-key\n", encoding="utf-8")
    moonraker.camera_key = "camera-key"
    url = f'snapshot_url = "http://127.0.0.1:{moonraker.port}/webcam/own"\n'
    with pytest.raises(PrinterError, match=r"answered 401 .*snapshot_key_file"):
        cli.run(["snapshot", str(image), config(url)])
    key_file = f"snapshot_key_file = {toml_string(key)}"
    cli.run(["snapshot", str(image), config(url + key_file)])
    assert (image.read_bytes(), moonraker.camera_keys) == (FRAME, [None, "camera-key"])
    moonraker.webcams = [{"name": "bed", "enabled": True, "snapshot_url": "/webcam/listed"}]
    with pytest.raises(PrinterError, match="needs snapshot_url"):
        cli.run(["snapshot", str(image), config(key_file)])
    assert len(moonraker.camera_keys) == 2


def test_moonrakers_key_does_not_go_to_the_camera(
    moonraker: FakeMoonraker, config: Callable[..., str], tmp_path: Path
) -> None:
    key = tmp_path / "api_key"
    key.write_text("moonraker-key\n", encoding="utf-8")
    moonraker.api_key = "moonraker-key"
    url = f'snapshot_url = "http://127.0.0.1:{moonraker.port}/webcam/own"\n'
    options = f"{url}api_key_file = {toml_string(key)}"
    cli.run(["snapshot", str(tmp_path / "bed.jpg"), config(options)])
    assert moonraker.camera_keys == [None]


def test_the_printers_own_snapshot_address_is_used_before_moonrakers_list(
    moonraker: FakeMoonraker, config: Callable[..., str], tmp_path: Path
) -> None:
    own = f'snapshot_url = "http://127.0.0.1:{moonraker.port}/webcam/own"'
    cli.run(["snapshot", str(tmp_path / "bed.jpg"), config(own)])
    assert moonraker.asked("GET /webcam") == ["GET /webcam/own"]
    assert moonraker.asked("GET /server/webcams") == []


def test_a_webcam_address_without_a_host_is_on_the_printers_host() -> None:
    relative = "/webcam/?action=snapshot"
    assert resolve_address("voron.test", relative) == "http://voron.test/webcam/?action=snapshot"
    assert resolve_address("voron.test", relative, https=True).startswith("https://voron.test/")
    assert resolve_address("voron.test", "http://cam.test:8080/snap") == "http://cam.test:8080/snap"


@pytest.mark.parametrize("address", ["file:///etc/hosts", "ftp://host.test/frame.jpg", "frame.jpg"])
def test_only_an_http_address_is_fetched(address: str) -> None:
    with pytest.raises(PrinterError, match="not an http or https address"):
        Moonraker("voron.test").fetch(address)


class Notifications:
    """
    Records what the watcher asks to have sent.
    """

    def __init__(self) -> None:
        self.sent: list[tuple[str, int, Path | None]] = []

    def send(self, title: str, message: str, *, priority: int = 3, image: Path | None) -> None:
        del message
        self.sent.append((title, priority, image))


@pytest.mark.parametrize(
    ("ends", "kind", "title"),
    [
        ("complete", "job_finished", "Print finished: cube.gcode"),
        ("cancelled", "job_cancelled", "Print cancelled: cube.gcode"),
    ],
)
def test_the_watcher_logs_the_end_of_a_job_with_a_frame_and_notifies_without_urgency(
    moonraker: FakeMoonraker, tmp_path: Path, ends: str, kind: str, title: str
) -> None:
    printing(moonraker)
    moonraker.script = [{}, {"print_stats": {"state": ends}}]
    address = f"http://127.0.0.1:{moonraker.port}/webcam/?action=snapshot"
    sent = Notifications()
    watcher = Watcher(
        klipper(moonraker, snapshot_url=address), EventLog(tmp_path), sent, Settings()
    )
    watcher.run(lambda: bool(watcher.log.read()))
    [event] = watcher.log.read()
    assert (event["kind"], event["job"], event["printer"]) == (kind, "cube.gcode", "voron")
    frame = watcher.log.snapshots / str(event["snapshot"])
    assert frame.read_bytes() == FRAME
    assert sent.sent == [(title, 3, frame)]
