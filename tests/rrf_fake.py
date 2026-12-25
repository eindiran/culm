"""
A stand-in for a board with RepRapFirmware in standalone mode: an HTTP server on the
loopback interface that answers the requests the backend makes, as the firmware's
documentation and source describe, and records them.
"""

from __future__ import annotations

import json
import re
import threading
import zlib
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

ROOT = "0:/gcodes/"
# How many files one answer lists.
PAGE = 2


def idle_model() -> dict[str, Any]:
    """
    The object model of a printer that has printed nothing since it was turned on.
    """
    return {
        "state": {
            "status": "idle",
            "currentTool": -1,
            "displayMessage": "",
            "messageBox": None,
        },
        "job": {
            "file": {"fileName": None, "size": 0, "numLayers": 0},
            "filePosition": 0,
            "lastDuration": 0,
            "lastFileName": None,
            "layer": None,
            "timesLeft": {"filament": None, "file": None, "slicer": None},
        },
        "heat": {
            "bedHeaters": [0, -1],
            "heaters": [
                {"active": 0, "current": 23.1, "standby": 0, "state": "off"},
                {"active": 0, "current": 24.9, "standby": 0, "state": "off"},
            ],
        },
        "boards": [
            {
                "name": "Duet 2 WiFi",
                "firmwareName": "RepRapFirmware for Duet 2 WiFi/Ethernet",
                "firmwareVersion": "3.5.4",
            }
        ],
        "tools": [{"number": 0, "heaters": [1]}],
    }


@dataclass
class FakeDuet:
    """
    What the board holds and what it was asked. A test changes the fields between requests.
    """

    model: dict[str, Any] = field(default_factory=idle_model)
    files: dict[str, bytes] = field(default_factory=dict)
    """
    The files on the SD card by their whole path.
    """
    password: str = "reprap"
    gives_keys: bool = True
    """
    Whether a session gets a key, as from version 3.5 on.
    """
    sessions_left: int = 8
    standalone: bool = True
    version_2: bool = False
    """
    Whether the board has RepRapFirmware 2: no object model, no session keys and no CRC.
    """
    forgets_replies: bool = False
    """
    Whether another program reads each reply first.
    """
    pause_error: str = ""
    """
    What pause.g replies with once the job is paused.
    """
    stores_short: bool = False
    busy_answers: int = 0
    """
    How many of the next requests are answered with 503.
    """
    corrupts: bool = False
    ignores: set[str] = field(default_factory=set)
    """
    The codes that are taken and change nothing.
    """
    codes: list[str] = field(default_factory=list)
    requests: list[str] = field(default_factory=list)
    keys: set[int] = field(default_factory=set)
    addressed: bool = False
    """
    Whether there is a session without a key.
    """
    replies: int = 7
    reply: str = "a reply from before"
    _next_key: int = 1000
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

            do_POST = do_GET  # noqa: N815

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        serve = self._server.serve_forever
        threading.Thread(target=serve, kwargs={"poll_interval": 0.01}, daemon=True).start()

    def close(self) -> None:
        assert self._server is not None
        self._server.shutdown()
        self._server.server_close()

    def expire(self) -> None:
        """
        End every session, as after 8 seconds without a request.
        """
        self.keys.clear()
        self.addressed = False

    def handle(self, request: BaseHTTPRequestHandler) -> None:
        body = request.rfile.read(int(request.headers.get("Content-Length", 0)))
        parts = urlsplit(request.path)
        query = {key: values[0] for key, values in parse_qs(parts.query).items()}
        self.requests.append(parts.path)
        status, answer = self._answer(request, parts.path, query, body)
        sent = answer.encode() if isinstance(answer, str) else json.dumps(answer).encode()
        request.send_response(status)
        request.send_header("Content-Length", str(len(sent)))
        request.end_headers()
        request.wfile.write(sent)

    def _answer(  # noqa: PLR0911, PLR0912 - one branch for each endpoint
        self, request: BaseHTTPRequestHandler, path: str, query: dict[str, str], body: bytes
    ) -> tuple[int, object]:
        if not self.standalone:
            return 404, "Not Found"
        if path == "/rr_connect":
            return 200, self._connect(query)
        key = request.headers.get("X-Session-Key")
        if not (int(key) in self.keys if key else self.addressed):
            return 401, "Not authorized"
        if self.busy_answers:
            self.busy_answers -= 1
            return 503, ""
        match path.removeprefix("/rr_"):
            case "disconnect":
                self.keys.discard(int(key or 0))
                return 200, {"err": 0}
            case "model" if self.version_2:
                return 500, "Your Duet rejected the HTTP request: Unknown request"
            case "status" if self.version_2:
                return 200, self._old_status(query["type"])
            case "config" if self.version_2:
                board = self.model["boards"][0]
                return 200, {**board, "firmwareElectronics": board["name"]}
            case "fileinfo" if self.version_2:
                file = self.model["job"]["file"]
                return 200, {"err": 0, **file} if file["fileName"] else {"err": 1}
            case "model":
                model = {**self.model, "seqs": {"reply": self.replies}}
                return 200, {"key": query["key"], "result": model.get(query["key"])}
            case "gcode":
                self._run(query["gcode"])
                return 200, {"buff": 250}
            case "reply":
                return 200, "" if self.forgets_replies else self.reply
            case "filelist":
                return 200, self._list(query["dir"], int(query["first"]))
            case "delete":
                return 200, {"err": 0 if self.files.pop(query["name"], None) is not None else 1}
            case "upload" if request.command == "POST":
                if self.corrupts or zlib.crc32(body) != int(query["crc32"], 16):
                    return 200, {"err": 1}
                self.files[self._stored_as(query["name"])] = body[: len(body) - self.stores_short]
                return 200, {"err": 0}
        return 404, "Not Found"

    def _stored_as(self, path: str) -> str:
        """
        The path an upload to `path` gets: version 2 keeps that of a file it replaces.
        """
        same = (old for old in self.files if old.casefold() == path.casefold())
        old = next(same, path)
        if not self.version_2:
            self.files.pop(old, None)
            return path
        return old

    def _connect(self, query: dict[str, str]) -> dict[str, object]:
        if query["password"] != self.password:
            return {"err": 1}
        if not self.sessions_left:
            return {"err": 2}
        answer: dict[str, object] = {"err": 0, "sessionTimeout": 8000, "boardType": "duetwifi102"}
        if self.gives_keys and not self.version_2 and query.get("sessionKey") == "yes":
            self._next_key += 1
            self.keys.add(self._next_key)
            answer["sessionKey"] = self._next_key
        else:
            self.addressed = True
        return answer

    def _old_status(self, kind: str) -> dict[str, object]:
        """
        The object model as a status response of version 2.
        """
        state, job, heat = (self.model[key] for key in ("state", "job", "heat"))
        letters = {"idle": "I", "processing": "P", "paused": "S", "halted": "H", "busy": "B"}
        states = ("off", "standby", "active", "fault")
        heaters = heat["heaters"]
        answer: dict[str, object] = {
            "status": letters[state["status"]],
            "currentTool": state["currentTool"],
            "seq": self.replies,
            "temps": {
                "bed": {**heaters[0], "state": states.index(heaters[0]["state"]), "heater": 0},
                "current": [heater["current"] for heater in heaters],
                "state": [states.index(heater["state"]) for heater in heaters],
                "tools": {kind: [[heaters[1][kind]]] for kind in ("active", "standby")},
            },
        }
        if box := state["messageBox"]:
            answer["output"] = {"msgBox": {"title": box["title"], "msg": box["message"]}}
        if kind == "2":
            return {**answer, "tools": [{**tool, "drives": [0]} for tool in self.model["tools"]]}
        return {
            **answer,
            "currentLayer": job["layer"] or 0,
            "filePosition": job["filePosition"],
            "printDuration": 600.0 if job["file"]["fileName"] else 0.0,
            "timesLeft": {"file": job["timesLeft"]["file"] or 0.0},
        }

    def _list(self, directory: str, first: int) -> dict[str, object]:
        inside = [name.removeprefix(f"{directory}/") for name in self.files]
        inside = [n for n in inside if not n.startswith("0:")]
        directories = sorted({name.split("/")[0] for name in inside if "/" in name})
        if not inside:
            return {"dir": directory, "first": first, "err": 2}
        entries: list[dict[str, object]] = [
            {"type": "d", "name": name, "size": 0} for name in directories
        ]
        entries += [
            {"type": "f", "name": name, "size": len(self.files[f"{directory}/{name}"])}
            for name in inside
            if "/" not in name
        ]
        end = first + PAGE
        return {
            "dir": directory,
            "first": first,
            "files": entries[first:end],
            "next": end if end < len(entries) else 0,
            "err": 0,
        }

    def _say(self, text: str) -> None:
        self.reply, self.replies = text, self.replies + 1

    def print_file(self, path: str, status: str = "processing") -> None:
        """
        Put the printer in the middle of the job at `path`.
        """
        self.model["state"]["status"] = status
        self.model["job"].update(lastFileName=None, lastDuration=None)
        self.model["job"]["file"].update(fileName=path)

    def end(self, duration: int) -> None:
        """
        End the job. The firmware states the duration 0 for one that was cancelled.
        """
        job = self.model["job"]
        job.update(lastFileName=job["file"]["fileName"], lastDuration=duration, layer=None)
        job["file"]["fileName"] = None
        how = "Finished" if duration else "Cancelled"
        minutes = duration // 60
        self._say(
            f"{how} printing file {job['lastFileName']}, "
            f"print time was {minutes // 60}h {minutes % 60}m\n"
        )
        self.model["state"]["status"] = "idle"

    def _run(self, code: str) -> None:
        """
        Do what the firmware does on the codes that control a job.
        """
        self.codes.append(code)
        state = self.model["state"]
        if code.split(maxsplit=1)[0] in self.ignores:
            return
        if named := re.fullmatch(r'M32 "(.*)"', code):
            path = named[1].replace("''", "'")
            if path not in self.files:
                self._say(f'Error: M32: Could not find file "{path}"')
                return
            self.print_file(path)
            self._say(f"File {path} selected for printing")
        elif code == "M25":
            if state["status"] != "processing":
                self._say("Error: M25: Cannot pause print, because no file is being printed!")
                return
            state["status"] = "paused"
            if self.pause_error:
                self._say(self.pause_error)
        elif code == "M24":
            state["status"] = "processing"
        elif code == "M0":
            if state["status"] != "paused":
                self._say("Error: M0: Pause the print before attempting to cancel it")
                return
            self.end(0)
