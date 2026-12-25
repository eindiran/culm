"""
Tests for homing and leveling a Klipper printer, with Moonraker replaced by a fake.
"""

from collections.abc import Iterator

import pytest

from culm import cli
from culm.backends.klipper import printer as printer_module
from culm.backends.klipper.printer import KlipperPrinter
from culm.errors import PrinterError
from moonraker_fake import FakeMoonraker


@pytest.fixture
def moonraker() -> Iterator[FakeMoonraker]:
    fake = FakeMoonraker()
    fake.start()
    yield fake
    fake.close()


@pytest.fixture
def printer(moonraker: FakeMoonraker, monkeypatch: pytest.MonkeyPatch) -> KlipperPrinter:
    """
    The printer behind the fake, which the commands get too.
    """
    found = KlipperPrinter("voron", "127.0.0.1", 5.0, port=moonraker.port)
    monkeypatch.setattr(cli, "open_printer", lambda *_settings: found)
    monkeypatch.setenv(cli.HOST_VARIABLE, "127.0.0.1")
    return found


def _range(retry: int, probed: float) -> str:
    return f"// Retries: {retry}/5 Probed points range: {probed:.6f} tolerance: 0.007500"


def test_home_runs_g28_and_status_reports_the_axes(
    moonraker: FakeMoonraker, printer: KlipperPrinter
) -> None:
    with printer.link() as link:
        assert "homed axes: none" in link.status.lines()
    result = cli.run(["home"])
    assert (result.code, result.lines, moonraker.scripts) == (0, ["homed"], ["G28"])
    with printer.link() as link:
        assert link.status.summary()["homed_axes"] == "xyz"
        assert "homed axes: x y z" in link.status.lines()


@pytest.mark.parametrize("state", ["printing", "paused"])
@pytest.mark.parametrize("command", ["home", "level"])
def test_nothing_moves_during_a_job(
    moonraker: FakeMoonraker, printer: KlipperPrinter, state: str, command: str
) -> None:
    moonraker.sections["z_tilt"] = {}
    moonraker.objects["print_stats"].update(state=state, filename="cube.gcode")
    result = cli.run([command])
    assert (result.code, moonraker.scripts) == (1, [])
    assert result.lines == [f"not sent: the printer is {state}"]


def test_nothing_moves_on_a_klipper_that_has_shut_down(
    moonraker: FakeMoonraker, printer: KlipperPrinter
) -> None:
    moonraker.objects["webhooks"].update(state="shutdown", state_message="Lost MCU\nMore")
    result = cli.run(["home"])
    assert (result.code, moonraker.scripts) == (1, [])
    assert result.lines == ["not sent: Klipper is not ready: shutdown: Lost MCU"]


@pytest.mark.parametrize(
    ("section", "command"),
    [("z_tilt", "Z_TILT_ADJUST"), ("quad_gantry_level", "QUAD_GANTRY_LEVEL")],
)
def test_level_runs_what_the_config_has_and_reports_this_runs_ranges(
    moonraker: FakeMoonraker, printer: KlipperPrinter, section: str, command: str
) -> None:
    moonraker.sections[section] = {"retries": 5}
    moonraker.objects["toolhead"]["homed_axes"] = "xyz"
    moonraker.console = [(50.0, _range(0, 1.5))]
    moonraker.prints = [_range(0, 0.609), "// probe at 1,2 is z=3", _range(1, 0.0025)]
    result = cli.run(["level"])
    assert (result.code, moonraker.scripts) == (0, [command])
    assert result.lines == [f"{command} done, probed range 0.609 -> 0.0025 mm, tolerance 0.0075 mm"]
    assert result.document["reply"] == {
        "result": "ok",
        "ran": command,
        "probed_ranges_mm": [0.609, 0.0025],
        "tolerance_mm": 0.0075,
    }


def test_level_homes_first_where_an_axis_is_not_homed(
    moonraker: FakeMoonraker, printer: KlipperPrinter
) -> None:
    moonraker.sections["z_tilt"] = {}
    moonraker.objects["toolhead"]["homed_axes"] = "xy"
    result = cli.run(["level"])
    assert (result.code, moonraker.scripts) == (0, ["G28\nZ_TILT_ADJUST"])
    assert result.lines == ["Z_TILT_ADJUST done"]


def test_a_failed_leveling_gives_klippers_reason_and_the_ranges(
    moonraker: FakeMoonraker, printer: KlipperPrinter
) -> None:
    moonraker.sections["z_tilt"] = {"retries": 1}
    moonraker.prints = [_range(0, 0.6), _range(1, 0.5)]
    moonraker.refuses["script"] = "Too many retries"
    result = cli.run(["level"])
    assert result.code == 1
    [line] = result.lines
    assert "Too many retries, probed range 0.6 -> 0.5 mm" in line


def test_a_printer_without_a_leveling_section_is_an_error(
    moonraker: FakeMoonraker, printer: KlipperPrinter
) -> None:
    with pytest.raises(PrinterError, match=r"no \[quad_gantry_level\] or \[z_tilt\]"):
        cli.run(["level"])
    assert moonraker.scripts == []


def test_homing_that_outlasts_the_wait_says_the_printer_may_still_move(
    moonraker: FakeMoonraker, printer: KlipperPrinter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(printer_module, "_MOTION_TIMEOUT_S", 0.1)
    quick = KlipperPrinter("voron", "127.0.0.1", 0.1, port=moonraker.port)
    with quick.link() as link:
        moonraker.answers_after_s = 0.4
        with pytest.raises(PrinterError, match="may still be moving"):
            link.home()
