"""
One frame from the printer's camera, an RTSP stream over TLS that ffmpeg decodes.

ffmpeg runs with its certificate check off, because it rejects the printer's certificate:
epistem/snapshot-skips-ffmpeg-certificate-check.md. The caller gets the stream's address
from a status report, which arrives over a connection that does verify the printer.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from urllib.parse import quote, urlsplit

from culm.connection import DEFAULT_TIMEOUT_S, USERNAME, PrinterError

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

RTSPS_PORT = 322
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png")
_HIDDEN = "<access code>"


@dataclass(frozen=True)
class Stream:
    """
    Where a printer serves its camera: a TLS port and the path of the RTSP stream.
    """

    port: int
    path: str


def stream_of(status: Mapping[str, object]) -> Stream:
    """
    The camera stream a status report names in `ipcam.rtsp_url`.

    Raises PrinterError when the report names no `rtsps://` URL.
    """
    ipcam = status.get("ipcam")
    url = ipcam.get("rtsp_url") if isinstance(ipcam, dict) else None
    try:
        parts = urlsplit(url) if isinstance(url, str) else None
        if parts is not None and parts.scheme == "rtsps" and parts.path:
            return Stream(parts.port or RTSPS_PORT, parts.path)
    except ValueError as e:
        raise PrinterError(f"the printer's camera address {url!r} is malformed: {e}") from e
    raise PrinterError(
        f"the printer reports no camera stream (rtsp_url is {url!r}): "
        "check that LAN Only Liveview is on"
    )


def _verify_off(executable: str) -> list[str]:
    """
    The input options that turn off this ffmpeg's certificate check for an RTSP stream.

    None where the RTSP input has no such option: that ffmpeg does not check, and it
    refuses the option. See epistem/ffmpeg-tls-verify-option-differs.md.
    """
    try:
        described = subprocess.run(
            [executable, "-hide_banner", "-h", "demuxer=rtsp"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=DEFAULT_TIMEOUT_S,
            check=False,
        ).stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        raise PrinterError(f"cannot run {executable}: {e}") from e
    return ["-tls_verify", "0"] if "-tls_verify" in described else []


@dataclass(frozen=True)
class Camera:
    """
    The camera of the printer at `host`. `timeout_s` bounds one snapshot.
    """

    host: str
    access_code: str = field(repr=False)
    timeout_s: float = DEFAULT_TIMEOUT_S
    ffmpeg: str = "ffmpeg"

    def snapshot(self, stream: Stream, output: Path) -> int:
        """
        Save the camera's next frame to `output`, as JPEG or PNG by its suffix.

        Returns the image's size in bytes. An existing `output` is replaced. Raises
        PrinterError when no frame arrives; its message never holds the access code.
        """
        if output.suffix.lower() not in IMAGE_SUFFIXES:
            raise PrinterError(f"{output.name}: the image name must end in .jpg or .png")
        if not output.absolute().parent.is_dir():
            raise PrinterError(f"no directory {output.absolute().parent} to save the frame in")
        executable = shutil.which(self.ffmpeg)
        if executable is None:
            raise PrinterError(f"{self.ffmpeg} is not installed or not on PATH")
        secret = quote(self.access_code, safe="")
        url = f"rtsps://{USERNAME}:{secret}@{self.host}:{stream.port}{stream.path}"
        # ffmpeg writes beside `output`, and the frame takes its place only once it is
        # whole. An image that was there before is then neither taken for the new frame
        # nor lost to a snapshot that fails.
        partial = output.with_name(f".{output.stem}.partial{output.suffix}")
        command = [
            executable,
            *("-nostdin", "-hide_banner", "-loglevel", "error"),
            *("-rtsp_transport", "tcp", *_verify_off(executable), "-i", url),
            # -q:v 2 is near the top of the JPEG quality scale, and PNG ignores it.
            *("-frames:v", "1", "-update", "1", "-q:v", "2"),
            *("-y", f"file:{partial.absolute()}"),
        ]
        try:
            done = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=self.timeout_s,
                check=False,
            )
            size = partial.stat().st_size if partial.is_file() else 0
            if done.returncode == 0 and size:
                partial.replace(output)
                return size
        except subprocess.TimeoutExpired:
            # Not chained: the exception holds the command line, and so the access code.
            raise PrinterError(
                f"no camera frame: none arrived within {self.timeout_s:g} s"
            ) from None
        except OSError as e:
            raise PrinterError(f"cannot save a camera frame to {output}: {e.strerror}") from e
        finally:
            partial.unlink(missing_ok=True)
        errors = done.stderr.decode(errors="replace")
        errors = errors.replace(secret, _HIDDEN).replace(self.access_code, _HIDDEN).strip()
        reason = errors.splitlines()[-1] if errors else f"ffmpeg exit status {done.returncode}"
        raise PrinterError(f"no camera frame: {reason}")
