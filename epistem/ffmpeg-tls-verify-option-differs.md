+++
id = "ffmpeg-tls-verify-option-differs"
topic = "ffmpeg's certificate option for an RTSP input differs between versions"
confidence = "high"
assessed = "2026-12-21"
judged = "63c1eec3d81e66fa"
recheck = "Run the stem commands: on this machine, and with WATCHER_HOST set to the Docker host that runs culm-watcher."

[[stem]]
provenance = "command"
run = "ssh -o BatchMode=yes \"$WATCHER_HOST\" 'docker exec culm-watcher sh -c \"ffmpeg -version | head -1 | cut -d\\\" \\\" -f1-3; ffmpeg -hide_banner -h demuxer=rtsp | grep -c tls_verify; ffmpeg -hide_banner -h protocol=tls | grep tls_verify\"'"
output = '''
ffmpeg version 7.1.6-0+deb13u1
0
  -tls_verify        <int>        ED......... Verify the peer certificate (from 0 to 1) (default 0)
'''
observed = "2026-12-17"
expires = "2027-01-16"

[[stem]]
provenance = "command"
run = 'ffmpeg -version | head -1 | cut -d" " -f1-3; ffmpeg -hide_banner -h demuxer=rtsp | grep " -tls_verify"'
output = '''
ffmpeg version 9.0.2
  -tls_verify        <boolean>    ED......... Verify the peer certificate (default true)
'''
observed = "2026-12-21"
expires = "2027-01-20"

[[stem]]
provenance = "record"
id = "ffmpeg-rejects-printer-certificate"
+++

ffmpeg 7.1.6 from Debian 13 has no tls_verify option on its RTSP input and stops with
'Option not found' when given one; its TLS layer does not check a certificate unless
asked, and it reads the printer's camera stream with no such option. ffmpeg 9.0.2 lists
tls_verify on the RTSP input, checks by default, and needs -tls_verify 0 for the same
stream. Camera.snapshot passes the option only when 'ffmpeg -h demuxer=rtsp' lists it.

High: seen in this session. culm snapshot failed in the culm-watcher container with
'Option not found' until the option became conditional, and then saved a JPEG frame of
about 300 KB there, the size of the frames taken on the Mac. Versions between 7.1 and
9.0 were not run.
