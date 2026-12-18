+++
id = "linux-commands-run-against-h2s"
topic = "Which culm commands have run against the H2S from Linux"
confidence = "high"
recheck = "On the watcher's host: docker exec culm-watcher culm status, culm files and culm snapshot /tmp/frame.jpg"

[[stem]]
provenance = "measurement"
instrument = "docker exec culm-watcher culm COMMAND --json on the watcher's host"
method = "Ran status, files, snapshot /tmp/smoke.jpg and events --limit 1 once each with the printer idle, and read the versions with python and ffmpeg -version in the container"
value = "Each exited 0. status gave model Bambu Lab H2S and firmware 01.02.00.00, files listed 7 files, snapshot saved a JPEG of 380777 bytes. Python 3.14.11, OpenSSL 3.5.10, ffmpeg 7.1.6-0+deb13u1"
uncertainty = "one run each"
samples = 1
by = "agent"
observed = "2026-12-17"

[[stem]]
provenance = "record"
id = "watcher-run-against-h2s"
+++

From the culm-watcher container on a Linux Docker host, culm status, files and snapshot
have run against the H2S and answered, and the watcher follows it from there
(watcher-run-against-h2s). files listed the USB drive over FTPS, and snapshot saved a
JPEG frame with ffmpeg 7.1.6. The container has Python 3.14.11 with OpenSSL 3.5.10. Not
run from Linux: check, print with its upload, files --delete, pause, resume and stop.
slice needs a Bambu Studio, which the container does not have.

High for what ran: once each with the printer idle, in the container of the deployed
revision f21be41.
