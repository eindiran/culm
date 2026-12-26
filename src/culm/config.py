"""
The user's settings for the `culm` command, read from a TOML file.

```toml
default_printer = "voron"   # the printer a command acts on without --printer

[printers.h2s]
backend = "bambu"
host = "printer.example"    # IP address or hostname
access_code_file = "~/.config/culm/access_code"
ca_file = "/path/to/printer.cer"

[printers.voron]
backend = "klipper"
host = "voron.example"
port = 7125
https = false
api_key_file = "~/.config/culm/voron_api_key"   # for a machine Moonraker does not trust
snapshot_url = "http://voron.example/webcam/?action=snapshot"
snapshot_key_file = "~/.config/culm/voron_camera_key"   # for a camera that wants X-Api-Key
model = "Voron 2.4 350"     # the printer model a sliced file has to name
slicer = "orca"             # or "studio" or "prusa", whose preset names differ
machine = "Voron 2.4 350 0.4 nozzle"   # the slicer's printer preset for culm slice
process = "0.20mm Standard @Voron"     # default: the printer preset's; prusa has none
filament = "Generic ABS @System"       # for a slice that names none
bed_type = "Textured PEI Plate"        # not for prusa

[printers.troodon]
backend = "rrf"             # RepRapFirmware 2 or 3 on a board in standalone mode
host = "troodon.example"
port = 80
password_file = "~/.config/culm/troodon_password"   # for a board with a password (M551)
model = "Troodon 2.0 - RRF"            # this and the presets as for klipper
machine = "Troodon 2.0 RRF 0.4 nozzle"
bed_type = "Textured PEI Plate"        # the Troodon preset names no default

[printers.core]
backend = "prusalink"       # a Prusa CORE One, MK4, XL or MINI
host = "core.example"
password_file = "~/.config/culm/core_password"   # the password of PrusaLink
slicer = "prusa"                       # this and the presets as for klipper
machine = "Prusa CORE One HF0.4 nozzle"
process = "0.20mm BALANCED @COREONE HF0.4"

[limits]                    # no limit applies until a key is set
max_print_minutes = 360
max_filament_grams = 300

[slicer]                    # the presets here are for a Bambu printer; the paths are macOS's
machine = "Bambu Lab H2S 0.4 nozzle"   # printer preset
process = "0.20mm Standard @BBL H2S"   # default: the printer preset's
filament = "Bambu PLA Basic @BBL H2S"  # for a slice that names none
bed_type = "Textured PEI Plate"        # default: the printer model's
bambu_slicer = "studio"                # or "orca", for a Bambu printer
studio_app = "/Applications/BambuStudio.app/Contents"
saved_presets = "~/Library/Application Support/BambuStudio/user"
orca_app = "/Applications/OrcaSlicer.app/Contents"
orca_profiles = "~/src/OrcaSlicer/resources/profiles"   # a source checkout at the app's version
orca_saved_presets = "~/Library/Application Support/OrcaSlicer/user"
prusa_app = "/Applications/PrusaSlicer.app/Contents"
prusa_datadir = "~/Library/Application Support/PrusaSlicer"

[watcher]
data_dir = "~/.local/state/culm/watcher"        # event log and camera frames
photo = true                                    # attach the camera frame to a notification
ntfy_topic_file = "~/.config/culm/ntfy_topic"   # without the file nothing is sent
ntfy_server = "https://ntfy.sh"
```

A printer's table needs `backend` and `host`. Every other key is optional. `host`,
`access_code_file` and `ca_file` at the top level are the short form of a Bambu printer
named `main`. Without `default_printer` a command acts on `main`, and without `main` on
the only printer. An unknown key is an error, so a misspelled limit is not taken for one
that is set. The paths of `[slicer]` and `ca_file` default to where this platform puts
the slicers: `culm.apps`.

`add_printer` adds a table to the file: `culm add-printer` runs it.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import shutil
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from culm.backends import BACKENDS
from culm.backends.bambu.printer import BambuPrinter
from culm.backends.base import Limits
from culm.errors import PrinterError
from culm.presets import BAMBU_SLICERS, STUDIO, PresetChoice, SlicerSettings
from culm.text import SETTINGS_ENCODING
from culm.watcher import Settings as WatcherSettings

if TYPE_CHECKING:
    from collections.abc import Mapping

    from culm.backends.base import Option, Printer

DEFAULT_CONFIG_FILE = Path("~/.config/culm/config.toml")
# The printer that the top-level keys describe.
MAIN = "main"
# The top-level keys that describe the printer `MAIN`.
_MAIN_KEYS = ("host", "access_code_file", "ca_file")
# The keys of the file, by table. The empty name is the top level.
_KEYS = {
    "": (*_MAIN_KEYS, "default_printer", "printers", "limits", "slicer", "watcher"),
    "limits": ("max_print_minutes", "max_filament_grams"),
    "slicer": (
        "machine",
        "process",
        "filament",
        "bed_type",
        "bambu_slicer",
        "studio_app",
        "saved_presets",
        "orca_app",
        "orca_profiles",
        "orca_saved_presets",
        "prusa_app",
        "prusa_datadir",
    ),
    "watcher": ("data_dir", "photo", "ntfy_topic_file", "ntfy_server"),
}
_PRINTER_NAME = re.compile(r"[A-Za-z0-9_-]+")
# Above any port or count in the file.
_MOST = 65535


@dataclass(frozen=True)
class PrinterEntry:
    """
    One printer of the config: its name, its backend and the keys of its table.
    """

    name: str
    backend: str
    host: str | None
    """
    None only for `main` in a file that leaves the address to `--host`.
    """
    options: Mapping[str, object] = field(default_factory=dict)
    """
    The backend's own keys that the table sets, with a path as a `Path`.
    """

    def open(self, host: str, timeout_s: float) -> Printer:
        """
        The printer at `host`, with `timeout_s` for each of its answers.
        """
        backend = BACKENDS[self.backend]
        return backend(name=self.name, host=host, timeout_s=timeout_s, **self.options)


@dataclass(frozen=True)
class Config:
    """
    Settings, with the defaults for the keys the file leaves out.
    """

    printers: Mapping[str, PrinterEntry] = field(default_factory=dict)
    default_printer: str | None = None
    limits: Limits = field(default_factory=Limits)
    slicer: SlicerSettings = field(default_factory=SlicerSettings)
    watcher: WatcherSettings = field(default_factory=WatcherSettings)

    def entry(self, name: str | None = None) -> PrinterEntry:
        """
        The printer `name`, or without a name the one a command acts on.

        A file that describes no printer gives a Bambu printer `main` without an address.
        Raises `PrinterError` for a name the file does not have, and when it has several
        printers and nothing says which one is meant.
        """
        chosen = name or self.default_printer
        if chosen:
            if chosen not in self.printers:
                known = ", ".join(self.printers) or "none"
                raise PrinterError(f"no printer named {chosen}: the config has {known}")
            return self.printers[chosen]
        if MAIN in self.printers or not self.printers:
            return self.printers.get(MAIN, PrinterEntry(MAIN, BambuPrinter.backend, None))
        if len(self.printers) > 1:
            raise PrinterError(
                f"the config has the printers {', '.join(self.printers)}: "
                "pass --printer or set default_printer"
            )
        return next(iter(self.printers.values()))


def _limit(table: dict[str, object], key: str, path: Path) -> float | None:
    match table.get(key):
        case None:
            return None
        case bool():
            pass
        case int(value) | float(value) if value > 0:
            return float(value)
    raise PrinterError(f"{path}: limits.{key} must be a positive number")


def _reject_unknown_keys(document: dict[str, dict[str, object]], path: Path) -> None:
    for table, keys in _KEYS.items():
        for key in document.get(table, {}) if table else document:
            if key not in keys:
                name = f"{table}.{key}" if table else key
                raise PrinterError(f"{path}: unknown key {name}: the keys are {', '.join(keys)}")


def _option(option: Option, value: object, where: str) -> object:
    """
    `value` as the option's kind. Raises `PrinterError` for a value of another kind.
    """
    if option.kind is bool and isinstance(value, bool):
        return value
    if option.kind is int and isinstance(value, int) and not isinstance(value, bool):
        if 0 < value <= _MOST:
            return value
        raise PrinterError(f"{where} must be from 1 to {_MOST}")
    if option.choices and value not in option.choices:
        raise PrinterError(f"{where} must be one of {', '.join(option.choices)}")
    if option.kind in (str, Path) and isinstance(value, str) and value:
        return Path(value) if option.kind is Path else value
    kinds = {bool: "true or false", int: "a whole number"}
    raise PrinterError(f"{where} must be {kinds.get(option.kind, 'a string')}")


def _printer(name: str, table: object, path: Path) -> PrinterEntry:
    where = f"{path}: printers.{name}"
    if not _PRINTER_NAME.fullmatch(name):
        raise PrinterError(f"{where}: a printer's name is letters, digits, dashes and underscores")
    if not isinstance(table, dict):
        raise PrinterError(f"{where} must be a table")
    backend = table.get("backend")
    if backend not in BACKENDS:
        raise PrinterError(f"{where}.backend must be one of {', '.join(BACKENDS)}")
    host = table.get("host")
    if not isinstance(host, str) or not host:
        raise PrinterError(f"{where}.host must be the printer's address")
    options = {option.name: option for option in BACKENDS[backend].options}
    given = {}
    for key, value in table.items():
        if key in ("backend", "host"):
            continue
        if key not in options:
            keys = ", ".join(("backend", "host", *options))
            raise PrinterError(
                f"{where}: unknown key {key}: the keys of a {backend} printer are {keys}"
            )
        given[key] = _option(options[key], value, f"{where}.{key}")
    return PrinterEntry(name, backend, host, given)


def _printers(document: dict[str, object], path: Path) -> dict[str, PrinterEntry]:
    for key in _MAIN_KEYS:
        if not isinstance(document.get(key, ""), str):
            raise PrinterError(f"{path}: {key} must be a string")
    tables = document.get("printers", {})
    if not isinstance(tables, dict):
        raise PrinterError(f"{path}: printers must be a table of printers")
    printers = {}
    if any(key in document for key in _MAIN_KEYS):
        if MAIN in tables:
            raise PrinterError(
                f"{path}: the top-level keys and printers.{MAIN} both describe the printer {MAIN}"
            )
        files = {key: Path(str(document[key])) for key in _MAIN_KEYS[1:] if key in document}
        printers[MAIN] = PrinterEntry(
            MAIN, BambuPrinter.backend, str(document.get("host", "")) or None, files
        )
    for name, table in tables.items():
        printers[name] = _printer(name, table, path)
    return printers


def _slicer_settings(table: Mapping[str, str]) -> SlicerSettings:
    defaults = SlicerSettings()
    paths = {
        key: Path(table[key])
        for key in (
            "studio_app",
            "saved_presets",
            "orca_app",
            "orca_profiles",
            "orca_saved_presets",
            "prusa_app",
            "prusa_datadir",
        )
        if table.get(key)
    }
    choice = PresetChoice(
        **{key: table.get(key) or None for key in ("machine", "process", "filament", "bed_type")}
    )
    bambu_slicer = table.get("bambu_slicer", STUDIO)
    return dataclasses.replace(defaults, choice=choice, bambu_slicer=bambu_slicer, **paths)


def parse_config(text: str, path: Path) -> Config:
    """
    The settings that the TOML `text` holds. `path` names the file in a message.

    Raises `PrinterError` for invalid TOML, an unknown key or a value of the wrong type.
    """
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise PrinterError(f"cannot read {path}: {e}") from e
    printers = _printers(document, path)
    limits = document.get("limits", {})
    slicer = document.get("slicer", {})
    watcher = document.get("watcher", {})
    if not all(isinstance(table, dict) for table in (limits, slicer, watcher)):
        raise PrinterError(f"{path}: limits, slicer and watcher must be tables")
    _reject_unknown_keys(document, path)
    default = document.get("default_printer")
    if default is not None and default not in printers:
        known = ", ".join(printers) or "none"
        raise PrinterError(f"{path}: default_printer names no printer of the file: it has {known}")
    for key in ("data_dir", "ntfy_topic_file", "ntfy_server"):
        if not isinstance(watcher.get(key, ""), str):
            raise PrinterError(f"{path}: watcher.{key} must be a string")
    if not isinstance(watcher.get("photo", True), bool):
        raise PrinterError(f"{path}: watcher.photo must be true or false")
    defaults = WatcherSettings()
    for key in _KEYS["slicer"]:
        if not isinstance(slicer.get(key, ""), str):
            raise PrinterError(f"{path}: slicer.{key} must be a string")
    if slicer.get("bambu_slicer", STUDIO) not in BAMBU_SLICERS:
        known = ", ".join(BAMBU_SLICERS)
        raise PrinterError(f"{path}: slicer.bambu_slicer must be one of {known}")
    return Config(
        printers=printers,
        default_printer=default,
        limits=Limits(
            max_print_minutes=_limit(limits, "max_print_minutes", path),
            max_filament_grams=_limit(limits, "max_filament_grams", path),
        ),
        slicer=_slicer_settings(slicer),
        watcher=WatcherSettings(
            data_dir=Path(watcher.get("data_dir", defaults.data_dir)),
            photo=watcher.get("photo", defaults.photo),
            ntfy_topic_file=Path(watcher.get("ntfy_topic_file", defaults.ntfy_topic_file)),
            ntfy_server=watcher.get("ntfy_server", defaults.ntfy_server),
        ),
    )


def _read(path: Path) -> str:
    """
    The text of the file at `path`, empty when there is none.
    """
    try:
        return path.read_text(encoding=SETTINGS_ENCODING)
    except FileNotFoundError:
        return ""
    except UnicodeError as e:
        raise PrinterError(f"{path} is not UTF-8 text") from e
    except OSError as e:
        raise PrinterError(f"cannot read {path}: {e}") from e


def load_config(path: Path) -> Config:
    """
    Read the settings at `path`. A missing file gives the defaults.

    Raises `PrinterError` for invalid TOML, an unknown key or a value of the wrong type.
    """
    return parse_config(_read(path), path)


def _value(value: object) -> str:
    """
    `value` as TOML.
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    # A JSON string is a TOML basic string: both escape the quote, the backslash and the
    # control characters the same way.
    return json.dumps(str(value), ensure_ascii=False)


def printer_table(entry: PrinterEntry) -> str:
    """
    The TOML table that describes `entry`.
    """
    keys = {"backend": entry.backend, "host": entry.host, **entry.options}
    lines = [f"{key} = {_value(value)}" for key, value in keys.items()]
    return "\n".join([f"[printers.{entry.name}]", *lines, ""])


def _with_default(text: str, name: str) -> str:
    """
    `text` with the top-level key `default_printer` set to `name`.
    """
    lines = text.splitlines(keepends=True)
    tables_from = next(
        (index for index, line in enumerate(lines) if line.lstrip().startswith("[")), len(lines)
    )
    top = [line for line in lines[:tables_from] if not re.match(r"\s*default_printer\s*=", line)]
    return "".join([f"default_printer = {_value(name)}\n", *top, *lines[tables_from:]])


def add_printer(path: Path, entry: PrinterEntry, *, make_default: bool = False) -> None:
    """
    Add the table of `entry` to the end of the file at `path`, which need not exist.

    With `make_default` the file's `default_printer` becomes this printer. The rest of
    the file stays as it is, comments included. Raises `PrinterError` when the file
    already has a printer of that name, or cannot be changed without changing what else
    it says: the message then holds the table to add by hand.
    """
    table = printer_table(entry)
    before_text = _read(path)
    before = parse_config(before_text, path)
    if entry.name in before.printers:
        raise PrinterError(f"{path} already has a printer named {entry.name}")
    separator = "" if not before_text else "\n" if before_text.endswith("\n") else "\n\n"
    text = f"{before_text}{separator}{table}"
    if make_default:
        text = _with_default(text, entry.name)
    expected = Config(
        printers={**before.printers, entry.name: entry},
        default_printer=entry.name if make_default else before.default_printer,
        limits=before.limits,
        slicer=before.slicer,
        watcher=before.watcher,
    )
    try:
        unchanged = parse_config(text, path) == expected
    except PrinterError:
        unchanged = False
    if not unchanged:
        raise PrinterError(
            f"cannot add the printer to {path} and leave the rest as it is. "
            f"Add this to the file by hand:\n{table}"
        )
    # A config that is a link to a file elsewhere stays one.
    target = path.resolve()
    partial = target.with_name(f".{target.name}.partial")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        partial.write_text(text, encoding="utf-8")
        if target.exists():
            shutil.copymode(target, partial)
        os.replace(partial, target)
    except OSError as e:
        raise PrinterError(f"cannot write {path}: {e}") from e
    finally:
        partial.unlink(missing_ok=True)
