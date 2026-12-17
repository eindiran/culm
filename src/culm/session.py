"""
MQTT session with one printer.

A session logs in, subscribes to the printer's report topic, asks for its firmware list
and a full status, and keeps what the printer sends. The paho network thread only queues
what arrives. `wait` handles the queue on the caller's thread, so one thread reads and
writes the state. Topics and payloads follow
https://github.com/Doridian/OpenBambuAPI/blob/main/mqtt.md.
"""

from __future__ import annotations

import json
import logging
import queue
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Self

import paho.mqtt.client as mqtt

from culm.connection import (
    DEFAULT_TIMEOUT_S,
    MQTT_PORT,
    USERNAME,
    PrinterError,
    build_tls_context,
    read_serial,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path
    from types import TracebackType

    from paho.mqtt.properties import Properties
    from paho.mqtt.reasoncodes import ReasonCode

logger = logging.getLogger(__name__)

# An H2S answers both: epistem/h2s-answers-mqtt-status-requests.md
_GET_VERSION = {"info": {"sequence_id": "0", "command": "get_version"}}
_PUSH_ALL = {"pushing": {"sequence_id": "0", "command": "pushall", "version": 1, "push_target": 1}}
# The `command` of a report that carries status and is not a reply to a request.
_STATUS_COMMAND = "push_status"


@dataclass
class PrinterState:
    """
    What the printer sent, merged across report messages.
    """

    modules: list[dict[str, object]] = field(default_factory=list)
    """
    Entries of the get_version reply: name, sw_ver, hw_ver, sn.
    """
    status: dict[str, object] = field(default_factory=dict)
    """
    The `print` object of status reports. Later reports overwrite the keys they carry.
    """
    replies: dict[str, dict[str, object]] = field(default_factory=dict)
    """
    The printer's latest reply to each command, by command name.
    """
    reports: int = 0
    """
    How many status reports have been merged into `status`.
    """

    @property
    def complete(self) -> bool:
        """
        Whether both the firmware list and a status with a print state have arrived.
        """
        return bool(self.modules) and "gcode_state" in self.status

    def merge(self, payload: bytes) -> None:
        """
        Fold one report message in. A message of another kind is ignored.
        """
        try:
            message = json.loads(payload)
        except (json.JSONDecodeError, UnicodeDecodeError):
            logger.warning("ignoring a report that is not JSON (%d bytes)", len(payload))
            return
        match message:
            case {"info": {"command": "get_version", "module": list(modules)}}:
                self.modules = [module for module in modules if isinstance(module, dict)]
            case {"print": {"command": str(command), **reply}} if command != _STATUS_COMMAND:
                self.replies[command] = reply
            case {"system": {"command": str(command), **reply}}:
                self.replies[command] = reply
            case {"print": dict(status)}:
                self.status.update(status)
                self.reports += 1
            case _:
                logger.debug("ignoring a report of another kind")


class PrinterSession:
    """
    A logged-in MQTT connection to one printer. Use it as a context manager.
    """

    def __init__(
        self,
        host: str,
        access_code: str,
        ca_file: Path,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        expected_serial: str | None = None,
    ) -> None:
        """
        Connect to the printer at `host`.

        Raises `PrinterError` when the printer cannot be reached, its certificate does not
        verify, or it names another serial number than `expected_serial`. A refused login
        raises from the first `wait`.
        """
        context = build_tls_context(ca_file)
        self.serial = read_serial(host, context, timeout_s)
        if expected_serial and expected_serial != self.serial:
            raise PrinterError(f"the certificate at {host} names another serial number")
        self.state = PrinterState()
        self._timeout_s = timeout_s
        # How often the broker has accepted the login: once, and once more per reconnect.
        self._logins = 0
        self._events: queue.Queue[ReasonCode | bytes] = queue.Queue()
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self._client.username_pw_set(USERNAME, access_code)
        # paho matches no name here, because the context's name check is off, and still
        # verifies the chain: epistem/paho-name-match-uses-dialed-host.md
        self._client.tls_set_context(context)
        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message
        # paho uses this for each reconnect too, and `close` waits for one that is under
        # way, so a long timeout for the printer's answers does not lengthen it.
        self._client.connect_timeout = min(timeout_s, DEFAULT_TIMEOUT_S)
        try:
            self._client.connect(host, MQTT_PORT)
        except OSError as e:
            raise PrinterError(f"cannot connect to {host}:{MQTT_PORT}: {e}") from e
        self._client.loop_start()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self.close()

    def _on_connect(
        self,
        _client: mqtt.Client,
        _userdata: object,
        _flags: mqtt.ConnectFlags,
        reason: ReasonCode,
        _properties: Properties | None,
    ) -> None:
        self._events.put(reason)

    def _on_message(
        self, _client: mqtt.Client, _userdata: object, message: mqtt.MQTTMessage
    ) -> None:
        self._events.put(bytes(message.payload))

    def close(self) -> None:
        """
        Disconnect from the broker.
        """
        self._client.disconnect()
        self._client.loop_stop()
        # The client and this session hold each other through the callbacks. Without them
        # the client is freed here, and with it the two sockets paho wakes its loop with.
        self._client.on_connect = None
        self._client.on_message = None

    def _publish(self, payload: Mapping[str, object]) -> bool:
        """
        Publish one request. False when the connection is down, and nothing was sent.
        """
        sent = self._client.publish(f"device/{self.serial}/request", json.dumps(payload))
        return sent.rc == mqtt.MQTT_ERR_SUCCESS

    def request(self, payload: Mapping[str, object]) -> None:
        """
        Publish one request to the printer.

        What the printer sent is handled first, so a connection that came back is
        subscribed again before the request goes out. Raises `PrinterError` when the
        connection is down and does not come back in time: paho drops what is published
        over a connection that is down.
        """
        self.wait(lambda: False, 0)
        if self._publish(payload):
            return
        logins = self._logins
        if not self.wait(lambda: self._logins > logins) or not self._publish(payload):
            raise PrinterError("the connection to the printer is down: the request was not sent")

    def wait(self, done: Callable[[], bool], timeout_s: float | None = None) -> bool:
        """
        Handle what the printer sends until `done()` holds. False when time ran out.

        Raises `PrinterError` when the printer refuses the login.
        """
        deadline = time.monotonic() + (self._timeout_s if timeout_s is None else timeout_s)
        while not done():
            try:
                event = self._events.get(timeout=max(deadline - time.monotonic(), 0))
            except queue.Empty:
                return False
            if isinstance(event, bytes):
                self.state.merge(event)
            elif event.is_failure:
                raise PrinterError(
                    f"the printer refused the login ({event}); check the access code"
                )
            else:
                self._client.subscribe(f"device/{self.serial}/report")
                self._publish(_GET_VERSION)
                self._publish(_PUSH_ALL)
                self._logins += 1
        return True

    def wait_for_state(self) -> PrinterState:
        """
        The state once the firmware list and a full status have arrived.

        Raises `PrinterError` when the printer sends no report in time. A printer that
        sends only one of the two returns what arrived.
        """
        self.wait(lambda: self.state.complete)
        if not self.state.modules and not self.state.status:
            raise PrinterError(f"the printer sent no report within {self._timeout_s:g} s")
        return self.state

    def refresh(self, timeout_s: float | None = None) -> bool:
        """
        Ask for a full status report and wait for a report. False when none arrives in time.

        The status keeps what earlier reports said. A report that arrives ahead of the
        full one may carry only what changed, and the status is whole with it too.
        """
        # What is queued came before the request and is no answer to it.
        self.wait(lambda: False, 0)
        seen = self.state.reports
        self.request(_PUSH_ALL)
        return self.wait(lambda: self.state.reports > seen, timeout_s)

    def command(self, section: str, name: str, **fields: object) -> Mapping[str, object] | None:
        """
        Publish the command `name` under `section` and return the printer's reply.

        None when no reply arrives in time. `fields` may carry its own `sequence_id`.
        Raises `PrinterError` when the command could not be sent.
        """
        # A reply that is still queued answers an earlier request of this name.
        self.wait(lambda: False, 0)
        self.state.replies.pop(name, None)
        self.request({section: {"sequence_id": "0", "command": name, **fields}})
        self.wait(lambda: name in self.state.replies)
        return self.state.replies.get(name)
