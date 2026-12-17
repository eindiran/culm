+++
id = "h2s-answers-mqtt-status-requests"
topic = "An H2S answers the documented MQTT status requests"
confidence = "high"
assessed = "2026-12-17"
judged = "aa99f10a9c9dd96e"
recheck = "With CULM_HOST set to the printer's address and the access code file in place, run the stem's command."

[[stem]]
provenance = "command"
run = ".venv/bin/culm-status \"$CULM_HOST\" --json | jq -c '{ota: (.modules[] | select(.name == \"ota\") | {product_name, sw_ver}), modules: [.modules[].name], gcode_state: (.status | has(\"gcode_state\"))}'"
output = '''
{"ota":{"product_name":"Bambu Lab H2S","sw_ver":"01.02.00.00"},"modules":["ota","ahb","mc-sub","th","smc","mc","ap"],"gcode_state":true}
'''
observed = "2026-12-17"
expires = "2027-01-16"
+++

An H2S on firmware 01.02.00.00, in LAN Only mode with Developer Mode on, accepts an MQTT
login as bblp with its access code on port 8883. It answers get_version and pushall
published to device/<serial>/request with reports on device/<serial>/report, where <serial>
is the common name of its certificate. The get_version reply lists the modules ota, ahb,
mc-sub, th, smc, mc and ap. The ota module carries the firmware version and the product
name. The status report has gcode_state. The requests are the ones
[OpenBambuAPI](https://github.com/Doridian/OpenBambuAPI/blob/main/mqtt.md) documents for
the X1 and P1 series.

High: culm-status logged in and printed both reports in this session. Not run with
Developer Mode off.
