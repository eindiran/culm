+++
id = "h2s-idle-sends-no-status"
topic = "An idle H2S sends no status report until a client asks"
confidence = "medium"
assessed = "2026-12-17"
judged = "d1d389f828a7762b"
recheck = "With the printer idle, open a PrinterSession, wait for its first report, then compare its status after 60 s without sending a request."

[[stem]]
provenance = "measurement"
instrument = "PrinterSession from culm.session on the Mac"
method = "Copied the status after wait_for_state, slept 60 s with no request, and listed the fields whose value differed"
value = "0 fields changed"
uncertainty = "one window of 60 s"
samples = 1
by = "agent"
observed = "2026-12-16"

[[stem]]
provenance = "record"
id = "h2s-prints-command-line-slice"
+++

An H2S that is idle with its heaters off published nothing on its report topic for 60 s
after the report a client asked for: no field of the status changed, sequence_id
included. During a print it publishes on each change of stage, layer and state without
being asked. A client that stays connected to an idle printer therefore has to ask for a
report to learn that the printer is still there.

Medium: one 60 s window in state FINISH on firmware 01.02.00.00, read through a session
that merges reports into one status. The reports during a print were seen by culm watch
on two jobs. Not checked: a longer idle window, an idle printer with a heater on, and
whether the MQTT keepalive alone shows a printer that went away.
