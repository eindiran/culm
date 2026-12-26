# Commands

| Command | Does |
| --- | --- |
| `culm printers` | Lists the printers of the config |
| `culm add-printer NAME HOST` | Adds a printer to the config |
| `culm slice MODEL --filament PRESET` | Slices an STL or 3MF into `MODEL.gcode.3mf` (`bambu`) or `MODEL.gcode` (any other) and checks the result |
| `culm presets KIND` | Lists the machine, process or filament presets |
| `culm status` | Prints firmware, state, temperatures and filaments, and why the printer cannot take a job |
| `culm files` | Lists the files in the printer's storage. `--delete NAME` deletes one |
| `culm check FILE` | Lists what keeps the printer from starting a sliced file. `--loaded-filament TYPE`, here and for `print`, names a filament the printer does not know |
| `culm print FILE --user-approved` | Runs the same checks, uploads the file, starts the print |
| `culm watch` | Follows a job until the printer is idle. `--job NAME` waits for the job `print` named |
| `culm pause`, `resume`, `stop` | Controls the current job. `pause --after-layer 1` pauses once the first layer is done (`klipper`, `rrf`) |
| `culm home` | Homes every axis (`klipper`) |
| `culm level` | Runs `Z_TILT_ADJUST` or `QUAD_GANTRY_LEVEL` and prints the probed ranges (`klipper`) |
| `culm snapshot [IMAGE]` | Saves one camera frame as a `.jpg` file, or for `bambu` a `.png`. Not for `rrf` and `prusalink` |
| `culm watcher` | Follows the printer until stopped: logs each job's events with a camera frame and notifies |
| `culm events` | Prints the last events of the watcher's log on this machine |
| `culm mcp` | Serves these commands to agents as MCP tools over stdio |

`culm COMMAND --help` lists a command's options.
