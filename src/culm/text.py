"""
How culm reads its settings files, and the encoding of the output it writes.
"""

from __future__ import annotations

import io
import sys
from typing import TYPE_CHECKING

from culm.errors import PrinterError

if TYPE_CHECKING:
    from pathlib import Path

# UTF-8, without the byte order mark that Windows PowerShell and some editors put first:
# https://learn.microsoft.com/powershell/module/microsoft.powershell.core/about/about_character_encoding
SETTINGS_ENCODING = "utf-8-sig"


def read_secret(path: Path, what: str) -> str:
    """
    The text in `path`, without surrounding whitespace. `what` names it in a message, such
    as `access code`.

    Raises `PrinterError` when the file is missing, empty or cannot be read.
    """
    try:
        secret = path.read_text(encoding=SETTINGS_ENCODING).strip()
    except FileNotFoundError as e:
        raise PrinterError(f"no {what} file at {path}") from e
    except UnicodeError as e:
        raise PrinterError(f"{path} is not UTF-8 text") from e
    except OSError as e:
        raise PrinterError(f"cannot read {path}: {e}") from e
    if not secret:
        raise PrinterError(f"{path} is empty")
    return secret


def write_utf8() -> None:
    """
    Make standard output and standard error UTF-8, as Python 3.15 has them.

    Before 3.15 a pipe on Windows takes the ANSI code page, which cannot encode every job
    or preset name: https://peps.python.org/pep-0686/
    """
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            # Without `errors`, reconfigure() resets it to strict.
            stream.reconfigure(encoding="utf-8", errors=stream.errors)
