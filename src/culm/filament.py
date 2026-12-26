"""
Which filament a sliced file is for, against which one is loaded. culm assumes no material:
a slice names its filament preset, and where neither the printer nor a service beside it
knows what is loaded, a job starts only once the user has said it.
"""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

# What a material's name starts with: PLA of PLA-CF and of `PLA Silk`, PA6 of PA6-GF.
_BASE = re.compile(r"[A-Z]+\d*")
# Another name of the same material: PrusaSlicer and Prusa's printers call TPU FLEX.
_ALIASES = {"FLEX": "TPU"}
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
# The keys OrcaSlicer and Bambu Studio write the first layer's bed temperature under, by
# the build plate of `curr_bed_type`.
_BED_KEYS = {
    "Cool Plate": "cool_plate_temp_initial_layer",
    "Textured Cool Plate": "textured_cool_plate_temp_initial_layer",
    "Engineering Plate": "eng_plate_temp_initial_layer",
    "High Temp Plate": "hot_plate_temp_initial_layer",
    "Textured PEI Plate": "textured_plate_temp_initial_layer",
    "Supertack Plate": "supertack_plate_temp_initial_layer",
}
# The first is OrcaSlicer's and Bambu Studio's, the second PrusaSlicer's.
_NOZZLE_KEYS = ("nozzle_temperature_initial_layer", "first_layer_temperature")


@dataclass(frozen=True)
class Filament:
    """
    One place that holds filament, as the printer, a service beside it or the user names it.
    """

    source: Literal["printer", "happy_hare", "spoolman", "user"]
    slot: str
    """
    Where it is, such as `external spool`, `active spool` or `gate 2`, numbered as the
    source numbers it. Empty for what the user says.
    """
    material: str | None = None
    """
    Material, such as PETG. None when the source has none on record.
    """
    present: bool | None = None
    """
    Whether there is filament. None when the source does not know.
    """
    loaded: bool = False
    """
    Whether it is the filament that is fed to the nozzle now.
    """
    name: str | None = None
    color: str | None = None
    nozzle_range: tuple[float, float] | None = None
    """
    The lowest and the highest nozzle temperature on record for it, in degrees Celsius.
    """

    def document(self) -> dict[str, object]:
        """
        The filament as a JSON object, for `--json` and the MCP server.
        """
        return dataclasses.asdict(self)

    def line(self) -> str:
        """
        The filament as a line for a person.
        """
        if self.present is False:
            return f"{self.slot}: empty"
        described = [self.material or "material not set", self.name, self.color]
        loaded = ", loaded" if self.loaded else ""
        return f"{self.slot}: {' '.join(part for part in described if part)}{loaded}"

    def statement(self) -> str:
        """
        What the source says, as a clause of a problem or a warning.
        """
        if self.source == "user":
            return f"the user says {self.material} is loaded"
        return f"{self.where} is {self.material}"

    @property
    def where(self) -> str:
        """
        `slot` as it stands in a sentence.
        """
        return f"the {self.slot}" if self.slot.endswith("spool") else self.slot


@dataclass(frozen=True)
class FilamentCheck:
    """
    The filaments a job would print with, and how they compare with the file's.
    """

    used: tuple[Filament, ...] = ()
    """
    Empty when neither the printer nor the user has named the loaded filament.
    """
    problems: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    """
    What the user has to hear before they approve the print.
    """

    def __add__(self, other: FilamentCheck) -> FilamentCheck:
        """
        Both checks as one, with what they share named once.
        """

        def joined[T](first: tuple[T, ...], second: tuple[T, ...]) -> tuple[T, ...]:
            return tuple(dict.fromkeys((*first, *second)))

        return FilamentCheck(
            joined(self.used, other.used),
            joined(self.problems, other.problems),
            joined(self.warnings, other.warnings),
        )


def base_material(name: str) -> str | None:
    """
    The material without its variant, in capitals: PLA for `PLA-CF`. None when `name`
    does not start with a letter.
    """
    found = _BASE.match(name.strip().upper())
    return _ALIASES.get(found.group(), found.group()) if found else None


def compare(sliced_for: Sequence[str], loaded: Filament) -> FilamentCheck:
    """
    Compare a file's materials with a filament whose material is known.

    Another material is a problem, and another variant of the same one a warning.
    """
    materials = list(dict.fromkeys(sliced_for))
    if not materials:
        warning = "the file does not say which filament it is sliced for"
        return FilamentCheck((loaded,), warnings=(warning,))
    known = (loaded.material or "").strip()
    difference = f"the file is sliced for {' and '.join(materials)}, {loaded.statement()}"
    if any(base_material(material) != base_material(known) for material in materials):
        return FilamentCheck((loaded,), problems=(difference,))
    if any(material.upper() != known.upper() for material in materials):
        return FilamentCheck((loaded,), warnings=(difference,))
    return FilamentCheck((loaded,))


def check(sliced_for: Sequence[str], found: Filament | None, stated: str | None) -> FilamentCheck:
    """
    Compare a file's materials with `found`, the filament the job would print with, or with
    the material `stated` by the user where the printer does not know it.

    With neither, the job has a problem.
    """
    if found is not None and found.present is False:
        return FilamentCheck((found,), problems=(f"{found.where} is empty",))
    if found is not None and found.material:
        return compare(sliced_for, found)
    if stated is not None:
        return compare(sliced_for, Filament("user", "", stated))
    which = f"the material of {found.where}" if found else "which filament is loaded"
    problem = (
        f"the printer does not report {which}: ask the user, and pass what they say with "
        "--loaded-filament"
    )
    return FilamentCheck(problems=(problem,))


def contradiction(used: Sequence[Filament], stated: str | None) -> FilamentCheck:
    """
    A problem when the user names a material that none of the `used` filaments is.
    """
    known = [filament for filament in used if filament.material and filament.source != "user"]
    if stated is None or not known:
        return FilamentCheck()
    if any(base_material(filament.material or "") == base_material(stated) for filament in known):
        return FilamentCheck()
    reported = " and ".join(filament.statement() for filament in known)
    return FilamentCheck(problems=(f"the user says {stated} is loaded, {reported}",))


def _first_number(text: str | None) -> float | None:
    number = _NUMBER.match((text or "").strip())
    return float(number.group()) if number else None


def nozzle_temperature(settings: Mapping[str, str]) -> float | None:
    """
    The nozzle temperature of the first layer in a slicer's settings, in degrees Celsius.
    With several filaments it is the first one's.
    """
    stated = (settings.get(key) for key in _NOZZLE_KEYS)
    return next((value for text in stated if (value := _first_number(text)) is not None), None)


def bed_temperature(settings: Mapping[str, str]) -> float | None:
    """
    The bed temperature of the first layer in a slicer's settings, in degrees Celsius.
    With several filaments it is the first one's.
    """
    key = _BED_KEYS.get(settings.get("curr_bed_type", ""), "first_layer_bed_temperature")
    return _first_number(settings.get(key))
