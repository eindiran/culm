"""
PrusaLink's HTTP API as Prusa's Buddy firmware has it, which runs the CORE One, the MK4, the
XL and the MINI: https://github.com/prusa3d/Prusa-Link-Web/blob/master/spec/openapi.yaml

The firmware has a part of that API: no cameras, no layers and nothing that runs G-code. It
takes the PrusaLink password as an API key.
"""

from __future__ import annotations

import json
from http import HTTPStatus
from typing import TYPE_CHECKING
from urllib.parse import quote

from culm.backends.base import DEFAULT_TIMEOUT_S, table_of, whole
from culm.backends.board import Board
from culm.errors import PrinterError
from culm.text import read_secret

if TYPE_CHECKING:
    from pathlib import Path

DEFAULT_PORT = 80
# The directory of the USB drive.
_USB = "/api/v1/files/usb"
# Time allowed for the printer to store an uploaded file on its USB drive.
UPLOAD_TIMEOUT_S = 600.0


class RefusedError(PrinterError):
    """
    An answer of PrusaLink's that is not a success. `status` is its HTTP status.
    """

    def __init__(self, message: str, status: int) -> None:
        """
        `message`: one line for the user.
        """
        super().__init__(message)
        self.status = status


def read_password(path: Path) -> str:
    """
    The PrusaLink password from `path`, without surrounding whitespace.
    """
    password = read_secret(path, "password")
    if not password.isascii() or not password.isprintable():
        raise PrinterError(f"{path} does not hold a PrusaLink password")
    return password


def _reason(body: bytes) -> str:
    """
    The message of an error answer, empty when it has none.
    """
    try:
        document = json.loads(body)
    except ValueError:
        return ""
    return " ".join(str(table_of(document).get("message") or "").split())


class PrusaLink:
    """
    The PrusaLink of the printer at `host`.
    """

    def __init__(
        self,
        host: str,
        port: int = DEFAULT_PORT,
        *,
        password: str,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        """
        `timeout_s` bounds each request.
        """
        self._board = Board(host, port, timeout_s)
        self._headers = {"X-Api-Key": password, "Accept": "application/json"}

    @property
    def where(self) -> str:
        """
        The printer's address for a message.
        """
        return self._board.where

    def _send(
        self, method: str, path: str, *, file: Path | None = None, timeout_s: float = 0.0
    ) -> bytes:
        """
        The body of the answer. Raises `RefusedError` for one that is not a success.
        """
        headers = self._headers | ({"Overwrite": "?1"} if file else {})
        status, body = self._board.send(
            method, path, headers=headers, file=file, timeout_s=timeout_s
        )
        if status == HTTPStatus.UNAUTHORIZED:
            raise RefusedError(
                f"{self.where} refused the login: password_file has to hold the password that "
                "the printer shows under Settings > Network > PrusaLink",
                status,
            )
        if not HTTPStatus.OK <= status < HTTPStatus.MULTIPLE_CHOICES:
            reason = _reason(body)
            raise RefusedError(f"PrusaLink answered {status}{reason and f': {reason}'}", status)
        return body

    def get(self, path: str) -> dict[str, object]:
        """
        The JSON object that answers a GET of `path`, empty for an answer without content.
        """
        body = self._send("GET", path)
        if not body:
            return {}
        try:
            document = json.loads(body)
        except ValueError as e:
            raise PrinterError(f"{self.where} did not answer as PrusaLink does: {e}") from e
        if not isinstance(document, dict):
            raise PrinterError(f"{self.where} did not answer {path} as PrusaLink does")
        return document

    def control(self, job: int, command: str) -> None:
        """
        Send `pause`, `resume` or `stop` for the job with the id `job`.
        """
        path = f"/api/v1/job/{job}"
        if command == "stop":
            self._send("DELETE", path)
        else:
            self._send("PUT", f"{path}/{command}")

    def file(self, path: str = "") -> dict[str, object]:
        """
        What the printer says about the file or directory at `path` on the USB drive.
        """
        return self.get(f"{_USB}/{quote(path)}")

    def upload(self, local: Path, name: str) -> int:
        """
        Store `local` as `name` on the USB drive, replacing a file of that name. Returns the
        size it has there.
        """
        self._send("PUT", f"{_USB}/{quote(name)}", file=local, timeout_s=UPLOAD_TIMEOUT_S)
        return whole(self.file(name).get("size")) or 0

    def print(self, name: str) -> None:
        """
        Start the job of the file `name` on the USB drive.
        """
        self._send("POST", f"{_USB}/{quote(name)}")

    def delete(self, path: str) -> None:
        """
        Delete the file at `path` on the USB drive.
        """
        self._send("DELETE", f"{_USB}/{quote(path)}")
