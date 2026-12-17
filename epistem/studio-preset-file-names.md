+++
id = "studio-preset-file-names"
topic = "Bambu Studio preset files are not always named after their preset"
confidence = "high"
recheck = "Run the stem commands against the installed Bambu Studio."

[[stem]]
provenance = "command"
run = "jq -r '.filament_list[] | select(.name | contains(\"/\")) | \"\\(.name) -> \\(.sub_path)\"' /Applications/BambuStudio.app/Contents/Resources/profiles/BBL.json | head -2"
output = '''
Bambu Support For PA/PET @base -> filament/Bambu Support For PA PET @base.json
Bambu Support For PA/PET @BBL A1 -> filament/Bambu Support For PA PET @BBL A1.json
'''
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "command"
run = "for k in machine process filament; do printf '%s %s\\n' \"$k\" \"$(jq --arg k \"$k\" '[.[$k + \"_list\"][] | select((.sub_path | split(\"/\") | last | rtrimstr(\".json\")) != .name)] | length' /Applications/BambuStudio.app/Contents/Resources/profiles/BBL.json)\"; done"
output = '''
machine 0
process 0
filament 57
'''
observed = "2026-12-16"
expires = "2027-01-15"
+++

Bambu Studio stores a shipped preset whose name has a slash in a file whose name has a
space in its place, and the preset's inherits key names the parent with the slash. The
index file Resources/profiles/BBL.json lists every shipped preset with its name and the
sub_path of its file, in machine_model_list, machine_list, process_list and
filament_list. A lookup by '<name>.json' misses those presets.

High: read from Bambu Studio 02.09.01.70 in this session. Only filament presets have
such names in this version. bambu presets filament --machine failed on one of them until
the lookup went through the index.
