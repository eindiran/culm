+++
id = "h2s-job-control-commands"
topic = "An H2S carries out pause, resume and stop sent over MQTT"
confidence = "high"
assessed = "2026-12-17"
judged = "3d23ff9e8fa12a2e"
recheck = "During a print, run culm pause, culm resume and culm stop, and read gcode_state with culm status --json after each. The stop ends the print."

[[stem]]
provenance = "measurement"
instrument = "culm pause, culm resume and culm stop, with culm status --json read after each"
method = "one print of a 34 mm cube started with culm print; pause at layer 3, resume 18 s later, stop 51 s after the resume"
value = "each reply: result=SUCCESS, reason=SUCCESS, err_code=0; gcode_state PAUSE, then RUNNING, then FAILED with print_error 50348044 and heater targets 0"
uncertainty = "one run of each command"
samples = 1
by = "agent"
observed = "2026-12-16"
+++

An H2S on firmware 01.02.00.00 in Developer Mode carries out print.pause, print.resume
and print.stop published on the MQTT request topic with an empty param, and answers each
with result SUCCESS. Its gcode_state was PAUSE 2 s after the pause, RUNNING 3 s after
the resume, and FAILED 2 s after the stop. Within 30 s of the stop the nozzle and bed
targets were 0 and print_error was 50348044, which is 0x0300400C.

High: sent once each in this session with the culm command, during a print of a cube at
layers 5 to 9. The next job was started 25 minutes later with the state still FAILED,
and the printer took it. A stop during the start sequence or while paused was not tried,
and neither was it looked at whether the print error comes in the same report as the
state FAILED: tools/report_probe.py run across a stop shows that.
