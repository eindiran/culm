"""
Where Bambu Studio, OrcaSlicer and PrusaSlicer are installed, by platform.

A layout is known for macOS and for Windows, and on Linux for PrusaSlicer. Any other
platform gets the macOS layout, so `culm slice` finds no slicer there.
"""

from __future__ import annotations

import dataclasses
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping


@dataclass(frozen=True)
class Layout:
    """
    Where one platform puts a slicer.
    """

    app: Path
    """
    Where the slicer is installed by default: on macOS the `Contents` directory of its
    bundle, on Windows the directory its installer wrote.
    """
    executable: str
    """
    The binary that takes the command line, relative to the app directory.
    """
    resources: str
    """
    The directory of the shipped presets and certificates, relative to the app directory.
    """
    saved_presets: Path
    """
    Directory of the presets the user saved in the slicer, in one directory per account. For
    PrusaSlicer it is the data directory, which holds its settings too.
    """


def _layout(
    bundle: str, directory: str, binary: str, platform: str, environ: Mapping[str, str]
) -> Layout:
    """
    The layout of the slicer whose macOS bundle and settings directory are named `bundle`,
    and whose Windows installer writes `binary` into `directory`.
    """
    if platform == "win32":
        programs = Path(environ.get("ProgramFiles") or r"C:\Program Files")
        roaming = Path(environ.get("APPDATA") or "~/AppData/Roaming")
        return Layout(programs / directory, binary, "resources", roaming / bundle / "user")
    return Layout(
        Path(f"/Applications/{bundle}.app/Contents"),
        f"MacOS/{bundle}",
        "Resources",
        Path("~/Library/Application Support") / bundle / "user",
    )


def studio(platform: str = sys.platform, environ: Mapping[str, str] = os.environ) -> Layout:
    """
    Where `platform` puts Bambu Studio, with the Windows directories that `environ` names.
    """
    return _layout("BambuStudio", "Bambu Studio", "bambu-studio.exe", platform, environ)


def orca(platform: str = sys.platform, environ: Mapping[str, str] = os.environ) -> Layout:
    """
    Where `platform` puts OrcaSlicer, with the Windows directories that `environ` names.
    """
    return _layout("OrcaSlicer", "OrcaSlicer", "orca-slicer.exe", platform, environ)


def prusa(platform: str = sys.platform, environ: Mapping[str, str] = os.environ) -> Layout:
    """
    Where `platform` puts PrusaSlicer, with the Windows directories that `environ` names. On
    Linux that is where a distribution's package puts it.
    """
    if platform == "linux":
        datadir = Path("~/.config/PrusaSlicer")
        return Layout(Path("/usr"), "bin/prusa-slicer", "share/PrusaSlicer", datadir)
    # The other binary on Windows prints nothing to its caller.
    binary = "prusa-slicer-console.exe"
    layout = _layout("PrusaSlicer", "Prusa3D/PrusaSlicer", binary, platform, environ)
    return dataclasses.replace(layout, saved_presets=layout.saved_presets.parent)
