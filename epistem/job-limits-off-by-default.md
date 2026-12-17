+++
id = "job-limits-off-by-default"
topic = "Per-job limits in the printing tool are off until the user sets them"
confidence = "high"
assessed = "2026-12-17"
judged = "9d54606d8ab24e53"
recheck = "Ask the user whether the choice still holds."

[[stem]]
provenance = "message"
who = "the user"
where = "Claude Code session in culm, 2026-12-16, design questions for the first version of the printing tool"
quote = "Off until I set them (Recommended)"
observed = "2026-12-16"
expires = "2027-01-15"
+++

The printing tool has config keys for a maximum print time and a maximum filament weight
per job, and enforces no limit until the user sets one. The user chose this over default
caps and over leaving the feature out.

High: the user picked it on 2026-12-16 from four options.
