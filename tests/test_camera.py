"""
Tests for reading the stream's address and taking a snapshot, with ffmpeg replaced by a fake.
"""

import json
import sys
from pathlib import Path

import pytest

from culm.camera import Camera, Stream, stream_of
from culm.connection import PrinterError

# An access code with characters that mean something in a URL.
CODE = "p@ss/w:rd"
STREAM = Stream(322, "/streaming/live/1")

# Stands in for ffmpeg. The directory it is in decides what it does: it writes an image,
# fails after printing the address it was given, does not return, ends without an image,
# or fails with half an image written. It leaves its arguments in args.json beside
# itself. Asked to describe its RTSP input, it lists a certificate option unless it is
# "old".
FAKE_FFMPEG = """#!{python}
import json, sys, time
from pathlib import Path
args = sys.argv[1:]
mode = Path(__file__).parent.name
if "-h" in args:
    sys.exit(print("" if mode == "old" else "  -tls_verify  <boolean>  Verify the peer"))
url = args[args.index("-i") + 1]
if mode == "fails":
    sys.exit(f"[rtsp] {{url}}: Server returned 401 Unauthorized")
if mode == "hangs":
    time.sleep(30)
Path(__file__).with_name("args.json").write_text(json.dumps(args))
output = Path(args[-1].removeprefix("file:"))
if mode == "half":
    output.write_bytes(b"half a fr")
    sys.exit("[rtsp] the stream ended")
if mode != "empty":
    output.write_bytes(b"frame")
"""


@pytest.fixture
def fake_ffmpeg(tmp_path: Path, request: pytest.FixtureRequest) -> str:
    """
    Path of a fake ffmpeg that behaves as the test's `mode` parameter says.
    """
    executable = tmp_path / getattr(request, "param", "works") / "ffmpeg"
    executable.parent.mkdir()
    executable.write_text(FAKE_FFMPEG.format(python=sys.executable), encoding="utf-8")
    executable.chmod(0o755)
    return str(executable)


def _arguments(fake_ffmpeg: str) -> list[str]:
    return json.loads(Path(fake_ffmpeg).with_name("args.json").read_text("utf-8"))


def test_stream_of_reads_port_and_path_from_the_status_report() -> None:
    status = {"ipcam": {"rtsp_url": "rtsps://192.0.2.7:322/streaming/live/1"}}
    assert stream_of(status) == Stream(322, "/streaming/live/1")
    assert stream_of({"ipcam": {"rtsp_url": "rtsps://192.0.2.7/live"}}) == Stream(322, "/live")


@pytest.mark.parametrize(
    "status",
    [{}, {"ipcam": {}}, {"ipcam": {"rtsp_url": "disable"}}, {"ipcam": {"rtsp_url": "rtsps://h"}}],
)
def test_stream_of_refuses_a_report_without_a_stream(status: dict[str, object]) -> None:
    with pytest.raises(PrinterError, match="LAN Only Liveview"):
        stream_of(status)


def test_stream_of_reports_a_malformed_address() -> None:
    with pytest.raises(PrinterError, match="malformed"):
        stream_of({"ipcam": {"rtsp_url": "rtsps://192.0.2.7:port/live"}})


def test_snapshot_gives_ffmpeg_the_stream_address_with_the_code_escaped(
    fake_ffmpeg: str, tmp_path: Path
) -> None:
    output = tmp_path / "frame.jpg"
    size = Camera("192.0.2.7", CODE, ffmpeg=fake_ffmpeg).snapshot(STREAM, output)
    assert (size, output.read_bytes()) == (len(b"frame"), b"frame")
    args = _arguments(fake_ffmpeg)
    assert (
        args[args.index("-i") + 1] == "rtsps://bblp:p%40ss%2Fw%3Ard@192.0.2.7:322/streaming/live/1"
    )


@pytest.mark.parametrize(
    ("fake_ffmpeg", "turned_off"), [("works", True), ("old", False)], indirect=["fake_ffmpeg"]
)
def test_the_certificate_check_is_turned_off_only_where_ffmpeg_has_the_option(
    fake_ffmpeg: str, turned_off: bool, tmp_path: Path
) -> None:
    output = tmp_path / "frame.jpg"
    Camera("192.0.2.7", CODE, ffmpeg=fake_ffmpeg).snapshot(STREAM, output)
    assert ("-tls_verify" in _arguments(fake_ffmpeg)) is turned_off


@pytest.mark.parametrize("fake_ffmpeg", ["fails"], indirect=True)
def test_a_failed_snapshot_reports_ffmpeg_without_the_access_code(
    fake_ffmpeg: str, tmp_path: Path
) -> None:
    with pytest.raises(PrinterError, match="401 Unauthorized") as caught:
        Camera("192.0.2.7", CODE, ffmpeg=fake_ffmpeg).snapshot(STREAM, tmp_path / "frame.jpg")
    assert "p%40ss" not in str(caught.value)
    assert "bblp:<access code>@192.0.2.7" in str(caught.value)


@pytest.mark.parametrize("fake_ffmpeg", ["hangs"], indirect=True)
def test_a_snapshot_that_runs_out_of_time_is_stopped(fake_ffmpeg: str, tmp_path: Path) -> None:
    camera = Camera("192.0.2.7", CODE, timeout_s=0.5, ffmpeg=fake_ffmpeg)
    with pytest.raises(PrinterError, match=r"within 0\.5 s") as caught:
        camera.snapshot(STREAM, tmp_path / "frame.jpg")
    # The timeout's own exception holds the command line, which holds the access code.
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__


@pytest.mark.parametrize("fake_ffmpeg", ["empty", "half", "fails", "hangs"], indirect=True)
def test_a_snapshot_without_a_frame_keeps_the_image_that_was_there(
    fake_ffmpeg: str, tmp_path: Path
) -> None:
    output = tmp_path / "frame.jpg"
    output.write_bytes(b"an earlier frame")
    with pytest.raises(PrinterError, match="no camera frame"):
        Camera("192.0.2.7", CODE, timeout_s=0.5, ffmpeg=fake_ffmpeg).snapshot(STREAM, output)
    assert [(path.name, path.read_bytes()) for path in tmp_path.glob("*frame*")] == [
        ("frame.jpg", b"an earlier frame")
    ]


def test_snapshot_refuses_before_running_anything(fake_ffmpeg: str, tmp_path: Path) -> None:
    with pytest.raises(PrinterError, match=r"must end in \.jpg or \.png"):
        Camera("192.0.2.7", CODE, ffmpeg=fake_ffmpeg).snapshot(STREAM, tmp_path / "frame.gif")
    with pytest.raises(PrinterError, match=r"no directory .*absent to save the frame in"):
        Camera("192.0.2.7", CODE, ffmpeg=fake_ffmpeg).snapshot(STREAM, tmp_path / "absent/f.jpg")
    with pytest.raises(PrinterError, match="not installed"):
        Camera("192.0.2.7", CODE, ffmpeg="no-such-ffmpeg").snapshot(STREAM, tmp_path / "f.jpg")
    assert not Path(fake_ffmpeg).with_name("args.json").exists()
