"""
Tests for pausing a Klipper job after a layer, with Moonraker replaced by a fake.
"""

from collections.abc import Iterator

import pytest

from culm import cli
from culm.backends.klipper import printer as printer_module
from culm.backends.klipper.gcode import layer_end
from culm.backends.klipper.printer import KlipperPrinter
from culm.errors import PrinterError
from moonraker_fake import FakeMoonraker

START = b"; layer_change_gcode = ;LAYER_CHANGE\nG28\n"
FIRST = b";LAYER_CHANGE\n;Z:0.2\n;BEFORE_LAYER_CHANGE\nG1 X1 E1\n"
SECOND = b";LAYER_CHANGE\n;Z:0.4\nG1 X2 E1\n"
PART = START + FIRST + SECOND
SECOND_BEGINS = len(START + FIRST)


@pytest.fixture
def moonraker(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeMoonraker]:
    """
    A printer that prints `part.gcode`, and that the commands act on.
    """
    monkeypatch.setattr(printer_module, "POLL_BUSY_S", 0.01)
    monkeypatch.setattr(printer_module, "POLL_IDLE_S", 0.01)
    fake = FakeMoonraker(files={"part.gcode": PART})
    fake.objects["print_stats"].update(state="printing", filename="part.gcode")
    fake.objects["virtual_sdcard"]["file_position"] = 0
    fake.start()
    found = KlipperPrinter("voron", "127.0.0.1", 5.0, port=fake.port)
    monkeypatch.setattr(cli, "open_printer", lambda *_settings: found)
    monkeypatch.setenv(cli.HOST_VARIABLE, "127.0.0.1")
    yield fake
    fake.close()


@pytest.mark.parametrize("size", [1, 7, 1000])
def test_a_layer_ends_where_the_marker_of_the_next_one_begins(size: int) -> None:
    pieces = [PART[at : at + size] for at in range(0, len(PART), size)]
    assert layer_end(pieces, 1) == (SECOND_BEGINS, 1)
    assert layer_end(pieces, 2) == (None, 2)


@pytest.mark.parametrize(
    "text",
    [
        b";LAYER_COUNT:2\n;LAYER:0\nG1 X1\n;LAYER:1\nG1 X2\n",
        b"; CHANGE_LAYER\nG1 X1\n; CHANGE_LAYER\nG1 X2\n",
        b";LAYER_CHANGE\r\nG1 X1\r\n;LAYER_CHANGE\r\nG1 X2\r\n",
    ],
)
def test_the_markers_of_other_slicers_are_known(text: bytes) -> None:
    end, _ = layer_end([text], 1)
    assert end is not None
    assert text[end:].count(b"G1") == 1


def test_the_file_is_read_no_further_than_the_layer() -> None:
    def pieces() -> Iterator[bytes]:
        yield PART
        pytest.fail("read on")

    assert layer_end(pieces(), 1) == (SECOND_BEGINS, 1)


def test_pause_waits_for_the_layer(moonraker: FakeMoonraker) -> None:
    moonraker.script = [
        {"virtual_sdcard": {"file_position": position}}
        for position in (10, SECOND_BEGINS - 1, SECOND_BEGINS)
    ]
    result = cli.run(["pause", "--after-layer=1", "--job=part.gcode"])
    assert (result.code, result.lines) == (0, ["paused after layer 1"])
    assert (result.document["paused"], result.document["timed_out"]) == (True, False)
    assert moonraker.script == []
    assert len(moonraker.asked("GET /server/files/gcodes/part.gcode")) == 1
    assert len(moonraker.asked("POST /printer/print/pause")) == 1


def test_a_layer_that_is_not_done_in_time_pauses_nothing(moonraker: FakeMoonraker) -> None:
    result = cli.run(["pause", "--after-layer=1", "--minutes=0.001"])
    assert (result.code, result.document["timed_out"]) == (3, True)
    assert moonraker.asked("POST /printer/print") == []


def test_another_job_is_not_paused(moonraker: FakeMoonraker) -> None:
    moonraker.objects["virtual_sdcard"]["file_position"] = len(PART)
    result = cli.run(["pause", "--after-layer=1", "--job=next.gcode", "--minutes=0.001"])
    assert (result.code, result.document["job"]) == (3, "part.gcode")
    assert moonraker.asked("POST /printer/print") == []


def test_a_job_that_ends_first_is_not_paused(moonraker: FakeMoonraker) -> None:
    moonraker.script = [{}, {"print_stats": {"state": "cancelled"}}]
    result = cli.run(["pause", "--after-layer=1"])
    assert (result.code, result.lines) == (
        1,
        ["not paused: the printer is idle, its last job ended in cancelled"],
    )
    assert moonraker.asked("POST /printer/print") == []


@pytest.mark.parametrize(
    ("content", "message"),
    [(PART, "marks 2 layers"), (b"G28\nG1 X1\n", "does not mark its layers")],
)
def test_a_file_without_a_next_layer_is_an_error(
    moonraker: FakeMoonraker, content: bytes, message: str
) -> None:
    moonraker.files["part.gcode"] = content
    with pytest.raises(PrinterError, match=f"{message}: it cannot pause after layer 2"):
        cli.run(["pause", "--after-layer=2"])
    assert moonraker.asked("POST /printer/print") == []


def test_the_options_of_a_layer_need_one(moonraker: FakeMoonraker) -> None:
    with pytest.raises(PrinterError, match="go with --after-layer"):
        cli.run(["pause", "--job=part.gcode"])
    assert moonraker.requests == []
