"""
Stand-ins for a Bambu printer's connections that record what a command did with them, and
a printer that hands them out. Also what several test modules need to fake a program and
to write a config.
"""

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Self

from culm.backends.bambu.camera import Stream
from culm.backends.bambu.printer import BambuPrinter
from culm.backends.bambu.session import PrinterState
from culm.backends.base import Limits
from culm.watcher import Settings


def program_file(path: Path) -> Path:
    """
    The file to execute for the program that `fake_program` writes at `path`.
    """
    return path.with_suffix(".cmd") if sys.platform == "win32" else path


def fake_program(path: Path, source: str) -> Path:
    """
    Write a program that runs the Python `source`, and return the file to execute.

    The file is `path`, whose first line names this interpreter. Windows runs no file by
    its first line, so there the file is a batch file that runs the script beside it.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    program = program_file(path)
    if program == path:
        path.write_text(f"#!{sys.executable}\n{source}", encoding="utf-8")
        path.chmod(0o755)
    else:
        script = path.with_suffix(".py")
        script.write_text(source, encoding="utf-8")
        program.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
    return program


def toml_string(path: Path) -> str:
    """
    `path` as a TOML string, with the backslashes of a Windows path escaped.
    """
    return json.dumps(str(path))


@dataclass
class FakeSession:
    state: PrinterState
    reply: dict[str, object] | None
    sent: list[tuple[str, str, dict[str, object]]] = field(default_factory=list)
    serial: str = "SERIAL"
    becomes: str | None = None
    """
    The state the printer reports once it has been sent a command.
    """
    takes: str | None = None
    """
    The job the printer then names, in place of the one the command asks for.
    """
    reports: list[dict[str, object]] = field(default_factory=list)
    """
    Status reports that arrive one at a time, each time the command waits.
    """

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def wait_for_state(self) -> PrinterState:
        return self.state

    def wait(self, _done: object, _timeout_s: float | None = None) -> bool:
        if self.reports:
            self.state.status.update(self.reports.pop(0))
        return True

    def command(self, section: str, name: str, **fields: object) -> dict[str, object] | None:
        self.sent.append((section, name, fields))
        if self.becomes:
            self.state.status["gcode_state"] = self.becomes
            self.state.status["subtask_name"] = self.takes or fields.get("subtask_name")
        return self.reply


@dataclass
class FakeStorage:
    uploaded: list[tuple[Path, str]] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def upload(self, local: Path, name: str) -> None:
        self.uploaded.append((local, name))

    def delete(self, name: str) -> None:
        self.deleted.append(name)


@dataclass
class FakeCamera:
    taken: list[tuple[Stream, Path]] = field(default_factory=list)
    frame: bytes | None = None

    def snapshot(self, stream: Stream, output: Path) -> int:
        self.taken.append((stream, output))
        if self.frame is not None:
            output.write_bytes(self.frame)
        return 1234


@dataclass(frozen=True)
class FakeBambu(BambuPrinter):
    """
    A Bambu printer whose connections are the fakes of `target`.
    """

    target: "FakeTarget | None" = None

    def session(self) -> FakeSession:  # ty: ignore[incompatible-method-override]
        assert self.target is not None
        return self.target.fake_session

    def storage(self) -> FakeStorage:  # ty: ignore[incompatible-method-override]
        assert self.target is not None
        return self.target.fake_storage

    def camera(self) -> FakeCamera:  # ty: ignore[incompatible-method-override]
        assert self.target is not None
        return self.target.fake_camera


@dataclass
class FakeTarget:
    """
    What a command gets in place of `cli.Target`: a `FakeBambu` and the settings.
    """

    fake_session: FakeSession
    fake_storage: FakeStorage = field(default_factory=FakeStorage)
    fake_camera: FakeCamera = field(default_factory=FakeCamera)
    limits: Limits = field(default_factory=Limits)
    watcher: Settings = field(default_factory=Settings)

    @property
    def printer(self) -> FakeBambu:
        return FakeBambu(name="fake", host="printer.test", target=self)
