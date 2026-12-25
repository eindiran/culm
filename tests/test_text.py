"""
Tests for the encodings of the settings files and of a command's output.
"""

import io
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from culm import cli
from culm.backends.bambu.connection import read_access_code
from culm.backends.klipper.moonraker import read_api_key
from culm.config import load_config
from culm.errors import PrinterError
from culm.notify import NotifyError, read_topic

BYTE_ORDER_MARK = b"\xef\xbb\xbf"
# Each reader of a one-line settings file, with a value it accepts.
READERS: dict[str, tuple[Callable[[Path], str | None], str]] = {
    "access code": (read_access_code, "12345678"),
    "API key": (read_api_key, "0123456789abcdef"),
    "ntfy topic": (read_topic, "printer-topic"),
}


@pytest.mark.parametrize("name", READERS)
def test_a_settings_file_that_starts_with_a_byte_order_mark_is_read(
    name: str, tmp_path: Path
) -> None:
    reader, value = READERS[name]
    path = tmp_path / "setting"
    path.write_bytes(BYTE_ORDER_MARK + value.encode() + b"\r\n")
    assert reader(path) == value


@pytest.mark.parametrize("name", READERS)
def test_a_settings_file_in_utf16_is_reported_as_not_utf8(name: str, tmp_path: Path) -> None:
    reader, value = READERS[name]
    path = tmp_path / "setting"
    # What `>` writes in Windows PowerShell.
    path.write_text(f"{value}\r\n", encoding="utf-16")
    with pytest.raises((PrinterError, NotifyError), match="is not UTF-8 text"):
        reader(path)


def test_a_config_is_read_with_a_byte_order_mark_and_refused_in_utf16(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_bytes(BYTE_ORDER_MARK + b'host = "printer.test"\r\n')
    assert load_config(path).entry().host == "printer.test"
    path.write_text('host = "printer.test"\r\n', encoding="utf-16")
    with pytest.raises(PrinterError, match="is not UTF-8 text"):
        load_config(path)


def test_output_is_utf8_where_the_locale_has_another_encoding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = "\u30d7\u30ea\u30f3\u30bf.test"
    config = tmp_path / "config.toml"
    config.write_text(f'[printers.h2s]\nbackend = "bambu"\nhost = "{host}"\n', encoding="utf-8")
    printed = io.BytesIO()
    # The encoding of a pipe on Windows before Python 3.15, which has no such letters.
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(printed, encoding="cp1252"))
    assert cli.main(["printers", f"--config={config}"]) == 0
    sys.stdout.flush()
    assert host in printed.getvalue().decode("utf-8")
