"""
One HTTP request to a small printer board, on a connection of its own.
"""

from __future__ import annotations

import contextlib
import http.client
from dataclasses import dataclass
from typing import TYPE_CHECKING

from culm.errors import PrinterError

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from pathlib import Path

_CHUNK_BYTES = 1 << 16
_MOST_BYTES = 8 << 20


@dataclass(frozen=True)
class Board:
    """
    The web server of the board at `host`. `timeout_s` bounds each request.
    """

    host: str
    port: int
    timeout_s: float

    @property
    def where(self) -> str:
        """
        The board's address for a message.
        """
        return f"{self.host}:{self.port}"

    def send(
        self,
        method: str,
        target: str,
        *,
        headers: Mapping[str, str] | None = None,
        file: Path | None = None,
        timeout_s: float = 0.0,
    ) -> tuple[int, bytes]:
        """
        The status and the body that answer one request, whose body is the content of `file`.

        `timeout_s` lengthens the board's own. Raises `PrinterError` without an answer, whose
        text leaves out the query of `target`.
        """
        allowed_s = max(self.timeout_s, timeout_s)
        connection = http.client.HTTPConnection(self.host, self.port, timeout=allowed_s)
        try:
            connection.putrequest(method, target)
            for name, value in (headers or {}).items():
                connection.putheader(name, value)
            if file:
                connection.putheader("Content-Type", "application/octet-stream")
                connection.putheader("Content-Length", str(file.stat().st_size))
            connection.endheaders()
            if file:
                # A board that refuses a file answers and hangs up before it has it all.
                with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                    for chunk in chunks_of(file):
                        connection.send(chunk)
            response = connection.getresponse()
            return response.status, response.read(_MOST_BYTES)
        except TimeoutError as e:
            path = target.partition("?")[0]
            raise PrinterError(f"{self.where} did not answer {path} within {allowed_s:g} s") from e
        except (OSError, http.client.HTTPException, UnicodeError) as e:
            raise PrinterError(
                f"cannot reach the printer at {self.where}: {e}. Is it on, and is this still "
                "its address?"
            ) from e
        finally:
            connection.close()


def chunks_of(path: Path) -> Iterator[bytes]:
    """
    The content of the file at `path`, in pieces.
    """
    with path.open("rb") as source:
        while chunk := source.read(_CHUNK_BYTES):
            yield chunk
