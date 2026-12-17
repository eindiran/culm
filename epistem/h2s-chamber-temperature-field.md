+++
id = "h2s-chamber-temperature-field"
topic = "Whether device.ctc.info.temp is the H2S chamber temperature"
confidence = "low"
recheck = "Read device.ctc.info.temp from bambu-status --json while the chamber is warm, and compare it with the chamber temperature on the printer's screen."
+++

In the H2S status report, device.ctc.info.temp is the chamber temperature in degrees
Celsius.

Low: a guess from the key's name. It read 24 with the printer idle and bed_temper at 24,
which room temperature also explains.
