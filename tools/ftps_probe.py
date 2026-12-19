"""
Look at the top of a Bambu printer's FTPS storage, to show what a LAN client can reach.

Logs in on port 990 with the access code and prints the server banner, the TLS version,
how many entries the root directory has, and which of the directories that Bambu
printers are known to serve exist. It only reads, unless `--upload` is given: it then
stores a small file in the root and deletes it again. It prints no names of files it
finds.
"""

from __future__ import annotations

import argparse
import ftplib
import ssl
import sys
from pathlib import Path

from culm.backends.bambu.connection import (
    DEFAULT_ACCESS_CODE_FILE,
    DEFAULT_CA_FILE,
    USERNAME,
    build_tls_context,
    read_access_code,
)
from culm.backends.bambu.storage import FTPS_PORT, ImplicitFTPS
from culm.errors import PrinterError

TIMEOUT_S = 10.0
# Directories that clients for other Bambu models read or write.
KNOWN_DIRECTORIES = ("cache", "model", "timelapse", "ipcam", "logger", "sdcard", "usb")
UPLOAD_PATH = "/culm-upload-probe.txt"
UPLOAD_CONTENT = b"culm upload probe\n"
# Time allowed for the server to confirm a stored file.
UPLOAD_TIMEOUT_S = 60.0


def probe(
    ftp: ImplicitFTPS, host: str, access_code: str, *, upload: bool, tls_shutdown: bool
) -> None:
    """
    Log in and print what the server reports. Raises `ftplib.Error` or `OSError`.
    """
    print(f"server: {ftp.connect(host, FTPS_PORT, TIMEOUT_S)}")
    tls_version = ftp.sock.version() if isinstance(ftp.sock, ssl.SSLSocket) else None
    print(f"tls: {tls_version}, chain verified")
    print(f"login: {ftp.login(USERNAME, access_code)}")
    ftp.prot_p()
    entries: list[str] = []
    ftp.retrlines("LIST", entries.append)
    directories = sum(1 for entry in entries if entry.startswith("d"))
    print(f"root: {directories} directories, {len(entries) - directories} files")
    present = []
    for name in KNOWN_DIRECTORIES:
        try:
            ftp.cwd(f"/{name}")
        except ftplib.error_perm:
            continue
        present.append(name)
    print(f"present: {', '.join(present) or 'none'} (of {', '.join(KNOWN_DIRECTORIES)})")
    if upload:
        upload_test(ftp, tls_shutdown=tls_shutdown)
    ftp.quit()


def upload_test(ftp: ImplicitFTPS, *, tls_shutdown: bool) -> None:
    """
    Store a small file in the root, print the server's replies, and delete the file.

    With `tls_shutdown` false the data connection is closed without a TLS shutdown.
    """
    if ftp.sock is not None:
        ftp.sock.settimeout(UPLOAD_TIMEOUT_S)
    ftp.voidcmd("TYPE I")
    try:
        conn = ftp.transfercmd(f"STOR {UPLOAD_PATH}")
    except ftplib.error_perm as e:
        print(f"upload: refused: {e}")
        return
    conn.sendall(UPLOAD_CONTENT)
    if tls_shutdown and isinstance(conn, ssl.SSLSocket):
        conn.unwrap()
    conn.close()
    try:
        print(f"upload: {ftp.voidresp()}")
    except ftplib.Error as e:
        print(f"upload: failed: {e}")
    try:
        size = ftp.size(UPLOAD_PATH)
    except ftplib.error_perm:
        print("stored: nothing")
        return
    print(f"stored: {size} of {len(UPLOAD_CONTENT)} bytes")
    print(f"delete: {ftp.delete(UPLOAD_PATH)}")


def main() -> int:
    """
    Run the probe against the printer named on the command line.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="IP address or hostname of the printer")
    parser.add_argument("--access-code-file", type=Path, default=DEFAULT_ACCESS_CODE_FILE)
    parser.add_argument("--ca-file", type=Path, default=DEFAULT_CA_FILE)
    parser.add_argument(
        "--upload", action="store_true", help="store a small file in the root and delete it"
    )
    parser.add_argument(
        "--no-tls-shutdown",
        action="store_true",
        help="with --upload, close the data connection without a TLS shutdown",
    )
    args = parser.parse_args()
    try:
        access_code = read_access_code(args.access_code_file.expanduser())
        ftp = ImplicitFTPS(context=build_tls_context(args.ca_file))
        probe(
            ftp,
            args.host,
            access_code,
            upload=args.upload,
            tls_shutdown=not args.no_tls_shutdown,
        )
    except (PrinterError, ftplib.Error, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
