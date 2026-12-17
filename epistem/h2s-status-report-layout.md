+++
id = "h2s-status-report-layout"
topic = "Where the H2S status report differs from the documented layout"
confidence = "high"
assessed = "2026-12-17"
judged = "3f062a21d8bafea9"
recheck = "With CULM_HOST set to the printer's address and the access code file in place, run the stem's command."

[[stem]]
provenance = "command"
run = ".venv/bin/culm-status \"$CULM_HOST\" --json | jq -c '.status | {chamber_temper: has(\"chamber_temper\"), vt_tray: has(\"vt_tray\"), vir_slot_ids: [.vir_slot[].id], ams_units: (.ams.ams | length), device: (.device | keys)}'"
output = '''
{"chamber_temper":false,"vt_tray":false,"vir_slot_ids":["255"],"ams_units":0,"device":["airduct","bed","bed_temp","cam","ctc","ext_tool","extruder","fan","fire_ext","fourth_axis","holder","laser","nozzle","plate","type"]}
'''
observed = "2026-12-17"
expires = "2027-01-16"
+++

The status report of an H2S on firmware 01.02.00.00 has no chamber_temper and no vt_tray
field, which [OpenBambuAPI](https://github.com/Doridian/OpenBambuAPI/blob/main/mqtt.md)
documents for the X1 and P1 series. The external spool is the entry with id 255 in the
vir_slot list, and it has the tray fields of an AMS slot, such as tray_type and
tray_color. With no AMS attached, ams.ams is an empty list. A device object holds state
for each part of the printer, under the keys the stem lists.

High: read from a report in this session, with the printer idle after a finished print
and no AMS attached. A report during a print or with an AMS attached was not read.
