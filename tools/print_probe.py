"""
Start a print of a file already on a Bambu printer's storage, and report what happens.

`start` publishes `print.project_file` for a sliced .gcode.3mf in the root of the
printer's FTPS storage, prints the printer's reply, and follows its state for a while.
`stop` publishes `print.stop`. Starting moves and heats the printer, so the bed has to be
clear. Never prints the serial number.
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
REPLY_TIMEOUT_S = 15.0
BUSY_STATES = frozenset({"RUNNING", "PREPARE", "PAUSE", "SLICING"})
# Status fields whose changes are printed while following a print.
FOLLOWED = ("gcode_state", "stg_cur", "print_error", "layer_num")


class Session:
    """
    An MQTT session that keeps the printer's latest status and its command replies.
    """

    def __init__(self, host: str, serial: str, access_code: str, ca_file: Path) -> None:
        """
        Connect to the broker at `host`. The login result arrives in `wait`.
        """
        self.status: dict[str, object] = {}
        self.replies: dict[str, Mapping[str, object]] = {}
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
            case {"print": {"command": str(command), **fields}} if command != "push_status":
                self.replies[command] = fields
            case {"print": dict(fields)}:
                self.status.update(fields)

    def followed(self) -> tuple[object, ...]:
        """
        The values of the status fields that `start` reports while it follows a print.
        """
        return tuple(self.status.get(key) for key in FOLLOWED)

    def wait_for_change(self, seen: tuple[object, ...], timeout_s: float) -> bool:
        """
        Wait until the followed fields differ from `seen`. False when time ran out.
        """
        return self.wait(lambda: self.followed() != seen, timeout_s)


def project_file(name: str, plate: int) -> dict[str, object]:
    """
    The request that prints plate `plate` of a .gcode.3mf in the storage root.

    The filament is the external spool, and bed leveling is on. The field set is the one
    in epistem/h2s-project-file-request.md.
    """
    return {
        "print": {
            "sequence_id": "20000",
            "command": "project_file",
            "param": f"Metadata/plate_{plate}.gcode",
            "url": f"ftp:///{name}",
            "file": name,
            "md5": "",
            "bed_type": "auto",
            "timelapse": False,
            "bed_leveling": True,
            "auto_bed_leveling": 1,
            "flow_cali": False,
            "extrude_cali_flag": 2,
            "extrude_cali_manual_mode": 0,
            "vibration_cali": True,
            "layer_inspect": False,
            "nozzle_offset_cali": 0,
            "use_ams": False,
            "ams_mapping": [-1],
            "ams_mapping2": [{"ams_id": 255, "slot_id": 0}],
            "subtask_name": name.removesuffix(".3mf").removesuffix(".gcode"),
            "profile_id": "0",
            "project_id": "0",
            "subtask_id": "0",
            "task_id": "0",
        }
    }


def describe(reply: Mapping[str, object] | None) -> str:
    """
    The fields of a command reply that say whether the printer accepted it.
    """
    if reply is None:
        return "none"
    fields = [f"{key}={reply[key]}" for key in ("result", "reason", "err_code") if key in reply]
    return ", ".join(fields) or "no result field"


def start(session: Session, name: str, plate: int, follow_s: float) -> int:
    """
    Start the print and follow it. Returns 0 when the printer left its idle state.
    """
    session.wait(lambda: "gcode_state" in session.status, REPLY_TIMEOUT_S)
    before = session.status.get("gcode_state")
    print(f"state before: {before}")
    if before is None or before in BUSY_STATES:
        print("error: the printer is busy or did not report its state", file=sys.stderr)
        return 1
    session.request(project_file(name, plate))
    session.wait(lambda: "project_file" in session.replies, REPLY_TIMEOUT_S)
    print(f"project_file reply: {describe(session.replies.get('project_file'))}")
    deadline = time.monotonic() + follow_s
    seen = session.followed()
    while (remaining := deadline - time.monotonic()) > 0:
        if session.wait_for_change(seen, remaining):
            seen = session.followed()
            print(", ".join(f"{key}={value}" for key, value in zip(FOLLOWED, seen, strict=True)))
    return 0 if session.status.get("gcode_state") in BUSY_STATES else 1


def stop(session: Session) -> int:
    """
    Stop the running print. Returns 0 when the printer replied.
    """
    session.wait(lambda: "gcode_state" in session.status, REPLY_TIMEOUT_S)
    print(f"state before: {session.status.get('gcode_state')}")
    session.request({"print": {"sequence_id": "0", "command": "stop", "param": ""}})
    replied = session.wait(lambda: "stop" in session.replies, REPLY_TIMEOUT_S)
    print(f"stop reply: {describe(session.replies.get('stop'))}")
    session.wait(lambda: session.status.get("gcode_state") not in BUSY_STATES, REPLY_TIMEOUT_S)
    print(f"state after: {session.status.get('gcode_state')}")
    return 0 if replied else 1


def main() -> int:
    """
    Run the command named on the command line.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="IP address or hostname of the printer")
    parser.add_argument("--access-code-file", type=Path, default=DEFAULT_ACCESS_CODE_FILE)
    parser.add_argument("--ca-file", type=Path, default=DEFAULT_CA_FILE)
    commands = parser.add_subparsers(dest="command", required=True)
    start_parser = commands.add_parser("start", help="print a file in the storage root")
    start_parser.add_argument("name", help="file name of the .gcode.3mf on the printer")
    start_parser.add_argument("--plate", type=int, default=1)
    start_parser.add_argument("--follow", type=float, default=120.0, metavar="SECONDS")
    commands.add_parser("stop", help="stop the running print")
    args = parser.parse_args()

    try:
        serial = read_serial(args.host, build_tls_context(args.ca_file), REPLY_TIMEOUT_S)
        access_code = read_access_code(args.access_code_file.expanduser())
        session = Session(args.host, serial, access_code, args.ca_file)
    except PrinterError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    try:
        if args.command == "start":
            return start(session, args.name, args.plate, args.follow)
        return stop(session)
    except PrinterError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())
