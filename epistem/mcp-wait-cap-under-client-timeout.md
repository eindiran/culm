+++
id = "mcp-wait-cap-under-client-timeout"
topic = "MCP client tool timeouts against the 300 s wait cap of bambu mcp"
confidence = "low"
recheck = "From each MCP client used with bambu mcp, call wait_job with timeout_s 300 during a print that runs longer, and see whether the call returns with timed_out true or the client gives up first."
+++

The tool-call timeouts of the MCP clients used with bambu mcp are longer than 300 s, the
longest one wait_job call waits, so a client never cuts a waiting call off.

Low: an assumption behind the cap, taken from the same cap in sdr-tools. wait_job was
called only with a short timeout on an idle printer, through tools/mcp_call.py, so no
client's timeout was observed.
