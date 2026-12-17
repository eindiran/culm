"""
Tests for reading the settings file.
"""

from pathlib import Path

import pytest

from culm.config import Config, load_config
from culm.connection import PrinterError
from culm.job import Limits


def test_a_missing_file_gives_the_defaults(tmp_path: Path) -> None:
    assert load_config(tmp_path / "absent.toml") == Config()
    assert Config().limits == Limits(max_print_minutes=None, max_filament_grams=None)


def test_keys_are_read(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        'host = "printer.test"\naccess_code_file = "/tmp/code"\n'
        "[limits]\nmax_print_minutes = 360\nmax_filament_grams = 250.5\n",
        encoding="utf-8",
    )
    config = load_config(path)
    assert config.host == "printer.test"
    assert config.access_code_file == Path("/tmp/code")
    assert config.limits == Limits(max_print_minutes=360.0, max_filament_grams=250.5)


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
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(PrinterError):
        load_config(path)


def test_watcher_keys_are_read_and_the_rest_keep_their_defaults(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        '[watcher]\ndata_dir = "/data"\nphoto = false\nntfy_topic_file = "/config/topic"\n',
        encoding="utf-8",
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
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(PrinterError, match=named):
        load_config(path)
