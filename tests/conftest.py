"""
Shared fixtures: a sliced file as Bambu Studio writes it, and an idle H2S's reports.
"""

import hashlib
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

from culm.backends.bambu.session import PrinterState

H2S_SETTINGS = {
    "printer_model": "Bambu Lab H2S",
    "nozzle_diameter": "0.4",
    "curr_bed_type": "Textured PEI Plate",
    "filament_density": "1.26",
    "machine_start_gcode": r";===== machine: H2S =====\nM400",
}


@pytest.fixture
def sliced_file(tmp_path: Path) -> Callable[..., Path]:
    """
    Factory for a `.gcode.3mf` with one plate, sliced for an H2S.

    `changes` replaces slicer settings; the other arguments change the plate's information.
    """

    def write(
        *,
        changes: dict[str, str] | None = None,
        filaments: tuple[str, ...] = ("PLA",),
        prediction: str = "1251",
        weight: str = "13.85",
        stored_md5: str | None = None,
    ) -> Path:
        config = "".join(f"; {k} = {v}\n" for k, v in {**H2S_SETTINGS, **(changes or {})}.items())
        gcode = f"; CONFIG_BLOCK_START\n{config}; CONFIG_BLOCK_END\n\nG28\n".encode()
        filament_lines = "".join(
            f'<filament id="{i}" type="{t}"/>' for i, t in enumerate(filaments, 1)
        )
        slice_info = (
            '<?xml version="1.0" encoding="UTF-8"?><config><plate>'
            '<metadata key="index" value="1"/>'
            f'<metadata key="prediction" value="{prediction}"/>'
            f'<metadata key="weight" value="{weight}"/>'
            f"{filament_lines}</plate></config>"
        )
        path = tmp_path / "cube.gcode.3mf"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("Metadata/plate_1.gcode", gcode)
            md5 = hashlib.md5(gcode).hexdigest().upper() if stored_md5 is None else stored_md5
            archive.writestr("Metadata/plate_1.gcode.md5", md5)
            archive.writestr("Metadata/slice_info.config", slice_info)
        return path

    return write


@pytest.fixture
def idle_h2s() -> PrinterState:
    """
    The parts of an idle H2S's reports that the checks read, with a USB drive and PLA.
    """
    return PrinterState(
        modules=[{"name": "ota", "sw_ver": "01.02.00.00", "product_name": "Bambu Lab H2S"}],
        status={
            "gcode_state": "FINISH",
            "hms": [],
            "sdcard": True,
            "fun": "4035FF18FFF9CB3",
            "nozzle_diameter": "0.4",
            "ams": {"ams": []},
            "vir_slot": [{"id": "255", "tray_type": "PLA", "tray_color": "161616FF"}],
        },
    )
