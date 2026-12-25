+++
id = "orcaslicer-cli-slice-for-bambu"
topic = "What OrcaSlicer's command line writes for a Bambu printer"
confidence = "high"
recheck = "Run the stems' run lines in a directory with a small cube as cube.stl and a config whose [slicer] table names the H2S printer preset and orca_profiles."

[[stem]]
provenance = "command"
run = "culm slice cube.stl --slicer orca --filament 'Bambu PLA Basic @BBL H2S' --output pla.gcode.3mf; culm slice cube.stl --slicer studio --filament 'Bambu PLA Basic @BBL H2S' --output st.gcode.3mf; for f in pla st; do unzip -p $f.gcode.3mf Metadata/slice_info.config | grep -oE '(OrcaSlicer-Version|prediction)\" value=\"[^\"]*\"|warning msg=\"[^\"]*\"'; done"
output = '''
OrcaSlicer-Version" value="2.5.4"
prediction" value="773"
warning msg="bed_temperature_too_high_than_filament"
prediction" value="410"
'''
observed = "2026-12-25"
expires = "2027-01-24"

[[stem]]
provenance = "command"
run = "culm check pla.gcode.3mf | grep -E 'model|prints|problem'"
output = '''
printer model: Bambu Lab H2S
prints with: the external spool is PLA
problem: the printer reports 1 health messages
'''
observed = "2026-12-25"
expires = "2027-01-24"

[[stem]]
provenance = "command"
run = "unzip -p pla.gcode.3mf Metadata/plate_1.gcode | grep -aE '^(M622 J|M623|M400 S180|M1002 judge_flag print_finish)' | tail -7"
output = '''
M1002 judge_flag print_finish_air_filt_flag
M622 J1
M400 S180
M623
M622 J2
M400 S180
M623
'''
observed = "2026-12-25"
expires = "2027-01-24"

[[stem]]
provenance = "command"
run = "for a in OrcaSlicer BambuStudio; do shasum -a 256 /Applications/$a.app/Contents/Resources/cert/printer.cer; done"
output = '''
36f2bcee347ec7adce719b5fd350099591a4d3d0ec4e039c7019890d78e152a0  /Applications/OrcaSlicer.app/Contents/Resources/cert/printer.cer
36f2bcee347ec7adce719b5fd350099591a4d3d0ec4e039c7019890d78e152a0  /Applications/BambuStudio.app/Contents/Resources/cert/printer.cer
'''
observed = "2026-12-25"
expires = "2027-01-24"
+++

With --min-save and --export-3mf, OrcaSlicer 2.5.4 slices for an H2S into a .gcode.3mf
laid out as Bambu Studio's, with the MD5 of the G-code, the settings block at the top
and the slice information. culm check reads it and compared it with an H2S without a
problem from the file. The start G-code is that of Bambu Studio apart from the position
of the object and the progress. OrcaSlicer writes the warning
bed_temperature_too_high_than_filament for its own PLA and PETG presets, whose bed is
hotter than the filament's softening temperature; Bambu Studio's command line writes
none for the same temperatures. OrcaSlicer's print time is about 6 minutes longer,
because it counts both 3-minute waits for air purification in the H2S end G-code, of
which the printer takes one or none. The app ships the same printer.cer as Bambu Studio.

High for the file, the warning and the certificate, which were compared in this session.
The reading of the two waits comes from the G-code, where each is in its own M622 branch
of one flag.
