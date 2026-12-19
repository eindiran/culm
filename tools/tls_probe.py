"""
Probe how Python's TLS stack treats a Bambu printer's certificate.

Prints one line per check and never the certificate's common name, so that the output
can be quoted as evidence. It completes TLS handshakes only and needs no access code.
"""

from __future__ import annotations

import argparse
import socket
import ssl
import sys
from pathlib import Path

from culm.backends.bambu.connection import DEFAULT_CA_FILE, MQTT_PORT, common_name

TIMEOUT_S = 8.0


def handshake(
    host: str, context: ssl.SSLContext, server_hostname: str | None = None
) -> dict[str, object]:
    """
    Complete a handshake and return the peer certificate as `getpeercert()` gives it.
    """
    with (
        socket.create_connection((host, MQTT_PORT), timeout=TIMEOUT_S) as raw,
        context.wrap_socket(raw, server_hostname=server_hostname) as tls,
    ):
        return dict(tls.getpeercert() or {})


def outcome(host: str, context: ssl.SSLContext, server_hostname: str | None = None) -> str:
    """
    One word for a handshake that verified, or the reason it was rejected.
    """
    try:
        handshake(host, context, server_hostname)
    except ssl.SSLCertVerificationError as e:
        return f"rejected: {e.verify_message}"
    return "verified"


def main() -> int:
    """
    Run the checks against the printer named on the command line.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="IP address or hostname of the printer")
    parser.add_argument("--ca-file", type=Path, default=DEFAULT_CA_FILE)
    args = parser.parse_args()

    print(f"python: {sys.version_info.major}.{sys.version_info.minor}")

    default = ssl.create_default_context(cafile=args.ca_file)
    default.check_hostname = False
    print(f"create_default_context, chain only: {outcome(args.host, default)}")

    relaxed = ssl.create_default_context(cafile=args.ca_file)
    relaxed.check_hostname = False
    relaxed.verify_flags &= ~ssl.VERIFY_X509_STRICT
    result = outcome(args.host, relaxed)
    print(f"create_default_context without VERIFY_X509_STRICT, chain only: {result}")

    plain = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    plain.load_verify_locations(cafile=args.ca_file)
    plain.check_hostname = False
    cert = handshake(args.host, plain)
    print("SSLContext(PROTOCOL_TLS_CLIENT), chain only: verified")

    name = common_name(cert)
    print(f"subjectAltName: {'present' if 'subjectAltName' in cert else 'absent'}")
    print(f"common name: {len(name)} characters")

    named = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    named.load_verify_locations(cafile=args.ca_file)
    result = outcome(args.host, named, server_hostname=name).replace(name, "<common name>")
    print(f"SSLContext(PROTOCOL_TLS_CLIENT), name check against the common name: {result}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
