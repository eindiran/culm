+++
id = "watcher-run-against-h2s"
topic = "What of culm watcher has run against the H2S, ntfy.sh and a Docker host"
confidence = "high"
assessed = "2026-12-17"
judged = "0a3ac24c1dbae113"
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
run = "ssh -o BatchMode=yes \"$WATCHER_HOST\" 'docker exec culm-watcher culm events --json' | jq -c '.events[] | select(.job == \"qa-test\") | {time, kind, state, job, print_error, snapshot}'"
output = '''
{"time":"2026-12-17T21:52:16+00:00","kind":"job_started","state":"RUNNING","job":"qa-test","print_error":0,"snapshot":null}
{"time":"2026-12-17T22:01:04+00:00","kind":"job_finished","state":"FINISH","job":"qa-test","print_error":0,"snapshot":"20261217T220104-job_finished.jpg"}
'''
observed = "2026-12-17"
expires = "2027-01-16"

[[stem]]
provenance = "measurement"
instrument = "curl on the Mac against ntfy.sh's poll endpoint for the watcher's topic, /<topic>/json?poll=1&since=10m"
method = "Polled within a minute after the job qa-test finished and read every message of the last 10 minutes"
value = "1 message: time 2026-12-17T22:01:06Z, title 'Print finished: qa-test', message 'Layer 15 of 15, 100%.', priority 3, attachment 20261217T220104-job_finished.jpg, image/jpeg, 364985 bytes, the size of the frame on the watcher's host"
uncertainty = "one job"
samples = 1
by = "agent"
observed = "2026-12-17"
+++

Against an idle H2S the watcher's loop connected, took the state as its baseline, asked
for a status report each time its poll interval passed and got every answer, and logged
no event. Deployed by scripts/deploy-watcher.sh as the culm-watcher container on a
Docker host on the printer's LAN, it has followed two jobs from their start to FINISH:
it logged job_started in the second the printer first reported the job and job_finished
when it reported FINISH, saved a camera frame of the finished part, and sent the
notification with that frame to ntfy.sh, where a poll of the topic returned it 2 s after
the finish. Not seen with a real printer: a paused, resumed, stopped or failed job, a
print error or health message, and a printer that stops answering. The tests cover those
with the printer replaced.

High for what ran: a 40 s run on the Mac with the poll interval set to 8 s and no
notifier, deploys to the Docker host with status and a snapshot read through docker
exec, a test notification, and two prints of 9 minutes that the deployed container
followed. The second came after the session, the loop, the notifier and the deploy
script were reworked. Both job_started events carried the layer number of the job before
(h2s-preparing-reports-last-jobs-layer), which the watcher that followed them did not
yet leave out.
