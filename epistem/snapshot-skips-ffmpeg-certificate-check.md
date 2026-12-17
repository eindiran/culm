+++
id = "snapshot-skips-ffmpeg-certificate-check"
topic = "bambu snapshot runs ffmpeg without its certificate check"
confidence = "medium"
assessed = "2026-12-16"
judged = "950875404aaa7b03"
recheck = "Run the recheck of ffmpeg-rejects-printer-certificate. If ffmpeg accepts the certificate with -ca_file, pass the CA file and drop -tls_verify 0. Ask the user whether an unverified camera connection is acceptable."

[[stem]]
provenance = "record"
id = "ffmpeg-rejects-printer-certificate"

[[stem]]
provenance = "record"
id = "h2s-rtsp-redirects-plain-scheme"

[[stem]]
provenance = "record"
id = "ffmpeg-tls-verify-option-differs"
+++

bambu snapshot runs ffmpeg with its certificate check off: with -tls_verify 0 where that
ffmpeg has the option, and with nothing where it does not check by itself. The camera
connection is encrypted but does not prove that the printer is on the other end. The
command takes the stream's address from a status report it reads over the MQTT session,
which does verify the printer's certificate.

Medium: a default chosen while building the command on 2026-12-16, which the user has
not reviewed. ffmpeg cannot verify the certificate, and a relay that verifies it for
ffmpeg fails on the printer's redirect. The alternative not built is an RTSP client in
Python that verifies the certificate and hands ffmpeg the H.264 data, which is a few
hundred lines of protocol code for one frame.
