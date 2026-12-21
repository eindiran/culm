+++
id = "tool-interface-cli-skill-mcp"
topic = "How agents reach the printing tool: CLI, skill and MCP server"
confidence = "high"
assessed = "2026-12-17"
judged = "239917d70b7e7938"
recheck = "Ask the user whether the choice still holds."

[[stem]]
provenance = "message"
who = "the user"
where = "Claude Code session in culm, 2026-12-16, design questions for the first version of the printing tool"
quote = "CLI, skill and MCP"
observed = "2026-12-16"
expires = "2027-12-16"
+++

Agents reach the printing tool through a culm command-line tool with JSON output, a
homelab skill that holds the rules for using it, and an MCP server. The user chose this
over the CLI with a skill alone.

High: the user picked it on 2026-12-16 from three options.
