"""
Probe the camera stream of a Bambu printer: who accepts its certificate, and what it serves.

Prints one line per check, with the printer's address, serial number and access code
replaced, so that the output can be quoted as evidence. It sends RTSP OPTIONS and
DESCRIBE requests and reads the stream's description; it changes nothing on the printer.
"""

from __future__ import annotations

import argparse
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

from culm.backends.bambu.camera import RTSPS_PORT
from culm.backends.bambu.connection import (
    DEFAULT_ACCESS_CODE_FILE,
    DEFAULT_CA_FILE,
    USERNAME,
    build_tls_context,
    common_name,
    read_access_code,
)

TIMEOUT_S = 10.0
STREAM_PATH = "/streaming/live/1"
SHOWN = "stream=codec_name,profile,width,height,avg_frame_rate"


def ffprobe(url: str, options: list[str], hidden: dict[str, str]) -> str:
    """
    The stream ffprobe finds at `url` with `options`, or the errors it prints.
    """
    command = ["ffprobe", "-v", "error", "-rtsp_transport", "tcp", *options]
    command += ["-select_streams", "v:0", "-show_entries", SHOWN, "-of", "csv=p=0", url]
    done = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
    lines = (done.stdout if done.returncode == 0 else done.stderr).strip().splitlines()
    # ffmpeg tags a line with an address that differs on every run.
    text = re.sub(r" @ 0x[0-9a-f]+", "", "; ".join(lines)) or f"exit status {done.returncode}"
    for secret, label in hidden.items():
        text = text.replace(secret, label)
    return f"{'stream' if done.returncode == 0 else 'rejected'}: {text}"


def rtsp_reply(host: str, ca_file: Path, method: str, url: str) -> str:
    """
    The status line of the printer's reply to one request, with where it points.
    """
    request = f"{method} {url} RTSP/1.0\r\nCSeq: 1\r\nUser-Agent: camera_probe\r\n\r\n"
    with (
        socket.create_connection((host, RTSPS_PORT), timeout=TIMEOUT_S) as raw,
        build_tls_context(ca_file).wrap_socket(raw) as tls,
    ):
        tls.sendall(request.encode())
        lines = tls.recv(4096).decode(errors="replace").strip().splitlines()
    shown = lines[:1]
    for line in lines[1:]:
        name, _, value = line.partition(": ")
        if name == "Location":
            shown.append(line)
        elif name == "WWW-Authenticate":
            # The scheme and realm, without the nonce.
            shown.append(f"{name}: {value.split(', nonce=')[0]}")
    return "; ".join(shown)


def main() -> int:
    """
    Run the checks against the printer named on the command line.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="IP address or hostname of the printer")
    parser.add_argument("--access-code-file", type=Path, default=DEFAULT_ACCESS_CODE_FILE)
    parser.add_argument("--ca-file", type=Path, default=DEFAULT_CA_FILE)
    args = parser.parse_args()
    if shutil.which("ffprobe") is None:
        print("ffprobe is not installed or not on PATH", file=sys.stderr)
        return 1

    code = read_access_code(args.access_code_file.expanduser())
    with (
        socket.create_connection((args.host, RTSPS_PORT), timeout=TIMEOUT_S) as raw,
        build_tls_context(args.ca_file).wrap_socket(raw) as tls,
    ):
        serial = common_name(tls.getpeercert())
        print(
            f"python, SSLContext(PROTOCOL_TLS_CLIENT) with the CA file: verified, {tls.version()}"
        )
    hidden = {quote(code, safe=""): "<code>", serial: "<serial>", args.host: "<host>"}

    version = subprocess.run(["ffprobe", "-version"], capture_output=True, text=True, check=True)
    print(" ".join(version.stdout.split()[:3]))
    url = f"rtsps://{USERNAME}:{quote(code, safe='')}@{args.host}:{RTSPS_PORT}{STREAM_PATH}"
    ca = ["-ca_file", str(args.ca_file)]
    print(f"ffprobe, default options: {ffprobe(url, [], hidden)}")
    print(f"ffprobe, -ca_file: {ffprobe(url, ca, hidden)}")
    named = ffprobe(url, [*ca, "-verifyhost", serial], hidden)
    print(f"ffprobe, -ca_file -verifyhost <serial>: {named}")
    print(f"ffprobe, -tls_verify 0: {ffprobe(url, ['-tls_verify', '0'], hidden)}")

    for method, scheme, authority in (
        ("OPTIONS", "rtsps", f"{args.host}:{RTSPS_PORT}"),
        ("OPTIONS", "rtsp", f"{args.host}:{RTSPS_PORT}"),
        ("OPTIONS", "rtsps", "127.0.0.1:5000"),
        ("DESCRIBE", "rtsps", f"{args.host}:{RTSPS_PORT}"),
    ):
        reply = rtsp_reply(args.host, args.ca_file, method, f"{scheme}://{authority}{STREAM_PATH}")
        shown_authority = authority.replace(args.host, "<host>")
        reply = reply.replace(args.host, "<host>")
        print(f"{method} {scheme}://{shown_authority}{STREAM_PATH}: {reply}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
