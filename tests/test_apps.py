"""
Tests for where each platform's slicers are looked for.
"""

from pathlib import Path

import pytest

from culm import apps
from culm.backends.bambu.printer import BambuPrinter
from culm.backends.klipper.printer import KlipperPrinter
from culm.orca import OrcaSlicer
from culm.presets import SlicerSettings


def test_windows_directories_come_from_the_environment() -> None:
    environ = {"ProgramFiles": "D:\\Programs", "APPDATA": "D:\\Roaming"}
    studio = apps.studio("win32", environ)
    assert (studio.app.parent, studio.app.name) == (Path("D:\\Programs"), "Bambu Studio")
    assert studio.saved_presets.parts == (*Path("D:\\Roaming").parts, "BambuStudio", "user")
    orca = apps.orca("win32", environ)
    assert (orca.app.parent, orca.app.name) == (Path("D:\\Programs"), "OrcaSlicer")
    assert orca.saved_presets.parts == (*Path("D:\\Roaming").parts, "OrcaSlicer", "user")


def test_windows_directories_have_defaults_without_the_environment() -> None:
    studio = apps.studio("win32", {})
    assert studio.app.parent == Path("C:\\Program Files")
    assert studio.saved_presets.parts[:3] == ("~", "AppData", "Roaming")


@pytest.mark.parametrize(
    ("platform", "binary", "presets"),
    [
        ("darwin", "MacOS/BambuStudio", "Resources/profiles"),
        ("win32", "bambu-studio.exe", "resources/profiles"),
    ],
)
def test_bambu_studio_is_run_from_where_the_platform_puts_it(
    platform: str, binary: str, presets: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    layout = apps.studio(platform, {})
    monkeypatch.setattr(apps, "studio", lambda: layout)
    slicer = BambuPrinter("h2s", "printer.test").make_slicer(
        SlicerSettings(studio_app=tmp_path), {}
    )
    assert (slicer.executable, slicer.profiles) == (tmp_path / binary, tmp_path / presets)


@pytest.mark.parametrize(
    ("platform", "binary", "presets"),
    [
        ("darwin", "MacOS/OrcaSlicer", "Resources/profiles"),
        ("win32", "orca-slicer.exe", "resources/profiles"),
    ],
)
def test_orcaslicer_is_run_from_where_the_platform_puts_it(
    platform: str, binary: str, presets: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    layout = apps.orca(platform, {})
    monkeypatch.setattr(apps, "orca", lambda: layout)
    slicer = KlipperPrinter("voron", "printer.test").make_slicer(
        SlicerSettings(orca_app=tmp_path), {}
    )
    assert isinstance(slicer, OrcaSlicer)
    assert (slicer.executable, slicer.profiles) == (tmp_path / binary, tmp_path / presets)
    checkout = tmp_path / "source" / "profiles"
    settings = SlicerSettings(orca_app=tmp_path, orca_profiles=checkout)
    from_checkout = KlipperPrinter("voron", "printer.test").make_slicer(settings, {})
    assert isinstance(from_checkout, OrcaSlicer)
    assert from_checkout.profiles == checkout


@pytest.mark.parametrize(
    ("platform", "binary", "datadir"),
    [
        ("darwin", "MacOS/PrusaSlicer", "~/Library/Application Support/PrusaSlicer"),
        ("win32", "prusa-slicer-console.exe", "~/AppData/Roaming/PrusaSlicer"),
        ("linux", "bin/prusa-slicer", "~/.config/PrusaSlicer"),
    ],
)
def test_prusaslicer_keeps_its_settings_and_presets_in_one_directory(
    platform: str, binary: str, datadir: str
) -> None:
    layout = apps.prusa(platform, {})
    assert (layout.executable, layout.saved_presets) == (binary, Path(datadir))
