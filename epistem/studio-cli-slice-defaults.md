+++
id = "studio-cli-slice-defaults"
topic = "Bed type and printer model id in a Bambu Studio CLI slice for the H2S"
confidence = "high"
recheck = "Run the stems' commands on a Mac with Bambu Studio installed."

[[stem]]
provenance = "command"
run = '.venv/bin/python tools/slice_probe.py | grep "^flattened"'
output = '''
flattened presets: exit 0, Success. printer start G-code: present, filament_density: 1.26, curr_bed_type: Cool Plate, slice_info: <metadata key="printer_model_id" value=""/>
'''
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "command"
run = "jq -c '{default_bed_type, model_id}' \"/Applications/BambuStudio.app/Contents/Resources/profiles/BBL/machine/Bambu Lab H2S.json\""
output = '''
{"default_bed_type":"Textured PEI Plate","model_id":"O1S"}
'''
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "record"
id = "h2s-prints-command-line-slice"
+++

A slice made by the command line of Bambu Studio 02.09.01.70 with the H2S presets takes
Cool Plate as curr_bed_type, where the H2S model file names Textured PEI Plate as its
default bed type. The option --curr-bed-type "Textured PEI Plate" sets it. The slice has
an empty printer_model_id in Metadata/slice_info.config, where the H2S model id is O1S.

High: tools/slice_probe.py printed the two values in this session, and a slice with
--curr-bed-type given had the value in its G-code; that run is not in a stem. An H2S
printed a file with the empty printer_model_id (h2s-prints-command-line-slice).
