+++
id = "happy-hare-gate-for-a-tool"
topic = "Which gate Happy Hare prints a file's tool from"
confidence = "medium"
recheck = "On a printer with Happy Hare, query the objects mmu and gcode_macro _MMU_SOFTWARE_VARS through Moonraker, print a file that selects T0, and compare the gate it loads with ttg_map."

[[stem]]
provenance = "command"
run = "gh api 'repos/moggieuk/Happy-Hare/contents/extras/mmu/mmu.py?ref=883a01198a3ff3bff8fbacfdcdc638e4621a6061' -H 'Accept: application/vnd.github.raw' | grep -E \"^ +'(ttg_map|num_gates|gate|gate_status|gate_material|gate_color|gate_temperature|gate_filament_name)':\""
output = '''
            'num_gates': self.num_gates,
            'gate': self._next_gate if self._next_gate is not None else self.gate_selected,
            'ttg_map': self.ttg_map,
            'gate_status': self.gate_status,
            'gate_filament_name': self.gate_filament_name,
            'gate_material': self.gate_material,
            'gate_color': self.gate_color,
            'gate_temperature': self.gate_temperature,
'''
observed = "2026-12-24"
expires = "2036-12-24"

[[stem]]
provenance = "command"
run = "gh api 'repos/moggieuk/Happy-Hare/contents/extras/mmu/mmu_gate_maps.py?ref=b7c0a351c8dec7ff7f0c3a1dfb3b0ca94112703a' -H 'Accept: application/vnd.github.raw' | grep -E \"^ +'(ttg_map|gate_status|gate_material|gate_color|gate_temperature|gate_filament_name)':\""
output = '''
            'ttg_map': self.ttg_map,
            'gate_status': self.gate_status,
            'gate_filament_name': self.gate_filament_name,
            'gate_material': self.gate_material,
            'gate_color': self.gate_color,
            'gate_temperature': self.gate_temperature,
'''
observed = "2026-12-24"
expires = "2036-12-24"

[[stem]]
provenance = "command"
run = "gh api 'repos/moggieuk/Happy-Hare/contents/config/macros/mmu_software.cfg?ref=b7c0a351c8dec7ff7f0c3a1dfb3b0ca94112703a' -H 'Accept: application/vnd.github.raw' | grep -E 'set initial_tool = params|AUTOMAP=' | cut -c1-90"
output = '''
    {% set initial_tool = params.INITIAL_TOOL|default(0)|int %}
            MMU_SLICER_TOOL_MAP SKIP_AUTOMAP=1
            MMU_SLICER_TOOL_MAP TOOL={t} TEMP={tool_temps[t]} MATERIAL='{tool_materials[t]
'''
observed = "2026-12-24"
expires = "2036-12-24"

[[stem]]
provenance = "command"
run = "gh api 'repos/moggieuk/Happy-Hare/contents/extras/mmu/mmu_gate_maps.py?ref=b7c0a351c8dec7ff7f0c3a1dfb3b0ca94112703a' -H 'Accept: application/vnd.github.raw' | grep 'MMU_TTG_MAP TOOL=%d GATE=%d' | head -1"
output = '''
                        self.mmu.wrap_gcode_command("MMU_TTG_MAP TOOL=%d GATE=%d QUIET=1" % (tool, gn))
'''
observed = "2026-12-24"
expires = "2036-12-24"
+++

Tool N of a file prints from gate ttg_map[N] of the status of the printer object mmu,
whose lists gate_status, gate_material, gate_color and gate_temperature describe each
gate. The names are the same in versions 3 and 4. The macro MMU_START_SETUP takes the
first tool from INITIAL_TOOL, 0 by default. When the variable automap_strategy of the
macro _MMU_SOFTWARE_VARS is not none, that macro has Happy Hare rewrite ttg_map for each
tool by the filament's name, material or color, so the map read before the print does
not tell the gate.

Medium: read in the source and the macros of both versions.
