<!-- epistem:begin -->
## Project knowledge

The code in this repository and the systems it talks to are the source of truth. If a
record or instruction disagrees with what you observe there, follow what you observe,
correct the record, and say so in your final message.

Records are in `epistem/`, one file per topic. Read a record before changing or relying
on what it covers.

- `epistem/ams-generations-report-alike.md`: How an AMS and an AMS 2 Pro differ in a Bambu printer's reports
- `epistem/bambu-studio-gcode-header-lines.md`: Print time and filament weight in the header of a Bambu Studio G-code
- `epistem/bambu-studio-install-layout-on-windows.md`: Where Bambu Studio is installed on Windows
- `epistem/ffmpeg-rejects-printer-certificate.md`: ffmpeg rejects a Bambu printer's certificate, also with Bambu's CA file
- `epistem/ffmpeg-tls-verify-option-differs.md`: ffmpeg's certificate option for an RTSP input differs between versions
- `epistem/filament-never-assumed.md`: culm assumes no filament material for a slice or a print
- `epistem/h2s-accepts-ledctrl.md`: An H2S in Developer Mode accepts ledctrl from an MQTT client
- `epistem/h2s-answers-mqtt-status-requests.md`: An H2S answers the documented MQTT status requests
- `epistem/h2s-camera-stream.md`: The H2S camera stream: RTSP over TLS on port 322, H.264 at 1680x1080
- `epistem/h2s-chamber-temperature-field.md`: Whether device.ctc.info.temp is the H2S chamber temperature
- `epistem/h2s-ftps-root-empty-without-usb.md`: What the H2S file server shows with no USB drive inserted
- `epistem/h2s-ftps-upload-with-usb-drive.md`: Uploading to the H2S file server with a USB drive inserted
- `epistem/h2s-job-control-commands.md`: An H2S carries out pause, resume and stop sent over MQTT
- `epistem/h2s-lan-only-and-developer-mode.md`: Bambu H2S: what LAN Only mode and Developer Mode change
- `epistem/h2s-open-tcp-ports.md`: TCP ports the H2S answers on from the LAN
- `epistem/h2s-preparing-reports-last-jobs-layer.md`: The layer_num and layer count an H2S reports when a new job begins
- `epistem/h2s-prints-command-line-slice.md`: An H2S prints a file sliced by culm slice
- `epistem/h2s-project-file-request.md`: Starting a print on an H2S over MQTT with project_file
- `epistem/h2s-publishes-status-every-second.md`: An H2S publishes its whole status about every second, idle or printing
- `epistem/h2s-reports-emmc-print-support.md`: The H2S sets the flag Bambu Studio reads as print from internal storage
- `epistem/h2s-rtsp-redirects-plain-scheme.md`: The H2S redirects an RTSP request whose URL has the rtsp scheme
- `epistem/h2s-serves-several-mqtt-clients.md`: An H2S serves several MQTT clients at once
- `epistem/h2s-signature-required-flag.md`: The status flag that says an H2S wants signed MQTT commands
- `epistem/h2s-status-report-layout.md`: Where the H2S status report differs from the documented layout
- `epistem/happy-hare-gate-for-a-tool.md`: Which gate Happy Hare prints a file's tool from
- `epistem/job-limits-off-by-default.md`: Per-job limits in the printing tool are off until the user sets them
- `epistem/klipper-backend-run-against-virtual-printer.md`: What the klipper backend did against a simulated Klipper printer
- `epistem/klipper-faults-against-virtual-printer.md`: What Moonraker answers when Klipper is shut down, stopped or restarting
- `epistem/klipper-lists-commands-by-version.md`: Where Klipper lists the commands it has, by version
- `epistem/klipper-pause-after-layer-lags-a-move.md`: Where a job stands once culm pause --after-layer has paused it
- `epistem/linux-commands-run-against-h2s.md`: Which culm commands have run against the H2S from Linux
- `epistem/mcp-sdk-runs-sync-tools-in-threads.md`: The MCP Python SDK runs a tool that is a plain function in a worker thread
- `epistem/mcp-server-run-against-h2s.md`: Which tools of culm mcp have run against the H2S
- `epistem/mcp-wait-cap-under-client-timeout.md`: MCP clients' tool timeouts against the 300 s wait cap of culm mcp
- `epistem/moonraker-upload-answer-has-no-result.md`: Moonraker's answer to a file upload has no result key
- `epistem/moonraker-upload-answer-may-lack-size.md`: Older Moonraker versions leave the file's size out of the upload answer
- `epistem/ntfy-file-and-text-in-one-request.md`: ntfy.sh takes a file and its text in one request
- `epistem/orcaslicer-app-packs-its-presets.md`: OrcaSlicer 2.5.4 ships its presets as packed .opc files
- `epistem/orcaslicer-cli-slice-for-bambu.md`: What OrcaSlicer's command line writes for a Bambu printer
- `epistem/orcaslicer-cli-slice-for-klipper.md`: What OrcaSlicer's command line does in a slice for a Klipper printer
- `epistem/orcaslicer-install-layout-on-windows.md`: Where OrcaSlicer is installed on Windows
- `epistem/paho-name-match-uses-dialed-host.md`: paho-mqtt matches a certificate only against the host it dials
- `epistem/print-approval-each-print.md`: An agent asks the user before every print it starts
- `epistem/printer-backend-chosen-per-printer.md`: Each printer in the config names its backend
- `epistem/printer-certificate-name-unmatched.md`: A Bambu printer's certificate name and Python's name check
- `epistem/python-context-for-printer-certificate.md`: Python TLS context that verifies a Bambu printer's certificate
- `epistem/slicers-have-no-console-on-windows.md`: Bambu Studio and OrcaSlicer on Windows are built without a console
- `epistem/snapshot-skips-ffmpeg-certificate-check.md`: culm snapshot runs ffmpeg without its certificate check
- `epistem/studio-cli-ignores-preset-inheritance.md`: Bambu Studio's CLI does not resolve inherits or include in a preset
- `epistem/studio-cli-slice-defaults.md`: Bed type and printer model id in a Bambu Studio CLI slice for the H2S
- `epistem/studio-cli-t65535-error-line.md`: The 'Invalid T command (T65535)' line in a Bambu Studio CLI slice
- `epistem/studio-cli-takes-merged-custom-presets.md`: Bambu Studio's CLI slices with a custom preset merged with its parent
- `epistem/studio-preset-file-names.md`: Bambu Studio preset files are not always named after their preset
- `epistem/tests-run-on-linux.md`: The culm tests on Linux under Python 3.12 and 3.14
- `epistem/tool-interface-cli-skill-mcp.md`: How agents reach the printing tool: CLI, skill and MCP server
- `epistem/tool-runs-on-mac-with-embody-watcher.md`: Where the printing tool runs: the Mac, plus a watcher on embody
- `epistem/tool-slices-models-itself.md`: The first version of the printing tool slices models itself
- `epistem/watcher-host-holds-access-code.md`: The watcher's host keeps a copy of the printer's access code
- `epistem/watcher-notifies-through-ntfy.md`: The embody watcher notifies the user through ntfy.sh
- `epistem/watcher-run-against-h2s.md`: What of culm watcher has run against the H2S, ntfy.sh and a Docker host

Record what you learn while working on a task so that later agents do not have to
rediscover it. A fact needs a record when it took investigation to establish or can stop
being true, including a result seen during the task, and `epistem new` creates one. What
a tool's own documentation states gets a link. Evidence is added with `epistem stem add`
and rechecked with `epistem stem refresh`, which quote a file's lines and take a
command's output on standard input, so that what is recorded is what was printed.
<!-- epistem:end -->
