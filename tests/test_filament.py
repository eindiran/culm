"""
Tests for comparing the filament a file is sliced for with the loaded one.
"""

import pytest

from culm.filament import Filament, base_material, check, compare, contradiction


@pytest.mark.parametrize(
    ("name", "base"),
    [("PLA", "PLA"), ("pla-cf", "PLA"), ("PLA+", "PLA"), (" PLA Silk", "PLA"), ("PA6-GF", "PA6")],
)
def test_the_base_material_leaves_the_variant_out(name: str, base: str) -> None:
    assert base_material(name) == base


def said(material: str) -> Filament:
    return Filament("user", "", material)


@pytest.mark.parametrize(
    ("sliced_for", "stated"),
    [("PLA", "PETG"), ("PET", "PETG"), ("PA6", "PA12"), ("ABS", "ASA")],
)
def test_another_material_is_a_problem(sliced_for: str, stated: str) -> None:
    found = compare([sliced_for], said(stated))
    assert found.problems == (
        f"the file is sliced for {sliced_for}, the user says {stated} is loaded",
    )


def test_every_filament_of_the_file_has_to_be_the_loaded_material() -> None:
    same = compare(["PLA", "PLA"], said("pla"))
    assert (same.problems, same.warnings) == ((), ())
    assert compare(["PLA", "PETG"], said("PLA")).problems == (
        "the file is sliced for PLA and PETG, the user says PLA is loaded",
    )


def test_a_file_that_names_no_filament_gets_a_warning() -> None:
    found = compare([], said("PETG"))
    assert (found.problems, found.warnings) == (
        (),
        ("the file does not say which filament it is sliced for",),
    )


def test_what_the_user_says_counts_only_where_the_material_is_not_on_record() -> None:
    unset = Filament("happy_hare", "gate 2")
    [asked] = check(["PETG"], unset, None).problems
    assert asked.startswith("the printer does not report the material of gate 2: ask the user")
    assert check(["PETG"], unset, "PETG").used == (said("PETG"),)
    spool = Filament("spoolman", "active spool", "PLA")
    assert check(["PETG"], spool, "PETG").problems == (
        "the file is sliced for PETG, the active spool is PLA",
    )
    assert contradiction([spool], "PETG").problems == (
        "the user says PETG is loaded, the active spool is PLA",
    )
    assert contradiction([spool], "PLA+").problems == ()


def test_an_empty_slot_is_a_problem_whatever_the_user_says() -> None:
    empty = Filament("happy_hare", "gate 0", "PETG", present=False)
    assert check(["PETG"], empty, "PETG").problems == ("gate 0 is empty",)
