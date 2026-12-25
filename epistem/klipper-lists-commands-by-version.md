+++
id = "klipper-lists-commands-by-version"
topic = "Where Klipper lists the commands it has, by version"
confidence = "high"
recheck = "Read get_status and _handle_help in klippy/gcode.py and klippy/webhooks.py of the version in question."

[[stem]]
provenance = "command"
run = "curl -sfL https://raw.githubusercontent.com/Klipper3d/klipper/97a5b39aa/klippy/gcode.py | grep -c 'def get_status'"
output = '''
0
'''
observed = "2026-12-25"
expires = "2036-12-25"

[[stem]]
provenance = "command"
run = "curl -sfL https://raw.githubusercontent.com/Klipper3d/klipper/97a5b39aa/klippy/gcode.py | grep -n 'gcode_help\\|Unknown command'"
output = '''
106:        self.gcode_help = {}
140:            self.gcode_help[cmd] = desc
158:        return dict(self.gcode_help)
292:        gcmd.respond_info('Unknown command:"%s"' % (cmd,))
351:            if cmd in self.gcode_help:
352:                cmdhelp.append("%-10s: %s" % (cmd, self.gcode_help[cmd]))
'''
observed = "2026-12-25"
expires = "2036-12-25"

[[stem]]
provenance = "command"
run = "curl -sfL https://raw.githubusercontent.com/Klipper3d/klipper/f7e0207/klippy/gcode.py | grep -n -A1 'def get_status\\|commands = {cmd'"
output = '''
176:    def get_status(self, eventtime):
177-        return {'commands': self.status_commands}
--
179:        commands = {cmd: {} for cmd in self.gcode_handlers}
180-        for cmd in self.gcode_help:
'''
observed = "2026-12-25"
expires = "2036-12-25"
+++

A newer Klipper lists every command and macro under commands of the printer object
gcode, as f7e0207 does, though only the few that still work once it has shut down.
Klipper v0.10.0-571 (commit 97a5b39aa) has no such status. Its /printer/gcode/help lists
the commands that were registered with a help text, macros included. Of the commands in
its source whose name is a word, those without one are ABORT, ACCEPT, ADJUSTED, NEXT,
TESTZ, SET_DISPLAY_GROUP and those of the filament width sensors. Klipper answers a
command it does not have with Unknown command and goes on with the file.

High: read in the source of both versions, and an unknown command did not end a job in
either the simulator or a user's print.
