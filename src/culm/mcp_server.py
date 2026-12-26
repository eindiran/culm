"""
MCP server for AI agents (`culm mcp`): the commands of the `culm` CLI as tools over stdio.

Each tool runs one CLI command in this process and returns its JSON document with `ok`,
which is true where the command would exit 0. A command that cannot run becomes a tool
error. `print_file` starts a print only when `user_approved` is true. One call waits at most
`_WAIT_MAX_S`.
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
from culm.errors import PrinterError

# Longest one tool call waits for a job (seconds). Clients must allow more per call, which
# mcp_config.json sets for Antigravity.
_WAIT_MAX_S = 300.0
_INSTRUCTIONS = """\
Drives one 3D printer on the LAN with the commands of the culm CLI: a Bambu Lab printer,
a Klipper printer behind Moonraker, a RepRapFirmware printer (rrf), or a Prusa printer
(prusalink). printer_status names the backend. File arguments are absolute paths on the
machine this server runs on.

Before slicing, find out which filament is loaded. filaments of printer_status lists what
the printer, Happy Hare or Spoolman has on record. When it is empty or the material is null,
ask the user. Never assume PLA or any other material.

To print a model: get a sliced file, check_file, snapshot to see the bed, then ask the
user. slice_model makes the sliced file: a .gcode.3mf with Bambu Studio for a Bambu
printer, or with OrcaSlicer where the user chose it, and a .gcode for any other printer
with OrcaSlicer, or with PrusaSlicer or, for Klipper, Bambu Studio where the user chose it.
print_file starts nothing unless user_approved is true. Set it only after the user said
yes to this print in this session, having been told the print time, the filament, its
nozzle and bed temperatures, the build plate and any warnings, and asked whether the bed is
clear. The printer cannot tell whether it is. Ask again when the answer leaves the filament
or the bed open. Then call wait_job with the job that
print_file returned, again while its timed_out is true. wait_job goes by the job's name
alone: if print_file's state is still idle, finished, failed, cancelled or ended and the job
before had the same name, call printer_status until idle is false first.

state is one of idle, preparing, printing, paused, finished, failed, cancelled, ended (the
printer did not say how) and busy; printer_state is the printer's own word for it. Every
result has ok. It is false when a check found a problem, the printer refused, or a job did
not end as finished; problems, reply or state say why. printer_status is ok whenever the
printer answered: its problems say whether it can take a job. pause_job, resume_job and
stop_job act on the printer's current job, whoever started it.

Take a snapshot a few minutes into a print and one at its end. Stop a job you started when
one shows that the print has failed, and tell the user. Leave a job the user started alone
unless they ask. To get past a problem, slice again or ask the user: do not edit a sliced
file or the limits in the config.

home_printer and level_printer move the toolhead and the bed. Call them only when the user
asked for it or said yes to it, and has said that the bed is clear.
"""

_READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
_DESTRUCTIVE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)

SlicedFile = Annotated[
    str,
    Field(
        description="Absolute path of a sliced file: .gcode.3mf for Bambu, .gcode for any other."
    ),
]
Plate = Annotated[int, Field(description="Plate of the sliced file to use.", ge=1)]
Preset = Annotated[
    str | None,
    Field(
        description="Preset name, as list_presets gives it, or the absolute path of a preset "
        ".json file that holds what differs from the preset it inherits. PrusaSlicer takes "
        "only names."
    ),
]
Slicer = Annotated[
    Literal["studio", "orca", "prusa"] | None,
    Field(
        description="Bambu Studio, OrcaSlicer or PrusaSlicer, when the user asked for one "
        "(default: the config's). A Bambu printer takes studio or orca, a Klipper "
        "printer any of them, and any other printer orca or prusa."
    ),
]
LoadedFilament = Annotated[
    str | None,
    Field(
        description="Material the user said is loaded, such as PETG. Needed where "
        "printer_status lists no material. Leave it out until the user has said it: do not "
        "guess it or take it from the sliced file."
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


def _loaded(filament: str | None) -> list[str]:
    return [] if filament is None else [f"--loaded-filament={filament}"]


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
        The printer's backend, state, current job and temperatures, and in `problems` the
        reasons it cannot take a job now. `health` lists the printer's standing complaints, and
        `health_notices` of a `bambu` printer those that keep it from no job.
        `filaments` lists each place that holds filament: its `slot`, the `source` that names
        the material, and whether filament is `present` and `loaded` to the nozzle. A null
        means that the source does not know. A person entered most of it, so confirm it.
        """
        document = self.run("status")
        out = {
            "ok": document["ok"],
            "printer": document["printer"],
            "backend": document["backend"],
            **document["summary"],
            "filaments": document["filaments"],
            "problems": document["problems"],
        }
        if report:
            whole = json.dumps(document["status"])
            if serial := document.get("serial"):
                # A Bambu report names the printer's serial number, which agents have no
                # use for.
                whole = whole.replace(serial, "<serial>")
            out["report"] = json.loads(whole)
        return out

    @_tool(_READ)
    def list_presets(
        self,
        kind: Literal["machine", "process", "filament"],
        machine: Annotated[
            str | None, Field(description="Only presets for this printer preset.")
        ] = None,
        slicer: Slicer = None,
    ) -> dict[str, Any]:
        """
        The presets the printer's slicer ships and, in `saved`, the ones the user saved in it:
        printer presets, or process or filament presets.
        """
        options = {"--machine": machine, "--slicer": slicer}
        chosen = [f"{name}={value}" for name, value in options.items() if value]
        return self.run("presets", *chosen, "--", kind)

    @_tool(_WRITE)
    def slice_model(  # noqa: PLR0913 - one parameter for each option of the command
        self,
        model: Annotated[
            str,
            Field(description="Absolute path of an STL or 3MF model, or a STEP file for prusa."),
        ],
        *,
        output: Annotated[
            str | None,
            Field(description="Absolute path for the sliced file (default: beside the model)."),
        ] = None,
        machine: Annotated[
            str | None, Field(description="Printer preset (default: the config's).")
        ] = None,
        process: Preset = None,
        filament: Annotated[
            str | None,
            Field(
                description="Filament preset for the filament that is loaded, by name or file "
                "like `process` (default: the config's). Without one nothing is sliced. Do not "
                "pick a material yourself."
            ),
        ] = None,
        bed_type: Annotated[
            str | None,
            Field(description="Build plate (default: the printer model's). Not for prusa."),
        ] = None,
        slicer: Slicer = None,
    ) -> dict[str, Any]:
        """
        Slice a model for the printer and check the result: into a .gcode.3mf for a Bambu
        printer, into a .gcode for any other. `slicer` says what sliced it.
        `job` has the print time, filament weight and type, and the first layer's nozzle and
        bed temperatures in degrees Celsius; `problems` and `warnings` say what is wrong.
        The process preset defaults to the printer preset's, and PrusaSlicer needs it named.
        For a custom preset, `changes` lists the settings it changes in its parent.
        """
        options = {
            "--output": output and _absolute(output),
            "--machine": machine,
            "--process": process,
            "--filament": filament,
            "--bed-type": bed_type,
            "--slicer": slicer,
        }
        chosen = [f"{name}={value}" for name, value in options.items() if value]
        # The slicer gets no longer than any other call waits.
        chosen.append(f"--slice-timeout={_WAIT_MAX_S:g}")
        return self.run("slice", *chosen, "--", _absolute(model))

    @_tool(_READ)
    def check_file(
        self, file: SlicedFile, plate: Plate = 1, loaded_filament: LoadedFilament = None
    ) -> dict[str, Any]:
        """
        Say whether the printer could start a sliced file now, without touching the printer.
        `filaments` lists the ones the job would print with and the `source` that named each.
        Tell the user the `warnings` before they approve the print. The checks cannot tell
        whether the bed is clear.
        """
        options = [f"--plate={plate}", *_loaded(loaded_filament)]
        return self.run("check", *options, "--", _absolute(file))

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
        loaded_filament: LoadedFilament = None,
    ) -> dict[str, Any]:
        """
        Run check_file's checks, upload the file to the printer's storage and start the
        print. With `user_approved` false or a problem found it uploads and starts nothing.
        `started` says whether the printer took the job, `reply` its answer, and `job` the
        name to give wait_job.
        """
        options = [
            f"--plate={plate}",
            *([f"--name={name}"] if name else []),
            *_loaded(loaded_filament),
        ]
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
        `ok` is true only when the job ended as finished. While `timed_out` is true the job is
        not over: call again. With `job`, an idle printer whose job has another name has not
        begun yet and counts as not over. An `rrf` or `prusalink` printer can forget the name of
        a job that has ended: when the job had begun and the result has an ended or idle `state`
        and no `job`, stop calling. On `state` idle, ask the user how the print ended.
        """
        named = [f"--job={job}"] if job else []
        return self.run("watch", f"--minutes={timeout_s / 60}", *named)

    @_tool(_WRITE)
    def pause_job(
        self,
        after_layer: Annotated[
            int | None,
            Field(
                description="Wait until the job has printed this many layers and pause then, "
                "such as 1 to look at the first layer. Not for Bambu.",
                ge=1,
            ),
        ] = None,
        job: Annotated[
            str | None,
            Field(description="With after_layer, the job to wait for: `job` of print_file."),
        ] = None,
        timeout_s: WaitS = 60.0,
    ) -> dict[str, Any]:
        """
        Pause the printer's current job, at once or with `after_layer` once that layer is
        done. While `timed_out` is true nothing is paused yet: call again.
        """
        if after_layer is None:
            return self.run("pause")
        named = [f"--job={job}"] if job else []
        wait = f"--minutes={timeout_s / 60}"
        return self.run("pause", f"--after-layer={after_layer}", wait, *named)

    @_tool(_WRITE)
    def resume_job(self) -> dict[str, Any]:
        """
        Resume the printer's paused job.
        """
        return self.run("resume")

    @_tool(_DESTRUCTIVE)
    def stop_job(self) -> dict[str, Any]:
        """
        Stop the printer's current job for good. A Bambu printer then reports it as failed,
        any other printer as cancelled.
        """
        return self.run("stop")

    @_tool(_DESTRUCTIVE)
    def home_printer(self) -> dict[str, Any]:
        """
        Home every axis of a Klipper printer that has no job, and wait until it is done.
        `homed_axes` of printer_status says which axes are homed.
        """
        return self.run("home")

    @_tool(_DESTRUCTIVE)
    def level_printer(self) -> dict[str, Any]:
        """
        Level a Klipper printer that has no job with the command its config has,
        Z_TILT_ADJUST or QUAD_GANTRY_LEVEL, and wait until it is done, which takes minutes.
        It homes the printer first where it is not homed. In `reply`, `probed_ranges_mm` has
        the range of the probed heights of each round, for `tolerance_mm`.
        """
        return self.run("level")

    @_tool(_WRITE, structured_output=False)
    def snapshot(
        self,
        output: Annotated[
            str | None,
            Field(
                description="Absolute path of a .jpg file to also save the frame to; a Bambu "
                "printer also takes .png. An existing file is replaced."
            ),
        ] = None,
    ) -> list[Any]:
        """
        One frame from the printer's camera.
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
        The files in the printer's storage, with their sizes in bytes.
        """
        return self.run("files")

    @_tool(_DESTRUCTIVE)
    def delete_file(
        self, name: Annotated[str, Field(description="A file name from list_files.")]
    ) -> dict[str, Any]:
        """
        Delete one file from the printer's storage.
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
