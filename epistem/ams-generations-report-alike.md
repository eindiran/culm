+++
id = "ams-generations-report-alike"
topic = "How an AMS and an AMS 2 Pro differ in a Bambu printer's reports"
confidence = "medium"
recheck = "With an AMS attached, run culm status --json and read .status.ams, .modules and .status.device.extruder. Read the names again in ha-bambulab's pybambu/models.py."

[[stem]]
provenance = "command"
run = "gh api 'repos/greghesp/ha-bambulab/contents/custom_components/bambu_lab/pybambu/models.py?ref=80ec47e01a3cb49101543add4aa51ffcf5b9169a' -H 'Accept: application/vnd.github.raw' | grep -E 'name.startswith\\(\"(ams|n3)|^ +model = \"AMS'"
output = '''
            elif name.startswith("ams/"):
                model = "AMS"
            elif name.startswith("ams_f1/"):
                model = "AMS Lite"
            elif name.startswith("n3f/"):
                model = "AMS 2 Pro"
            elif name.startswith("n3s/"):
                model = "AMS HT"
'''
observed = "2026-12-24"
expires = "2036-12-24"

[[stem]]
provenance = "command"
run = "gh api 'repos/greghesp/ha-bambulab/contents/custom_components/bambu_lab/pybambu/models.py?ref=80ec47e01a3cb49101543add4aa51ffcf5b9169a' -H 'Accept: application/vnd.github.raw' | grep -E 'return value >> 8, value & 0xFF|entry\\[\"info\"\\] & 0x2|bits >> \\(ams_index \\* 4 \\+ tray_id\\)'"
output = '''
    return value >> 8, value & 0xFF
                            entry["info"] & 0x2
                                (bits >> (ams_index * 4 + tray_id)) & 1
'''
observed = "2026-12-24"
expires = "2036-12-24"

[[stem]]
provenance = "command"
run = ".venv/bin/culm status --json | jq -c '.status.device.extruder.info[0] | {snow, info}'"
output = '''
{"snow":65280,"info":1038}
'''
observed = "2026-12-24"
expires = "2027-01-23"
+++

The status report lists the slots of an AMS and of an AMS 2 Pro in the same way: a unit
in ams.ams with an id and a list tray, whose entries have tray_type, tray_color and the
other fields of the external spool. The generation shows only in the name of the unit's
module in the get_version reply: ams/N for an AMS, n3f/N for an AMS 2 Pro, ams_f1/N for
an AMS Lite, n3s/N for an AMS HT, with N the id of the unit. tray_exist_bits has one bit
for each slot that holds a spool, at 4 x unit + slot, for the units with four slots. The
filament that is in an extruder is snow in device.extruder.info, with the unit in the
high byte and the slot in the low one, when bit 1 of info is set. For the external spool
the unit is 255.

Medium: read in the code of ha-bambulab, which supports each of these units. The
external spool was read from an H2S.
