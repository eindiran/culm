# Setup

`culm add-printer NAME HOST --backend BACKEND` adds a printer to
`~/.config/culm/config.toml`. `--printer NAME` or `$CULM_PRINTER` chooses one.

## `bambu`

| Needs | Where |
| --- | --- |
| Access code | `~/.config/culm/access_code`. The printer shows it under Settings > LAN Only |
| Printer preset | `machine` under `[slicer]` in the config, or `--machine`, such as `Bambu Lab H2S 0.4 nozzle` |
| USB drive | In the printer, which refuses uploads without one |
| Bambu Studio or OrcaSlicer | Installed: it slices, and its CA certificates verify the printer. `ca_file` in the config names another copy. `bambu_slicer = "orca"` under `[slicer]`, or `--slicer orca`, slices with OrcaSlicer |
| [ffmpeg](https://ffmpeg.org) | On `PATH` for `snapshot`, with LAN Only Liveview on at the printer |

## `klipper`

| Needs | Where |
| --- | --- |
| Access to Moonraker | This machine among Moonraker's [`trusted_clients`](https://moonraker.readthedocs.io/en/latest/configuration/#authorization), or its API key in the printer's `api_key_file` |
| `printer.cfg` | The sections [Moonraker requires](https://moonraker.readthedocs.io/en/latest/installation/#klipper-configuration-requirements) |
| Printer preset | `machine` in the printer's table, or `--machine`, such as `Voron 2.4 350 0.4 nozzle` |
| Filament | [Happy Hare](https://github.com/moggieuk/Happy-Hare)'s gate map, or the active spool in [Spoolman](https://github.com/Donkie/Spoolman). Without them `--loaded-filament` names it |
| Bambu Studio | Installed, to slice with it. `slicer = "studio"` in the printer's table, or `--slicer studio`, slices with it. Its presets for other makers' printers name no build plate, so set `bed_type` |
| Camera | A webcam with a snapshot address in Moonraker, or the printer's `snapshot_url`. `snapshot_key_file` holds the key of a camera that wants one as `X-Api-Key` |

## `rrf`

| Needs | Where |
| --- | --- |
| Password | `password_file` in the printer's table, for a board that has one set with `M551` |
| Printer preset | `machine` in the printer's table, or `--machine`, such as `Troodon 2.0 RRF 0.4 nozzle`, with `bed_type` where the preset names no build plate |
| Filament | `--loaded-filament` names it: the firmware does not know its material |

## `prusalink`

| Needs | Where |
| --- | --- |
| Password | `password_file` in the printer's table. The printer shows it under Settings > Network > PrusaLink |
| Printer preset | `machine` in the printer's table, or `--machine`, such as `Prusa CORE One HF0.4 nozzle` |
| USB drive | In the printer, which stores the uploads on it |

## `klipper`, `rrf` and `prusalink`

| Needs | Where |
| --- | --- |
| PrusaSlicer | Installed, with the printer added in its setup wizard. `slicer = "prusa"` in the printer's table, or `--slicer prusa`, slices with it. `machine` and `process` name its presets, and `bed_type` is left out |

## All backends

| Needs | Where |
| --- | --- |
| OrcaSlicer | Installed, to slice with it. `orca_profiles` under `[slicer]` names `resources/profiles` in a checkout of its source at the app's version |
| [ntfy](https://ntfy.sh) topic | `~/.config/culm/ntfy_topic`, for the watcher. Whoever knows the topic can read it |

[config.py](https://github.com/eindiran/culm/blob/master/src/culm/config.py) lists every key of the config.
