"""
Switch a Bambu printer's light and switch it back, to show whether it accepts a command.

Publishes `system.ledctrl` twice and prints the printer's reply and the light's reported
mode after each, then leaves the light in the mode it started in. Never prints the serial
number, so that the output can be quoted as evidence. The request follows
https://github.com/Doridian/OpenBambuAPI/blob/main/mqtt.md.
"""

from __future__ import annotations

import argparse
import json
import queue
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

import paho.mqtt.client as mqtt

from culm.backends.bambu.connection import (
    DEFAULT_ACCESS_CODE_FILE,
    DEFAULT_CA_FILE,
    MQTT_PORT,
    USERNAME,
    build_tls_context,
    read_access_code,
    read_serial,
)
from culm.errors import PrinterError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from paho.mqtt.properties import Properties
    from paho.mqtt.reasoncodes import ReasonCode

PUSH_ALL = {"pushing": {"sequence_id": "0", "command": "pushall", "version": 1, "push_target": 1}}
DEFAULT_TIMEOUT_S = 15.0
# How long to wait for the printer to report a change by itself before asking for a
# full status.
SETTLE_S = 4.0
# Long enough for a person at the printer to see the light change.
HOLD_S = 2.0


class Printer:
    """
    An MQTT session that tracks the printer's lights and its last `ledctrl` reply.
    """

    def __init__(self, host: str, serial: str, access_code: str, ca_file: Path) -> None:
        """
        Connect to the broker at `host`. The login result arrives in `wait`.
        """
        self.lights: dict[str, str] = {}
        self.reply: Mapping[str, object] | None = None
        self._serial = serial
        self._events: queue.Queue[ReasonCode | bytes] = queue.Queue()
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self._client.username_pw_set(USERNAME, access_code)
        self._client.tls_set_context(build_tls_context(ca_file))
        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message
        try:
            self._client.connect(host, MQTT_PORT)
        except OSError as e:
            raise PrinterError(f"cannot connect to {host}:{MQTT_PORT}: {e}") from e
        self._client.loop_start()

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

    def request(self, payload: Mapping[str, object]) -> None:
        """
        Publish one request to the printer.
        """
        self._client.publish(f"device/{self._serial}/request", json.dumps(payload))

    def wait(self, done: Callable[[], bool], timeout_s: float) -> bool:
        """
        Handle what the printer sends until `done()` holds. False when time ran out.
        """
        deadline = time.monotonic() + timeout_s
        while not done():
            try:
                event = self._events.get(timeout=max(deadline - time.monotonic(), 0))
            except queue.Empty:
                return False
            if isinstance(event, bytes):
                self._merge(event)
            elif event.is_failure:
                raise PrinterError(f"the printer refused the login ({event})")
            else:
                self._client.subscribe(f"device/{self._serial}/report")
                self.request(PUSH_ALL)
        return True

    def _merge(self, payload: bytes) -> None:
        try:
            report = json.loads(payload)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return
        match report:
            case {"print": {"lights_report": list(entries)}}:
                for entry in entries:
                    match entry:
                        case {"node": str(node), "mode": str(mode)}:
                            self.lights[node] = mode
            case {"system": {"command": "ledctrl", **reply}}:
                self.reply = reply

    def switch(self, node: str, mode: str, timeout_s: float) -> str:
        """
        Send one `ledctrl` and describe the reply and the mode the printer then reports.
        """
        self.reply = None
        self.request(
            {
                "system": {
                    "sequence_id": "0",
                    "command": "ledctrl",
                    "led_node": node,
                    "led_mode": mode,
                    # Used by the flashing mode only, and required in every request.
                    "led_on_time": 500,
                    "led_off_time": 500,
                    "loop_times": 1,
                    "interval_time": 1000,
                }
            }
        )

        def done() -> bool:
            return self.reply is not None and self.lights.get(node) == mode

        if not self.wait(done, SETTLE_S):
            self.request(PUSH_ALL)
            self.wait(done, timeout_s)
        return f"reply: {describe(self.reply)}; {node} reported: {self.lights.get(node)}"


def describe(reply: Mapping[str, object] | None) -> str:
    """
    The fields of a command reply that say whether the printer accepted it.
    """
    if reply is None:
        return "none"
    fields = [f"{key}={reply[key]}" for key in ("result", "reason", "err_code") if reply.get(key)]
    return ", ".join(fields) or "no result field"


def main() -> int:
    """
    Run the probe. Returns 0 when the printer reported both changes, 1 otherwise.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="IP address or hostname of the printer")
    parser.add_argument("--node", default="chamber_light", help="light to switch")
    parser.add_argument("--access-code-file", type=Path, default=DEFAULT_ACCESS_CODE_FILE)
    parser.add_argument("--ca-file", type=Path, default=DEFAULT_CA_FILE)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S, metavar="SECONDS")
    args = parser.parse_args()

    try:
        serial = read_serial(args.host, build_tls_context(args.ca_file), args.timeout)
        access_code = read_access_code(args.access_code_file.expanduser())
        printer = Printer(args.host, serial, access_code, args.ca_file)
    except PrinterError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    try:
        printer.wait(lambda: args.node in printer.lights, args.timeout)
        before = printer.lights.get(args.node)
        if before not in ("on", "off"):
            print(f"error: {args.node} is reported as {before}", file=sys.stderr)
            return 1
        print(f"{args.node} reported: {before}")
        other = "off" if before == "on" else "on"
        print(f"ledctrl {other} -> {printer.switch(args.node, other, args.timeout)}")
        changed = printer.lights.get(args.node) == other
        time.sleep(HOLD_S)
        print(f"ledctrl {before} -> {printer.switch(args.node, before, args.timeout)}")
        restored = printer.lights.get(args.node) == before
    except PrinterError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    finally:
        printer.close()
    return 0 if changed and restored else 1


if __name__ == "__main__":
    sys.exit(main())
