+++
id = "h2s-open-tcp-ports"
topic = "TCP ports the H2S answers on from the LAN"
confidence = "high"
assessed = "2026-12-21"
judged = "5aa84e6a801e6104"
recheck = "With CULM_HOST set to the printer's address and no VPN on the Mac, run the stem's command, and read the three switches on the printer's Settings > LAN Only page."

[[stem]]
provenance = "command"
run = 'for p in 8883 990 322 6000 3000 3002 80 443 1883; do nc -G 3 -z "$CULM_HOST" $p 2>/dev/null && echo $p open || echo $p closed; done'
output = '''
8883 open
990 open
322 open
6000 open
3000 open
3002 open
80 closed
443 closed
1883 closed
'''
observed = "2026-12-16"
expires = "2027-01-15"
+++

With LAN Only, LAN Only Liveview and Developer Mode on, the H2S accepts TCP connections
from the LAN on 8883, 990, 322, 6000, 3000 and 3002, and not on 80, 443 or 1883. Earlier
on 2026-12-16, before the three switches were turned on, the same probe found 322 closed
and the other ports the same.

High: probed with nc on 2026-12-16 before and after the change. Which of the three
switches opened 322 was not isolated; third-party accounts tie it to LAN Only Liveview,
the RTSP live view (epistem/h2s-camera-stream.md). What 6000, 3000 and 3002 serve was
not checked.
