"""
The user's settings for the `bambu` command, read from a TOML file.

```toml
host = "printer.example"            # the printer's IP address or hostname
access_code_file = "~/.config/bambu-tools/access_code"
ca_file = "/path/to/printer.cer"

[limits]                            # no limit applies until a key is set
max_print_minutes = 360
max_filament_grams = 300

[slicer]
machine = "Bambu Lab H2S 0.4 nozzle"   # printer preset; the others default from it
process = "0.20mm Standard @BBL H2S"
filament = "Bambu PLA Basic @BBL H2S"
bed_type = "Textured PEI Plate"
studio_app = "/Applications/BambuStudio.app/Contents"
```

Every key is optional.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from bambu_tools.connection import DEFAULT_ACCESS_CODE_FILE, DEFAULT_CA_FILE, PrinterError
from bambu_tools.job import Limits
from bambu_tools.slicer import DEFAULT_STUDIO_APP, SlicerSettings

DEFAULT_CONFIG_FILE = Path("~/.config/bambu-tools/config.toml")


@dataclass(frozen=True)
class Config:
    """Settings, with the defaults for the keys the file leaves out."""

    host: str | None = None
    access_code_file: Path = DEFAULT_ACCESS_CODE_FILE
    ca_file: Path = DEFAULT_CA_FILE
    limits: Limits = field(default_factory=Limits)
    slicer: SlicerSettings = field(default_factory=SlicerSettings)


def _limit(table: dict[str, object], key: str, path: Path) -> float | None:
    match table.get(key):
        case None:
            return None
        case bool():
            pass
        case int(value) | float(value) if value > 0:
            return float(value)
    raise PrinterError(f"{path}: limits.{key} must be a positive number")


def load_config(path: Path) -> Config:
    """
    Read the settings at `path`. A missing file gives the defaults.

    Raises `PrinterError` when the file is not valid TOML or a key has the wrong type.
    """
    try:
        with path.open("rb") as source:
            document = tomllib.load(source)
    except FileNotFoundError:
        return Config()
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise PrinterError(f"cannot read {path}: {e}") from e
    for key in ("host", "access_code_file", "ca_file"):
        if not isinstance(document.get(key, ""), str):
            raise PrinterError(f"{path}: {key} must be a string")
    limits = document.get("limits", {})
    slicer = document.get("slicer", {})
    if not isinstance(limits, dict) or not isinstance(slicer, dict):
        raise PrinterError(f"{path}: limits and slicer must be tables")
    for key in ("studio_app", "machine", "process", "filament", "bed_type"):
        if not isinstance(slicer.get(key, ""), str):
            raise PrinterError(f"{path}: slicer.{key} must be a string")
    return Config(
        host=document.get("host") or None,
        access_code_file=Path(document.get("access_code_file", DEFAULT_ACCESS_CODE_FILE)),
        ca_file=Path(document.get("ca_file", DEFAULT_CA_FILE)),
        limits=Limits(
            max_print_minutes=_limit(limits, "max_print_minutes", path),
            max_filament_grams=_limit(limits, "max_filament_grams", path),
        ),
        slicer=SlicerSettings(
            studio_app=Path(slicer.get("studio_app", DEFAULT_STUDIO_APP)),
            machine=slicer.get("machine") or None,
            process=slicer.get("process") or None,
            filament=slicer.get("filament") or None,
            bed_type=slicer.get("bed_type") or None,
        ),
    )
