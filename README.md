# [culm](https://en.wikipedia.org/wiki/Culm_(botany))

<img src="logo.svg" alt="A bamboo culm with a smiling face" width="96" align="right">

Bambu, from the stem up.

`culm` drives a [Bambu Lab](https://bambulab.com) printer over the LAN: it slices models
with [Bambu Studio](https://github.com/bambulab/BambuStudio), checks, starts and follows
print jobs, saves camera frames, and notifies the user of what a job did. The printer runs
in LAN Only mode with
[Developer Mode](https://wiki.bambulab.com/en/knowledge-sharing/enable-developer-mode).
Tested against an H2S.

## Install

```bash
uv tool install --python '>=3.12' --editable '.[mcp]'        # installs culm on PATH
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'   # development + tests
pre-commit install
```

## Setup

| Needs | Where |
| --- | --- |
| Access code | `~/.config/culm/access_code`. The printer shows it under Settings > LAN Only |
| Printer address | `host` in `~/.config/culm/config.toml`, `$CULM_HOST`, or `--host` |
| Printer preset | `machine` under `[slicer]` in the config, or `--machine`, such as `Bambu Lab H2S 0.4 nozzle` |
| USB drive | In the printer, which refuses uploads without one ([record](epistem/h2s-ftps-root-empty-without-usb.md)) |
| Bambu Studio | Installed: it slices, and its CA certificates verify the printer. `ca_file` in the config names another copy |
| [ffmpeg](https://ffmpeg.org) | On `PATH` for `snapshot`, with LAN Only Liveview on at the printer |
| [ntfy](https://ntfy.sh) topic | `~/.config/culm/ntfy_topic`, for the watcher. Whoever knows the topic can read it ([record](epistem/watcher-notifies-through-ntfy.md)) |

[config.py](src/culm/config.py) lists every key of the config.

## Commands

| Command | Does |
| --- | --- |
| `culm slice MODEL` | Slices an STL or 3MF into `MODEL.gcode.3mf` and checks the result |
| `culm presets KIND` | Lists the machine, process or filament presets |
| `culm status` | Prints firmware, state and temperatures, and why the printer cannot take a job |
| `culm files` | Lists the files on the USB drive. `--delete NAME` deletes one |
| `culm check FILE` | Lists what keeps the printer from starting a sliced file |
| `culm print FILE --user-approved` | Runs the same checks, uploads the file, starts the print |
| `culm watch` | Follows a job until the printer is idle. `--job NAME` waits for the job `print` named |
| `culm pause`, `resume`, `stop` | Controls the current job |
| `culm snapshot [IMAGE]` | Saves one camera frame as a `.jpg` or `.png` file |
| `culm watcher` | Follows the printer until stopped: logs each job's events with a camera frame and notifies |
| `culm events` | Prints the last events of the watcher's log on this machine |
| `culm mcp` | Serves these commands to agents as MCP tools over stdio |

`culm COMMAND --help` lists a command's options.

- `--json` prints one JSON document. The exit status is 0 on success, 1 when the printer
  or a check says no, 2 for a command line that cannot be read.
- `print` starts nothing without `--user-approved`. An agent passes it only after the
  user approved that print in the session
  ([record](epistem/print-approval-each-print.md)). No check can tell whether the bed is
  clear.
- `check` and `print` refuse a job when the printer is busy or reports a fault, the file
  does not match the printer or is not a sound slice, or the job exceeds a `[limits]` key
  of the config.
- A job prints one filament from the external spool. A printer with an AMS is refused.
- `stop` leaves the printer in the state `FAILED`, which `watch` exits 1 on.
- `--process` and `--filament` take a preset Bambu Studio ships, one saved in it, or a
  `.json` file with `inherits` and the settings that differ
  ([record](epistem/studio-cli-takes-merged-custom-presets.md)).
- `snapshot` does not verify the camera's certificate
  ([record](epistem/snapshot-skips-ffmpeg-certificate-check.md)).

## Agents

`culm mcp` (requires the `mcp` extra) exposes each command as an MCP tool returning its
JSON document with `ok` (false where the CLI exits 1). Both require `culm` on `PATH`:

- Claude Code: `claude mcp add --scope user culm -- culm mcp`
- Antigravity: `agy plugin install https://github.com/eindiran/culm`

## Other tools

- `culm-status HOST` prints the status summary of a printer named on its command line.
- `tools/` holds the scripts whose output the records in `epistem/` quote, and
  `tools/mcp_call.py`, which calls one tool of `culm mcp` from the shell.
- `scripts/deploy-watcher.sh USER@HOST` builds the `culm-watcher` image on a Docker host
  from this tree and this machine's settings, and replaces the container.

## Development

```bash
.venv/bin/pytest
git ls-files --cached --others --exclude-standard -z | xargs -0 pre-commit run --files
```

The tests replace the printer's connections and ffmpeg with fakes.
`scripts/test-on-linux.sh USER@HOST [IMAGE...]` runs them on a Docker host, in the Python
image the watcher is built from and in each image given, such as `python:3.12-slim`.
