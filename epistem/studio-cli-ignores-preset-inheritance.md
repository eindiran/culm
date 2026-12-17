+++
id = "studio-cli-ignores-preset-inheritance"
topic = "Bambu Studio's CLI does not resolve inherits or include in a preset"
confidence = "high"
recheck = "Run the stems' commands on a Mac with Bambu Studio installed."

[[stem]]
provenance = "command"
run = ".venv/bin/python tools/slice_probe.py"
output = '''
shipped presets: exit 0, Success. printer start G-code: absent, filament_density: 0, curr_bed_type: Cool Plate, slice_info: <metadata key="printer_model_id" value=""/>
flattened presets: exit 0, Success. printer start G-code: present, filament_density: 1.26, curr_bed_type: Cool Plate, slice_info: <metadata key="printer_model_id" value=""/>
'''
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "command"
run = "/Applications/BambuStudio.app/Contents/MacOS/BambuStudio --help | head -1"
output = '''
BambuStudio-02.09.01.70:
'''
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "measurement"
instrument = "Python comparison of the CONFIG_BLOCK and the start section of two plate_1.gcode files"
method = "Bambu Studio 02.09.01.70: a cube sliced in the window against a 20 mm cube sliced by the command line, both with Bambu Lab H2S 0.4 nozzle, 0.24mm Standard @BBL H2S, Bambu PLA Basic @BBL H2S and Textured PEI Plate; the command line's presets merged by flatten in tools/slice_probe.py"
value = "12 of 613 shared settings differ; 14 of 444 start-section lines differ"
uncertainty = "exact counts from one pair of files"
samples = 1
by = "agent"
observed = "2026-12-16"
+++

The command line of Bambu Studio 02.09.01.70 uses only the keys written in a preset file
given to --load-settings or --load-filaments. It does not load the preset named by
inherits or the templates named by include; [its wiki
page](https://github.com/bambulab/BambuStudio/wiki/Command-Line-Usage) asks for full
configs. With the H2S presets as the app bundle ships them, a slice exits 0 and reports
Success, and its G-code has the generic start G-code and filament_density 0. With copies
in which inherits and include are merged into one file, the G-code has the H2S start
G-code and the filament's density.

High for the two outcomes: tools/slice_probe.py ran both slices in this session. The
merge order the script uses (a preset's own keys over include over inherits) was
compared once with a slice from the Bambu Studio window, with the same three H2S presets
and plate type. Of the 613 settings in both G-code files 12 differed, none a
temperature, a speed or a G-code template: prime tower and flush settings that apply to
several filaments, the filament colour, AMS drying values, and two values the window
fills in from the printer. The start G-code differed only in its M73 progress lines and
in the G29 region, which follows the model's footprint.
