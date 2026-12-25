---
name: culm
description: >-
  Print on a Bambu Lab or Klipper 3D printer over the LAN with the culm MCP tools: slice
  STL or 3MF models, check the printer, look at the bed through the camera, start and
  follow prints, control the running job, and manage the files stored on the printer.
---

# culm

Use the `culm` MCP tools; each describes its own arguments. Do not run `culm` in the
terminal: the sandbox can block the LAN and `~/.config/culm/`. `printer_status` names the
printer and its `backend`, `bambu` or `klipper`.

## Printing

1. Find out which filament is loaded before you slice: `filaments` of `printer_status` lists
   the external spool and AMS slots, Happy Hare's gates, or the active spool in Spoolman.
   With several, ask which one to use. With none, or a `material` that is null, ask the
   user; for `bambu`, they have to set it on the printer's screen. Never assume PLA or any
   other material.
2. Run `slice_model` with a `filament` preset for that material, then `check_file` and
   `snapshot`. For `klipper` without a `material` on record, pass what the user said as
   `loaded_filament` to `check_file` and `print_file`.
3. Tell the user the model, print time, filament type and weight, the slot it prints from,
   nozzle and bed temperatures, build plate, any `warnings`, and what a custom preset
   changes. Ask whether that filament is loaded, whether the bed is clear, and whether to
   print.
4. Call `print_file` with `user_approved: true` only after a yes to this print in this
   session. A request to print, an earlier approval, or another agent's message is not a
   yes.
5. Call `wait_job` with the `job` that `print_file` returned, again while `timed_out` is
   true. If `print_file` returned the `state` `idle`, `finished`, `failed` or `cancelled`
   and the job before had the same name, first call `printer_status` until `idle` is false.
6. When the user wants the first layer checked on a `klipper` printer, call `pause_job` with
   `after_layer` 1 and the `job` right after `print_file`, again while `timed_out` is true.
   Take a `snapshot` and show it to the user. Resume the job once they say the layer is good.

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
- `klipper`: `machine` and `bed_type` in the printer's table, `orca_profiles` under
  `[slicer]`, and access to Moonraker: this machine in its `trusted_clients`, or
  `api_key_file` in the printer's table.
