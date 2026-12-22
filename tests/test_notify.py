"""
Tests for the ntfy notifier against an HTTP server on the loopback address.
"""

import http.server
import threading
from collections.abc import Iterator
from email.header import decode_header, make_header
from pathlib import Path

import pytest

from culm.notify import NotifyError, Ntfy, read_topic

TOPIC = "culm-Zm9vYmFy_1"
MOVED = 301


class Recorder(http.server.HTTPServer):
    """
    Keeps each request it gets and answers with `status`, or with no HTTP when that is None.

    Its answers end before the length they announce.
    """

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.status: int | None = 200
        self.requests: list[tuple[str, str, dict[str, str], bytes]] = []

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"


class _Handler(http.server.BaseHTTPRequestHandler):
    def _record(self) -> None:
        recorder = self.server
        assert isinstance(recorder, Recorder)
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        recorder.requests.append((self.command, self.path, dict(self.headers), body))
        if recorder.status is None:
            self.wfile.write(b"this is no HTTP answer\r\n\r\n")
            return
        self.send_response(recorder.status)
        if recorder.status == MOVED:
            self.send_header("Location", f"{recorder.url}/elsewhere")
        # More than the body that follows, like an answer that breaks off.
        self.send_header("Content-Length", "100")
        self.end_headers()
        self.wfile.write(b"{}")

    do_POST = _record  # noqa: N815 - the name http.server looks up
    do_PUT = _record  # noqa: N815
    do_GET = _record  # noqa: N815

    def log_message(self, format: str, *args: object) -> None:
        """
        Print nothing for a request.
        """


@pytest.fixture
def server() -> Iterator[Recorder]:
    recorder = Recorder()
    thread = threading.Thread(target=recorder.serve_forever, daemon=True)
    thread.start()
    yield recorder
    recorder.shutdown()
    recorder.server_close()
    thread.join()


def test_a_text_notification_is_one_post_to_the_topic(server: Recorder) -> None:
    Ntfy(TOPIC, server.url).send("Print finished: cube", "Layer 10 of 10, 100%.", priority=4)
    [(method, path, headers, body)] = server.requests
    assert (method, path, body) == ("POST", f"/{TOPIC}", b"Layer 10 of 10, 100%.")
    assert (headers["Title"], headers["Priority"]) == ("Print finished: cube", "4")


def test_a_photo_is_the_body_and_the_text_moves_to_a_header(
    server: Recorder, tmp_path: Path
) -> None:
    frame = tmp_path / "20260102T030405-job_finished.jpg"
    frame.write_bytes(b"\xff\xd8 frame")
    Ntfy(TOPIC, server.url).send("Print finished", "Layer 10 of 10, 100%.", image=frame)
    [(method, _path, headers, body)] = server.requests
    assert (method, body) == ("PUT", b"\xff\xd8 frame")
    assert headers["Filename"] == frame.name
    assert headers["Message"] == "Layer 10 of 10, 100%."


def test_text_outside_ascii_is_sent_in_a_form_a_header_can_carry(server: Recorder) -> None:
    title = "Print finished: Würfel 20 mm"
    Ntfy(TOPIC, server.url).send(title, "done")
    [(_method, _path, headers, _body)] = server.requests
    assert headers["Title"].isascii()
    assert str(make_header(decode_header(headers["Title"]))) == title


def test_a_refusal_is_an_error_that_leaves_the_topic_out(server: Recorder) -> None:
    server.status = 429
    with pytest.raises(NotifyError, match="answered 429") as caught:
        Ntfy(TOPIC, server.url).send("Print finished", "done")
    assert TOPIC not in str(caught.value)
    assert caught.value.__cause__ is None


def test_a_redirect_is_an_error_and_is_not_followed(server: Recorder) -> None:
    server.status = MOVED
    with pytest.raises(NotifyError, match="answered 301"):
        Ntfy(TOPIC, server.url).send("Print finished", "done")
    assert [(method, path) for method, path, _, _ in server.requests] == [("POST", f"/{TOPIC}")]


def test_an_answer_that_is_not_http_is_an_error_that_leaves_the_topic_out(server: Recorder) -> None:
    server.status = None
    with pytest.raises(NotifyError, match="was not HTTP") as caught:
        Ntfy(TOPIC, server.url, timeout_s=2.0).send("Print finished", "done")
    assert TOPIC not in str(caught.value)
    assert caught.value.__cause__ is None


def test_a_server_that_cannot_be_reached_is_an_error(server: Recorder) -> None:
    closed = server.url
    # Windows raises in a serve_forever whose socket is closed under it.
    server.shutdown()
    server.server_close()
    with pytest.raises(NotifyError, match="cannot reach the ntfy server"):
        Ntfy(TOPIC, closed, timeout_s=2.0).send("Print finished", "done")
    with pytest.raises(NotifyError, match="not an http or https address"):
        Ntfy(TOPIC, "ftp://ntfy.test").send("Print finished", "done")


def test_read_topic_takes_only_what_ntfy_accepts(tmp_path: Path) -> None:
    file = tmp_path / "ntfy_topic"
    assert read_topic(file) is None
    file.write_text(f"{TOPIC}\n", encoding="utf-8")
    assert read_topic(file) == TOPIC
    file.write_text("my topic/1\n", encoding="utf-8")
    with pytest.raises(NotifyError, match="does not hold an ntfy topic"):
        read_topic(file)
