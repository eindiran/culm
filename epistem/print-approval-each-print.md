+++
id = "print-approval-each-print"
topic = "An agent asks the user before every print it starts"
confidence = "high"
assessed = "2026-12-17"
judged = "e5c15538669e9c1f"
recheck = "Ask the user whether the rule still holds."

[[stem]]
provenance = "message"
who = "the user"
where = "Claude Code session in culm, 2026-12-16, asked which approval model the first version should use"
quote = "Ask me each print"
observed = "2026-12-16"
expires = "2027-12-16"
+++

Every print an agent starts on the H2S needs the user's approval in the session first.
The user chose this for the first version of the printing tool over a bed-clear latch,
which would have allowed one start each time the user marked the bed as cleared.

High: the user picked it on 2026-12-16 when offered both models.
