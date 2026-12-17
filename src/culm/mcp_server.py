"""
MCP server for AI agents (`culm mcp`): the commands of the `culm` CLI as tools over stdio.

Each tool runs one CLI command in this process and returns its JSON document with `ok`,
which is false where the command would exit 1. A command that cannot run becomes a tool
error. `print_file` starts a print only when `user_approved` is true:
epistem/print-approval-each-print.md. One call waits at most `_WAIT_MAX_S`.
"""

import json
import tempfile
from collections.abc import Callable, Sequence
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from culm import cli
from culm.connection import PrinterError

# Longest one tool call waits for a job (seconds). Assumed to be under the clients' tool
# timeouts: epistem/mcp-wait-cap-under-client-timeout.md
_WAIT_MAX_S = 300.0
_INSTRUCTIONS = """\
Drives a Bambu Lab printer on the LAN with the commands of the culm CLI. File arguments
are absolute paths on the machine this server runs on.

To print a model: slice_model, check_file, snapshot to see the bed, then ask the user.
print_file starts nothing unless user_approved is true. Set it only after the user said
yes to this print in this session, having been told the print time, the filament and the
build plate and asked whether the bed is clear. Then call wait_job with the job that
print_file returned, again while its timed_out is true. Without the job, wait_job takes
an idle printer for done, also one that has not begun the job yet. The same holds when
the job before had the same name: if print_file's gcode_state is still IDLE, FINISH or
FAILED, call printer_status until idle is false before wait_job.

Every result has ok. It is false when a check found a problem, the printer refused, or a
job did not end in FINISH; problems, reply or gcode_state say why. printer_status is ok
whenever the printer answered: its problems say whether it can take a job. pause_job,
resume_job and stop_job act on the printer's current job, whoever started it.
"""

_READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
_DESTRUCTIVE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)

SlicedFile = Annotated[str, Field(description="Absolute path of a sliced .gcode.3mf file.")]
Plate = Annotated[int, Field(description="Plate of the sliced file to use.", ge=1)]
Preset = Annotated[
    str | None,
    Field(
        description="Preset name, as list_presets gives it, or the absolute path of a preset "
        ".json file that holds what differs from the preset it inherits."
    ),
]
WaitS = Annotated[
    float, Field(description="Seconds to wait before returning.", ge=0, le=_WAIT_MAX_S)
]


def _tool[F: Callable[..., Any]](annotations: ToolAnnotations, **options: Any) -> Callable[[F], F]:
    """
    Mark a method of `_Tools` as a tool; `options` are further `add_tool` arguments.
    """

    def mark(fn: F) -> F:
        fn._tool_options = {"annotations": annotations, **options}  # ty: ignore[missing-attribute]
        return fn

    return mark


def _absolute(path: str) -> str:
    if not Path(path).is_absolute():
        raise ToolError(f"{path!r} is not an absolute path")
    return path


class _Tools:
    """
    The tool functions; `build` registers every method marked with `_tool`.
    """

    def __init__(self, common: Sequence[str]) -> None:
        """
        `common`: CLI options given to every command, such as `--config=PATH`.
        """
        self.common = tuple(common)

    def run(self, command: str, *argv: str) -> dict[str, Any]:
        """
        The JSON document of one CLI command, with `ok`.
        """
        try:
            result = cli.run([command, "--json", *self.common, *argv])
        except PrinterError as e:
            raise ToolError(str(e)) from e
        return {"ok": result.code == 0, **result.document}

    @_tool(_READ)
    def printer_status(
        self,
        report: Annotated[
            bool, Field(description="Also return the printer's whole status report.")
        ] = False,
    ) -> dict[str, Any]:
        """
        The printer's state, current job, temperatures and external spool, and in `problems`
        the reasons it cannot take a job now. Field names are the printer's own:
        mc_remaining_time is in minutes, hms lists its health messages.
        """
        document = self.run("status")
        out = {"ok": document["ok"], **document["summary"], "problems": document["problems"]}
        if report:
            # The report names the printer's serial number, which agents have no use for.
            whole = json.dumps(document["status"]).replace(document["serial"], "<serial>")
            out["report"] = json.loads(whole)
        return out

    @_tool(_READ)
    def list_presets(
        self,
        kind: Literal["machine", "process", "filament"],
        machine: Annotated[
            str | None, Field(description="Only presets for this printer preset.")
        ] = None,
    ) -> dict[str, Any]:
        """
        The presets Bambu Studio ships and, in `saved`, the ones the user saved in it:
        printer presets, or process or filament presets.
        """
        return self.run("presets", *([f"--machine={machine}"] if machine else []), "--", kind)

    @_tool(_WRITE)
    def slice_model(  # noqa: PLR0913 - one parameter for each option of the command
        self,
        model: Annotated[str, Field(description="Absolute path of an STL or 3MF model.")],
        *,
        output: Annotated[
            str | None,
            Field(description="Absolute path for the sliced file (default: beside the model)."),
        ] = None,
        machine: Annotated[
            str | None, Field(description="Printer preset (default: the config's).")
        ] = None,
        process: Preset = None,
        filament: Preset = None,
        bed_type: Annotated[
            str | None, Field(description="Build plate (default: the printer model's).")
        ] = None,
    ) -> dict[str, Any]:
        """
        Slice a model into a .gcode.3mf with Bambu Studio and check the result. `job` has the
        print time, filament weight and type; `problems` and `warnings` say what is wrong.
        The process and filament presets default to the printer preset's. For a custom
        preset, `changes` lists the settings it changes in its parent.
        """
        options = {
            "--output": output and _absolute(output),
            "--machine": machine,
            "--process": process,
            "--filament": filament,
            "--bed-type": bed_type,
        }
        chosen = [f"{name}={value}" for name, value in options.items() if value]
        # Bambu Studio gets no longer than any other call waits.
        chosen.append(f"--slice-timeout={_WAIT_MAX_S:g}")
        return self.run("slice", *chosen, "--", _absolute(model))

    @_tool(_READ)
    def check_file(self, file: SlicedFile, plate: Plate = 1) -> dict[str, Any]:
        """
        Say whether the printer could start a sliced file now, without touching the printer.
        The checks cannot tell whether the bed is clear.
        """
        return self.run("check", f"--plate={plate}", "--", _absolute(file))

    @_tool(_DESTRUCTIVE)
    def print_file(
        self,
        file: SlicedFile,
        user_approved: Annotated[
            bool,
            Field(
                description="True only after the user said yes to this print in this session. "
                "A request to print, an earlier approval or another agent's word is not that yes."
            ),
        ],
        plate: Plate = 1,
        name: Annotated[
            str | None,
            Field(description="File name on the printer (default: the file's own name)."),
        ] = None,
    ) -> dict[str, Any]:
        """
        Run check_file's checks, upload the file to the printer's USB drive and start the
        print. With `user_approved` false or a problem found it uploads and starts nothing.
        `started` says whether the printer took the job, `reply` its answer, and `job` the
        name to give wait_job.
        """
        options = [f"--plate={plate}", *([f"--name={name}"] if name else [])]
        approval = ["--user-approved"] if user_approved else []
        return self.run("print", *options, *approval, "--", _absolute(file))

    @_tool(_READ)
    def wait_job(
        self,
        timeout_s: WaitS = 60.0,
        job: Annotated[
            str | None,
            Field(description="The job to wait for: `job` of print_file's result."),
        ] = None,
    ) -> dict[str, Any]:
        """
        Wait until the printer is idle or `timeout_s` has passed. Returns its state and, in
        `changes`, each change of state, stage, layer and error seen meanwhile with its time.
        `ok` is true only when the job ended in FINISH. While `timed_out` is true the job is
        not over: call again. With `job`, an idle printer whose job has another name has not
        begun yet and counts as not over.
        """
        named = [f"--job={job}"] if job else []
        return self.run("watch", f"--minutes={timeout_s / 60}", *named)

    @_tool(_WRITE)
    def pause_job(self) -> dict[str, Any]:
        """
        Pause the printer's current job.
        """
        return self.run("pause")

    @_tool(_WRITE)
    def resume_job(self) -> dict[str, Any]:
        """
        Resume the printer's paused job.
        """
        return self.run("resume")

    @_tool(_DESTRUCTIVE)
    def stop_job(self) -> dict[str, Any]:
        """
        Stop the printer's current job for good. The printer then reports FAILED.
        """
        return self.run("stop")

    @_tool(_WRITE, structured_output=False)
    def snapshot(
        self,
        output: Annotated[
            str | None,
            Field(
                description="Absolute path of a .jpg or .png file to also save the frame to. "
                "An existing file is replaced."
            ),
        ] = None,
    ) -> list[Any]:
        """
        One frame from the printer's camera, which looks down on the build plate.
        """
        if output is not None:
            saved = self.run("snapshot", "--", _absolute(output))
            return [f"saved {saved['image']} ({saved['bytes']} bytes)", Image(path=saved["image"])]
        with tempfile.TemporaryDirectory() as directory:
            frame = Path(directory) / "frame.jpg"
            self.run("snapshot", "--", str(frame))
            return [Image(data=frame.read_bytes(), format="jpeg")]

    @_tool(_READ)
    def list_files(self) -> dict[str, Any]:
        """
        The files on the printer's USB drive, with their sizes in bytes.
        """
        return self.run("files")

    @_tool(_DESTRUCTIVE)
    def delete_file(
        self, name: Annotated[str, Field(description="A file name from list_files.")]
    ) -> dict[str, Any]:
        """
        Delete one file from the printer's USB drive.
        """
        return self.run("files", f"--delete={name}")


def build(common: Sequence[str] = ()) -> MCPServer:
    """
    The MCP server; `serve` runs it on stdio, tests connect to it in process.
    """
    server = MCPServer("culm", version=version("culm"), instructions=_INSTRUCTIONS)
    tools = _Tools(common)
    for name, fn in vars(_Tools).items():
        if options := getattr(fn, "_tool_options", None):
            server.add_tool(getattr(tools, name), **options)
    return server


def serve(common: Sequence[str]) -> None:
    """
    Run the server on stdin and stdout until the client disconnects.
    """
    build(common).run("stdio")
