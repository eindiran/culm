+++
id = "h2s-signature-required-flag"
topic = "The status flag that says an H2S wants signed MQTT commands"
confidence = "medium"
assessed = "2026-12-17"
judged = "f80408c9ccb7e3f2"
recheck = "With CULM_HOST set and the access code file in place, run the command stem and test the value against 0x20000000. Read it again with Developer Mode off to confirm the bit's meaning."

[[stem]]
provenance = "command"
run = ".venv/bin/culm-status \"$CULM_HOST\" --json | jq -r '.status.fun'"
output = '''
4035FF18FFF9CB3
'''
observed = "2026-12-17"
expires = "2027-01-16"

[[stem]]
provenance = "document"
title = "ha-bambulab pybambu/const.py"
revision = "80ddbea24057086c0fb99382e1e2279a606fe8d0"
locator = "lines 392-395"
quote = "MQTT_SIGNATURE_REQUIRED = 0x20000000"
observed = "2026-12-16"
url = "https://github.com/greghesp/ha-bambulab/blob/80ddbea24057086c0fb99382e1e2279a606fe8d0/custom_components/bambu_lab/pybambu/const.py#L392-L395"

[[stem]]
provenance = "record"
id = "h2s-accepts-ledctrl"
+++

ha-bambulab reads bit 0x20000000 of the status report's fun value as
MQTT_SIGNATURE_REQUIRED, and its source gives two example values that differ in that bit
with Developer Mode off and on. The H2S here, on firmware 01.02.00.00 with Developer
Mode on, reports fun 4035FF18FFF9CB3, in which the bit is clear, and it carries out an
unsigned command.

Medium: the value was read from this printer with Developer Mode on only, so the bit's
meaning rests on ha-bambulab's source.
