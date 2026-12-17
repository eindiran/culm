+++
id = "watcher-run-against-h2s"
topic = "What of culm watcher has run against the H2S, ntfy.sh and a Docker host"
confidence = "high"
assessed = "2026-12-17"
judged = "cc035059d4dc3d21"
recheck = "Run .venv/bin/culm watcher --minutes 1 with the printer idle and .venv/bin/culm watcher --test-notification. After a print, on the watcher's host: docker exec culm-watcher culm events."

[[stem]]
provenance = "measurement"
instrument = "Watcher from culm.watcher on the Mac, with PrinterSession.refresh wrapped to record its results"
method = "Ran the loop for 40 s against the idle printer with idle_poll_s 8 and no notifier"
value = "4 status requests, all answered; baseline state FINISH; 0 events"
uncertainty = "one run"
samples = 1
by = "agent"
observed = "2026-12-16"

[[stem]]
provenance = "record"
id = "ntfy-file-and-text-in-one-request"

[[stem]]
provenance = "record"
id = "h2s-idle-sends-no-status"

[[stem]]
provenance = "command"
run = "ssh -o BatchMode=yes \"$WATCHER_HOST\" 'docker inspect --format \"{{.State.Status}} {{.State.Health.Status}} {{.HostConfig.RestartPolicy.Name}}\" culm-watcher'"
output = '''
running healthy unless-stopped
'''
observed = "2026-12-17"
expires = "2027-01-16"

[[stem]]
provenance = "record"
id = "ffmpeg-tls-verify-option-differs"

[[stem]]
provenance = "command"
run = "ssh -o BatchMode=yes \"$WATCHER_HOST\" 'docker exec culm-watcher culm events --json' | jq -c '.events[] | select(.time | startswith(\"2026-12-17T15:\")) | {time, kind, state, job, print_error, snapshot}'"
output = '''
{"time":"2026-12-17T15:10:26+00:00","kind":"job_started","state":"PREPARE","job":"watcher-test","print_error":0,"snapshot":null}
{"time":"2026-12-17T15:19:17+00:00","kind":"job_finished","state":"FINISH","job":"watcher-test","print_error":0,"snapshot":"20261217T151917-job_finished.jpg"}
'''
observed = "2026-12-17"
expires = "2027-01-16"

[[stem]]
provenance = "measurement"
instrument = "curl on the Mac against ntfy.sh's poll endpoint for the watcher's topic, /<topic>/json?poll=1&since=20m"
method = "Polled 3 minutes after the job finished and read every message of the last 20 minutes"
value = "1 message: time 2026-12-17T15:19:18Z, title 'Print finished: watcher-test', message 'Layer 15 of 15, 100%.', priority 3, attachment 20261217T151917-job_finished.jpg, image/jpeg, 297402 bytes, the size of the frame the watcher saved"
uncertainty = "one job"
samples = 1
by = "agent"
observed = "2026-12-17"

[[stem]]
provenance = "record"
id = "h2s-preparing-reports-last-jobs-layer"
+++

Against an idle H2S the watcher's loop connected, took the state as its baseline, asked
for a status report each time its poll interval passed and got every answer, and logged
no event. Deployed by scripts/deploy-watcher.sh as the culm-watcher container on a
Docker host on the printer's LAN, it followed one real job: it logged job_started 2 s
after the print request and job_finished when the printer reported FINISH, saved a
camera frame of the finished part, and sent the notification with that frame to ntfy.sh,
where a poll of the topic returned it. Not seen with a real printer: a paused, resumed,
stopped or failed job, a print error or health message, and a printer that stops
answering. The tests cover those with the printer replaced.

High for what ran: a 40 s run on the Mac with the poll interval set to 8 s and no
notifier, deploys to the Docker host with status read through docker exec after each, a
snapshot and a test notification through docker exec, and one 9-minute print that the
deployed container followed. The print and the test notification came before the
session, the loop, the notifier and the deploy script were reworked. Since then a loop
on the Mac had five status requests answered, and the deployed container has read the
status, saved a frame, kept its log across a deploy, reached ntfy.sh with a throwaway
topic and ended within 2 s of a docker restart. It has followed no print and notified of
no event since. That print's job_started event carried the layer number of the job
before it.
