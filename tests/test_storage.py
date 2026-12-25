"""
Tests for the storage client, with the FTP connection replaced by a fake server.
"""

import ftplib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

import pytest

from culm.backends.bambu import storage
from culm.backends.bambu.storage import Storage
from culm.backends.base import StoredFile, check_name
from culm.errors import PrinterError


@dataclass
class FakeFtp:
    """
    A server that holds `files` by name. A command in `breaks` raises that error.
    """

    files: dict[str, bytes] = field(default_factory=dict)
    directories: tuple[str, ...] = ()
    breaks: dict[str, Exception] = field(default_factory=dict)
    truncates: bool = False
    sock: None = None
    commands: list[str] = field(default_factory=list)

    def _run(self, command: str) -> None:
        self.commands.append(command)
        for prefix, error in self.breaks.items():
            if command.startswith(prefix):
                raise error

    def connect(self, host: str, port: int, _timeout: float) -> None:
        self._run(f"CONNECT {host}:{port}")

    def login(self, user: str, _password: str) -> None:
        self._run(f"USER {user}")

    def prot_p(self) -> None:
        self._run("PROT P")

    def quit(self) -> None:
        self._run("QUIT")

    def close(self) -> None:
        self.commands.append("close")

    def nlst(self) -> list[str]:
        self._run("NLST")
        return [*self.files, *self.directories]

    def size(self, name: str) -> int:
        name = name.removeprefix("/")
        self._run(f"SIZE {name}")
        if name in self.directories:
            raise ftplib.error_perm("550 not a plain file")
        return len(self.files[name])

    def storbinary(self, command: str, source: IO[bytes]) -> None:
        self._run(command)
        content = source.read()
        self.files[command.removeprefix("STOR /")] = content[:-1] if self.truncates else content

    def delete(self, name: str) -> None:
        self._run(f"DELE {name}")
        del self.files[name.removeprefix("/")]


@pytest.fixture
def connect(monkeypatch: pytest.MonkeyPatch) -> Callable[[FakeFtp], Storage]:
    """
    Opens a Storage whose FTP connection is the fake server it is given.
    """

    def to(ftp: FakeFtp) -> Storage:
        monkeypatch.setattr(storage, "build_tls_context", lambda _ca_file: None)
        monkeypatch.setattr(storage, "ImplicitFTPS", lambda context: ftp)
        return Storage("printer.test", "12345678", Path("ca.cer"))

    return to


def test_files_lists_plain_files_by_name_with_their_sizes(
    connect: Callable[[FakeFtp], Storage],
) -> None:
    ftp = FakeFtp({"b.gcode.3mf": b"12345", "a.gcode.3mf": b"1"}, directories=("logs",))
    assert connect(ftp).files() == [
        StoredFile("a.gcode.3mf", 1),
        StoredFile("b.gcode.3mf", 5),
    ]


GONE = EOFError()


@pytest.mark.parametrize("error", [TimeoutError("timed out"), ftplib.error_temp("421 busy"), GONE])
@pytest.mark.parametrize("command", ["NLST", "SIZE b"])
def test_a_listing_that_breaks_off_is_reported(
    connect: Callable[[FakeFtp], Storage], command: str, error: Exception
) -> None:
    ftp = FakeFtp({"a.gcode.3mf": b"1", "b.gcode.3mf": b"2"}, breaks={command: error})
    with pytest.raises(PrinterError, match="cannot list"):
        connect(ftp).files()


def test_a_server_that_closes_the_connection_is_reported_and_the_session_still_ends(
    connect: Callable[[FakeFtp], Storage], tmp_path: Path
) -> None:
    local = tmp_path / "cube.gcode.3mf"
    local.write_bytes(b"sliced")
    ftp = FakeFtp({"kept.gcode.3mf": b"1"}, breaks={"STOR": GONE, "DELE": GONE, "QUIT": GONE})
    with connect(ftp) as session:
        with pytest.raises(PrinterError, match=r"the upload of cube\.gcode\.3mf failed"):
            session.upload(local, "cube.gcode.3mf")
        with pytest.raises(PrinterError, match=r"cannot delete kept\.gcode\.3mf"):
            session.delete("kept.gcode.3mf")
    assert ftp.commands[-2:] == ["QUIT", "close"]


@pytest.mark.parametrize(
    ("error", "message"),
    [(ftplib.error_perm("530 no"), "refused the login"), (GONE, "cannot reach the file server")],
)
def test_a_login_that_fails_is_reported_and_closes_the_connection(
    connect: Callable[[FakeFtp], Storage], error: Exception, message: str
) -> None:
    ftp = FakeFtp(breaks={"USER": error})
    with pytest.raises(PrinterError, match=message):
        connect(ftp)
    assert ftp.commands == ["CONNECT printer.test:990", "USER bblp", "close"]


def test_a_name_that_cannot_be_a_host_name_is_reported(
    connect: Callable[[FakeFtp], Storage],
) -> None:
    # What the socket module raises for a name with an empty label.
    not_a_name = UnicodeError("label empty or too long")
    with pytest.raises(PrinterError, match="cannot reach the file server"):
        connect(FakeFtp(breaks={"CONNECT": not_a_name}))


def test_upload_stores_the_file_in_the_root_under_the_given_name(
    connect: Callable[[FakeFtp], Storage], tmp_path: Path
) -> None:
    local = tmp_path / "cube.gcode.3mf"
    local.write_bytes(b"sliced")
    ftp = FakeFtp()
    assert connect(ftp).upload(local, "part.gcode.3mf") == StoredFile("part.gcode.3mf", 6)
    assert "STOR /part.gcode.3mf" in ftp.commands
    assert ftp.files == {"part.gcode.3mf": b"sliced"}


def test_an_upload_that_arrives_short_is_reported(
    connect: Callable[[FakeFtp], Storage], tmp_path: Path
) -> None:
    local = tmp_path / "cube.gcode.3mf"
    local.write_bytes(b"sliced")
    with pytest.raises(PrinterError, match="5 bytes on the printer, 6 locally"):
        connect(FakeFtp(truncates=True)).upload(local, "cube.gcode.3mf")


@pytest.mark.parametrize("name", ["", "a/b.gcode.3mf", "..\\b", ".hidden", "line\nbreak"])
def test_a_name_that_is_not_a_plain_file_name_reaches_no_server(
    connect: Callable[[FakeFtp], Storage], name: str, tmp_path: Path
) -> None:
    ftp = FakeFtp({"kept": b"1"})
    session = connect(ftp)
    with pytest.raises(PrinterError, match="not a plain file name"):
        check_name(name)
    with pytest.raises(PrinterError, match="not a plain file name"):
        session.upload(tmp_path / "absent", name)
    with pytest.raises(PrinterError, match="not a plain file name"):
        session.delete(name)
    assert not [command for command in ftp.commands if command.startswith(("STOR", "DELE"))]
