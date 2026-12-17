"""
What every connection to a printer needs: its TLS context, serial number and access code.
"""

from __future__ import annotations

import socket
import ssl
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

MQTT_PORT = 8883
# The user name on the printer's MQTT broker and its FTPS server.
USERNAME = "bblp"
DEFAULT_ACCESS_CODE_FILE = Path("~/.config/culm/access_code")
# Bambu Studio's copy of the CA certificates that sign printer certificates:
# epistem/python-context-for-printer-certificate.md
DEFAULT_CA_FILE = Path("/Applications/BambuStudio.app/Contents/Resources/cert/printer.cer")
DEFAULT_TIMEOUT_S = 15.0


class PrinterError(Exception):
    """
    A failure to report to the user as one line, without a traceback.
    """


def build_tls_context(ca_file: Path) -> ssl.SSLContext:
    """
    TLS context that verifies the printer's certificate chain against `ca_file`.

    Name checking is off: the certificate names the printer's serial number in its common
    name, which Python's name check does not match. `read_serial` returns that name for
    the caller to compare.
    """
    # ssl.create_default_context() rejects Bambu's CA:
    # epistem/python-context-for-printer-certificate.md
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    # epistem/printer-certificate-name-unmatched.md
    context.check_hostname = False
    try:
        context.load_verify_locations(cafile=ca_file)
    except (OSError, ssl.SSLError) as e:
        raise PrinterError(f"cannot load CA certificates from {ca_file}: {e}") from e
    return context


def common_name(cert: Mapping[str, object] | None) -> str:
    """
    Common name of a certificate in the form `ssl.SSLSocket.getpeercert()` returns.
    """
    subject = cert.get("subject") if cert else None
    for rdn in subject if isinstance(subject, tuple) else ():
        for attribute in rdn if isinstance(rdn, tuple) else ():
            match attribute:
                case ("commonName", str(name)):
                    return name
    raise PrinterError("the printer's certificate has no common name")


def read_serial(host: str, context: ssl.SSLContext, timeout_s: float) -> str:
    """
    Serial number of the printer at `host`, from its verified certificate.

    Sends nothing but the TLS handshake, so it needs no access code.
    """
    try:
        with (
            socket.create_connection((host, MQTT_PORT), timeout=timeout_s) as raw,
            context.wrap_socket(raw) as tls,
        ):
            return common_name(tls.getpeercert())
    except ssl.SSLCertVerificationError as e:
        raise PrinterError(f"{host} did not present a certificate signed by Bambu's CA: {e}") from e
    except (OSError, UnicodeError) as e:
        # UnicodeError: a name that cannot be a host name, such as one with an empty label.
        raise PrinterError(f"cannot reach {host}:{MQTT_PORT}: {e}") from e


def read_access_code(path: Path) -> str:
    """
    Access code from `path`, without surrounding whitespace.
    """
    try:
        code = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError as e:
        raise PrinterError(f"no access code file at {path}") from e
    except OSError as e:
        raise PrinterError(f"cannot read {path}: {e}") from e
    if not code:
        raise PrinterError(f"{path} is empty")
    return code
