+++
id = "h2s-lan-only-and-developer-mode"
topic = "Bambu H2S: what LAN Only mode and Developer Mode change"
confidence = "medium"
assessed = "2026-12-16"
judged = "850ad3a43acab17a"
recheck = "Open Settings > LAN Only on the H2S screen and read the firmware version. Send the printer a command from a third-party MQTT client."

[[stem]]
provenance = "post"
url = "https://blog.bambulab.com/updates-and-third-party-integration-with-bambu-connect"
quote = "will be available to leave the MQTT channel, live stream, and FTP open"
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "post"
url = "https://help.simplyprint.io/en/article/how-to-update-bambu-lab-firmware-in-lan-only-mode-jsw77c/"
quote = "When the update finishes, the printer reboots. LAN-only Mode and Developer Mode stay enabled"
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "post"
url = "https://forum.bambulab.com/t/setting-the-record-straight-on-cloud-access-and-community/252164"
quote = "Bambu Connect, Lan Mode and Developer Mode are available, if the cloud connection is not your first choice."
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "post"
url = "https://docs.page/greghesp/ha-bambulab/setup"
quote = "the Bambu cloud connection does not support printers explicitly set to Lan Only Mode."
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
expires = "2027-01-15"
+++

On the H2S, Settings > LAN Only holds the switches LAN Only, LAN Only Liveview and
Developer Mode (only for 3D printing), and shows the IP address and the access code with
a refresh control beside it. The user turned all three on on 2026-12-16. The Bambu wiki
gives the same procedure for the H2 series and lists three losses with LAN Only on: no
print start from outside the LAN, no Bambu Handy, and no print history. Developer Mode
lets a LAN client that has the access code send commands over MQTT, FTP and the live
stream without Bambu's authorization check. With LAN Only alone, third-party clients
read status and their commands are rejected. Firmware is then updated from a USB stick,
or by a temporary return to cloud mode, which needs the printer bound to a Bambu account
again.

Medium: the screen and the wiki agree on the switches. On 2026-12-16, with Developer
Mode on, a third-party MQTT client logged in with the access code, read status, and
switched the chamber light with system.ledctrl; the printer replied success and reported
the change. The same was not tried with Developer Mode off, so the rejection of commands
under LAN Only alone still rests on SimplyPrint's help pages and
rackrew.com/handbook/bambu-lan-only-developer-mode, read through subagent reports, as do
the firmware routes. The refresh control was not pressed. That the access code is still
required in Developer Mode comes from the rackrew page only.
