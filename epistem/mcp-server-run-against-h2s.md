+++
id = "mcp-server-run-against-h2s"
topic = "Which tools of culm mcp have run against the H2S"
confidence = "high"
assessed = "2026-12-17"
judged = "fbd31b370cdc66cb"
recheck = "With the printer idle and its address in the config, run the stem command, then the other tools named in the reason through tools/mcp_call.py."

[[stem]]
provenance = "command"
run = ".venv/bin/python tools/mcp_call.py printer_status 2>/dev/null | jq -c '{ok, model, idle, spool: .external_spool.type, problems}'"
output = '''
{"ok":true,"model":"Bambu Lab H2S","idle":true,"spool":"PLA","problems":[]}
'''
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "command"
run = 'claude mcp list 2>&1 | grep -c "culm mcp .* Connected"'
output = '''
1
'''
observed = "2026-12-17"
expires = "2027-01-16"
+++

Over stdio against an idle H2S, culm mcp answered printer_status, list_files,
check_file, wait_job and snapshot, which returned a 1680x1080 JPEG, and print_file with
user_approved false returned ok false with approval_missing true and uploaded nothing.
slice_model and list_presets ran without the printer. print_file with user_approved
true, pause_job, resume_job, stop_job and delete_file have not run against the printer
through the server; the CLI commands they call have.

High for what ran: called in this session through tools/mcp_call.py, and the USB drive
listed the same two files before and after the refused print. Claude Code has the server
registered at user scope and its health check connects. No tool has been called from a
Claude Code session.
