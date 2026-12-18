+++
id = "tests-run-on-linux"
topic = "The culm tests on Linux under Python 3.12 and 3.14"
confidence = "high"
assessed = "2026-12-17"
judged = "85cb229e39036fe7"
recheck = 'scripts/test-on-linux.sh "$WATCHER_HOST" python:3.12-slim'

[[stem]]
provenance = "command"
run = "scripts/test-on-linux.sh \"$WATCHER_HOST\" python:3.12-slim 2>&1 | grep -E '^Python|passed|failed' | sed 's/ in .*//'"
output = '''
Python 3.14.11
175 passed, 4 skipped
Python 3.12.16
175 passed, 4 skipped
'''
observed = "2026-12-17"
expires = "2027-01-16"
+++

scripts/test-on-linux.sh runs the tests in throwaway containers on a Linux Docker host.
On Linux x86_64 they pass under Python 3.14.11 with OpenSSL 3.5.10, the image the
watcher is built from, and under Python 3.12.16 with OpenSSL 3.5.9, the oldest Python
the package allows. The four tests of tests/test_deploy.py are skipped there, because
they need the checkout's .venv. A test whose config names no ca_file loads the default,
Bambu Studio's copy on a Mac, and fails where Bambu Studio is not installed: one test
did so on Linux until it named a file of its own.

High: run through the script from the working tree. The development venv on the Mac has
Python 3.15, so the Linux runs are the only ones under the Python of the watcher's
image.
