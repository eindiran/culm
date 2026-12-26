# [culm](https://en.wikipedia.org/wiki/Culm_(botany))

<img src="https://raw.githubusercontent.com/eindiran/culm/master/logo.svg" alt="A bamboo culm with a smiling face" width="96" align="right">

`culm` drives a 3D printer over the LAN: it slices models, checks, starts and follows print
jobs, saves camera frames, and notifies the user of what a job did.

The goal is to provide agentic control over printers in your homelab, with both a CLI and an MCP server.

Backends:

| Backend | Printer | Slicer |
| --- | --- | --- |
| `bambu` | [Bambu Lab](https://bambulab.com) in LAN Only mode with [Developer Mode](https://wiki.bambulab.com/en/knowledge-sharing/enable-developer-mode) | [Bambu Studio](https://github.com/bambulab/BambuStudio) or [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer) |
| `klipper` | [Klipper](https://www.klipper3d.org) behind [Moonraker](https://moonraker.readthedocs.io) | [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer), [PrusaSlicer](https://github.com/prusa3d/PrusaSlicer) or [Bambu Studio](https://github.com/bambulab/BambuStudio) |
| `rrf` | [RepRapFirmware](https://github.com/Duet3D/RepRapFirmware) 2 or 3 on a Duet or similar board in standalone mode | [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer) or [PrusaSlicer](https://github.com/prusa3d/PrusaSlicer) |
| `prusalink` | [Prusa](https://www.prusa3d.com) CORE One, MK4, XL or MINI with [PrusaLink](https://help.prusa3d.com/article/prusa-connect-and-prusalink-explained_302608) on | [PrusaSlicer](https://github.com/prusa3d/PrusaSlicer) or [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer) |

## Install

```bash
uv tool install --python '>=3.12' 'culm[mcp]'
```

`pipx install 'culm[mcp]'` works too. The `mcp` extra is only for the MCP server. culm needs
Python 3.12 or newer, on macOS, Linux or Windows.

## Agents

`culm mcp` (requires the `mcp` extra) exposes each command as an MCP tool returning its
JSON document with `ok` (true where the CLI exits 0). Both require `culm` on `PATH`:

- Claude Code: `claude mcp add --scope user culm -- culm mcp`
- Antigravity: `agy plugin install https://github.com/eindiran/culm`

## Docs

- [Setup](https://github.com/eindiran/culm/blob/master/docs/setup.md)
- [Commands](https://github.com/eindiran/culm/blob/master/docs/commands.md)
