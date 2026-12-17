+++
id = "h2s-ftps-root-empty-without-usb"
topic = "What the H2S file server shows with no USB drive inserted"
confidence = "high"
assessed = "2026-12-17"
judged = "1c13950fe85c5953"
recheck = "Take the USB drive out of the printer first. With CULM_HOST set to the printer's address and the access code file in place, run the stems' commands. The last one tries to store a small file and deletes it if the server takes it."

[[stem]]
provenance = "command"
run = '.venv/bin/python tools/ftps_probe.py "$CULM_HOST"'
output = '''
server: 220 (vsFTPd 3.0.5)
tls: TLSv1.2, chain verified
login: 230 Login successful.
root: 0 directories, 0 files
present: none (of cache, model, timelapse, ipcam, logger, sdcard, usb)
'''
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "command"
run = ".venv/bin/culm-status \"$CULM_HOST\" --json | jq -c '{sdcard: .status.sdcard}'"
output = '''
{"sdcard":false}
'''
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "command"
run = '.venv/bin/python tools/ftps_probe.py "$CULM_HOST" --upload | grep "^upload"'
output = '''
upload: refused: 553 Could not create file.
'''
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "record"
id = "h2s-ftps-upload-with-usb-drive"
+++

An H2S on firmware 01.02.00.00 serves FTP over implicit TLS on port 990 (vsFTPd 3.0.5,
TLS 1.2). Its certificate verifies against Bambu Studio's CA file, and it accepts a
login as bblp with the access code. With no USB drive inserted, which the status report
shows as sdcard false, the root directory is empty, none of the directories cache,
model, timelapse, ipcam, logger, sdcard or usb exist, and the server refuses to store a
file in the root with 553 Could not create file.

High: tools/ftps_probe.py listed the server and tried the upload in this session, before
a USB drive was inserted. With a drive in, the server takes the file
(h2s-ftps-upload-with-usb-drive).
