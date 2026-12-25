"""
A stand-in for Moonraker: an HTTP server on the loopback interface that answers the
requests the Klipper backend makes and records them.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

FRAME = b"\xff\xd8 a camera frame"


def idle_objects() -> dict[str, dict[str, Any]]:
    """
    The status of the objects the backend asks for, on a printer that has printed nothing.
    """
    return {
        "webhooks": {"state": "ready", "state_message": "Printer is ready"},
        "print_stats": {
            "filename": "",
            "total_duration": 0.0,
            "print_duration": 0.0,
            "filament_used": 0.0,
            "state": "standby",
            "message": "",
            "info": {"total_layer": None, "current_layer": None},
        },
        "virtual_sdcard": {"file_path": None, "progress": 0.0, "is_active": False},
        "display_status": {"progress": 0.0, "message": None},
        "pause_resume": {"is_paused": False},
        "extruder": {"temperature": 24.9, "target": 0.0},
        "heater_bed": {"temperature": 23.1, "target": 0.0},
        "toolhead": {"homed_axes": ""},
    }


@dataclass
class FakeMoonraker:
    """
    What the server holds and what it was asked. A test changes the fields between requests.
    """

    objects: dict[str, dict[str, Any]] = field(default_factory=idle_objects)
    script: list[dict[str, dict[str, Any]]] = field(default_factory=list)
    """
    Changes to `objects`, one applied before each answer to a request for the job's status.
    """
    files: dict[str, bytes] = field(default_factory=dict)
    metadata: dict[str, dict[str, Any]] = field(default_factory=dict)
    webcams: list[dict[str, Any]] = field(default_factory=list)
    frame: bytes = FRAME
    frame_type: str = "image/jpeg"
    camera_key: str | None = None
    camera_keys: list[str | None] = field(default_factory=list)
    """
    The key that came with each request for a frame.
    """
    nozzle_diameter: float = 0.4
    help: dict[str, str] = field(default_factory=dict)
    """
    The commands that have a help text. An object `gcode` lists them all on a newer Klipper.
    """
    sections: dict[str, dict[str, Any]] = field(default_factory=dict)
    """
    Sections of printer.cfg beside `[extruder]`, with their settings.
    """
    scripts: list[str] = field(default_factory=list)
    """
    The G-code that was run, one entry for each request.
    """
    console: list[tuple[float, str]] = field(default_factory=list)
    """
    What Klipper printed so far, with the times.
    """
    prints: list[str] = field(default_factory=list)
    """
    What Klipper prints while it runs the next script.
    """
    api_key: str | None = None
    klippy_connected: bool = True
    spools: dict[int, dict[str, Any]] | None = None
    """
    Spoolman's spools by id. None for a Moonraker that has no Spoolman.
    """
    active_spool: int | None = None
    spoolman_connected: bool = True
    refuses: dict[str, str] = field(default_factory=dict)
    """
    The message with which each print action named here, or `script`, is refused.
    """
    answers_after_s: float = 0.0
    """
    How long each answer is held back.
    """
    stores_short: bool = False
    """
    Whether an upload is reported one byte shorter than it arrived.
    """
    states_size: bool = True
    """
    Whether the answer to an upload has the file's size, which Moonraker v0.7.1 leaves out.
    """
    requests: list[str] = field(default_factory=list)
    """
    Method and target of each request, in order.
    """
    checksums: list[bool] = field(default_factory=list)
    """
    For each upload, whether the checksum sent along matched the file.
    """
    _server: ThreadingHTTPServer | None = None

    @property
    def port(self) -> int:
        assert self._server is not None
        return self._server.server_address[1]

    def start(self) -> None:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return None

            def do_GET(self) -> None:
                fake.handle(self)

            do_POST = do_DELETE = do_GET  # noqa: N815

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        # The interval is how long `close` waits for the loop to notice it.
        serve = self._server.serve_forever
        threading.Thread(target=serve, kwargs={"poll_interval": 0.01}, daemon=True).start()

    def close(self) -> None:
        assert self._server is not None
        self._server.shutdown()
        self._server.server_close()

    def asked(self, start: str) -> list[str]:
        """
        The requests whose method and target begin with `start`.
        """
        return [request for request in self.requests if request.startswith(start)]

    def handle(self, request: BaseHTTPRequestHandler) -> None:
        body = request.rfile.read(int(request.headers.get("Content-Length", 0)))
        self.requests.append(f"{request.command} {request.path}")
        time.sleep(self.answers_after_s)
        parts = urlsplit(request.path)
        if parts.path.startswith("/webcam"):
            self.camera_keys.append(request.headers.get("X-Api-Key"))
            if self.camera_key not in (None, self.camera_keys[-1]):
                self._error(request, 401, "Unauthorized")
                return
            self._send(request, 200, self.frame, self.frame_type)
            return
        if self.api_key and request.headers.get("X-Api-Key") != self.api_key:
            self._error(request, 401, "Unauthorized")
            return
        status, result = self._answer(request, parts.path, parse_qs(parts.query), body)
        if status == 201:
            # The answer to an upload: epistem/moonraker-upload-answer-has-no-result.md
            self._send(request, 201, json.dumps(result).encode(), "application/json")
        elif status == 206:
            # The content of a file, which goes out as it is.
            self._send(request, 200, result, "text/plain")  # ty: ignore[invalid-argument-type]
        elif status == 200:
            self._send(request, 200, json.dumps({"result": result}).encode(), "application/json")
        else:
            self._error(request, status, str(result))

    def _send(self, request: BaseHTTPRequestHandler, status: int, body: bytes, kind: str) -> None:
        request.send_response(status)
        request.send_header("Content-Type", kind)
        request.send_header("Content-Length", str(len(body)))
        request.end_headers()
        request.wfile.write(body)

    def _error(self, request: BaseHTTPRequestHandler, status: int, message: str) -> None:
        body = json.dumps({"error": {"code": status, "message": message}}).encode()
        self._send(request, status, body, "application/json")

    def _answer(  # noqa: PLR0911, PLR0912 - one branch for each endpoint
        self, request: BaseHTTPRequestHandler, path: str, query: dict[str, list[str]], body: bytes
    ) -> tuple[int, object]:
        method = request.command
        if path == "/server/info":
            state = self.objects["webhooks"]["state"] if self.klippy_connected else "disconnected"
            return 200, {"klippy_state": state, "moonraker_version": "v0.11.0"}
        if path == "/printer/info":
            return 200, {"software_version": "v0.14.0", "hostname": "voron"}
        if path.startswith("/server/spoolman/") and self.spools is not None:
            return self._spoolman(path.removeprefix("/server/spoolman/"), body)
        if path == "/printer/objects/list":
            return 200, {"objects": list(self.objects)}
        if path == "/printer/objects/query":
            return self._query(json.loads(body)["objects"])
        if path == "/server/files/list":
            return 200, [
                {
                    "path": name,
                    "size": len(data) - self.stores_short,
                    "modified": 1.0,
                    "permissions": "rw",
                }
                for name, data in self.files.items()
            ]
        if path == "/server/files/metadata":
            name = query["filename"][0]
            if name not in self.metadata:
                return 404, f"Metadata not available for <{name}>"
            return 200, self.metadata[name]
        if path == "/server/files/upload":
            return self._upload(request.headers["Content-Type"], body)
        if method == "DELETE" and path.startswith("/server/files/gcodes/"):
            name = unquote(path.removeprefix("/server/files/gcodes/"))
            if self.files.pop(name, None) is None:
                return 404, f"File {name} does not exist"
            return 200, {"item": {"path": name, "root": "gcodes"}, "action": "delete_file"}
        if path == "/printer/gcode/help":
            return 200, self.help
        if path == "/printer/gcode/script":
            return self._script(json.loads(body)["script"])
        if path == "/server/gcode_store":
            entries = [{"message": m, "time": t, "type": "response"} for t, m in self.console]
            return 200, {"gcode_store": entries}
        if method == "GET" and path.startswith("/server/files/gcodes/"):
            stored = self.files.get(unquote(path.removeprefix("/server/files/gcodes/")))
            return (404, "No such file") if stored is None else (206, stored)
        if path == "/server/webcams/list":
            return 200, {"webcams": self.webcams}
        if method == "POST" and path.startswith("/printer/print/"):
            return self._print(path.removeprefix("/printer/print/"), body)
        return 404, "Not Found"

    def _spoolman(self, endpoint: str, body: bytes) -> tuple[int, object]:
        if endpoint == "status":
            connected = self.spoolman_connected
            return 200, {
                "spoolman_connected": connected,
                "pending_reports": [],
                "spool_id": self.active_spool,
            }
        if not self.spoolman_connected:
            return 503, "Spoolman server not available"
        asked = json.loads(body)
        assert (endpoint, asked["request_method"]) == ("proxy", "GET")
        spool = (self.spools or {}).get(int(asked["path"].removeprefix("/v1/spool/")))
        return (200, spool) if spool else (404, "No spool with that ID")

    def _query(self, wanted: dict[str, object]) -> tuple[int, object]:
        if not self.klippy_connected:
            return 503, "Klippy Disconnected"
        if "configfile" in wanted:
            settings = {"extruder": {"nozzle_diameter": self.nozzle_diameter}, **self.sections}
            return 200, {"eventtime": 1.0, "status": {"configfile": {"settings": settings}}}
        if self.script and "print_stats" in wanted:
            for name, changes in self.script.pop(0).items():
                self.objects.setdefault(name, {}).update(changes)
        return 200, {
            "eventtime": 1.0,
            "status": {name: self.objects.get(name, {}) for name in wanted},
        }

    def _upload(self, content_type: str, body: bytes) -> tuple[int, object]:
        boundary = content_type.split("boundary=")[1].encode()
        fields: dict[str, bytes] = {}
        filename = ""
        for part in body.split(b"--" + boundary)[1:-1]:
            head, _, value = part.removeprefix(b"\r\n").partition(b"\r\n\r\n")
            name = re.search(rb'name="([^"]*)"', head)
            assert name is not None
            fields[name.group(1).decode()] = value.removesuffix(b"\r\n")
            if stored_as := re.search(rb'filename="([^"]*)"', head):
                filename = stored_as.group(1).decode()
        data = fields["file"]
        matches = hashlib.sha256(data).hexdigest() == fields["checksum"].decode()
        self.checksums.append(matches)
        if not matches:
            return 422, "File checksum mismatch"
        self.files[filename] = data
        size = {"size": len(data) - self.stores_short} if self.states_size else {}
        return 201, {
            "item": {"path": filename, "root": fields["root"].decode(), **size},
            "print_started": fields["print"] == b"true",
            "print_queued": False,
            "action": "create_file",
        }

    def _script(self, script: str) -> tuple[int, object]:
        self.scripts.append(script)
        start = self.console[-1][0] if self.console else 100.0
        self.console += [(start + n, text) for n, text in enumerate(self.prints, 1)]
        self.prints = []
        if "script" in self.refuses:
            return 400, self.refuses["script"]
        if "G28" in script:
            self.objects["toolhead"]["homed_axes"] = "xyz"
        return 200, "ok"

    def _print(self, action: str, body: bytes) -> tuple[int, object]:
        if action in self.refuses:
            return 400, self.refuses[action]
        stats = self.objects["print_stats"]
        if action == "start":
            stats.update(state="printing", filename=json.loads(body)["filename"])
        else:
            stats["state"] = {"pause": "paused", "resume": "printing", "cancel": "cancelled"}[
                action
            ]
        return 200, "ok"
