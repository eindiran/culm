+++
id = "mcp-wait-cap-under-client-timeout"
topic = "Claude Code's MCP tool timeouts against the 300 s wait cap of culm mcp"
confidence = "medium"
assessed = "2026-12-21"
judged = "9f19b9304223d0ee"
recheck = "Read CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT and MCP_TOOL_TIMEOUT at https://code.claude.com/docs/en/env-vars. For another client, read its own tool-call timeout"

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
+++

Claude Code lets a tool call to a stdio server such as culm mcp go 30 minutes without a
response and run about 28 hours in all, by default. One wait_job call waits 300 s at
most, so Claude Code does not cut it off. For a server reached over HTTP the default
idle limit is 5 minutes, which is the same 300 s.

Medium: read in Claude Code's documentation on 2026-12-21. No wait_job call of that
length was run through a client, and the timeouts of other MCP clients were not read.
