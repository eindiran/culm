+++
id = "h2s-ftps-upload-with-usb-drive"
topic = "Uploading to the H2S file server with a USB drive inserted"
confidence = "high"
assessed = "2026-12-17"
judged = "c92deb14660c2ae6"
recheck = "With a USB drive in the printer, CULM_HOST set and the access code file in place, run the stems' commands. Each stores a small file in the root and deletes it."

[[stem]]
provenance = "command"
run = '.venv/bin/python tools/ftps_probe.py "$CULM_HOST" --upload | grep -E "^(upload|stored|delete)"'
output = '''
upload: 226 Transfer complete.
stored: 25 of 25 bytes
delete: 250 Delete operation successful.
'''
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "command"
run = '.venv/bin/python tools/ftps_probe.py "$CULM_HOST" --upload --no-tls-shutdown | grep -E "^(upload|stored|delete)"'
output = '''
upload: failed: 426 Failure reading network stream.
stored: 25 of 25 bytes
delete: 250 Delete operation successful.
'''
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "command"
run = ".venv/bin/culm-status \"$CULM_HOST\" --json | jq -c '{sdcard: .status.sdcard}'"
output = '''
{"sdcard":true}
'''
observed = "2026-12-17"
expires = "2027-01-16"

[[stem]]
provenance = "document"
title = "ha-bambulab pybambu/bambu_client.py"
revision = "80ddbea24057086c0fb99382e1e2279a606fe8d0"
locator = "lines 444-455"
quote = '"""Version of storbinary that skips conn.unwrap() to avoid SSL timeout."""'
observed = "2026-12-16"
url = "https://github.com/greghesp/ha-bambulab/blob/80ddbea24057086c0fb99382e1e2279a606fe8d0/custom_components/bambu_lab/pybambu/bambu_client.py#L444-L455"

[[stem]]
provenance = "measurement"
instrument = "ftplib.storbinary, SIZE and RETR over the printer's FTPS server"
method = "stored a 63189-byte .gcode.3mf from Bambu Studio in the root, then read it back and compared SHA-256 digests"
value = "226 Transfer complete; 63189 bytes on the printer; read-back identical"
uncertainty = "one upload"
samples = 1
by = "agent"
observed = "2026-12-16"
+++

With a USB drive inserted, an H2S on firmware 01.02.00.00 reports sdcard true, and its
FTPS server stores a file in the root directory and deletes it on request. The server
answers 226 Transfer complete when the client ends the data connection with a TLS
shutdown, which Python's ftplib.storbinary does. When the client closes the data
connection without one, as ha-bambulab's storbinary_no_unwrap does, the server answers
426 Failure reading network stream and keeps the file with its full content.

High: tools/ftps_probe.py ran both uploads in this session with a 25-byte file, and a
63189-byte sliced file was then stored with ftplib.storbinary and read back identical.
