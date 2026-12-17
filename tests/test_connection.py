"""Tests for reading a certificate's name and the access code file."""

from pathlib import Path

import pytest

from bambu_tools import connection


def test_common_name_reads_the_subject() -> None:
    cert = {
        "subject": ((("countryName", "CN"),), (("commonName", "01P00A000000001"),)),
        "issuer": ((("commonName", "BBL CA"),),),
    }
    assert connection.common_name(cert) == "01P00A000000001"


@pytest.mark.parametrize("cert", [None, {}, {"subject": ((("countryName", "CN"),),)}])
def test_common_name_missing_is_an_error(cert: dict[str, object] | None) -> None:
    with pytest.raises(connection.PrinterError, match="no common name"):
        connection.common_name(cert)


def test_access_code_is_stripped(tmp_path: Path) -> None:
    path = tmp_path / "access_code"
    path.write_text("  12345678\n", encoding="utf-8")
    assert connection.read_access_code(path) == "12345678"


def test_access_code_file_missing_or_empty_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(connection.PrinterError, match="no access code file"):
        connection.read_access_code(tmp_path / "absent")
    empty = tmp_path / "empty"
    empty.write_text("\n", encoding="utf-8")
    with pytest.raises(connection.PrinterError, match="is empty"):
        connection.read_access_code(empty)
