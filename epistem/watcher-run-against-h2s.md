+++
id = "watcher-run-against-h2s"
topic = "What of culm watcher has run against the H2S, ntfy.sh and a Docker host"
confidence = "high"
assessed = "2026-12-17"
judged = "f497e609702380a6"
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
provenance = "record"
id = "h2s-preparing-reports-last-jobs-layer"

[[stem]]
provenance = "record"
id = "h2s-publishes-status-every-second"

[[stem]]
provenance = "command"
run = "ssh -o BatchMode=yes \"$WATCHER_HOST\" 'docker exec culm-watcher culm events --json' | jq -c '.events[] | select(.job == \"ntfy-test\") | {time, kind, state, layer, layers, snapshot}'"
output = '''
{"time":"2026-12-18T01:42:00+00:00","kind":"job_started","state":"PREPARE","layer":null,"layers":null,"snapshot":null}
{"time":"2026-12-18T01:50:51+00:00","kind":"job_finished","state":"FINISH","layer":15,"layers":15,"snapshot":"20261218T015051-job_finished.jpg"}
'''
observed = "2026-12-17"
expires = "2027-01-16"

[[stem]]
provenance = "measurement"
instrument = "ntfy 2.38.4 client on the Mac: ntfy subscribe --since=4h <topic>, left open through the job, each line stamped with the Mac's clock on arrival"
method = "Subscribed before the job ntfy-test was started and read every message that arrived until it had finished; then a HEAD request for the attachment's URL"
value = "1 message: time and arrival both 2026-12-18T01:50:52Z, title 'Print finished: ntfy-test', message 'Layer 15 of 15, 100%.', priority 3, attachment 20261218T015051-job_finished.jpg, image/jpeg, 242713 bytes, the size of the frame on the watcher's host; the URL answered 200 with content-length 242713"
uncertainty = "one job; times to the second"
samples = 1
by = "agent"
observed = "2026-12-17"
+++

Against an idle H2S the watcher's loop connected, took the state as its baseline, asked
for a status report each time its poll interval passed and got every answer, and logged
no event. Deployed by scripts/deploy-watcher.sh as the culm-watcher container on a
Docker host on the printer's LAN, it has followed five jobs from their start to FINISH:
it logged job_started in the second the printer first reported the job and job_finished
when it reported FINISH, saved a camera frame of the finished part, and sent the
notification with that frame to ntfy.sh. An ntfy client subscribed to the topic received
it 1 s after the finish, and nothing for the start. Not seen with a real printer: a
paused, resumed, stopped or failed job, a print error or health message, and a printer
that stops answering. The tests cover those with the printer replaced.

High for what ran: a 40 s run on the Mac with the poll interval set to 8 s and no
notifier, deploys to the Docker host with status and a snapshot read through docker
exec, a test notification, and five prints of 9 to 19 minutes that the deployed
container followed. The last was the first whose job_started carried neither the layer
number nor the layer count of the job before (h2s-preparing-reports-last-jobs-layer).
