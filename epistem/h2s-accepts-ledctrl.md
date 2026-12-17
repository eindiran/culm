+++
id = "h2s-accepts-ledctrl"
topic = "An H2S in Developer Mode accepts ledctrl from an MQTT client"
confidence = "high"
assessed = "2026-12-17"
judged = "9d5d985ccebe6176"
recheck = "With CULM_HOST set to the printer's address and the access code file in place, run the stem's command. It switches the chamber light and switches it back."

[[stem]]
provenance = "command"
run = '.venv/bin/python tools/light_probe.py "$CULM_HOST"'
output = '''
chamber_light reported: on
ledctrl off -> reply: result=success; chamber_light reported: off
ledctrl on -> reply: result=success; chamber_light reported: on
'''
observed = "2026-12-16"
expires = "2027-01-15"
+++

An H2S on firmware 01.02.00.00, in LAN Only mode with Developer Mode on, carries out a
system.ledctrl request published by an MQTT client that logged in as bblp with the
access code. It replies on the report topic with result success, and its lights_report
then shows the commanded mode for that light. The request is unsigned and has the fields
[OpenBambuAPI](https://github.com/Doridian/OpenBambuAPI/blob/main/mqtt.md) documents.

High: tools/light_probe.py switched chamber_light off and on in this session, and the
printer reported each change. Not run with Developer Mode off, so this does not show
that Developer Mode is what allows it. No command that moves or heats the printer was
sent.
