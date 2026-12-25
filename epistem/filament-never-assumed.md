+++
id = "filament-never-assumed"
topic = "culm assumes no filament material for a slice or a print"
confidence = "high"
assessed = "2026-12-24"
judged = "ea63331e1fe40756"
recheck = "Run the stems' run lines. Ask the user before culm takes a material that neither they nor the printer named."

[[stem]]
provenance = "message"
who = "the project's user"
where = "the session that added the check, 2026-12-24"
quote = "the model assumed that the filament was PLA and used PLA temps without asking"
observed = "2026-12-24"
expires = "2027-01-23"

[[stem]]
provenance = "command"
run = 'jq -c .default_filament_profile "/Applications/BambuStudio.app/Contents/Resources/profiles/BBL/machine/Bambu Lab H2S 0.4 nozzle.json"'
output = '''
["Bambu PLA Basic @BBL H2S"]
'''
observed = "2026-12-24"
expires = "2027-01-23"

[[stem]]
provenance = "command"
run = "grep -rhA1 default_filament_profile resources/profiles/*/machine | grep -oE '\\b(PLA|ABS|PETG|ASA|TPU)\\b' | sort | uniq -c"
output = '''
     17 ABS
      4 ASA
      8 PETG
    796 PLA
      3 TPU
'''
observed = "2026-12-24"
expires = "2027-01-23"
+++

culm picks no filament by itself. A slice needs a filament preset from the command line
or the config. A print needs the loaded material from the printer, Happy Hare or
Spoolman, and where none of them has it on record, from the user. An agent had printed
at PLA temperatures without asking what was loaded. The default_filament_profile of a
printer preset does not answer that: it is PLA for the H2S and for nearly all printer
presets of OrcaSlicer, counted in a checkout of its source at v2.5.4.

High: the user reported the print and chose this rule, and the defaults were read from
the slicers' presets.
