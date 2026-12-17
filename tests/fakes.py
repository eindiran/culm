"""Stand-ins for the printer's connections that record what a command did with them."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Self

from bambu_tools.camera import Stream
from bambu_tools.job import Limits
from bambu_tools.session import PrinterState


@dataclass
class FakeSession:
    state: PrinterState
    reply: dict[str, object] | None
    sent: list[tuple[str, str, dict[str, object]]] = field(default_factory=list)
    serial: str = "SERIAL"

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def wait_for_state(self) -> PrinterState:
        return self.state

    def wait(self, _done: object, _timeout_s: float | None = None) -> bool:
        return True

    def command(self, section: str, name: str, **fields: object) -> dict[str, object] | None:
        self.sent.append((section, name, fields))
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


@dataclass
class FakeTarget:
    fake_session: FakeSession
    fake_storage: FakeStorage = field(default_factory=FakeStorage)
    fake_camera: FakeCamera = field(default_factory=FakeCamera)
    limits: Limits = field(default_factory=Limits)

    def session(self) -> FakeSession:
        return self.fake_session

    def storage(self) -> FakeStorage:
        return self.fake_storage

    def camera(self) -> FakeCamera:
        return self.fake_camera
