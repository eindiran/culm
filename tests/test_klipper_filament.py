"""
Tests for the filament of a Klipper printer: Happy Hare's gates, the active spool in
Spoolman and the filament sensors, as Moonraker serves them.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from culm import cli
from culm.backends.klipper.gcode import tools_of
from moonraker_fake import FakeMoonraker

SETTINGS = "gcode_macro _MMU_SOFTWARE_VARS"


@pytest.fixture
def moonraker() -> Iterator[FakeMoonraker]:
    fake = FakeMoonraker()
    fake.start()
    yield fake
    fake.close()


@pytest.fixture
def config(moonraker: FakeMoonraker, tmp_path: Path) -> str:
    path = tmp_path / "config.toml"
    path.write_text(
        f'[printers.voron]\nbackend = "klipper"\nhost = "127.0.0.1"\nport = {moonraker.port}\n',
        encoding="utf-8",
    )
    return f"--config={path}"


def sliced(tmp_path: Path, commands: str = "", types: str = "PETG") -> str:
    path = tmp_path / "part.gcode"
    path.write_text(f"G28\n{commands}\nG1 X1 E1\n; filament_type = {types}\n", "utf-8")
    return str(path)


def mmu(**changes: object) -> dict[str, Any]:
    """
    The part of the status of Happy Hare's `mmu` object that is read: four gates, the
    second one loaded, and each tool on the gate of its number.
    """
    return {
        "enabled": True,
        "num_gates": 4,
        "gate": 1,
        "filament": "Loaded",
        "ttg_map": [0, 1, 2, 3],
        "gate_status": [1, 2, 0, -1],
        "gate_material": ["PLA", "PETG", "ABS", "PETG"],
        "gate_filament_name": ["Matte Black", "", "", ""],
        "gate_color": ["000000", "", "red", ""],
        "gate_temperature": [215, 245, 250, 0],
        **changes,
    }


def check(config: str, file: str, *options: str) -> dict[str, Any]:
    return cli.run(["check", file, config, *options]).document


def test_status_lists_the_gates_of_happy_hare(moonraker: FakeMoonraker, config: str) -> None:
    moonraker.objects["mmu"] = mmu(gate_material=["PLA", "PETG", "ABS", "unknown"])
    result = cli.run(["status", config])
    assert result.lines[-5:-1] == [
        "gate 0: PLA Matte Black 000000",
        "gate 1: PETG, loaded",
        "gate 2: empty",
        "gate 3: material not set",
    ]
    filaments = result.document["filaments"]
    assert isinstance(filaments, list)
    assert filaments[0] == {
        "source": "happy_hare",
        "slot": "gate 0",
        "material": "PLA",
        "present": True,
        "loaded": False,
        "name": "Matte Black",
        "color": "000000",
        "nozzle_range": (215, 215),
    }


@pytest.mark.parametrize(
    ("commands", "problems"),
    [
        # Without a tool the job prints with the loaded gate.
        ("", []),
        ("T1", []),
        ("T0", ["the file is sliced for PETG, gate 0 is PLA"]),
        ("T2", ["gate 2 is empty"]),
        ("T9", ["the file selects T9, which Happy Hare maps to no gate"]),
        ("MMU_START_SETUP INITIAL_TOOL=0", ["the file is sliced for PETG, gate 0 is PLA"]),
    ],
)
def test_a_file_is_compared_with_the_gate_of_the_tool_it_selects(
    moonraker: FakeMoonraker, config: str, tmp_path: Path, commands: str, problems: list[str]
) -> None:
    moonraker.objects["mmu"] = mmu()
    assert check(config, sliced(tmp_path, commands))["problems"] == problems


def test_the_tool_to_gate_map_decides_and_each_tool_has_its_own_material(
    moonraker: FakeMoonraker, config: str, tmp_path: Path
) -> None:
    file = sliced(tmp_path, "T0\nG1 X2\nT1", types="PETG;PLA")
    moonraker.objects["mmu"] = mmu(ttg_map=[1, 0, 2, 3])
    swapped = check(config, file)
    assert (swapped["problems"], [used["slot"] for used in swapped["filaments"]]) == (
        [],
        ["gate 1", "gate 0"],
    )
    moonraker.objects["mmu"] = mmu()
    assert check(config, file)["problems"] == [
        "the file is sliced for PETG, gate 0 is PLA",
        "the file is sliced for PLA, gate 1 is PETG",
    ]


def test_a_gate_happy_hare_is_not_sure_of_gets_a_warning(
    moonraker: FakeMoonraker, config: str, tmp_path: Path
) -> None:
    moonraker.objects["mmu"] = mmu()
    unsure = check(config, sliced(tmp_path, "T3"))
    assert (unsure["problems"], unsure["warnings"]) == (
        [],
        ["Happy Hare does not know whether gate 3 holds filament"],
    )


def test_a_gate_without_a_material_needs_what_the_user_says(
    moonraker: FakeMoonraker, config: str, tmp_path: Path
) -> None:
    moonraker.objects["mmu"] = mmu(gate_material=["", "", "", ""])
    file = sliced(tmp_path, "T0")
    [problem] = check(config, file)["problems"]
    assert "does not report the material of gate 0: ask the user" in problem
    assert check(config, file, "--loaded-filament=PETG")["problems"] == []


def test_a_gate_that_happy_hare_picks_at_the_start_only_has_to_exist(
    moonraker: FakeMoonraker, config: str, tmp_path: Path
) -> None:
    moonraker.objects["mmu"] = mmu()
    moonraker.objects[SETTINGS] = {"automap_strategy": "material"}
    # The map gives gate 0, which holds PLA, and is replaced when the print starts.
    picked = check(config, sliced(tmp_path, "T0"))
    assert (picked["problems"], picked["warnings"]) == (
        [],
        [
            "Happy Hare picks the gate for T0 when the print starts: "
            "gate 1 (PETG) or gate 3 (PETG) fits"
        ],
    )
    # Gate 2 is for ABS, and is empty.
    assert check(config, sliced(tmp_path, "T0", types="ABS"))["problems"] == [
        "T0 is sliced for ABS, and no gate has it"
    ]


SPOOL = {
    "id": 7,
    "filament": {
        "name": "Galaxy Black",
        "material": "PETG",
        "color_hex": "101010",
        "settings_extruder_temp": 240,
    },
}


def test_the_active_spool_in_spoolman_is_the_loaded_filament(
    moonraker: FakeMoonraker, config: str, tmp_path: Path
) -> None:
    moonraker.spools, moonraker.active_spool = {7: SPOOL}, 7
    assert "active spool: PETG Galaxy Black #101010" in cli.run(["status", config]).lines
    assert check(config, sliced(tmp_path))["problems"] == []
    assert check(config, sliced(tmp_path, types="PLA"))["problems"] == [
        "the file is sliced for PLA, the active spool is PETG"
    ]
    assert check(config, sliced(tmp_path), "--loaded-filament=ABS")["problems"] == [
        "the user says ABS is loaded, the active spool is PETG"
    ]


def test_without_an_active_spool_or_an_answer_from_spoolman_the_user_is_asked(
    moonraker: FakeMoonraker, config: str, tmp_path: Path
) -> None:
    file = sliced(tmp_path)
    moonraker.spools = {7: SPOOL}
    [unset] = check(config, file)["problems"]
    assert "does not report which filament is loaded: ask the user" in unset
    moonraker.active_spool, moonraker.spoolman_connected = 7, False
    [unreachable] = check(config, file)["problems"]
    assert "does not report the material of the active spool: ask the user" in unreachable
    assert check(config, file, "--loaded-filament=PETG")["problems"] == []


def test_spoolman_is_asked_only_where_happy_hare_does_not_feed_the_printer(
    moonraker: FakeMoonraker, config: str, tmp_path: Path
) -> None:
    moonraker.spools, moonraker.active_spool = {7: SPOOL}, 7
    moonraker.objects["mmu"] = mmu()
    check(config, sliced(tmp_path))
    assert not [request for request in moonraker.requests if "spoolman" in request]
    for elsewhere in ({"gate": -2}, {"enabled": False}):
        moonraker.objects["mmu"] = mmu(**elsewhere)
        [spool] = check(config, sliced(tmp_path, "T0"))["filaments"]
        assert spool["source"] == "spoolman"


def test_a_sensor_that_detects_no_filament_refuses_the_job(
    moonraker: FakeMoonraker, config: str, tmp_path: Path
) -> None:
    file, petg = sliced(tmp_path), "--loaded-filament=PETG"
    runout = {"enabled": True, "filament_detected": False}
    moonraker.objects["filament_switch_sensor runout"] = runout
    empty = "the filament sensor runout detects no filament"
    assert check(config, file, petg)["problems"] == [empty]
    # Another toolhead has filament, and the file does not say which one it needs.
    moonraker.objects["filament_switch_sensor right"] = {**runout, "filament_detected": True}
    several = check(config, file, petg)
    assert (several["problems"], several["warnings"]) == ([], [empty])
    runout["enabled"] = False
    assert check(config, file, petg)["warnings"] == []


def test_the_tools_a_file_selects_are_found_wherever_they_are(tmp_path: Path) -> None:
    path = tmp_path / "long.gcode"
    moves = "G1 X10.123 Y10.456 E1.5\n" * 60_000
    path.write_text(
        "; T9 in a comment\nPRINT_START BED=60 INITIAL_TOOL=2 ; TOOL=8\n"
        f"{moves}T0\n{moves} t1 ; change\n{moves}MMU_CHANGE_TOOL STANDALONE=1 TOOL=3\n"
        "TURN_OFF_HEATERS\nM104 T7 S200\nSET_X TOOL=6\nT5",
        encoding="utf-8",
    )
    assert tools_of(path) == (0, 1, 2, 3, 5)
