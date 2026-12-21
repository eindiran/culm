+++
id = "printer-certificate-name-unmatched"
topic = "A Bambu printer's certificate name and Python's name check"
confidence = "high"
assessed = "2026-12-21"
judged = "ad17f1ac6cfa8bf1"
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

[[stem]]
provenance = "command"
run = 'timeout 8 openssl s_client -connect "$CULM_HOST":8883 </dev/null 2>/dev/null | openssl x509 -noout -issuer -subject -dates | sed -E "s/(CN ?= ?)[0-9A-Za-z]{10,}/\1<serial>/g"'
output = '''
issuer=C=CN, O=BBL Technologies Co., Ltd, CN=BBL CA
subject=CN=<serial>
notBefore=Jan 31 13:47:19 2026 GMT
notAfter=Jan 29 13:47:19 2036 GMT
'''
observed = "2026-12-16"
expires = "2027-01-15"
+++

The certificate a printer presents on port 8883 has no subjectAltName and a 15-character
subject common name. Python's name check rejects a handshake whose server_hostname is
that common name, with 'Hostname mismatch'. A client therefore turns the name check off,
verifies the chain, and compares the common name itself. [OpenBambuAPI's TLS
notes](https://github.com/Doridian/OpenBambuAPI/blob/main/tls.md) give the common name
as the printer's serial number. An H2S presents the same certificate on 8883 and on 322,
issued by BBL CA (O=BBL Technologies Co., Ltd) and valid from 2026-01-31 to 2036-01-29.

High: the handshake results were run against an H2S in this session, and an H2S
publishes its reports on the topic built from the common name
(h2s-answers-mqtt-status-requests). The issuer and the dates were read with openssl on
2026-12-16 on both ports, and the stem holds the output for 8883.
