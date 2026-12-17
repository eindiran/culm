+++
id = "h2s-preparing-reports-last-jobs-layer"
topic = "The layer_num an H2S reports while a new job is preparing"
confidence = "medium"
assessed = "2026-12-17"
judged = "be75759a5f68be8b"
recheck = "Start a job after one with another layer count and, while gcode_state is PREPARE, run .venv/bin/culm status --json | jq '.status | {gcode_state, layer_num, total_layer_num, mc_percent}'."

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
+++

While a job was in the PREPARE state, an H2S reported layer_num 100 next to
total_layer_num 15 and mc_percent 0. The job had 15 layers, and 100 is the layer the job
before it finished on. The first report of the job in the RUNNING state had layer_num 0.

Medium: seen in one job, in the watcher's job_started event and in culm watch on the
Mac. Not checked: whether layer_num changes during PREPARE, and what a job that is
stopped while preparing reports.
