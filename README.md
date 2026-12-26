# [culm](https://en.wikipedia.org/wiki/Culm_(botany))

<img src="https://raw.githubusercontent.com/eindiran/culm/master/logo.svg" alt="A bamboo culm with a smiling face" width="96" align="right">

`culm` drives a 3D printer over the LAN: it slices models, checks, starts and follows print
jobs, saves camera frames, and notifies the user of what a job did.

The goal is to provide agentic control over printers in your homelab, with both a CLI and an MCP server.

Backends:

| Backend | Printer | Slicer |
| --- | --- | --- |
| `bambu` | [Bambu Lab](https://bambulab.com) in LAN Only mode with [Developer Mode](https://wiki.bambulab.com/en/knowledge-sharing/enable-developer-mode) | [Bambu Studio](https://github.com/bambulab/BambuStudio) or [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer) |
| `klipper` | [Klipper](https://www.klipper3d.org) behind [Moonraker](https://moonraker.readthedocs.io) | [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer) or [PrusaSlicer](https://github.com/prusa3d/PrusaSlicer) |
| `rrf` | [RepRapFirmware](https://github.com/Duet3D/RepRapFirmware) 2 or 3 on a Duet or similar board in standalone mode | [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer) or [PrusaSlicer](https://github.com/prusa3d/PrusaSlicer) |
| `prusalink` | [Prusa](https://www.prusa3d.com) CORE One, MK4, XL or MINI with [PrusaLink](https://help.prusa3d.com/article/prusa-connect-and-prusalink-explained_302608) on | [PrusaSlicer](https://github.com/prusa3d/PrusaSlicer) or [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer) |

## Install

```bash
uv tool install --python '>=3.12' 'culm[mcp]'
```

`pipx install 'culm[mcp]'` works too. The `mcp` extra is only for the MCP server. culm needs
Python 3.12 or newer, on macOS, Linux or Windows.

## Setup

`culm add-printer NAME HOST --backend BACKEND` adds a printer to
`~/.config/culm/config.toml`. `--printer NAME` or `$CULM_PRINTER` chooses one.

| Backend | Needs | Where |
| --- | --- | --- |
| `bambu` | Access code | `~/.config/culm/access_code`. The printer shows it under Settings > LAN Only |
| `bambu` | Printer preset | `machine` under `[slicer]` in the config, or `--machine`, such as `Bambu Lab H2S 0.4 nozzle` |
| `bambu` | USB drive | In the printer, which refuses uploads without one |
| `bambu` | Bambu Studio or OrcaSlicer | Installed: it slices, and its CA certificates verify the printer. `ca_file` in the config names another copy. `bambu_slicer = "orca"` under `[slicer]`, or `--slicer orca`, slices with OrcaSlicer |
| `bambu` | [ffmpeg](https://ffmpeg.org) | On `PATH` for `snapshot`, with LAN Only Liveview on at the printer |
| `klipper` | Access to Moonraker | This machine among Moonraker's [`trusted_clients`](https://moonraker.readthedocs.io/en/latest/configuration/#authorization), or its API key in the printer's `api_key_file` |
| `klipper` | `printer.cfg` | The sections [Moonraker requires](https://moonraker.readthedocs.io/en/latest/installation/#klipper-configuration-requirements) |
| `klipper` | Printer preset | `machine` in the printer's table, or `--machine`, such as `Voron 2.4 350 0.4 nozzle` |
| `rrf` | Password | `password_file` in the printer's table, for a board that has one set with `M551` |
| `rrf` | Printer preset | `machine` in the printer's table, or `--machine`, such as `Troodon 2.0 RRF 0.4 nozzle`, with `bed_type` where the preset names no build plate |
| `rrf` | Filament | `--loaded-filament` names it: the firmware does not know its material |
| `prusalink` | Password | `password_file` in the printer's table. The printer shows it under Settings > Network > PrusaLink |
| `prusalink` | Printer preset | `machine` in the printer's table, or `--machine`, such as `Prusa CORE One HF0.4 nozzle` |
| `prusalink` | USB drive | In the printer, which stores the uploads on it |
| All | OrcaSlicer | Installed, to slice with it. `orca_profiles` under `[slicer]` names `resources/profiles` in a checkout of its source at the app's version |
| `klipper`, `rrf`, `prusalink` | PrusaSlicer | Installed, with the printer added in its setup wizard. `slicer = "prusa"` in the printer's table, or `--slicer prusa`, slices with it. `machine` and `process` name its presets, and `bed_type` is left out |
| `klipper` | Filament | [Happy Hare](https://github.com/moggieuk/Happy-Hare)'s gate map, or the active spool in [Spoolman](https://github.com/Donkie/Spoolman). Without them `--loaded-filament` names it |
| `klipper` | Camera | A webcam with a snapshot address in Moonraker, or the printer's `snapshot_url`. `snapshot_key_file` holds the key of a camera that wants one as `X-Api-Key` |
| All | [ntfy](https://ntfy.sh) topic | `~/.config/culm/ntfy_topic`, for the watcher. Whoever knows the topic can read it |

[config.py](https://github.com/eindiran/culm/blob/master/src/culm/config.py) lists every key of the config.

## Commands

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

## Agents

`culm mcp` (requires the `mcp` extra) exposes each command as an MCP tool returning its
JSON document with `ok` (true where the CLI exits 0). Both require `culm` on `PATH`:

- Claude Code: `claude mcp add --scope user culm -- culm mcp`
- Antigravity: `agy plugin install https://github.com/eindiran/culm`
