+++
id = "watcher-host-holds-access-code"
topic = "The watcher's host keeps a copy of the printer's access code"
confidence = "high"
assessed = "2026-12-17"
judged = "d17841528c5b1788"
recheck = "Ask the user whether the choice still holds."

[[stem]]
provenance = "message"
who = "the user"
where = "Claude Code session in culm, 2026-12-16, asked 'Should I deploy the watcher to embody, with a copy of the access code there?'"
quote = "Yes, deploy it"
observed = "2026-12-16"
expires = "2027-12-16"

[[stem]]
provenance = "record"
id = "tool-runs-on-mac-with-embody-watcher"
+++

The Docker host that runs the watcher keeps its own copy of the printer's LAN access
code, with Bambu's CA certificates and the ntfy topic, in a directory only its user can
read. scripts/deploy-watcher.sh copies them from the machine it runs on. The user
approved this for the home bench host.

High: the user approved it on 2026-12-16 when asked before the first deploy.
