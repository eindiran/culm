"""
Slice a test cube with Bambu Studio's command line, to show how it treats shipped presets.

Slices a 20 mm cube twice in a temporary directory: once with the preset files as Bambu
Studio ships them, and once with copies in which `inherits` and `include` are resolved.
Prints, for each, the slicer's result and whether the G-code has the printer's own start
G-code and the filament's density, and what it took as the bed type and wrote as the
printer model id. Nothing is sent to a printer.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from culm.presets import Library

STUDIO_APP = Path("/Applications/BambuStudio.app/Contents")
TIMEOUT_S = 180
CUBE_MM = 20


def write_cube(path: Path) -> None:
    """
    Write an ASCII STL of a cube with one corner at the origin.
    """
    corners = [(x, y, z) for x in (0, CUBE_MM) for y in (0, CUBE_MM) for z in (0, CUBE_MM)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    lines = ["solid cube"]
    for a, b, c, d in faces:
        for triangle in ((a, b, c), (a, c, d)):
            lines += [" facet normal 0 0 0", "  outer loop"]
            lines += ["   vertex {} {} {}".format(*corners[i]) for i in triangle]
            lines += ["  endloop", " endfacet"]
    lines.append("endsolid cube")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def slice_cube(studio: Path, presets: dict[str, Path], workdir: Path) -> str:
    """
    Slice the cube with the given preset files and describe the outcome in one line.
    """
    workdir.mkdir()
    cube = workdir / "cube.stl"
    write_cube(cube)
    command = [
        str(studio),
        "--load-settings",
        f"{presets['machine']};{presets['process']}",
        "--load-filaments",
        str(presets["filament"]),
        "--slice",
        "0",
        "--export-3mf",
        "cube.gcode.3mf",
        "--outputdir",
        str(workdir),
        str(cube),
    ]
    done = subprocess.run(command, capture_output=True, timeout=TIMEOUT_S, check=False)
    try:
        result = json.loads((workdir / "result.json").read_text("utf-8"))
        gcode = (workdir / "plate_1.gcode").read_text("utf-8")
    except (OSError, json.JSONDecodeError) as e:
        return f"exit {done.returncode}, no result: {e.__class__.__name__}"
    start = "present" if ";===== machine:" in gcode else "absent"
    with zipfile.ZipFile(workdir / "cube.gcode.3mf") as archive:
        slice_info = archive.read("Metadata/slice_info.config").decode("utf-8")
    model_id = next(
        (line.strip() for line in slice_info.splitlines() if "printer_model_id" in line),
        "no printer_model_id line",
    )
    return (
        f"exit {done.returncode}, {result.get('error_string')} "
        f"printer start G-code: {start}, filament_density: {_setting(gcode, 'filament_density')}, "
        f"curr_bed_type: {_setting(gcode, 'curr_bed_type')}, slice_info: {model_id}"
    )


def _setting(gcode: str, key: str) -> str:
    prefix = f"; {key} ="
    return next(
        (
            line.removeprefix(prefix).strip()
            for line in gcode.splitlines()
            if line.startswith(prefix)
        ),
        "missing",
    )


def main() -> int:
    """
    Run both slices and print one line for each.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--studio-app", type=Path, default=STUDIO_APP)
    parser.add_argument("--machine", default="Bambu Lab H2S 0.4 nozzle")
    parser.add_argument("--process", default="0.20mm Standard @BBL H2S")
    parser.add_argument("--filament", default="Bambu PLA Basic @BBL H2S")
    args = parser.parse_args()

    studio = args.studio_app / "MacOS" / "BambuStudio"
    profiles = args.studio_app / "Resources" / "profiles" / "BBL"
    library = Library("Bambu Studio", (profiles,))
    names = {"machine": args.machine, "process": args.process, "filament": args.filament}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        shipped = {kind: profiles / kind / f"{name}.json" for kind, name in names.items()}
        flat = {kind: root / f"{kind}.json" for kind in names}
        for kind, name in names.items():
            flat[kind].write_text(json.dumps(library.flatten(kind, name)), encoding="utf-8")
        print(f"shipped presets: {slice_cube(studio, shipped, root / 'shipped')}")
        print(f"flattened presets: {slice_cube(studio, flat, root / 'flattened')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
