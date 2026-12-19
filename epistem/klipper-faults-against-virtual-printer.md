+++
id = "klipper-faults-against-virtual-printer"
topic = "What Moonraker answers when Klipper is shut down, stopped or restarting"
confidence = "high"
recheck = "Against the virtual-klipper-printer image, with KLIPPER_TEST_CONFIG and MOONRAKER_URL set: POST /printer/emergency_stop and run the first stem's run line, then stop the klipper process with supervisorctl in the container and run the second."

[[stem]]
provenance = "command"
run = ".venv/bin/culm status --json --config \"$KLIPPER_TEST_CONFIG\" | jq -c '{state: .summary.state, klippy_state: .summary.klippy_state, health: .summary.health, problems}'"
output = '''
{"state":"cancelled","klippy_state":"shutdown","health":["Klipper shutdown: Shutdown due to webhooks request"],"problems":["Klipper is not ready: shutdown: Shutdown due to webhooks request"]}
'''
observed = "2026-12-19"
expires = "2027-01-18"

[[stem]]
provenance = "command"
run = ".venv/bin/culm status --config \"$KLIPPER_TEST_CONFIG\" 2>&1; curl -sS -m 10 -o /dev/null -w '%{http_code}\\n' -X POST -H 'Content-Type: application/json' -d '{\"objects\": {\"webhooks\": null}}' \"$MOONRAKER_URL/printer/objects/query\""
output = '''
error: Klipper is not connected to Moonraker: klippy_state is disconnected
503
'''
observed = "2026-12-19"
expires = "2027-01-18"

[[stem]]
provenance = "command"
run = ".venv/bin/culm events --limit 1 --json --config \"$KLIPPER_TEST_CONFIG\" | jq -c '.events[] | {kind, state, health}'"
output = '''
{"kind":"attention","state":"cancelled","health":["Klipper shutdown: Shutdown due to webhooks request"]}
'''
observed = "2026-12-19"
expires = "2027-01-18"

[[stem]]
provenance = "command"
run = ".venv/bin/culm status --json --config \"$KLIPPER_TEST_CONFIG\" | jq -c '{state: .summary.state, printer_state: .summary.printer_state, print_error: .summary.print_error, health: .summary.health}'"
output = '''
{"state":"failed","printer_state":"error","print_error":"Homing failed due to printer shutdown","health":["Klipper shutdown: MCU 'mcu' shutdown: Timer too close"]}
'''
observed = "2026-12-19"
expires = "2027-01-18"
+++

After an emergency stop, Moonraker still answers /printer/objects/query: webhooks.state
is shutdown with the reason in state_message, and print_stats.state keeps its last
value. culm status then reports the reason as a health message and a problem, and the
watcher logged an attention event. A job during whose homing the simulated MCU shut down
ended with print_stats.state error and a message, which culm reports as failed with that
print error. With the Klipper process stopped, Moonraker answers the query with 503 and
/server/info gives klippy_state disconnected, which culm reports as a printer that is
not there. During a firmware restart of the simulated printer, Moonraker held the query
without an answer: culm status timed out after 15 s eight times in a row over two
minutes.

High: seen in this session against the image's Moonraker (API 1.5.0) and Klipper
f7e0207. The restart is slow because the simulated MCU is.
