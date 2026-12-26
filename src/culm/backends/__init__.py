"""
The printer backends, by the name that a printer's `backend` key in the config selects.

A backend is a `Printer` subclass with its `Link`: `culm.backends.base` says what each
has to offer. Adding one here makes it a choice of `culm add-printer --backend`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from culm.backends.bambu.printer import BambuPrinter
from culm.backends.klipper.printer import KlipperPrinter
from culm.backends.prusalink.printer import PrusaLinkPrinter
from culm.backends.rrf.printer import RrfPrinter

if TYPE_CHECKING:
    from culm.backends.base import Printer

BACKENDS: dict[str, type[Printer]] = {
    backend.backend: backend
    for backend in (BambuPrinter, KlipperPrinter, RrfPrinter, PrusaLinkPrinter)
}
