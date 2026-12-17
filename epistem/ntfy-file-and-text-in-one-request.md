+++
id = "ntfy-file-and-text-in-one-request"
topic = "ntfy.sh takes a file and its text in one request"
confidence = "high"
assessed = "2026-12-17"
judged = "6725051189375be7"
recheck = "Send a notification with an image through Ntfy.send in src/culm/notify.py, then read the topic back with curl -s 'https://ntfy.sh/<topic>/json?poll=1'."

[[stem]]
provenance = "measurement"
instrument = "Ntfy.send from culm.notify on the Mac, and curl reading https://ntfy.sh/<topic>/json?poll=1"
method = "Sent one text notification and one with a 32x32 gray PNG and a text, then polled the topic"
value = "both came back as message events with title and text; the second with attachment gray.png, image/png, 120 bytes"
uncertainty = "none: pass or fail"
samples = 2
by = "agent"
observed = "2026-12-16"
+++

ntfy.sh accepts a PUT to the topic whose body is a file, with the file's name in a
Filename header and the notification's text in a Message header, and delivers one
message that has the text, the title and the attachment. A text-only notification is a
POST with the text as the body.

High: sent and read back in this session. The publishing documentation at
https://docs.ntfy.sh/publish/ lists the Message and Filename headers and shows no
example that uses both. That page states the limits of ntfy.sh, and gives two different
attachment limits (15 MB and 2 MB); a camera frame is about 0.4 MB. It also states 250
messages a day, 4096 bytes a message, and that attachments are kept 3 hours.
