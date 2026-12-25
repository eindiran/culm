"""
Tests for comparing the filament a file is sliced for with the loaded one.
"""

import pytest

from culm.filament import FilamentCheck, base_material, compare


@pytest.mark.parametrize(
    ("name", "base"),
    [("PLA", "PLA"), ("pla-cf", "PLA"), ("PLA+", "PLA"), (" PLA Silk", "PLA"), ("PA6-GF", "PA6")],
)
def test_the_base_material_leaves_the_variant_out(name: str, base: str) -> None:
    assert base_material(name) == base


@pytest.mark.parametrize(
    ("sliced_for", "stated"),
    [("PLA", "PETG"), ("PET", "PETG"), ("PA6", "PA12"), ("ABS", "ASA")],
)
def test_another_material_is_a_problem(sliced_for: str, stated: str) -> None:
    found = compare([sliced_for], stated)
    assert found.problems == (
        f"the file is sliced for {sliced_for}, the user says {stated} is loaded",
    )


def test_every_filament_of_the_file_has_to_be_the_loaded_material() -> None:
    assert compare(["PLA", "PLA"], "pla") == FilamentCheck("pla", "user")
    assert compare(["PLA", "PETG"], "PLA").problems == (
        "the file is sliced for PLA and PETG, the user says PLA is loaded",
    )


def test_a_file_that_names_no_filament_gets_a_warning() -> None:
    found = compare([], "PETG")
    assert (found.problems, found.warnings) == (
        (),
        ("the file does not say which filament it is sliced for",),
    )
