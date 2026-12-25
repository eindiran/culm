"""
RepRapFirmware 2, which has no object model: its status responses, laid out as the parts of
the object model that the backend reads.

https://github.com/Duet3D/RepRapFirmware/wiki/HTTP-requests describes `rr_status`,
`rr_config` and `rr_fileinfo`. This version keeps nothing about a job that has ended. It
only sends a reply that says whether the job was finished or cancelled, so a session that
begins later finds an idle printer without a last job. The sessions of one address share the
reply, so of two programs on one machine, such as this one and a browser with the web
interface, only the first to ask gets it.
"""

from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING

from culm.backends.base import number, whole

if TYPE_CHECKING:
    from collections.abc import Callable

    from culm.backends.rrf.duet import Duet

# The letter in a status response as `state.status` of the object model.
_WORDS = {
    "C": "starting",
    "F": "updating",
    "H": "halted",
    "O": "off",
    "D": "pausing",
    "R": "resuming",
    "S": "paused",
    "M": "simulating",
    "P": "processing",
    "T": "changingTool",
    "B": "busy",
    "I": "idle",
}
# The states in which `rr_fileinfo` names the file of the job.
_WITH_JOB = frozenset({"pausing", "resuming", "paused", "simulating", "processing"})
_HEATER_STATES = ("off", "standby", "active", "fault")
_ENDED = re.compile(r"(Finished|Cancelled) printing file (.+), print time was (\d+)h (\d+)m")
# Seconds until the second look for the reply about a job that has just ended.
REPLY_WAIT_S = 0.5


def _table(value: object) -> dict[str, object]:
    return value if isinstance(value, dict) else {}


def _items(value: object) -> list[object]:
    return value if isinstance(value, list) else []


class LegacyModel:
    """
    The status of a board with RepRapFirmware 2, asked for through the session `api`.
    """

    def __init__(self, api: Duet) -> None:
        """
        Asks for what does not change while the printer is on.
        """
        self._api = api
        self._status: dict[str, object] = {}
        self._info: dict[str, object] = {}
        self._replies: int | None = None
        self._reply = ""
        # The name and the duration of the job that ended last, as the object model has them.
        self._ended: tuple[str, int | None] | None = None
        self._tools = _items(api.request("/rr_status", {"type": "2"}).get("tools"))
        self._board = api.request("/rr_config")

    def reply(self) -> str:
        """
        The last reply of the firmware.
        """
        return self._reply

    def model(self, key: str) -> object:
        """
        The part `key` of the object model. `state` and `seqs` ask the board for its status,
        and the other parts are of the same moment.
        """
        if key in ("state", "seqs"):
            self._refresh()
        parts: dict[str, Callable[[], object]] = {
            "state": self._state,
            "seqs": lambda: {"reply": self._replies},
            "job": self._job,
            "heat": self._heat,
            "tools": lambda: self._tools,
            "boards": lambda: [{**self._board, "name": self._board.get("firmwareElectronics")}],
        }
        return parts[key]()

    def _word(self) -> str:
        letter = str(self._status.get("status"))
        return _WORDS.get(letter, letter)

    def _refresh(self) -> None:
        running, ended = self._info.get("fileName"), self._ended
        self._ask()
        if self._word() in _WITH_JOB:
            # A job can end between the status and the reply, which then already tells of it.
            if self._ended is ended:
                self._ended = None
            if not running:
                info = self._api.request("/rr_fileinfo")
                self._info = info if info.get("err") == 0 else {}
            return
        self._info = {}
        if isinstance(running, str) and running and self._ended is None:
            time.sleep(REPLY_WAIT_S)
            self._ask()
            # Without the reply nothing says how the job ended.
            self._ended = self._ended or (running, None)

    def _ask(self) -> None:
        self._status = self._api.request("/rr_status", {"type": "3"})
        replies = whole(self._status.get("seq"))
        if replies == self._replies:
            return
        self._replies = replies
        self._reply = self._api.reply()
        if ends := _ENDED.findall(self._reply):
            how, name, hours, minutes = ends[-1]
            printed = max((int(hours) * 60 + int(minutes)) * 60, 1)
            self._ended = (name, printed if how == "Finished" else 0)

    def _state(self) -> dict[str, object]:
        box = _table(_table(self._status.get("output")).get("msgBox"))
        return {
            "status": self._word(),
            "currentTool": self._status.get("currentTool"),
            "displayMessage": None,
            "messageBox": {"title": box.get("title"), "message": box.get("msg")} if box else None,
        }

    def _job(self) -> dict[str, object]:
        name, duration = self._ended or (None, None)
        planned, size = (number(self._info.get(key)) for key in ("printTime", "size"))
        read = (number(self._status.get("filePosition")) or 0) / size if size else 0
        return {
            "file": {"fileName": self._info.get("fileName"), "size": self._info.get("size")},
            "filePosition": self._status.get("filePosition"),
            "layer": self._status.get("currentLayer") or None,
            "timesLeft": {
                # `printDuration` also counts heating and probing, so the time left goes by
                # the part of the file that is left.
                "slicer": planned * (1 - read) if planned else None,
                "file": number(_table(self._status.get("timesLeft")).get("file")) or None,
            },
            "lastFileName": name,
            "lastDuration": duration,
        }

    def _heat(self) -> dict[str, object]:
        temps = _table(self._status.get("temps"))
        bed, tools = _table(temps.get("bed")), _table(temps.get("tools"))
        targets: dict[object, dict[str, object]] = {}
        # The temperatures of the tools are listed in the order of the tools.
        for at, tool in enumerate(self._tools):
            for nth, heater in enumerate(_items(_table(tool).get("heaters"))):
                targets[heater] = {
                    kind: _items(row)[nth]
                    for kind in ("active", "standby")
                    for row in _items(tools.get(kind))[at : at + 1]
                    if nth < len(_items(row))
                }
        if bed:
            targets[bed.get("heater")] = {kind: bed.get(kind) for kind in ("active", "standby")}
        states = [whole(state) or 0 for state in _items(temps.get("state"))]
        return {
            "bedHeaters": [bed.get("heater")] if bed else [],
            "heaters": [
                {
                    "current": current,
                    "state": _HEATER_STATES[state] if state < len(_HEATER_STATES) else "tuning",
                    **targets.get(index, {}),
                }
                for index, (current, state) in enumerate(
                    zip(_items(temps.get("current")), states, strict=False)
                )
            ],
        }
