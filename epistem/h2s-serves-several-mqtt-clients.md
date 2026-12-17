+++
id = "h2s-serves-several-mqtt-clients"
topic = "An H2S serves several MQTT clients at once"
confidence = "high"
assessed = "2026-12-17"
judged = "ba6fc3ebc4738e16"
recheck = "Open a PrinterSession to the printer, open a second one, close it, and ask for a full report on the first with a pushall request."

[[stem]]
provenance = "measurement"
instrument = "PrinterSession from culm.session, three instances in one Python process on the Mac"
method = "Cleared each session's status, sent pushall on it and waited 10 s for gcode_state: on the first session with a second open, on the second, on the first after the second closed, and with three open"
value = "a full report arrived on every session each time"
uncertainty = "none: each check is pass or fail"
samples = 4
by = "agent"
observed = "2026-12-16"
+++

An H2S accepts more than one MQTT login with the bblp user at the same time and answers
each client. A session that was open before another client connected kept answering
requests while the other was connected and after it closed. Three sessions were open at
once.

High: run in this session on firmware 01.02.00.00 with the printer idle. Each
PrinterSession let paho-mqtt choose its client id. Not checked: two clients that give
the same client id, more than three clients, and Bambu Studio connected at the same
time.
