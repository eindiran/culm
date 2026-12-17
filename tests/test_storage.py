"""
Tests for the storage client, with the FTP connection replaced by a fake server.
"""

import ftplib
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

import pytest

from culm.connection import PrinterError
from culm.storage import Storage, StoredFile, check_name


@dataclass
class FakeFtp:
    """
    A server that holds `files` by name and answers SIZE for `broken` with that error.
    """

    files: dict[str, bytes] = field(default_factory=dict)
    directories: tuple[str, ...] = ()
    broken: dict[str, Exception] = field(default_factory=dict)
    truncates: bool = False
    sock: None = None
    commands: list[str] = field(default_factory=list)

    def nlst(self) -> list[str]:
        return [*self.files, *self.directories]

    def size(self, name: str) -> int:
        name = name.removeprefix("/")
        if name in self.broken:
            raise self.broken[name]
        if name in self.directories:
            raise ftplib.error_perm("550 not a plain file")
        return len(self.files[name])

    def storbinary(self, command: str, source: IO[bytes]) -> None:
        self.commands.append(command)
        content = source.read()
        self.files[command.removeprefix("STOR /")] = content[:-1] if self.truncates else content

    def delete(self, name: str) -> None:
        self.commands.append(f"DELE {name}")
        del self.files[name.removeprefix("/")]


def storage_with(ftp: FakeFtp) -> Storage:
    """
    A Storage that talks to `ftp` and has not connected anywhere.
    """
    connected = Storage.__new__(Storage)
    connected._ftp = ftp  # ty: ignore[invalid-assignment]
    return connected


def test_files_lists_plain_files_by_name_with_their_sizes() -> None:
    ftp = FakeFtp({"b.gcode.3mf": b"12345", "a.gcode.3mf": b"1"}, directories=("logs",))
    assert storage_with(ftp).files() == [
        StoredFile("a.gcode.3mf", 1),
        StoredFile("b.gcode.3mf", 5),
    ]


@pytest.mark.parametrize("error", [TimeoutError("timed out"), ftplib.error_temp("421 busy")])
def test_a_listing_that_breaks_off_is_reported(error: Exception) -> None:
    ftp = FakeFtp({"a.gcode.3mf": b"1", "b.gcode.3mf": b"2"}, broken={"b.gcode.3mf": error})
    with pytest.raises(PrinterError, match="cannot list"):
        storage_with(ftp).files()


def test_upload_stores_the_file_in_the_root_under_the_given_name(tmp_path: Path) -> None:
    local = tmp_path / "cube.gcode.3mf"
    local.write_bytes(b"sliced")
    ftp = FakeFtp()
    assert storage_with(ftp).upload(local, "part.gcode.3mf") == StoredFile("part.gcode.3mf", 6)
    assert ftp.commands == ["STOR /part.gcode.3mf"]
    assert ftp.files == {"part.gcode.3mf": b"sliced"}


def test_an_upload_that_arrives_short_is_reported(tmp_path: Path) -> None:
    local = tmp_path / "cube.gcode.3mf"
    local.write_bytes(b"sliced")
    with pytest.raises(PrinterError, match="5 bytes on the printer, 6 locally"):
        storage_with(FakeFtp(truncates=True)).upload(local, "cube.gcode.3mf")


@pytest.mark.parametrize("name", ["", "a/b.gcode.3mf", "..\\b", ".hidden", "line\nbreak"])
def test_a_name_that_is_not_a_plain_file_name_reaches_no_server(name: str, tmp_path: Path) -> None:
    ftp = FakeFtp({"kept": b"1"})
    with pytest.raises(PrinterError, match="not a plain file name"):
        check_name(name)
    with pytest.raises(PrinterError, match="not a plain file name"):
        storage_with(ftp).upload(tmp_path / "absent", name)
    with pytest.raises(PrinterError, match="not a plain file name"):
        storage_with(ftp).delete(name)
    assert ftp.commands == []
