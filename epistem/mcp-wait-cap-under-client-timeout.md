+++
id = "mcp-wait-cap-under-client-timeout"
topic = "MCP clients' tool timeouts against the 300 s wait cap of culm mcp"
confidence = "medium"
assessed = "2026-12-24"
judged = "145ccdcb3d1226dd"
recheck = "Read CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT and MCP_TOOL_TIMEOUT at https://code.claude.com/docs/en/env-vars, and MCP server timeouts at https://antigravity.google/docs/mcp. For another client, read its own tool-call timeout"

[[stem]]
provenance = "post"
url = "https://code.claude.com/docs/en/env-vars"
quote = "Overrides the per-transport defaults of 300000 (5 minutes) for network servers and 1800000 (30 minutes) for stdio servers."
observed = "2026-12-21"
expires = "2027-01-20"

[[stem]]
provenance = "post"
url = "https://code.claude.com/docs/en/env-vars"
quote = "Timeout in milliseconds for MCP tool execution (default: 100000000, about 28 hours)."
observed = "2026-12-21"
expires = "2027-01-20"

[[stem]]
provenance = "post"
url = "https://antigravity.google/docs/mcp"
quote = "up to 3 minutes for each tool call"
observed = "2026-12-24"
expires = "2027-01-23"

[[stem]]
provenance = "post"
url = "https://antigravity.google/docs/mcp"
quote = "A positive value, in seconds, replaces both limits."
observed = "2026-12-24"
expires = "2027-01-23"
+++

One wait_job or slice_model call waits 300 s at most. Claude Code lets a tool call to a
stdio server such as culm mcp go 30 minutes without a response and run about 28 hours in
all, by default, so it does not cut a call off. For a server reached over HTTP the
default idle limit is 5 minutes, which is the same 300 s.

Antigravity ends a tool call after 3 minutes by default. timeoutSeconds in the server's
entry in mcp_config.json replaces that limit, and the plugin's entry sets it above the
300 s plus the time to connect to the printer.

Medium: read in both clients' documentation. No call of that length was run through a
client, and the timeouts of other MCP clients were not read.
