+++
id = "klipper-pause-after-layer-lags-a-move"
topic = "Where a job stands once culm pause --after-layer has paused it"
confidence = "high"
recheck = "Print a G-code file with ;LAYER_CHANGE comments on the virtual-klipper-printer image, pause it with culm pause --after-layer 1, and compare file_position with the byte offset of the second comment."

[[stem]]
provenance = "command"
run = 'grep -b LAYER_CHANGE layers.gcode | sed -n 2p | cut -d: -f1; curl -s "$MOONRAKER_URL/printer/objects/query?virtual_sdcard" | jq .result.status.virtual_sdcard.file_position'
output = '''
439
489
'''
observed = "2026-12-25"
expires = "2027-01-24"
+++

culm pause --after-layer 1 paused a job of the simulated Klipper printer 50 bytes, one
move and one dwell, past the end of layer 1: the end was at byte 439 and
virtual_sdcard.file_position 489. culm asks for the position every 2 s, so a fast job is
further into the next layer.

High: run in this session against the virtual-klipper-printer image, Klipper 9ef7a5b.
The file was hand-written, with 0.2 s dwells between its moves.
