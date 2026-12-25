+++
id = "moonraker-upload-answer-has-no-result"
topic = "Moonraker's answer to a file upload has no result key"
confidence = "high"
recheck = "Run the stems' run lines against a Moonraker, with MOONRAKER_URL set to its address and a file probe.gcode in the directory."

[[stem]]
provenance = "command"
run = "curl -sS -m 20 -w '\\n%{http_code}\\n' -F root=gcodes -F print=false -F file=@probe.gcode \"$MOONRAKER_URL/server/files/upload\" | jq -R 'fromjson? // . | if type == \"object\" then keys else . end' -c"
output = '''
["action","item","print_queued","print_started"]
201
'''
observed = "2026-12-19"
expires = "2027-01-18"

[[stem]]
provenance = "command"
run = "curl -sS -m 20 -w '\\n%{http_code}\\n' -X DELETE \"$MOONRAKER_URL/server/files/gcodes/probe.gcode\" | jq -R 'fromjson? // . | if type == \"object\" then keys else . end' -c"
output = '''
["result"]
200
'''
observed = "2026-12-19"
expires = "2027-01-18"
+++

Moonraker answers POST /server/files/upload with status 201 and the object that
describes the upload itself: action, item, print_started and print_queued. Its other
answers, such as the one to the DELETE of that file, are 200 with the object under
result.

High: both answers were read in this session from the Moonraker of the
virtual-klipper-printer image, API version 1.5.0. Before that, culm upload stored the
file and then failed on the answer.
