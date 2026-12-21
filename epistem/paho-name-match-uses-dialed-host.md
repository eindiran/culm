+++
id = "paho-name-match-uses-dialed-host"
topic = "paho-mqtt matches a certificate only against the host it dials"
confidence = "high"
recheck = "Run the stem's command after a paho-mqtt upgrade, and read _ssl_wrap_socket in paho/mqtt/client.py."

[[stem]]
provenance = "command"
run = '.venv/bin/pip show paho-mqtt | grep ^Version; grep -hE "server_hostname=self._host|self._tls_insecure = not context.check_hostname" .venv/lib/python3*/site-packages/paho/mqtt/client.py'
output = '''
Version: 2.2.0
            self._tls_insecure = not context.check_hostname
                server_hostname=self._host,
'''
observed = "2026-12-21"
expires = "2027-01-20"
+++

paho-mqtt 2.2.0 passes the host given to connect() as server_hostname and has no option
to name another. tls_set_context() takes its own name-check flag from the context's
check_hostname, so a context with the name check off is used as it is. A certificate
that names something other than the dialed address works only with the context's name
check off.

High: read from the installed paho-mqtt 2.2.0 source in this session. Earlier versions
were not read, so pyproject.toml requires 2.2.
