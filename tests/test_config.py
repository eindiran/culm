"""
Tests for reading the settings file, choosing a printer from it and adding one to it.
"""

from pathlib import Path

import pytest

from culm import cli
from culm.backends.bambu.printer import BambuPrinter
from culm.backends.base import Limits
from culm.backends.klipper.printer import KlipperPrinter
from culm.config import Config, PrinterEntry, add_printer, load_config
from culm.errors import PrinterError

TWO_PRINTERS = """\
[printers.h2s]
backend = "bambu"
host = "h2s.test"
ca_file = "/certs/printer.cer"

[printers.voron]
backend = "klipper"
host = "voron.test"
port = 7130
https = true
api_key_file = "~/key"
"""


def written(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_a_missing_file_gives_the_defaults_and_a_bambu_printer_without_an_address(
    tmp_path: Path,
) -> None:
    config = load_config(tmp_path / "absent.toml")
    assert config == Config()
    assert config.limits == Limits(max_print_minutes=None, max_filament_grams=None)
    assert config.entry() == PrinterEntry("main", "bambu", None)


def test_the_top_level_keys_describe_a_bambu_printer_named_main(tmp_path: Path) -> None:
    path = written(
        tmp_path,
        'host = "printer.test"\naccess_code_file = "/tmp/code"\n'
        "[limits]\nmax_print_minutes = 360\nmax_filament_grams = 250.5\n",
    )
    config = load_config(path)
    assert config.entry() == PrinterEntry(
        "main", "bambu", "printer.test", {"access_code_file": Path("/tmp/code")}
    )
    assert config.limits == Limits(max_print_minutes=360.0, max_filament_grams=250.5)
    printer = config.entry().open("printer.test", 5.0)
    assert printer == BambuPrinter("main", "printer.test", 5.0, access_code_file=Path("/tmp/code"))


def test_a_printers_table_names_its_backend_and_that_backends_keys(tmp_path: Path) -> None:
    config = load_config(written(tmp_path, TWO_PRINTERS))
    assert list(config.printers) == ["h2s", "voron"]
    assert config.entry("voron").open("voron.test", 15.0) == KlipperPrinter(
        "voron", "voron.test", 15.0, port=7130, https=True, api_key_file=Path("~/key")
    )
    assert config.entry("h2s").options == {"ca_file": Path("/certs/printer.cer")}


@pytest.mark.parametrize(
    ("text", "chosen"),
    [
        ('default_printer = "voron"\n' + TWO_PRINTERS, "voron"),
        ('host = "main.test"\n' + TWO_PRINTERS, "main"),
        ('default_printer = "h2s"\nhost = "main.test"\n' + TWO_PRINTERS, "h2s"),
        (TWO_PRINTERS.split("\n\n")[1], "voron"),
    ],
)
def test_a_command_acts_on_the_default_then_on_main_then_on_the_only_printer(
    tmp_path: Path, text: str, chosen: str
) -> None:
    assert load_config(written(tmp_path, text)).entry().name == chosen


def test_several_printers_and_no_default_need_a_name(tmp_path: Path) -> None:
    config = load_config(written(tmp_path, TWO_PRINTERS))
    with pytest.raises(PrinterError, match="has the printers h2s, voron: pass --printer"):
        config.entry()
    with pytest.raises(PrinterError, match="no printer named mk4: the config has h2s, voron"):
        config.entry("mk4")


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ('[printers.a]\nhost = "a.test"\n', r"printers\.a\.backend must be one of bambu, klipper"),
        ('[printers.a]\nbackend = "marlin"\nhost = "a.test"\n', "must be one of bambu, klipper"),
        ('[printers.a]\nbackend = "klipper"\n', r"printers\.a\.host must be the printer's address"),
        (
            '[printers.a]\nbackend = "klipper"\nhost = "a.test"\naccess_code_file = "x"\n',
            "unknown key access_code_file: the keys of a klipper printer are backend, host, port,",
        ),
        (
            '[printers.a]\nbackend = "klipper"\nhost = "a.test"\nport = "7125"\n',
            r"printers\.a\.port must be a whole number",
        ),
        (
            '[printers.a]\nbackend = "klipper"\nhost = "a.test"\nport = 70000\n',
            r"printers\.a\.port must be from 1 to 65535",
        ),
        (
            '[printers.a]\nbackend = "klipper"\nhost = "a.test"\nhttps = "yes"\n',
            r"printers\.a\.https must be true or false",
        ),
        ('[printers."a b"]\nbackend = "bambu"\nhost = "a.test"\n', "a printer's name is letters"),
        (
            'host = "x.test"\n[printers.main]\nbackend = "bambu"\nhost = "a.test"\n',
            "both describe the printer main",
        ),
        ('default_printer = "b"\n' + TWO_PRINTERS, "default_printer names no printer"),
        ("printers = 5\n", "printers must be a table of printers"),
    ],
)
def test_a_printer_that_is_not_described_whole_is_an_error(
    tmp_path: Path, text: str, named: str
) -> None:
    with pytest.raises(PrinterError, match=named):
        load_config(written(tmp_path, text))


@pytest.mark.parametrize(
    "text",
    [
        "host = 5\n",
        "[limits]\nmax_print_minutes = 0\n",
        "[limits]\nmax_filament_grams = true\n",
        "= broken",
    ],
)
def test_a_bad_file_is_an_error(tmp_path: Path, text: str) -> None:
    with pytest.raises(PrinterError):
        load_config(written(tmp_path, text))


def test_watcher_keys_are_read_and_the_rest_keep_their_defaults(tmp_path: Path) -> None:
    path = written(
        tmp_path,
        '[watcher]\ndata_dir = "/data"\nphoto = false\nntfy_topic_file = "/config/topic"\n',
    )
    watcher = load_config(path).watcher
    assert (watcher.data_dir, watcher.photo) == (Path("/data"), False)
    assert watcher.ntfy_topic_file == Path("/config/topic")
    assert watcher.ntfy_server == "https://ntfy.sh"
    path.write_text('[watcher]\nphoto = "yes"\n', encoding="utf-8")
    with pytest.raises(PrinterError, match=r"watcher\.photo must be true or false"):
        load_config(path)


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("[limits]\nmax_print_minute = 30\n", r"limits\.max_print_minute: the keys are max_print_"),
        ("hostname = 'printer.test'\n", "unknown key hostname: the keys are host, "),
        ("[limit]\nmax_print_minutes = 30\n", "unknown key limit: "),
    ],
)
def test_a_key_the_file_format_does_not_have_is_an_error(
    tmp_path: Path, text: str, named: str
) -> None:
    with pytest.raises(PrinterError, match=named):
        load_config(written(tmp_path, text))


def test_a_printer_is_added_after_what_the_file_holds_which_stays_as_it_is(
    tmp_path: Path,
) -> None:
    before = (
        '# The H2S in the hall.\nhost = "192.0.2.15"   # reserved\n\n'
        "[limits]\nmax_print_minutes = 360"
    )
    path = written(tmp_path, before)
    entry = PrinterEntry("voron", "klipper", "voron.test", {"port": 7130, "https": True})
    add_printer(path, entry)
    assert path.read_text(encoding="utf-8") == (
        f"{before}\n\n"
        '[printers.voron]\nbackend = "klipper"\nhost = "voron.test"\nport = 7130\nhttps = true\n'
    )
    config = load_config(path)
    assert (config.printers["voron"], config.entry().name) == (entry, "main")
    assert config.limits.max_print_minutes == 360
    with pytest.raises(PrinterError, match="already has a printer named voron"):
        add_printer(path, entry)
    with pytest.raises(PrinterError, match="already has a printer named main"):
        add_printer(path, PrinterEntry("main", "bambu", "other.test"))


def test_a_printer_is_added_to_a_file_that_does_not_exist_yet(tmp_path: Path) -> None:
    path = tmp_path / "culm" / "config.toml"
    entry = PrinterEntry("h2s", "bambu", "h2s.test", {"ca_file": Path('/certs/"quoted".cer')})
    add_printer(path, entry)
    assert load_config(path).entry() == entry


def test_the_added_printer_becomes_the_default_when_asked(tmp_path: Path) -> None:
    path = written(tmp_path, '# Mine.\ndefault_printer = "h2s"\n\n' + TWO_PRINTERS)
    add_printer(path, PrinterEntry("mk4", "klipper", "mk4.test"), make_default=True)
    text = path.read_text(encoding="utf-8")
    assert text.startswith('default_printer = "mk4"\n# Mine.\n\n[printers.h2s]\n')
    assert load_config(path).entry().name == "mk4"


def test_a_file_that_cannot_be_read_gets_no_printer(tmp_path: Path) -> None:
    path = written(tmp_path, "[limits]\nmax_print_minute = 30\n")
    with pytest.raises(PrinterError, match="unknown key"):
        add_printer(path, PrinterEntry("voron", "klipper", "voron.test"))
    assert path.read_text(encoding="utf-8") == "[limits]\nmax_print_minute = 30\n"


def test_add_printer_takes_the_backend_and_only_that_backends_options(tmp_path: Path) -> None:
    config = f"--config={tmp_path / 'config.toml'}"
    added = cli.run(
        [
            "add-printer",
            "voron",
            "voron.test",
            "--backend=klipper",
            "--port=7130",
            "--https",
            config,
        ]
    )
    assert added.lines[0] == (
        f"added the klipper printer voron at voron.test to {tmp_path / 'config.toml'}"
    )
    cli.run(["add-printer", "h2s", "h2s.test", "--backend=bambu", "--default", config])
    listed = cli.run(["printers", config])
    assert listed.lines == ["voron  klipper  voron.test", "h2s  bambu  h2s.test  (default)"]
    assert load_config(tmp_path / "config.toml").entry("voron").options == {
        "port": 7130,
        "https": True,
    }
    with pytest.raises(PrinterError, match="--port is not an option of a bambu printer"):
        cli.run(["add-printer", "x1", "x1.test", "--backend=bambu", "--port=1", config])
    with pytest.raises(PrinterError, match="arguments are required: --backend"):
        cli.run(["add-printer", "x1", "x1.test", config])
    with pytest.raises(PrinterError, match="invalid choice: 'marlin'"):
        cli.run(["add-printer", "x1", "x1.test", "--backend=marlin", config])
    assert cli.run(["printers", f"--config={tmp_path / 'none.toml'}"]).lines == [
        f"no printers in {tmp_path / 'none.toml'}"
    ]


def test_the_printer_option_and_the_variable_choose_among_the_printers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = f"--config={written(tmp_path, 'host = "main.test"\n' + TWO_PRINTERS)}"
    opened: list[tuple[str, str]] = []

    def open_printer(entry: PrinterEntry, host: str, _timeout_s: float) -> None:
        opened.append((entry.name, host))
        raise PrinterError("no printer in this test")

    monkeypatch.setattr(cli, "open_printer", open_printer)
    monkeypatch.setenv(cli.HOST_VARIABLE, "from-the-variable.test")
    for options in ([], ["--printer=voron"], ["--printer=h2s", "--host=other.test"]):
        with pytest.raises(PrinterError, match="no printer in this test"):
            cli.run(["status", *options, config])
    monkeypatch.setenv(cli.PRINTER_VARIABLE, "voron")
    with pytest.raises(PrinterError, match="no printer in this test"):
        cli.run(["status", config])
    # The address in the variable is that of the printer the top-level keys describe.
    assert opened == [
        ("main", "from-the-variable.test"),
        ("voron", "voron.test"),
        ("h2s", "other.test"),
        ("voron", "voron.test"),
    ]
