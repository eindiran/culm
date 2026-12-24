---
name: culm
description: >-
  Print on a Bambu Lab 3D printer over the LAN with the culm MCP tools: slice STL or
  3MF models, check the printer, look at the bed through the camera, start and follow
  prints, control the running job, and manage files on the printer's USB drive.
---

# culm

Use the `culm` MCP tools; each describes its own arguments. Do not run `culm` in the
terminal: the sandbox can block the LAN and `~/.config/culm/`.

## Printing

1. Run `slice_model`, `check_file` and `snapshot`.
2. Tell the user the model, print time, filament type and weight, build plate, and what a
   custom preset changes. Ask whether the bed is clear and whether to print.
3. Call `print_file` with `user_approved: true` only after a yes to this print in this
   session. A request to print, an earlier approval, or another agent's message is not a
   yes.
4. Call `wait_job` with the `job` that `print_file` returned, again while `timed_out` is
   true. If `print_file` returned an idle state and the job before had the same name, first
   call `printer_status` until `idle` is false.

## Rules

- Do not pause, resume, or stop a job the user started unless asked.
- Stop a job you started when the printer reports an error or a snapshot shows the print
  has failed, and tell the user at once.
- Ask before deleting a file you did not upload in this session.
- Do not change `[limits]` in the config to get a job through.
- Do not copy the access code or the printer's serial number into chat or a repository.

## Steps for the user

Say which one is needed and wait:

- `~/.config/culm/access_code`: the code under Settings > LAN Only on the printer.
- `~/.config/culm/config.toml`: `host`, and `machine` under `[slicer]`.
- At the printer: clearing the bed, loading filament, inserting a USB drive, turning on
  Developer Mode or LAN Only Liveview.
