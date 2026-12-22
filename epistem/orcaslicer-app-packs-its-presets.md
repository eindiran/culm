+++
id = "orcaslicer-app-packs-its-presets"
topic = "OrcaSlicer 2.5.4 ships its presets as packed .opc files"
confidence = "high"
recheck = 'command ls "$ORCA_APP/Resources/profiles" | grep -E "^(Voron|blacklist)"; after an OrcaSlicer update, see whether Voron.json is back'

[[stem]]
provenance = "command"
run = 'command ls "$ORCA_APP/Resources/profiles" | grep -E "^(Voron|blacklist)"'
output = '''
Voron
Voron.opc
blacklist.json
'''
observed = "2026-12-22"
expires = "2027-01-21"

[[stem]]
provenance = "command"
run = 'defaults read "$ORCA_APP/Info.plist" CFBundleShortVersionString'
output = '''
2.5.4
'''
observed = "2026-12-22"
expires = "2027-01-21"

[[stem]]
provenance = "command"
run = 'git -C "$ORCA_PROFILES" describe --tags; command ls "$ORCA_PROFILES" | grep -E "^Voron"; command ls "$ORCA_PROFILES/Voron/machine" | grep -F "2.4 350 0.4"'
output = '''
v2.5.4
Voron
Voron.json
Voron 2.4 350 0.4 nozzle.json
'''
observed = "2026-12-22"
expires = "2027-01-21"
+++

The app bundle of OrcaSlicer 2.5.4 holds each vendor's presets as one binary file,
profiles/VENDOR.opc. The vendor directories hold bed models and images, and the only
JSON file beside them is blacklist.json. The app of 2.3.2 held an index VENDOR.json and
one JSON file per preset. The source at the tag v2.5.4 still has that layout under
resources/profiles, so culm reads the presets from a checkout of the source, which the
config names in slicer.orca_profiles.

High: listed in the installed app and in a checkout of the tag in this session. The
layout of 2.3.2 was seen in the app before it was replaced, and no copy of it is kept.
