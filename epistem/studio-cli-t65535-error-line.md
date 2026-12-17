+++
id = "studio-cli-t65535-error-line"
topic = "The 'Invalid T command (T65535)' line in a Bambu Studio CLI slice"
confidence = "high"
recheck = "Run the stem's command on a Mac with Bambu Studio installed."

[[stem]]
provenance = "command"
run = "grep -o 'pull back filament to AMS\\\\nM620 S65535\\\\nT65535' \"/Applications/BambuStudio.app/Contents/Resources/profiles/BBL/machine/Bambu Lab H2S 0.4 nozzle template machine_end_gcode.json\""
output = '''
pull back filament to AMS\nM620 S65535\nT65535
'''
observed = "2026-12-16"
expires = "2027-01-15"
+++

For every H2S slice, the command line of Bambu Studio 02.09.01.70 logs the error line
'GCodeProcessor.cpp process_T Invalid T command (T65535)' and still reports Success.
T65535 is in the end G-code template that Bambu Studio ships for the H2S, under 'pull
back filament to AMS', and a slice exported from the Bambu Studio window has the same
line in its G-code.

High: the line was logged by each slice in this session, the template was read, and the
G-code of one window slice and one command-line slice each had the command twice.
