+++
id = "h2s-rtsp-redirects-plain-scheme"
topic = "The H2S redirects an RTSP request whose URL has the rtsp scheme"
confidence = "high"
assessed = "2026-12-17"
judged = "fd45e6240d2ac1bf"
recheck = "With CULM_HOST set to the printer, run the stem command."

[[stem]]
provenance = "command"
run = '.venv/bin/python tools/camera_probe.py "$CULM_HOST" | grep "^OPTIONS"'
output = '''
OPTIONS rtsps://<host>:322/streaming/live/1: RTSP/1.0 200 OK
OPTIONS rtsp://<host>:322/streaming/live/1: RTSP/1.0 301 Moved Permanently; Location: rtsps://<host>/1
OPTIONS rtsps://127.0.0.1:5000/streaming/live/1: RTSP/1.0 200 OK
'''
observed = "2026-12-17"
expires = "2027-01-16"

[[stem]]
provenance = "record"
id = "ffmpeg-rejects-printer-certificate"
+++

On its camera port the H2S answers a request whose URL starts with rtsp:// with '301
Moved Permanently' and 'Location: rtsps://<its address>/1'. It accepts a URL that starts
with rtsps://, whatever host and port the URL names. A client that reaches the printer
through a relay and speaks plain RTSP to the relay therefore gets the redirect, and
ffmpeg follows it to the printer itself.

High: seen in this session. A relay on the loopback address that carried ffmpeg's plain
RTSP connection to the printer over verified TLS failed this way: ffmpeg logged 'Status
301: Redirecting to rtsps://<address>/1', connected to the printer directly and stopped
at its certificate. DESCRIBE gave the same 301 as OPTIONS.
