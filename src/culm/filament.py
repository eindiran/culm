"""
Which filament a sliced file is for, against which one is loaded. culm assumes no material:
a slice names its filament preset, and a printer that does not report what is loaded gets a
job only once the user has said it. epistem/filament-never-assumed.md
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

# What a material's name starts with: PLA of PLA-CF and of `PLA Silk`, PA6 of PA6-GF.
_BASE = re.compile(r"[A-Z]+\d*")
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
class FilamentCheck:
    """
    The loaded filament, and how the filament a file is sliced for compares with it.
    """

    loaded: str | None
    """
    Material, such as PETG. None when neither the printer nor the user has named it.
    """
    source: Literal["printer", "user"] | None
    problems: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    """
    What the user has to hear before they approve the print.
    """


def base_material(name: str) -> str | None:
    """
    The material without its variant, in capitals: PLA for `PLA-CF`. None when `name`
    does not start with a letter.
    """
    found = _BASE.match(name.strip().upper())
    return found.group() if found else None


def compare(sliced_for: Sequence[str], stated: str) -> FilamentCheck:
    """
    Compare a file's materials with the one the user says is loaded.

    Another material is a problem, and another variant of the same one a warning.
    """
    materials = list(dict.fromkeys(sliced_for))
    listed = " and ".join(materials)
    if not materials:
        warning = "the file does not say which filament it is sliced for"
        return FilamentCheck(stated, "user", warnings=(warning,))
    if any(base_material(material) != base_material(stated) for material in materials):
        problem = f"the file is sliced for {listed}, the user says {stated} is loaded"
        return FilamentCheck(stated, "user", problems=(problem,))
    if any(material.upper() != stated.strip().upper() for material in materials):
        warning = f"the file is sliced for {listed}, the user says {stated} is loaded"
        return FilamentCheck(stated, "user", warnings=(warning,))
    return FilamentCheck(stated, "user")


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
