+++
id = "studio-cli-takes-merged-custom-presets"
topic = "Bambu Studio's CLI slices with a custom preset merged with its parent"
confidence = "high"
assessed = "2026-12-17"
judged = "35612e244a7623a5"
recheck = "Write a process preset file with inherits naming a shipped H2S process preset and one changed setting, run .venv/bin/culm slice MODEL --process FILE --json, and read the setting from the G-code's config block in the sliced file."

[[stem]]
provenance = "measurement"
instrument = "culm.slicer.slice_model with its preset lookup extended to the user's Bambu Studio presets, and culm's read_job on the sliced file"
method = "Sliced the tile with a preset saved in Bambu Studio that inherits 0.20mm Standard @BBL H2S and sets 12 walls and 45% zig-zag infill"
value = "no warning; the G-code's config block has wall_loops 12, sparse_infill_density 45%, sparse_infill_pattern zig-zag and the preset's name as print_settings_id; 2.19 g of filament against 1.65 g with the shipped preset; culm check found no problem"
uncertainty = "one slice"
samples = 1
by = "agent"
observed = "2026-12-17"

[[stem]]
provenance = "measurement"
instrument = ".venv/bin/culm slice MODEL --process FILE --json, and grep on the G-code in the sliced file"
method = "Sliced the tile with a new preset file that inherits 0.24mm Standard @BBL H2S and sets wall_loops 3, sparse_infill_density 20% and sparse_infill_pattern gyroid"
value = "exit 0, no warning or problem; changes lists the three settings; the G-code has layer_height 0.24, wall_loops 3, sparse_infill_density 20%, sparse_infill_pattern gyroid, the file's name as print_settings_id and 13 layers, where the shipped 0.20 mm preset gave 15; 1.88 g"
uncertainty = "one slice"
samples = 1
by = "agent"
observed = "2026-12-17"

[[stem]]
provenance = "measurement"
instrument = "culm print and culm watch --job, the watcher's event log, and a camera frame"
method = "Printed the tile sliced with the new preset file on the H2S, PLA on the Textured PEI Plate"
value = "started with result SUCCESS; watch ended on FINISH at layer 13 of 13 with print_error 0 after 9 minutes; the watcher logged job_finished with layers 13; the frame shows the tile whole at the center of the plate"
uncertainty = "one print, of a 3 mm tile"
samples = 1
by = "agent"
observed = "2026-12-17"
+++

The command line of Bambu Studio 02.09.01.70 slices with a process preset that is not
one it ships, when the preset is given as one file with its parent merged in. That holds
for a preset the user saved in Bambu Studio, which is a file under the user directory
with from User, its own name, inherits naming a shipped preset and the settings that
differ, and for a file of that shape written by hand. The G-code's config block has the
preset's settings and its name as print_settings_id, and the slice reports no warning.
culm slice therefore takes such a preset by its name or by the path of its file.

High: two slices of one 30 mm tile in this session, each read back from the G-code, and
one print of the tile sliced with the new preset file, which finished whole. Only
process presets were tried. A custom filament or printer preset goes the same way
through the code and was not sliced with.
