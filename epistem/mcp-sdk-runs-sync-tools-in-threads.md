+++
id = "mcp-sdk-runs-sync-tools-in-threads"
topic = "The MCP Python SDK runs a tool that is a plain function in a worker thread"
confidence = "high"
recheck = "Run the stem command against the installed mcp package and read the lines around the match."

[[stem]]
provenance = "command"
run = 'grep -n "anyio.to_thread.run_sync" .venv/lib/python3.15/site-packages/mcp/server/mcpserver/utilities/func_metadata.py'
output = '''
164:        return await anyio.to_thread.run_sync(functools.partial(fn, **kwargs))
'''
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "command"
run = '.venv/bin/pip show mcp | grep -E "^(Name|Version)"'
output = '''
Name: mcp
Version: 2.3.0
'''
observed = "2026-12-16"
expires = "2027-01-15"
+++

MCPServer in mcp 2.3.0 calls a tool function that is not a coroutine function through
anyio.to_thread.run_sync, so a tool that blocks, such as wait_job or slice_model, does
not stop the server from answering other requests. The tools of bambu mcp are plain
functions for that reason.

High: read in the installed package's source in this session. Not checked by timing two
overlapping tool calls.
