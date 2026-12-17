+++
id = "printer-certificate-name-unmatched"
topic = "A Bambu printer's certificate name and Python's name check"
confidence = "high"
assessed = "2026-12-17"
judged = "7976bd2f27681d09"
recheck = "With CULM_HOST set to a printer's address, run the stem's command."

[[stem]]
provenance = "command"
run = '.venv/bin/python tools/tls_probe.py "$CULM_HOST" | grep -E "^python|subjectAltName|common name"'
output = '''
python: 3.15
subjectAltName: absent
common name: 15 characters
SSLContext(PROTOCOL_TLS_CLIENT), name check against the common name: rejected: Hostname mismatch, certificate is not valid for '<common name>'.
'''
observed = "2026-12-17"
expires = "2027-01-16"

[[stem]]
provenance = "record"
id = "h2s-answers-mqtt-status-requests"
+++

The certificate a printer presents on port 8883 has no subjectAltName and a 15-character
subject common name. Python's name check rejects a handshake whose server_hostname is
that common name, with 'Hostname mismatch'. A client therefore turns the name check off,
verifies the chain, and compares the common name itself. [OpenBambuAPI's TLS
notes](https://github.com/Doridian/OpenBambuAPI/blob/main/tls.md) give the common name
as the printer's serial number.

High: the handshake results were run against an H2S in this session, and an H2S
publishes its reports on the topic built from the common name
(h2s-answers-mqtt-status-requests).
