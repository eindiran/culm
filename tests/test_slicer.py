"""
Tests for preset merging and for running the slicer, with Bambu Studio replaced by a fake.
"""

import json
import os
from pathlib import Path

import pytest

from culm import presets
from culm.backends.bambu.slicer import StudioSlicer
from culm.errors import PrinterError
from culm.presets import PresetChoice, Presets
from fakes import fake_program, program_file

PRESETS = {
    "machine/base.json": {
        "name": "base",
        "machine_start_gcode": "G28 ; home all axes",
        "machine_end_gcode": "; base end",
        "nozzle_diameter": ["0.4"],
        "printer_model": "Model X",
        "default_print_profile": "Standard",
        "default_filament_profile": ["PLA Basic"],
    },
    "machine/start template.json": {
        "name": "start template",
        "setting_id": "T1",
        "instantiation": "false",
        "machine_start_gcode": "; printer start",
        "machine_end_gcode": "; template end",
    },
    "machine/Printer 0.4.json": {
        "name": "Printer 0.4",
        "inherits": "base",
        "include": ["start template"],
        "instantiation": "true",
        "machine_end_gcode": "; own end",
    },
    "machine/Model X.json": {"name": "Model X", "default_bed_type": "Textured PEI Plate"},
    "process/Standard.json": {
        "name": "Standard",
        "instantiation": "true",
        "compatible_printers": ["Printer 0.4"],
    },
    "process/Wide.json": {
        "name": "Wide",
        "instantiation": "true",
        "compatible_printers": ["Printer 0.8"],
    },
    "filament/PLA Basic.json": {
        "name": "PLA Basic",
        "instantiation": "true",
        "compatible_printers": ["Printer 0.4"],
    },
    # Bambu Studio writes a slash in a preset's name as a space in its file name.
    "filament/Support PA PET @base.json": {"name": "Support PA/PET @base", "filament_type": "PA"},
    "filament/Support PA PET.json": {
        "name": "Support PA/PET",
        "inherits": "Support PA/PET @base",
        "instantiation": "true",
    },
}

# Stands in for Bambu Studio. It writes what it was given as the sliced file, and fails
# for the model bad.stl. It needs two plates for many.stl.
FAKE_STUDIO = """
import json, os, stat, sys
from pathlib import Path
args = sys.argv[1:]
outdir = Path(args[args.index("--outputdir") + 1])
machine, process = map(Path, args[args.index("--load-settings") + 1].split(";"))
if args[-1].endswith("bad.stl"):
    result = {"return_code": -100, "error_string": "The model has no volume."}
else:
    result = {"return_code": 0, "sliced_plates": [{"warning_message": "thin walls"}]}
    shares_stdin = stat.S_ISFIFO(os.fstat(0).st_mode)
    given = {"machine": machine, "process": process}
    presets = {kind: json.loads(path.read_text()) for kind, path in given.items()}
    sliced = {"args": args, **presets, "pipe": shares_stdin}
    (outdir / args[args.index("--export-3mf") + 1]).write_text(json.dumps(sliced))
    for plate in range(1, 3 if args[-1].endswith("many.stl") else 2):
        (outdir / f"plate_{plate}.gcode").write_text("G28")
(outdir / "result.json").write_text(json.dumps(result))
"""


@pytest.fixture
def studio_app(tmp_path: Path) -> Path:
    """
    A directory that holds a fake Bambu Studio and a few presets.
    """
    app = tmp_path / "Studio.app"
    profiles = app / "profiles" / "BBL"
    index: dict[str, list[dict[str, object]]] = {}
    for name, preset in PRESETS.items():
        path = profiles / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(preset), encoding="utf-8")
        kind = "machine_model" if "default_bed_type" in preset else name.split("/")[0]
        index.setdefault(f"{kind}_list", []).append({"name": preset["name"], "sub_path": name})
    profiles.with_suffix(".json").write_text(json.dumps(index), encoding="utf-8")
    fake_program(app / "studio", FAKE_STUDIO)
    return app


def settings_for(
    studio_app: Path, *, filament: str | None = "PLA Basic", **chosen: str
) -> StudioSlicer:
    """
    The fake Bambu Studio with the user's saved presets beside it.
    """
    return StudioSlicer(
        program_file(studio_app / "studio"),
        studio_app / "profiles",
        studio_app.parent / "saved",
        PresetChoice(filament=filament, **chosen),
    )


def resolve(slicer: StudioSlicer) -> Presets:
    return presets.resolve(slicer.library(), slicer.choice)


@pytest.fixture
def saved(studio_app: Path) -> Path:
    """
    The directory of presets saved in Bambu Studio, with one process preset in an
    account's directory, as Bambu Studio writes it.
    """
    directory = studio_app.parent / "saved"
    preset = directory / "1234" / "process" / "Standard thick.json"
    preset.parent.mkdir(parents=True)
    thick = {"name": "Standard thick", "from": "User", "inherits": "Standard", "wall_loops": "4"}
    preset.write_text(json.dumps(thick), encoding="utf-8")
    preset.with_suffix(".info").write_text("sync_info = \n", encoding="utf-8")
    return directory


def test_flatten_prefers_own_keys_then_templates_then_parents(studio_app: Path) -> None:
    merged = settings_for(studio_app).library().flatten("machine", "Printer 0.4")
    assert merged["machine_start_gcode"] == "; printer start"
    assert merged["machine_end_gcode"] == "; own end"
    assert merged["nozzle_diameter"] == ["0.4"]
    assert merged["name"] == "Printer 0.4"
    assert "setting_id" not in merged
    assert "include" not in merged
    assert merged["inherits"] == ""


def test_preset_names_lists_only_selectable_presets(studio_app: Path) -> None:
    assert settings_for(studio_app).library().names("machine") == ["Printer 0.4"]


def test_a_preset_is_found_by_its_name_when_its_file_is_named_otherwise(studio_app: Path) -> None:
    library = settings_for(studio_app).library()
    assert library.names("filament") == ["PLA Basic", "Support PA/PET"]
    assert library.flatten("filament", "Support PA/PET")["filament_type"] == "PA"
    with pytest.raises(PrinterError, match="no filament preset named 'Support PA PET'"):
        library.flatten("filament", "Support PA PET")


def test_resolve_takes_defaults_from_the_printer_preset(studio_app: Path) -> None:
    presets = resolve(settings_for(studio_app, machine="Printer 0.4"))
    assert presets.name("process") == "Standard"
    assert presets.bed_type == "Textured PEI Plate"


def test_the_printer_presets_filament_is_not_taken_for_the_loaded_one(studio_app: Path) -> None:
    with pytest.raises(PrinterError, match="no filament preset: find out") as e:
        resolve(settings_for(studio_app, filament=None, machine="Printer 0.4"))
    # An agent would take a preset the message names for the one to use.
    assert "PLA" not in str(e.value)


def test_resolve_refuses_what_does_not_fit(studio_app: Path) -> None:
    with pytest.raises(PrinterError, match="no printer preset"):
        resolve(settings_for(studio_app))
    with pytest.raises(PrinterError, match="preset 'Wide' is not for"):
        resolve(settings_for(studio_app, machine="Printer 0.4", process="Wide"))
    with pytest.raises(PrinterError, match="no machine preset named"):
        resolve(settings_for(studio_app, machine="Printer 0.6"))


def test_slice_model_passes_merged_presets_and_the_build_plate(
    studio_app: Path, tmp_path: Path
) -> None:
    model = tmp_path / "cube.stl"
    model.write_text("solid cube\nendsolid cube\n", encoding="utf-8")
    output = tmp_path / "cube.gcode.3mf"
    settings = settings_for(studio_app, machine="Printer 0.4", bed_type="Cool Plate")
    report = settings.slice(model, output)
    assert report.warnings == ("thin walls",)
    sliced = json.loads(output.read_text("utf-8"))
    assert sliced["machine"]["machine_start_gcode"] == "; printer start"
    args = sliced["args"]
    assert args[args.index("--curr-bed-type") + 1] == "Cool Plate"
    assert "--min-save" in args
    assert args[-1] == str(model.resolve())


def test_a_model_that_takes_more_than_one_plate_gets_a_warning(
    studio_app: Path, tmp_path: Path
) -> None:
    model = tmp_path / "many.stl"
    model.write_text("solid cube\nendsolid cube\n", encoding="utf-8")
    slicer = settings_for(studio_app, machine="Printer 0.4")
    plates, own = slicer.slice(model, tmp_path / "many.gcode.3mf").warnings
    assert plates.startswith("the model takes 2 plates")
    assert own == "thin walls"


def test_bambu_studio_does_not_share_the_stdin_of_the_process_that_runs_it(
    studio_app: Path, tmp_path: Path
) -> None:
    model = tmp_path / "cube.stl"
    model.write_text("solid cube\nendsolid cube\n", encoding="utf-8")
    output = tmp_path / "cube.gcode.3mf"
    # This process reads from a pipe while it slices, as `culm mcp` does.
    read_end, write_end = os.pipe()
    saved = os.dup(0)
    os.dup2(read_end, 0)
    try:
        settings_for(studio_app, machine="Printer 0.4").slice(model, output)
    finally:
        os.dup2(saved, 0)
        for descriptor in (saved, read_end, write_end):
            os.close(descriptor)
    assert json.loads(output.read_text("utf-8"))["pipe"] is False


def test_slice_model_reports_a_failed_slice(studio_app: Path, tmp_path: Path) -> None:
    model = tmp_path / "bad.stl"
    model.write_text("solid\nendsolid\n", encoding="utf-8")
    settings = settings_for(studio_app, machine="Printer 0.4")
    with pytest.raises(PrinterError, match="The model has no volume"):
        settings.slice(model, tmp_path / "bad.gcode.3mf")
    assert not (tmp_path / "bad.gcode.3mf").exists()
    with pytest.raises(PrinterError, match="no model file"):
        settings.slice(tmp_path / "absent.stl", tmp_path / "out.gcode.3mf")


def test_slice_model_refuses_an_output_that_is_the_model_or_a_directory(
    studio_app: Path, tmp_path: Path
) -> None:
    model = tmp_path / "cube.3mf"
    model.write_text("the model", encoding="utf-8")
    settings = settings_for(studio_app, machine="Printer 0.4")
    with pytest.raises(PrinterError, match="is the model"):
        settings.slice(model, tmp_path / "." / "cube.3mf")
    with pytest.raises(PrinterError, match="is a directory"):
        settings.slice(model, tmp_path)
    assert sorted(path.name for path in tmp_path.iterdir()) == ["Studio.app", "cube.3mf"]
    assert model.read_text("utf-8") == "the model"


def test_a_preset_saved_in_bambu_studio_is_found_by_name_and_merged_with_its_parent(
    studio_app: Path, saved: Path
) -> None:
    library = settings_for(studio_app).library()
    assert library.names("process") == ["Standard", "Wide", "Standard thick"]
    assert library.names("process", saved=False) == ["Standard", "Wide"]
    presets = resolve(settings_for(studio_app, machine="Printer 0.4", process="Standard thick"))
    process = presets.merged["process"]
    assert (process["name"], process["wall_loops"]) == ("Standard thick", "4")
    assert process["compatible_printers"] == ["Printer 0.4"]
    assert process["inherits"] == ""
    assert presets.changes == {"process": {"wall_loops": "4"}}


def test_a_preset_file_is_named_by_its_path_and_takes_its_name_from_the_file(
    studio_app: Path, saved: Path, tmp_path: Path
) -> None:
    draft = tmp_path / "draft.json"
    draft.write_text(json.dumps({"inherits": "Standard thick", "layer_height": "0.28"}), "utf-8")
    presets = resolve(settings_for(studio_app, machine="Printer 0.4", process=str(draft)))
    process = presets.merged["process"]
    assert (presets.name("process"), process["layer_height"]) == ("draft", "0.28")
    # Through the saved preset it inherits, down to the shipped one.
    assert (process["wall_loops"], process["compatible_printers"]) == ("4", ["Printer 0.4"])
    assert presets.changes == {"process": {"layer_height": "0.28"}}
    shipped = resolve(settings_for(studio_app, machine="Printer 0.4"))
    assert shipped.changes == {}


def test_a_custom_preset_that_cannot_be_used_is_refused(
    studio_app: Path, saved: Path, tmp_path: Path
) -> None:
    def process(name: str) -> StudioSlicer:
        return settings_for(studio_app, machine="Printer 0.4", process=name)

    with pytest.raises(PrinterError, match="no preset file at"):
        resolve(process(str(tmp_path / "absent.json")))
    orphan = tmp_path / "orphan.json"
    orphan.write_text(json.dumps({"inherits": "No Such Preset"}), "utf-8")
    with pytest.raises(PrinterError, match="no process preset named 'No Such Preset'"):
        resolve(process(str(orphan)))
    wide = tmp_path / "wide.json"
    wide.write_text(json.dumps({"inherits": "Wide", "wall_loops": "3"}), "utf-8")
    with pytest.raises(PrinterError, match=r"the process preset 'wide' is not for 'Printer 0\.4'"):
        resolve(process(str(wide)))
    broken = tmp_path / "broken.json"
    for content in (b"[1, 2", json.dumps({"inherits": "Standard"}).encode("utf-16")):
        broken.write_bytes(content)
        with pytest.raises(PrinterError, match="cannot read the preset"):
            resolve(process(str(broken)))


def test_a_filament_the_user_made_is_found_with_its_parent_in_the_base_directory(
    studio_app: Path, saved: Path
) -> None:
    printers = {"compatible_printers": ["Printer 0.4"]}
    made = {
        "base/My PETG @base": {"inherits": "", "filament_type": ["PETG"], **printers},
        "My PETG": {"inherits": "My PETG @base", **printers},
    }
    directory = next(saved.glob("*")) / "filament"
    (directory / "base").mkdir(parents=True)
    for name, preset in made.items():
        text = json.dumps({"name": Path(name).name, **preset})
        (directory / f"{name}.json").write_text(text, encoding="utf-8")
    # Not UTF-8, as Windows PowerShell writes a file.
    (directory / "other.json").write_bytes(json.dumps({"name": "other"}).encode("utf-16"))
    slicer = settings_for(studio_app, machine="Printer 0.4", filament="My PETG")
    assert slicer.presets("filament", "Printer 0.4").saved == {"My PETG", "My PETG @base"}
    assert resolve(slicer).merged["filament"]["filament_type"] == ["PETG"]


def test_a_slice_with_a_custom_preset_hands_bambu_studio_the_merged_file(
    studio_app: Path, saved: Path, tmp_path: Path
) -> None:
    model = tmp_path / "cube.stl"
    model.write_text("solid cube\nendsolid cube\n", encoding="utf-8")
    output = tmp_path / "cube.gcode.3mf"
    slicer = settings_for(studio_app, machine="Printer 0.4", process="Standard thick")
    report = slicer.slice(model, output)
    given = json.loads(output.read_text("utf-8"))["process"]
    assert report.presets.changes == {"process": {"wall_loops": "4"}}
    assert (given["name"], given["wall_loops"], given["inherits"]) == ("Standard thick", "4", "")
    assert given["compatible_printers"] == ["Printer 0.4"]
