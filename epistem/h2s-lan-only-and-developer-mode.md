+++
id = "h2s-lan-only-and-developer-mode"
topic = "Bambu H2S: what LAN Only mode and Developer Mode change"
confidence = "medium"
assessed = "2026-12-21"
judged = "4247320d87f860f8"
recheck = "Open Settings > LAN Only on the H2S screen and read the firmware version. Send the printer a command from a third-party MQTT client."

[[stem]]
provenance = "post"
url = "https://help.simplyprint.io/en/article/how-to-update-bambu-lab-firmware-in-lan-only-mode-jsw77c/"
quote = "When the update finishes, the printer reboots. LAN-only Mode and Developer Mode stay enabled"
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "post"
url = "https://wiki.bambulab.com/en/knowledge-sharing/enable-developer-mode"
quote = "Enabling this will open the MQTT channel, live stream, and FTP, giving you full control over your printer and its network security."
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "post"
url = "https://wiki.bambulab.com/en/knowledge-sharing/enable-lan-mode"
quote = "Bambu Handy app is not available when using LAN Mode."
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "message"
who = "user"
where = "photo of the H2S LAN Only screen, Claude Code session on this Mac, 2026-12-16"
quote = "Enabling LAN Only mode will disable connection with Bambu Cloud and Bambu Handy."
observed = "2026-12-16"
expires = "2027-12-16"

[[stem]]
provenance = "record"
id = "h2s-accepts-ledctrl"
+++

On the H2S, Settings > LAN Only holds the switches LAN Only, LAN Only Liveview and
Developer Mode (only for 3D printing), and shows the IP address and the access code with
a refresh control beside it. All three have been on since 2026-12-16. The Bambu wiki
gives the same procedure for the H2 series and lists three losses with LAN Only on: no
print start from outside the LAN, no Bambu Handy, and no print history. Developer Mode
lets a LAN client that has the access code send commands over MQTT, FTP and the live
stream without Bambu's authorization check. With LAN Only alone, third-party clients
read status and their commands are rejected. Firmware is then updated from a USB stick,
or by a temporary return to cloud mode, which needs the printer bound to a Bambu account
again.

Medium: the screen and the wiki agree on the switches, and an unsigned command works
with Developer Mode on (h2s-accepts-ledctrl). None was tried with Developer Mode off, so
the rejection of commands under LAN Only alone rests on SimplyPrint's help pages and
rackrew.com/handbook/bambu-lan-only-developer-mode, read through subagent reports, as do
the firmware routes. That the access code is still required in Developer Mode comes from
the rackrew page only.
