"""
The printer's file storage, reached over FTPS on port 990.

The server speaks FTP over implicit TLS and serves the USB drive in the printer. With no
drive inserted it has nowhere to write: epistem/h2s-ftps-root-empty-without-usb.md.
"""

from __future__ import annotations

import ftplib
import socket
import ssl
from dataclasses import dataclass
from typing import TYPE_CHECKING, Self

from culm.connection import DEFAULT_TIMEOUT_S, USERNAME, PrinterError, build_tls_context

if TYPE_CHECKING:
    from pathlib import Path
    from types import TracebackType

FTPS_PORT = 990
# ftplib reports a control connection that the server closed as EOFError, which is in
# ftplib.all_errors and is no OSError: https://docs.python.org/3/library/ftplib.html#ftplib.all_errors
# Time allowed for the server to confirm a stored file.
UPLOAD_TIMEOUT_S = 120.0
# ftplib's marker for a timeout argument that was not given.
_TIMEOUT_NOT_GIVEN = -999


class ImplicitFTPS(ftplib.FTP_TLS):
    """
    FTP over TLS where the control connection is encrypted from its first byte.
    """

    def connect(
        self,
        host: str = "",
        port: int = 0,
        timeout: float = _TIMEOUT_NOT_GIVEN,
        source_address: tuple[str, int] | None = None,
    ) -> str:
        """
        Open the control connection and finish the TLS handshake before the banner.
        """
        self.host = host or self.host
        self.port = port or self.port
        if timeout != _TIMEOUT_NOT_GIVEN:
            self.timeout = timeout
        raw = socket.create_connection((self.host, self.port), self.timeout, source_address)
        self.af = raw.family
        self.sock = self.context.wrap_socket(raw)
        self.file = self.sock.makefile("r", encoding=self.encoding)
        self.welcome = self.getresp()
        return self.welcome

    def ntransfercmd(
        self, cmd: str, rest: int | str | None = None
    ) -> tuple[socket.socket, int | None]:
        """
        Open a data connection that resumes the control connection's TLS session.
        """
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if isinstance(self.sock, ssl.SSLSocket):
            conn = self.context.wrap_socket(conn, session=self.sock.session)
        return conn, size


@dataclass(frozen=True)
class StoredFile:
    """
    A file in the root of the printer's storage.
    """

    name: str
    size: int
    """
    Size in bytes.
    """


def check_name(name: str) -> str:
    """
    `name` when it can name a file in the storage root. Raises `PrinterError` otherwise.
    """
    if not name or "/" in name or "\\" in name or name.startswith(".") or not name.isprintable():
        raise PrinterError(f"{name!r} is not a plain file name")
    return name


class Storage:
    """
    A logged-in FTPS connection to the printer's storage. Use it as a context manager.
    """

    def __init__(
        self, host: str, access_code: str, ca_file: Path, *, timeout_s: float = DEFAULT_TIMEOUT_S
    ) -> None:
        """
        Connect and log in. Raises `PrinterError` when either fails.
        """
        self._ftp = ImplicitFTPS(context=build_tls_context(ca_file))
        try:
            self._ftp.connect(host, FTPS_PORT, timeout_s)
            self._ftp.login(USERNAME, access_code)
            self._ftp.prot_p()
        except ftplib.error_perm as e:
            self._ftp.close()
            raise PrinterError(f"the printer's file server refused the login: {e}") from e
        except (*ftplib.all_errors, UnicodeError) as e:
            # UnicodeError: a name that cannot be a host name, such as one with an empty label.
            self._ftp.close()
            raise PrinterError(f"cannot reach the file server at {host}:{FTPS_PORT}: {e}") from e

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """
        End the session. A server that has already gone away is not an error.
        """
        try:
            self._ftp.quit()
        except ftplib.all_errors:
            self._ftp.close()

    def files(self) -> list[StoredFile]:
        """
        Files in the storage root, by name. Directories are left out.
        """
        try:
            names = self._ftp.nlst()
        except ftplib.all_errors as e:
            raise PrinterError(f"cannot list the printer's storage: {e}") from e
        found = []
        for name in sorted(names):
            try:
                size = self._ftp.size(name)
            except ftplib.error_perm:
                # SIZE fails on a directory.
                continue
            except ftplib.all_errors as e:
                raise PrinterError(f"cannot list the printer's storage: {e}") from e
            if size is not None:
                found.append(StoredFile(name, size))
        return found

    def upload(self, local: Path, name: str) -> StoredFile:
        """
        Store `local` in the storage root as `name`, replacing a file of that name.

        Raises `PrinterError` when the server refuses the file or holds another size
        afterward than the local file has.
        """
        check_name(name)
        if self._ftp.sock is not None:
            self._ftp.sock.settimeout(UPLOAD_TIMEOUT_S)
        try:
            with local.open("rb") as source:
                # storbinary ends the data connection with a TLS shutdown, which the
                # server requires: epistem/h2s-ftps-upload-with-usb-drive.md
                self._ftp.storbinary(f"STOR /{name}", source)
            size = self._ftp.size(f"/{name}")
        except ftplib.error_perm as e:
            raise PrinterError(
                f"the printer refused the file ({e}); check that a USB drive is inserted"
            ) from e
        except ftplib.all_errors as e:
            raise PrinterError(f"the upload of {name} failed: {e}") from e
        expected = local.stat().st_size
        if size != expected:
            raise PrinterError(f"{name} is {size} bytes on the printer, {expected} locally")
        return StoredFile(name, expected)

    def delete(self, name: str) -> None:
        """
        Delete the file `name` from the storage root.
        """
        check_name(name)
        try:
            self._ftp.delete(f"/{name}")
        except ftplib.all_errors as e:
            raise PrinterError(f"cannot delete {name}: {e}") from e
