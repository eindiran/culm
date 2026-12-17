"""
Listen to a Bambu printer's report topic and say what it publishes.

Subscribes and, without `--ask`, sends nothing, so the output shows what the printer
reports by itself. Prints how many messages of each kind arrived, how far apart the
status reports were, how many fields each had, how many equaled the one before, which
fields differed from one report to the next, and each change of state, stage, layer or
print error with the seconds since the start. It prints no other value of the status,
so the output can be quoted as evidence.
"""

from __future__ import annotations

import argparse
import contextlib
import itertools
import json
import time
from collections import Counter
from pathlib import Path

import paho.mqtt.client as mqtt

from culm.connection import (
    DEFAULT_ACCESS_CODE_FILE,
    DEFAULT_CA_FILE,
    MQTT_PORT,
    USERNAME,
    build_tls_context,
    read_access_code,
    read_serial,
)

TIMEOUT_S = 15.0
# The request for a full status report, as culm.session sends it.
PUSH_ALL = {"pushing": {"sequence_id": "0", "command": "pushall", "version": 1, "push_target": 1}}
# The fields whose changes are printed with their values.
FOLLOWED = ("gcode_state", "stg_cur", "layer_num", "print_error")

type Message = tuple[float, dict[str, object]]


def listen(args: argparse.Namespace) -> list[Message]:
    """
    Every message on the report topic for `args.seconds`, with the seconds since the start.
    """
    context = build_tls_context(args.ca_file.expanduser())
    serial = read_serial(args.host, context, TIMEOUT_S)
    received: list[Message] = []
    started = time.monotonic()

    def subscribe(client: mqtt.Client, *_rest: object) -> None:
        client.subscribe(f"device/{serial}/report")
        if args.ask:
            client.publish(f"device/{serial}/request", json.dumps(PUSH_ALL))

    def keep(_client: mqtt.Client, _userdata: object, message: mqtt.MQTTMessage) -> None:
        document: dict[str, object] = {"not json": {}}
        with contextlib.suppress(ValueError):
            loaded = json.loads(message.payload)
            if isinstance(loaded, dict):
                document = loaded
        received.append((time.monotonic() - started, document))

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set(USERNAME, read_access_code(args.access_code_file.expanduser()))
    client.tls_set_context(context)
    client.on_connect = subscribe
    client.on_message = keep
    client.connect(args.host, MQTT_PORT)
    client.loop_start()
    time.sleep(args.seconds)
    client.disconnect()
    client.loop_stop()
    return received


def kind_of(document: dict[str, object]) -> str:
    """
    The section and command of a message, such as `print.push_status`.
    """
    section, body = next(iter(document.items()), ("empty", {}))
    command = body.get("command") if isinstance(body, dict) else None
    return f"{section}.{command}"


def summarize(received: list[Message]) -> list[str]:
    """
    The lines that describe the messages.
    """
    kinds = Counter(kind_of(document) for _, document in received)
    lines = [f"messages: {', '.join(f'{n} {kind}' for kind, n in kinds.most_common()) or 'none'}"]
    reports = [
        (at, body)
        for at, document in received
        if isinstance(body := document.get("print"), dict) and body.get("command") == "push_status"
    ]
    if not reports:
        return lines
    gaps = [later - earlier for (earlier, _), (later, _) in itertools.pairwise(reports)]
    sizes = sorted({len(body) for _, body in reports})
    flags = sorted({str(body.get("msg")) for _, body in reports})
    apart = f", {min(gaps):.2f} to {max(gaps):.2f} s apart" if gaps else ""
    lines.append(
        f"status reports: {len(reports)}, the first after {reports[0][0]:.2f} s{apart}; "
        f"fields in each: {sizes}; msg: {flags}"
    )
    differed: Counter[str] = Counter()
    equal = 0
    seen: tuple[object, ...] | None = None
    for index, (at, body) in enumerate(reports):
        if index:
            before = reports[index - 1][1]
            changed = [k for k in before.keys() | body.keys() if before.get(k) != body.get(k)]
            differed.update(changed)
            equal += not changed
        followed = tuple(body.get(key) for key in FOLLOWED)
        if followed != seen:
            seen = followed
            values = ", ".join(
                f"{key}={value}" for key, value in zip(FOLLOWED, followed, strict=True)
            )
            lines.append(f"+{at:.1f} s: {values}")
    names = ", ".join(f"{key} {n}" for key, n in differed.most_common()) or "none"
    lines.append(f"reports equal to the one before: {equal} of {len(reports) - 1}")
    lines.append(f"fields that differed between one report and the next: {names}")
    return lines


def main() -> int:
    """
    Listen to the printer named on the command line and print what it published.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="IP address or hostname of the printer")
    parser.add_argument("--seconds", type=float, default=60.0, help="how long to listen")
    parser.add_argument("--ask", action="store_true", help="ask for one full status report")
    parser.add_argument("--access-code-file", type=Path, default=DEFAULT_ACCESS_CODE_FILE)
    parser.add_argument("--ca-file", type=Path, default=DEFAULT_CA_FILE)
    args = parser.parse_args()
    received = listen(args)
    asked = "asked for one status report" if args.ask else "sent no request"
    print(f"listened for {args.seconds:g} s and {asked}")
    print("\n".join(summarize(received)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
