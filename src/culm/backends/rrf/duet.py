"""
RepRapFirmware's own HTTP API, through which a board in standalone mode is reached over the
LAN: https://github.com/Duet3D/RepRapFirmware/wiki/HTTP-requests

Every call is one request on a connection of its own, inside a session that `rr_connect`
opens. The board ends a session that sent nothing for 8 seconds and answers 401 from then
on, so a request that gets a 401 logs in again.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import time
import zlib
from http import HTTPStatus
from typing import TYPE_CHECKING, Self
from urllib.parse import quote, urlencode

from culm.backends.base import DEFAULT_TIMEOUT_S
from culm.errors import PrinterError
from culm.text import SETTINGS_ENCODING

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from pathlib import Path
    from types import TracebackType

DEFAULT_PORT = 80
# The password of a board that has none set.
_NO_PASSWORD = "reprap"
# Time allowed for the board to store an uploaded file on its SD card.
UPLOAD_TIMEOUT_S = 600.0
_CHUNK_BYTES = 1 << 16
_MOST_BYTES = 8 << 20
_SESSION_HEADER = "X-Session-Key"
# A board that is short of memory answers 503 before it acts on the request.
_BUSY_TRIES = 4
_BUSY_WAIT_S = 0.5
# What `rr_connect` answers in `err`.
_WRONG_PASSWORD = 1
_NO_SESSION_LEFT = 2


def read_password(path: Path) -> str:
    """
    The board's password from `path`, without surrounding whitespace.
    """
    try:
        password = path.read_text(encoding=SETTINGS_ENCODING).strip()
    except FileNotFoundError as e:
        raise PrinterError(f"no password file at {path}") from e
    except UnicodeError as e:
        raise PrinterError(f"{path} is not UTF-8 text") from e
    except OSError as e:
        raise PrinterError(f"cannot read {path}: {e}") from e
    if not password or not password.isprintable():
        raise PrinterError(f"{path} does not hold a password")
    return password


class Duet:
    """
    A session with the board at `host`. Use it as a context manager.
    """

    def __init__(
        self,
        host: str,
        port: int = DEFAULT_PORT,
        *,
        password: str | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        """
        `timeout_s` bounds each request. Nothing is sent before `connect`.
        """
        self.host = host
        self.port = port
        self.timeout_s = timeout_s
        self._password = password
        self._session_key: int | None = None

    def __enter__(self) -> Self:
        self.connect()
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self.close()

    @property
    def where(self) -> str:
        """
        The board's address for a message.
        """
        return f"{self.host}:{self.port}"

    def connect(self) -> None:
        """
        Log in. Raises `PrinterError` when the board refuses.

        RepRapFirmware 3.5 and later give each session a key. An earlier one goes by the
        address the requests come from.
        """
        self._session_key = None
        query = {"password": self._password or _NO_PASSWORD, "sessionKey": "yes"}
        status, body = self._send("GET", "/rr_connect", query)
        if status == HTTPStatus.NOT_FOUND:
            raise PrinterError(
                f"{self.where} has no rr_connect: it is not RepRapFirmware in standalone mode. "
                "A Duet with a Raspberry Pi (SBC mode) is not supported"
            )
        answer = self._document("/rr_connect", status, body)
        match answer.get("err"):
            case 0:
                key = answer.get("sessionKey")
                self._session_key = key if isinstance(key, int) and key else None
            case err if err == _WRONG_PASSWORD:
                raise PrinterError(
                    f"{self.where} refused the login: give the printer a password_file with "
                    "the password that M551 sets in config.g"
                )
            case err if err == _NO_SESSION_LEFT:
                raise PrinterError(
                    f"{self.where} has no session left: close Duet Web Control where it is open"
                )
            case err:
                raise PrinterError(f"{self.where} answered the login with err {err}")

    def close(self) -> None:
        """
        End the session if it is this one's alone.

        A session without a key belongs to every program on this machine, such as a browser
        with Duet Web Control, and is left to run out.
        """
        if self._session_key is None:
            return
        with contextlib.suppress(PrinterError):
            self._send("GET", "/rr_disconnect")
        self._session_key = None

    def request(self, path: str, query: Mapping[str, str] | None = None) -> dict[str, object]:
        """
        The JSON object that answers a GET of `path`.
        """
        return self._document(path, *self._get(path, query))

    def reply(self) -> str:
        """
        The last reply of the firmware to a code, or its last message.
        """
        status, body = self._get("/rr_reply")
        if status != HTTPStatus.OK:
            raise PrinterError(f"{self.where} answered /rr_reply with {status}")
        return body.decode("utf-8", "replace")

    def has_model(self) -> bool:
        """
        Whether the firmware has an object model. RepRapFirmware 2 rejects the request.
        """
        status, _ = self._get("/rr_model", {"key": "state"})
        return status not in (HTTPStatus.INTERNAL_SERVER_ERROR, HTTPStatus.NOT_FOUND)

    def model(self, key: str) -> object:
        """
        The part `key` of the object model, down to its last level. None for one it lacks.

        https://github.com/Duet3D/RepRapFirmware/wiki/Object-Model-Documentation
        """
        return self.request("/rr_model", {"key": key, "flags": "d99n"}).get("result")

    def upload(self, local: Path, target: str) -> int:
        """
        Store `local` as `target` on the SD card, replacing that file. Returns its size.

        RepRapFirmware 3 compares the file with the CRC-32 sent along.
        """
        try:
            size = local.stat().st_size
            crc = 0
            for chunk in _chunks(local):
                crc = zlib.crc32(chunk, crc)
        except OSError as e:
            raise PrinterError(f"cannot read {local}: {e}") from e
        query = {"name": target, "crc32": f"{crc:08x}"}
        status, body = self._send(
            "POST", "/rr_upload", query, upload=(local, size), timeout_s=UPLOAD_TIMEOUT_S
        )
        if self._document("/rr_upload", status, body).get("err") != 0:
            raise PrinterError(
                f"{self.where} did not store {target}: the SD card is missing or full, or the "
                "file arrived changed"
            )
        return size

    def _get(self, path: str, query: Mapping[str, str] | None = None) -> tuple[int, bytes]:
        """
        The answer to a GET, after a new login if the session ran out. The board acts on
        neither a request it answers with 401 nor one it answers with 503.
        """
        status, body = self._send("GET", path, query)
        if status == HTTPStatus.UNAUTHORIZED:
            self.connect()
            status, body = self._send("GET", path, query)
        for _ in range(_BUSY_TRIES - 1):
            if status != HTTPStatus.SERVICE_UNAVAILABLE:
                break
            time.sleep(_BUSY_WAIT_S)
            status, body = self._send("GET", path, query)
        return status, body

    def _send(
        self,
        method: str,
        path: str,
        query: Mapping[str, str] | None = None,
        *,
        upload: tuple[Path, int] | None = None,
        timeout_s: float = 0.0,
    ) -> tuple[int, bytes]:
        """
        The status and the body that answer one request. No message has the query, which
        holds the password at the login.
        """
        allowed_s = max(self.timeout_s, timeout_s)
        # The board decodes %20 and not every version a plus sign.
        target = f"{path}?{urlencode(query, quote_via=quote)}" if query else path
        connection = http.client.HTTPConnection(self.host, self.port, timeout=allowed_s)
        try:
            connection.putrequest(method, target)
            if self._session_key is not None:
                connection.putheader(_SESSION_HEADER, str(self._session_key))
            if upload:
                connection.putheader("Content-Type", "application/octet-stream")
                connection.putheader("Content-Length", str(upload[1]))
            connection.endheaders()
            if upload:
                for chunk in _chunks(upload[0]):
                    connection.send(chunk)
            response = connection.getresponse()
            return response.status, response.read(_MOST_BYTES)
        except TimeoutError as e:
            raise PrinterError(f"{self.where} did not answer {path} within {allowed_s:g} s") from e
        except (OSError, http.client.HTTPException, UnicodeError) as e:
            raise PrinterError(
                f"cannot reach the printer at {self.where}: {e}. Is it on, and is this still "
                "its address?"
            ) from e
        finally:
            connection.close()

    def _document(self, path: str, status: int, body: bytes) -> dict[str, object]:
        if status != HTTPStatus.OK:
            raise PrinterError(f"{self.where} answered {path} with {status}")
        try:
            document = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise PrinterError(f"{self.where} did not answer as RepRapFirmware does: {e}") from e
        if not isinstance(document, dict):
            raise PrinterError(f"{self.where} did not answer {path} as RepRapFirmware does")
        return document


def _chunks(path: Path) -> Iterator[bytes]:
    with path.open("rb") as source:
        while chunk := source.read(_CHUNK_BYTES):
            yield chunk
