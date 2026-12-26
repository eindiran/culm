"""
The slicer for a printer that takes G-code, whichever backend drives it.
"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

from culm.errors import PrinterError
from culm.orca import OrcaSlicer
from culm.presets import ORCA, PRUSA, PresetChoice
from culm.prusa import PrusaSlicer

if TYPE_CHECKING:
    from collections.abc import Mapping

    from culm.presets import SlicerSettings

GCODE_SLICERS = (ORCA, PRUSA)


def gcode_slicer(
    settings: SlicerSettings,
    configured: PresetChoice,
    chosen: Mapping[str, str],
    *,
    own: str = ORCA,
    app: str | None = None,
) -> OrcaSlicer | PrusaSlicer:
    """
    The slicer `app`, or without one the printer's `own`, with the presets of `chosen` in
    place of the `configured` ones.

    The configured presets are those of `own`. Another slicer names its presets differently,
    so for that one only `chosen` counts.
    """
    name = app or own
    if name not in GCODE_SLICERS:
        raise PrinterError("culm slices for this printer with OrcaSlicer or PrusaSlicer only")
    choice = dataclasses.replace(configured if name == own else PresetChoice(), **chosen)
    if name == PRUSA:
        return PrusaSlicer.installed(settings, choice)
    return OrcaSlicer.installed(settings, choice)
