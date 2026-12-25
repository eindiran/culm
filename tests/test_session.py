"""
Tests for how report messages are merged into a printer's state, and for a session with
the MQTT client replaced by a fake broker.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pytest

from culm.backends.bambu import session as session_module
from culm.backends.bambu.session import PrinterSession, PrinterState
from culm.backends.base import DEFAULT_TIMEOUT_S
from culm.errors import PrinterError

# A report message, as the printer sends it.
type Report = dict[str, dict[str, object]]
# paho's MQTT_ERR_NO_CONN.
NO_CONNECTION = 4
PAUSED: Report = {"print": {"command": "pause", "result": "SUCCESS"}}

FIRMWARE: Report = {
    "info": {"command": "get_version", "module": [{"name": "ota", "sw_ver": "1.2"}]}
}
PRINTING: Report = {
    "print": {
        "command": "push_status",
        "gcode_state": "RUNNING",
        "subtask_name": "cube",
        "layer_num": 3,
        "print_error": 0,
    }
}


def _report(document: object) -> bytes:
    return json.dumps(document).encode()


def test_merge_keeps_earlier_status_keys_across_partial_reports() -> None:
    state = PrinterState()
    state.merge(
        _report({"print": {"command": "push_status", "gcode_state": "RUNNING", "mc_percent": 10}})
    )
    state.merge(_report({"print": {"mc_percent": 11}}))
    assert state.status["gcode_state"] == "RUNNING"
    assert state.status["mc_percent"] == 11


def test_merge_ignores_what_is_not_a_report() -> None:
    state = PrinterState()
    for payload in (b"not json", b"\xff\xfe", _report({"other": 1}), _report({"print": 5})):
        state.merge(payload)
    assert state == PrinterState()


def test_complete_needs_both_firmware_and_print_state() -> None:
    state = PrinterState()
    state.merge(_report({"print": {"gcode_state": "IDLE"}}))
    assert not state.complete
    state.merge(_report({"info": {"command": "get_version", "module": [{"name": "ota"}, 7]}}))
    assert state.complete
    assert state.modules == [{"name": "ota"}]


def test_command_replies_are_kept_apart_from_status() -> None:
    state = PrinterState()
    state.merge(_report({"print": {"command": "push_status", "gcode_state": "FINISH"}}))
    state.merge(_report({"print": {"command": "project_file", "result": "SUCCESS", "err_code": 0}}))
    state.merge(_report({"system": {"command": "ledctrl", "result": "success"}}))
    assert state.replies == {
        "project_file": {"result": "SUCCESS", "err_code": 0},
        "ledctrl": {"result": "success"},
    }
    assert "result" not in state.status
    assert state.status["gcode_state"] == "FINISH"


@dataclass
class FakeBroker:
    """
    Stands in for paho's client: it accepts or refuses the login and answers each request
    with the next list of reports scripted for its command.

    While `connected` is false it drops what is published, as paho does. With
    `comes_back` the connection returns right after the first request it dropped.
    """

    refuses_login: bool = False
    connected: bool = True
    comes_back: bool = False
    answers: dict[str, list[list[Report]]] = field(default_factory=dict)
    received: list[str] = field(default_factory=list)
    """
    What reached the broker, in order: SUBSCRIBE, or the command of a request.
    """
    requests: list[dict[str, object]] = field(default_factory=list)
    on_connect: Callable[..., None] | None = None
    on_message: Callable[..., None] | None = None
    connect_timeout: float = 5.0

    def username_pw_set(self, _username: str, _password: str) -> None:
        return None

    def tls_set_context(self, _context: object) -> None:
        return None

    def connect(self, _host: str, _port: int) -> None:
        return None

    def loop_start(self) -> None:
        self.login()

    def loop_stop(self) -> None:
        return None

    def disconnect(self) -> None:
        return None

    def login(self) -> None:
        """
        Answer a login, as the broker does on the first connection and on each later one.
        """
        self.connected = True
        assert self.on_connect is not None
        self.on_connect(self, None, None, SimpleNamespace(is_failure=self.refuses_login), None)

    def deliver(self, document: Report) -> None:
        """
        Send one report to the session.
        """
        assert self.on_message is not None
        self.on_message(self, None, SimpleNamespace(payload=_report(document)))

    def subscribe(self, _topic: str) -> None:
        self.received.append("SUBSCRIBE")

    def publish(self, _topic: str, payload: str) -> SimpleNamespace:
        if not self.connected:
            if self.comes_back:
                self.login()
            return SimpleNamespace(rc=NO_CONNECTION)
        [request] = json.loads(payload).values()
        self.requests.append(request)
        self.received.append(request["command"])
        scripted = self.answers.get(request["command"], [])
        for document in scripted.pop(0) if scripted else []:
            self.deliver(document)
        return SimpleNamespace(rc=0)


@pytest.fixture
def broker(monkeypatch: pytest.MonkeyPatch) -> FakeBroker:
    """
    A broker that every session of the test connects to, for the printer SERIAL.
    """
    fake = FakeBroker(answers={"get_version": [[FIRMWARE]], "pushall": [[PRINTING]]})
    monkeypatch.setattr(session_module.mqtt, "Client", lambda _version: fake)
    monkeypatch.setattr(session_module, "build_tls_context", lambda _ca_file: None)
    monkeypatch.setattr(session_module, "read_serial", lambda *_args: "SERIAL")
    return fake


def _session(timeout_s: float = 0.05) -> PrinterSession:
    return PrinterSession("printer.test", "12345678", Path("ca.cer"), timeout_s=timeout_s)


def test_a_session_subscribes_and_asks_for_firmware_and_status(broker: FakeBroker) -> None:
    with _session() as session:
        state = session.wait_for_state()
    assert broker.received == ["SUBSCRIBE", "get_version", "pushall"]
    assert (broker.on_connect, broker.on_message) == (None, None)
    assert (state.modules, state.status["subtask_name"]) == (FIRMWARE["info"]["module"], "cube")


def test_the_sessions_timeout_bounds_the_connect_up_to_the_default(broker: FakeBroker) -> None:
    with _session(timeout_s=0.25):
        assert broker.connect_timeout == 0.25
    with _session(timeout_s=120.0):
        assert broker.connect_timeout == DEFAULT_TIMEOUT_S


def test_a_refused_login_is_reported(broker: FakeBroker) -> None:
    broker.refuses_login = True
    with _session() as session, pytest.raises(PrinterError, match="refused the login"):
        session.wait_for_state()
    assert broker.requests == []


def test_a_printer_that_sends_nothing_is_reported(broker: FakeBroker) -> None:
    broker.answers.clear()
    with _session() as session, pytest.raises(PrinterError, match="sent no report"):
        session.wait_for_state()


def test_refresh_keeps_the_status_whole_when_a_partial_report_comes_first(
    broker: FakeBroker,
) -> None:
    changed_only: Report = {
        "print": {"command": "push_status", "gcode_state": "RUNNING", "layer_num": 4}
    }
    broker.answers["pushall"].append([changed_only, PRINTING])
    with _session() as session:
        session.wait_for_state()
        assert session.refresh()
        assert session.state.status == {**PRINTING["print"], "layer_num": 4}
        assert not session.refresh()


def test_a_command_returns_the_printers_reply_or_none(broker: FakeBroker) -> None:
    broker.answers["pause"] = [[PAUSED]]
    with _session() as session:
        session.wait_for_state()
        assert session.command("print", "pause", param="") == {"result": "SUCCESS"}
        assert session.command("print", "pause", param="") is None
    assert broker.requests[-1] == {"sequence_id": "0", "command": "pause", "param": ""}


def test_a_command_is_not_answered_by_a_reply_that_was_already_on_its_way(
    broker: FakeBroker,
) -> None:
    broker.answers["pause"] = [[PAUSED]]
    with _session() as session:
        session.wait_for_state()
        broker.deliver({"print": {"command": "pause", "result": "FAIL"}})
        assert session.command("print", "pause", param="") == {"result": "SUCCESS"}


def test_a_command_goes_out_after_a_returned_connection_is_subscribed_again(
    broker: FakeBroker,
) -> None:
    broker.answers["pause"] = [[PAUSED]]
    with _session() as session:
        session.wait_for_state()
        broker.login()
        assert session.command("print", "pause", param="") == {"result": "SUCCESS"}
    assert broker.received[3:] == ["SUBSCRIBE", "get_version", "pushall", "pause"]


@pytest.mark.parametrize("comes_back", [True, False])
def test_a_command_over_a_connection_that_is_down_is_sent_later_or_reported(
    broker: FakeBroker, comes_back: bool
) -> None:
    broker.answers["pause"] = [[PAUSED]]
    with _session() as session:
        session.wait_for_state()
        broker.connected, broker.comes_back = False, comes_back
        if comes_back:
            assert session.command("print", "pause", param="") == {"result": "SUCCESS"}
        else:
            with pytest.raises(PrinterError, match="the request was not sent"):
                session.command("print", "pause", param="")
            with pytest.raises(PrinterError, match="the request was not sent"):
                session.refresh()
    assert broker.received.count("pause") == comes_back
