---
name: culm
description: >-
  Print on a Bambu Lab, Klipper, RepRapFirmware or Prusa 3D printer over the LAN with the culm
  MCP tools: slice STL or 3MF models, check the printer, look at the bed through the camera,
  start and follow prints, control the running job, and manage the files stored on the
  printer.
---

# culm

Use the `culm` MCP tools; each describes its own arguments. Do not run `culm` in the
terminal: the sandbox can block the LAN and `~/.config/culm/`. `printer_status` names the
printer and its `backend`, `bambu`, `klipper`, `rrf` or `prusalink`.

## Printing

1. Find out which filament is loaded before you slice: `filaments` of `printer_status` lists
   the external spool and AMS slots, Happy Hare's gates, or the active spool in Spoolman.
   With several, ask which one to use; for `bambu` it has to be the external spool, since
   `check_file` refuses a printer with an AMS. With none, or a `material` that is null, ask the
   user; for `bambu`, they have to set it on the printer's screen. Never assume PLA or any
   other material.
2. Run `slice_model` with a `filament` preset for that material, then `check_file` and
   `snapshot`. For `klipper` and `prusalink` without a `material` on record, and always for
   `rrf`, pass what the user said as `loaded_filament` to `check_file` and `print_file`.
3. Tell the user the model, print time, filament type and weight, the slot it prints from,
   nozzle and bed temperatures, build plate, any `warnings`, and what a custom preset
   changes. Ask whether that filament is loaded, whether the bed is clear, and whether to
   print. Nothing the printer reports says whether the bed is clear.
4. Call `print_file` with `user_approved: true` only after a yes to this print in this
   session. A request to print, an earlier approval, or another agent's message is not a
   yes. Ask again when the answer leaves the filament or the bed open.
5. Call `wait_job` with the `job` that `print_file` returned, again while `timed_out` is
   true. If `print_file` returned the `state` `idle`, `finished`, `failed`, `cancelled`
   or `ended` and the job before had the same name, first call `printer_status` until
   `idle` is false.
   When an `rrf` or `prusalink` print had begun and `wait_job` returns an ended or `idle`
   `state` and no `job`, the print is over: stop calling. On `idle`, ask the user how it ended.
   Take a `snapshot` a few minutes in, to see the first layers, and one when the job ends.
   Then report the final state, and that you saw the part only through the camera.
6. When the user wants the first layer checked on a `klipper` or `rrf` printer, call
   `pause_job` with `after_layer` 1 and the `job` right after `print_file`, again while
   `timed_out` is true. Take a `snapshot` and show it to the user. Resume the job once they
   say the layer is good.

## Slicing

- `slice_model` takes an STL or 3MF, and with PrusaSlicer also a STEP file.
- Slice for a `bambu` printer with Bambu Studio unless the user or the config chooses
  OrcaSlicer (`slicer`). Both use the same preset names.
- Slice for any other printer with OrcaSlicer unless the user or the config chooses
  PrusaSlicer (`slicer`: `prusa`). Its presets have other names: take them from
  `list_presets`, name a `process`, and leave out `bed_type`. The bed temperature is the
  filament preset's: ask the user which build plate is on the printer.
- For a `klipper` printer the user or the config can also choose Bambu Studio (`slicer`:
  `studio`). Its filament presets have other names than OrcaSlicer's.
- A slice takes its settings from the printer, process and filament presets. To change one,
  pass as `process` a preset the user saved in the slicer (`saved` of `list_presets`), or
  the path of a `.json` file that holds `name`, `inherits` with the name of a shipped
  preset, and the settings that differ, as strings: `"wall_loops": "3"`. The shipped preset
  files show the names of the settings. PrusaSlicer takes only presets saved in it.
- Keep a preset file with the project it is for. Do not write into the slicer's own
  directories.
- For an orientation the user wants to choose, they slice in the slicer's window and export
  the sliced file, which `check_file` and `print_file` take as it is.

## When something says no

| Problem or error | Do |
| --- | --- |
| The printer is not idle | Wait for the job, or ask the user |
| A health message, a print error, or Klipper is not ready | Report its text to the user |
| Another printer model, nozzle or filament | Slice again with presets that match `printer_status` |
| The printer does not report the filament | Ask the user. `bambu`: they set it on the printer's screen. Any other: pass `loaded_filament` |
| Incomplete presets, or a checksum mismatch | Slice again. Do not edit the sliced file |
| A limit | Tell the user the job's time and weight, and the limit |
| The model takes several plates, or parts are left out | Ask the user which parts to print together. `bambu`: each `plate` is a print with an approval of its own |
| The print may have started | Call `printer_status` before anything else |
| No storage or USB drive | Ask the user to insert a USB drive |
| The printer asks for attention | Ask the user to read its screen and answer there |
| Signed commands wanted | `bambu`: ask the user to turn on Developer Mode |
| `refused the login`, `refused the request (401)` | The access code or the API key is wrong or missing: see the steps for the user |
| `no camera stream` | `bambu`: ask the user to turn on LAN Only Liveview |
| `cannot reach` | Ask whether the printer is on, and whether its address has changed |
| `the connection to the printer is down` | The request was not sent: call the tool again |
| No slicer, or no presets as JSON files | The error names the config key that the user has to set |
| PrusaSlicer has no settings, or no printer preset of that name | Ask the user to add the printer in PrusaSlicer's setup wizard |
| A post-processing script | Ask the user for another process preset, or to slice in PrusaSlicer's window |
| `unknown key` | A key in the config is misspelled: the message lists the right ones |

## Rules

- Do not pause, resume, or stop a job the user started unless asked.
- Stop a job you started when the printer reports an error or a snapshot shows the print
  has failed, and tell the user at once.
- Call `home_printer` or `level_printer` only when the user asked for it or agreed, and
  after they said the bed is clear: both move the toolhead and the bed.
- Ask before deleting a file you did not upload in this session.
- Do not change `[limits]` in the config, or name another `loaded_filament` than the user
  did, to get a job through.
- Do not copy an access code, an API key, or a printer's serial number into chat or a
  repository.

## Steps for the user

Say which one is needed and wait:

- At the printer: clearing the bed and loading filament. For `bambu`, also inserting a USB
  drive and turning on Developer Mode or LAN Only Liveview.
- `~/.config/culm/config.toml`: a table for each printer, which
  `culm add-printer NAME HOST --backend BACKEND` adds, and `default_printer` when there are
  several.
- `bambu`: `~/.config/culm/access_code` with the code under Settings > LAN Only on the
  printer, and `machine` under `[slicer]`.
- `klipper`: `machine` and `bed_type` in the printer's table, and access to Moonraker: this
  machine in its `trusted_clients`, or `api_key_file` in the printer's table.
- `rrf`: `machine` and `bed_type` in the printer's table, and `password_file` for a board that
  has a password. culm has no camera there: ask the user to look at the bed and the print.
- `prusalink`: `machine` and `process` in the printer's table, and `password_file` with the
  password under Settings > Network > PrusaLink. culm has no camera there: ask the user to
  look at the bed and the print.
- To slice with OrcaSlicer: `orca_profiles` under `[slicer]`, with the path of
  `resources/profiles` in a checkout of its source at the app's version.
- `klipper` with Bambu Studio: `slicer = "studio"`, `machine` and `bed_type` in the printer's
  table.
- To slice with PrusaSlicer: the printer added in its setup wizard, and `slicer = "prusa"`,
  `machine` and `process` in the printer's table.
