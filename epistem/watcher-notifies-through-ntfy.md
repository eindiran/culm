+++
id = "watcher-notifies-through-ntfy"
topic = "The embody watcher notifies the user through ntfy.sh"
confidence = "high"
assessed = "2026-12-16"
judged = "e302d9ffcacfc908"
recheck = "Ask the user whether the choice still holds."

[[stem]]
provenance = "message"
who = "the user"
where = "Claude Code session in bambu-tools, 2026-12-16, asked whether the watcher should notify through ntfy.sh after the design draft listed four options"
quote = "Yes, ntfy.sh"
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "record"
id = "tool-runs-on-mac-with-embody-watcher"
+++

The watcher sends its notifications to the user's phone through the hosted ntfy.sh
service. The user chose it over Pushover, MQTT on jftv alone and a self-hosted ntfy,
knowing that the event text and the chamber photo pass through ntfy.sh and that an
unguessable topic name is the only protection.

High: the user picked it on 2026-12-16 when the design draft recommended it. Not decided
by the user: whether a notification carries a photo or text only. The watcher attaches
the photo unless the config says photo = false.
