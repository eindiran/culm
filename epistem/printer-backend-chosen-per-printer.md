+++
id = "printer-backend-chosen-per-printer"
topic = "Each printer in the config names its backend"
confidence = "high"
recheck = "Ask the user whether a printer's backend is still to be chosen when the printer is added."

[[stem]]
provenance = "message"
who = "the user"
where = "Claude Code session about culm, 2026-12-19"
quote = "When adding a printer we need a new command to select which backend to use."
observed = "2026-12-19"
expires = "2027-01-18"
+++

A printer's table in the config has a backend key, and culm add-printer takes it as the
required option --backend. No command guesses the backend from the printer's address or
from what answers there.

High: the user asked for it in this session.
