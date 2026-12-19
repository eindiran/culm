"""
The error every part of `culm` raises for a failure that the user should read.
"""

from __future__ import annotations


class PrinterError(Exception):
    """
    A failure to report to the user as one line, without a traceback.
    """
