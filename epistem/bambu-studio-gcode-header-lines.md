+++
id = "bambu-studio-gcode-header-lines"
topic = "Print time and filament weight in the header of a Bambu Studio G-code"
confidence = "high"
recheck = "Slice a model with culm slice, then run the run lines of the command stems on its .gcode.3mf in place of ntfy-test.gcode.3mf."

[[stem]]
provenance = "command"
run = "unzip -p ntfy-test.gcode.3mf Metadata/plate_1.gcode | sed -n '2,7p'"
output = '''
; BambuStudio 02.09.01.70
; model printing time: 2m 50s; total estimated time: 8m 15s
; total layer number: 15
; total filament length [mm] : 542.89
; total filament volume [cm^3] : 1305.81
; total filament weight [g] : 1.65
'''
observed = "2026-12-19"
expires = "2027-01-18"

[[stem]]
provenance = "command"
run = "unzip -p ntfy-test.gcode.3mf Metadata/plate_1.gcode | grep -c -E '^; (estimated printing time|filament used \\[g\\])'"
output = '''
0
'''
observed = "2026-12-19"
expires = "2027-01-18"
+++

Bambu Studio 02.09.01.70 writes a plate's print time and filament weight in the first
lines of its G-code, as '; model printing time: 2m 50s; total estimated time: 8m 15s'
and '; total filament weight [g] : 1.65'. The file has no '; estimated printing time'
and no '; filament used [g]' line, which is where PrusaSlicer writes them.

High: read in this session from a file that culm slice made for the H2S.
