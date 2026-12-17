+++
id = "ffmpeg-rejects-printer-certificate"
topic = "ffmpeg rejects a Bambu printer's certificate, also with Bambu's CA file"
confidence = "high"
assessed = "2026-12-17"
judged = "9ce653bc06f50e74"
recheck = "With CULM_HOST set to the printer, run the stem command. A later ffmpeg or OpenSSL may behave differently."

[[stem]]
provenance = "command"
run = '.venv/bin/python tools/camera_probe.py "$CULM_HOST" | grep -E "^python|^ffprobe"'
output = '''
python, SSLContext(PROTOCOL_TLS_CLIENT) with the CA file: verified, TLSv1.2
ffprobe version 9.0.2
ffprobe, default options: rejected: [tls] error:0A000086:SSL routines::certificate verify failed; rtsps://bblp:<code>@<host>:322/streaming/live/1: Input/output error
ffprobe, -ca_file: rejected: [tls] error:0A000086:SSL routines::certificate verify failed; rtsps://bblp:<code>@<host>:322/streaming/live/1: Input/output error
ffprobe, -ca_file -verifyhost <serial>: rejected: [tls] error:0A000086:SSL routines::certificate verify failed; rtsps://bblp:<code>@<host>:322/streaming/live/1: Input/output error
ffprobe, -tls_verify 0: stream: h264,High,1680,1080,30/1
'''
observed = "2026-12-17"
expires = "2027-01-16"
+++

ffmpeg 9.0.2 refuses the TLS connection to an H2S's camera port with 'certificate verify
failed': with its default options, with -ca_file naming the CA file that Bambu Studio
installs, and with that file plus -verifyhost naming the certificate's common name. It
reads the stream with -tls_verify 0. Python verifies the same chain against the same CA
file on that port.

High: run in this session with Homebrew's ffmpeg 9.0.2, which links OpenSSL 4. 'openssl
s_client -CAfile' from OpenSSL 4.1.0 also verified the chain, and rejected it only with
-x509_strict ('CA cert does not include key usage extension'). Which check inside ffmpeg
fails was not established: its TLS alert was bad_certificate with the CA file and
unknown_ca without it. ffmpeg's certificate check defaults to on in this version; older
versions were not run.
