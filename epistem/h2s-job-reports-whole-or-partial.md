+++
id = "h2s-job-reports-whole-or-partial"
topic = "Whether an H2S's unasked reports during a job carry the whole status"
confidence = "low"
recheck = "During a print, print for each message on the report topic how many keys its print object has and whether gcode_state, print_error, hms and ipcam are among them, and set that beside the answer to pushall. Stop one job and note which report first carries FAILED and which the print error."
+++

During a job an H2S sends status reports without being asked. It is not known whether
each carries the whole status or only the fields that changed, whether a nested object
such as ipcam comes whole, or whether the print error of a stopped job comes in the same
report as the state FAILED. The tools assume neither: a session merges each report into
the status it has, the watcher's tracker keeps the error and the health messages that a
report leaves out, and trouble that follows a failed or paused job within a minute is
logged and sent as that job's error, at normal priority.

Low: no report of a running job has been read one by one. The watcher has followed one
job to its end, which shows that the merged status had the job's name and the camera's
address at FINISH, and nothing about the single reports.
