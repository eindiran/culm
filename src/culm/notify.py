"""
Notifications to the user's phone through an ntfy server.

A notification is one HTTP request to `server/topic`: https://docs.ntfy.sh/publish/.
Anyone who knows a topic on the hosted ntfy.sh can read and write it, so the topic is
kept in a file: epistem/watcher-notifies-through-ntfy.md.
"""

from __future__ import annotations

import base64
import http.client
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

from culm.text import SETTINGS_ENCODING

if TYPE_CHECKING:
    from pathlib import Path

DEFAULT_PRIORITY = 3
# What ntfy accepts as a topic name.
_TOPIC = re.compile(r"[-_A-Za-z0-9]{1,64}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """
    Turns a redirect into the error of its status.

    urllib follows the redirect of a POST with a GET that has no body, which the server
    answers with 200, so the notification would be lost and counted as sent:
    https://docs.python.org/3/library/urllib.request.html#urllib.request.HTTPRedirectHandler.redirect_request
    """

    def redirect_request(self, *_args: object, **_fields: object) -> None:
        """
        No request follows a redirect.
        """


_OPENER = urllib.request.build_opener(_NoRedirect)


class NotifyError(Exception):
    """
    A notification that was not delivered to the server. Its text never holds the topic.
    """


class Notifier(Protocol):
    """
    Something that can tell the user one thing.
    """

    def send(
        self, title: str, message: str, *, priority: int = DEFAULT_PRIORITY, image: Path | None
    ) -> None:
        """
        Deliver one notification, with `image` attached when given.

        `message` is one line. `priority` runs from 1 (lowest) to 5. Raises NotifyError.
        """
        ...


def read_topic(path: Path) -> str | None:
    """
    The ntfy topic in `path`, or None when there is no such file.

    Raises NotifyError when the file holds something ntfy would not take as a topic.
    """
    try:
        topic = path.read_text(encoding=SETTINGS_ENCODING).strip()
    except FileNotFoundError:
        return None
    except UnicodeError as e:
        raise NotifyError(f"{path} is not UTF-8 text") from e
    except OSError as e:
        raise NotifyError(f"cannot read {path}: {e}") from e
    if not _TOPIC.fullmatch(topic):
        raise NotifyError(
            f"{path} does not hold an ntfy topic: 1 to 64 letters, digits, dashes or underscores"
        )
    return topic


def _header(text: str) -> str:
    """
    `text` as an HTTP header value: as it is when ASCII, else in RFC 2047 form.
    """
    line = " ".join(text.split())
    if line.isascii():
        return line
    return f"=?UTF-8?B?{base64.b64encode(line.encode()).decode()}?="


@dataclass(frozen=True)
class Ntfy:
    """
    Publishes to one topic of an ntfy server.
    """

    topic: str = field(repr=False)
    server: str = "https://ntfy.sh"
    timeout_s: float = 15.0

    def send(
        self,
        title: str,
        message: str,
        *,
        priority: int = DEFAULT_PRIORITY,
        image: Path | None = None,
    ) -> None:
        """
        Publish one notification. With `image` the request body is the file.
        """
        if not self.server.startswith(("https://", "http://")):
            raise NotifyError(f"the ntfy server {self.server!r} is not an http or https address")
        headers = {"Title": _header(title), "Priority": str(priority)}
        if image is None:
            method, body = "POST", message.encode()
        else:
            try:
                method, body = "PUT", image.read_bytes()
            except OSError as e:
                raise NotifyError(f"cannot read {image}: {e}") from e
            headers |= {"Filename": _header(image.name), "Message": _header(message)}
        request = urllib.request.Request(
            f"{self.server.rstrip('/')}/{self.topic}", data=body, headers=headers, method=method
        )
        try:
            # The status says that the server took the notification. The body is not read:
            # one that breaks off would make a delivered notification look undelivered.
            with _OPENER.open(request, timeout=self.timeout_s):
                pass
        except urllib.error.HTTPError as e:
            # Not chained, like the cases below: the error holds the address, and so the topic.
            raise NotifyError(f"the ntfy server answered {e.code} {e.reason}") from None
        except urllib.error.URLError as e:
            raise NotifyError(f"cannot reach the ntfy server: {e.reason}") from None
        except OSError as e:
            raise NotifyError(f"cannot reach the ntfy server: {e}") from None
        except http.client.HTTPException as e:
            # Its text can quote the address, so only its kind is given.
            raise NotifyError(
                f"the ntfy server's answer was not HTTP ({type(e).__name__})"
            ) from None
