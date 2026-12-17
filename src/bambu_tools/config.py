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

[watcher]
data_dir = "~/.local/state/bambu-tools/watcher"         # the event log and camera frames
photo = true                                            # attach the camera frame to a notification
ntfy_topic_file = "~/.config/bambu-tools/ntfy_topic"    # without the file nothing is sent
ntfy_server = "https://ntfy.sh"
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
from bambu_tools.watcher import Settings as WatcherSettings

DEFAULT_CONFIG_FILE = Path("~/.config/bambu-tools/config.toml")


@dataclass(frozen=True)
class Config:
    """Settings, with the defaults for the keys the file leaves out."""

    host: str | None = None
    access_code_file: Path = DEFAULT_ACCESS_CODE_FILE
    ca_file: Path = DEFAULT_CA_FILE
    limits: Limits = field(default_factory=Limits)
    slicer: SlicerSettings = field(default_factory=SlicerSettings)
    watcher: WatcherSettings = field(default_factory=WatcherSettings)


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
    watcher = document.get("watcher", {})
    if not all(isinstance(table, dict) for table in (limits, slicer, watcher)):
        raise PrinterError(f"{path}: limits, slicer and watcher must be tables")
    for key in ("data_dir", "ntfy_topic_file", "ntfy_server"):
        if not isinstance(watcher.get(key, ""), str):
            raise PrinterError(f"{path}: watcher.{key} must be a string")
    if not isinstance(watcher.get("photo", True), bool):
        raise PrinterError(f"{path}: watcher.photo must be true or false")
    defaults = WatcherSettings()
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
        watcher=WatcherSettings(
            data_dir=Path(watcher.get("data_dir", defaults.data_dir)),
            photo=watcher.get("photo", defaults.photo),
            ntfy_topic_file=Path(watcher.get("ntfy_topic_file", defaults.ntfy_topic_file)),
            ntfy_server=watcher.get("ntfy_server", defaults.ntfy_server),
        ),
    )
