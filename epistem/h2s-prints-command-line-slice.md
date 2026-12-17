+++
id = "h2s-prints-command-line-slice"
topic = "An H2S prints a file sliced by culm slice"
confidence = "high"
assessed = "2026-12-17"
judged = "4fd31bec282fe34a"
recheck = "Slice a model with culm slice, start it with culm print after the user's approval, and follow it with culm watch. With CULM_HOST set, the stem's command shows the finished job."

[[stem]]
provenance = "command"
run = ".venv/bin/culm-status \"$CULM_HOST\" --json | jq -c '.status | {gcode_state, print_type, subtask_name, mc_percent, layer_num, total_layer_num, print_error}'"
output = '''
{"gcode_state":"FINISH","print_type":"local","subtask_name":"cube20","mc_percent":100,"layer_num":100,"total_layer_num":100,"print_error":0}
'''
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "measurement"
instrument = "culm print and culm watch"
method = "a 20 mm cube sliced by culm slice with Bambu Lab H2S 0.4 nozzle, 0.20mm Standard @BBL H2S, Bambu PLA Basic @BBL H2S and Textured PEI Plate; started at 18:43, watch ended at 18:58"
value = "started: result=SUCCESS, reason=SUCCESS, err_code=0; watch ended on gcode_state=FINISH, layer_num=100, print_error=0 and exited 0"
uncertainty = "one print"
samples = 1
by = "agent"
observed = "2026-12-16"

[[stem]]
provenance = "record"
id = "studio-cli-ignores-preset-inheritance"
+++

An H2S on firmware 01.02.00.00 accepts and prints a file that culm slice made: sliced
by the command line of Bambu Studio 02.09.01.70 from merged presets, exported with
--min-save, and with an empty printer_model_id in its slice information. A 20 mm cube
started with result SUCCESS and finished all 100 layers with no print error and no
health message.

High: one print in this session, followed with culm watch from start to FINISH. The
printed part was not inspected by the agent, and only one model, one process preset and
PLA from the external spool were tried.
