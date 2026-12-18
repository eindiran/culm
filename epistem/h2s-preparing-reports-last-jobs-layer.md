+++
id = "h2s-preparing-reports-last-jobs-layer"
topic = "The layer_num and layer count an H2S reports when a new job begins"
confidence = "medium"
assessed = "2026-12-17"
judged = "1efdf244ef22cd8e"
recheck = "Start a job after one that ended on another layer and run .venv/bin/python tools/report_probe.py \"$CULM_HOST\" --seconds 60 from before the print request: its lines show the state and layer_num of the job's first reports."

[[stem]]
provenance = "command"
run = "ssh -o BatchMode=yes \"$WATCHER_HOST\" 'docker exec culm-watcher culm events --json' | jq -c '.events[] | select(.job == \"watcher-test\") | {time, kind, state, layer, layers, percent}'"
output = '''
{"time":"2026-12-17T15:10:26+00:00","kind":"job_started","state":"PREPARE","layer":100,"layers":15,"percent":0}
{"time":"2026-12-17T15:19:17+00:00","kind":"job_finished","state":"FINISH","layer":15,"layers":15,"percent":100}
'''
observed = "2026-12-17"
expires = "2027-01-16"

[[stem]]
provenance = "record"
id = "h2s-prints-command-line-slice"

[[stem]]
provenance = "measurement"
instrument = "culm watch --minutes 30 --json on the Mac, started 2 s after the job"
method = "Read the first line of changes, the first status report the command saw"
value = "gcode_state=RUNNING, stg_cur=-1, layer_num=0, print_error=0"
uncertainty = "one job"
samples = 1
by = "agent"
observed = "2026-12-17"

[[stem]]
provenance = "command"
run = "ssh -o BatchMode=yes \"$WATCHER_HOST\" 'docker exec culm-watcher culm events --json' | jq -c '.events[] | select(.job == \"qa-test\" and .kind == \"job_started\") | {time, kind, state, layer, layers, percent}'"
output = '''
{"time":"2026-12-17T21:52:16+00:00","kind":"job_started","state":"RUNNING","layer":15,"layers":15,"percent":0}
'''
observed = "2026-12-17"
expires = "2027-01-16"

[[stem]]
provenance = "measurement"
instrument = "A PrinterSession on the Mac whose merge logged gcode_state, layer_num and mc_percent of each status report"
method = "Listened from before the print request of a 15-layer job that followed another 15-layer job"
value = "16:52:07 FINISH layer_num 15; 16:52:16, the first report of the job, RUNNING layer_num 15 mc_percent 0; 16:52:17 RUNNING layer_num 0; no report had the state PREPARE"
uncertainty = "one job"
samples = 1
by = "agent"
observed = "2026-12-17"

[[stem]]
provenance = "command"
run = "ssh -o BatchMode=yes \"$WATCHER_HOST\" 'docker exec culm-watcher culm events --json' | jq -c '.events[] | select(.job == \"cup\") | {kind, state, layer, layers}'"
output = '''
{"kind":"job_started","state":"PREPARE","layer":null,"layers":13}
{"kind":"job_finished","state":"FINISH","layer":150,"layers":150}
'''
observed = "2026-12-17"
expires = "2027-01-16"
+++

A job that has just begun still reports the layer_num that the job before it ended on,
and at times that job's total_layer_num. While one job was in the PREPARE state, an H2S
reported layer_num 100 next to total_layer_num 15 and mc_percent 0: the job had 15
layers, and 100 is where the job before it finished. Another job went from FINISH to
RUNNING with no PREPARE report between, and its first RUNNING report had layer_num 15,
the layer of the job before. The report 1 s later had 0. A third job, of 150 layers, had
total_layer_num 13 in its first PREPARE report, the count of the job before, and 150
once it printed.

Medium: seen in three jobs, in the watcher's job_started events and in the reports that
reached the Mac. Not checked: whether layer_num changes during PREPARE, what a job that
is stopped while preparing reports, and when a job shows PREPARE at all.
