# culm

LAN tooling for a [Bambu Lab](https://bambulab.com) printer in LAN Only mode with Developer
Mode, in which it accepts commands from software other than Bambu's
([wiki](https://wiki.bambulab.com/en/knowledge-sharing/enable-developer-mode)). The `culm`
command slices models with Bambu Studio, reads the printer's status, manages the files on
its USB drive, starts and follows print jobs, saves camera frames, and notifies the user
of what a job did. It is tested against an H2S.

## Install

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
pre-commit install
```

## Setup

- **Access code:** the tools read it from `~/.config/culm/access_code`. The code
  is on the printer's screen under Settings > LAN Only.
- **Printer address:** `host` in `~/.config/culm/config.toml`, the `CULM_HOST`
  variable, or `--host`. The file's other keys are in
  [config.py](src/culm/config.py).
- **USB drive:** the printer stores uploaded files on a USB drive and refuses them
  without one ([record](epistem/h2s-ftps-root-empty-without-usb.md)).
- **Bambu Studio:** [Bambu Studio](https://github.com/bambulab/BambuStudio) does the
  slicing, and the printer's certificate is verified against the CA certificates it
  installs. `ca_file` in the config names another copy of those.
- **Printer preset:** `machine` under `[slicer]` in the config, or `--machine`, names
  the preset to slice for, such as `Bambu Lab H2S 0.4 nozzle`.
- **ffmpeg:** `snapshot` needs [ffmpeg](https://ffmpeg.org) on `PATH` and LAN Only
  Liveview on at the printer.
- **Notifications:** the watcher sends to the [ntfy](https://ntfy.sh) topic in
  `~/.config/culm/ntfy_topic`. Subscribe to it in the ntfy app. Whoever knows the
  topic can read it ([record](epistem/watcher-notifies-through-ntfy.md)).

## culm

| Command | Does |
| --- | --- |
| `culm slice MODEL` | Slices an STL or 3MF into `MODEL.gcode.3mf` and checks the result |
| `culm presets KIND` | Lists the machine, process or filament presets Bambu Studio ships and the ones saved in it |
| `culm status` | Prints firmware, state and temperatures, and why the printer cannot take a job |
| `culm files` | Lists the files on the USB drive. `--delete NAME` deletes one |
| `culm check FILE` | Compares a sliced `.gcode.3mf` with the printer and lists the problems |
| `culm print FILE --user-approved` | Runs the same checks, uploads the file, starts the print |
| `culm watch` | Follows the current job until the printer is idle. `--minutes` sets how long, `--job NAME` waits for the job `print` named |
| `culm pause`, `resume`, `stop` | Controls the current job |
| `culm snapshot [IMAGE]` | Saves one camera frame as a `.jpg` or `.png` file |
| `culm mcp` | Serves these commands to agents as MCP tools over stdio |
| `culm watcher` | Follows the printer until stopped: logs each job's events with a camera frame and notifies |
| `culm events` | Prints the last events of the watcher's log on this machine |

- Every command takes `--json` and then prints one JSON document. The exit status is 0
  on success, 1 when the printer or a check says no, 2 for a command line it cannot read.
- `print` starts nothing without `--user-approved`. An agent passes it only after the
  user approved that print in the session
  ([record](epistem/print-approval-each-print.md)).
- The checks cannot tell whether the bed is clear.
- A job prints from the external spool. A printer with an AMS attached is refused.
- After `stop` the printer reports the state `FAILED`, which `watch` exits 1 on.
- `slice` takes the process, filament and build plate from the printer preset unless
  `--process`, `--filament` or `--bed-type` name others. A preset is one Bambu Studio
  ships, one saved in it, or a `.json` file with `inherits` and the settings that differ
  ([record](epistem/studio-cli-takes-merged-custom-presets.md)). `presets` lists the first two.
- `snapshot` does not verify the certificate on the camera connection ([record](epistem/snapshot-skips-ffmpeg-certificate-check.md)).

`check` and `print` refuse a job when:

- the printer is not idle, reports a health message, has no storage, or wants signed
  commands
- the file is sliced for another printer model, nozzle size or filament type, uses more
  than one filament, or names no build plate
- the file was sliced with incomplete presets, or its G-code does not match its checksum
- the job exceeds a limit set under `[limits]` in the config

## MCP server

`culm mcp` needs the `mcp` extra, which `.[dev]` includes. Each tool runs one command
and returns its JSON document with `ok`, which is false where the command exits 1.
`print_file` takes `user_approved` in place of `--user-approved`. Claude Code registers
the server with `claude mcp add --scope user culm -- "$PWD/.venv/bin/culm" mcp`.

## Other tools

- `culm-status HOST` prints the summary of `culm status` for a printer named on its command line
- The scripts in `tools/` print the output that the records in `epistem/` quote as
  evidence. `tools/mcp_call.py` calls one tool of `culm mcp` from the shell
- `scripts/deploy-watcher.sh USER@HOST` copies this tree and this machine's settings to a
  Docker host, builds the `culm-watcher` image there and replaces the container

## Development

```bash
.venv/bin/pytest
git ls-files --cached --others --exclude-standard -z | xargs -0 pre-commit run --files
```

The tests need no printer: they replace its connections and ffmpeg with fakes.
