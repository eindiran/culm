+++
id = "python-context-for-printer-certificate"
topic = "Python TLS context that verifies a Bambu printer's certificate"
confidence = "high"
assessed = "2026-12-21"
judged = "ef0e08ee020ddf9f"
recheck = "With CULM_HOST set to a printer's address, run the stem's command."

[[stem]]
provenance = "command"
run = '.venv/bin/python tools/tls_probe.py "$CULM_HOST" | grep -E "^python|chain only"'
output = '''
python: 3.15
create_default_context, chain only: rejected: CA cert does not include key usage extension
create_default_context without VERIFY_X509_STRICT, chain only: verified
SSLContext(PROTOCOL_TLS_CLIENT), chain only: verified
'''
observed = "2026-12-17"
expires = "2027-01-16"

[[stem]]
provenance = "command"
run = ".venv/bin/python tools/ftps_probe.py \"$CULM_HOST\" | sed -n '1,2p'"
output = '''
server: 220 (vsFTPd 3.0.5)
tls: TLSv1.2, chain verified
'''
observed = "2026-12-17"
expires = "2027-01-16"
+++

With the CA file that Bambu Studio installs, a context from
ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT) verifies the certificate chain a printer
presents on port 8883. A context from ssl.create_default_context() rejects the same
chain with 'CA cert does not include key usage extension'. It verifies once
VERIFY_X509_STRICT, which create_default_context sets, is cleared from its verify_flags.

High: run against an H2S in this session, with the CA file of Bambu Studio 02.09.01.70
at /Applications/BambuStudio.app/Contents/Resources/cert/printer.cer. The same context
completed a verified handshake on port 990, the FTPS port, on 2026-12-17. Other Python
versions were not run.
