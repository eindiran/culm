"""
Moonraker's HTTP API, through which a Klipper printer is reached over the LAN:
https://moonraker.readthedocs.io/en/latest/external_api/introduction/

Every call is one request on a connection of its own. Moonraker answers a request from an
address it does not trust with 401 unless the request carries its API key:
https://moonraker.readthedocs.io/en/latest/configuration/#authorization
"""

from __future__ import annotations

import hashlib
import http.client
import json
import ssl
import uuid
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import TYPE_CHECKING
from urllib.parse import quote, urlencode, urlsplit

from culm.backends.base import DEFAULT_TIMEOUT_S
from culm.errors import PrinterError
from culm.text import SETTINGS_ENCODING

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator, Mapping
    from pathlib import Path

DEFAULT_PORT = 7125
# Time allowed for Moonraker to store an uploaded file and read its metadata.
UPLOAD_TIMEOUT_S = 300.0
# How much of a file goes out in one piece.
_CHUNK_BYTES = 1 << 20
# The largest answer that is read whole. A camera frame is the largest that is expected.
_MOST_BYTES = 64 << 20
_API_KEY_HEADER = "X-Api-Key"


class MoonrakerError(PrinterError):
    """
    An answer of Moonraker's that is not a success. `status` is its HTTP status.
    """

    def __init__(self, message: str, status: int) -> None:
        """
        `message`: one line for the user.
        """
        super().__init__(message)
        self.status = status


class NoAnswerError(PrinterError):
    """
    Moonraker took a request and did not answer it in time. It may still be carried out.
    """


def read_api_key(path: Path) -> str:
    """
    Moonraker's API key from `path`, without surrounding whitespace.
    """
    try:
        key = path.read_text(encoding=SETTINGS_ENCODING).strip()
    except FileNotFoundError as e:
        raise PrinterError(f"no API key file at {path}") from e
    except UnicodeError as e:
        raise PrinterError(f"{path} is not UTF-8 text") from e
    except OSError as e:
        raise PrinterError(f"cannot read {path}: {e}") from e
    if not key or not key.isascii() or not key.isprintable():
        raise PrinterError(f"{path} does not hold an API key")
    return key


def _error_text(body: bytes) -> str:
    """
    The message of an error answer, on one line.
    """
    try:
        document = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        document = None
    match document:
        case {"error": {"message": str(message)}} if message.strip():
            return " ".join(message.split())[:300]
    return ""


@dataclass(frozen=True)
class Moonraker:
    """
    The Moonraker instance at `host`. `timeout_s` bounds each request.
    """

    host: str
    port: int = DEFAULT_PORT
    https: bool = False
    api_key: str | None = field(default=None, repr=False)
    timeout_s: float = DEFAULT_TIMEOUT_S

    @property
    def where(self) -> str:
        """
        The instance's address for a message.
        """
        return f"{self.host}:{self.port}"

    def _connection(self, timeout_s: float) -> http.client.HTTPConnection:
        if self.https:
            return http.client.HTTPSConnection(
                self.host, self.port, timeout=timeout_s, context=ssl.create_default_context()
            )
        return http.client.HTTPConnection(self.host, self.port, timeout=timeout_s)

    def _headers(self, more: Mapping[str, str] | None = None) -> dict[str, str]:
        headers = {"Accept": "application/json", **(more or {})}
        if self.api_key:
            headers[_API_KEY_HEADER] = self.api_key
        return headers

    def _answer(self, connection: http.client.HTTPConnection, *, bare: bool = False) -> object:
        """
        The `result` of the answer to the request that `connection` has sent.

        `bare`: the answer is the result itself, with no `result` around it.
        """
        response = connection.getresponse()
        body = response.read(_MOST_BYTES)
        if response.status == HTTPStatus.UNAUTHORIZED:
            raise MoonrakerError(
                f"Moonraker at {self.where} refused the request (401): add this machine to "
                "trusted_clients in moonraker.conf, or give the printer an api_key_file",
                response.status,
            )
        if not HTTPStatus.OK <= response.status < HTTPStatus.MULTIPLE_CHOICES:
            reason = _error_text(body) or response.reason
            raise MoonrakerError(f"Moonraker answered {response.status}: {reason}", response.status)
        try:
            document = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise PrinterError(f"{self.where} did not answer as Moonraker does: {e}") from e
        match document:
            case {"result": result}:
                return result
            case dict() if bare:
                return document
        raise PrinterError(f"{self.where} did not answer as Moonraker does: no result")

    def request(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, str] | None = None,
        body: Mapping[str, object] | None = None,
        timeout_s: float | None = None,
    ) -> object:
        """
        The `result` of one API call. `body` goes as JSON.

        Raises `MoonrakerError` for an answer that is not a success, `NoAnswerError` for one
        that does not come in time, and `PrinterError` when Moonraker cannot be reached or
        what answers is not Moonraker.
        """
        target = f"{path}?{urlencode(query)}" if query else path
        payload = None if body is None else json.dumps(body).encode()
        headers = self._headers({"Content-Type": "application/json"} if payload else None)
        allowed_s = self.timeout_s if timeout_s is None else timeout_s
        connection = self._connection(allowed_s)
        try:
            connection.connect()
        except (OSError, UnicodeError) as e:
            # UnicodeError: a name that cannot be a host name, such as one with an empty label.
            raise PrinterError(
                f"cannot reach Moonraker at {self.where}: {e}. Check that the printer is on "
                "and that this is still its address"
            ) from e
        try:
            connection.request(method, target, body=payload, headers=headers)
            return self._answer(connection)
        except TimeoutError as e:
            # Moonraker holds a request for Klipper back while Klipper restarts:
            # epistem/klipper-backend-run-against-virtual-printer.md
            raise NoAnswerError(
                f"Moonraker at {self.where} did not answer {path} within {allowed_s:g} s"
            ) from e
        except (OSError, http.client.HTTPException) as e:
            raise PrinterError(f"lost the connection to Moonraker at {self.where}: {e}") from e
        finally:
            connection.close()

    def upload(self, local: Path, name: str) -> Mapping[str, object]:
        """
        Store `local` as `name` in Moonraker's `gcodes` root, replacing a file of that name.

        Moonraker compares the file with the SHA-256 digest sent along and answers 422 for
        one that arrived changed. Returns the answer's `item`.
        https://moonraker.readthedocs.io/en/latest/external_api/file_manager/#file-upload
        """
        try:
            size = local.stat().st_size
            digest = hashlib.sha256()
            for chunk in _chunks(local):
                digest.update(chunk)
        except OSError as e:
            raise PrinterError(f"cannot read {local}: {e}") from e
        boundary = uuid.uuid4().hex
        fields = {"root": "gcodes", "print": "false", "checksum": digest.hexdigest()}
        head = "".join(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
            for key, value in fields.items()
        )
        head += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        )
        prefix, suffix = head.encode(), f"\r\n--{boundary}--\r\n".encode()
        headers = self._headers(
            {
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(len(prefix) + size + len(suffix)),
            }
        )
        connection = self._connection(max(self.timeout_s, UPLOAD_TIMEOUT_S))
        try:
            connection.putrequest("POST", "/server/files/upload")
            for key, value in headers.items():
                connection.putheader(key, value)
            connection.endheaders(prefix)
            for chunk in _chunks(local):
                connection.send(chunk)
            connection.send(suffix)
            # epistem/moonraker-upload-answer-has-no-result.md
            answer = self._answer(connection, bare=True)
        except OSError as e:
            raise PrinterError(f"the upload of {name} to {self.where} failed: {e}") from e
        except http.client.HTTPException as e:
            raise PrinterError(f"the upload of {name} to {self.where} failed: {e}") from e
        finally:
            connection.close()
        match answer:
            case {"item": dict(item)}:
                # epistem/moonraker-upload-answer-may-lack-size.md
                stored = item["size"] if "size" in item else self._stored_size(name)
                if stored != size:
                    raise PrinterError(f"{name} is {stored} bytes on the printer, {size} locally")
                return {**{str(key): value for key, value in item.items()}, "size": size}
        raise PrinterError(f"Moonraker's answer to the upload of {name} names no stored file")

    def _stored_size(self, name: str) -> int | None:
        """
        The size of the file `name` in the `gcodes` root, or None when it is not listed.
        """
        listed = self.request("GET", "/server/files/list", query={"root": "gcodes"})
        for entry in listed if isinstance(listed, list) else ():
            match entry:
                case {"path": str(path), "size": int(size)} if path == name:
                    return size
        return None

    def download(self, name: str) -> Generator[bytes]:
        """
        The content of the file at the path `name` in the `gcodes` root, in pieces.

        The request ends when the caller closes the generator.
        """
        connection = self._connection(self.timeout_s)
        try:
            target = f"/server/files/gcodes/{quote(name)}"
            connection.request("GET", target, headers=self._headers())
            response = connection.getresponse()
            if response.status != HTTPStatus.OK:
                raise MoonrakerError(
                    f"Moonraker answered {response.status} for {name}", response.status
                )
            while piece := response.read(_CHUNK_BYTES):
                yield piece
        except (OSError, http.client.HTTPException) as e:
            raise PrinterError(f"cannot read {name} from {self.where}: {e}") from e
        finally:
            connection.close()

    def fetch(self, url: str, key: str | None = None) -> tuple[str, bytes]:
        """
        The content type and the body of an HTTP GET of `url`. Moonraker's API key is not
        sent. `key` is that of the server at `url`, and goes out as `X-Api-Key`.

        Only `http` and `https` addresses are fetched, and no redirect is followed: the
        address comes from the printer's own settings.
        """
        try:
            parts = urlsplit(url)
            host, port = parts.hostname, parts.port
        except ValueError as e:
            raise PrinterError(f"{url!r} is not an address: {e}") from e
        if parts.scheme not in ("http", "https") or not host:
            raise PrinterError(f"{url!r} is not an http or https address")
        if parts.scheme == "https":
            connection: http.client.HTTPConnection = http.client.HTTPSConnection(
                host, port, timeout=self.timeout_s, context=ssl.create_default_context()
            )
        else:
            connection = http.client.HTTPConnection(host, port, timeout=self.timeout_s)
        target = quote(parts.path or "/", safe="/%") + (f"?{parts.query}" if parts.query else "")
        try:
            connection.request("GET", target, headers={_API_KEY_HEADER: key} if key else {})
            response = connection.getresponse()
            body = response.read(_MOST_BYTES)
        except (OSError, http.client.HTTPException, UnicodeError) as e:
            raise PrinterError(f"cannot fetch {url}: {e}") from e
        finally:
            connection.close()
        if response.status in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN):
            raise PrinterError(
                f"{url} answered {response.status} {response.reason}: the camera needs a key in "
                "snapshot_key_file that it takes as X-Api-Key"
            )
        if response.status != HTTPStatus.OK:
            raise PrinterError(f"{url} answered {response.status} {response.reason}")
        return response.headers.get_content_type(), body


def _chunks(path: Path) -> Iterator[bytes]:
    with path.open("rb") as source:
        while chunk := source.read(_CHUNK_BYTES):
            yield chunk
