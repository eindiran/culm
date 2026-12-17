+++
id = "tool-runs-on-mac-with-embody-watcher"
topic = "Where the printing tool runs: the Mac, plus a watcher on embody"
confidence = "high"
assessed = "2026-12-17"
judged = "004333b16d897986"
recheck = "Ask the user whether the choice still holds."

[[stem]]
provenance = "message"
who = "the user"
where = "Claude Code session in culm, 2026-12-16, design questions for the first version of the printing tool"
quote = "Mac plus embody watcher"
observed = "2026-12-16"
expires = "2027-01-15"
+++

The printing tool runs on the Mac, where Bambu Studio does the slicing and agent
sessions run. A small always-on watcher on embody follows a job and can notify the user
when no session is open. The user chose this over the Mac alone and over running
everything on embody.

High: the user picked it on 2026-12-16 from three options. How the watcher notifies the
user was not decided.
