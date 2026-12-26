"""
A printer with PrusaLink for tests, on the loopback interface. It answers as the source of
Prusa's Buddy firmware does: https://github.com/prusa3d/Prusa-Firmware-Buddy/tree/master/lib/WUI
"""

import json
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

PASSWORD = "aBcD1234eFgH567"
_FILES = "/api/v1/files/usb/"


def short(path: str) -> str:
    """
    A path by the short names of a FAT drive, such as `CUBE~1.GCO` for `cube.gcode`.
    """
    parts = []
    for name in path.split("/"):
        stem, dot, suffix = name.partition(".")
        plain = stem.replace(" ", "").upper()
        parts.append(f"{plain[:6]}~1.{suffix[:3].upper()}" if dot else plain[:8])
    return "/".join(parts)


@dataclass
class FakePrusa:
    """
    What the printer holds and what it was asked. A test changes the fields between requests.
    """

    state: str = "IDLE"
    job: str | None = None
    """
    The name of the file that prints. A printer without a job names none.
    """
    job_id: int = 41
    progress: float = 0.0
    time_remaining: int | None = None
    files: dict[str, bytes] = field(default_factory=dict)
    """
    The files on the USB drive by their path.
    """
    drive: bool = True
    material: str = "PLA"
    nozzle: float = 0.4
    mmu: bool = False
    model: str = "7.1.0"
    asks: bool = False
    """
    Whether the printer asks something before it prints.
    """
    ignores: set[str] = field(default_factory=set)
    """
    The commands that are taken and change nothing.
    """
    stores_short: bool = False
    commands: list[str] = field(default_factory=list)
    requests: list[str] = field(default_factory=list)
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

            do_POST = do_PUT = do_DELETE = do_GET  # noqa: N815

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        serve = self._server.serve_forever
        threading.Thread(target=serve, kwargs={"poll_interval": 0.01}, daemon=True).start()

    def close(self) -> None:
        assert self._server is not None
        self._server.shutdown()
        self._server.server_close()

    def print_file(self, name: str) -> None:
        self.state, self.job, self.job_id = "PRINTING", name, self.job_id + 1

    def end(self, state: str) -> None:
        """
        End the job. The printer then no longer names it.
        """
        self.state, self.job = state, None

    def handle(self, request: BaseHTTPRequestHandler) -> None:
        path = unquote(urlsplit(request.path).path)
        self.requests.append(f"{request.command} {path}")
        if request.headers.get("X-Api-Key") != PASSWORD:
            status, answer = 401, {"title": "401: Unauthorized", "message": ""}
        else:
            status, answer = self._answer(request, path)
        sent = b"" if answer is None else json.dumps(answer).encode()
        request.send_response(status)
        request.send_header("Content-Length", str(len(sent)))
        request.end_headers()
        request.wfile.write(sent)

    def _answer(  # noqa: PLR0911 - one return for each answer
        self, request: BaseHTTPRequestHandler, path: str
    ) -> tuple[int, object]:
        method = request.command
        if path.startswith(_FILES):
            return self._file(request, path.removeprefix(_FILES))
        if path.startswith("/api/v1/job/"):
            job, _, command = path.removeprefix("/api/v1/job/").partition("/")
            return self._control(int(job), "stop" if method == "DELETE" else command)
        answers: dict[str, object] = {
            "/api/version": {"printer": self.model, "firmware": "9.2.0+1234", "text": "PrusaLink"},
            "/api/v1/info": {"nozzle_diameter": self.nozzle, "mmu": self.mmu, "serial": "SN"},
            "/api/v1/storage": {
                "storage_list": [{"path": "/usb/", "name": "usb", "available": self.drive}]
            },
            "/api/printer": {"telemetry": {"material": self.material}},
        }
        if path == "/api/v1/status":
            return 200, self._status()
        if path == "/api/v1/job":
            if self.job is None:
                return 204, None
            file = {"name": short(self.job), "display_name": self.job}
            return 200, {"id": self.job_id, "file": file}
        if path in answers:
            return 200, answers[path]
        return 404, {"title": "404: Not Found", "message": ""}

    def _status(self) -> dict[str, object]:
        heat = {"temp_bed": 59.9, "target_bed": 60.0, "temp_nozzle": 214.8, "target_nozzle": 215.0}
        answer: dict[str, object] = {"printer": {"state": self.state, **heat}}
        if self.job is not None:
            left = {} if self.time_remaining is None else {"time_remaining": self.time_remaining}
            answer["job"] = {"id": self.job_id, "progress": self.progress, **left}
        return answer

    def _control(self, job: int, command: str) -> tuple[int, object]:
        if job != self.job_id:
            return 404, {"title": "404: Not Found", "message": ""}
        fits = {"pause": ("PRINTING",), "resume": ("PAUSED",)}
        if self.state not in fits.get(command, ("PRINTING", "PAUSED", "ATTENTION")):
            return 409, {"title": "409: Conflict", "message": ""}
        self.commands.append(command)
        if command not in self.ignores:
            if command == "stop":
                self.end("STOPPED")
            else:
                self.state = "PAUSED" if command == "pause" else "PRINTING"
        return 204, None

    def _file(  # noqa: PLR0911 - one return for each answer
        self, request: BaseHTTPRequestHandler, path: str
    ) -> tuple[int, object]:
        # The printer finds a file by either name.
        path = next((file for file in self.files if path == short(file)), path)
        match request.command:
            case "PUT":
                body = request.rfile.read(int(request.headers["Content-Length"]))
                if path in self.files and request.headers.get("Overwrite") != "?1":
                    return 409, {"title": "409: Conflict", "message": "File already exists"}
                self.files[path] = body[: len(body) - self.stores_short]
                return 200, None
            case "POST" if path in self.files:
                if self.state not in ("IDLE", "READY", "FINISHED", "STOPPED"):
                    return 409, {"title": "409: Conflict", "message": ""}
                self.commands.append(f"print {path}")
                if "print" not in self.ignores:
                    self.print_file(path)
                    self.state = "ATTENTION" if self.asks else "PRINTING"
                return 204, None
            case "DELETE" if path in self.files:
                del self.files[path]
                return 204, None
            case "GET" if path in self.files:
                return 200, {"name": path, "type": "PRINT_FILE", "size": len(self.files[path])}
            case "GET" if not path or path.endswith("/"):
                return 200, {"type": "FOLDER", "children": self._children(path)}
        return 404, {"title": "404: Not Found", "message": ""}

    def _children(self, directory: str) -> list[dict[str, object]]:
        """
        The entries of a directory, which come without the sizes of the files.
        """
        level = directory.count("/")
        inside = [path for path in self.files if short(path).startswith(directory)]
        below = ["/".join(path.split("/")[level:]) for path in inside]
        names = dict.fromkeys(path.partition("/")[0] for path in below)
        return [
            {
                "name": short(name),
                "display_name": name,
                "type": "PRINT_FILE" if name in below else "FOLDER",
            }
            for name in names
        ]
