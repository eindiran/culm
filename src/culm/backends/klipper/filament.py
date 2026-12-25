"""
Which filament a Klipper printer holds. Klipper itself knows at most whether there is some.
The material comes from Happy Hare, the driver of a multi-material unit, whose gates are
the status of the printer object `mmu`, or from the spool that is active in Spoolman, which
Moonraker is asked for:
https://moonraker.readthedocs.io/en/latest/external_api/integrations/#spoolman

A job on a printer with Happy Hare prints with the gate that its tool-to-gate map gives for
each tool the file selects: epistem/happy-hare-gate-for-a-tool.md
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from culm.backends.base import number, whole
from culm.filament import Filament, FilamentCheck, base_material, check

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

HAPPY_HARE = "mmu"
# The macro whose variables hold Happy Hare's settings for the start of a print.
HAPPY_HARE_SETTINGS = "gcode_macro _MMU_SOFTWARE_VARS"
SENSOR_PREFIX = "filament_switch_sensor "
# `mmu.gate` when the filament goes past the unit, from a spool of its own.
_BYPASS = -2
# `mmu.gate_status` of an empty gate and of one whose filament Happy Hare is not sure of.
# The other values say that there is filament.
_GATE_EMPTY = 0
_GATE_UNKNOWN = -1


def _listed(values: object, index: int) -> object:
    return values[index] if isinstance(values, list) and index < len(values) else None


def _text(value: object) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def _material(value: object) -> str | None:
    material = _text(value)
    # Slicers and Happy Hare write this for a material that is not set.
    return None if material and material.lower() == "unknown" else material


def _temperature(value: object) -> tuple[float, float] | None:
    stated = number(value)
    return (stated, stated) if stated and stated > 0 else None


def in_use(mmu: Mapping[str, object]) -> bool:
    """
    Whether Happy Hare feeds the printer: it is there, enabled and not bypassed.
    """
    return bool(mmu.get("enabled")) and mmu.get("gate") != _BYPASS


def gates_of(mmu: Mapping[str, object]) -> list[Filament]:
    """
    The filament of each gate, from the status of Happy Hare's `mmu` object.
    """
    if not mmu.get("enabled"):
        return []
    found = []
    for gate in range(whole(mmu.get("num_gates")) or 0):
        status = _listed(mmu.get("gate_status"), gate)
        found.append(
            Filament(
                "happy_hare",
                f"gate {gate}",
                _material(_listed(mmu.get("gate_material"), gate)),
                present=None if status in (None, _GATE_UNKNOWN) else status != _GATE_EMPTY,
                loaded=mmu.get("gate") == gate and mmu.get("filament") == "Loaded",
                name=_text(_listed(mmu.get("gate_filament_name"), gate)),
                color=_text(_listed(mmu.get("gate_color"), gate)),
                nozzle_range=_temperature(_listed(mmu.get("gate_temperature"), gate)),
            )
        )
    return found


def spool_of(record: object) -> Filament:
    """
    The active spool, from Spoolman's record of it. A `record` that could not be had leaves
    everything but the slot unknown.
    """
    match record:
        case {"filament": dict(filament)}:
            pass
        case _:
            filament = {}
    color = _text(filament.get("color_hex"))
    return Filament(
        "spoolman",
        "active spool",
        _material(filament.get("material")),
        name=_text(filament.get("name")),
        color=f"#{color.removeprefix('#')}" if color else None,
        nozzle_range=_temperature(filament.get("settings_extruder_temp")),
    )


def _materials_of(filament_types: Sequence[str], tool: int) -> Sequence[str]:
    """
    The material the file has for `tool`. A slicer lists one for each tool. A file that
    lists fewer is taken to use every one of them.
    """
    return filament_types[tool : tool + 1] or filament_types


def _check_gate(materials: Sequence[str], gate: Filament, stated: str | None) -> FilamentCheck:
    found = check(materials, gate, stated)
    if gate.present is None and not found.problems:
        unsure = f"Happy Hare does not know whether {gate.slot} holds filament"
        found += FilamentCheck(warnings=(unsure,))
    return found


def _check_automapped(
    tool: int, materials: Sequence[str], gates: Sequence[Filament]
) -> FilamentCheck:
    """
    Check a tool whose gate Happy Hare picks when the print starts.
    """
    if not materials:
        return FilamentCheck(warnings=(f"the file does not say which filament T{tool} is for",))
    wanted = {base_material(material) for material in materials}
    fitting = tuple(
        gate
        for gate in gates
        if gate.present is not False and gate.material and {base_material(gate.material)} == wanted
    )
    sliced_for = " and ".join(dict.fromkeys(materials))
    if not fitting:
        return FilamentCheck(problems=(f"T{tool} is sliced for {sliced_for}, and no gate has it",))
    slots = " or ".join(f"{gate.slot} ({gate.material})" for gate in fitting)
    warning = f"Happy Hare picks the gate for T{tool} when the print starts: {slots} fits"
    return FilamentCheck(fitting, warnings=(warning,))


def check_gates(
    mmu: Mapping[str, object],
    settings: Mapping[str, object],
    filament_types: Sequence[str],
    tools: Sequence[int],
    stated: str | None,
) -> FilamentCheck:
    """
    Compare the filament of each tool a file selects with that of the gate it prints from.

    `settings` are the variables of the macro `HAPPY_HARE_SETTINGS`. A file that selects no
    tool prints with the filament that is loaded.
    """
    gates = gates_of(mmu)
    if not tools:
        loaded = next((gate for gate in gates if gate.loaded), None)
        if loaded is None:
            return check(filament_types, None, stated)
        return _check_gate(filament_types, loaded, stated)
    automapped = str(settings.get("automap_strategy") or "none").lower() != "none"
    result = FilamentCheck()
    for tool in tools:
        materials = _materials_of(filament_types, tool)
        gate = whole(_listed(mmu.get("ttg_map"), tool))
        if automapped:
            result += _check_automapped(tool, materials, gates)
        elif gate is None or not 0 <= gate < len(gates):
            problem = f"the file selects T{tool}, which Happy Hare maps to no gate"
            result += FilamentCheck(problems=(problem,))
        else:
            result += _check_gate(materials, gates[gate], stated)
    return result


def check_sensors(sensors: Mapping[str, Mapping[str, object]]) -> FilamentCheck:
    """
    What the filament sensors say, by their name in printer.cfg. A printer with several
    toolheads can have an empty one that the job does not use.
    """
    watching = {name: status for name, status in sensors.items() if status.get("enabled")}
    empty = [name for name, status in watching.items() if status.get("filament_detected") is False]
    findings = tuple(f"the filament sensor {name} detects no filament" for name in empty)
    if len(empty) == len(watching):
        return FilamentCheck(problems=findings)
    return FilamentCheck(warnings=findings)
