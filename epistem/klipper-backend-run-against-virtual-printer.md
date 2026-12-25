+++
id = "klipper-backend-run-against-virtual-printer"
topic = "What the klipper backend did against a simulated Klipper printer"
confidence = "high"
recheck = "Start ghcr.io/mainsail-crew/virtual-klipper-printer in Docker, add it with culm add-printer --backend klipper --model Virtual and its snapshot address, set KLIPPER_TEST_CONFIG to that config, and run the stems' run lines while a job without heating or extrusion prints."

[[stem]]
provenance = "command"
run = ".venv/bin/culm events --limit 10 --json --config \"$KLIPPER_TEST_CONFIG\" | jq -c '.events[] | {kind, state, job, layer, layers, percent, frame: (.snapshot != null)}'"
output = '''
{"kind":"job_started","state":"printing","job":"short.gcode","layer":null,"layers":null,"percent":18,"frame":false}
{"kind":"job_finished","state":"finished","job":"short.gcode","layer":3,"layers":3,"percent":100,"frame":true}
{"kind":"job_started","state":"printing","job":"short.gcode","layer":null,"layers":null,"percent":100,"frame":false}
{"kind":"job_paused","state":"paused","job":"short.gcode","layer":0,"layers":3,"percent":100,"frame":true}
{"kind":"job_resumed","state":"printing","job":"short.gcode","layer":1,"layers":3,"percent":0,"frame":false}
{"kind":"job_cancelled","state":"cancelled","job":"short.gcode","layer":1,"layers":3,"percent":0,"frame":true}
'''
observed = "2026-12-19"
expires = "2027-01-18"

[[stem]]
provenance = "command"
run = "jq -c '{state, printer_state, timed_out, changes: [.changes[] | {state, layer}]}' watch-complete.json"
output = '''
{"state":"finished","printer_state":"complete","timed_out":false,"changes":[{"state":"printing","layer":0},{"state":"printing","layer":1},{"state":"printing","layer":2},{"state":"printing","layer":3},{"state":"finished","layer":3}]}
'''
observed = "2026-12-19"
expires = "2027-01-18"

[[stem]]
provenance = "command"
run = ".venv/bin/culm status --json --config \"$KLIPPER_TEST_CONFIG\" | jq -c '{backend, summary: (.summary | {state, printer_state, firmware, klippy_state, job, percent, layer, layers}), problems}'"
output = '''
{"backend":"klipper","summary":{"state":"cancelled","printer_state":"cancelled","firmware":"f7e0207","klippy_state":"ready","job":"short.gcode","percent":0,"layer":1,"layers":3},"problems":[]}
'''
observed = "2026-12-19"
expires = "2027-01-18"
+++

Against Moonraker and Klipper in the image ghcr.io/mainsail-crew/virtual-klipper-printer
(created 2026-12-07, Klipper f7e0207, Moonraker API 1.5.0, a simulated MCU), reached
from the Mac, these culm commands did what they are for: status, files and files
--delete, check, print (nothing without --user-approved; with it an upload and a start),
watch to a finished and to a cancelled job, pause, resume, stop, snapshot from the
image's dummy webcam through snapshot_url, and the watcher, which logged each change of
a job with a frame for the events that take one. Moonraker answered ok to a pause while
paused, a resume while printing and a stop with no job. A job that followed a finished
one reported the 100% of the job before in display_status.progress until its own first
M73, as the second job_started and the job_paused of the first stem show. The simulated
MCU ran about 11 times slower than real time, and print_stats.print_duration stayed 0
for a job that extrudes nothing.

High for what is listed: each command ran in this session and the stems are their
output. The jobs were two hand-written G-code files of a few moves and dwells.
