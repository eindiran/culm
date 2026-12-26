"""
The slicers by the names that the config and --slicer give them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from culm.orca import OrcaSlicer
from culm.presets import ORCA, PRUSA, STUDIO
from culm.prusa import PrusaSlicer
from culm.studio import StudioSlicer

if TYPE_CHECKING:
    from culm.presets import PresetChoice, Slicer, SlicerSettings

# Those that write G-code for the firmware of any printer that takes it.
GCODE_SLICERS = (ORCA, PRUSA)
_SLICERS = {STUDIO: StudioSlicer, ORCA: OrcaSlicer, PRUSA: PrusaSlicer}


def gcode_slicer(name: str, settings: SlicerSettings, choice: PresetChoice) -> Slicer:
    """
    The slicer `name`, one of `culm.presets.SLICERS`, that slices into a `.gcode`.
    """
    return _SLICERS[name].installed(settings, choice)
