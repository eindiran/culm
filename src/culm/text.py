"""
The encodings of the settings files culm reads and of the output it writes.
"""

from __future__ import annotations

import io
import sys

# UTF-8, without the byte order mark that Windows PowerShell and some editors put first:
# https://learn.microsoft.com/powershell/module/microsoft.powershell.core/about/about_character_encoding
SETTINGS_ENCODING = "utf-8-sig"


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
