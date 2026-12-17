+++
id = "h2s-camera-stream"
topic = "The H2S camera stream: RTSP over TLS on port 322, H.264 at 1680x1080"
confidence = "high"
assessed = "2026-12-17"
judged = "732cad52249cba6e"
recheck = "With CULM_HOST set to the printer, run the stem commands, then .venv/bin/culm snapshot."

[[stem]]
provenance = "command"
run = '.venv/bin/python tools/camera_probe.py "$CULM_HOST" | grep -E "tls_verify 0|^DESCRIBE"'
output = '''
ffprobe, -tls_verify 0: stream: h264,High,1680,1080,30/1
DESCRIBE rtsps://<host>:322/streaming/live/1: RTSP/1.0 401 Unauthorized; WWW-Authenticate: Digest realm="LIVE555 Streaming Media"
'''
observed = "2026-12-17"
expires = "2027-01-16"

[[stem]]
provenance = "command"
run = '.venv/bin/culm-status "$CULM_HOST" --json | jq -r ".status.ipcam.rtsp_url" | sed "s/$CULM_HOST/<host>/"'
output = '''
rtsps://<host>:322/streaming/live/1
'''
observed = "2026-12-17"
expires = "2027-01-16"

[[stem]]
provenance = "measurement"
instrument = "time.monotonic() around Camera.snapshot on the Mac, over Wi-Fi"
method = "3 snapshots in a row, 2 JPEG and 1 PNG"
value = "1.1 to 1.3 s each"
uncertainty = "0.1 s"
samples = 3
by = "agent"
observed = "2026-12-16"
+++

An H2S in LAN Only mode with LAN Only Liveview on serves its camera as an RTSP stream
over TLS on port 322 at the path /streaming/live/1, and names that address in
ipcam.rtsp_url of its status report. The stream is H.264 High, 1680x1080, 30 frames a
second. The server asks for Digest authentication and accepts the user bblp with the LAN
access code.

High: read in this session on firmware 01.02.00.00 with the printer idle. culm snapshot
saved frames that show the chamber and the build plate. A wrong access code got '401
Unauthorized', another path '404 Not Found'. Not checked: the stream during a print, the
value of rtsp_url with LAN Only Liveview off, and the stream with the chamber light off.
