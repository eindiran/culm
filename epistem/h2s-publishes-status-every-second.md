+++
id = "h2s-publishes-status-every-second"
topic = "An H2S publishes its whole status about every second, idle or printing"
confidence = "high"
recheck = 'With CULM_HOST set to the printer, run .venv/bin/python tools/report_probe.py "$CULM_HOST" --seconds 60 with the printer idle, and again during a print.'

[[stem]]
provenance = "measurement"
instrument = "A PrinterSession on the Mac whose merge logged the command, msg, sequence_id and number of fields of each message"
method = "Listened from 8 s before a print request until 45 s after the job ended, 583 s in all, with one pushall sent at the start"
value = "479 status reports, 0.97 to 2.14 s apart with a mean of 1.22 s; each had 99 fields, msg 0, sequence_id 2021, and gcode_state, print_error, hms and ipcam with rtsp_url; 7 of them came in the 7.8 s before the job, with the state FINISH"
uncertainty = "one job"
samples = 1
by = "agent"
observed = "2026-12-17"

[[stem]]
provenance = "measurement"
instrument = "tools/report_probe.py --seconds 60, which sends no request"
method = "Run 6 minutes after a job ended, the printer in the state FINISH with its nozzle cooling from 60 C"
value = "50 status reports, the first after 1.09 s, 1.05 to 1.42 s apart, 99 fields each, msg 0; 35 of 49 equal to the one before; the fields that differed: device, nozzle_temper, bed_temper, wifi_signal"
uncertainty = "two windows, of 30 s and 60 s; the 30 s one had 26 reports"
samples = 2
by = "agent"
observed = "2026-12-17"
+++

An H2S on firmware 01.02.00.00 publishes a status report on its report topic about every
1.2 s without being asked, while it prints and while it is idle. Each report is whole:
99 fields with msg 0 and the same sequence_id, among them gcode_state, print_error, hms
and ipcam with its rtsp_url. An idle printer sends most of them equal to the one before.
A client that stays connected therefore sees within seconds that the printer is there,
and a status merged from the reports does not change while the printer is idle although
reports keep arriving.

High: counted in this session around one 9-minute job and in two windows with the
printer idle after it, in which no request was sent. The printer was still cooling in
those windows; the reports that equaled the one before show that it does not wait for a
change. Not looked at: a printer that has been idle and cold for hours, other than in
the 8 s before the job.
