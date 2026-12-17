+++
id = "h2s-project-file-request"
topic = "Starting a print on an H2S over MQTT with project_file"
confidence = "high"
assessed = "2026-12-16"
judged = "96f959374141c270"
recheck = "With a sliced .gcode.3mf in the root of the printer's USB drive and the bed clear, run tools/print_probe.py <host> start <file name>. It starts a real print; its second line is the printer's reply."

[[stem]]
provenance = "document"
title = "ha-bambulab pybambu/utils.py"
revision = "80ddbea24057086c0fb99382e1e2279a606fe8d0"
locator = "lines 104-109"
quote = 'url = f"ftp:///{filepath}"'
observed = "2026-12-16"
url = "https://github.com/greghesp/ha-bambulab/blob/80ddbea24057086c0fb99382e1e2279a606fe8d0/custom_components/bambu_lab/pybambu/utils.py#L104-L109"

[[stem]]
provenance = "post"
url = "https://github.com/greghesp/ha-bambulab/issues/1512#issuecomment-3293096705"
quote = "ftp:/// works fine for H2S!"
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "document"
title = "bambuddy backend/app/services/bambu_mqtt.py"
revision = "386802421bac2d3a9a60eace1c905902f64ab984"
locator = "line 7332"
quote = '"url": f"ftp://{filename}",'
observed = "2026-12-16"
url = "https://github.com/maziggy/bambuddy/blob/386802421bac2d3a9a60eace1c905902f64ab984/backend/app/services/bambu_mqtt.py#L7332"

[[stem]]
provenance = "document"
title = "bambuddy backend/app/services/bambu_mqtt.py"
revision = "386802421bac2d3a9a60eace1c905902f64ab984"
locator = "lines 7196-7208"
quote = 'ams_mapping2.append({"ams_id": ext_ams_id, "slot_id": 0})'
observed = "2026-12-16"
url = "https://github.com/maziggy/bambuddy/blob/386802421bac2d3a9a60eace1c905902f64ab984/backend/app/services/bambu_mqtt.py#L7196-L7208"

[[stem]]
provenance = "post"
url = "https://github.com/maziggy/bambuddy/issues/1820#issuecomment-5310499333"
quote = "08:34:29.201  in   report   project_file  seq=20002  result=SUCCESS  is_from_mqtt=true  url=brtc://emmc/JOB_NORMAL.gcode.3mf"
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "measurement"
instrument = "tools/print_probe.py start, which prints the printer's reply and its state changes"
method = "one start request for a 63189-byte .gcode.3mf in the root of the USB drive, state FINISH before"
value = "project_file reply: result=SUCCESS, reason=SUCCESS, err_code=0; then gcode_state=RUNNING with print_error=0 through stages 29, 13, 74, 4 and 8"
uncertainty = "one request"
samples = 1
by = "agent"
observed = "2026-12-16"

[[stem]]
provenance = "command"
run = ".venv/bin/bambu-status \"$BAMBU_HOST\" --json | jq -c '.status | {gcode_state, print_type, subtask_name, mc_percent, layer_num, total_layer_num, print_error}'"
output = '''
{"gcode_state":"FINISH","print_type":"local","subtask_name":"bambu-tools-cube","mc_percent":100,"layer_num":142,"total_layer_num":142,"print_error":0}
'''
observed = "2026-12-16"
expires = "2027-01-15"
+++

An H2S on firmware 01.02.00.00, in Developer Mode with a USB drive inserted, starts a
print on a print.project_file request published on the MQTT request topic. The request
that tools/print_probe.py builds was accepted: url ftp:///<name> for a file in the root
of the FTPS storage, param Metadata/plate_1.gcode, md5 empty, and for the external spool
use_ams false, -1 in ams_mapping, and ams_id 255 with slot_id 0 in ams_mapping2. The
printer echoed the request on the report topic with result SUCCESS, reason SUCCESS and
err_code 0, and gcode_state was RUNNING in the next report, with print_type local and
the request's subtask_name. ha-bambulab sends the same url form to every model outside
its X1, P1 and A1 list; bambuddy sends ftp://<name> with two slashes, which was not
tried here.

High: the request was sent twice in this session, for a cube sliced in the Bambu Studio
window. The first print ran to the end, 142 of 142 layers, with no error. The second was
started with the bambu command and stopped on purpose. Other url forms, a file in a
subdirectory, a plate other than 1 and an AMS were not tried.
